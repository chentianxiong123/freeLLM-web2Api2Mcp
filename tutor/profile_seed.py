"""种子 Profile 架构：种子是纯仓库，工作副本是用完即删的临时实例。

设计（见 docs/profile-seed-architecture.md）：
- 种子 data/profiles/<browser>/：只存登录态三件套 + 必要配置，永远不被 Chrome 直接打开
- 工作副本 data/profiles/<browser>_work/：从种子复制，Chrome 在这里跑
- 登录态三件套在工作副本里是 symlink → 指向种子真实文件：
  Chrome 写 cookie 就是直接写种子，实时、无回写、无滞后
- 垃圾（Cache/Service Worker/Extensions/History...）留在工作副本，关掉整个删——
  不用枚举垃圾清单，登录态就三样，不会漏

对外两个入口：
    prepare_work() -> str   复制种子 + 建软链，返回工作副本路径（幂等）
    discard_work() -> None  删工作副本（登录态已通过软链写回种子）

锁路径固定在种子上（不带 _work），保证 browser.py / hub.py / login_worker 互斥。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from tutor.config import PROFILES_DIR, get_browser
from tutor.platform import IS_WINDOWS

# 登录态三件套（+ Cookies 的 journal/wal —— SQLite 写入可能用它们）
_LOGIN_FILES = ("Cookies", "Cookies-journal", "Cookies-wal", "Cookies-shm")
_LOGIN_DIRS = ("Local Storage", "IndexedDB")
# 缓存/垃圾类目录：**不再软链**，由 Chrome 在工作副本里自己建，关掉随副本一起删。
# （曾把它们软链到项目外省空间，但用的是绝对路径 → 项目改名后全断链，Chrome 写缓存失败。
#   废弃那套，改成正常存储，简单稳健。种子里的这类残留目录/断链在 prepare_work 时清掉。）
_CACHE_DIRS = (
    "Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache",
    "ShaderCache", "GraphiteDawnCache", "OptimizationHints", "hyphen-data",
    "WidevineCdm", "Safe Browsing", "CertificateRevocation", "PKIMetadata",
    "ActorSafetyLists", "ZxcvbnData", "WasmTtsEngine", "segmentation_platform",
    "optimization_guide_model_store", "Network Action Predictor", "shared_proto_db",
    "Subresource Filter", "Dictionaries", "BrowserMetrics", "Sessions",
    "File System", "Favicons",
)


def seed_dir() -> Path:
    """种子目录（纯仓库，不被 Chrome 直接打开）。"""
    name = get_browser()
    return PROFILES_DIR / ("chromium" if name == "chromium" else name)


def work_dir() -> Path:
    """工作副本目录（Chrome 实际运行的地方）。"""
    return seed_dir().with_name(seed_dir().name + "_work")


def lock_path() -> str:
    """profile 锁路径固定在种子上，多进程互斥用。"""
    return str(seed_dir()) + ".lock"


def _link(src: Path, dst: Path) -> None:
    """把工作副本里的 src 换成指向种子 dst 的 symlink。"""
    if src.is_symlink() and src.exists():
        return
    if src.is_symlink():
        src.unlink()
    elif src.exists():
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_dir():
        src.symlink_to(dst, target_is_directory=True)
    else:
        # SQLite journal/wal 可能不存在，先建空文件让 symlink 有效
        dst.touch()
        src.symlink_to(dst)


def _clean_seed(seed: Path) -> None:
    """种子自愈：删掉缓存类残留（含历史遗留的断链），只留登录态真身。

    缓存改由 Chrome 在工作副本里正常存储，种子里不该再有它们。
    旧的软链（指向项目外的绝对路径，改名后已断）在这里一并清除。
    """
    if IS_WINDOWS:
        return
    # 断链一律删（不管是不是缓存类）
    for p in list(seed.rglob("*")):
        if p.is_symlink() and not p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    # 已知缓存类目录：删（种子不存缓存）
    for name in _CACHE_DIRS:
        for p in (seed / name, seed / "Default" / name):
            if p.is_symlink():
                try:
                    p.unlink()
                except OSError:
                    pass
            elif p.is_dir():
                shutil.rmtree(p, ignore_errors=True)


def prepare_work() -> str:
    """复制种子 → 工作副本，三件套软链回种子。幂等：已 prepared 就跳过。

    Windows 降级：直接返回种子目录（不建副本/不建链），Chrome 自己管 profile。
    """
    seed, work = seed_dir(), work_dir()
    if not seed.exists():
        raise FileNotFoundError(f"种子 profile 不存在: {seed}")

    if IS_WINDOWS:
        # 完全不管 profile：种子就是工作目录，不软链、不删副本
        seed.mkdir(parents=True, exist_ok=True)
        return str(seed)

    # 种子自愈：清掉缓存类残留 + 断链，种子只留登录态真身
    _clean_seed(seed)

    # 工作副本有断链（历史遗留）就整体重建，堵住“被断链骗过”的洞
    if work.exists():
        broken = [p for p in work.rglob("*") if p.is_symlink() and not p.exists()]
        if broken:
            shutil.rmtree(work)  # 有断链，整个重建
        else:
            links = [work / "Default" / n for n in (*_LOGIN_FILES, *_LOGIN_DIRS)]
            if all(p.is_symlink() and p.exists() for p in links):
                return str(work)  # 全部有效，幂等跳过
            shutil.rmtree(work)

    shutil.copytree(seed, work, symlinks=True,
                    ignore=shutil.ignore_patterns("Singleton*"))

    defaults = seed / "Default"
    work_default = work / "Default"
    work_default.mkdir(parents=True, exist_ok=True)

    # 文件：Cookies + SQLite journal/wal（全部链接，_link 会为不存在的建空文件）
    for name in _LOGIN_FILES:
        _link(work_default / name, defaults / name)

    # 目录：Local Storage / IndexedDB
    for name in _LOGIN_DIRS:
        src, dst = work_default / name, defaults / name
        if dst.exists():
            _link(src, dst)
        else:
            dst.mkdir(parents=True, exist_ok=True)
            _link(src, dst)

    return str(work)


def discard_work() -> None:
    """删工作副本。登录态已通过 symlink 写回种子，删它不丢数据。

    Windows 降级：不删（种子就是工作目录，删了登录态就没了）。
    """
    if IS_WINDOWS:
        return
    work = work_dir()
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)


__all__ = ["seed_dir", "work_dir", "lock_path", "prepare_work", "discard_work"]
