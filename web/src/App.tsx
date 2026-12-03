import { useCallback, useEffect, useState } from 'react'
import { cn } from '@/lib/utils'
import { api, type Platform, type Session, type SchedulerStatus, type TaskLog } from '@/lib/api'
import PlatformCard from '@/components/PlatformCard'
import SessionsPanel from '@/components/SessionsPanel'

type Tab = 'overview' | 'sessions' | 'tasks' | 'settings'

export default function App() {
  const [tab, setTab] = useState<Tab>('overview')
  const [plats, setPlats] = useState<Platform[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [sched, setSched] = useState<SchedulerStatus | null>(null)
  const [tasks, setTasks] = useState<TaskLog[]>([])
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [p, s, sc, t] = await Promise.all([
        api.platforms(),
        api.sessions(),
        api.schedulerStatus(),
        api.tasks(),
      ])
      setPlats(p)
      setSessions(s)
      setSched(sc)
      setTasks(t)
    } catch (e) {
      console.error('加载失败', e)
    }
  }, [])

  useEffect(() => {
    refresh()
    const iv = setInterval(refresh, 5000) // 管理台：5s 自动刷新运行态
    return () => clearInterval(iv)
  }, [refresh])

  const onToggle = async (key: string, enabled: boolean) => {
    await api.setEnabled(key, enabled)
    refresh()
  }

  const tabs: { id: Tab; label: string }[] = [
    { id: 'overview', label: '📊 总览' },
    { id: 'sessions', label: '💬 会话' },
    { id: 'tasks', label: '📜 任务' },
    { id: 'settings', label: '⚙️ 设置' },
  ]

  return (
    <div className="min-h-screen">
      <header className="flex items-center gap-3 border-b border-[var(--line)] px-7 py-4">
        <h1 className="text-lg font-semibold">🧑‍🏫 外援老师管理台</h1>
        <span className="text-[13px] text-[var(--mut)]">MCP 控制面 · 仅管理，不承载对话</span>
        <nav className="ml-auto flex gap-1">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={cn(
                'rounded-lg px-3.5 py-2 text-sm',
                tab === t.id
                  ? 'bg-[var(--acc)]/15 text-[var(--acc)]'
                  : 'text-[var(--mut)] hover:bg-[var(--card)]',
              )}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-[1200px] px-5 py-6">
        {tab === 'overview' && (
          <div>
            <StatusBar sched={sched} plats={plats} />
            <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {plats.map((p) => (
                <PlatformCard
                  key={p.key}
                  platform={p}
                  onToggle={onToggle}
                  busy={busy}
                  setBusy={setBusy}
                  refresh={refresh}
                />
              ))}
            </div>
          </div>
        )}

        {tab === 'sessions' && (
          <SessionsPanel sessions={sessions} plats={plats} refresh={refresh} />
        )}

        {tab === 'tasks' && (
          <TasksPanel tasks={tasks} refresh={refresh} />
        )}

        {tab === 'settings' && <SettingsPanel refresh={refresh} />}
      </main>
    </div>
  )
}

function StatusBar({ sched, plats }: { sched: SchedulerStatus | null; plats: Platform[] }) {
  const logged = plats.filter((p) => p.logged_in).length
  const enabled = plats.filter((p) => p.enabled).length
  const cooling = Object.keys(sched?.cooling ?? {}).length
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <Stat label="平台总数" value={plats.length} />
      <Stat label="已登录" value={logged} ok={logged > 0} />
      <Stat label="已启用" value={enabled} ok={enabled > 0} />
      <Stat label="冷却中" value={cooling} warn={cooling > 0} />
    </div>
  )
}

function Stat({ label, value, ok, warn }: { label: string; value: number; ok?: boolean; warn?: boolean }) {
  return (
    <div className="rounded-xl border border-[var(--line)] bg-[var(--card)] p-4">
      <div className="text-xs text-[var(--mut)]">{label}</div>
      <div
        className={cn(
          'mt-1 text-2xl font-semibold',
          ok ? 'text-[var(--ok)]' : warn ? 'text-[var(--warn)]' : '',
        )}
      >
        {value}
      </div>
    </div>
  )
}

