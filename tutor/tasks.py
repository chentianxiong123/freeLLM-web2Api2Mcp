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
              input_chars: int = 0, output_chars: int = 0, output_tokens_est: int = 0,
              consumer: str = "") -> None:
    with _LOG_LOCK:
        _LOG.insert(0, {
            "task_id": tid, "platform": platform, "prompt": prompt[:120],
            "status": status, "detail": detail[:200], "ts": time.time(),
            "input_chars": input_chars, "output_chars": output_chars,
            "output_tokens_est": output_tokens_est,
            "consumer": consumer,  # 下游身份（token/名字），用于区分是谁在调
        })
        del _LOG[_LOG_MAX:]


# ---- token 估算系数（老分支口径，不改）----
# 中文 ~1.65 字符/token，英文 ~3.5 字符/token（Qwen tokenizer 经验值）
CN_CHARS_PER_TOKEN = 1.65
EN_CHARS_PER_TOKEN = 3.5


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数（老分支口径：中文 1.65 字符/token，英文 3.5 字符/token）。

    秘塔不返回 usage，我们只能自己估。适合看趋势，不当真实额度。
    """
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    en = len(text) - cn
    return max(1, int(cn / CN_CHARS_PER_TOKEN + en / EN_CHARS_PER_TOKEN))


def cn_ratio(text: str) -> float:
    """中文字符占比。输入侧（会话历史）没有文本，用本轮 prompt 的比例近似。"""
    if not text:
        return 1.0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    return cn / len(text)


def chars_to_tokens(chars: int, cr: float) -> int:
    """字符数 → token（按中英比例加权，系数同 estimate_tokens）。"""
    if not chars:
        return 0
    cn = chars * cr
    en = chars - cn
    return max(0, int(cn / CN_CHARS_PER_TOKEN + en / EN_CHARS_PER_TOKEN))


def log_task(platform: str, prompt: str, status: str, detail: str = "",
             input_chars: int = 0, output_chars: int = 0, consumer: str = "") -> str:
    """公开入口：记一次任务日志（**只管日志，不改用量**，用量由 usage_add 单独调）。

    input_chars 是本轮上下文长度（会话历史 + 新问题）；output_chars 是本轮答案长度。
    """
    tid = uuid.uuid4().hex[:12]
    out_tok = estimate_tokens(detail) if output_chars else 0
    _log_task(tid, platform, prompt, status, detail, input_chars, output_chars, out_tok,
              consumer)
    _persist_log()
    return tid


def usage_history(consumer: str, platform: str) -> int:
    """该会话**真实累积**的秘塔历史长度（字符），供算本轮上下文。"""
    return usage_stats().get("history", {}).get(f"{consumer}:{platform}", 0)


def _empty_usage() -> dict:
    return {
        "message_count": 0,     # 消息数（每次调用 +1）
        "prompt_tokens": 0,      # 总输入（历史 + 本轮新问题）
        "cached_tokens": 0,     # 前缀缓存命中（历史部分，上游复用）
        "completion_tokens": 0,  # 输出
        "total_tokens": 0,
        "by_platform": {},
        "history": {},          # consumer:platform → 真实秘塔历史字符数
    }


def usage_stats() -> dict:
    """累计 token 统计（口径见 _empty_usage）。"""
    try:
        with _USAGE_LOCK:
            d = json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
            e = _empty_usage()
            e.update(d)   # 兼容旧文件缺字段
            return e
    except Exception:  # noqa: BLE001
        return _empty_usage()


def usage_add(platform: str, consumer: str, prompt_text: str, answer_text: str,
              is_real: bool = True) -> None:
    """按老分支公式累加一次调用的 token 统计（落盘）。

    口径（跟老分支一致，不自己造）：
    - prompt_tokens     = 完整上下文（会话历史 + 本轮新问题）
    - cached_tokens     = prompt_tokens − 本轮新问题（前缀缓存命中，**上游**做的，我们只记）
    - completion_tokens = 本轮答案按实际文本估
    - total_tokens      = prompt + completion
    is_real=False（我方缓存命中、没访问上游）：仍统计等效规模，但 history 不增长
    （上游会话确实没变长）。
    """
    try:
        _USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _USAGE_LOCK:
            u = json.loads(_USAGE_FILE.read_text(encoding="utf-8")) if _USAGE_FILE.exists() else None
            u = _empty_usage() if u is None else {**_empty_usage(), **u}

            key = f"{consumer}:{platform}"
            history_before = u["history"].get(key, 0)
            cr = cn_ratio(prompt_text)

            # 完整上下文 = 历史 + 本轮新问题
            prompt_tokens = chars_to_tokens(history_before + len(prompt_text), cr)
            new_input = chars_to_tokens(len(prompt_text), cr)
            cached = max(0, prompt_tokens - new_input)
            completion = estimate_tokens(answer_text) if answer_text else 0
            total = prompt_tokens + completion

            u["message_count"] += 1
            u["prompt_tokens"] += prompt_tokens
            u["cached_tokens"] += cached
            u["completion_tokens"] += completion
            u["total_tokens"] += total

            per = u["by_platform"].setdefault(platform, {
                "message_count": 0, "prompt_tokens": 0, "cached_tokens": 0,
                "completion_tokens": 0, "total_tokens": 0})
            per["message_count"] += 1
            per["prompt_tokens"] += prompt_tokens
            per["cached_tokens"] += cached
            per["completion_tokens"] += completion
            per["total_tokens"] += total

            if is_real:
                u["history"][key] = history_before + len(prompt_text) + len(answer_text)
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
