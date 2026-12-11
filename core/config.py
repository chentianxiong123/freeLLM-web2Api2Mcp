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
DATA_DIR: Path = Path(os.environ.get("AIWEB2MCP_DATA_DIR", ROOT / "data"))
PROFILES_DIR: Path = Path(
    os.environ.get("AIWEB2MCP_PROFILES_DIR", DATA_DIR / "profiles")
)
LOGS_DIR: Path = DATA_DIR / "logs"
# profile 根目录可配置（默认 data/profiles）：单一目录 <browser>/，Chrome 直接在里头跑、
# 直接读写登录态。没有种子/副本/软链那套（已彻底废弃）。
PLATFORM_DATA: Path = Path(
    os.environ.get("AIWEB2MCP_PLATFORM_DATA", ROOT / "tutor_platforms_data.json")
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
    desc: str = ""  # 极简能力说明，由用户在平台配置里自己填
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
    # 快速模式（仅 mock/测试用）：关拟人延迟/缩短等待。真实平台默认关。
    fast_mode: bool = False
    headless: bool | None = None
    ready_selector: str = ""
    conversation_id_pattern: str = r"/chat/(\d+)"
    conversation_url_fmt: str = "{base}/{id}"
    logged_in_selector: str = ""
    logged_out_selector: str = ""
    answer_selector: str = ""
    # ── 能力选择：严格按维度分类（见 docs/platform-models-paradigm.md）──
    # 模型（model）= 唯一互斥维度：主体能力档，同一时刻只有一个生效。
    #   如秘塔 简洁/深入/深度研究；商汤 SenseNova-V6.5-Pro/-Video-Beta（视频能力是模型本身）。
    # 选型（options）= 多个独立维度，每个维度内部单选、维度之间可叠加：
    #   - type=toggle：开关型（值如 开/关），多个开关可同时开，如商汤 深度思考、联网。
    #   - type=single：范围型（值如 全网/文库/学术），维度内互斥单选，如秘塔 搜索范围。
    # 禁用项（disabled）= 未维护的模型或选型值：列出来占位（控制台看得见），但不可选；
    #   选中 → 明确报 NOT_MAINTAINED，不静默跑偏。禁用判定 = 不在 `maintained` 列表里。
    models: dict = field(default_factory=dict)  # 互斥维度：list / default / maintained / selector
    options: dict = field(default_factory=dict)  # 独立维度集：{名: type/list/default/maintained/selector}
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


def selector_candidates(value) -> list[str]:
    """把 selector 配置归一化为候选列表（Web MCP Coder 风格抗改版）。

    平台改版常只改 DOM 结构的一个变体，单 selector 一改就崩。支持配置写成
    数组（或分号分隔串），驱动逐个试、第一个命中的用——一个变体挂了自动退下一个。
    接受："sel" / ["a", "b"] / "a; b" → ["a", "b"]。空返回 []。
    """
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        parts = str(value).split(";")
    seen: set[str] = set()
    out: list[str] = []
    for s in parts:
        s = str(s).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def platform_models(key: str) -> dict:
    """某平台支持的模式（模型）配置：{list, default, meta, selector}。"""
    p = get_provider(key)
    m = p.models or {}
    # maintained 缺省 = 全维护（兼容秘塔等未显式声明的平台）
    return {
        "list": list(m.get("list") or []),
        "default": m.get("default") or "",
        "maintained": list(m.get("maintained") or m.get("list") or []),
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
    # maintained：取入参；**不传 = 保留原值**（roundtrip 字节级还原，不擅自"全维护"）。
    # 原值也没有 → 回退全维护（不写空，避免"未维护=禁用项"语义凭空消失）。
    maintained = [x for x in (str(v).strip() for v in (models.get("maintained") or [])) if x]
    if not maintained:
        maintained = list(old.get("maintained") or [])
    maintained = [x for x in maintained if x in names]  # 清单外的维护标记无意义，丢弃防脏数据
    if not maintained:
        maintained = names
    if default not in maintained:
        raise ValueError(f"当前模型「{default}」未维护（禁用项不能设为当前模型）")
    raw[key]["models"] = {
        "list": names,
        "default": default,
        "maintained": maintained or names,
        "selector": old.get("selector", ""),   # 驱动配置，UI 不改
        "meta": meta_out,
    }
    _write_platforms(raw)
    reload_providers()
    return platform_models(key)


def platform_options(key: str) -> dict:
    """某平台全部选型维度：{name: {type, list, default, maintained, selector}}。

    type=toggle：开关维度，多个开关可叠加（深度思考/联网）；
    type=single：范围维度，维度内互斥单选（搜索范围）。旧数据无 type 时按 toggle 兼容。
    """
    p = get_provider(key)
    o = p.options or {}
    out = {}
    for name, cfg in o.items():
        out[name] = {
            "type": cfg.get("type") or "toggle",
            "list": list(cfg.get("list") or []),
            "default": cfg.get("default") or "",
            "maintained": list(cfg.get("maintained") or []),
            "selector": cfg.get("selector") or "",
        }
    return out


def save_platform_options(key: str, options: dict) -> dict:
    """保存某平台的选型（叠加开关）配置，写回 tutor_platforms_data.json。

    UI 只改 name / type / list / default / maintained；selector 是驱动配置，原样保留。
    options 空 = 该平台无选型维度 → 写回 options: null。
    """
    raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
    if key not in raw:
        raise KeyError(f"未知平台: {key}")
    old = raw[key].get("options") or {}
    items = options.get("options") or []
    new_options = {}
    for it in items:
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        valid = [str(x).strip() for x in (it.get("list") or []) if str(x).strip()]
        if not valid:
            continue
        if len(set(valid)) != len(valid):
            raise ValueError(f"选型「{name}」值重复")
        default = str(it.get("default") or "")
        if default and default not in valid:
            raise ValueError(f"选型「{name}」默认 `{default}` 不在可选 {valid} 里")
        opt_type = str(it.get("type") or (old.get(name) or {}).get("type") or "toggle")
        if opt_type not in ("toggle", "single"):
            raise ValueError(f"选型「{name}」类型非法: {opt_type}（只能 toggle/single）")
        maintained = [str(x).strip() for x in (it.get("maintained") or []) if str(x).strip()]
        if default and maintained and default not in maintained:
            raise ValueError(f"选型「{name}」默认 `{default}` 未维护（禁用值不能设为默认）")
        old_cfg = old.get(name) or {}
        new_options[name] = {
            "type": opt_type,
            "list": valid,
            "default": default,
            "maintained": maintained,
            "selector": old_cfg.get("selector", ""),  # 驱动配置，UI 不改
        }
    if not new_options:
        raw[key].pop("options", None)
    else:
        raw[key]["options"] = new_options
    _write_platforms(raw)
    reload_providers()
    return platform_options(key)





def rename_platform_model(key: str, old: str, new: str) -> dict:
    """重命名模式。"""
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
    return save_platform_models(key, models)


def drop_platform_model(key: str, name: str) -> dict:
    """删除模式；删到最后一个时，该平台回到「无模式概念」态（models: null）。"""
    models = platform_models(key)
    if name not in models["list"]:
        raise ValueError(f"模式不存在: {name}")
    models["list"] = [n for n in models["list"] if n != name]
    models["meta"] = {k: v for k, v in models["meta"].items() if k != name}
    if not models["list"]:
        models["default"] = ""
    elif models["default"] == name:
        models["default"] = models["list"][0]
    return save_platform_models(key, models)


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
    # 服务监听（控制面板改后需重启服务生效；命令行参数优先）
    "host": "127.0.0.1",    # 127.0.0.1=仅本地 / 0.0.0.0=全网可访问
    "port": 8789,
    # 浏览器
    "browser": "chrome",
    "headless": False,
    "mode": "persistent",  # persistent=自带profile / cdp=连真浏览器
    "connect_cdp": "",      # CDP 地址，mode=cdp 时用，如 http://127.0.0.1:9222
    # 行为
    "min_interval": 5.0,     # 提问最小间隔（秒，风控：串行+随机延迟）
    "max_interval": 15.0,    # 提问最大间隔（秒，随机上限）
    "timeout": 180.0,        # 等回答超时（秒）；正常 10~15s，留足上游波动余量
    # 系统通知（细分：验证码必须人工处理，成功/失败可静音）
    "notify": True,           # 总开关（false = 全部静音）
    "notify_captcha": True,   # 验证码（需要人工）
    "notify_success": False,  # 成功（默认静音，不打扰）
    "notify_failure": True,   # 失败（需要关注）
    "max_log": 10000,        # 任务日志保留条数
    "password": "",          # 访问密码（空=不启用）
    "mcp_auth": "off",       # MCP 鉴权开关：off=不鉴权 / on=需 Bearer 密码（需 password 非空）
    "ip_whitelist": "",      # IP 白名单（逗号分隔，空=不限）
    # 界面（前端即时生效）
    "theme": "system",      # light / dark / system
    "language": "zh-CN",    # zh-CN / en
}
ALLOWED_BROWSERS = ("chrome", "msedge", "chromium")
ALLOWED_MODES = ("persistent", "cdp")
ALLOWED_THEMES = ("light", "dark", "system")
ALLOWED_LANGUAGES = ("zh-CN", "en")


def _settings() -> dict:
    try:
        return {**DEFAULT_SETTINGS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))}
    except Exception:  # noqa: BLE001 - 设置损坏回退默认
        return dict(DEFAULT_SETTINGS)


