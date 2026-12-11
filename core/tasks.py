"""轮询任务：提交即返回 task_id，后台执行，客户端轮询结果。

「并发靠轮询」（用户确认）：多个消费者可同时提交任务（挂着轮询），
但**同一平台**串行（per-platform 锁），**跨平台**真并发。
"""

from __future__ import annotations

import json
import threading
import time
import uuid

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
              *, duration_ms: int = 0, consumer: str = "", client_name: str = "",
              model: str = "", error: str = "", url: str = "") -> None:
    with _LOG_LOCK:
        _LOG.insert(0, {
            "task_id": tid, "platform": platform,
            "status": status, "ts": time.time(),
            "duration_ms": duration_ms,
            "consumer": consumer,  # 下游身份（token/名字），用于区分是谁在调
            "client_name": client_name,  # agent 自报名（展示用；空=未自报，回退 token）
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
             duration_ms: int = 0, consumer: str = "", client_name: str = "", model: str = "",
             error: str = "", url: str = "") -> str:
    """记一条**任务日志**（每次调用一条）。用量统计已迁到归档（core/archive.py）。

    这里只留运维事实：平台/状态/耗时/下游/模式/错误/URL。不记 token。
    """
    tid = uuid.uuid4().hex[:12]
    _log_task(tid, platform, status,
              duration_ms=duration_ms, consumer=consumer, client_name=client_name,
              model=model, error=error, url=url)
    _persist_log()
    return tid


def task_log(limit: int = 0, status: str = "") -> list[dict]:
    """任务记录：最新在前；limit>0 只返回最近 N 条；status!=\"\" 只返回该状态。

    前端按页拉取 + 只看失败都在服务端过滤，不再把上万条全量下发轮询。
    """
    with _LOG_LOCK:
        rows = list(_LOG)
    if status:
        rows = [r for r in rows if r.get("status") == status]
    return rows[:limit] if limit > 0 else rows


_SORT_FIELDS = {"ts", "duration_ms"}


def query_tasks(page: int = 1, page_size: int = 50, *, status: str = "",
                platform: str = "", q: str = "", since: float = 0,
                sort: str = "ts", order: str = "desc") -> dict:
    """管理面板分页查询：筛选/搜索/排序都在服务端，返回当前页 + 总数 + 全局统计。

    - page/page_size：1 起；page_size 上限 200
    - status/platform：精确过滤（空=全部）
    - q：关键词，匹配 consumer/client_name/platform/model/error/url
    - since：只看 ts >= since 的记录（前端「时间范围」用）
    - sort=ts|duration_ms，order=asc|desc（默认最新在前）
    - stats/options 始终基于**全部日志**，不受当前筛选影响
    """
    page = max(1, int(page or 1))
    page_size = min(200, max(1, int(page_size or 50)))
    with _LOG_LOCK:
        all_rows = list(_LOG)
    total_all = len(all_rows)
    err_all = sum(1 for r in all_rows if r.get("status") == "error")
    platforms = sorted({r.get("platform", "") for r in all_rows if r.get("platform")})
    statuses = sorted({r.get("status", "") for r in all_rows if r.get("status")})

    rows = all_rows
    if status:
        rows = [r for r in rows if r.get("status") == status]
    if platform:
        rows = [r for r in rows if r.get("platform") == platform]
    if since:
        rows = [r for r in rows if float(r.get("ts") or 0) >= since]
    if q:
        needle = q.lower()
        def _hit(r: dict) -> bool:
            return needle in " ".join(str(r.get(k) or "") for k in
                                       ("consumer", "client_name", "platform", "model", "error", "url")).lower()
        rows = [r for r in rows if _hit(r)]
    field = sort if sort in _SORT_FIELDS else "ts"
    rows = sorted(rows, key=lambda r: float(r.get(field) or 0), reverse=(order != "asc"))
    total = len(rows)
    pages = max(1, (total + page_size - 1) // page_size)
    page = min(page, pages)
    start = (page - 1) * page_size
    return {
        "items": rows[start:start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
        "stats": {"total": total_all, "error": err_all, "done": total_all - err_all},
        "options": {"platforms": platforms, "statuses": statuses},
    }


# 启动时加载历史日志（必须在 _LOG 定义之后）
_load_log()
