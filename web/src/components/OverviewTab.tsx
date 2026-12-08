import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { LogIn, Search, SlidersHorizontal, Timer } from 'lucide-react'
import { type Platform, type SchedulerStatus, api } from '@/lib/api'
import { t, useLang } from '@/lib/i18n'
import PlatformDialog from '@/components/PlatformDialog'

interface Props {
  plats: Platform[]
  sched: SchedulerStatus | null
  onToggle: (key: string, enabled: boolean) => Promise<void>
  refresh: () => void
}

export default function OverviewTab({ plats, sched, onToggle, refresh }: Props) {
  useLang()
  const [editing, setEditing] = useState<Platform | null>(null)
  const logged = plats.filter((p) => p.logged_in).length
  const enabled = plats.filter((p) => p.enabled).length
  const cooling = Object.keys(sched?.cooling ?? {}).length

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label={t('overview.platforms')} value={plats.length} />
        <Stat label={t('overview.loggedIn')} value={logged} tone="ok" />
        <Stat label={t('overview.enabled')} value={enabled} tone="ok" />
        <Stat label={t('overview.cooling')} value={cooling} tone={cooling > 0 ? 'warn' : 'muted'} />
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {plats.map((p) => {
          const remain = sched?.cooling[p.key]?.remain
          return (
            <Card key={p.key}>
              <CardContent className="p-4">
                <div className="mb-1 flex items-center justify-between">
                  <h3 className="font-semibold">{p.name}</h3>
                  <span className="text-xs text-muted-foreground">{p.key}</span>
                </div>
                <div className="mb-3 break-all text-xs text-muted-foreground">{p.url}</div>

                <div className="mb-3 flex flex-wrap gap-1.5">
                  <Badge variant={p.enabled ? 'success' : 'muted'}>{p.enabled ? t('overview.on') : t('overview.off')}</Badge>
                  <Badge variant={p.logged_in ? 'success' : 'muted'}>{p.logged_in ? t('overview.loggedInBadge') : t('overview.loggedOutBadge')}</Badge>
                </div>

                {remain !== undefined && (
                  <div className="mb-3 flex items-center gap-1.5 text-xs text-amber-400">
                    <Timer className="h-3.5 w-3.5" /> {t('overview.cooling')} {remain}s
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    onClick={() => setEditing(p)}
                  >
                    <SlidersHorizontal className="h-3.5 w-3.5" /> {t('overview.details')}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => onToggle(p.key, !p.enabled)}
                  >
                    {p.enabled ? t('overview.disable') : t('overview.enable')}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    onClick={async () => {
                      const r = await api.startLogin(p.key)
                      if (r.ok) alert(t('overview.loginOpened').replace('{name}', p.name))
                    }}
                  >
                    <LogIn className="h-3.5 w-3.5" /> {t('overview.login')}
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    onClick={async () => {
                      const d = await api.checkLogin(p.key)
                      alert(d.logged_in ? t('overview.checkOk').replace('{name}', p.name) : t('overview.checkNo').replace('{name}', p.name))
                      refresh()
                    }}
                  >
                    <Search className="h-3.5 w-3.5" /> {t('overview.check')}
                  </Button>
                </div>
              </CardContent>
            </Card>
          )
        })}
      </div>

      <PlatformDialog
        platform={editing}
        open={editing !== null}
        onOpenChange={(o) => { if (!o) setEditing(null) }}
        refresh={refresh}
      />
    </div>
  )
}

function Stat({ label, value, tone = 'muted' }: { label: string; value: number; tone?: 'ok' | 'warn' | 'muted' }) {
  const color = tone === 'ok' ? 'text-emerald-400' : tone === 'warn' ? 'text-amber-400' : 'text-foreground'
  return (
    <Card>
      <CardContent className="p-4">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className={`mt-1 text-2xl font-semibold ${color}`}>{value}</div>
      </CardContent>
    </Card>
  )
}
