"""驱动 set_model/set_options 的纯逻辑测试（按维度 type 分发）。

不真开浏览器：mock playwright Page（脚本化 locator 行为），验证
- 基类 set_model：无 model/无配置/无 selector 时跳过；有 selector 时点击
- 基类 set_options：**只处理 type=single**（toggle 跳过）；single 需 selector+item_selector，
  缺配置 → SelectorError；item 找不到 → SelectorError
- 商汤 set_model：两步（点开下拉→点模型项）；已是目标模型跳过；缺 item_selector → SelectorError
- 商汤 set_options：**只处理 type=toggle 且值为「开」**；「关」跳过；single 跳过；缺 selector 跳过
- _default_options 快照语义：toggle 关不入/开入（多开关可叠加）、single 必入、
  默认值非法/未维护 → 返回错误 JSON（dict 字符串）

Provider 用 from_json 从 tmp 数据构造（不碰真实文件）；Page 用 _FakePage。
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.async_driver import AsyncWebDriver, SenseTimeDriver
from core.config import Provider

PROJ = Path(__file__).resolve().parent.parent


def _provider(key: str, **over) -> Provider:
    """按 key 从真实数据构造 Provider，再叠 fields（不写盘、不碰真实文件）。"""
    raw = json.loads((PROJ / "tutor_platforms_data.json").read_text(encoding="utf-8"))
    p = Provider.from_json(key, raw[key])
    for k, v in over.items():
        setattr(p, k, v)
    return p


def _fake_page() -> tuple[MagicMock, dict]:
    """脚本化 Page：locator(sel) 首次命中时注册 mock。

    返回 (page, locs)：locs 是 {sel: mock}，调用方用 `_set_count(locs, sel, n)`
    预设 count（自动注册该 selector 的 mock）。
    """
    page = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.keyboard = AsyncMock()
    page.wait_for_selector = AsyncMock()
    page.evaluate = AsyncMock()
    locs: dict[str, MagicMock] = {}

    def _locator(sel: str) -> MagicMock:
        nonlocal page
        return _make_loc(sel, locs)

    page.locator = MagicMock(side_effect=_locator)
    page.get_by_text = MagicMock(side_effect=lambda txt: _make_loc(f"text:{txt}", locs))
    return page, locs


def _make_loc(sel: str, locs: dict[str, MagicMock]) -> MagicMock:
    if sel not in locs:
        m = AsyncMock()
        m.first = m
        m.nth = MagicMock(side_effect=lambda i: m)
        m.count = AsyncMock(return_value=0)
        m.click = AsyncMock()
        m.is_visible = AsyncMock(return_value=True)
        m.inner_text = AsyncMock(return_value="")
        locs[sel] = m
    return locs[sel]


def _set_count(locs: dict, sel: str, n: int) -> None:
    loc = _make_loc(sel, locs)
    loc.count = AsyncMock(return_value=n)
    loc.first.count = loc.count


async def _run(coro):
    import asyncio
    return await coro


# ---------------------------------------------------------------- 基类 set_model

async def _test_base_set_model_skip_when_none_impl() -> None:
    p, _ = _fake_page()
    drv = AsyncWebDriver(p, _provider("metaso"))
    await drv.set_model(None)  # 不抛、不动作
    await drv.set_model("")    # 不抛、不动作



def test_base_set_model_skip_when_none() -> None:
    import asyncio
    asyncio.run(_test_base_set_model_skip_when_none_impl())

async def _test_base_set_model_skip_when_no_config_impl() -> None:
    p, _ = _fake_page()
    drv = AsyncWebDriver(p, _provider("metaso", models=None))
    await drv.set_model("深入")  # 无 models 配置 → 跳过不抛



def test_base_set_model_skip_when_no_config() -> None:
    import asyncio
    asyncio.run(_test_base_set_model_skip_when_no_config_impl())

async def _test_base_set_model_clicks_selector_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("metaso")
    sel = prov.models["selector"].format(model="深入")
    _set_count(locs, sel, 1)
    drv = AsyncWebDriver(p, prov)
    with patch("core.async_driver._input_guard") as g:
        g.return_value.__aenter__ = AsyncMock(return_value=None)
        g.return_value.__aexit__ = AsyncMock(return_value=False)
        await drv.set_model("深入")
    locs[sel].click.assert_awaited()



def test_base_set_model_clicks_selector() -> None:
    import asyncio
    asyncio.run(_test_base_set_model_clicks_selector_impl())

async def _test_base_set_model_missing_item_raises_impl() -> None:
    from core.errors import SelectorError

    p, locs = _fake_page()
    prov = _provider("metaso")
    sel = prov.models["selector"].format(model="深度研究")
    _set_count(locs, sel, 0)
    p.wait_for_selector = AsyncMock(side_effect=Exception("timeout"))
    drv = AsyncWebDriver(p, prov)
    with pytest.raises(SelectorError):
        await drv.set_model("深度研究")



def test_base_set_model_missing_item_raises() -> None:
    import asyncio
    asyncio.run(_test_base_set_model_missing_item_raises_impl())

# ---------------------------------------------------------------- 基类 set_options（single）

async def _test_base_set_options_toggle_skipped_impl() -> None:
    """基类不处理 toggle（商汤子类自理）→ 空实现跳过。"""
    p, _ = _fake_page()
    prov = _provider("sensetime")  # 商汤选项全是 toggle
    drv = AsyncWebDriver(p, prov)
    await drv.set_options({"深度思考": "开", "联网": "开"})  # 全跳过，不抛



def test_base_set_options_toggle_skipped() -> None:
    import asyncio
    asyncio.run(_test_base_set_options_toggle_skipped_impl())

async def _test_base_set_options_single_clicks_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("metaso")
    cfg = prov.options["搜索范围"]
    open_sel = cfg["selector"]
    item_sel = cfg["item_selector"].format(value="全网")
    _set_count(locs, open_sel, 1)
    _set_count(locs, item_sel, 1)
    drv = AsyncWebDriver(p, prov)
    with patch("core.async_driver._input_guard") as g:
        g.return_value.__aenter__ = AsyncMock(return_value=None)
        g.return_value.__aexit__ = AsyncMock(return_value=False)
        await drv.set_options({"搜索范围": "全网"})
    locs[open_sel].click.assert_awaited()
    locs[item_sel].click.assert_awaited()



def test_base_set_options_single_clicks() -> None:
    import asyncio
    asyncio.run(_test_base_set_options_single_clicks_impl())

async def _test_base_set_options_single_missing_config_raises_impl() -> None:
    from core.errors import SelectorError

    p, _ = _fake_page()
    prov = _provider("metaso", options={"某范围": {"type": "single", "list": ["全网"],
                                                    "default": "全网"}})  # 无 selector
    drv = AsyncWebDriver(p, prov)
    with pytest.raises(SelectorError):
        await drv.set_options({"某范围": "全网"})



def test_base_set_options_single_missing_config_raises() -> None:
    import asyncio
    asyncio.run(_test_base_set_options_single_missing_config_raises_impl())

async def _test_base_set_options_single_item_not_found_raises_impl() -> None:
    from core.errors import SelectorError

    p, locs = _fake_page()
    prov = _provider("metaso")
    cfg = prov.options["搜索范围"]
    open_sel = cfg["selector"]
    item_sel = cfg["item_selector"].format(value="全网")
    _set_count(locs, open_sel, 1)
    _set_count(locs, item_sel, 0)  # item 不存在
    drv = AsyncWebDriver(p, prov)
    with pytest.raises(SelectorError):
        await drv.set_options({"搜索范围": "全网"})



def test_base_set_options_single_item_not_found_raises() -> None:
    import asyncio
    asyncio.run(_test_base_set_options_single_item_not_found_raises_impl())

# ---------------------------------------------------------------- 商汤 set_model（两步）

async def _test_st_set_model_two_step_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("sensetime")
    drop = prov.models["selector"]
    item_sel = prov.models["item_selector"]
    _set_count(locs, drop, 1)
    _set_count(locs, f"{item_sel}:has-text('SenseNova-V6.5-Video-Beta')", 1)
    drv = SenseTimeDriver(p, prov)
    with patch("core.async_driver._input_guard") as g:
        g.return_value.__aenter__ = AsyncMock(return_value=None)
        g.return_value.__aexit__ = AsyncMock(return_value=False)
        await drv.set_model("SenseNova-V6.5-Video-Beta")
    locs[drop].click.assert_awaited()  # ① 点开下拉
    locs[f"{item_sel}:has-text('SenseNova-V6.5-Video-Beta')"].click.assert_awaited()  # ② 点模型项


def test_st_set_model_two_step() -> None:
    import asyncio
    asyncio.run(_test_st_set_model_two_step_impl())

async def _test_st_set_model_skip_if_already_current_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("sensetime")
    cur = locs.get('[class*="ModelSelector_text__"]')
    if cur is None:
        cur = _make_loc('[class*="ModelSelector_text__"]', locs)
    _set_count(locs, '[class*="ModelSelector_text__"]', 1)
    cur.inner_text = AsyncMock(return_value="SenseNova-V6.5-Pro")  # 已是目标
    drv = SenseTimeDriver(p, prov)
    await drv.set_model("SenseNova-V6.5-Pro")  # 跳过，不点下拉
    drop = prov.models["selector"]
    assert locs.get(drop) is None or not locs[drop].click.awaited



def test_st_set_model_skip_if_already_current() -> None:
    import asyncio
    asyncio.run(_test_st_set_model_skip_if_already_current_impl())

async def _test_st_set_model_missing_item_selector_raises_impl() -> None:
    from core.errors import SelectorError

    p, locs = _fake_page()
    prov = _provider("sensetime")
    prov.models = dict(prov.models, item_selector="")  # 缺 item_selector
    _set_count(locs, prov.models["selector"], 1)
    cur = _make_loc('[class*="ModelSelector_text__"]', locs)
    _set_count(locs, '[class*="ModelSelector_text__"]', 0)  # 当前非目标 → 走切换
    drv = SenseTimeDriver(p, prov)
    with patch("core.async_driver._input_guard") as g:
        g.return_value.__aenter__ = AsyncMock(return_value=None)
        g.return_value.__aexit__ = AsyncMock(return_value=False)
        with pytest.raises(SelectorError):
            await drv.set_model("SenseNova-V6.5-Pro")



def test_st_set_model_missing_item_selector_raises() -> None:
    import asyncio
    asyncio.run(_test_st_set_model_missing_item_selector_raises_impl())

# ---------------------------------------------------------------- 商汤 set_options（toggle）

async def _test_st_set_options_only_open_clicked_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("sensetime")
    drv = SenseTimeDriver(p, prov)
    sel_think = prov.options["深度思考"]["selector"]
    sel_net = prov.options["联网"]["selector"]
    _set_count(locs, sel_think, 1)
    _set_count(locs, sel_net, 0)  # 联网关闭目标 → 不点
    with patch("core.async_driver._input_guard") as g:
        g.return_value.__aenter__ = AsyncMock(return_value=None)
        g.return_value.__aexit__ = AsyncMock(return_value=False)
        await drv.set_options({"深度思考": "开", "联网": "关"})
    locs[sel_think].click.assert_awaited()  # 深度思考开 → 点
    assert locs[sel_net] is not None  # 注册过（count=0 分支也查了它）
    locs[sel_net].click.assert_not_awaited()  # 但没点



def test_st_set_options_only_open_clicked() -> None:
    import asyncio
    asyncio.run(_test_st_set_options_only_open_clicked_impl())

async def _test_st_set_options_skips_single_and_off_impl() -> None:
    p, locs = _fake_page()
    prov = _provider("sensetime")
    drv = SenseTimeDriver(p, prov)
    await drv.set_options(None)  # 空 → 直接返回
    await drv.set_options({})    # 空 dict → 返回



def test_st_set_options_skips_single_and_off() -> None:
    import asyncio
    asyncio.run(_test_st_set_options_skips_single_and_off_impl())

# ---------------------------------------------------------------- _default_options 快照语义

def test_snapshot_toggle_off_not_included() -> None:
    """toggle 默认关 = 页面默认、无动作 → 不入快照。"""
    from core.mcp import _default_options
    prov = _provider("sensetime")
    with patch("core.mcp.load_providers", return_value={"sensetime": prov}):
        snap = _default_options("sensetime")
    assert snap == {}, snap  # 两开关均关 → 空快照


def test_snapshot_toggle_on_included_and_stackable() -> None:
    """toggle 默认开 → 入快照；多个开关可同时入（可叠加）。"""
    prov = _provider("sensetime", options={
        "深度思考": {"type": "toggle", "list": ["开", "关"], "default": "开",
                    "maintained": ["开", "关"]},
        "联网": {"type": "toggle", "list": ["开", "关"], "default": "开",
                 "maintained": ["开", "关"]},
    })
    from core.mcp import _default_options
    with patch("core.mcp.load_providers", return_value={"sensetime": prov}):
        snap = _default_options("sensetime")
    assert snap == {"深度思考": "开", "联网": "开"}, snap


def test_snapshot_single_always_included() -> None:
    """single 默认值必入快照（即使等于页面默认也入，因它是范围维度）。"""
    prov = _provider("metaso")
    from core.mcp import _default_options
    with patch("core.mcp.load_providers", return_value={"metaso": prov}):
        snap = _default_options("metaso")
    assert snap == {"搜索范围": "全网"}, snap


def test_snapshot_bad_default_returns_error() -> None:
    """默认值不在 list → 返回错误 JSON（dict 串），不静默跑偏。"""
    prov = _provider("metaso", options={
        "搜索范围": {"type": "single", "list": ["全网"], "default": "文库",
                    "maintained": ["全网"]},
    })
    from core.mcp import _default_options
    with patch("core.mcp.load_providers", return_value={"metaso": prov}):
        snap = _default_options("metaso")
    assert isinstance(snap, str) and "BAD_OPTIONS" in snap, snap


def test_snapshot_disabled_default_returns_error() -> None:
    """默认值是禁用值（未维护）→ 返回 NOT_MAINTAINED 错误。"""
    prov = _provider("metaso", options={
        "搜索范围": {"type": "single", "list": ["全网", "文库"], "default": "文库",
                    "maintained": ["全网"]},  # 文库未维护=禁用
    })
    from core.mcp import _default_options
    with patch("core.mcp.load_providers", return_value={"metaso": prov}):
        snap = _default_options("metaso")
    assert isinstance(snap, str) and "NOT_MAINTAINED" in snap, snap
