import { useCallback, useEffect, useState } from 'react'
import { t, useLang } from '@/lib/i18n'
import { Activity, Archive, Bot, MessagesSquare, ScrollText, Settings } from 'lucide-react'
import { api, type BrowserStatus, type GateStatus, type Platform, type Session, type SchedulerStatus, type TaskLog } from '@/lib/api'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import OverviewTab from '@/components/OverviewTab'
import ArchivePanel from '@/components/ArchivePanel'
import SessionsPanel from '@/components/SessionsPanel'
import SettingsPanel from '@/components/SettingsPanel'

const TABS = ['overview', 'sessions', 'tasks', 'archive', 'settings'] as const
type Tab = (typeof TABS)[number]

/** 从 URL 路径读当前 tab（/sessions → sessions；未知路径回总览）。 */
function tabFromUrl(): Tab {
  const seg = window.location.pathname.replace(/^\//, '').split('/')[0]
  return (TABS as readonly string[]).includes(seg) ? (seg as Tab) : 'overview'
}

export default function App() {
  useLang()  // 订阅语言变化，切换时整树重渲染
  const [plats, setPlats] = useState<Platform[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [sched, setSched] = useState<SchedulerStatus | null>(null)
  const [gate, setGate] = useState<GateStatus | null>(null)
  const [browser, setBrowser] = useState<BrowserStatus | null>(null)
  const [tab, setTab] = useState<Tab>(tabFromUrl)

  // tab → URL（pushState，无刷新）：四个页面都用显式路径 /{tab}
  // 去重：Radix TabsTrigger 一次物理点击会在 onPointerDown + onClick 各触发一次，
  // 不去重会每次 push 两个 history entry（后退就得点两下）。
  const onTabChange = (v: string) => {
    setTab(v as Tab)
    const path = `/${v}`
    if (window.location.pathname !== path) {
      window.history.pushState(null, '', path)
    }
  }

  // URL → tab（前进/后退）；/ 统一归位到 /overview
  useEffect(() => {
    if (window.location.pathname === "/") {
      window.history.replaceState(null, "/", "/overview")
    }
    const onPop = () => setTab(tabFromUrl())
    window.addEventListener("popstate", onPop)
    return () => window.removeEventListener("popstate", onPop)
  }, [])

  const refresh = useCallback(async () => {
    // allSettled：任一接口失败只保留失败项，其余正常渲染。
    // 旧写法 Promise.all 一挂全挂——scheduler/status 曾 500，导致整页「平台总数」显示 0。
    const [p, s, sc, g, br] = await Promise.allSettled([
      api.platforms(),
      api.sessions(),
      api.schedulerStatus(),
      api.gateStatus(),
      api.browserStatus(),
    ])
    if (p.status === 'fulfilled') setPlats(p.value)
    else console.error('加载平台列表失败', p.reason)
    if (s.status === 'fulfilled') setSessions(s.value)
    else console.error('加载会话池失败', s.reason)
    if (sc.status === 'fulfilled') setSched(sc.value)
    else console.error('加载调度状态失败', sc.reason)
    if (g.status === 'fulfilled') setGate(g.value)
    else console.error('加载任务闸门状态失败', g.reason)
    if (br.status === 'fulfilled') setBrowser(br.value)
    else console.error('加载浏览器状态失败', br.reason)
  }, [])

  useEffect(() => {
    refresh()
    const iv = setInterval(refresh, 5000)
    return () => clearInterval(iv)
  }, [refresh])

  const onToggle = async (key: string, enabled: boolean) => {
    await api.setEnabled(key, enabled)
    refresh()
  }

  return (
    <div className="min-h-screen">
      <header className="border-b">
        <div className="mx-auto flex max-w-[1200px] items-center gap-3 px-5 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/15">
            <Bot className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-base font-semibold leading-tight">{t('app.title')}</h1>
            <p className="text-xs text-muted-foreground">{t('app.subtitle')}</p>
          </div>
          {/* 工作浏览器状态：常驻显示（未起是懒启动） */}
          {browser && (
            <div className="ml-auto flex items-center gap-2">
              <Badge variant={browser.running ? 'success' : 'muted'} className="gap-1.5">
                <span className={`h-1.5 w-1.5 rounded-full ${browser.running ? 'bg-emerald-500' : 'bg-muted-foreground'}`} />
                {t('app.browser')} {browser.running ? t('app.browserRunning') : t('app.browserStopped')}
                {browser.running && `${browser.pages.length} ${t('app.pages')}`}
              </Badge>
              {browser.running && (
                <Button variant="outline" size="sm"
                  onClick={async () => {
                    if (!confirm(t('app.closeBrowserConfirm'))) return
                    try { await api.browserStop(); refresh() } catch (e: any) { alert(t('app.closeFailed') + (e?.message || e)) }
                  }}>
                  {t('app.closeBrowser')}
                </Button>
              )}
            </div>
          )}
          {/* 全局任务闸门：同一时间只跑一类任务（问答 / 归档 / 检测 / 登录） */}
          {gate && gate.busy !== 'idle' && (
            <Badge variant="warning" className="gap-1.5">
              {gate.busy === 'chat' && `${t('gate.chat')} ${gate.chat_active}`}
              {gate.busy === 'archive' && t('gate.archive')}
              {gate.busy === 'inspect' && t('gate.inspect')}
              {gate.busy === 'login' && t('gate.login')}
            </Badge>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-[1200px] px-5 py-6">
        <Tabs value={tab} onValueChange={onTabChange}>
          <TabsList className="mb-5">
            <TabsTrigger value="overview" className="gap-1.5">
              <Activity className="h-4 w-4" /> {t('nav.overview')}
            </TabsTrigger>
            <TabsTrigger value="sessions" className="gap-1.5">
              <MessagesSquare className="h-4 w-4" /> {t('nav.sessions')}
            </TabsTrigger>
            <TabsTrigger value="tasks" className="gap-1.5">
              <ScrollText className="h-4 w-4" /> {t('nav.tasks')}
            </TabsTrigger>
            <TabsTrigger value="archive" className="gap-1.5">
              <Archive className="h-4 w-4" /> {t('nav.archive')}
            </TabsTrigger>
            <TabsTrigger value="settings" className="gap-1.5">
              <Settings className="h-4 w-4" /> {t('nav.settings')}
            </TabsTrigger>
          </TabsList>

          <TabsContent value="overview">
            <OverviewTab plats={plats} sched={sched} onToggle={onToggle} refresh={refresh} />
          </TabsContent>

          <TabsContent value="sessions">
            <SessionsPanel sessions={sessions} plats={plats} refresh={refresh} />
          </TabsContent>

          <TabsContent value="tasks">
            <TasksPanel />
          </TabsContent>

          <TabsContent value="archive">
            <ArchivePanel gate={gate} refresh={refresh} />
          </TabsContent>

          <TabsContent value="settings">
            <SettingsPanel refresh={refresh} />
          </TabsContent>
        </Tabs>
      </main>
    </div>
  )
}

function TasksPanel() {
  useLang()
  // 任务记录：本页自拉取（不进全局 5s 轮询；服务端默认只给最近 200 条）
  const [rows, setRows] = useState<TaskLog[]>([])
  const [errRows, setErrRows] = useState<TaskLog[]>([])
  const [loadErr, setLoadErr] = useState('')
  const [fp, setFp] = useState('')
  const [onlyErr, setOnlyErr] = useState(false)
  const [page, setPage] = useState(1)
  const PAGE = 50

  const load = useCallback(async () => {
    try {
      const [all, errs] = await Promise.all([
        api.tasks(200),
        api.tasks(200, 'error'),
      ])
      setRows(all)
      setErrRows(errs)
      setLoadErr('')
    } catch (e) {
      setLoadErr((e as Error).message)
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => { setPage(1) }, [fp, onlyErr])

  // 失败视图用服务端过滤结果；全部视图在最近 200 条内按平台过滤
  const base = onlyErr ? errRows : rows
  const filtered = base.filter((t) => !fp || t.platform === fp)
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const cur = Math.min(page, pages)
  const pageRows = filtered.slice((cur - 1) * PAGE, cur * PAGE)
  const platforms = [...new Set(rows.map((t) => t.platform))]
  const errCount = errRows.length

  const who = (t: TaskLog) => t.client_name || t.consumer || '—'

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <CardTitle className="flex items-center gap-2">
            <ScrollText className="h-4 w-4" /> {t('tasks.detail')}
            {errCount > 0 && (
              <Badge variant="destructive" className="tabular-nums">
                {errCount} {t('tasks.failed')}
              </Badge>
            )}
          </CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="h-8 rounded-md border border-input bg-transparent px-2 text-xs"
              value={fp}
              onChange={(e) => setFp(e.target.value)}
            >
              <option value="">{t('tasks.allPlatforms')}</option>
              {platforms.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
            <label className="flex cursor-pointer items-center gap-1.5 text-xs">
              <input
                type="checkbox"
                checked={onlyErr}
                onChange={(e) => setOnlyErr(e.target.checked)}
              />
              {t('tasks.onlyFailed')}
            </label>
            <Button variant="outline" size="sm" onClick={load}>{t('tasks.refresh')}</Button>
          </div>
        </CardHeader>
        <CardContent>
          {loadErr && (
            <p className="mb-3 text-xs text-destructive">{t('tasks.loadFailed')}{loadErr}</p>
          )}
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t('tasks.time')}</TableHead>
                <TableHead>{t('tasks.downstream')}</TableHead>
                <TableHead>{t('tasks.platform')}</TableHead>
                <TableHead>{t('tasks.status')}</TableHead>
                <TableHead className="hidden lg:table-cell">{t('tasks.errorCol')}</TableHead>
                <TableHead className="text-right">{t('tasks.duration')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filtered.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                    {t('tasks.noTasks')}
                  </TableCell>
                </TableRow>
              )}
              {pageRows.map((t) => (
                  <TableRow key={t.task_id}>
                    <TableCell className="whitespace-nowrap text-muted-foreground">
                      {new Date(t.ts * 1000).toLocaleString()}
                    </TableCell>
                    <TableCell className="whitespace-nowrap" title={t.consumer || ''}>
                      <span className="font-medium">{who(t)}</span>
                      {t.client_name && t.consumer && (
                        <span className="ml-1.5 font-mono text-[10px] text-muted-foreground">{t.consumer}</span>
                      )}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {t.platform}{t.model ? ` / ${t.model}` : ''}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          t.status === 'done' ? 'success' : t.status === 'error' ? 'destructive' : 'secondary'
                        }
                      >
                        {t.status}
                      </Badge>
                    </TableCell>
                    <TableCell className="hidden max-w-[320px] w-[320px] truncate lg:table-cell">
                      {t.error ? (
                        <span className="block truncate text-xs text-destructive" title={t.error}>
                          {t.error}
                        </span>
                      ) : (
                        <span className="text-xs text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-right text-muted-foreground tabular-nums">
                      {t.duration_ms ? `${(t.duration_ms / 1000).toFixed(1)}s` : '—'}
                    </TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
          {errCount === 0 && !loadErr && (
            <p className="mt-3 text-xs text-muted-foreground">{t('tasks.noErrors')}</p>
          )}
          {pages > 1 && (
            <div className="mt-3 flex items-center justify-end gap-2 text-xs text-muted-foreground">
              <span className="tabular-nums">{cur} / {pages} {t('tasks.pageOf')} · {filtered.length} {t('tasks.rows')}</span>
              <Button variant="outline" size="sm" disabled={cur <= 1} onClick={() => setPage(cur - 1)}>{t('tasks.prevPage')}</Button>
              <Button variant="outline" size="sm" disabled={cur >= pages} onClick={() => setPage(cur + 1)}>{t('tasks.nextPage')}</Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
