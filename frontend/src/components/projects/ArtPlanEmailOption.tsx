import { useState } from 'react'
import { X } from 'lucide-react'
import { stageDetailsApi, type PlanningEmailPreview } from '@/api/stageDetails'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Button } from '@/components/ui/Button'
import { Spinner } from '@/components/ui/Spinner'

interface ArtPlanEmailOptionProps {
  projectCode: string
  /** Art track workflow (optional; the server falls back to the project's Art workflow). */
  workflow?: string
  checked: boolean
  onChange: (checked: boolean) => void
  disabled?: boolean
  /** Art chapter numbers being uploaded, when known (passed to the preview). */
  chapters?: string[]
}

/**
 * Art upload: "Plan the Art schedule and email the team" tick box (sent as `send_email`)
 * plus a "Preview email" link that renders the "New Art batch" mail (kind=art_batch).
 */
export function ArtPlanEmailOption({ projectCode, workflow, checked, onChange, disabled, chapters }: ArtPlanEmailOptionProps) {
  const [preview, setPreview] = useState<PlanningEmailPreview | null>(null)
  const [loading, setLoading] = useState(false)

  async function openPreview() {
    if (!projectCode) return
    setLoading(true)
    try {
      const list = (chapters ?? []).map(c => c.trim()).filter(Boolean)
      const res = await stageDetailsApi.planningEmailPreview({
        project: projectCode,
        workflow: workflow || undefined,
        kind: 'art_batch',
        chapters: list.length > 0 ? list.join(',') : undefined,
      })
      setPreview(res)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not load email preview'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex items-start justify-between gap-2.5 p-3 rounded-lg bg-surface border border-border" data-testid="art-plan-email-option">
      <div className="flex items-start gap-2.5">
        <input
          id="art-plan-email-checkbox"
          type="checkbox"
          checked={checked}
          onChange={e => onChange(e.target.checked)}
          disabled={disabled}
          className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-primary/40 cursor-pointer"
        />
        <label htmlFor="art-plan-email-checkbox" className="text-xs cursor-pointer select-none">
          <span className="font-semibold text-text block">Plan the Art schedule and email the team</span>
          <span className="text-[11px] text-muted block mt-0.5">
            Builds the Art schedule for the new Art chapters and drafts the "New Art batch" email to the Art workflow stage owners. You approve the draft before it is sent.
          </span>
        </label>
      </div>
      <button
        type="button"
        onClick={openPreview}
        disabled={loading || !projectCode}
        className="shrink-0 text-xs font-semibold text-primary hover:underline disabled:opacity-50 inline-flex items-center gap-1"
      >
        {loading && <Spinner size="sm" />}
        Preview email
      </button>

      {preview && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm" role="dialog" aria-label="Art batch email preview">
          <div className="bg-card border border-border rounded-xl shadow-2xl max-w-3xl w-full p-6 space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <h3 className="text-base font-semibold text-text">New Art batch email preview</h3>
              <button
                type="button"
                onClick={() => setPreview(null)}
                aria-label="Close preview"
                className="text-muted hover:text-text p-1.5 rounded-lg hover:bg-surface transition-colors"
              >
                <X size={18} />
              </button>
            </div>
            <div className="space-y-1 text-xs">
              <div><span className="font-semibold text-muted">To:</span> <span className="text-text">{preview.to.join(', ') || '—'}</span></div>
              <div><span className="font-semibold text-muted">Cc:</span> <span className="text-text">{preview.cc.join(', ') || '—'}</span></div>
              <div><span className="font-semibold text-muted">Subject:</span> <span className="text-text">{preview.subject}</span></div>
            </div>
            <iframe
              title="Art batch email preview"
              srcDoc={preview.html_body}
              sandbox=""
              className="w-full h-[480px] rounded-lg border border-border bg-background"
            />
            <div className="flex justify-end pt-2 border-t border-border">
              <Button size="sm" variant="outline" onClick={() => setPreview(null)}>Close</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * Toast text for the Art plan result, e.g. "Art schedule created for 3 chapters".
 * Email status comes from the approval popup (drafts are never sent automatically).
 * Returns null when the server did not report plan fields (older backend).
 */
export function artPlanToastMessage(
  createdCount: number,
  result: { plan_rows_created?: number },
): { message: string; variant: 'success' | 'info' } | null {
  if (typeof result.plan_rows_created !== 'number') return null
  if (result.plan_rows_created <= 0) {
    if (createdCount <= 0) return null
    return { message: 'No Art schedule created', variant: 'info' }
  }
  const n = createdCount > 0 ? createdCount : result.plan_rows_created
  return {
    message: `Art schedule created for ${n} chapter${n === 1 ? '' : 's'}`,
    variant: 'success',
  }
}
