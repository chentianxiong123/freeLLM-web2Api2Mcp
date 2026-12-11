"""MCP 工具：把网页版大模型包装成 MCP 工具。

**握手选定上游，一次绑定终身复用**（见 docs/architecture-token-binding.md）。

流程：
    list_web_llms()                    列可选上游（平台 + 各平台支持的模式）
    aiweb2mcp_handshake(platform, model) 选定上游 → 拿 token（持久化绑定）
    webchat(prompt, token)             提问；token 决定用哪个上游、复用哪个会话

一个 token = 一个 (平台, 模式) = 一个上游会话，握手后定死。
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import Context, MCPServer

from core.async_ask import ask_llm_async
from core.config import get_timeout, load_providers
from core.errors import error_json, mcp_error_contract

# 元数据：给 MCP 客户端/下游 agent 看的简介 + 使用说明（initialize 时下发）
_SERVER_DESCRIPTION = (
    "网页版大模型 → MCP 工具：握手选上游拿 token，webchat 复用 token 续接（web 问答）；"
    "web 主导写代码模式见 skills/web-led-coding（大模型主导、小模型执行，激活式）。"
)


# 缺 token 时的返回文案：token 改成可选参数（不触发 schema 校验），
# 由这里返回**明确引导**，让模型知道要先握手而不是瞎编一个。
NEED_TOKEN_MSG = (
    "token **只能从 aiweb2mcp_handshake() 获取，不要自己编造**"
    "（编造的 token 每次都是新会话，不会续接）。\n"
    "请先调用 `aiweb2mcp_handshake()` 选定上游并拿到 token，再带上 token 重新调用本工具。"
)
NEED_TOKEN = error_json("NOT_BOUND", NEED_TOKEN_MSG)

mcp = MCPServer(
    "aiweb2mcp",
    description=_SERVER_DESCRIPTION,
    version="0.2.0",
)


@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_handshake(
    ctx: Context,
    platform: str = "",
    client_name: str = "",
) -> str:
    """选定一个上游 AI（只选供应商），拿到专属 token（整个对话复用它，不要重复握手）。

    Args:
        platform: 平台 key（先调 list_web_llms() 看已启用有哪些）。选定后定死。
        client_name: 你自己的客户端名（自报，如 "pi" / "claude-code" / "cursor"），
            只用于在使用记录里辨认是谁在调；不填则显示为 anon。不影响功能。

    Returns:
        你的专属 token + 使用说明。失败时返回 `{"error": ...}`，看返回判断。
    """
    import uuid

    from core.sessions import pool

    providers = load_providers()
    if not platform:
        avail = "\n".join(f"- {k}" for k in providers) or "（无）"
        return (
            "错误：必须指定要用的上游平台。\n\n"
            f"可用平台：\n{avail}\n\n"
            "调用 `aiweb2mcp_handshake(platform=\"<key>\")` 重来。"
        )
    if platform not in providers:
        avail = ", ".join(providers) or "（无）"
        return f"错误：未知平台 `{platform}`。可用平台：{avail}"

    # 模型/选型由控制台配置（default），MCP 只选供应商；不在此暴露清单。
    # 握手时把当前默认**快照**进会话池：之后改控制台默认不影响已绑定 token。
    p = providers[platform]
    model = (p.models or {}).get("default", "")
    opts = _default_options(platform)
    if isinstance(opts, str):
        return opts  # 控制台选型配置非法/未维护 → 明确报错，不签发坏绑定

    client = _reported_client(ctx, client_name)
    token = f"{client}-{uuid.uuid4().hex[:8]}"

    # 绑定定死：平台 + 模式 + 选型快照 + 会话（此刻会话还是空的，第一次 webchat 时填 cid/url）
    pool.bind(token, platform, model, count=False, client_name=client, options=opts)
    mdesc = f" / 模式「{model}」" if model else ""
    return (
        f"你的专属 token：`{token}`\n\n"
        f"已选定上游：**{p.name or platform}**{mdesc}（绑定已定死）\n\n"
        f"⚠️ **记住这个 token，之后所有 webchat 都复用它，不要每次提问都重新握手！**\n"
        f"重复握手 = 新 token = 新会话 = 上下文全丢。\n\n"
        f"只在**换新对话窗口 / 明确要换上游 / token 丢了**时才重新握手。"
    )


def _reported_client(ctx: Context | None, reported: str = "") -> str:
    """客户端名：agent 自报 > x-consumer-name 头 > Bearer 前缀 > anon。

    只作展示标签（任务/会话记录里辨认谁在调），不参与鉴权。
    """
    import re

    def clean(raw: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_-]", "-", raw.strip())[:20].strip("-")

    if reported and clean(reported):
        return clean(reported)
    if ctx and ctx.request_context and ctx.request_context.request:
        h = ctx.request_context.request.headers.get("x-consumer-name", "")
        if h and clean(h):
            return clean(h)
    return _client_name(ctx)


def _client_name(ctx: Context | None) -> str:
    """从 Authorization header 取客户端名（便于会话页辨认「谁在调」）。"""
    import re

    if not ctx or not ctx.request_context or not ctx.request_context.request:
        return "anon"
    auth = ctx.request_context.request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        raw = re.sub(r"[^a-zA-Z0-9_-]", "-", auth[7:].strip())[:20]
        if raw:
            return raw
    return "anon"


def _bound_options(pool, token: str, platform: str):
    """该 token 实际走的选型：优先握手快照；老会话无快照时按当前控制台默认补冻结。

    返回 dict 或错误 JSON 字符串（补冻结配置非法时）。
    """
    snap = pool.options_snapshot(token)
    if snap is not None:
        return snap
    opts = _default_options(platform)
    if isinstance(opts, str):
        return opts
    entry = pool.get(token) or {}
    pool.bind(token, platform, entry.get("model", ""),
              entry.get("cid", ""), entry.get("url", ""),
              entry.get("title", ""), entry.get("client_name", ""),
              options=opts, count=False)
    return opts


@mcp.tool()
@mcp_error_contract
async def webchat(prompt: str, ctx: Context, token: str = "") -> str:
    """向选定好的上游 AI 提问（传同一个 token 延续上下文）。

    Args:
        prompt: 提问内容。
        token: 握手拿到的专属 token，每轮传同一个（不要重新握手）。

    Returns:
        模型回答文本。失败时返回 `{"error": ...}`，看返回判断。
    """
    if not token:
        return NEED_TOKEN

    from core.sessions import pool
    from core.scheduler import scheduler

    platform, model = pool.binding(token)
    if not platform:
        return error_json(
            "NOT_BOUND",
            "这个 token 没有绑定上游。请调用 "
            "`aiweb2mcp_handshake(platform=\"<key>\")` 重新握手拿新 token。")
    # 选项 = 握手时冻结的快照（控制台后来改默认不影响已绑定 token）
    opts = _bound_options(pool, token, platform)
    if isinstance(opts, str):
        return opts  # 未维护/非法 → 错误 JSON
    # 绑定的上游冷却中：明确提示，不硬闯（等它恢复）
    if scheduler.cooldown.is_cooling(platform):
        remain = scheduler.cooldown.status().get(platform, {}).get("remain", 0)
        return error_json("PLATFORM_COOLDOWN",
                          f"绑定的上游正在冷却（剩约{int(remain)}秒），请稍后再试。")

    r = await ask_llm_async(platform, prompt, consumer=token, model=model, options=opts,
                            timeout=get_timeout())
    return r["answer"]


@mcp.tool()
@mcp_error_contract
async def webchat_detailed(prompt: str, ctx: Context, token: str = "") -> str:
    """同 webchat，但结构化返回：答案 + 会话标识（续接/归档用）。

    返回 `{"answer", "conversation_id", "platform", "model"}`；失败时返回 `{"error": ...}`。
    token 复用规则同 webchat。

    Returns:
        JSON：{answer, conversation_id, platform, model}
    """
    if not token:
        return NEED_TOKEN

    from core.sessions import pool
    from core.scheduler import scheduler

    platform, model = pool.binding(token)
    if not platform:
        return error_json("NOT_BOUND", "token 没有绑定，请重新握手")
    opts = _bound_options(pool, token, platform)
    if isinstance(opts, str):
        return opts
    if scheduler.cooldown.is_cooling(platform):
        remain = scheduler.cooldown.status().get(platform, {}).get("remain", 0)
        return error_json("PLATFORM_COOLDOWN", f"上游冷却中，剩约{int(remain)}秒")

    r = await ask_llm_async(platform, prompt, consumer=token, model=model, options=opts,
                            timeout=get_timeout())
    return json.dumps({
        "answer": r["answer"],
        "conversation_id": r.get("conversation_id", ""),
        "platform": r.get("platform", ""),
        "model": r.get("model", ""),
    }, ensure_ascii=False, indent=2)


@mcp.tool()
@mcp_error_contract
async def list_web_llms(ctx: Context) -> str:
    """列出已启用的上游（只供应商：key/name/desc）。模型/选型由控制台配置，不暴露。
    """
    from core.hub import enabled_platforms

    providers = load_providers()
    out = []
    for k in enabled_platforms():
        p = providers[k]
        out.append({"key": k, "name": p.name or k, "desc": p.desc})
    return json.dumps(out, ensure_ascii=False, indent=2)

def _default_options(platform: str) -> dict | str:
    """取控制台配置的默认选项 → {选项名: 默认值}（MCP 不暴露清单，运行时用配置）。

    校验：default 在 list 里、且维护（maintained）。配置 default 未维护/非法
    → 返回错误 JSON（不静默跑偏：配置错了要让人知道）。无 default = 该维度不动作。
    快照语义（维度模型）：
    - type=toggle：每个开关独立；值为「关」= 页面默认、无需动作，不入快照
      （快照只存需要点开的「开」），多个开关可同时入快照（可叠加）。
    - type=single：维度内互斥单选，选中值必须进快照（如秘塔 搜索范围=全网）。
    """
    providers = load_providers()
    p = providers.get(platform)
    opt_cfg = (p.options if p else {}) or {}
    out = {}
    for name, cfg in opt_cfg.items():
        valid = cfg.get("list") or []
        default = cfg.get("default") or ""
        if not default:
            continue  # 无 default = 该维度不动作
        opt_type = cfg.get("type") or "toggle"
        if opt_type == "toggle" and default == "关":
            continue  # 开关关 = 页面默认、无动作，不入快照（多开关可叠加）
        if default not in valid:
            return error_json("BAD_OPTIONS",
                              f"选项 `{name}` 的默认 `{default}` 非法（可选：{'/'.join(valid)}）")
        maintained = cfg.get("maintained")
        if maintained is None:
            maintained = valid
        if default not in maintained:
            return error_json("NOT_MAINTAINED",
                              f"选项「{name}」的默认「{default}」未维护"
                              f"（平台 {p.name if p else platform}）")
        out[name] = default
    return out


@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_unbind(ctx: Context, token: str = "") -> str:
    """解绑（释放）一个 token：删掉它在会话池里的绑定，释放上游会话。

    Args:
        token: 要解绑的 token（握手拿到的那个）。
    """
    if not token:
        return NEED_TOKEN
    from core.sessions import pool
    removed = pool.delete(token)
    if removed:
        return json.dumps({"ok": True, "token": token,
                           "message": "已解绑，该 token 不再占用上游会话"}, ensure_ascii=False)
    return error_json("NOT_BOUND", "这个 token 没有绑定（可能已解绑/不存在），无需再解绑。")


@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_list_tokens(ctx: Context) -> str:
    """列出当前所有已绑定的 token（平台/模式/会话，运维排查用）。
    """
    from core.sessions import pool
    items = []
    for it in pool.list():
        items.append({
            "token": it.get("key", ""),
            "platform": it.get("platform", ""),
            "model": it.get("model", ""),
            "cid": it.get("cid", ""),
            "last_used": it.get("last_used", 0),
        })
    return json.dumps(items, ensure_ascii=False, indent=2)
    """以 Streamable HTTP 运行（跨机多下游、单 server 多下游）。"""
    import anyio
    import uvicorn

    app = mcp.streamable_http_app(stateless_http=False)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    anyio.run(lambda: uvicorn.Server(config).serve())
