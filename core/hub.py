"""常驻浏览器 Hub（async）：单浏览器多 page + per-platform 锁 + enabled 过滤。

核心架构（用户确认）：
- 一个常驻 Chrome（persistent 或 cdp），多 page，每平台一个 page
- 只有 enabled 平台才创建 page（默认不启用，前端可开可关）
- 锁按平台域名：同域名严禁并发（风控），跨域名真并发
- 跨平台并发用 Playwright async（sync 不能跨线程，已验证）
"""

from __future__ import annotations

import asyncio
import json
from urllib.parse import urlparse

from playwright.async_api import BrowserContext, Page, async_playwright

from core.browser import BROWSER_ARGS, STEALTH, channel
from core.async_driver import AsyncWebDriver
from core.config import (
    DATA_DIR,
    get_browser,
    get_cdp_url,
    get_headless,
    get_mode,
    get_provider,
    load_providers,
    profile_dir,
)

STATE_FILE = DATA_DIR / "state.json"

# ---------------------------------------------------------------------------
# enabled 状态（默认关，用户手动开）
# ---------------------------------------------------------------------------


def _state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 无状态文件则默认
        return {"login": {}, "enabled": {}}


def enabled_platforms() -> list[str]:
    """enabled 开关 = True 的平台（默认关闭，前端可开可关）。"""
    s = _state()
    return [k for k in load_providers() if s.get("enabled", {}).get(k, False)]


# ---------------------------------------------------------------------------
# 常驻浏览器 Hub
# ---------------------------------------------------------------------------


