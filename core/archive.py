"""AIchat 归档层：一个 session 一个 session 从头抓到尾，导出 JSONL（含搜索记录）。

设计见 docs/archive-design.md。

要点：
- **走站点自己的 API**，不抓 DOM（DOM 天天改，API 很少改）
- **页面内 fetch**：在已登录的浏览器上下文里发请求 —— 同一网络栈、同一 cookie，
  零指纹差异（Python 直连会被 Cloudflare 403）
- **节奏慢速是风控要求**，不是性能旋钮（抄 pplx-tools / scrapemychats / gpt-exporter）
- **可断点续跑**：已归档的 session id 记在 state.json，重跑只补新的
- 归档失败**显式记录**，不静默跳过

对外：
    archive_start(platform, tier, limit) -> job_id   启动后台归档
    archive_status() -> dict                         进度
    archive_records(platform, q, limit) -> list      列出记录
    archive_export(platform, fmt) -> str             导出
"""

from __future__ import annotations

import asyncio
import json
import re
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.config import DATA_DIR, get_provider
from core.task_gate import gate

ARCHIVE_DIR = DATA_DIR / "archive"
ERRORS_FILE = ARCHIVE_DIR / "errors.jsonl"
SCHEMA_VERSION = 1

# 三个档位：(最小间隔秒, 最大间隔秒, 是否导航到会话页)
#
# 数字基准（参考项目实测值）：
#   pplx-tools     10–20s 随机/会话，分页 ≥3s，二次取块 ≥4s，永不并发
#   scrapemychats ~10–20s/会话，逐级退避，被限流后永久变慢
#   gpt-exporter   ≥6.1s 地板，429 后 60/120/240/480/900s
#   chatgpt2notion 1.0–1.5s（<50 会话），100+ 会话 → 2.0–3.5s
#
# 用户要求：**宁愿慢也不要快**，尽量不要被限流 → 默认档比参考项目更保守。
# 每档的两个数字含义：
#   session_gap = 会话与会话之间的间隔（跨会话）
#   req_gap     = 同一会话内相邻两个请求的间隔（我们的每会话 2 个 GET）
TIERS: dict[str, dict[str, Any]] = {
    "human":  {"session_gap": (20.0, 45.0), "req_gap": (4.0, 8.0),  "navigate": True},
    "normal": {"session_gap": (10.0, 20.0), "req_gap": (3.0, 5.0),  "navigate": True},
    "fast":   {"session_gap": (5.0, 8.0),   "req_gap": (2.0, 3.0),  "navigate": False},
}


# ---------------------------------------------------------------------------
# 节奏控制：随机间隔 + 429 退避 + 永久抬高基准
# ---------------------------------------------------------------------------

