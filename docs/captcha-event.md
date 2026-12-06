# 验证码事件（补回事件驱动改造丢失的验证码检测）

## 背景

参考 webllmrelay（`ref-project/api/webllmrelay`）——它也是 sleep 轮询 + 生成信号 +
稳定轮数 + fallback，跟我们改之前一样。但它**有验证码处理**（headless 抛异常 /
有头等人工），我们的事件驱动改造把 `_wait_captcha` 删掉后丢了这块。

## 实现

事件驱动状态机 tick 同时观察「回答完成」与「验证码出现」，谁先到处理谁：
- 验证码 CSS 选择器 + `text=` 文本匹配（Playwright 专有语法转成 body.innerText）
- tick 返回 `'captcha'` / `'done'` / `false`
- headless → 抛 `CaptchaError`（失败就抛，不藏）
- 有头 → 通知**一次**（避免通知风暴）+ 等验证码消失（事件驱动）+ 延长 deadline
  + 重新初始化状态机继续等同一个回答

## 顺带修的 3 个真 bug

1. `AsyncWebDriver(page, provider)` 没传 `headless`，默认 False → 即使 settings
   是 headless=True，验证码也走「有头人工」分支 → 通知风暴死循环。
   修：`get_driver(platform)(page, provider, headless=get_headless())`
2. mock 验证码变体 `pushState` 丢了 `?captcha=1` query → 第二轮不触发验证码
3. mock 的 `askCount` 是 JS 变量，续接重载后归零 → 验证码不触发。
   改持久化到 localStorage

## 实测

```
第1轮: mock回答：第一问
GDBus 通知风暴（修前）
✅ 第2轮验证码被事件驱动检测到，抛 CaptchaError（修后）
```

验证: 46 pytest + 主 e2e + 并发 e2e 11 项 + build 全绿
