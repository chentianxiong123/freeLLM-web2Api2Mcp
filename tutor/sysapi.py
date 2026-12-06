"""系统 API（统一暴露）——共有问题的统一入口。

验证码 / 登录 / 通知 是各家平台的**共有问题**。这里统一暴露 3 个系统 API：

    check_login(platform)  -> bool   # 登录检测（系统层统一纠错 + 通知）
    handle_captcha(platform)      # 验证码处理（系统层弹通知叫人）
    notify(platform, ok)          # 系统通知（统一 notify-send）

设计原则（最小，不过度）：
- **系统层逻辑统一**：通知、等待、纠错 state 都是系统逻辑，只写一次。
- **平台差异走数据配置**：登录信号用 `logged_in_selector`（改 JSON，不写代码）；
  数据不够时才加平台 hook（如秘塔 cookie 检测）。
- 这里是**薄封装统一入口**，不是插件注册表 / 大注册表（不过度）。
"""

from __future__ import annotations

from tutor import ask as _ask
from tutor.browser import notify_captcha, notify_done


def check_login(platform: str) -> bool:
    """登录检测（系统层统一：调平台实现 + 纠错 state + 未登录通知）。

    平台差异走数据配置 `logged_in_selector`（DOM）/cookie，这里不感知。
    """
    try:
        r = _ask.check_login(platform)
        return bool(r.get("logged_in"))
    except Exception:  # noqa: BLE001 - 检测失败视为未登录
        return False


def handle_captcha(platform: str) -> None:
    """验证码处理（系统层统一：弹系统通知叫人处理）。

    平台差异：通知文案可在 browser.notify_captcha 里按平台定制。
    notify=false 时静默。
    """
    from tutor.config import get_notify
    if get_notify():
        notify_captcha(platform)


def notify(platform: str, ok: bool = True) -> None:
    """系统通知（统一 notify-send；notify=false 时静默）。"""
    from tutor.config import get_notify
    if get_notify():
        notify_done(platform, ok)


__all__ = ["check_login", "handle_captcha", "notify"]
