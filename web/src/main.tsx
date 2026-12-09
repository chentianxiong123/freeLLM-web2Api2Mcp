import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'
import { api } from '@/lib/api'
import { applyAppearance } from '@/lib/appearance'

// 启动即应用外观（主题/语言），不再等到进设置页才触发。
// 失败静默（未授权/接口挂了就用系统默认），不阻塞渲染。
api.settings().then(applyAppearance).catch(() => {})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
