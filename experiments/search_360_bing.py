"""实验：CDP 控制的 Chrome 在 360 搜索 + Bing 各搜一次，抓结果总结成 Markdown。

复用已开着的 CDP Chrome（默认 http://127.0.0.1:9222）。
窗口移到屏幕外，不干扰用户；搜完拉回。

用法：
    PYTHONPATH=. ./venv/bin/python -u experiments/search_360_bing.py \
        --out docs/search-360-bing.md --query "playwright cdp 自动化 浏览器控制"
"""
from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path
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


def grab_bing(page) -> list[dict]:
    out = []
    for li in page.locator("li.b_algo").all()[:10]:
        try:
            a = li.locator("h2 a").first
            title = a.inner_text(timeout=2000)
            href = a.get_attribute("href") or ""
            snippet = ""
            try:
                snippet = li.locator(".b_caption p, p").first.inner_text(timeout=1500)
            except Exception:
                pass
            if title.strip():
                out.append({"title": title.strip(), "url": href, "snippet": snippet.strip()})
        except Exception:
            continue
    return out


def grab_360(page) -> list[dict]:
    out = []
    for li in page.locator("li.res-list, li.result").all()[:10]:
        try:
            a = li.locator("h3 a").first
            title = a.inner_text(timeout=2000)
            href = a.get_attribute("href") or ""
            snippet = ""
            try:
                snippet = li.locator(".res-desc, .res-rich, p").first.inner_text(timeout=1500)
            except Exception:
                pass
            if title.strip():
                out.append({"title": title.strip(), "url": href, "snippet": snippet.strip()})
        except Exception:
            continue
    return out


def search(page, engine: str, query: str) -> list[dict]:
    if engine == "bing":
        page.goto(f"https://www.bing.com/search?q={quote(query)}",
                  wait_until="domcontentloaded", timeout=45000)
    else:
        page.goto(f"https://www.so.com/s?q={quote(query)}",
                  wait_until="domcontentloaded", timeout=45000)
    time.sleep(2.5)
    return grab_bing(page) if engine == "bing" else grab_360(page)


def main() -> None:
    ap = argparse.ArgumentParser(description="360 + Bing 搜索总结")
    ap.add_argument("--cdp", default="http://127.0.0.1:9222")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--query", default="playwright cdp 自动化 浏览器控制")
    ap.add_argument("--out", default="docs/search-360-bing.md")
    args = ap.parse_args()

    pid = find_chrome_pid_by_port(args.port)
    out_path = Path(args.out)

    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(args.cdp)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        page = ctx.pages[0] if ctx.pages else ctx.new_page()

        if pid:
            move(pid, 9999, 0)
            time.sleep(0.8)

        results = {}
        for eng in ("360", "bing"):
            try:
                results[eng] = search(page, eng, args.query)
                print(f"[{eng}] 抓到 {len(results[eng])} 条")
            except Exception as exc:
                results[eng] = []
                print(f"[{eng}] 失败: {exc}")

        if pid:
            move(pid, 0, 0)

        lines = [f"# 搜索总结：{args.query}", "",
                 f"> 引擎：360 搜索 + Bing · 时间：{time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
        for eng in ("360", "bing"):
            lines.append(f"## {eng} 结果（{len(results[eng])} 条）")
            lines.append("")
            for i, r in enumerate(results[eng], 1):
                lines.append(f"{i}. **{r['title']}**")
                if r["url"]:
                    lines.append(f"   - 链接：{r['url']}")
                if r["snippet"]:
                    lines.append(f"   - 摘要：{r['snippet']}")
            lines.append("")
        lines.append("## 综合小结")
        lines.append("")
        seen, merged = set(), []
        for eng in ("360", "bing"):
            for r in results[eng]:
                key = r["title"][:20]
                if key and key not in seen:
                    seen.add(key)
                    merged.append(r)
        lines.append(f"去重后共 {len(merged)} 条独立结果，主题集中在：")
        for r in merged[:8]:
            lines.append(f"- {r['title']}")
        out_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"已写入 {out_path}")


if __name__ == "__main__":
    main()