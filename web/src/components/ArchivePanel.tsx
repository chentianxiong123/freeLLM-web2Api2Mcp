import { useCallback, useEffect, useState } from 'react'
import { Archive, Download, Play, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { api, type ArchiveJob, type ArchiveRecord, type GateStatus } from '@/lib/api'

interface Props {
  gate: GateStatus | null
  refresh: () => void
}

/** 归档面板：一个 session 一个 session 抓，导出 JSONL（含搜索记录）。 */
export default function ArchivePanel({ gate, refresh }: Props) {
  const [platforms, setPlatforms] = useState<string[]>([])
  const [tiers, setTiers] = useState<string[]>([])
  const [platform, setPlatform] = useState('')
  const [tier, setTier] = useState('human')
  const [limit, setLimit] = useState('1')
  const [jobs, setJobs] = useState<ArchiveJob[]>([])
  const [records, setRecords] = useState<ArchiveRecord[]>([])
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const st = await api.archiveStatus()
      setJobs(st.jobs || [])
      const recs = await api.archiveRecords(platform, 50)
      setRecords(recs)
    } catch (e) {
      console.error('加载归档状态失败', e)
    }
  }, [platform])

  useEffect(() => {
    api.archivePlatforms().then((d) => {
      setPlatforms(d.platforms || [])
      setTiers(d.tiers || [])
      if (d.platforms?.length && !platform) setPlatform(d.platforms[0])
    }).catch((e) => console.error('加载归档平台失败', e))
  }, [platform])

  useEffect(() => {
    load()
    const iv = setInterval(load, 5000)
    return () => clearInterval(iv)
  }, [load])

  const busyOther = gate ? gate.busy !== 'idle' : false
  const archiving = gate?.busy === 'archive'

  const start = async () => {
    setBusy(true)
    setMsg('')
    try {
      const r = await api.archiveStart(platform, tier, Number(limit) || 0)
      setMsg(`已启动归档：job=${r.job_id}（${r.tier} 档）`)
      refresh()
      load()
    } catch (e: any) {
      setMsg(`启动失败：${e?.message || e}`)
    } finally {
      setBusy(false)
    }
  }

  const exportArchive = async () => {
    try {
      const txt = await api.archiveExport(platform, 'jsonl')
      const blob = new Blob([txt], { type: 'application/x-ndjson' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `${platform || 'archive'}-${new Date().toISOString().slice(0, 10)}.jsonl`
      a.click()
      URL.revokeObjectURL(a.href)
    } catch (e) {
      setMsg(`导出失败：${(e as Error)?.message || e}`)
    }
  }

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Archive className="h-4 w-4" /> AIchat 归档
        </CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <p className="text-xs text-muted-foreground">
            一个 session 一个 session 从头抓到尾，导出 JSONL（含完整答案、思考流、引用来源）。
            全程只读站点 API，不重跑搜索、不消耗上游 token。
          </p>
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm">
              <div className="mb-1 text-xs text-muted-foreground">平台</div>
              <select
                className="h-9 rounded-md border bg-background px-2 text-sm"
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}>
                {platforms.length === 0 && <option value="">（无已适配平台）</option>}
                {platforms.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </label>
            <label className="text-sm">
              <div className="mb-1 text-xs text-muted-foreground">节奏档位</div>
              <select
                className="h-9 rounded-md border bg-background px-2 text-sm"
                value={tier}
                onChange={(e) => setTier(e.target.value)}>
                {tiers.map((t) => (
                  <option key={t} value={t}>
                    {t === 'human' ? 'human（最慢，20-45s/会话）'
                      : t === 'normal' ? 'normal（10-20s/会话）'
                        : 'fast（5-8s/会话）'}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              <div className="mb-1 text-xs text-muted-foreground">本次最多会话（0=不限）</div>
              <Input className="w-28" value={limit}
                onChange={(e) => setLimit(e.target.value)} />
            </label>
            <Button onClick={start} disabled={busy || busyOther || !platform}>
              <Play className="h-3.5 w-3.5" /> 开始归档
            </Button>
            <Button variant="outline" onClick={exportArchive} disabled={!records.length}>
              <Download className="h-3.5 w-3.5" /> 导出 JSONL
            </Button>
            <Button variant="ghost" size="sm" onClick={load}>
              <RefreshCw className="h-3.5 w-3.5" /> 刷新
            </Button>
          </div>

          {busyOther && !archiving && (
            <p className="text-xs text-amber-400">
              当前有其它任务在跑（{gate?.busy}），归档暂不可用 —— 同一时间只允许一类任务。
            </p>
          )}
          {msg && <p className="text-xs text-muted-foreground">{msg}</p>}

          {jobs.length > 0 && (
            <div className="space-y-1">
              {jobs.slice(0, 3).map((j) => (
                <div key={j.job_id} className="flex items-center gap-2 text-xs">
                  <Badge variant={j.status === 'done' ? 'success' : j.status === 'failed' ? 'destructive' : 'warning'}>
                    {j.status}
                  </Badge>
                  <span className="font-mono text-muted-foreground">{j.job_id}</span>
                  <span className="text-muted-foreground">
                    {j.platform} / {j.tier} · 共 {j.total} · 完成 {j.done} · 跳过 {j.skipped} · 失败 {j.failed}
                    {j.stage ? ` · ${j.stage}` : ''}
                  </span>
                  {j.error && <span className="text-destructive">{j.error}</span>}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Archive className="h-4 w-4" /> 已归档记录（{records.length}）
        </CardTitle></CardHeader>
        <CardContent>
          {records.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">还没有归档记录</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>标题</TableHead>
                    <TableHead>平台</TableHead>
                    <TableHead>消息</TableHead>
                    <TableHead>来源</TableHead>
                    <TableHead>思考段</TableHead>
                    <TableHead>答案字数</TableHead>
                    <TableHead>提取方式</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {records.map((r) => (
                    <TableRow key={`${r.platform}-${r.session_id}`}>
                      <TableCell className="max-w-[280px] truncate" title={r.title}>{r.title || '—'}</TableCell>
                      <TableCell>{r.platform}</TableCell>
                      <TableCell>{r.extraction?.message_count ?? r.messages?.length ?? 0}</TableCell>
                      <TableCell>{r.extraction?.source_count ?? 0}</TableCell>
                      <TableCell>{r.messages?.reduce((a, m) => a + (m.thinking?.length || 0), 0) ?? 0}</TableCell>
                      <TableCell>
                        {r.messages?.reduce((a, m) => a + (m.content?.length || 0), 0) ?? 0}
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground">
                        {r.extraction?.source || '—'}
                        {r.extraction?.complete === false ? ' · 部分' : ''}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
