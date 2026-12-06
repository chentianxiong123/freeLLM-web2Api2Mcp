"""profile 瘦身：删除 Chrome 运行时膨胀目录，保留登录态三件套。

实测（本地 data URL 反复开关）：
- 裸 profile 4.8M → 开一次窗口看秘塔 28M（Chrome 每次运行都会生成缓存/历史）
- 删 History/Cache 等目录后 → 登录态（Cookies/Local Storage/IndexedDB）完好

删除清单（纯运行时数据，网站 JS 读不到，删了对指纹无影响）：
  History / Cache / Code Cache / GPUCache / Dawn* / BrowserMetrics /
  Subresource Filter / Dictionaries / PKIMetadata / Sessions / Favicons /
  顶层 optimization_guide_model_store / WasmTtsEngine / WidevineCdm 等

保留（登录态 + 必要配置）：
  Cookies / Local Storage / IndexedDB / Preferences / Local State / 小配置

不删 Cookies —— 登录态在 Cookies 文件里（实测带 expires 的持久 cookie 删缓存后仍在）。

调用时机：login_worker 关窗后、服务启动时（都是"维护"，不是嗅探登录态）。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tutor.browser import profile_dir

# Default 子目录里纯运行时、会膨胀的部分
_DEFAULT_JUNK = (
    "History", "History-journal", "Cache", "Code Cache", "GPUCache",
    "DawnWebGPUCache", "DawnGraphiteCache", "GraphiteDawnCache",
    "BrowserMetrics", "BrowserMetrics-spare.pma", "Subresource Filter",
    "Dictionaries", "PKIMetadata", "Sessions", "Favicons",
    "Network Action Predictor", "shared_proto_db", "File System",
)

# profile 顶层的大块组件（Chrome 会自动重建，不藏登录态）
_TOP_JUNK = (
    "optimization_guide_model_store", "WasmTtsEngine", "WidevineCdm",
    "CertificateRevocation", "GPUPersistentCache", "Safe Browsing",
    "ActorSafetyLists", "hyphen-data", "ZxcvbnData", "OptimizationHints",
    "segmentation_platform", "BrowserMetrics", "GraphiteDawnCache",
    "DawnWebGPUCache", "DawnGraphiteCache",
)


def _rm(path: Path) -> bool:
    if not path.exists():
        return False
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)
    return True


def cleanup_profile() -> dict:
    """删除 profile 膨胀目录，返回 {removed: 数量, before_kb, after_kb}。"""
    root = Path(profile_dir())
    if not root.exists():
        return {"removed": 0, "before_kb": 0, "after_kb": 0, "error": "profile 不存在"}

    def size_kb() -> int:
        return sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) // 1024

    before = size_kb()
    removed = 0
    default = root / "Default"
    for name in _DEFAULT_JUNK:
        if _rm(default / name):
            removed += 1
    for name in _TOP_JUNK:
        if _rm(root / name):
            removed += 1
    # Favicons / History 等可能有 -journal / -wal 后缀
    for p in list(default.glob("History-*")) + list(default.glob("Favicons-*")):
        if _rm(p):
            removed += 1
    return {"removed": removed, "before_kb": before, "after_kb": size_kb()}


__all__ = ["cleanup_profile"]
