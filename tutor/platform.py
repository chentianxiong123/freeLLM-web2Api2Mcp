"""平台抽象：把 Windows / macOS / Linux 的差异收在一处，调用方完全不感知。

三平台差异：

| 差异点 | Linux | macOS | Windows |
|---|---|---|---|
| 文件锁 | fcntl.flock | fcntl.flock（Darwin 有） | msvcrt.locking / 进程内锁 |
| profile | 种子+工作副本+软链 | 种子+工作副本+软链（APFS 支持） | 完全不管，Chrome 自己管 |
| 桌面通知 | notify-send | osascript | PowerShell NotifyIcon |
| 临时目录 | /tmp | /var/folders/... | %TEMP% |

调用方只用这里的常量/接口，不判断 sys.platform、不 import fcntl/msvcrt：
    IS_WINDOWS / IS_MACOS / IS_LINUX / PLATFORM
    ProfileLock(path, timeout)   <- 跨平台锁
    profile_strategy()           <- "seed+work" / "direct"
"""

from __future__ import annotations

import sys

PLATFORM = sys.platform  # "linux" / "darwin" / "win32"
IS_WINDOWS = PLATFORM == "win32"
IS_MACOS = PLATFORM == "darwin"
IS_LINUX = PLATFORM.startswith("linux")

# 种子+工作副本+软链：Linux/macOS（都是 POSIX，symlink 原生）
# direct：Windows（无 symlink 权限，完全不管 profile）
PROFILE_STRATEGY = "direct" if IS_WINDOWS else "seed+work"


def profile_strategy() -> str:
    return PROFILE_STRATEGY


__all__ = [
    "PLATFORM", "IS_WINDOWS", "IS_MACOS", "IS_LINUX",
    "PROFILE_STRATEGY", "profile_strategy",
]
