"""全局任务闸门：问答 / 归档 / 登录检测 互斥（用户要求：禁止两个一起用）。"""

from __future__ import annotations

import pytest

from tutor.task_gate import TaskGate, TaskGateError


def test_idle_allows_all():
    g = TaskGate()
    assert g.status()["busy"] == "idle"
    g.acquire_chat()
    assert g.status()["busy"] == "chat"
    g.release_chat()
    g.acquire_inspect()
    assert g.status()["busy"] == "inspect"
    g.release_inspect()
    g.acquire_archive("job1")
    assert g.status()["busy"] == "archive"
    g.release_archive()
    assert g.status()["busy"] == "idle"


def test_archive_blocks_chat():
    g = TaskGate()
    g.acquire_archive("job1")
    with pytest.raises(TaskGateError) as e:
        g.acquire_chat()
    assert "归档" in str(e.value)
    g.release_archive()
    g.acquire_chat()      # 释放后可正常问答
    g.release_chat()


def test_chat_blocks_archive():
    g = TaskGate()
    g.acquire_chat()
    with pytest.raises(TaskGateError) as e:
        g.acquire_archive("job1")
    assert "问答" in str(e.value)
    g.release_chat()
    g.acquire_archive("job1")
    g.release_archive()


def test_chat_blocks_inspect():
    g = TaskGate()
    g.acquire_chat()
    with pytest.raises(TaskGateError):
        g.acquire_inspect()
    g.release_chat()


def test_archive_blocks_inspect():
    g = TaskGate()
    g.acquire_archive("job1")
    with pytest.raises(TaskGateError):
        g.acquire_inspect()
    g.release_archive()


def test_two_archives_block_each_other():
    g = TaskGate()
    g.acquire_archive("job1")
    with pytest.raises(TaskGateError):
        g.acquire_archive("job2")
    g.release_archive()


def test_chats_can_run_concurrently():
    """问答之间仍可并发（跨平台并发是项目特性），但只算一类任务。"""
    g = TaskGate()
    g.acquire_chat()
    g.acquire_chat()
    assert g.status()["chat_active"] == 2
    g.release_chat()
    g.release_chat()
    assert g.status()["chat_active"] == 0


def test_inspect_is_reentrant_counted():
    """inspect 用计数：cookies 内部函数互调不会自锁。"""
    g = TaskGate()
    g.acquire_inspect()
    g.acquire_inspect()
    assert g.status()["inspect_active"] is True
    g.release_inspect()
    assert g.status()["inspect_active"] is True
    g.release_inspect()
    assert g.status()["inspect_active"] is False


def test_release_does_not_go_negative():
    g = TaskGate()
    g.release_chat()
    g.release_archive()
    g.release_inspect()
    assert g.status() == {"busy": "idle", "chat_active": 0,
                           "archive_job": "", "inspect_active": False,
                           "login_active": False}


# ---- login（登录窗口，独立进程 → 标记文件互斥）------------------------

def test_login_marker_rejects_chat(monkeypatch, tmp_path):
    import tutor.login_gate as lg
    from tutor.config import DATA_DIR
    marker_file = tmp_path / "login_marker.json"
    monkeypatch.setattr(lg, "MARKER", marker_file)
    # task_gate 用 `from ... import login_active` 绑进自己命名空间，必须 patch 那里
    import tutor.task_gate as tg
    monkeypatch.setattr(tg, "login_active", lambda: True)
    with pytest.raises(TaskGateError):
        tg.gate.acquire_chat()
    with pytest.raises(TaskGateError):
        tg.gate.acquire_archive("x")
    with pytest.raises(TaskGateError):
        tg.gate.acquire_inspect()
    # 登录本身不再可开
    with pytest.raises(TaskGateError):
        tg.gate.acquire_login()


def test_login_marker_pid_alive(monkeypatch, tmp_path):
    import json
    import os
    import tutor.login_gate as lg
    marker_file = tmp_path / "login_marker.json"
    monkeypatch.setattr(lg, "MARKER", marker_file)
    # 活着的 PID（自己）→ active
    marker_file.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    assert lg.login_active() is True
    # 死 PID → 清理并 inactive
    marker_file.write_text(json.dumps({"pid": 99999999}), encoding="utf-8")
    assert lg.login_active() is False
    assert not marker_file.exists()
