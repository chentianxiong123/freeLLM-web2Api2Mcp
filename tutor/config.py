"""平台配置与全局设置。

数据来源：tutor_platforms_data.json（功能性事实：各网页版平台的选择器/URL/正则，
实测回填，不含任何受版权保护的表达性代码）。本模块只做数据结构定义与加载。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
# 数据/平台文件路径可用环境变量覆盖（测试搭 mock 网站时用隔离目录，不碰真实数据）
DATA_DIR: Path = Path(os.environ.get("FREELLM_DATA_DIR", ROOT / "data"))
PROFILES_DIR: Path = DATA_DIR / "profiles"
LOGS_DIR: Path = DATA_DIR / "logs"
PLATFORM_DATA: Path = Path(
    os.environ.get("FREELLM_PLATFORM_DATA", ROOT / "tutor_platforms_data.json")
)

for _d in (DATA_DIR, PROFILES_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


@dataclass
class Provider:
    """一个网页版平台的配置（全部来自纯数据 JSON）。

    **只保留代码真正读取的字段**——声明了没人用的字段是死代码，
    会让读配置的人以为它生效了。
    """

    key: str = ""
    name: str = ""
    url: str = ""
    input_selector: str = ""
    pick_largest_input: bool = False
    open_new_chat: bool = True
    new_chat_button_text: str = "新对话"
    new_chat_shortcut: str = "Control+j"
    send_selector: str = ""
    message_list_selector: str = ""
    last_message_only: bool = False
    exclude_selectors: tuple = ()
    generating_selector: str = '[class*="loading" i]'
    anchor_normalize: bool = True
    answer_max_len: int = 4000
    fallback_stable_rounds: int = 0
    headless: bool | None = None
    ready_selector: str = ""
    conversation_id_pattern: str = r"/chat/(\d+)"
    conversation_url_fmt: str = "{base}/{id}"
    logged_in_selector: str = ""
    logged_out_selector: str = ""
    answer_selector: str = ""
    models: dict = field(default_factory=dict)  # 模型/模式列表+切换（如秘塔 简洁/深入）
    # -- 思考区 / 引用来源（对齐 OpenAI 协议的 reasoning + 检索注入）--
    # 思考区：容器选择器（折叠+展开都算）；toggle 空=不需展开（默认展开）
    thinking_selector: str = ""
    thinking_toggle_selector: str = ""
    thinking_body_selector: str = ""
    # 引用来源：条目选择器 + 每条的子字段（domain/title/snippet/date）
    sources_item_selector: str = ""
    source_fields: dict = field(default_factory=dict)
    # 展开来源的触发器（如 DeepSeek 答案下方的「N 个网页」chip）。
    # 填了且来源条目抓不到时，先点它再抓。
    sources_trigger_selector: str = ""

    @classmethod
    def from_json(cls, key: str, data: dict) -> "Provider":
        p = cls(key=key)
        for k, v in data.items():
            if hasattr(p, k) and k not in ("key",):
                setattr(p, k, v)
        return p


_cache: dict[str, Provider] | None = None


def load_providers() -> dict[str, Provider]:
    """加载全部平台配置（进程内缓存）。"""
    global _cache
    if _cache is None:
        raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
        _cache = {k: Provider.from_json(k, v) for k, v in raw.items()}
    return _cache


def reload_providers() -> None:
    """清平台配置缓存（改完 tutor_platforms_data.json 必须调，否则读到旧的）。"""
    global _cache
    _cache = None


def _write_platforms(raw: dict) -> None:
    """写回平台配置（indent=1，与原文件格式一致，避免 git diff 被缩进重排污染）。"""
    PLATFORM_DATA.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")


def platform_models(key: str) -> dict:
    """某平台支持的模式（模型）配置：{list, default, meta, selector}。"""
    p = get_provider(key)
    m = p.models or {}
    return {
        "list": list(m.get("list") or []),
        "default": m.get("default") or "",
        "meta": dict(m.get("meta") or {}),
        "selector": m.get("selector") or "",
    }


def save_platform_models(key: str, models: dict) -> dict:
    """保存某平台支持的模式（模型）配置，写回 tutor_platforms_data.json。

    只改 list / default / meta（UI 可编辑的部分）；
    selector 是驱动内部配置（CSS 选择器），不给 UI 改，原样保留。
    list 为空是合法状态（该平台无模式概念）→ 写回 models: null。
    """
    raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
    if key not in raw:
        raise KeyError(f"未知平台: {key}")
    old = raw[key].get("models") or {}
    names = [str(x).strip() for x in (models.get("list") or []) if str(x).strip()]
    if len(set(names)) != len(names):
        raise ValueError("模式名重复")
    # 空态 = 该平台无模式概念：把字段删掉（比写 null 更干净，不留痕）
    if not names:
        raw[key].pop("models", None)
        _write_platforms(raw)
        reload_providers()
        return platform_models(key)
    meta_in = models.get("meta") or {}
    meta_out = {}
    for n in names:
        old_meta = (old.get("meta") or {}).get(n) or {}
        new_meta = meta_in.get(n) or {}
        meta_out[n] = {
            "desc": str(new_meta.get("desc", old_meta.get("desc", ""))),
            "speed": str(new_meta.get("speed", old_meta.get("speed", ""))),
        }
    default = str(models.get("default") or "")
    if default not in names:
        default = names[0]
    raw[key]["models"] = {
        "list": names,
        "default": default,
        "selector": old.get("selector", ""),   # 驱动配置，UI 不改
        "meta": meta_out,
    }
    _write_platforms(raw)
    reload_providers()
    return platform_models(key)


def _resync_service_pool(transform: dict[str, list[dict] | None]) -> bool:
    """按服务候选池结构重排 settings.services（改完返回是否有改动）。

    transform: {kind: 新 pool}；值为 None 表示该服务池变空。
    """
    s = _settings()
    _services_migrated(s)
    services = _services_raw(s)
    changed = False
    for kind, new_pool in transform.items():
        cur = services.get(kind) or {}
        if new_pool is None:
            new_pool = []
        if _service_pool(kind, cur) != new_pool:
            services[kind] = {"pool": new_pool}
            changed = True
    if changed:
        s["services"] = services
        _save_settings(s)
    return changed


def rename_platform_model(key: str, old: str, new: str) -> dict:
    """重命名模式，并同步修好引用它的服务绑定（settings.services）。"""
    new = new.strip()
    if not new:
        raise ValueError("新名字不能为空")
    models = platform_models(key)
    if old not in models["list"]:
        raise ValueError(f"模式不存在: {old}")
    if new in models["list"] and new != old:
        raise ValueError(f"模式已存在: {new}")
    names = [new if n == old else n for n in models["list"]]
    meta = dict(models["meta"])
    if old in meta:
        meta[new] = meta.pop(old)
    models["list"] = names
    models["meta"] = meta
    if models["default"] == old:
        models["default"] = new
    saved = save_platform_models(key, models)
    # 同步服务候选池里对该模式的引用（多对多：逐服务逐条改）
    _resync_service_pool({
        kind: [
            {**p, "model": new} if p.get("platform") == key and p.get("model") == old else p
            for p in get_services()[kind]["pool"]
        ]
        for kind in DEFAULT_SERVICES
    })
    return saved


def drop_platform_model(key: str, name: str) -> dict:
    """删除模式；正被服务引用时，引用改到该平台 default（无 default 则解绑）。

    删到最后一个时，该平台回到「无模式概念」态（models: null）。
    """
    models = platform_models(key)
    if name not in models["list"]:
        raise ValueError(f"模式不存在: {name}")
    models["list"] = [n for n in models["list"] if n != name]
    models["meta"] = {k: v for k, v in models["meta"].items() if k != name}
    if not models["list"]:
        models["default"] = ""
    elif models["default"] == name:
        models["default"] = models["list"][0]
    saved = save_platform_models(key, models)
    # 同步服务候选池：引用了被删模式的平台 → 改到该平台 default；无 default 则退出该服务池
    out = {}
    for kind in DEFAULT_SERVICES:
        pool = get_services()[kind]["pool"]
        new_pool = []
        for p in pool:
            if p.get("platform") == key and p.get("model") == name:
                if saved["default"]:
                    new_pool.append({**p, "model": saved["default"]})
                # 无 default → 不保留（退出该服务池）
            else:
                new_pool.append(p)
        out[kind] = new_pool
    _resync_service_pool(out)
    return saved


def get_provider(key: str) -> Provider:
    providers = load_providers()
    if key not in providers:
        raise KeyError(f"未知平台: {key}（可用: {', '.join(providers)}）")
    return providers[key]


# ---------------------------------------------------------------------------
# 全局设置（data/settings.json）：浏览器选择 / 无头模式
# ---------------------------------------------------------------------------

SETTINGS_FILE: Path = DATA_DIR / "settings.json"
DEFAULT_SETTINGS = {
    "browser": "chrome",
    "headless": False,
    "mode": "persistent",  # persistent=自带profile / cdp=连真浏览器
    "connect_cdp": "",      # CDP 地址，mode=cdp 时用，如 http://127.0.0.1:9222
    "min_interval": 5.0,     # 提问最小间隔（秒，风控：串行+随机延迟）
    "max_interval": 15.0,    # 提问最大间隔（秒，随机上限）
}
# 服务模式默认绑定（下游暴露：search 搜索 / research 研究；用户后台可改，可都绑同一上游模式）
DEFAULT_SERVICES = {
    # 服务 → 候选池（多对多：一个服务可由多个平台轮流承担，路由交给 scheduler）
    # 不用长思考模式（秘塔「深入」已删）：思考期落在 stable 兜底上会误判完成
    "search":   {"pool": [{"platform": "metaso", "model": "简洁",   "timeout": 90}]},
    "research": {"pool": [{"platform": "metaso", "model": "深入",   "timeout": 300}]},
}
ALLOWED_BROWSERS = ("chrome", "msedge", "chromium")
ALLOWED_MODES = ("persistent", "cdp")


def _settings() -> dict:
    try:
        return {**DEFAULT_SETTINGS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))}
    except Exception:  # noqa: BLE001 - 设置损坏回退默认
        return dict(DEFAULT_SETTINGS)


def _save_settings(s: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def _service_pool(kind: str, raw: dict) -> list[dict]:
    """读某服务的候选池；兼容旧单平台格式（platform/model/timeout）自动迁移。"""
    if "pool" in raw:
        return [dict(p) for p in (raw.get("pool") or [])]
    if raw.get("platform"):
        return [{"platform": raw["platform"], "model": raw.get("model", ""),
                 "timeout": float(raw.get("timeout", 90))}]
    return []


def _services_raw(s: dict) -> dict:
    """读服务配置：新旧键按**池条目** union 合并，返回 {kind: {"pool": [... ]}}。

    不能整键覆盖：迁移期间旧 minds 键里未搬完的服务，会被新键静默丢掉
    （落回默认值）。所以按平台去重合并，两边都留。
    """
    merged: dict[str, list[dict]] = {}
    for src in (s.get("minds") or {}, s.get("services") or {}):
        for k, v in src.items():
            for p in _service_pool(k, v or {}):
                plat = p.get("platform")
                cur = merged.setdefault(k, [])
                if not any(c.get("platform") == plat for c in cur):
                    cur.append(p)
    return {k: {"pool": v} for k, v in merged.items()}


def _services_migrated(s: dict) -> None:
    """写入前把旧键 minds 合并进 services 并删旧键（避免新旧两键长期共存）。"""
    if "minds" in s:
        s["services"] = _services_raw(s)
        s.pop("minds", None)


def get_services() -> dict:
    """服务 → 候选池（多对多）。每个服务可被多个平台轮流承担。"""
    s = _services_raw(_settings())
    out = {}
    for kind, default in DEFAULT_SERVICES.items():
        raw = s.get(kind) or {}
        pool = _service_pool(kind, raw) if raw else [dict(x) for x in default["pool"]]
        out[kind] = {"pool": pool}
    return out


def set_service(kind: str, platform: str, model: str, timeout: float,
             on: bool = True) -> dict:
    """增/删某平台在某服务候选池中的席位（勾选/取消）。

    on=True  入池（同平台重复勾选 = 覆盖其模式/超时）
    on=False 退池
    """
    s = _settings()
    _services_migrated(s)
    s.setdefault("services", {})
    cur = _services_raw(s).get(kind) or {}
    pool = _service_pool(kind, cur)
    if on:
        pool = [p for p in pool if p.get("platform") != platform]
        pool.append({"platform": platform, "model": model, "timeout": float(timeout)})
    else:
        pool = [p for p in pool if p.get("platform") != platform]
    s["services"][kind] = {"pool": pool}
    _save_settings(s)
    return get_services()


def service_platforms(kind: str) -> list[str]:
    """某服务候选池里的平台（去重保序）。"""
    seen: list[str] = []
    for p in service_pool(kind):
        k = p.get("platform")
        if k and k not in seen:
            seen.append(k)
    return seen


def handshake_candidates() -> tuple[list[str], list[str]]:
    """握手候选：(搜索+研究都参与的平台, 只在其中一个服务里的平台)。

    一个平台要管两个服务，优先挑两个都参与的；这种为空时退到后者。
    """
    s = set(service_platforms("search"))
    r = set(service_platforms("research"))
    both = [p for p in s & r]
    rest = [p for p in list(s | r) if p not in both]
    return both, rest


def service_pool(kind: str) -> list[dict]:
    """某服务的候选池（供路由用）：[{platform, model, timeout}]。"""
    return list(get_services()[kind].get("pool") or [])


def get_browser() -> str:
    return _settings()["browser"]


def set_browser(value: str) -> None:
    if value not in ALLOWED_BROWSERS:
        raise ValueError(f"不支持的浏览器: {value}（可选: {ALLOWED_BROWSERS}）")
    s = _settings()
    s["browser"] = value
    _save_settings(s)


def get_headless() -> bool:
    return bool(_settings()["headless"])


def set_headless(flag: bool) -> None:
    s = _settings()
    s["headless"] = bool(flag)
    _save_settings(s)


def get_cdp_url() -> str:
    """CDP 连接地址；非空 = 连接已打开的真浏览器（复用其登录态）。"""
    return str(_settings().get("connect_cdp", ""))


def set_cdp_url(url: str) -> None:
    s = _settings()
    s["connect_cdp"] = url.strip()
    _save_settings(s)


def get_mode() -> str:
    """运行模式：persistent=自带profile / cdp=连真浏览器。"""
    m = str(_settings().get("mode", "persistent"))
    return m if m in ALLOWED_MODES else "persistent"


def set_mode(value: str) -> None:
    if value not in ALLOWED_MODES:
        raise ValueError(f"不支持的模式: {value}（可选: {ALLOWED_MODES}）")
    s = _settings()
    s["mode"] = value
    _save_settings(s)


def get_interval() -> tuple[float, float]:
    """提问间隔（秒）：(min, max)，每次提问前随机等待，风控降频。"""
    s = _settings()
    lo = float(s.get("min_interval", 5.0))
    hi = float(s.get("max_interval", 15.0))
    if hi < lo:
        lo, hi = hi, lo
    return lo, hi


def set_interval(min_sec: float, max_sec: float) -> None:
    s = _settings()
    s["min_interval"] = float(min_sec)
    s["max_interval"] = float(max_sec)
    _save_settings(s)


def profile_dir() -> str:
    """当前浏览器对应的持久化 profile 目录（切换浏览器互不影响）。"""
    name = get_browser()
    return str(PROFILES_DIR / ("chromium" if name == "chromium" else name))
