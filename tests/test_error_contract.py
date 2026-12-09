"""MCP 错误码契约测试：稳定错误码 + 装饰器捕获。

错误码是对外契约——下游 agent 可能硬编码判断（如 NOT_LOGGED_IN → 提示扫码），
改名会静默破坏下游，所以这里锁死每个异常 → 码的映射。
"""
import json

import pytest

from core.driver import CaptchaError, LoginExpiredError, SelectorError
from core.errors import (
    MCPError,
    _code_for,
    error_json,
    mcp_error_contract,
)
from core.task_gate import TaskGateError


@pytest.mark.parametrize(
    "exc,code",
    [
        (LoginExpiredError("掉登录"), "NOT_LOGGED_IN"),
        (CaptchaError("验证码"), "CAPTCHA"),
        (SelectorError("选择器失效"), "SELECTOR_MISS"),
        (TaskGateError("闸门占用"), "GATE_BUSY"),
        (TimeoutError("超时"), "TIMEOUT"),
        (MCPError("NOT_BOUND", "未绑定"), "NOT_BOUND"),
        (RuntimeError("别的错"), "INTERNAL_ERROR"),
        (ValueError("也是未知"), "INTERNAL_ERROR"),
    ],
)
def test_code_for_mapping(exc, code):
    """每个核心异常 → 稳定错误码（契约，改名会破坏下游）。"""
    assert _code_for(exc) == code


def test_error_json_shape():
    """错误响应体：{error, message}，中文不转义。"""
    out = error_json("CAPTCHA", "需要验证码")
    d = json.loads(out)
    assert d == {"error": "CAPTCHA", "message": "需要验证码"}


def test_contract_converts_exception():
    """装饰器把工具抛的异常转成 error_json（不静默吞，保留原消息）。"""
    import asyncio

    @mcp_error_contract
    async def boom():
        raise CaptchaError("滑块验证码")

    out = asyncio.run(boom())
    d = json.loads(out)
    assert d["error"] == "CAPTCHA"
    assert "滑块验证码" in d["message"]


def test_contract_passthrough_success():
    """成功时原样返回，不被装饰器改写。"""
    import asyncio

    @mcp_error_contract
    async def ok():
        return "正常回答"

    assert asyncio.run(ok()) == "正常回答"
