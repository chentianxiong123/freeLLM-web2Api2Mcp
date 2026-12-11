# AIweb2mcp

> 把网页版大模型接成 MCP 工具：**web 大模型主导写代码，本地小模型当执行者**（经 skill 激活式支配循环）。

## 为什么存在（项目定位）

网页版 LLM（豆包 / DeepSeek / Kimi / 通义 / 智谱 / 元宝 / 秘塔 / 商汤）不提供 API，
但 agent 需要它们的能力。本项目用**你自己的登录态 + 真浏览器**，把网页对话能力
暴露成标准 MCP 工具。

这不是绕过付费、不是盗号、不是攻击——是**把 GUI 接口化**：
用本来就有权访问的会话，让 agent 也能用。工具链在历史上一直这么演进
（网站 → API → agent 接口）；等厂商自己开放 agent 接口那天，这层自然退场。

**两个用法**：
1. **web 问答**：`webchat` 让 agent 问网页大模型（外援老师，只答不做）。
2. **web 主导写代码**（`skills/web-led-coding/`）：**大模型主导、小模型执行**——
   web 大模型思考策划、只输出代码；本地小模型当"手"（读文件→喂内容→收代码→写回→跑测试）。
   激活式 skill，任务开始注入角色、完成释放，**不绑死**。

**关键红线**（web 主导模式）：web 大模型**只输出代码**，绝不输出工具调用格式
（`[CALL]`/`{tool:...}`——平台会当注入特征封号）；第一轮只发业务背景（会话标题=首条提问，
发 skill 全文会污染标题、破坏续接）。详见 `skills/web-led-coding/`。

**用量统计在归档时做，不在运行时**：运行时每轮记 token 是不必要的开销和暴露面；
改为**归档落盘时**从抓回的会话估算 token（对齐 OpenAI usage 语义）。
运行时零记账，统计挪到事后。

> 时代背景：2026 年反检测/Agent 浏览器成为热点（browser-use 12 万 stars，
> stealth 类项目 3.5× 增长）。今天的灰色地带正在变成明天的标准层。

## 版本状态

| 版本 | 形态 | 状态 |
|---|---|---|
| v1 | DeepSeek/Qwen 网页端 → OpenAI API 代理 | 🪦 归档（见 LEGACY.md） |
| v2 | 同一项目改为 MCP Server | 🪦 归档 |
| **v3（当前，tag v9）** | 原创核心 + 管理台 + MCP 工具 + 归档 schema v1 | 🟢 主线 |

## 核心能力

- **MCP 工具（6 个）**：`list_web_llms` / `aiweb2mcp_handshake` / `webchat` / `webchat_detailed`
  / `aiweb2mcp_unbind` / `aiweb2mcp_list_tokens`
- **握手定死上游**：一个 token = 一个 (平台, 模式) = 一个持久会话，终身复用
- **模型/选型由控制台配，MCP 只选供应商**：`list_web_llms` 只返回平台；模型/选型的
  `list`/`default`/`maintained` 在控制台配（禁用项 = 未维护，选中会报错，不静默跑偏）
- **归档 schema v1（冻结）**：每会话一个 JSON + `state.json` 增量去重；`iter_sessions`
  流式契约（秘塔 API 路线 / 商汤 DOM 路线），平台适配器对外模拟标准契约
- **web 主导写代码 skill**：`skills/web-led-coding/`（大模型主导、小模型执行、激活式）
- **结构化返回**：`webchat_detailed` → `{answer, conversation_id, platform, model}`
  （思考区/来源抓取在**归档层**，主功能不混入正文）
- **健壮性**：配错 selector / 掉登录 / 验证码 → 明确抛错（错误码契约，不静默兜底）；
  `SESSION_LOST` 自动解绑；平台冷却；事件驱动等待（少猜时间）
- **反指纹**：真 profile + 系统 Chrome + 真桌面（不下载浏览器）；
  窗口常驻屏幕外、不打断用户；跨平台输入全局锁（并发不打架）

## 技术栈

Python 3.10+ · Playwright（复用本机 Chrome/Edge）· FastAPI · mcp SDK · React/Vite 管理台。

核心层 `core/` 原创（MIT），`tutor_platforms_data.json` 是实测回填的选择器数据
（功能性事实，来源见 LICENSE）。

## 目录

