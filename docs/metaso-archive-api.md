# 秘塔（metaso）归档 API 探针记录

> 2026-12-08 实测 | 只读探针（加载页面 + 观察网络），**未提问、未搜索**
> 目的：为归档功能找「站点自己的 API」，替代脆弱的 DOM 抓取。

## 结论速览

秘塔的会话**可以纯只读获取**，不需要导航到会话页、不需要重跑搜索。三个 GET 端点即可拿到
完整答案 + 思考流 + 引用来源。

| 用途 | 端点 | 大小 |
|---|---|---|
| 会话列表（分页） | `GET /api/search-history?pageIndex=0&pageSize=20&extraTypes=1,4,5,6,7` | 2.4 KB |
| 会话完整数据（答案+来源） | `GET /api/session/{id}?pageIndex=0&pageSize=100` | 53 KB |
| 消息树（思考流+多轮+分支） | `GET /api/conversation/{id}/branched-messages` | 126 KB |

**三个端点都可以在页面内 `fetch()` 直接调**（同源、带 cookie），无需导航到 `/chat/{id}`。

## ⚠️ 关键陷阱：`/search/{id}` 会重跑搜索

| URL | 行为 | 能否用于归档 |
|---|---|---|
| `/search/{id}` | 页面自动发 `POST /api/searchV2`（SSE，`text/event-stream`），**重新执行这次搜索** | ❌ 消耗上游 token |
| `/chat/{id}` | 只读，无 searchV2 | ✅ 可用（但其实不必导航） |

`searchV2` 的 POST body 包含原问题、`mode`、`model`、以及一个 `token` 字段，
响应里 `"cost":6` —— 每打开一次 `/search/{id}` 就重新打一次上游。

**归档必须只走 `/api/*` 端点，绝不导航到 `/search/{id}`。**

## 各端点数据结构

### 1. `/api/search-history` —— 会话列表

```json
{"errCode":0,"data":{
  "content":[{
    "id":"2129615341698138113",
    "question":"帮我看看今年最有性价比的装机配置…",
    "mode":"concise","model":null,
    "createTime":"2026-12-06T16:33:58.000+00:00",
    "description":"2026 年性价比 AI 装机指南…",   ← 答案摘要（前 ~200 字）
    "sessionType":5,"resultCount":0,"cost":0
  }],
  "pageable":{"pageNumber":0,"pageSize":20,"paged":true,"totalElements":3,"totalPages":1}
}}
```

- 分页字段齐全：`pageIndex` / `pageSize` / `totalElements` / `totalPages`
- `extraTypes=1,4,5,6,7` 是页面自己带的参数（不同会话类型）
- `description` 已经带了答案摘要 —— 光列表端点就能做「低成本快照」

### 2. `/api/session/{id}` —— 完整会话（**核心**）

`data.results[0]` 关键字段：

| 字段 | 内容 |
|---|---|
| `question` / `realQuestion` | 用户问题 |
| `answer` | **完整答案正文**（实测 5271 字） |
| `references[]` | **引用来源**（实测 33 条） |
| `mode` / `model` | 简洁 / fast_thinking |
| `createTime` | 真实时间戳 |
| `resultId` / `id` / `sessionId` | 各种 id |

**`references[]` 单条结构（来源元数据非常完整）：**

```json
{
  "title": "本地AI机器配置方案",
  "link": "https://www.hubwiz.com/blog/local-ai-machine-setup/",
  "matched_snippet": "正如我之前提到的，RTX 3090在2026年仍然是…",  ← 命中片段正文
  "date": "2026年03月01日",
  "publish_date": "1772294400",       ← 时间戳
  "author": "汇智网",
  "authors": ["汇智网"],
  "article_type": "技术指南/配置建议",
  "display": {"refer_id": 1},         ← 引用序号（对应答案里的 [1]）
  "originIndex": 0,
  "type": "chunk",
  "nli_prob": 0.573,
  "scholar": false, "video": false, "danger": false
}
```

> 对比：DOM 路线只能拿到**标题**（`[class*="contentContainer"]`），
> API 路线直接给 **matched_snippet 正文 + 时间 + 作者 + 引用序号**。
> 这正是「连带搜索记录」要的东西。

### 3. `/api/conversation/{id}/branched-messages` —— 消息树（思考流）

```json
{"data":{
  "conversationId":"...","title":"...","createTime":"...","updateTime":"...",
  "rootMessageId":"...","currentLeafId":"...",
  "activePathMessages":[ ...当前分支的完整消息序列... ],
  "messageTree":[ ...树形结构，含 children/siblings（分支）... ]
}}
```

消息结构：

| 字段 | 内容 |
|---|---|
| `role` | `USER` / `ASSISTANT` |
| `createTime` / `updateTime` | 真实毫秒时间戳 |
| `content.text` | USER 消息正文 |
| `content.stages[0].texts[]` | **ASSISTANT 的思考流 + 答案流** |
| `content.type` | `NORMAL` 等 |
| `mode` / `model` | 每条消息自带 |
| `children` / `siblings` | 分支（重新生成产生的多条路径） |

**`texts[]` 每项结构：**

```json
{"type":"6",   "text":"\n搜索 “2026年性价比装机配置 性价比最高主机配置单”\n",
 "durationMillis":1234, "originReferNums":[3,5], "extra":{...}}
{"type":"17",  "text":"搜索到10条结果。", "durationMillis":234}
{"type":"4",   "text":"先澄清一点，由于二手和矿卡价格波动极大…", "durationMillis":567}
```

- `type` 区分内容类型：`6`=搜索指令、`17`=搜索结果+推理、`4`=答案正文、`5`=分隔
- `originReferNums` = 该步骤引用的来源序号（可与 `references[].display.refer_id` 对上）
- `durationMillis` = 每步耗时

> **思考区完整可得** —— 不需要像 DOM 路线那样先点「思考了」toggle
> （DOM 路线实测：折叠时 `div.reasoning` 根本不在 DOM 里，必须先点击展开）。

## 其它观测到的端点（供参考）

| 端点 | 用途 |
|---|---|
| `GET /api/my-info` | 账号信息（登录态验证） |
| `GET /api/search-template` | 搜索模板 |
| `GET /api/metaso-ai-config` | AI 功能配置 |
| `POST /api/search-result` | 搜索结果（实测我们的 POST body 猜错，只返回 75 字节错误，需再探） |
| `GET /api/session/{id}/history` | 500（不存在） |
| `GET /api/result/{id}` / `/api/search-result/{id}` | 500（不存在） |

## 采集方式（探针代码要点）

```python
# 在已登录页面的上下文里 fetch（同源、真实浏览器 TLS、cookie 自动带）
res = page.evaluate("""async ({path}) => {
  const r = await fetch(path, {credentials: 'include'});
  return {status: r.status, body: await r.text()};
}""", {"path": "/api/session/2129615341698138113?pageIndex=0&pageSize=100"})
```

要点：
- **不需要导航**（停在首页即可），不会触发 searchV2
- `credentials: 'include'` 保证带 cookie
- 必须在真实浏览器里发（Cloudflare/风控会 403 裸 HTTP 请求）——
  这与 claude-archive 的结论一致
