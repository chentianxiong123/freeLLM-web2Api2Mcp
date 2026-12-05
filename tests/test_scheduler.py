"""调度核心单元测试：加权轮换/冷却/串行队列/调度器。

**没有缓存路由测试**：本项目不做本地答案缓存（上游没被问 = 零消耗，
凭空记账会污染账），故不存在 CacheRoute。
"""
import time

from tutor.scheduler import (
    Cooldown,
    RouteDecision,
    Scheduler,
    SerialQueue,
    WeightedRoundRobin,
)


# ---- 加权轮换 ----
def test_weighted_rr_round_robin():
    rr = WeightedRoundRobin()
    picks = [rr.pick({"a": 1, "b": 1, "c": 1}) for _ in range(9)]
    assert set(picks) == {"a", "b", "c"}  # 都参与
    assert len(set(picks)) == 3


def test_weighted_rr_weight_distribution():
    rr = WeightedRoundRobin()
    picks = [rr.pick({"a": 3, "b": 1}) for _ in range(40)]
    # 平滑加权：权重 3:1 → a 约 3/4
    assert picks.count("a") > picks.count("b") * 2


def test_weighted_rr_zero_weight_excluded():
    rr = WeightedRoundRobin()
    assert rr.pick({"a": 0, "b": 1}) == "b"  # 权重 0 排除
    assert rr.pick({"a": 0}) is None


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


# ---- 串行队列 ----
def test_serial_queue():
    q = SerialQueue()
    assert q.acquire() is None
    q.release()


# ---- 调度器 ----
def test_scheduler_has_no_local_cache():
    """本项目不做本地缓存：路由不查缓存、每次都真打上游。"""
    s = Scheduler()
    assert not hasattr(s, "cache")
    d = s.route("c1", "deepseek", "q")
    assert d.platform == "deepseek"
    assert not hasattr(d, "cached")


def test_scheduler_binding_no_swap_when_cooling():
    """硬绑定：指定平台冷却时也不换（绑定一辈子，不偷偷换平台）。"""
    s = Scheduler()
    s.on_error("deepseek")  # 冷却 deepseek
    d = s.route("c1", "deepseek", "q2", enabled={"deepseek": True, "doubao": True})
    assert d.platform == "deepseek"


def test_scheduler_cooldown_excludes():
    s = Scheduler(cooldown_sec=60)
    s.on_error("deepseek")  # 冷却 deepseek
    # auto 轮换：deepseek 冷却排除，选 doubao
    d = s.route("c1", "auto", "q4", enabled={"deepseek": True, "doubao": True})
    assert d.platform == "doubao"


def test_scheduler_disabled_excluded():
    s = Scheduler()
    d = s.route("c1", "auto", "q5", enabled={"deepseek": False, "doubao": True})
    assert d.platform == "doubao"  # deepseek 禁用排除
