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


def _platform(mock_url: str, suffix: str = "ds/") -> dict:
    """DeepSeek 风格平台配置（URL 形如 /{suffix}a/chat/s/{uuid}）。"""
    return {
        "name": "MockDeepSeek（测试）",
        "url": mock_url + suffix,
        "input_selector": "#input",
        "pick_largest_input": False,
        "open_new_chat": True,
        "new_chat_button_text": "开启新对话",
        "new_chat_shortcut": "",
        "send_selector": "#send-btn",
        "message_list_selector": "#messages",
        "exclude_selectors": [".toolbar"],
        "generating_selector": "[class*=\"typing\"]",
        "anchor_normalize": True,
        "answer_max_len": 4000,
        "fallback_stable_rounds": 2,
        "headless": True,
        "ready_selector": "#input",
        "conversation_id_pattern": r"chat/s/([0-9a-f-]+)",
        "conversation_url_fmt": "{base}/a/chat/s/{id}",
        "logged_in_selector": "#avatar",
        "logged_out_selector": "#login-btn",
        "answer_selector": ".answer-text",
        "thinking_selector": ".thinking",
        "thinking_toggle_selector": ".thinking-toggle",
        "thinking_body_selector": ".thinking-body",
        "sources_item_selector": ".source-item",
        "sources_trigger_selector": ".sources-trigger",
        "source_fields": {
            "domain": ".source-domain",
            "title": ".source-title",
            "snippet": ".source-snippet",
            "date": ".source-date",
        },
        "last_message_only": False,
    }


def _platforms(mock_url: str) -> dict:
    """两个 mock 平台：/ds/（快）和 /ds2/（慢，生成中 1.5s），测握手轮换。"""
    fast = _platform(mock_url, "ds/")
    slow = _platform(mock_url, "ds2/")
    slow["name"] = "MockDeepSeek-慢（测试）"
    models = {
        "list": ["深度思考", "智能搜索"],
        "default": "深度思考",
        "selector": ".mode-btn:has-text('{model}')",
        "meta": {"深度思考": {"desc": "慢而深", "speed": "slow"},
                 "智能搜索": {"desc": "联网", "speed": "medium"}},
    }
    fast["models"] = models
    slow["models"] = models
    return {"deepseek": fast, "deepseek-slow": slow}


def _service_pool() -> list[dict]:
    return [{"platform": "deepseek", "model": "深度思考", "timeout": 60},
            {"platform": "deepseek-slow", "model": "深度思考", "timeout": 60}]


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
            p1 = next(x["platform"] for x in mine if x["session"] == "search")
            assert p1 in ("deepseek", "deepseek-slow"), p1
            print("② 握手即预留：", [(x["session"], x["platform"]) for x in mine])

            # 第一轮（真实打 mock 网站；rich 平台会带模式 + 生成中）
            a1 = txt(await s.call_tool("web_search", {"query": "苹果是什么", "token": token}))
            assert "mock回答：苹果是什么" in a1, f"第一轮回答不对: {a1!r}"
            if p1 in ("deepseek", "deepseek-slow"):
                assert "[模式：深度思考]" in a1, f"平台回答应带模式标签: {a1!r}"
            print(f"③ 第一轮 [{p1}]:", a1[:60])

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

            # 重新握手 → 新 token，且绑定轮换到另一个平台（两个 mock 平台都空闲）
            h2 = txt(await s.call_tool("web2mcp_handshake", {}))
            t2 = re.search(r"`([^`]+)`", h2).group(1)
            assert t2 != token
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine2 = [x for x in sp if x.get("consumer") == t2]
            p2 = next(x["platform"] for x in mine2 if x["session"] == "search")
            assert p2 != p1, f"轮换应绑不同平台: {p1} vs {p2}"
            assert any(x.get("consumer") == token for x in sp), "旧绑定被删了"
            print(f"⑥ 重新握手 → {p2}（轮换，旧绑定保留）✓")

            # ⑦ 重复提问：无本地缓存，每次都真打上游（回答一致，但确实访问了上游）
            t0 = time.time()
            a1c = txt(await s.call_tool("web_search", {"query": "苹果是什么", "token": token}))
            dt = time.time() - t0
            assert a1c == a1, f"同问应返回同样的回答: {a1c!r} != {a1!r}"
            print(f"⑦ 重复提问 [{dt:.2f}s] 真打上游，同回答 ✓")

            # ⑧ 研究分槽：web_research → research 槽填充（和 search 分开）
            r1 = txt(await s.call_tool("web_research", {"topic": "量子纠缠", "token": token}))
            assert "mock回答：量子纠缠" in r1, f"研究回答不对: {r1!r}"
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            search = next(x for x in mine if x["session"] == "search")
            research = next(x for x in mine if x["session"] == "research")
            assert search.get("cid") and research.get("cid"), f"两个槽都该有会话: {mine}"
            assert search["cid"] != research["cid"], "搜索/研究会话不应是同一个"
            print("⑧ 研究分槽 ✓ search cid", search["cid"], "≠ research cid", research["cid"])

            # ⑨ 用量日志：每轮一条，含 token 账
            tasks = json.load(urllib.request.urlopen(f"{BASE}/api/tasks", timeout=10))
            mine_t = [x for x in tasks if x.get("consumer") == token]
            assert len(mine_t) >= 3, f"应有 ≥3 条用量日志，实际 {len(mine_t)}: {mine_t}"
            for row in mine_t:
                assert row.get("tokens_in", 0) >= 0 and row.get("tokens_out", 0) >= 0
            print(f"⑨ 用量日志 {len(mine_t)} 条 ✓（含 token 账）")
            print("   ", [(x["platform"], x["tokens_in"], x["tokens_out"], x["cached_tokens"]) for x in mine_t][:4])

            # ⑩ OpenAI 口径：思考区计入输出（reasoning），引用来源计入输入（检索注入）
            assert any(r.get("thinking_tokens", 0) > 0 for r in mine_t), \
                f"思考区应计入 tokens_out: {mine_t}"
            assert all(r.get("sources_count", 0) > 0 for r in mine_t), \
                f"引用来源应被抓到: {mine_t}"
            usage = json.load(urllib.request.urlopen(f"{BASE}/api/usage", timeout=10))
            assert usage.get("thinking_tokens", 0) > 0, usage
            assert usage.get("retrieved_tokens", 0) > 0, usage
            print(f"⑩ OpenAI 口径 ✓ thinking={usage['thinking_tokens']} "
                  f"retrieved={usage['retrieved_tokens']}")

    print("\n✅ 全链路通过：mock 网站自测（握手→提问→续接→重绑→重复提问→分槽→用量）")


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
            "search": {"pool": _service_pool()},
            "research": {"pool": _service_pool()},
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {"deepseek": True, "deepseek-slow": True},
        "login": {"deepseek": True, "deepseek-slow": True},
        "verified": {"deepseek": True, "deepseek-slow": True},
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