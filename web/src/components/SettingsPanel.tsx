import { useEffect, useState } from 'react'
import { Download, Upload, Save, Monitor, Database, Globe, Bell, Server } from 'lucide-react'
import { api, type Settings } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import LoginStateDialog from '@/components/LoginStateDialog'

/** 把主题/语言应用到 document（前端即时生效，不需重启） */
function applyAppearance(s: Settings | null) {
  if (!s) return
  const theme = s.theme || 'system'
  const dark = theme === 'dark' || (theme === 'system' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  document.documentElement.lang = s.language || 'zh-CN'
}

export default function SettingsPanel({ refresh }: { refresh: () => void }) {
  const [s, setS] = useState<Settings | null>(null)
  const [browser, setBrowser] = useState<string>('')
  const [browsers, setBrowsers] = useState<string[]>([])
  const [dialogOpen, setDialogOpen] = useState(false)

  useEffect(() => {
    api.settings().then((v) => { setS(v); applyAppearance(v) })
    api.browser().then((b) => { setBrowser(b.current); setBrowsers(b.available) })
  }, [])

  const save = async (patch: Partial<Settings>) => {
    setS({ ...s, ...patch } as Settings)
    await api.setSettings(patch)
    applyAppearance({ ...s, ...patch } as Settings)
    refresh()
  }

  return (
    <div className="max-w-2xl space-y-5">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Server className="h-4 w-4" /> 服务监听
          </CardTitle>
        </CardHeader>
        <CardContent>
          {s && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-sm">地址</label>
                <select
                  className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                  value={s.host || '127.0.0.1'}
                  onChange={(e) => setS({ ...s, host: e.target.value })}
                >
                  <option value="127.0.0.1">127.0.0.1（仅本地，推荐）</option>
                  <option value="0.0.0.0">0.0.0.0（全网可访问）</option>
                </select>
                <label className="text-sm">端口</label>
                <Input
                  type="number" className="h-9 w-28"
                  value={s.port ?? 8789}
                  onChange={(e) => setS({ ...s, port: Number(e.target.value) })}
                />
                <Button variant="outline" className="gap-1.5"
                  onClick={() => save({ host: s.host, port: s.port })}>
                  <Save className="h-4 w-4" /> 保存监听设置
                </Button>
              </div>
              <p className="mt-2 text-xs text-muted-foreground">
                改后需重启服务生效。全网监听（0.0.0.0）会让同网段设备都能访问你的管理台和 MCP，
                仅在可信网络使用；命令行 --host / --port 参数优先级更高。
              </p>
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Monitor className="h-4 w-4" /> 浏览器
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex items-center gap-2">
            <select
              className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              value={browser}
              onChange={(e) => setBrowser(e.target.value)}
            >
              {browsers.map((b) => (
                <option key={b} value={b}>{b}</option>
              ))}
            </select>
            <Button variant="outline" onClick={async () => {
              await api.setBrowser(browser); refresh()
            }}>切换</Button>
          </div>
          {s && (
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <select
                className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                value={s.mode}
                onChange={(e) => setS({ ...s, mode: e.target.value })}
              >
                <option value="persistent">persistent（自带 profile）</option>
                <option value="cdp">cdp（连真浏览器）</option>
              </select>
              <Input className="w-[220px]" placeholder="CDP 地址 http://127.0.0.1:9222"
                value={s.cdp} onChange={(e) => setS({ ...s, cdp: e.target.value })} />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!s.headless}
                  onChange={(e) => setS({ ...s, headless: e.target.checked })} />
                无头模式
              </label>
              <Button variant="outline" className="gap-1.5"
                onClick={() => save({ mode: s.mode, cdp: s.cdp, headless: s.headless })}>
                <Save className="h-4 w-4" /> 保存
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="h-4 w-4" /> 提问行为
          </CardTitle>
        </CardHeader>
        <CardContent>
          {s && (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="flex items-center gap-2 text-sm">
                  最小间隔（秒）
                  <Input type="number" className="h-8 w-28" min={0} step={0.5}
                    value={s.min_interval}
                    onChange={(e) => setS({ ...s, min_interval: Number(e.target.value) })} />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  最大间隔（秒）
                  <Input type="number" className="h-8 w-28" min={0} step={0.5}
                    value={s.max_interval}
                    onChange={(e) => setS({ ...s, max_interval: Number(e.target.value) })} />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  等回答超时（秒）
                  <Input type="number" className="h-8 w-28" min={10}
                    value={s.timeout ?? 180}
                    onChange={(e) => setS({ ...s, timeout: Number(e.target.value) })} />
                </label>
                <label className="flex items-center gap-2 text-sm">
                  日志保留（条）
                  <Input type="number" className="h-8 w-28" min={100} step={100}
                    value={s.max_log ?? 10000}
                    onChange={(e) => setS({ ...s, max_log: Number(e.target.value) })} />
                </label>
              </div>
              <div className="mt-3 flex items-center justify-between">
                <label className="flex items-center gap-2 text-sm">
                  <Bell className="h-4 w-4" />
                  <input type="checkbox" checked={!!s.notify}
                    onChange={(e) => setS({ ...s, notify: e.target.checked })} />
                  系统通知（验证码 / 失败）
                </label>
                <Button variant="outline" className="gap-1.5" onClick={() => save({
                  min_interval: s.min_interval, max_interval: s.max_interval,
                  timeout: s.timeout, max_log: s.max_log, notify: s.notify,
                })}>
                  <Save className="h-4 w-4" /> 保存行为设置
                </Button>
              </div>
              <p className="mt-2 text-xs text-muted-foreground">
                超时默认 180s（正常回答 9~15s，留足波动余量）；间隔用于同平台风控降频。
              </p>
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Globe className="h-4 w-4" /> 界面
          </CardTitle>
        </CardHeader>
        <CardContent>
          {s && (
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2 text-sm">
                主题
                <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                  value={s.theme || 'system'}
                  onChange={(e) => save({ theme: e.target.value as Settings['theme'] })}>
                  <option value="light">亮色</option>
                  <option value="dark">暗色</option>
                  <option value="system">跟随系统</option>
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm">
                语言
                <select className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                  value={s.language || 'zh-CN'}
                  onChange={(e) => save({ language: e.target.value as Settings['language'] })}>
                  <option value="zh-CN">简体中文</option>
                  <option value="en">English</option>
                </select>
              </label>
              <span className="text-xs text-muted-foreground">即时生效，无需重启</span>
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="h-4 w-4" /> 登录态
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap items-center gap-2">
            <Button className="gap-1.5" onClick={() => setDialogOpen(true)}>
              <Database className="h-4 w-4" /> 管理登录态（细颗粒度）
            </Button>
            <Button variant="outline" className="gap-1.5" onClick={async () => {
              const r = await api.exportState(); alert('已整包导出: ' + r.path)
            }}><Download className="h-4 w-4" /> 整包导出</Button>
            <Button variant="outline" className="gap-1.5" onClick={async () => {
              const r = await api.importState(); alert('已整包注入 ' + r.count + ' 个 cookie')
            }}><Upload className="h-4 w-4" /> 整包导入</Button>
          </div>
        </CardContent>
      </Card>

      <LoginStateDialog open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  )
}
