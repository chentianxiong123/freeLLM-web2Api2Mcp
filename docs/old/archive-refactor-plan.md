# 重构实施计划：归档层（Archive Layer）

> 对应设计：`docs/archive-design.md`
> 基线：`v10-pre-archive-refactor`
> 状态：**待实施**

## 开工前置

- [ ] 设计稿 §10 的 5 个待定项已拍板（记录决定与理由）
- [ ] 确认无未提交改动：`git status` 干净
- [x] 确认服务可重启（`[profile] 使用 profile: ...`；工作副本机制已废弃删除）

---

## 步骤 1：归档模块 + 主路径旁路 ★核心（修 bug）

**目标**：秘塔来源选择器失效时，答案照常返回；抓取失败显式标注。

- [ ] 新建 `core/archive.py`
  - [ ] `write(record: dict) -> str`：追加写 `data/archive/YYYY-MM-DD.jsonl`
  - [ ] 单锁串行写 + `O_APPEND`
  - [ ] 写失败 → 日志 + `data/archive/errors.jsonl` + 计数器，**不抛给主路径**
  - [ ] `read_all(...)` / `query(...)`：按平台/时间/consumer/关键词过滤
  - [ ] `export(...)`：`jsonl` / `json`
  - [ ] `fold_stats(...)`：按 §4.4 规则折叠
- [ ] `core/async_ask.py`
  - [ ] `wait_answer()` 之后立刻写归档（先写 answer，后补 thinking/sources）
  - [ ] `get_thinking()` / `get_sources()` 包 try，失败写 `capture` 状态
  - [ ] `wait_answer()` 失败 → 不产生归档记录
  - [ ] 保留 `record_call` 直到步骤 2（对拍用）
- [ ] `core/ask.py`（同步路径）：同样处理
- [ ] 测试
  - [ ] 单测：`archive.write` 往返、坏行跳过、折叠规则
  - [ ] e2e：mock 站点全链路，归档条数 == 调用次数
  - [ ] **回归验证**：mock 站点故意让 sources 选择器失效 → 断言答案仍返回 + `capture.sources` 为 error

**验收标准**
- [ ] 秘塔来源失效时 `webchat` 正常返回答案
- [ ] 归档记录里 `capture.sources` 含明确错误原因
- [ ] 46 pytest + mock e2e 绿

---

## 步骤 2：统计改为折叠归档

- [ ] `core/tasks.py::usage_stats()` 改为读归档折叠
- [ ] `core/sessions.py`：token 字段改为读时聚合，移除单独累加
- [ ] `core/tasks.py`：移除记账职责，保留任务进度（`submit`/`get_task`/`task_log`）
- [ ] 对拍测试：新旧统计在归档完整时结果一致
- [ ] **验收**：同一段归档 → 统计一致；归档缺一条 → 统计只反映存在的

---

## 步骤 3：UI

- [ ] 新增「归档」tab
  - [ ] 列表（时间/平台/模型/consumer/耗时/token/抓取状态）
  - [ ] 筛选（平台、时间范围、consumer）+ 关键词搜索
  - [ ] 导出按钮（jsonl / json）
  - [ ] 顶部显示「归档失败 N 次」
- [ ] 统计卡与会话表改读新聚合
- [ ] i18n 接入（归档 tab 纳入文案字典）
- [ ] **验收**：mock e2e + UI 截图核对

---

## 步骤 4：mock 真 tokenizer + 系数校准

- [ ] mock 站点 `/ask` 返回真实 token 数（真分词器）
- [ ] e2e 对比「mock 真值 vs 我们的估算」
- [ ] 反推并更新 `estimate_tokens` 系数（当前 1.0 / 2.0 是拍脑袋值）
- [ ] 给出**实测误差数字**，不写「大概准」
- [ ] **验收**：误差进入量化区间，数字写进文档

---

## 步骤 5：真上游一次性验证（克制）

- [ ] 选**一个**非秘塔平台做真实提问
- [ ] 核对：归档记录完整性 + 统计合理性 + 抓取状态标注正确
- [ ] **不反复打真上游**

---

## 步骤 6：清理 + 文档

- [ ] 删除旧并行记账路径（`usage.json` 的 history 链等）
- [ ] 更新 `docs/token-accounting.md`（口径不变，实现变了）
- [ ] 更新 `docs/concurrency.md`（归档写入的锁语义）
- [ ] 更新 README 的统计表述（校准后仍非真值 → 如实写「校准过的估算」）
- [ ] 打 tag `v11-archive-layer`

---

## 回滚

每个步骤独立提交。任一步验收不过 → `git revert` 该步提交，或回到 `v10-pre-archive-refactor`。
