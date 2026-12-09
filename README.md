# AIaiweb2mcp

> 把网页版大模型接成 MCP 工具，**归档时如实统计上游 token 消耗**。

## 为什么存在（项目定位）

网页版 LLM（豆包 / DeepSeek / Kimi / 通义 / 智谱 / 元宝 / 秘塔）不提供 API，
但 agent 需要它们的能力。本项目用**你自己的登录态 + 真浏览器**，把网页对话能力
暴露成标准 MCP 工具。

这不是绕过付费、不是盗号、不是攻击——是**把 GUI 接口化**：
用本来就有权访问的会话，让 agent 也能用。工具链在历史上一直这么演进
（网站 → API → agent 接口）；等厂商自己开放 agent 接口那天，这层自然退场。

**根目标是把 GUI 接口化**：用本来就有权访问的会话，让 agent 也能用。
工具链在历史上一直这么演进（网站 → API → agent 接口）；等厂商自己开放
agent 接口那天，这层自然退场。

**用量统计在归档时做，不在运行时**：运行时每轮记 token 是不必要的开销和暴露面；
改为**归档落盘时**从抓回的会话估算 token（按平台分项 + 总账，对齐 OpenAI usage 语义）。
运行时零记账，统计挪到事后。

> 时代背景：2026 年反检测/Agent 浏览器成为热点（browser-use 12 万 stars，
> stealth 类项目 3.5× 增长）。今天的灰色地带正在变成明天的标准层。

## 版本状态

| 版本 | 形态 | 状态 |
|---|---|---|
| v1 | DeepSeek/Qwen 网页端 → OpenAI API 代理 | 🪦 归档（见 LEGACY.md） |
| v2 | 同一项目改为 MCP Server | 🪦 归档 |
| **v3（当前，tag v9）** | 原创 AIaiweb2mcp 核心 + 管理台 + MCP 工具 + 归档时用量统计 | 🟢 主线 |

## 核心能力

- **MCP 工具（4 个）**：`list_web_llms` / `aiweb2mcp_handshake` / `webchat` / `webchat_detailed`
- **握手定死上游**：一个 token = 一个 (平台, 模式) = 一个持久会话，终身复用
- **归档时用量统计**：OpenAI 口径（new_input / answer + thinking），高估系数，
  归档落盘时按平台累加；**运行时零记账**（降低开销与暴露面）
- **结构化返回**：思考区 + 引用来源（`{url,title,snippet,date}`）不进正文、可核验
- **健壮性**：配错 selector / 掉登录 / 验证码 → 明确抛错（不静默兜底）；
  失败后自动重建 page；平台冷却
- **反指纹**：真 profile + 系统 Chrome + 真桌面（不下载浏览器）；
  窗口常驻屏幕外、不打断用户

## 技术栈

Python 3.10+ · Playwright（复用本机 Chrome/Edge）· FastAPI · mcp SDK · React/Vite 管理台。

核心层 `core/` 原创（MIT），`tutor_platforms_data.json` 是实测回填的选择器数据
（功能性事实，来源见 LICENSE）。

## 目录

```
core/                 原创核心层
├── config.py          平台配置 + 全局设置（浏览器/模式/间隔/超时）
├── browser.py         系统浏览器 + 反指纹 + profile 锁 + 窗口隐藏
├── driver.py          同步 driver（选择器/抓答案/思考区/来源）
├── async_driver.py    async driver（事件驱动等待 + 验证码事件）
├── ask.py / async_ask.py  调用编排（同步=MCP后台 / async=MCP主路径）
├── hub.py             常驻浏览器 Hub（单例、per-platform 锁、page 恢复）
├── sessions.py        持久会话池（token → 上游会话绑定，无 token 账）
├── scheduler.py       per-platform 锁 + 冷却
├── tasks.py           任务日志（运维事实，无 token；用量统计迁到 archive.py）
├── mcp.py             MCP 工具定义
├── login*.py / cookies.py  登录与登录态
├── sysapi.py / lock.py     系统通知 / 文件锁
ui_server.py           FastAPI 管理台 + /mcp 挂载
server.py              MCP 入口（stdio / HTTP）
web/                   React 管理台
tests/                 单元测试 + mock 网站 + e2e（不打真上游）
docs/                  设计决策与调研（见下）
tutor_platforms_data.json  平台选择器数据
```

**文档索引**：[架构与绑定](docs/architecture-token-binding.md) ·
[token 口径](docs/token-accounting.md) · [来源抓取](docs/answer-citations.md) ·
[事件驱动等待](docs/event-driven-wait.md) · [验证码](docs/captcha-event.md) ·
[并发](docs/concurrency.md) · [指纹与反检测](docs/browser-stealth.md) ·
[健壮性调研](docs/robustness-research.md) · [秘塔实测](docs/metaso-probe.md) ·
[项目结构详解](docs/project-structure.md)

## 部署

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cd web && pnpm install && pnpm build && cd ..
./venv/bin/python ui_server.py --port 8789     # Web 管理台 http://127.0.0.1:8789
                                               # MCP 端点 http://127.0.0.1:8789/mcp
