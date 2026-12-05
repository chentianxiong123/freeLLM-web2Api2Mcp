# 浏览器隐藏方案：实测对比与决策

> 2026-12 实测（同一台机器、同一 Chrome、同一 profile），并查证 2026 年公开资料。

## 三种模式实测指纹

```
空 profile（未注入 STEALTH），打开秘塔读 WebGL/UA：

                    无头(新)          Xvfb 虚拟屏          有头(真桌面)
UA 含 Headless       ✗ 有             ✓ 无                 ✓ 无
WebGL renderer       SwiftShader      SwiftShader          AMD Radeon 真 GPU
plugins              5                5                    5
fonts                64               42                   42
timezone             Asia/Shanghai    Asia/Shanghai        Asia/Shanghai
打断用户             否               否                   是（窗口跳前台）
验证码人工处理        否               否                   是
```

## 结论

1. **新无头 Chrome**（Chrome 112+ 重建，128+ 默认，132+ 移除旧实现）：
   老特征（UA 的 HeadlessChrome、plugins 空、window.chrome 缺失）大部分已消失。
   但本机实测 UA 仍含 Headless（说明跑的是带 Headless token 的二进制），
   且 WebGL 是 SwiftShader 软件渲染。

2. **Xvfb 虚拟屏**：浏览器是**有头**的（正常 UA），窗口跑在独立虚拟显示 `:99`，
   真实桌面看不到 → 不打断用户。但虚拟屏**没有真 GPU**，WebGL 仍是 SwiftShader。
   资料印证：「虚拟显示不会凭空变出 GPU，renderer 字符串仍需与声称的平台一致」。

3. **有头 + 真桌面**：指纹最真（AMD 真 GPU + 正常 UA），但提问时窗口跳前台会打断用户。

## 决策：Xvfb（用户定）

用户判断「虚拟屏更合理」——不打断用户优先。实现：
- `tutor/xvfb.py`：进程内单例管理 Xvfb `:99`，配置在 `data/xvfb.json`
- `BrowserHub._launch` / `BrowserSession._launch`：
  启用 Xvfb 时设 `DISPLAY=:99` 且 `headless=False`（有头）
- 设置页 / `POST /api/settings` 加 `xvfb` 开关
- 清掉此前无效的窗口隐藏尝试（见下）

## 此前的无效尝试（已删）

1. `minimize_window` 在 async page 上调用同步 `new_cdp_session` → 拿到未 await 的
   coroutine → 静默失效（RuntimeWarning）。
2. CDP `setWindowBounds minimized` 会被 `_human_click` 的 `bring_to_front()` 恢复
   （实测破功：minimized → normal）。
3. xdotool 用 CDP windowId → 两者是不同 ID 体系，命令无效；
   且本机 xdotool 3.x 命令名是 `set_desktop_for_window`，不是 `set_window --desktop`。

这些代码已从 `async_ask.py` 删除。同步路径 `browser.py` 的 `_move_to_desktop`
命令名已修正为 `set_desktop_for_window`（但 Xvfb 模式下不再依赖它）。

## 反指纹脚本（保留，两者都注入）

STEALTH 脚本仍注入：`webdriver=undefined`、`window.chrome`、5 个 plugins、
`languages=['zh-CN','zh']`。Xvfb 有头模式下 UA 本来就正常，无需伪装 UA。

## 风险提示

- Xvfb 下 WebGL 是 SwiftShader。检测站若严格检查 `UNMASKED_RENDERER_WEBGL`
  与声称硬件是否一致，仍可能识别。这是虚拟屏的固有代价，不是 bug。
- 若需要「指纹最真」，改用有头 + 真桌面（关 Xvfb），代价是窗口会跳前台。
- 验证码场景：Xvfb 下看不到验证码，需要人工时关 Xvfb 用有头模式。
