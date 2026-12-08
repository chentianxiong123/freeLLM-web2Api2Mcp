# AIchat 归档层设计（重构计划）

> 状态：**设计稿，尚未实施**。基线 tag：`v10-pre-archive-refactor`。
> 目标：把「记录」从「提问主路径」里拆出来，做成独立的归档层，
> 既服务本项目的用量统计，也对外提供**搜索元数据**能力。

---

## 1. 为什么要做这个重构

### 1.1 现状：记录在主路径上，且有三份并行账

当前主路径（`tutor/async_ask.py::ask_llm_async`）：

```
send(prompt)
answer = wait_answer()          ← 答案已拿到
thinking = get_thinking()       ← 抓思考区（可能抛错）
sources  = get_sources()        ← 抓来源（可能抛错）  ← 秘塔改版后必抛
record_call(...)                ← 记账
return answer
```

问题：**`get_thinking()` / `get_sources()` 抛错 → 整个调用进 `except` → 答案被丢弃**，
并且账按 `output=0` 记。2026-12-08 实测（秘塔来源选择器失效）就是这个形态。

后果有两层：

1. **可用性**：一个平台改版 = 整个平台不可用（答案明明已经拿到了）。
2. **账的污染**：`history` 是链式累积的

   ```python
   u["history"][key] = history_before + new_input + tokens_out
   ```

   某一轮少记 `tokens_out` → history 少涨 → 后续每一轮的 `cached`（= `history_before`）都偏。
   **一次失败污染整个会话之后的所有轮次。**

### 1.2 三份并行账

| 文件 | 内容 | 消费者 |
|---|---|---|
| `data/tasks.json` | 每次调用一行（状态/耗时/token） | UI 任务面板、`/api/tasks` |
| `data/usage.json` | 全局累计 + `history` 链 + `by_platform` | UI 任务面板 4 张卡、`/api/usage` |
| `data/sessions.json` | 每个会话的累计 token（5 个字段） | UI 会话表 5 列 |

三处都在写、都要互相对齐。这本身就是 bug 温床。

### 1.3 记账口径的事实基础（已确认）

**网页版聊天的历史全部存在服务端**：浏览器每轮只发新消息这一条，
服务端拼出 `完整历史 + 新消息` 作为本轮 prompt。因此：

- **新增输入** = 本轮消息 + 本轮检索注入 → 可从当轮素材确定
- **缓存命中** = 前 N-1 轮的全部内容（prompt + answer + thinking）→ 累积量，确定性推导
- **输出** = 答案 + 思考区 → 从当轮素材确定

这与 `docs/token-accounting.md` 的口径一致，且**不是猜测**：缓存命中量是历史累积，
一个确定函数。唯一误差来源是**字符 → token 的换算**（见 §4.3）。

> 注：2026-12-08 讨论中曾判定 `cached` 是「虚构量」，**该判断有误，已作废**。
> 它是历史累积量，结构上确定；不可观测的是上游内部的缓存淘汰行为（§4.4）。

### 1.4 新需求：搜索元数据对外

本项目之外还有项目需要**搜索元数据**（哪个平台、什么查询、引用了哪些来源、
思考了什么、何时发生）。这类数据的形态与用量账**高度重合**：
两者都源自「一次提问 + 它的回答 + 它的引用」。

结论：不做两套，做一套——**归档层**，统计是它的**衍生视图**。

---

## 2. 目标与非目标

### 目标

1. **答案必返回**：抓思考/抓来源失败绝不影响答案交付。
2. **单一真相源**：只有归档记录是写入点，统计由归档折叠得出。
3. **统计自愈**：某轮记录缺失，折叠时只算实际存在的，不把错误烘焙进后续。
4. **搜索元数据可消费**：稳定的 schema +  查询 API + 导出，供其他项目使用。
5. **失败可见**：抓取失败必须**显式记录**（「没抓到」≠「没有」），不能静默变空。

### 非目标

- ❌ 不改变 MCP 工具的返回契约（`webchat` 仍只返回答案文本）
- ❌ 不追求上游真实 usage（网页版不回传，见 §4.3）
- ❌ 不做自动保留期删除（账是历史事实，见 §6）
- ❌ 不引入数据库依赖（保持零外部依赖，JSONL 可直接被别的项目消费）

---

## 3. 架构

