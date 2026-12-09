"""平台启停开关 + 登录态/模式列表（供管理台展示与调度过滤）。"""

from __future__ import annotations

import json

from core.config import DATA_DIR, load_providers

STATE_FILE = DATA_DIR / "state.json"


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


def _enabled_map() -> dict[str, bool]:
    """供应商启停：启停开关(默认开) 且 已登录 的平台参与轮换。"""
    s = _state()
    return {k: bool(s["enabled"].get(k, True) and s["login"].get(k)) for k in load_providers()}
