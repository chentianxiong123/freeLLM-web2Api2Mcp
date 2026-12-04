import { useEffect, useState } from 'react'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { api, Minds, MindBind } from '@/lib/api'

const KIND_LABEL: Record<string, string> = {
  search: '搜索 search',
  research: '研究 research',
}

export default function MindBindCard() {
  const [minds, setMinds] = useState<Minds | null>(null)
  const [saving, setSaving] = useState<string>('')
  const [msg, setMsg] = useState('')

  useEffect(() => {
    api.minds().then(setMinds)
  }, [])

  const patch = (kind: string, p: Partial<MindBind>) => {
    setMinds((m) => (m ? { ...m, [kind]: { ...m[kind], ...p } } : m))
  }

  const save = async (kind: string) => {
    if (!minds) return
    setSaving(kind)
    setMsg('')
    try {
      const m = minds[kind]
      const r = await api.setMind(kind, m.platform, m.model, m.timeout)
      setMinds(r)
      setMsg(`已保存：${KIND_LABEL[kind]} → ${m.platform}「${m.model}」`)
    } catch (e) {
      setMsg(`保存失败：${String(e)}`)
    } finally {
      setSaving('')
    }
  }

  if (!minds) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>心智绑定</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">加载中…</CardContent>
      </Card>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">心智绑定</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground">
          下游暴露两种心智（搜索 / 研究），各绑定一个上游平台模式。可都绑同一模式（如都绑「简洁」）。
        </p>
        {Object.keys(minds).map((kind) => {
          const m = minds[kind]
          return (
            <div key={kind} className="rounded-lg border p-3 space-y-3">
              <div className="text-sm font-medium">{KIND_LABEL[kind] ?? kind}</div>
              <div className="flex flex-wrap items-end gap-3">
                <label className="space-y-1 text-xs text-muted-foreground">
                  平台
                  <select
                    className="block w-36 rounded-md border bg-background px-2 py-1.5 text-sm"
                    value={m.platform}
                    onChange={(e) => patch(kind, { platform: e.target.value })}
                  >
                    <option value={m.platform}>{m.platform}</option>
                  </select>
                </label>
                <label className="space-y-1 text-xs text-muted-foreground">
                  上游模式
                  <select
                    className="block w-40 rounded-md border bg-background px-2 py-1.5 text-sm"
                    value={m.model}
                    onChange={(e) => patch(kind, { model: e.target.value })}
                  >
                    {(m.models ?? []).map((mo) => (
                      <option key={mo} value={mo}>
                        {mo}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="space-y-1 text-xs text-muted-foreground">
                  超时（秒）
                  <Input
                    type="number"
                    className="w-28"
                    value={m.timeout}
                    onChange={(e) => patch(kind, { timeout: Number(e.target.value) })}
                  />
                </label>
                <Button size="sm" disabled={saving === kind} onClick={() => save(kind)}>
                  {saving === kind ? '保存中…' : '保存'}
                </Button>
              </div>
            </div>
          )
        })}
        {msg && <p className="text-sm text-emerald-500">{msg}</p>}
      </CardContent>
    </Card>
  )
}
