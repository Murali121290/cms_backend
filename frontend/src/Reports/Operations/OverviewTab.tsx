import { useMemo, useState } from 'react'
import type { OpsChapter, OpsProject, OverviewResponse } from './api'
import {
  DONE_COLOR, STATUS_LABEL, daysFrom, filterChapters, fmtDate, initials, kpis, loadStatus, overviewTabs, ownerName,
  personName, stageColor, type ChapterFilter,
} from './model'
import { ExportButton, Kpi, MAX_ROWS, MoreRows, Panel, Pill, StatusPill, Swatch, exportXlsx, inputCls, td, th } from './ui'

const TAB_LABEL: Record<string, string> = {
  overview: 'Overview', projects: 'Projects', stages: 'Stages · where is it', people: 'People', chapters: 'Chapters', mywork: 'My work',
}

const EMPTY: ChapterFilter = { q: '', client: '', stage: '', status: 'open' }

export function OverviewTab({ data }: { data: OverviewResponse }) {
  const kind = data.lens.lens
  const tabs = overviewTabs(kind)
  const [tab, setTab] = useState(tabs[0])
  const [filter, setFilter] = useState<ChapterFilter>(EMPTY)
  const [project, setProject] = useState<string | null>(null)
  const active = tabs.includes(tab) ? tab : tabs[0]
  const k = kpis(data)
  const op = kind === 'operator'

  const goChapters = (patch: Partial<ChapterFilter>) => {
    setFilter({ ...EMPTY, ...patch })
    setTab(op ? 'mywork' : 'chapters')
  }

  return (
    <div>
      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-6">
        <Kpi label="Clients" value={k.clients} onClick={tabs.includes('overview') ? () => setTab('overview') : undefined} />
        <Kpi label="Projects" value={k.projects} onClick={() => setTab('projects')} />
        <Kpi label="Open chapters" value={k.open} onClick={() => goChapters({ status: 'open' })} />
        <Kpi label="Delayed" value={k.delayed} tone="red" onClick={() => goChapters({ status: 'Delayed' })} />
        <Kpi label="Due in 7 days" value={k.dueSoon} tone="amber" onClick={() => goChapters({ status: 'due' })} />
        <Kpi label="People working now" value={k.peopleWorking} onClick={tabs.includes('people') ? () => setTab('people') : undefined} />
      </div>
      <div className="mb-3 flex gap-1 border-b border-border">
        {tabs.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3.5 py-2 text-sm font-semibold ${active === t ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'}`}
          >
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>
      {active === 'overview' && <OverviewSummary data={data} onStage={(i) => goChapters({ stage: String(i) })} />}
      {active === 'projects' && <ProjectsTable data={data} onOpen={setProject} />}
      {active === 'stages' && <StagesView data={data} onStage={(i) => goChapters({ stage: String(i) })} />}
      {active === 'people' && <PeopleTable data={data} />}
      {(active === 'chapters' || active === 'mywork') && (
        <ChaptersTable data={data} filter={filter} setFilter={setFilter} mine={active === 'mywork'} onOpen={setProject} />
      )}
      {project && <ProjectDrawer data={data} code={project} onClose={() => setProject(null)} />}
    </div>
  )
}

export function Pipeline({ data, onStage }: { data: OverviewResponse; onStage: (i: number) => void }) {
  const n = data.stages.length
  const kind = data.lens.lens
  const done = data.chapters.filter((c) => c.stage_index >= n).length
  if (!n) return <div className="text-sm text-muted">No stage data.</div>
  return (
    <div>
      <div className="mb-1.5 text-xs text-muted">
        Where are the chapters right now? Click a stage to list its chapters. Completed: <b>{done}</b>
      </div>
      <div className="grid auto-cols-[minmax(140px,1fr)] grid-flow-col gap-2 overflow-x-auto pb-1.5">
        {data.stages.map((s) => {
          const mine = data.chapters.filter((c) => c.stage_index === s.index)
          const tot = data.stage_totals && !s.in_scope ? data.stage_totals[s.index] : null
          const count = tot ? tot.total : mine.length
          const delayed = tot ? tot.delayed : mine.filter((c) => c.status === 'Delayed').length
          const waiting = tot ? tot.waiting : mine.filter((c) => c.status === 'Waiting').length
          const hold = tot ? tot.hold : mine.filter((c) => c.status === 'Hold').length
          const hidden = kind === 'operator' && !s.in_scope
          const workers = new Set(mine.map((c) => c.assignee).filter(Boolean)).size
          return (
            <button
              key={s.index}
              type="button"
              disabled={!s.in_scope}
              onClick={() => onStage(s.index)}
              className={`rounded-xl border border-border border-t-4 bg-card p-2.5 text-left ${s.in_scope ? 'hover:border-primary/50' : 'cursor-default opacity-40'}`}
              style={{ borderTopColor: stageColor(s.index, n) }}
            >
              <div className="text-[12.5px] font-semibold">{s.name}</div>
              <div className="text-[11px] text-muted">Owner: {ownerName(data.people, s)}</div>
              <div className="text-2xl font-bold">{hidden ? '—' : count}</div>
              {!hidden && (
                <div className="flex flex-wrap gap-1">
                  {delayed > 0 && <Pill tone="rd">{delayed} delayed</Pill>}
                  {waiting > 0 && <Pill tone="pr">{waiting} waiting</Pill>}
                  {hold > 0 && <Pill tone="am">{hold} hold</Pill>}
                </div>
              )}
              <div className="mt-1 text-[11px] text-muted">
                {s.in_scope ? (kind !== 'operator' ? `${workers} people working` : '') : 'counts only'}
              </div>
            </button>
          )
        })}
      </div>
    </div>
  )
}

function OverviewSummary({ data, onStage }: { data: OverviewResponse; onStage: (i: number) => void }) {
  const n = data.stages.length
  const group = (key: 'client' | 'pm') => {
    const m = new Map<string, { p: Set<string>; o: number; c: number; d: number }>()
    data.chapters.forEach((c) => {
      const k = (key === 'pm' ? c.pm : c.client) || '(none)'
      const v = m.get(k) || { p: new Set(), o: 0, c: 0, d: 0 }
      v.p.add(c.project)
      if (c.stage_index < n) v.o++
      else v.c++
      if (c.status === 'Delayed') v.d++
      m.set(k, v)
    })
    return [...m.entries()].sort((a, b) => b[1].o - a[1].o)
  }
  const table = (title: string, label: string, rows: ReturnType<typeof group>, pm: boolean) => (
    <Panel title={title}>
      <div className="max-h-[420px] overflow-auto">
        <table className="w-full text-sm">
          <thead><tr>{[label, 'Projects', 'Open ch.', 'Completed', 'Delayed', 'On-time'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
          <tbody>
            {rows.map(([k, v]) => {
              const ot = v.o ? Math.round((100 * (v.o - v.d)) / v.o) : 100
              return (
                <tr key={k}>
                  <td className={td}><b>{pm ? personName(data.people, k) : k}</b></td>
                  <td className={td}>{v.p.size}</td>
                  <td className={td}>{v.o}</td>
                  <td className={td}>{v.c}</td>
                  <td className={td}>{v.d ? <Pill tone="rd">{v.d}</Pill> : 0}</td>
                  <td className={td}>
                    <span className="mr-1.5 inline-block h-2 w-24 overflow-hidden rounded-full bg-slate-100 align-middle">
                      <i className="block h-full" style={{ width: `${ot}%`, background: ot < 80 ? '#f59e0b' : DONE_COLOR }} />
                    </span>
                    {ot}%
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
  const byClient = table('By client', 'Client', group('client'), false)
  const byPm = table('By Project Manager', 'PM', group('pm'), true)
  return (
    <div>
      <Panel title="Stage pipeline"><Pipeline data={data} onStage={onStage} /></Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        {data.lens.lens === 'senior' ? <>{byPm}{byClient}</> : <>{byClient}{byPm}</>}
      </div>
    </div>
  )
}

function projectStatus(p: OpsProject, chapters: OpsChapter[], today: string, n: number) {
  const open = chapters.filter((c) => c.stage_index < n)
  const delayed = open.filter((c) => c.status === 'Delayed').length
  const dl = p.due_date ? daysFrom(today, p.due_date) : 999
  if (!open.length) return <Pill tone="ok">Completed</Pill>
  if (delayed && dl <= 7) return <Pill tone="rd">At risk</Pill>
  if (delayed) return <Pill tone="am">Delayed chapters</Pill>
  return <Pill tone="ok">On track</Pill>
}

function ProjectsTable({ data, onOpen }: { data: OverviewResponse; onOpen: (c: string) => void }) {
  const [client, setClient] = useState('')
  const n = data.stages.length
  const op = data.lens.lens === 'operator'
  const mine = data.lens.lens === 'manager' || data.lens.lens === 'owner'
  const clients = useMemo(() => [...new Set(data.projects.map((p) => p.client))].sort(), [data])
  const rows = data.projects.filter((p) => !client || p.client === client)
  const chs = (code: string) => data.chapters.filter((c) => c.project === code)
  const doExport = () =>
    exportXlsx('projects.xlsx', 'Projects', ['Project', 'Title', 'Client', 'PM', 'Due', 'Chapters', 'Completed', 'Delayed', 'Project status'],
      rows.map((p) => [p.code, p.title, p.client, personName(data.people, p.pm), p.due_date, p.total ?? chs(p.code).length, p.done, p.delayed ?? chs(p.code).filter((c) => c.status === 'Delayed').length, p.project_status]))
  return (
    <Panel
      title={
        <select className={inputCls} value={client} onChange={(e) => setClient(e.target.value)}>
          <option value="">All clients</option>
          {clients.map((c) => <option key={c}>{c}</option>)}
        </select>
      }
      right={<><span className="text-xs text-muted">{rows.length} projects · click a project for the chapter × stage view</span><ExportButton onClick={doExport} /></>}
    >
      <div className="max-h-[540px] overflow-auto">
        <table className="w-full text-sm">
          <thead>
            <tr>
              {['Project', 'Client', 'PM', 'Due', ...(op ? ['My chapters'] : ['Progress', 'Where are the chapters']), ...(mine ? ['In your stages'] : []), 'Delayed', 'Status'].map((h) => <th key={h} className={th}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, MAX_ROWS).map((p) => {
              const own = chs(p.code)
              const total = p.total ?? own.length
              const done = p.done ?? 0
              const dl = p.due_date ? daysFrom(data.today, p.due_date) : null
              return (
                <tr key={p.code} className="cursor-pointer hover:bg-primary/5" onClick={() => onOpen(p.code)}>
                  <td className={td}><b>{p.code}</b><div className="text-xs text-muted">{p.title}</div></td>
                  <td className={td}>{p.client}</td>
                  <td className={td}>{personName(data.people, p.pm)}</td>
                  <td className={td}>
                    {fmtDate(p.due_date)}
                    {dl !== null && <div className={`text-xs ${dl <= 7 ? 'text-red-700' : 'text-muted'}`}>{dl} days</div>}
                  </td>
                  {op ? (
                    <td className={td}>{own.length}</td>
                  ) : (
                    <>
                      <td className={td}>
                        <span className="mr-1.5 inline-block h-2 w-24 overflow-hidden rounded-full bg-slate-100 align-middle">
                          <i className="block h-full bg-emerald-600" style={{ width: `${total ? (100 * done) / total : 0}%` }} />
                        </span>
                        {done}/{total}
                      </td>
                      <td className={td}>
                        <div className="flex h-2.5 w-48 overflow-hidden rounded bg-slate-100">
                          {Object.entries(p.by_stage).sort((a, b) => Number(a[0]) - Number(b[0])).map(([i, cnt]) => (
                            <i key={i} title={`${Number(i) >= n ? 'Completed' : data.stages[Number(i)].name}: ${cnt}`}
                              style={{ width: `${(100 * cnt) / Math.max(total, 1)}%`, background: Number(i) >= n ? DONE_COLOR : stageColor(Number(i), n) }} />
                          ))}
                        </div>
                      </td>
                    </>
                  )}
                  {mine && <td className={td}>{own.length}</td>}
                  <td className={td}>{p.delayed ?? own.filter((c) => c.status === 'Delayed').length}</td>
                  <td className={td}>{projectStatus(p, own, data.today, n)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <MoreRows total={rows.length} />
      </div>
      {!op && (
        <div className="mt-2 flex flex-wrap gap-3 text-xs text-muted">
          {data.stages.map((s) => <span key={s.index}><Swatch color={stageColor(s.index, n)} />{s.name}</span>)}
          <span><Swatch color={DONE_COLOR} />Completed</span>
        </div>
      )}
    </Panel>
  )
}

function StagesView({ data, onStage }: { data: OverviewResponse; onStage: (i: number) => void }) {
  const kind = data.lens.lens
  const own = kind === 'manager' || kind === 'owner'
  return (
    <div>
      <Panel title="Stage pipeline"><Pipeline data={data} onStage={onStage} /></Panel>
      {own && data.stages.filter((s) => s.in_scope).map((s) => {
        const cs = data.chapters.filter((c) => c.stage_index === s.index)
        const incoming = s.index > 0 && data.stage_totals ? data.stage_totals[s.index - 1]?.total ?? 0 : 0
        const people = [...new Set([...s.workers, ...cs.map((c) => c.assignee).filter((x): x is string => !!x)])]
        return (
          <Panel key={s.index} title={<>{s.name} <span className="text-xs font-normal text-muted">· owner {ownerName(data.people, s)}</span></>}>
            <div className="mb-2 flex flex-wrap gap-1.5">
              <Pill>{cs.length} in stage</Pill>
              <Pill>{cs.filter((c) => c.status === 'In progress').length} in progress</Pill>
              <Pill tone="pr">{cs.filter((c) => c.status === 'Waiting').length} waiting for assignee</Pill>
              <Pill tone="rd">{cs.filter((c) => c.status === 'Delayed').length} delayed</Pill>
              <Pill tone="am">{cs.filter((c) => c.status === 'Hold').length} on hold</Pill>
              <Pill tone="ok">⇢ {incoming} incoming from {s.index > 0 ? data.stages[s.index - 1].name : '—'}</Pill>
            </div>
            <table className="w-full text-sm">
              <thead><tr>{['Person', 'Role', 'Working on', 'Open', 'Delayed'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>
                {people.map((u) => {
                  const it = cs.filter((c) => c.assignee === u)
                  return (
                    <tr key={u}>
                      <td className={td}><b>{personName(data.people, u)}</b></td>
                      <td className={td}>{data.people[u]?.role || ''}</td>
                      <td className={td}>{it.slice(0, 3).map((c) => `${c.project} ${c.chapter}`).join(', ') || <span className="text-muted">free</span>}{it.length > 3 ? ' …' : ''}</td>
                      <td className={td}>{it.length}</td>
                      <td className={td}>{it.filter((c) => c.status === 'Delayed').length}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Panel>
        )
      })}
    </div>
  )
}

function PeopleTable({ data }: { data: OverviewResponse }) {
  const [team, setTeam] = useState('')
  const n = data.stages.length
  const pm = data.lens.lens === 'pm'
  const teams = [...new Set(data.scope_people.map((u) => data.people[u]?.team).filter(Boolean))].sort() as string[]
  const rows = data.scope_people
    .filter((u) => !team || data.people[u]?.team === team)
    .map((u) => ({ u, it: data.chapters.filter((c) => c.assignee === u && c.stage_index < n) }))
    .sort((a, b) => b.it.length - a.it.length)
  const doExport = () =>
    exportXlsx('people.xlsx', 'People', ['Person', 'Role', 'Team', 'Open items', 'Delayed', 'Load'],
      rows.map(({ u, it }) => [personName(data.people, u), data.people[u]?.role || '', data.people[u]?.team || '', it.length, it.filter((c) => c.status === 'Delayed').length, loadStatus(it.length)]))
  return (
    <Panel
      title={
        <select className={inputCls} value={team} onChange={(e) => setTeam(e.target.value)}>
          <option value="">All teams</option>
          {teams.map((t) => <option key={t}>{t}</option>)}
        </select>
      }
      right={<><span className="text-xs text-muted">{pm ? 'Counts include only work on your projects.' : 'Free = nothing open · Overloaded = 4+ open items.'}</span><ExportButton onClick={doExport} /></>}
    >
      <div className="max-h-[540px] overflow-auto">
        <table className="w-full text-sm">
          <thead><tr>{['Person', 'Role', 'Team', 'Now working on', pm ? 'Items on your projects' : 'Open items', 'Delayed', 'Load'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
          <tbody>
            {rows.slice(0, MAX_ROWS).map(({ u, it }) => {
              const d = it.filter((c) => c.status === 'Delayed').length
              const load = loadStatus(it.length)
              return (
                <tr key={u}>
                  <td className={td}><b>{personName(data.people, u)}</b></td>
                  <td className={td}>{data.people[u]?.role || ''}</td>
                  <td className={td}>{data.people[u]?.team || ''}</td>
                  <td className={td}>
                    {it.slice(0, 2).map((c) => <div key={c.project + c.chapter}>{c.project} {c.chapter} · {data.stages[c.stage_index]?.name}</div>)}
                    {!it.length && <span className="text-muted">—</span>}
                    {it.length > 2 && <div className="text-xs text-muted">+{it.length - 2} more</div>}
                  </td>
                  <td className={td}>{it.length}</td>
                  <td className={td}>{d ? <Pill tone="rd">{d}</Pill> : 0}</td>
                  <td className={td}><Pill tone={load === 'Free' ? '' : load === 'Overloaded' ? 'rd' : 'ok'}>{load}</Pill></td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <MoreRows total={rows.length} />
      </div>
    </Panel>
  )
}

function ChaptersTable({ data, filter, setFilter, mine, onOpen }: {
  data: OverviewResponse; filter: ChapterFilter; setFilter: (f: ChapterFilter) => void; mine: boolean; onOpen: (c: string) => void
}) {
  const n = data.stages.length
  const rows = filterChapters(data, filter)
  const titles = new Map(data.projects.map((p) => [p.code, p.title]))
  const clients = [...new Set(data.chapters.map((c) => c.client))].sort()
  const scoped = data.stages.filter((s) => s.in_scope)
  const doExport = () =>
    exportXlsx('chapters.xlsx', 'Chapters', ['Client', 'Project', 'Title', 'Chapter', 'Stage', 'Stage owner', 'Assignee', 'Planned start', 'Planned end', 'Status', 'Delay days'],
      rows.map((c) => {
        const s = data.stages[c.stage_index]
        return [c.client, c.project, titles.get(c.project) || '', c.chapter, s ? s.name : 'Completed', s ? ownerName(data.people, s, c.pm) : '', c.assignee ? personName(data.people, c.assignee) : '', c.planned_start, c.planned_end, STATUS_LABEL[c.status], c.delay_days || null]
      }))
  return (
    <Panel
      title={
        <div className="flex flex-wrap gap-2">
          <input className={inputCls} placeholder="Search project / chapter / person" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
          <select className={inputCls} value={filter.client} onChange={(e) => setFilter({ ...filter, client: e.target.value })}>
            <option value="">All clients</option>
            {clients.map((c) => <option key={c}>{c}</option>)}
          </select>
          {!mine && (
            <select className={inputCls} value={filter.stage} onChange={(e) => setFilter({ ...filter, stage: e.target.value })}>
              <option value="">All stages</option>
              {scoped.map((s) => <option key={s.index} value={s.index}>{s.name}</option>)}
            </select>
          )}
          <select className={inputCls} value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })}>
            {[['open', 'Open'], ['due', 'Due in 7 days'], ['Delayed', 'Delayed'], ['Waiting', 'Waiting for assignee'], ['Hold', 'On hold / query'], ['In progress', 'In progress'], ['Completed', 'Completed'], ['all', 'All']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
      }
      right={<><span className="text-xs text-muted">{rows.length} chapters</span><ExportButton onClick={doExport} /></>}
    >
      <div className="max-h-[540px] overflow-auto">
        <table className="w-full text-sm">
          <thead>
            <tr>{['Project', 'Chapter', ...(mine ? [] : ['Client']), 'Current stage', ...(mine ? ['Next stage'] : ['Stage owner', 'Working on it']), 'Planned end', 'Status'].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {rows.slice(0, MAX_ROWS).map((c) => {
              const s = data.stages[c.stage_index]
              return (
                <tr key={c.project + '|' + c.chapter} className="cursor-pointer hover:bg-primary/5" onClick={() => onOpen(c.project)}>
                  <td className={td}><b>{c.project}</b><div className="text-xs text-muted">{titles.get(c.project)}</div></td>
                  <td className={td}>{c.chapter}<div className="text-xs text-muted">{c.title}</div></td>
                  {!mine && <td className={td}>{c.client}</td>}
                  <td className={td}>{s ? <><Swatch color={stageColor(c.stage_index, n)} />{s.name}</> : <Pill tone="ok">Done</Pill>}</td>
                  {mine ? (
                    <td className={td}>{data.stages[c.stage_index + 1]?.name || '—'}</td>
                  ) : (
                    <>
                      <td className={td}>{s ? ownerName(data.people, s, c.pm) : '—'}</td>
                      <td className={td}>{c.assignee ? personName(data.people, c.assignee) : c.stage_index < n ? <Pill tone="pr">unassigned</Pill> : '—'}</td>
                    </>
                  )}
                  <td className={td}>{fmtDate(c.planned_end)}</td>
                  <td className={td}><StatusPill status={c.status} />{c.delay_days ? <span className="ml-1 text-xs text-muted">{c.delay_days}d late</span> : null}</td>
                </tr>
              )
            })}
            {!rows.length && <tr><td className={td} colSpan={9}><span className="text-muted">Nothing matches.</span></td></tr>}
          </tbody>
        </table>
        <MoreRows total={rows.length} />
      </div>
    </Panel>
  )
}

const CELL = 'inline-block min-w-7 rounded px-1 text-center text-[10px] font-bold leading-5'

export function ProjectDrawer({ data, code, onClose }: { data: OverviewResponse; code: string; onClose: () => void }) {
  const p = data.projects.find((x) => x.code === code)
  const rows = data.chapters.filter((c) => c.project === code)
  const n = data.stages.length
  const kind = data.lens.lens
  if (!p) return null
  const dl = p.due_date ? daysFrom(data.today, p.due_date) : null
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/20" onClick={onClose}>
      <div className="h-full w-full max-w-[940px] overflow-auto bg-card p-5 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <button type="button" onClick={onClose} className="float-right text-2xl leading-none text-muted hover:text-text" aria-label="Close">×</button>
        <h2 className="font-serif text-xl font-bold">{code} · {p.title}</h2>
        <div className="text-xs text-muted">
          {p.client} · PM {personName(data.people, p.pm)} · Due {fmtDate(p.due_date)}{dl !== null ? ` (${dl} days)` : ''} · {p.project_status || '—'}
        </div>
        <Panel title={kind === 'operator' ? 'Your chapters in this project' : 'Chapter × stage'}>
          <div className="overflow-auto">
            <table className="text-xs">
              <thead>
                <tr>
                  <th className={th}>Chapter</th>
                  {data.stages.map((s) => <th key={s.index} className={`${th} text-center`} title={s.name}>{s.short}</th>)}
                  <th className={th}>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.chapter}>
                    <td className={`${td} whitespace-nowrap font-semibold`}>{c.chapter}</td>
                    {data.stages.map((s, i) => {
                      let cls = 'bg-slate-100 text-slate-300'
                      let txt = '·'
                      let tip = `${s.name}: not started`
                      if (i < c.stage_index) {
                        const h = c.history[i]
                        if (h === null) { cls = 'text-slate-300'; txt = '–'; tip = `${s.name}: not in this chapter's workflow` }
                        else { cls = 'bg-emerald-100 text-emerald-700'; txt = h ? initials(data.people, h) : '✓'; tip = `${s.name}: done${h ? ' by ' + personName(data.people, h) : ''}` }
                      } else if (i === c.stage_index) {
                        cls = { Delayed: 'bg-red-100 text-red-700', Hold: 'bg-amber-100 text-amber-700', Waiting: 'border border-dashed border-indigo-400 text-indigo-600', 'In progress': 'bg-indigo-100 text-indigo-700', Completed: '' }[c.status]
                        const showName = kind !== 'manager' && kind !== 'owner' ? true : s.in_scope
                        txt = c.status === 'Waiting' ? '?' : c.assignee && showName ? initials(data.people, c.assignee) : '●'
                        tip = `${s.name}: ${STATUS_LABEL[c.status]}${c.assignee && showName ? ' — ' + personName(data.people, c.assignee) : ''}`
                      }
                      return <td key={i} className={`${td} text-center`}><span className={`${CELL} ${cls}`} title={tip}>{txt}</span></td>
                    })}
                    <td className={td}><StatusPill status={c.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-muted">
            <span><span className={`${CELL} bg-emerald-100 text-emerald-700`}>AB</span> done (initials = who did it)</span>
            <span><span className={`${CELL} bg-indigo-100 text-indigo-700`}>AB</span> working now</span>
            <span><span className={`${CELL} bg-red-100 text-red-700`}>AB</span> delayed</span>
            <span><span className={`${CELL} bg-amber-100 text-amber-700`}>AB</span> hold / query</span>
            <span><span className={`${CELL} border border-dashed border-indigo-400 text-indigo-600`}>?</span> waiting for assignee</span>
            <span><span className={`${CELL} bg-slate-100 text-slate-300`}>·</span> not started</span>
          </div>
          {(kind === 'manager' || kind === 'owner') && <div className="mt-1.5 text-[11px] text-muted">🔒 ✓ / ● = names hidden outside your stages. Only chapters in your stages are listed.</div>}
          {kind === 'operator' && <div className="mt-1.5 text-[11px] text-muted">🔒 Other chapters of this project are not shown.</div>}
        </Panel>
        <Panel title="Stage owners for this project">
          <div className="flex flex-wrap gap-1.5">
            {data.stages.map((s) => <Pill key={s.index}>{s.name}: {ownerName(data.people, s, p.pm)}</Pill>)}
          </div>
        </Panel>
        {n === 0 && <div className="text-sm text-muted">No stage data.</div>}
      </div>
    </div>
  )
}
