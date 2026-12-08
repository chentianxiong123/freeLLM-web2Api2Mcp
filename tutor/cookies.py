"""登录态（cookie/localStorage）导出与导入。

用途：
- export_state：把当前会话登录态导出为 JSON（storage_state 格式）。
  在 CDP 模式下 = 导出「真浏览器」的真 cookie（Playwright 通过 CDP 自动解密，明文）；
  在 persistent 模式 = 导出自己 profile 的登录态。可跨机/备份。
- import_state：把导出的登录态注入到会话（add_cookies），换机恢复登录。
- get_cookies：读取当前会话明文 cookie（含登录态）。
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from urllib.parse import urlparse

from tutor.browser import BrowserSession
from tutor.task_gate import gate
from tutor.config import DATA_DIR, load_providers

DEFAULT_EXPORT = DATA_DIR / "login_state_export.json"

def _inspect_gate(fn):
    """Cookie 操作走全局闸门（inspect 类）。

    原因：BrowserSession 会**另起一个 Chrome 进程**打开同一个 profile 目录，
    而 hub 的常驻浏览器正占着它 —— 两个 Chrome 抢同一 profile 会互杀
    （实测 TargetClosedError）。闸门保证同一时间只有一类任务在跑。
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        gate.acquire_inspect()
        try:
            return fn(*args, **kwargs)
        finally:
            gate.release_inspect()
    return wrapper


STATE_DIR = DATA_DIR / "state"  # per-platform 导出目录


@_inspect_gate
def export_state(path: str = "") -> str:
    """导出当前会话登录态为 JSON（storage_state 格式），返回路径。"""
    path = path or str(DEFAULT_EXPORT)
    bs = BrowserSession()
    with bs.session() as ctx:
        ctx.storage_state(path=path)
    return path


@_inspect_gate
def import_state(path: str) -> int:
    """从导出的 JSON 注入登录态（add_cookies），返回注入 cookie 数。"""
    data = json.loads(open(path, encoding="utf-8").read())
    cookies = data.get("cookies", [])
    bs = BrowserSession()
    with bs.session() as ctx:
        if cookies:
            ctx.add_cookies(cookies)
    return len(cookies)


@_inspect_gate
def get_cookies(domain: str = "") -> list[dict]:
    """读取当前会话明文 cookie（可按域名过滤）。"""
    bs = BrowserSession()
    with bs.session() as ctx:
        cookies = ctx.cookies()
    if domain:
        cookies = [c for c in cookies if domain in c.get("domain", "")]
    return cookies


# ---------- 细颗粒度：按平台归类/导出/导入/增删 ----------


def _host(url: str) -> str:
    return urlparse(url).netloc.lower()


def _match(cdomain: str, host: str) -> bool:
    """cookie 域与平台 host 是否匹配（含子域）。"""
    c = cdomain.lstrip('.').lower()
    h = host.lower()
    if not c or not h:
        return False
    return c == h or c.endswith('.' + h) or h.endswith('.' + c)


@_inspect_gate
def platform_cookie_map() -> dict[str, dict]:
    """按平台归类当前 cookie。返回 {key: {platform, cookies, domains}}。

    一个 cookie 可能属多个平台（如 .tencent.com），取 host 最长匹配优先。
    """
    providers = load_providers()
    bs = BrowserSession()
    with bs.session() as ctx:
        all_cookies = ctx.cookies()
    result: dict[str, dict] = {}
    for key, p in providers.items():
        host = _host(p.url)
        matched = [c for c in all_cookies if _match(c.get("domain", ""), host)]
        # 剔除被更具体的平台“占走”的 cookie（host 更长者优先）
        own = []
        for c in matched:
            cd = c.get("domain", "").lstrip('.').lower()
            if any(
                _host(q.url) != host
                and _match(cd, _host(q.url))
                and len(_host(q.url)) > len(host)
                for q in providers.values()
            ):
                continue
            own.append(c)
        result[key] = {
            "platform": key,
            "name": p.name,
            "host": host,
            "count": len(own),
            "cookies": [{"name": c["name"], "domain": c.get("domain", ""), "path": c.get("path", "/"),
                          "expires": c.get("expires"), "value_len": len(c.get("value", ""))}
                         for c in own],
        }
    return result


def _cookie_path(key: str) -> str:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    return str(STATE_DIR / f"{key}.json")


@_inspect_gate
def export_platform(key: str) -> dict:
    """导出单个平台的登录态（storage_state 格式），返回 {path, count}。"""
    providers = load_providers()
    host = _host(providers[key].url)
    bs = BrowserSession()
    with bs.session() as ctx:
        own = [c for c in ctx.cookies() if _match(c.get("domain", ""), host)]
        path = _cookie_path(key)
        ctx.storage_state(path=path)
        # storage_state 只存页面访问过的域，我们只关心平台域
    return {"ok": True, "path": path, "count": len(own), "host": host}


