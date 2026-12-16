import { useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowRight, ChartColumn } from 'lucide-react'
import { opsApi } from './api'

const SHORTCUTS = [
  ['overview', '📊 Operations Overview', 'Status, stages, owners, people'],
  ['schedules', '🗂 Current Schedules', 'Filter form, MSS chart, Excel'],
  ['daily', '📅 Daily Operations', "Today's work, stage-wise load"],
] as const

/** "Operations Center" card shown above the existing report cards on /reports (add-only). */
export function OperationsCard() {
  const navigate = useNavigate()
  const q = useQuery({ queryKey: ['reports-ops-summary'], queryFn: opsApi.summary, staleTime: 60_000 })
  const s = q.data
  const go = (tab: string) => navigate(tab === 'overview' ? '/reports/operations' : `/reports/operations?tab=${tab}`)
  const kpi = (label: string, v: number | undefined, color = 'text-text') => (
    <div className="rounded-lg border border-border px-3 py-2">
      <div className="text-[10.5px] uppercase tracking-wider text-muted">{label}</div>
      <div className={`text-xl font-bold ${color}`}>{v ?? '—'}</div>
    </div>
  )
  return (
    <div className="relative grid gap-6 rounded-xl border-[1.5px] border-indigo-200 bg-card p-6 md:grid-cols-[1.1fr_1.4fr] dark:border-indigo-900">
      <span className="absolute -top-2.5 left-5 rounded-full bg-indigo-600 px-2.5 py-0.5 text-[10.5px] font-bold uppercase tracking-wider text-white">New</span>
      <div>
        <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950/30">
          <ChartColumn size={24} />
        </div>
        <h3 className="mt-3 text-xl font-semibold text-text">Operations Center</h3>
        <p className="mt-1 text-sm leading-relaxed text-muted">
          One place for every level: project, chapter and stage status, stage owners, who is working on what — with Current
          Schedules and Daily Operations. You only see data in your scope.
        </p>
        <div>
          <button type="button" onClick={() => go('overview')}
            className="mt-3.5 inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-indigo-700">
            Open Operations Center <ArrowRight size={14} />
          </button>
        </div>
      </div>
      <div>
        <div className="mb-3.5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {kpi('Projects', s?.projects)}
          {kpi('Open chapters', s?.open_chapters)}
          {kpi('Delayed', s?.delayed, 'text-red-700')}
          {kpi('Due in 7 days', s?.due_7_days, 'text-amber-700')}
        </div>
        <div className="grid gap-2.5 sm:grid-cols-3">
          {SHORTCUTS.map(([tab, title, sub]) => (
            <button key={tab} type="button" onClick={() => go(tab)}
              className="rounded-lg border border-border bg-background px-3 py-2.5 text-left hover:border-indigo-400 hover:bg-card">
              <b className="block text-sm text-text">{title}</b>
              <span className="text-xs text-muted">{sub}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
