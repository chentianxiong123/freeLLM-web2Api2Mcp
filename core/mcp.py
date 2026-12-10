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
    "网页版大模型 → MCP 工具：握手选定一个上游 AI，拿 token 后一直复用同一个上游会话。"
)

_SERVER_INSTRUCTIONS = """\
aiweb2mcp：把网页版大模型（DeepSeek/豆包/Kimi/通义/智谱/元宝/秘塔等）包装成 MCP 工具。

## ⚠️ 最重要的一条：token 必须复用，不要每次都握手

**握手只做一次。** 拿到 token 后，**整个对话期间一直复用它**，
每次调 `webchat` 都传同一个 token。

- ❌ 不要每一轮提问都重新握手 —— 那会拿到新 token = 新会话 = **上下文全丢**。
- ❌ 不要「保险起见先握手一下」 —— 手里已有 token 就直接用。
- ✅ 只有**换新对话窗口 / 明确要换上游 / token 丢失**时，才重新握手。

## 使用流程
1. 先调 `list_web_llms()` 看有哪些**已启用**的上游可选（平台 + 极简说明 + 模式）。
2. 调 `aiweb2mcp_handshake(platform="deepseek", model="")` **一次**，
   选定一个上游，拿回一个专属 token（model 可空 = 该平台默认模式）。
3. 之后**所有** `webchat(prompt, token)` 都用这同一个 token。

**token 就是会话身份**：同一 token 反复调用会持续命中同一个上游会话
（记得上下文，不新建）。

## 工具
- `list_web_llms()`  列出已启用的上游（平台 + 说明 + 模式），无需 token
- `aiweb2mcp_handshake(platform, model)` **只在开始时调一次**，选定上游并拿 token
- `webchat(prompt, token)` 提问，token 决定用哪个上游
- `webchat_detailed(prompt, token)` 同 webchat，但 JSON 结构化返回思考区/引用来源（一般用不到）

## 上游绑定
握手时选定的**平台和模式会定死**，之后每次 webchat 都走同一个上游、同一个会话。
要换上游 → 重新握手（新 token = 新会话 = 上下文重来）。
不做「上游挂了自动换一个」——换上游等于丢上下文。

## 错误处理（工具可能返回 JSON）
工具**成功返回文本/JSON**，失败返回 JSON `{"error": code, "message"}`。
先判断返回是否含 `"error"` 字段，有就按 code 处理：
- `SESSION_LOST` → 绑定的会话失效，已自动解绑 → **重新握手**
- `NOT_LOGGED_IN` → 上游掉登录 → 管理台重新登录
- `TIMEOUT` → 上游慢，稍后重试**同一个 token**（上下文还在）
- `SELECTOR_MISS` → 上游改版了，报修
- 其它 → 读 message 里的原因

## 注意事项
- 秘塔是搜索型：适合事实/资料类问题，不适合写代码/创作。
"""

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
    instructions=_SERVER_INSTRUCTIONS,
    version="0.2.0",
)


@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_handshake(
    ctx: Context,
    platform: str = "",
    model: str = "",
) -> str:
    """**只在开始时调一次**：选定一个上游 AI，拿到专属 token。

    ⚠️ 拿到 token 后**整个对话期间一直复用它**，不要每次提问都握手！
    重复握手 = 新 token = 新会话 = **上下文全丢**。

    Args:
        platform: 平台 key（先调 list_web_llms() 看已启用有哪些）。
            选定后**定死**，之后每次 webchat 都走它。
        model: 该平台的模式（可选，空 = 平台默认）。
            模式也定死（有些平台会话中途不能切模式）。

    Returns:
        你的专属 token + 使用说明。失败返回 JSON `{"error": code, "message"}`：
          - NOT_MAINTAINED → 选的模式未维护，换一个（list_web_llms 里 maintained 标 false）
          - 其它 → message 里写原因。
    """
    import uuid

    from core.sessions import pool

    providers = load_providers()
    if not platform:
        avail = "\n".join(f"- {k}" for k in providers) or "（无）"
        return (
            "错误：必须指定要用的上游平台。\n\n"
            f"可用平台：\n{avail}\n\n"
            "调用 `aiweb2mcp_handshake(platform=\"<key>\", model=\"\")` 重来。"
        )
    if platform not in providers:
        avail = ", ".join(providers) or "（无）"
        return f"错误：未知平台 `{platform}`。可用平台：{avail}"

    # 校验模式：该平台真的支持这个模式吗
    p = providers[platform]
    mcfg = p.models or {}
    models = list(mcfg.get("list") or [])
    maintained = list(mcfg.get("maintained") or models)
    if model and models and model not in models:
        return (
            f"错误：平台 `{platform}` 不支持模式 `{model}`。"
            f"可用模式：{', '.join(models) or '（无）'}"
        )
    # 未维护的模式：列出但不可执行（不静默跑偏）
    if model and model in models and model not in maintained:
        return error_json("NOT_MAINTAINED",
                         f"模式「{model}」未维护（平台 {p.name or platform}）。"
                         f"可用模式：{', '.join(maintained) or '（无）'}")
    if not model:
        model = (p.models or {}).get("default", "")

    client = _client_name(ctx)
    token = f"{client}-{uuid.uuid4().hex[:8]}"

    # 绑定定死：平台 + 模式 + 会话（此刻会话还是空的，第一次 webchat 时填 cid/url）
    pool.bind(token, platform, model, count=False)
    mdesc = f" / 模式「{model}」" if model else ""
    return (
        f"你的专属 token：`{token}`\n\n"
        f"已选定上游：**{p.name or platform}**{mdesc}（绑定已定死）\n\n"
        f"⚠️ **记住这个 token，之后所有 webchat 都复用它，不要每次提问都重新握手！**\n"
        f"重复握手 = 新 token = 新会话 = 上下文全丢。\n\n"
        f"只在**换新对话窗口 / 明确要换上游 / token 丢了**时才重新握手。"
    )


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


