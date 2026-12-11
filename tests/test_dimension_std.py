"""维度标准化补充回归：选型维度 roundtrip、config 校验边界、导出、会话池边角。

**隔离原则（防污染真实 tutor_platforms_data.json）**：所有写操作都 monkeypatch
`core.config.PLATFORM_DATA` 到 tmp 副本 + `reload_providers()` 清缓存——
同进程、pytest 原生，不靠子进程传 env（那条路反复验证有坑，弃用）。
绝不 import 后碰真实数据文件。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import core.config as c
from core import sessions as sm

PROJ = Path(__file__).resolve().parent.parent


@pytest.fixture
def plat_data(tmp_path: Path, monkeypatch) -> Path:
    """把 config 的 PLATFORM_DATA 指向 tmp 副本，清缓存；测试结束还原。"""
    data = tmp_path / "platforms.json"
    data.write_bytes((PROJ / "tutor_platforms_data.json").read_bytes())
    monkeypatch.setattr(c, "PLATFORM_DATA", data)
    c.reload_providers()
    yield data


# ---------- 选型维度 roundtrip（type 字段保真，含 single） ----------

def test_options_roundtrip_type_preserved(plat_data: Path) -> None:
    """选型 roundtrip：加维度→删到空 字节还原；type 字段（single/toggle）全程保真。"""
    # 现况：秘塔搜索范围是 single、全网维护；商汤两 toggle、无「视频理解」
    o = c.platform_options("metaso")
    assert o["搜索范围"]["type"] == "single", o
    assert o["搜索范围"]["default"] == "全网"
    assert o["搜索范围"]["maintained"] == ["全网"]

    s = c.platform_options("sensetime")
    assert set(s) == {"深度思考", "联网"}, s
    assert all(v["type"] == "toggle" for v in s.values()), s

    # roundtrip：给某无选型平台加 single+toggle，删到空字节还原
    raw = json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))
    key = next(k for k, v in raw.items() if "options" not in v or not v.get("options"))
    before = c.PLATFORM_DATA.read_bytes()
    c.save_platform_options(key, {"options": [
        {"name": "搜索范围", "type": "single", "list": ["全网", "文库"],
         "default": "全网", "maintained": ["全网"]},
        {"name": "深度思考", "type": "toggle", "list": ["开", "关"],
         "default": "关", "maintained": ["开", "关"]},
    ]})
    o2 = c.platform_options(key)
    assert o2["搜索范围"]["type"] == "single", o2
    assert o2["深度思考"]["type"] == "toggle", o2
    assert c.PLATFORM_DATA.read_bytes() != before, "加维度后文件应变化"
    c.save_platform_options(key, {"options": []})
    assert c.PLATFORM_DATA.read_bytes() == before, "删到空后应字节级还原"


def test_options_missing_type_defaults_toggle(plat_data: Path) -> None:
    """旧数据无 type 字段 → 按 toggle 兼容（platform_options 自动补 toggle）。"""
    raw = json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))
    raw["metaso"]["options"] = {
        "旧开关": {"list": ["开", "关"], "default": "关", "maintained": ["开", "关"]}  # 无 type
    }
    c.PLATFORM_DATA.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    c.reload_providers()
    o = c.platform_options("metaso")
    assert o["旧开关"]["type"] == "toggle", o


# ---------- config 校验 400 边界（全部写 tmp 副本，绝不写真实数据） ----------

def test_invalid_default_in_list_rejected(plat_data: Path) -> None:
    """选型默认值不在可选 list 里 → 拒绝落盘。"""
    with pytest.raises(ValueError, match="不在可选"):
        c.save_platform_options("metaso", {"options": [
            {"name": "搜索范围", "type": "single", "list": ["全网", "文库"],
             "default": "学术", "maintained": ["全网"]}  # 学术不在 list
        ]})


def test_invalid_option_type_rejected(plat_data: Path) -> None:
    """选型 type 非法（非 toggle/single）→ 拒绝。"""
    with pytest.raises(ValueError, match="类型非法"):
        c.save_platform_options("metaso", {"options": [
            {"name": "搜索范围", "type": "multi", "list": ["全网"],
             "default": "全网", "maintained": ["全网"]}
        ]})


def test_disabled_option_default_rejected(plat_data: Path) -> None:
    """选型默认值是禁用值（未维护）→ 拒绝（页面拦不住时后端兜底）。"""
    with pytest.raises(ValueError, match="未维护"):
        c.save_platform_options("metaso", {"options": [
            {"name": "搜索范围", "type": "single", "list": ["全网", "文库"],
             "default": "文库", "maintained": ["全网"]}  # 文库未维护=禁用
        ]})


def test_disabled_model_default_rejected(plat_data: Path) -> None:
    """当前模型是禁用值（未维护）→ 拒绝。"""
    with pytest.raises(ValueError, match="未维护"):
        c.save_platform_models("sensetime", {
            "list": ["SenseNova-V6.5-Pro", "SenseNova-V6.5-Video-Beta"],
            "default": "SenseNova-V6.5-Video-Beta",   # 未维护=禁用
            "maintained": ["SenseNova-V6.5-Pro"], "meta": {},
        })


def test_maintained_dropped_outside_list(plat_data: Path) -> None:
    """维护列表里有清单外的值 → 丢弃防脏数据（不报错）。"""
    saved = c.save_platform_models("metaso", {
        "list": ["简洁", "深入"], "default": "简洁",
        "maintained": ["简洁", "不存在模型"], "meta": {},
    })
    assert saved["maintained"] == ["简洁"], saved


def test_unknown_platform_404(plat_data: Path) -> None:
    """未知平台 → KeyError（API 层映射 404）。"""
    with pytest.raises(KeyError):
        c.platform_models("nonexistent_platform_x")


# ---------- 导出（按筛选，保持插入顺序） ----------

def test_export_jsonl_follows_filters(tmp_path, monkeypatch) -> None:
    """导出返回全部命中记录（与列表同筛选），JSON 可序列化。"""
    import core.tasks as T

    saved = list(T._LOG)
    try:
        T._LOG[:] = [
            {"task_id": "a", "platform": "metaso", "status": "done", "ts": 1.0,
             "duration_ms": 10, "consumer": "t", "client_name": "pi",
             "model": "深入", "error": "", "url": "u"},
            {"task_id": "b", "platform": "sensetime", "status": "error", "ts": 2.0,
             "duration_ms": 20, "consumer": "t", "client_name": "pi",
             "model": "Pro", "error": "boom", "url": ""},
        ]
        assert [r["task_id"] for r in T.export_tasks(platform="metaso")] == ["a"]
        assert [r["task_id"] for r in T.export_tasks(q="boom")] == ["b"]
        # 无筛选 = 全部，保持插入顺序（export 不做二次排序）
        assert [r["task_id"] for r in T.export_tasks()] == ["a", "b"]
        assert json.dumps(T.export_tasks(), ensure_ascii=False)  # 可 JSON 序列化
    finally:
        T._LOG[:] = saved


# ---------- 会话池边角 ----------

def test_session_pool_size_and_delete(tmp_path) -> None:
    p = sm.SessionPool(tmp_path / "sessions.json")
    assert p.size() == 0
    p.bind("t1", "metaso", "简洁", count=False)
    p.bind("t2", "doubao", "深入", count=False)
    assert p.size() == 2
    assert p.delete("t1") is True
    assert p.delete("t1") is False  # 已删
    assert p.size() == 1
    assert p.binding("t2") == ("doubao", "深入")


def test_session_pool_corrupt_file_starts_empty(tmp_path) -> None:
    """sessions.json 损坏 → 空池（不崩，不阻塞启动），之后能正常写回。"""
    f = tmp_path / "sessions.json"
    f.write_text("{not valid json", encoding="utf-8")
    p = sm.SessionPool(f)
    assert p.size() == 0
    p.bind("t", "metaso", "", count=False)
    assert p.size() == 1
    assert p.get("t")["platform"] == "metaso"


def test_session_pool_list_sorted_by_last_used(tmp_path) -> None:
    """list 按 last_used 倒序（最近用的在前）。"""
    import time

    p = sm.SessionPool(tmp_path / "sessions.json")
    p.bind("old", "metaso", "", count=False)
    time.sleep(0.01)
    p.bind("new", "doubao", "", count=False)
    assert [x["key"] for x in p.list()] == ["new", "old"]
