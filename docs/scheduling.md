# 调度策略（per-platform 锁 + 冷却 + 硬绑定）

> 2026-12-04 重写：平台不再由服务端调度，**握手时下游选定并绑定**。
> 见 [architecture-token-binding.md](architecture-token-binding.md)。

## 1. 当前原则

| 原则 | 说明 |
|---|---|
| **平台由下游选** | 握手时 `aiweb2mcp_handshake(platform, model)` 选定，**定死**不再换 |
| **同平台串行** | 同一平台同时只有一个请求（风控：平台怕并发/高频异常） |
| **跨平台并发** | 不同平台真并发（metaso 卡住时 deepseek 不用等） |
| **不换平台** | 上游挂了就在冷却期后重试，**不偷偷换一个**——换平台 = 新会话 = 上下文没了 |
| **硬绑定** | 绑定一辈子；重新握手 = 新 token = 新会话 = 上下文重来（显式的） |
| **供应商启停** | 每个平台可启停（停用的不进巡检） |
| **无本地缓存** | 重复提问也真打上游（本地命中 = 上游零消耗 = 凭空记账） |

## 2. 架构

```
下游握手：aiweb2mcp_handshake(platform="metaso", model="简洁")
  │
  ▼
① 校验平台存在 + 模式属于该平台（不合法 → 明确报错，不静默降级）
  │
  ▼
② 落盘绑定：sessions.json { token: {platform, model, cid, url, ...} }
  │  token = 会话身份（一个 token = 一个上游会话）
  ▼
③ 发 token 给下游

下游提问：webchat(prompt, token)
  │
  ▼
④ 查 token 的绑定（平台 + 模式）→ 没绑定 → 明确报错让下游重新握手
  │
  ▼
⑤ 冷却检查 → 冷却中 → 明确提示还剩几秒（不硬闯）
  │
  ▼
⑥ per-platform 锁（async 走 hub.lock，同步走 scheduler.lock）
  │  同平台排队，跨平台并发
  ▼
⑦ 复用会话：有 url → goto；有 cid → resume；都没有 → 新开会话
  │
  ▼
⑧ 提问 → 抓思考区 + 引用来源 → 记账（record_call）
  │
  ▼
⑨ 回写会话（cid/url）+ 清冷却 + 返回
```

## 3. 关键实现细节

### 3.1 per-platform 锁

```python
# async 路径
async with hub.lock(platform):      # asyncio.Lock，per-platform
# 同步路径
with scheduler.lock(platform):      # threading.Lock，per-platform
```

**原全局 `SerialQueue` 已删**：一把全局锁意味着 metaso 卡 5 分钟，
deepseek 的请求也得排队。现在同平台串行、跨平台并发。

### 3.2 会话槽 = token

会话池的键**只有 consumer（token）**，不再是 `consumer + 槽`：

```
token → {platform, model, cid, url, calls, ...}
```

因为「平台 + 模式」是会话的一部分（有些平台会话中途不能切模式），
握手时和 token 一起定死。

**记账 key 同步变成 `consumer:platform:model`** —— 与上游会话一一对应，
所以**不可能跨会话串账**（老设计里 search/research 分槽导致串账，实测串了 1680 token）。

### 3.3 死锁（已修）

老代码 `tasks._run` 拿 `scheduler.queue`，而 `ask_llm` 内部又拿同一把锁 ——
不可重入锁直接死锁，`/api/ask/submit` 这条路从来没跑通。

现在：锁只由 `ask_llm` 拿一层，`_run` 不再套。

### 3.4 冷却

平台错误 → `mark_error(platform)` → 冷却 300s。冷却期内提问会收到明确提示
（剩几秒），**不硬闯、不换平台**。成功后 `commit(platform)` 清冷却。

### 3.5 续接

会话内容存**真实 URL**（不是靠模板反推），续接直接 `goto(url)`。
`cid` 是从 URL 里提取的会话 id，作为 URL 缺失时的备用。

## 4. 状态（持久化）

| 状态 | 文件 | 说明 |
|---|---|---|
| `sessions` | `data/sessions.json` | token → 上游绑定 + 会话（cid/url） |
| `usage` | `data/usage.json` | 累计 token 账 + history（`consumer:platform:model` → 累积 token） |
| `tasks` | `data/tasks.json` | 每轮一条用量日志（10000 条上限） |
| `enabled`/`login` | `data/state.json` | 平台启停 + 登录态 |

## 5. 为什么这样

- **平台由下游选**：服务端「挑一个空闲的」是黑盒，下游不知道在跟谁说话。
  让下游在握手时显式选 → 绑定可见、可预期、可审计。
- **不换平台**：换平台 = 新会话 = 上下文没了。那不叫容灾，叫静默丢上下文。
- **同平台串行、跨平台并发**：风控要求「同账号别并发」，但没要求「所有账号一起排队」。
- **无本地缓存**：本项目只统计「上游 token 实际归属」，
  本地命中意味着上游零消耗，记进账就是造假（见 [token-accounting.md](token-accounting.md)）。

## 6. 实现状态

- [x] per-platform 锁（async: `hub.lock` / 同步: `scheduler.lock`）
- [x] 冷却（`Cooldown`：平台错误冷却）
- [x] 硬绑定（`scheduler` 不选平台；绑定在 `sessions.py`）
- [x] 持久会话池（token → 上游会话，落盘）
- [x] 轮询任务（task_id → 轮询结果）
- [x] 供应商启停 UI
- [x] ~~全局 `SerialQueue`~~ → **已删**（改成 per-platform 锁）
- [x] ~~`WeightedRoundRobin`~~ → **已删**（平台不再轮换）
- [x] ~~`CacheRoute`~~ → **已删**（上游零消耗不能记账）
- [x] ~~`SessionAffinity`~~ → **已删**（与持久会话池重复）
- [x] ~~服务池（search/research）~~ → **已删**（统一 `webchat`）
