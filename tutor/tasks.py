"""轮询任务：提交即返回 task_id，后台串行执行，客户端轮询结果。

「并发靠轮询」（用户确认）：多个消费者可同时提交任务（挂着轮询），
但服务端严格串行（scheduler.queue，一次一个）——体验并发，实际串行。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from tutor.scheduler import scheduler

_TTL = 3600.0  # 任务结果保留 1h

_DATA = Path(__file__).resolve().parent.parent / "data"
_LOG_FILE = _DATA / "tasks.json"   # 任务日志（落盘，重启不丢）
_USAGE_FILE = _DATA / "usage.json"  # 累计用量（字符数 + token 估算）
_USAGE_LOCK = threading.Lock()


def _persist_log() -> None:
    """日志落盘（重启不丢）。"""
    try:
        _LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        _LOG_FILE.write_text(json.dumps(_LOG, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001 - 落盘失败不影响主流程
        pass


def _load_log() -> None:
    """启动时从盘加载历史日志（内存为空时）。"""
    try:
        if _LOG_FILE.exists():
            with _LOG_LOCK:
                if not _LOG:
                    _LOG[:0] = json.loads(_LOG_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass


class TaskStore:
    """task_id → {status, result, error, ts}，TTL 回收。"""

    def __init__(self, ttl: float = _TTL) -> None:
        self._ttl = ttl
        self._tasks: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        tid = uuid.uuid4().hex[:16]
        with self._lock:
            self._tasks[tid] = {"status": "pending", "result": None, "error": "", "ts": time.time()}
            if len(self._tasks) > 4096:
                self._gc()
        return tid

    def update(self, tid: str, **kw: Any) -> None:
        with self._lock:
            task = self._tasks.get(tid)
            if task is not None:
                task.update(kw)
                task["ts"] = time.time()

    def get(self, tid: str) -> dict[str, Any] | None:
        with self._lock:
            task = self._tasks.get(tid)
            if task is None:
                return None
            if time.time() - task["ts"] > self._ttl:
                del self._tasks[tid]
                return None
            return {k: v for k, v in task.items() if k != "ts"}

    def _gc(self) -> None:
        now = time.time()
        expired = [k for k, t in self._tasks.items() if now - t["ts"] > self._ttl]
        for k in expired:
            del self._tasks[k]


task_store = TaskStore()


def submit(platform: str, prompt: str, consumer: str = "") -> str:
    """提交一个提问任务：返回 task_id，后台串行执行。"""
    tid = task_store.create()
    threading.Thread(
        target=_run,
        args=(tid, platform, prompt, consumer),
        daemon=True,
        name=f"task-{tid}",
    ).start()
    return tid


def _run(tid: str, platform: str, prompt: str, consumer: str) -> None:
    """后台执行：严格串行（scheduler.queue），结果写回 task。"""
    task_store.update(tid, status="running")
    _log_task(tid, platform, prompt, "running")
    try:
        from tutor.ask import ask_llm

        with scheduler.queue:  # 严格串行（绝不并发，与直接 ask 同锁）
            result = ask_llm(platform, prompt, consumer=consumer)
        task_store.update(tid, status="done", result=result)
        _log_task(tid, platform, prompt, "done",
                  f"{result.get('platform','')} 完成, 长度{len(result.get('answer',''))}")
    except Exception as exc:  # noqa: BLE001 - 失败写回 task（含平台冷却）
        task_store.update(tid, status="error", error=str(exc))
        _log_task(tid, platform, prompt, "error", str(exc))


def get_task(tid: str) -> dict[str, Any] | None:
    """轮询任务状态：{status: pending/running/done/error, result, error}。"""
    return task_store.get(tid)


# ---- 任务日志（管理面板：最近任务 + 错误）----
_LOG: list[dict] = []
_LOG_MAX = 100
_LOG_LOCK = threading.Lock()


def _log_task(tid: str, platform: str, prompt: str, status: str, detail: str = "",
              chars: int = 0, tokens_est: int = 0) -> None:
    with _LOG_LOCK:
        _LOG.insert(0, {
            "task_id": tid, "platform": platform, "prompt": prompt[:120],
            "status": status, "detail": detail[:200], "ts": time.time(),
            "chars": chars, "tokens_est": tokens_est,
        })
        del _LOG[_LOG_MAX:]


def estimate_tokens(text: str) -> int:
    """按字符数**粗估** token 数（不是计量）。

    我们是浏览器自动化，上游 Web 页面不返回 usage（不像 OpenAI API）。
    这里按经验分词率估：中文约 0.7 token/字符，英文/其他约 0.28 token/字符。
    不同模型分词差异大，**只适合看趋势，不当真实额度**。
    """
    zh = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - zh
    return int(zh * 0.7 + other * 0.28)


def log_task(platform: str, prompt: str, status: str, detail: str = "",
             chars: int = 0) -> str:
    """公开入口：记一次任务（MCP 调用用这个，不用建 task_id）。

    tokens 按字符数估算；chars 是真实长度。同时累加到用量统计（落盘）。
    """
    tid = uuid.uuid4().hex[:12]
    tokens_est = estimate_tokens(detail) if chars else 0
    _log_task(tid, platform, prompt, status, detail, chars, tokens_est)
    _persist_log()
    if chars:
        usage_add(platform, chars, tokens_est)
    return tid


def usage_stats() -> dict:
    """累计用量（按平台 + 总账）。"""
    try:
        with _USAGE_LOCK:
            return json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"calls": 0, "chars": 0, "tokens_est": 0, "by_platform": {}}


def usage_add(platform: str, chars: int, tokens_est: int) -> None:
    """累加一次调用的用量（落盘）。"""
    try:
        _USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _USAGE_LOCK:
            u = json.loads(_USAGE_FILE.read_text(encoding="utf-8")) if _USAGE_FILE.exists() else {
                "calls": 0, "chars": 0, "tokens_est": 0, "by_platform": {}
            }
            u["calls"] += 1
            u["chars"] += chars
            u["tokens_est"] += tokens_est
            per = u["by_platform"].setdefault(platform, {"calls": 0, "chars": 0, "tokens_est": 0})
            per["calls"] += 1
            per["chars"] += chars
            per["tokens_est"] += tokens_est
            _USAGE_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 - 统计失败不影响主流程
        pass


def task_log() -> list[dict]:
    with _LOG_LOCK:
        return list(_LOG)


def task_log_clear() -> int:
    with _LOG_LOCK:
        n = len(_LOG)
        _LOG.clear()
        return n


# 启动时加载历史日志（必须在 _LOG 定义之后）
_load_log()
