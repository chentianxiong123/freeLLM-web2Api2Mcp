"""调度核心：加权轮换 + 冷却 + 串行队列。

- 严格串行：一次只处理一个请求（绝不并发）
- 加权轮换：多供应商平滑加权轮换（降风控）
- 冷却：平台错误（408/5xx）→ 冷却期不选该平台
- **无本地缓存**：本项目只统计「上游 token 实际归属」，不做答案去重。
  本地命中 = 上游没被问 = 零消耗；凭空记账会污染账，故直接删掉。
- 会话真相在持久会话池（tutor/sessions.py），调度器不维护会话映射
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

# ============ 会话映射 ============
# 唯一真相在持久会话池（tutor/sessions.py，落盘 data/sessions.json，键 consumer+会话槽）。
# 之前还有个内存 SessionAffinity（consumer+platform → cid，TTL 回收）——
# 它和会话池重复，且键是「平台」：同一 token 的 search/research 在同一平台时
# 会互相覆盖（两个服务串会话）。所以删掉，只留会话池一份真相。


# ============ 平滑加权轮换（WeightedRoundRobin）============
class WeightedRoundRobin:
    """多供应商平滑加权轮换（nginx smooth weighted round-robin）。

    weight>0 才参与；weight=0 排除；候选带 weight 权重。
    """

    def __init__(self) -> None:
        self._state: dict[str, list[int]] = {}  # key -> [current, weight]
        self._lock = threading.Lock()

    def _key(self, provider: str, model: str) -> str:
        return f"{provider}\x1f{model}"

    def pick(self, candidates: dict[str, int], model: str = "") -> str | None:
        """从 {provider: weight} 候选里平滑加权选一个，返回 provider。"""
        positive = {p: w for p, w in candidates.items() if w > 0}
        if not positive:
            return None
        total = sum(positive.values())
        best, best_key = None, None
        with self._lock:
            for provider, weight in positive.items():
                key = self._key(provider, model)
                st = self._state.setdefault(key, [0, weight])
                st[0] += weight
                if best is None or st[0] > self._state[self._key(best, model)][0]:
                    best, best_key = provider, key
            if best is not None:
                self._state[best_key][0] -= total
                if len(self._state) > 4096:
                    self._state.clear()
        return best

    def reset(self, provider: str) -> None:
        with self._lock:
            for key in list(self._state):
                if key.split("\x1f")[0] == provider:
                    del self._state[key]


# ============ 冷却（Cooldown）============
class Cooldown:
    """平台错误冷却：mark_error 后冷却 cooldown_sec 不选该平台。"""

    def __init__(self, cooldown_sec: float = 300) -> None:
        self._cooldown = cooldown_sec
        self._m: dict[str, float] = {}  # platform -> until
        self._lock = threading.Lock()

    def mark_error(self, platform: str, cooldown_sec: float | None = None) -> None:
        sec = cooldown_sec if cooldown_sec is not None else self._cooldown
        with self._lock:
            self._m[platform] = time.time() + sec

    def is_cooling(self, platform: str) -> bool:
        with self._lock:
            until = self._m.get(platform)
            if until is None:
                return False
            if time.time() > until:
                del self._m[platform]
                return False
            return True

    def clear(self, platform: str) -> None:
        with self._lock:
            self._m.pop(platform, None)

    def status(self) -> dict[str, float]:
        """冷却中的平台 → 剩余秒数（供管理面板）。"""
        now = time.time()
        with self._lock:
            out = {}
            for p, until in self._m.items():
                if now < until:
                    out[p] = round(until - now, 1)
                else:
                    del self._m[p]
            return out


# ============ 串行队列（SerialQueue）============
class SerialQueue:
    """严格串行：一次只执行一个任务（绝不并发）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def acquire(self) -> None:
        self._lock.acquire()

    def release(self) -> None:
        self._lock.release()

    def __enter__(self) -> "SerialQueue":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


# ============ 调度器（聚合以上）============
@dataclass
class RouteDecision:
    """调度决策结果。"""
    platform: str
    conversation_id: str = ""


class Scheduler:
    """调度器：平台轮换(排除冷却) → 串行执行。

    **没有本地缓存**：本项目只做「上游 token 实际归属」的统计，
    不做答案去重——本地命中意味着上游没被问，凭空记账会污染账。
    每次调用都真实访问上游，账 = 上游真实消耗。
    """

    def __init__(
        self,
        cooldown_sec: float = 300,
    ) -> None:
        self.rr = WeightedRoundRobin()
        self.cooldown = Cooldown(cooldown_sec)
        self.queue = SerialQueue()

    # ---- 路由（选平台）----
    def route(
        self,
        consumer: str,
        platform: str,
        prompt: str,
        enabled: dict[str, bool] | None = None,
        weights: dict[str, int] | None = None,
    ) -> RouteDecision:
        """调度一个请求：选平台（加权轮换，排除冷却/禁用）。"""
        # 选平台
        if platform == "auto":
            platform = self._pick_platform(enabled or {}, weights or {})
            if not platform:
                return RouteDecision(platform, conversation_id="")
        elif platform:
            # 硬绑定：指定了就用它，不换。冷却也等它恢复（握手时已按「未冷却」挑过），
            # 不因为冷却而偷偷换到别的平台（那会打破「绑定一辈子」）。
            pass

        # 会话真相在持久会话池（按 consumer+会话槽 存），路由不维护会话映射
        return RouteDecision(platform)

    def pick_idle(self, candidates: dict[str, bool],
               weights: dict[str, int] | None = None) -> str | None:
        """挑一个空闲平台（已启用+已登录+未冷却），池内加权轮换。

        候选范围由 candidates 决定（不在里面的不参与）。
        """
        return self._pick_platform(candidates or {}, weights or {})

    def idle_map(self) -> dict[str, bool]:
        """可参与轮换的平台：已启用+已登录（未冷却在 _pick_platform 里排除）。"""
        from tutor.hub import _state as hub_state
        from tutor.config import load_providers

        s = hub_state()
        return {
            k: bool(s.get("enabled", {}).get(k, False) and s.get("login", {}).get(k))
            for k in load_providers()
        }

    def _pick_platform(
        self, enabled: dict[str, bool], weights: dict[str, int]
    ) -> str | None:
        """从启用且未冷却的平台里加权轮换选一个。"""
        candidates = {}
        for platform, on in enabled.items():
            if on and not self.cooldown.is_cooling(platform):
                candidates[platform] = weights.get(platform, 1)
        return self.rr.pick(candidates)

    # ---- 结果回写 ----
    def commit(self, platform: str) -> None:
        """执行成功后：清冷却（会话映射由持久会话池负责）。"""
        self.cooldown.clear(platform)

    def on_error(self, platform: str, cooldown_sec: float | None = None) -> None:
        """平台错误：冷却该平台（降风控）。"""
        self.cooldown.mark_error(platform, cooldown_sec)

    def status(self) -> dict:
        """调度运行态（供管理面板）：冷却中 + 持久会话池规模 + 队列忙闲。"""
        from tutor.sessions import pool

        return {
            "cooling": self.cooldown.status(),
            "sessions": pool.size(),
            "queue_busy": not self.queue._lock.locked(),
        }


# 全局调度器实例
scheduler = Scheduler()
