# Docker 部署的硬伤（为什么本项目不建议容器化）

> 2026-12-07 | 结论先行：`Dockerfile` / `docker-compose.yml` / `Makefile` 只是**标准项目形态的草稿**，代码保留但**不推荐实际使用**。
> 本项目的核心是「用户自己的登录态 + 真浏览器 + 真 GPU 指纹」，容器化恰好把这三点全削弱了。

## 1. 没有真 GPU —— 指纹直接破功

这是最致命的。项目实测记录（`docs/browser-stealth.md`）：

| 模式 | WebGL renderer | UA |
|---|---|---|
| 本机有头 Chrome | **AMD Radeon** | 正常 |
| Xvfb 虚拟屏 | **SwiftShader**（软件渲染） | 正常 |
| 无头 | SwiftShader | HeadlessChrome |

反爬会读 WebGL renderer。`SwiftShader` 是「虚拟机/无头/自动化」的强信号——真随机用户几乎不会是软件渲染。项目费了很大劲保持有头 + 真 GPU（`left=99999` 把窗口移出屏幕但保持 `windowState=normal`，实测 GPU=AMD Radeon），镜像里 `Xvfb :99` 一跑，这套全废。

**容器里没有直通 GPU 的常规路径**。要保住指纹得 `--gpus all` + 宿主机 NVIDIA 驱动 + X11 转发，复杂度远超收益。

## 2. 浏览器得转发出来给人看 —— 登录流程绷不住

项目登录流程是「弹有头 Chrome → 你扫码/登录 → 你关窗 → 登录态落盘」。在容器里：
- Chrome 跑在 Xvfb 虚拟屏上，**你看不见窗口**，没法扫码
- 要看见就得额外起 VNC/noVNC 或 X11 转发（`DISPLAY=:host`），把容器内窗口投到宿主机——又一层服务、又一层端口
- 项目那个 `left=99999`（窗口移到屏幕外）的策略在 Xvfb 里也没意义——虚拟屏本来就没人看

等于为了「让人看一眼浏览器」搭了一套远程桌面。

## 3. 验证码通知发不出来

验证码是项目关键流程：有头模式弹系统通知叫人工处理（`notify-send`），headless 直接抛 `CaptchaError`。容器里：
- 没有桌面通知守护进程，`notify-send` 静默失败（`browser.py` 的 `_notify` 吞掉异常）
- 验证码来了没人知道 → 卡住直到超时

除非再把通知转发到外部（webhook / 挂载 dbus），又是额外工程。

## 4. 登录态能挂卷，但首次登录仍要人肉

`data/` 挂卷能持久化 cookie/profile，但**首次登录**必须在容器里操作那个可见窗口——回到第 2 点。而且容器重建后 profile 里的窗口位置/Preferences 可能变化，反检测的一致性更低。

## 5. 什么场景下容器勉强能用

- **纯 mock / CI 测试**：`tests/mock_mcp_e2e.py` 用独立数据目录、headless、mock 网站，不碰真上游、不在乎指纹——容器里跑没问题
- **无登录态、无验证码的公开站点**：不需要真 GPU 也不需要看窗口，但仍受第 1 点指纹限制
- **只当 API 网关**：那就不该用这个项目——直接调厂商 API，本项目的存在意义就是「真浏览器 + 用户态」，砍掉这两样等于项目归零

## 结论

| | 本机 Linux/macOS | 容器 |
|---|---|---|
| 真 GPU 指纹 | ✅ AMD Radeon | ❌ SwiftShader |
| 登录窗口可见 | ✅ 直接看 | ❌ 要 VNC/X11 转发 |
| 验证码通知 | ✅ notify-send / osascript | ❌ 静默失败 |
| 窗口移出屏幕策略 | ✅ CDP left=99999 | ⚠️ 无意义 |
| 登录态持久化 | ✅ profile（单一目录） | ✅ 挂卷（但首次登录麻烦） |

**推荐部署**：宿主机直接 `make run`（Linux）或 `python -u ui_server.py`（macOS/Windows），浏览器窗口用 CDP 移到屏幕外，登录时人工开窗口。Docker 文件保留作参考与标准项目形态，不建议生产使用。

> 一句话：这个项目的护城河是「真浏览器、真 GPU、真人登录态」，容器把前两个都拿走了，剩下个空壳 API 网关——那不如直接用厂商 API。
