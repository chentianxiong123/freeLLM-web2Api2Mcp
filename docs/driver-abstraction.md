# 平台驱动抽象：加新供应商只需 3 步

主流程（`tutor/async_ask.py`）只依赖 `tutor/drivers.py` 的 `get_driver(platform)`，
**不 import 任何具体驱动**。会话 / 用量日志 / MCP 工具全部是平台参数化
（`platform` 是参数），所以换/加供应商不用改这些通用层。

## 抽象边界

```
通用层（平台无关，复用）
├─ scheduler.py    per-platform 锁 + 冷却（platform 参数）
├─ sessions.py     会话池（token → 上游会话，含绑定的平台/模式）
├─ tasks.py        用量日志（record_call/log_task/usage_stats，platform 参数）
├─ mcp.py          aiweb2mcp_handshake/webchat/list_web_llms（配置驱动，非硬编码）
└─ drivers.py      get_driver(platform) 注册表

平台相关（每个供应商一份）
└─ async_driver.py  秘塔驱动（选择器/DOM 交互，接口对齐下面）
```

## 加新供应商 3 步

1. **实现驱动**：参考 `tutor/async_driver.py` 的 `AsyncWebDriver`，实现接口
   `new_chat / set_model / send / resume / goto_session / current_cid / wait_answer / pick_input`
   （驱动类构造签名：`(page, provider, headless=False)`）。

2. **注册**：在驱动模块导入时 `register("<平台key>", 驱动类)`，例如：
   ```python
   from tutor.drivers import register
   register("doubao", DoubaoDriver)
   ```

3. **加配置**：在 `tutor_platforms_data.json` 加条目（URL / 登录 / 模型 / 思考区 / 来源区），
   然后在管理台启用 + 登录。

之后下游握手时就能选它（`list_web_llms` 会列出来），`webchat` 自动生效。

## 用量日志口径（所有供应商统一）

每次调用记一条（`data/tasks.json`，落盘重启不丢，保留 10000 条）：

```
ts / platform / status / tokens_in / tokens_out / cached_tokens / duration_ms / consumer / model
```

- `cached_tokens` = 该会话已累积的历史 token（前缀缓存命中，**上游**做的，我们只记）
- `tokens_in` = cached + 本轮新问题（每轮真实处理量）
- `tokens_out` = 本轮答案
- 我方同问命中（scheduler 缓存）：账照记，但 `history` 不推进（上游会话确实没变长）

总账 `data/usage.json`：`message_count / tokens_in / tokens_out / cached_tokens / cache_hit_rate / by_platform / history`。
