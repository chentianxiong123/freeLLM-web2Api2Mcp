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


_SORT_FIELDS = {"ts", "duration_ms"}


def _apply_filters(rows: list[dict], *, status: str = "", platform: str = "", q: str = "",
                   since: float = 0, until: float = 0, client_name: str = "",
                   consumer: str = "", model: str = "", min_duration_ms: int = 0) -> list[dict]:
    """统一筛选口径（分页查询、清理预览、导出共用，避免三处条件不一致）。"""
    out = rows
    if status:
        out = [r for r in out if r.get("status") == status]
    if platform:
        out = [r for r in out if r.get("platform") == platform]
    if client_name:
        out = [r for r in out if r.get("client_name") == client_name]
    if consumer:
        out = [r for r in out if r.get("consumer") == consumer]
    if model:
        out = [r for r in out if r.get("model") == model]
    if since:
        out = [r for r in out if float(r.get("ts") or 0) >= since]
    if until:
        out = [r for r in out if float(r.get("ts") or 0) <= until]
    if min_duration_ms:
        out = [r for r in out if int(r.get("duration_ms") or 0) >= min_duration_ms]
    if q:
        needle = q.lower()
        def _hit(r: dict) -> bool:
            return needle in " ".join(str(r.get(k) or "") for k in
                                       ("consumer", "client_name", "platform", "model", "error", "url")).lower()
        out = [r for r in out if _hit(r)]
    return out


def _filter_stats(rows: list[dict]) -> dict:
    total = len(rows)
    err = sum(1 for r in rows if r.get("status") == "error")
    durations = [int(r.get("duration_ms") or 0) for r in rows]
    return {
        "total": total,
        "error": err,
        "done": total - err,
        "avg_duration_ms": round(sum(durations) / total) if total else 0,
        "max_duration_ms": max(durations) if durations else 0,
    }


def query_tasks(page: int = 1, page_size: int = 50, *, status: str = "",
                platform: str = "", q: str = "", since: float = 0, until: float = 0,
                client_name: str = "", consumer: str = "", model: str = "",
                min_duration_ms: int = 0,
                sort: str = "ts", order: str = "desc") -> dict:
    """管理面板分页查询：筛选/搜索/排序都在服务端，返回当前页 + 总数 + 全局统计。

    - page/page_size：1 起；page_size 上限 200
    - status/platform：精确过滤（空=全部）
    - q：关键词，匹配 consumer/client_name/platform/model/error/url
    - since/until：时间区间（含端点）；client_name/consumer/model：精确过滤
    - min_duration_ms：最小耗时（毫秒）
    - sort=ts|duration_ms，order=asc|desc（默认最新在前）
    - stats 是全部日志统计（不受筛选影响）；filtered_stats 是筛选后统计
    - options.models/client_names/consumers 供前端下拉（基于全量、去重排序）
    """
    page = max(1, int(page or 1))
    page_size = min(200, max(1, int(page_size or 50)))
    with _LOG_LOCK:
        all_rows = list(_LOG)
    total_all = len(all_rows)
    err_all = sum(1 for r in all_rows if r.get("status") == "error")
    platforms = sorted({r.get("platform", "") for r in all_rows if r.get("platform")})
    statuses = sorted({r.get("status", "") for r in all_rows if r.get("status")})
    models = sorted({r.get("model", "") for r in all_rows if r.get("model")})
    client_names = sorted({r.get("client_name", "") for r in all_rows if r.get("client_name")})
    consumers = sorted({r.get("consumer", "") for r in all_rows if r.get("consumer")})

    rows = _apply_filters(all_rows, status=status, platform=platform, q=q, since=since,
                          until=until, client_name=client_name, consumer=consumer,
                          model=model, min_duration_ms=min_duration_ms)
    filtered_stats = _filter_stats(rows)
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
        "filtered_stats": filtered_stats,
        "options": {
            "platforms": platforms, "statuses": statuses, "models": models,
            "client_names": client_names, "consumers": consumers,
        },
    }


def export_tasks(**filters) -> list[dict]:
    """按与列表相同的筛选导出全部命中记录（最新在前）。"""
    with _LOG_LOCK:
        rows = list(_LOG)
    return _apply_filters(rows, **filters)


def clear_tasks(*, mode: str = "all", before: float = 0, confirm: str = "",
                **filters) -> dict:
    """清理任务记录（落盘前先预览命中数，前端二次确认后调用）。

    mode:
      - all：清空全部（confirm 必须为 "CLEAR"）
      - filtered：删除当前筛选命中的记录（filters 同 query_tasks 的筛选参数）
      - before：删除 ts < before 的记录（按日期批量清理；before 必填）
    返回 {deleted, remaining}。
    """
    if mode == "all" and confirm != "CLEAR":
        raise ValueError('清空全部需要 confirm="CLEAR"')
    if mode == "before" and not before:
        raise ValueError("按日期清理需要 before 时间戳")
    if mode not in {"all", "filtered", "before"}:
        raise ValueError(f"未知清理模式: {mode}")
    with _LOG_LOCK:
        if mode == "all":
            deleted = len(_LOG)
            _LOG.clear()
        elif mode == "before":
            keep = [r for r in _LOG if float(r.get("ts") or 0) >= before]
            deleted = len(_LOG) - len(keep)
            _LOG[:] = keep
        else:
            hit_ids = {r.get("task_id") for r in _apply_filters(list(_LOG), **filters)}
            keep = [r for r in _LOG if r.get("task_id") not in hit_ids]
            deleted = len(_LOG) - len(keep)
            _LOG[:] = keep
        remaining = len(_LOG)
    _persist_log()
    return {"deleted": deleted, "remaining": remaining}


def preview_clear(*, mode: str = "all", before: float = 0, **filters) -> dict:
    """清理预览：返回将删除的条数（前端确认弹窗展示）。"""
    with _LOG_LOCK:
        rows = list(_LOG)
    if mode == "all":
        hit = len(rows)
    elif mode == "before":
        hit = sum(1 for r in rows if float(r.get("ts") or 0) < before) if before else 0
    elif mode == "filtered":
        hit = len(_apply_filters(rows, **filters))
    else:
        raise ValueError(f"未知清理模式: {mode}")
    return {"matched": hit, "total": len(rows)}


# 启动时加载历史日志（必须在 _LOG 定义之后）
_load_log()
