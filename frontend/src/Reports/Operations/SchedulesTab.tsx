import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { opsApi, type ScheduleFilters } from './api'
import { DONE_COLOR, SCHEDULE_TRACKS, fmtDate, isProductionView, personName, pruneSchedule, samplesOnly, scheduleCascade, stageColor, trackLabel } from './model'
import { ExportButton, Panel, Pill, StatusPill, Swatch, inputCls, td, th } from './ui'
import { workflowDisplayName } from '@/utils/chapterTrack'

/** Track badge: Sample in violet, plus an amber "Trial" badge for trial projects. */
function TrackBadges({ track, trial }: { track?: string; trial?: boolean }) {
  const sample = track === 'sample'
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <span className={`inline-block whitespace-nowrap rounded-full px-2 py-px text-[11px] font-semibold ${sample
        ? 'bg-violet-100 text-violet-700 dark:bg-violet-950/40 dark:text-violet-300'
        : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
        {trackLabel(track)}
      </span>
      {trial && <span className="inline-block whitespace-nowrap rounded-full bg-amber-100 px-2 py-px text-[11px] font-semibold text-amber-700 dark:bg-amber-950/40 dark:text-amber-300">Trial</span>}
    </span>
  )
}

const DUE_STATUS = [['', '--ALL--'], ['overdue', 'Overdue'], ['today', 'Due today'], ['week', 'Due in 7 days'], ['future', 'Due later'], ['done', 'Completed']]
const CHAPTER_STATUS = [['', '--ALL--'], ['In progress', 'In progress'], ['Delayed', 'Delayed'], ['Waiting', 'Waiting for assignee'], ['Hold', 'On hold / query'], ['Completed', 'Completed']]
const PAGE = 100

const label = 'mb-1 block text-[11px] font-bold uppercase tracking-wide text-text/80'

/** Current Schedules — the same full data (all projects, all clients) for every user; filters run on the server. */
export function SchedulesTab() {
  const [draft, setDraft] = useState<ScheduleFilters>({})
  const [applied, setApplied] = useState<ScheduleFilters>({})
  const [page, setPage] = useState(1)
  const q = useQuery({
    queryKey: ['reports-ops-schedules', applied, page],
    queryFn: () => opsApi.schedules(applied, page, PAGE),
    placeholderData: keepPreviousData,
  })
  const d = q.data
  const apply = (f: ScheduleFilters) => { setApplied(f); setPage(1) }
  const o = d?.options
  // client / project → workflow → stage → team: each list only offers what the choices above it allow
  const set = (patch: Partial<ScheduleFilters>) => setDraft(o ? pruneSchedule(o, { ...draft, ...patch }) : { ...draft, ...patch })
  const cas: ReturnType<typeof scheduleCascade> = o ? scheduleCascade(o, draft) : { projects: [], workflows: [], stages: [], teams: [] }
  const multi = (e: React.ChangeEvent<HTMLSelectElement>) => [...e.target.selectedOptions].map((o) => o.value)
  const n = d?.stages.length ?? 0
  const sel = (key: keyof ScheduleFilters, title: string, opts: (string | string[])[]) => (
    <div>
      <label className={label}>{title}</label>
      <select className={`${inputCls} w-full`} value={(draft[key] as string) || ''} onChange={(e) => set({ [key]: e.target.value })}>
        {opts.map((o) => {
          const [v, t] = Array.isArray(o) ? o : [o, o]
          return <option key={v} value={v}>{t}</option>
        })}
      </select>
    </div>
  )
  const summary = (d?.summary || []).map((s) => ({ ...s, color: s.index >= n ? DONE_COLOR : stageColor(s.index, n), fill: s.index >= n ? DONE_COLOR : stageColor(s.index, n) }))

  return (
    <div>
      <Panel title="Current schedules — filter">
        <div className="grid grid-cols-1 gap-x-3.5 gap-y-2.5 md:grid-cols-4">
          {sel('client', 'Client name', [['', '--ALL--'], ...(o?.clients || [])])}
          <div>
            <label className={label}>Search project</label>
            <input className={`${inputCls} w-full`} placeholder="Code or title" list="ops-sched-projects" value={draft.q || ''}
              onChange={(e) => set({ q: e.target.value })} onKeyDown={(e) => e.key === 'Enter' && apply(draft)} />
            <datalist id="ops-sched-projects">
              {cas.projects.map((p) => <option key={p.code} value={p.code}>{p.title}</option>)}
            </datalist>
          </div>
          {sel('workflow', 'Workflow', [['', '--ALL--'], ...cas.workflows])}
          {sel('stage', 'Stage name', [['', '--ALL--'], ...cas.stages, ['Completed', 'Completed']])}
          {sel('project_type', 'Project type', [['', '--ALL--'], ...(o?.project_types || [])])}
          {sel('project_group', 'Project group', [['', '--ALL--'], ...(o?.project_groups || [])])}
          {sel('due_status', 'Due date status', DUE_STATUS)}
          {sel('chapter_status', 'Chapter status', CHAPTER_STATUS)}
          {sel('priority', 'Priority (cell choice)', [['', '--ALL--'], ...(o?.priorities || [])])}
          <div className="md:row-span-2">
            <label className={label}>Project status (Ctrl+click for many)</label>
            <select multiple size={5} className={`${inputCls} w-full`} value={draft.project_status || []} onChange={(e) => set({ project_status: multi(e) })}>
              {(d?.options.project_statuses || []).map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <div className="md:row-span-2">
            <label className={label}>Department / team (Ctrl+click for many)</label>
            <select multiple size={5} className={`${inputCls} w-full`} value={draft.department || []} onChange={(e) => set({ department: multi(e) })}>
              {cas.teams.map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
          <div className="flex flex-wrap content-end items-end gap-2.5 md:row-span-2">
            <button type="button" className="rounded-lg bg-primary px-4 py-1.5 text-sm font-bold text-white hover:bg-primary-hover" onClick={() => apply({ ...draft, not_allocated: false })}>Filter</button>
            <button type="button" className="rounded-lg border border-border px-3 py-1.5 text-sm" onClick={() => { setDraft({}); apply({}) }}>Reset</button>
            <button type="button" className="text-sm font-bold text-green-600 underline" onClick={() => apply({ not_allocated: true })}>
              Click here for Team not allocated Projects Schedule
            </button>
            {applied.not_allocated && <Pill tone="am">Showing: team not allocated</Pill>}
          </div>
          <div className="md:col-span-4">
            <label className={label}>Track</label>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-sm">
              {SCHEDULE_TRACKS.map(([v, t]) => (
                <label key={v} className="inline-flex cursor-pointer items-center gap-1.5">
                  <input type="checkbox" checked={(draft.tracks || []).includes(v)}
                    onChange={(e) => set({ tracks: e.target.checked ? [...(draft.tracks || []), v] : (draft.tracks || []).filter((x) => x !== v) })} />
                  {t}
                </label>
              ))}
              <span className="text-border">|</span>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input type="checkbox" checked={!!draft.include_trial} onChange={(e) => set({ include_trial: e.target.checked })} />
                Include trial projects
              </label>
              <button type="button" className="rounded-lg border border-violet-300 bg-violet-50 px-3 py-1 text-xs font-bold text-violet-700 hover:bg-violet-100"
                onClick={() => { const f = samplesOnly({ ...draft, not_allocated: false }); setDraft(f); apply(f) }}>
                Samples only
              </button>
              {isProductionView(draft) && <span className="text-xs text-muted">Production view — samples and trial projects hidden</span>}
            </div>
          </div>
        </div>
      </Panel>

      {q.isError && <div className="mb-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">Could not load Current Schedules.</div>}

      <Panel>
        <div className="grid items-center gap-5 md:grid-cols-[380px_1fr]">
          <div className="max-h-[360px] overflow-auto">
            <table className="w-full text-sm">
              <thead><tr>{['Stages', 'Chapters', 'MSS count (pages)'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>
                {summary.map((s) => (
                  <tr key={s.index} className="cursor-pointer hover:bg-primary/5"
                    onClick={() => { const f = { ...applied, not_allocated: false, stage: s.name }; setDraft(f); apply(f) }}>
                    <td className={td}><Swatch color={s.color} />{s.name}</td>
                    <td className={td}>{s.chapters}</td>
                    <td className={td}>{s.mss_pages}</td>
                  </tr>
                ))}
                {!summary.length && <tr><td className={td} colSpan={3}><span className="text-muted">{q.isLoading ? 'Loading…' : 'No rows'}</span></td></tr>}
                <tr><td className={td}><b>Total</b></td><td className={td}><b>{d?.total ?? 0}</b></td><td className={td}><b>{d?.total_mss_pages ?? 0}</b></td></tr>
              </tbody>
            </table>
          </div>
          <div className="text-center">
            <div className="mb-1.5 font-bold text-muted">Pie chart: Stages vs MSS count</div>
            {summary.some((s) => s.mss_pages > 0) ? (
              <div className="mx-auto h-[240px] max-w-[420px]">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={summary} dataKey="mss_pages" nameKey="name" outerRadius={105} isAnimationActive={false} />
                    <Tooltip />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <div className="text-sm text-muted">No MSS pages recorded for these rows</div>
            )}
          </div>
        </div>
      </Panel>

      <Panel
        title={<>{d?.total ?? 0} chapters</>}
        right={<ExportButton onClick={() => { window.location.href = opsApi.schedulesExportUrl(applied) }} />}
      >
        <div className="max-h-[540px] overflow-auto">
          <table className="w-full text-sm">
            <thead>
              <tr>{['Client', 'Project', 'Type / Group', 'Project status', 'Workflow', 'Department', 'Chapter', 'Stage', 'Assignee', 'Received', 'Planned start', 'Planned end', 'MSS pg', 'Status', 'Track'].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {(d?.rows || []).map((c) => {
                const s = d!.stages[c.stage_index]
                return (
                  <tr key={c.project + '|' + c.chapter}>
                    <td className={td}>{c.client}</td>
                    <td className={td}><b>{c.project}</b></td>
                    <td className={td}>{c.project_type}<div className="text-xs text-muted">{c.project_group}</div></td>
                    <td className={td}>{c.project_status || '—'}</td>
                    <td className={td} title={c.workflow || undefined}>{workflowDisplayName(c.workflow) || '—'}</td>
                    <td className={td}>{c.department || <Pill tone="am">Not allocated</Pill>}</td>
                    <td className={td}>{c.chapter}</td>
                    <td className={td}>{s ? <><Swatch color={stageColor(c.stage_index, n)} />{s.name}</> : <Pill tone="ok">Done</Pill>}</td>
                    <td className={td}>{c.assignee ? personName(d!.people, c.assignee) : c.stage_index < n ? <Pill tone="pr">unassigned</Pill> : '—'}</td>
                    <td className={td}>{fmtDate(c.received)}</td>
                    <td className={td}>{fmtDate(c.planned_start)}</td>
                    <td className={td}>{fmtDate(c.planned_end)}</td>
                    <td className={td}>{c.mss_pages || ''}</td>
                    <td className={td}><StatusPill status={c.status} />{c.delay_days ? <span className="ml-1 text-xs text-muted">{c.delay_days}d</span> : null}</td>
                    <td className={td}><TrackBadges track={c.track} trial={c.trial} /></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {d && d.total > PAGE && (
          <div className="mt-2 flex items-center gap-2 text-sm">
            <button type="button" className="rounded border border-border px-2 py-1 disabled:opacity-40" disabled={page <= 1} onClick={() => setPage(page - 1)}>‹ Prev</button>
            <span className="text-muted">Page {page} of {Math.ceil(d.total / PAGE)}</span>
            <button type="button" className="rounded border border-border px-2 py-1 disabled:opacity-40" disabled={page * PAGE >= d.total} onClick={() => setPage(page + 1)}>Next ›</button>
          </div>
        )}
      </Panel>
    </div>
  )
}
