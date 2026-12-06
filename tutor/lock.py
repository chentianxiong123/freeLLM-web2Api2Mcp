"""profile 会话锁：多进程互斥（MCP 工具调用 vs 登录窗口）。

跨平台抽象（调用方不感知）：
- POSIX: fcntl.flock（原实现，不改动行为）
- Windows: msvcrt.locking 锁文件首字节；msvcrt 不可用则退化为进程内 threading.Lock
  （同进程互斥仍有效，跨进程不保证——Windows 降级策略可接受）

同一 profile 同时只允许一个进程持有，避免浏览器持久化上下文冲突。
"""

from __future__ import annotations

import os
import time

from tutor.platform import IS_WINDOWS

if not IS_WINDOWS:
    import fcntl
else:
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

# 进程内锁的共享注册表：Windows 无 msvcrt 时，同一 path 必须共用同一把锁，
# 否则每个 ProfileLock 实例新建一把锁，根本不互斥（实测 bug）。
_MEM_LOCKS: dict[str, object] = {}


def _mem_lock_for(path: str):
    import threading
    if path not in _MEM_LOCKS:
        _MEM_LOCKS[path] = threading.Lock()
    return _MEM_LOCKS[path]


class ProfileLock:
    def __init__(self, path: str, timeout: float = 60.0) -> None:
        self.path = path
        self.timeout = timeout
        self._fd: int | None = None
        self._mem_lock = None
        if IS_WINDOWS and msvcrt is None:
            self._mem_lock = _mem_lock_for(path)

    def acquire(self) -> None:
        if IS_WINDOWS and msvcrt is None:
            # 进程内互斥（跨进程不保证，Windows 降级可接受）
            if not self._mem_lock.acquire(timeout=self.timeout):
                raise TimeoutError(f"获取 profile 锁超时: {self.path}")
            return

        self._fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o644)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if IS_WINDOWS:
                    # 锁文件第 0 字节 1 字节范围
                    msvcrt.locking(self._fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(self._fd)
                    self._fd = None
                    raise TimeoutError(f"获取 profile 锁超时: {self.path}")
                time.sleep(0.5)

    def release(self) -> None:
        if IS_WINDOWS and msvcrt is None:
            if self._mem_lock is not None:
                self._mem_lock.release()
            return
        if self._fd is not None:
            try:
                if IS_WINDOWS:
                    msvcrt.locking(self._fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(self._fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(self._fd)
            self._fd = None
