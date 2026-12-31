/** @vitest-environment jsdom */
// Planning page by track: each track has its own start date, Adjust plan, Edit stages and Approve, and a
// re-approval of one track sends only that track's chapters, with `track` so only its owners are mailed.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return { ...actual, useNavigate: () => mockNavigate }
})
vi.mock('@/store/useToastStore', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}))
vi.mock('@/api/workflows', () => ({
  workflowsApi: { getAllStages: vi.fn(), getWorkflow: vi.fn() },
}))
vi.mock('@/api/stages', () => ({
  stagesApi: { list: vi.fn() },
  PROJECT_PM_OWNER: '__project_pm__',
}))
vi.mock('@/api/projects', () => ({
  projectsApi: { getById: vi.fn(), update: vi.fn(), applyWorkflows: vi.fn() },
}))
vi.mock('@/api/inputs', () => ({
  inputsApi: { get: vi.fn() },
}))
vi.mock('@/api/chapters', () => ({
  chaptersApi: {
    getByProject: vi.fn(),
    update: vi.fn(() => Promise.resolve({})),
    holds: vi.fn(() => Promise.resolve({ project_hold: null, chapter_holds: [], history: [] })),
  },
}))
vi.mock('@/api/stageDetails', () => ({
  stageDetailsApi: { listByProject: vi.fn(), createPlanningRows: vi.fn() },
}))
vi.mock('@/api/projectTracks', () => ({
  projectTracksApi: {
    sampleWorkflows: vi.fn(() => Promise.resolve({ kind: 'production', workflows: [] })),
    setTrackStart: vi.fn(),
    planRecipients: vi.fn(),
  },
}))
vi.mock('@/api/client', () => ({
  default: { get: vi.fn(() => Promise.resolve({ data: { holidays: [], overrides: [] } })), post: vi.fn(() => Promise.resolve({ data: {} })) },
  getApiErrorMessage: (_e: unknown, fallback?: string) => fallback || 'Error',
}))
vi.mock('@/hooks/useRBAC', () => ({
  useRBAC: () => ({ canAccess: () => true, roles: ['Project Manager'], viewer: { username: 'pm_u' } }),
}))
vi.mock('@/stores/sessionStore', () => ({
  useSessionStore: (sel: any) => sel({ viewer: { username: 'pm_u', first_name: 'Pat', last_name: 'PM' } }),
}))
vi.mock('@/store/useAuthStore', () => ({
  useAuthStore: () => ({ user: { username: 'pm_u', first_name: 'Pat', last_name: 'PM' } }),
}))

import { workflowsApi } from '@/api/workflows'
import { stagesApi } from '@/api/stages'
import { projectsApi } from '@/api/projects'
import { chaptersApi } from '@/api/chapters'
import { stageDetailsApi } from '@/api/stageDetails'
import { projectTracksApi } from '@/api/projectTracks'
import { ProjectPlanningPage } from '../ProjectPlanningPage'

