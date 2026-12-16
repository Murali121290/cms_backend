import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'

vi.mock('@/api/files', () => ({ renameFile: vi.fn() }))
import { renameFile } from '@/api/files'
import { RenameFileDialog, renameProblem, splitName } from '../RenameFileDialog'

describe('rename helpers', () => {
  it('splits the extension off and validates the base name', () => {
    expect(splitName('ch01.final.docx')).toEqual({ base: 'ch01.final', ext: '.docx' })
    expect(renameProblem('a.docx', '')).toMatch(/valid name/)
    expect(renameProblem('a.docx', 'x/y')).toMatch(/valid name/)
    expect(renameProblem('a.docx', 'a')).toMatch(/already/)
    expect(renameProblem('a.docx', 'b')).toBeNull()
  })
})

describe('RenameFileDialog', () => {
  beforeEach(() => vi.mocked(renameFile).mockClear())
  afterEach(cleanup)

  it('shows the next version and renames with the base name only', async () => {
    vi.mocked(renameFile).mockResolvedValue({ file_id: 7, filename: 'ch01_new.docx', version: 11 })
    const onRenamed = vi.fn()
    render(<RenameFileDialog fileId={7} fileName="ch01.docx" version={10} onClose={() => {}} onRenamed={onRenamed} />)
    expect(screen.getByText(/kept as v10/)).toBeTruthy()
    expect(screen.getByText(/becomes v11/)).toBeTruthy()
    expect(screen.getByText('.docx')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('New file name'), { target: { value: 'ch01_new' } })
    fireEvent.click(screen.getByRole('button', { name: /Rename/ }))
    await waitFor(() => expect(onRenamed).toHaveBeenCalledWith({ file_id: 7, filename: 'ch01_new.docx', version: 11 }))
    expect(renameFile).toHaveBeenCalledWith(7, 'ch01_new')
  })

  it('blocks an unchanged name without calling the server', () => {
    render(<RenameFileDialog fileId={7} fileName="ch01.docx" version={2} onClose={() => {}} onRenamed={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: /Rename/ }))
    expect(screen.getByRole('alert').textContent).toMatch(/already/)
    expect(renameFile).not.toHaveBeenCalled()
  })

  it('shows the server error', async () => {
    const err = Object.assign(new Error('409'), {
      response: { data: { message: 'A file named b.docx already exists here.' } },
    })
    const rename = () => Promise.reject(err)
    render(<RenameFileDialog fileId={7} fileName="ch01.docx" version={2} onClose={() => {}} onRenamed={() => {}} rename={rename} />)
    fireEvent.change(screen.getByLabelText('New file name'), { target: { value: 'b' } })
    fireEvent.click(screen.getByRole('button', { name: /Rename/ }))
    await new Promise(r => setTimeout(r, 30))
    expect(screen.getByRole('alert').textContent).toBe('A file named b.docx already exists here.')
  })
})
