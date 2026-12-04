import { useState } from 'react'
import { Trash2, Plus, Link2 } from 'lucide-react'
import { api, type Platform, type Session } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

interface Props {
  sessions: Session[]
  plats: Platform[]
  refresh: () => void
}

export default function SessionsPanel({ sessions, plats, refresh }: Props) {
  const [consumer, setConsumer] = useState('')
  const [session, setSession] = useState('search')
  const [platform, setPlatform] = useState('')
  const [url, setUrl] = useState('')

  const bind = async () => {
    if (!session.trim()) {
      alert('先填会话槽')
      return
    }
    await api.sessionBind({ consumer, session: session.trim(), platform, url })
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
              className="w-[200px]"
              placeholder="token（握手拿的，如 cursor-1-xxxx）"
              value={consumer}
              onChange={(e) => setConsumer(e.target.value)}
            />
            <Input
              className="w-[140px]"
              placeholder="会话槽"
              title="search / research / raw:平台"
              value={session}
              onChange={(e) => setSession(e.target.value)}
            />
            <select
              className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
            >
              <option value="">（自动）</option>
              {plats.map((p) => (
                <option key={p.key} value={p.key}>
                  {p.name}
                </option>
              ))}
            </select>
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
                <TableHead>token</TableHead>
                <TableHead>会话槽</TableHead>
                <TableHead>平台</TableHead>
                <TableHead>调用</TableHead>
                <TableHead>会话 URL</TableHead>
                <TableHead>最近使用</TableHead>
                <TableHead>操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sessions.length === 0 && (
                <TableRow>
                  <TableCell colSpan={7} className="py-10 text-center text-muted-foreground">
                    暂无会话绑定
                  </TableCell>
                </TableRow>
              )}
              {sessions.map((s) => (
                <TableRow key={s.key}>
                  <TableCell className="whitespace-nowrap">{s.consumer}</TableCell>
                  <TableCell className="whitespace-nowrap">{s.session}</TableCell>
                  <TableCell>{s.platform}</TableCell>
                  <TableCell className="whitespace-nowrap">{s.calls ?? 0}</TableCell>
                  <TableCell className="max-w-[300px] truncate text-muted-foreground">{s.url}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(s.last_used * 1000).toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1">
                      <Button
                        variant="outline"
                        size="sm"
                        title="后台在浏览器里打开该会话（新开 tab，不阻塞、不影响后台任务）"
                        onClick={async () => {
                          try {
                            await api.sessionOpen(s.consumer, s.session)
                            alert('已提交，浏览器正在后台打开该会话')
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
                          await api.sessionUnbind(s.consumer, s.session)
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
