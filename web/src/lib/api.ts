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
  /** 会话槽（search / research / raw:平台）：一个 token 的搜索、研究各一个会话 */
  session: string
  /** 实际平台（由握手时的绑定决定） */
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
  /** 思考区 token（OpenAI completion_tokens_details.reasoning_tokens） */
  thinking_tokens?: number
  /** 引用来源条数（检索注入的信号） */
  sources_count?: number
  duration_ms?: number
  /** 下游身份（token/名字） */
  consumer?: string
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
  /** 思考区累计（OpenAI reasoning_tokens） */
  thinking_tokens: number
  /** 检索注入累计（引用来源估算） */
  retrieved_tokens: number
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

export interface ServiceEntry {
  platform: string
  model: string
  timeout: number
  models?: string[]
}
/** 服务（下游 search/research）→ 候选池 */
export interface Services {
  [kind: string]: { pool: ServiceEntry[] }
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
  setSettings: (s: Partial<Settings>) => j<Settings>('/api/settings', json(s)),
  services: () => j<Services>('/api/services'),
  setService: (kind: string, platform: string, model: string, timeout: number, on: boolean = true) =>
    j<Services>('/api/services', json({ kind, platform, model, timeout, on })),
  /** 某平台支持的模式（模型） */
  platformModels: (key: string) => j<PlatformModels>(`/api/platforms/${key}/models`),
  /** 保存某平台支持的模式（模型） */
  savePlatformModels: (key: string, models: { list: string[]; default: string; meta: Record<string, { desc: string; speed: string }> }) =>
    j<PlatformModels>(`/api/platforms/${key}/models`, json(models)),
  /** 重命名模式（同步修好服务引用） */
  renamePlatformModel: (key: string, old: string, newName: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/rename`, json({ old, new: newName })),
  /** 删除模式（正被服务引用时改到默认模式） */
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
  sessionBind: (s: { consumer: string; session: string; platform?: string; cid?: string; url?: string; name?: string }) =>
    j<Session>('/api/sessions/bind', json(s)),
  sessionUnbind: (consumer: string) =>
    j<{ ok: boolean; cleared: number }>('/api/sessions/unbind', json({ consumer })),
  /** 在浏览器里后台打开该会话（立即返回，不阻塞） */
  sessionOpen: (consumer: string, session: string) =>
    j<{ accepted: boolean; url: string }>('/api/sessions/open', json({ consumer, session })),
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
