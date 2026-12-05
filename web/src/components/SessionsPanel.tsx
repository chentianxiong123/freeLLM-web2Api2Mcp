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

const n = (v: number | undefined) => (v ?? 0).toLocaleString()

export default function SessionsPanel({ sessions, plats: _plats, refresh }: Props) {
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2">
            <MessagesSquare className="h-4 w-4" /> 会话池（只读 · 一个 token 对应一个上游会话）
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="mb-3 text-xs text-muted-foreground">
            每个 token 由握手时绑定的平台 + 模式定死，管理台不改绑。
            token 可见是为了交接；累计 token 账与会话同寿、长期持久化
            （删除会话也**不删账**，账是历史事实）。
          </p>
          <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>标题</TableHead>
                <TableHead>token</TableHead>
                <TableHead>平台/模式</TableHead>
                <TableHead>轮数</TableHead>
                <TableHead>输入</TableHead>
                <TableHead>输出</TableHead>
                <TableHead>缓存命中</TableHead>
                <TableHead>思考</TableHead>
                <TableHead>检索</TableHead>
                <TableHead>最近使用</TableHead>
                <TableHead>操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sessions.length === 0 && (
                <TableRow>
                  <TableCell colSpan={11} className="py-10 text-center text-muted-foreground">
                    暂无会话绑定（下游握手后会出现在这里）
                  </TableCell>
                </TableRow>
              )}
              {sessions.map((s) => (
                <TableRow key={s.key}>
                  <TableCell className="max-w-[180px] truncate font-medium" title={s.title}>
                    {s.title || '—'}
                  </TableCell>
                  <TableCell className="whitespace-nowrap font-mono text-xs">{s.consumer}</TableCell>
                  <TableCell className="whitespace-nowrap">
                    {s.platform}{s.model ? ` / ${s.model}` : ''}
                  </TableCell>
                  <TableCell className="tabular-nums">{s.rounds ?? s.calls ?? 0}</TableCell>
                  <TableCell className="text-right tabular-nums">{n(s.tokens_in)}</TableCell>
                  <TableCell className="text-right tabular-nums">{n(s.tokens_out)}</TableCell>
                  <TableCell className="text-right tabular-nums">{n(s.cached_tokens)}</TableCell>
                  <TableCell className="text-right tabular-nums">{n(s.thinking_tokens)}</TableCell>
                  <TableCell className="text-right tabular-nums">{n(s.retrieved_tokens)}</TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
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
                        title="删除该会话绑定（账仍保留）"
                        onClick={async () => {
                          const ok = window.confirm(
                            `确定删除会话？\n\n` +
                            `token: ${s.consumer}\n` +
                            `平台: ${s.platform}${s.model ? ` / ${s.model}` : ''}\n` +
                            `标题: ${s.title || '—'}\n\n` +
                            `注意：只删会话绑定，累计 token 账仍保留。\n` +
                            `下游需要重新握手才能再用。`,
                          )
                          if (!ok) return
                          await api.sessionDelete(s.consumer)
                          refresh()
                        }}
                      >
                        <Trash2 className="h-4 w-4" /> 删除
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