```
┌─────────────────────────────────────────────────────────┐
│ 提问主路径（answer 必返回）                                │
│   send → wait_answer → answer                            │
│                    ↓                                     │
│              archive.write(record)   ← 旁路，失败不毁答案     │
└─────────────────────────────────────────────────────────┘
                         ↓
┌─────────────────────────────────────────────────────────┐
│ 归档层 tutor/archive.py                                   │
│   append-only JSONL： data/archive/YYYY-MM-DD.jsonl      │
│   记录 = 事实（观察到的原文 + 抓取状态）                    │
│   usage = 解读（读时折叠，不固化）                          │
└─────────────────────────────────────────────────────────┘
         ↓                              ↓
┌──────────────────┐        ┌──────────────────────────┐
│ 用量统计（折叠）    │        │ 搜索元数据（查询/导出）      │
│ /api/usage        │        │ /api/archive/*            │
│ UI 统计卡          │        │ 供其他项目消费              │
└──────────────────┘        └──────────────────────────┘
```

### 3.1 模块划分

| 模块 | 职责 | 状态 |
|---|---|---|
| `tutor/archive.py` | **新增**：写归档、查归档、导出、统计折叠 | 新建 |
| `tutor/ask.py` / `tutor/async_ask.py` | 改造成「答案必返回 + 归档旁路」 | 改造 |
| `tutor/tasks.py` | 保留任务进度（submit/get_task），**移除记账职责** | 瘦身 |
| `tutor/sessions.py` | 保留绑定与轮次，token 字段改为读时聚合 | 改造 |
| `ui_server.py` | 新增归档 API；`/api/usage` 改为折叠归档 | 改造 |
| `web/src/` | 新增「归档」tab；统计卡与会话表改为读聚合 | 改造 |

---

## 4. 数据模型

### 4.1 归档记录 schema（v1）

一行一个 JSON 对象：

```json
{
  "id": "2026-12-08T02:31:07.123456Z",
  "ts": 1796709967.123456,
  "platform": "metaso",
  "model": "简洁",
  "consumer": "cursor-1-8b7c679b",
  "conversation_id": "a1b2c3",
  "conversation_url": "https://metaso.cn/chat/a1b2c3",
  "prompt": "用户问句原文",
  "answer": "答案正文原文",
  "thinking": "思考区原文（空字符串 = 平台无思考功能）",
  "sources": [
    {"url": "https://...", "title": "...", "snippet": "...", "date": "..."}
  ],
  "capture": {
    "answer": "ok",
    "thinking": "ok",
    "sources": "error: 来源选择器配了却没命中: '.search-origin-box'（平台 metaso）"
  },
  "duration_ms": 12345
}
```

**`capture` 段是本设计的核心**：每个可抓取的维度独立标注状态，
杜绝「抓不到」被当成「没有」：

| 值 | 含义 |
|---|---|
| `"ok"` | 抓取成功（内容可能是空字符串） |
| `"n/a"` | 该平台本来就没这个维度（未配置选择器） |
| `"error: ..."` | 抓取失败，附明确原因 |

### 4.2 字段来源对照

| 字段 | 来源 | 失败语义 |
|---|---|---|
| `prompt` | 调用入参 | 必有 |
| `answer` | `wait_answer()` | **必有**（拿不到就不该有这条记录） |
| `thinking` | `get_thinking()` | 可失败 → `capture.thinking` |
| `sources` | `get_sources()` | 可失败 → `capture.sources` |
| `conversation_id` / `conversation_url` | `current_cid()` / `page.url` | 可为空（平台无会话概念） |
| `consumer` | MCP token / API 入参 | 必有 |
| `duration_ms` | 计时 | 必有 |

### 4.3 `usage` 不固化在记录里（关键决策）

归档记录**只存事实**（原文 + 抓取状态），**不存 token 数**。
token 是「对事实的解读」，解读在**读时**由归档折叠得出。

理由：**自愈**。若把 usage 在写入时算好并烘焙进记录，
则某轮写错（如同现在的 `output=0`）会沿着 `history` 链污染后续每轮。
读时折叠则只反映「实际存在且完整的记录」。

**唯一误差来源：字符 → token 换算。**

```python
def estimate_tokens(text: str) -> int:
    """汉字 1 字 = 1 token，其余 2 字 = 1 token（高估口径）。"""
```

现状系数是**拍脑袋的经验值**（注释写「比官方值高估 60%+」，无出处）。
校准方案见 §7.2 —— 用 mock 站点的真实 tokenizer 做真值对照。

