"""握手绑定单元验证：一个 token = 一个 (平台, 模式) = 一个上游会话。

覆盖：绑定落盘持久、按 token 找平台/模式、重绑行为、重新握手旧绑定保留、
未绑定返回空、测试不污染真实数据。
"""

from __future__ import annotations

from tutor import sessions as sessions_mod


# ---------- 握手绑定 ----------
def test_bind_and_lookup(tmp_path):
    """握手绑定后按 token 就能找到平台和模式。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "简洁", count=False)
    assert p.binding("t1") == ("metaso", "简洁")
    assert p.get("t1")["platform"] == "metaso"
    assert p.get("t1")["model"] == "简洁"


def test_bind_persists(tmp_path):
    """绑定落盘持久：重新加载（模拟重启）后按 token 仍能查到。"""
    f = tmp_path / "sessions.json"
    sessions_mod.SessionPool(f).bind("t1", "metaso", "简洁", count=False)
    assert sessions_mod.SessionPool(f).binding("t1") == ("metaso", "简洁")


def test_bind_keeps_session_on_rebind(tmp_path):
    """重绑（换平台/模式）：已有会话（cid/url）保留。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "简洁", "cid-old", "https://x/1")
    p.bind("t1", "doubao", "深入", "cid-old", "https://x/1")
    e = p.get("t1")
    assert e["cid"] == "cid-old"
    assert e["url"] == "https://x/1"
    assert e["platform"] == "doubao"
    assert e["model"] == "深入"


def test_bind_not_a_call(tmp_path):
    """握手绑定不算一次调用（calls 不增）。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "简洁", count=False)
    assert p.get("t1")["calls"] == 0
    p.bind("t1", "metaso", "简洁", "cid", "url")  # 真实调用
    assert p.get("t1")["calls"] == 1


def test_no_binding_returns_empty(tmp_path):
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    assert p.binding("nope") == ("", "")
    assert p.get("nope") is None


def test_rehandshake_keeps_old(tmp_path):
    """重新握手 = 新 token 新绑定，旧 token 的绑定保留（不突然断）。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "简洁", count=False)
    p.bind("t2", "doubao", "深入", count=False)
    assert p.binding("t1") == ("metaso", "简洁")
    assert p.binding("t2") == ("doubao", "深入")
    assert len(p.list()) == 2  # 2 token = 2 会话（不再是 2 槽 x 2 token）


def test_no_unbind_api(tmp_path):
    """解绑功能已删：会话池没有 unbind 方法（绑定只能靠 clear 全清或握手新增）。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    assert not hasattr(p, "unbind_consumer")


def test_session_accumulates_rounds_and_tokens(tmp_path):
    """会话自带累计账：轮数 + token 累加，标题首轮自动生成。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    # 握手绑定（不算轮数）
    p.bind("t1", "metaso", "简洁", count=False)
    e = p.get("t1")
    assert e["rounds"] == 0 and e["tokens_in"] == 0

    # 第 1 轮：记账 + 轮数 + 标题
    u1 = {"tokens_in": 10, "tokens_out": 20, "cached_tokens": 0,
          "thinking_tokens": 5, "retrieved_tokens": 3, "rounds": 1}
    p.bind("t1", "metaso", "简洁", cid="cid1", url="https://x/1",
           title="量子退相干原理", usage=u1, count=False)
    e = p.get("t1")
    assert e["rounds"] == 1 and e["tokens_in"] == 10 and e["tokens_out"] == 20
    assert e["title"] == "量子退相干原理" and e["cid"] == "cid1"

    # 第 2 轮：累加（不覆盖）
    u2 = {"tokens_in": 15, "tokens_out": 25, "cached_tokens": 10,
          "thinking_tokens": 6, "retrieved_tokens": 4, "rounds": 1}
    p.bind("t1", "metaso", "简洁", cid="cid1", url="https://x/1",
           usage=u2, count=False)
    e = p.get("t1")
    assert e["rounds"] == 2
    assert e["tokens_in"] == 25 and e["tokens_out"] == 45
    assert e["cached_tokens"] == 10 and e["retrieved_tokens"] == 7
    assert e["title"] == "量子退相干原理"  # 标题不被覆盖

    # 落盘持久（重启后仍在）
    e2 = sessions_mod.SessionPool(tmp_path / "sessions.json").get("t1")
    assert e2["rounds"] == 2 and e2["tokens_in"] == 25


def test_global_pool_not_touched(tmp_path):
    """测试不得污染真实 data/sessions.json。"""
    import json

    f = tmp_path / "sessions.json"
    sessions_mod.SessionPool(f).bind("t1", "metaso", "简洁", count=False)
    real = sessions_mod.SESSIONS_FILE
    if real.exists():
        d = json.loads(real.read_text(encoding="utf-8"))
        assert not any(v.get("consumer") == "t1" for v in d.values())
