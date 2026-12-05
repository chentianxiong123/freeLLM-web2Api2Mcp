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


def test_record_call_history_always_advances(tmp_path, monkeypatch):
    """每次调用都真打上游 → history 必然推进（无本地缓存分支）。"""
    import tutor.tasks as T

    monkeypatch.setattr(T, "_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    T._LOG.clear()

    T.record_call("metaso", "c1", "问题一", "答案一")
    h1 = T.usage_stats()["history"]["c1:metaso:"]
    assert h1 > 0

    T.record_call("metaso", "c1", "问题一", "答案一")   # 同问也真打上游
    h2 = T.usage_stats()["history"]["c1:metaso:"]
    assert h2 > h1          # 历史推进
    assert T.task_log()[0]["cached_tokens"] == h1  # 本轮 cached = 上轮结束时的历史


def test_record_call_thinking_and_sources(tmp_path, monkeypatch):
    """思考区计入输出（reasoning）；引用来源计入输入（检索注入）。"""
    import tutor.tasks as T

    monkeypatch.setattr(T, "_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(T, "_LOG_FILE", tmp_path / "tasks.json")
    T._LOG.clear()

    T.record_call("metaso", "c1", "问题", "答案",
                  thinking="搜索到15条结果。" + "推理" * 50,
                  sources=[{"title": "标题", "snippet": "摘要" * 50,
                            "url": "https://x.com", "date": "2025-01-01"}])
    log = T.task_log()[0]
    assert log["thinking_tokens"] > 0        # 思考区 → 输出
    assert log["sources_count"] == 1

    s = T.usage_stats()
    assert s["thinking_tokens"] == log["thinking_tokens"]
    assert s["retrieved_tokens"] > 0         # 引用来源 → 输入
    # 检索注入只在新输入里，不进 cached（cached = 纯历史）
    assert log["cached_tokens"] == 0
    assert log["tokens_in"] > log["cached_tokens"]

