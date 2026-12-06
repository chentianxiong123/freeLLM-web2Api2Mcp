"""登录：起独立进程弹「系统 Chrome」到平台页，人工登录后关窗。"""

from __future__ import annotations

import subprocess
import sys

from tutor.config import ROOT, get_provider
from tutor.platform import IS_WINDOWS


def start_login(key: str, mode: str = "login") -> dict:
    """校验平台并启动登录窗口子进程（独立进程，复用本机浏览器）。"""
    spec = get_provider(key)
    log_f = open(ROOT / "data" / "logs" / "login.log", "a", encoding="utf-8")
    # start_new_session 是 POSIX 参数，Windows 的 Popen 不支持（会报错）
    popen_kw = {} if IS_WINDOWS else {"start_new_session": True}
    subprocess.Popen(
        [sys.executable, "-m", "tutor.login_worker", key, "--mode", mode],
        cwd=str(ROOT),
        stdout=log_f,
        stderr=log_f,
        **popen_kw,
    )
    return {"ok": True, "key": key, "name": spec.name, "mode": mode}
