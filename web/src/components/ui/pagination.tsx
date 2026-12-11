import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { t } from '@/lib/i18n'

interface Props {
  page: number
  pages: number
  pageSize: number
  total: number
  onPage: (page: number) => void
  onPageSize?: (size: number) => void
  pageSizeOptions?: number[]
}

/** 分页条：总数 + 每页条数 + 首页/上一页/下一页/末页，全站列表共用。 */
export function Pagination({ page, pages, pageSize, total, onPage, onPageSize, pageSizeOptions = [20, 50, 100, 200] }: Props) {
  if (total === 0) return null
  const btn = 'h-8 w-8 p-0'
  return (
    <div className="mt-3 flex flex-wrap items-center justify-end gap-2 text-xs text-muted-foreground">
      <span className="tabular-nums">
        {t('common.ofTotal').replace('{total}', String(total))}
        {' · '}
        {page} / {pages} {t('common.pageUnit')}
      </span>
      {onPageSize && (
        <Select
          className="h-8 px-2 text-xs"
          value={String(pageSize)}
          onChange={(e) => onPageSize(Number(e.target.value))}
          aria-label={t('common.perPage')}
        >
          {pageSizeOptions.map((n) => (
            <option key={n} value={n}>{t('common.perPageOpt').replace('{n}', String(n))}</option>
          ))}
        </Select>
      )}
      <div className="flex items-center gap-1">
        <Button variant="outline" size="sm" className={btn} disabled={page <= 1} onClick={() => onPage(1)} title={t('common.firstPage')}>
          <ChevronsLeft className="h-3.5 w-3.5" />
        </Button>
        <Button variant="outline" size="sm" className={btn} disabled={page <= 1} onClick={() => onPage(page - 1)} title={t('common.prevPage')}>
          <ChevronLeft className="h-3.5 w-3.5" />
        </Button>
        <Button variant="outline" size="sm" className={btn} disabled={page >= pages} onClick={() => onPage(page + 1)} title={t('common.nextPage')}>
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
        <Button variant="outline" size="sm" className={btn} disabled={page >= pages} onClick={() => onPage(pages)} title={t('common.lastPage')}>
          <ChevronsRight className="h-3.5 w-3.5" />
        </Button>
      </div>
    </div>
  )
}
