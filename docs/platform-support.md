# 多端适配清单（Windows / macOS / Linux）

> 2026-12-07 | 状态：**代码适配完成，未做跨平台实机测试**（按用户要求不测）。
> 唯一验证环境是 Linux（POSIX），Windows/macOS 分支通过逻辑审查 + patch 模拟验证。

## 已适配点（代码层）

| 层 | 位置 | Linux | macOS | Windows | 验证状态 |
|---|---|---|---|---|---|
| 平台识别 | `tutor/platform.py` | `IS_LINUX` / `seed+work` | `IS_MACOS` / `seed+work` | `IS_WINDOWS` / `direct` | ✅ Linux 实测，其余逻辑审查 |
| 文件锁 | `tutor/lock.py` | `fcntl.flock` | `fcntl.flock`（Darwin） | `msvcrt.locking` / 进程内锁 | ✅ Linux 实测；Windows 降级分支 patch 模拟过（含"每实例新建锁不互斥"bug 修复） |
| profile 策略 | `tutor/profile_seed.py` | 种子+副本+软链 | 同 Linux（APFS） | 完全不管，Chrome 自己管 | ✅ Linux 端到端实测；Windows 分支 patch 模拟过 |
| 桌面通知 | `tutor/browser.py::_notify` | `notify-send` | `osascript` | PowerShell NotifyIcon | ❌ 未测（无实机），代码逻辑清晰 |
| 登录子进程 | `tutor/login.py` | `start_new_session=True` | 同 Linux | 不传该参数（Windows Popen 不支持） | ✅ Linux 实测；Windows 分支逻辑审查 |
| 新对话快捷键 | `tutor/driver.py` / `async_driver.py` | `Control+j` | 自动转 `Meta+j`（Cmd） | `Control+j` | ✅ Linux 实测（mock e2e）；macOS 转换逻辑审查 |
| CDP 锁路径 | `tutor/browser.py` | `tempfile.gettempdir()` | 同 Linux | 同 Linux | ✅ Linux 实测（不再硬编码 `/tmp`） |
| API 层 | `ui_server.py`（35 paths / 38 路由） | 无平台依赖 | 同 | 同 | ✅ 代码扫描确认零 `sys.platform` / `fcntl` / 硬编码路径 |

## 未适配 / 已知限制（诚实列出）

1. **`tools/start_cdp_browser.sh`** 是 Linux-only shell 脚本
   - 硬编码 `~/.config/google-chrome`、`setsid nohup`、`/tmp/cdp-tutor.log`
   - 这是实验工具，不在核心运行路径；Windows/macOS 用户需手动等效操作或用 Playwright `connect_over_cdp`
2. **Chrome 通道可用性**：设置里 `chrome` / `msedge` / `chromium` 三通道由 Playwright 处理，但各平台是否装了对应浏览器取决于用户机器；`chromium` 通道需要另行安装
3. **Cookie 加密**：Chrome 在 Windows 用 DPAPI、macOS 用 Keychain 加密 cookie；Playwright 的 `storage_state` 导出会尝试解密，跨机恢复登录态可能失败——这是浏览器安全机制，不是项目 bug
4. **窗口移出屏幕**：`Browser.setWindowBounds left=99999` 在 Linux 实测有效；macOS/Windows 多显示器/缩放场景下行为可能不同，未测
5. **完全没做跨平台 CI / 实机测试**——按用户要求"适配但不测"

## 结论

- **接口层（API）完全平台无关**：FastAPI 路由不含任何平台判断
- **底层差异全部收在 `tutor/platform.py` + 各模块的平台分支**，调用方不感知
- **Linux 路径全量验证**（pytest 46 + build + 主 e2e + 服务 api 200）
- **Windows/macOS 是代码适配 + 逻辑审查**，不是实机验证——出问题需实机调试
