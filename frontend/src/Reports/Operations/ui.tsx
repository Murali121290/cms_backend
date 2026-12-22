import type { ReactNode } from 'react'
import { downloadStyledXlsx } from '@/utils/styledExcelExport'
import type { ChapterStatus } from './api'
import { STATUS_LABEL } from './model'

const PILL: Record<string, string> = {
  ok: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300',
  am: 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300',
  rd: 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300',
  pr: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300',
  '': 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
}

export function Pill({ tone = '', children }: { tone?: keyof typeof PILL; children: ReactNode }) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2 py-px text-[11px] font-semibold ${PILL[tone]}`}>
      {children}
    </span>
  )
}

const STATUS_TONE: Record<ChapterStatus, keyof typeof PILL> = {
  Completed: 'ok', Delayed: 'rd', Hold: 'am', Waiting: 'pr', 'In progress': '',
}

export function StatusPill({ status }: { status: ChapterStatus }) {
  return <Pill tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Pill>
}

export function Swatch({ color }: { color: string }) {
  return <span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm align-middle" style={{ background: color }} />
}

export function Kpi({ label, value, tone, onClick }: { label: string; value: number; tone?: 'red' | 'amber'; onClick?: () => void }) {
  const color = tone === 'red' ? 'text-red-700' : tone === 'amber' ? 'text-amber-700' : 'text-text'
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!onClick}
      className="rounded-xl border border-border bg-card px-4 py-3 text-left transition-colors enabled:hover:border-primary/50"
    >
      <div className="text-[11px] uppercase tracking-wider text-muted">{label}</div>
      <div className={`text-2xl font-bold ${color}`}>{value}</div>
    </button>
  )
}

export function Panel({ title, right, children }: { title?: ReactNode; right?: ReactNode; children: ReactNode }) {
  return (
    <div className="mb-4 rounded-xl border border-border bg-card p-4">
      {(title || right) && (
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {title && <h3 className="text-sm font-semibold text-text">{title}</h3>}
          <span className="flex-1" />
          {right}
        </div>
      )}
      {children}
    </div>
  )
}

export const th = 'sticky top-0 z-[1] border-b border-border bg-background px-2 py-2 text-left text-[11px] font-semibold uppercase text-muted'
export const td = 'border-b border-border/60 px-2 py-2 align-middle'
export const inputCls = 'rounded-lg border border-border bg-card px-2.5 py-1.5 text-sm text-text'

export function ExportButton({ onClick, label = 'Export to Excel' }: { onClick: () => void; label?: string }) {
  return (
    <button type="button" onClick={onClick} className="rounded-lg border border-border bg-card px-3 py-1.5 text-sm hover:border-primary/50">
      ⬇ {label}
    </button>
  )
}

export const MAX_ROWS = 300

export function MoreRows({ total }: { total: number }) {
  if (total <= MAX_ROWS) return null
  return <div className="p-2 text-xs text-muted">Showing first {MAX_ROWS} of {total} — use filters or Export for all.</div>
}

/** Client-side Excel export of rows already scoped by the server. */
export function exportXlsx(fileName: string, sheet: string, head: string[], rows: (string | number | null)[][]) {
  const statusCol = head.findIndex((h) => h === 'Status' || h === 'Chapter status')
  downloadStyledXlsx(
    fileName,
    head,
    rows.map((values) => {
      const isDelayed = statusCol >= 0 && String(values[statusCol] ?? '').trim().toLowerCase() === 'delayed'
      return {
        values,
        tone: isDelayed ? 'delay' : 'default',
        toneColumns: isDelayed ? [statusCol] : undefined,
      }
    }),
    sheet
  )
}
