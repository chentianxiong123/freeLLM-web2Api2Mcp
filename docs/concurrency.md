# 并发：同平台串行 / 跨平台并发 / 多站并存

> 实测结论（2026-12-04，mock 多站实测）：**同平台串行 ✓，跨平台并发 ✓，多站并存互不干扰 ✓**
> 但过程中逼出 **3 个真 bug**，都是「单站测试永远发现不了」的那种。

## 现状

| 场景 | 行为 | 怎么保证 |
|---|---|---|
| **同一平台，**任意多个会话（token） | **串行**（排队，一次一个） | `hub.lock(platform)` / `scheduler.lock(platform)`，锁 key 是**平台**不是 token |
| 不同平台 | **真并发**（各跑各的） | 锁是 per-platform，互不互斥 |
| 多站并存 | 互不干扰 | 每站独立端口 = 独立 origin（cookie/localStorage 隔离） |

一个常驻 Chrome，每个平台一个 tab（`BrowserHub._pages[platform]`）。

### ⚠️ 核心不变量：锁的 key 是「平台」，不是「会话」

```python
# 同一平台，不管几个 token / 几段会话，拿的都是同一把锁：
async with hub.lock(platform):     # platform = "site-a"
    ...
```

所以：
- **同一供应商里绝不会有两个会话并发** —— 哪怕这两个会话是两个不同 token、
  两个不同 cid、两段完全独立的对话历史。它们拿的是同一把 `hub.lock("site-a")`。
- **不同供应商之间可以并发** —— `site-a` 和 `site-b` 是两把不同的锁。

**不要把它改成按 token / cid 加锁。** 那样同一平台的多个会话就会并发打同一个账号，
直接触发风控。这条是硬规则。

实测（场景 ②）：同平台绑两个不同 token（`tA`/`tA2`），同时发两个 webchat，
mock 站记录的并发峰值仍是 1，两个请求区间完全不重叠。

## 怎么证明的（不是靠猜）

mock 站做成了**真后端**：提问走 `POST /ask`，服务器记录每个请求的
`(start, end)` 和并发峰值，通过 `GET /stats` 暴露。所以测试能直接断言：

```python
# 同平台：并发峰值必须 = 1，且请求区间不重叠
assert stats["max_concurrent"] == 1
assert reqs[0]["end"] <= reqs[1]["start"]

# 跨平台：两站的请求区间必须重叠
overlap = min(a["end"], b["end"]) - max(a["start"], b["start"])
assert overlap > 0
```

测试文件：`tests/mock_concurrency_e2e.py`（`-m mock` 手动跑，起浏览器，较重）。

## 逼出来的 3 个真 bug

### 1. 限速是全局的 → 不同平台互相拖（**已修**）

```python
# 旧：全局锁 + 全局 _last_call
_rate_lock = asyncio.Lock()
_last_call = [0.0]
async def _rate_limit_async():
    async with _rate_lock:           # ← sleep 期间也持锁
        wait = uniform(lo, hi) - (now - _last_call[0])
        if wait > 0: await asyncio.sleep(wait)
```

后果：平台 A 在睡限速时，平台 B **拿不到锁**；B 拿到锁后又按 A 的
`_last_call` 再睡一次 → **两个平台的启动被拉开约 2 倍限速间隔**。

限速的本意是「别把**同一个账号**打太频繁」。不同平台 = 不同账号，
**应该各限各的**。已改成 per-platform 锁 + per-platform `_last_call`
（async 和同步路径都改了）。

### 2. CDP 鼠标事件是浏览器全局状态 → 后台 tab 输入被挂起（**已修**）

```python
cdp = await self.page.context.new_cdp_session(self.page)
await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", ...})
```

`Input.dispatchMouseEvent` 走的是**浏览器级**输入管道：
- 鼠标位置是**全局**的 → 两个页面同时发会互相覆盖
- **后台 tab 的输入事件会被挂起** → 实测轨迹段从 0.2s 拖到 **12.6s**，
  整个提问从 9s 变成 **27s**

修法（`_human_click`）：
```python
async with _input_guard():          # 全局 input 锁（跨平台也只有一把）
    await self.page.bring_to_front() # 让目标页成为前台，否则自己的输入也被挂起
    ... 发轨迹 ...
    await box.click()
```

锁只覆盖「拟人点击」这一小段（~0.3s），其余（等回答 / 打字 / 抓思考区 /
抓来源）照常并发。修完轨迹段 12.57s → **0.53s**。

同步驱动（`driver.py`）同样改了（`threading.Lock`）。

### 3. mock 站的 `r"""` 字符串把 JS 正则写坏了（**已修**）

把 mock 的 HTML 从 `"""` 改成 `r"""` 后，正则里的 `\\/` 变成字面双反斜杠 →
浏览器报 `Invalid regular expression flags` → **整个页面脚本挂掉**。
（页面还能加载，但一点输入就没反应 —— 静默失败，很难查。）

## 多站并存怎么起

```bash
python tests/mock_llm_site.py 8901 site-a 3000   # 端口 站名 延迟ms
python tests/mock_llm_site.py 8902 site-b 3000
```

**每站一个端口** → 独立 origin → cookie / localStorage 完全隔离
（mock 内部 localStorage key 也带站名：`ds_sessions_<site>`）。

路径变体仍然保留：`/ds/`（快）、`/ds2/`（额外慢 1.5s）、`/ds3/anon/`（未登录+验证码）。

## 遗留取舍

- **`bring_to_front()` 会切可见 tab**：有头模式（CDP 接真浏览器）下，
  并发时窗口会在两个 tab 间跳。这是 Chromium 的输入模型决定的 ——
  后台 tab 收不到及时输入事件。要完全无感只能放弃拟人点击（`Input.dispatchMouseEvent`）。
- **拟人点击全局串行**：~0.3s/次，同一时刻只有一个页面在动鼠标。
  这是「鼠标是全局状态」的必然结果，不是缺陷。
- **跨平台并发时两个页面会抢前台**：输入段串行了，但等答案/抓内容阶段
  真正并发（实测两站请求区间重叠 1.95s）。