class Pacer:
    """请求节奏控制。

    - 间隔是**随机**的（避免节拍器一样的规律）
    - **每个请求前都限速**（不只会话之间）：同一会话的 2 个 GET 之间也有间隔
    - 撞 429：间隔 ×2（上限 60s），至少冷却 5 分钟
    - 连续 20 次成功：间隔 ×0.5 逐步回落
    - 被限流过：基准永久抬高一档（scrapemychats: permanently slows down）
    - 永不并发
    """

    MAX_GAP = 90.0
    COOLDOWN_AFTER_429 = 600.0   # 撞 429 至少冷却 10 分钟（宁慢勿快）
    RECOVER_AFTER = 20            # 连续成功多少次后回落

    def __init__(self, tier: str = "human") -> None:
        if tier not in TIERS:
            raise ValueError(f"未知档位 {tier!r}，可选：{list(TIERS)}")
        self.tier = tier
        cfg = TIERS[tier]
        self.base_session = tuple(float(x) for x in cfg["session_gap"])
        self.base_req = tuple(float(x) for x in cfg["req_gap"])
        self._factor = 1.0
        self._cool_until = 0.0
        self._ok_streak = 0
        self._ever_throttled = False
        self._last_request = 0.0

    def _gap(self, base: tuple[float, float]) -> float:
        lo = min(base) * self._factor
        hi = max(base) * self._factor
        return random.uniform(lo, min(hi, self.MAX_GAP))

    async def wait(self, kind: str = "session") -> float:
        """等到可以发下一个请求。返回实际等待秒数。

        kind="session"：会话之间的间隔（更长）
        kind="req"    ：同一会话内相邻请求的间隔
        """
        now = time.monotonic()
        if now < self._cool_until:
            gap = self._cool_until - now
        else:
            base = self.base_session if kind == "session" else self.base_req
            gap = self._gap(base)
        await asyncio.sleep(gap)
        self._last_request = time.monotonic()
        return gap

    def on_success(self) -> None:
        self._ok_streak += 1
        if self._ok_streak >= self.RECOVER_AFTER and self._factor > 1.0:
            self._factor = max(1.0, self._factor / 2)
            self._ok_streak = 0

    def on_throttled(self, retry_after: float = 0.0) -> None:
        """撞 429 / 被限流。"""
        self._factor = min(self._factor * 2, 4.0)
        self._cool_until = time.monotonic() + max(self.COOLDOWN_AFTER_429, retry_after)
        self._ok_streak = 0
        if not self._ever_throttled:
            # 基准永久抬高：两个间隔各 ×1.5
            self.base_session = (min(self.base_session[0] * 1.5, 90.0),
                                 min(self.base_session[1] * 1.5, 90.0))
            self.base_req = (min(self.base_req[0] * 1.5, 30.0),
                             min(self.base_req[1] * 1.5, 30.0))
            self._ever_throttled = True

    def stats(self) -> dict:
        return {"tier": self.tier,
                "session_gap": list(self.base_session), "req_gap": list(self.base_req),
                "factor": self._factor, "throttled": self._ever_throttled,
                "cooldown_remain": max(0.0, round(self._cool_until - time.monotonic(), 1))}


# ---------------------------------------------------------------------------
# 平台适配器
# ---------------------------------------------------------------------------

class BaseAdapter:
    """平台归档适配器基类。

    **统一契约（规范化）**：对外只暴露 `iter_sessions(page)` —— 流式产出
    已完成的会话记录（每条一个 record dict）。归档主循环只认这一个生成器，
    一边抓一边落盘（中断可续，checkpoint 友好）。

    内部实现方式由平台自选（这是**平台细节**，不是对外的第二条路线）：
      - DOM 路线：侧边栏收集会话 → 逐个点开 → 读页面已渲染的内容
        （适合 API 加密的平台，如商汤）
      - API 路线：列表 API + 详情 API（适合 API 明文的平台）

    旧的 list_sessions / fetch_session 是内部两段式实现，可被子类复用或覆盖；
    平台若更适合"点开才知道 id"（如商汤），直接实现 iter_sessions 即可。
    """

    platform = ""
    #: 该平台的会话详情页 URL 模板（导航模式用）
    chat_url = ""
    #: 该平台是否有可用的归档端点；False 时归档明确报错，不静默跳过
    supported = False

    def __init__(self, pacer=None, platform: str | None = None, chat_url: str | None = None) -> None:
        #: 节奏控制器（每个请求前都限速）；由归档任务注入
        self.pacer = pacer
        #: 平台标识（记录进 JSONL 的 platform 字段）。默认用类属性；
        #: 同一适配器逻辑可服务多个同构平台（如 mock-a/mock-b 复用同一适配器）时
        #: 在注册时传 platform 覆盖。
        if platform is not None:
            self.platform = platform
        #: 会话详情页 URL 模板（mock 域名不同，可覆盖）
        if chat_url is not None:
            self.chat_url = chat_url

    async def _pace(self, kind: str = "req") -> None:
        if self.pacer is not None:
            await self.pacer.wait(kind)

    async def list_sessions(self, page) -> list[dict]:
        raise NotImplementedError

    async def fetch_session(self, page, sid: str) -> dict:
        raise NotImplementedError

    async def iter_sessions(self, page):
        """默认实现：两段式（列表 → 逐个详情）组合成流。

        平台若只能"点开才知道 id"（DOM 路线），直接覆盖本方法。
        """
        sessions = await self.list_sessions(page)
        for s in sessions:
            await self._pace("session")
            yield await self.fetch_session(page, s["id"])