### 4.4 折叠规则（读时统计）

分组键：`consumer + platform + model`（= 一个 token 绑定一个上游会话，与现有一致）。

同一组内按 `ts` 升序，第 N 轮（1-based）：

```
new_input(N)   = estimate(prompt(N)) + retrieved(N)
retrieved(N)   = Σ estimate(source.snippet) + estimate(source.title)
cached(N)      = Σ_{i<N} (new_input(i) + tokens_out(i))
tokens_in(N)   = cached(N) + new_input(N)
tokens_out(N)  = estimate(answer(N)) + thinking(N)
thinking(N)    = estimate(thinking(N))
```

聚合到全局 / per-platform / per-session 三个维度。

> **已知偏差（诚实标注）**：上游实际的缓存行为（淘汰、TTL、块粒度）**不可观测**。
> 上述 `cached` 是「按历史累积推算的上游应命中量」，不是上游回传值。
> 差异来源：① 上游是否真的做前缀缓存；② 缓存块粒度（128/1024 token 对齐）；
> ③ 缓存 TTL 与淘汰；④ 网页端隐藏的 system prompt / 记忆注入等固定前缀（大小未知）。
> 这些差异**无法从客户端消除**，只能标注。

---

## 5. 失败语义（明确、不兜底、不藏错）

### 5.1 抓取失败

| 场景 | 行为 |
|---|---|
| `get_thinking()` 抛错 | 记 `thinking: ""` + `capture.thinking: "error: ..."`，**答案照常返回** |
| `get_sources()` 抛错 | 记 `sources: []` + `capture.sources: "error: ..."`，**答案照常返回** |
| `wait_answer()` 失败 | **不产生归档记录**（没有答案就不是一次成功的调用），调用按失败抛错 |

### 5.2 归档写入失败

**不毁答案**（答案是产品），但**必须大声暴露**，三处同时体现：

1. 服务日志：`[archive] 写入失败: <原因>`
2. 计数：`data/archive/errors.jsonl` 追加一条失败记录（含原因、时间、上下文）
3. UI：归档 tab 顶部显示「归档失败 N 次」（N 从 `errors.jsonl` 统计）

**绝不允许**：静默丢弃、假装成功、把失败记录成空记录。

### 5.3 平台不可用

与现在一致：提问前检查登录态，掉登录 → `LoginExpiredError` 明确抛错，不静默等超时。

---

## 6. 存储与保留

### 6.1 布局

```
data/
  archive/
    2026-12-08.jsonl     ← 追加写，一行一条记录
    2026-12-09.jsonl
    errors.jsonl         ← 归档写入失败记录（§5.2）
```

按天分文件：天然的时间分区，清理只需删文件，其他项目按天/按月取数方便。

### 6.2 保留策略

**append-only，不自动删。** 理由：账是历史事实，删会话不删账；自动删除会破坏
「历史事实」这一条项目原则。

提供手动清理命令（按天/按会话/按平台），清理**要显式确认**（同「删会话需强确认」）。

### 6.3 并发与原子性

- 同一进程内：单锁串行写（append 短写，`< PIPE_BUF` 级别不撕裂，但用锁更稳）
- 跨进程：文件级 `O_APPEND` 原子追加（Linux 下 < PIPE_BUF 的写是原子的）
- 单条记录序列化后**一行**写入（`json.dumps` 保证无裸换行）

---

## 7. 搜索元数据能力（对外）

### 7.1 查询 API

| 端点 | 用途 |
|---|---|
| `GET /api/archive` | 列出（分页、按平台/时间/consumer 过滤、关键词搜 prompt/answer） |
| `GET /api/archive/{id}` | 单条详情 |
| `GET /api/archive/stats` | 折叠统计（等价 `/api/usage`，可后续合并） |
| `GET /api/archive/export` | 导出：`format=jsonl\|json`，可按范围过滤 |

### 7.2 供其他项目消费的方式

1. **直接读 JSONL**（推荐）：`data/archive/*.jsonl`，稳定 schema，jq/python 直接处理
2. **查询 API**：需要筛选/分页时用
3. **导出**：一次性交付

schema 稳定性承诺：字段只增不改语义；废弃字段标 `deprecated`，不直接删。

### 7.3 mock 站点作为校准基准

