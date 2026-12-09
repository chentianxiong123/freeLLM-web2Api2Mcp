import { setLang, type Lang } from '@/lib/i18n'
import type { Settings } from '@/lib/api'

/** 应用外观（主题 + 语言）。App 启动时调一次，设置页改动时再调。 */
export function applyAppearance(s: Settings | null) {
  if (!s) return
  const theme = s.theme || 'system'
  const dark = theme === 'dark' || (theme === 'system' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  if (s.language) setLang(s.language as Lang)
}
