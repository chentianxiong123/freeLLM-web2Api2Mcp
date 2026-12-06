import { useEffect, useState } from 'react'
import {
  ChevronDown,
  ChevronRight,
  Download,
  Upload,
  Trash2,
  Plus,
  RefreshCw,
  KeyRound,
} from 'lucide-react'
import { api, type PlatformCookieInfo } from '@/lib/api'
type VaultInfo = { name: string; count: number; mtime: number }
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

interface Props {
  open: boolean
  onOpenChange: (o: boolean) => void
}

/**
 * 细颗粒度登录态面板（弹窗）。
 * 列表：每平台 cookie 数 → 展开看 cookie 明细 → 可逐个删除 / 手动加 cookie。
 * 支持 per-platform 导出/导入（不整包）。
 */
export default function LoginStateDialog({ open, onOpenChange }: Props) {
  const [plats, setPlats] = useState<PlatformCookieInfo[]>([])
  const [expanded, setExpanded] = useState<string | null>(null)
  const [addKey, setAddKey] = useState<string | null>(null)
  const [n, setN] = useState('')
  const [v, setV] = useState('')
  const [d, setD] = useState('')
  const [busy, setBusy] = useState(false)
  // Cookie 保险箱：单平台多账号命名快照 + 替换式切换
  const [vaultKey, setVaultKey] = useState<string>('')
  const [vaultName, setVaultName] = useState('')
  const [vaults, setVaults] = useState<VaultInfo[]>([])

  const loadVaults = async (key: string) => {
    if (!key) { setVaults([]); return }
    const r = await api.vaultList(key)
    setVaults(r.vaults ?? [])
  }

  const load = async () => {
    setBusy(true)
    try {
      const r = await api.statePlatforms()
      setPlats(r.platforms ?? [])
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (open) load()
  }, [open])

  const doExport = async (key: string) => {
    const r = await api.exportPlatform(key)
    alert(`已导出 ${key}：${r.count} 个 cookie → ${r.path}`)
  }

  const doImport = async (key: string) => {
    const r = await api.importPlatform(key)
    alert(r.ok ? `已导入 ${r.count} 个 cookie` : `导入失败: ${r.error}`)
    load()
  }

  const doDel = async (key: string, name: string, domain: string) => {
    await api.cookieDelete(key, name, domain)
    load()
  }

  const doAdd = async () => {
    if (!addKey) return
    await api.cookieAdd(addKey, n, v, d)
    setN('')
    setV('')
    setD('')
    setAddKey(null)
    load()
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound className="h-5 w-5" /> 登录态管理
          </DialogTitle>
          <DialogDescription>
            细颗粒度管理：按平台看 cookie 明细，逐个增删，或单平台导出/导入。
          </DialogDescription>
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={load}
            disabled={busy}
          >
            <RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} /> 刷新
          </Button>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-1">
          {plats.length === 0 && !busy && (
            <div className="py-10 text-center text-sm text-muted-foreground">加载中…</div>
          )}
          {plats.map((p) => {
            const isOpen = expanded === p.platform
            return (
              <div key={p.platform} className="mb-2 rounded-lg border">
                <div className="flex items-center gap-2 p-3">
                  <button
                    className="flex items-center gap-1.5 text-sm font-medium"
                    onClick={() => setExpanded(isOpen ? null : p.platform)}
                  >
                    {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                    {p.name}
                  </button>
                  <span className="text-xs text-muted-foreground">{p.host}</span>
                  <Badge variant={p.count > 0 ? 'success' : 'muted'}>{p.count} cookie</Badge>
                  <div className="ml-auto flex gap-1.5">
                    <Button variant="outline" size="sm" className="gap-1" onClick={() => doExport(p.platform)}>
                      <Download className="h-3.5 w-3.5" /> 导出
                    </Button>
                    <Button variant="outline" size="sm" className="gap-1" onClick={() => doImport(p.platform)}>
                      <Upload className="h-3.5 w-3.5" /> 导入
                    </Button>
                  </div>
                </div>

                {isOpen && (
                  <div className="border-t px-3 pb-3 pt-2">
                    {p.cookies.length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted-foreground">该平台无 cookie</div>
                    ) : (
                      <Table>
                        <TableHeader>
                          <TableRow>
                            <TableHead>名称</TableHead>
                            <TableHead>域</TableHead>
                            <TableHead>值长度</TableHead>
                            <TableHead>过期</TableHead>
                            <TableHead />
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {p.cookies.map((c) => (
                            <TableRow key={`${c.domain}/${c.name}`}>
                              <TableCell className="font-mono text-xs">{c.name}</TableCell>
                              <TableCell className="text-xs text-muted-foreground">{c.domain}</TableCell>
                              <TableCell className="text-xs">{c.value_len}</TableCell>
                              <TableCell className="text-xs text-muted-foreground">
                                {c.expires && c.expires > 0
                                  ? new Date(c.expires * 1000).toLocaleDateString()
                                  : '会话'}
                              </TableCell>
                              <TableCell>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                                  onClick={() => doDel(p.platform, c.name, c.domain)}
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    )}

                    {/* 加 cookie */}
                    {addKey !== p.platform ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="mt-2 gap-1 text-muted-foreground"
                        onClick={() => {
                          setAddKey(p.platform)
                          setD(p.host)
                        }}
                      >
                        <Plus className="h-3.5 w-3.5" /> 添加 cookie
                      </Button>
                    ) : (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <Input
                          className="h-8 w-[130px]"
                          placeholder="名称"
                          value={n}
                          onChange={(e) => setN(e.target.value)}
                        />
                        <Input
                          className="h-8 w-[130px]"
                          placeholder="值"
                          value={v}
                          onChange={(e) => setV(e.target.value)}
                        />
                        <Input
                          className="h-8 w-[150px]"
                          placeholder="域"
                          value={d}
                          onChange={(e) => setD(e.target.value)}
                        />
                        <Button size="sm" className="h-8" onClick={doAdd}>
                          保存
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-8"
                          onClick={() => setAddKey(null)}
                        >
                          取消
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>

        {/* Cookie 保险箱：单平台多账号命名快照 + 替换式切换 */}
        <div className="mt-6 rounded-lg border p-4">
          <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold">
            <KeyRound className="h-4 w-4" /> Cookie 保险箱（单平台多账号切换）
          </h3>
          <p className="mb-3 text-xs text-muted-foreground">
            切出 = 把当前该平台的登录态存成命名快照；切入 = 删光该平台旧 cookie 再导入快照（替换，不叠加），
            不影响其他平台。切入后需刷新页面或重新握手才生效。
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={vaultKey}
              onChange={(e) => { setVaultKey(e.target.value); loadVaults(e.target.value) }}
            >
              <option value="">选择平台…</option>
              {plats.map((p) => <option key={p.platform} value={p.platform}>{p.name || p.platform}</option>)}
            </select>
            <Input
              className="h-9 w-40"
              placeholder="快照名（如 账号A）"
              value={vaultName}
              onChange={(e) => setVaultName(e.target.value)}
            />
            <Button size="sm" disabled={!vaultKey || !vaultName} onClick={async () => {
              const r = await api.vaultSave(vaultKey, vaultName)
              alert(`已切出 ${vaultKey}/${vaultName}：${r.count} 个 cookie`)
              setVaultName('')
              loadVaults(vaultKey)
              load()
            }}>切出保存</Button>
          </div>
          {vaultKey && <div className="mt-3 space-y-1.5">
            {vaults.length === 0 && <p className="text-xs text-muted-foreground">该平台暂无快照</p>}
            {vaults.map((v) => (
              <div key={v.name} className="flex items-center justify-between rounded-md bg-muted/40 px-3 py-2 text-sm">
                <span>{v.name} <span className="text-xs text-muted-foreground">({v.count} cookie · {new Date(v.mtime * 1000).toLocaleString()})</span></span>
                <div className="flex gap-1.5">
                  <Button size="sm" variant="outline" onClick={async () => {
                    if (!window.confirm(`切入 ${vaultKey}/${v.name}？当前该平台的 cookie 会被替换（不影响其他平台）。`)) return
                    const r = await api.vaultSwitch(vaultKey, v.name)
                    if (r.ok) alert(`已切入 ${v.name}：移除 ${r.removed} / 载入 ${r.loaded}。请刷新页面或重新握手。`)
                    else alert(`切入失败：${r.error}`)
                    load()
                  }}>切入</Button>
                  <Button size="sm" variant="ghost" onClick={async () => {
                    await api.vaultDelete(vaultKey, v.name)
                    loadVaults(vaultKey)
                  }}><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
              </div>
            ))}
          </div>}
        </div>
      </DialogContent>
    </Dialog>
  )
}
