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
  const [tasks, setTasks] = useState<TaskLog[]>([])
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
    const [p, s, sc, g, br, t] = await Promise.allSettled([
      api.platforms(),
      api.sessions(),
      api.schedulerStatus(),
      api.gateStatus(),
      api.browserStatus(),
      api.tasks(),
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
    if (t.status === 'fulfilled') setTasks(t.value)
    else console.error('加载任务日志失败', t.reason)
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
            <TasksPanel tasks={tasks} />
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

function TasksPanel({ tasks }: {
  tasks: TaskLog[]
}) {
  useLang()
  // 明细：最新在前 + 平台/状态过滤 + 分页
  const [fp, setFp] = useState('')
  const [fs, setFs] = useState('')
  const [page, setPage] = useState(1)
  const PAGE = 50
  const desc = [...tasks].reverse()
  const filtered = desc.filter(
    (t) => (!fp || t.platform === fp) && (!fs || t.status === fs),
  )
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const cur = Math.min(page, pages)
  const rows = filtered.slice((cur - 1) * PAGE, cur * PAGE)
  const platforms = [...new Set(tasks.map((t) => t.platform))]
  const statuses = [...new Set(tasks.map((t) => t.status))]
  return (
    <div className="space-y-4">
      {/* 每轮明细日志 */}
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2">
            <ScrollText className="h-4 w-4" /> {t('tasks.detail')}
          </CardTitle>
          <div className="flex items-center gap-2">
            <select
              className="h-8 rounded-md border border-input bg-transparent px-2 text-xs"
              value={fp}
              onChange={(e) => { setFp(e.target.value); setPage(1) }}
            >
              <option value="">{t('tasks.allPlatforms')}</option>
              {platforms.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
            <select
              className="h-8 rounded-md border border-input bg-transparent px-2 text-xs"
              value={fs}
              onChange={(e) => { setFs(e.target.value); setPage(1) }}
            >
              <option value="">{t('tasks.allStatus')}</option>
              {statuses.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t('tasks.time')}</TableHead>
                <TableHead>{t('tasks.downstream')}</TableHead>
                <TableHead>{t('tasks.platform')}</TableHead>
                <TableHead>{t('tasks.status')}</TableHead>
                <TableHead className="text-right">{t('tasks.duration')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {filtered.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} className="py-10 text-center text-muted-foreground">
                    {t('tasks.noTasks')}
                  </TableCell>
                </TableRow>
              )}
              {rows.map((t) => (
                  <TableRow key={t.task_id}>
                    <TableCell className="whitespace-nowrap text-muted-foreground">
                      {new Date(t.ts * 1000).toLocaleString()}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">{t.consumer || '—'}</TableCell>
                    <TableCell>{t.platform}</TableCell>
                    <TableCell>
                      <Badge
                        variant={
                          t.status === 'done' ? 'success' : t.status === 'error' ? 'destructive' : 'secondary'
                        }
                        title={t.error || t.url || undefined}
                      >
                        {t.status}
                      </Badge>
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-right text-muted-foreground tabular-nums">
                      {t.duration_ms ? `${(t.duration_ms / 1000).toFixed(1)}s` : '—'}
                    </TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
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

