import { useEffect, useState } from 'react'
import { Download, Upload, Save, Monitor, Database, Globe, Bell, Server, KeyRound, SlidersHorizontal } from 'lucide-react'
import { api, type Settings, getPassword, setPasswordLocal } from '@/lib/api'
import { t, setLang, type Lang } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import LoginStateDialog from '@/components/LoginStateDialog'

function applyAppearance(s: Settings | null) {
  if (!s) return
  const theme = s.theme || 'system'
  const dark = theme === 'dark' || (theme === 'system' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  if (s.language) setLang(s.language as Lang)
}

export default function SettingsPanel({ refresh }: { refresh: () => void }) {
  const [s, setS] = useState<Settings | null>(null)
  const [browser, setBrowser] = useState<string>('')
  const [browsers, setBrowsers] = useState<string[]>([])
  const [dialogOpen, setDialogOpen] = useState(false)
  const [pwd, setPwd] = useState('')
  const [pwdMsg, setPwdMsg] = useState('')

  useEffect(() => {
    api.settings().then((v) => { setS(v); applyAppearance(v); setPwd(getPassword()) })
      .catch(() => setPwdMsg('需要密码 / Password required'))
    api.browser().then((b) => { setBrowser(b.current); setBrowsers(b.available) })
  }, [])

  const save = async (patch: Partial<Settings>) => {
    setS({ ...s, ...patch } as Settings)
    await api.setSettings(patch)
    applyAppearance({ ...s, ...patch } as Settings)
    refresh()
  }

  const doLogin = async () => {
    try {
      const r = await api.login(pwd)
      if (r.ok) { setPasswordLocal(pwd); setPwdMsg('✓'); refresh() }
      else setPwdMsg('✗')
    } catch { setPwdMsg('✗') }
  }

  const num = (v: number | undefined, d: number) => v ?? d

  return (
    <div className="max-w-2xl space-y-5">
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <KeyRound className="h-4 w-4" /> {t('settings.security')}
        </CardTitle></CardHeader>
        <CardContent>
          <div className="flex flex-wrap items-center gap-2">
            <Input type="password" className="w-56" placeholder={t('settings.password')}
              value={pwd} onChange={(e) => setPwd(e.target.value)} />
            <Button variant="outline" onClick={doLogin}>{t('common.confirm')}</Button>
            <Button variant="outline" onClick={async () => {
              if (!pwd) { setPwdMsg('✗'); return }
              await api.setSettings({ password: pwd })
              setPasswordLocal(pwd)
              setPwdMsg('✓')
              await refresh()
            }}>{t('settings.password')}</Button>
            {s?.password_set && <>
              <span className="text-xs text-emerald-500">✓ {t('settings.password')}</span>
              <Button variant="destructive" size="sm" onClick={async () => {
                if (!window.confirm(`${t('settings.passwordOff')}？\n${t('settings.passwordOffHint')}`)) return
                await api.setSettings({ password: '' })
                setPasswordLocal('')
                setPwd('')
                setPwdMsg('')
                await refresh()
              }}>{t('settings.passwordOff')}</Button>
            </>}
            {pwdMsg && <span className="text-xs text-muted-foreground">{pwdMsg}</span>}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">{t('settings.passwordHint')}</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <label className="text-sm">{t('settings.ipWhitelist')}</label>
            <Input className="w-64" value={s?.ip_whitelist || ''}
              onChange={(e) => setS({ ...s, ip_whitelist: e.target.value } as Settings)} />
            <Button variant="outline" onClick={() => save({ ip_whitelist: s?.ip_whitelist })}>
              {t('common.save')}
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Server className="h-4 w-4" /> {t('settings.listen')}
        </CardTitle></CardHeader>
        <CardContent>
          {s && <><div className="flex flex-wrap items-center gap-2">
            <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={s.host || '127.0.0.1'} onChange={(e) => setS({ ...s, host: e.target.value })}>
              <option value="127.0.0.1">{t('settings.local')}</option>
              <option value="0.0.0.0">{t('settings.all')}</option>
            </select>
            <Input type="number" className="h-9 w-28" value={num(s.port, 8789)}
              onChange={(e) => setS({ ...s, port: Number(e.target.value) })} />
            <Button variant="outline" className="gap-1.5"
              onClick={() => save({ host: s.host, port: s.port })}>
              <Save className="h-4 w-4" /> {t('common.save')}
            </Button>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">{t('settings.listenHint')}</p></>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Monitor className="h-4 w-4" /> {t('settings.browser')}
        </CardTitle></CardHeader>
        <CardContent>
          <div className="flex items-center gap-2">
            <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={browser} onChange={(e) => setBrowser(e.target.value)}>
              {browsers.map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
            <Button variant="outline" onClick={async () => { await api.setBrowser(browser); refresh() }}>
              {t('settings.switch')}
            </Button>
          </div>
          {s && <div className="mt-4 flex flex-wrap items-center gap-2">
            <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={s.mode} onChange={(e) => setS({ ...s, mode: e.target.value })}>
              <option value="persistent">{t('settings.persistent')}</option>
              <option value="cdp">{t('settings.cdp')}</option>
            </select>
            <Input className="w-[220px]" placeholder={t('settings.cdpAddr')} value={s.cdp}
              onChange={(e) => setS({ ...s, cdp: e.target.value })} />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={!!s.headless}
                onChange={(e) => setS({ ...s, headless: e.target.checked })} />
              {t('settings.headless')}
            </label>
            <Button variant="outline" onClick={() => save({ mode: s.mode, cdp: s.cdp, headless: s.headless })}>
              {t('common.save')}
            </Button>
          </div>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <SlidersHorizontal className="h-4 w-4" /> {t('settings.behavior')}
        </CardTitle></CardHeader>
        <CardContent>
          {s && <>
            <div className="grid gap-3 sm:grid-cols-2">
              {([
                ['min_interval', t('settings.minInterval'), 0.5],
                ['max_interval', t('settings.maxInterval'), 0.5],
                ['timeout', t('settings.timeout'), 10],
                ['max_log', t('settings.maxLog'), 100],
              ] as const).map(([k, label, step]) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  {label}
                  <Input type="number" className="h-8 w-28" min={0} step={step}
                    value={num(s[k] as number | undefined, k === 'timeout' ? 180 : k === 'max_log' ? 10000 : 0)}
                    onChange={(e) => setS({ ...s, [k]: Number(e.target.value) } as Settings)} />
                </label>
              ))}
            </div>
            <div className="mt-3 rounded-md border p-3">
              <div className="mb-2 flex items-center gap-2 text-sm font-medium">
                <Bell className="h-4 w-4" /> {t('settings.notify')}
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                {([
                  ['notify', t('settings.notify')],
                  ['notify_captcha', t('settings.notifyCaptcha')],
                  ['notify_success', t('settings.notifySuccess')],
                  ['notify_failure', t('settings.notifyFailure')],
                ] as const).map(([k, label]) => (
                  <label key={k} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={!!s.notify_flags?.[k]}
                      onChange={(e) => setS({ ...s,
                        notify_flags: { ...s.notify_flags!, [k]: e.target.checked } } as Settings)} />
                    {label}
                  </label>
                ))}
              </div>
            </div>
            <div className="mt-3 flex justify-end">
              <Button variant="outline" onClick={() => save({
                min_interval: s.min_interval, max_interval: s.max_interval,
                timeout: s.timeout, max_log: s.max_log, notify_flags: s.notify_flags,
              })}>{t('common.save')}</Button>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{t('settings.behaviorHint')}</p>
          </>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <SlidersHorizontal className="h-4 w-4" /> {t('settings.featureFlags')}
        </CardTitle></CardHeader>
        <CardContent>
          {s && <>
            <div className="space-y-2">
              {([
                ['feature_thinking', t('settings.featureThinking')],
                ['feature_sources', t('settings.featureSources')],
                ['feature_screenshots', t('settings.featureScreenshots')],
              ] as const).map(([k, label]) => (
                <label key={k} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={!!s.flags?.[k]}
                    onChange={(e) => setS({ ...s,
                      flags: { ...s.flags!, [k]: e.target.checked } } as Settings)} />
                  {label}
                </label>
              ))}
            </div>
            <div className="mt-3 flex items-center justify-between">
              <span className="text-xs text-muted-foreground">{t('settings.featureHint')}</span>
              <Button variant="outline" onClick={() => save({ flags: s.flags })}>{t('common.save')}</Button>
            </div>
          </>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Globe className="h-4 w-4" /> {t('settings.appearance')}
        </CardTitle></CardHeader>
        <CardContent>
          {s && <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 text-sm">{t('settings.theme')}
              <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                value={s.theme || 'system'}
                onChange={(e) => save({ theme: e.target.value as Settings['theme'] })}>
                <option value="light">{t('settings.light')}</option>
                <option value="dark">{t('settings.dark')}</option>
                <option value="system">{t('settings.systemTheme')}</option>
              </select>
            </label>
            <label className="flex items-center gap-2 text-sm">{t('settings.language')}
              <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                value={s.language || 'zh-CN'}
                onChange={(e) => save({ language: e.target.value as Settings['language'] })}>
                <option value="zh-CN">{t('settings.zhCN')}</option>
                <option value="en">{t('settings.en')}</option>
              </select>
            </label>
            <span className="text-xs text-muted-foreground">{t('settings.instant')}</span>
          </div>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Database className="h-4 w-4" /> {t('settings.loginState')}
        </CardTitle></CardHeader>
        <CardContent>
          <div className="flex flex-wrap items-center gap-2">
            <Button className="gap-1.5" onClick={() => setDialogOpen(true)}>
              <Database className="h-4 w-4" /> {t('settings.manageLogin')}
            </Button>
            <Button variant="outline" onClick={async () => {
              const r = await api.exportState(); alert(`${t('settings.exported')}: ${r.path}`)
            }}><Download className="h-4 w-4" /> {t('settings.exportAll')}</Button>
            <Button variant="outline" onClick={async () => {
              const r = await api.importState(); alert(`${t('settings.imported')} ${r.count} ${t('settings.cookies')}`)
            }}><Upload className="h-4 w-4" /> {t('settings.importAll')}</Button>
          </div>
        </CardContent>
      </Card>

      <LoginStateDialog open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  )
}
