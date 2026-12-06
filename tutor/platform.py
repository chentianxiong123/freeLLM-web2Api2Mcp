"""平台抽象：把 POSIX/Windows 的差异收在一处，调用方完全不感知。

差异只有两处：
1. 文件锁：POSIX 用 fcntl.flock；Windows 用 msvcrt.locking（或退化为进程内锁）
2. profile 策略：POSIX 用「种子 + 工作副本 + symlink」；Windows 降级为
   「完全不管 profile」——直接用种子目录当工作目录，不建副本、不建软链、不删。
   Windows 上 Chrome 自己管 profile，膨胀就膨胀（用户明确要求降级）。

对外接口（调用方只用这些，不 import fcntl/msvcrt，不判断 sys.platform）：
    IS_WINDOWS
    ProfileLock(path, timeout)   <- 跨平台锁
    profile_strategy()           <- "seed+work"（POSIX）/ "direct"（Windows）
"""

from __future__ import annotations

import sys

IS_WINDOWS = sys.platform == "win32"

# POSIX: 种子 + 工作副本 + 软链回写；Windows: 直接用种子，不管理
PROFILE_STRATEGY = "direct" if IS_WINDOWS else "seed+work"


def profile_strategy() -> str:
    return PROFILE_STRATEGY


__all__ = ["IS_WINDOWS", "PROFILE_STRATEGY", "profile_strategy"]