```
core/                 原创核心层
├── config.py          平台配置 + 全局设置（Provider：models/options 契约）
├── browser.py         系统浏览器 + 反指纹 + profile 锁
├── driver.py          共享常量 + 异常类（同步 WebDriver 已删，主流程全走 async）
├── async_driver.py    async driver（事件驱动等待 + 验证码事件 + 全局输入锁）
├── async_ask.py       调用编排（MCP 主路径；模型/选项只在新建会话设）
├── ask.py             配置管理（list_llms / set_enabled；同步问答已退役）
├── hub.py             常驻浏览器 Hub（单例、per-platform 锁、page 恢复）
├── sessions.py        持久会话池（token → 上游会话绑定，无 token 账）
├── scheduler.py       per-platform 锁 + 冷却
├── tasks.py           任务日志
├── archive.py         归档（BaseAdapter + iter_sessions 流式 + 每会话 JSON）
├── mcp.py             MCP 工具定义（6 个）
├── login*.py / cookies.py  登录与登录态
├── sysapi.py / lock.py     系统通知 / 文件锁
ui_server.py           FastAPI 管理台 + /mcp 挂载
server.py              MCP 入口（stdio / HTTP）
skills/web-led-coding/   web 主导写代码 skill（SKILL.md + web-prompt.md，激活式）
web/                   React 管理台
tests/                 单元测试 + mock 网站 + e2e（不打真上游）
docs/                  设计决策与调研（见下）
tutor_platforms_data.json  平台选择器数据
```

**文档索引**：[架构与绑定](docs/architecture-token-binding.md) ·
[归档 schema（冻结）](docs/archive-schema.md) · [平台模型范式](docs/platform-models-paradigm.md) ·
[商汤 DOM 归档](docs/sensetime-dom-archive.md) ·
[token 口径](docs/token-accounting.md) · [事件驱动等待](docs/event-driven-wait.md) ·
[验证码](docs/captcha-event.md) · [并发](docs/concurrency.md) ·
[指纹与反检测](docs/browser-stealth.md) · [驱动抽象](docs/driver-abstraction.md) ·
[健壮性调研](docs/robustness-research.md)

## 部署

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cd web && pnpm install && pnpm build && cd ..
./venv/bin/python ui_server.py --port 8789     # Web 管理台 http://127.0.0.1:8789
                                               # MCP 端点 http://127.0.0.1:8789/mcp
./venv/bin/python server.py                    # 或 MCP stdio
```

控制面板可调：浏览器类型、persistent/cdp、CDP 地址、提问间隔、**超时**、
无头模式、平台启停、模型/选型配置（default / maintained，未勾选=禁用项）、登录态。

> ⚠️ **不建议 Docker 部署**：容器里 Xvfb 无真 GPU（WebGL=SwiftShader 暴露自动化指纹）、
> 登录窗口看不见要额外 VNC/X11 转发、通知发不出来。仓库里的
> `Dockerfile` / `docker-compose.yml` 只是标准项目形态的草稿，保留不使用。
> 详见 [Docker 硬伤说明](docs/docker-caveats.md)。
>
> 多端适配（Windows/macOS/Linux，代码适配但未实机测）见 [平台适配清单](docs/platform-support.md)。

## MCP 接入（三步）

1. `list_web_llms()` —— 看有哪些**已启用**上游（只供应商，不暴露模型/选型清单）
2. `aiweb2mcp_handshake(platform="metaso")` —— 选定上游，拿 token
   （模型/选型用控制台配的默认，**不用 AI 指定**）
3. `webchat(prompt="...", token="<上一步的token>")` —— 提问；**整个对话复用同一个 token**
   （重新握手 = 新会话 = 上下文重来）

需要结构化返回时用 `webchat_detailed`（`{answer, conversation_id, platform, model}`）。

## web 主导写代码（skill）

看 `skills/web-led-coding/`。核心：**web 大模型主导、本地小模型执行**，激活式（不绑死）。
- 两轮节奏：**第一轮只发业务背景**（会话标题=首条提问，必须干净）→ **第二轮起**才发主导者 skill 词
- 红线：web 只输出代码（无工具格式）；小模型写回的对象=本轮读的文件；测试真跑

## 测试

```bash
./venv/bin/python -m pytest -q                       # 单元测试（默认排除 mock/browser）
./venv/bin/python -u tests/mock_mcp_e2e.py           # 本地 mock 全链路（不打真上游）
./venv/bin/python -u tests/mock_concurrency_e2e.py   # 并发/锁/故障恢复
```

mock 网站模拟多轮对话、思考区、来源抽屉、验证码变体——专门复现过真秘塔暴露的 bug。
真秘塔实测：2 会话 × 3 轮全绿、10 轮长会话全绿。商汤实测：DOM 归档 + 续接 + 并发。

## 主体性：本机 vs 网页

本项目**主体是本机 agent**（pi/Claude Code），网页大模型是**被请教的"外援"**。
与 [Web MCP Coder](https://github.com/evepupil/web-mcp-coder)（网页为主体、本地当手脚）对照：

| | 本项目 | Web MCP Coder |
|---|---|---|
| 主体 | 本机模型（pi） | 网页模型（Gemini） |
| 网页大模型 | 外援（被请教） | 主力（派活给本地） |

`skills/web-led-coding/` 是往"网页为主体"方向**探一步**（web 大模型主导、只出代码，
小模型当手脚）——但守住红线（web 只出代码、无工具格式），不重蹈 v1 覆辙
（逆向 API 脆 + 无沙箱 + 耦合中间层）。

## 版本历史

详见 `git log`（tag v3 → v9）。设计决策沉淀在 `docs/`，每个"为什么"都有记录。
