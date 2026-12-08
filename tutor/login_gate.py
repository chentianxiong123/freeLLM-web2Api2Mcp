"""登录标记（跨进程）：登录窗口开着 → 服务必须拒绝。

登录是独立进程（tutor/login_worker），内存闸门跨进程不可见。
用标记文件 data/login_marker.json：登录进程启动写 PID，退出删；
服务侧检查「标记存在且 PID 活着」→ 拒绝服务任务。
"""

from __future__ import annotations

import atexit
import json
import os
import time
from pathlib import Path

from tutor.config import DATA_DIR

MARKER: Path = DATA_DIR / "login_marker.json"


def _pid_alive(pid: int) -> bool:
    """进程是否存在。"""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # 存在但无权限（不是自己起的）——保守视为存活
        return True
    except OSError:
        return False


def login_active() -> bool:
    """登录窗口是否开着：标记存在且记录的 PID 还活着。

    崩溃残留的旧标记（进程已死）视为无效，自动清理。
    """
    try:
        raw = json.loads(MARKER.read_text(encoding="utf-8"))
        pid = int(raw.get("pid") or 0)
    except Exception:  # noqa: BLE001 - 文件损坏/不存在
        return False
    if not _pid_alive(pid):
        try:
            MARKER.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


class LoginMarker:
    """登录进程持有：启动 raise()，退出（含崩溃）自动 clear()。"""

    def __init__(self) -> None:
        self._raised = False

    def set(self) -> None:
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        MARKER.write_text(
            json.dumps({"pid": os.getpid(), "ts": time.time()}, ensure_ascii=False),
            encoding="utf-8",
        )
        self._raised = True
        atexit.register(self.clear)

    def clear(self) -> None:
        if not self._raised:
            return
        self._raised = False
        try:
            MARKER.unlink(missing_ok=True)
        except OSError:
            pass
