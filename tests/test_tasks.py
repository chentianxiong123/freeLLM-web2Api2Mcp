"""轮询任务单元测试：TaskStore 生命周期 / TTL / submit 返回 task_id。"""
import time

from tutor.tasks import TaskStore, get_task, submit


def test_task_store_lifecycle():
    ts = TaskStore()
    tid = ts.create()
    assert ts.get(tid)["status"] == "pending"
    ts.update(tid, status="done", result={"answer": "hi"})
    t = ts.get(tid)
    assert t["status"] == "done"
    assert t["result"]["answer"] == "hi"


def test_task_store_error():
    ts = TaskStore()
    tid = ts.create()
    ts.update(tid, status="error", error="boom")
    t = ts.get(tid)
    assert t["status"] == "error"
    assert t["error"] == "boom"


def test_task_store_ttl():
    ts = TaskStore(ttl=0.1)
    tid = ts.create()
    time.sleep(0.15)
    assert ts.get(tid) is None  # 过期回收


def test_submit_returns_task_id():
    tid = submit("deepseek", "hello")
    assert isinstance(tid, str) and len(tid) == 16
    t = get_task(tid)
    assert t is not None
    assert t["status"] in ("pending", "running", "error")  # 后台串行执行


def test_record_call_cached_grows_with_history(tmp_path, monkeypatch):
    """前缀缓存口径：每轮 cached = 上轮结束时的累积（新输入 + 输出）。

    用户的例子：轮1 发10 输出20 → 累积30；轮2 缓存30；轮3 缓存65。
    """
    import tutor.tasks as T

    monkeypatch.setattr(T, "_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    T._LOG.clear()

    T.record_call("metaso", "c1", "问题一", "答案一" * 5)
    T.record_call("metaso", "c1", "问题二", "答案二" * 15)
    T.record_call("metaso", "c1", "问题三", "答案三")

    a, b, c = list(reversed(T.task_log()[:3]))
    assert a["cached_tokens"] == 0                        # 首轮无历史
    # 轮2 缓存 = 轮1 的新输入 + 输出
    assert b["cached_tokens"] == (a["tokens_in"] - a["cached_tokens"]) + a["tokens_out"]
    # 轮3 缓存 = 轮2 结束时的累积
    assert c["cached_tokens"] == (
        b["cached_tokens"] + (b["tokens_in"] - b["cached_tokens"]) + b["tokens_out"])

    s = T.usage_stats()
    assert s["message_count"] == 3
    assert s["tokens_in"] == sum(x["tokens_in"] for x in (a, b, c))
    assert 0 <= s["cache_hit_rate"] <= 1


def test_record_call_cache_hit_does_not_advance_history(tmp_path, monkeypatch):
    """我方缓存命中（is_real=False）：账照记，但会话历史不推进。"""
    import tutor.tasks as T

    monkeypatch.setattr(T, "_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    T._LOG.clear()

    T.record_call("metaso", "c1", "问题一", "答案一")
    h1 = T.usage_history("c1", "metaso")
    T.record_call("metaso", "c1", "问题一", "答案一", is_real=False)   # 同问命中
    assert T.usage_history("c1", "metaso") == h1     # 历史不增长
    # 但账照记：命中那轮的 cached 等于当时的历史
    assert T.task_log()[0]["cached_tokens"] == h1
