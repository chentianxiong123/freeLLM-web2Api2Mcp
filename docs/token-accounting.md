# Token 账口径（对齐 OpenAI Chat Completions `usage`）

> **⚠️ 2026-12-09 迁移**：用量统计已从**运行时每轮记账**改为**归档落盘时统计**。
> 运行时零记账（降低开销与暴露面）；改为归档时从抓回的会话估算 token
> （`core/archive.py` 的 `record_usage` / `estimate_tokens`，按 platform 累加 `usage.json`）。
> 下文口径说明仍适用（字段语义对齐 OpenAI），只是**计算时机从「每轮提问」移到「归档时」**，
> 且**不再有 per-consumer 的 `history`**（归档记录无 consumer 维度，按 platform 记）。

> 本项目的 token 统计**不自造口径**，直接对齐 OpenAI 协议字段。
> 网页版上游不回传 usage，所以每个字段由我们**按协议语义估算**，
> 但**字段含义和 OpenAI 完全一致**，下游可直接消费。

## 前提：只统计「上游实际归属」

**记账的对象是上游，不是我们的函数调用。**

- 每次调用都**真实访问上游** → 这一轮上游消耗多少，我们就记多少。
- **没有本地缓存**：以前有个 `CacheRoute`（consumer+platform+hash(prompt) → answer，
  TTL 600s），命中就跳过上游。但那轮上游**一个 token 都没消耗**，记账就是凭空造账。
  已删除（连同 `is_real` 分支）。
- 所以：**上游没被问 = 账上零消耗**。没有任何「记了假账」的分支。

前缀缓存（`cached_tokens`）是**上游**的机制：上游确实处理了历史前缀，
只是复用了算力。它和我们删掉的本地缓存完全是两回事，不要混。

## OpenAI 协议原始结构

```json
{
  "usage": {
    "prompt_tokens": 1000,
    "completion_tokens": 500,
    "total_tokens": 1500,
    "prompt_tokens_details": {
      "cached_tokens": 800,
      "text_tokens": 1000
    },
    "completion_tokens_details": {
      "reasoning_tokens": 200,
      "text_tokens": 300
    }
  }
}
```

**协议语义（关键）**：

- `prompt_tokens` = **本轮全部输入** = 历史前缀 + 本轮新输入
- `cached_tokens` ⊂ `prompt_tokens` = 命中的**历史前缀**（可复用部分）
- `completion_tokens` = **本轮全部输出** = reasoning + 正式回答
- `reasoning_tokens` ⊂ `completion_tokens` = 思维链（思考区）

**核心规则：上一轮处理过的全部内容，下一轮都成为历史前缀，可被前缀缓存复用。**
不分输入输出、不管是不是检索来的——**只要在会话上下文里，下一轮就是 `cached`**。

## 我们的字段映射

| OpenAI 字段 | 我们的字段 | 怎么来 |
|---|---|---|
| `prompt_tokens` | `tokens_in` | 本轮全部输入 |
| `prompt_tokens_details.cached_tokens` | `cached_tokens` | 历史前缀（`history_before`） |
| `completion_tokens` | `tokens_out` | 思考区 + 结果区 |
| `completion_tokens_details.reasoning_tokens` | `thinking_tokens` | 思考区长度估算 |
| （协议无，本项目扩展） | `retrieved_tokens` | 检索注入长度估算 |

## token 估算口径（宁可高估）

网页版上游不回传 usage，我们只能按字符估。系数取**公认值偏保守一侧**：

| 字符 | 我们的系数 | 官方/实测参考 |
|---|---|---|
| 汉字 | 1 字 = 1 token（1.0） | DeepSeek 0.6、Qwen 1.5 字/token |
| 英文/标点/数字/空格 | 2 字 = 1 token（0.5） | DeepSeek 0.3、Qwen 4 字/token、DEV 实测 5.15 |

**为什么高估**：system prompt / 工具定义 / 消息封装 / 标点与词合并等开销
我们拿不到，只按正文估会系统性偏低。取「每 token 字符数偏小」的一侧，
宁可多算不可漏算。系数凑整往上（汉字 1:1、其余 2:1），比官方高估 60%+。
（来源：DeepSeek API Docs / Qwen Cloud / DEV 社区实测，2026-12 查证）

## 展开口径

```
tokens_in = cached_tokens + new_input
            └─历史前缀─┘ └提示词 + 检索内容（retrieved_tokens）─┘

tokens_out = thinking_tokens + answer_tokens
            └─思考区────────┘ └─结果区─────────┘

total      = tokens_in + tokens_out

history    += new_input + tokens_out      ← 下一轮全部成为历史 → 进 cached
```

**history 的键 = `consumer:platform:model`**（与上游会话一一对应）：
一个 token 绑定一个平台+模式=一个会话，所以不可能跨会话串账。

**三个易错点**：

1. **检索内容（搜索结果）是输入的一部分**，不是输出。
   秘塔搜索时会检索 N 条结果并注入上下文——从思考区能读到
   「搜索到 15 条结果」，加上引用来源弹窗里的每条摘要长度，就能估算这部分。
   它进 `tokens_in` 的 `new_input` 部分。

2. **思考区是输出的一部分**，不是额外开销。
   进 `tokens_out` 的 `thinking_tokens`。

3. **两者都进 `history`**。因为下一轮它们都成为会话历史的一部分，
   会被前缀缓存复用。**漏任何一个，账从下一轮起系统性偏低。**

## 为什么之前会算错

旧口径只有 3 个字段：`tokens_in` / `cached_tokens` / `tokens_out`，且

- `tokens_out` 只算 `answer`（漏思考区）
- `tokens_in` 只算 prompt（漏检索内容）

两者都导致 `history` 偏小 → 下一轮 `cached_tokens = history_before` 也偏小
→ **每一轮都在漏**，累积误差。

另有一类错误：**本地缓存命中时仍记一笔账**。上游没被问，却记了
`tokens_in = 历史 + prompt`，属于凭空造账。已删除本地缓存解决。

## 数据来源（本项目是网页抓取，不是官方 API）

| 字段 | 数据源 |
|---|---|
| `cached_tokens` | `history_before`（我们自己维护的会话累积） |
| `new_input`（提示词部分） | 我们发出的 prompt |
| `retrieved_tokens` | **思考区**里「搜索到 N 条结果」+ 引用来源摘要长度 |
| `thinking_tokens` | **思考区**正文长度 |
| `answer_tokens` | 回答正文长度 |

字符→token 系数沿用旧口径：中文 1.65 字/token，英文 3.5 字/token。

## 引用来源（sources）

`sources: [{url, title, snippet, date}]` **不参与 token 账**，它有两个独立用途：

1. **喂给检索估算**：来源条数 + 摘要长度 → `retrieved_tokens`
2. **回调给调用方**：`webchat` 返回时带上，供下游核验事实

**不进 answer 正文**（避免上下文膨胀）；只作为结构化字段返回。