@_inspect_gate
def import_platform(key: str) -> int:
    """从 per-platform 导出文件注入登录态，返回注入 cookie 数。"""
    path = _cookie_path(key)
    if not __import__("os").path.exists(path):
        raise FileNotFoundError(f"无导出文件: {path}")
    data = json.loads(open(path, encoding="utf-8").read())
    cs = data.get("cookies", [])
    bs = BrowserSession()
    with bs.session() as ctx:
        if cs:
            ctx.add_cookies(cs)
    return len(cs)


@_inspect_gate
def delete_cookie(key: str, name: str, domain: str) -> bool:
    """删除平台下某个 cookie。"""
    bs = BrowserSession()
    with bs.session() as ctx:
        ctx.remove_cookies([{"name": name, "domain": domain}])
    return True


@_inspect_gate
def add_cookie(key: str, name: str, value: str, domain: str, path: str = "/") -> bool:
    """手动加一个 cookie。"""
    bs = BrowserSession()
    with bs.session() as ctx:
        ctx.add_cookies([{
            "name": name, "value": value, "domain": domain, "path": path,
            "httpOnly": False, "secure": False, "sameSite": "Lax",
        }])
    return True


# ---------- Cookie 保险箱：单平台多账号命名快照 + 替换式切换 ----------
#
# 与 export_platform/import_platform 的区别：
# - 那份是单平台唯一文件，import 是 add_cookies（叠加），做不到账号切换
# - 这里按「平台 + 名字」存多份，switch 是**先删光该平台 cookie 再导入**（替换），
#   真正做到「切出当前账号 / 切入另一个账号」，且不动其他平台。
# 全部共用一份 profile/cookie 仍是默认；保险箱只在用户显式切换时生效。

VAULT_DIR = STATE_DIR / "vault"


def _safe_name(name: str) -> str:
    """快照名只接受安全文件名字符，防路径穿越。"""
    import re
    if not name or len(name) > 60:
        raise ValueError("快照名不能为空且不超过 60 字符")
    safe = re.sub(r'[^\w\u4e00-\u9fff\-]', '_', name)
    if safe in (".", ".."):
        raise ValueError("非法快照名")
    return safe


def _vault_path(key: str, name: str) -> Path:
    p = VAULT_DIR / _safe_name(key) / f"{_safe_name(name)}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _platform_cookies(ctx, key: str) -> list[dict]:
    host = _host(load_providers()[key].url)
    return [c for c in ctx.cookies() if _match(c.get("domain", ""), host)]


@_inspect_gate
def vault_save(key: str, name: str) -> dict:
    """把当前浏览器里该平台的 cookie 存成命名快照。"""
    load_providers()[key]  # key 校验
    bs = BrowserSession()
    with bs.session() as ctx:
        own = _platform_cookies(ctx, key)
    p = _vault_path(key, name)
    p.write_text(json.dumps({"cookies": own, "origins": []}, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return {"ok": True, "key": key, "name": name, "count": len(own), "path": str(p)}


def vault_list(key: str) -> dict:
    """列出该平台所有快照（名字 + cookie 数 + 修改时间）。"""
    load_providers()[key]
    d = VAULT_DIR / _safe_name(key)
    items = []
    if d.exists():
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                n = len(data.get("cookies", []))
            except Exception:
                n = -1
            items.append({"name": f.stem, "count": n, "mtime": f.stat().st_mtime})
    return {"ok": True, "key": key, "vaults": items}


@_inspect_gate
def vault_switch(key: str, name: str) -> dict:
    """替换式切换：删光当前该平台 cookie → 导入快照。不动其他平台。"""
    load_providers()[key]
    p = _vault_path(key, name)
    if not p.exists():
        raise FileNotFoundError(f"无快照: {key}/{name}")
    data = json.loads(p.read_text(encoding="utf-8"))
    incoming = data.get("cookies", [])
    bs = BrowserSession()
    with bs.session() as ctx:
        # 删当前该平台所有 cookie（按 host 匹配），只动这一家
        current = _platform_cookies(ctx, key)
        if current:
            ctx.remove_cookies([{"name": c["name"], "domain": c.get("domain", "")}
                                for c in current])
        if incoming:
            ctx.add_cookies(incoming)
    return {"ok": True, "key": key, "name": name, "removed": len(current),
            "loaded": len(incoming), "need_reload": True}


def vault_delete(key: str, name: str) -> dict:
    """删除一份快照文件。"""
    p = _vault_path(key, name)
    if not p.exists():
        raise FileNotFoundError(f"无快照: {key}/{name}")
    p.unlink()
    return {"ok": True, "key": key, "name": name}
