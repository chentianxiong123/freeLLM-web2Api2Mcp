"""只读探查：遍历各 AI 首页，看输入框架构（不发消息）。

目的：验证「首页大搜索框 vs 会话页底部条」是否各平台共性，
为 driver 抽象「输入架构适配层」提供数据。

用法：PYTHONPATH=. ./venv/bin/python -u experiments/survey_input_arch.py
"""
from __future__ import annotations

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9350"

SITES = [
    ("metaso",  "https://metaso.cn/"),
    ("doubao",  "https://www.doubao.com/chat/"),
    ("deepseek","https://chat.deepseek.com/"),
    ("kimi",    "https://www.kimi.com/"),
    ("qwen",    "https://www.qianwen.com/"),
    ("zhipu",   "https://chatglm.cn/"),
    ("yuanbao", "https://yuanbao.tencent.com/"),
]


def probe_input(page, label: str) -> None:
    print(f"\n===== {label} =====")
    # 候选输入控件
    for sel in ("textarea", '[contenteditable="true"]', '[role="textbox"]', "input"):
        try:
            loc = page.locator(sel)
            n = loc.count()
        except Exception:
            continue
        if n:
            el = loc.first
            try:
                cls = (el.get_attribute("class") or "")[:60]
                ph = el.get_attribute("placeholder")
                vis = el.is_visible()
                bb = el.bounding_box()
            except Exception as e:
                cls, ph, vis, bb = f"ERR{e}", None, False, None
            print(f"  {sel}: n={n} vis={vis} ph={ph!r}")
            print(f"      cls={cls!r}")
            if bb:
                print(f"      bbox=({bb['x']:.0f},{bb['y']:.0f}) {bb['width']:.0f}x{bb['height']:.0f}")


def main() -> None:
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(CDP)
        ctx = b.contexts[0] if b.contexts else b.new_context()
        page = ctx.pages[0]
        for name, url in SITES:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3500)
                probe_input(page, f"{name} 首页 {url}")
            except Exception as e:
                print(f"\n===== {name} ===== ERR {str(e)[:100]}")


if __name__ == "__main__":
    main()