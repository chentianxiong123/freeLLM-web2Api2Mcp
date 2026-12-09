> ⚠️⚠️ **已废弃 · 仅存档**：本方案（种子+工作副本+软链）已于 2026-12-09 **彻底删除**，
> 现行为**单一 profile 目录**（`core/config.py::profile_dir`），Chrome 直接读写登录态。
> 本文机制描述**全部不再适用**，仅作历史存档收在 `docs/old/`，**勿照此实现**。

# Profile 架构决策：种子 + 工作副本（反向软链）

> 2026-12-06 | 决策：弃用「垃圾软链出去」，改用「只留要的、用完就删」
> 2026-12-09 | **缓存软链彻底废弃**（见第 9 节）：只保留登录态软链，缓存改正常存
> 状态：**已实现**

## 1. 为什么换

之前方案（垃圾软链出去）：种子 = 工作目录，把 Cache/Code Cache/GPUCache/Service Worker 等几十项垃圾 symlink 到 `profile_junk/`。

**问题**：
- 垃圾清单枚举不完——实测真 Edge 膨胀大头是 Service Worker 218M / IndexedDB 74M / load_statistics.db 62M / Extensions 46M，**全都没在清单里**
- 清单越长越容易漏、越要考虑 Chrome 会不会替换链接、悬空自愈、跨平台

用户指出反向思考更对：**只留要的**（登录态三件套），不枚举垃圾。

## 2. 新架构

```
data/profiles/chrome/          ← 种子（纯仓库，永远不被 Chrome 直接打开）
├── Default/Cookies            ← 真实文件，登录态主体
├── Default/Local Storage/     ← 真实文件
├── Default/IndexedDB/         ← 真实文件
└── Preferences / Local State 等必要配置

data/profiles/chrome_work/     ← 工作副本（每次启动从种子复制，Chrome 在这里跑）
├── Default/Cookies            → symlink 指向种子（Chrome 写这里 = 直接写种子）
├── Default/Local Storage/     → symlink 指向种子
├── Default/IndexedDB/         → symlink 指向种子
├── Service Worker/            ← 真实目录，随工作副本用完就删
├── Extensions/                ← 真实目录，同上
└── Cache/ Code Cache/ ...     ← 真实目录，同上（不用再软链垃圾！）
```

**流程**：
1. 启动前 `prepare()`：种子 → 复制成工作副本 → 三件套替换为 symlink 回种子
2. Chrome 打开工作副本：所有写入落在工作副本，唯独登录态通过 symlink 直接写种子（实时、无回写）
3. 关窗/服务停止 `discard()`：整个删工作副本
4. 下次启动重复 1——种子永远干净，只有 9MB

## 3. 两个方案对比

| | 旧（垃圾链出） | 新（工作副本+登录态链回） |
|---|---|---|
| 软链数量 | 30 项 | 3 项 |
| 漏项风险 | 高（已漏 Service Worker 等 3 个最大头） | 低（登录态固定三样） |
| 种子被 Chrome 打开 | 是 | 否 |
| 垃圾清理 | symlink + 手动清 junk | 删工作副本，全自动 |
| 登录态实时性 | 直接写种子 | symlink 写种子，等价 |
| 脚本步骤 | 少（1 步幂等） | 多（复制+链+删，需封装成函数） |

结论：**新方案更好**。旧方案是"枚举所有垃圾"，新方案是"枚举所有珍宝"——珍宝就三样，不会随时间变多。

## 4. 风险点与对策

1. **SQLite journal**：Cookies 是 SQLite 库，Chrome 写时可能生成 `Cookies-journal` / `Cookies-wal`。若只链 `Cookies` 文件，journal 留在工作副本，删副本时未合并数据可能丢。
   → 对策：把 `Cookies-journal` / `Cookies-wal` 也软链回种子；实现前本地验证 Chrome 写入模式。
2. **并发锁**：工作副本和种子不能同时被两个浏览器打开。锁路径必须固定（基于种子路径），不能随工作副本变化。
3. **脚本执行依赖**：流程步骤多，必须封装成 `prepare()` / `discard()` 两个入口，调用方不自己拼步骤。

## 5. 验收标准

- 种子在任何时候都只有登录态 + 必要配置（~9MB），不含 Service Worker/Cache/Extensions
- 浏览器运行期修改 cookie（重新登录/站点刷新 token）后，种子里的 Cookies 立刻更新
- 工作副本删掉后下次启动能重建，登录态不丢
- 前后端回归绿：pytest / build / 主 e2e
- 服务 api 200，手动「检测」按钮仍能起浏览器测一次登录态

## 6. 跨平台抽象（已实现：Windows / macOS / Linux）