def _save_settings(s: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def get_browser() -> str:
    return _settings()["browser"]


def profile_dir() -> Path:
    """唯一 profile 目录（Chrome 直接跑这里，登录态也存这里）。

    没有种子/工作副本/软链——那套已彻底废弃删除。
    """
    name = get_browser()
    return PROFILES_DIR / ("chromium" if name == "chromium" else name)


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


def get_timeout() -> float:
    """等回答超时（秒）。"""
    return float(_settings().get("timeout", 180.0))


def set_timeout(sec: float) -> None:
    if sec < 10:
        raise ValueError("超时不能小于 10 秒")
    s = _settings()
    s["timeout"] = float(sec)
    _save_settings(s)


# ---- 监听 / 通知 / 日志 / 界面 ----
def get_host() -> str:
    return str(_settings().get("host", "127.0.0.1"))


def get_port() -> int:
    return int(_settings().get("port", 8789))


def get_notify() -> bool:
    return bool(_settings().get("notify", True))


def get_notify_flags() -> dict:
    s = _settings()
    return {k: bool(s.get(k, d)) for k, d in (
        ("notify", True), ("notify_captcha", True),
        ("notify_success", False), ("notify_failure", True),
    )}


def set_notify_flags(d: dict) -> None:
    s = _settings()
    for k in ("notify", "notify_captcha", "notify_success", "notify_failure"):
        if k in d:
            s[k] = bool(d[k])
    _save_settings(s)


def set_notify(on: bool) -> None:
    s = _settings(); s["notify"] = bool(on); _save_settings(s)


def get_max_log() -> int:
    return int(_settings().get("max_log", 10000))


def set_max_log(n: int) -> None:
    if n < 100:
        raise ValueError("日志条数不能小于 100")
    s = _settings(); s["max_log"] = int(n); _save_settings(s)


def get_theme() -> str:
    v = str(_settings().get("theme", "system"))
    return v if v in ALLOWED_THEMES else "system"


def set_theme(v: str) -> None:
    if v not in ALLOWED_THEMES:
        raise ValueError(f"主题必须是 {ALLOWED_THEMES}")
    s = _settings(); s["theme"] = v; _save_settings(s)


def get_language() -> str:
    v = str(_settings().get("language", "zh-CN"))
    return v if v in ALLOWED_LANGUAGES else "zh-CN"


def set_language(v: str) -> None:
    if v not in ALLOWED_LANGUAGES:
        raise ValueError(f"语言必须是 {ALLOWED_LANGUAGES}")
    s = _settings(); s["language"] = v; _save_settings(s)


def get_password() -> str:
    return str(_settings().get("password", ""))


def get_mcp_auth() -> str:
    """MCP 鉴权开关：'off'（默认）/ 'on'（需 Bearer）。"""
    return str(_settings().get("mcp_auth", "off"))


def set_mcp_auth(v: str) -> None:
    s = _settings(); s["mcp_auth"] = v if v in ("off", "on") else "off"; _save_settings(s)


def set_password(v: str) -> None:
    s = _settings(); s["password"] = str(v); _save_settings(s)


def get_ip_whitelist() -> list[str]:
    return [x.strip() for x in str(_settings().get("ip_whitelist", "")).split(",") if x.strip()]


def set_ip_whitelist(v: str) -> None:
    s = _settings(); s["ip_whitelist"] = str(v); _save_settings(s)



def profile_dir() -> str:
    """当前浏览器对应的持久化 profile 目录（切换浏览器互不影响）。"""
    name = get_browser()
    return str(PROFILES_DIR / ("chromium" if name == "chromium" else name))
