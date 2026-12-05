"""Xvfb 虚拟屏管理：让有头 Chrome 跑在独立虚拟显示上，不打断用户。

为什么用 Xvfb 而不是无头 / 窗口最小化：
- 无头：UA 带 HeadlessChrome（除非伪装），且新无头在部分环境走 SwiftShader
- 窗口最小化：实测被 _human_click 的 bring_to_front 破功（窗口被拉回前台）
- Xvfb：浏览器是**有头**的（正常 UA、正常窗口行为），但窗口跑在虚拟屏上，
  真实桌面完全看不到 → 不打断用户，也不需要 JS 层伪装 UA

边缘：虚拟屏没有真 GPU，WebGL 仍可能是 SwiftShader。这是 Xvfb 的固有限制，
不是 bug（见 docs/browser-stealth.md 实测对比）。

生命周期：进程内单例，hub 启动时确保起来，进程退出时清理（best-effort）。
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

# 配置放在 data/xvfb.json：{"enabled": true, "display": ":99"}
CONF = Path(os.environ.get("FREELLM_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"))) / "xvfb.json"

_PROCESS: subprocess.Popen | None = None


def config() -> dict:
    try:
        import json
        return {"enabled": False, "display": ":99",
                **json.loads(CONF.read_text(encoding="utf-8"))}
    except Exception:  # noqa: BLE001
        return {"enabled": False, "display": ":99"}


def set_enabled(on: bool, display: str = ":99") -> dict:
    import json
    CONF.parent.mkdir(parents=True, exist_ok=True)
    d = {"enabled": bool(on), "display": display}
    CONF.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def ensure() -> str | None:
    """确保 Xvfb 在 display 上跑着；返回 DISPLAY 值。未启用/失败返回 None。"""
    global _PROCESS
    d = config()
    if not d.get("enabled"):
        return None
    display = d.get("display", ":99")
    if _PROCESS is not None and _PROCESS.poll() is None:
        return display
    # 已有人起着的 Xvfb？探测 socket
    num = display.lstrip(":").split(".")[0]
    if Path(f"/tmp/.X11-unix/X{num}").exists():
        return display
    try:
        _PROCESS = subprocess.Popen(
            ["Xvfb", display, "-screen", "0", "1920x1080x24", "-ac", "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            if Path(f"/tmp/.X11-unix/X{num}").exists():
                return display
            time.sleep(0.1)
    except Exception:  # noqa: BLE001
        pass
    return None


def stop() -> None:
    global _PROCESS
    if _PROCESS is not None and _PROCESS.poll() is None:
        _PROCESS.terminate()
        try:
            _PROCESS.wait(timeout=5)
        except Exception:  # noqa: BLE001
            _PROCESS.kill()
    _PROCESS = None
