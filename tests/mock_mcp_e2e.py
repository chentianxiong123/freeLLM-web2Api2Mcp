"""端到端测试：mock LLM 网站自己打自己，不打真上游。

流程：起 mock 网站(8899) + 隔离 ui_server(8890，独立数据目录)
→ 握手选上游 → webchat 多轮 → 断言回答 + 会话续接 + 绑定落盘 + 记账不串。

架构（见 docs/architecture-token-binding.md）：
  一个 token = 一个 (平台, 模式) = 一个上游会话，握手时定死。
  不区分搜索/研究，统一 webchat。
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
        "message_list_selector": ".markdown-body",  # 多轮时多节点（与秘塔同构）
        "last_message_only": True,  # 只取最后答案节点（验证多节点完成判据）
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
        "fast_mode": True,  # mock 快速模式：关拟人延迟
    }


def _platforms(mock_url: str) -> dict:
    """两个 mock 平台：/ds/（快）和 /ds2/（慢，生成中 1.5s）。"""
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


async def mcp_flow() -> None:
    hc = httpx2.AsyncClient(headers={"Authorization": "Bearer cursor-1"},
                            timeout=httpx2.Timeout(120))
    async with streamable_http_client(f"{BASE}/mcp/", http_client=hc) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            names = {t.name for t in tools.tools}
            assert "webchat" in names, f"webchat 工具缺失: {names}"
            assert "webchat_detailed" in names, f"webchat_detailed 工具缺失: {names}"
            assert "web_search" not in names, f"web_search 应已删除: {names}"
            assert "web_search" not in names, f"web_search 应已删除: {names}"
            assert "web_research" not in names, f"web_research 应已删除: {names}"
            print("① 工具:", sorted(names))

            # ---- 列表：握手前能看到可选上游 + 模式 ----
            lst = txt(await s.call_tool("list_web_llms", {}))
            items = json.loads(lst)
            keys = {i["key"] for i in items}
            assert {"deepseek", "deepseek-slow"} <= keys, items
            # 只列已启用的：停用的不该出现
            assert all("enabled" not in i for i in items), items
            # desc 字段存在（内容由用户填，mock 里为空）
            assert all("desc" in i for i in items), items
            dm = next(i for i in items if i["key"] == "deepseek")
            assert "深度思考" in dm["models"], dm
            print("② 可选上游(仅已启用):", sorted(keys), "模式:", dm["models"])

            # ---- 停用的平台不该出现在列表里 ----
            urllib.request.urlopen(urllib.request.Request(
                f"{BASE}/api/enabled",
                data=json.dumps({"platform": "deepseek-slow", "enabled": False}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10)
            items2 = json.loads(txt(await s.call_tool("list_web_llms", {})))
            assert "deepseek-slow" not in {i["key"] for i in items2}, items2
            urllib.request.urlopen(urllib.request.Request(
                f"{BASE}/api/enabled",
                data=json.dumps({"platform": "deepseek-slow", "enabled": True}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10)
            print("②b 停用平台不出现在列表 ✓")

            # ---- 握手：显式选平台+模式 ----
            h = txt(await s.call_tool("web2mcp_handshake",
                                      {"platform": "deepseek", "model": "深度思考"}))
            token = re.search(r"`([^`]+)`", h).group(1)
            print("③ 握手 token:", token)

            # 绑定应落盘：平台+模式定死
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            assert len(mine) == 1, f"应只有一个绑定，实际 {mine}"
            assert mine[0]["platform"] == "deepseek", mine
            assert mine[0]["model"] == "深度思考", mine
            print("④ 绑定落盘:", mine[0]["platform"], "/", mine[0]["model"])

            # ---- 缺平台要报错引导 ----
            bad = txt(await s.call_tool("web2mcp_handshake", {}))
            assert "必须指定" in bad, bad
            bad2 = txt(await s.call_tool("web2mcp_handshake",
                                         {"platform": "deepseek", "model": "不存在"}))
            assert "不支持模式" in bad2, bad2
            print("⑤ 握手校验 ✓（缺平台/错模式都有明确提示）")

            # ---- 第一轮：真实打 mock 网站 ----
            a1 = txt(await s.call_tool("webchat",
                                       {"prompt": "苹果是什么", "token": token}))
            assert "mock回答：苹果是什么" in a1, f"第一轮回答不对: {a1!r}"
            assert "[模式：深度思考]" in a1, f"应带模式标签: {a1!r}"
            print("⑥ 第一轮:", a1[:60])

            # ---- 结构化接口：webchat_detailed 返回答案 + 思考 + 来源 ----
            det = json.loads(txt(await s.call_tool(
                "webchat_detailed", {"prompt": "结构化测试", "token": token})))
            assert det["answer"] and det["thinking"] and det["sources"], det
            assert det["platform"] == "deepseek" and det["model"] == "深度思考", det
            assert all(k in det["sources"][0] for k in
                       ("url", "title", "snippet", "date")), det["sources"][:1]
            print(f"⑥b 结构化接口 ✓ thinking={len(det['thinking'])}字 "
                  f"sources={len(det['sources'])}条")

            # ---- 第二轮：续接同一会话 ----
            a2 = txt(await s.call_tool("webchat",
                                       {"prompt": "香蕉是什么", "token": token}))
            assert "mock回答：香蕉是什么" in a2, f"第二轮回答不对: {a2!r}"
            print("⑦ 第二轮:", a2[:60])

            # ---- 会话已填充 cid+url ----
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            s1 = mine[0]
            assert s1.get("cid") and s1.get("url"), f"会话没填: {s1}"
            assert s1["rounds"] >= 2, f"会话轮数应 ≥2: {s1}"
            assert s1["tokens_in"] > 0 and s1["tokens_out"] > 0, f"会话累计账为空: {s1}"
            assert s1["title"], f"会话标题没生成: {s1}"
            print(f"⑧ 会话续接 ✓ cid={s1['cid']} rounds={s1['rounds']} "
                  f"tokens={s1['tokens_in']}/{s1['tokens_out']} title={s1['title']!r}")

            # ---- 换 token = 换会话（新绑定，旧绑定保留）----
            h2 = txt(await s.call_tool("web2mcp_handshake",
                                       {"platform": "deepseek-slow", "model": "智能搜索"}))
            t2 = re.search(r"`([^`]+)`", h2).group(1)
            assert t2 != token
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine2 = [x for x in sp if x.get("consumer") == t2]
            assert len(mine2) == 1, mine2
            assert mine2[0]["platform"] == "deepseek-slow", mine2
            assert mine2[0]["model"] == "智能搜索", mine2
            assert any(x.get("consumer") == token for x in sp), "旧绑定被删了"
            print("⑨ 新 token 绑新上游 ✓（旧绑定保留）")

            # 新 token 的第一轮：独立会话，cached 应为 0（不串账！）
            a3 = txt(await s.call_tool("webchat",
                                       {"prompt": "量子纠缠", "token": t2}))
            assert "mock回答：量子纠缠" in a3, a3
            assert "[模式：智能搜索]" in a3, f"新 token 应用自己的模式: {a3!r}"
            tasks = json.load(urllib.request.urlopen(f"{BASE}/api/tasks", timeout=10))
            row_t2 = next(x for x in tasks if x.get("consumer") == t2)
            assert row_t2["cached_tokens"] == 0, \
                f"新会话首轮 cached 应为 0（串账了？）: {row_t2}"
            print("⑩ 新会话首轮 cached=0 ✓（不串账）")

            # ---- 重复提问：无本地缓存，每次都真打上游 ----
            t0 = time.time()
            a1c = txt(await s.call_tool("webchat",
                                        {"prompt": "苹果是什么", "token": token}))
            dt = time.time() - t0
            assert a1c == a1, f"同问应返回同样的回答: {a1c!r} != {a1!r}"
            print(f"⑪ 重复提问 [{dt:.2f}s] 真打上游，同回答 ✓")

            # ---- 记账：每轮一条，思考区/来源都计入 ----
            tasks = json.load(urllib.request.urlopen(f"{BASE}/api/tasks", timeout=10))
            mine_t = [x for x in tasks if x.get("consumer") == token]
            assert len(mine_t) >= 3, f"应有 ≥3 条用量日志，实际 {len(mine_t)}"
            for row in mine_t:
                assert row.get("tokens_in", 0) >= 0 and row.get("tokens_out", 0) >= 0
                assert row.get("model") == "深度思考", row
            print(f"⑫ 用量日志 {len(mine_t)} 条 ✓（含 token 账 + model）")

            # 思考区 → 输出；来源 → 输入（OpenAI 口径）
            assert any(r.get("thinking_tokens", 0) > 0 for r in mine_t), mine_t
            assert all(r.get("sources_count", 0) > 0 for r in mine_t), mine_t
            usage = json.load(urllib.request.urlopen(f"{BASE}/api/usage", timeout=10))
            assert usage.get("thinking_tokens", 0) > 0, usage
            assert usage.get("retrieved_tokens", 0) > 0, usage
            print(f"⑬ OpenAI 口径 ✓ thinking={usage['thinking_tokens']} "
                  f"retrieved={usage['retrieved_tokens']}")

            # ---- history key = consumer:platform:model（与会话一一对应）----
            hist = usage.get("history", {})
            assert f"{token}:deepseek:深度思考" in hist, list(hist)
            assert f"{t2}:deepseek-slow:智能搜索" in hist, list(hist)
            print("⑭ history key = consumer:platform:model ✓")

    print("\n✅ 全链路通过：握手选上游 → webchat → 续接 → 新 token 新会话 → 不串账 → 用量")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mock-e2e-"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    mock_url = f"http://127.0.0.1:{MOCK_PORT}/"

    (tmp / "platforms.json").write_text(
        json.dumps(_platforms(mock_url), ensure_ascii=False, indent=1), encoding="utf-8")
    (tmp / "data" / "settings.json").write_text(json.dumps({
        "browser": "chrome", "headless": True, "mode": "persistent", "connect_cdp": "",
        "min_interval": 0, "max_interval": 0,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {"deepseek": True, "deepseek-slow": True},
        "login": {"deepseek": True, "deepseek-slow": True},
        "verified": {"deepseek": True, "deepseek-slow": True},
    }), encoding="utf-8")

    # 种子 profile：新架构要求种子存在（登录态三件套由它保管）。
    # mock 不需要登录态，建一个合法空 profile 即可（起一次浏览器生成结构）。
    from playwright.sync_api import sync_playwright
    seed = tmp / "data" / "profiles" / "chrome"
    seed.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        c = pw.chromium.launch_persistent_context(
            user_data_dir=str(seed), channel="chrome", headless=True)
        c.close()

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
