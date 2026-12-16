import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { HoldChaptersDialog, HoldProjectDialog, HoldChip, ProjectHoldBanner, apiError } from '../HoldDialogs'
import { chaptersApi } from '@/api/chapters'

vi.mock('@/api/chapters', () => ({
  chaptersApi: { holdChapters: vi.fn(), holdProject: vi.fn() },
}))
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const hold = {
  id: 1, scope: 'chapter' as const, project: 'TEST', chapters: '03', stage_name: 'SPC-Copyediting',
  reason: 'Fig 3.2 missing', held_by: 'pm', held_at: '2026-12-17T10:00:00', resolved_by: null,
  resolved_at: null, resume_date: null, resolution_note: null,
}

beforeEach(() => vi.clearAllMocks())

describe('HoldChaptersDialog', () => {
  it('needs a reason before holding', async () => {
    const onDone = vi.fn()
    render(<HoldChaptersDialog projectId={7} chapters={[{ id: 3, label: '03', stage: 'SPC-Copyediting' }]} onClose={() => {}} onDone={onDone} />)
    fireEvent.click(screen.getByRole('button', { name: /put on hold/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter what is missing.')
    expect(chaptersApi.holdChapters).not.toHaveBeenCalled()

    vi.mocked(chaptersApi.holdChapters).mockResolvedValue({ held: [hold] })
    fireEvent.change(screen.getByLabelText(/what is missing/i), { target: { value: 'Fig 3.2 missing' } })
    fireEvent.click(screen.getByRole('button', { name: /put on hold/i }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    expect(chaptersApi.holdChapters).toHaveBeenCalledWith(7, [3], 'Fig 3.2 missing')
  })

  it('shows the server message when holding is refused', async () => {
    vi.mocked(chaptersApi.holdChapters).mockRejectedValue({ response: { data: { detail: "Only the project's PM or an Admin can put 03 on hold." } } })
    render(<HoldChaptersDialog projectId={7} chapters={[{ id: 3, label: '03' }]} onClose={() => {}} onDone={() => {}} />)
    fireEvent.change(screen.getByLabelText(/what is missing/i), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: /put on hold/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('PM or an Admin')
  })
})

describe('HoldProjectDialog', () => {
  it('holds the project with a reason', async () => {
    const onDone = vi.fn()
    vi.mocked(chaptersApi.holdProject).mockResolvedValue({ hold: { ...hold, scope: 'project', chapters: null }, status: 'On Hold' })
    render(<HoldProjectDialog projectId={7} code="TEST" onClose={() => {}} onDone={onDone} />)
    fireEvent.change(screen.getByLabelText(/reason/i), { target: { value: 'Client to confirm scope' } })
    fireEvent.click(screen.getByRole('button', { name: /put project on hold/i }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    expect(chaptersApi.holdProject).toHaveBeenCalledWith(7, 'Client to confirm scope')
  })
})

describe('chips and banner', () => {
  it('chip shows since date and reason', () => {
    render(<HoldChip hold={hold} />)
    expect(screen.getByTestId('hold-chip')).toHaveTextContent('On hold · since 17 Dec 2026 · Fig 3.2 missing')
  })

  it('banner offers Resume only when given', () => {
    const onResume = vi.fn()
    const { rerender } = render(<ProjectHoldBanner hold={{ ...hold, scope: 'project' }} />)
    expect(screen.queryByRole('button')).toBeNull()
    rerender(<ProjectHoldBanner hold={{ ...hold, scope: 'project' }} onResume={onResume} />)
    fireEvent.click(screen.getByRole('button', { name: /resume project/i }))
    expect(onResume).toHaveBeenCalled()
  })

  it('apiError reads string and {code, message} details', () => {
    expect(apiError({ response: { data: { detail: 'plain' } } }, 'x')).toBe('plain')
    expect(apiError({ response: { data: { detail: { code: 'CHAPTER_ON_HOLD', message: 'frozen' } } } }, 'x')).toBe('frozen')
    expect(apiError(new Error('boom'), 'fallback')).toBe('fallback')
  })
})
