"""握手绑定（落在会话池里）+ 空闲调度的单元验证。

覆盖：平台绑定落盘持久、按 token 找、reserve 不覆盖已有会话、
重新握手旧绑定保留、多平台轮换、冷却排除、握手候选优先「两个服务都参与」的平台。
"""

from __future__ import annotations

from tutor import sessions as sessions_mod
from tutor.scheduler import WeightedRoundRobin, scheduler


# ---------- 握手绑定（就在会话池里）----------
def test_reserve_and_platform_of(tmp_path):
    """预留后按 token 就能找到平台。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.reserve_platform("t1", "metaso")
    assert p.platform_of("t1") == "metaso"
    # 两个服务槽都预留了同一个平台（搜索/研究各开各的会话）
    assert p.get("t1", "search")["platform"] == "metaso"
    assert p.get("t1", "research")["platform"] == "metaso"


def test_reserve_persists(tmp_path):
    """绑定落盘持久：重新加载（模拟重启）后按 token 仍能查到。"""
    f = tmp_path / "sessions.json"
    sessions_mod.SessionPool(f).reserve_platform("t1", "metaso")
    assert sessions_mod.SessionPool(f).platform_of("t1") == "metaso"


def test_rereserve_updates_platform_keeps_session(tmp_path):
    """重复 reserve（重绑）：platform 更新，但已有会话（cid/url）保留。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "search", "cid-old", "https://x/1", platform="metaso")
    p.reserve("t1", "search", "doubao")
    e = p.get("t1", "search")
    assert e["cid"] == "cid-old"
    assert e["url"] == "https://x/1"
    assert e["platform"] == "doubao"


def test_rereserve_not_a_call(tmp_path):
    """握手预留不算一次调用（calls 不增）。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.reserve_platform("t1", "metaso")
    assert p.get("t1", "search")["calls"] == 0


def test_no_binding_returns_none(tmp_path):
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    assert p.platform_of("nope") is None


def test_rehandshake_keeps_old(tmp_path):
    """重新握手 = 新 token 新绑定，旧 token 的绑定保留（不突然断）。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.reserve_platform("t1", "metaso")
    p.reserve_platform("t2", "doubao")
    assert p.platform_of("t1") == "metaso"
    assert p.platform_of("t2") == "doubao"
    assert len([x for x in p.list() if x["consumer"] in ("t1", "t2")]) == 4  # 2 槽 x 2 token


def test_global_pool_not_touched(tmp_path, monkeypatch):
    """测试不得污染真实 data/sessions.json。"""
    import json

    f = tmp_path / "sessions.json"
    sessions_mod.SessionPool(f).reserve_platform("t1", "metaso")
    real = sessions_mod.SESSIONS_FILE
    if real.exists():
        d = json.loads(real.read_text(encoding="utf-8"))
        assert not any(v.get("consumer") == "t1" for v in d.values())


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
def test_handshake_candidates_prefers_both(monkeypatch):
    """优先挑搜索+研究都参与的平台；只在其中一个里的排后面。"""
    cfg = __import__("tutor.config", fromlist=["_settings"])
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