mock 站点是我们自己的，**可以给它装真 tokenizer**（`tiktoken` 或 DeepSeek 分词器），
让 `/ask` 返回真实 token 数。然后：

```
mock 报真值  ⟷  我们的估算  →  反推校准系数（§4.3 的 1.0 / 2.0）
```

这样「如实统计」从口号变成**可验证**的：系数由实测标定，而非拍脑袋。
且**不碰任何真上游**。

---

## 8. 迁移计划（分步，每步可独立验证）

### 步骤 1：归档模块 + 主路径旁路（**修 bug 的关键一步**）

- 新建 `tutor/archive.py`：`write()` / `query()` / `export()` / `fold_stats()`
- `async_ask.py` / `ask.py` 改造：`wait_answer` 之后立刻写归档；
  `get_thinking` / `get_sources` 包在 try 里，失败转 `capture` 状态
- **验收**：秘塔来源选择器失效时，答案**照常返回**，归档记录里
  `capture.sources = "error: ..."`，账按实际抓到的算

### 步骤 2：统计改为折叠归档

- `usage_stats()` 改为读归档折叠（§4.4）
- `sessions.json` 的 token 字段改为读时聚合（不再单独累加）
- `tasks.json` 移除记账职责，保留任务进度
- **验收**：同一段归档 → 统计结果与步骤 1 的实时统计一致（对拍测试）

### 步骤 3：UI

- 新增「归档」tab：列表、筛选、搜索、导出、失败计数
- 统计卡与会话表改读新聚合
- **验收**：mock e2e 全链路 + UI 截图核对

### 步骤 4：mock 站点真 tokenizer + 系数校准

- mock `/ask` 返回真实 token（真分词器）
- e2e 中对比「mock 真值 vs 我们的估算」→ 反推系数
- 用校准后的系数更新 `estimate_tokens`
- **验收**：mock 上估算误差进入可量化区间（给出实测数字，不写"大概准"）

### 步骤 5：真上游一次性验证

- **仅一次**：真实提问（可先选非秘塔平台）→ 核对归档记录完整性 + 统计合理性
- 不反复打真上游（项目纪律）

### 步骤 6：清理

- 删除旧的并行记账路径与 `usage.json` 的 history 链
- 更新 `docs/token-accounting.md`（口径不变，实现变了）
- 更新 README 的「如实统计」表述（若校准后仍非真值，如实说明是**校准过的估算**）

---

## 9. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 归档文件损坏（半行） | 统计读取报错 | 逐行解析，坏行跳过并计数上报，不整体失败 |
| 归档无限增长 | 磁盘 | 按天分文件 + 手动清理（§6.2） |
| 折叠统计变慢（文件多） | UI 慢 | 折叠时按日期范围读；加缓存（按文件 mtime 失效） |
| 消费者 token 归属错乱 | 串账 | 分组键 = `consumer:platform:model`，与握手绑定一致（沿用现状） |
| 抓取失败被当成「没有」 | 数据误读 | `capture` 段强制标注（§4.1） |
| 校准系数过拟合 mock | 真实平台偏差 | mock 与真站 tokenizer 不同 → 系数按平台分档？**待定**，先看实测差异 |

---

## 10. 待定项（实施前需要拍板）

1. **`usage` 字段是否放进归档记录？**
   §4.3 选了「不放，读时折叠」（自愈）。若为了查询性能要放，则需接受「错误烘焙」风险。
2. **归档写入失败是否让请求失败？**
   §5.2 选了「不失败但大声暴露」。若认为「账丢了就是失败」，则改为主路径失败。
3. **保留策略**：§6.2 选了 append-only + 手动清理。是否需要「保留最近 N 天」的自动清理？
4. **校准系数是否分平台**：不同平台 tokenizer 不同，是否按平台维护系数表？
5. **归档 tab 的检索字段**：默认搜 prompt/answer，是否也搜 sources 的标题/URL？

---

## 附：与现有文档的关系

| 文档 | 关系 |
|---|---|
| `docs/token-accounting.md` | 口径**不变**（OpenAI usage 语义不变），实现从「写时算」改为「读时折叠」→ 需更新 |
| `docs/architecture-token-binding.md` | 不受影响（握手绑定机制不变） |
| `docs/concurrency.md` | 需补充「归档写入在平台锁内还是锁外」的并发说明 |
| `docs/platform-support.md` | 不受影响 |
