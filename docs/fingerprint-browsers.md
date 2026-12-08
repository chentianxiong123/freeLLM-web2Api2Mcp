# 开源指纹浏览器调研 + 多账号防关联决策笔记

> 2026-12-03 | 技术好奇探索（非实施任务）| 结论：**我们当前不用指纹伪装，连真实 Chrome 即最优；多号场景才需要指纹**

## 1. 目标

- 查清「开源指纹浏览器」现状，判断 aiweb2mcp 是否需要 / 何时需要
- 澄清一个技术好奇：改内核的二进制到底会不会被反爬查出来

## 2. 资源拓扑（调研到的库，按改的层次分）

| 层 | 库 | 补什么 | 数据 |
|---|---|---|---|
| ① JS 注入 | `playwright-stealth` / `puppeteer-extra-plugin-stealth` | 页面改原型方法（canvas/getParameter） | 2024 前停更，`toString()` 可测 |
| ② patch 驱动 | `rebrowser-patches` / **`patchright`** | 修 `Runtime.enable`/`Console.enable` CDP 泄漏 | patchright ⭐5.3K Apache-2.0，drop-in |
| ③ 无驱动直连 | **`nodriver`**（ultrafunkamsterdam） | 裸 CDP 驱动，无 webdriver 标记 | undetected-chromedriver 继任者，**benchmark 唯一 0 被拦（28/31 OK）** |
| ④ 改浏览器内核 | **`CloakBrowser`** / `Camoufox` | C++ 源码级 patch（canvas/WebGL/audio） | CloakBrowser ⭐35.3K MIT，108 patch，Turnstile 3/3；Camoufox ⭐4.9K MPL-2.0 Firefox 内核 |

基准（Ian L. Paterson，31 目标）：nodriver 唯一 0 被拦；Playwright 系 24–26。

## 3. 核心认知：反爬是「多维度叠加」检测

| 维度 | 内容 | 谁负责 |
|---|---|---|
| A. 指纹维度 | canvas/WebGL/audio/UA/时区 | 内核（C++ patch）或 JS 注入 |
| B. 自动化痕迹 | `Runtime.enable` 泄漏、CDP attach、webdriver | **驱动层**（Playwright 发出，内核改不到） |
| C. 底层握手 | JA3/JA4 TLS 指纹 | 网络栈（魔改若动则暴露） |
| D. 行为自洽性 | 同 session 稳定、跨环境不同 | 实现细节 |

**关键**：改内核解决 A，但动不了 B（`Runtime.enable` 是 Playwright 发的）；两者互补不重复。

## 4. 「魔改内核会被查吗」的答案

- 二进制本身**查不到**（网站在沙箱，读不到磁盘/进程）
- 但魔改必然留**行为痕迹**：`userAgentData.brands` 一致性、行为统计（canvas 输出模式库）、JA3 变化
- **根本矛盾**：改得越狠（指纹差异大）→ 越易被统计异常抓；改得越隐蔽 → 收益越低
- CloakBrowser 的「108 patch + Turnstile 3/3」是**他们自测**，对抗性检测（建特征库）另说；且开源魔改浏览器**一旦被识别补丁就失效**

## 5. 决策（对我们 aiweb2mcp）

- **对抗对象**：AI 平台（豆包/智谱/秘塔），反爬弱；流量低频串行 → 魔改内核收益≈0
- **当前最优解**：**连真实 Chrome（`mode=cdp`）** —— 二进制原版、指纹自洽、无 webdriver，比任何魔改干净。**已天然占着，啥都不用做**
- 可选的零风险升级：`patchright` drop-in（修驱动层泄漏，不动内核）

## 6. 关键认知：多号场景**指纹是必需**（用户确认）

> **防关联的本质 = 环境隔离。指纹差异大 + 同出口 IP = 仍能防关联；指纹相同 + 不同 IP = 照样被关联。**

- **指纹 = 必要项**（多号必须），**代理 IP = 加分项**（可选）
- 这正是 AdsPower 类指纹浏览器核心：环境隔离 = 指纹必配 + 代理可选
- **别急着做**（用户明确）——但认知已留档，真要多号时：每环境独立 `user_data_dir` + 指纹差异 + 可选代理

## 7. 未解之谜

- CloakBrowser 对抗性检测（反爬厂商专门建特征库）的真实效果，无公开基准
- 魔改内核动 JA3 的实际风险等级
- 指纹「随机化但自洽」的工程实现（同 session 稳定、跨环境不同）

## 8. 下一步（如果触发多号场景）

1. 每环境独立 `user_data_dir`（解决多号隔离 + 顺带修 cookie 持久化 bug）
2. 指纹差异：`--user-agent/--lang/--window-size` + `add_init_script` 注入 canvas/WebGL/audio + 伪装
3. 可选代理 `launch_persistent_context(proxy=...)`
4. 用 `creepjs`/`browserleaks` 实测差异

---

## 附录：登录态检测方案（待定，勿实现）

> 2026-12-04 | 探索完成，方案太复杂暂不实现。真要多号/大规模时再落地。

### 探查结论：登录信号特征表

| 平台 | 匿名（我们 profile） | 登录（用户 Edge profile） | 最强信号 |
|---|---|---|---|
| 豆包 | `flow_cur_user_sec_id` len=**0** | `flow_cur_user_sec_id` len=**104** | localStorage `flow_web_has_login`=`"true"` |
| 秘塔 | — | 已登录 | localStorage `chat-next-web-store-user` 含 `"login":true` |
| 智谱 | — | 已登录 | cookie `chatglm_token`(421) + `chatglm_token_expires`(21) |
| DeepSeek | `smidV2`+thumbcache | **同样匿名** | ❓ 需真登录一次才能确定凭证名 |

### 核心洞察

1. **凭证非空法**：豆包 `flow_cur_user_sec_id` 匿名时 len=0，登录时 len=104 —— 铁证，不可误报
2. **平台自声明标记**：豆包 `flow_web_has_login`、秘塔 `login:true` —— 最强，但需导航后读 localStorage
3. **过期预筛**：智谱 `chatglm_token_expires` 平台自己给了过期时间
4. **过期是服务端状态，本地查不到** —— 必须服务端裁决（访问平台看是否被踢到登录页/弹登录墙）

### 待实现的设计（数据驱动 login_signals）

```json
"login_signals": [
  {"type": "storage", "key": "flow_web_has_login", "equals": "true"},
  {"type": "storage", "key": "chat-next-web-store-user", "contains": "\"login\":true"},
  {"type": "cookie",  "keys": ["flow_cur_user_sec_id"], "non_empty": true},
  {"type": "cookie",  "keys": ["sid", "uid"]},
  {"type": "cookie",  "keys": ["chatglm_token"]},
  {"type": "cookie_exp", "key": "chatglm_token_expires"}
]
```

优先级：`storage`（平台自声明）> `cookie` 非空 > `cookie` expires 预筛 > UI 选择器（兜底）
判定：**过期检测靠服务端裁决**（访问平台看重定向/登录墙），本地 cookie 只做预筛

### 当前误报 bug（待修）

`check_login` 只用 UI 选择器（`logged_in_selector`），元宝 `[class*="yb-common-nav__ft__avatar"]` 匿名时也存在 → 误报。`state.json` 的 `login.yuanbao=true` 是假的。
