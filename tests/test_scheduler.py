"""调度核心单元测试：per-platform 锁 / 冷却。

**没有加权轮换测试**：平台不再由调度器选（握手时下游选定并绑定），
所以没有 WeightedRoundRobin、没有 RouteDecision、没有全局 SerialQueue。
**没有缓存路由测试**：本项目不做本地答案缓存（上游没被问 = 零消耗，
凭空记账会污染账）。
"""
import threading
import time

from tutor.scheduler import Cooldown, Scheduler


# ---- 冷却 ----
def test_cooldown_mark_is_cooling():
    c = Cooldown(cooldown_sec=60)
    assert not c.is_cooling("deepseek")
    c.mark_error("deepseek")
    assert c.is_cooling("deepseek")
    c.clear("deepseek")
    assert not c.is_cooling("deepseek")


def test_cooldown_expire():
    c = Cooldown(cooldown_sec=0.1)
    c.mark_error("kimi")
    assert c.is_cooling("kimi")
    time.sleep(0.15)
    assert not c.is_cooling("kimi")  # 到期恢复


# ---- per-platform 锁 ----
def test_platform_lock_is_per_platform():
    """同平台同一把锁；不同平台不同锁。"""
    s = Scheduler()
    assert s.lock("deepseek") is s.lock("deepseek")
    assert s.lock("deepseek") is not s.lock("doubao")


def test_platform_lock_serializes_same_platform():
    """同平台：第二个必须等第一个（不并发）。"""
    s = Scheduler()
    lock = s.lock("deepseek")
    order: list[str] = []

    def worker(name: str) -> None:
        with lock:
            order.append(f"{name}-in")
            time.sleep(0.05)
            order.append(f"{name}-out")

    t1 = threading.Thread(target=worker, args=("a",))
    t2 = threading.Thread(target=worker, args=("b",))
    t1.start(); t2.start()
    t1.join(); t2.join()
    # 一定是一进一出完整交错（没有 a-in a-in 那种并发）
    assert order[0].endswith("-in") and order[1].endswith("-out")


def test_platform_lock_different_platforms_concurrent():
    """跨平台不互斥：两个平台能同时持有锁。"""
    s = Scheduler()
    l1, l2 = s.lock("deepseek"), s.lock("doubao")
    got: list[str] = []
    both = threading.Barrier(2, timeout=3)

    def worker(name: str, lock) -> None:
        with lock:
            both.wait()  # 两个都拿到锁才能过（超时=没并发=失败）
            got.append(name)

    t1 = threading.Thread(target=worker, args=("a", l1))
    t2 = threading.Thread(target=worker, args=("b", l2))
    t1.start(); t2.start()
    t1.join(timeout=5); t2.join(timeout=5)
    assert sorted(got) == ["a", "b"]


# ---- 调度器 ----
def test_scheduler_has_no_local_cache():
    """本项目不做本地缓存：每次都真打上游。"""
    s = Scheduler()
    assert not hasattr(s, "cache")


def test_scheduler_has_no_platform_picking():
    """平台不再由调度器选（握手时下游选定）。"""
    s = Scheduler()
    assert not hasattr(s, "route")
    assert not hasattr(s, "pick_idle")
    assert not hasattr(s, "idle_map")
    assert not hasattr(s, "queue")  # 全局串行队列已删（改 per-platform 锁）


def test_scheduler_cooldown_commit_clears():
    s = Scheduler(cooldown_sec=60)
    s.on_error("deepseek")
    assert s.cooldown.is_cooling("deepseek")
    s.commit("deepseek")
    assert not s.cooldown.is_cooling("deepseek")


def test_scheduler_status():
    s = Scheduler()
    st = s.status()
    assert "cooling" in st and "sessions" in st
    assert "queue_busy" not in st  # 全局队列没了
