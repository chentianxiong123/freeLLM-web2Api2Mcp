# 事件驱动等待 + mock 快速模式

## 为什么要改

老 `wait_answer` 在 Python 层 `sleep(2)` 轮询，答完还要等下一轮才发现——
白等 2s/轮。成熟做法是事件驱动：在浏览器内订阅状态变化，条件满足立刻返回。

## 实现

### 事件驱动（真实平台）
`wait_for_function` 在浏览器内用 rAF（~16ms）推进状态机：
- 初始化：`window.__wait_cfg`（消息选择器/生成信号/稳定轮数）+ `window.__wait_state`
- 每帧 tick：读消息文本 → 判生成中 → 稳定计数 → done
- **不用 MutationObserver**：它只在 DOM 变化时触发，最后一次回答写入后
  无更多变化，稳定计数卡在 0（实测超时 60s）。rAF 每帧执行不会有这问题。

### mock 快速模式（`fast_mode` 配置，仅测试用）
- mock 平台配置 `fast_mode=true`
- `new_chat` 跳过 2s 固定等待
- `send` 用纯 click + fill，跳过拟人鼠标轨迹（12-22 步）和逐字延迟
- `wait_answer` 真实平台与 mock 统一用事件驱动，无回退、无老轮询
- 真实平台默认 `fast_mode=false`，行为不变

### 并发测试修正
发现「同一 MCP session 本身串行」——一个下游本来就不该并发，这是对的。
跨平台并发改在 driver 层验证（两个 `ask_llm_async` 各自的 hub.lock 不互斥），
实测两站请求区间重叠 2.98s ✓

## 实测性能

mock（单轮拆解，延迟 0）：
                之前      之后
new_chat        2.02s     0.02s
send            1.04s     0.09s
wait_answer     2.09s     0.06s（事件驱动）
第1轮总计       6.03s     1.08s

主 e2e 全链路：49s → 23s
⑪ 重复提问：11.37s → 4.65s

## 无回退原则

`wait_answer` **没有回退、没有兜底**：注入失败 / 等待失败 / 超时 → 直接抛错。
之前有个 `_wait_answer_poll`（老 sleep 轮询）作为「回退」，已删除——
失败就让它暴露，偷偷换一条路只会把错误藏起来。

验证：46 pytest 绿 + 主 e2e 全绿 + 并发 e2e 11 项全绿 + build 绿
