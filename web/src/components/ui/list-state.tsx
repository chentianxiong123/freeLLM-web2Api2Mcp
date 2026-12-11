import type { ReactNode } from 'react'
import { Loader2 } from 'lucide-react'
import { cn } from '@/lib/utils'
import { t } from '@/lib/i18n'

interface Props {
  /** 加载中：显示转圈 + 文案（替代空白闪烁） */
  loading?: boolean
  /** 空态文案（无数据/无筛选结果时传） */
  emptyText?: string
  /** 有数据时渲染子节点 */
  children?: ReactNode
  className?: string
}

/** 列表空态/加载态统一件：避免各页自己写一遍「暂无…」表格行。 */
export function ListState({ loading, emptyText, children, className }: Props) {
  if (loading) {
    return (
      <div className={cn('flex items-center justify-center gap-2 py-10 text-sm text-muted-foreground', className)}>
        <Loader2 className="h-4 w-4 animate-spin" /> {t('common.loading')}
      </div>
    )
  }
  if (emptyText) {
    return (
      <div className={cn('py-10 text-center text-sm text-muted-foreground', className)}>
        {emptyText}
      </div>
    )
  }
  return <>{children}</>
}
