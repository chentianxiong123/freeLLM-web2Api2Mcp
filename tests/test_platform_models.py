"""平台「无模式 → 加模式 → 删到空」应字节级还原（用户关注的回归）。

用子进程跑（config.PLATFORM_DATA 在 import 时读 env，子进程隔离最干净，
避免污染其它测试的 config 单例）。文件用 tmp 副本，绝不碰真实
tutor_platforms_data.json。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent

_CODE = """
import json
import core.config as c

raw = json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))
key = next(k for k, v in raw.items() if "models" not in v)
before = c.PLATFORM_DATA.read_bytes()

# 无模式平台 → 加两个模式
saved = c.save_platform_models(key, {
    "list": ["A", "B"], "default": "A",
    "meta": {"A": {"desc": "快"}, "B": {"desc": "慢"}},
})
assert saved["list"] == ["A", "B"], saved
assert saved["default"] == "A", saved
assert saved["selector"] == (raw[key].get("models") or {}).get("selector", ""), \
    "selector 是驱动配置，UI 不改，应原样保留"

# 加模式后文件确实变了
assert c.PLATFORM_DATA.read_bytes() != before, "加模式后文件应变化"

# 删掉 B → default 回落 A
saved = c.drop_platform_model(key, "B")
assert saved["list"] == ["A"] and saved["default"] == "A", saved

# 删掉最后一个 A → 回到无模式概念态（models 字段删除）
saved = c.drop_platform_model(key, "A")
assert saved["list"] == [] and saved["default"] == "", saved
assert "models" not in json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))[key]

# 字节级完全还原
assert c.PLATFORM_DATA.read_bytes() == before, "加/删模式后文件应字节级还原"
print("OK")
"""


def test_model_roundtrip_byte_identical(tmp_path: Path) -> None:
    data = tmp_path / "platforms.json"
    data.write_bytes((PROJ / "tutor_platforms_data.json").read_bytes())
    env = dict(os.environ, AIWEB2MCP_PLATFORM_DATA=str(data))
    r = subprocess.run(
        [sys.executable, "-c", _CODE], cwd=PROJ, env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"stderr:\n{r.stderr}"
    assert "OK" in r.stdout


def test_selector_never_editable(tmp_path: Path) -> None:
    """selector（驱动内部配置）UI 永不改写：加/删模式后原值保留。"""
    data = tmp_path / "platforms.json"
    data.write_bytes((PROJ / "tutor_platforms_data.json").read_bytes())
    env = dict(os.environ, AIWEB2MCP_PLATFORM_DATA=str(data))
    code = _CODE.replace('print("OK")', '') + """
import json
import core.config as c
raw = json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))
key = next(k for k, v in raw.items() if "models" not in v)
c.save_platform_models(key, {"list": ["X"], "default": "X"})
saved = json.loads(c.PLATFORM_DATA.read_text(encoding="utf-8"))[key]["models"]
assert saved.get("selector") == "", saved
print("OK")
"""
    r = subprocess.run(
        [sys.executable, "-c", code], cwd=PROJ, env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"stderr:\n{r.stderr}"
    assert "OK" in r.stdout
