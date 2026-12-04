"""端到端测试：mock LLM 网站自己打自己，不打真上游。

流程：起 mock 网站(8899) + 隔离 ui_server(8890，独立数据目录)
→ MCP 握手 → web_search 两轮 → 断言回答 + 会话续接 + 绑定落盘。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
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
UI_PORT = 8890
BASE = f"http://127.0.0.1:{UI_PORT}"


def wait_http(url: str, timeout: float = 40) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return False


def txt(r):
    return r.content[0].text if r.content else ""


def _platforms(mock_url: str) -> dict:
    return {
        "mockllm": {
            "name": "MockLLM（测试）",
            "url": mock_url,
            "verified": True,
            "input_selector": "textarea",
            "pick_largest_input": False,
            "open_new_chat": True,
            "new_chat_button_text": "新对话",
            "new_chat_shortcut": "",
            "send_selector": "",
            "send_enter": True,
            "message_list_selector": ".markdown-body",
            "exclude_selectors": [],
            "generating_selector": "",
            "anchor_normalize": True,
            "answer_max_len": 4000,
            "supports_image": False,
            "genimage_prefix": "",
            "fallback_stable_rounds": 2,
            "headless": True,
            "ready_selector": "textarea",
            "conversation_id_pattern": r"cid=(\d+)",
            "conversation_url_fmt": "{base}?cid={id}",
            "logged_in_selector": "textarea",
            "logged_out_selector": "",
            "answer_selector": "",
            "extra": {},
            "last_message_only": False,
            "capability": ["chat", "search", "research"],
        }
    }


async def mcp_flow() -> None:
    hc = httpx2.AsyncClient(headers={"Authorization": "Bearer cursor-1"},
                            timeout=httpx2.Timeout(120))
    async with streamable_http_client(f"{BASE}/mcp/", http_client=hc) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            assert any(t.name == "web_search" for t in tools.tools), "web_search 工具缺失"

            h = txt(await s.call_tool("web2mcp_handshake", {}))
            token = re.search(r"`([^`]+)`", h).group(1)
            print("① 握手 token:", token)

            # 绑定应落在隔离会话池（search + research 两槽）
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            assert len(mine) == 2, f"应有两个槽的绑定，实际 {mine}"
            assert all(x.get("platform") == "mockllm" for x in mine), mine
            print("② 握手即预留：", [(x["session"], x["platform"]) for x in mine])

            # 第一轮（真实打 mock 网站）
            a1 = txt(await s.call_tool("web_search", {"query": "苹果是什么", "token": token}))
            assert "mock回答：苹果是什么" in a1, f"第一轮回答不对: {a1!r}"
            print("③ 第一轮:", a1[:60])

            # 第二轮（续接，同 token 同会话）
            a2 = txt(await s.call_tool("web_search", {"query": "香蕉是什么", "token": token}))
            assert "mock回答：香蕉是什么" in a2, f"第二轮回答不对: {a2!r}"
            print("④ 第二轮:", a2[:60])

            # 会话槽应已填充 cid+url
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            search = next(x for x in mine if x["session"] == "search")
            assert search.get("cid") and search.get("url"), f"search 槽没会话: {search}"
            assert search["calls"] >= 1
            print("⑤ search 槽:", search["platform"], "cid:", search["cid"], "calls:", search["calls"])

            # 重新握手 → 新 token 新绑定，旧的保留
            h2 = txt(await s.call_tool("web2mcp_handshake", {}))
            t2 = re.search(r"`([^`]+)`", h2).group(1)
            assert t2 != token
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            assert any(x.get("consumer") == token for x in sp), "旧绑定被删了"
            print("⑥ 重新握手，旧绑定保留 ✓")

    print("\n✅ 全链路通过：mock 网站自测（握手→提问→续接→重绑）")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mock-e2e-"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    mock_url = f"http://127.0.0.1:{MOCK_PORT}/"

    (tmp / "platforms.json").write_text(
        json.dumps(_platforms(mock_url), ensure_ascii=False, indent=1), encoding="utf-8")
    (tmp / "data" / "settings.json").write_text(json.dumps({
        "browser": "chrome", "headless": True, "mode": "persistent", "connect_cdp": "",
        "min_interval": 0, "max_interval": 0,
        "services": {
            "search": {"pool": [{"platform": "mockllm", "model": "", "timeout": 60}]},
            "research": {"pool": [{"platform": "mockllm", "model": "", "timeout": 60}]},
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {"mockllm": True}, "login": {"mockllm": True}, "verified": {"mockllm": True},
    }), encoding="utf-8")

    env = dict(os.environ,
               FREELLM_DATA_DIR=str(tmp / "data"),
               FREELLM_PLATFORM_DATA=str(tmp / "platforms.json"))

    mock = subprocess.Popen(
        [str(PY), str(ROOT / "tests" / "mock_llm_site.py"), str(MOCK_PORT)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ui = subprocess.Popen(
        [str(PY), str(ROOT / "ui_server.py"), "--host", "127.0.0.1", "--port", str(UI_PORT)],
        env=env, stdout=open(tmp / "ui.log","wb"), stderr=subprocess.STDOUT)
    try:
        assert wait_http(f"http://127.0.0.1:{MOCK_PORT}/"), "mock 网站没起来"
        assert wait_http(f"{BASE}/api/platforms"), "ui_server 没起来"
        asyncio.run(mcp_flow())
        return 0
    finally:
        print("=== ui.log ===\n" + (tmp / "ui.log").read_text(errors="replace")[-2500:])
        for p in (mock, ui):
            p.kill()
        time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())


import pytest  # noqa: E402  - 仅 pytest 入口用


@pytest.mark.mock
def test_mock_mcp_e2e():
    """mock 网站自测：不打真上游（起浏览器，重；-m mock 手动跑）。"""
    assert main() == 0