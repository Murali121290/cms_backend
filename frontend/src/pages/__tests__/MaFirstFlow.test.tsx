/** @vitest-environment jsdom */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const mockNavigate = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  }
})

vi.mock('@/store/useToastStore', () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}))

vi.mock('@/api/clients', () => ({
  clientsApi: { list: vi.fn() },
}))
vi.mock('@/api/users', () => ({
  usersApi: { list: vi.fn() },
}))
vi.mock('@/api/workflows', () => ({
  workflowsApi: { getAllStages: vi.fn(), getWorkflow: vi.fn() },
}))
vi.mock('@/api/stages', () => ({
  stagesApi: { list: vi.fn() },
  PROJECT_PM_OWNER: '__project_pm__',
}))
vi.mock('@/api/fileNaming', () => ({
  fileNamingApi: { list: vi.fn(), forProject: vi.fn() },
}))
vi.mock('@/api/projects', () => ({
  projectsApi: {
    list: vi.fn(),
    getById: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    applyWorkflows: vi.fn(),
    previewZip: vi.fn(),
    getProjectChapters: vi.fn(),
  },
}))
vi.mock('@/api/inputs', () => ({
  inputsApi: {
    get: vi.fn(),
    parallelStages: vi.fn(() => Promise.resolve({ batch_no: 1, stages: [], available: [] })),
    downloadUrl: vi.fn((id: number) => `/api/v2/projects/${id}/inputs/download`),
    uploadUpdated: vi.fn(),
    resolveUnmatched: vi.fn(),
    patchFile: vi.fn(),
    setStep: vi.fn(),
    saveDraft: vi.fn(),
    preview: vi.fn(),
    createChapters: vi.fn(),
    complete: vi.fn(),
    maQueries: vi.fn(),
    sendMaQueries: vi.fn(),
    listAssignable: vi.fn(),
    assign: vi.fn(),
  },
}))
vi.mock('@/api/chapters', () => ({
  chaptersApi: {
    getByProject: vi.fn(),
    update: vi.fn(),
    createManuscriptChaptersFromZip: vi.fn(),
    createArtChaptersFromZip: vi.fn(),
    createWeeklyBatch: vi.fn(),
    holds: vi.fn(() => Promise.resolve({ project_hold: null, chapter_holds: [], history: [] })),
  },
}))
vi.mock('@/api/stageDetails', () => ({
  stageDetailsApi: {
    listByProject: vi.fn(),
    createPlanningRows: vi.fn(),
  },
}))
vi.mock('@/api/client', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
  getApiErrorMessage: (_e: unknown, fallback?: string) => fallback || 'Error',
}))
vi.mock('@/features/workspace/api', () => ({
  workspaceApi: { projectTasks: vi.fn() },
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
vi.mock('@/features/stylesheets/useStylesheetsQuery', () => ({
  useStylesheetsQuery: () => ({ data: [] }),
}))

import { clientsApi } from '@/api/clients'
import { usersApi } from '@/api/users'
import { workflowsApi } from '@/api/workflows'
import { stagesApi } from '@/api/stages'
import { fileNamingApi } from '@/api/fileNaming'
import { projectsApi } from '@/api/projects'
import { inputsApi } from '@/api/inputs'
import { chaptersApi } from '@/api/chapters'
import { stageDetailsApi } from '@/api/stageDetails'
import apiClient from '@/api/client'
import { workspaceApi } from '@/features/workspace/api'

import { CreateProjectPage } from '../CreateProjectPage'
import { MaInputsPage } from '../MaInputsPage'
import { ProjectPlanningPage } from '../ProjectPlanningPage'
import { ProjectWorkflow } from '../ProjectWorkflow'

const LWW_CLIENT = {
  id: 10,
  name_company: 'LWW Health',
  company: 'LWW Health',
  division: 'LWW001',
  active_status: true,
  email: 'prod@lww.com',
}

const MA_STAGE = {
  id: 1,
  stage_name: 'Manuscript Analysis',
  description: 'Analyse inputs',
  owner_designation: 'Team Lead - Editorial',
  owner_username: 'ashok',
  client_owners: { LWW001: 'ashok' },
  sla_level1: 2,
  sla_level2: 2,
  sla_level3: 2,
  roles: ['Team Lead - Editorial'],
  processing_actions: [],
  active_status: true,
}

const LWW_FORMAT = {
  id: 5,
  name: 'LWW',
  client_codes: ['LWW001'],
  clients: [{ code: 'LWW001', company: 'LWW Health' }],
  linked: true,
  is_general: false,
  kind: 'book' as const,
  rule: {
    job_folder: '{author_last}_{job_no}',
    chapter: '{author_last}{isbn}-ch{nn:3}',
    part: '',
    parts: { FM: '{author_last}{isbn}-fm' },
    art: '{base}-f{fig}',
    manual: false,
    case: 'keep' as const,
  },
  notes: '',
  source: 'Client-wise Details.xlsx',
  active: true,
}

describe('MA-First workflow pages', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(clientsApi.list).mockResolvedValue([LWW_CLIENT] as any)
    vi.mocked(usersApi.list).mockResolvedValue([
      { id: 1, user_name: 'pm_u', first_name: 'Pat', last_name: 'PM', role: 'Project Manager', active_status: true },
      { id: 2, user_name: 'ashok', first_name: 'Ashok', last_name: 'Lead', role: 'Team Lead - Editorial', active_status: true },
    ] as any)
    vi.mocked(stagesApi.list).mockResolvedValue([
      MA_STAGE,
      { id: 2, stage_name: 'Pre-editing', sla_level1: 3, sla_level2: 3, sla_level3: 3, roles: ['Copyeditor'], processing_actions: [], active_status: true },
    ] as any)
    vi.mocked(workflowsApi.getAllStages).mockResolvedValue([
      { workflow_name: 'Non-XML Workflow', stage_name: 'Manuscript Analysis', previous_stage: null, next_stage: 'Pre-editing', division_codes: ['LWW001'], active_status: true },
      { workflow_name: 'Non-XML Workflow', stage_name: 'Pre-editing', previous_stage: 'Manuscript Analysis', next_stage: null, division_codes: ['LWW001'], active_status: true },
    ] as any)
    vi.mocked(workflowsApi.getWorkflow).mockResolvedValue([
      { workflow_name: 'Non-XML Workflow', stage_name: 'Manuscript Analysis', previous_stage: null, next_stage: 'Pre-editing', division_codes: ['LWW001'], active_status: true },
      { workflow_name: 'Non-XML Workflow', stage_name: 'Pre-editing', previous_stage: 'Manuscript Analysis', next_stage: null, division_codes: ['LWW001'], active_status: true },
    ] as any)
    vi.mocked(fileNamingApi.list).mockResolvedValue({
      formats: [LWW_FORMAT],
      unlinked_clients: [],
      all_clients: [],
    })
    vi.mocked(inputsApi.listAssignable).mockResolvedValue({ people: [] })
    vi.mocked(apiClient.get).mockResolvedValue({ data: { holidays: [], overrides: [] } })
    vi.mocked(apiClient.post).mockResolvedValue({ data: { ok: true } })
  })

  it('CreateProjectPage defaults MA-first ON, hides configurator when checked, and restores it when unchecked', async () => {
    render(
      <MemoryRouter initialEntries={['/clients/10/projects/new']}>
        <Routes>
          <Route path="/clients/:clientId/projects/new" element={<CreateProjectPage />} />
        </Routes>
      </MemoryRouter>,
    )

    const cb = await screen.findByLabelText(/Send uploaded inputs to Manuscript Analysis first/i) as HTMLInputElement
    expect(cb.checked).toBe(true)
    expect(screen.queryByText(/What Save Project will do/i)).toBeNull()
    expect(screen.queryByText('Workflow Track Configurator')).toBeNull()

    fireEvent.click(cb)
    expect(cb.checked).toBe(false)
    expect(screen.getByText('Workflow Track Configurator')).toBeTruthy()
  })

  it('MaInputsPage displays steps ①②③, prepares names, creates chapters and completes', async () => {
    const basePayload = {
      project_id: 99,
      project_code: 'LWW_124590',
      batch: 1,
      chapter_label: 'Inputs',
      step: 'analysis' as const,
      due: '2026-12-10',
      ma_first: { enabled: true, step: 'analysis' },
      format: { id: 5, name: 'LWW', kind: 'book' },
      rule: LWW_FORMAT.rule,
      files: [
        {
          file_id: 101,
          chapter_id: 500,
          filename: 'chap 1 Intro.docx',
          original_filename: 'chap 1 Intro.docx',
          version: 1,
          versions: [],
          status: 'original',
          not_needed: false,
          type: 'Manuscript' as const,
          part: 'CH',
          nn: '01',
          suggested: 'Hashemi9781284338119-ch001.docx',
          new_name: 'Hashemi9781284338119-ch001.docx',
          warnings: [],
        },
      ],
      errors: [],
      warnings: [],
      created_chapters: [],
    }

    vi.mocked(inputsApi.get)
      .mockResolvedValueOnce(basePayload)
      .mockResolvedValueOnce({ ...basePayload, step: 'prepare' })
      .mockResolvedValueOnce({ ...basePayload, step: 'prepare', created_chapters: ['01'] })
      .mockResolvedValueOnce({ ...basePayload, step: 'done', created_chapters: ['01'] })
    vi.mocked(inputsApi.setStep).mockResolvedValue({ step: 'prepare' })
    vi.mocked(inputsApi.createChapters).mockResolvedValue({
      created_chapters: ['01'],
      ms_chapters: ['01'],
      art_chapters: [],
      design_files: [],
    })
    vi.mocked(inputsApi.complete).mockResolvedValue({ status: 'ok', step: 'done', chapter: 'Inputs' })
    vi.mocked(projectsApi.getById).mockResolvedValue({ project: { id: 99, code: 'LWW_124590' } } as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 500, chapters: 'Inputs', project: 'LWW_124590', status: 'In-progress', workflow: '' } as any,
    ])

    render(
      <MemoryRouter initialEntries={['/projects/99/inputs']}>
        <Routes>
          <Route path="/projects/:projectId/inputs" element={<MaInputsPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText(/Project Input · Project launch — Manuscript Analysis/i)).toBeTruthy()
    expect(screen.getByText(/Open Project Input\/Manuscript Tools/i)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /Next: Prepare & Rename/i }))
    await waitFor(() => expect(inputsApi.setStep).toHaveBeenCalledWith(99, 'prepare', undefined))

    const createBtn = await screen.findByRole('button', { name: /Create Chapters/i })
    fireEvent.click(createBtn)
    await waitFor(() => expect(inputsApi.createChapters).toHaveBeenCalled())

    // Step ③ Queries: Complete waits for a query or the "No queries" tick, then asks to confirm.
    const completeBtn = await screen.findByRole('button', { name: /Complete & Notify PM/i })
    expect(completeBtn).toBeDisabled()
    fireEvent.click(await screen.findByRole('checkbox', { name: /No queries for this batch/i }))
    await waitFor(() => expect(completeBtn).not.toBeDisabled())
    fireEvent.click(completeBtn)
    fireEvent.click(await screen.findByRole('button', { name: /Complete & send mail/i }))
    await waitFor(() => expect(inputsApi.complete).toHaveBeenCalledWith(99, undefined, true))
  })

  it('MaInputsPage maps a client sample: Type Sample gives "Ch 03 - Sample", Part FM gives "FM - Sample"', async () => {
    const samplePayload = {
      project_id: 99,
      project_code: 'LWW_124590',
      batch: 1,
      chapter_label: 'Inputs',
      step: 'prepare' as const,
      due: '2026-12-10',
      ma_first: { enabled: true, step: 'prepare' },
      format: { id: 5, name: 'LWW', kind: 'book' },
      rule: LWW_FORMAT.rule,
      files: [
        {
          file_id: 201,
          chapter_id: 500,
          filename: 'Blakey_Ch3_sample.docx',
          original_filename: 'Blakey_Ch3_sample.docx',
          version: 1,
          versions: [],
          status: 'original',
          not_needed: false,
          type: 'Sample' as const,
          part: 'CH',
          nn: '03',
          suggested: 'Ch 03 - Sample.docx',
          new_name: 'Ch 03 - Sample.docx',
          warnings: [],
        },
      ],
      errors: [],
      warnings: [],
      created_chapters: [],
    }
    vi.mocked(inputsApi.get).mockResolvedValue(samplePayload)
    vi.mocked(inputsApi.preview).mockResolvedValue(samplePayload)
    vi.mocked(projectsApi.getById).mockResolvedValue({ project: { id: 99, code: 'LWW_124590' } } as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 500, chapters: 'Inputs', project: 'LWW_124590', status: 'In-progress', workflow: '' } as any,
    ])

    render(
      <MemoryRouter initialEntries={['/projects/99/inputs']}>
        <Routes>
          <Route path="/projects/:projectId/inputs" element={<MaInputsPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect((await screen.findByTestId('sample-chip-201')).textContent).toBe('Ch 03 - Sample')
    const typeSelect = screen.getByDisplayValue('Sample') as HTMLSelectElement
    expect(Array.from(typeSelect.options).map(o => o.value)).toContain('Sample')
    const partSelect = screen.getByDisplayValue('CH') as HTMLSelectElement
    expect(Array.from(partSelect.options).map(o => o.value)).toEqual(['CH', 'FM', 'BM', 'Book'])
    expect(screen.getByDisplayValue('03')).toBeTruthy()            // chapter number input, like Manuscript

    fireEvent.change(partSelect, { target: { value: 'FM' } })
    expect(screen.getByTestId('sample-chip-201').textContent).toBe('FM - Sample')
  })

  it('MaInputsPage offers BCC / Keyword next to Complete Book when the format has them', async () => {
    const file = (file_id: number, filename: string, part: string) => ({
      file_id, chapter_id: 500, filename, original_filename: filename, version: 1, versions: [], status: 'original',
      not_needed: false, type: 'Manuscript' as const, part, nn: '', suggested: filename, new_name: filename, warnings: [],
    })
    const bepPayload = {
      project_id: 99, project_code: 'BEP_1', batch: 1, chapter_label: 'Inputs', step: 'prepare' as const,
      due: '2026-12-10', ma_first: { enabled: true, step: 'prepare' },
      format: { id: 3, name: 'BEP', kind: 'book' },
      rule: { ...LWW_FORMAT.rule, parts: { FM: 'x_FM', 'Complete Book': 'x_Complete Book', BCC: 'x_BCC', Keyword: 'x_Keyword' } },
      files: [file(301, 'Manuscript.docx', 'CH'), file(302, 'Allen_BCC.docx', 'BCC')],
      errors: [], warnings: [], created_chapters: [],
    }
    vi.mocked(inputsApi.get).mockResolvedValue(bepPayload)
    vi.mocked(inputsApi.preview).mockResolvedValue(bepPayload)
    vi.mocked(projectsApi.getById).mockResolvedValue({ project: { id: 99, code: 'BEP_1' } } as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([])

    render(
      <MemoryRouter initialEntries={['/projects/99/inputs']}>
        <Routes>
          <Route path="/projects/:projectId/inputs" element={<MaInputsPage />} />
        </Routes>
      </MemoryRouter>,
    )

    const partSelect = (await screen.findByDisplayValue('CH')) as HTMLSelectElement
    const values = Array.from(partSelect.options).map(o => o.value)
    const at = values.indexOf('Complete Book')
    expect(values.slice(at, at + 3)).toEqual(['Complete Book', 'BCC', 'Keyword'])
    expect(screen.getByDisplayValue('BCC')).toBeTruthy()

    fireEvent.change(partSelect, { target: { value: 'Complete Book' } })
    expect(screen.getByDisplayValue('Complete Book - BCC')).toBeTruthy()
  })

  it('ProjectWorkflow renders single Project Input card inside chapter grid without counting Inputs as a chapter, and offers batch MA-first', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    vi.mocked(projectsApi.getById).mockResolvedValue({
      project: {
        id: 99,
        code: 'LWW_124590',
        project_code: 'LWW_124590',
        title: 'Health Assessment',
        division_code: 'LWW001',
        status: 'Planning',
        workflow_name: null,
        project_manager: 'pm_u',
        file_details: {
          ma_first: {
            enabled: true,
            step: 'done',
            due: '2026-12-10',
            owner: 'ashok',
            batches: {
              '1': { batch_no: 1, folder: 'batch1', chapter: 'Inputs', step: 'done', owner: 'ashok', created_chapters: ['01'] },
            },
          },
          ma_renames: { '1': { original: 'chap 1.docx', final: 'Hashemi-ch001.docx' } },
        },
      },
    } as any)
    vi.mocked(projectsApi.getProjectChapters).mockResolvedValue({
      project: { id: 99 } as any,
      chapters: [
        { id: 500, number: 'Inputs', title: 'Project Input' } as any,
        { id: 501, number: '01', title: 'Chapter 1' } as any,
      ],
    })
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 500, chapters: 'Inputs', chapter_title: 'Project Input', project: 'LWW_124590', status: 'complete', workflow: '', stage_name: 'Manuscript Analysis' } as any,
      { id: 501, chapters: '01', chapter_title: 'Chapter 1', project: 'LWW_124590', status: 'Received', workflow: '', stage_name: null } as any,
    ])
    vi.mocked(stageDetailsApi.listByProject).mockResolvedValue([])
    vi.mocked(workspaceApi.projectTasks).mockResolvedValue({ tasks: [], owners: {}, writable_chapter_ids: [] } as any)

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/projects/99']}>
          <Routes>
            <Route path="/projects/:projectId" element={<ProjectWorkflow />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText(/PROJECT INPUT \(1 FOLDER\)/i)).toBeTruthy()
    expect(screen.getByText(/✓ All done/i)).toBeTruthy()
    expect(screen.getByText('Awaiting planning')).toBeTruthy()
    // Header chapter counter excludes Inputs (1 real chapter)
    expect(screen.getByText(/1 chapters/i)).toBeTruthy()

    // Batch dialog includes MA-first tick box
    fireEvent.click(screen.getByRole('button', { name: /New Chapter/i }))
    expect(await screen.findByLabelText(/Send this batch to Manuscript Analysis first/i)).toBeTruthy()
  })

  it('ProjectWorkflow hides the Awaiting planning banner once planning is done even if chapter status is Received', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    vi.mocked(projectsApi.getById).mockResolvedValue({
      project: {
        id: 100,
        code: 'MAX_TEST',
        project_code: 'MAX_TEST',
        title: 'Planned Book',
        division_code: 'LWW001',
        status: 'Active',
        workflow_name: 'Non-XML Workflow',
        project_manager: 'pm_u',
        file_details: {
          ma_first: { enabled: true, step: 'done', owner: 'ashok' },
        },
      },
    } as any)
    vi.mocked(projectsApi.getProjectChapters).mockResolvedValue({
      project: { id: 100 } as any,
      chapters: [
        { id: 600, number: 'Inputs', title: 'Project Input' } as any,
        { id: 601, number: '01', title: 'Chapter 1' } as any,
      ],
    })
    vi.mocked(chaptersApi.getByProject).mockResolvedValue([
      { id: 600, chapters: 'Inputs', chapter_title: 'Project Input', project: 'MAX_TEST', status: 'complete', workflow: '', stage_name: 'Manuscript Analysis' } as any,
      { id: 601, chapters: '01', chapter_title: 'Chapter 1', project: 'MAX_TEST', status: 'Received', workflow: 'Non-XML Workflow', stage_name: 'Job Initiation' } as any,
    ])
    vi.mocked(stageDetailsApi.listByProject).mockResolvedValue([
      { id: 1, chapters: '01', stage_name: 'Job Initiation', stage_status: 'In-progress' } as any,
    ])
    vi.mocked(workspaceApi.projectTasks).mockResolvedValue({ tasks: [], owners: {}, writable_chapter_ids: [] } as any)

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/projects/100']}>
          <Routes>
            <Route path="/projects/:projectId" element={<ProjectWorkflow />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByText(/PROJECT INPUT \(1 FOLDER\)/i)).toBeTruthy()
    expect(screen.queryByText(/Chapters are ready as “Awaiting planning”/i)).toBeNull()
    expect(screen.queryByRole('button', { name: 'Open Planning' })).toBeNull()
  })

  it('ProjectPlanningPage locks while MA is open and reveals Step A after MA completes', async () => {
    vi.mocked(projectsApi.getById).mockResolvedValueOnce({
      project: {
        id: 99,
        code: 'LWW_124590',
        project_code: 'LWW_124590',
        title: 'Health Assessment',
        division_code: 'LWW001',
        status: 'Planning',
        workflow_name: null,
        created_at: '2026-12-08T00:00:00Z',
        file_details: {
          ma_first: { enabled: true, step: 'analysis', due: '2026-12-10' },
        },
      },
    } as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValueOnce([
      { id: 500, chapters: 'Inputs', project: 'LWW_124590', status: 'In-progress', workflow: '' } as any,
    ])
    vi.mocked(stageDetailsApi.listByProject).mockResolvedValueOnce([])
    vi.mocked(inputsApi.get).mockResolvedValueOnce({
      project_id: 99,
      project_code: 'LWW_124590',
      batch: 1,
      chapter_label: 'Inputs',
      step: 'analysis',
      due: '2026-12-10',
      ma_first: {},
      format: { id: 5, name: 'LWW', kind: 'book' },
      rule: LWW_FORMAT.rule,
      files: [],
      errors: [],
      warnings: [],
    })

    const { unmount } = render(
      <MemoryRouter initialEntries={['/projects/99/planning']}>
        <Routes>
          <Route path="/projects/:projectId/planning" element={<ProjectPlanningPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText(/Waiting for Manuscript Analysis/i)).toBeTruthy()
    unmount()

    // Now simulate MA done -> Step A appears
    vi.mocked(projectsApi.getById).mockResolvedValueOnce({
      project: {
        id: 99,
        code: 'LWW_124590',
        project_code: 'LWW_124590',
        title: 'Health Assessment',
        division_code: 'LWW001',
        status: 'Planning',
        workflow_name: null,
        created_at: '2026-12-08T00:00:00Z',
        file_details: {
          ma_first: { enabled: true, step: 'done', due: '2026-12-10' },
          skipped_stages: { manuscript: ['Manuscript Analysis'], art: ['Manuscript Analysis'] },
        },
      },
    } as any)
    vi.mocked(chaptersApi.getByProject).mockResolvedValueOnce([
      { id: 500, chapters: 'Inputs', project: 'LWW_124590', status: 'complete', workflow: '' } as any,
      { id: 501, chapters: '01', project: 'LWW_124590', status: 'Received', workflow: '' } as any,
    ])
    vi.mocked(stageDetailsApi.listByProject).mockResolvedValueOnce([])
    vi.mocked(inputsApi.get).mockResolvedValueOnce({
      project_id: 99,
      project_code: 'LWW_124590',
      batch: 1,
      chapter_label: 'Inputs',
      step: 'done',
      due: '2026-12-10',
      ma_first: {},
      format: { id: 5, name: 'LWW', kind: 'book' },
      rule: LWW_FORMAT.rule,
      files: [],
      errors: [],
      warnings: [],
    })

    render(
      <MemoryRouter initialEntries={['/projects/99/planning']}>
        <Routes>
          <Route path="/projects/:projectId/planning" element={<ProjectPlanningPage />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText(/Step A · Choose workflows & stages/i)).toBeTruthy()
    expect(screen.getByRole('button', { name: /Apply workflows → build schedule/i })).toBeTruthy()
  })
})
