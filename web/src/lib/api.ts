// API 类型与客户端（对应 FastAPI 后端 /api/*）

export interface Platform {
  key: string
  name: string
  url: string
  logged_in: boolean
  enabled: boolean
}

export interface Settings {
  mode: string
  browser: string
  cdp: string
  min_interval: number
  max_interval: number
  timeout?: number
  headless?: boolean
  host?: string
  port?: number
  notify?: boolean
  notify_flags?: { notify: boolean; notify_captcha: boolean; notify_success: boolean; notify_failure: boolean }
  max_log?: number
  theme?: 'light' | 'dark' | 'system'
  language?: 'zh-CN' | 'en'
  password_set?: boolean
  password?: string
  mcp_auth?: string
  ip_whitelist?: string
}

export interface BrowserInfo {
  current: string
  available: string[]
}

export interface AskResult {
  answer: string
  conversation_id: string
  platform: string
}

export interface TaskStatus {
  status: 'pending' | 'running' | 'done' | 'error'
  result?: AskResult
  error?: string
}

/** 访问密码存 localStorage；每次请求带 Bearer */
export const getPassword = () => localStorage.getItem('aiweb2mcp_password') || ''
export const setPasswordLocal = (v: string) => {
  if (v) localStorage.setItem('aiweb2mcp_password', v)
  else localStorage.removeItem('aiweb2mcp_password')
}
function authHeaders(): Record<string, string> {
  const p = getPassword()
  return p ? { Authorization: `Bearer ${p}` } : {}
}

async function j<T>(url: string, opt?: RequestInit): Promise<T> {
  const r = await fetch(url, {
    ...opt,
    headers: { ...authHeaders(), ...(opt?.headers || {}) },
  })
  if (r.status === 401 && getPassword()) {
    setPasswordLocal('')  // 密码错了，清掉让重新输入
  }
  if (!r.ok) {
    const text = await r.text().catch(() => '')
    throw new Error(text.slice(0, 200) || String(r.status))
  }
  return r.json() as Promise<T>
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json', ...authHeaders() },
  body: JSON.stringify(body),
})

export interface Session {
  key: string
  /** 下游身份（token） */
  consumer: string
  /** 客户端自报名（握手时 agent 自报，如 pi；空=未自报） */
  client_name?: string
  /** 绑定的上游平台（握手时定死） */
  platform: string
  /** 绑定的模式（握手时定死；平台无模式概念时为空） */
  model: string
  /** 绑定的选型快照（握手时按控制台默认定死，如 {联网:'开'}；老会话可能缺失） */
  options?: Record<string, string>
  cid: string
  url: string
  /** 会话标题/简介（首轮提问自动生成） */
  title: string
  last_used: number
  /** 对话轮数 */
  rounds?: number
  /** 成功调用次数 */
  calls?: number
  /** 首次绑定时间（判断会话年龄，过老可能已失效） */
  created_at?: number
}

/** 全局任务闸门：同一时间只允许一类任务（问答 / 归档 / 登录检测） */
export interface GateStatus {
  busy: 'idle' | 'chat' | 'archive' | 'inspect' | 'login'
  chat_active: number
  archive_job: string
  inspect_active: boolean
  login_active: boolean
}


/** 归档记录（一行一个会话） */
export interface ArchiveSource {
  ref_id?: number | null
  title?: string
  url?: string
  snippet?: string
  date?: string
  publish_date?: string
  author?: string
  article_type?: string
}

export interface ArchiveMessage {
  role: 'user' | 'assistant' | string
  content?: string
  ts?: string
  thinking?: { type?: string; text?: string; duration_ms?: number; origin_refs?: number[] }[]
  sources?: ArchiveSource[]
}

export interface ArchiveRecord {
  schema_version?: number
  platform: string
  session_id: string
  title?: string
  url?: string
  created_at?: string
  updated_at?: string
  mode?: string
  model?: string
  messages?: ArchiveMessage[]
  extraction?: {
    source?: string
    strategy?: string
    complete?: boolean
    message_count?: number
    source_count?: number
  }
  capture_errors?: string[]
}

export interface ArchiveJob {
  job_id: string
  platform: string

  limit?: number
  status: 'running' | 'done' | 'failed' | string
  stage?: string
  total: number
  done: number
  skipped: number
  failed: number
  current?: string
  error?: string
  elapsed?: number
}

export interface BrowserStatus {
  running: boolean
  mode: string
  browser: string
  headless: boolean
  pages: { key: string; url: string; closed: boolean }[]
  aux_pages: { key: string; url: string; closed: boolean }[]
}

export interface SchedulerStatus {
  cooling: Record<string, { remain: number; name: string }>
  sessions: number
}

/** 一次调用 = 一条任务日志（运维事实，无 token；用量统计在归档时做） */
export interface TaskLog {
  task_id: string
  platform: string
  status: string
  ts: number
  duration_ms?: number
  /** 下游身份（token/名字） */
  consumer?: string
  /** 客户端自报名（握手时 agent 自报；空=未自报，前端回退显示 token） */
  client_name?: string
  /** 上游模式（握手时定死） */
  model?: string
  /** 失败证据：异常类型+消息（成功为空） */
  error?: string
  /** 失败时的页面 URL */
  url?: string
}

