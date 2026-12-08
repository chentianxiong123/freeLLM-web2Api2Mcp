"""浏览器会话管理：复用本机浏览器（不下载）+ 反指纹 + profile 会话锁。

- channel 按设置选：chrome / msedge 都复用系统浏览器（零下载）；chromium = 内置（需另行安装）。
- 持久化 profile：登录态跨进程/跨重启保留。
- session() 上下文管理器：进入拿锁+确保启动，退出关闭+释放锁。
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from contextlib import contextmanager
from typing import Iterator

from playwright.sync_api import BrowserContext, sync_playwright

from tutor.config import get_browser, get_cdp_url, get_headless, get_mode
from tutor.lock import ProfileLock
from tutor.platform import IS_MACOS, IS_WINDOWS
from tutor.profile_seed import lock_path as profile_lock_path
from tutor.profile_seed import prepare_work

# 反自动化指纹（通用技巧）：掩盖 webdriver / 伪装 chrome / plugins / languages
STEALTH = """() => {
  Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
  const _chrome = { runtime:{},
    loadTimes: () => ({startE:0,startL:0,endE:0,onloadT:0,pageT:0,firstPaint:0,firstContentfulPaint:0,firstMeaningfulPaint:0}),
    csi: () => ({}) };
  Object.defineProperty(window, 'chrome', {get: () => _chrome});
  const _names = ['PDF Viewer','Chrome PDF Viewer','Chromium PDF Viewer','Microsoft Edge PDF Viewer','WebKit built-in PDF'];
  const _arr = _names.map(n => ({name:n, filename:n, description:n, length:1, item:()=>null, namedItem:()=>null}));
  _arr.item = (i) => _arr[i] || null;
  _arr.namedItem = (n) => _arr.find(p => p.name === n) || null;
  Object.defineProperty(navigator, 'plugins', {get: () => _arr});
  Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh']});
}"""

# 额外启动参数（降低自动化特征）
BROWSER_ARGS = ["--disable-blink-features=AutomationControlled"]


def channel() -> str:
    """当前浏览器设置对应的 Playwright channel。"""
    b = get_browser()
    if b == "chrome":
        return "chrome"
    if b == "msedge":
        return "msedge"
    return "chromium"


class BrowserSession:
    """单例浏览器会话（复用系统浏览器 + 持久化 profile + 锁）。"""

    _instance: "BrowserSession | None" = None

    def __new__(cls) -> "BrowserSession":
        # 真单例：所有 BrowserSession() 返回同一实例，共享同一把锁。
        # 否则每次 new 都拿一把不释放的 flock，同进程连调两个 cookie API 会死锁。
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._pw = None
        self._context: BrowserContext | None = None
        self._browser = None
        self._cdp = False
        self._lock: ProfileLock | None = None
        self._initialized = True

    # -- 内部 --------------------------------------------------------

    def _launch(self, headless: bool) -> None:
        self._pw = sync_playwright().start()
        if get_mode() == "cdp" and get_cdp_url():
            # CDP 模式：连接已打开的真浏览器，复用其登录态（指纹/账号真实，风控最小）
            self._cdp = True
            self._browser = self._pw.chromium.connect_over_cdp(get_cdp_url())
            # 复用用户默认 context（含登录态）；无则新建
            self._context = (
                self._browser.contexts[0]
                if self._browser.contexts
                else self._browser.new_context()
            )
            self._context.add_init_script(STEALTH)
        else:
            # persistent 模式：自带持久化 profile（登录一次，之后复用）
            self._cdp = False
            self._context = self._pw.chromium.launch_persistent_context(
                user_data_dir=prepare_work(),
                channel=channel(),
                headless=headless,
                handle_sigint=False,
                handle_sigterm=False,
                args=BROWSER_ARGS,
            )
            self._context.add_init_script(STEALTH)

    def _alive(self) -> bool:
        try:
            return self._context is not None and self._context.is_connected()
        except Exception:  # noqa: BLE001 - 断开一律视为不可用
            return False

    def _stop(self) -> None:
        if self._cdp:
            # CDP：只断开连接，不关用户浏览器
            try:
                if self._pw is not None:
                    self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
            self._browser = None
        else:
            try:
                if self._context is not None:
                    self._context.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                if self._pw is not None:
                    self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
        self._context = None
        self._pw = None
        if self._lock is not None:
            self._lock.release()
            self._lock = None

    # -- 对外 --------------------------------------------------------

    @contextmanager
    def session(self, headless: bool | None = None) -> Iterator[BrowserContext]:
        """进入：拿锁 + 确保浏览器启动；退出：**不关**（浏览器常驻到进程结束）。

        窗口在首次建页时一次性移到屏幕外，之后不再切来切去。
        persistent 模式用 profile 锁（与登录窗口互斥）；进程结束 flock 自动释放。
        """
        if get_mode() == "cdp" and get_cdp_url():
            lock_path = str(Path(tempfile.gettempdir()) / "tutor-cdp.lock")
        else:
            lock_path = profile_lock_path()
        if self._lock is None:
            self._lock = ProfileLock(lock_path, timeout=60.0)
            self._lock.acquire()
        if not self._alive():
            mode = get_headless() if headless is None else headless
            self._launch(mode)
        yield self._context

    def stop(self) -> None:
        """显式关闭（进程退出时调用；平时不调，浏览器常驻）。"""
        self._stop()


def _notify(title: str, body: str, urgency: str = "critical") -> None:
    """桌面通知：Linux notify-send / macOS osascript / Windows PowerShell；失败静默忽略。"""
    try:
        if IS_WINDOWS:
            # PowerShell 系统托盘通知（不需要额外依赖）
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                f"$n=New-Object System.Windows.Forms.NotifyIcon; "
                f"$n.Icon=[System.Drawing.SystemIcons]::Information; "
                f"$n.Visible=$true; $n.ShowBalloonTip(5000,{title!r},{body!r},"
                "[System.Windows.Forms.ToolTipIcon]::Info)"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           check=False, timeout=5)
        elif IS_MACOS:
            # macOS 原生通知中心（osascript，零依赖）
            script = f'display notification {body} with title "aiweb2mcp" subtitle "{title}"'
            subprocess.run(["osascript", "-e", script], check=False, timeout=5)
        else:
            subprocess.run(
                ["notify-send", "-u", urgency, title, body],
                check=False, timeout=5,
            )
    except Exception:  # noqa: BLE001 - 无通知守护进程/超时忽略
        pass


def notify_captcha(platform: str) -> None:
    """检测到验证码：弹系统通知叫人处理。"""
    _notify(
        "⚠️ 需要人工验证",
        f"{platform} 出现安全验证，窗口已切到当前桌面，请完成验证。",
    )


def notify_done(platform: str, ok: bool = True) -> None:
    """任务完成/失败通知（低优先级，不打扰）。"""
    if ok:
        _notify("✅ aiweb2mcp 已回答", f"{platform} 回答完成。", urgency="low")
    else:
        _notify("❌ aiweb2mcp 调用失败", f"{platform} 调用失败。", urgency="low")


def hide_window(page) -> None:
    """把窗口**持续性**移出屏幕（一次性，进程存活期间不再恢复）。

    用 CDP setWindowBounds 改 **left 坐标**（不是 windowState=minimized）：
    实测 bring_to_front() 会把 minimized 恢复成 normal，但不会改 left；
    且 left 移出屏幕时 windowState 仍是 normal（有头真 GPU/UA 不变）。
    """
    try:
        cdp = page.context.new_cdp_session(page)
        win = cdp.send("Browser.getWindowForTarget")
        cdp.send("Browser.setWindowBounds", {
            "windowId": win["windowId"],
            "bounds": {"left": 99999, "top": 0},
        })
    except Exception:  # noqa: BLE001 - 非 CDP/失败不阻断提问
        pass






