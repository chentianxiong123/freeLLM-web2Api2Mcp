# experiments —— 实验性脚本

> 这些是探索/验证性质的脚本，**不是生产代码**，可随时变动或删除。
> 记录「CDP 控制真 Chrome 做拟人搜索」这条链路的可行性与踩坑。

## 前置

一个开着远程调试的 Chrome（真指纹/真 cookie，风控最小）：

```bash
google-chrome --remote-debugging-port=9222 --user-data-dir=/tmp/cdp-demo-profile about:blank &
```

> 注意：Chrome 默认 profile 不能开远程调试，必须用独立 `--user-data-dir`。

## 脚本

| 脚本 | 作用 |
|---|---|
| `cdp_search_demo.py` | 百度搜一次：移出视野→搜索→系统通知→拉回桌面 |
| `search_360_bing.py` | 360 + Bing 各搜一次，抓结果总结成 Markdown |

## 运行

```bash
PYTHONPATH=. ./venv/bin/python -u experiments/cdp_search_demo.py --query "关键词"
PYTHONPATH=. ./venv/bin/python -u experiments/search_360_bing.py --out docs/search-360-bing.md
```

## 关键技巧 / 踩坑

- **移出视野**：`xdotool windowmove <win> 9999 0` 把窗口移到屏幕外，不占桌面、不抢焦点；搜完 `0 0` 拉回。
  - 环境是 KWin 时 `xdotool set_window --desktop` 不可用（选项未编译），故走屏幕外方案。
  - 窗口 id 用 `xdotool search --pid <chrome_pid>` 拿（Playwright 的 windowId 与 X11 id 不同）。
- **pid 管理**：脚本自起 Chrome 并记住 `proc.pid`，用完只关自己那个（`terminate`/`kill`）+ 删临时 profile；**不按端口猜 pid**（避免误杀用户正在用的浏览器）。
- **offscreen 后点击**：元素 offscreen 会导致 Playwright 可见性等待失败，用 `fill(force=True)` + `press("Enter")` 绕过。
- **风控观察**：CDP 真浏览器 + 拟人鼠标轨迹 + 逐字输入 + 串行低频，实测数次未触发验证码；但样本小，不等于零风控。触发时项目主代码会恢复窗口 + `notify-send` 提示人工处理。

## 产物

- `docs/search-360-bing.md` —— 360/Bing 搜索结果总结（由脚本生成）。