"""async 主流程：BrowserHub + AsyncWebDriver + 平台锁（同域名排队）。

与 ask.py 的 ask_llm 同逻辑，但：
- 用常驻浏览器 Hub（单浏览器多 page）
- 平台锁（per-platform，同域名严禁并发，跨域名真并发）
- 全程 async（Playwright async，支持跨平台并发）
"""

from __future__ import annotations

import asyncio
import random
import time

from tutor import sessions, sysapi
from tutor import tasks
from tutor.async_driver import LoginExpiredError
from tutor.drivers import get_driver
from tutor.config import get_headless, get_interval, get_provider
from tutor.hub import BrowserHub
from tutor.scheduler import scheduler

# 限速：**按平台**（不同平台 = 不同账号，风控独立）。
# 全局限速会让不同平台互相拖累：A 睡限速时 B 拿不到锁，
# 而且 B 的等待量按 A 的上次调用算 → 两平台启动被拉开 2 倍间隔。
_rate_locks: dict[str, asyncio.Lock] = {}
_rate_last: dict[str, float] = {}


async def _rate_limit_async(platform: str) -> None:
    """提问前的随机间隔（async 版，按平台独立）。"""
    lo, hi = get_interval()
    lock = _rate_locks.get(platform)
    if lock is None:
        lock = _rate_locks[platform] = asyncio.Lock()
    async with lock:
        now = time.monotonic()
        wait = random.uniform(lo, hi) - (now - _rate_last.get(platform, 0.0))
        if wait > 0:
            await asyncio.sleep(wait)
        _rate_last[platform] = time.monotonic()




async def _open_ready_async(page, provider) -> None:
    """跳转平台页并等就绪元素（async）。"""
    await page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)
    if provider.ready_selector:
        try:
            await page.locator(provider.ready_selector).first.wait_for(
                state="visible", timeout=30000
            )
        except Exception:  # noqa: BLE001 - 就绪缺失不阻塞
            pass


async def ask_llm_async(platform: str, prompt: str, consumer: str = "", model: str = "", timeout: float = 90.0) -> dict:
    """向网页版大模型提问（async，平台锁串行，跨平台可并发）。

    consumer 为下游身份（token），绑定持久会话：一个 token = 一个上游会话。
    model 为平台模型/模式（如秘塔 简洁/深入），握手时定死。
    返回 {"answer", "conversation_id", "platform"}。

    **没有本地缓存**：每次都真实访问上游，账 = 上游真实消耗。
    """
    if not prompt.strip():
        raise ValueError("prompt 不能为空")
    if not consumer:
        raise ValueError("consumer（token）不能为空")

    t0 = time.time()
    hub = BrowserHub.instance()
    await hub.start()

    # 平台锁：同域名严禁并发，跨域名不互斥
    page = None
    async with hub.lock(platform):
        try:
            await _rate_limit_async(platform)
            provider = get_provider(platform)
            page = await hub.ensure_page(platform)

            drv = get_driver(platform)(page, provider, headless=get_headless())
            # 持久化池：token → (平台, 模式, 会话)
            entry = sessions.pool.get(consumer) or {}
            cid = entry.get("cid") or ""
            if entry.get("url"):
                await drv.goto_session(entry["url"])
            elif cid:
                await drv.resume(cid)
            else:
                await _open_ready_async(page, provider)
                await drv.new_chat()

            # 提问前检查登录态：掉登录就明确报错，不静默等到超时
            if not await drv.check_logged_in():
                raise LoginExpiredError(
                    f"平台 {platform} 登录态失效（页面没有登录标志/出现登录入口），"
                    f"请在管理台重新登录后再试")

            await drv.set_model(model)
            # 窗口在 hub 建页时已一次性移到屏幕外，这里不再切来切去
            await drv.send(prompt)
            answer = await drv.wait_answer(prompt, timeout=timeout)
            # 思考区（输出的一部分）+ 引用来源（输入的一部分）
            # 功能开关：关掉就不抓（省 token/时间），账上相应字段为 0
            from tutor.config import get_flags
            flags = get_flags()
            thinking = await drv.get_thinking() if flags["feature_thinking"] else ""
            sources = await drv.get_sources() if flags["feature_sources"] else []
            result_cid = cid or await drv.current_cid()
            result_url = page.url

            scheduler.commit(platform)
            if result_cid:
                # 平台/模式保持握手时的绑定（传空 = 不改）
                sessions.pool.bind(consumer, platform, model,
                                   result_cid, result_url, count=False)
            sysapi.notify(platform, True)
            # 一条用量日志 + 总账（cached = 历史部分，前缀缓存是上游做的）
            tasks.record_call(platform, consumer, prompt, answer, ok=True,
                              model=model,
                              duration_ms=int((time.time() - t0) * 1000),
                              thinking=thinking, sources=sources)
            return {"answer": answer, "conversation_id": result_cid,
                    "platform": platform, "model": model,
                    "thinking": thinking, "sources": sources}
        except Exception as exc:  # noqa: BLE001 - 失败冷却该平台
            scheduler.on_error(platform)
            sysapi.notify(platform, False)
            # 环境修复（非兜底）：本次照常报错，但把 page 标记不健康，
            # 下次请求前重建——不让下一次复用可能僵死的 page。
            hub.mark_unhealthy(platform)
            # 失败也算输入：上游确实被问了，输出为 0
            tasks.record_call(platform, consumer, prompt, "", ok=False,
                              model=model,
                              duration_ms=int((time.time() - t0) * 1000),
                              error=f"{type(exc).__name__}: {exc}",
                              url=getattr(page, 'url', '') if page is not None else '')
            raise
