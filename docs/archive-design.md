# AIchat 归档层设计

> 状态：**设计 + 实现中**。基线 tag：`v10-pre-archive-refactor`
> 参考实现调研：`docs/metaso-archive-api.md`（秘塔实测）、`docs/archive-design.md`（历史稿，本文件取代之）

---

## 1. 目标

**一个 session 一个 session 从头抓到尾，导出 JSONL，连带搜索记录。**

- 输入：某个平台的账号（我们的登录态）
- 产出：`data/archive/<platform>/<date>.jsonl`，**一行 = 一个完整会话**
- 会话内含：用户提问、模型完整答案、**思考流**、**引用来源（含片段正文/时间/作者）**
- 用途：本项目自己的用量统计 + **对外提供搜索元数据**（其它项目消费）

### 明确不做

- ❌ 不改变 MCP 工具的返回契约（`webchat` 仍只返回答案）
- ❌ 不做本地答案缓存（每次提问都真打上游）
- ❌ 不引入数据库依赖（JSONL 别的项目可直接读）
- ❌ 不自动删除归档（历史事实）

---

## 2. 核心路线：站点自己的 API，不抓 DOM

参考项目共识（见调研）：DOM 抓取极脆弱，站点内部 API 稳定得多。

**三级策略**（ChatArchive 同思路）：

| 层 | 手段 | 何时用 |
|---|---|---|
| 1 | **站点 API**（页面内 `fetch`） | 平台已探测出端点（当前：秘塔） |
| 2 | 页面内状态（localStorage / JS store） | 无 API 但能从页面状态读 |
| 3 | DOM 抓取 + 自动滚动 | 前两层都没有 |

每条归档记录必须标注 `extraction.source`（`api` / `state` / `dom`）与 `extraction.complete`，
**绝不把部分快照当作完整归档**（pinguarmy 的 completeness-aware 原则）。

### 为什么用「页面内 fetch」而不是 Python HTTP

| 方式 | 网络栈 | 结论 |
|---|---|---|
| `page.evaluate(fetch)` | Chrome 自己的网络栈，同源同 cookie | ✅ **零指纹差异**（实测 200 真数据） |
| Python `requests`/`httpx` | Python TLS 指纹 | ❌ 一眼假（Cloudflare 会 403） |

---

## 3. 踩过的坑（秘塔实测，写死）

### 3.1 `/search/{id}` 会重跑搜索 ❌

打开 `/search/{id}` 页面会自动发 `POST /api/searchV2`（SSE），**重新执行这次搜索**，
响应里 `"cost":6` —— 每打开一次就重打一次上游。

**归档只允许 `/api/*` 端点和 `/chat/{id}` 路由，代码里显式禁止 `/search/` 前缀。**

### 3.2 `/chat/{id}` 是只读的 ✅

加载 `/chat/{id}` 会发 `session/{id}/result`、`conversation/{id}/branched-messages`、
`search-result`，但**没有 `searchV2`** → 不消耗上游 token。

### 3.3 不需要导航也能取到数据

页面内 `fetch()` 直调即可（停在任意同源页面都行），比导航更快、行为更轻。

---

## 4. 数据模型

### 4.1 归档记录（一行一个会话）

```json
{
  "schema_version": 1,
  "platform": "metaso",
  "session_id": "2129615341698138113",
  "title": "帮我看看今年最有性价比的装机配置…",
  "url": "https://metaso.cn/chat/2129615341698138113",
  "created_at": "2026-12-06T16:33:58.000+00:00",
  "updated_at": null,
  "mode": "concise",
  "model": "fast_thinking",
  "messages": [
    {"role": "user", "content": "…", "ts": "2026-12-07T00:33:58.466"},
    {"role": "assistant", "content": "完整答案正文…",
     "thinking": [{"type": "search", "text": "搜索 “…”", "duration_ms": 1234,
                   "origin_refs": [3,5]}],
     "sources": [
       {"ref_id": 1, "title": "本地AI机器配置方案",
        "url": "https://www.hubwiz.com/blog/…",
        "snippet": "命中片段正文…",
        "date": "2026年03月01日", "publish_date": "1772294400",
        "author": "汇智网", "article_type": "技术指南/配置建议"}
     ],
     "ts": "2026-12-08T08:42:39.000+00:00"}
  ],
  "extraction": {
    "source": "api",
    "strategy": "session+branched",
    "complete": true,
    "message_count": 2,
    "source_count": 33
  },
  "capture_errors": []
}
```

### 4.2 关键字段来源（秘塔）

| 归档字段 | 秘塔端点 | 位置 |
|---|---|---|
| `title` / `created_at` / `mode` | `GET /api/search-history` | `data.content[].question/createTime/mode` |
| `answer` | `GET /api/session/{id}?pageSize=100` | `data.results[0].answer` |
| `sources[]` | 同上 | `data.results[0].references[]`（含 `matched_snippet` 正文） |
| `thinking[]` | `GET /api/conversation/{id}/branched-messages` | `activePathMessages[].content.stages[0].texts[]` |
| 多轮 + 分支 | 同上 | `activePathMessages` / `messageTree` |

