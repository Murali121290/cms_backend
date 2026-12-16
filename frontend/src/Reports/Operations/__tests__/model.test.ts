import { describe, expect, it } from 'vitest'
import type { OpsChapter, OverviewResponse } from '../api'
import { completedCountsOn, dailyRows, dayTag, filterChapters, kpis, loadStatus, overviewTabs, pruneSchedule, scheduleCascade } from '../model'
import { lensParams, toParams } from '../api'

const ch = (p: Partial<OpsChapter>): OpsChapter => ({
  id: 1, project: 'PA', chapter: 'Ch01', title: '', client: 'CUP', pm: 'pm_a', hybrid_pm: null, stage_index: 0,
  status: 'In progress', assignee: 'kavya', delay_days: 0, planned_start: '2026-12-10', planned_end: '2026-12-15',
  received: null, mss_pages: 10, priority: 'Normal', department: 'Editorial', project_type: 'Book', project_group: 'STM',
  project_status: 'Active', history: [null, null], ends: {}, ...p,
})

const data = (chapters: OpsChapter[], extra: Partial<OverviewResponse> = {}): OverviewResponse => ({
  lens: { lens: 'exec', as_user: 'boss', team: null, label: 'x', preview: false },
  viewer: 'boss', today: '2026-12-12',
  stages: [
    { index: 0, name: 'Copyediting', short: 'C', team: 'Editorial', owner: 'ce', in_scope: true, workers: [] },
    { index: 1, name: 'Typesetting', short: 'T', team: 'Production', owner: 'ts', in_scope: true, workers: [] },
  ],
  stage_totals: null, stage_completions: null, projects: [{ code: 'PA', title: 'Book A', client: 'CUP', pm: 'pm_a', hybrid_pm: null, due_date: null, project_type: '', project_group: '', project_status: '', total: 3, done: 1, delayed: 1, by_stage: {} }],
  chapters, people: { kavya: { name: 'Kavya M', role: 'Copyeditor', team: 'Editorial' } }, scope_people: ['kavya'], ...extra,
})

