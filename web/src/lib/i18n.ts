/** 轻量 i18n：字典 + t() + 语言切换事件。无外部依赖。 */
import { useEffect, useState } from 'react'
export type Lang = 'zh-CN' | 'en'

const DICT: Record<string, { zh: string; en: string }> = {
  // 导航/通用
  'common.save': { zh: '保存', en: 'Save' },
  'common.confirm': { zh: '确定', en: 'Confirm' },
  'common.loading': { zh: '加载中…', en: 'Loading…' },
  'common.search': { zh: '搜索', en: 'Search' },
  'common.reset': { zh: '重置', en: 'Reset' },
  'common.refresh': { zh: '刷新', en: 'Refresh' },
  'common.clear': { zh: '清除', en: 'Clear' },
  'common.ofTotal': { zh: '共 {total} 条', en: '{total} total' },
  'common.pageUnit': { zh: '页', en: 'page' },
  'common.prevPage': { zh: '上一页', en: 'Prev' },
  'common.nextPage': { zh: '下一页', en: 'Next' },
  'common.firstPage': { zh: '首页', en: 'First' },
  'common.lastPage': { zh: '末页', en: 'Last' },
  'common.perPage': { zh: '每页条数', en: 'Per page' },
  'common.perPageOpt': { zh: '{n} 条/页', en: '{n}/page' },
  'common.sortAsc': { zh: '升序', en: 'Ascending' },
  'common.sortDesc': { zh: '降序', en: 'Descending' },
  'common.copy': { zh: '复制', en: 'Copy' },
  'common.copied': { zh: '已复制', en: 'Copied' },

  // 总览

  // 用量卡

  // 任务日志

  // 会话池

  // 设置
  'settings.listen': { zh: '服务监听', en: 'Server Listen' },
  'settings.local': { zh: '127.0.0.1（仅本地，推荐）', en: '127.0.0.1 (local only, recommended)' },
  'settings.all': { zh: '0.0.0.0（全网可访问）', en: '0.0.0.0 (all interfaces)' },
  'settings.listenHint': { zh: '改后需重启服务生效。全网监听会让同网段设备都能访问管理台和 MCP，仅在可信网络使用；命令行参数优先级更高。', en: 'Requires restart. All-interfaces exposes the console and MCP to your LAN; only use on trusted networks. CLI args take precedence.' },
  'settings.browser': { zh: '浏览器', en: 'Browser' },
  'settings.switch': { zh: '切换', en: 'Switch' },
  'settings.persistent': { zh: 'persistent（自带 profile）', en: 'persistent (own profile)' },
  'settings.cdp': { zh: 'cdp（连真浏览器）', en: 'cdp (connect to real browser)' },
  'settings.cdpAddr': { zh: 'CDP 地址 http://127.0.0.1:9222', en: 'CDP address http://127.0.0.1:9222' },
  'settings.headless': { zh: '无头模式', en: 'Headless' },
  'settings.behavior': { zh: '风控与运行参数', en: 'Rate Limits & Runtime' },
  'settings.minInterval': { zh: '最小间隔（秒）', en: 'Min interval (s)' },
  'settings.maxInterval': { zh: '最大间隔（秒）', en: 'Max interval (s)' },
  'settings.timeout': { zh: '等回答超时（秒）', en: 'Answer timeout (s)' },
  'settings.maxLog': { zh: '日志保留（条）', en: 'Log retention' },
  'settings.notify': { zh: '系统通知（总开关）', en: 'System notifications (master)' },
  'settings.notifyCaptcha': { zh: '验证码（需人工处理）', en: 'CAPTCHA (needs human)' },
  'settings.notifySuccess': { zh: '成功（默认静音）', en: 'Success (silent by default)' },
  'settings.notifyFailure': { zh: '失败', en: 'Failure' },
  'settings.appearance': { zh: '界面', en: 'Appearance' },
  'settings.theme': { zh: '主题', en: 'Theme' },
  'settings.light': { zh: '亮色', en: 'Light' },
  'settings.dark': { zh: '暗色', en: 'Dark' },
  'settings.systemTheme': { zh: '跟随系统', en: 'System' },
  'settings.language': { zh: '语言', en: 'Language' },
  'settings.zhCN': { zh: '简体中文', en: '简体中文' },
  'settings.en': { zh: 'English', en: 'English' },
  'settings.instant': { zh: '即时生效，无需重启', en: 'Applies instantly, no restart' },
  'settings.loginState': { zh: '登录态', en: 'Login State' },
  'settings.manageLogin': { zh: '管理登录态（细颗粒度）', en: 'Manage login state (granular)' },
  'settings.exportAll': { zh: '整包导出', en: 'Export all' },
  'settings.importAll': { zh: '整包导入', en: 'Import all' },
  'settings.exported': { zh: '已整包导出', en: 'Exported' },
  'settings.imported': { zh: '已整包注入', en: 'Imported' },
  'settings.cookies': { zh: '个 cookie', en: 'cookies' },
  'settings.security': { zh: '访问密码', en: 'Access Password' },
  'settings.password': { zh: '密码', en: 'Password' },
  'settings.passwordHint': { zh: '设置后，访问管理台与 MCP 需提供 Bearer token 或密码。留空 = 不启用。', en: 'When set, console and MCP require a Bearer token or password. Empty = disabled.' },
  'settings.passwordOff': { zh: '关闭密码验证', en: 'Disable password' },
  'settings.passwordOffHint': { zh: '关闭后任何人都能访问管理台和 MCP（仅可信网络使用）。', en: 'Anyone can then access console and MCP (trusted networks only).' },
  'settings.ipWhitelist': { zh: 'IP 白名单（逗号分隔，留空=不限）', en: 'IP allowlist (comma-separated, empty = any)' },
  'settings.mcpAuth': { zh: 'MCP 鉴权开关', en: 'MCP Auth Toggle' },
  'common.on': { zh: '开启', en: 'On' },
  'common.off': { zh: '关闭', en: 'Off' },
  'settings.mcpAuthHint': { zh: '开启后 /mcp 需 Bearer 密码（需先设置访问密码）。默认关闭，本机/pi 直接连无需密码。', en: 'When on, /mcp requires Bearer password (needs access password set first). Default off for local/pi direct connect.' },
  // App.tsx（header/tabs/任务/测试提问）
  'app.title': { zh: "AIweb2mcp 控制台", en: "AIweb2mcp Console" },
  'app.subtitle': { zh: "网页版 LLM → MCP 工具 · 管理面", en: "Web LLM → MCP tools · Admin" },
  'app.browser': { zh: "浏览器", en: "Browser" },
  'app.browserRunning': { zh: "运行中", en: "running" },
  'app.browserStopped': { zh: "未启动", en: "not started" },
  'app.pages': { zh: "个页面", en: "pages" },
  'app.closeBrowserConfirm': { zh: "关闭服务浏览器？下次用时自动再起。", en: "Close the service browser? It will auto-start on next use." },
  'app.closeBrowser': { zh: "关闭浏览器", en: "Close browser" },
  'app.closeFailed': { zh: "关闭失败：", en: "Close failed: " },
  'gate.chat': { zh: "问答中", en: "Asking" },
  'gate.archive': { zh: "归档进行中", en: "Archiving" },
  'gate.inspect': { zh: "登录检测中", en: "Login check" },
  'gate.login': { zh: "登录窗口开启中", en: "Login window open" },
  'nav.overview': { zh: "总览", en: "Overview" },
  'nav.sessions': { zh: "会话", en: "Sessions" },
  'nav.tasks': { zh: "任务", en: "Tasks" },
  'nav.archive': { zh: "归档", en: "Archive" },
  'nav.settings': { zh: "设置", en: "Settings" },
  'tasks.detail': { zh: "任务", en: "Tasks" },
  'tasks.failed': { zh: "失败", en: "failed" },
  'tasks.searchPh': { zh: "搜下游/平台/模型/错误…", en: "Search downstream/platform/model/error…" },
  'tasks.range': { zh: "全部时间", en: "All time" },
  'tasks.range1h': { zh: "近 1 小时", en: "Last hour" },
  'tasks.range24h': { zh: "近 24 小时", en: "Last 24h" },
  'tasks.range7d': { zh: "近 7 天", en: "Last 7 days" },
  'tasks.copyErr': { zh: "复制错误", en: "Copy error" },
  'tasks.copyOk': { zh: "错误已复制", en: "Error copied" },
  'tasks.statTotal': { zh: "共", en: "Total" },
  'tasks.statOk': { zh: "成功", en: "OK" },
  'tasks.statErr': { zh: "失败", en: "Failed" },
  'tasks.noMatch': { zh: "没有符合条件的记录，试试放宽筛选", en: "No records match — try loosening filters" },
  'tasks.onlyFailed': { zh: "只看失败", en: "Failed only" },
  'tasks.refresh': { zh: "刷新", en: "Refresh" },
  'tasks.errorCol': { zh: "错误", en: "Error" },
  'tasks.loadFailed': { zh: "加载失败：", en: "Load failed: " },
  'tasks.noErrors': { zh: "暂无失败记录 ✓", en: "No failures ✓" },
  'tasks.allPlatforms': { zh: "全部平台", en: "All platforms" },
  'tasks.allStatus': { zh: "全部状态", en: "All statuses" },
  'tasks.time': { zh: "时间", en: "Time" },
  'tasks.downstream': { zh: "下游", en: "Downstream" },
  'tasks.platform': { zh: "平台", en: "Platform" },
  'tasks.status': { zh: "状态", en: "Status" },
  'tasks.duration': { zh: "耗时", en: "Duration" },
  'tasks.noTasks': { zh: "暂无任务", en: "No tasks" },
  'tasks.pageOf': { zh: "页 ·", en: "of" },
  'tasks.rows': { zh: "条", en: "rows" },
  'tasks.prevPage': { zh: "上一页", en: "Prev" },
  'tasks.nextPage': { zh: "下一页", en: "Next" },

  // OverviewTab
  'overview.platforms': { zh: '平台总数', en: 'Platforms' },
  'overview.loggedIn': { zh: '已登录', en: 'Logged in' },
  'overview.enabled': { zh: '已启用', en: 'Enabled' },
  'overview.cooling': { zh: '冷却中', en: 'Cooling' },
  'overview.on': { zh: '启用中', en: 'On' },
  'overview.off': { zh: '已停用', en: 'Off' },
  'overview.loggedInBadge': { zh: '已登录', en: 'Logged in' },
  'overview.loggedOutBadge': { zh: '未登录', en: 'Not logged in' },
  'overview.details': { zh: '详情/编辑', en: 'Details' },
  'overview.disable': { zh: '停用', en: 'Disable' },
  'overview.enable': { zh: '启用', en: 'Enable' },
  'overview.login': { zh: '登录', en: 'Login' },
  'overview.check': { zh: '检测', en: 'Check' },
  'overview.loginOpened': { zh: '已打开 {name} 登录窗口，登录完关窗再点「检测」', en: 'Opened {name} login window. Close it after logging in, then click Check' },
  'overview.checkOk': { zh: '{name} 已登录 ✅', en: '{name} logged in ✅' },
  'overview.checkNo': { zh: '{name} 未登录 ⬜', en: '{name} not logged in ⬜' },

  // SessionsPanel
  'sessions.title': { zh: '会话池', en: 'Sessions' },
  'sessions.colTitle': { zh: '标题', en: 'Title' },
  'sessions.colToken': { zh: 'token', en: 'token' },
  'sessions.colPlatform': { zh: '平台/模式', en: 'Platform/Model' },
  'sessions.colRounds': { zh: '轮数', en: 'Rounds' },
  'sessions.colLastUsed': { zh: '最近使用', en: 'Last used' },
  'sessions.colActions': { zh: '操作', en: 'Actions' },
  'sessions.empty': { zh: '暂无会话绑定（下游握手后会出现在这里）', en: 'No session bindings yet (appears here after downstream handshake)' },
  'sessions.openTitle': { zh: '后台在浏览器里打开该会话（新开 tab，不阻塞）', en: 'Open this session in the browser in the background (new tab, non-blocking)' },
  'sessions.opened': { zh: '已提交，浏览器正在后台打开该会话', en: 'Submitted — the browser is opening this session in the background' },
  'sessions.openFailed': { zh: '打开失败：', en: 'Open failed: ' },
  'sessions.open': { zh: '打开', en: 'Open' },
  'sessions.deleteTitle': { zh: '删除该会话绑定（账仍保留）', en: 'Delete this session binding (account is kept)' },
  'sessions.deleteConfirm': { zh: '确定删除会话？\n\ntoken: {token}\n平台: {platform}\n标题: {title}\n\n注意：只删会话绑定，累计 token 账仍保留。\n下游需要重新握手才能再用。', en: 'Delete this session?\n\ntoken: {token}\nPlatform: {platform}\nTitle: {title}\n\nNote: only the binding is deleted; the cumulative token account is kept.\nThe downstream must re-handshake to use it again.' },
  'sessions.delete': { zh: '删除', en: 'Delete' },

  // ArchivePanel
  'archive.title': { zh: 'AIchat 归档', en: 'AIchat Archive' },
  'archive.platform': { zh: '平台', en: 'Platform' },
  'archive.noPlatform': { zh: '（无已适配平台）', en: '(no adapted platform)' },
  'archive.limit': { zh: '本次最多会话（0=不限）', en: 'Max sessions this run (0 = unlimited)' },
  'archive.start': { zh: '开始归档', en: 'Start archive' },
  'archive.export': { zh: '导出 JSONL', en: 'Export JSONL' },
  'archive.refresh': { zh: '刷新', en: 'Refresh' },
  'archive.started': { zh: '已启动归档：job={job}', en: 'Archive started: job={job}' },
  'archive.startFailed': { zh: '启动失败：', en: 'Start failed: ' },
  'archive.exportFailed': { zh: '导出失败：', en: 'Export failed: ' },
  'archive.busyOther': { zh: '当前有其它任务在跑（{busy}），归档暂不可用 —— 同一时间只允许一类任务。', en: 'Another task is running ({busy}); archiving unavailable — only one task type at a time.' },
  'archive.records': { zh: '已归档记录（{count}）', en: 'Archived records ({count})' },
  'archive.noRecords': { zh: '还没有归档记录', en: 'No archived records yet' },
  'archive.colTitle': { zh: '标题', en: 'Title' },
  'archive.colPlatform': { zh: '平台', en: 'Platform' },
  'archive.colMessages': { zh: '消息', en: 'Messages' },
  'archive.colSources': { zh: '来源', en: 'Sources' },
  'archive.colThinking': { zh: '思考段', en: 'Thinking' },
  'archive.colAnswerLen': { zh: '答案字数', en: 'Answer chars' },
  'archive.colExtract': { zh: '提取方式', en: 'Extraction' },
  'archive.jobProgress': { zh: '{platform} · 共 {total} · 完成 {done} · 跳过 {skipped} · 失败 {failed}', en: '{platform} · total {total} · done {done} · skipped {skipped} · failed {failed}' },

  'archive.partial': { zh: ' · 部分', en: ' · partial' },

  // PlatformDialog
  'plat.loggedInBadge': { zh: '已登录', en: 'Logged in' },
  'plat.loggedOutBadge': { zh: '未登录', en: 'Not logged in' },
  'plat.enabledBadge': { zh: '已启用', en: 'Enabled' },
  'plat.disabledBadge': { zh: '已停用', en: 'Disabled' },
  'plat.modelsTitle': { zh: '支持的模式', en: 'Supported models' },
  'plat.add': { zh: '添加', en: 'Add' },
  'plat.modelsHint': { zh: '模型 = 主体能力档（互斥单选，同一时刻只生效一个）。默认 = 运行时用的那个；未勾选维护的模型 = 禁用项。', en: 'Model = capability tier (mutually exclusive, one active). Default = runtime one; unmaintained = disabled.' },
  'plat.noModels': { zh: '该平台暂无模式，点「添加」新建', en: 'No models for this platform yet — click Add to create one' },
  'plat.maintained': { zh: '维护', en: 'maintained' },
  'plat.optionsTitle': { zh: '支持的选型（叠加开关）', en: 'Options (add-on switches)' },
  'plat.optionsHint': { zh: '选型叠加在模型上（可组合）；勾选 = 维护中可用，未勾选 = 禁用项（选中会报错）。默认值 = 运行时用的那个。', en: 'Options stack on the model (combinable); checked = maintained, unchecked = disabled. Default = the one used at runtime.' },
  'plat.optionNamePrompt': { zh: '选型名称（如：联网）', en: 'Option name (e.g. Web)' },
  'plat.optionValuesPlaceholder': { zh: '值，逗号分隔（如 开, 关）', en: 'Values, comma-separated (e.g. on, off)' },
  'plat.setDefault': { zh: '设为默认模式', en: 'Set as default model' },
  'plat.default': { zh: '默认', en: 'Default' },
  'plat.descPlaceholder': { zh: '说明（可选）', en: 'Description (optional)' },
  'plat.rename': { zh: '重命名', en: 'Rename' },
  'plat.delete': { zh: '删除', en: 'Delete' },
  'plat.deleteLastHint': { zh: '删除（删完后该平台回到「无模式」态）', en: 'Delete (platform returns to no-model state)' },
  'plat.namePlaceholder': { zh: '模式名，如 简洁', en: 'Model name, e.g. concise' },
  'plat.cancel': { zh: '取消', en: 'Cancel' },
  'plat.loadFailed': { zh: '加载失败：', en: 'Load failed: ' },
  'plat.saved': { zh: '已保存', en: 'Saved' },
  'plat.saveFailed': { zh: '保存失败：', en: 'Save failed: ' },
  'plat.renamed': { zh: '已重命名为「{name}」', en: 'Renamed to "{name}"' },
  'plat.renameFailed': { zh: '重命名失败：', en: 'Rename failed: ' },
  'plat.deleteConfirm': { zh: '删除模式「{name}」？', en: 'Delete model "{name}"?' },
  'plat.deleted': { zh: '已删除「{name}」', en: 'Deleted "{name}"' },
  'plat.deleteFailed': { zh: '删除失败：', en: 'Delete failed: ' },
  'plat.exists': { zh: '模式「{name}」已存在', en: 'Model "{name}" already exists' },

  // LoginStateDialog
  'login.title': { zh: '登录态管理', en: 'Login State' },
  'login.refresh': { zh: '刷新', en: 'Refresh' },
  'login.loading': { zh: '加载中…', en: 'Loading…' },
  'login.export': { zh: '导出', en: 'Export' },
  'login.import': { zh: '导入', en: 'Import' },
  'login.exported': { zh: '已导出 {key}：{count} 个 cookie → {path}', en: 'Exported {key}: {count} cookies → {path}' },
  'login.imported': { zh: '已导入 {count} 个 cookie', en: 'Imported {count} cookies' },
  'login.importFailed': { zh: '导入失败: ', en: 'Import failed: ' },
  'login.noCookies': { zh: '该平台无 cookie', en: 'No cookies for this platform' },
  'login.colName': { zh: '名称', en: 'Name' },
  'login.colDomain': { zh: '域', en: 'Domain' },
  'login.colValueLen': { zh: '值长度', en: 'Value len' },
  'login.colExpires': { zh: '过期', en: 'Expires' },
  'login.session': { zh: '会话', en: 'Session' },
  'login.phName': { zh: '名称', en: 'Name' },
  'login.phValue': { zh: '值', en: 'Value' },
  'login.phDomain': { zh: '域', en: 'Domain' },
  'login.save': { zh: '保存', en: 'Save' },
  'login.cancel': { zh: '取消', en: 'Cancel' },
  'login.cookieCount': { zh: '{count} cookie', en: '{count} cookies' },

  'login.addCookieBtn': { zh: '添加 cookie', en: 'Add cookie' },
  'login.vaultTitle': { zh: 'Cookie 保险箱（单平台多账号切换）', en: 'Cookie Vault (per-platform multi-account switching)' },
  'login.vaultHint': { zh: '切出 = 把当前该平台的登录态存成命名快照；切入 = 删光该平台旧 cookie 再导入快照（替换，不叠加），不影响其他平台。切入后需刷新页面或重新握手才生效。', en: 'Save = snapshot the platform login state under a name; Load = wipe the platform old cookies then import the snapshot (replace, not merge), other platforms unaffected. After loading, refresh the page or re-handshake for it to take effect.' },
  'login.vaultPick': { zh: '选择平台…', en: 'Pick platform…' },
  'login.vaultNamePh': { zh: '快照名（如 账号A）', en: 'Snapshot name (e.g. Account A)' },
  'login.vaultSave': { zh: '切出保存', en: 'Save snapshot' },
  'login.vaultSaved': { zh: '已切出 {key}/{name}：{count} 个 cookie', en: 'Saved {key}/{name}: {count} cookies' },
  'login.vaultNone': { zh: '该平台暂无快照', en: 'No snapshots for this platform' },
  'login.vaultSwitch': { zh: '切入', en: 'Load' },
  'login.vaultSwitchConfirm': { zh: '切入 {key}/{name}？当前该平台的 cookie 会被替换（不影响其他平台）。', en: 'Load {key}/{name}? Current cookies for this platform will be replaced (other platforms unaffected).' },
  'login.vaultSwitched': { zh: '已切入 {name}：移除 {removed} / 载入 {loaded}。请刷新页面或重新握手。', en: 'Loaded {name}: removed {removed} / loaded {loaded}. Refresh the page or re-handshake.' },
  'login.vaultSwitchFailed': { zh: '切入失败：', en: 'Load failed: ' },

}

let current: Lang = 'zh-CN'

export function setLang(lang: Lang) {
  current = lang
  document.documentElement.lang = lang
  window.dispatchEvent(new Event('languagechange'))
}

export function getLang(): Lang { return current }

/** t('key') — 未命中返回 key 本身，方便发现漏翻 */
export function t(key: string): string {
  const e = DICT[key]
  if (!e) return key
  return current === 'en' ? e.en : e.zh
}

/** 订阅语言变化，强制组件重渲染 */
export function useLang(): Lang {
  const [lang, setLangState] = useState<Lang>(current)
  useEffect(() => {
    const h = () => setLangState(current)
    window.addEventListener('languagechange', h)
    return () => window.removeEventListener('languagechange', h)
  }, [])
  return lang
}
