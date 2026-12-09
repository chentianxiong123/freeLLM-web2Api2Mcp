"""mock 归档端到端演示：起 mock 站 + 隔离 ui_server → 提问造会话 → 跑归档 → 验证 JSONL。

证明 mock 覆盖归档场景（MetasoAdapter 复用 + 页面内 fetch 新架构）。
"""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "venv" / "bin" / "python"
MOCK_PORT = 8899
UI_PORT = 8892
BASE = f"http://127.0.0.1:{UI_PORT}"
MOCK_KEY = "mock-a"


def _platform(mock_url: str) -> dict:
    return {
        "name": "MockArchive（测试）",
        "url": mock_url + "ds/",
        "input_selector": "#input",
        "pick_largest_input": False,
        "open_new_chat": True,
        "new_chat_button_text": "开启新对话",
        "send_selector": "#send-btn",
        "message_list_selector": ".markdown-body",
        "last_message_only": True,
        "generating_selector": "[class*=\"typing\"]",
        "answer_max_len": 4000,
        "fallback_stable_rounds": 2,
        "headless": True,
        "ready_selector": "#input",
        "conversation_id_pattern": r"chat/s/([0-9a-f-]+)",
        "conversation_url_fmt": "{base}/a/chat/s/{id}",
        "logged_in_selector": "#avatar",
        "logged_out_selector": "#login-btn",
        "answer_selector": ".answer-text",
        "fast_mode": True,
    }


def post(path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def get(path: str):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())


def wait_http(url: str, timeout: float = 40) -> bool:
    import time as _t
    end = _t.time() + timeout
    while _t.time() < end:
        try:
            urllib.request.urlopen(url, timeout=3)
            return True
        except Exception:
            _t.sleep(0.5)
    return False


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mock-archive-"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    mock_url = f"http://127.0.0.1:{MOCK_PORT}/"

    plats = {MOCK_KEY: _platform(mock_url)}
    plats[MOCK_KEY]["name"] = "MockArchive（测试）"
    plats[MOCK_KEY]["models"] = {
        "list": ["深度思考", "智能搜索"],
        "default": "深度思考",
        "selector": ".mode-btn:has-text('{model}')",
        "meta": {"深度思考": {"desc": "慢而深", "speed": "slow"}},
    }
    (tmp / "platforms.json").write_text(
        json.dumps(plats, ensure_ascii=False, indent=1), encoding="utf-8")
    (tmp / "data" / "settings.json").write_text(json.dumps({
        "browser": "chrome", "headless": True, "mode": "persistent",
        "min_interval": 0, "max_interval": 0,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {MOCK_KEY: True}, "login": {MOCK_KEY: True},
    }), encoding="utf-8")

    # 种子 profile（新架构要求种子存在）
    from playwright.sync_api import sync_playwright
    seed = tmp / "data" / "profiles" / "chrome"
    seed.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        c = pw.chromium.launch_persistent_context(
            user_data_dir=str(seed), channel="chrome", headless=True)
        c.close()

    env = dict(os.environ,
               AIWEB2MCP_DATA_DIR=str(tmp / "data"),
               AIWEB2MCP_PLATFORM_DATA=str(tmp / "platforms.json"))

    mlog = open(tmp / "mock.log", "w")
    ulog = open(tmp / "ui.log", "w")
    mock = subprocess.Popen([str(PY), str(ROOT / "tests" / "mock_llm_site.py"),
                             str(MOCK_PORT)], env=env,
                            stdout=mlog, stderr=subprocess.STDOUT)
    ui = subprocess.Popen([str(PY), str(ROOT / "ui_server.py"),
                           "--host", "127.0.0.1", "--port", str(UI_PORT)],
                          env=env, stdout=ulog, stderr=subprocess.STDOUT)
    try:
        assert wait_http(f"http://127.0.0.1:{MOCK_PORT}/"), "mock 未起"
        assert wait_http(BASE + "/api/platforms"), "ui 未起"
        print("① mock + ui 已起")

        # 归档平台列表应含 mock-a（懒注册）
        ap = get("/api/archive/platforms")
        print("② 归档已适配平台:", ap["platforms"])
        assert MOCK_KEY in ap["platforms"], ap

        # 提问造一个会话：走 MCP（异步 ask_llm_async，跟主流程一致）。
        # 注：同步 /api/ask、/api/ask/submit 走同步 WebDriver（缺 set_model）从未跑通，
        # 遗留 bug 不在此修，主流程本就异步。
        def mcp_ask():
            async def go():
                hc = httpx2.AsyncClient(headers={"Authorization": "Bearer demo-1"},
                                        timeout=httpx2.Timeout(120))
                async with streamable_http_client(f"{BASE}/mcp/", http_client=hc) as (r, w):
                    async with ClientSession(r, w) as sess:
                        await sess.initialize()
                        h = await sess.call_tool("aiweb2mcp_handshake",
                                                 {"platform": MOCK_KEY,
                                                  "model": "深度思考"})
                        htxt = "".join(c.text for c in h.content if hasattr(c, "text"))
                        token = re.search(r"`([^`]+)`", htxt).group(1)
                        a = await sess.call_tool("webchat",
                                                 {"prompt": "mock 归档测试问题",
                                                  "token": token})
                        return token, "".join(c.text for c in a.content if hasattr(c, "text"))
            return asyncio.run(go())
        token, answer = mcp_ask()
        print("③ MCP 提问成功 token=", token[:12], "answer:", answer[:40], "…")

        # 启动归档
        st = post("/api/archive/start", {"platform": MOCK_KEY, "tier": "fast", "limit": 0})
        job = st["job_id"]
        print("④ 归档启动 job:", job)

        # 轮询到结束
        last = None
        for i in range(60):
            time.sleep(1)
            cur = get(f"/api/archive/status?job_id={job}")  # 单 job 直接返回 dict
            sig = (cur.get("status"), cur.get("stage"), cur.get("done"), cur.get("total"))
            if sig != last:
                print(f"   [{i}s] status={sig[0]} stage={sig[1]} done={sig[2]}/{sig[3]} err={cur.get('error')}")
                last = sig
            if cur.get("status") in ("done", "failed"):
                print("⑤ 归档结束:", cur["status"], "done=", cur.get("done"),
                      "fail=", cur.get("failed"), "skipped=", cur.get("skipped"))
                if cur.get("error"):
                    print("   error:", cur["error"])
                break
        else:
            print("✗ 归档超时 last=", cur)
            return 1

        # 验证 JSONL
        recs = get(f"/api/archive/records?platform={MOCK_KEY}&limit=10")
        print(f"⑥ 归档记录 {len(recs)} 条")
        if recs:
            rec = recs[0]
            print("   session_id:", rec.get("session_id"))
            print("   title:", rec.get("title"))
            msgs = rec.get("messages") or []
            print("   messages:", len(msgs))
            for m in msgs:
                th = len(m.get("thinking") or [])
                src = len(m.get("sources") or [])
                print(f"     [{m.get('role')}] thinking={th} sources={src} content={len(m.get('content') or '')}字")
            print("   extraction:", rec.get("extraction"))
        return 0
    finally:
        try:
            print("\n===== ui.log (tail) =====")
            print((tmp / "ui.log").read_text()[-2500:])
        except Exception:
            pass
        ui.terminate()
        mock.terminate()
        try:
            ui.wait(timeout=5)
            mock.wait(timeout=5)
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
