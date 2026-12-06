"""并发测试：同平台串行 / 跨平台并发 / 多站并存不互相干扰。

**怎么证明**（不是靠猜）：mock 站是**真后端**——提问走 `POST /ask`，
服务器记录每个请求的 (start, end) 和并发峰值，通过 `GET /stats` 暴露。
所以测试能直接断言：

  1. 同平台并发 → 该站 max_concurrent == 1（串行），请求区间不重叠
  2. 跨平台并发 → 两站的请求区间**重叠**（真并发），且各自 max_concurrent == 1
  3. 多站并存 → 各站 localStorage/cookie 隔离，会话内容互不污染
  4. 并发时每条会话的对话历史完整（不丢消息、不串内容）

架构：见 docs/architecture-token-binding.md（一个 token = 一个上游会话）
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # 让driver层并发测试能 import tutor

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

PY = ROOT / "venv" / "bin" / "python"
PORT_A, PORT_B = 8901, 8902          # 两个独立 mock 站（独立端口 = 独立 origin）
UI_PORT = 8900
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


def stats(port: int) -> dict:
    return json.loads(urllib.request.urlopen(
        f"http://127.0.0.1:{port}/stats", timeout=10).read().decode())


def _platform(url: str, name: str) -> dict:
    return {
        "name": name,
        "url": url,
        "input_selector": "#input",
        "open_new_chat": True,
        "new_chat_button_text": "开启新对话",
        "send_selector": "#send-btn",
        "message_list_selector": "#messages",
        "exclude_selectors": [".toolbar"],
        "generating_selector": "[class*=\"typing\"]",
        "answer_max_len": 4000,
        "fallback_stable_rounds": 1,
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
            "domain": ".source-domain", "title": ".source-title",
            "snippet": ".source-snippet", "date": ".source-date",
        },
        "last_message_only": False,
        "fast_mode": True,  # mock 快速模式：关拟人延迟/事件驱动等待
    }


def _platforms() -> dict:
    """两个独立 mock 站：不同端口 = 不同 origin（cookie/localStorage 隔离）。"""
    a = _platform(f"http://127.0.0.1:{PORT_A}/ds/", "Mock站A")
    # Q1（用户定 A）：同平台不同模式也算同一供应商，必须串行。
    # 给 site-a 配两个模式，两个 token 各绑一个模式来验证。
    a["models"] = {
        "list": ["深度思考", "智能搜索"],
        "default": "深度思考",
        "selector": ".mode-btn:has-text('{model}')",
        "meta": {},
    }
    return {
        "site-a": a,
        "site-b": _platform(f"http://127.0.0.1:{PORT_B}/ds/", "Mock站B"),
    }


async def _handshake(s: ClientSession, platform: str, model: str = "") -> str:
    h = txt(await s.call_tool("web2mcp_handshake", {"platform": platform, "model": model}))
    return re.search(r"`([^`]+)`", h).group(1)


async def run() -> None:
    hc = httpx2.AsyncClient(headers={"Authorization": "Bearer cursor-1"},
                            timeout=httpx2.Timeout(180))
    async with streamable_http_client(f"{BASE}/mcp/", http_client=hc) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()

            # ---------- 准备 token：两个绑 site-a，一个绑 site-b ----------
            tA = await _handshake(s, "site-a", "深度思考")
            tA2 = await _handshake(s, "site-a", "智能搜索")   # 同平台【不同模式】
            tB = await _handshake(s, "site-b")
            print("① 三个 token:", tA, "|", tA2, "|", tB,
                  "（前两个同平台不同模式）")

            # ========== 场景 1：同平台【不同模式、不同会话】并发 → 必须串行 ==========
            # 用户定：同一供应商内不管几个会话、几个模式，都绝不能并发。
            r1, r2 = await asyncio.gather(
                s.call_tool("webchat", {"prompt": "同站不同会话甲", "token": tA}),
                s.call_tool("webchat", {"prompt": "同站不同会话乙", "token": tA2}),
                return_exceptions=True,
            )
            for r in (r1, r2):
                assert not isinstance(r, Exception), f"同站不同会话并发失败: {r}"
            st = stats(PORT_A)
            assert st["max_concurrent"] == 1, \
                f"同平台【不同会话】也必须串行（max_concurrent=1），实际 {st['max_concurrent']}: {st}"
            reqs = [h for h in st["history"]
                    if h["q"] in ("同站不同会话甲", "同站不同会话乙")]
            assert len(reqs) == 2, reqs
            reqs.sort(key=lambda x: x["start"])
            assert reqs[0]["end"] <= reqs[1]["start"] + 0.01, \
                f"同平台不同会话的请求区间重叠了（=并发）: {reqs}"
            print(f"② 同平台【两个不同会话】并发 → 串行 ✓ "
                  f"(max_concurrent={st['max_concurrent']}, 区间不重叠)")

            # ========== 场景 1b：同一会话连发两个 → 也必须串行 ==========
            r1, r2 = await asyncio.gather(
                s.call_tool("webchat", {"prompt": "同会话甲", "token": tA}),
                s.call_tool("webchat", {"prompt": "同会话乙", "token": tA}),
                return_exceptions=True,
            )
            for r in (r1, r2):
                assert not isinstance(r, Exception), f"同会话并发失败: {r}"
            st = stats(PORT_A)
            assert st["max_concurrent"] == 1, \
                f"同一会话连发也必须串行，实际 {st['max_concurrent']}"
            print("②b 同一会话连发 → 串行 ✓")

            # ========== 场景 2：跨平台并发 → 必须真并发 ==========
            # MCP transport 单 session 串行（一个下游本来就不该并发，这是对的）。
            # 真正的「跨平台并发」在 driver 层验证：两个 ask_llm_async 直接并发，
            # 各自走独立的 hub.lock(platform)，互不阻塞。
            from tutor.async_ask import ask_llm_async
            import tutor.config as _cfg
            # e2e 进程用隔离的 platforms.json（ui_server 子进程用同样的环境变量）
            _cfg.PLATFORM_DATA = ROOT / "tests" / "_tmp_platforms.json"
            # 用当前 main() 里生成的临时平台配置（重新写一份到固定位置）
            import tempfile as _tf
            _pd = Path(_tf.gettempdir()) / "freeLLM_e2e_platforms.json"
            _pd.write_text(json.dumps(_platforms(), ensure_ascii=False))
            _cfg.PLATFORM_DATA = _pd
            _cfg.reload_providers()
            _t0 = time.time()
            async def _direct(tok, q):
                return await ask_llm_async(
                    "site-a" if tok == tA else "site-b", q,
                    consumer=tok, model="", timeout=120)
            rr = await asyncio.gather(
                _direct(tA, "跨站甲"),
                _direct(tB, "跨站乙"),
            )
            for r in rr:
                assert r["answer"], f"跨站并发失败: {r}"
            a = [h for h in stats(PORT_A)["history"] if h["q"] == "跨站甲"][0]
            b = [h for h in stats(PORT_B)["history"] if h["q"] == "跨站乙"][0]
            overlap = min(a["end"], b["end"]) - max(a["start"], b["start"])
            assert overlap > 0, \
                f"跨平台请求区间没重叠（=没并发）: A={a} B={b}"
            print(f"③ 跨平台并发 → 真并发 ✓ (两站请求区间重叠 {overlap:.2f}s)")

            # ========== 场景 3：多站并存不互相干扰 ==========
            sa, sb = stats(PORT_A), stats(PORT_B)
            assert sb["requests"] == 1, f"站B 只该有 1 个请求: {sb['requests']}"
            assert all(h["q"] != "跨站甲" for h in sb["history"]), \
                "站B 收到了站A 的请求！串了"
            assert all(h["q"] != "跨站乙" for h in sa["history"]), \
                "站A 收到了站B 的请求！串了"
            print("④ 多站并存 → 请求互不串 ✓ (A 只收自己的, B 只收自己的)")

            # ========== 场景 4：会话内容不互相污染 ==========
            # driver 层并发用的是 e2e 进程的数据目录，tB 在 ui_server 的会话池里还没 cid；
            # 经 MCP 补一轮，建立 tB 的持久会话后再查。
            await s.call_tool("webchat", {"prompt": "B会话建立", "token": tB})
            sessions = json.loads(urllib.request.urlopen(
                f"{BASE}/api/sessions", timeout=10).read().decode())
            mine_a = [x for x in sessions if x["consumer"] == tA]
            mine_b = [x for x in sessions if x["consumer"] == tB]
            assert len(mine_a) == 1 and len(mine_b) == 1, sessions
            assert mine_a[0]["platform"] == "site-a", mine_a
            assert mine_b[0]["platform"] == "site-b", mine_b
            assert mine_a[0]["cid"] and mine_b[0]["cid"], (mine_a, mine_b)
            assert mine_a[0]["cid"] != mine_b[0]["cid"], "两个站的会话 id 相同！串了"
            print(f"⑤ 会话隔离 ✓ A.cid={mine_a[0]['cid'][:8]} "
                  f"B.cid={mine_b[0]['cid'][:8]}")

            # ========== 场景 5：并发时各会话的对话历史完整 ==========
            # 站A 的 token 问 3 次（并发），之后再看它的会话里应该累计 3 轮
            await asyncio.gather(*[
                s.call_tool("webchat", {"prompt": f"历史校验{i}", "token": tA})
                for i in range(3)
            ])
            st_a = stats(PORT_A)
            hist_a = [h for h in st_a["history"] if h["q"].startswith("历史校验")]
            assert len(hist_a) == 3, f"站A 应收到 3 个历史校验请求: {hist_a}"
            assert st_a["max_concurrent"] == 1, \
                f"同站还是应串行: max_concurrent={st_a['max_concurrent']}"
            # 记账：3 轮都在同一个 history key 下（不串账）
            usage = json.loads(urllib.request.urlopen(
                f"{BASE}/api/usage", timeout=10).read().decode())
            hk = f"{tA}:site-a:"
            keys = [k for k in usage.get("history", {}) if k.startswith(hk)]
            assert len(keys) == 1, f"站A 应只有一个 history key: {usage.get('history')}"
            print(f"⑥ 同站 3 轮并发 → 仍串行且记账归一个 key ✓ ({keys[0]})")

            # ========== 场景 6：改绑已删 / token 可见 / 解绑可用 ==========
            # 用户定：一个 token = 一个上游会话，定死；管理台只读可查，不改绑不解绑
            sessions = json.loads(urllib.request.urlopen(
                f"{BASE}/api/sessions", timeout=10).read().decode())
            tokens_visible = {x["consumer"] for x in sessions}
            assert tA in tokens_visible and tA2 in tokens_visible and tB in tokens_visible, \
                f"管理台必须能看到所有 token: {tokens_visible}"
            print("⑦ token 后台可见 ✓")

            # 改绑端点必须已删除（404）
            try:
                urllib.request.urlopen(
                    urllib.request.Request(f"{BASE}/api/sessions/bind",
                        data=json.dumps({"consumer": tA, "platform": "site-b"}).encode(),
                        headers={"Content-Type": "application/json"}),
                    timeout=10)
                raise AssertionError("改绑端点 /api/sessions/bind 应已删除")
            except urllib.error.HTTPError as e:
                # 405 = 路径存在但不支持 POST（GET /api/sessions 同路径）；
                # 404 = 路径完全不存在。两者都说明改绑不可用。
                assert e.code in (404, 405), f"改绑端点应不可用，实际 {e.code}"
            print("⑧ 改绑端点已删（不可用）✓")

            # 解绑端点也必须已删除（用户定：根本不需要解绑功能）
            try:
                urllib.request.urlopen(
                    urllib.request.Request(f"{BASE}/api/sessions/unbind",
                        data=json.dumps({"consumer": tA}).encode(),
                        headers={"Content-Type": "application/json"}),
                    timeout=10)
                raise AssertionError("解绑端点 /api/sessions/unbind 应已删除")
            except urllib.error.HTTPError as e:
                assert e.code in (404, 405), f"解绑端点应不可用，实际 {e.code}"
            print("⑨ 解绑端点已删（不可用）✓")

            # 清空端点也必须已删（用户定：不加清空）
            try:
                urllib.request.urlopen(
                    urllib.request.Request(f"{BASE}/api/sessions/clear",
                        data=b'{}', headers={"Content-Type": "application/json"}),
                    timeout=10)
                raise AssertionError("清空端点 /api/sessions/clear 应已删除")
            except urllib.error.HTTPError as e:
                assert e.code in (404, 405), f"清空端点应不可用，实际 {e.code}"
            print("⑩ 清空端点已删 ✓")

            # 删除单个会话：可用，且账不删（历史事实）
            usage_before = json.loads(urllib.request.urlopen(
                f"{BASE}/api/usage", timeout=10).read().decode())
            tDel = await _handshake(s, "site-a", "深度思考")
            await s.call_tool("webchat", {"prompt": "即将删除的会话", "token": tDel})
            assert tDel in {x["consumer"] for x in json.loads(urllib.request.urlopen(
                f"{BASE}/api/sessions", timeout=10).read().decode())}
            resp = urllib.request.urlopen(urllib.request.Request(
                f"{BASE}/api/sessions/delete",
                data=json.dumps({"consumer": tDel}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10)
            assert json.loads(resp.read().decode())["ok"], "删除失败"
            assert tDel not in {x["consumer"] for x in json.loads(urllib.request.urlopen(
                f"{BASE}/api/sessions", timeout=10).read().decode())}, "删后还在"
            usage_after = json.loads(urllib.request.urlopen(
                f"{BASE}/api/usage", timeout=10).read().decode())
            assert usage_after["message_count"] >= usage_before["message_count"], \
                "删除会话不应删账（历史事实）"
            print("⑪ 删除单个会话 ✓（账保留，是历史事实）")

    print("\n✅ 并发全链路通过：同平台串行 / 跨平台并发 / 多站并存 / 记账不串 / 只删不空")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mock-conc-"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)

    (tmp / "platforms.json").write_text(
        json.dumps(_platforms(), ensure_ascii=False, indent=1), encoding="utf-8")
    (tmp / "data" / "settings.json").write_text(json.dumps({
        "browser": "chrome", "headless": True, "mode": "persistent", "connect_cdp": "",
        # 限速设为 0：并发测试要测的是锁，不是限速
        "min_interval": 0, "max_interval": 0,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {"site-a": True, "site-b": True},
        "login": {"site-a": True, "site-b": True},
        "verified": {"site-a": True, "site-b": True},
    }), encoding="utf-8")

    env = dict(os.environ,
               FREELLM_DATA_DIR=str(tmp / "data"),
               FREELLM_PLATFORM_DATA=str(tmp / "platforms.json"))

    procs = [
        subprocess.Popen([str(PY), str(ROOT / "tests" / "mock_llm_site.py"),
                          str(PORT_A), "site-a", "3000"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
        subprocess.Popen([str(PY), str(ROOT / "tests" / "mock_llm_site.py"),
                          str(PORT_B), "site-b", "3000"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
        subprocess.Popen([str(PY), str(ROOT / "ui_server.py"), "--host", "127.0.0.1",
                          "--port", str(UI_PORT)], env=env,
                         stdout=open(tmp / "ui.log", "wb"), stderr=subprocess.STDOUT),
    ]
    try:
        assert wait_http(f"http://127.0.0.1:{PORT_A}/stats"), "mock A 没起来"
        assert wait_http(f"http://127.0.0.1:{PORT_B}/stats"), "mock B 没起来"
        assert wait_http(f"{BASE}/api/platforms"), "ui_server 没起来"
        asyncio.run(run())
        return 0
    finally:
        print("=== ui.log ===\n" + (tmp / "ui.log").read_text(errors="replace")[-2500:])
        for p in procs:
            p.kill()
        time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())


import pytest  # noqa: E402  - 仅 pytest 入口用


@pytest.mark.mock
def test_mock_concurrency_e2e():
    """并发自测：同平台串行 / 跨平台并发 / 多站并存互不干扰。"""
    assert main() == 0