class MetasoAdapter(BaseAdapter):
    """秘塔（metaso.cn）。端点实测见 docs/metaso-archive-api.md。

    ⚠️ `/search/{id}` 会重跑搜索（消耗上游 token）——绝不能导航到那里。
    """

    platform = "metaso"
    supported = True
    chat_url = "https://metaso.cn/chat/{id}"

    HISTORY = ("/api/search-history?pageIndex={page}&pageSize={size}"
               "&extraTypes=1&extraTypes=4&extraTypes=5&extraTypes=6&extraTypes=7")

    async def _fetch(self, page, path: str) -> Any:
        """页面内 fetch（同源、带 cookie、同一网络栈）。

        每个请求前先限速（宁可慢也不要快）。
        """
        await self._pace("req")
        res = await page.evaluate(
            """async (path) => {
                const r = await fetch(path, {credentials: 'include'});
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            path,
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: {path}")
        try:
            data = json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"响应不是 JSON: {path} ({e})") from e
        if isinstance(data, dict) and data.get("errCode") not in (0, None):
            raise RuntimeError(f"站点返回错误 {data.get('errCode')}: {data.get('errMsg')} ({path})")
        return data.get("data", data)

    async def list_sessions(self, page) -> list[dict]:
        out: list[dict] = []
        page_index = 0
        page_size = 20
        while True:
            data = await self._fetch(page, self.HISTORY.format(page=page_index, size=page_size))
            items = (data or {}).get("content") or []
            for it in items:
                out.append({
                    "id": str(it.get("id")),
                    "title": it.get("question") or it.get("description") or "",
                    "created_at": it.get("createTime"),
                    "mode": it.get("mode") or "",
                    "preview": it.get("description") or "",
                })
            pageable = (data or {}).get("pageable") or {}
            total_pages = int(pageable.get("totalPages") or 1)
            page_index += 1
            if page_index >= total_pages or not items:
                break
            # 分页之间也限速（pplx-tools: 分页 ≥3s）
            await self._pace("req")
        return out

    async def fetch_session(self, page, sid: str) -> dict:
        sess = await self._fetch(page, f"/api/session/{sid}?pageIndex=0&pageSize=100")
        results = (sess or {}).get("results") or []
        result = results[0] if results else {}
        branch = await self._fetch(page, f"/api/conversation/{sid}/branched-messages")

        answer = result.get("answer") or ""
        references = result.get("references") or []
        src_by_ref = {}
        for r in references:
            ref_id = (r.get("display") or {}).get("refer_id")
            src_by_ref[ref_id] = r

        messages = self._build_messages(branch, answer, references, src_by_ref)

        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": (sess or {}).get("question") or "",
            "url": self.chat_url.format(id=sid),
            "created_at": (sess or {}).get("createTime"),
            "updated_at": result.get("createTime"),
            "mode": (sess or {}).get("mode") or "",
            "model": (sess or {}).get("model") or "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "session+branched",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": len(references),
            },
            "capture_errors": [],
        }

    # -- 内部：消息树 → 统一消息列表 ------------------------------------

    def _build_messages(self, branch: dict, answer: str,
                        references: list, src_by_ref: dict) -> list[dict]:
        msgs: list[dict] = []
        path_msgs = (branch or {}).get("activePathMessages") or []
        for m in path_msgs:
            role = (m.get("role") or "").upper()
            content = m.get("content") or {}
            if role == "USER":
                msgs.append({"role": "user", "content": content.get("text") or "",
                             "ts": m.get("createTime")})
                continue
            # ASSISTANT：thinking 流 + 最终答案
            thinking: list[dict] = []
            final_text = ""  # 本条回答的正文 = 自己 stages 里最后一个 type:text
            for stage in (content.get("stages") or []):
                for t in (stage.get("texts") or []):
                    txt = t.get("text") or ""
                    if not txt.strip():
                        continue
                    thinking.append({
                        "type": t.get("type"),
                        "text": txt,
                        "duration_ms": t.get("durationMillis"),
                        "origin_refs": t.get("originReferNums") or [],
                    })
                    if t.get("type") == "text":
                        final_text = txt  # 保留最后一个 text 段作为正文
            # content 优先用本条 stages 的回答正文；顶层 answer 仅作 fallback
            # （顶层 answer 是 session API 的 result.answer，只有带来源的搜索
            #   回答才有值；普通对话为空。逐条取自己的 text 才对得上多轮。）
            msgs.append({
                "role": "assistant",
                "content": final_text or answer,
                "thinking": thinking,
                "sources": [self._source(r) for r in references],
                "ts": m.get("createTime"),
            })
        return msgs

    @staticmethod
    def _source(r: dict) -> dict:
        return {
            "ref_id": (r.get("display") or {}).get("refer_id"),
            "title": r.get("title") or "",
            "url": r.get("link") or "",
            "snippet": r.get("matched_snippet") or "",
            "date": r.get("date") or "",
            "publish_date": r.get("publish_date") or "",
            "author": r.get("author") or "",
            "article_type": r.get("article_type") or "",
        }




class SenseTimeAdapter(BaseAdapter):
    """商汤（sensetime / SenseNova Chat）DOM 版归档适配器。

    商汤 API 双向加密（__data__ AES），无法走 API 路线 → 改 DOM。
    对外仍模拟标准契约（list_sessions + fetch_session，默认 iter_sessions 组合），
    主循环不感知"它是 DOM 路线"。

    内部机制（实测见 /tmp/probe_st_*.py）：
      - 会话列表：侧边栏 .chat-history-item 虚拟滚动，无稳定 id
      - 会话 id：点击某条触发的 GET session/info?session_id={uuid}（明文）
      - 会话内容：content_msg-container（有 MarkdownText = assistant，无 = user）
    """

    platform = "sensetime"
    supported = True
    chat_url = "https://chat.sensetime.com/"
    _HIST_ITEM = '[class*="chat-history-item"]'
    _MD = '[class*="MarkdownText"]'
    _SID_RE = re.compile(r"session_id=([0-9a-f-]{20,})")

    def __init__(self, pacer=None, platform: str | None = None, chat_url: str | None = None):
        super().__init__(pacer, platform, chat_url)
        self._seen: set[str] = set()

    async def _ensure_side_open(self, page) -> None:
        for _ in range(2):
            items = page.locator(self._HIST_ITEM)
            if await items.count() > 0:
                return
            for sel in ('button[aria-label*="展开侧边栏"]', '[class*="sidebar"][class*="toggle"]'):
                try:
                    b = page.locator(sel).first
                    if await b.count() > 0:
                        await b.click()
                        break
                except Exception:
                    continue
            await page.wait_for_timeout(1200)

    async def _open_session_by_index(self, page, idx: int) -> str:
        """点第 idx 条 → 拦截 session/info URL 返回 session id（未命中给 ''）。"""
        sid_box: list[str] = []

        async def on_resp(resp):
            try:
                m = self._SID_RE.search(resp.url)
                if m:
                    sid_box.append(m.group(1))
            except Exception:
                pass

        page.on("response", on_resp)
        try:
            items = page.locator(self._HIST_ITEM)
            await items.nth(idx).click()
            await page.wait_for_timeout(2500)
        finally:
            page.remove_listener("response", on_resp)
        return sid_box[0] if sid_box else ""

    async def _read_messages(self, page) -> list[dict]:
        raw = await page.evaluate(r"""() => {
          const out = [];
          // user 消息：PopUser_question-text
          document.querySelectorAll('[class*="PopUser_question-text"]').forEach((c) => {
            const text = ((c.innerText || '') + '').trim();
            if (text) out.push({role: 'user', text: text.slice(0, 8000)});
          });
          // assistant 消息：content_msg-container（有 MarkdownText）
          document.querySelectorAll('[class*="content_msg-container"]').forEach((c) => {
            const isMd = !!c.querySelector('[class*="MarkdownText"]');
            if (!isMd) return;
            const text = ((c.innerText || '') + '').trim();
            if (text) out.push({role: 'assistant', text: text.slice(0, 8000)});
          });
          return out;
        }""")
        msgs: list[dict] = []
        for m in raw:
            role, text = m.get("role"), m.get("text") or ""
            if role == "assistant":
                msgs.append({"role": "assistant", "content": text,
                             "thinking": [""], "sources": [], "ts": None})
            elif text:
                msgs.append({"role": "user", "content": text, "ts": None})
        return msgs

    async def list_sessions(self, page) -> list[dict]:
        """扫侧边栏虚拟滚动，收集去重后的会话（{id, title, created_at}）。"""
        await self._ensure_side_open(page)
        sessions: list[dict] = []
        seen: set[str] = set()
        stable_rounds = 0
        max_rounds = 25
        while stable_rounds < 5 and max_rounds > 0:
            titles = await page.evaluate(r"""() => {
              const out = [];
              document.querySelectorAll('[class*="chat-history-item"]').forEach(el => {
                const t = el.querySelector('[class*="chat-history-item-content"]');
                out.push(t ? t.innerText.trim() : '');
              });
              return out;
            }""")
            new_found = 0
            for t in titles:
                if not t or t in seen:
                    continue
                seen.add(t)
                new_found += 1
                sessions.append({"id": self._hash_sid(t), "title": t,
                                 "created_at": None, "mode": ""})
            scrolled = await page.evaluate(r"""() => {
              let deepest = null, maxTop = -1;
              for (const el of document.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (r.top > maxTop && r.top < 120) { maxTop = r.top; deepest = el; }
              }
              if (deepest && deepest.scrollHeight > deepest.clientHeight) {
                const before = deepest.scrollTop;
                deepest.scrollTop = deepest.scrollHeight;
                return deepest.scrollTop - before;
              }
              window.scrollBy(0, 2000);
              return -1;
            }""")
            if new_found == 0:
                stable_rounds += 1
            else:
                stable_rounds = 0
            if scrolled in (0, -1):
                stable_rounds += 1
            max_rounds -= 1
            await page.wait_for_timeout(800)
        self._seen = seen | self._seen
        return sessions

    async def fetch_session(self, page, sid: str) -> dict:
        """按 sid（title 哈希）定位会话并读 DOM。"""
        await self._ensure_side_open(page)
        titles = await page.evaluate(r"""() => {
          const out = [];
          document.querySelectorAll('[class*="chat-history-item"]').forEach(el => {
            const t = el.querySelector('[class*="chat-history-item-content"]');
            out.push(t ? t.innerText.trim() : '');
          });
          return out;
        }""")
        idx = next((i for i, t in enumerate(titles) if self._hash_sid(t) == sid), None)
        if idx is None:
            raise RuntimeError(f"商汤会话 {sid[:12]} 未在侧边栏找到")
        await self._open_session_by_index(page, idx)
        msgs = await self._read_messages(page)
        if not msgs:
            raise RuntimeError(f"商汤会话 {sid[:12]} 无消息（DOM）")
        return {
            "schema_version": SCHEMA_VERSION, "platform": self.platform,
            "session_id": sid, "title": titles[idx], "url": self.chat_url,
            "created_at": None, "updated_at": None, "mode": "", "model": "",
            "messages": msgs,
            "extraction": {"source": "dom", "strategy": "sidebar_click_intercept",
                           "complete": len(msgs) > 0, "message_count": len(msgs),
                           "source_count": 0},
            "capture_errors": [],
        }

    @staticmethod
    def _hash_sid(title: str) -> str:
        import hashlib
        return hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]



_ADAPTERS: dict[str, BaseAdapter] = {
    "metaso": MetasoAdapter(),
    "sensetime": SenseTimeAdapter(),
}

# 商汤 DOM 版适配器（API 加密，改走 DOM 路线）


def register_mock_adapters(platforms: dict[str, str]) -> None:
    """注册 mock 平台的归档适配器（复用秘塔适配器逻辑，换 platform 名 + chat_url）。

    mock 站点实现秘塔同格式的归档 API，所以 MetasoAdapter 直接能用。
    platforms: {key: site_url}，如 {"mock-a": "http://127.0.0.1:8899/"}。
    仅在 mock/e2e 场景调用（真实 platforms.json 不含 mock 平台）。
    """
    for key, url in platforms.items():
        _ADAPTERS[key] = MetasoAdapter(platform=key, chat_url=url.rstrip("/") + "/chat/{id}")


def get_adapter(platform: str) -> BaseAdapter:
    """取适配器；未探测的平台明确报错（不静默跳过）。

    mock 平台（key 以 "mock" 开头）懒注册：复用秘塔适配器逻辑（mock 站实现了
    秘塔同格式的归档 API），platform 名换成 mock key。这样 mock/e2e 环境
    不碰真上游即可跑完整归档流程（含页面内 fetch 新架构）。
    """
    a = _ADAPTERS.get(platform)
    if a is None and platform.startswith("mock"):
        # chat_url 用 mock 平台自己的 url（否则记到 JSONL 的 url 是秘塔域名）
        try:
            base = get_provider(platform).url.rstrip("/")
            chat_url = f"{base}/chat/{{id}}"
        except Exception:
            chat_url = None
        a = MetasoAdapter(platform=platform, chat_url=chat_url)
        _ADAPTERS[platform] = a
    if a is None:
        raise KeyError(f"平台 {platform!r} 尚无归档适配器（已适配：{', '.join(_ADAPTERS)}）")
    return a


def supported_platforms() -> list[str]:
    return list(_ADAPTERS)


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------

def platform_dir(platform: str) -> Path:
    d = ARCHIVE_DIR / platform
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_file(platform: str) -> Path:
    return platform_dir(platform) / "state.json"


def _load_state(platform: str) -> dict:
    f = _state_file(platform)
    if not f.exists():
        return {"archived": {}, "failures": {}, "updated_at": 0}
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"archived": {}, "failures": {}, "updated_at": 0}


def _save_state(platform: str, st: dict) -> None:
    st["updated_at"] = time.time()
    _state_file(platform).write_text(
        json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


# ---- 用量统计（从运行时迁到归档：运行时零记账，归档落盘时算）----
USAGE_FILE = DATA_DIR / "usage.json"
_USAGE_LOCK = threading.Lock()
_CN_CHARS_PER_TOKEN = 1.0    # 汉字：1 字 = 1 token（官方 0.6 → 高估 67%）
_EN_CHARS_PER_TOKEN = 2.0    # 英文/标点/数字/空格：2 字 = 1 token（高估 67%+）


def estimate_tokens(text: str) -> int:
    """估算 token 数（高估口径，宁可多算不可漏算）。

    网页版上游不回传 usage，只能按字符估。汉字 1 字=1 token、其余 2 字=1 token。
    仅在**归档时**对已抓回的消息算，不在运行时记账（降低运行时开销与暴露面）。
    """
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    en = len(text) - cn
    return max(1, int(cn / _CN_CHARS_PER_TOKEN + en / _EN_CHARS_PER_TOKEN))


def _empty_usage() -> dict:
    return {"message_count": 0, "tokens_in": 0, "tokens_out": 0,
            "by_platform": {}}


def record_usage(platform: str, record: dict) -> None:
    """把一条归档记录的 token 估算累加进 usage.json（按 platform 分项 + 总账）。

    在归档落盘时调用（append_record），不在运行时。tokens_in = 所有 user 消息，
    tokens_out = 所有 assistant 回答（含思考 stages 文本）。
    写失败不抛（统计不该毁掉已抓到的数据）。
    """
    try:
        tokens_in = tokens_out = msgs = 0
        for m in record.get("messages") or []:
            msgs += 1
            content = m.get("content") or ""
            if m.get("role") == "user":
                tokens_in += estimate_tokens(content)
            else:
                tokens_out += estimate_tokens(content)
                for st in m.get("thinking") or []:
                    tokens_out += estimate_tokens(st.get("text") or "")
        if not msgs:
            return
        with _USAGE_LOCK:
            USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
            u = _empty_usage()
            if USAGE_FILE.exists():
                u = {**u, **json.loads(USAGE_FILE.read_text(encoding="utf-8"))}
            u["message_count"] += msgs
            u["tokens_in"] += tokens_in
            u["tokens_out"] += tokens_out
            per = u["by_platform"].get(platform) or {"message_count": 0, "tokens_in": 0, "tokens_out": 0}
            per["message_count"] += msgs
            per["tokens_in"] += tokens_in
            per["tokens_out"] += tokens_out
            u["by_platform"][platform] = per
            USAGE_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001 - 统计失败不影响归档
        _log_error(platform, f"用量统计失败: {e}")


def append_record(platform: str, record: dict) -> Path:
    """写一条归档记录：**每个会话一个文件**。

    目录 = 平台名（data/archive/<platform>/），文件名带日期 + 会话 id：
        data/archive/metaso/2026-12-09_2130687655048957953.json
    日期前缀让 ls 天然按时间排；session_id 保证唯一。

    写失败**不抛给调用方**（归档不该毁掉已经抓到的数据），但：
    记 errors.jsonl + 打印日志 + 计入失败计数。
    """
    day = time.strftime("%Y-%m-%d")
    sid = record.get("session_id") or "unknown"
    f = platform_dir(platform) / f"{day}_{sid}.json"
    try:
        with _WRITE_LOCK:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(record, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    except OSError as e:
        _log_error(platform, f"写入归档失败 {f}: {e}")
        raise
    record_usage(platform, record)   # 归档时统计用量（运行时不记账）
    return f


_WRITE_LOCK = threading.Lock()


def _log_error(platform: str, message: str) -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": time.time(), "platform": platform, "error": message}
    try:
        with _WRITE_LOCK:
            with open(ERRORS_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
    print(f"[archive] {platform}: {message}", flush=True)


def read_records(platform: str | None = None, limit: int = 200,
                 query: str = "") -> list[dict]:
    """读归档记录（最新在前）。"""
    out: list[dict] = []
    dirs = [platform_dir(platform)] if platform else \
           [d for d in ARCHIVE_DIR.iterdir() if d.is_dir()] if ARCHIVE_DIR.exists() else []
    files = []
    for d in dirs:
        files.extend(d.glob("*.json"))
    # 文件名带日期前缀（2026-12-09_<sid>.json），倒序 = 最新在前
    for f in sorted(files, reverse=True):
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if query and query not in json.dumps(rec, ensure_ascii=False):
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 归档任务
# ---------------------------------------------------------------------------

@dataclass
class ArchiveJob:
    job_id: str
    platform: str
    tier: str
    limit: int
    status: str = "running"          # running / done / failed
    stage: str = ""                 # 当前阶段（定位卡点）
    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    current: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    error: str = ""
    pacer: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items()}
        d["elapsed"] = round((self.finished_at or time.time()) - self.started_at, 1)
        return d


_JOBS: dict[str, ArchiveJob] = {}
_JOB_LOCK = threading.Lock()
_TASKS: set = set()          # 持有 task 引用，否则会被 GC（导致任务静默消失）


def archive_start(platform: str, tier: str = "human", limit: int = 0) -> dict:
    """启动归档（后台任务，立即返回）。

    闸门在这里获取（同步）：有问答/登录检测在跑 → 直接抛 TaskGateError，
    不排队、不静默等待。
    """
    get_adapter(platform)         # 未适配的平台在这里明确报错
    if tier not in TIERS:
        raise ValueError(f"未知档位 {tier!r}，可选：{list(TIERS)}")
    import uuid
    job_id = uuid.uuid4().hex[:12]
    gate.acquire_archive(job_id)  # 与问答/登录检测互斥
    try:
        job = ArchiveJob(job_id=job_id, platform=platform, tier=tier, limit=int(limit))
        with _JOB_LOCK:
            _JOBS[job_id] = job
        task = asyncio.create_task(_run_job(job))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    except Exception:
        gate.release_archive()
        raise
    return {"job_id": job_id, "platform": platform, "tier": tier}


async def _run_job(job: ArchiveJob) -> None:
    from core.hub import BrowserHub
    hub = BrowserHub.instance()
    # 闸门已在 archive_start 获取（同步拒绝，不排队）；这里只负责释放
    try:
        await _run_job_locked(job, hub)
    finally:
        # 任务结束就关归档辅助页（无论成功失败）：辅助页挂着=和后续提问页共存，
        # 且浏览器 tab 堆积。MCP 问答浏览器常驻不关，但归档辅助页用完必须清。
        try:
            await hub.close_aux_page(f"archive:{job.platform}")
        except Exception:  # noqa: BLE001
            pass
        gate.release_archive()


async def _run_job_locked(job: ArchiveJob, hub) -> None:
    pacer = Pacer(job.tier)
    # 适配器带自己的 pacer（适配器是单例，不能共用节奏状态）
    adapter = get_adapter(job.platform)
    adapter.pacer = pacer
    job.pacer = pacer.stats()
    state = _load_state(job.platform)
    try:
        job.stage = "ensure_page"
        # 用独立辅助页（archive:<key>），不占提问页 —— 归档导航不会破坏提问页状态。
        # 闸门已保证归档与提问不同时跑，这里只需隔离页面本身。
        provider = get_provider(job.platform)
        page = await hub.ensure_aux_page(f"archive:{job.platform}", provider.url)

        # 统一契约：消费适配器迭代器（流式），一边抓一边落盘（中断可续）
        gen = adapter.iter_sessions(page)
        job.stage = "iter_sessions"
        for rec in gen:
            sid = rec.get("session_id", "")
            if not sid or sid in state.get("archived", {}):
                continue  # 增量去重：已归档的跳过
            job.total += 1
            job.current = sid
            try:
                append_record(job.platform, rec)
                state.setdefault("archived", {})[sid] = {
                    "archived_at": time.time(), "title": (rec.get("title") or "")[:80]}
                state.get("failures", {}).pop(sid, None)
                _save_state(job.platform, state)
                job.done += 1
            except Exception as e:  # noqa: BLE001 - 单会话失败不中断整体，显式记录
                job.failed += 1
                state.setdefault("failures", {})[sid] = {
                    "error": f"{type(e).__name__}: {e}", "ts": time.time()}
                _save_state(job.platform, state)
                _log_error(job.platform, f"会话 {sid} 归档失败: {e}")
            job.pacer = pacer.stats()
            if job.limit and job.done >= job.limit:
                break
        job.status = "done"
    except Exception as e:  # noqa: BLE001 - 整体失败：显式记状态与原因
        job.status = "failed"
        job.error = f"{type(e).__name__}: {e}"
        _log_error(job.platform, f"归档任务失败: {e}")
    finally:
        job.finished_at = time.time()
        job.pacer = pacer.stats()


def archive_status(job_id: str = "") -> dict:
    with _JOB_LOCK:
        if job_id:
            j = _JOBS.get(job_id)
            return j.as_dict() if j else {"error": f"未知任务 {job_id}"}
        jobs = sorted(_JOBS.values(), key=lambda j: j.started_at, reverse=True)
        return {"jobs": [j.as_dict() for j in jobs[:10]]}


def archive_export(platform: str = "", fmt: str = "jsonl") -> str:
    """导出归档。fmt: jsonl | json"""
    recs = read_records(platform=platform or None, limit=10**9)
    if fmt == "json":
        return json.dumps(recs, ensure_ascii=False, indent=2)
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in recs)