./venv/bin/python server.py                    # 或 MCP stdio
```

控制面板可调：浏览器类型、persistent/cdp、CDP 地址、提问间隔、**超时（默认 180s）**、
无头模式、平台启停、模式列表、登录态。

> ⚠️ **不建议 Docker 部署**：容器里 Xvfb 无真 GPU（WebGL=SwiftShader 暴露自动化指纹）、
> 登录窗口看不见要额外 VNC/X11 转发、通知发不出来。仓库里的
> `Dockerfile` / `docker-compose.yml` 只是标准项目形态的草稿，保留不使用。
> 详见 [Docker 硬伤说明](docs/docker-caveats.md)。
>
> 多端适配（Windows/macOS/Linux，代码适配但未实机测）见 [平台适配清单](docs/platform-support.md)。

## MCP 接入（三步）

1. `list_web_llms()` —— 看有哪些**已启用**上游
2. `aiweb2mcp_handshake(platform="metaso", model="简洁")` —— 选定上游，拿 token
3. `webchat(prompt="...", token="<上一步的token>")` —— 提问；**整个对话复用同一个 token**
   （重新握手 = 新会话 = 上下文重来）

需要答案 + 出处时用 `webchat_detailed`（JSON：answer / thinking / sources / 用量）。

## 测试

```bash
./venv/bin/python -m pytest -q                       # 单元测试（默认排除 mock/browser）
./venv/bin/python -u tests/mock_mcp_e2e.py           # 本地 mock 全链路（不打真上游）
./venv/bin/python -u tests/mock_concurrency_e2e.py   # 并发/锁/故障恢复
```

mock 网站模拟多轮对话（多答案节点）、思考区、来源抽屉、验证码变体——
专门复现过真秘塔暴露的 bug。真秘塔实测：2 会话 × 3 轮全绿、10 轮长会话全绿。

## 第一版的优势与为何转型

第一版（v1，2026-06）不是简单的 API 代理——它是一个**双向 Agent 系统**：网页大模型
（DeepSeek/Qwen，逆向网页 API 接入）作为**大脑**，直接在本机执行工具（读文件、跑命令、
改代码），并与 Claude Code 的 React 循环做完整双向对接。`tool_format` / `tool_buffer` /
`approval` / `gateway` 那一整套，就是在把网页模型的输出翻译成 tool_calls、把本地执行
结果回灌、并拦住它乱来。**本质是「网页模型为主体，本地环境为傀儡」**。

这条路最终放弃，三个硬伤：

1. **逆向 API 太脆**：靠 PoW 求解 + curl_cffi 模拟 Chrome 指纹 + 逆向协议，厂商一改版
   就全崩。当「偶发问答」还能忍，当 Agent 大脑要的是**高频、长循环、稳定的 tool call**，
   网页协议根本不保证。
2. **网页模型当大脑不稳**：tool call 格式飘、函数名会幻觉。让它**直接改本地代码 / 跑命令**，
   风险面太大——一个格式错就是误删、误执行。
3. **中间层不可移植**：为对接 Claude Code 的 React 循环，写了「极度耦合、可移植性差」的
   中间层，是全部工作量所在，换个客户端几乎重写。

于是 v3 转型：**主体反转**。本机 coding agent（Claude Code / Cursor）成为稳定可靠的主脑，
网页大模型退居为**被请教的「外援老师」**——只答不执行，本机不再被它直接操控。代价是
放弃了「网页模型自主编码」的能力，换来稳定性、安全边界、以及把网页能力接成标准 MCP
工具的可复用性。

## 与 Web MCP Coder 的对照：主体性之差

[Web MCP Coder](https://github.com/evepupil/web-mcp-coder) 值得单独一说，因为它**保留了
本第一版（v1）的核心要义，同时吸收了 v2 的形式优点**：

- 保留 v1 要义：**网页模型为主体**，直接读写本机项目代码、跑命令——就是 v1 那套
  「网页模型当大脑」。
- 吸收 v2 优点：用**标准 MCP**（而非 v1 那种为 Claude Code 定制的耦合中间层）+ 真浏览器
  持久化登录态（而非 v1 的逆向 API）+ OAuth / 权限沙箱。

**根本分歧在「谁是主体」**：

| | 本项目（v2/v3） | Web MCP Coder |
|---|---|---|
| 主体 | **本机模型**（Claude Code / Cursor） | **网页模型**（Gemini） |
| 傀儡 | 网页模型（被请教，只答不做） | 本机模型 + 本地环境（被网页模型派活） |
| 比喻 | 本地主力，卡住了去**请教**外援 | 外援主力，**本地只是它的手脚** |

它验证了一条 v1 没走通的路：**只要把「执行工具」这层做稳（真浏览器 + 权限沙箱 + 自动放行），
网页模型当主体是可以成立的**。这对我是个提醒——v1 的失败未必是「网页模型当主体」这个
方向错了，可能是**当年逆向 API + 无沙箱 + 耦合中间层**的实现拖累了它。等网页端 agent
接口成熟、或浏览器自动化足够稳，「网页模型为主体」或许能重拾。

这个主体性选择没有对错，是权衡：**本机为主体**换来稳定安全但依赖本机模型能力；
**网页为主体**换来白嫖高额度但把安全/稳定的担子全压在沙箱上。当前我押前者，
但盯着后者的进展。

## 版本历史

详见 `git log`（tag v3 → v9）。设计决策沉淀在 `docs/`，每个"为什么"都有记录。
