/**
 * HOLD a chapter (files missing) or the whole project (all 3 tracks) — PM and Admin only.
 * Holding never changes dates and freezes the chapter(s) for everyone except the PM and Admin.
 * Resuming happens on the Planning page: the PM sets the received date of the current stage, re-approves the
 * not-completed stages, and the hold is closed.
 */
import { useState } from 'react'
import { PauseCircle, PlayCircle } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { chaptersApi, type HoldInfo } from '@/api/chapters'
import { toast } from '@/store/useToastStore'
import { showPlanEmailDrafts } from '@/features/projects/usePlanEmailApproval'
import { useFirstName } from '@/stores/usersStore'

export function apiError(err: unknown, fallback: string): string {
  const d = (err as { response?: { data?: { detail?: unknown; message?: unknown } } })?.response?.data
  const detail = d?.detail as { message?: unknown } | string | undefined
  const msg = typeof detail === 'object' && detail ? detail.message : (detail ?? d?.message)
  return typeof msg === 'string' ? msg : fallback
}

export const todayIso = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export const fmtDay = (iso: string | null | undefined) =>
  iso ? new Date(iso.slice(0, 10) + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'

/** Slate "On hold · since 10 Dec · reason" chip. */
export function HoldChip({ hold, compact }: { hold: HoldInfo; compact?: boolean }) {
  const firstName = useFirstName()
  return (
    <span
      className="inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded-full border border-slate-300 bg-slate-100 text-slate-700 max-w-full"
      title={`On hold since ${fmtDay(hold.held_at)}${hold.held_by ? ` by ${firstName(hold.held_by)}` : ''}: ${hold.reason}`}
      data-testid="hold-chip"
    >
      <PauseCircle size={11} className="shrink-0" />
      <span className="truncate">On hold · since {fmtDay(hold.held_at)}{compact ? '' : ` · ${hold.reason}`}</span>
    </span>
  )
}

/** Banner for a project on hold (project page / Planning). */
export function ProjectHoldBanner({ hold, onResume, resumeLabel = 'Resume project…' }: {
  hold: HoldInfo; onResume?: () => void; resumeLabel?: string
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-300 border-l-4 border-l-slate-500 bg-slate-50 px-4 py-2.5" role="status" data-testid="project-hold-banner">
      <div className="text-sm text-slate-800">
        <b>Project on hold</b> since {fmtDay(hold.held_at)} · {hold.reason}
        <div className="text-xs text-slate-500">All chapters on Manuscript, Art and Design are frozen: no moves, assignments or file changes. Only the PM and Admin can open files and resume.</div>
      </div>
      {onResume && (
        <Button size="sm" leftIcon={<PlayCircle size={14} />} onClick={onResume}>{resumeLabel}</Button>
      )}
    </div>
  )
}

function ReasonField({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <label className="block text-xs font-semibold text-muted">
      {label}
      <textarea
        aria-label={label}
        rows={2}
        value={value}
        onChange={e => onChange(e.target.value)}
        className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-text focus:outline-none focus:ring-2 focus:ring-primary/30"
      />
    </label>
  )
}

export function HoldChaptersDialog({ projectId, chapters, onClose, onDone }: {
  projectId: number
  chapters: { id: number; label: string; stage?: string | null }[]
  onClose: () => void
  onDone: () => void
}) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const one = chapters.length === 1
  const submit = async () => {
    if (!reason.trim()) { setError('Enter what is missing.'); return }
    setBusy(true); setError('')
    try {
      const res = await chaptersApi.holdChapters(projectId, chapters.map(c => c.id), reason.trim())
      toast.success(`${one ? chapters[0].label : `${chapters.length} chapters`} on hold — frozen until resumed; dates unchanged.`)
      onDone()
      showPlanEmailDrafts(res)   // "Chapter On Hold" email: sent only if the PM approves it
    } catch (err) {
      setError(apiError(err, 'Could not put on hold — nothing was changed.'))
    } finally { setBusy(false) }
  }
  return (
    <Modal
      isOpen onClose={onClose} size="lg"
      title={one ? `Put ${chapters[0].label} on hold` : `Put ${chapters.length} chapters on hold`}
      description={one && chapters[0].stage ? `Stage now: ${chapters[0].stage}` : chapters.map(c => c.label).join(', ')}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="secondary" leftIcon={<PauseCircle size={14} />} isLoading={busy} onClick={submit}>Put on hold</Button>
        </div>
      }
    >
      <ReasonField label="What is missing? (required)" value={reason} onChange={setReason} />
      <p className="mt-2 text-xs text-muted">
        The chapter is frozen until it is resumed: no moves, assignments or file changes (the PM and Admin can still open its files).
        Its dates don&apos;t change, and other chapters are not affected. To resume, the PM sets the new received date on the Planning page.
      </p>
      {error && <p role="alert" className="mt-2 text-sm text-red-600">{error}</p>}
    </Modal>
  )
}

export function HoldProjectDialog({ projectId, code, onClose, onDone }: {
  projectId: number; code: string; onClose: () => void; onDone: () => void
}) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submit = async () => {
    if (!reason.trim()) { setError('Enter the reason.'); return }
    setBusy(true); setError('')
    try {
      const res = await chaptersApi.holdProject(projectId, reason.trim())
      toast.success(`${code} is on hold — all tracks frozen.`)
      onDone()
      showPlanEmailDrafts(res)   // "Project On Hold" email: sent only if the PM approves it
    } catch (err) {
      setError(apiError(err, 'Could not put the project on hold — nothing was changed.'))
    } finally { setBusy(false) }
  }
  return (
    <Modal
      isOpen onClose={onClose} size="lg"
      title={`Put project ${code} on hold`}
      description="All three tracks: Manuscript, Art and Design"
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="secondary" leftIcon={<PauseCircle size={14} />} isLoading={busy} onClick={submit}>Put project on hold</Button>
        </div>
      }
    >
      <ReasonField label="Reason (required)" value={reason} onChange={setReason} />
      <p className="mt-2 text-xs text-muted">
        Every chapter is frozen: no moves, assignments or file changes (the PM and Admin can still open files). Dates don&apos;t change.
        To resume, the PM sets the received date of the current stage on the Planning page and re-approves.
      </p>
      {error && <p role="alert" className="mt-2 text-sm text-red-600">{error}</p>}
    </Modal>
  )
}
