import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/inputs', () => ({
  inputsApi: { sendToMa: vi.fn(), parallelStages: vi.fn(() => Promise.resolve({ batch_no: 1, stages: [], available: [] })) },
}))

import { inputsApi } from '@/api/inputs'
import { IntakeChip } from '../IntakeChip'
import { IntakePanel } from '../IntakePanel'
import { PathLine } from '../PathLine'
import { stageDays, ART_PLANNED_KEY, type TatRule } from '@/utils/tat'

const awaiting = { intake: { created_by: 'megha', manuscript: { state: 'awaiting_pm' } } }

describe('IntakeChip', () => {
  it('shows nothing for projects without intake', () => {
    const { container } = render(<IntakeChip fileDetails={{ ma_first: { enabled: true } }} />)
    expect(container.textContent).toBe('')
  })
  it('labels each state', () => {
    const { rerender } = render(<IntakeChip fileDetails={awaiting} />)
    expect(screen.getByTestId('intake-chip').textContent).toBe('Awaiting inputs (PM)')
    rerender(<IntakeChip fileDetails={{ intake: { manuscript: { state: 'with_pm' } } }} />)
    expect(screen.getByTestId('intake-chip').textContent).toBe('Ready for planning')
  })
})

describe('IntakePanel', () => {
  beforeEach(() => vi.mocked(inputsApi.sendToMa).mockReset())

  it('the PM sends the path + note to the MA team', async () => {
    vi.mocked(inputsApi.sendToMa).mockResolvedValue({
      batch_no: 1, folder: 'batch1', file_count: 0, path: '\\\\nas\\in', note: 'Ch 7 later', due: null,
      intake: { manuscript: { state: 'with_team' } },
    })
    const onSent = vi.fn()
    render(<MemoryRouter><IntakePanel projectId={5} fileDetails={awaiting} canSend onSent={onSent} /></MemoryRouter>)
    const send = screen.getByRole('button', { name: /send to ma team/i })
    expect(send).toBeDisabled()
    fireEvent.change(screen.getByPlaceholderText(/server/), { target: { value: '\\\\nas\\in' } })
    fireEvent.change(screen.getByLabelText(/note for the ma team/i), { target: { value: 'Ch 7 later' } })
    fireEvent.click(send)
    await waitFor(() => expect(onSent).toHaveBeenCalled())
    expect(inputsApi.sendToMa).toHaveBeenCalledWith(5, { files: undefined, path: '\\\\nas\\in', note: 'Ch 7 later' })
    expect(screen.getByTestId('ma-due-fixed').textContent).toContain('2 working days')
  })

  it('sends the client\'s parallel stages (CE assessment, Art Analysis) with MA; the PM can untick one', async () => {
    vi.mocked(inputsApi.parallelStages).mockResolvedValueOnce({
      batch_no: 1, stages: [],
      available: [
        { stage: 'CE assessment', kind: 'ce', owner: 'madhu' },
        { stage: 'Art Analysis', kind: 'art', owner: 'samson' },
      ],
    })
    vi.mocked(inputsApi.sendToMa).mockResolvedValue({
      batch_no: 1, folder: 'batch1', file_count: 0, path: 'p', note: null, due: null,
      intake: { manuscript: { state: 'with_team' } }, parallel_stages: [],
    })
    render(<MemoryRouter><IntakePanel projectId={5} fileDetails={awaiting} canSend /></MemoryRouter>)
    const ticks = await screen.findByTestId('parallel-ticks')
    expect(ticks.textContent).toContain('CE assessment')
    expect(ticks.textContent).toContain('Art Analysis')
    fireEvent.click(screen.getByTestId('parallel-tick-art').querySelector('input')!)
    fireEvent.change(screen.getByPlaceholderText(/server/), { target: { value: 'p' } })
    fireEvent.click(screen.getByRole('button', { name: /send to ma team \+ 1 more/i }))
    await waitFor(() => expect(inputsApi.sendToMa).toHaveBeenCalled())
    expect(vi.mocked(inputsApi.sendToMa).mock.calls[0][1].parallel_stages).toEqual(['CE assessment'])
  })

  it('the Estimation Team only sees the state', () => {
    render(<MemoryRouter><IntakePanel projectId={5} fileDetails={awaiting} canSend={false} /></MemoryRouter>)
    expect(screen.queryByRole('button', { name: /send to ma team/i })).toBeNull()
    expect(screen.getByText(/waiting for the pm/i)).toBeTruthy()
  })

  it('shows the path once sent', () => {
    render(<MemoryRouter><IntakePanel projectId={5} canSend fileDetails={{
      intake: { manuscript: { state: 'with_team', path: '\\\\nas\\in', by: 'hema' } },
    }} /></MemoryRouter>)
    expect(screen.getByText('\\\\nas\\in')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /send to ma team/i })).toBeNull()
  })

  it('is hidden once the project is planned', () => {
    const { container } = render(<MemoryRouter><IntakePanel projectId={5} canSend fileDetails={{
      intake: { manuscript: { state: 'planned', path: '\\\\nas\\in', by: 'hema' } },
    }} /></MemoryRouter>)
    expect(container.textContent).toBe('')
  })
})

describe('PathLine', () => {
  it('shows the path with a Copy button and the note', () => {
    render(<PathLine path={'\\\\nas\\art\\CH04'} note="12 figures" />)
    expect(screen.getByText('\\\\nas\\art\\CH04')).toBeTruthy()
    expect(screen.getByRole('button', { name: /copy path/i })).toBeTruthy()
    expect(screen.getByText('12 figures')).toBeTruthy()
  })
  it('renders nothing without a path', () => {
    const { container } = render(<PathLine path={null} />)
    expect(container.textContent).toBe('')
  })
})

describe('Art TAT from the planned art count', () => {
  const rule: TatRule = {
    kind: 'counts_per_day', levels: [null, null, null],
    counts: [{ key: 'redraws', levels: [10, 10, 10] }, { key: 'conversions', levels: [40, 40, 40] }],
  }
  it('uses the slowest rate for the planned total', () => {
    const r = stageDays(rule, 1, { counts: { [ART_PLANNED_KEY]: 24 } })
    expect(r.days).toBe(3)
    expect(r.how).toContain('24 art ÷ 10/day')
  })
  it('detailed counts win', () => {
    expect(stageDays(rule, 1, { counts: { redraws: 5, [ART_PLANNED_KEY]: 24 } }).days).toBe(1)
  })
})
