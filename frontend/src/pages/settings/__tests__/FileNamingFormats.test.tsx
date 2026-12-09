/** @vitest-environment jsdom */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

vi.mock('@/api/fileNaming', () => ({
  fileNamingApi: {
    list: vi.fn(),
    create: vi.fn(),
    update: vi.fn(),
    remove: vi.fn(),
    duplicate: vi.fn(),
    preview: vi.fn(),
    importExcel: vi.fn(),
    exportExcel: vi.fn(),
  },
}))
vi.mock('@/store/useToastStore', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { fileNamingApi } from '@/api/fileNaming'
import { FileNamingFormats } from '../FileNamingFormats'
import { Settings } from '@/pages/Settings'

const GENERAL_FMT = {
  id: 1,
  name: 'General',
  client_codes: [],
  clients: [],
  linked: true,
  is_general: true,
  kind: 'book' as const,
  rule: {
    job_folder: '{author_last}_{job_no}',
    chapter: '{isbn}_CH{nn}',
    part: '',
    parts: { FM: '{isbn}_FM' },
    art: '{base}_F{fig}',
    manual: false,
    case: 'keep' as const,
  },
  notes: 'Fallback',
  source: 'Client-wise Details.xlsx',
  active: true,
}

const LWW_FMT = {
  id: 2,
  name: 'LWW',
  client_codes: ['LWW001'],
  clients: [{ code: 'LWW001', company: 'Wolters Kluwer Health' }],
  linked: true,
  is_general: false,
  kind: 'book' as const,
  rule: {
    job_folder: '{author_last}_{job_no}',
    chapter: '{author_last}{isbn}-ch{nn:3}',
    part: '',
    parts: { FM: '{author_last}{isbn}-fm' },
    art: '{base}-f{fig}',
    manual: false,
    case: 'keep' as const,
  },
  notes: '',
  source: 'Client-wise Details.xlsx',
  active: true,
}

const UNLINKED_FMT = {
  id: 3,
  name: 'Pelagic/Crowood',
  client_codes: [],
  clients: [],
  linked: false,
  is_general: false,
  kind: 'book' as const,
  rule: {
    job_folder: '{author_last}_{job_no}',
    chapter: 'Complete Book_Ch{nn}',
    part: '',
    parts: { FM: 'FM' },
    art: '{base}_F{fig}',
    manual: false,
    case: 'keep' as const,
  },
  notes: '',
  source: 'Client-wise Details.xlsx',
  active: true,
}

describe('FileNamingFormats Settings Page', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(fileNamingApi.list).mockResolvedValue({
      formats: [UNLINKED_FMT, LWW_FMT, GENERAL_FMT],
      unlinked_clients: [{ id: 2, code: 'SPR01', company: 'Springer Publishing' }],
      all_clients: [
        { id: 1, code: 'LWW001', company: 'Wolters Kluwer Health' },
        { id: 2, code: 'SPR01', company: 'Springer Publishing' },
      ],
    })
    vi.mocked(fileNamingApi.preview).mockResolvedValue({
      valid: true,
      errors: [],
      examples: { ch01: '9781284338119_CH01.docx', FM: '9781284338119_FM.docx' },
    })
    vi.mocked(fileNamingApi.create).mockResolvedValue({ ...UNLINKED_FMT, id: 9, name: 'Springer' })
    vi.mocked(fileNamingApi.importExcel).mockResolvedValue({
      applied: false,
      new: [{ name: 'NewPub', rule: GENERAL_FMT.rule }],
      changed: [],
      unchanged: [{ id: 1, name: 'General' }],
    })
  })

  it('pins General on top and shows Not linked chip', async () => {
    render(
      <MemoryRouter>
        <FileNamingFormats />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByText('General')).toBeTruthy())
    expect(screen.getByText('Fallback for clients without a format')).toBeTruthy()
    expect(screen.getByText('⚠ Not linked')).toBeTruthy()
    const rows = screen.getAllByRole('row')
    // Header row is 0; General must be row 1 (pinned on top)
    expect(rows[1].textContent).toContain('General')
  })

  it('opens new-format drawer, shows (in LWW), inserts token, validates inline, previews, and saves', async () => {
    render(
      <MemoryRouter>
        <FileNamingFormats />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByText('New client format')).toBeTruthy())
    fireEvent.click(screen.getByText('New client format'))

    // Shows "(in LWW)" marker next to LWW001
    expect(screen.getByText('(in LWW)')).toBeTruthy()

    // Inline error when chapter lacks {nn}
    const chInput = screen.getByLabelText('Chapter') as HTMLInputElement
    fireEvent.focus(chInput)
    fireEvent.change(chInput, { target: { value: 'NO_NUM' } })
    expect(screen.getByText(/Chapter template must contain \{nn\}/)).toBeTruthy()

    // Click token chip {nn} to insert it
    fireEvent.click(screen.getByText('{nn}'))
    expect((screen.getByLabelText('Chapter') as HTMLInputElement).value).toContain('{nn}')

    // Fill name & select SPR01, check live preview & save payload
    fireEvent.change(screen.getByLabelText('Format Name'), { target: { value: 'Springer' } })
    const sprCheckbox = screen.getByLabelText(/SPR01/)
    fireEvent.click(sprCheckbox)

    await waitFor(() => expect(fileNamingApi.preview).toHaveBeenCalled())
    expect(screen.getAllByText('9781284338119_CH01.docx').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('9781284338119_FM.docx')).toBeTruthy()

    fireEvent.click(screen.getByText('Save format'))
    await waitFor(() =>
      expect(fileNamingApi.create).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Springer',
          client_codes: ['SPR01'],
        }),
      ),
    )
  })

  it('shows Import Excel dry-run dialog and applies on confirm', async () => {
    render(
      <MemoryRouter>
        <FileNamingFormats />
      </MemoryRouter>,
    )
    await waitFor(() => expect(screen.getByText('General')).toBeTruthy())

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement
    const xlsx = new File(['dummy'], 'Client-wise Details.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    fireEvent.change(fileInput, { target: { files: [xlsx] } })

    await waitFor(() => expect(screen.getByText('Import Preview (Dry Run)')).toBeTruthy())
    expect(screen.getByText('NewPub')).toBeTruthy()

    vi.mocked(fileNamingApi.importExcel).mockResolvedValueOnce({
      applied: true,
      new: [{ name: 'NewPub', rule: GENERAL_FMT.rule }],
      changed: [],
      unchanged: [],
    })
    fireEvent.click(screen.getByText('Apply import'))
    await waitFor(() => expect(fileNamingApi.importExcel).toHaveBeenCalledWith(xlsx, true))
  })

  it('renders File Naming Formats card in Settings', () => {
    render(
      <MemoryRouter>
        <Settings />
      </MemoryRouter>,
    )
    expect(screen.getByText('File Naming Formats')).toBeTruthy()
  })
})
