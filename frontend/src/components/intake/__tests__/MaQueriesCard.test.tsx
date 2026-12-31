import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/api/inputs', () => ({ inputsApi: { maQueries: vi.fn(), sendMaQueries: vi.fn() } }))
vi.mock('@/api/projectForms', () => ({ projectFormsApi: { raiseQuery: vi.fn(), deleteQuery: vi.fn() } }))

import { inputsApi } from '@/api/inputs'
import { projectFormsApi } from '@/api/projectForms'
import { MaQueriesCard } from '@/components/intake/MaQueriesCard'

const PAYLOAD = {
  project_code: 'BEP-1', from_stage: 'Input', from_label: 'Manuscript › Input',
  categories: ['Missing reference', 'Figure permission', 'Style', 'Content clarification', 'Other', 'Missing file', 'Missing figure', 'Numbering'],
  chapters: [{ chapter: '00', label: 'BEP-1 - CH 00', track: 'manuscript',
    to: [{ key: 'Language Editing', label: 'Manuscript › Language Editing' }, { key: 'PM', label: 'PM' }] }],
  queries: [] as any[],
}

function renderCard(props: Partial<Parameters<typeof MaQueriesCard>[0]> = {}) {
  const onNo = vi.fn(), onUnmailed = vi.fn()
  render(<MemoryRouter><MaQueriesCard projectId={1} isDone={false} noQueries={false}
    onNoQueriesChange={onNo} onUnmailedChange={onUnmailed} {...props} /></MemoryRouter>)
  return { onNo, onUnmailed }
}

describe('MaQueriesCard', () => {
  beforeEach(() => {
    vi.mocked(inputsApi.maQueries).mockResolvedValue(PAYLOAD as any)
    vi.mocked(projectFormsApi.raiseQuery).mockResolvedValue({} as any)
  })

  it('Quick add fills a row routed by its finding and saves it from MA\'s row', async () => {
    renderCard()
    await screen.findByText(/From Manuscript › Input/)
    await userEvent.click(screen.getByRole('button', { name: '+ References incomplete' }))
    expect((screen.getByLabelText('To') as HTMLSelectElement).value).toBe('Language Editing')
    await userEvent.click(screen.getByRole('button', { name: '+ Figure cited but not supplied' }))
    expect((screen.getByLabelText('To') as HTMLSelectElement).value).toBe('PM')
    expect((screen.getByLabelText('Category') as HTMLSelectElement).value).toBe('Missing figure')
    await userEvent.click(screen.getByRole('button', { name: 'Save query' }))
    await waitFor(() => expect(projectFormsApi.raiseQuery).toHaveBeenCalledWith('BEP-1', expect.objectContaining({
      chapter: '00', from_stage: 'Input', to_stage: 'PM', category: 'Missing figure',
    })))
  })

  it('reports queries not mailed yet and locks the "No queries" tick while there are some', async () => {
    vi.mocked(inputsApi.maQueries).mockResolvedValue({ ...PAYLOAD, queries: [
      { id: 5, chapter: '00', label: 'BEP-1 - CH 00', q_label: 'Q1', to_stage: 'PM', to_label: 'PM', category: 'Missing figure',
        location: 'Fig 3.2', text: 'Send Fig 3.2', status: 'WithPM', raised_by: 'ashok', mailed: false },
    ] } as any)
    const { onUnmailed } = renderCard()
    await screen.findByText('Send Fig 3.2')
    await waitFor(() => expect(onUnmailed).toHaveBeenLastCalledWith(1))
    expect(screen.getByRole('checkbox')).toBeDisabled()
  })

  it('after MA is complete offers "Send new queries to PM" for the new ones', async () => {
    vi.mocked(inputsApi.maQueries).mockResolvedValue({ ...PAYLOAD, queries: [
      { id: 5, chapter: '00', label: 'BEP-1 - CH 00', q_label: 'Q1', to_stage: 'PM', to_label: 'PM', category: null,
        location: null, text: 'Old', status: 'WithPM', raised_by: 'ashok', mailed: true },
      { id: 6, chapter: '00', label: 'BEP-1 - CH 00', q_label: 'Q2', to_stage: 'PM', to_label: 'PM', category: null,
        location: null, text: 'New one', status: 'WithPM', raised_by: 'ashok', mailed: false },
    ] } as any)
    vi.mocked(inputsApi.sendMaQueries).mockResolvedValue({ sent: 1, to: [] })
    renderCard({ isDone: true })
    await userEvent.click(await screen.findByRole('button', { name: /Send new queries to PM \(1\)/ }))
    await waitFor(() => expect(inputsApi.sendMaQueries).toHaveBeenCalledWith(1, undefined))
    expect(screen.queryByRole('checkbox')).toBeNull()
  })

  it('before chapters exist explains why queries wait, and still allows "No queries"', async () => {
    vi.mocked(inputsApi.maQueries).mockResolvedValue({ ...PAYLOAD, chapters: [] } as any)
    renderCard()
    expect(await screen.findByTestId('ma-queries-no-chapters')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Add query/ })).toBeNull()
    expect(screen.getByRole('checkbox')).not.toBeDisabled()
  })
})
