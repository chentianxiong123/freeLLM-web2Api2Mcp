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
from tutor.async_driver import AsyncWebDriver
from tutor.config import get_interval, get_provider, load_providers
from tutor.hub import BrowserHub
from tutor.scheduler import scheduler

_rate_lock = asyncio.Lock()
_last_call: list[float] = [0.0]


async def _rate_limit_async() -> None:
    """提问前随机间隔（async 版）。"""
    lo, hi = get_interval()
    async with _rate_lock:
        now = time.monotonic()
        wait = random.uniform(lo, hi) - (now - _last_call[0])
        if wait > 0:
            await asyncio.sleep(wait)
        _last_call[0] = time.monotonic()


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


def _enabled_map() -> dict[str, bool]:
    """enabled 开关（与 hub 一致：默认关）且已登录，才参与轮换。"""
    from tutor.hub import _state as hub_state

    s = hub_state()
    return {k: bool(s.get("enabled", {}).get(k, False) and s.get("login", {}).get(k))
            for k in load_providers()}


async def ask_llm_async(platform: str, prompt: str, consumer: str = "", model: str = "", timeout: float = 90.0) -> dict:
    """向网页版大模型提问（async，平台锁串行，跨平台可并发）。

    consumer 为下游身份（token 派生），绑定持久会话。
    model 为平台模型/模式（如秘塔 简洁/深入/深度研究），可空=平台默认。
    timeout 为等待答案秒数（心智级：search 短 / research 长）。
    返回 {"answer", "conversation_id", "platform", "cached"}。
    """
    if not prompt.strip():
        raise ValueError("prompt 不能为空")

    d = scheduler.route(consumer, platform, prompt,
                        enabled=_enabled_map(), weights={})
    if d.cached:
        # 我方缓存命中：没访问上游。仍统计等效规模（客观），但 history 不增长
        # （上游会话确实没变长），下次真问时 cached_tokens 不会虚高。
        tasks.log_task(d.platform, prompt, "done", "缓存命中", consumer=consumer)
        tasks.usage_add(d.platform, consumer, prompt, d.answer, is_real=False)
        return {"answer": d.answer, "conversation_id": d.conversation_id,
                "platform": d.platform, "cached": True}
        return {"answer": d.answer, "conversation_id": d.conversation_id,
                "platform": d.platform, "cached": True}

    platform = d.platform
    cid = d.conversation_id or ""
    hub = BrowserHub.instance()
    await hub.start()

    # 平台锁：同域名严禁并发，跨域名不互斥
    async with hub.lock(platform):
        try:
            await _rate_limit_async()
            provider = get_provider(platform)
            page = await hub.ensure_page(platform)

            drv = AsyncWebDriver(page, provider)
            # 持久化池优先：命中存过 URL 则直跳（不靠模板反推）
            entry = sessions.pool.get(consumer, platform)
            if entry and entry.get("url"):
                await drv.goto_session(entry["url"])
            elif cid:
                await drv.resume(cid)
            else:
                await _open_ready_async(page, provider)
                await drv.new_chat()

            await drv.set_model(model)
            await drv.send(prompt)
            answer = await drv.wait_answer(prompt, timeout=timeout)
            result_cid = cid or await drv.current_cid()
            result_url = page.url

            scheduler.commit(consumer, platform, prompt, result_cid, answer)
            if result_cid:
                sessions.pool.bind(consumer, platform, result_cid, result_url)
            sysapi.notify(platform, True)
            # 日志 + 统计（按老分支口径：prompt=历史+新问题，cached=历史部分）
            tasks.log_task(platform, prompt, "done", answer,
                           input_chars=tasks.usage_history(consumer, platform) + len(prompt),
                           output_chars=len(answer), consumer=consumer)
            tasks.usage_add(platform, consumer, prompt, answer, is_real=True)
            return {"answer": answer, "conversation_id": result_cid,
                    "platform": platform, "cached": False}
        except Exception as exc:  # noqa: BLE001 - 失败冷却该平台
            scheduler.on_error(platform)
            sysapi.notify(platform, False)
            tasks.log_task(platform, prompt, "error", str(exc), consumer=consumer)
            # 失败也算输入：上游确实被问了（秘塔已算过），输出为 0
            tasks.usage_add(platform, consumer, prompt, "", is_real=True)
            raise
