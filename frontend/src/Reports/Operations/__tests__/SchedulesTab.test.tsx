import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithQueryClient } from '@/test/testUtils'
import { opsApi, scheduleParams, type OpsChapter } from '../api'
import { SchedulesTab } from '../SchedulesTab'

vi.mock('@/api/client', () => ({ default: { get: vi.fn() } }))
import api from '@/api/client'

const row = (p: Partial<OpsChapter>): OpsChapter => ({
  id: 1, project: 'PA', chapter: 'Ch 01', title: '', client: 'CUP', pm: null, hybrid_pm: null, stage_index: 0,
  status: 'In progress', assignee: null, delay_days: 0, planned_start: null, planned_end: null, received: null,
  mss_pages: 0, priority: '', department: 'Editorial', project_type: 'Book', project_group: '', project_status: 'Active',
  workflow: 'WF-M', track: 'manuscript', trial: false, history: [], ends: {}, ...p,
})

const ALL = [
  row({ project: 'BOOK_1', chapter: 'Ch 01', workflow: 'WF-M · BOOK_1 · v1' }),
  row({ project: 'BOOK_1', chapter: 'Ch 01 - Sample', track: 'sample' }),
  row({ project: 'TRIAL_9', chapter: 'Ch 02', trial: true }),
]

/** Fake server: no track = every track except Sample; trial projects only with include_trial=true. */
function fakeSchedules(params: URLSearchParams) {
  const tracks = params.getAll('track')
  const trial = params.get('include_trial') === 'true'
  const rows = ALL.filter((r) => (tracks.length ? tracks.includes(r.track!) : r.track !== 'sample') && (trial || !r.trial))
  return {
    today: '2026-12-14', total: rows.length, total_mss_pages: 0, page: 1, page_size: 100, summary: [],
    options: {
      clients: ['CUP'], project_types: [], project_groups: [], project_statuses: [], stages: ['Copyediting'], priorities: [],
      departments: ['Editorial'], workflows: ['WF-M'], projects: [], workflow_stages: {}, stage_teams: {},
      tracks: ['manuscript', 'sample'], has_trial: true,
    },
    stages: [{ index: 0, name: 'Copyediting', short: 'C', team: 'Editorial', owner: null, in_scope: true, workers: [] }],
    rows, people: {},
  }
}

describe('Current Schedules — track / trial filter', () => {
  beforeEach(() => {
    vi.mocked(api.get).mockReset()
    vi.mocked(api.get).mockImplementation((_url: string, cfg?: any) => Promise.resolve({ data: fakeSchedules(cfg.params) } as any))
  })

  it('sends tracks as repeated track= params plus include_trial, for the list and the export', () => {
    expect(scheduleParams({ department: ['A'], tracks: ['art', 'sample'], include_trial: true }, { page: 1 }).toString())
      .toBe('department=A&include_trial=true&track=art&track=sample&page=1')
    expect(scheduleParams({ tracks: [], include_trial: false }).toString()).toBe('')
    expect(opsApi.schedulesExportUrl({ tracks: ['sample'], include_trial: true }))
      .toBe('/api/v2/reports/ops/schedules/export.xlsx?include_trial=true&track=sample')
  })

  it('hides sample and trial rows by default; "Samples only" shows them', async () => {
    renderWithQueryClient(<SchedulesTab />)

    expect(await screen.findByText('Production view — samples and trial projects hidden')).toBeInTheDocument()
    const table = () => screen.getAllByRole('table')[1]
    await waitFor(() => expect(within(table()).getByText('Ch 01')).toBeInTheDocument())
    expect(within(table()).queryByText('Ch 01 - Sample')).not.toBeInTheDocument()
    expect(within(table()).queryByText('TRIAL_9')).not.toBeInTheDocument()
    // a project's private workflow copy shows as "<base> (edited)"
    expect(within(table()).getByText('WF-M (edited)')).toBeInTheDocument()
    const first = vi.mocked(api.get).mock.calls[0][1] as any
    expect(first.params.getAll('track')).toEqual([])
    expect(first.params.has('include_trial')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: 'Samples only' }))

    await waitFor(() => expect(within(table()).getByText('Ch 01 - Sample')).toBeInTheDocument())
    const calls = vi.mocked(api.get).mock.calls
    const last = calls[calls.length - 1][1] as any
    expect(last.params.getAll('track')).toEqual(['sample'])
    expect(last.params.get('include_trial')).toBe('true')
    expect(within(table()).getByText('Sample')).toBeInTheDocument()
    expect(screen.queryByText('Production view — samples and trial projects hidden')).not.toBeInTheDocument()
    expect((screen.getByRole('checkbox', { name: 'Sample' }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole('checkbox', { name: 'Include trial projects' }) as HTMLInputElement).checked).toBe(true)

    // Manuscript + trial projects: the trial project's row appears with its amber Trial badge
    fireEvent.click(screen.getByRole('checkbox', { name: 'Sample' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Manuscript' }))
    fireEvent.click(screen.getByRole('button', { name: 'Filter' }))
    await waitFor(() => expect(within(table()).getByText('TRIAL_9')).toBeInTheDocument())
    expect(within(table()).getByText('Trial')).toBeInTheDocument()
    expect(within(table()).queryByText('Ch 01 - Sample')).not.toBeInTheDocument()
  })
})
