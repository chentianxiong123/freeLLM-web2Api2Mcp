import { useState } from 'react'
import { api, type Platform, type Session } from '@/lib/api'

interface Props {
  sessions: Session[]
  plats: Platform[]
  refresh: () => void
}

export default function SessionsPanel({ sessions, plats, refresh }: Props) {
  const [consumer, setConsumer] = useState('default')
  const [platform, setPlatform] = useState('')
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')

  const bind = async () => {
    if (!platform) {
      alert('先选平台')
      return
    }
    await api.sessionBind({ consumer, platform, url, name })
    refresh()
  }

  return (
    <div>
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-base font-semibold">💬 会话池（强绑定 + 持久化）</h2>
        <button
          className="rounded-lg border border-[var(--line)] px-3 py-1.5 text-[13px] hover:border-[var(--err)]"
          onClick={async () => {
            if (!confirm('清空全部会话绑定？')) return
            await api.sessionClear()
            refresh()
          }}
        >
          清空
        </button>
      </div>

      {/* 绑定表单 */}
      <div className="mb-5 rounded-xl border border-[var(--line)] bg-[var(--card)] p-4">
        <h3 className="mb-3 text-sm font-semibold text-[var(--mut)]">绑定会话</h3>
        <div className="flex flex-wrap items-center gap-2">
          <input
            className="w-[120px] rounded-lg border border-[var(--line)] bg-[var(--bg)] px-3 py-2 text-sm"
            placeholder="consumer"
            value={consumer}
            onChange={(e) => setConsumer(e.target.value)}
          />
          <select
            className="rounded-lg border border-[var(--line)] bg-[var(--card)] px-3 py-2 text-sm"
            value={platform}
            onChange={(e) => setPlatform(e.target.value)}
          >
            <option value="">选平台</option>
            {plats.map((p) => (
              <option key={p.key} value={p.key}>
                {p.name}
              </option>
            ))}
          </select>
          <input
            className="w-[120px] rounded-lg border border-[var(--line)] bg-[var(--bg)] px-3 py-2 text-sm"
            placeholder="名称(可选)"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <input
            className="min-w-[240px] flex-1 rounded-lg border border-[var(--line)] bg-[var(--bg)] px-3 py-2 text-sm"
            placeholder="会话 URL（续接直跳）"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <button
            className="rounded-lg border border-[var(--line)] px-3.5 py-2 text-sm hover:border-[var(--acc)]"
            onClick={bind}
          >
            绑定
          </button>
        </div>
      </div>

      {/* 列表 */}
      <div className="overflow-hidden rounded-xl border border-[var(--line)]">
        <table className="w-full text-sm">
          <thead className="bg-[var(--card)] text-left text-xs text-[var(--mut)]">
            <tr>
              <th className="px-4 py-2.5">名称</th>
              <th className="px-4 py-2.5">consumer</th>
              <th className="px-4 py-2.5">平台</th>
              <th className="px-4 py-2.5">会话 URL</th>
              <th className="px-4 py-2.5">最近使用</th>
              <th className="px-4 py-2.5">操作</th>
            </tr>
          </thead>
          <tbody>
            {sessions.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-8 text-center text-[var(--mut)]">
                  暂无会话绑定
                </td>
              </tr>
            )}
            {sessions.map((s) => (
              <tr key={s.key} className="border-t border-[var(--line)]">
                <td className="px-4 py-2">{s.name || '—'}</td>
                <td className="px-4 py-2">{s.consumer}</td>
                <td className="px-4 py-2">{s.platform}</td>
                <td className="max-w-[300px] truncate px-4 py-2 text-[var(--mut)]">{s.url}</td>
                <td className="px-4 py-2 text-[var(--mut)]">
                  {new Date(s.last_used * 1000).toLocaleString()}
                </td>
                <td className="px-4 py-2">
                  <button
                    className="text-xs text-[var(--err)] hover:underline"
                    onClick={async () => {
                      await api.sessionUnbind(s.consumer, s.platform)
                      refresh()
                    }}
                  >
                    解绑
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