/** 任务分页响应（服务端筛选/搜索/排序/分页） */
export interface TaskPage {
  items: TaskLog[]
  total: number
  page: number
  page_size: number
  pages: number
  stats: { total: number; error: number; done: number }
  filtered_stats: { total: number; error: number; done: number; avg_duration_ms: number; max_duration_ms: number }
  options: { platforms: string[]; statuses: string[]; models: string[]; client_names: string[]; consumers: string[] }
}

export interface TaskQuery {
  page?: number
  pageSize?: number
  status?: string
  platform?: string
  q?: string
  since?: number
  until?: number
  clientName?: string
  consumer?: string
  model?: string
  minDurationMs?: number
  sort?: 'ts' | 'duration_ms'
  order?: 'asc' | 'desc'
}

export interface TaskClearReq {
  mode: 'all' | 'filtered' | 'before'
  before?: number
  confirm?: string
  status?: string
  platform?: string
  q?: string
  since?: number
  until?: number
  clientName?: string
  consumer?: string
  model?: string
  minDurationMs?: number
}

/** 平台级 cookie 明细（细颗粒度登录态面板） */
export interface PlatformCookieInfo {
  platform: string
  name: string
  host: string
  count: number
  cookies: { name: string; domain: string; path: string; expires: number | null; value_len: number }[]
}

/** 某平台支持的模式（模型）配置 */
export interface PlatformModels {
  list: string[]
  default: string
  maintained: string[]
  meta: Record<string, { desc?: string; speed?: string }>
  /** 驱动内部 CSS 选择器（UI 不改，只展示） */
  selector?: string
}

/** 某平台支持的一个选型维度配置（toggle=可叠加开关 / single=维度内互斥单选） */
export interface PlatformOption {
  type: 'toggle' | 'single'
  list: string[]
  default: string
  maintained: string[]
  /** 驱动内部 CSS 选择器（UI 不改，只展示） */
  selector?: string
}

