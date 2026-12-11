import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/inputs', () => ({ inputsApi: { saveArtPlan: vi.fn() } }))
vi.mock('@/stores/usersStore', () => ({ useFirstName: () => (u?: string | null) => (u === 'ashok' ? 'Ashok' : u || '') }))

import { inputsApi } from '@/api/inputs'
import { toast } from '@/store/useToastStore'
import { MaArtPlanCard } from '../MaArtPlanCard'

const names = () => screen.getAllByTestId('art-plan-name').map(e => e.textContent)

describe('MaArtPlanCard', () => {
  beforeEach(() => {
    vi.mocked(inputsApi.saveArtPlan).mockReset()
    vi.mocked(toast.error).mockReset()
  })

  it('names follow the part and number; Book 00 button hides once added', () => {
    render(<MaArtPlanCard projectId={5} plan={{ rows: [] }} />)
    fireEvent.click(screen.getByText('+ Add art chapter'))
    fireEvent.change(screen.getByLabelText('Art no or letter'), { target: { value: '3' } })
    fireEvent.click(screen.getByText('+ Complete book art (Book 00)'))
    fireEvent.click(screen.getByText('+ FM art'))
    fireEvent.click(screen.getByText('+ BM art'))
    fireEvent.click(screen.getByText('+ Appendix art'))
    const boxes = screen.getAllByLabelText('Art no or letter')
    fireEvent.change(boxes[boxes.length - 1], { target: { value: 'a' } })
    expect(names()).toEqual(['Ch 03 - Art', 'Book 00 - Art', 'FM - Art', 'BM - Art', 'App A - Art'])
    expect(screen.queryByText('+ Complete book art (Book 00)')).toBeNull()

    // CH 00 is the complete book too
    fireEvent.change(screen.getAllByLabelText('Art no or letter')[0], { target: { value: '00' } })
    expect(names()[0]).toBe('Book 00 - Art')
  })

  it('refuses duplicates, saves the rows and shows who saved', async () => {
    vi.mocked(inputsApi.saveArtPlan).mockResolvedValue({
      rows: [{ part: 'Book', no: '', label: 'Book 00 - Art', art: 120, path: '\\\\nas\\Book' }],
      saved_by: 'ashok', saved_at: '2026-12-11T15:20',
    })
    const onSaved = vi.fn()
    render(<MaArtPlanCard projectId={5} plan={{ rows: [] }} onSaved={onSaved} />)
    fireEvent.click(screen.getByText('+ Complete book art (Book 00)'))
    fireEvent.click(screen.getByText('+ Add art chapter'))
    fireEvent.change(screen.getByLabelText('Art no or letter'), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: /Save art plan/ }))
    expect(toast.error).toHaveBeenCalledWith('Book 00 - Art is listed twice in the art plan.')
    expect(inputsApi.saveArtPlan).not.toHaveBeenCalled()

    fireEvent.click(screen.getAllByLabelText('Remove art row')[1])
    fireEvent.change(screen.getByLabelText('Art count'), { target: { value: '120' } })
    fireEvent.change(screen.getByLabelText('Path to art files'), { target: { value: ' \\\\nas\\Book ' } })
    fireEvent.click(screen.getByRole('button', { name: /Save art plan/ }))
    await waitFor(() => expect(onSaved).toHaveBeenCalled())
    expect(inputsApi.saveArtPlan).toHaveBeenCalledWith(5, [{ part: 'Book', no: '', art: 120, path: '\\\\nas\\Book' }])
    expect(screen.getByText(/Last saved by Ashok/)).toBeInTheDocument()
  })

  it('batch mode: quick-add for the batch chapters, other chapters, refuses existing art, saves with the batch', async () => {
    vi.mocked(inputsApi.saveArtPlan).mockResolvedValue({ rows: [], saved_by: 'ashok', saved_at: null })
    render(
      <MaArtPlanCard projectId={5} plan={{ rows: [] }} mode="batch" batch={3} batchName="Batch 3"
        batchChapters={['61', '62']} existingArt={['Ch 01 - Art']} />,
    )
    expect(screen.getByText('Art in Batch 3')).toBeInTheDocument()
    expect(screen.getByText('No art in this batch.')).toBeInTheDocument()
    fireEvent.click(screen.getByText('+ Art for Ch 61'))
    expect(screen.getByText('+ Art for Ch 61 ✓')).toBeDisabled()
    fireEvent.click(screen.getByText('+ Add art chapter (other chapter)'))
    const boxes = screen.getAllByLabelText('Art no or letter')
    fireEvent.change(boxes[1], { target: { value: '1' } })
    expect(names()[0]).toBe('Ch 61 - Art')
    expect(names()[1]).toBe('Ch 01 - Artalready exists — upload on that chapter')
    fireEvent.click(screen.getByRole('button', { name: /Save art/ }))
    expect(toast.error).toHaveBeenCalledWith('Ch 01 - Art already exists — upload its files on that chapter.')

    fireEvent.change(boxes[1], { target: { value: '70' } })
    fireEvent.click(screen.getByRole('button', { name: /Save art/ }))
    await waitFor(() => expect(inputsApi.saveArtPlan).toHaveBeenCalled())
    expect(vi.mocked(inputsApi.saveArtPlan).mock.calls[0]).toEqual([5, [
      { part: 'CH', no: '61', art: null, path: '' }, { part: 'CH', no: '70', art: null, path: '' },
    ], 3])
  })

  it('batch mode: read-only once the batch is sent to the PM', () => {
    render(<MaArtPlanCard projectId={5} mode="batch" batchName="Batch 2" locked batchChapters={['61']}
      plan={{ rows: [{ part: 'CH', no: '61', art: 18, path: '' }] }} />)
    expect(screen.getByText(/Batch 2 is sent to the PM/)).toBeInTheDocument()
    expect(screen.queryByTestId('art-batch-chips')).toBeNull()
    expect(screen.queryByRole('button', { name: /Save art/ })).toBeNull()
  })

  it('is read-only once the plan is approved', () => {
    render(<MaArtPlanCard projectId={5} locked plan={{ rows: [{ part: 'FM', no: '', art: 6, path: '' }] }} />)
    expect(screen.getByText(/Plan approved/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Save art plan/ })).toBeNull()
    expect(screen.queryByText('+ Add art chapter')).toBeNull()
    expect(screen.getByLabelText('Art count')).toBeDisabled()
  })
})