@mcp.tool()
@mcp_error_contract
async def webchat(prompt: str, ctx: Context, token: str = "", options: str = "") -> str:
    """向选定好的上游 AI 提问（复用同一个 token 以延续上下文）。

    Args:
        prompt: 提问内容。
        token: 握手时拿到的专属 token。**每轮都传同一个值** —— 不要每轮
            都重新握手拿新 token，那会丢掉整个对话历史。
        options: 本轮的选项开关（可选），形如 `联网=开,深度思考=关`。
            不传 = 用平台默认。未维护的选项会明确报错。

    Returns:
        成功 = **回答文本**（直接就是答案）。
        失败 = JSON `{"error": code, "message": ...}`，按 code 分支：
          - SESSION_LOST → 绑定的会话失效已自动解绑 → **重新 handshake**
          - NOT_LOGGED_IN → 上游掉登录 → 去管理台重新登录
          - TIMEOUT → 上游慢，稍后重试**同一个 token**
          - NOT_MAINTAINED / BAD_OPTIONS → 模型/选项未维护，换一个
          - PLATFORM_COOLDOWN → 上游冷却中，按 message 等几秒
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
            "`aiweb2mcp_handshake(platform=\"<key>\", model=\"\")` 重新握手拿新 token。")
    # 解析 options：`联网=开,深度思考=关` → {联网: 开, 深度思考: 关}
    opts = _parse_options(platform, options)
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
async def webchat_detailed(prompt: str, ctx: Context, token: str = "", options: str = "") -> str:
    """同 webchat，但**结构化返回**：答案 + 会话标识（续接/归档用）。

    返回 JSON：`{"answer": <文本>, "conversation_id": <id>, "cid": <会话标识>}`。
    失败返回 `{"error": code, "message"}`（code 同 webchat）。
    token 复用规则同 webchat（不要每次握手）。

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
    opts = _parse_options(platform, options)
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
    """列出**已启用**的上游（平台 + 模型 + 选项），**全部列出**含未维护占位。

    维护状态用 maintained_* 数组标（`list` 里但没有 = 未维护，选中会报错）。
    这样下游不会误以为漏了模型，也不会静默跑偏到未维护项上。
    停用的平台不出现。
    """
    from core.hub import enabled_platforms

    providers = load_providers()
    out = []
    for k in enabled_platforms():
        p = providers[k]
        m = p.models or {}
        model_list = list(m.get("list") or [])
        # maintained 缺省 = 全维护（兼容秘塔等未声明的）
        maintained_models = list(m.get("maintained") or model_list)
        opt_cfg = p.options or {}
        # options 输出：[{name, maintained}] 让下游知道每个开关能不能用
        options = [
            {"name": name, "maintained": bool(o.get("maintained"))}
            for name, o in opt_cfg.items()
        ]
        out.append({
            "key": k,
            "name": p.name or k,
            "desc": p.desc,
            "models": model_list,
            "default_model": m.get("default", ""),
            "maintained_models": maintained_models,
            "options": options,
        })
    return json.dumps(out, ensure_ascii=False, indent=2)

def _parse_options(platform: str, raw: str) -> dict | str:
    """解析 webchat 的 options 参数 → {选项名: 目标值}。

    校验：选项存在、值在 list 里、且维护（maintained）。未维护/非法返回错误 JSON 串。
    """
    if not raw.strip():
        return {}
    providers = load_providers()
    p = providers.get(platform)
    opt_cfg = (p.options if p else {}) or {}
    out = {}
    for seg in raw.split(","):
        seg = seg.strip()
        if not seg or "=" not in seg:
            return error_json("BAD_OPTIONS", f"选项格式错：`{seg}`（应为 `名称=值`）")
        name, val = seg.split("=", 1)
        name, val = name.strip(), val.strip()
        cfg = opt_cfg.get(name)
        if not cfg:
            return error_json("BAD_OPTIONS", f"平台 `{platform}` 没有选项 `{name}`")
        valid = cfg.get("list") or []
        if val not in valid:
            return error_json("BAD_OPTIONS",
                              f"选项 `{name}` 的值 `{val}` 非法（可选：{'/'.join(valid)}）")
        maintained = cfg.get("maintained")
        if maintained is None:
            maintained = valid  # 未声明 maintained = 全维护；空列表 = 全未维护
        if val not in maintained:
            return error_json("NOT_MAINTAINED",
                              f"选项「{name}」的「{val}」未维护（平台 {p.name or platform}）")
        out[name] = val
    return out



@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_unbind(ctx: Context, token: str = "") -> str:
    """解绑（释放）一个 token：删掉它在会话池里的绑定。

    什么时候用：
      - 换上游 / 换模式 → 旧 token 不想要了，显式释放（避免 sessions.json 堆积）
      - token 绑定的 web 会话被删了 / 失效了 → 重新握手前先把旧的清掉
      - 不想再占用该上游会话了

    解绑后再调 webchat(token) 会报 NOT_BOUND（需重新握手拿新 token）。

    Args:
        token: 要解绑的 token（握手拿到的那个）。空 token 报 NOT_BOUND。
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
    """列出当前所有已绑定的 token（会话池全量）。

    用途：看哪些 token 还活着、各自绑了什么平台/模式，运维排查用。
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
