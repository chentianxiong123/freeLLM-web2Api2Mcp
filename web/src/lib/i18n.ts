/** 轻量 i18n：字典 + t() + 语言切换事件。无外部依赖。 */
import { useEffect, useState } from 'react'
export type Lang = 'zh-CN' | 'en'

const DICT: Record<string, { zh: string; en: string }> = {
  // 导航/通用
  'common.save': { zh: '保存', en: 'Save' },
  'common.confirm': { zh: '确定', en: 'Confirm' },

  // 总览

  // 用量卡

  // 任务日志

  // 会话池

  // 设置
  'settings.listen': { zh: '服务监听', en: 'Server Listen' },
  'settings.local': { zh: '127.0.0.1（仅本地，推荐）', en: '127.0.0.1 (local only, recommended)' },
  'settings.all': { zh: '0.0.0.0（全网可访问）', en: '0.0.0.0 (all interfaces)' },
  'settings.listenHint': { zh: '改后需重启服务生效。全网监听会让同网段设备都能访问管理台和 MCP，仅在可信网络使用；命令行参数优先级更高。', en: 'Requires restart. All-interfaces exposes the console and MCP to your LAN; only use on trusted networks. CLI args take precedence.' },
  'settings.browser': { zh: '浏览器', en: 'Browser' },
  'settings.switch': { zh: '切换', en: 'Switch' },
  'settings.persistent': { zh: 'persistent（自带 profile）', en: 'persistent (own profile)' },
  'settings.cdp': { zh: 'cdp（连真浏览器）', en: 'cdp (connect to real browser)' },
  'settings.cdpAddr': { zh: 'CDP 地址 http://127.0.0.1:9222', en: 'CDP address http://127.0.0.1:9222' },
  'settings.headless': { zh: '无头模式', en: 'Headless' },
  'settings.behavior': { zh: '风控与运行参数', en: 'Rate Limits & Runtime' },
  'settings.behaviorHint': { zh: '防上游风控的随机间隔 + 等回答超时 + 日志保留 + 通知开关。超时默认 180s（正常回答 9~15s，留足波动余量）。', en: 'Random intervals against upstream rate limits + answer timeout + log retention + notifications. Default timeout 180s (normal answers take 9~15s).' },
  'settings.minInterval': { zh: '最小间隔（秒）', en: 'Min interval (s)' },
  'settings.maxInterval': { zh: '最大间隔（秒）', en: 'Max interval (s)' },
  'settings.timeout': { zh: '等回答超时（秒）', en: 'Answer timeout (s)' },
  'settings.maxLog': { zh: '日志保留（条）', en: 'Log retention' },
  'settings.notify': { zh: '系统通知（总开关）', en: 'System notifications (master)' },
  'settings.notifyCaptcha': { zh: '验证码（需人工处理）', en: 'CAPTCHA (needs human)' },
  'settings.notifySuccess': { zh: '成功（默认静音）', en: 'Success (silent by default)' },
  'settings.notifyFailure': { zh: '失败', en: 'Failure' },
  'settings.appearance': { zh: '界面', en: 'Appearance' },
  'settings.theme': { zh: '主题', en: 'Theme' },
  'settings.light': { zh: '亮色', en: 'Light' },
  'settings.dark': { zh: '暗色', en: 'Dark' },
  'settings.systemTheme': { zh: '跟随系统', en: 'System' },
  'settings.language': { zh: '语言', en: 'Language' },
  'settings.zhCN': { zh: '简体中文', en: '简体中文' },
  'settings.en': { zh: 'English', en: 'English' },
  'settings.instant': { zh: '即时生效，无需重启', en: 'Applies instantly, no restart' },
  'settings.loginState': { zh: '登录态', en: 'Login State' },
  'settings.manageLogin': { zh: '管理登录态（细颗粒度）', en: 'Manage login state (granular)' },
  'settings.exportAll': { zh: '整包导出', en: 'Export all' },
  'settings.importAll': { zh: '整包导入', en: 'Import all' },
  'settings.exported': { zh: '已整包导出', en: 'Exported' },
  'settings.imported': { zh: '已整包注入', en: 'Imported' },
  'settings.cookies': { zh: '个 cookie', en: 'cookies' },
  'settings.security': { zh: '访问密码', en: 'Access Password' },
  'settings.password': { zh: '密码', en: 'Password' },
  'settings.passwordHint': { zh: '设置后，访问管理台与 MCP 需提供 Bearer token 或密码。留空 = 不启用。', en: 'When set, console and MCP require a Bearer token or password. Empty = disabled.' },
  'settings.passwordOff': { zh: '关闭密码验证', en: 'Disable password' },
  'settings.passwordOffHint': { zh: '关闭后任何人都能访问管理台和 MCP（仅可信网络使用）。', en: 'Anyone can then access console and MCP (trusted networks only).' },
  'settings.ipWhitelist': { zh: 'IP 白名单（逗号分隔，留空=不限）', en: 'IP allowlist (comma-separated, empty = any)' },
}

let current: Lang = 'zh-CN'

export function setLang(lang: Lang) {
  current = lang
  document.documentElement.lang = lang
  window.dispatchEvent(new Event('languagechange'))
}

export function getLang(): Lang { return current }

/** t('key') — 未命中返回 key 本身，方便发现漏翻 */
export function t(key: string): string {
  const e = DICT[key]
  if (!e) return key
  return current === 'en' ? e.en : e.zh
}

/** 订阅语言变化，强制组件重渲染 */
export function useLang(): Lang {
  const [lang, setLangState] = useState<Lang>(current)
  useEffect(() => {
    const h = () => setLangState(current)
    window.addEventListener('languagechange', h)
    return () => window.removeEventListener('languagechange', h)
  }, [])
  return lang
}
