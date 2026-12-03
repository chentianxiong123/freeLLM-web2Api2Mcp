"""实验：自起一个 CDP Chrome → 百度搜索 → 移出视野/拉回 → 通知 → 用完只关自己。

自己启动 Chrome 并记住 pid（不碰用户正在用的浏览器）。
独立 user-data-dir + 独立端口，用完 terminate 自己那个进程。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
import time

from playwright.sync_api import sync_playwright

DEFAULT_PORT = 9333


def launch_chrome(port: int) -> tuple[subprocess.Popen, str]:
    """自起一个隔离的 Chrome，返回 (进程, user_data_dir)。"""
    exe = shutil.which("google-chrome") or shutil.which("chromium") \
        or shutil.which("chrome")
    if not exe:
        raise SystemExit("找不到 chrome/chromium 可执行文件")
    udir = tempfile.mkdtemp(prefix=f"tutor-exp-{port}-")
    proc = subprocess.Popen(
        [exe, f"--remote-debugging-port={port}", f"--user-data-dir={udir}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    # 等 CDP 就绪
    import urllib.request
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    return proc, udir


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


def main() -> None:
    ap = argparse.ArgumentParser(description="CDP 拟人搜索演示（自起隔离 Chrome）")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--query", default="playwright cdp 自动化")
    args = ap.parse_args()

    proc, udir = launch_chrome(args.port)
    chrome_pid = proc.pid  # 记住自己起的这个 pid
    print(f"已自起 Chrome pid={chrome_pid} port={args.port}")
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{args.port}")
            ctx = browser.contexts[0] if browser.contexts else browser.new_context()
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            page.goto("https://www.baidu.com",
                      wait_until="domcontentloaded", timeout=45000)
            time.sleep(1.0)

            ok = move(chrome_pid, 9999, 0)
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
            print(f'[2] 搜索完成 标题="{page.title()}" 结果≈{results}')

            subprocess.run(["notify-send", "-u", "low",
                            "✅ 搜索完成", f'{args.query} · 结果≈{results}条'],
                           check=False)
            print("[3] 已发系统通知")

            ok2 = move(chrome_pid, 0, 0)
            print(f"[4] 拉回桌面: {ok2}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(udir, ignore_errors=True)
        print(f"已关闭自起 Chrome(pid={chrome_pid}) 并清理 {udir}")


if __name__ == "__main__":
    main()