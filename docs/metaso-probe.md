# 秘塔实测记录（2026-12-06，一次性查证）

> 真打秘塔（登录态从真实 profile 复制），只查证一次，不重复打真上游。

## 实测结果

| 项 | 结果 |
|---|---|
| 登录态 | ✅ 已登录（cookie 在 `data/profiles/chrome`） |
| 回答 | ✅ 正常返回（968 字） |
| 思考区 | ✅ 抓到 80 字完整内容 |
| 引用来源 | ✅ 抓到 20 条（含真实 bilibili URL） |
| 记账 | ✅ thinking_tokens=43, retrieved_tokens=101（此前都是 0） |

## 关键 DOM 结构（实测，不是猜）

### 思考区

```
div（父级，cls=''）
├─ div（空）
├─ div.thinking-container        ← 「思考了 3.50s」+ 数字角标
│   └─ div > button「思考了...」  ← 展开/收起 toggle
│       button[1] 是图标按钮（耳机/播放），不要点错！
├─ div.reasoning                 ← **思考内容**（折叠时不在 DOM 里！）
│   「聊聊量子退相干...」
│   「搜索 "量子退相干 原理 解释"」
│   「搜索到15条结果。...」
│   「完成」
├─ div.relative                  ← 答案正文（不要抓进 thinking）
```

**两个坑**：
1. `div.reasoning` **折叠时根本不在 DOM 里**（`count()==0`），必须先点 toggle 才出现。
2. `thinking-container` 下有**两个 button**，第二个是图标按钮。用
   `button:has-text("思考了")` 精确选中第一个。

最终选择器（`tutor_platforms_data.json`）：
```json
"thinking_selector": "div.reasoning",
"thinking_toggle_selector": "[class*=\"thinking-container\" i] button:has-text(\"思考了\")"
```

driver 的 `get_thinking()` 相应改成：**先点 toggle（内容不在 DOM 时），再找内容容器**。

### 引用来源

```
div.search-origin-list-box       ← 来源面板容器
└─ div.search-origin-box × 16~20  ← 每条来源卡片
    └─ div[class*="contentContainer"] ← **标题**（如「Quantum Decoherence Explained」）
```

- 点右上角「来源」标签才展开面板（`sources_trigger_selector = 'text=来源'`）
- 每条**只有标题**（截图也只有标题 + 域名图标），**没有 snippet / date**
- 部分条目有真实 URL（`href`，如 bilibili），大部分没有
- 所以 `retrieved_tokens` 只能按标题估算（每条 ~5 token），
  比 mock 里「标题+摘要」的估算小得多——这是秘塔的真实形态

最终选择器：
```json
"sources_item_selector": ".search-origin-box",
"sources_trigger_selector": "text=来源",
"source_fields": {"title": "[class*=\"contentContainer\" i]"}
```

## 对记账的影响

| 字段 | 配 selector 前 | 配之后（实测） |
|---|---|---|
| thinking_tokens | 0 | 43 |
| retrieved_tokens | 0 | 101 |
| sources_count | 0 | 20 |

此前秘塔的账**系统性偏低**（思考/检索都没算）。现在对齐了 OpenAI 口径：
- 思考区 → `tokens_out`（reasoning_tokens）
- 来源标题 → `tokens_in` 的检索注入部分（retrieved_tokens）

## 遗留

- 秘塔来源没有摘要/日期，只有标题 → retrieved 估算偏保守。
  这是平台真实形态，不是 bug。
- `generating_selector` 仍为空（秘塔没有明确的「生成中」标志），
  靠 `fallback_stable_rounds=4`（8s 不变即完成）兜底。长思考模式已删，不再误判。
