"""ui_server API 路由测试：平台 404、选型校验 400、模型保存往返、导出。

走 TestClient（httpx + fastapi），不真开浏览器、不碰真实数据文件
（config 的 PLATFORM_DATA 用 tmp 副本 + reload_providers 隔离）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import core.config as c
from pathlib import Path as P

PROJ = Path(__file__).resolve().parent.parent


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    """指向 tmp 平台数据的 FastAPI TestClient（隔离真实数据文件）。"""
    data = tmp_path / "platforms.json"
    data.write_bytes((PROJ / "tutor_platforms_data.json").read_bytes())
    monkeypatch.setattr(c, "PLATFORM_DATA", data)
    c.reload_providers()
    import ui_server
    # 任务日志指到 tmp，防污染真实 data/tasks.json
    import core.tasks as T
    saved_log = list(T._LOG)
    T._LOG[:] = []
    yield TestClient(ui_server.app)
    T._LOG[:] = saved_log


def _build_app():
    """不 copy 路由（copy 后依赖 app.state/app 装饰器的 handler 会引用不到 app）。

    TestClient 直接吃 ui_server.app（FastAPI app 本身可被 TestClient 驱动，
    不必复制路由）。
    """
    import ui_server
    return ui_server.app


# ---------------------------------------------------------------- 404 路由

def test_unknown_platform_models_404(client: TestClient) -> None:
    r = client.get("/api/platforms/nonexistent_zz/models")
    assert r.status_code == 404


def test_unknown_platform_options_404(client: TestClient) -> None:
    r = client.get("/api/platforms/nonexistent_zz/options")
    assert r.status_code == 404


# ---------------------------------------------------------------- 选型 GET

def test_get_options_includes_type(client: TestClient) -> None:
    r = client.get("/api/platforms/metaso/options")
    assert r.status_code == 200
    body = r.json()
    assert body["搜索范围"]["type"] == "single"
    assert body["搜索范围"]["default"] == "全网"
    assert body["搜索范围"]["maintained"] == ["全网"]


def test_get_sensetime_options_toggle(client: TestClient) -> None:
    body = client.get("/api/platforms/sensetime/options").json()
    assert set(body) == {"深度思考", "联网"}
    assert all(v["type"] == "toggle" for v in body.values())
    assert "视频理解" not in body  # 假选项已删


# ---------------------------------------------------------------- 选型 POST 校验（400）

def test_save_options_bad_default_400(client: TestClient) -> None:
    r = client.post("/api/platforms/metaso/options", json={"options": [
        {"name": "搜索范围", "type": "single", "list": ["全网", "文库"],
         "default": "学术", "maintained": ["全网"]},  # 学术不在 list
    ]})
    assert r.status_code == 400


def test_save_options_bad_type_400(client: TestClient) -> None:
    r = client.post("/api/platforms/metaso/options", json={"options": [
        {"name": "搜索范围", "type": "multi", "list": ["全网"],
         "default": "全网", "maintained": ["全网"]},
    ]})
    assert r.status_code == 400


def test_save_options_disabled_default_400(client: TestClient) -> None:
    r = client.post("/api/platforms/metaso/options", json={"options": [
        {"name": "搜索范围", "type": "single", "list": ["全网", "文库"],
         "default": "文库", "maintained": ["全网"]},  # 文库未维护=禁用
    ]})
    assert r.status_code == 400


def test_save_options_valid_persists_type(client: TestClient) -> None:
    r = client.post("/api/platforms/deepseek/options", json={"options": [
        {"name": "思考深度", "type": "single", "list": ["浅", "深"],
         "default": "浅", "maintained": ["浅", "深"]},
        {"name": "联网", "type": "toggle", "list": ["开", "关"],
         "default": "关", "maintained": ["开", "关"]},
    ]})
    assert r.status_code == 200
    got = client.get("/api/platforms/deepseek/options").json()
    assert got["思考深度"]["type"] == "single"
    assert got["联网"]["type"] == "toggle"
    # 删到空还原
    r2 = client.post("/api/platforms/deepseek/options", json={"options": []})
    assert r2.status_code == 200
    assert client.get("/api/platforms/deepseek/options").json() == {}


# ---------------------------------------------------------------- 模型 POST

def test_save_models_roundtrip(client: TestClient) -> None:
    r = client.post("/api/platforms/doubao/models", json={
        "list": ["快速", "均衡"], "default": "快速",
        "maintained": ["快速", "均衡"], "meta": {},
    })
    assert r.status_code == 200
    got = client.get("/api/platforms/doubao/models").json()
    assert got["list"] == ["快速", "均衡"]
    assert got["default"] == "快速"
    assert got["maintained"] == ["快速", "均衡"]


def test_save_models_disabled_default_400(client: TestClient) -> None:
    r = client.post("/api/platforms/sensetime/models", json={
        "list": ["SenseNova-V6.5-Pro", "SenseNova-V6.5-Video-Beta"],
        "default": "SenseNova-V6.5-Video-Beta",  # 未维护=禁用
        "maintained": ["SenseNova-V6.5-Pro"], "meta": {},
    })
    assert r.status_code == 400


def test_save_models_unknown_platform_404(client: TestClient) -> None:
    r = client.post("/api/platforms/nonexistent_zz/models", json={
        "list": ["A"], "default": "A", "maintained": ["A"], "meta": {},
    })
    assert r.status_code == 404


# ---------------------------------------------------------------- 任务导出路由

def test_tasks_export_route(client: TestClient) -> None:
    import core.tasks as T
    T._LOG[:] = [
        {"task_id": "x", "platform": "metaso", "status": "done", "ts": 1.0,
         "duration_ms": 5, "consumer": "t", "client_name": "pi",
         "model": "深入", "error": "", "url": ""},
    ]
    r = client.get("/api/tasks/export", params={"platform": "metaso"})
    assert r.status_code == 200
    assert r.json() == [T._LOG[0]]
    r2 = client.get("/api/tasks/export", params={"platform": "sensetime"})
    assert r2.status_code == 200 and r2.json() == []
