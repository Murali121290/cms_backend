import api from '@/api/client'

export type LensKind = 'exec' | 'senior' | 'manager' | 'owner' | 'pm' | 'operator'
export type ChapterStatus = 'In progress' | 'Delayed' | 'Hold' | 'Waiting' | 'Completed'

export interface LensRef {
  lens: LensKind
  as_user?: string | null
  team?: string | null
  label: string
  preview: boolean
}

export interface LensesResponse {
  username: string
  name: string
  is_admin: boolean
  lenses: LensRef[]
  previews: LensRef[]
}

export interface Person { name: string; role: string; team: string }

export interface OpsStage {
  index: number
  name: string
  short: string
  team: string
  owner: string | null
  in_scope: boolean
  workers: string[]
}

export interface StageTotal { total: number; delayed: number; waiting: number; hold: number }

export interface OpsProject {
  code: string
  title: string
  client: string
  pm: string | null
  hybrid_pm: string | null
  due_date: string | null
  project_type: string
  project_group: string
  project_status: string
  total: number | null
  done: number | null
  delayed: number | null
  by_stage: Record<string, number>
}

export interface OpsChapter {
  id: number | null
  project: string
  chapter: string
  title: string
  client: string
  pm: string | null
  hybrid_pm: string | null
  stage_index: number
  status: ChapterStatus
  assignee: string | null
  delay_days: number
  planned_start: string | null
  planned_end: string | null
  received: string | null
  mss_pages: number
  priority: string
  department: string
  project_type: string
  project_group: string
  project_status: string
  workflow?: string
  /** Current Schedules rows: manuscript | art | design | sample | support | intake */
  track?: string
  /** Current Schedules rows: the project is a trial (sample job before the book is awarded) */
  trial?: boolean
  history: (string | null)[]
  ends: Record<string, string>
}

export interface OverviewResponse {
  lens: LensRef
  viewer: string
  today: string
  stages: OpsStage[]
  stage_totals: StageTotal[] | null
  stage_completions: Record<string, Record<string, number>> | null
  projects: OpsProject[]
  chapters: OpsChapter[]
  people: Record<string, Person>
  scope_people: string[]
}

export interface ScheduleFilters {
  client?: string
  project_type?: string
  project_group?: string
  project_status?: string[]
  workflow?: string
  stage?: string
  due_status?: string
  q?: string
  chapter_status?: string
  priority?: string
  department?: string[]
  not_allocated?: boolean
  /** manuscript | art | design | sample — sent as repeated `track`; none = every track except Sample */
  tracks?: string[]
  /** trial projects are hidden unless this is true */
  include_trial?: boolean
}

export interface ScheduleProject {
  code: string
  title: string
  client: string
  workflows: string[]
}

export interface SchedulesResponse {
  today: string
  total: number
  total_mss_pages: number
  page: number
  page_size: number
  summary: { index: number; name: string; chapters: number; mss_pages: number }[]
  options: {
    clients: string[]
    project_types: string[]
    project_groups: string[]
    project_statuses: string[]
    stages: string[]
    priorities: string[]
    departments: string[]
    workflows: string[]
    /** cascading form: client / project → workflow → stage → team */
    projects: ScheduleProject[]
    workflow_stages: Record<string, string[]>
    stage_teams: Record<string, string[]>
    /** tracks present in the data (manuscript / art / design / sample …) */
    tracks?: string[]
    /** any trial project exists */
    has_trial?: boolean
  }
  stages: OpsStage[]
  rows: OpsChapter[]
  people: Record<string, Person>
}

const BASE = '/reports/ops'

/** Query params for FastAPI: arrays repeat the key (?department=a&department=b), empty values are dropped. */
export function toParams(obj: Record<string, unknown>): URLSearchParams {
  const p = new URLSearchParams()
  Object.entries(obj).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '' || v === false) return
    if (Array.isArray(v)) v.filter(Boolean).forEach((x) => p.append(k, String(x)))
    else p.append(k, String(v))
  })
  return p
}

export function lensParams(l: LensRef | null): Record<string, string> {
  if (!l) return {}
  const out: Record<string, string> = { lens: l.lens }
  if (l.preview && l.as_user) out.as_user = l.as_user
  if (l.preview && l.team) out.team = l.team
  return out
}

/** Current Schedules params: `tracks` goes out as repeated `track=` (like `department`), plus `include_trial`. */
export function scheduleParams(f: ScheduleFilters, extra: Record<string, unknown> = {}): URLSearchParams {
  const { tracks, ...rest } = f
  return toParams({ ...rest, track: tracks, ...extra })
}

export const opsApi = {
  lenses: () => api.get<LensesResponse>(`${BASE}/lenses`).then((r) => r.data),
  summary: () =>
    api
      .get<{ lens: LensRef; projects: number; open_chapters: number; delayed: number; due_7_days: number }>(`${BASE}/summary`)
      .then((r) => r.data),
  overview: (l: LensRef | null) =>
    api.get<OverviewResponse>(`${BASE}/overview`, { params: toParams(lensParams(l)) }).then((r) => r.data),
  schedules: (f: ScheduleFilters, page = 1, pageSize = 100) =>
    api
      .get<SchedulesResponse>(`${BASE}/schedules`, { params: scheduleParams(f, { page, page_size: pageSize }) })
      .then((r) => r.data),
  schedulesExportUrl: (f: ScheduleFilters) => `/api/v2${BASE}/schedules/export.xlsx?${scheduleParams(f).toString()}`,
}
