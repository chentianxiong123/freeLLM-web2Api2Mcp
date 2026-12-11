import { useEffect, useState } from 'react'
import { Check, Pencil, Plus, Trash2, X } from 'lucide-react'
import { api, type Platform, type PlatformModels } from '@/lib/api'
import { t, useLang } from '@/lib/i18n'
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
import { Select } from '@/components/ui/select'

interface Props {
  platform: Platform | null
  open: boolean
  onOpenChange: (o: boolean) => void
  refresh: () => void
}

interface ModelRow {
  name: string
  desc: string
  speed: string
  /** 维护中（未勾选 = 禁用项，选中会报错） */
  maintained: boolean
}

/** 一个选型维度行：type=toggle（可叠加开关）| single（维度内互斥单选范围） */
interface OptionRow {
  name: string
  type: 'toggle' | 'single'
  list: string[]
  default: string
  maintained: string[]
}

export default function PlatformDialog({ platform, open, onOpenChange, refresh }: Props) {
  useLang()
  const [rows, setRows] = useState<ModelRow[]>([])
  const [optRows, setOptRows] = useState<OptionRow[]>([])
  const [defaultModel, setDefaultModel] = useState('')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameText, setRenameText] = useState('')
  const [adding, setAdding] = useState(false)
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const key = platform?.key ?? ''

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
        maintained: (m.maintained ?? []).includes(name),
      }))
      setRows(list)
      setDefaultModel(m.default || list[0]?.name || '')
      const o = await api.platformOptions(key)
      setOptRows(Object.entries(o).map(([name, cfg]) => ({
        name,
        type: cfg.type === 'single' ? 'single' as const : 'toggle' as const,
        list: cfg.list ?? [],
        default: cfg.default ?? '',
        maintained: cfg.maintained ?? [],
      })))
    } catch (e) {
      setErr(t('plat.loadFailed') + (e as Error).message)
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
      await api.savePlatformModels(key, {
        list: next.map((r) => r.name),
        default: nextDefault,
        maintained: next.filter((r) => r.maintained).map((r) => r.name),
        meta,
      })
      setRows(next)
      setDefaultModel(nextDefault)
      setMsg(t('plat.saved'))
      refresh()
    } catch (e) {
      setErr(t('plat.saveFailed') + (e as Error).message)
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
      setMsg(t('plat.renamed').replace('{name}', nn))
      refresh()
    } catch (e) {
      setErr(t('plat.renameFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doDrop = async (name: string) => {
    if (!confirm(t('plat.deleteConfirm').replace('{name}', name))) return
    setBusy(true)
    setErr('')
    try {
      await api.dropPlatformModel(key, name)
      const next = rows.filter((r) => r.name !== name)
      setRows(next)
      if (defaultModel === name) setDefaultModel(next[0]?.name ?? '')
      setMsg(t('plat.deleted').replace('{name}', name))
      refresh()
    } catch (e) {
      setErr(t('plat.deleteFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doAdd = async () => {
    const n = newName.trim()
    if (!n) return
    if (rows.some((r) => r.name === n)) {
      setErr(t('plat.exists').replace('{name}', n))
      return
    }
    await saveModels([...rows, { name: n, desc: '', speed: '', maintained: true }], defaultModel || n)
    setNewName('')
    setAdding(false)
  }

  const saveOptions = async (next: OptionRow[]) => {
    if (!key) return
    // 禁用值拦截：默认选中了未维护值 → 不落盘（后端同口径再校验一次）
    for (const o of next) {
      if (o.default && o.maintained.length > 0 && !o.maintained.includes(o.default)) {
        setErr(t('plat.errDisabledDefault').replace('{name}', o.name))
        return
      }
    }
    setBusy(true)
    setErr('')
    try {
      await api.savePlatformOptions(key, {
        options: next.map((o) => ({
          name: o.name.trim(),
          type: o.type,
          list: o.list.map((x) => x.trim()).filter(Boolean),
          default: o.default,
          maintained: o.maintained,
        })),
      })
      setOptRows(next)
      setMsg(t('plat.saved'))
      refresh()
    } catch (e) {
      setErr(t('plat.saveFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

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
              {platform.logged_in ? t('plat.loggedInBadge') : t('plat.loggedOutBadge')}
            </Badge>
            <Badge variant={platform.enabled ? 'success' : 'muted'}>
              {platform.enabled ? t('plat.enabledBadge') : t('plat.disabledBadge')}
            </Badge>
          </div>
        </DialogHeader>

        {err && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{err}</div>}
        {msg && !err && <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-400">{msg}</div>}

        {/* ---- 支持的模式 ---- */}
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">{t('plat.modelsTitle')}</h3>
            <Button variant="outline" size="sm" className="gap-1" onClick={() => setAdding(true)} disabled={busy}>
              <Plus className="h-3.5 w-3.5" /> {t('plat.add')}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">
            {t('plat.modelsHint')}
          </p>

          {rows.length === 0 && !busy && (
            <div className="rounded-md border border-dashed py-4 text-center text-xs text-muted-foreground">
              {t('plat.noModels')}
            </div>
          )}

          <div className="space-y-1.5" role="radiogroup" aria-label={t('plat.modelsTitle')}>
            {rows.map((r) => {
              const isDefault = defaultModel === r.name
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
                        <label className={`flex cursor-pointer items-center gap-1.5 text-sm font-medium ${isDefault ? 'text-primary' : ''} ${r.maintained ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={r.maintained ? t('plat.setDefault') : t('plat.disabledValue')}>
                          <input
                            type="radio"
                            name={`model-${key}`}
                            className="h-3.5 w-3.5 accent-primary"
                            checked={isDefault}
                            disabled={!r.maintained && !isDefault}
                            onChange={() => { if (r.maintained) { setErr(''); saveModels(rows, r.name) } }}
                          />
                          <span className="whitespace-nowrap">{r.name}</span>
                        </label>
                        {isDefault && <Badge variant="outline" className="shrink-0 text-[10px]">{t('plat.current')}</Badge>}
                        {!r.maintained && <Badge variant="muted" className="shrink-0 text-[10px]">{t('plat.disabledValue')}</Badge>}
                        <label className="flex items-center gap-0.5 text-[10px]">
                          <input
                            type="checkbox"
                            className="h-3 w-3"
                            checked={r.maintained}
                            onChange={(e) => {
                              const checked = e.target.checked
                              if (!checked && isDefault) { setErr(t('plat.errDisabledCurrent')); return }
                              setErr('')
                              const next = rows.map((x) => (x.name === r.name ? { ...x, maintained: checked } : x))
                              setRows(next)
                              saveModels(next, defaultModel)
                            }}
                          />
                          <span className={r.maintained ? '' : 'text-destructive'}>{t('plat.maintained')}</span>
                        </label>
                        {r.speed && (
                          <Badge variant={r.speed === 'fast' ? 'success' : r.speed === 'slow' ? 'warning' : 'muted'} className="shrink-0 text-[10px]">
                            {r.speed}
                          </Badge>
                        )}
                      </div>
                      <Input
                        className="h-7 min-w-[140px] flex-1 text-xs"
                        placeholder={t('plat.descPlaceholder')}
                        value={r.desc}
                        onChange={(e) => setRows(rows.map((x) => (x.name === r.name ? { ...x, desc: e.target.value } : x)))}
                        onBlur={() => saveModels(rows, defaultModel)}
                      />
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 w-7 p-0"
                        title={t('plat.rename')}
                        onClick={() => { setRenaming(r.name); setRenameText(r.name) }}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                        title={rows.length <= 1 ? t('plat.deleteLastHint') : t('plat.delete')}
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
                placeholder={t('plat.namePlaceholder')}
                value={newName}
                autoFocus
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') doAdd()
                  if (e.key === 'Escape') { setAdding(false); setNewName('') }
                }}
              />
              <Button size="sm" className="h-8" onClick={doAdd} disabled={busy}>{t('plat.add')}</Button>
              <Button variant="ghost" size="sm" className="h-8" onClick={() => { setAdding(false); setNewName('') }}>{t('plat.cancel')}</Button>
            </div>
          )}
        </section>

        {/* ---- 选型维度：每个维度独立，维度间可叠加；toggle 可同时开，single 维度内单选 ---- */}
        <section className="space-y-2 border-t pt-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold">{t('plat.optionsTitle')}</h3>
            <Button
              variant="outline" size="sm" className="gap-1"
              onClick={() => {
                const n = prompt(t('plat.optionNamePrompt'))
                if (!n) return
                saveOptions([...optRows, { name: n, type: 'toggle', list: ['开', '关'], default: '关', maintained: ['开', '关'] }])
              }}
              disabled={busy}
            >
              <Plus className="h-3.5 w-3.5" /> {t('plat.add')}
            </Button>
          </div>
          <p className="text-xs text-muted-foreground">{t('plat.optionsHint')}</p>
          {optRows.length === 0 ? (
            <div className="rounded-md border border-dashed py-4 text-center text-xs text-muted-foreground">
              {t('plat.noModels')}
            </div>
          ) : (
          <div className="space-y-1.5">
            {optRows.map((o) => (
              <div key={o.name} className="space-y-2 rounded-lg border px-3 py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Input className="h-7 w-32 text-xs" value={o.name} disabled title={o.name} />
                  <Select className="h-7 px-1 text-xs" value={o.type}
                    onChange={(e) => saveOptions(optRows.map((x) => x.name === o.name ? { ...x, type: e.target.value as OptionRow['type'] } : x))}
                  >
                    <option value="toggle">{t('plat.optToggle')}</option>
                    <option value="single">{t('plat.optSingle')}</option>
                  </Select>
                  <Input
                    className="h-7 min-w-[100px] flex-1 text-xs"
                    placeholder={t('plat.optionValuesPlaceholder')}
                    value={o.list.join(', ')}
                    onChange={(e) => {
                      const list = e.target.value.split(',').map((x) => x.trim()).filter(Boolean)
                      saveOptions(optRows.map((x) => x.name === o.name
                        ? { ...x, list, default: list.includes(x.default) ? x.default : (list[0] ?? ''), maintained: x.maintained.filter((v) => list.includes(v)) }
                        : x))
                    }}
                  />
                  <Button
                    variant="ghost" size="sm" className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                    title={t('plat.delete')}
                    onClick={() => saveOptions(optRows.filter((x) => x.name !== o.name))}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
                {o.type === 'toggle' ? (
                  <div className="flex flex-wrap items-center gap-3 pl-1">
                    {o.list.map((v) => {
                      const m = o.maintained.includes(v)
                      const active = o.default === v
                      return (
                        <span key={v} className="flex items-center gap-1.5 text-xs">
                          <label className={`flex cursor-pointer items-center gap-1 ${m ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={m ? '' : t('plat.disabledValue')}>
                            <input
                              type="radio"
                              name={`opt-${key}-${o.name}`}
                              className="h-3 w-3 accent-primary"
                              checked={active}
                              disabled={!m && !active}
                              onChange={() => { if (m) saveOptions(optRows.map((x) => x.name === o.name ? { ...x, default: v } : x)) }}
                            />
                            <span className={active ? 'font-medium text-primary' : ''}>{v}</span>
                          </label>
                          <label className="flex items-center gap-0.5 text-[10px] text-muted-foreground">
                            <input
                              type="checkbox"
                              className="h-3 w-3"
                              checked={m}
                              onChange={(e) => {
                                const checked = e.target.checked
                                if (!checked && active) { setErr(t('plat.errDisabledDefault').replace('{name}', o.name)); return }
                                setErr('')
                                const maintained = checked ? [...o.maintained, v] : o.maintained.filter((x) => x !== v)
                                saveOptions(optRows.map((x) => x.name === o.name ? { ...x, maintained } : x))
                              }}
                            />
                            {t('plat.maintained')}
                          </label>
                          {!m && <Badge variant="muted" className="text-[10px]">{t('plat.disabledValue')}</Badge>}
                        </span>
                      )
                    })}
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-3 pl-1" role="radiogroup" aria-label={o.name}>
                    {o.list.map((v) => {
                      const m = o.maintained.includes(v)
                      const active = o.default === v
                      return (
                        <span key={v} className="flex items-center gap-1.5 text-xs">
                          <label className={`flex cursor-pointer items-center gap-1 ${m ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={m ? '' : t('plat.disabledValue')}>
                            <input
                              type="radio"
                              name={`opt-${key}-${o.name}`}
                              className="h-3.5 w-3.5 accent-primary"
                              checked={active}
                              disabled={!m && !active}
                              onChange={() => { if (m) saveOptions(optRows.map((x) => x.name === o.name ? { ...x, default: v } : x)) }}
                            />
                            <span className={active ? 'font-medium text-primary' : ''}>{v}</span>
                          </label>
                          <label className="flex items-center gap-0.5 text-[10px] text-muted-foreground">
                            <input
                              type="checkbox"
                              className="h-3 w-3"
                              checked={m}
                              onChange={(e) => {
                                const checked = e.target.checked
                                if (!checked && active) { setErr(t('plat.errDisabledDefault').replace('{name}', o.name)); return }
                                setErr('')
                                const maintained = checked ? [...o.maintained, v] : o.maintained.filter((x) => x !== v)
                                saveOptions(optRows.map((x) => x.name === o.name ? { ...x, maintained } : x))
                              }}
                            />
                            {t('plat.maintained')}
                          </label>
                          {!m && <Badge variant="muted" className="text-[10px]">{t('plat.disabledValue')}</Badge>}
                        </span>
                      )
                    })}
                  </div>
                )}
              </div>
            ))}
          </div>
          )}
        </section>
      </DialogContent>
    </Dialog>
  )
}

export type { PlatformModels }