function TasksPanel({ tasks, refresh }: { tasks: TaskLog[]; refresh: () => void }) {
  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-base font-semibold">📜 任务日志</h2>
        <button
          className="rounded-lg border border-[var(--line)] px-3 py-1.5 text-[13px] hover:border-[var(--err)]"
          onClick={async () => {
            await api.tasksClear()
            refresh()
          }}
        >
          清空
        </button>
      </div>
      <div className="overflow-hidden rounded-xl border border-[var(--line)]">
        <table className="w-full text-sm">
          <thead className="bg-[var(--card)] text-left text-xs text-[var(--mut)]">
            <tr>
              <th className="px-4 py-2.5">时间</th>
              <th className="px-4 py-2.5">平台</th>
              <th className="px-4 py-2.5">提示词</th>
              <th className="px-4 py-2.5">状态</th>
              <th className="px-4 py-2.5">详情</th>
            </tr>
          </thead>
          <tbody>
            {tasks.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-[var(--mut)]">
                  暂无任务
                </td>
              </tr>
            )}
            {tasks.map((t) => (
              <tr key={t.task_id} className="border-t border-[var(--line)]">
                <td className="px-4 py-2 text-[var(--mut)]">
                  {new Date(t.ts * 1000).toLocaleTimeString()}
                </td>
                <td className="px-4 py-2">{t.platform}</td>
                <td className="max-w-[280px] truncate px-4 py-2">{t.prompt}</td>
                <td className="px-4 py-2">
                  <StatusBadge status={t.status} />
                </td>
                <td className="max-w-[240px] truncate px-4 py-2 text-[var(--mut)]">{t.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    done: 'text-[var(--ok)]',
    error: 'text-[var(--err)]',
    running: 'text-[var(--acc)]',
    pending: 'text-[var(--mut)]',
  }
  return <span className={cn('text-xs', map[status] ?? '')}>{status}</span>
}

function SettingsPanel({ refresh }: { refresh: () => void }) {
  const [s, setS] = useState<{ mode: string; cdp: string; min_interval: number; max_interval: number } | null>(null)
  const [browser, setBrowser] = useState<string>('')
  const [browsers, setBrowsers] = useState<string[]>([])

  useEffect(() => {
    api.settings().then(setS)
    api.browser().then((b) => {
      setBrowser(b.current)
      setBrowsers(b.available)
    })
  }, [])

  return (
    <div className="max-w-2xl space-y-5">
      <h2 className="text-base font-semibold">⚙️ 设置</h2>
      <Section title="浏览器">
        <div className="flex items-center gap-2">
          <select
            value={browser}
            onChange={(e) => setBrowser(e.target.value)}
            className="rounded-lg border border-[var(--line)] bg-[var(--card)] px-3.5 py-2 text-sm"
          >
            {browsers.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
          <button
            className="rounded-lg border border-[var(--line)] px-3.5 py-2 text-sm hover:border-[var(--acc)]"
            onClick={async () => {
              await api.setBrowser(browser)
              refresh()
            }}
          >
            切换
          </button>
        </div>
      </Section>
      <Section title="运行模式">
        {s && (
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={s.mode}
              onChange={(e) => setS({ ...s, mode: e.target.value })}
              className="rounded-lg border border-[var(--line)] bg-[var(--card)] px-3.5 py-2 text-sm"
            >
              <option value="persistent">persistent（自带 profile）</option>
              <option value="cdp">cdp（连真浏览器）</option>
            </select>
            <input
              className="w-[220px] rounded-lg border border-[var(--line)] bg-[var(--card)] px-3 py-2 text-sm"
              placeholder="CDP 地址 http://127.0.0.1:9222"
              value={s.cdp}
              onChange={(e) => setS({ ...s, cdp: e.target.value })}
            />
            <button
              className="rounded-lg border border-[var(--line)] px-3.5 py-2 text-sm hover:border-[var(--acc)]"
              onClick={async () => {
                await api.setSettings({ mode: s.mode, cdp: s.cdp })
                refresh()
              }}
            >
              保存模式
            </button>
          </div>
        )}
      </Section>
      <Section title="登录态">
        <div className="flex gap-2">
          <button
            className="rounded-lg border border-[var(--line)] px-3.5 py-2 text-sm hover:border-[var(--acc)]"
            onClick={async () => {
              const r = await api.exportState()
              alert('已导出: ' + r.path)
            }}
          >
            导出
          </button>
          <button
            className="rounded-lg border border-[var(--line)] px-3.5 py-2 text-sm hover:border-[var(--acc)]"
            onClick={async () => {
              const r = await api.importState()
              alert('已注入 ' + r.count + ' 个 cookie')
            }}
          >
            导入
          </button>
        </div>
      </Section>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-[var(--line)] bg-[var(--card)] p-4">
      <h3 className="mb-3 text-sm font-semibold text-[var(--mut)]">{title}</h3>
      {children}
    </div>
  )
}
