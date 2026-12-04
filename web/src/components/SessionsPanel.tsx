import { useState } from 'react'
import { Trash2, Plus, Link2 } from 'lucide-react'
import { api, type Platform, type Session } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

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
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Link2 className="h-4 w-4" /> 绑定会话
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              className="w-[120px]"
              placeholder="consumer"
              value={consumer}
              onChange={(e) => setConsumer(e.target.value)}
            />
            <select
              className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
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
            <Input
              className="w-[120px]"
              placeholder="名称(可选)"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <Input
              className="min-w-[240px] flex-1"
              placeholder="会话 URL（续接直跳）"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
            <Button onClick={bind} className="gap-1.5">
              <Plus className="h-4 w-4" /> 绑定
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2">
            <MessagesSquareIcon /> 会话池（强绑定 + 持久化）
          </CardTitle>
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              if (!confirm('清空全部会话绑定？')) return
              await api.sessionClear()
              refresh()
            }}
          >
            <Trash2 className="h-4 w-4" /> 清空
          </Button>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>consumer</TableHead>
                <TableHead>平台</TableHead>
                <TableHead>会话 URL</TableHead>
                <TableHead>最近使用</TableHead>
                <TableHead>操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sessions.length === 0 && (
                <TableRow>
                  <TableCell colSpan={6} className="py-10 text-center text-muted-foreground">
                    暂无会话绑定
                  </TableCell>
                </TableRow>
              )}
              {sessions.map((s) => (
                <TableRow key={s.key}>
                  <TableCell>
                    <Badge variant="outline">{s.name || '—'}</Badge>
                  </TableCell>
                  <TableCell>{s.consumer}</TableCell>
                  <TableCell>{s.platform}</TableCell>
                  <TableCell className="max-w-[300px] truncate text-muted-foreground">{s.url}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(s.last_used * 1000).toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1">
                      <Button
                        variant="outline"
                        size="sm"
                        title="在浏览器里真正打开该会话（新开 tab，后台任务不受影响）"
                        onClick={async () => {
                          try {
                            const r = await api.sessionOpen(s.consumer, s.platform)
                            alert(`已在浏览器打开会话\n${r.url}`)
                          } catch (e) {
                            alert('打开失败：' + (e as Error).message)
                          }
                        }}
                      >
                        🔗 打开
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        onClick={async () => {
                          await api.sessionUnbind(s.consumer, s.platform)
                          refresh()
                        }}
                      >
                        解绑
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}

function MessagesSquareIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
    </svg>
  )
}
