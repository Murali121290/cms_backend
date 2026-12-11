import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import { renameFile, type FileRenameResponse } from '@/api/files'
import { apiError } from '@/components/hold/HoldDialogs'

const BAD_CHARS = /[\\/:*?"<>|]/

export function splitName(name: string): { base: string; ext: string } {
  const i = name.lastIndexOf('.')
  return i > 0 ? { base: name.slice(0, i), ext: name.slice(i) } : { base: name, ext: '' }
}

/** Validation the server also does; returns an error message or null. */
export function renameProblem(current: string, base: string): string | null {
  const b = base.trim()
  if (!b || b === '.' || b === '..' || BAD_CHARS.test(b)) return 'Enter a valid name (no \\ / : * ? " < > |).'
  if (b + splitName(current).ext === current) return "That is already the file's name."
  return null
}

interface Props {
  fileId: number
  fileName: string
  version?: number
  onClose: () => void
  onRenamed: (res: FileRenameResponse) => void
  /** Defaults to the API call; tests pass their own. */
  rename?: (fileId: number, newName: string) => Promise<FileRenameResponse>
}

/** Rename a file: only the base name changes, the extension stays, and the history continues (vN → vN+1). */
export function RenameFileDialog({ fileId, fileName, version, onClose, onRenamed, rename = renameFile }: Props) {
  const { base, ext } = splitName(fileName)
  const [value, setValue] = useState(base)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const current = version ?? 1

  async function submit() {
    const problem = renameProblem(fileName, value)
    if (problem) { setError(problem); return }
    setBusy(true)
    setError(null)
    try {
      onRenamed(await rename(fileId, value.trim()))
    } catch (err) {
      setError(apiError(err, 'Could not rename the file.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" onClick={() => !busy && onClose()}>
      <div className="bg-card border border-border rounded-xl shadow-xl p-6 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}
           role="dialog" aria-label="Rename file">
        <p className="font-semibold text-text text-sm">Rename file</p>
        <p className="text-xs text-muted mt-1">
          The version history stays with the file: the current file is kept as v{current} under its old name and the
          renamed file becomes v{current + 1}.
        </p>
        <div className="flex items-center gap-1 mt-3">
          <input
            autoFocus
            aria-label="New file name"
            className="flex-1 border border-border rounded-lg px-2 py-1.5 text-sm bg-surface"
            value={value}
            disabled={busy}
            onChange={e => { setValue(e.target.value); setError(null) }}
            onKeyDown={e => { if (e.key === 'Enter') void submit(); if (e.key === 'Escape' && !busy) onClose() }}
          />
          {ext && <span className="text-sm text-muted font-mono">{ext}</span>}
        </div>
        <p className="text-[11px] text-muted mt-1">
          The extension can't be changed. Upload with the new name to add the next version; a file uploaded under the
          old name starts a new file.
        </p>
        <p className="text-xs text-red-600 min-h-[16px] mt-1" role="alert">{error}</p>
        <div className="flex justify-end gap-2 mt-2">
          <button type="button" disabled={busy} onClick={onClose}
                  className="px-4 py-1.5 text-sm rounded-lg border border-border text-muted hover:text-text hover:border-text/20 transition-colors disabled:opacity-50">
            Cancel
          </button>
          <button type="button" disabled={busy} onClick={() => void submit()}
                  className="px-4 py-1.5 text-sm rounded-lg bg-blue-600 text-white hover:bg-blue-700 transition-colors disabled:opacity-50 flex items-center gap-1.5">
            {busy && <Loader2 size={13} className="animate-spin" />} Rename
          </button>
        </div>
      </div>
    </div>
  )
}
