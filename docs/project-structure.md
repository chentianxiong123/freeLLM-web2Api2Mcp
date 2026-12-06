# 项目结构详解

> 给后来人（包括未来的自己）的地图：每个模块干什么、数据流怎么走、为什么这么分。

## 全景

```
用户/下游 agent
     │ MCP (http://127.0.0.1:8789/mcp)
     ▼
tutor/mcp.py          工具定义：握手 / webchat / detailed / list
     │
     ▼
tutor/async_ask.py    主编排：锁 → 限速 → 导航 → 提问 → 等待 → 抓账 → 记账
     │       └── tutor/tasks.py（record_call：token 账 + 日志）
     │       └── tutor/sessions.py（会话池：cid/url + 累计账）
     │
     ▼
tutor/async_driver.py 页面交互：发送 / 事件驱动等待 / 抓答案/思考/来源/验证码
     │
     ▼
tutor/hub.py          常驻浏览器：单例 + per-platform 锁 + page 建/重建/屏幕外
     │
     ▼
Playwright → 系统 Chrome（真 profile，data/profiles/chrome）

旁路：ui_server.py (FastAPI 管理台 + /mcp 挂载) → web/ (React)
```

## 模块逐项

### 入口层
- **`server.py`** — MCP 入口（stdio / HTTP）。HTTP 实际也挂在 ui_server 的 `/mcp`。
- **`ui_server.py`** — FastAPI：REST 管理 API（平台/会话/日志/设置）+ 挂载 MCP sub-app + SPA fallback。
- **`tutor/mcp.py`** — 4 个 MCP 工具；instructions 里明确「token 必须复用、不要每次握手」。

### 编排层
- **`async_ask.py`** — MCP 主路径。`ask_llm_async()`：握手 token → 查会话池 →
  per-platform 锁（`hub.lock`）→ 限速 → `goto_session`/`resume`/`new_chat` →
  登录检查 → set_model → send → `wait_answer` → 抓思考/来源 → record_call → 回写会话。
  失败：冷却 + 通知 + page 标记不健康 + 记错误证据 → 抛错。
- **`ask.py`** — 同步路径（`/api/ask`、后台任务）。同逻辑、同步 API，浏览器常驻不关。
- **`config.py`** — Provider dataclass + 全局设置（settings.json：浏览器/模式/间隔/超时/无头）。
  平台模式的增删和重命名也在这里（只改 list/default/meta，selector 是驱动配置不开放）。

### 驱动层
- **`async_driver.py`** / **`driver.py`** — 同样的接口、async/sync 两份。职责：
  - DOM 交互：`new_chat` / `send` / `resume` / `goto_session` / `pick_input` / `_human_click`
  - 完成检测：`wait_answer` — 浏览器内 **MutationObserver + Promise + debounce**，
    Python 一次 `evaluate` 自动 await；以最后消息节点为准（多轮续接关键）；
    验证码同链路检测（headless 抛错 / 有头通知一次 + 等人工）
  - 数据抓取：`_messages_text` / `_answer_text` / `get_thinking` / `get_sources`
    —— 没配 selector 返回空（平台没这能力），**配了抓不到抛 SelectorError**
- **`drivers.py`** — 注册表；未注册返回默认 AsyncWebDriver。目前 7 家共用同一实现，
  差异全在配置（这是有意的：新增平台不用改主流程）。

### 浏览器层
- **`hub.py`** — BrowserHub 单例：一个 Chrome、每平台一个 page、窗口一次性移到屏幕外
  （CDP left=99999，bring_to_front 不会拉回）。`mark_unhealthy` 失败后重建 page。
- **`browser.py`** — 同步 BrowserSession、STEALTH 注入（`webdriver`/chrome/plugins/languages）、
  BROWSER_ARGS、系统通知、窗口隐藏 helper。
- **`login_worker.py` / `cookies.py` / `lock.py`** — 登录弹窗进程、Cookie 导入导出、flock 互斥。

### 数据层
- **`sessions.py`** — 持久会话池：`consumer(token)` → `{platform, model, cid, url, title,
  rounds, tokens_*, ...}`。一个 token 一个上游会话，绑定握手时定死，落盘 `data/sessions.json`。
- **`tasks.py`** — token 账：`record_call` 算 cached/new_input/retrieved/thinking/answer，
  写 `data/usage.json`（总账 + by_platform + history key=consumer:platform:model）和
  `data/tasks.json`（每轮一条日志，含 error/url 失败证据）。系数高估（汉字 1:1、其余 2:1）。
- **`scheduler.py`** — per-platform 锁（同平台串行、跨平台并发）+ 冷却（失败后 300s 不选）。
- **`sysapi.py`** — 桌面通知（验证码/失败）。

### 前端（web/）
React + Vite + Tailwind + shadcn/ui。App 四个 tab：总览（平台卡）、会话池（只读 + 单会话删除）、
任务日志（倒序/过滤/分页）、设置。详情弹窗编辑平台模式；登录态弹窗细颗粒度管理。

### 测试（tests/）
- `test_*.py` — 46 个单元测试（pytest 默认跑）
- `mock_llm_site.py` — 本地 mock 站（8899）：仿 DeepSeek 界面 + 思考区 + 来源抽屉 +
  多轮消息累积（多 markdown-body 节点）+ 验证码变体 + 延迟变体
- `mock_mcp_e2e.py` — 全链路 14 步（握手→多轮→续接→记账→不串账）
- `mock_concurrency_e2e.py` — 并发 11 项（同平台串行/跨平台并发/故障恢复/删除）

## 数据流：一次 webchat

```
mcp.webchat(prompt, token)
 → sessions.binding(token) → (platform, model)
 → 冷却检查
 → ask_llm_async(platform, prompt, consumer=token, model, timeout=get_timeout())
   → hub.lock(platform) → rate_limit → ensure_page（不健康则重建）
   → 导航（续接走存 cid/url）→ check_logged_in
   → set_model → send（拟人点击/快速模式）
   → wait_answer（Observer+Promise，密码；验证码事件）
   → get_thinking / get_sources（配了才抓，抓不到抛错）
   → tasks.record_call（记账 + 日志）
   → sessions.bind（cid/url/title/rounds/tokens_*）
 → 返回 answer（webchat_detailed 额外返回 thinking/sources）
```

## 设计不变量（别破坏）

1. 一个 token 只绑一个 (平台, 模式) 定死；重新握手 = 新会话
2. 记账 key = `consumer:platform:model`，与上游会话一一对应（不串账）
3. cached = 历史前缀，new_input = 提示词+检索，tokens_out = 答案+思考
4. 每轮都真打上游；**没有本地缓存、没有静默兜底**
5. 同平台串行、跨平台并发；窗口常驻屏幕外不切来切去
6. 账是历史事实：删会话不删账

## 文档地图

| 主题 | 文件 |
|---|---|
| 握手绑定与不变量 | docs/architecture-token-binding.md |
| token 估算口径与高估系数 | docs/token-accounting.md |
| 引用来源抓取 | docs/answer-citations.md |
| 事件驱动等待 | docs/event-driven-wait.md |
| 验证码事件 | docs/captcha-event.md |
| 并发与锁 | docs/concurrency.md |
| 指纹/反检测调研 | docs/browser-stealth.md |
| 健壮性调研 | docs/robustness-research.md |
| 秘塔 DOM 实测 | docs/metaso-probe.md |
| 调度策略 | docs/scheduling.md |
| 驱动抽象 | docs/driver-abstraction.md |
| 其他调研/实验 | docs/ref-cliproxyapi-routing.md / search-360-bing.md / fingerprint-browsers.md |
