/** @vitest-environment jsdom */
/** Move flow step ①: Instructions & queries before the mail draft. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

const { apiMock } = vi.hoisted(() => ({ apiMock: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() } }))
vi.mock('@/api/client', () => ({ default: apiMock, apiClient: apiMock, getApiErrorMessage: (_e: unknown, f: string) => f }))
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() } }))

import { MoveCheckModal, type MoveCheckItem } from '../MoveCheckModal'

const panel = (chapter: string, over: { acks?: number; open?: number; instructions?: number } = {}) => ({
  project_code: 'P1', project_id: 1, chapter, label: `P1 - CH ${chapter}`, stage_name: 'Copyediting', form_stage: 'Language editing',
  instructions: Array.from({ length: over.instructions ?? 0 }, (_, n) => ({ id: n + 1, form_stage: 'All stages', text: `rule ${n}`, source: 'PM', version: 1, acked: !over.acks })),
  incoming: Array.from({ length: over.open ?? 0 }, (_, n) => ({ id: 100 + n, q_label: `Q${n + 1}`, status: 'Open', from_stage: 'Manuscript Analysis', text: 'q' })),
  raised: [], allowed_to: ['PM'], is_pm: false,
  gate: { form_stage: 'Language editing', pending_acks: over.acks ?? 0, open_queries: over.open ?? 0, blocked: Boolean(over.acks || over.open) },
})

const item = (id: number, chapter: string, requireAck = true): MoveCheckItem =>
  ({ id, project: 'P1', chapter, stageName: 'Copyediting', title: `Chapter ${chapter}`, requireAck })

function renderIt(items: MoveCheckItem[], onContinue = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MoveCheckModal items={items} onClose={vi.fn()} onContinue={onContinue} /></QueryClientProvider>)
  return onContinue
}

const serve = (byChapter: Record<string, Record<string, unknown>>) =>
  apiMock.get.mockImplementation((_url: string, cfg: { params: { chapter: string } }) => Promise.resolve({ data: byChapter[cfg.params.chapter] }))

beforeEach(() => vi.clearAllMocks())

describe('MoveCheckModal', () => {
  it('stage not on the forms (or forms unreachable): goes straight to the mail draft', async () => {
    serve({ '01': { ...panel('01'), form_stage: null }, '02': { ...panel('02'), form_stage: null } })
    const onContinue = renderIt([item(1, '01'), item(2, '02')])
    await waitFor(() => expect(onContinue).toHaveBeenCalledWith([1, 2]))
  })

  it('nothing pending: still shown (to raise a query to the next team), Continue enabled', async () => {
    serve({ '01': panel('01'), '02': panel('02') })
    const onContinue = renderIt([item(1, '01'), item(2, '02')])
    const go = await screen.findByRole('button', { name: 'Continue to mail draft →' })
    expect(go).not.toBeDisabled()
    expect(screen.getAllByRole('button', { name: 'Open / add query' })).toHaveLength(2)
    fireEvent.click(go)
    expect(onContinue).toHaveBeenCalledWith([1, 2])
  })

  it('single chapter move: the new query defaults to the next team', async () => {
    serve({ '01': { ...panel('01'), allowed_to: ['First Proof', 'Revise1', 'PM'], next_form_stage: 'Revise1' } })
    renderIt([{ ...item(1, '01'), nextStage: 'BEP-Corrections' }])
    expect(await screen.findByText(/next team: Revise1/)).toBeTruthy()
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('Revise1')
    expect(apiMock.get.mock.calls[0][1].params.next_stage).toBe('BEP-Corrections')
  })

  it('bulk: blocked chapters hold Continue; "Continue with N ready" leaves them out', async () => {
    serve({ '01': panel('01', { instructions: 2 }), '02': panel('02', { instructions: 2, open: 1 }) })
    const onContinue = renderIt([item(1, '01'), item(2, '02')])
    expect(await screen.findByText('Needs attention')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Continue to mail draft →' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Continue with 1 ready →' }))
    expect(onContinue).toHaveBeenCalledWith([1])
  })

  it('stage owner move (no ack required): unread instructions do not block', async () => {
    serve({ '01': panel('01', { instructions: 1, acks: 1 }), '02': panel('02', { instructions: 1, acks: 1 }) })
    const onContinue = renderIt([item(1, '01', false), item(2, '02', false)])
    const go = await screen.findByRole('button', { name: 'Continue to mail draft →' })
    expect(go).not.toBeDisabled()
    fireEvent.click(go)
    expect(onContinue).toHaveBeenCalledWith([1, 2])
  })

  it('single chapter: the full form, Continue enabled once nothing is pending', async () => {
    serve({ '01': panel('01', { instructions: 1, acks: 1 }) })
    const onContinue = renderIt([item(1, '01')])
    const go = await screen.findByRole('button', { name: 'Continue to mail draft →' })
    expect(go).toBeDisabled()
    expect(screen.getByText(/I have read these 1 instructions/)).toBeTruthy()
    serve({ '01': panel('01', { instructions: 1 }) })
    apiMock.post.mockResolvedValue({ data: { acknowledged: 1 } })
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: /Acknowledge/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Continue to mail draft →' })).not.toBeDisabled())
    fireEvent.click(screen.getByRole('button', { name: 'Continue to mail draft →' }))
    expect(onContinue).toHaveBeenCalledWith([1])
  })
})
