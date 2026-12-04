"""平台配置与全局设置。

数据来源：tutor_platforms_data.json（功能性事实：各网页版平台的选择器/URL/正则，
实测回填，不含任何受版权保护的表达性代码）。本模块只做数据结构定义与加载。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = ROOT / "data"
PROFILES_DIR: Path = DATA_DIR / "profiles"
LOGS_DIR: Path = DATA_DIR / "logs"
PLATFORM_DATA: Path = ROOT / "tutor_platforms_data.json"

for _d in (DATA_DIR, PROFILES_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


@dataclass
class Provider:
    """一个网页版平台的配置（全部来自纯数据 JSON）。"""

    key: str = ""
    name: str = ""
    url: str = ""
    verified: bool = False
    input_selector: str = ""
    pick_largest_input: bool = False
    open_new_chat: bool = True
    new_chat_button_text: str = "新对话"
    new_chat_shortcut: str = "Control+j"
    send_enter: bool = True
    send_selector: str = ""
    message_list_selector: str = ""
    last_message_only: bool = False
    exclude_selectors: tuple = ()
    generating_selector: str = '[class*="loading" i]'
    anchor_normalize: bool = True
    answer_max_len: int = 4000
    supports_image: bool = False
    genimage_prefix: str = ""
    fallback_stable_rounds: int = 0
    image_referer: str = ""
    image_id_pattern: str = r"/rc_gen_image/([^?~]+)"
    headless: bool | None = None
    ready_selector: str = ""
    conversation_id_pattern: str = r"/chat/(\d+)"
    conversation_url_fmt: str = "{base}/{id}"
    logged_in_selector: str = ""
    logged_out_selector: str = ""
    answer_selector: str = ""
    models: dict = field(default_factory=dict)  # 模型/模式列表+切换（如秘塔 简洁/深入/深度研究）
    extra: dict = field(default_factory=dict)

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


def rename_platform_model(key: str, old: str, new: str) -> dict:
    """重命名模式，并同步修好引用它的心智绑定（settings.minds）。"""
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
    # 同步心智引用
    s = _settings()
    changed = False
    for kind, m in (s.get("minds") or {}).items():
        if m.get("platform") == key and m.get("model") == old:
            m["model"] = new
            changed = True
    if changed:
        _save_settings(s)
    return saved


def drop_platform_model(key: str, name: str) -> dict:
    """删除模式；正被心智引用时，引用改到该平台 default（无 default 则解绑）。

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
    s = _settings()
    changed = False
    for kind, m in (s.get("minds") or {}).items():
        if m.get("platform") == key and m.get("model") == name:
            if saved["default"]:
                m["model"] = saved["default"]
            else:
                m["platform"] = ""
                m["model"] = ""
            changed = True
    if changed:
        _save_settings(s)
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
# 心智模式默认绑定（下游暴露：search 搜索 / research 研究；用户后台可改，可都绑同一上游模式）
DEFAULT_MINDS = {
    "search":   {"platform": "metaso", "model": "简洁",   "timeout": 90},
    "research": {"platform": "metaso", "model": "深度研究", "timeout": 300},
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


def get_minds() -> dict:
    """心智→(平台, 模型, 超时) 绑定。默认 search→metaso简洁, research→metaso深度研究。
    用户后台可改（如 search/research 都绑简洁）。"""
    s = _settings().get("minds") or {}
    out = {}
    for kind, default in DEFAULT_MINDS.items():
        out[kind] = {**default, **(s.get(kind) or {})}
    return out


def set_mind(kind: str, platform: str, model: str, timeout: float) -> None:
    """设置心智绑定（kind=search/research）。"""
    s = _settings()
    s.setdefault("minds", {})
    s["minds"][kind] = {"platform": platform, "model": model, "timeout": float(timeout)}
    _save_settings(s)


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
