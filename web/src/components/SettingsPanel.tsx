import { useEffect, useState } from 'react'
import { Download, Upload, Save, Monitor, Database } from 'lucide-react'
import { api } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import LoginStateDialog from '@/components/LoginStateDialog'

export default function SettingsPanel({ refresh }: { refresh: () => void }) {
  const [s, setS] = useState<{ mode: string; cdp: string; min_interval: number; max_interval: number; xvfb?: boolean } | null>(null)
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
                  await api.setSettings({ mode: s.mode, cdp: s.cdp, xvfb: s.xvfb })
                  refresh()
                }}
              >
                <Save className="h-4 w-4" /> 保存模式
              </Button>
            </div>
          )}
          {s && (
            <p className="mt-3 text-xs text-muted-foreground">
              Xvfb 虚拟屏：有头模式跑在独立虚拟显示上（UA 正常、不打断你），
              但虚拟屏无真 GPU，WebGL 可能显示软件渲染。
              <label className="ml-2 inline-flex items-center gap-1.5">
                <input type="checkbox" checked={!!s.xvfb}
                  onChange={(e) => setS({ ...s, xvfb: e.target.checked })} />
                启用 Xvfb（:99）
              </label>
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
