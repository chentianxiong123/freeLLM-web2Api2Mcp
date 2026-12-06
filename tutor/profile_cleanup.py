"""Profile 瘦身（symlink 方案）：种子 profile 是唯一真相源，膨胀目录 symlink 到临时位置。

核心设计（解决「回写导致种子落后」问题）：
- **不复制 profile**：登录态（Cookies / Local Storage / IndexedDB）始终直接写在种子里，
  站点刷新 token / 重新登录 / 验证码后的变化立刻落盘，不存在「旧副本」问题。
- **只把膨胀目录 symlink 到 data/profile_junk/**：Cache / Code Cache / GPUCache / Dawn* /
  内置模型等写到 junk，不污染种子。Chrome 会跟随 symlink 写入（实测 5/5 保持链接，
  不会替换成真实目录）。
- 服务启动时 setup_links() 一次（幂等）；junk 可随时整体删除（下次 Chrome 自动重建）。

实测：裸 profile 4.8M → 开一次窗口看秘塔 28M（膨胀全在 junk）→ 种子仍 4.8M。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tutor.browser import profile_dir

# 会膨胀的目录：Default 子目录 + profile 顶层大组件
_LINK_DEFAULT = (
    "Cache", "Code Cache", "GPUCache", "DawnWebGPUCache", "DawnGraphiteCache",
    "GraphiteDawnCache", "BrowserMetrics", "Subresource Filter",
    "Dictionaries", "PKIMetadata", "Favicons", "Sessions",
    "Network Action Predictor", "shared_proto_db", "File System",
)
_LINK_TOP = (
    "optimization_guide_model_store", "WasmTtsEngine", "WidevineCdm",
    "CertificateRevocation", "GPUPersistentCache", "Safe Browsing",
    "ActorSafetyLists", "hyphen-data", "ZxcvbnData", "OptimizationHints",
    "segmentation_platform", "GraphiteDawnCache", "DawnWebGPUCache",
    "DawnGraphiteCache", "BrowserMetrics",
)


def junk_dir() -> Path:
    return Path(profile_dir()).parent / "profile_junk"


def _link_one(src: Path, dst: Path) -> bool:
    """把 src 指向 dst。已是有效 symlink 就跳过（幂等）；悬空链接要重建。

    悬空链接（junk 被删后）必须重建：Chrome 对悬空链接行为不一致——
    有的保持悬空（写不进缓存），有的直接替换成真实目录（种子重新膨胀）。
    """
    if src.is_symlink() and src.exists():
        return False
    if src.is_symlink():
        src.unlink()  # 悬空链接，删掉重建
    elif src.exists():
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
    dst.mkdir(parents=True, exist_ok=True)
    src.symlink_to(dst, target_is_directory=True)
    return True


def setup_links() -> dict:
    """把所有膨胀目录 symlink 到 junk。幂等：已链接的跳过。"""
    root = Path(profile_dir())
    junk = junk_dir()
    junk.mkdir(parents=True, exist_ok=True)
    created = 0
    for name in _LINK_DEFAULT:
        if _link_one(root / "Default" / name, junk / ("Default_" + name.replace(" ", "_"))):
            created += 1
    for name in _LINK_TOP:
        if _link_one(root / name, junk / name.replace(" ", "_")):
            created += 1
    return {"links_created": created, "junk": str(junk)}


def clear_junk() -> dict:
    """整体清空 junk（膨胀数据）。下次 Chrome 启动会自动重建 symlink 目标。"""
    junk = junk_dir()
    if not junk.exists():
        return {"removed": 0}
    n = sum(1 for _ in junk.rglob("*") if _.is_file())
    shutil.rmtree(junk)
    junk.mkdir(parents=True, exist_ok=True)
    return {"removed": n}


__all__ = ["setup_links", "clear_junk", "junk_dir"]
