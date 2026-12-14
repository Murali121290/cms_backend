import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { Spinner } from '@/components/ui/Spinner'
import { getApiErrorMessage } from '@/api/client'
import { useRBAC } from '@/hooks/useRBAC'
import { opsApi, type LensRef } from './api'
import { OverviewTab } from './OverviewTab'
import { SchedulesTab } from './SchedulesTab'
import { DailyTab } from './DailyTab'

const MAIN_TABS = [
  ['overview', '📊 Operations Overview'],
  ['schedules', '🗂 Current Schedules'],
  ['daily', '📅 Daily Operations'],
] as const
type MainTab = (typeof MAIN_TABS)[number][0]

const refKey = (l: LensRef) => [l.lens, l.as_user || '', l.team || '', l.preview ? 'p' : ''].join('|')

export function OperationsPage() {
  const [params, setParams] = useSearchParams()
  // For now only admins get the full Operations Center; everyone else sees Current Schedules alone.
  const { isAdmin } = useRBAC()
  const tab = (isAdmin ? MAIN_TABS.find(([k]) => k === params.get('tab'))?.[0] || 'overview' : 'schedules') as MainTab
  const lensesQ = useQuery({ queryKey: ['reports-ops-lenses'], queryFn: opsApi.lenses, enabled: isAdmin })
  const options = useMemo(() => [...(lensesQ.data?.lenses || []), ...(lensesQ.data?.previews || [])], [lensesQ.data])
  const selected = useMemo(() => {
    const key = params.get('view')
    return options.find((o) => refKey(o) === key) || lensesQ.data?.lenses[0] || null
  }, [options, params, lensesQ.data])
  const overviewQ = useQuery({
    queryKey: ['reports-ops-overview', selected && refKey(selected)],
    queryFn: () => opsApi.overview(selected),
    enabled: !!selected && tab !== 'schedules',
  })

  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    setParams(next, { replace: true })
  }
  const d = overviewQ.data

  return (
    <div className="mx-auto max-w-[1320px] space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div>
          <Link to="/reports" className="mb-1 inline-flex items-center gap-1 text-xs text-muted hover:text-primary"><ArrowLeft size={12} /> Reports</Link>
          {isAdmin && (
            <>
              <h1 className="font-serif text-3xl font-bold tracking-tight text-text">Operations Center</h1>
              <p className="text-sm text-muted">Project, chapter and stage status, stage owners and who is working on what — scoped to you.</p>
            </>
          )}
        </div>
        <span className="flex-1" />
        {tab !== 'schedules' && options.length > 1 && selected && (
          <label className="text-sm text-muted">
            Viewing as{' '}
            <select className="ml-1 rounded-lg border border-border bg-card px-2.5 py-1.5 text-sm text-text" value={refKey(selected)} onChange={(e) => set({ view: e.target.value })}>
              {(lensesQ.data?.lenses || []).map((o) => <option key={refKey(o)} value={refKey(o)}>{o.label}</option>)}
              {!!lensesQ.data?.previews.length && (
                <optgroup label="Preview as (admin only)">
                  {lensesQ.data.previews.map((o) => <option key={refKey(o)} value={refKey(o)}>{o.label}</option>)}
                </optgroup>
              )}
            </select>
          </label>
        )}
      </div>

      {isAdmin && (
        <div className="flex flex-wrap gap-1.5">
          {MAIN_TABS.map(([k, label]) => (
            <button key={k} type="button" onClick={() => set({ tab: k === 'overview' ? '' : k })}
              className={`rounded-xl border px-4 py-2 text-sm font-bold ${tab === k ? 'border-primary bg-primary text-white' : 'border-border bg-card text-text hover:border-primary/50'}`}>
              {label}
            </button>
          ))}
        </div>
      )}

      {tab !== 'schedules' && d?.lens.preview && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-300">
          <b>Preview</b> — you are seeing exactly what {d.lens.label} sees.
        </div>
      )}

      {tab === 'schedules' ? (
        <SchedulesTab />
      ) : lensesQ.isError || overviewQ.isError ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          {getApiErrorMessage(lensesQ.error || overviewQ.error, 'Could not load the report.')}
        </div>
      ) : !d ? (
        <div className="flex items-center gap-2 p-8 text-muted"><Spinner /> Loading…</div>
      ) : tab === 'daily' ? (
        <DailyTab key={refKey(d.lens)} data={d} />
      ) : (
        <OverviewTab key={refKey(d.lens)} data={d} />
      )}
    </div>
  )
}

export default OperationsPage
