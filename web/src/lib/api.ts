// API 类型与客户端（对应 FastAPI 后端 /api/*）

export interface Platform {
  key: string
  name: string
  url: string
  logged_in: boolean
  enabled: boolean
  /** 该平台支持的模式（握手时选） */
  models?: string[]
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
  /** 绑定的上游平台（握手时定死） */
  platform: string
  /** 绑定的模式（握手时定死；平台无模式概念时为空） */
  model: string
  cid: string
  url: string
  /** 会话标题/简介（首轮提问自动生成） */
  title: string
  last_used: number
  /** 对话轮数 */
  rounds?: number
  /** 该会话累计 token 账（长期持久化） */
  tokens_in?: number
  tokens_out?: number
  cached_tokens?: number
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
  tier: string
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
}

export interface SchedulerStatus {
  cooling: Record<string, { remain: number; name: string }>
  sessions: number
}

/** 一次调用 = 一条用量日志（字段对齐 chat-clone 的 usage_log） */
export interface TaskLog {
  task_id: string
  platform: string
  status: string
  ts: number
  /** 总输入（含缓存部分） */
  tokens_in?: number
  /** 输出 */
  tokens_out?: number
  /** 前缀缓存命中（历史部分，上游复用） */
  cached_tokens?: number
  duration_ms?: number
  /** 下游身份（token/名字） */
  consumer?: string
  /** 上游模式（握手时定死） */
  model?: string
  /** 失败证据：异常类型+消息（成功为空） */
  error?: string
  /** 失败时的页面 URL */
  url?: string
}

/** 累计 token 统计（口径同 chat-clone usage_log 聚合） */
export interface UsageStats {
  message_count: number
  /** 总输入（含缓存） */
  tokens_in: number
  /** 输出 */
  tokens_out: number
  /** 前缀缓存命中 */
  cached_tokens: number
  /** cached_tokens / tokens_in */
  cache_hit_rate: number
  by_platform: Record<string, {
    message_count: number
    tokens_in: number
    tokens_out: number
    cached_tokens: number
  }>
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
  meta: Record<string, { desc?: string; speed?: string }>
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
  services: () => j<Record<string, never>>('/api/services'),
  /** 某平台支持的模式（模型） */
  platformModels: (key: string) => j<PlatformModels>(`/api/platforms/${key}/models`),
  /** 保存某平台支持的模式（模型） */
  savePlatformModels: (key: string, models: { list: string[]; default: string; meta: Record<string, { desc: string; speed: string }> }) =>
    j<PlatformModels>(`/api/platforms/${key}/models`, json(models)),
  /** 重命名模式 */
  renamePlatformModel: (key: string, old: string, newName: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/rename`, json({ old, new: newName })),
  /** 删除模式 */
  dropPlatformModel: (key: string, name: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  setEnabled: (platform: string, enabled: boolean) =>
    j<{ platform: string; enabled: boolean }>('/api/enabled', json({ platform, enabled })),
  checkLogin: (key: string) => j<{ key: string; logged_in: boolean }>(`/api/login/check?key=${key}`, { method: 'POST' }),
  startLogin: (key: string) => j<{ ok: boolean }>(`/api/login/start?key=${key}`, { method: 'POST' }),
  ask: (platform: string, prompt: string, conversation_id = '') =>
    j<AskResult>('/api/ask', json({ platform, prompt, conversation_id })),
  askSubmit: (platform: string, prompt: string, conversation_id = '', consumer = '') =>
    j<{ task_id: string }>('/api/ask/submit', json({ platform, prompt, conversation_id, consumer })),
  task: (tid: string) => j<TaskStatus>(`/api/task/${tid}`),
  checkAll: () => j<{ results: unknown[]; ok: unknown[]; need: unknown[] }>('/api/check_all', { method: 'POST' }),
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
  archivePlatforms: () => j<{ platforms: string[]; tiers: string[] }>('/api/archive/platforms'),
  archiveStart: (platform: string, tier: string, limit: number) =>
    j<{ job_id: string; platform: string; tier: string }>('/api/archive/start', {
      method: 'POST', body: JSON.stringify({ platform, tier, limit }),
    }),
  archiveStatus: () => j<{ jobs: ArchiveJob[] }>('/api/archive/status'),
  archiveRecords: (platform: string, limit: number) =>
    j<ArchiveRecord[]>('/api/archive/records?platform=' + encodeURIComponent(platform) + '&limit=' + limit),
  archiveExport: (platform: string, format: string) =>
    j<string>('/api/archive/export?platform=' + encodeURIComponent(platform) + '&format=' + format),
  tasks: () => j<TaskLog[]>('/api/tasks'),
  usage: () => j<UsageStats>('/api/usage'),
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
