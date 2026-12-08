/** @vitest-environment jsdom */
/**
 * Art upload: "Plan the Art schedule and email the team" tick box + "Preview email" (kind=art_batch),
 * the send_email form field, and the Art plan toast text.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'

const { apiMock } = vi.hoisted(() => ({
  apiMock: { get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))
vi.mock('@/api/client', () => ({
  default: apiMock,
  getApiErrorMessage: (_e: unknown, fallback: string) => fallback,
}))
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))

import { ArtPlanEmailOption, artPlanToastMessage } from '../ArtPlanEmailOption'
import { chaptersApi } from '@/api/chapters'

function Harness({ onChange, chapters }: { onChange?: (v: boolean) => void; chapters?: string[] }) {
  const [checked, setChecked] = useState(true)
  return (
    <ArtPlanEmailOption
      projectCode="PRJ001"
      workflow="Art WF"
      checked={checked}
      onChange={v => { setChecked(v); onChange?.(v) }}
      chapters={chapters}
    />
  )
}

describe('ArtPlanEmailOption', () => {
  beforeEach(() => {
    apiMock.get.mockReset()
    apiMock.post.mockReset()
  })

  it('shows the tick box checked by default and toggles it', () => {
    const onChange = vi.fn()
    render(<Harness onChange={onChange} />)
    const box = screen.getByLabelText(/Plan the Art schedule and email the team/) as HTMLInputElement
    expect(box.checked).toBe(true)
    fireEvent.click(box)
    expect(onChange).toHaveBeenCalledWith(false)
    expect(box.checked).toBe(false)
  })

  it('Preview email loads the art_batch preview and shows it in a modal', async () => {
    apiMock.get.mockResolvedValue({
      data: { to: ['art-owner@example.com', 'art-team@example.com'], cc: ['pm@example.com'], subject: 'PRJ001 : Art batch 1', body_text: '', html_body: '<p>Art schedule</p>' },
    })
    render(<Harness chapters={['3', ' 4 ']} />)
    fireEvent.click(screen.getByRole('button', { name: 'Preview email' }))

    expect(await screen.findByText('New Art batch email preview')).toBeTruthy()
    expect(screen.getByText('art-owner@example.com, art-team@example.com')).toBeTruthy()
    expect(screen.getByText('PRJ001 : Art batch 1')).toBeTruthy()
    expect(screen.getByTitle('Art batch email preview').getAttribute('srcdoc')).toBe('<p>Art schedule</p>')

    const [url, opts] = apiMock.get.mock.calls[0]
    expect(url).toBe('/api/v1/stage-details/planning-email-preview')
    expect(opts.params).toEqual({ project: 'PRJ001', workflow: 'Art WF', kind: 'art_batch', chapters: '3,4' })

    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    await waitFor(() => expect(screen.queryByText('New Art batch email preview')).toBeNull())
  })

  it('omits chapters from the preview when they are not known', async () => {
    apiMock.get.mockResolvedValue({ data: { to: [], cc: [], subject: 's', body_text: '', html_body: '' } })
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: 'Preview email' }))
    await screen.findByText('New Art batch email preview')
    expect(apiMock.get.mock.calls[0][1].params.chapters).toBeUndefined()
  })
})

describe('Art upload send_email field', () => {
  beforeEach(() => apiMock.post.mockReset())

  it('zip upload sends send_email=false when unticked and true when ticked', async () => {
    apiMock.post.mockResolvedValue({ data: { created: [], skipped: [] } })
    const file = new File(['x'], 'art.zip')
    await chaptersApi.createArtChaptersFromZip(7, file, 'Art WF', true, false)
    let form = apiMock.post.mock.calls[0][1] as FormData
    expect(apiMock.post.mock.calls[0][0]).toBe('/projects/7/chapters/create-with-art-zip')
    expect(form.get('send_email')).toBe('false')

    await chaptersApi.createArtChaptersFromZip(7, file, 'Art WF', true, true)
    form = apiMock.post.mock.calls[1][1] as FormData
    expect(form.get('send_email')).toBe('true')
  })

  it('single Art upload sends send_email', async () => {
    apiMock.post.mockResolvedValue({ data: {} })
    await chaptersApi.createArtChapter(7, '3', new File(['x'], 'a.zip'), false)
    const form = apiMock.post.mock.calls[0][1] as FormData
    expect(apiMock.post.mock.calls[0][0]).toBe('/projects/7/chapters/create-with-art')
    expect(form.get('send_email')).toBe('false')
  })
})

describe('artPlanToastMessage', () => {
  it('reports the chapters planned (email status comes from the approval popup)', () => {
    expect(artPlanToastMessage(3, { plan_rows_created: 12 }))
      .toEqual({ message: 'Art schedule created for 3 chapters', variant: 'success' })
    expect(artPlanToastMessage(1, { plan_rows_created: 4 })?.message)
      .toBe('Art schedule created for 1 chapter')
  })

  it('is silent for older servers without plan fields', () => {
    expect(artPlanToastMessage(3, {})).toBeNull()
  })

  it('says no schedule when no rows were created', () => {
    expect(artPlanToastMessage(2, { plan_rows_created: 0 }))
      .toEqual({ message: 'No Art schedule created', variant: 'info' })
  })
})
