/** @vitest-environment jsdom */
/**
 * Plan emails are drafts: shown one at a time, sent only on "Approve & send".
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { ReactNode } from 'react'
import { render, screen, fireEvent, waitFor, act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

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

import { PlanEmailApprovalModal, PlanEmailApprovalHost } from '../PlanEmailApprovalModal'
import { showPlanEmailDrafts, usePlanEmailDraftsStore } from '@/features/projects/usePlanEmailApproval'
import { useChapterUpload } from '@/features/projects/useChapterUpload'
import type { PlanEmailDraft } from '@/api/stageDetails'

const SEND_URL = '/api/v1/stage-details/plan-email/send'

const draft = (extra: Partial<PlanEmailDraft> = {}): PlanEmailDraft => ({
  kind: 'chapter_batch',
  project_code: 'PRJ001',
  chapters: ['13', '14'],
  reason: null,
  subject: 'PRJ001 : Batch 2 – 2 new chapters – Plan updated',
  to: ['ma-owner@example.com', 'le-team@example.com'],
  cc: ['pm@example.com'],
  html: '<p>Chapters in Batch 2</p>',
  ...extra,
})

beforeEach(() => {
  apiMock.post.mockReset()
  apiMock.get.mockReset()
  Object.values(toastMock).forEach(f => f.mockReset())
  usePlanEmailDraftsStore.getState().clear()
})

describe('PlanEmailApprovalModal', () => {
  it('shows the draft and Approve & send posts kind/chapters/reason to the send endpoint', async () => {
    apiMock.post.mockResolvedValue({ data: { sent: true, subject: 's', to: [], cc: [] } })
    const onFinished = vi.fn()
    render(<PlanEmailApprovalModal drafts={[draft({ kind: 'plan_updated', reason: 'Author delay', chapters: [] })]} onFinished={onFinished} />)

    expect(screen.getByText('Plan updated')).toBeTruthy()
    expect(screen.getByText('ma-owner@example.com, le-team@example.com')).toBeTruthy()
    expect(screen.getByText('pm@example.com')).toBeTruthy()
    expect(screen.getByTitle('Plan updated email draft').getAttribute('srcdoc')).toBe('<p>Chapters in Batch 2</p>')
    expect(screen.queryByTestId('plan-email-step')).toBeNull()
    expect(apiMock.post).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalled())
    expect(apiMock.post).toHaveBeenCalledWith(SEND_URL, {
      project_code: 'PRJ001', kind: 'plan_updated', chapters: [], reason: 'Author delay',
    })
    expect(toastMock.success).toHaveBeenCalledWith('Email sent')
  })

  it("Don't send does not call the endpoint", () => {
    const onFinished = vi.fn()
    render(<PlanEmailApprovalModal drafts={[draft()]} onFinished={onFinished} />)
    fireEvent.click(screen.getByRole('button', { name: "Don't send" }))
    expect(apiMock.post).not.toHaveBeenCalled()
    expect(toastMock.info).toHaveBeenCalledWith('Email not sent')
    expect(onFinished).toHaveBeenCalled()
  })

  it('keeps the draft open with an error toast when sending fails', async () => {
    apiMock.post.mockRejectedValue(new Error('404'))
    const onFinished = vi.fn()
    render(<PlanEmailApprovalModal drafts={[draft()]} onFinished={onFinished} />)
    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled())
    expect(onFinished).not.toHaveBeenCalled()
    expect(screen.getByText('New chapter batch')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Approve & send' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('steps through several drafts one at a time', async () => {
    apiMock.post.mockResolvedValue({ data: { sent: true, subject: 's', to: [], cc: [] } })
    const onFinished = vi.fn()
    render(
      <PlanEmailApprovalModal
        drafts={[draft({ kind: 'launch', chapters: [] }), draft({ kind: 'art_batch', chapters: ['A3'] })]}
        onFinished={onFinished}
      />,
    )
    expect(screen.getByText('Project launch')).toBeTruthy()
    expect(screen.getByTestId('plan-email-step').textContent).toBe('Email 1 of 2')

    fireEvent.click(screen.getByRole('button', { name: "Don't send" }))
    expect(await screen.findByText('New Art batch')).toBeTruthy()
    expect(screen.getByTestId('plan-email-step').textContent).toBe('Email 2 of 2')
    expect(onFinished).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalled())
    expect(apiMock.post).toHaveBeenCalledTimes(1)
    expect(apiMock.post.mock.calls[0][1]).toEqual({ project_code: 'PRJ001', kind: 'art_batch', chapters: ['A3'], reason: null })
  })
})

describe('Schedule layout (stage groups)', () => {
  beforeEach(() => localStorage.removeItem('planEmail.layout'))

  it('no choice when the plan has no stage groups; nothing extra is sent', async () => {
    apiMock.post.mockResolvedValue({ data: { sent: true, subject: 's', to: [], cc: [] } })
    const onFinished = vi.fn()
    render(<PlanEmailApprovalModal drafts={[draft()]} onFinished={onFinished} />)
    expect(screen.queryByTestId('plan-email-layout')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalled())
    expect(apiMock.post.mock.calls[0][1]).not.toHaveProperty('layout')
  })

  it('switching to Groups only redraws the draft, is remembered and is sent with Approve & send', async () => {
    apiMock.post.mockResolvedValue({ data: { sent: true, subject: 's', to: [], cc: [] } })
    const onFinished = vi.fn()
    const d = draft({ kind: 'launch', has_groups: true, html: '<p>groups and stages</p>', html_groups_only: '<p>groups only</p>' })
    render(<PlanEmailApprovalModal drafts={[d]} onFinished={onFinished} />)

    const frame = () => screen.getByTitle('Project launch email draft').getAttribute('srcdoc')
    expect(screen.getByRole('radio', { name: 'Groups → stages' }).getAttribute('aria-checked')).toBe('true')
    expect(frame()).toBe('<p>groups and stages</p>')

    fireEvent.click(screen.getByRole('radio', { name: 'Groups only' }))
    expect(frame()).toBe('<p>groups only</p>')
    expect(localStorage.getItem('planEmail.layout')).toBe('groups_only')
    expect(apiMock.post).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalled())
    expect(apiMock.post.mock.calls[0][0]).toBe(SEND_URL)
    expect(apiMock.post.mock.calls[0][1]).toMatchObject({ project_code: 'PRJ001', kind: 'launch', layout: 'groups_only' })
  })

  it('opens with the last layout chosen', () => {
    localStorage.setItem('planEmail.layout', 'groups_only')
    render(<PlanEmailApprovalModal drafts={[draft({ has_groups: true, html_groups_only: '<p>short</p>' })]} onFinished={vi.fn()} />)
    expect(screen.getByRole('radio', { name: 'Groups only' }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByTitle('New chapter batch email draft').getAttribute('srcdoc')).toBe('<p>short</p>')
  })
})

describe('PlanEmailApprovalHost', () => {
  it('does nothing for absent or empty drafts', () => {
    render(<PlanEmailApprovalHost />)
    act(() => {
      showPlanEmailDrafts(undefined)
      showPlanEmailDrafts([])
      showPlanEmailDrafts({ status: 'ok' })
    })
    expect(screen.queryByTestId('plan-email-approval-modal')).toBeNull()
  })

  it('caller integration: a CGRN manuscript upload opens the draft and sends only on approval', async () => {
    apiMock.post.mockImplementation((url: string) => {
      if (url === SEND_URL) return Promise.resolve({ data: { sent: true, subject: 's', to: [], cc: [] } })
      return Promise.resolve({
        data: { status: 'ok', uploaded: [{ id: 1 }], skipped: [], redirect_to: null, email_drafts: [draft({ chapters: ['15'] })] },
      })
    })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    render(<PlanEmailApprovalHost />)
    const { result } = renderHook(() => useChapterUpload({ projectId: 7, chapterId: 15 }), { wrapper })

    await act(async () => {
      await result.current.submitUpload('Manuscript', [new File(['x'], 'ch15.docx')])
    })
    expect(apiMock.post.mock.calls[0][0]).toBe('/projects/7/chapters/15/files/upload')
    expect(await screen.findByText('New chapter batch')).toBeTruthy()
    expect(apiMock.post).toHaveBeenCalledTimes(1) // nothing sent yet

    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(screen.queryByTestId('plan-email-approval-modal')).toBeNull())
    expect(apiMock.post).toHaveBeenLastCalledWith(SEND_URL, { project_code: 'PRJ001', kind: 'chapter_batch', chapters: ['15'], reason: null })
  })
})

describe('Hold / resume emails', () => {
  it('lets the PM edit To / CC / subject and sends to the hold-email endpoint', async () => {
    apiMock.post.mockResolvedValue({ data: { sent: true, subject: 's', to: [], cc: [] } })
    const onFinished = vi.fn()
    render(
      <PlanEmailApprovalModal
        drafts={[draft({ kind: 'chapter_hold', project_id: 7, hold_ids: [11, 12], chapters: ['03', '07'],
          subject: 'On Hold: CUP | P1 | 03, 07', to: ['ce-owner@example.com'], cc: ['pm@example.com'] })]}
        onFinished={onFinished}
      />,
    )
    expect(screen.getByRole('dialog', { name: 'Chapter on hold email' })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Subject'), { target: { value: 'Ch 03, 07 paused' } })
    fireEvent.change(screen.getByLabelText('To'), { target: { value: 'ce-owner@example.com; ts@example.com' } })
    fireEvent.click(screen.getByRole('button', { name: 'Approve & send' }))
    await waitFor(() => expect(onFinished).toHaveBeenCalled())
    expect(apiMock.post).toHaveBeenCalledWith('/projects/7/hold-email/send', {
      kind: 'chapter_hold', hold_ids: [11, 12], subject: 'Ch 03, 07 paused',
      to: ['ce-owner@example.com', 'ts@example.com'], cc: ['pm@example.com'],
    })
  })

  it("Don't send sends nothing", () => {
    const onFinished = vi.fn()
    render(<PlanEmailApprovalModal drafts={[draft({ kind: 'project_resumed', project_id: 7, hold_ids: [3] })]} onFinished={onFinished} />)
    fireEvent.click(screen.getByRole('button', { name: "Don't send" }))
    expect(onFinished).toHaveBeenCalled()
    expect(apiMock.post).not.toHaveBeenCalled()
  })
})