describe('operations model', () => {
  const chapters = [
    ch({ chapter: 'Ch01' }),
    ch({ chapter: 'Ch02', stage_index: 1, status: 'Delayed', delay_days: 3, planned_end: '2026-12-09', assignee: 'bala' }),
    ch({ chapter: 'Ch03', stage_index: 2, status: 'Completed', assignee: null, ends: { '1': '2026-12-12' }, history: ['kavya', 'bala'] }),
    ch({ chapter: 'Ch04', status: 'Waiting', assignee: null, planned_start: '2026-12-12', planned_end: '2026-12-20' }),
  ]

  it('counts KPIs over open chapters only', () => {
    expect(kpis(data(chapters))).toEqual({ clients: 1, projects: 1, open: 3, delayed: 1, dueSoon: 1, peopleWorking: 2 })
  })

  it('filters chapters by status, stage and search', () => {
    const d = data(chapters)
    const f = { q: '', client: '', stage: '', status: 'open' }
    expect(filterChapters(d, f).map((c) => c.chapter)).toEqual(['Ch01', 'Ch02', 'Ch04'])
    expect(filterChapters(d, { ...f, status: 'Delayed' }).map((c) => c.chapter)).toEqual(['Ch02'])
    expect(filterChapters(d, { ...f, stage: '0' }).map((c) => c.chapter)).toEqual(['Ch01', 'Ch04'])
    expect(filterChapters(d, { ...f, q: 'kavya' }).map((c) => c.chapter)).toEqual(['Ch01'])
    expect(filterChapters(d, { ...f, status: 'all' })).toHaveLength(4)
  })

  it('orders the daily list overdue first and tags the day', () => {
    const rows = dailyRows(data(chapters), '2026-12-12', '')
    expect(rows.map((r) => [r.chapter, r.tag])).toEqual([['Ch02', 'Overdue'], ['Ch04', 'Starts today'], ['Ch01', 'Ongoing']])
    expect(dayTag(ch({ planned_end: '2026-12-12' }), '2026-12-12')).toBe('Due today')
  })

  it('counts completions per stage, from server counts for manager / owner views', () => {
    expect(completedCountsOn(data(chapters), '2026-12-12')).toEqual({ 1: 1 })
    const mgr = data([], { stage_completions: { '0': { '2026-12-12': 4 } } })
    expect(completedCountsOn(mgr, '2026-12-12')).toEqual({ 0: 4 })
  })

  it('gives each view its sub-tabs and load labels', () => {
    expect(overviewTabs('exec')[0]).toBe('overview')
    expect(overviewTabs('operator')).toEqual(['mywork', 'projects'])
    expect(overviewTabs('owner')[0]).toBe('stages')
    expect([0, 2, 4].map(loadStatus)).toEqual(['Free', 'Working', 'Overloaded'])
  })

  it('narrows the schedule form: client / project → workflow → stage → team', () => {
    const o = {
      clients: ['BEP', 'SPC'], project_types: [], project_groups: [], project_statuses: [], priorities: [],
      stages: ['Manuscript Analysis', 'BEP-Typesetting', 'SPC-Copyediting', 'Design'],
      departments: ['Design Team', 'Editorial Team', 'MA Team', 'Typesetting Team'],
      workflows: ['BEP-Design', 'BEP-Full', 'SPC-Full'],
      projects: [
        { code: 'Ward_1', title: 'Ward', client: 'BEP', workflows: ['BEP-Full', 'BEP-Design'] },
        { code: 'Blakey_2', title: 'Blakey', client: 'SPC', workflows: ['SPC-Full'] },
      ],
      workflow_stages: { 'BEP-Full': ['Manuscript Analysis', 'BEP-Typesetting'], 'BEP-Design': ['Design'], 'SPC-Full': ['Manuscript Analysis', 'SPC-Copyediting'] },
      stage_teams: { 'Manuscript Analysis': ['MA Team'], 'BEP-Typesetting': ['Typesetting Team'], 'SPC-Copyediting': ['Editorial Team'], Design: ['Design Team'] },
    }
    expect(scheduleCascade(o, {}).stages).toHaveLength(4)
    const bep = scheduleCascade(o, { client: 'BEP' })
    expect(bep.workflows).toEqual(['BEP-Design', 'BEP-Full'])
    expect(bep.stages).toEqual(['Manuscript Analysis', 'BEP-Typesetting', 'Design'])
    expect(scheduleCascade(o, { client: 'BEP', workflow: 'BEP-Full' }).stages).toEqual(['Manuscript Analysis', 'BEP-Typesetting'])
    expect(scheduleCascade(o, { workflow: 'BEP-Full', stage: 'BEP-Typesetting' }).teams).toEqual(['Typesetting Team'])
    expect(scheduleCascade(o, { q: 'blakey' }).workflows).toEqual(['SPC-Full'])
    expect(scheduleCascade(o, { q: 'blakey' }).teams).toEqual(['Editorial Team', 'MA Team'])
    // switching client drops the workflow, stage and team that no longer fit
    expect(pruneSchedule(o, { client: 'SPC', workflow: 'BEP-Full', stage: 'BEP-Typesetting', department: ['Typesetting Team'] }))
      .toEqual({ client: 'SPC', workflow: '', stage: '', department: [] })
    expect(pruneSchedule(o, { client: 'SPC', stage: 'Manuscript Analysis' }).stage).toBe('Manuscript Analysis')
  })

  it('builds query params: repeated arrays, preview-only as_user', () => {
    expect(toParams({ department: ['A', 'B'], q: '', not_allocated: false, page: 2 }).toString()).toBe('department=A&department=B&page=2')
    expect(lensParams({ lens: 'pm', as_user: 'me', team: null, label: '', preview: false })).toEqual({ lens: 'pm' })
    expect(lensParams({ lens: 'pm', as_user: 'pm_b', team: null, label: '', preview: true })).toEqual({ lens: 'pm', as_user: 'pm_b' })
  })
})
