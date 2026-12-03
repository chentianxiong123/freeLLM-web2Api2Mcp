"""秘塔 续接/切会话 测试（拟人节奏版）。

要点：不像机器人那样频繁回首页重开，而是：
- 新会话才回首页（正常用户行为）
- 续接 = 直接 goto 会话 URL（带 conversationId）
- 每步之间随机延迟，节奏放慢

用法：PYTHONPATH=. ./venv/bin/python -u experiments/metaso_resume_calmo.py
"""
from __future__ import annotations

import random
import re
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9350"
BASE = "https://metaso.cn/"


def pause(lo=1.2, hi=2.6) -> None:
    time.sleep(random.uniform(lo, hi))


def cid_of(url: str) -> str:
    m = re.search(r"conversationId=(\d+)", url) or re.search(r"/chat/(\d+)", url)
    return m.group(1) if m else ""


def ask(page, prompt: str, wait: float = 20.0) -> str:
    inp = page.locator("textarea.search-consult-textarea").first
    inp.wait_for(state="visible", timeout=20000)
    inp.click()
    inp.fill(prompt)
    pause(0.6, 1.2)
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

        # ---- 新会话 #1 ----
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        pause(2.5, 4.0)
        body = ask(page, "用一句话介绍你的名字，只回答名字")
        url1, c1 = page.url, cid_of(page.url)
        print(f"[S1] url={url1} cid={c1}")

        pause(2.0, 3.5)
        # ---- 新会话 #2（回首页重开 = 正常用户新建）----
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        pause(2.5, 4.0)
        body = ask(page, "用一句话介绍你的名字，只回答名字")
        url2, c2 = page.url, cid_of(page.url)
        print(f"[S2] url={url2} cid={c2}")

        pause(2.0, 3.5)
        # ---- 续接 S1：直接跳回会话 URL（不再回首页）----
        page.goto(url1, wait_until="domcontentloaded", timeout=30000)
        pause(3.0, 5.0)
        body = ask(page, "我刚才问你的第一个问题是什么？只回答问题内容")
        print(f"[S3] 续接S1 url={page.url}")
        tail = page.locator("body").inner_text()[-500:]
        print(f"[S3] 回答: {tail[-260:].replace(chr(10),' | ')}")

        print("\n=== 结论 ===")
        print(f"cid1={c1} cid2={c2} 不同={c1 != c2}")
        print("续接上下文:", "✅ 在" if ("名字" in tail or "介绍" in tail) else "⚠️ 需人工看")
        # 保持窗口开着
        time.sleep(30)


if __name__ == "__main__":
    main()