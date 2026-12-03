"""长期持有 CDP Chrome（独立 profile + 独立端口），pid/port 落盘，进程不关。

用法：
    PYTHONPATH=. ./venv/bin/python -u experiments/hold_cdp_browser.py --port 9350
    # 之后其他脚本用 --cdp http://127.0.0.1:9350 连它；用 --kill 关掉它
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

HOLD_FILE = "/tmp/tutor-cdp-hold.json"


def main() -> None:
    ap = argparse.ArgumentParser(description="长期持有 CDP Chrome")
    ap.add_argument("--port", type=int, default=9350)
    ap.add_argument("--kill", action="store_true", help="关掉已持有的浏览器")
    args = ap.parse_args()

    if args.kill:
        if os.path.exists(HOLD_FILE):
            meta = json.load(open(HOLD_FILE))
            os.kill(meta["pid"], 15)
            print(f"已向 pid={meta['pid']} 发 TERM")
            shutil.rmtree(meta["udir"], ignore_errors=True)
            os.remove(HOLD_FILE)
        return

    exe = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
    udir = tempfile.mkdtemp(prefix=f"tutor-hold-{args.port}-")
    proc = subprocess.Popen(
        [exe, f"--remote-debugging-port={args.port}", f"--user-data-dir={udir}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/version", timeout=1)
            break
        except Exception:
            time.sleep(0.25)
    meta = {"pid": proc.pid, "port": args.port, "udir": udir}
    json.dump(meta, open(HOLD_FILE, "w"))
    print(f"已启动长期 Chrome pid={proc.pid} port={args.port} udir={udir}")
    print(f"记录 -> {HOLD_FILE}")
    print("进程保持存活（前台阻塞，Ctrl+C 或 --kill 结束）")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        shutil.rmtree(udir, ignore_errors=True)
        os.remove(HOLD_FILE)


if __name__ == "__main__":
    main()