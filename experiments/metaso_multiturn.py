"""秘塔 同会话多轮续接测试（拟人：一个会话连续追问，不反复新建）。

真人的行为 = 开一个会话，然后一直聊下去（追问、引用上一轮），
而不是每隔几分钟新建一个。本脚本：
  会话#1 里连续问 3 轮（每轮都做记忆检测），全程不 goto 首页。
  验证：同会话多轮，上下文是否连贯。

用法：PYTHONPATH=. ./venv/bin/python -u experiments/metaso_multiturn.py
"""
from __future__ import annotations

import random
import re
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9350"
BASE = "https://metaso.cn/"


def pause(lo=1.5, hi=3.2) -> None:
    time.sleep(random.uniform(lo, hi))


def ask(page, prompt: str, wait: float = 22.0) -> str:
    inp = page.locator("textarea.search-consult-textarea").first
    inp.wait_for(state="visible", timeout=20000)
    inp.click()
    inp.fill(prompt)
    pause(0.8, 1.5)
    page.keyboard.press("Enter")
    deadline = time.monotonic() + wait
    last, stable = "", 0
    while time.monotonic() < deadline:
        txt = page.locator("body").inner_text()
        if "展开讲讲" in txt or "思考了" in txt:
            if txt == last:
                stable += 1
            else:
                stable, last = 0, txt
            if stable >= 2:
                return txt
        time.sleep(1.6)
    return page.locator("body").inner_text()


def main() -> None:
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(CDP)
        ctx = b.contexts[0] if b.contexts else b.new_context()
        page = ctx.pages[0]

        # 只开一次会话（当前已在 S1，不再新建）
        url0 = page.url
        print(f"[0] 沿用当前会话 url={url0}")

        # 第1轮：自我介绍锚点
        ask(page, "用一个词告诉我你是做什么的，只答一个词")
        pause()
        print(f"[1] 轮1 完成 url={page.url}")

        # 第2轮：记忆检测（引用第1轮）
        tail = ask(page, "我上一轮问了你什么？只回答那一个词的问题内容")
        print(f"[2] 轮2 记忆检测: {tail[-220:].replace(chr(10),' | ')}")
        pause()

        # 第3轮：再记忆检测（问更早的）
        tail = ask(page, "在这个会话里，我总共问了你几个问题？只答数字")
        print(f"[3] 轮3 计数检测: {tail[-200:].replace(chr(10),' | ')}")

        # 保持会话，不关窗口
        time.sleep(20)


if __name__ == "__main__":
    main()