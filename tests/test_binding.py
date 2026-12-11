"""握手绑定单元验证：一个 token = 一个 (平台, 模式) = 一个上游会话。

覆盖：绑定落盘持久、按 token 找平台/模式、重绑行为、重新握手旧绑定保留、
未绑定返回空、测试不污染真实数据。
"""

from __future__ import annotations

from core import sessions as sessions_mod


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


def test_options_snapshot_frozen_at_handshake(tmp_path):
    """选型快照语义：握手冻结；续接复 bind 不传 options 不清空；显式传才替换。"""
    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "sensetime", "Pro", count=False, options={"联网": "开", "深度思考": "关"})
    assert p.options_snapshot("t1") == {"联网": "开", "深度思考": "关"}
    # 续接复 bind（async_ask 的完成回写不带 options）→ 快照保留，不被当前默认覆盖
    p.bind("t1", "sensetime", "Pro", "cid1", "https://x/1")
    assert p.options_snapshot("t1") == {"联网": "开", "深度思考": "关"}
    # 老会话无快照 → None（调用方据此补冻结）
    p.bind("t2", "sensetime", "Pro", count=False)
    assert p.options_snapshot("t2") == {}
    assert p.options_snapshot("nope") is None
    # 显式传 dict（补冻结）才替换
    p.bind("t2", "sensetime", "Pro", count=False, options={"联网": "关"})
    assert p.options_snapshot("t2") == {"联网": "关"}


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


def test_session_no_token_accounting(tmp_path):
    """会话表只存绑定关系：不再累积 token/rounds，bind 不再接受 usage 参数。"""
    import inspect

    p = sessions_mod.SessionPool(tmp_path / "sessions.json")
    # bind 已无 usage 参数（用量统计迁到归档）
    assert "usage" not in inspect.signature(p.bind).parameters

    p.bind("t1", "metaso", "简洁", count=False)
    e = p.get("t1")
    assert "rounds" not in e
    assert e.get("calls", 0) == 0

    # 第 1 轮：只写 cid/url/title，不碰 token
    p.bind("t1", "metaso", "简洁", cid="cid1", url="https://x/1",
           title="量子退相干原理", count=False)
    e = p.get("t1")
    assert e["title"] == "量子退相干原理" and e["cid"] == "cid1"
    assert "tokens_in" not in e and "tokens_out" not in e
    assert "cached_tokens" not in e and "rounds" not in e

    # 第 2 轮：calls 累加（count=True 时），但仍无 token 字段
    p.bind("t1", "metaso", "简洁", cid="cid1", url="https://x/1")
    e = p.get("t1")
    assert e["calls"] == 1
    assert "tokens_in" not in e
    assert e["title"] == "量子退相干原理"  # 标题不被覆盖

    # 落盘持久（重启后仍在）
    e2 = sessions_mod.SessionPool(tmp_path / "sessions.json").get("t1")
    assert e2["cid"] == "cid1" and "tokens_in" not in e2


def test_global_pool_not_touched(tmp_path):
    """测试不得污染真实 data/sessions.json。"""
    import json

    f = tmp_path / "sessions.json"
    sessions_mod.SessionPool(f).bind("t1", "metaso", "简洁", count=False)
    real = sessions_mod.SESSIONS_FILE
    if real.exists():
        d = json.loads(real.read_text(encoding="utf-8"))
        assert not any(v.get("consumer") == "t1" for v in d.values())
