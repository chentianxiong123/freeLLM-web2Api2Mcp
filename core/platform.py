"""平台抽象：把 Windows / macOS / Linux 的差异收在一处，调用方完全不感知。

三平台差异：

| 差异点 | Linux | macOS | Windows |
|---|---|---|---|
| 文件锁 | fcntl.flock | fcntl.flock（Darwin 有） | msvcrt.locking / 进程内锁 |
| profile | 单一目录，Chrome 直接管 | 同左 | 同左 |
| 桌面通知 | notify-send | osascript | PowerShell NotifyIcon |
| 临时目录 | /tmp | /var/folders/... | %TEMP% |

调用方只用这里的常量/接口，不判断 sys.platform、不 import fcntl/msvcrt：
    IS_WINDOWS / IS_MACOS / IS_LINUX / PLATFORM
    ProfileLock(path, timeout)   <- 跨平台锁

> 注：旧版的「种子+工作副本+软链 / direct」profile 策略已彻底废弃，
> 现在三平台统一：单一 profile 目录，Chrome 直接读写登录态，无副本无软链。
"""

from __future__ import annotations

import sys

PLATFORM = sys.platform  # "linux" / "darwin" / "win32"
IS_WINDOWS = PLATFORM == "win32"
IS_MACOS = PLATFORM == "darwin"
IS_LINUX = PLATFORM.startswith("linux")

__all__ = [
    "PLATFORM", "IS_WINDOWS", "IS_MACOS", "IS_LINUX",
]
