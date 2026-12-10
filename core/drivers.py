"""平台驱动注册表（供应商无关的抽象边界）。

「驱动」= 一个平台网页交互的最小实现，接口对齐 AsyncWebDriver：
  new_chat / set_model / send / resume / goto_session / current_cid / wait_answer / pick_input

主流程（async_ask）只通过 get_driver(platform) 拿驱动类，不 import 具体驱动，
所以加新供应商**不用改主流程**。调度 / 会话 / 用量日志 / MCP 工具也都是平台参数化
（platform 是参数），全部自动复用。

新供应商接入只需 3 步：
  1. 实现驱动接口（可参考 core/async_driver.py 的 AsyncWebDriver）
  2. register("<平台key>", 驱动类)   —— 在驱动模块导入时注册
  3. 在 tutor_platforms_data.json 加配置（URL / 登录 / 模型 / 思考区 / 来源区）
之后下游握手时选它即可（list_web_llms 会列出来），webchat 自动生效。
"""

from __future__ import annotations

_DRIVERS: dict[str, type] = {}
_DEFAULT: type | None = None


def register(platform: str, driver_cls: type) -> None:
    """注册某平台的驱动类（覆盖同 key）。"""
    _DRIVERS[platform] = driver_cls


def get_driver(platform: str) -> type:
    """取平台驱动类；未注册回退默认驱动（AsyncWebDriver）。"""
    return _DRIVERS.get(platform, _DEFAULT)


def _bootstrap() -> None:
    """内置注册：秘塔 + 商汤。新供应商在自身驱动模块里 register()。"""
    global _DEFAULT
    from core.async_driver import AsyncWebDriver, SenseTimeDriver  # noqa: PLC0415 - 惰性避免循环导入

    _DEFAULT = AsyncWebDriver
    _DRIVERS.setdefault("metaso", AsyncWebDriver)
    _DRIVERS.setdefault("sensetime", SenseTimeDriver)


_bootstrap()
