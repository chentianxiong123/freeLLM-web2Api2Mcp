import { cn } from '@/lib/utils'
import type { Platform } from '@/lib/api'

interface Props {
  platform: Platform
  onToggle: (key: string, enabled: boolean) => Promise<void>
  busy: boolean
  setBusy: (b: boolean) => void
  refresh: () => void
}

export default function PlatformCard({ platform, onToggle, busy, setBusy, refresh }: Props) {
  const p = platform
  const check = async () => {
    setBusy(true)
    try {
      const r = await fetch(`/api/login/check?key=${p.key}`, { method: 'POST' })
      const d = await r.json()
      alert(d.logged_in ? `${p.name} 已登录 ✅` : `${p.name} 未登录 ⬜`)
    } finally {
      setBusy(false)
      refresh()
    }
  }
  const startLogin = async () => {
    const r = await fetch(`/api/login/start?key=${p.key}`, { method: 'POST' })
    if (r.ok) alert(`已打开 ${p.name} 登录窗口，登录完关窗再点「检测」`)
  }

  return (
    <div className="rounded-xl border border-[var(--line)] bg-[var(--card)] p-4">
      <div className="mb-1 flex items-center justify-between">
        <h3 className="text-base font-semibold">{p.name}</h3>
        <span className="text-xs text-[var(--mut)]">{p.key}</span>
      </div>
      <div className="mb-3 break-all text-xs text-[var(--mut)]">{p.url}</div>

      <div className="mb-3 flex flex-wrap gap-2">
        <Badge ok={p.enabled}>{p.enabled ? '🟢 启用' : '🔴 停用'}</Badge>
        <Badge ok={p.logged_in}>{p.logged_in ? '✅ 已登录' : '⬜ 未登录'}</Badge>
        <Badge ok={p.verified}>{p.verified ? '🔧 已验证' : '⚠️ 未验证'}</Badge>
      </div>

      <div className="flex flex-wrap gap-2">
        <button
          className="rounded-lg border border-[var(--line)] px-3 py-1.5 text-[13px] hover:border-[var(--acc)]"
          onClick={() => onToggle(p.key, !p.enabled)}
        >
          {p.enabled ? '⏸ 停用' : '▶ 启用'}
        </button>
        <button
          className="rounded-lg border border-[var(--line)] px-3 py-1.5 text-[13px] hover:border-[var(--acc)]"
          onClick={startLogin}
        >
          🔑 登录
        </button>
        <button
          className="rounded-lg border border-[var(--line)] px-3 py-1.5 text-[13px] hover:border-[var(--acc)] disabled:opacity-50"
          disabled={busy}
          onClick={check}
        >
          {busy ? '检测中…' : '🔍 检测'}
        </button>
      </div>
    </div>
  )
}

function Badge({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <span
      className={cn(
        'rounded-full px-2.5 py-0.5 text-xs',
        ok ? 'bg-[rgba(47,191,113,.15)] text-[var(--ok)]' : 'bg-[rgba(139,147,163,.15)] text-[var(--mut)]',
      )}
    >
      {children}
    </span>
  )
}
