import { useState } from 'react'
import { Modal } from '@/components/ui/Modal'
import { getApiErrorMessage } from '@/api/client'
import { projectTracksApi } from '@/api/projectTracks'
import { toast } from '@/store/useToastStore'
import { linkedChapter } from '@/utils/chapterTrack'

/** The client awarded the book: the trial becomes a production project (samples and their history stay). */
export function ConvertTrialDialog({
  open, onClose, projectId, projectCode, sampleLabels, onConverted,
}: {
  open: boolean
  onClose: () => void
  projectId: number
  projectCode: string
  sampleLabels: string[]
  onConverted: () => void
}) {
  const [busy, setBusy] = useState(false)
  const nums = [...new Set(sampleLabels.map(linkedChapter).filter((n): n is string => Boolean(n) && n !== 'Book'))].sort()

  async function convert() {
    setBusy(true)
    try {
      const r = await projectTracksApi.convertToProduction(projectId)
      toast.success(r.message)
      onConverted()
      onClose()
    } catch (e) {
      toast.error(getApiErrorMessage(e, 'Could not convert the trial.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal isOpen={open} onClose={() => { if (!busy) onClose() }} title="Convert to production" size="md"
      description={`${projectCode}: the client awarded the book.`}>
      <div className="space-y-3 text-sm">
        <ul className="list-disc pl-5 space-y-1 text-xs text-text">
          <li>The project becomes a production project and counts in production reports.</li>
          <li>Its plan and samples{nums.length ? <> (for chapters <b>{nums.join(', ')}</b>)</> : null} stay as they are.</li>
          <li>Next: send the live chapters on the Inputs page → MA team → chapter mapping → Planning, like any batch.</li>
        </ul>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy}
            className="px-3 py-1.5 rounded-lg border border-border text-xs font-medium hover:bg-surface">Cancel</button>
          <button type="button" onClick={convert} disabled={busy}
            className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-medium hover:bg-emerald-700 disabled:opacity-50">
            {busy ? 'Converting…' : 'Convert to production'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
