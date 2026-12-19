import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/inputs', () => ({ inputsApi: { sendToMa: vi.fn() } }))
vi.mock('@/api/chapters', () => ({ chaptersApi: { createFromPath: vi.fn() } }))

import { inputsApi } from '@/api/inputs'
import { chaptersApi } from '@/api/chapters'
import { NewChaptersByPath } from '../NewChaptersByPath'

describe('NewChaptersByPath', () => {
  beforeEach(() => {
    vi.mocked(inputsApi.sendToMa).mockReset()
    vi.mocked(chaptersApi.createFromPath).mockReset()
  })

  it('manuscript: sends the next batch to the MA team', async () => {
    vi.mocked(inputsApi.sendToMa).mockResolvedValue({ batch_no: 3, folder: 'batch3', file_count: 0, path: 'p', note: null, due: null, intake: null } as never)
    const onDone = vi.fn()
    render(<NewChaptersByPath projectId={7} track="manuscript" nextBatchNo={3} onCancel={vi.fn()} onDone={onDone} />)
    const send = screen.getByRole('button', { name: 'Send Batch 2 to MA team' })
    expect(send).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Path'), { target: { value: '\\\\nas\\CH31' } })
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: '5 new' } })
    fireEvent.click(send)
    await waitFor(() => expect(onDone).toHaveBeenCalledWith({ track: 'manuscript' }))
    expect(inputsApi.sendToMa).toHaveBeenCalledWith(7, { path: '\\\\nas\\CH31', note: '5 new' })
    expect(screen.getByTestId('ma-due-fixed').textContent).toContain('2 working days')
  })

  it('art: every row needs chapter, art count and path; then opens Art planning', async () => {
    vi.mocked(chaptersApi.createFromPath).mockResolvedValue({ track: 'art', created: ['Ch 04 - Art', 'Ch 05 - Art'], redirect: '/projects/7/planning?track=art' })
    const onDone = vi.fn()
    render(<NewChaptersByPath projectId={7} track="art" workflowName="SPC-Art" onCancel={vi.fn()} onDone={onDone} />)
    const go = screen.getByRole('button', { name: 'Create Art chapters' })
    fireEvent.change(screen.getByLabelText('Art chapter 1'), { target: { value: '04' } })
    fireEvent.change(screen.getByLabelText('Art count 1'), { target: { value: '12' } })
    fireEvent.change(screen.getByLabelText('Art path 1'), { target: { value: '\\\\nas\\art\\CH04' } })
    expect(go).not.toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: /row/i }))
    expect((screen.getByLabelText('Art chapter 2') as HTMLInputElement).value).toBe('05')
    expect((screen.getByLabelText('Art path 2') as HTMLInputElement).value).toBe('\\\\nas\\art\\CH04')
    expect(go).toBeDisabled()                                   // row 2 has no art count yet
    fireEvent.change(screen.getByLabelText('Art count 2'), { target: { value: '8' } })
    fireEvent.click(go)
    await waitFor(() => expect(onDone).toHaveBeenCalledWith({ track: 'art', redirect: '/projects/7/planning?track=art' }))
    expect(chaptersApi.createFromPath).toHaveBeenCalledWith(7, {
      track: 'art', workflow_name: 'SPC-Art', note: undefined,
      rows: [{ part: 'CH', no: '04', art: 12, path: '\\\\nas\\art\\CH04' }, { part: 'CH', no: '05', art: 8, path: '\\\\nas\\art\\CH04' }],
    })
  })

  it('art: FM, appendix and complete book rows get their automatic names', async () => {
    vi.mocked(chaptersApi.createFromPath).mockResolvedValue({ track: 'art', created: ['App B - Art'], redirect: '/x' })
    render(<NewChaptersByPath projectId={7} track="art" onCancel={vi.fn()} onDone={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('Art part 1'), { target: { value: 'App' } })
    fireEvent.change(screen.getByLabelText('Art chapter 1'), { target: { value: 'b1' } })
    expect((screen.getByLabelText('Art chapter 1') as HTMLInputElement).value).toBe('B')
    expect(screen.getByText('App B - Art')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Art part 1'), { target: { value: 'FM' } })
    expect(screen.queryByLabelText('Art chapter 1')).toBeNull()        // FM needs no number
    expect(screen.getByText('FM - Art')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Art part 1'), { target: { value: 'App' } })
    fireEvent.change(screen.getByLabelText('Art chapter 1'), { target: { value: 'B' } })
    fireEvent.change(screen.getByLabelText('Art count 1'), { target: { value: '9' } })
    fireEvent.change(screen.getByLabelText('Art path 1'), { target: { value: 'p' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Art chapters' }))
    await waitFor(() => expect(chaptersApi.createFromPath).toHaveBeenCalled())
    expect(vi.mocked(chaptersApi.createFromPath).mock.calls[0][1]).toMatchObject({ rows: [{ part: 'App', no: 'B', art: 9, path: 'p' }] })
  })

  it('design: item + path, then opens Design planning', async () => {
    vi.mocked(chaptersApi.createFromPath).mockResolvedValue({ track: 'design', created: [], redirect: '/projects/7/planning?track=design' })
    const onDone = vi.fn()
    render(<NewChaptersByPath projectId={7} track="design" onCancel={vi.fn()} onDone={onDone} />)
    fireEvent.change(screen.getByLabelText('Design item'), { target: { value: 'Revised cover' } })
    fireEvent.change(screen.getByLabelText('Path'), { target: { value: '\\\\nas\\design' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save path' }))
    await waitFor(() => expect(onDone).toHaveBeenCalledWith({ track: 'design', redirect: '/projects/7/planning?track=design' }))
  })

  it('shows the server error and keeps the dialog', async () => {
    vi.mocked(chaptersApi.createFromPath).mockRejectedValue({ response: { data: { detail: 'Ch 04 - Art already exists' } } })
    const onDone = vi.fn()
    render(<NewChaptersByPath projectId={7} track="art" onCancel={vi.fn()} onDone={onDone} />)
    fireEvent.change(screen.getByLabelText('Art chapter 1'), { target: { value: '04' } })
    fireEvent.change(screen.getByLabelText('Art count 1'), { target: { value: '1' } })
    fireEvent.change(screen.getByLabelText('Art path 1'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create Art chapters' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Ch 04 - Art already exists')
    expect(onDone).not.toHaveBeenCalled()
  })
})
