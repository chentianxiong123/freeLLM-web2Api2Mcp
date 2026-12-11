"""async 主流程：BrowserHub + AsyncWebDriver + 平台锁（同域名排队）。

（同步 ask_llm 已删除；本模块是唯一的提问路径。）
- 用常驻浏览器 Hub（单浏览器多 page）
- 平台锁（per-platform，同域名严禁并发，跨域名真并发）
- 全程 async（Playwright async，支持跨平台并发）
"""

from __future__ import annotations

import asyncio
import random
import time

from core import sessions, sysapi
from core import tasks
from core.driver import LoginExpiredError, SessionLostError
from core.drivers import get_driver
from core.config import get_headless, get_interval, get_provider
from core.hub import BrowserHub
from core.scheduler import scheduler
from core.task_gate import gate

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


async def ask_llm_async(platform: str, prompt: str, consumer: str = "", model: str = "", options: dict | None = None, timeout: float = 90.0) -> dict:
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

    # 全局任务闸门：问答与归档/登录检测互斥（禁止两个一起用）
    gate.acquire_chat()
    try:
        page = None
        async with hub.lock(platform):
            try:
                await _rate_limit_async(platform)
                provider = get_provider(platform)
                page = await hub.ensure_page(platform)

                drv = get_driver(platform)(page, provider, headless=get_headless())
                # 持久化池：token → (平台, 模式, 会话)
                entry = sessions.pool.get(consumer) or {}
                client_name = entry.get("client_name", "")  # 握手自报名（任务记录展示用）
                if entry:
                    sessions.pool.touch(consumer)  # 每次使用刷新 last_used（list_tokens 排序依赖）
                cid = entry.get("cid") or ""
                if entry.get("url"):
                    await drv.goto_session(entry["url"])
                elif cid:
                    await drv.resume(cid)
                else:
                    await _open_ready_async(page, provider)
                    await drv.new_chat()
                # 会话失效检测：导航到旧会话后，若消息区没渲染出历史内容，
                # 说明该 web 会话被用户删了/过期 —— 明确报错，不静默 new_chat 丢上下文
                if (entry.get("url") or cid) and not await drv.session_alive():
                    sessions.pool.delete(consumer)
                    raise SessionLostError(
                        f"token 绑定的上游会话已失效（被删/过期），已自动解绑。"
                        f"请重新握手拿新 token。")

                # 提问前检查登录态：掉登录就明确报错，不静默等到超时
                if not await drv.check_logged_in():
                    raise LoginExpiredError(
                        f"平台 {platform} 登录态失效（页面没有登录标志/出现登录入口），"
                        f"请在管理台重新登录后再试")

                # 模型/选项都是**会话属性**：新建会话才设置（页面有模型切换 tab）；
                # 续接时用会话已有的模型/开关，不重设（会话页无模型 tab，重设会
                # SELECTOR_MISS 误报）。set_model 收 None = 跳过。
                is_new = not entry.get("url") and not cid
                await drv.set_model(model if is_new else None)
                await drv.set_options(options if is_new else None)
                # 窗口在 hub 建页时已一次性移到屏幕外，这里不再切来切去
                await drv.send(prompt)
                answer = await drv.wait_answer(prompt, timeout=timeout)
                # 主功能只抓正文。思考区/搜索结果嗅探已移出主功能（归档功能另做，
                # 一个 session 一个 session 从头抓到尾，连带搜索记录）。
                result_cid = cid or await drv.current_cid()
                # session_by_url=False 的平台（商汤）URL 无会话 id，不存 url，
                # 让主流程走 resume(cid) 按会话标识续接
                result_url = page.url if drv.session_by_url else ""

                scheduler.commit(platform)
                if result_cid:
                    # 平台/模式保持握手时的绑定（传空 = 不改）
                    sessions.pool.bind(consumer, platform, model,
                                       result_cid, result_url, count=False)
                sysapi.notify(platform, True)
                # 任务日志（轻量运维事实，不记 token；用量统计在归档时做）
                tasks.log_task(platform, "done",
                               duration_ms=int((time.time() - t0) * 1000),
                               consumer=consumer, client_name=client_name, model=model)
                return {"answer": answer, "conversation_id": result_cid,
                        "platform": platform, "model": model}
            except Exception as exc:  # noqa: BLE001 - 失败冷却该平台
                scheduler.on_error(platform)
                sysapi.notify(platform, False)
                # 环境修复（非兜底）：本次照常报错，但把 page 标记不健康，
                # 下次请求前重建——不让下一次复用可能僵死的 page。
                hub.mark_unhealthy(platform)
                # 失败也记一条任务日志（不记 token）
                tasks.log_task(platform, "error",
                               duration_ms=int((time.time() - t0) * 1000),
                               consumer=consumer, client_name=client_name, model=model,
                               error=f"{type(exc).__name__}: {exc}",
                               url=getattr(page, 'url', '') if page is not None else '')
                raise
    finally:
        gate.release_chat()

