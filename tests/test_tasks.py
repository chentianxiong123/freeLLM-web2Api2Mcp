"""用量统计测试：归档时记账（core/archive.py 的 record_usage / estimate_tokens）。

运行时已零记账（record_call/usage_stats 已删）；用量在归档落盘时按 platform 累加。
"""
import json

from core.archive import estimate_tokens, record_usage


def test_estimate_tokens_basic():
    """估算口径：汉字 1 字=1 token、英文/标点 2 字=1 token，空文本=0。"""
    assert estimate_tokens("") == 0
    assert estimate_tokens("四个汉字") == 4          # 纯中文
    # 纯英文 8 字符 → 4 token（2 字符=1 token）
    assert estimate_tokens("abcdefgh") == 4
    # 混合：2 汉字(2) + 4 英文(2) = 4
    assert estimate_tokens("中文abcd") == 4
    assert estimate_tokens("x") == 1                 # 最少 1


def test_record_usage_accumulates_by_platform(tmp_path, monkeypatch):
    """归档落盘时累加：按 platform 分项 + 总账，多次追加递增。"""
    import core.archive as A

    monkeypatch.setattr(A, "USAGE_FILE", tmp_path / "usage.json")

    rec1 = {"platform": "metaso", "messages": [
        {"role": "user", "content": "四个汉字"},
        {"role": "assistant", "content": "回答内容"},
    ]}
    record_usage("metaso", rec1)
    u = json.loads(A.USAGE_FILE.read_text(encoding="utf-8"))
    assert u["message_count"] == 2
    assert u["tokens_in"] == 4                       # 四个汉字
    assert u["tokens_out"] > 0
    assert u["by_platform"]["metaso"]["tokens_in"] == 4

    # 第二条同平台追加 → 累加
    rec2 = {"platform": "metaso", "messages": [
        {"role": "user", "content": "再来一问"},
    ]}
    record_usage("metaso", rec2)
    u = json.loads(A.USAGE_FILE.read_text(encoding="utf-8"))
    assert u["message_count"] == 3
    assert u["tokens_in"] == 8                       # 4 + 4
    assert u["by_platform"]["metaso"]["message_count"] == 3

    # 不同平台分开记
    record_usage("deepseek", {"platform": "deepseek",
                              "messages": [{"role": "user", "content": "问题"}]})
    u = json.loads(A.USAGE_FILE.read_text(encoding="utf-8"))
    assert "deepseek" in u["by_platform"]
    assert u["by_platform"]["deepseek"]["tokens_in"] == 2


def test_record_usage_counts_thinking(tmp_path, monkeypatch):
    """assistant 的思考 stages 文本也计入 tokens_out。"""
    import core.archive as A

    monkeypatch.setattr(A, "USAGE_FILE", tmp_path / "usage.json")

    rec = {"platform": "metaso", "messages": [
        {"role": "assistant", "content": "答案",
         "thinking": [{"type": "text", "text": "思考内容"}]},
    ]}
    record_usage("metaso", rec)
    u = json.loads(A.USAGE_FILE.read_text(encoding="utf-8"))
    # 答案(2) + 思考(4) 都进 tokens_out
    assert u["tokens_out"] == estimate_tokens("答案") + estimate_tokens("思考内容")


def test_record_usage_skips_empty(tmp_path, monkeypatch):
    """无消息的记录不写账（避免空记录污染统计）。"""
    import core.archive as A

    monkeypatch.setattr(A, "USAGE_FILE", tmp_path / "usage.json")
    record_usage("metaso", {"platform": "metaso", "messages": []})
    assert not A.USAGE_FILE.exists()


def test_query_tasks_pagination_and_filters():
    """任务分页查询：分页/状态/平台/关键词/排序/统计都在服务端。"""
    import core.tasks as T

    saved = list(T._LOG)
    try:
        rows = [{
            "task_id": f"t{i}", "platform": "metaso" if i % 2 == 0 else "sensetime",
            "status": "done" if i % 2 == 0 else "error",
            "ts": 1000.0 + i, "duration_ms": (i + 1) * 100,
            "consumer": f"tok-{i}", "client_name": "pi" if i == 3 else "",
            "model": "深入", "error": "boom" if i % 2 else "", "url": "",
        } for i in range(5)]
        T._LOG[:] = rows
        r = T.query_tasks(page=2, page_size=2)
        assert r["total"] == 5 and r["pages"] == 3 and r["page"] == 2
        assert [x["task_id"] for x in r["items"]] == ["t2", "t1"]  # 默认最新在前
        assert r["stats"] == {"total": 5, "error": 2, "done": 3}
        assert r["options"]["platforms"] == ["metaso", "sensetime"]

        r = T.query_tasks(status="error", platform="sensetime")
        assert [x["task_id"] for x in r["items"]] == ["t3", "t1"]

        r = T.query_tasks(q="PI")  # 关键词大小写不敏感，匹配 client_name
        assert [x["task_id"] for x in r["items"]] == ["t3"]

        r = T.query_tasks(sort="duration_ms", order="asc", page_size=2)
        assert [x["task_id"] for x in r["items"]] == ["t0", "t1"]

        r = T.query_tasks(since=1003.0)
        assert r["total"] == 2

        r = T.query_tasks(page=99, page_size=2)  # 越界页回落最后一页
        assert r["page"] == 3

        # 日期区间 / 客户端 / 模型 / 最小耗时 / 筛选后统计
        r = T.query_tasks(since=1001.0, until=1003.0)
        assert [x["task_id"] for x in r["items"]] == ["t3", "t2", "t1"]
        assert r["filtered_stats"]["total"] == 3
        assert r["filtered_stats"]["error"] == 2
        assert r["filtered_stats"]["avg_duration_ms"] == 300
        assert r["filtered_stats"]["max_duration_ms"] == 400
        assert r["options"]["client_names"] == ["pi"]
        assert r["options"]["consumers"] == [f"tok-{i}" for i in range(5)]
        assert T.query_tasks(client_name="pi")["total"] == 1
        assert T.query_tasks(consumer="tok-2")["total"] == 1
        assert T.query_tasks(model="深入")["total"] == 5
        assert T.query_tasks(min_duration_ms=400)["total"] == 2
    finally:
        T._LOG[:] = saved


def test_clear_tasks_modes(tmp_path, monkeypatch):
    """清理：全清需确认串、按筛选删、按日期删、预览数与实际删数一致。"""
    import core.tasks as T

    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    saved = list(T._LOG)
    try:
        rows = [{
            "task_id": f"c{i}", "platform": "metaso",
            "status": "error" if i < 2 else "done",
            "ts": 1000.0 + i * 100, "duration_ms": 100,
            "consumer": "tok", "client_name": "", "model": "",
            "error": "x" if i < 2 else "", "url": "",
        } for i in range(4)]
        T._LOG[:] = rows

        import pytest
        with pytest.raises(ValueError):
            T.clear_tasks(mode="all")  # 无确认串不许全清
        assert T.preview_clear(mode="filtered", status="error")["matched"] == 2
        r = T.clear_tasks(mode="filtered", status="error")
        assert r == {"deleted": 2, "remaining": 2}
        assert T.preview_clear(mode="before", before=1250.0)["matched"] == 1  # 剩 c2(ts=1200)、c3(ts=1300)：<1250 只有 c2
        r = T.clear_tasks(mode="before", before=1250.0)
        assert r == {"deleted": 1, "remaining": 1}
        r = T.clear_tasks(mode="all", confirm="CLEAR")
        assert r == {"deleted": 1, "remaining": 0}
        assert T._LOG == []
    finally:
        T._LOG[:] = saved
