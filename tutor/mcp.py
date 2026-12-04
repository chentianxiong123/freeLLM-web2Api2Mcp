"""MCP 工具：把网页版大模型包装成 Web2MCP 工具。

暴露给 coding agent 调用：提问 / 列平台。
transport 支持 stdio 与 streamable-http。

下游身份 = token（Authorization: Bearer <token> 或 X-Consumer: <name>），
token 是稳定身份（跨重连），持久绑定会话（少新会话、多续接）。
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import Context, MCPServer

from tutor.async_ask import ask_llm_async
from tutor.config import load_providers, service_pool

# 元数据：给 MCP 客户端/下游 agent 看的简介 + 使用说明（initialize 时下发）
_SERVER_DESCRIPTION = (
    "网页版大模型 → MCP 工具：把秘塔等 Web 端 LLM 包装成搜索/研究工具，"
    "下游握手拿专属 token，token 绑定持久会话（多续接、少新会话）。"
)

_SERVER_INSTRUCTIONS = """\
Web2MCP：把网页版大模型暴露成 MCP 工具。下游按「服务」调用，不用关心上游平台/模式。

## 使用流程（必须遵守）
1. 对话开始时**先调一次** `web2mcp_handshake()`，拿回一个专属 token。
2. 之后每次调 `web_search` / `web_research` / `ask_web_llm`，**都把 token 参数设成那个值**。
3. **同一个对话窗口内一直用同一个 token**（不要重新握手）——这样才能续接同一个上游会话；
   换到另一个对话窗口再重新握手拿新的。

## 工具
- `web2mcp_handshake()`  握手：拿专属 token（对话开始时调一次）
- `web_search(query, token)`  搜索服务：取事实/资料，快（默认绑秘塔「简洁」，~25s）
- `web_research(topic, token)` 研究服务：深度分析报告，慢（默认绑秘塔「深度研究」，可出万字报告）
- `ask_web_llm(platform, prompt, token, model)` 平台级：显式指定平台/模式（高级/调试用）
- `list_web_llms()` 列平台状态（无需 token）

## 服务 vs 平台
服务（search/research）到上游平台+模式的绑定由后台控制台配置（管理台设置页），
可改可都绑同一模式。**一般直接用 web_search / web_research，不用管上游是哪个平台。**

## 会话续接
**token 就是会话身份**：同一 token 反复调用会持续命中同一个上游会话（记得上下文，不新建）；
不同 token（不同对话窗口）各走各的会话，互不干扰。同 token 同问会命中缓存（秒回）。

