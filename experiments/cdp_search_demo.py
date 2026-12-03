"""实验：CDP 控制真 Chrome 做拟人搜索（移出视野 → 搜索 → 通知 → 拉回）。

复用已开着的 CDP Chrome（默认 http://127.0.0.1:9222，真指纹/真 cookie，风控最小）。
窗口移到屏幕外（xdotool），不占当前桌面、不抢焦点；搜完拉回。
搜索框用 force 绕过 offscreen 可见性检查。

用法：
    google-chrome --remote-debugging-port=9222 --user-data-dir=/tmp/cdp-demo-profile about:blank &
    PYTHONPATH=. ./venv/bin/python -u experiments/cdp_search_demo.py
"""
from __future__ import annotations

import argparse
import subprocess
import time
from urllib.parse import quote

from playwright.sync_api import sync_playwright


def x11_wid(pid: int) -> str | None:
    r = subprocess.run(["xdotool", "search", "--pid", str(pid)],
                       capture_output=True, text=True, timeout=5)
    ids = [x for x in r.stdout.split() if x.strip()]
    return ids[-1] if ids else None


def move(pid: int, x: int, y: int) -> bool:
    wid = x11_wid(pid)
    if not wid:
        return False
    r = subprocess.run(["xdotool", "windowmove", wid, str(x), str(y)],
                       capture_output=True, timeout=5)
    return r.returncode == 0


def find_chrome_pid_by_port(port: int) -> int | None:
    r = subprocess.run(["pgrep", "-f", f"remote-debugging-port={port}"],
                       capture_output=True, text=True, timeout=5)
    ids = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
    return ids[0] if ids else None


def main() -> None:
    ap = argparse.ArgumentParser(description="CDP 拟人搜索演示")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--query", default="playwright cdp 自动化")
    args = ap.parse_args()

    pid = find_chrome_pid_by_port(args.port)
    if pid is None:
        raise SystemExit(f"未找到 --remote-debugging-port={args.port} 的 Chrome")

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(args.cdp)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        page.goto("https://www.baidu.com", wait_until="domcontentloaded", timeout=45000)
        time.sleep(1.0)

        ok = move(pid, 9999, 0)  # 移出视野
        print(f"[1] 移出视野(屏幕外): {ok}")

        box = page.locator("#kw").first
        box.fill(args.query, force=True)
        box.press("Enter")
        try:
            page.wait_for_load_state("domcontentloaded", timeout=30000)
        except Exception:
            pass
        time.sleep(2.5)
        results = page.locator("h3").count()
        first = ""
        try:
            first = page.locator("h3").first.inner_text(timeout=3000)
        except Exception:
            pass
        print(f'[2] 搜索完成 标题="{page.title()}" 结果≈{results} 首条="{first}"')

        subprocess.run(["notify-send", "-u", "low",
                        "✅ 搜索完成", f'{args.query} · 结果≈{results}条'], check=False)
        print("[3] 已发系统通知")

        ok2 = move(pid, 0, 0)  # 拉回
        print(f"[4] 拉回桌面: {ok2} —— 请看屏幕")


if __name__ == "__main__":
    main()