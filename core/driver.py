"""选择器驱动：用平台配置的选择器操作页面（提问 / 等回答 / 续聊 / 登录检测）。

所有选择器/行为差异都来自 Provider（配置数据），代码通用。
行为特殊平台可继承覆写（注册表在 ask 里按 key 挂载）。
"""

from __future__ import annotations

import random
import re
import threading
import time

from playwright.sync_api import Locator, Page

from core.platform import IS_MACOS

from core.config import Provider


class SelectorError(RuntimeError):
    """配了选择器但抓不到——明确报错，不静默返回空。"""


class LoginExpiredError(RuntimeError):
    """上游登录态失效——明确报错，不静默超时。"""


class SessionLostError(RuntimeError):
    """token 绑定的上游会话已失效（被用户删/过期）——明确报错，不静默 new_chat 丢上下文。"""


TYPING_MAX_LEN = 40  # 短于此逐字符输入（拟人），超过 fill（模拟粘贴）
TYPING_DELAY = (30, 80)  # 逐字符延迟范围（毫秒）
STABLE_ROUNDS = 1  # 生成信号消失后需连续稳定轮数
FALLBACK_STABLE = 6  # 从未观测到生成信号时的稳定轮数（12s 兜底）
CAPTCHA_SELECTORS = (
    'iframe[src*="captcha" i]',
    'iframe[src*="verify" i]',
    'iframe[src*="geetest" i]',
    '[class*="captcha" i]',
    "text=安全验证",
    "text=拖动滑块",
    "text=请完成验证",
)
CAPTCHA_WAIT = 60  # 检测到验证码后额外等待秒数（供人工处理）

# 全局 input 锁：CDP 鼠标是浏览器级全局状态（详见 _human_click 注释）
_input_lock = threading.Lock()


class CaptchaError(RuntimeError):
    """检测到安全验证（headless 下无法人工通过）。"""
