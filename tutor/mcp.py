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
from tutor.config import get_minds, load_providers

mcp = MCPServer("web2mcp")


def _consumer(ctx: Context | None) -> str:
    """从 HTTP 请求提取下游身份（token 优先，其次 X-Consumer）。

    无身份 → "anonymous"（可后续加 require_token 强制）。
    """
    if ctx is None:
        return "anonymous"
    rc = ctx.request_context
    req = rc.request if rc else None
    if req is None:
        return "anonymous"
    auth = req.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        t = auth[7:].strip()
        if t:
            return t
    cid = req.headers.get("x-consumer", "")
    if cid:
        return cid
    return "anonymous"


@mcp.tool()
async def ask_web_llm(
    platform: str,
    prompt: str,
    ctx: Context,
    conversation_id: str = "",
    model: str = "",
) -> str:
    """向网页版大模型提问，返回回答文本。

    下游身份自动从请求 header 提取（Authorization: Bearer <token> 或 X-Consumer: <name>），
    同一身份反复提问会续接同一会话（多续接、少新会话）。

    Args:
        platform: 平台 key（doubao/deepseek/kimi/qwen/zhipu/yuanbao/metaso），或 "auto" 自动挑可用。
        prompt: 提问内容（可让模型自行联网搜索）。
        conversation_id: 续聊会话 id（可空=由身份自动续接）。
        model: 平台模型/模式（如秘塔 简洁/深入/深度研究），可空=平台默认。

    Returns:
        模型回答文本。
    """
    consumer = _consumer(ctx)
    if platform == "auto":
        raise ValueError("auto 暂不支持，请显式指定平台")
    r = await ask_llm_async(platform, prompt, consumer=consumer, model=model)
    return r["answer"]


@mcp.tool()
async def web_search(query: str, ctx: Context) -> str:
    """搜索：获取事实/资料（下游心智=搜索）。

    自动绑定用户后台配置的上游模式（默认秘塔「简洁」，快）。
    """
    m = get_minds()["search"]
    r = await ask_llm_async(
        m["platform"], query, consumer=_consumer(ctx),
        model=m["model"], timeout=m["timeout"],
    )
    return r["answer"]


@mcp.tool()
async def web_research(topic: str, ctx: Context) -> str:
    """研究：深度分析/报告（下游心智=研究）。

    自动绑定用户后台配置的上游模式（默认秘塔「深度研究」，慢但出完整报告）。
    """
    m = get_minds()["research"]
    r = await ask_llm_async(
        m["platform"], topic, consumer=_consumer(ctx),
        model=m["model"], timeout=m["timeout"],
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
