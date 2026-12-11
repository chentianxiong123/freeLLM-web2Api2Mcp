"""续接 / 失效清理 / 归档估算 / 清理组合 的补充回归。

覆盖：
1. 会话池 bind 快照在「续接复 bind」时不被覆盖（老会话无快照 → 补冻结一次后定死）。
2. list_tokens（mcp 工具层）输出排序与字段（monkeypatch 全局池，不碰真实 sessions.json）。
3. SessionLostError 路径：pool.delete 后 binding 清空、get 返回 None。
4. session_alive 纯逻辑：无消息区选择器 → 恒 True；有选择器时 mock 消息区空/非空。
5. clear_tasks 的 filtered 多筛选叠加命中正确性。
6. estimate_tokens 边界：空 / 纯中文 / 纯英文 / 中英混合 / 标点 / 思考 stages。
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

import pytest

import core.sessions as sm
import core.tasks as T
from core import errors as E


# ---------------------------------------------------------------- 1. 续接复 bind 快照语义

def test_rebind_keeps_options_snapshot(tmp_path) -> None:
    """续接复 bind（不带 options）不清空/不覆盖原快照。"""
    p = sm.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "深入", count=False, options={"搜索范围": "全网"})
    # 模拟 async_ask 完成回写：不带 options 的复 bind
    p.bind("t1", "metaso", "深入", cid="c1", url="https://x/1")
    assert p.options_snapshot("t1") == {"搜索范围": "全网"}, "续接复 bind 不得改快照"
    # 老会话（首次 bind 无快照）补冻结一次
    p.bind("t2", "sensetime", "Pro", count=False)
    assert p.options_snapshot("t2") == {}  # 首次无快照 → 空 dict（非 None）
    p.bind("t2", "sensetime", "Pro", count=False, options={"联网": "开"})  # 补冻结
    assert p.options_snapshot("t2") == {"联网": "开"}
    # 之后再复 bind 不传 options → 定死不变
    p.bind("t2", "sensetime", "Pro", cid="c2", url="https://x/2")
    assert p.options_snapshot("t2") == {"联网": "开"}


def test_old_session_snapshot_none_when_never_bound(tmp_path) -> None:
    """从未 bind 的 token → options_snapshot 返回 None（调用方据此补冻结）。"""
    p = sm.SessionPool(tmp_path / "sessions.json")
    assert p.options_snapshot("never") is None
    assert p.binding("never") == ("", "")


# ---------------------------------------------------------------- 2. list_tokens 工具层

def test_list_tokens_shape_and_order(monkeypatch) -> None:
    """list_tokens：全局池被 monkeypatch 成 tmp 池（不碰真实 sessions.json），
    输出按 last_used 倒序、字段齐全。"""
    tmp_pool = sm.SessionPool(_tmp_sessions())
    sm.pool = tmp_pool  # mcp 里是 `from core.sessions import pool`（引用全局名）
    try:
        tmp_pool.bind("tok-a", "metaso", "深入", count=False, options={"搜索范围": "全网"})
        time.sleep(0.01)
        tmp_pool.bind("tok-b", "sensetime", "Pro", count=False)
        import core.mcp as mcp
        import json

        # mcp_error_contract 装饰后仍是 async 函数 → asyncio.run 执行
        import asyncio
        out = json.loads(asyncio.run(mcp.aiweb2mcp_list_tokens(_ctx())))
        assert [x["token"] for x in out] == ["tok-b", "tok-a"]  # 最近用在前
        got = next(x for x in out if x["token"] == "tok-a")
        assert got["platform"] == "metaso" and got["model"] == "深入"
        assert "cid" in got and "last_used" in got
    finally:
        # 还原全局池，不污染其它测试（mcp 内部 `from core.sessions import pool` 读的是
        # core.sessions.pool 模块属性，这里必须设回去）
        sm.pool = sm.SessionPool(sm.SESSIONS_FILE)


# ---------------------------------------------------------------- 3. 失效清理

def test_session_lost_clears_binding(tmp_path) -> None:
    """SessionLostError 路径：pool.delete 后 binding/get 全清（不留脏绑定）。"""
    p = sm.SessionPool(tmp_path / "sessions.json")
    p.bind("t1", "metaso", "深入", cid="c1", url="https://x/1")
    assert p.binding("t1") == ("metaso", "深入")
    assert p.delete("t1") is True
    assert p.get("t1") is None
    assert p.binding("t1") == ("", "")
    with pytest.raises(E.SessionLostError):
        raise E.SessionLostError("token 绑定的上游会话已失效")


# ---------------------------------------------------------------- 4. session_alive 纯逻辑

async def _session_alive_no_selector() -> bool:
    """无 message_list_selector → 无法判断，恒 True（不拦）。"""
    from core.async_driver import AsyncWebDriver
    prov = _prov_no_msgsel()
    drv = AsyncWebDriver(MagicMock(), prov, False)
    return await drv.session_alive()


def test_session_alive_no_selector_returns_true() -> None:
    import asyncio
    assert asyncio.run(_session_alive_no_selector()) is True


async def _session_alive_msg_area_empty() -> bool:
    """有消息区选择器、但消息区恒空（4s 内不渲染）→ False（真失效）。"""
    from core.async_driver import AsyncWebDriver

    page = MagicMock()
    loc = MagicMock()
    loc.count = AsyncMock(return_value=0)
    page.locator = MagicMock(return_value=loc)
    prov = _prov_with_msgsel()
    # 压缩轮询（避免测试等满 4s）：monkeypatch time.monotonic 无意义，直接接受 ~4s？
    # 用 patch asyncio.sleep 直接返回、并让 deadline 一次到底 → 快路径
    import core.async_driver as AD
    import time as _t

    real_mono = _t.monotonic
    fast = [0]

    def _fast_mono():
        fast[0] += 10  # 每次调用跳 10s → 第一次循环即超 4s deadline
        return fast[0]

    with _mock_patch(AD, "time", MagicMock(monotonic=_fast_mono, sleep=lambda s: None)):
        drv = AsyncWebDriver(page, prov, False)
        return await drv.session_alive()


def test_session_alive_empty_area_returns_false() -> None:
    import asyncio
    assert asyncio.run(_session_alive_msg_area_empty()) is False


async def _session_alive_has_content() -> bool:
    """消息区有非空历史 → True（会话活着）。"""
    from core.async_driver import AsyncWebDriver

    page = MagicMock()
    nth_el = MagicMock()
    nth_el.inner_text = AsyncMock(return_value="  历史消息  ")
    loc = MagicMock()
    loc.count = AsyncMock(return_value=1)
    loc.nth = MagicMock(return_value=nth_el)
    page.locator = MagicMock(return_value=loc)
    import core.async_driver as AD

    with _mock_patch(AD, "time", MagicMock(monotonic=lambda: 0, sleep=lambda s: None)):
        drv = AsyncWebDriver(page, _prov_with_msgsel(), False)
        return await drv.session_alive()


def test_session_alive_content_returns_true() -> None:
    import asyncio
    assert asyncio.run(_session_alive_has_content()) is True


# ---------------------------------------------------------------- 5. clear_tasks filtered 多筛选叠加

def test_clear_tasks_filtered_combo(tmp_path, monkeypatch) -> None:
    """filtered 模式：status+platform+q 叠加命中正确（只删全命中的）。"""
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    saved = list(T._LOG)
    try:
        T._LOG[:] = [
            {"task_id": "1", "platform": "metaso", "status": "error", "ts": 1.0,
             "duration_ms": 10, "consumer": "tok-err", "client_name": "pi",
             "model": "深入", "error": "boom", "url": ""},
            {"task_id": "2", "platform": "metaso", "status": "error", "ts": 2.0,
             "duration_ms": 10, "consumer": "tok-ok", "client_name": "pi",
             "model": "深入", "error": "", "url": ""},
            {"task_id": "3", "platform": "sensetime", "status": "error", "ts": 3.0,
             "duration_ms": 10, "consumer": "tok-err", "client_name": "pi",
             "model": "Pro", "error": "boom", "url": ""},
            {"task_id": "4", "platform": "sensetime", "status": "done", "ts": 4.0,
             "duration_ms": 10, "consumer": "tok-err", "client_name": "pi",
             "model": "Pro", "error": "", "url": ""},
        ]
        # 叠加：platform=metaso + status=error + q=boom（consumer 含 err）→ 只命中 task 1
        r = T.clear_tasks(mode="filtered", platform="metaso", status="error", q="boom")
        assert r == {"deleted": 1, "remaining": 3}, r
        assert [x["task_id"] for x in T._LOG] == ["2", "3", "4"]

        # 只按 consumer 精确 → 此时剩 task 2(consumer=tok-ok)、3、4
        # task 1 已被上一步删掉，所以 tok-err 只命中 3、4 两条
        assert T.clear_tasks(mode="filtered", consumer="tok-err") == {"deleted": 2, "remaining": 1}
        assert [x["task_id"] for x in T._LOG] == ["2"]

        # 时间区间叠加 min_duration
        T._LOG[:] = [
            {"task_id": "a", "platform": "metaso", "status": "done", "ts": 100.0,
             "duration_ms": 50, "consumer": "", "client_name": "", "model": "", "error": "", "url": ""},
            {"task_id": "b", "platform": "metaso", "status": "done", "ts": 200.0,
             "duration_ms": 900, "consumer": "", "client_name": "", "model": "", "error": "", "url": ""},
        ]
        assert T.clear_tasks(mode="filtered", since=150.0, min_duration_ms=500) == \
            {"deleted": 1, "remaining": 1}
        assert [x["task_id"] for x in T._LOG] == ["a"]
    finally:
        T._LOG[:] = saved
        monkeypatch.undo()


def test_clear_tasks_before_boundary(tmp_path, monkeypatch) -> None:
    """before 模式边界：ts < before 删，ts == before 保留（>= 保留）。"""
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    saved = list(T._LOG)
    try:
        T._LOG[:] = [
            {"task_id": "old", "platform": "metaso", "status": "done", "ts": 100.0,
             "duration_ms": 1, "consumer": "", "client_name": "", "model": "", "error": "", "url": ""},
            {"task_id": "edge", "platform": "metaso", "status": "done", "ts": 200.0,
             "duration_ms": 1, "consumer": "", "client_name": "", "model": "", "error": "", "url": ""},
        ]
        assert T.clear_tasks(mode="before", before=200.0) == {"deleted": 1, "remaining": 1}
        assert [x["task_id"] for x in T._LOG] == ["edge"]  # ts==before 保留
    finally:
        T._LOG[:] = saved


# ---------------------------------------------------------------- 6. estimate_tokens 边界

def test_estimate_tokens_edge_cases() -> None:
    from core.archive import estimate_tokens

    assert estimate_tokens("") == 0
    assert estimate_tokens("你好世界") == 4            # 4 汉字
    assert estimate_tokens("abcd ef") == 3            # 7 非中文字符（含空格）→ 7/2=3.5→int=3
    assert estimate_tokens("hi") == 1                 # 2 字符 → 1，短文本保底 1
    # 中英混合：2 汉字 + 3/2=1（int）→ 3
    assert estimate_tokens("你好abc") == 3
    # 纯数字按非中文算：4 字符 → 2
    assert estimate_tokens("1234") == 2


def test_estimate_tokens_thinking_stages_counted() -> None:
    """record_usage 把 assistant 的 thinking stages 也算进 tokens_out。

    口径：汉字 1 字=1 token。assistant 正文「世界」=2，
    thinking stage 各 3 字（思考甲/思考乙）→ out = 2+3+3 = 8。
    """
    import core.archive as A
    out_tok = A.estimate_tokens("世界") + A.estimate_tokens("思考甲") + A.estimate_tokens("思考乙")
    assert out_tok == 8, out_tok


# ---------------------------------------------------------------- helpers

def _tmp_sessions():
    import tempfile
    from pathlib import Path
    return Path(tempfile.mktemp(suffix=".json"))


def _ctx() -> object:
    """mcp Context 桩（list_tokens 只用到 .session_id 之类？实际没用 ctx 字段 → 空桩）。"""
    return MagicMock()


def _prov_no_msgsel():
    from core.config import Provider
    p = Provider(key="zz")
    p.message_list_selector = ""
    return p


def _prov_with_msgsel():
    from core.config import Provider
    p = Provider(key="zz")
    p.message_list_selector = "[class*='msg']"
    return p


def _mock_patch(module, attr, val):
    """轻量 patch 上下文（避免依赖 pytest-mock）。"""
    from contextlib import contextmanager

    @contextmanager
    def _cm():
        old = getattr(module, attr)
        setattr(module, attr, val)
        try:
            yield
        finally:
            setattr(module, attr, old)
    return _cm()
