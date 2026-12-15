import type { ChapterStatus, LensKind, OpsChapter, OpsStage, OverviewResponse, Person, ScheduleFilters, SchedulesResponse } from './api'

export const DONE_COLOR = '#10b981'

export function stageColor(i: number, n: number): string {
  return `hsl(${(210 + i * Math.round(300 / Math.max(n, 1))) % 360} 62% 60%)`
}

/** Days from `today` (YYYY-MM-DD) to `d`; NaN when no date. */
export function daysFrom(today: string, d: string | null | undefined): number {
  if (!d) return NaN
  const a = Date.parse(today + 'T00:00:00')
  const b = Date.parse(d.slice(0, 10) + 'T00:00:00')
  return Math.round((b - a) / 864e5)
}

export function fmtDate(d: string | null | undefined): string {
  if (!d) return '—'
  const x = new Date(d.slice(0, 10) + 'T00:00:00')
  return x.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: '2-digit' })
}

export function personName(people: Record<string, Person>, u: string | null | undefined): string {
  if (!u) return '—'
  return people[u]?.name || u
}

export function initials(people: Record<string, Person>, u: string | null | undefined): string {
  return personName(people, u)
    .split(/\s+/)
    .map((w) => w[0] || '')
    .join('')
    .slice(0, 2)
    .toUpperCase()
}

export function ownerName(people: Record<string, Person>, s: OpsStage, pm?: string | null): string {
  if (s.owner === '__project_pm__') return pm ? personName(people, pm) : 'Project PM'
  return s.owner ? personName(people, s.owner) : '—'
}

export const STATUS_LABEL: Record<ChapterStatus, string> = {
  'In progress': 'In progress',
  Delayed: 'Delayed',
  Hold: 'On hold / query',
  Waiting: 'Waiting for assignee',
  Completed: 'Completed',
}

/** Sub-tabs of Operations Overview for each lens. */
export function overviewTabs(kind: LensKind): string[] {
  switch (kind) {
    case 'exec':
    case 'senior':
      return ['overview', 'projects', 'stages', 'people', 'chapters']
    case 'pm':
      return ['projects', 'stages', 'chapters', 'people']
    case 'manager':
    case 'owner':
      return ['stages', 'chapters', 'people', 'projects']
    default:
      return ['mywork', 'projects']
  }
}

export interface Kpis {
  clients: number
  projects: number
  open: number
  delayed: number
  dueSoon: number
  peopleWorking: number
}

export function kpis(d: OverviewResponse): Kpis {
  const end = d.stages.length
  const open = d.chapters.filter((c) => c.stage_index < end)
  return {
    clients: new Set(d.chapters.map((c) => c.client).filter(Boolean)).size,
    projects: new Set(d.chapters.map((c) => c.project)).size,
    open: open.length,
    delayed: open.filter((c) => c.status === 'Delayed').length,
    dueSoon: open.filter((c) => {
      const n = daysFrom(d.today, c.planned_end)
      return n >= 0 && n <= 7
    }).length,
    peopleWorking: new Set(open.map((c) => c.assignee).filter(Boolean)).size,
  }
}

export interface ChapterFilter {
  q: string
  client: string
  stage: string
  status: string // open | due | all | <ChapterStatus>
}

export function filterChapters(d: OverviewResponse, f: ChapterFilter): OpsChapter[] {
  const end = d.stages.length
  const q = f.q.trim().toLowerCase()
  const titles = new Map(d.projects.map((p) => [p.code, p.title]))
  return d.chapters.filter((c) => {
    if (f.client && c.client !== f.client) return false
    if (f.stage !== '' && c.stage_index !== Number(f.stage)) return false
    if (f.status === 'open' && c.stage_index >= end) return false
    if (f.status === 'due') {
      const n = daysFrom(d.today, c.planned_end)
      if (!(c.stage_index < end && n >= 0 && n <= 7)) return false
    }
    if (!['open', 'due', 'all'].includes(f.status) && c.status !== f.status) return false
    if (q) {
      const hay = `${c.project} ${titles.get(c.project) || ''} ${c.chapter} ${c.title} ${personName(d.people, c.assignee)}`
      if (!hay.toLowerCase().includes(q)) return false
    }
    return true
  })
}

export type DayTag = 'Overdue' | 'Due today' | 'Starts today' | 'Ongoing' | 'Upcoming' | 'No dates'
const TAG_ORDER: Record<DayTag, number> = {
  Overdue: 0, 'Due today': 1, 'Starts today': 2, Ongoing: 3, Upcoming: 4, 'No dates': 5,
}

export function dayTag(c: OpsChapter, day: string): DayTag {
  if (c.status === 'Delayed') return 'Overdue'
  if (c.planned_end?.slice(0, 10) === day) return 'Due today'
  if (c.planned_start?.slice(0, 10) === day) return 'Starts today'
  if (!c.planned_start && !c.planned_end) return 'No dates'
  if (c.planned_start && c.planned_start.slice(0, 10) < day) return 'Ongoing'
  return 'Upcoming'
}