const WF: Record<string, string[]> = {
  'WF-MS': ['Copyediting', 'Typesetting'],
  'WF-D': ['Design Sample', 'Design Delivery'],
}
const wfRows = (wf: string) => WF[wf].map((s, i, a) => ({
  workflow_name: wf, stage_name: s, previous_stage: a[i - 1] ?? null, next_stage: a[i + 1] ?? null,
  division_codes: ['BEP'], active_status: true,
}))
const row = (chapters: string, stage_name: string, start: string, end: string) => ({
  id: Math.random(), chapters, stage_name, stage_status: 'Pending', planned_start_date: start, planned_end_date: end,
  sla: 2, created_at: '2026-12-28T00:00:00Z', history: [],
})

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/projects/7/planning']}>
      <Routes>
        <Route path="/projects/:projectId/planning" element={<ProjectPlanningPage />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('Planning page by track', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(projectsApi.getById).mockResolvedValue({
      project: {
        id: 7, client_id: 3, code: 'BEP_1', project_code: 'BEP_1', title: 'Salvarcar', division_code: 'BEP',
        status: 'Active', workflow_name: 'WF-MS', created_at: '2026-12-28T00:00:00Z', due_date: '2027-12-31',
        composition: 'Medium', file_details: { track_start_dates: { design: '2027-01-04' }, track_start_same: false },
      },
    } as any)
    vi.mocked(projectsApi.update).mockResolvedValue({} as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 1, chapters: '01', project: 'BEP_1', status: 'In-progress', workflow: 'WF-MS', stage_name: 'Copyediting' },
      { id: 2, chapters: 'Design', project: 'BEP_1', status: 'In-progress', workflow: 'WF-D', stage_name: 'Design Sample' },
    ] as any)
    vi.mocked(stagesApi.list).mockResolvedValue(
      Object.values(WF).flat().map((s, i) => ({ id: i + 1, stage_name: s, sla_level1: 2, sla_level2: 2, sla_level3: 2, roles: [], processing_actions: [], active_status: true })) as any)
    vi.mocked(workflowsApi.getAllStages).mockResolvedValue([...wfRows('WF-MS'), ...wfRows('WF-D')] as any)
    vi.mocked(workflowsApi.getWorkflow).mockImplementation(((wf: string) => Promise.resolve(wfRows(wf))) as any)
    vi.mocked(stageDetailsApi.listByProject).mockResolvedValue([
      row('01', 'Copyediting', '2026-12-28', '2026-12-30'),
      row('01', 'Typesetting', '2026-12-31', '2027-01-04'),
      row('Design', 'Design Sample', '2027-01-04', '2027-01-06'),
      row('Design', 'Design Delivery', '2027-01-07', '2027-01-08'),
    ] as any)
    vi.mocked(stageDetailsApi.createPlanningRows).mockResolvedValue({ items: [], email_drafts: [] })
    vi.mocked(projectTracksApi.planRecipients).mockResolvedValue({
      track: 'manuscript',
      to: [{ email: 'ravi@x.com', name: 'Ravi' }],
      cc: [{ email: 'pm@x.com', name: 'Latha' }],
      not_mailed: [{ email: 'jabar@x.com', name: 'Jabar Ali' }],
    })
  })

  it('shows a card per track and actions named for the open track only', async () => {
    renderPage()
    const toolbar = await screen.findByTestId('track-toolbar')
    expect(screen.getByTestId('track-card-manuscript')).toBeTruthy()
    expect(screen.getByTestId('track-card-design')).toBeTruthy()
    expect(screen.queryByTestId('track-card-sample')).toBeNull()   // no samples in this project
    expect(within(toolbar).getByRole('button', { name: /Adjust plan — Manuscripts/ })).toBeTruthy()
    expect(within(toolbar).getByRole('button', { name: /Edit stages — Manuscripts/ })).toBeTruthy()

    fireEvent.click(screen.getByTestId('track-card-design'))
    expect(within(toolbar).getByRole('button', { name: /Adjust plan — Design/ })).toBeTruthy()
    // Design has its own start date (04 Jan), not the project start
    expect((within(toolbar).getByLabelText('Start date — Design') as HTMLInputElement).value).toBe('2027-01-04')

    // Edit stages opens here, on the Planning page, for this track's stages only
    fireEvent.click(within(toolbar).getByRole('button', { name: /Edit stages — Design/ }))
    expect(await screen.findByText(/Edit stages · Design/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Remove Design Delivery' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Remove Copyediting' })).toBeNull()
    expect(mockNavigate).not.toHaveBeenCalledWith(expect.stringContaining('editStages'))
  })

  it('re-approves only the adjusted track, shows who is mailed, and sends track', async () => {
    renderPage()
    const toolbar = await screen.findByTestId('track-toolbar')
    fireEvent.click(within(toolbar).getByRole('button', { name: /Adjust plan — Manuscripts/ }))

    // Another track can't be adjusted at the same time
    fireEvent.click(screen.getByTestId('track-card-design'))
    expect((within(toolbar).getByRole('button', { name: /Adjust plan — Design/ }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByTestId('track-card-manuscript'))

    fireEvent.click(within(toolbar).getByRole('button', { name: /Re-approve — Manuscripts/ }))
    const box = await screen.findByTestId('mail-to-box')
    await waitFor(() => expect(within(box).getByText('Ravi')).toBeTruthy())
    expect(within(box).getByText(/Jabar Ali/)).toBeTruthy()   // Design owner: not mailed
    expect(projectTracksApi.planRecipients).toHaveBeenCalledWith(7, 'manuscript')

    fireEvent.change(screen.getByPlaceholderText(/Client requested extension/), { target: { value: 'Client moved CE' } })
    fireEvent.click(screen.getByRole('button', { name: /Confirm & Re-approve/ }))

    await waitFor(() => expect(stageDetailsApi.createPlanningRows).toHaveBeenCalled())
    const payload = vi.mocked(stageDetailsApi.createPlanningRows).mock.calls[0][0]
    expect(payload.track).toBe('manuscript')
    expect(payload.reason).toBe('Client moved CE')
    expect(payload.items.length).toBeGreaterThan(0)
    expect(payload.items.every(i => i.chapters === '01')).toBe(true)
  })

  it('shows Cover as its own track with its own workflow, planned apart from Design', async () => {
    WF['WF-C'] = ['Cover Design', 'Cover Delivery']
    vi.mocked(workflowsApi.getAllStages).mockResolvedValue([...wfRows('WF-MS'), ...wfRows('WF-D'), ...wfRows('WF-C')] as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 1, chapters: '01', project: 'BEP_1', status: 'In-progress', workflow: 'WF-MS', stage_name: 'Copyediting' },
      { id: 2, chapters: 'Design', project: 'BEP_1', status: 'In-progress', workflow: 'WF-D', stage_name: 'Design Sample' },
      { id: 3, chapters: 'Cover', project: 'BEP_1', status: 'In-progress', workflow: 'WF-C', stage_name: 'Cover Design' },
    ] as any)
    renderPage()
    const toolbar = await screen.findByTestId('track-toolbar')
    const card = screen.getByTestId('track-card-cover')
    expect(within(card).getByText('Cover')).toBeTruthy()
    fireEvent.click(card)
    // Cover added later (not planned yet): approved on its own, only Cover owners are mailed
    expect(within(toolbar).getByRole('button', { name: /Approve plan — Cover/ })).toBeTruthy()
    // Cover is not a manuscript chapter
    fireEvent.click(screen.getByTestId('track-card-manuscript'))
    expect(within(screen.getByTestId('track-card-manuscript')).getByText('1')).toBeTruthy()
    delete WF['WF-C']
  })
})
