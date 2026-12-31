/** @vitest-environment jsdom */
// Inputs page: CE assessment and Art Analysis run at the same time as MA, on the same files.
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/stores/usersStore', () => ({ useFirstName: () => (u: string) => ({ madhu: 'Madhu', samson: 'Samson' } as Record<string, string>)[u] || u }))
vi.mock('@/api/client', () => ({ getApiErrorMessage: (_e: unknown, f?: string) => f || 'Error' }))
vi.mock('@/api/inputs', () => ({
  inputsApi: {
    parallelStages: vi.fn(), parallelAssignable: vi.fn(() => Promise.resolve({ people: [{ username: 'kavi', display_name: 'Kavi', open: 0, pages: 0 }] })), assignParallelStage: vi.fn(), saveParallelStage: vi.fn(), completeParallelStage: vi.fn(), uploadParallelAttachment: vi.fn(),
    parallelDownloadUrl: () => '#', parallelAttachmentUrl: () => '#',
  },
}))

import { inputsApi, type ParallelStage } from '@/api/inputs'
import { ParallelStagesPanel } from '../ParallelStagesPanel'

const stage = (over: Partial<ParallelStage>): ParallelStage => ({
  stage: 'CE assessment', kind: 'ce', batch_no: 1, file_label: 'Edit level', file_levels: ['Light', 'Medium', 'Heavy'],
  summary_levels: ['Light', 'Medium', 'Heavy'], summary_fields: ['pages_per_day', 'queries'], owner: 'madhu', assignee: 'madhu', can_assign: true,
  due: '2027-01-04', status: 'open', summary: {}, attachments: [], ma_step: 'analysis', level_counts: {}, can_edit: true,
  files: [{ file_id: 11, filename: 'ch01.docx', chapter: '01', level: null, pages: null, notes: '' }],
  ...over,
})

describe('ParallelStagesPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(inputsApi.parallelStages).mockResolvedValue({
      batch_no: 1, available: [],
      stages: [
        stage({}),
        stage({ stage: 'Art Analysis', kind: 'art', owner: 'samson', file_label: 'Treatment', file_levels: ['As is', 'Relabel', 'Redraw', 'New'],
          summary_levels: ['Simple', 'Medium', 'Complex'], summary_fields: ['art_count'], can_edit: false, assignee: 'samson', can_assign: false,
          files: [{ file_id: 12, filename: 'fig1_1.tif', chapter: 'Ch 01 - Art', level: null, pages: null, notes: '' }] }),
      ],
    })
  })

  it('shows MA and both stages, and the owner fills in and completes their own', async () => {
    vi.mocked(inputsApi.completeParallelStage).mockImplementation(async (_p, _s, body) =>
      stage({ status: 'done', completed_by: 'madhu', summary: body.summary || {} }))
    render(<ParallelStagesPanel projectId={7} maStep="done" />)
    const panel = await screen.findByTestId('parallel-stages')
    expect(within(panel).getByTestId('parallel-status-ce').textContent).toContain('Madhu')
    expect(within(panel).getByTestId('parallel-status-art').textContent).toContain('Samson')
    expect(panel.textContent).toContain('Planning opens when all are done')

    const form = screen.getByTestId('parallel-form-ce')
    fireEvent.click(within(form).getAllByRole('button', { name: 'Medium' })[0])   // file row
    fireEvent.click(within(form).getAllByRole('button', { name: 'Heavy' })[1])    // overall
    fireEvent.click(within(form).getByRole('button', { name: /Complete CE assessment/ }))
    await waitFor(() => expect(inputsApi.completeParallelStage).toHaveBeenCalled())
    const [, name, body] = vi.mocked(inputsApi.completeParallelStage).mock.calls[0]
    expect(name).toBe('CE assessment')
    expect(body.files?.['11']?.level).toBe('Medium')
    expect(body.summary?.level).toBe('Heavy')

    // Art Analysis: the art files, read only for someone who isn't its owner
    fireEvent.click(screen.getByRole('button', { name: /Art Analysis/ }))
    const art = screen.getByTestId('parallel-form-art')
    expect(art.textContent).toContain('fig1_1.tif')
    expect(art.textContent).toContain('Only Samson can fill this in')
  })

  it('the owner assigns someone of the stage team, like MA', async () => {
    vi.mocked(inputsApi.assignParallelStage).mockResolvedValue(stage({ assignee: 'kavi' }))
    render(<ParallelStagesPanel projectId={7} />)
    const box = await screen.findByTestId('parallel-assign')
    const sel = within(box).getByRole('combobox') as HTMLSelectElement
    await waitFor(() => expect(within(sel).getByText('Kavi (0 open)')).toBeTruthy())
    fireEvent.change(sel, { target: { value: 'kavi' } })
    await waitFor(() => expect(inputsApi.assignParallelStage).toHaveBeenCalledWith(7, 'CE assessment', 'kavi', undefined))
  })
})