class BrowserHub:
    """单例常驻浏览器：每平台一个 page，平台锁隔离，enabled 平台才建 page。"""

    _instance: "BrowserHub | None" = None

    def __init__(self) -> None:
        self._pw = None
        self._context: BrowserContext | None = None
        self._browser = None
        self._cdp = False
        self._pages: dict[str, Page] = {}
        # 辅助页池：归档 / 登录检测用，与提问页 _pages 隔离。
        # 键 slot = "archive:<key>" / "login:<key>"。不隔离的话，归档/检测一导航
        # 会把提问页导走（闸门只保证不同时跑，跑完提问页已被破坏）。
        self._aux_pages: dict[str, Page] = {}
        self._unhealthy: set[str] = set()  # 失败过的平台：下次建页前重建
        self._locks: dict[str, asyncio.Lock] = {}
        self._op_lock_obj: asyncio.Lock | None = None  # 惰性（避免跨循环绑定）

    def _op_lock(self) -> asyncio.Lock:
        """启动/建页/关闭的串行锁（防并发竞态：两个请求同时 launch）。

        ⚠️ 不可重入（asyncio 没有 RLock）：持锁时**不得**再调会取锁的方法。
        因此有锁内版 _start_locked() / _ensure_page_locked()，外部调用才取锁。
        """
        if self._op_lock_obj is None:
            self._op_lock_obj = asyncio.Lock()
        return self._op_lock_obj

    @classmethod
    def instance(cls) -> "BrowserHub":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # -- 生命周期 --------------------------------------------------------

    def _alive(self) -> bool:
        try:
            return self._context is not None and len(self._context.pages) >= 0
        except Exception:  # noqa: BLE001 - 断开一律视为不可用
            return False

    async def start(self) -> None:
        """启动常驻浏览器；enabled 平台各建一个 page（串行化防竞态）。"""
        async with self._op_lock():
            await self._start_locked()

    async def _start_locked(self) -> None:
        """锁内版启动（调用方已持锁）。"""
        if self._alive():
            return
        await self._launch()
        # enabled 平台才启动 page（用户确认：默认不全部启用）
        for key in enabled_platforms():
            try:
                await self._ensure_page_locked(key)
            except Exception as exc:  # noqa: BLE001 - 单平台失败不阻断
                print(f"[hub] 启动 {key} page 失败: {str(exc)[:100]}")

    async def _launch(self) -> None:
        self._pw = await async_playwright().start()
        if get_mode() == "cdp" and get_cdp_url():
            self._cdp = True
            self._browser = await self._pw.chromium.connect_over_cdp(get_cdp_url())
            self._context = (
                self._browser.contexts[0]
                if self._browser.contexts
                else await self._browser.new_context()
            )
        else:
            self._cdp = False
            # Xvfb 模式：浏览器跑在虚拟屏上（有头，真窗口，不打断用户）
            self._context = await self._pw.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir()),
                channel=channel(),
                headless=get_headless(),
                handle_sigint=False,
                handle_sigterm=False,
                args=BROWSER_ARGS,
            )
        await self._context.add_init_script(STEALTH)
        # ⚠️ 不关掉 launch_persistent_context 自带的初始 about:blank 页：
        # persistent context 里关掉最后一页 = 浏览器直接退出，
        # 后续 new_page 报 "Failed to open a new tab"（实测竞态性抽风）。
        # 初始页由 _ensure_page_locked 复用为第一个平台的页面。

    async def ensure_page(self, key: str) -> Page:
        """为平台建/复用 page。标记为不健康的平台先关旧页重建（失败恢复）。"""
        async with self._op_lock():
            if key in self._unhealthy:
                self._unhealthy.discard(key)
                old = self._pages.pop(key, None)
                if old is not None and not old.is_closed():
                    try:
                        await old.close()
                    except Exception:  # noqa: BLE001
                        pass
            # 浏览器没起来就先起（在锁内调锁内版，否则 asyncio.Lock 非重入会死锁）
            if self._context is None or not self._alive():
                await self._start_locked()
            return await self._ensure_page_locked(key)

    def status(self) -> dict:
        """工作浏览器状态（面板显示用）。

        running = 常驻浏览器已启动且连接正常；pages = 各平台页面与当前 URL。
        """
        running = False
        pages = []
        aux_pages = []
        try:
            running = self._alive() and self._context is not None
            if running:
                for key, pg in self._pages.items():
                    pages.append({
                        "key": key,
                        "url": pg.url,
                        "closed": pg.is_closed(),
                    })
                for slot, pg in self._aux_pages.items():
                    aux_pages.append({
                        "key": slot,
                        "url": pg.url,
                        "closed": pg.is_closed(),
                    })
        except Exception:  # noqa: BLE001 - 状态查询不该抛
            running = False
        return {
            "running": running,
            "mode": "cdp" if self._cdp else "persistent",
            "browser": get_browser(),
            "headless": get_headless(),
            "pages": pages,
            "aux_pages": aux_pages,
        }

    def mark_unhealthy(self, key: str) -> None:
        """标记某平台的 page 不健康：下次 ensure_page 时重建。

        这不是兜底——本次请求照样明确报错；只是修复环境状态，
        不让下一次请求复用可能僵死的 page。
        """
        self._unhealthy.add(key)

    async def _ensure_page_locked(self, key: str) -> Page:
        provider = get_provider(key)
        host = urlparse(provider.url).netloc
        if key in self._pages and not self._pages[key].is_closed():
            page = self._pages[key]
            if host and host in page.url:
                return page
            try:
                await page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)
                return page
            except Exception:  # noqa: BLE001 - 导航失败则重建
                pass
        if self._context is None or not self._alive():
            # 调用方（ensure_page）已保证浏览器就绪；这里不再取锁（防死锁）
            raise RuntimeError(f"浏览器未启动，无法建 {key} 的 page")
        # 第一个平台复用 launch 时的初始页（不新建，否则可能关掉最后一页导致浏览器退出）
        page = None
        if not self._pages:
            for pg in list(self._context.pages):
                if not pg.is_closed() and pg.url == "about:blank":
                    page = pg
                    break
        if page is None:
            page = await self._context.new_page()
        self._pages[key] = page
        # 窗口持续性移出屏幕（一次性，不切来切去）：指纹不变
        await self._hide_window_locked(page)
        try:
            await page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)
        except Exception:  # noqa: BLE001 - 导航失败不阻断（登录页/网络异常）
            pass
        return page

    def lock(self, key: str) -> asyncio.Lock:
        """平台锁：同域名串行（严禁并发），跨域名不互斥。"""
        if key not in self._locks:
            self._locks[key] = asyncio.Lock()
        return self._locks[key]

    # -- 辅助页池（归档 / 登录检测）--------------------------------------

    async def ensure_aux_page(self, slot: str, url: str) -> Page:
        """取/建辅助页（独立于提问页），并导航到 url。

        slot 如 "archive:metaso" / "login:deepseek"。辅助页与提问页完全隔离：
        归档/检测导航不会破坏提问页。调用方需已通过闸门保证不与提问并发。
        """
        async with self._op_lock():
            if self._context is None or not self._alive():
                await self._start_locked()
            return await self._ensure_aux_page_locked(slot, url)

    async def _ensure_aux_page_locked(self, slot: str, url: str) -> Page:
        # 复用已存在的辅助页
        if slot in self._aux_pages and not self._aux_pages[slot].is_closed():
            page = self._aux_pages[slot]
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                return page
            except Exception:  # noqa: BLE001 - 导航失败则重建
                pass
        # 新建辅助页（不复用初始 about:blank——那是要留给第一个提问页的）
        if self._context is None or not self._alive():
            raise RuntimeError(f"浏览器未启动，无法建辅助页 {slot}")
        page = await self._context.new_page()
        self._aux_pages[slot] = page
        await self._hide_window_locked(page)
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except Exception:  # noqa: BLE001 - 导航失败不阻断
            pass
        return page

    async def close_aux_page(self, slot: str) -> None:
        """任务结束就关辅助页（归档/检测用完即关，绝不残留 tab）。

        任务结束必须清理：辅助页挂着=和后续提问页共存，且浏览器 tab 堆积。
        无论成功失败，finally 里关。
        """
        page = self._aux_pages.pop(slot, None)
        if page is not None and not page.is_closed():
            try:
                await page.close()
            except Exception:  # noqa: BLE001 - 页面可能已崩，忽略
                pass

    async def _hide_window_locked(self, page: Page) -> None:
        """把窗口移出屏幕（一次性，指纹不变）。失败不阻断。"""
        try:
            cdp = await self._context.new_cdp_session(page)
            win = await cdp.send("Browser.getWindowForTarget")
            await cdp.send("Browser.setWindowBounds", {
                "windowId": win["windowId"],
                "bounds": {"left": 99999, "top": 0},
            })
            await cdp.detach()
        except Exception:  # noqa: BLE001
            pass

    async def check_login(self, key: str) -> dict:
        """用 hub 的辅助页（login:<key>）检测登录态（异步）。

        不再用同步 BrowserSession（会另起 Chrome 跟 hub 抢 profile）。
        走闸门由调用方（ask.check_login）负责；这里只管开页 + 看选择器。
        """
        provider = get_provider(key)
        page = await self.ensure_aux_page(f"login:{key}", provider.url)
        try:
            drv = AsyncWebDriver(page, provider)
            # 事件驱动：等登录态选择器出现（取代旧固定 wait_for_timeout(2000) 猜时间）
            await drv.wait_login_state()
            logged = await drv.check_logged_in()
        finally:
            # 检测完就关辅助页（登录态在唯一 profile 里，Chrome 直接读写，关页不丢）
            await self.close_aux_page(f"login:{key}")
        return {"key": key, "logged_in": logged, "name": provider.name}

    async def open_session(self, url: str) -> dict:
        """新开一个 tab 真正打开会话 URL，并把窗口调回桌面（用户可见）。

        不动平台主 page（后台任务不受影响）；新 tab 不在 _pages 里，
        是临时页，用户看完可自行关闭，close() 时随 context 一起关。
        """
        if self._context is None or not self._alive():
            await self.start()
        async with self._op_lock():
            page = await self._context.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            except Exception:  # noqa: BLE001 - 导航失败仍保留 tab（登录墙/网络异常）
                pass
            return {"url": page.url, "opened": True}

    async def close(self) -> None:
        """关闭浏览器（persistent 关闭自己；cdp 只断开不关用户浏览器）。"""
        async with self._op_lock():
            await self._close_locked()

    async def _close_locked(self) -> None:
        if not self._cdp:
            try:
                if self._context is not None:
                    await self._context.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            if self._pw is not None:
                await self._pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self._context = None
        self._browser = None
        self._pw = None
        self._pages = {}
        self._unhealthy.clear()
        self._locks = {}
