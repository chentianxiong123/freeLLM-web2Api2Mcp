# AIchat 归档层设计

> 状态：**已实现**（契约见 `docs/archive-schema.md`，冻结 v1）。基线 tag：`v10-pre-archive-refactor`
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

## 2. 核心路线：能走 API 就走 API，API 加密才退 DOM

参考项目共识（见调研）：DOM 抓取极脆弱，站点内部 API 稳定得多。

**三级策略**（ChatArchive 同思路，按平台实际能力选）：

| 层 | 手段 | 何时用 | 当前平台 |
|---|---|---|---|
| 1 | **站点 API**（页面内 `fetch`） | API 明文可用 | 秘塔 |
| 2 | 页面内状态（localStorage / JS store） | 无 API 但能从页面状态读 | — |
| 3 | DOM 抓取 + 自动滚动 | API 加密/不可用 | 商汤（`__data__` AES） |

> 商汤 API 双向加密，退到第 3 层 DOM，详见 [docs/sensetime-dom-archive.md](sensetime-dom-archive.md)。
> 秘塔 API 明文，走第 1 层，详见 [docs/metaso-archive-api.md](metaso-archive-api.md)。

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

## 5. 节奏（DOM 路线：无需限速）

归档**全走 DOM 路线**（读浏览器已渲染的内容），不再有"发请求触发风控"的问题，
因此**删掉了 Pacer / 节奏档位（human/normal/fast）/ 429 退避**那套机制。

> 原 §5 的三档节奏 + 退避是给 **API 路线**（页面内 fetch 发请求）防风控用的。
> 全转 DOM 后，DOM 读的是浏览器已解密渲染的结果，没有"高频请求打风控"的问题。

### 5.1 保留什么

- **事件驱动等待**：点击会话 / 滚动虚拟列表后，等"特征出现"（如消息容器渲染完成、
  虚拟列表稳定），不用固定 sleep 猜时间（与问答侧的 generating_selector 同一范式）。
- **永不并发**：归档仍是串行（一次一个平台），参考项目共识。
- **拟人节奏**：滚动/点击保留轻微随机间隔（避免前端虚拟列表渲染跟不上），
  但不再是"风控地板"。

### 5.2 删了什么

| 项 | 状态 |
|---|---|
| `Pacer` 类 + `TIERS` 三档 | 删除 |
| 429 退避（撞限流 ×2、冷却、永久抬高） | 删除 |
| `tier` 参数（API/UI/i18n/文档） | 删除 |

DOM 路线不发 HTTP 请求。每个会话 ≈ 1 次侧边栏点击 + 1 次 DOM 读取 + （可选）
思考区/来源 toggle。对浏览器是"一次页面操作"，对上游无额外请求。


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
- [ ] 断点续跑
- [ ] API + UI
- [ ] mock 站点加真 API（可在 mock 上测，不碰真上游）
- [ ] 逐平台探测
- [ ] 校准 token 估算系数（mock 装真 tokenizer 做真值对照）
