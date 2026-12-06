# 健壮性调研：参考项目与硬缺（2026-12）

## 参考项目状态（查证过）

| 项目 | Stars | 维护状态 | 参考价值 |
|---|---|---|---|
| **browser-use/browser-use** | 122,845 | 2024-10 创建，10 个活跃贡献者，590 open issues，**持续维护** | 选择器漂移、会话过期 fail loudly、当前最热门的浏览器 agent |
| **BridgeDEF/response_observer.py** | 0 | 2026-08 单 commit，**一次性实验，不维护** | 完成检测状态机、节点替换检测思路 |
| **webllmrelay**（本地 ref-project） | — | 本地参考 | sleep 轮询 + 生成信号 + fallback，跟我们改之前一样 |

之前我把 BridgeDEF 说成「专业成熟项目」是抬高了——实际是 0 star 单 commit 的实验代码。思路可借鉴，不能当权威。

## #4 网络边界信号（SSE）——**硬缺，做不到**

实测秘塔：
- 回答走 `POST /api/search/chat`，响应 `text/event-stream`（SSE）
- `expect_response` 能拿到响应头（0.5s）
- **`response.body()` 对 SSE 报 `No data found for resource`** —— Playwright 不缓冲流式响应 body
- **CDP `Network.loadingFinished` / `loadingFailed` 对 SSE 完全不触发** —— 长连接不给结束信号

结论：Playwright 和 CDP 对 SSE 都没有可用的「流结束」信号。网络边界方案在秘塔上走不通（两种浏览器模式都一样）。**不是我们代码问题，是工具固有限制。**

`polling=100` 的 `wait_for_function`（事件驱动 DOM 状态机）是当前最优解。

## #5 节点替换检测（BridgeDEF 思路）

实现过（比较回答区最后节点的 `tag+class+children+id` 指纹，指纹变了重置稳定计数），
但真秘塔多轮验证不稳定（上游慢/超时频发给不出结论）。mock 层全绿。

**当前状态：已撤销该改动**——无法证明价值，且引入复杂度。代码保持简单。

## 实际落地的健壮性改动（前 3 项，已提交）

1. 配了选择器抓不到 → `SelectorError`（不静默返回空）
2. 会话过期 → `LoginExpiredError`（不静默超时）
3. sync driver 同等待遇 + 异常类统一到 `driver.py`

详见 commit `dba93f6` / `620e170` / `d31d270`。

## 顺带修的真 bug

- 秘塔 `sources_trigger_selector = 'text=来源'` 匹配 2 个元素（含「来源偏好」），
  `.last` 点到不可见的 → 改成精确匹配 `text="来源"`
- `get_sources` 点开来源后固定 sleep 300ms 不够 → 改成 `wait_for_function` 等条目出现
