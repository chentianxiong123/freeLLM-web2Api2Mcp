"""测试：秘塔AI搜索 会话续接（匿名）。

连长期持有的 CDP Chrome（9350），保持窗口可见（不移出屏幕），
做用户要求的链路：
  session#1 发问题 A -> 记 URL/cid
  session#2 发问题 B -> 记 URL/cid
  切回 session#1 -> 问"我刚才第一个问题是什么" -> 看能否续上

用法：PYTHONPATH=. ./venv/bin/python -u experiments/metaso_session_test.py
"""
from __future__ import annotations

import json
import subprocess
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9350"
BASE = "https://metaso.cn/"


def connect():
    import urllib.request
    for _ in range(30):
        try:
            urllib.request.urlopen(CDP + "/json/version", timeout=1)
            return True
        except Exception:
            time.sleep(0.3)
    return False


def cid_of(url: str) -> str:
    import re
    m = re.search(r"/chat/(\d+)", url)
    return m.group(1) if m else ""


def ask(page, prompt: str, wait: float = 10.0) -> str:
    """在秘塔当前会话里发一个问题，返回 (回答文本)。"""
    inp = page.locator("textarea.search-consult-textarea, textarea").first
    inp.click()
    inp.fill(prompt)
    time.sleep(0.5)
    page.keyboard.press("Enter")
    # 等回答出现（轮询 body 文本稳定）
    deadline = time.monotonic() + wait
    last, stable = "", 0
    while time.monotonic() < deadline:
        txt = page.locator("body").inner_text()
        if "思考了" in txt or "展开讲讲" in txt:
            if txt == last:
                stable += 1
            else:
                stable, last = 0, txt
            if stable >= 2:
                return txt
        time.sleep(1.5)
    return page.locator("body").inner_text()


def main() -> None:
    if not connect():
        raise SystemExit("长期 Chrome 未就绪（先跑 hold_cdp_browser.py）")
    with sync_playwright() as pw:
        b = pw.chromium.connect_over_cdp(CDP)
        ctx = b.contexts[0] if b.contexts else b.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        # 打开秘塔，起一个新会话（首页）
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        print(f"[0] 打开 {BASE} url={page.url}")

        # ---- session#1 问题 A ----
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        txt = ask(page, "用一句话介绍你的名字，只回答名字")
        url1 = page.url
        cid1 = cid_of(url1)
        print(f"[S1] 问题A 完成 url={url1} cid={cid1}")
        print(f"[S1] 回答预览: {txt[:120]!r}")

        # ---- session#2 问题 B（新开首页 = 新会话）----
        page.goto(BASE, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        txt = ask(page, "用一句话介绍你的名字，只回答名字")
        url2 = page.url
        cid2 = cid_of(url2)
        print(f"[S2] 问题B 完成 url={url2} cid={cid2}")
        print(f"[S2] 回答预览: {txt[:120]!r}")

        # ---- 切回 session#1，看上下文能否续上 ----
        page.goto(url1, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        print(f"[S3] 已跳回 session#1 url={page.url}")
        txt = ask(page, "我刚才问你的第一个问题是什么？只回答问题内容")
        print(f"[S3] 续接回答预览: {txt[:200]!r}")

        print("\n=== 结论 ===")
        print(f"cid1={cid1} cid2={cid2} 是否不同: {cid1 != cid2}")
        print(f"S1 上下文是否还在: {'✅ 续上' if '名字' in txt or '介绍' in txt else '⚠️ 可能丢失'}")

        # 保持窗口开着供查看
        time.sleep(60)


if __name__ == "__main__":
    main()