export const api = {
  platforms: () => j<Platform[]>('/api/platforms'),
  browser: () => j<BrowserInfo>('/api/browser'),
  setBrowser: (value: string) => j<BrowserInfo>('/api/browser', json({ value })),
  settings: () => j<Settings>('/api/settings'),
  login: (password: string) => j<{ ok: boolean }>('/api/login', json({ password })),
  setSettings: (s: Partial<Settings>) => j<Settings>('/api/settings', json(s)),
  /** 某平台支持的模式（模型） */
  platformModels: (key: string) => j<PlatformModels>(`/api/platforms/${key}/models`),
  /** 保存某平台支持的模式（模型） */
  savePlatformModels: (key: string, models: { list: string[]; default: string; maintained: string[]; meta: Record<string, { desc: string; speed: string }> }) =>
    j<PlatformModels>(`/api/platforms/${key}/models`, json(models)),
  /** 重命名模式 */
  renamePlatformModel: (key: string, old: string, newName: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/rename`, json({ old, new: newName })),
  /** 删除模式 */
  dropPlatformModel: (key: string, name: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  /** 某平台支持的选型（叠加开关） */
  platformOptions: (key: string) => j<Record<string, PlatformOption>>(`/api/platforms/${key}/options`),
  /** 保存某平台支持的选型（叠加开关） */
  savePlatformOptions: (key: string, options: { options: { name: string; type: 'toggle' | 'single'; list: string[]; default: string; maintained: string[] }[] }) =>
    j<Record<string, PlatformOption>>(`/api/platforms/${key}/options`, json(options)),
  setEnabled: (platform: string, enabled: boolean) =>
    j<{ platform: string; enabled: boolean }>('/api/enabled', json({ platform, enabled })),
  checkLogin: (key: string) => j<{ key: string; logged_in: boolean }>(`/api/login/check?key=${key}`, { method: 'POST' }),
  startLogin: (key: string) => j<{ ok: boolean }>(`/api/login/start?key=${key}`, { method: 'POST' }),
  task: (tid: string) => j<TaskStatus>(`/api/task/${tid}`),
  exportState: () => j<{ ok: boolean; path: string }>('/api/state/export', { method: 'POST' }),
  importState: () => j<{ ok: boolean; count: number }>('/api/state/import', { method: 'POST' }),
  // 管理控制台
  sessions: () => j<Session[]>('/api/sessions'),
  /** 在浏览器里后台打开该会话（立即返回，不阻塞） */
  sessionOpen: (consumer: string) =>
    j<{ accepted: boolean; url: string }>('/api/sessions/open', json({ consumer })),
  /** 删除单个会话（按 token）；账是历史事实不删 */
  sessionDelete: (consumer: string) =>
    j<{ ok: boolean }>('/api/sessions/delete', json({ consumer })),
  schedulerStatus: () => j<SchedulerStatus>('/api/scheduler/status'),
  gateStatus: () => j<GateStatus>('/api/gate/status'),
  browserStatus: () => j<BrowserStatus>('/api/browser/status'),
  browserStop: () => j<{ ok: boolean; running: boolean }>('/api/browser/stop', { method: 'POST' }),
  archivePlatforms: () => j<{ platforms: string[] }>('/api/archive/platforms'),
  archiveStart: (platform: string, limit: number) =>
    j<{ job_id: string; platform: string }>('/api/archive/start', {
      method: 'POST', body: JSON.stringify({ platform, limit }),
    }),
  archiveStatus: () => j<{ jobs: ArchiveJob[] }>('/api/archive/status'),
  archiveRecords: (platform: string, limit: number) =>
    j<ArchiveRecord[]>('/api/archive/records?platform=' + encodeURIComponent(platform) + '&limit=' + limit),
  archiveExport: (platform: string, format: string) =>
    j<string>('/api/archive/export?platform=' + encodeURIComponent(platform) + '&format=' + format),
  tasks: (query: TaskQuery = {}) => {
    const p = new URLSearchParams()
    p.set('page', String(query.page ?? 1))
    p.set('page_size', String(query.pageSize ?? 50))
    if (query.status) p.set('status', query.status)
    if (query.platform) p.set('platform', query.platform)
    if (query.q?.trim()) p.set('q', query.q.trim())
    if (query.since) p.set('since', String(query.since))
    if (query.until) p.set('until', String(query.until))
    if (query.clientName) p.set('client_name', query.clientName)
    if (query.consumer) p.set('consumer', query.consumer)
    if (query.model) p.set('model', query.model)
    if (query.minDurationMs) p.set('min_duration_ms', String(query.minDurationMs))
    if (query.sort) p.set('sort', query.sort)
    if (query.order) p.set('order', query.order)
    return j<TaskPage>(`/api/tasks?${p.toString()}`)
  },
  tasksExport: async (query: TaskQuery = {}) => {
    const p = new URLSearchParams()
    if (query.status) p.set('status', query.status)
    if (query.platform) p.set('platform', query.platform)
    if (query.q?.trim()) p.set('q', query.q.trim())
    if (query.since) p.set('since', String(query.since))
    if (query.until) p.set('until', String(query.until))
    if (query.clientName) p.set('client_name', query.clientName)
    if (query.consumer) p.set('consumer', query.consumer)
    if (query.model) p.set('model', query.model)
    if (query.minDurationMs) p.set('min_duration_ms', String(query.minDurationMs))
    const rows = await j<TaskLog[]>(`/api/tasks/export?${p.toString()}`)
    const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `tasks-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.json`
    a.click()
    URL.revokeObjectURL(url)
  },
  tasksClearPreview: (req: TaskClearReq) => j<{ matched: number; total: number }>('/api/tasks/clear-preview', json({
    mode: req.mode, before: req.before ?? 0, confirm: req.confirm ?? '',
    status: req.status ?? '', platform: req.platform ?? '', q: req.q ?? '',
    since: req.since ?? 0, until: req.until ?? 0, client_name: req.clientName ?? '',
    consumer: req.consumer ?? '', model: req.model ?? '', min_duration_ms: req.minDurationMs ?? 0,
  })),
  tasksClear: (req: TaskClearReq) => j<{ deleted: number; remaining: number }>('/api/tasks/clear', json({
    mode: req.mode, before: req.before ?? 0, confirm: req.confirm ?? '',
    status: req.status ?? '', platform: req.platform ?? '', q: req.q ?? '',
    since: req.since ?? 0, until: req.until ?? 0, client_name: req.clientName ?? '',
    consumer: req.consumer ?? '', model: req.model ?? '', min_duration_ms: req.minDurationMs ?? 0,
  })),
  // 细颗粒度：per-platform 登录态
  statePlatforms: () => j<{ ok: boolean; platforms: PlatformCookieInfo[] }>('/api/state/platforms'),
  exportPlatform: (key: string) =>
    j<{ ok: boolean; path: string; count: number }>(`/api/state/export-platform?key=${key}`, { method: 'POST' }),
  importPlatform: (key: string) =>
    j<{ ok: boolean; count: number; error?: string }>(`/api/state/import-platform?key=${key}`, { method: 'POST' }),
  cookieDelete: (key: string, name: string, domain: string) =>
    j<{ ok: boolean }>('/api/state/cookie/delete', json({ key, name, domain })),
  cookieAdd: (key: string, name: string, value: string, domain: string, path = '/') =>
    j<{ ok: boolean }>('/api/state/cookie/add', json({ key, name, value, domain, path })),
  // Cookie 保险箱：单平台多账号命名快照 + 替换式切换
  vaultSave: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; count: number; path: string }>('/api/state/vault/save', { method: 'POST', ...json({ key, name }) }),
  vaultList: (key: string) =>
    j<{ ok: boolean; key: string; vaults: { name: string; count: number; mtime: number }[] }>(`/api/state/vault/list?key=${encodeURIComponent(key)}`),
  vaultSwitch: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; removed: number; loaded: number; need_reload: boolean; error?: string }>('/api/state/vault/switch', { method: 'POST', ...json({ key, name }) }),
  vaultDelete: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; error?: string }>('/api/state/vault/delete', { method: 'POST', ...json({ key, name }) }),
}