## 注意事项
- 秘塔是搜索型：只适合问**搜索类/事实类**问题（别拿去写代码/创作）。
- 上游有速率风控：同平台串行（自动排队），不要并发刷同一平台。
- 上游弹验证码会弹系统通知叫人工处理，不要重试。
- 超时按服务配置（搜索短 / 研究长），研究类可能 >2 分钟。
"""

# 缺 token 时的返回文案：token 改成可选参数（不触发 schema 校验），
# 由这里返回**明确引导**，让模型知道要先握手而不是瞎编一个。
NEED_TOKEN = (
    "错误：缺少 token。\n\n"
    "token **只能从 web2mcp_handshake() 获取，不要自己编造**"
    "（编造的 token 每次都是新会话，不会续接）。\n"
    "请先调用 `web2mcp_handshake()` 拿到专属 token，再带上 token 重新调用本工具。"
)

mcp = MCPServer(
    "web2mcp",
    description=_SERVER_DESCRIPTION,
    instructions=_SERVER_INSTRUCTIONS,
    version="0.1.0",
)


@mcp.tool()
def web2mcp_handshake(ctx: Context) -> str:
    """握手：拿一个专属 token，用于绑定上游会话。

    **对话开始时必须先调这个**，拿回一个 token。之后调用 web_search / web_research /
    ask_web_llm 时，都把 token 参数设成同一个值。同一对话窗口内一直用这个 token
    （不要重新握手），才能续接同一个上游会话；换到另一个对话窗口则重新握手拿新的。

    握到哪个上游平台由服务端调度（下游无感），绑死后不再换，直到重新握手。
    """
    import uuid

    client = _client_name(ctx)
    token = f"{client}-{uuid.uuid4().hex[:8]}"

    # 握手调度：挑一个空闲平台绑上（黑盒：下游不知道绑了谁）
    _bind_on_handshake(token)
    return (
        f"你的专属 token：`{token}`\n\n"
        f"之后调用 web_search / web_research / ask_web_llm 时，"
        f"**都把 token 参数设成 `{token}`**。\n"
        f"同一个对话窗口内一直用这个 token，不要重新握手——这样才能续接同一个上游会话。\n"
        f"如果丢失 token 或换到另一个对话窗口，再调一次本工具拿新的。"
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


def _bind_on_handshake(token: str) -> None:
    """握手时调度：从服务候选池里挑一个平台，预留到会话池。

    空闲 = 已登录 + 已启用 + 未冷却。优先挑搜索和研究都参与的平台
    （一个平台管两个服务）；这种为空时退到任一服务的池。
    全冷却时仍绑一个（「绑定一辈子」优先；冷却的提问时会明确提示）。
    """
    from tutor.sessions import pool
    from tutor.config import handshake_candidates
    from tutor.scheduler import scheduler

    idle = scheduler.idle_map()
    both, rest = handshake_candidates()
    for cand in (both, rest):
        plat = scheduler.pick_idle({k: bool(idle.get(k, False)) for k in cand})
        if plat:
            pool.reserve_platform(token, plat)
            return
    # 全冷却：仍绑一个（不因冷却就不给绑定）
    for cand in (both, rest):
        if cand:
            pool.reserve_platform(token, cand[0])
            return


@mcp.tool()
async def ask_web_llm(
    platform: str,
    prompt: str,
    ctx: Context,
    token: str = "",
    conversation_id: str = "",
    model: str = "",
) -> str:
    """向网页版大模型提问，返回回答文本。

    Args:
        platform: 平台 key（doubao/deepseek/kimi/qwen/zhipu/yuanbao/metaso）。
        prompt: 提问内容。
        token: 先调 web2mcp_handshake() 拿到的专属 token（不带会报错提示）。
        conversation_id: 续聊会话 id（可空=由 token 自动续接）。
        model: 平台模型/模式（如秘塔 简洁/深入/深度研究），可空=平台默认。

    Returns:
        模型回答文本。
    """
    if not token:
        return NEED_TOKEN
    if platform == "auto":
        raise ValueError("auto 暂不支持，请显式指定平台")
    r = await ask_llm_async(platform, prompt, consumer=token, model=model,
                            session=f"raw:{platform}")
    return r["answer"]


@mcp.tool()
async def web_search(query: str, ctx: Context, token: str = "") -> str:
    """搜索：获取事实/资料（下游服务=搜索）。

    token: 先调 web2mcp_handshake() 拿到的专属 token（不带会报错提示）。
    自动走「搜索」服务候选池里配的上游平台+模式。
    """
    if not token:
        return NEED_TOKEN
    return await _ask_service("search", query, token)


@mcp.tool()
async def web_research(topic: str, ctx: Context, token: str = "") -> str:
    """研究：深度分析/报告（下游服务=研究）。

    token: 先调 web2mcp_handshake() 拿到的专属 token（不带会报错提示）。
    自动走「研究」服务候选池里配的上游平台+模式（慢但出完整报告）。
    """
    if not token:
        return NEED_TOKEN
    return await _ask_service("research", topic, token)


async def _ask_service(kind: str, prompt: str, token: str) -> str:
    """走某服务的绑定平台提问。

    平台由握手时的预留决定（纯靠 token 找，按 token 走）；
    会话按 (token, 服务) 分，搜索/研究各开各的。
    """
    from tutor.sessions import pool
    from tutor.scheduler import scheduler

    platform = pool.platform_of(token)
    if not platform:
        return ("错误：token 没有绑定。请调用 `web2mcp_handshake()` 拿新 token 再试。")
    # 绑定的平台冷却中：明确提示，不硬闯（等它恢复）
    if scheduler.cooldown.is_cooling(platform):
        remain = scheduler.cooldown.status().get(platform, {}).get("remain", 0)
        return (f"绑定的平台正在冷却（剩约{int(remain)}秒），请稍后再试。")
    # 该平台上为这个服务配的模式/超时（没配则用平台默认）
    entry = next((p for p in service_pool(kind) if p.get("platform") == platform), None)
    r = await ask_llm_async(
        platform, prompt, consumer=token,
        model=(entry or {}).get("model", ""),
        timeout=float((entry or {}).get("timeout", 90)),
        session=kind,
    )
    return r["answer"]


@mcp.tool()
async def list_web_llms(ctx: Context) -> str:
    """列出全部平台及登录/启用状态（JSON 字符串）。"""
    from tutor.hub import enabled_platforms

    providers = load_providers()
    enabled = enabled_platforms()
    return json.dumps(
        [
            {"key": k, "name": getattr(p, "name", k), "enabled": k in enabled}
            for k, p in providers.items()
        ],
        ensure_ascii=False,
        indent=2,
    )


def run_stdio() -> None:
    mcp.run(transport="stdio")


def run_http(host: str = "127.0.0.1", port: int = 8789) -> None:
    """以 Streamable HTTP 运行（跨机多下游、单 server 多下游）。"""
    import anyio
    import uvicorn

    app = mcp.streamable_http_app(stateless_http=False)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    anyio.run(lambda: uvicorn.Server(config).serve())
