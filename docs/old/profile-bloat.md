> ⚠️⚠️ **已废弃 · 仅存档**：本方案（种子+工作副本+软链）已于 2026-12-09 **彻底删除**，
> 现行为**单一 profile 目录**（`core/config.py::profile_dir`），Chrome 直接读写登录态。
> 本文机制描述**全部不再适用**，仅作历史存档收在 `docs/old/`，**勿照此实现**。

# Profile 膨胀与「不记历史」研究

> 2026-12-06 | 问题：裸 profile 4.8M，开一次窗口看秘塔就涨到 28M。能不能不记浏览历史？删了会不会被风控？

## 1. 膨胀来源（实测）

| 目录 | 一次开窗后 | 作用 |
|---|---|---|
| Default/Cache | ~80M | HTTP 资源缓存 |
| Default/Code Cache | ~83M | JS 编译缓存 |
| optimization_guide_model_store | 44M | Chrome 内置模型 |
| WasmTtsEngine | 25M | 语音合成 |
| WidevineCdm | 21M | DRM |
| History / Sessions / Favicons / GPUCache / Dawn* | 几 MB | 浏览历史/会话/图标/GPU |

**全是 Chrome 运行时自动生成的，跟登录态无关**。网站 JS 根本读不到这些（浏览器沙箱），删了对指纹零影响。

## 2. 能不能「不记历史」

- **没有命令行参数**能禁止 Chrome 写历史（`--incognito` 不持久化登录态，不行）
- Chrome 企业策略 `ClearBrowsingDataOnExitList` / `BrowsingDataLifetime` 能定时删历史/缓存，但要写系统级 `/etc/opt/chrome/policies/managed/`（需 root），且**不能精细控制保 cookie**（策略删 `cookies_and_other_site_data` 会连登录态一起删）
- **我们方案（symlink，非反复删）**：种子 profile 是唯一真相源，**不复制、不回写**。把膨胀目录 symlink 到 `data/profiles/profile_junk/`：
  - 登录态（Cookies/Local Storage/IndexedDB）始终直接写在种子里 —— 站点刷新 token / 重新登录 / 验证码后的变化立刻落盘，**不存在「回写导致种子落后」问题**
  - Cache/Code Cache/GPUCache/Dawn*/内置模型等写到 junk，不污染种子
  - Chrome 会跟随 symlink 写入且不替换链接（实测 5/5 保持）
  - 实测：种子 9.0M → 开一次秘塔 → 9.2M（+0.2M），junk 涨到 9.7M 吸收全部膨胀
  - `setup_links()` 在服务启动时调用一次（幂等）；`clear_junk()` 可随时整体清空 junk

## 3. 删历史会不会被风控

**结论：不会显著增加风险**。理由：

1. **历史记录 JS 读不到**：浏览器同源策略 + 沙箱决定了页面脚本无法读取 `History` 数据库。指纹检测维度是 canvas / WebGL / audio / UA / 时区 / TLS 握手（见 fingerprint-browsers.md），没有"历史记录条数"这一项。
2. **`:visited` 伪类**：CSS 能探测"某个链接是否访问过"，但现代 Chrome 对 `:visited` 做了分区隔离（只反映本站点的访问状态），清空全站历史顶多让所有外链显示未访问——没有站点会因为这个判定机器人。
3. **缓存删除**：更不影响。缓存命中与否不影响任何 JS 可读的指纹。
4. **真正的风控信号在别处**：`navigator.webdriver`、headless UA、WebGL=SwiftShader、TLS 指纹、鼠标轨迹——这些由浏览器内核/机器/STEALTH 决定，跟 profile 里有没有历史无关。

**反向看**：保留一份 286M 的"日常 profile 复制品"反而更可疑——里面有你的真实浏览历史/书签，但那些 JS 一样读不到，白带着还占空间、泄露隐私。**裸 profile 才是正解**。

## 4. 操作时机

| 时机 | 做什么 | 算不算嗅探 |
|---|---|---|
| 登录窗口关窗后 | `cleanup_profile()` 删膨胀目录 | 否（纯本地维护）|
| 服务启动时 | `cleanup_profile()` 删膨胀目录 | 否（纯本地维护）|
| 前端「检测」按钮 | 按一次 → 起浏览器测一次登录态 | 是，但**手动**，用户要求 |
| 提问前 `check_logged_in()` | 当前页看选择器，不额外起浏览器 | 否（fail-fast，保留）|
| ~~启动后台巡检~~ | ~~启动时遍历所有平台真访问~~ | **已删除** |

登录态检测现在**只有手动**一条路径。
