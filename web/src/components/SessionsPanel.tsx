import { Trash2, MessagesSquare } from 'lucide-react'
import { api, type Platform, type Session } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

interface Props {
  sessions: Session[]
  plats: Platform[]
  refresh: () => void
}

export default function SessionsPanel({ sessions, plats: _plats, refresh }: Props) {
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2">
            <MessagesSquare className="h-4 w-4" /> 会话池（只读 · 一个 token 对应一个上游会话）
          </CardTitle>
          <Button
            variant="outline"
            size="sm"
            onClick={async () => {
              if (!confirm('清空全部会话绑定？下游 token 需要重新握手。')) return
              await api.sessionClear()
              refresh()
            }}
          >
            <Trash2 className="h-4 w-4" /> 清空
          </Button>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-xs text-muted-foreground">
            这里只读展示：每个 token 由握手时绑定的平台 + 模式定死，管理台不提供改绑。
            token 可见是为了交接时能把它一起交出去；要换上游就让下游重新握手（新 token = 新会话）。
          </p>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>token</TableHead>
                <TableHead>平台</TableHead>
                <TableHead>模式</TableHead>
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
                    暂无会话绑定（下游握手后会出现在这里）
                  </TableCell>
                </TableRow>
              )}
              {sessions.map((s) => (
                <TableRow key={s.key}>
                  <TableCell className="whitespace-nowrap font-mono text-xs">{s.consumer}</TableCell>
                  <TableCell>{s.platform}</TableCell>
                  <TableCell>{s.model || '—'}</TableCell>
                  <TableCell className="whitespace-nowrap">{s.calls ?? 0}</TableCell>
                  <TableCell className="max-w-[300px] truncate text-muted-foreground">{s.url || '—'}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(s.last_used * 1000).toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1">
                      {s.url && (
                        <Button
                          variant="outline"
                          size="sm"
                          title="后台在浏览器里打开该会话（新开 tab，不阻塞）"
                          onClick={async () => {
                            try {
                              await api.sessionOpen(s.consumer)
                              alert('已提交，浏览器正在后台打开该会话')
                            } catch (e) {
                              alert('打开失败：' + (e as Error).message)
                            }
                          }}
                        >
                          🔗 打开
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        title="解绑这个 token（下游需要重新握手）"
                        onClick={async () => {
                          if (!confirm(`解绑 token ${s.consumer}？该 token 需要重新握手才能用。`)) return
                          await api.sessionUnbind(s.consumer)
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
