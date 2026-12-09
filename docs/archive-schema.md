# AIchat 归档 Schema（标杆 · 已冻结）

> **本文件是归档数据结构的唯一契约。** `schema_version: 1`。
> 未来所有平台适配器、所有下游消费方**都对接这个结构**。改动需升 `schema_version` 并在本文件记录。

## 存储布局

```
data/archive/<platform>/<YYYY-MM-DD>_<session_id>.json    # 每个会话一个文件
data/archive/<platform>/state.json                        # 增量去重状态
data/usage.json                                           # token 用量（归档时累计）
```

- **目录名 = 平台名**（`metaso` / `deepseek` / ...）。
- **文件名 = 日期前缀 + 会话 id**，日期让 `ls` 天然按时间排，session_id 保证唯一。
- 一个会话一个文件，JSON 整文件（非 JSONL）。

## 顶层字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema_version` | int | 结构版本，当前 `1` |
| `platform` | string | 平台标识（`metaso`） |
| `session_id` | string | 会话唯一 id |
| `title` | string | 会话标题 |
| `url` | string | 会话原始链接 |
| `created_at` | string\|null | 会话创建时间（平台给就存，不给 null） |
| `updated_at` | string\|null | 会话最后更新时间 |
| `mode` | string | 会话模式（`concise` / `research` / ...） |
| `model` | string | 模型档（`fast_thinking` / ...） |
| `messages` | array | 消息数组，user/assistant 交替 |
| `extraction` | object | 抓取元数据 |
| `capture_errors` | array | 抓取过程中的非致命错误 |

### extraction

| 字段 | 说明 |
|---|---|
| `source` | 抓取来源：`api` 或 `dom` |
| `strategy` | 抓取策略（`session+branched`） |
| `complete` | 是否抓全（bool） |
| `message_count` | 抓到的消息数 |
| `source_count` | 抓到的来源数 |

## 消息（messages[]）

### user 消息

| 字段 | 类型 | 说明 |
|---|---|---|
| `role` | `"user"` | |
| `content` | string | 用户输入正文 |
| `ts` | string\|null | 时间戳 |

user 消息**没有** `thinking` / `sources`。

### assistant 消息

| 字段 | 类型 | 说明 |
|---|---|---|
| `role` | `"assistant"` | |
| `content` | string | **回答正文**（权威正文字段，开箱即用） |
| `thinking` | array | **思考区**：工具调用 + 推理过程，见下 |
| `sources` | array | 来源引用，见下 |
| `ts` | string\|null | 时间戳 |

#### 字段分类（定死，别纠结）

- **正文** = `content`。读回答正文只读这个。
- **思考区** = `thinking`。包含**工具调用**（搜索等）和**推理过程**两类，都是模型的思考，归这里。
- **来源** = `sources`。回答引用的外部网页。

> **说明**：秘塔平台的思考流最后一段是"输出正文"，它和 `content` 内容一致。
> 这是平台真实结构（正文是思考的终点）。`content` 提出来方便下游直接读，
> `thinking` 保留完整思考流（含正文段）保真。下游按需取，别当 bug。

#### thinking[]（思考区）

每段一个对象：

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | `action`（工具调用/搜索）· `reasoning_content`（推理）· `text`（正文输出） |
| `text` | string | 这一段的内容 |
| `duration_ms` | int\|null | 这一段耗时（毫秒） |
| `origin_refs` | array | 引用的来源编号（如有） |

#### sources[]（来源）

| 字段 | 类型 | 说明 |
|---|---|---|
| `ref_id` | int | 引用编号（对应正文里的 `[[n]]`） |
| `title` | string | 来源标题 |
| `url` | string | 来源链接 |
| `snippet` | string | 匹配片段 |
| `date` | string | 来源日期 |
| `publish_date` | string | 发布日期 |
| `author` | string | 作者 |
| `article_type` | string | 文章类型 |

## 完整示例

```json
{
  "schema_version": 1,
  "platform": "metaso",
  "session_id": "2130687655048957953",
  "title": "话释什么是量子退相干",
  "url": "https://metaso.cn/chat/2130687655048957953",
  "created_at": null,
  "updated_at": null,
  "mode": "concise",
  "model": "fast_thinking",
  "messages": [
    {
      "role": "user",
      "content": "话释什么是量子退相干",
      "ts": "2026-12-09T23:34:57.893"
    },
    {
      "role": "assistant",
      "content": "**量子退相干**是量子力学中一个核心概念……",
      "thinking": [
        { "type": "action",            "text": "搜索「量子退相干 概念解释」", "duration_ms": 0,    "origin_refs": [] },
        { "type": "reasoning_content", "text": "搜索到15条结果……",           "duration_ms": 2549, "origin_refs": [] },
        { "type": "text",              "text": "**量子退相干**是……",          "duration_ms": 663,  "origin_refs": [] }
      ],
      "sources": [],
      "ts": "2026-12-09T23:34:57.902"
    }
  ],
  "extraction": {
    "source": "api",
    "strategy": "session+branched",
    "complete": true,
    "message_count": 6,
    "source_count": 0
  },
  "capture_errors": []
}
```

## token 用量（data/usage.json）

归档落盘时按会话累计（**运行时不记账**），`tokens` 为**估算**（网页版上游不回传 usage）：

```json
{
  "message_count": 12,
  "tokens_in": 89,
  "tokens_out": 5456,
  "by_platform": {
    "metaso": { "message_count": 12, "tokens_in": 89, "tokens_out": 5456 }
  }
}
```

- `tokens_in` = 所有 user 消息 content 的估算 token。
- `tokens_out` = 所有 assistant 的 content + thinking[].text 的估算 token。
- 估算口径：汉字 1 字=1 token、其余 2 字=1 token（高估，宁可多算）。

## 冻结记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 1 | 2026-12-10 | 首次冻结。每会话一文件、平台目录、日期前缀；assistant 分 content/thinking/sources；token 归档时估算。 |
