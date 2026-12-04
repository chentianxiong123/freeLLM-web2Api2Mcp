import { useEffect, useState } from 'react'
import { Check, Pencil, Plus, Trash2, X } from 'lucide-react'
import { api, type Platform, type PlatformModels, type ServiceEntry } from '@/lib/api'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'

interface Props {
  platform: Platform | null
  open: boolean
  onOpenChange: (o: boolean) => void
  refresh: () => void
}

/** 下游暴露的服务（搜索 / 研究），各有一个平台候选池 */
const SERVICES: { kind: string; label: string }[] = [
  { kind: 'search', label: '搜索' },
  { kind: 'research', label: '研究' },
]

interface ModelRow {
  name: string
  desc: string
  speed: string
}

export default function PlatformDialog({ platform, open, onOpenChange, refresh }: Props) {
  const [rows, setRows] = useState<ModelRow[]>([])
  const [defaultModel, setDefaultModel] = useState('')
  const [services, setServices] = useState<Record<string, ServiceEntry | undefined>>({})
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameText, setRenameText] = useState('')
  const [adding, setAdding] = useState(false)
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const key = platform?.key ?? ''

  /** 拉服务候选池，只留本平台在各池里的条目（没有 = 不参与） */
  const reloadServices = async () => {
    const all = await api.services()
    const out: Record<string, ServiceEntry | undefined> = {}
    for (const k of Object.keys(all)) {
      out[k] = (all[k].pool ?? []).find((p) => p.platform === key)
    }
    setServices(out)
  }

  const load = async () => {
    if (!key) return
    setBusy(true)
    setErr('')
    try {
      const m = await api.platformModels(key)
      const list = m.list.map((name) => ({
        name,
        desc: m.meta?.[name]?.desc ?? '',
        speed: m.meta?.[name]?.speed ?? '',
      }))
      setRows(list)
      setDefaultModel(m.default || list[0]?.name || '')
      await reloadServices()
    } catch (e) {
      setErr('加载失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (open && key) {
      setMsg('')
      setRenaming(null)
      setAdding(false)
      load()
    }
  }, [open, key])

  const saveModels = async (next: ModelRow[], nextDefault: string) => {
    if (!key) return
    setBusy(true)
    setErr('')
    try {
      const meta: Record<string, { desc: string; speed: string }> = {}
      for (const r of next) meta[r.name] = { desc: r.desc, speed: r.speed }
      await api.savePlatformModels(key, { list: next.map((r) => r.name), default: nextDefault, meta })
      setRows(next)
      setDefaultModel(nextDefault)
      setMsg('已保存')
      refresh()
    } catch (e) {
      setErr('保存失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doRename = async (old: string) => {
    const nn = renameText.trim()
    if (!nn || nn === old) {
      setRenaming(null)
      return
    }
    setBusy(true)
    setErr('')
    try {
      await api.renamePlatformModel(key, old, nn)
      const next = rows.map((r) => (r.name === old ? { ...r, name: nn } : r))
      setRows(next)
      if (defaultModel === old) setDefaultModel(nn)
      setRenaming(null)
      setRenameText('')
      setMsg(`已重命名为「${nn}」`)
      refresh()
      // 重命名可能改了服务引用，拉回来
      await reloadServices()
    } catch (e) {
      setErr('重命名失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doDrop = async (name: string) => {
    if (!confirm(`删除模式「${name}」？正被服务引用的会改到默认模式。`)) return
    setBusy(true)
    setErr('')
    try {
      await api.dropPlatformModel(key, name)
      const next = rows.filter((r) => r.name !== name)
      setRows(next)
      if (defaultModel === name) setDefaultModel(next[0]?.name ?? '')
      setMsg(`已删除「${name}」`)
      refresh()
      await reloadServices()
    } catch (e) {
      setErr('删除失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doAdd = async () => {
    const n = newName.trim()
    if (!n) return
    if (rows.some((r) => r.name === n)) {
      setErr(`模式「${n}」已存在`)
      return
    }
    await saveModels([...rows, { name: n, desc: '', speed: '' }], defaultModel || n)
    setNewName('')
    setAdding(false)
  }

  /** 增/删本平台在某服务候选池中的席位：勾选=入池，取消=退池 */
  const applyService = async (kind: string, on: boolean, model?: string, timeout?: number) => {
    const cur = services[kind]
    setBusy(true)
    setErr('')
    try {
      await api.setService(
        kind, key,
        model ?? cur?.model ?? defaultModel,
        timeout ?? cur?.timeout ?? 90,
        on,
      )
      await load()
      setMsg(on
        ? `「${labelOf(kind)}」已加入本平台候选池`
        : `「${labelOf(kind)}」已退出本平台候选池`)
      refresh()
    } catch (e) {
      setErr('保存失败：' + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const labelOf = (kind: string) => SERVICES.find((m) => m.kind === kind)?.label ?? kind

  if (!platform) return null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {platform.name}
            <span className="text-xs font-normal text-muted-foreground">{platform.key}</span>
          </DialogTitle>
          <DialogDescription className="break-all">{platform.url}</DialogDescription>
          <div className="ml-auto flex gap-1.5">
            <Badge variant={platform.logged_in ? 'success' : 'muted'}>
              {platform.logged_in ? '已登录' : '未登录'}
            </Badge>
            <Badge variant={platform.enabled ? 'success' : 'muted'}>
              {platform.enabled ? '已启用' : '已停用'}
            </Badge>
          </div>
        </DialogHeader>

        {err && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{err}</div>}
        {msg && !err && <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-400">{msg}</div>}

        {/* ---- 支持的模式 ---- */}
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">支持的模式</h3>
            <Button variant="outline" size="sm" className="gap-1" onClick={() => setAdding(true)} disabled={busy}>
              <Plus className="h-3.5 w-3.5" /> 添加
            </Button>
          </div>

          {rows.length === 0 && !busy && (
            <div className="rounded-md border border-dashed py-4 text-center text-xs text-muted-foreground">
              该平台暂无模式，点「添加」新建
            </div>
          )}

          <div className="space-y-1.5">
            {rows.map((r) => {
              const isDefault = defaultModel === r.name
              const owners = SERVICES.filter((m) => services[m.kind]?.platform === key && services[m.kind]?.model === r.name)
              return (
                <div key={r.name} className="flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2">
                  {renaming === r.name ? (
                    <>
                      <Input
                        className="h-7 w-40"
                        value={renameText}
                        autoFocus
                        onChange={(e) => setRenameText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') doRename(r.name)
                          if (e.key === 'Escape') setRenaming(null)
                        }}
                      />
                      <Button size="sm" className="h-7 gap-1" onClick={() => doRename(r.name)} disabled={busy}>
                        <Check className="h-3.5 w-3.5" />
                      </Button>
                      <Button variant="ghost" size="sm" className="h-7" onClick={() => setRenaming(null)}>
                        <X className="h-3.5 w-3.5" />
                      </Button>
                    </>
                  ) : (
                    <>
                      <div className="flex min-w-[180px] items-center gap-1.5">
                        <button
                          className={`flex items-center gap-1.5 text-sm font-medium ${isDefault ? 'text-primary' : ''}`}
                          title="设为默认模式"
                          onClick={() => saveModels(rows, r.name)}
                        >
                          {isDefault
                            ? <Check className="h-3.5 w-3.5 shrink-0 text-primary" />
                            : <span className="inline-block h-3.5 w-3.5 shrink-0" />}
                          <span className="whitespace-nowrap">{r.name}</span>
                        </button>
                        {isDefault && <Badge variant="outline" className="shrink-0 text-[10px]">默认</Badge>}
                        {r.speed && (
                          <Badge variant={r.speed === 'fast' ? 'success' : r.speed === 'slow' ? 'warning' : 'muted'} className="shrink-0 text-[10px]">
                            {r.speed}
                          </Badge>
                        )}
                        {owners.map((o) => (
                          <Badge key={o.kind} variant="default" className="shrink-0 text-[10px]">{o.label}</Badge>
                        ))}
                      </div>
                      <Input
                        className="h-7 min-w-[140px] flex-1 text-xs"
                        placeholder="说明（可选）"
                        value={r.desc}
                        onChange={(e) => setRows(rows.map((x) => (x.name === r.name ? { ...x, desc: e.target.value } : x)))}
                        onBlur={() => saveModels(rows, defaultModel)}
                      />
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 w-7 p-0"
                        title="重命名"
                        onClick={() => { setRenaming(r.name); setRenameText(r.name) }}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                        title={rows.length <= 1 ? '删除（删完后该平台回到「无模式」态）' : '删除'}
                        onClick={() => doDrop(r.name)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </>
                  )}
                </div>
              )
            })}
          </div>

          {adding && (
            <div className="flex items-center gap-2 rounded-lg border border-dashed px-3 py-2">
              <Input
                className="h-8 w-40"
                placeholder="模式名，如 简洁"
                value={newName}
                autoFocus
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') doAdd()
                  if (e.key === 'Escape') { setAdding(false); setNewName('') }
                }}
              />
              <Button size="sm" className="h-8" onClick={doAdd} disabled={busy}>添加</Button>
              <Button variant="ghost" size="sm" className="h-8" onClick={() => { setAdding(false); setNewName('') }}>取消</Button>
            </div>
          )}
        </section>

        {/* ---- 服务候选池 ---- */}
        <section className="space-y-2">
          <h3 className="text-sm font-semibold">服务候选池</h3>
          <p className="text-xs text-muted-foreground">
            下游暴露「搜索 / 研究」两个服务，各有一个平台候选池。勾选「参与」把本平台加入该服务候选池。
          </p>
          {SERVICES.map((m) => {
            const cur = services[m.kind]
            const joined = !!cur
            return (
              <div key={m.kind} className="flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2">
                <span className="w-12 text-sm font-medium">{m.label}</span>
                <label className="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    className="h-4 w-4"
                    checked={joined}
                    disabled={busy}
                    onChange={(e) => applyService(m.kind, e.target.checked)}
                  />
                  参与
                </label>
                {joined ? (
                  <>
                    <select
                      className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
                      value={cur?.model ?? ''}
                      disabled={busy}
                      onChange={(e) => applyService(m.kind, true, e.target.value)}
                    >
                      {rows.map((r) => (
                        <option key={r.name} value={r.name}>{r.name}</option>
                      ))}
                    </select>
                    <Input
                      type="number"
                      className="h-8 w-24"
                      title="超时（秒）"
                      value={cur?.timeout ?? 0}
                      disabled={busy}
                      onChange={(e) => applyService(m.kind, true, undefined, Number(e.target.value))}
                    />
                  </>
                ) : (
                  <span className="text-xs text-muted-foreground">本平台不参与该服务</span>
                )}
              </div>
            )
          })}
        </section>
      </DialogContent>
    </Dialog>
  )
}

export type { PlatformModels }
