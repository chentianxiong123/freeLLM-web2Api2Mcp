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

from core.config import DATA_DIR

_TTL = 3600.0  # 任务结果保留 1h

_DATA = DATA_DIR
_LOG_FILE = _DATA / "tasks.json"   # 任务日志（落盘，重启不丢）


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


# ---- 任务日志（管理面板：最近任务 + 错误）----
_LOG: list[dict] = []
_LOG_MAX = 10000  # 严肃日志：保留最近 10000 条（不是 100），落盘重启不丢
_LOG_LOCK = threading.Lock()


def _log_task(tid: str, platform: str, status: str,
              *, duration_ms: int = 0, consumer: str = "", model: str = "",
              error: str = "", url: str = "") -> None:
    with _LOG_LOCK:
        _LOG.insert(0, {
            "task_id": tid, "platform": platform,
            "status": status, "ts": time.time(),
            "duration_ms": duration_ms,
            "consumer": consumer,  # 下游身份（token/名字），用于区分是谁在调
            "model": model,        # 上游模式（握手时定死）
            "error": error[:200],  # 失败证据：异常类型+消息（成功为空）
            "url": url[:300],      # 失败时的页面 URL（诊断用）
        })
        del _LOG[_LOG_MAX:]
        # 上限来自设置（热生效，不用重启）
        from core.config import get_max_log
        if len(_LOG) > get_max_log():
            del _LOG[get_max_log():]


def log_task(platform: str, status: str,
             duration_ms: int = 0, consumer: str = "", model: str = "",
             error: str = "", url: str = "") -> str:
    """记一条**任务日志**（每次调用一条）。用量统计已迁到归档（core/archive.py）。

    这里只留运维事实：平台/状态/耗时/下游/模式/错误/URL。不记 token。
    """
    tid = uuid.uuid4().hex[:12]
    _log_task(tid, platform, status,
              duration_ms=duration_ms, consumer=consumer, model=model,
              error=error, url=url)
    _persist_log()
    return tid


def task_log() -> list[dict]:
    with _LOG_LOCK:
        return list(_LOG)


# 启动时加载历史日志（必须在 _LOG 定义之后）
_load_log()