export function dailyRows(d: OverviewResponse, day: string, stage: string): (OpsChapter & { tag: DayTag })[] {
  const end = d.stages.length
  return d.chapters
    .filter((c) => c.stage_index < end && (stage === '' || c.stage_index === Number(stage)))
    .map((c) => ({ ...c, tag: dayTag(c, day) }))
    .sort((a, b) => TAG_ORDER[a.tag] - TAG_ORDER[b.tag])
}

/** Stage steps finished on `day` per stage index. Manager / owner views use the server's counts. */
export function completedCountsOn(d: OverviewResponse, day: string): Record<number, number> {
  const out: Record<number, number> = {}
  if (d.stage_completions) {
    Object.entries(d.stage_completions).forEach(([i, byDay]) => {
      if (byDay[day]) out[Number(i)] = byDay[day]
    })
    return out
  }
  completedOn(d, day).forEach(({ i }) => (out[i] = (out[i] || 0) + 1))
  return out
}

/** Stage steps finished on `day`, as {chapter, stage index}. Operators: only their own steps. */
export function completedOn(d: OverviewResponse, day: string): { c: OpsChapter; i: number }[] {
  const out: { c: OpsChapter; i: number }[] = []
  d.chapters.forEach((c) =>
    Object.entries(c.ends).forEach(([k, v]) => {
      const i = Number(k)
      if (v !== day) return
      if (d.lens.lens === 'operator' && c.history[i] !== d.viewer) return
      out.push({ c, i })
    }),
  )
  return out
}

export function loadStatus(open: number): 'Free' | 'Working' | 'Overloaded' {
  if (open === 0) return 'Free'
  return open >= 4 ? 'Overloaded' : 'Working'
}

// ── Current Schedules: track / trial filter ──────────────────────────────────

/** Tracks the Current Schedules form offers (support / intake rows ride along with the production view). */
export const SCHEDULE_TRACKS: [string, string][] = [['manuscript', 'Manuscript'], ['art', 'Art'], ['design', 'Design'], ['sample', 'Sample']]

export function trackLabel(t: string | null | undefined): string {
  const s = (t || '').trim()
  return s ? s[0].toUpperCase() + s.slice(1) : '—'
}

/** True when the form shows the production view: no track picked and trial projects hidden. */
export function isProductionView(f: ScheduleFilters): boolean {
  return !f.tracks?.length && !f.include_trial
}

/** "Samples only" quick filter: the Sample track, trial projects included. */
export function samplesOnly(f: ScheduleFilters): ScheduleFilters {
  return { ...f, tracks: ['sample'], include_trial: true }
}

// ── Current Schedules: cascading filter lists ────────────────────────────────

type ScheduleOptions = SchedulesResponse['options']
const uniqSorted = (v: string[]) => [...new Set(v.filter(Boolean))].sort((a, b) => a.localeCompare(b))

/** Lists the form may offer: client / project → workflow → stage → team. */
export function scheduleCascade(o: ScheduleOptions, f: ScheduleFilters) {
  const q = (f.q || '').trim().toLowerCase()
  const projects = o.projects.filter((p) => (!f.client || p.client === f.client) && (!q || `${p.code} ${p.title}`.toLowerCase().includes(q)))
  const workflows = uniqSorted(projects.flatMap((p) => p.workflows))
  const narrowed = Boolean(f.client || q || f.workflow)
  const inWf = new Set((f.workflow ? [f.workflow] : workflows).flatMap((w) => o.workflow_stages[w] || []))
  const stages = narrowed ? o.stages.filter((s) => inWf.has(s)) : o.stages
  const pickedStage = f.stage && f.stage !== 'Completed' ? f.stage : ''
  const teams = pickedStage
    ? uniqSorted(o.stage_teams[pickedStage] || [])
    : narrowed ? uniqSorted(stages.flatMap((s) => o.stage_teams[s] || [])) : o.departments
  return { projects, workflows, stages, teams }
}

/** Drop choices a parent change has made impossible (workflow, then stage, then teams). */
export function pruneSchedule(o: ScheduleOptions, f: ScheduleFilters): ScheduleFilters {
  let out = { ...f }
  if (out.workflow && !scheduleCascade(o, out).workflows.includes(out.workflow)) out = { ...out, workflow: '' }
  if (out.stage && out.stage !== 'Completed' && !scheduleCascade(o, out).stages.includes(out.stage)) out = { ...out, stage: '' }
  if (out.department?.length) {
    const ok = scheduleCascade(o, out).teams
    out = { ...out, department: out.department.filter((d) => ok.includes(d)) }
  }
  return out
}
