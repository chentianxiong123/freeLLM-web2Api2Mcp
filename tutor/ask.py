"""调用编排：单平台提问 / auto 自动挑平台 / 登录检测 / 状态持久化。"""

from __future__ import annotations

import json
import random
import threading
import time

from tutor.browser import BrowserSession, hide_window
from tutor.driver import LoginExpiredError
from tutor.task_gate import gate
from tutor.config import DATA_DIR, get_interval, get_provider, load_providers
from tutor.driver import WebDriver
from tutor import sessions, tasks

STATE_FILE = DATA_DIR / "state.json"

# 风控：**按平台**（不同平台 = 不同账号，风控独立）。
# 全局限速会让不同平台互相拖累（见 async_ask 同注释）。
_rate_locks: dict[str, threading.Lock] = {}
_rate_last: dict[str, float] = {}


def _rate_limit(platform: str) -> None:
    """提问前随机等待（按平台独立），保证同平台串行 + 间隔 uniform(min, max)。"""
    lo, hi = get_interval()
    lock = _rate_locks.get(platform)
    if lock is None:
        lock = _rate_locks[platform] = threading.Lock()
    with lock:
        now = time.monotonic()
        wait = random.uniform(lo, hi) - (now - _rate_last.get(platform, 0.0))
        if wait > 0:
            time.sleep(wait)
        _rate_last[platform] = time.monotonic()


def _state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 无状态文件则新建
        return {"login": {}, "enabled": {}}


def _save(s: dict) -> None:
    STATE_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def list_llms() -> list[dict]:
    """全部平台 + 登录态 + 验证态 + 启停开关 + 支持的模式。"""
    s = _state()
    out = []
    for k, p in load_providers().items():
        out.append({
            "key": k,
            "name": p.name,
            "url": p.url,
            "logged_in": bool(s["login"].get(k)),
            "enabled": bool(s["enabled"].get(k, True)),  # 默认全开
            "models": list((p.models or {}).get("list") or []),
        })
    return out


def set_enabled(platform: str, on: bool) -> dict:
    """供应商启停开关（不参与调度=关）。"""
    s = _state()
    s.setdefault("enabled", {})
    s["enabled"][platform] = bool(on)
    _save(s)
    return {"platform": platform, "enabled": bool(on)}


def _open_ready(page, provider) -> None:
    """跳转平台页并等就绪元素。"""
    page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)
    if provider.ready_selector:
        try:
            page.locator(provider.ready_selector).first.wait_for(
                state="visible", timeout=30000
            )
        except Exception:  # noqa: BLE001 - 就绪缺失不阻塞（未登录也能进登录页）
            pass


def _enabled_map() -> dict[str, bool]:
    """供应商启停：启停开关(默认开) 且 已登录 的平台参与轮换。"""
    s = _state()
    return {k: bool(s["enabled"].get(k, True) and s["login"].get(k)) for k in load_providers()}


def ask_llm(platform: str, prompt: str, conversation_id: str = "", consumer: str = "") -> dict:
    """向网页版大模型提问（同步路径）。

    - 平台由调用方指定（握手时下游已选定）；不自动换平台
    - per-platform 锁：同平台串行，跨平台并发
    - 冷却：失败平台冷却（降风控）
    返回 {"answer", "conversation_id", "platform"}。

    **没有本地缓存**：每次都真实访问上游，账 = 上游真实消耗。
    """
    if not prompt.strip():
        raise ValueError("prompt 不能为空")
    from tutor.scheduler import scheduler

    t0 = time.time()
    model = ""
    # 全局任务闸门：问答与归档/登录检测互斥（禁止两个一起用）
    gate.acquire_chat()
    try:
        with scheduler.lock(platform):  # per-platform 串行（跨平台可并发）
            try:
                _rate_limit(platform)  # 风控：随机间隔（按平台）
                provider = get_provider(platform)
                bs = BrowserSession()
                with bs.session() as ctx:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    _open_ready(page, provider)
                    # 窗口持续性移出屏幕（一次性，不切来切去）
                    hide_window(page)
                    drv = WebDriver(page, provider)
                    # 持久化池优先：命中存过 URL 则直跳（不靠模板反推）
                    entry = sessions.pool.get(consumer) or {}
                    model = entry.get("model", "")
                    cid = entry.get("cid") or conversation_id
                    if entry.get("url"):
                        drv.goto_session(entry["url"])
                    elif cid:
                        drv.resume(cid)
                    else:
                        drv.new_chat()
                    # 掉登录就明确报错，不静默等到超时
                    if not drv.check_logged_in():
                        raise LoginExpiredError(
                            f"平台 {platform} 登录态失效，请在管理台重新登录后再试")
                    drv.set_model(model)
                    drv.send(prompt)
                    answer = drv.wait_answer(prompt, timeout=90.0)
                    # 主功能只抓正文。思考区/搜索结果嗅探已移出主功能（归档功能另做）。
                    result_cid = cid or drv.current_cid()
                    result_url = page.url
                scheduler.commit(platform)
                # 写回持久化池（存真实 URL，续接直跳）
                if result_cid:
                    sessions.pool.bind(consumer, platform, model,
                                       result_cid, result_url, count=False)
                # 用量日志 + 总账（与 async 路径同一口径）
                tasks.record_call(platform, consumer, prompt, answer, ok=True,
                                  model=model,
                                  duration_ms=int((time.time() - t0) * 1000))
                return {"answer": answer, "conversation_id": result_cid,
                        "platform": platform, "model": model,
                        "thinking": thinking, "sources": sources}
            except Exception as exc:  # noqa: BLE001 - 失败冷却该平台（降风控）
                scheduler.on_error(platform)
                # 失败也算输入：上游确实被问了，输出为 0
                tasks.record_call(platform, consumer, prompt, "", ok=False,
                                  model=model,
                                  duration_ms=int((time.time() - t0) * 1000),
                                  error=f"{type(exc).__name__}: {exc}",
                                  url=page.url if 'page' in locals() and page is not None else '')
                raise

    finally:
        gate.release_chat()


def check_login(platform: str) -> dict:
    """真实检测平台登录态（打开页面看选择器命中），并持久化。

    走全局闸门（inspect 类）：与问答/归档互斥——同一个 profile 目录
    同时只能有一个 Chrome 进程（同步 BrowserSession 与 hub 的浏览器会互杀）。
    """
    provider = get_provider(platform)
    gate.acquire_inspect()
    try:
        return _check_login_locked(platform, provider)
    finally:
        gate.release_inspect()


def _check_login_locked(platform: str, provider) -> dict:
    bs = BrowserSession()
    with bs.session() as ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        _open_ready(page, provider)
        page.wait_for_timeout(2000)
        d = WebDriver(page, provider)
        logged = d.check_logged_in()
    s = _state()
    s["login"][platform] = logged
    _save(s)
    return {"key": platform, "logged_in": logged, "name": provider.name}


def check_all() -> list[dict]:
    """全自动健康检查：连 CDP/持久化浏览器，遍历所有平台检测登录态。

    返回 [{key, name, url, logged_in, error?}]，供一键巡检/启动自动报告。
    """
    results = []
    for key, p in load_providers().items():
        try:
            r = check_login(key)
            results.append({
                "key": key, "name": p.name, "url": p.url,
                "logged_in": bool(r.get("logged_in")),
            })
        except Exception as exc:  # noqa: BLE001 - 单平台失败不中断巡检
            results.append({
                "key": key, "name": p.name, "url": p.url,
                "logged_in": False, "error": str(exc)[:120],
            })
    return results
