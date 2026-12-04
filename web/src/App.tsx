import { useCallback, useEffect, useState } from 'react'
import { Activity, Bot, MessagesSquare, ScrollText, Settings } from 'lucide-react'
import { api, type Platform, type Session, type SchedulerStatus, type TaskLog, type UsageStats } from '@/lib/api'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import OverviewTab from '@/components/OverviewTab'
import SessionsPanel from '@/components/SessionsPanel'
import SettingsPanel from '@/components/SettingsPanel'

const TABS = ['overview', 'sessions', 'tasks', 'settings'] as const
type Tab = (typeof TABS)[number]

/** 从 URL 路径读当前 tab（/sessions → sessions；未知路径回总览）。 */
function tabFromUrl(): Tab {
  const seg = window.location.pathname.replace(/^\//, '').split('/')[0]
  return (TABS as readonly string[]).includes(seg) ? (seg as Tab) : 'overview'
}

export default function App() {
  const [plats, setPlats] = useState<Platform[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [sched, setSched] = useState<SchedulerStatus | null>(null)
  const [tasks, setTasks] = useState<TaskLog[]>([])
  const [usage, setUsage] = useState<UsageStats | null>(null)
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
    try {
      const [p, s, sc, t, u] = await Promise.all([
        api.platforms(),
        api.sessions(),
        api.schedulerStatus(),
        api.tasks(),
        api.usage(),
      ])
      setPlats(p)
      setSessions(s)
      setSched(sc)
      setTasks(t)
      setUsage(u)
    } catch (e) {
      console.error('加载失败', e)
    }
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
            <h1 className="text-base font-semibold leading-tight">Web2MCP 控制台</h1>
            <p className="text-xs text-muted-foreground">网页版 LLM → MCP 工具 · 管理面</p>
          </div>
          <div className="ml-auto">
            <Badge variant="outline" className="gap-1.5">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              MCP 控制面
            </Badge>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1200px] px-5 py-6">
        <Tabs value={tab} onValueChange={onTabChange}>
          <TabsList className="mb-5">
            <TabsTrigger value="overview" className="gap-1.5">
              <Activity className="h-4 w-4" /> 总览
            </TabsTrigger>
            <TabsTrigger value="sessions" className="gap-1.5">
              <MessagesSquare className="h-4 w-4" /> 会话
            </TabsTrigger>
            <TabsTrigger value="tasks" className="gap-1.5">
              <ScrollText className="h-4 w-4" /> 任务
            </TabsTrigger>
            <TabsTrigger value="settings" className="gap-1.5">
              <Settings className="h-4 w-4" /> 设置
            </TabsTrigger>
          </TabsList>

          <TabsContent value="overview">
            <OverviewTab plats={plats} sched={sched} onToggle={onToggle} refresh={refresh} />
          </TabsContent>

          <TabsContent value="sessions">
            <SessionsPanel sessions={sessions} plats={plats} refresh={refresh} />
          </TabsContent>

          <TabsContent value="tasks">
            <TasksPanel tasks={tasks} usage={usage} refresh={refresh} />
          </TabsContent>

          <TabsContent value="settings">
            <SettingsPanel refresh={refresh} />
          </TabsContent>
        </Tabs>
      </main>
    </div>
  )
}

function TasksPanel({ tasks, usage, refresh }: {
  tasks: TaskLog[]
  usage: UsageStats | null
  refresh: () => void
}) {
  const n = (v: number | undefined) => (v ?? 0).toLocaleString()
  // cc-switch 公式：新输入 = tokens_in − cached_tokens（cached 是前缀缓存命中的历史部分）
  const newInput = Math.max(0, (usage?.tokens_in ?? 0) - (usage?.cached_tokens ?? 0))
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2">
          <ScrollText className="h-4 w-4" /> 任务日志
        </CardTitle>
        <Button
          variant="outline"
          size="sm"
          onClick={async () => {
            await api.tasksClear()
            refresh()
          }}
        >
          清空
        </Button>
      </CardHeader>
      <CardContent>
        {usage && (
          <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border bg-muted/40 px-3 py-2 text-xs">
            <span className="font-medium">累计 token</span>
            <span>新输入 <b>{n(newInput)}</b></span>
            <span>缓存 <b>{n(usage.cached_tokens)}</b></span>
            <span>输出 <b>{n(usage.tokens_out)}</b></span>
            <span className="text-muted-foreground">
              命中率 {((usage?.cache_hit_rate ?? 0) * 100).toFixed(0)}% · {usage.message_count ?? 0} 条消息
            </span>
          </div>
        )}
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>时间</TableHead>
              <TableHead>下游</TableHead>
              <TableHead>平台</TableHead>
              <TableHead>提示词</TableHead>
              <TableHead>状态</TableHead>
              <TableHead>输入</TableHead>
              <TableHead>缓存</TableHead>
              <TableHead>输出</TableHead>
              <TableHead>耗时</TableHead>
              <TableHead>详情</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tasks.length === 0 && (
              <TableRow>
                <TableCell colSpan={10} className="py-10 text-center text-muted-foreground">
                  暂无任务
                </TableCell>
              </TableRow>
            )}
            {tasks.map((t) => (
              <TableRow key={t.task_id}>
                <TableCell className="text-muted-foreground">
                  {new Date(t.ts * 1000).toLocaleTimeString()}
                </TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{t.consumer || '—'}</TableCell>
                <TableCell>{t.platform}</TableCell>
                <TableCell className="max-w-[280px] truncate">{t.prompt}</TableCell>
                <TableCell>
                  <Badge
                    variant={
                      t.status === 'done' ? 'success' : t.status === 'error' ? 'destructive' : 'secondary'
                    }
                  >
                    {t.status}
                  </Badge>
                </TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{n(t.tokens_in)}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{n(t.cached_tokens)}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{n(t.tokens_out)}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">
                  {t.duration_ms ? `${(t.duration_ms / 1000).toFixed(1)}s` : '—'}
                </TableCell>
                <TableCell className="max-w-[240px] truncate text-muted-foreground">{t.detail}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}
