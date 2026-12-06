# 浏览器窗口隐藏：持续性 offscreen（最终方案）

> 2026-12 实测确定。此前尝试过 minimize / Xvfb / 按次 hide-show，均已废弃。

## 最终做法

**窗口常开，一次性移到屏幕外，进程存活期间不再恢复。**

```
hub 建页时（一次性）：
  CDP Browser.setWindowBounds → bounds.left = 99999
  实测被 clamp 到 left≈12617（显示器外），windowState 保持 normal

之后每次提问：
  不做任何窗口操作（不 hide / 不 show / 不 bring_to_front 之外）
```

## 为什么是这个方案（实测证据）

| 方案 | 结果 |
|---|---|
| `windowState=minimized` | ✗ `_human_click` 的 `bring_to_front()` 会把窗口恢复成 normal（实测破功） |
| xdotool 改窗口 | ✗ CDP windowId ≠ X11 window id，命令无效；且 xdotool 3.x 命令名是 `set_desktop_for_window` |
| Xvfb 虚拟屏 | ✗ 虚拟屏无真 GPU，WebGL 仍是 SwiftShader；还得多起一个进程 |
| 按次 hide/show | ✗ 切来切去，用户能感到窗口闪动（已废弃） |
| **改 left 坐标（当前）** | ✓ 一次性移出，`bring_to_front` 不会拉回，windowState=normal（有头真 GPU/UA） |

实测（真秘塔，headless=False）：
```
建页后    left=12617  state=normal  GPU=AMD Radeon  UA=正常
第1轮后   left=12617  （没动）
第2轮后   left=12617  （没动）
```

## 附带修正

- `BrowserSession.session()` 不再每次退出 `_stop()`（此前同步路径每次提问关一次浏览器，
  正是「开关开关」的根源）。浏览器常驻到进程结束，提供 `stop()` 供显式关闭。
- `restore_window` 已删（hub 的 `open_session` 不再恢复窗口）。
- `minimize_window` 改名为 `hide_window`（语义：一次性隐藏，不恢复）。
- async 路径的 `_window_offscreen` 已移到 hub 建页处统一处理。

## 注意

- 窗口常驻在外，验证码场景**用户看不到**——需要人工处理时要手动把窗口移回来
  （或在系统里关掉再开）。这是「持续性无感」的代价。
- CDP 合成输入不依赖窗口可见（已由 `_human_click` 的 12.6s→0.53s 实测验证）。
