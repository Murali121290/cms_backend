/** @vitest-environment jsdom */
/** Settings → Instructions & Queries: edits are drafted locally and only changed cells are sent on Save. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'

const { apiMock, toastMock } = vi.hoisted(() => ({
  apiMock: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() },
  toastMock: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() },
}))
vi.mock('@/api/client', () => ({
  default: apiMock,
  apiClient: apiMock,
  getApiErrorMessage: (_e: unknown, fallback: string) => fallback,
}))
vi.mock('@/store/useToastStore', () => ({ toast: toastMock }))

import { ProjectFormsSettings } from '../ProjectFormsSettings'

const ROUTES = {
  from: ['Art', 'Design'],
  to: ['Art', 'Design', 'PM', '*'],
  matrix: { Art: { Design: true, PM: true, '*': false }, Design: { Art: false, PM: true, '*': false } },
  can_edit: true,
}
const STAGE_MAP = {
  form_stages: ['Art', 'Design', 'Index', 'PM'],
  can_edit: true,
  stages: [
    { stage_name: 'BEP-Art', stage_group: 'Art', override: null, form_stage: 'Art' },
    { stage_name: 'BEP-Odd', stage_group: null, override: null, form_stage: 'BEP-Odd' },
  ],
}
const RULES = {
  stages: ['All stages', 'Art', 'Design', 'Ignore'],
  can_edit: true,
  rules: [{ template: 'wk_blf', field: 'art_info', form_stage: 'Art' }],
}

function renderAt(tab: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/settings/instructions-queries?tab=${tab}`]}>
        <ProjectFormsSettings />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  apiMock.get.mockImplementation((url: string) =>
    Promise.resolve({ data: url.endsWith('/routes') ? ROUTES : url.endsWith('/stage-map') ? STAGE_MAP : RULES }))
  apiMock.put.mockResolvedValue({ data: {} })
})

describe('ProjectFormsSettings', () => {
  it('routes: toggling a cell sends the edited matrix', async () => {
    renderAt('routes')
    const box = await screen.findByLabelText('Design to Art')
    expect(screen.getByRole('button', { name: 'Save routes' })).toBeDisabled()
    fireEvent.click(box)
    fireEvent.click(screen.getByRole('button', { name: 'Save routes' }))
    await waitFor(() => expect(apiMock.put).toHaveBeenCalled())
    const [url, body] = apiMock.put.mock.calls[0]
    expect(url).toBe('/project-forms/routes')
    expect(body.matrix.Design.Art).toBe(true)
    expect(body.matrix.Art.Design).toBe(true)
    expect(screen.getByText('Stages (any)')).toBeTruthy()
  })

  it('stage map: flags unmapped stages and sends only the changed override', async () => {
    renderAt('stages')
    expect(await screen.findByText(/BEP-Odd \(unmapped\)/)).toBeTruthy()
    const selects = screen.getAllByRole('combobox')   // [0] = Workflow picker, then one override per stage
    fireEvent.change(selects[2], { target: { value: 'Index' } })
    fireEvent.click(screen.getByRole('button', { name: /Save mapping/ }))
    await waitFor(() => expect(apiMock.put).toHaveBeenCalledWith('/project-forms/stage-map', { overrides: { 'BEP-Odd': 'Index' } }))
  })

  it('routes: a picked workflow shows its own stage groups and saves with the workflow', async () => {
    apiMock.get.mockImplementation((url: string, cfg?: { params?: { workflow?: string } }) => {
      if (url.endsWith('/workflows')) return Promise.resolve({ data: { workflows: [{ workflow: 'BEP-Full Service', track: 'manuscript' }] } })
      if (url.endsWith('/routes') && cfg?.params?.workflow) return Promise.resolve({ data: {
        from: ['Input', 'Language Editing'], to: ['Input', 'Language Editing', 'PM', '*'], can_edit: true, legacy: false,
        matrix: { Input: { 'Language Editing': true, PM: true, '*': false }, 'Language Editing': { Input: false, PM: true, '*': false } },
        groups: [{ key: 'Input', label: 'Manuscript › Input', track: 'manuscript', stages: ['BEP-MA'], workflows: [] },
          { key: 'Language Editing', label: 'Manuscript › Language Editing', track: 'manuscript', stages: ['BEP-CE-Cleanup'], workflows: [] },
          { key: 'PM', label: 'PM', track: 'pm', stages: ['BEP-AU Review'], workflows: [] }],
      } })
      return Promise.resolve({ data: url.endsWith('/routes') ? ROUTES : RULES })
    })
    renderAt('routes')
    await screen.findByLabelText('Design to Art')
    await screen.findByRole('option', { name: 'BEP-Full Service' })
    fireEvent.change(screen.getByLabelText('Workflow'), { target: { value: 'BEP-Full Service' } })
    expect(await screen.findByText('Manuscript › Language Editing')).toBeTruthy()
    fireEvent.click(screen.getByLabelText('Language Editing to Input'))
    fireEvent.click(screen.getByRole('button', { name: 'Save routes' }))
    await waitFor(() => expect(apiMock.put).toHaveBeenCalled())
    const [url, body] = apiMock.put.mock.calls[0]
    expect(url).toBe('/project-forms/routes')
    expect(body.workflow).toBe('BEP-Full Service')
    expect(body.matrix['Language Editing'].Input).toBe(true)
  })

  it('po rules: a changed and an added rule are saved together', async () => {
    renderAt('po')
    await screen.findByText('art_info')
    fireEvent.change(screen.getAllByRole('combobox')[1], { target: { value: 'Design' } })
    fireEvent.change(screen.getByPlaceholderText('e.g. production_info.copyediting'), { target: { value: 'design_info' } })
    fireEvent.click(screen.getByRole('button', { name: '+ Add rule' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save rules' }))
    await waitFor(() => expect(apiMock.put).toHaveBeenCalled())
    expect(apiMock.put.mock.calls[0][1].rules).toEqual([
      { template: 'wk_blf', field: 'art_info', form_stage: 'Design' },
      { template: '*', field: 'design_info', form_stage: 'All stages' },
    ])
  })
})