平台差异收在 `core/platform.py`，调用方（`browser.py` / `hub.py` / `login_worker.py` / `ui_server.py`）
完全不判断平台，只用抽象接口：

| 差异点 | 抽象 | Linux 实现 | macOS 实现 | Windows 实现 |
|---|---|---|---|
| 文件锁 | `ProfileLock(path, timeout)` | `fcntl.flock` | `fcntl.flock`（Darwin 原生） | `msvcrt.locking`；无 msvcrt 时退化为**同 path 共享的进程内锁**（实测修复了"每实例新建锁不互斥"的 bug） |
| profile 策略 | `prepare_work()` / `discard_work()` | 种子+工作副本+软链（本文档主体） | **完全不管 profile**：直接用种子目录，不建副本/不建软链/不删；Chrome 自己管，膨胀就膨胀（用户要求降级） |
| 桌面通知 | `_notify()` | `notify-send` | `osascript` 通知中心 | PowerShell `NotifyIcon` 托盘气泡 |
| 锁路径 | `lock_path()` / CDP 锁 | 种子路径 / `tempfile.gettempdir()` | 同 Linux | `tempfile.gettempdir()`（不硬编码 `/tmp`） |

`profile_strategy()` 返回 `"seed+work"`（POSIX）或 `"direct"`（Windows），供日志/诊断用。

**Windows 降级是有意的**：symlink 在 Windows 需要管理员/开发者模式，硬塞会导致权限错误；
用户明确选择"完全不管 profile"换稳定性。代价是 Windows 上 profile 会膨胀、清理靠 Chrome 自己。

## 7. Dockerfile（草稿，未构建未测试）

根目录 `Dockerfile` 是 Linux-only 部署草稿：`python:3.13-slim` + Google Chrome + Xvfb + 中文字体，
CMD 用 `Xvfb :99` 起虚拟屏再跑 `ui_server.py --host 0.0.0.0:8789`，数据挂 `/app/data` 卷。
**未 docker build、未运行验证**——只是记录部署形态。Windows 不走此镜像。

## 8. 标准项目文件（草稿，未构建未测试）

- `Dockerfile`：Linux-only 镜像（python:3.13-slim + Chrome + Xvfb + 中文字体）
- `docker-compose.yml`：单服务编排，挂 `./data` 卷、映射 8789
- `.dockerignore`：排除 data/ venv/ .git/ 等，防止登录态进镜像
- `Makefile`：`run` / `test` / `build-web` / `e2e` / `docker-*` 入口

以上均为**标准项目形态的记录**，未执行 docker build / compose up。

## 9. 缓存软链彻底废弃（2026-12-09）

### 经过

本文档主体设计时，缓存（Cache/Code Cache/GPUCache/...）确实改成了「不软链，留在工作副本」。
但种子里**还残留着一批旧的缓存软链**，指向 `data/profiles/profile_junk/`（更早期的
「垃圾链出」方案遗产），而且用的是**绝对路径**。

项目从 `freeLLM-web2Api2Mcp` 改名为 `AIweb2mcp` 后，这些绝对路径全部指向不存在的旧目录 →
**种子 30 条 symlink 全断** → `copytree` 复制到工作副本也是断链 →
Chrome 写缓存直接失败（`touch` 断链报「没有那个文件」）。

更隐蔽的是：`prepare_work()` 的幂等检查**只查登录态三件套**，这 25 条断链一直没被发现。

### 决定

不再修那套软链（不搞 `PROFILE_JUNK_DIR` 重指向那套复杂方案），**直接废弃**：

- **只保留登录态软链**（Cookies + journal/wal + Local Storage + IndexedDB，共 6 条）——
  这是 cookie 共享的根基，不能动。
- **缓存类全部不软链**，由 Chrome 在工作副本里正常存，关掉随副本一起删。
- `prepare_work()` 里加 `_clean_seed()`：清掉种子里的缓存类残留目录 + 任何断链，
  种子自愈成「纯登录态仓库，零 symlink」。
- 幂等检查扩展到**工作副本里所有 symlink**：任何一条断链就整体重建，堵住「被断链骗过」的洞。

### 代价（用户已接受）

缓存不再跨启动复用，每次启动 Chrome 重新建缓存。换来的是：

- 种子与项目位置彻底解耦，改名/搬家/换机器都不会再断链
- 没有 junk 目录、没有绝对路径软链、没有悬空自愈逻辑，简单
- 缓存本来就该是易失的，重建成本可接受

### 配置

profile 根目录可配：环境变量 `AIWEB2MCP_PROFILES_DIR`（默认 `data/profiles`）。
种子 `<browser>/` + 工作副本 `<browser>_work/` 都在它下面。
数据根目录 `AIWEB2MCP_DATA_DIR` 也可配（mock 测试隔离用）。
