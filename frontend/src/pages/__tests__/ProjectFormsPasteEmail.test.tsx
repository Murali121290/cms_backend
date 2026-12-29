/** @vitest-environment jsdom */
/** Add instructions › ③ Paste client email: the email stays whole; parts go into stage boxes. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'

const { apiMock, toastMock } = vi.hoisted(() => ({
  apiMock: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() },
  toastMock: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}))
vi.mock('@/api/client', () => ({ default: apiMock, apiClient: apiMock, getApiErrorMessage: (_e: unknown, f: string) => f }))
vi.mock('@/store/useToastStore', () => ({ toast: toastMock }))

import { AddInstructions } from '../ProjectFormsPage'

const EMAIL = 'Hi Team,\nClient Name: WKH\n- References must follow AMA 11th edition.\n- Figures 3.2 need redraw.\nNote : This is an automated mail.'

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><MemoryRouter><AddInstructions projectId="92" code="WKH-27-01-003" onDone={vi.fn()} /></MemoryRouter></QueryClientProvider>)
  fireEvent.click(screen.getByRole('button', { name: /Paste client email/ }))
}

beforeEach(() => {
  vi.clearAllMocks()
  let id = 200
  apiMock.post.mockImplementation((_url: string, body: { form_stage: string }) => Promise.resolve({ data: { id: ++id, ...body } }))
})

describe('Paste client email → stage boxes', () => {
  it('shows a box for every stage and nothing is split', () => {
    renderIt()
    expect(screen.getAllByLabelText(/^Instructions for /)).toHaveLength(12)
    expect(screen.queryByRole('button', { name: /Split into instructions/ })).toBeNull()
  })

  it('selected text goes to the chosen stage; one draft row per filled box; noise stays out', async () => {
    renderIt()
    const ta = screen.getByLabelText(/Client email/) as HTMLTextAreaElement
    fireEvent.change(ta, { target: { value: EMAIL } })
    const start = EMAIL.indexOf('- References'), end = EMAIL.indexOf('\n', start)
    ta.setSelectionRange(start, end)
    fireEvent.click(screen.getByRole('button', { name: 'Send selection to Preediting' }))
    expect((screen.getByLabelText('Instructions for Preediting') as HTMLTextAreaElement).value).toBe('References must follow AMA 11th edition.')
    fireEvent.change(screen.getByLabelText('Instructions for All stages'), { target: { value: 'Queries to the PM only' } })

    fireEvent.click(screen.getByRole('button', { name: 'Add 2 instructions to draft ↓' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create draft instructions (2)' }))
    await waitFor(() => expect(apiMock.post).toHaveBeenCalledTimes(2))
    const sent = apiMock.post.mock.calls.map(c => [c[1].form_stage, c[1].text, c[1].source])
    expect(sent).toEqual([
      ['All stages', 'Queries to the PM only', 'Client'],
      ['Preediting', 'References must follow AMA 11th edition.', 'Client'],
    ])
    expect(JSON.stringify(sent)).not.toMatch(/automated|Client Name/)
  })

  it('Suggest fills boxes from the bullets only', () => {
    renderIt()
    fireEvent.change(screen.getByLabelText(/Client email/), { target: { value: EMAIL } })
    fireEvent.click(screen.getByRole('button', { name: /Suggest stages/ }))
    expect((screen.getByLabelText('Instructions for Art') as HTMLTextAreaElement).value).toMatch(/redraw/)
    expect((screen.getByLabelText('Instructions for All stages') as HTMLTextAreaElement).value).toBe('')
  })
})

const WKH_GROUPS = {
  project_code: 'WKH-27-01-003', legacy: false, all: 'All stages', workflows: ['WKH-FullService', 'WKH-ART'],
  groups: [
    { key: 'Input', label: 'Manuscript › Input', track: 'manuscript', stages: ['Manuscript Analysis'], workflows: [] },
    { key: 'Pre-editing', label: 'Manuscript › Pre-editing', track: 'manuscript', stages: ['WKH-Pre-editing'], workflows: [] },
    { key: 'Language Editing', label: 'Manuscript › Language Editing', track: 'manuscript', stages: ['WKH-Language Editing'], workflows: [] },
    { key: 'Art', label: 'Art › Art', track: 'art', stages: ['WKH-Art assessment'], workflows: [] },
    { key: 'PM', label: 'PM', track: 'pm', stages: ['WKH-Job Initiation'], workflows: [] },
  ],
  legacy_map: { 'All stages': ['All stages'], Preediting: ['Pre-editing'], Art: ['Art'], 'Language editing': ['Language Editing'],
    PM: ['PM'], Digital: ['All stages'], Index: ['All stages'] },
}

describe('Paste client email → the project’s own stage groups', () => {
  beforeEach(() => {
    apiMock.get.mockImplementation((url: string) => Promise.resolve({ data: url.endsWith('/form-groups') ? WKH_GROUPS : {} }))
  })

  it('one box per project group; Suggest maps the old names onto the groups', async () => {
    renderIt()
    expect(await screen.findByLabelText('Instructions for Pre-editing')).toBeTruthy()
    expect(screen.getAllByLabelText(/^Instructions for /)).toHaveLength(6)        // All stages + 5 groups
    expect(screen.getByText('Manuscript › Pre-editing')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/Client email/), { target: { value: EMAIL } })
    fireEvent.click(screen.getByRole('button', { name: /Suggest stages/ }))
    expect((screen.getByLabelText('Instructions for Pre-editing') as HTMLTextAreaElement).value).toMatch(/AMA 11th/)
    expect((screen.getByLabelText('Instructions for Art') as HTMLTextAreaElement).value).toMatch(/redraw/)
    fireEvent.click(screen.getByRole('button', { name: 'Add 2 instructions to draft ↓' }))
    fireEvent.click(screen.getByRole('button', { name: 'Create draft instructions (2)' }))
    await waitFor(() => expect(apiMock.post).toHaveBeenCalledTimes(2))
    expect(apiMock.post.mock.calls.map(c => c[1].form_stage)).toEqual(['Pre-editing', 'Art'])
  })
})
