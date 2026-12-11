# 平台模型/选项范式（标杆 · 已冻结）

> **本文件定义平台「模型 + 选项」的组织范式。** 所有平台适配器、`list_llms`、
> 模式切换都照此结构。改动需同步 `docs/archive-schema.md`。

## 核心区分：模型 vs 选项

| | 模型 (model) | 选项 (option) |
|---|---|---|
| **是什么** | 主体能力档 | 叠加在模型上的开关/范围 |
| **UI 控件** | tab 单选 | toggle 开关 或 单选下拉 |
| **交互** | 切 tab 选一个 | 拨开关 / 选范围 |
| **秘塔例** | 简洁 / 深入 / 深度研究 | 搜索范围：全网 / 互动网页 / 文库 |
| **商汤例** | SenseNova-V6.5-Pro | 深度思考 / 联网 / 视频理解 |

**别把两者混为一谈**：模型是"用什么档"，选项是"这个档怎么跑"。

## 维护标记：`maintained`

每一项（模型、选项）都带 `maintained`：

- **`true`** = 维护。能正常用，跑通全链路（提问/归档）。
- **`false`** = **禁用项（disabled）**：只占名字（控制台看得见），但**不可选**——
  选中就明确报错"该模型/选项未维护"（不默默跑偏、不静默降级）。

> **禁用项 = 不在 `maintained` 列表里的项**。判定统一：模型/选型都一样，
> `list` 里有、`maintained` 里没有 = 禁用。

占位不维护的典型：秘塔的深度研究/互动网页/文库/学术/图片，商汤的视频理解。
秘塔只维护 **全网** 范围，商汤的视频理解**千万别选**。

## 配置结构

`tutor_platforms_data.json` 每个平台新增：

```json
{
  "<platform>": {
    "name": "...",
    "url": "...",
    "models": {
      "list": ["简洁", "深入", "深度研究"],
      "default": "简洁",
      "maintained": ["简洁", "深入"],
      "selector": "[class*='meta-model-tab' i] button:has-text('{model}')"
    },
    "options": {
      "搜索范围": {
        "type": "single",                       // single=单选下拉, toggle=开关
        "list": ["全网", "互动网页", "文库"],
        "default": "全网",
        "maintained": ["全网"]
      }
    }
  }
}
```

- `models.list` / `options.*.list`：**全部**（含占位），供 `list_llms` 展示。
- `models.maintained` / `options.*.maintained`：**维护子集**。
- `list` 里有但 `maintained` 里没有的 = 占位，选中报错。

## 谁配、谁用（控制台配，MCP 只选供应商）

**模型/选型由控制台配，不暴露给下游 AI**：选择太多会让 AI 跑偏，且清单是配置层事实。

| 层 | 干什么 | 接口 |
|---|---|---|
| **控制台**（配置） | 配 `models` / `options` 的 `list` / `default` / `maintained` | `/api/platforms/{key}/models` · `/api/platforms/{key}/options` |
| **MCP**（运行时） | **只选供应商**：`list_web_llms()` 返回平台清单；`aiweb2mcp_handshake(platform)` 只传平台 | 不暴露模型/选型清单 |
| **运行时** | 用控制台的 `default`：模型 = `models.default`，选型 = `options.*.default` | `set_model` / `set_options` |

## 默认值的维护校验

控制台配的 `default` 必须维护（不静默跑偏）：

1. `default` 不在 `list` 里 → **明确报错**（BAD_OPTIONS）。
2. `default` 不在 `maintained` 里 → **明确报错**（NOT_MAINTAINED）。
3. 未声明 `maintained` = 全维护（兼容秘塔等未显式声明的平台）。

## 各平台现状（2026-12-10 实测）

| 平台 | 模型（维护） | 模型（占位） | 选项（维护） | 选项（占位） |
|---|---|---|---|---|
| **metaso** | 简洁、深入 | 深度研究 | 全网 | 互动网页、文库、学术、图片 |
| **sensetime** | SenseNova-V6.5-Pro | — | 深度思考、联网 | 视频理解（视觉模型·别选） |
| deepseek/豆包/kimi/通义/智谱/元宝 | 待补 | — | 待补 | — |

> 商汤/秘塔为实测；其余 6 平台 selector 是推断值，`needs_verification: true`，待实测补全。

## 冻结记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 1 | 2026-12-10 | 首次冻结。模型/选项分离 + maintained 标记 + 占位报错范式。 |
