"""轮询任务：提交即返回 task_id，后台执行，客户端轮询结果。

「并发靠轮询」（用户确认）：多个消费者可同时提交任务（挂着轮询），
但**同一平台**串行（per-platform 锁），**跨平台**真并发。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from tutor.config import DATA_DIR
from tutor.scheduler import scheduler

_TTL = 3600.0  # 任务结果保留 1h

_DATA = DATA_DIR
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
    """提交一个提问任务：返回 task_id，后台执行（同平台串行）。"""
    tid = task_store.create()
    threading.Thread(
        target=_run,
        args=(tid, platform, prompt, consumer),
        daemon=True,
        name=f"task-{tid}",
    ).start()
    return tid


def _run(tid: str, platform: str, prompt: str, consumer: str) -> None:
    """后台执行：per-platform 锁（与直接 ask 同锁），结果写回 task。

    注意：**这里不要再套一层锁**——ask_llm 内部自己拿平台的锁。
    套两层不可重入锁 = 死锁（老代码就是这么写的，/api/ask/submit 从没跑通）。
    """
    task_store.update(tid, status="running")
    _log_task(tid, platform, "running")
    try:
        from tutor.ask import ask_llm

        result = ask_llm(platform, prompt, consumer=consumer)
        task_store.update(tid, status="done", result=result)
        _log_task(tid, platform, "done")
    except Exception as exc:  # noqa: BLE001 - 失败写回 task（含平台冷却）
        task_store.update(tid, status="error", error=str(exc))
        _log_task(tid, platform, "error")


def get_task(tid: str) -> dict[str, Any] | None:
    """轮询任务状态：{status: pending/running/done/error, result, error}。"""
    return task_store.get(tid)


# ---- 任务日志（管理面板：最近任务 + 错误）----
_LOG: list[dict] = []
_LOG_MAX = 10000  # 严肃日志：保留最近 10000 条（不是 100），落盘重启不丢
_LOG_LOCK = threading.Lock()


def _log_task(tid: str, platform: str, status: str,
              *, tokens_in: int = 0, tokens_out: int = 0, cached_tokens: int = 0,
              duration_ms: int = 0, consumer: str = "", model: str = "",
              thinking_tokens: int = 0, sources_count: int = 0) -> None:
    with _LOG_LOCK:
        _LOG.insert(0, {
            "task_id": tid, "platform": platform,
            "status": status, "ts": time.time(),
            "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cached_tokens": cached_tokens, "duration_ms": duration_ms,
            "consumer": consumer,  # 下游身份（token/名字），用于区分是谁在调
            "model": model,        # 上游模式（握手时定死）
            "thinking_tokens": thinking_tokens,  # 思考区（OpenAI reasoning_tokens）
            "sources_count": sources_count,      # 引用来源条数（检索注入的信号）
        })
        del _LOG[_LOG_MAX:]


# ---- token 估算系数（老分支口径，不改）----
# 中文 ~1.65 字符/token，英文 ~3.5 字符/token（Qwen tokenizer 经验值）
# token 估算系数——按「宁可高估」选公认值偏保守的一侧。
# 依据（2026-12 网上查证）：
#   DeepSeek 官方: 1 英文字符≈0.3 token, 1 汉字≈0.6 token
#   Qwen 官方:     1 token≈4 英文字符 或 1.5 汉字
#   DEV 实测:      英文 5.15 字符/token, 简中 0.99~1.40 字符/token
# 很多数据（system prompt / 工具定义 / 消息封装 / 标点合并）我们没拿到，
# 所以取「每 token 字符数偏小」的一侧 = 高估 token 数，避免账偏低。
# 凑整、进一步高估：每字符按 1 token / 0.5 token 算（比官方高 60%+）。
# 我们拿不到 system prompt / 工具定义 / 消息封装 / 标点合并等开销，宁可多算。
CN_CHARS_PER_TOKEN = 1.0    # 汉字：1 字 = 1 token（官方 0.6 → 高估 67%）
EN_CHARS_PER_TOKEN = 2.0    # 英文/标点/数字/空格：2 字 = 1 token（官方 0.25~0.3 → 高估 67%+）


def estimate_tokens(text: str) -> int:
    """估算 token 数（高估口径，宁可多算不可漏算）。

    网页版上游不回传 usage，我们只能按字符估。
    汉字 1 字=1 token、其余 2 字=1 token，比 DeepSeek/Qwen 官方值高估 60%+，
    因为 system prompt / 消息封装 / 标点合并等开销我们拿不到。
    适合看趋势和做账，不当真实额度。
    """
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    en = len(text) - cn
    return max(1, int(cn / CN_CHARS_PER_TOKEN + en / EN_CHARS_PER_TOKEN))


def log_task(platform: str, status: str,
             tokens_in: int = 0, tokens_out: int = 0, cached_tokens: int = 0,
             duration_ms: int = 0, consumer: str = "", model: str = "",
             thinking_tokens: int = 0, sources_count: int = 0) -> str:
    """记一条**用量日志**（每次调用一条，字段对齐 OpenAI usage，见 docs/token-accounting.md）。

    tokens_in = 总输入（含缓存），tokens_out = 输出（含思考区），
    cached_tokens = 前缀缓存命中，thinking_tokens = 思考区，
    sources_count = 引用来源条数（检索注入的信号）。
    不存提示词/详情文本（省空间）。
    """
    tid = uuid.uuid4().hex[:12]
    _log_task(tid, platform, status,
              tokens_in=tokens_in, tokens_out=tokens_out, cached_tokens=cached_tokens,
              duration_ms=duration_ms, consumer=consumer, model=model,
              thinking_tokens=thinking_tokens, sources_count=sources_count)
    _persist_log()
    return tid


def _empty_usage() -> dict:
    return {
        "message_count": 0,     # 消息数（每次调用 +1）
        "tokens_in": 0,         # 总输入（含缓存部分）
        "tokens_out": 0,        # 输出（结果区 + 思考区）
        "cached_tokens": 0,    # 前缀缓存命中（历史部分，上游复用）
        "thinking_tokens": 0,   # 思考区累计（OpenAI reasoning_tokens）
        "retrieved_tokens": 0,  # 检索注入累计（引用来源估算）
        "by_platform": {},
        "history": {},          # consumer:platform:model → 累积 token（与上游会话一一对应）
    }


def usage_stats() -> dict:
    """累计 token 统计（口径见 _empty_usage）；cache_hit_rate = cached / tokens_in。"""
    try:
        with _USAGE_LOCK:
            d = json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
            e = _empty_usage()
            e.update(d)   # 兼容旧文件缺字段
            e["cache_hit_rate"] = (round(e["cached_tokens"] / e["tokens_in"], 4)
                                    if e.get("tokens_in") else 0)
            return e
    except Exception:  # noqa: BLE001
        return _empty_usage()


def prune_orphan_history() -> int:
    """删掉已无任何会话绑定的 consumer 追踪（会话清空后残留）。

    usage.history 只是上游前缀缓存的追踪（per consumer:platform:model），
    不用于 token 计价；会话池清空后这些条目成孤儿，顺手清掉，
    避免「池子空了，usage 里还留着缓存追踪」的不一致感。
    """
    from tutor.sessions import pool
    alive = pool.consumers()
    try:
        with _USAGE_LOCK:
            u = json.loads(_USAGE_FILE.read_text(encoding="utf-8")) if _USAGE_FILE.exists() else None
            if u is None:
                return 0
            h = u.get("history") or {}
            dead = [k for k in h if k.split(":", 1)[0] not in alive]
            for k in dead:
                del h[k]
            if dead:
                _USAGE_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")
            return len(dead)
    except Exception:  # noqa: BLE001
        return 0


def record_call(platform: str, consumer: str, prompt: str, answer: str,
                *, ok: bool = True,
                model: str = "",
                duration_ms: int = 0,
                thinking: str = "",
                sources: list[dict] | None = None) -> None:
    """一次调用的完整记账（口径对齐 OpenAI usage，见 docs/token-accounting.md）。

      cached       = history_before（历史前缀，上游复用）
      new_input    = 提示词 + 检索注入（retrieved_tokens）
      tokens_in    = cached + new_input
      tokens_out   = 结果区 + 思考区（thinking_tokens）
      history     += new_input + tokens_out   ← 下一轮全部成为历史
    **只有真实访问上游的调用才走这里**（本项目无本地缓存，每次调用都打上游）。

    history 的键是 `consumer:platform:model`：**与上游会话一一对应**
    （一个 token 绑定一个平台+模式=一个会话），所以不会跨会话串账。
    """
    key = f"{consumer}:{platform}:{model}"
    history_before = usage_stats().get("history", {}).get(key, 0)
    # 思考区 → 输出的一部分（reasoning_tokens）
    thinking_tokens = estimate_tokens(thinking) if thinking else 0
    # 引用来源 → 输入的一部分（检索注入，不进 cached）
    retrieved_tokens = sum(
        estimate_tokens(s.get("snippet", "") or "") + estimate_tokens(s.get("title", "") or "")
        for s in (sources or [])
    )
    new_input = (estimate_tokens(prompt) if prompt else 0) + retrieved_tokens
    cached = history_before
    tokens_in = cached + new_input
    tokens_out = (estimate_tokens(answer) if answer else 0) + thinking_tokens

    try:
        _USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with _USAGE_LOCK:
            u = json.loads(_USAGE_FILE.read_text(encoding="utf-8")) if _USAGE_FILE.exists() else None
            u = _empty_usage() if u is None else {**_empty_usage(), **u}
            u["message_count"] += 1
            u["tokens_in"] += tokens_in
            u["tokens_out"] += tokens_out
            u["cached_tokens"] += cached
            u["thinking_tokens"] += thinking_tokens
            u["retrieved_tokens"] += retrieved_tokens
            per = u["by_platform"].setdefault(platform, {
                "message_count": 0, "tokens_in": 0, "tokens_out": 0,
                "cached_tokens": 0, "thinking_tokens": 0, "retrieved_tokens": 0})
            per["message_count"] += 1
            per["tokens_in"] += tokens_in
            per["tokens_out"] += tokens_out
            per["cached_tokens"] += cached
            per["thinking_tokens"] += thinking_tokens
            per["retrieved_tokens"] += retrieved_tokens
            # 本轮新增的对话内容（提示词+检索+输出）全部进 history → 下一轮是 cached
            u["history"][key] = history_before + new_input + tokens_out
            _USAGE_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001 - 统计失败不影响主流程
        pass

    # 同步写回会话池：会话自带累计 token 账 + 轮数（与会话同寿，长期持久化）
    # 首轮提问顺便生成会话标题（取问题前 20 字）
    if ok:
        try:
            from tutor.sessions import pool
            e = pool.get(consumer) or {}
            pool.bind(
                consumer, platform, model,
                cid=e.get("cid", ""), url=e.get("url", ""),
                title=e.get("title") or (prompt[:20].strip() if prompt else ""),
                usage={
                    "tokens_in": tokens_in, "tokens_out": tokens_out,
                    "cached_tokens": cached, "thinking_tokens": thinking_tokens,
                    "retrieved_tokens": retrieved_tokens, "rounds": 1,
                },
                count=False,  # 轮数/账只在这里累加（ask 路径的 bind 只写 cid/url）
            )
        except Exception:  # noqa: BLE001 - 会话账写失败不影响主流程
            pass

    log_task(platform, "done" if ok else "error",
             tokens_in=tokens_in, tokens_out=tokens_out, cached_tokens=cached,
             duration_ms=duration_ms, consumer=consumer,
             model=model,
             thinking_tokens=thinking_tokens, sources_count=len(sources or []))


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
