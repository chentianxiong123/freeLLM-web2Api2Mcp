# 商汤 DOM 归档（SenseTime）

商汤 API 双向加密（`__data__` AES），无法走 API 路线 → **归档走 DOM**（读浏览器已
渲染/解密的内容）。本文记录商汤 DOM 归档的实现、定位机制，以及**续接能力的边界**。

> 秘塔走 API（明文 `fetch`），本文只讲商汤。秘塔见 docs/metaso-archive-api.md。

## 1. 为什么走 DOM

| | 请求 | 响应 | 结论 |
|---|---|---|---|
| 商汤 API | `{"__data__":"..."}` 加密 | `{"__data__":"..."}` 加密 | 逆向 CryptoJS 密钥/算法，脆，改版即崩 |
| 商汤 DOM | — | 浏览器已解密渲染 | 读渲染结果，链路本就 DOM 驱动，一致 |

**不深挖来源（sources）**：正文 `[[n]]` 引用 + thinking 里搜索 action 同轮次可对上，
下游自关联。商汤 DOM 暂只抓正文 + user 提问，sources 占位空。

## 2. 三个关键 DOM 事实（CDP 实测 2026-12-10）

| 需求 | DOM 拿法 | 实测 |
|---|---|---|
| 会话列表 | `.chat-history-item` 虚拟滚动，读 `[class*="chat-history-item-content"]` 文本 | 侧边栏默认收起，`button[aria-label="展开侧边栏"]` 展开 |
| **会话 id** | 点击某条触发的 `GET /api/richmodal/v1.0.2/session/info?session_id={uuid}`（**URL 明文**） | 商汤 URL 本身不带会话号（SPA），id 只在 API 参数 |
| 会话内容 | `content_msg-container`（有 `MarkdownText` = assistant，无 = user）；user 另用 `[class*="PopUser_question-text"]` | 角色区分靠 Markdown 有无，不靠 class 猜 |
| 生成中信号 | `[class*="Stop_container"]` / `Stop_mask` / `Stop_right` | 生成中 `visible`，生成完 `hidden` → 事件驱动判断完成 |

## 3. 适配器（core/archive.py 内联 `SenseTimeAdapter`）

对外模拟标准契约（`list_sessions` + `fetch_session`，默认 `iter_sessions` 组合），
主循环不感知"它是 DOM 路线"。内部：

- `list_sessions`：侧边栏虚拟滚动（滚轮 + JS 最深可滚容器 + 稳定轮终止），
  收集去重后的 `{id, title}`。id 用 **title 哈希**兜底（商汤无持久 id，title 是唯一稳定键）。
- `fetch_session`：按 title 定位侧边栏项 → 点击（拦截 `session/info` 拿 uuid）→
  **事件驱动等 Stop 消失**（生成完）→ 读 `content_msg-container` / `PopUser_question-text`。

## 4. 续接能力（重要边界）

**商汤任意 session 都能续接**——只要它还在侧边栏。机制：

- URL 无 session id → 靠**侧边栏标题**定位（`title` 哈希作稳定键）
- `list_sessions` 滚动收集所有标题 → `fetch_session` 按标题找历史项点开续接
- 多轮对话在**同一会话**里（不是每次新建），实测 user×N / assistant×N 全对上

### 边界（不要误以为能无限续接）

1. **侧边栏是虚拟滚动 + 有长度上限**：会话太多时，太老的会被滚出/折叠/分页，
   那时那条就续接不到（要先滚到它，或商汤前端可能根本不再加载它）。
   实测 3 条全在侧边栏时 3/3 续接成功。
2. **没开深度思考/联网的会话**：`thinking` / `sources` 是**空**（DOM 里没有，
   不是没抓到）。只有开了开关的那条会话才有。
3. **title 重复**：两条会话标题完全相同 → title 哈希相同 → 无法区分。
   商汤会话标题由首句生成，重复概率低但存在；重复时只能靠侧边栏顺序 + 时间戳消歧
   （当前未做，遇了再补）。

> 对比秘塔：API 路线，任意 session 直接 `fetch /api/session/{id}`，不依赖侧边栏，
> 更稳、可续接任意历史（不受侧边栏长度限制）。

## 5. 与问答共用

商汤问答（`core/async_driver.py`）也是 DOM 路线，复用同一套 selector：
- `generating_selector`（Stop 按钮）：问答"等回答完" + 归档"点会话后等生成完"，
  同一事件驱动范式（见 docs/event-driven-wait.md）。
- `message_list_selector` / `answer_selector`（MarkdownTextV2）：问答抓正文用。

归档（`SenseTimeAdapter`）与问答（`AsyncDriver`）读的是**同一个 DOM**，
只是入口不同：问答是"提问→等 Stop→抓"，归档是"点历史项→等 Stop→抓"。
