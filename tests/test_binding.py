"""握手绑定 + 空闲调度的单元验证。

覆盖：绑定落盘持久、按 token 找、重新握手旧绑定保留、
多平台轮换、冷却排除、握手候选优先「两个服务都参与」的平台。
"""

from __future__ import annotations

import time

from tutor import binding as binding_mod
from tutor.binding import Bindings
from tutor.config import DEFAULT_SERVICES, _settings, _save_settings
from tutor.scheduler import WeightedRoundRobin, scheduler


# ---------- 绑定表 ----------
def test_bind_get_and_persist(tmp_path):
    """绑定落盘持久：重启实例（重新加载）后按 token 仍能查到。"""
    p = tmp_path / "bindings.json"
    b = Bindings(p)
    b.bind("t1", "metaso")
    assert b.get("t1") == "metaso"
    # 重新加载（模拟重启）
    b2 = Bindings(p)
    assert b2.get("t1") == "metaso"


def test_rehandshake_keeps_old(tmp_path):
    """重新握手 = 新 token 新绑定，旧 token 的绑定保留（不突然断）。"""
    p = tmp_path / "bindings.json"
    b = Bindings(p)
    b.bind("t1", "metaso")
    b.bind("t2", "doubao")          # 另一个 token（模拟重新握手）
    assert b.get("t1") == "metaso"
    assert b.get("t2") == "doubao"
    assert len(b.list()) == 2


def test_unbind_and_missing(tmp_path):
    p = tmp_path / "bindings.json"
    b = Bindings(p)
    assert b.get("nope") is None
    b.bind("t1", "metaso")
    assert b.unbind("t1") is True
    assert b.get("t1") is None
    assert b.unbind("t1") is False


def test_global_state_file_not_touched(tmp_path, monkeypatch):
    """测试不得污染真实 data/bindings.json。"""
    monkeypatch.setattr(binding_mod, "Bindings", Bindings)
    b = Bindings(tmp_path / "b.json")
    b.bind("t1", "metaso")
    import tutor.config as cfg
    real = cfg.DATA_DIR / "bindings.json"
    import json
    if real.exists():
        d = json.loads(real.read_text(encoding="utf-8"))
        assert "t1" not in d, "测试泄漏到真实数据文件"


# ---------- 空闲调度：轮换 + 冷却 ----------
def test_pick_idle_rotates():
    """两个空闲平台 → 轮换着挑（降风控）。"""
    w = WeightedRoundRobin()
    cands = {"metaso": True, "doubao": True}
    picked = {w.pick(cands) for _ in range(4)}
    assert picked == {"metaso", "doubao"}


def test_pick_idle_excludes_cooling(monkeypatch):
    """冷却中的平台不被选。"""
    monkeypatch.setattr(scheduler.cooldown, "is_cooling", lambda k: k == "metaso")
    got = scheduler.pick_idle({"metaso": True, "doubao": True})
    assert got == "doubao"


def test_pick_idle_all_cooled_returns_none(monkeypatch):
    monkeypatch.setattr(scheduler.cooldown, "is_cooling", lambda k: True)
    assert scheduler.pick_idle({"metaso": True}) is None


def test_pick_idle_empty_returns_none():
    assert scheduler.pick_idle({}) is None


# ---------- 握手候选 ----------
def test_handshake_candidates_prefers_both(monkeypatch, tmp_path):
    """优先挑搜索+研究都参与的平台；只在其中一个里的排后面。"""
    monkeypatch.setattr(binding_mod, "Bindings", Bindings)
    import tutor.binding as tb
    # 隔离：让 config 读写走临时 settings
    monkeypatch.setattr(tb, "bindings", Bindings(tmp_path / "b.json"))

    cfg = __import__("tutor.config", fromlist=["_save_settings"])
    monkeypatch.setattr(cfg, "_settings", lambda: {"services": {
        "search": {"pool": [
            {"platform": "both", "model": "m", "timeout": 90},
            {"platform": "only_search", "model": "m", "timeout": 90},
        ]},
        "research": {"pool": [
            {"platform": "both", "model": "m2", "timeout": 90},
            {"platform": "only_research", "model": "m", "timeout": 90},
        ]},
    }})
    both, rest = cfg.handshake_candidates()
    assert both == ["both"]
    assert set(rest) == {"only_search", "only_research"}
    assert list(DEFAULT_SERVICES) == ["search", "research"]