> 对比 DOM 路线：DOM 只能拿到来源**标题**，API 直接给**片段正文 + 时间 + 作者 + 引用序号**；
> DOM 的思考区必须先点 toggle 才在 DOM 里，API 直接给完整思考流。

---

## 5. 节奏与风控（抄参考项目）

所有成熟归档项目都把「慢速」当**风控要求**，不是性能旋钮。
（pplx-tools 原文："archive traffic must look like ordinary browsing. This is an explicit
anti-risk-control requirement, not a tunable performance knob."）

### 5.1 三档节奏

| 档位 | 每会话间隔 | 模式 | 用途 |
|---|---|---|---|
| `human`（默认） | **8–20s 随机** | 导航 `/chat/{id}` | 账号敏感、日常归档 |
| `normal` | **3–6s 随机** | 导航 | 会话不多、想快点 |
| `fast` | **1–2s 随机** | 页面内 fetch | 大量会话、可接受更高风险 |

数字参考：pplx-tools 10–20s、scrapemychats ~10–20s/会话、gpt-exporter ≥6.1s 地板、
chatgpt2notion 1.0–1.5s（<50 会话）。

**随机而非固定** —— 避免节拍器一样的规律（"randomization prevents perfectly regular intervals"）。

### 5.2 退避（抄 gpt-exporter / ai-chat-exporter）

```
撞 429        → 间隔 ×2（上限 60s），至少冷却 5 分钟再继续
连续 20 次成功 → 间隔 ×0.5 逐步回落基准
被限流过      → 基准永久抬高一档（scrapemychats: "permanently slows down"）
```

**永不并发** —— 所有参考项目都是串行。

### 5.3 我们的请求量

每个会话 2 个请求（`session/{id}` + `conversation/{id}/branched-messages`）。
pplx 的基准是「单次导出 = 1~2 个请求 ≈ 一次页面浏览」—— 我们正好在这个量级。

---

## 6. 可断点续跑

所有参考项目都有 "skip already exported"。我们记录已归档的 session id：

```
data/archive/<platform>/state.json   ← {archived: {session_id: {...}}, updated_at}
```

- 重跑只补新的
- 失败项单独记录，不阻塞其它会话（但要**显式记录失败原因**，不静默跳过）

---

## 7. 存储布局

```
data/archive/
  metaso/
    2026-12-08.jsonl     ← 追加写，一行 = 一个会话
    state.json           ← 已归档 session id + 进度 + 失败记录
  errors.jsonl           ← 归档级失败（写文件失败等）
```

- 按天分文件：天然时间分区，别的项目按天/按月取数方便
- append-only，不自动删
- 写入用 `O_APPEND` + 单锁串行，一行一个 JSON（`json.dumps` 保证无裸换行）

---

## 8. 对外接口

| 端点 | 用途 |
|---|---|
| `POST /api/archive/start` | 启动归档（平台 + 档位 + 上限），立即返回任务 id |
| `GET /api/archive/status` | 进度：当前会话 / 已完成 / 失败 / 预计剩余 |
| `GET /api/archive/records` | 列出归档记录（分页 + 平台/关键词过滤） |
| `GET /api/archive/export` | 导出：`format=jsonl\|json`，可按范围过滤 |

**别的项目消费方式**：
1. 直接读 `data/archive/<platform>/*.jsonl`（推荐，稳定 schema，jq/python 直接处理）
2. 查 `/api/archive/records`
3. `GET /api/archive/export` 一次性交付

schema 稳定性：字段只增不改语义；废弃字段标 `deprecated`，不直接删。

---

## 9. 平台适配器

每个平台一个适配器类（ChatArchive 同思路：per-platform adapters + 分层兜底）。

```python
class BaseAdapter:
    platform: str
    async def list_sessions(page) -> list[dict]   # [{id, title, created_at, url}]
    async def fetch_session(page, sid) -> dict     # 完整记录
```

| 平台 | 状态 | 端点 |
|---|---|---|
| **metaso** | ✅ 已探测 | `search-history` / `session/{id}` / `conversation/{id}/branched-messages` |
| deepseek | 待探测 | — |
| doubao / kimi / qwen / zhipu / yuanbao / sensetime | 待探测 | — |

**未探测的平台不做归档**（明确报错，不静默跳过）。

---

## 10. 与主功能的关系

**主功能不依赖归档**。归档是独立功能，失败不影响提问。

主功能未来可复用归档发现的能力（从 API 响应取答案，替代 DOM 抓取），
但那是**另一个改动**，不在本设计范围内。

---

## 11. 待办

- [ ] 秘塔适配器实现
- [ ] 节奏/退避/断点续跑
- [ ] API + UI
- [ ] mock 站点加真 API（可在 mock 上测，不碰真上游）
- [ ] 逐平台探测
- [ ] 校准 token 估算系数（mock 装真 tokenizer 做真值对照）
