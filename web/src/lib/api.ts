// API 类型与客户端（对应 FastAPI 后端 /api/*）

export interface Platform {
  key: string
  name: string
  url: string
  logged_in: boolean
  verified: boolean
  enabled: boolean
}

export interface Settings {
  mode: string
  browser: string
  cdp: string
  min_interval: number
  max_interval: number
}

export interface BrowserInfo {
  current: string
  available: string[]
}

export interface AskResult {
  answer: string
  conversation_id: string
  platform: string
  cached: boolean
}

export interface TaskStatus {
  status: 'pending' | 'running' | 'done' | 'error'
  result?: AskResult
  error?: string
}

async function j<T>(url: string, opt?: RequestInit): Promise<T> {
  const r = await fetch(url, opt)
  if (!r.ok) {
    const text = await r.text().catch(() => '')
    throw new Error(text.slice(0, 200) || String(r.status))
  }
  return r.json() as Promise<T>
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export interface Session {
  key: string
  consumer: string
  platform: string
  cid: string
  url: string
  name: string
  last_used: number
  /** 这个会话被成功调用的次数（每次成功 bind +1） */
  calls?: number
  /** 首次绑定时间（判断会话年龄，过老可能已失效） */
  created_at?: number
}

export interface SchedulerStatus {
  cooling: Record<string, { remain: number; name: string }>
  sessions: number
  queue_busy: boolean
}

export interface TaskLog {
  task_id: string
  platform: string
  prompt: string
  status: string
  detail: string
  ts: number
  /** 累积输入字符数（会话历史 + 本轮新问题） */
  input_chars?: number
  /** 本轮答案字符数 */
  output_chars?: number
  /** 本轮输出 token 估算（按实际文本估） */
  output_tokens_est?: number
  /** 下游身份（token/名字），区分是谁在调 */
  consumer?: string
}

/** 累计 token 统计（口径同老分支：prompt=历史+新问题，cached=前缀缓存命中） */
export interface UsageStats {
  message_count: number
  /** 总输入（会话历史 + 本轮新问题） */
  prompt_tokens: number
  /** 前缀缓存命中部分（历史，上游复用） */
  cached_tokens: number
  /** 输出 */
  completion_tokens: number
  /** prompt + completion */
  total_tokens: number
  by_platform: Record<string, {
    message_count: number
    prompt_tokens: number
    cached_tokens: number
    completion_tokens: number
    total_tokens: number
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

export interface MindBind {
  platform: string
  model: string
  timeout: number
  models?: string[]
}
export interface Minds {
  [kind: string]: MindBind
}

export const api = {
  platforms: () => j<Platform[]>('/api/platforms'),
  browser: () => j<BrowserInfo>('/api/browser'),
  setBrowser: (value: string) => j<BrowserInfo>('/api/browser', json({ value })),
  settings: () => j<Settings>('/api/settings'),
  setSettings: (s: Partial<Settings>) => j<Settings>('/api/settings', json(s)),
  minds: () => j<Minds>('/api/minds'),
  setMind: (kind: string, platform: string, model: string, timeout: number) =>
    j<Minds>('/api/minds', json({ kind, platform, model, timeout })),
  setEnabled: (platform: string, enabled: boolean) =>
    j<{ platform: string; enabled: boolean }>('/api/enabled', json({ platform, enabled })),
  checkLogin: (key: string) => j<{ key: string; logged_in: boolean }>(`/api/login/check?key=${key}`, { method: 'POST' }),
  startLogin: (key: string) => j<{ ok: boolean }>(`/api/login/start?key=${key}`, { method: 'POST' }),
  ask: (platform: string, prompt: string, conversation_id = '') =>
    j<AskResult>('/api/ask', json({ platform, prompt, conversation_id })),
  askSubmit: (platform: string, prompt: string, conversation_id = '') =>
    j<{ task_id: string }>('/api/ask/submit', json({ platform, prompt, conversation_id })),
  task: (tid: string) => j<TaskStatus>(`/api/task/${tid}`),
  checkAll: () => j<{ results: unknown[]; ok: unknown[]; need: unknown[] }>('/api/check_all', { method: 'POST' }),
  exportState: () => j<{ ok: boolean; path: string }>('/api/state/export', { method: 'POST' }),
  importState: () => j<{ ok: boolean; count: number }>('/api/state/import', { method: 'POST' }),
  // 管理控制台
  sessions: () => j<Session[]>('/api/sessions'),
  sessionBind: (s: { consumer: string; platform: string; cid?: string; url?: string; name?: string }) =>
    j<Session>('/api/sessions/bind', json(s)),
  sessionUnbind: (consumer: string, platform: string) =>
    j<{ ok: boolean }>('/api/sessions/unbind', json({ consumer, platform })),
  /** 在浏览器里后台打开该会话（立即返回，不阻塞） */
  sessionOpen: (consumer: string, platform: string) =>
    j<{ accepted: boolean; url: string }>('/api/sessions/open', json({ consumer, platform })),
  sessionClear: () => j<{ cleared: number }>('/api/sessions/clear', { method: 'POST' }),
  schedulerStatus: () => j<SchedulerStatus>('/api/scheduler/status'),
  tasks: () => j<TaskLog[]>('/api/tasks'),
  usage: () => j<UsageStats>('/api/usage'),
  tasksClear: () => j<{ cleared: number }>('/api/tasks/clear', { method: 'POST' }),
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
}
