"""调度核心：per-platform 锁 + 冷却。

- **per-platform 锁**：同平台严禁并发（风控），跨平台真并发。
  （原先是一把全局 SerialQueue：metaso 卡住时 deepseek 也排队。）
- **冷却**：平台错误 → 冷却期内不再打它（明确提示，不偷偷换平台）
- **无本地缓存**：本项目只统计「上游 token 实际归属」，不做答案去重。
  本地命中 = 上游没被问 = 零消耗；凭空记账会污染账，故直接删掉。
- **不选平台**：平台由握手时下游选定并绑定，调度器不参与选择。
"""

from __future__ import annotations

import threading
import time

from tutor.hub import BrowserHub


# ============ 冷却（Cooldown）============
class Cooldown:
    """平台错误冷却：mark_error 后冷却 cooldown_sec 不打该平台。"""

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


# ============ 平台锁（per-platform）============
class PlatformLocks:
    """每个平台一把锁：同平台串行，跨平台并发。

    同步路径用（threading.Lock），async 路径用 hub.lock（asyncio.Lock）。
    两者都保证「同一平台同时只有一个请求在跑」。
    """

    def __init__(self) -> None:
        self._m: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def get(self, platform: str) -> threading.Lock:
        with self._lock:
            if platform not in self._m:
                self._m[platform] = threading.Lock()
            return self._m[platform]


# ============ 调度器（聚合以上）============
class Scheduler:
    """平台锁 + 冷却。**不选平台**（握手时下游已选定并绑定）。

    **没有本地缓存**：本项目只做「上游 token 实际归属」的统计，
    不做答案去重——本地命中意味着上游没被问，凭空记账会污染账。
    每次调用都真实访问上游，账 = 上游真实消耗。
    """

    def __init__(self, cooldown_sec: float = 300) -> None:
        self.cooldown = Cooldown(cooldown_sec)
        self.locks = PlatformLocks()

    def lock(self, platform: str) -> threading.Lock:
        """同步路径用：某平台的串行锁。"""
        return self.locks.get(platform)

    # ---- 结果回写 ----
    def commit(self, platform: str) -> None:
        """执行成功后：清冷却。"""
        self.cooldown.clear(platform)

    def on_error(self, platform: str, cooldown_sec: float | None = None) -> None:
        """平台错误：冷却该平台（降风控）。"""
        self.cooldown.mark_error(platform, cooldown_sec)

    def status(self) -> dict:
        """调度运行态（供管理面板）：冷却中 + 持久会话池规模。"""
        from tutor.sessions import pool

        return {
            "cooling": self.cooldown.status(),
            "sessions": pool.size(),
        }


# 全局调度器实例
scheduler = Scheduler()
