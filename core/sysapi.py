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

from core.browser import notify_captcha, notify_done


def check_login(platform: str) -> bool:
    """登录检测（系统层统一：调平台实现 + 纠错 state + 未登录通知）。

    改走 hub（复用常驻浏览器 + 独立辅助页），不再起同步 BrowserSession。
    ⚠️ 同步桥接：仅限**无运行中 event loop** 的调用（脚本/测试）。
    若已在 async 上下文，直接 await BrowserHub.instance().check_login()。
    """
    import asyncio
    from core.hub import BrowserHub
    try:
        r = asyncio.run(BrowserHub.instance().check_login(platform))
        return bool(r.get("logged_in"))
    except Exception:  # noqa: BLE001 - 检测失败视为未登录
        return False


def _notify_enabled(kind: str) -> bool:
    from core.config import get_notify_flags
    f = get_notify_flags()
    return f["notify"] and f[kind]


def handle_captcha(platform: str) -> None:
    """验证码：notify + notify_captcha 都开才弹。"""
    if _notify_enabled("notify_captcha"):
        notify_captcha(platform)


def notify(platform: str, ok: bool = True) -> None:
    """成功/失败：分别受 notify_success / notify_failure 控制。"""
    if ok and _notify_enabled("notify_success"):
        notify_done(platform, True)
    elif not ok and _notify_enabled("notify_failure"):
        notify_done(platform, False)


__all__ = ["check_login", "handle_captcha", "notify"]
