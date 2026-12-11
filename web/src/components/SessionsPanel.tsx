import { Trash2, MessagesSquare } from 'lucide-react'
import { api, type Platform, type Session } from '@/lib/api'
import { t, useLang } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

interface Props {
  sessions: Session[]
  plats: Platform[]
  refresh: () => void
}

export default function SessionsPanel({ sessions, plats: _plats, refresh }: Props) {
  useLang()
  const bindingText = (s: Session) => {
    const opts = Object.entries(s.options ?? {})
    const parts = [s.model || '—', ...opts.map(([k, v]) => `${k}=${v}`)]
    return parts.join(' · ')
  }
  const optText = (s: Session) => Object.entries(s.options ?? {}).map(([k, v]) => `${k}=${v}`).join('，')
  return (
    <div className="space-y-5">
      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2">
            <MessagesSquare className="h-4 w-4" /> {t('sessions.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t('sessions.colTitle')}</TableHead>
                <TableHead>{t('sessions.colToken')}</TableHead>
                <TableHead>{t('sessions.colPlatform')}</TableHead>
                <TableHead>{t('sessions.colBinding')}</TableHead>
                <TableHead>{t('sessions.colRounds')}</TableHead>
                <TableHead>{t('sessions.colCreated')}</TableHead>
                <TableHead>{t('sessions.colLastUsed')}</TableHead>
                <TableHead>{t('sessions.colActions')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sessions.length === 0 && (
                <TableRow>
                  <TableCell colSpan={8} className="py-10 text-center text-muted-foreground">
                    {t('sessions.empty')}
                  </TableCell>
                </TableRow>
              )}
              {sessions.map((s) => (
                <TableRow key={s.key}>
                  <TableCell className="max-w-[180px] truncate font-medium" title={s.title}>
                    {s.title || '—'}
                  </TableCell>
                  <TableCell className="whitespace-nowrap font-mono text-xs" title={s.consumer}>
                    {s.client_name ? (
                      <>
                        <span className="font-sans font-medium">{s.client_name}</span>
                        <span className="ml-1.5 text-muted-foreground">{s.consumer}</span>
                      </>
                    ) : (
                      s.consumer
                    )}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    {s.platform}
                  </TableCell>
                  <TableCell className="whitespace-nowrap" title={`${s.platform} / ${bindingText(s)}`}>
                    <span className="font-medium">{s.model || '—'}</span>
                    {optText(s) && <span className="ml-1.5 text-xs text-muted-foreground">{optText(s)}</span>}
                  </TableCell>
                  <TableCell className="tabular-nums">{s.rounds ?? s.calls ?? 0}</TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {s.created_at ? new Date(s.created_at * 1000).toLocaleString() : '—'}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">
                    {new Date(s.last_used * 1000).toLocaleString()}
                  </TableCell>
                  <TableCell>
                    <div className="flex gap-1">
                      {s.url && (
                        <Button
                          variant="outline"
                          size="sm"
                          title={t('sessions.openTitle')}
                          onClick={async () => {
                            try {
                              await api.sessionOpen(s.consumer)
                              alert(t('sessions.opened'))
                            } catch (e) {
                              alert(t('sessions.openFailed') + (e as Error).message)
                            }
                          }}
                        >
                          🔗 {t('sessions.open')}
                        </Button>
                      )}
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        title={t('sessions.deleteTitle')}
                        onClick={async () => {
                          const ok = window.confirm(
                            t('sessions.deleteConfirm')
                              .replace('{token}', s.consumer)
                              .replace('{platform}', s.platform + (s.model ? ` / ${s.model}` : ''))
                              .replace('{title}', s.title || '—'),
                          )
                          if (!ok) return
                          await api.sessionDelete(s.consumer)
                          refresh()
                        }}
                      >
                        <Trash2 className="h-4 w-4" /> {t('sessions.delete')}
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
