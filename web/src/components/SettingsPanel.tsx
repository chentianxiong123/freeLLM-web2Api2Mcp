import { useEffect, useState } from 'react'
import { Download, Upload, Save, Monitor, Database } from 'lucide-react'
import { api } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import LoginStateDialog from '@/components/LoginStateDialog'

export default function SettingsPanel({ refresh }: { refresh: () => void }) {
  const [s, setS] = useState<{ mode: string; cdp: string; min_interval: number; max_interval: number; timeout?: number; headless?: boolean } | null>(null)
  const [browser, setBrowser] = useState<string>('')
  const [browsers, setBrowsers] = useState<string[]>([])
  const [dialogOpen, setDialogOpen] = useState(false)

  useEffect(() => {
    api.settings().then(setS)
    api.browser().then((b) => {
      setBrowser(b.current)
      setBrowsers(b.available)
    })
  }, [])

  return (
    <div className="max-w-2xl space-y-5">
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
                <option key={b} value={b}>
                  {b}
                </option>
              ))}
            </select>
            <Button
              variant="outline"
              onClick={async () => {
                await api.setBrowser(browser)
                refresh()
              }}
            >
              切换
            </Button>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Database className="h-4 w-4" /> 运行模式
          </CardTitle>
        </CardHeader>
        <CardContent>
          {s && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
                value={s.mode}
                onChange={(e) => setS({ ...s, mode: e.target.value })}
              >
                <option value="persistent">persistent（自带 profile）</option>
                <option value="cdp">cdp（连真浏览器）</option>
              </select>
              <Input
                className="w-[220px]"
                placeholder="CDP 地址 http://127.0.0.1:9222"
                value={s.cdp}
                onChange={(e) => setS({ ...s, cdp: e.target.value })}
              />
              <Button
                variant="outline"
                className="gap-1.5"
                onClick={async () => {
                  await api.setSettings({ mode: s.mode, cdp: s.cdp, timeout: s.timeout, headless: s.headless })
                  refresh()
                }}
              >
                <Save className="h-4 w-4" /> 保存模式
              </Button>
            </div>
          )}
          {s && (
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <label className="flex items-center gap-2 text-sm">
                等回答超时（秒）
                <Input
                  type="number"
                  className="h-8 w-28"
                  min={10}
                  value={s.timeout ?? 180}
                  onChange={(e) => setS({ ...s, timeout: Number(e.target.value) })}
                />
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={!!s.headless}
                  onChange={(e) => setS({ ...s, headless: e.target.checked })} />
                无头模式（改后需重启服务生效）
              </label>
            </div>
          )}
          {s && (
            <p className="mt-2 text-xs text-muted-foreground">
              超时默认 180s：正常回答 9~15s，留足上游波动余量；太小会偶发超时，太大会让卡住的请求占锁更久。
            </p>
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
            <Button
              variant="outline"
              className="gap-1.5"
              onClick={async () => {
                const r = await api.exportState()
                alert('已整包导出: ' + r.path)
              }}
            >
              <Download className="h-4 w-4" /> 整包导出
            </Button>
            <Button
              variant="outline"
              className="gap-1.5"
              onClick={async () => {
                const r = await api.importState()
                alert('已整包注入 ' + r.count + ' 个 cookie')
              }}
            >
              <Upload className="h-4 w-4" /> 整包导入
            </Button>
          </div>
        </CardContent>
      </Card>

      <LoginStateDialog open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  )
}
