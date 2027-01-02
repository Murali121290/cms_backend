import { useState } from 'react'
import type { OverviewResponse } from './api'
import { STATUS_LABEL, completedCountsOn, dailyRows, fmtDate, ownerName, personName, stageColor, type DayTag } from './model'
import { ExportButton, Kpi, MAX_ROWS, MoreRows, Panel, Pill, SearchableSelect, StatusPill, Swatch, exportXlsx, inputCls, td, th } from './ui'
import { ProjectDrawer } from './OverviewTab'

const TAG_TONE: Record<DayTag, 'rd' | 'am' | 'pr' | ''> = {
  Overdue: 'rd', 'Due today': 'am', 'Starts today': 'pr', Ongoing: '', Upcoming: '', 'No dates': '',
}

/** Daily Operations — role-scoped (same data as the Overview for this view). */
export function DailyTab({ data }: { data: OverviewResponse }) {
  const [day, setDay] = useState(data.today)
  const [stage, setStage] = useState('')
  const [project, setProject] = useState<string | null>(null)
  const n = data.stages.length
  const op = data.lens.lens === 'operator'
  const open = data.chapters.filter((c) => c.stage_index < n)
  const done = completedCountsOn(data, day)
  const rows = dailyRows(data, day, stage)
  const scoped = data.stages.filter((s) => s.in_scope)
  const onDay = (v: string | null) => v?.slice(0, 10) === day
  const doExport = () =>
    exportXlsx(`daily_operations_${day}.xlsx`, 'Daily Operations', ['Person', 'Stage', 'Project', 'Chapter', 'Planned start', 'Planned end', 'Today', 'Status'],
      rows.map((r) => [r.assignee ? personName(data.people, r.assignee) : 'unassigned', data.stages[r.stage_index].name, r.project, r.chapter, r.planned_start, r.planned_end, r.tag, STATUS_LABEL[r.status]]))
  const titles = new Map(data.projects.map((p) => [p.code, p.title]))

  return (
    <div>
      <Panel
        title={
          <div className="flex flex-wrap items-center gap-2">
            <b>Daily operations</b>
            <input type="date" className={inputCls} value={day} onChange={(e) => setDay(e.target.value || data.today)} />
            <div className="min-w-[210px]">
              <SearchableSelect
                value={stage}
                onChange={setStage}
                options={[['', op ? 'All my stages' : 'All stages in my scope'], ...scoped.map((s) => [String(s.index), s.name])]}
              />
            </div>
          </div>
        }
        right={<ExportButton onClick={doExport} />}
      >
        <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
          <Kpi label="Due that day" value={open.filter((c) => onDay(c.planned_end)).length} tone="amber" />
          <Kpi label="Starting that day" value={open.filter((c) => onDay(c.planned_start)).length} />
          <Kpi label="Completed that day" value={Object.values(done).reduce((a, b) => a + b, 0)} />
          <Kpi label="In progress" value={open.filter((c) => c.status === 'In progress').length} />
          <Kpi label="Delayed" value={open.filter((c) => c.status === 'Delayed').length} tone="red" />
          <Kpi label="Waiting for assignee" value={open.filter((c) => c.status === 'Waiting').length} />
        </div>
      </Panel>

      {!op && (
        <Panel title={`Stage-wise workload · ${fmtDate(day)}`}>
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full text-sm">
              <thead><tr>{['Stage', 'Owner', 'Due', 'Starting', 'Completed', 'In progress', 'Delayed', 'Waiting', 'People busy'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody>
                {scoped.map((s) => {
                  const cs = open.filter((c) => c.stage_index === s.index)
                  return (
                    <tr key={s.index}>
                      <td className={td}><Swatch color={stageColor(s.index, n)} />{s.name}</td>
                      <td className={td}>{ownerName(data.people, s)}</td>
                      <td className={td}>{cs.filter((c) => onDay(c.planned_end)).length}</td>
                      <td className={td}>{cs.filter((c) => onDay(c.planned_start)).length}</td>
                      <td className={td}>{done[s.index] || 0}</td>
                      <td className={td}>{cs.filter((c) => c.status === 'In progress').length}</td>
                      <td className={td}>{cs.filter((c) => c.status === 'Delayed').length}</td>
                      <td className={td}>{cs.filter((c) => c.status === 'Waiting').length}</td>
                      <td className={td}>{new Set(cs.map((c) => c.assignee).filter(Boolean)).size}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      <Panel title={<>{op ? 'My tasks' : 'Task list'} for {fmtDate(day)} <span className="text-xs font-normal text-muted">· overdue first · click a row for the project</span></>}>
        <div className="max-h-[480px] overflow-auto">
          <table className="w-full text-sm">
            <thead><tr>{[...(op ? [] : ['Person']), 'Stage', 'Project', 'Chapter', 'Planned start', 'Planned end', 'Today', 'Status'].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
            <tbody>
              {rows.slice(0, MAX_ROWS).map((c) => (
                <tr key={c.project + '|' + c.chapter} className="cursor-pointer hover:bg-primary/5" onClick={() => setProject(c.project)}>
                  {!op && <td className={td}>{c.assignee ? <b>{personName(data.people, c.assignee)}</b> : <Pill tone="pr">unassigned</Pill>}</td>}
                  <td className={td}>{data.stages[c.stage_index].name}</td>
                  <td className={td}><b>{c.project}</b><div className="text-xs text-muted">{titles.get(c.project)}</div></td>
                  <td className={td}>{c.chapter}</td>
                  <td className={td}>{fmtDate(c.planned_start)}</td>
                  <td className={td}>{fmtDate(c.planned_end)}</td>
                  <td className={td}><Pill tone={TAG_TONE[c.tag]}>{c.tag}</Pill></td>
                  <td className={td}><StatusPill status={c.status} /></td>
                </tr>
              ))}
              {!rows.length && <tr><td className={td} colSpan={8}><span className="text-muted">Nothing for this day.</span></td></tr>}
            </tbody>
          </table>
          <MoreRows total={rows.length} />
        </div>
      </Panel>
      {project && <ProjectDrawer data={data} code={project} onClose={() => setProject(null)} />}
    </div>
  )
}
