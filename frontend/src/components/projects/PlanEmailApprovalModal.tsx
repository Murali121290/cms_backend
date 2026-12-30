import { useEffect, useState } from 'react'
import { Mail } from 'lucide-react'
import { stageDetailsApi, isHoldEmailKind, type PlanEmailDraft, type PlanEmailKind, type PlanEmailLayout } from '@/api/stageDetails'
import { chaptersApi } from '@/api/chapters'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Spinner } from '@/components/ui/Spinner'
import { usePlanEmailDraftsStore } from '@/features/projects/usePlanEmailApproval'

export const PLAN_EMAIL_KIND_LABELS: Record<PlanEmailKind, string> = {
  launch: 'Project launch',
  chapter_batch: 'New chapter batch',
  art_batch: 'New Art batch',
  plan_updated: 'Plan updated',
  track_planned: 'Track planned',
  chapter_hold: 'Chapter on hold',
  chapter_resumed: 'Chapter resumed',
  project_hold: 'Project on hold',
  project_resumed: 'Project resumed',
}

const splitEmails = (s: string) => s.split(/[,;]/).map(x => x.trim()).filter(Boolean)

/** Last schedule layout chosen in the popup (this browser). */
export const PLAN_EMAIL_LAYOUT_KEY = 'planEmail.layout'
function readLayout(): PlanEmailLayout {
  try {
    return localStorage.getItem(PLAN_EMAIL_LAYOUT_KEY) === 'groups_only' ? 'groups_only' : 'grouped'
  } catch {
    return 'grouped'
  }
}
const LAYOUT_OPTIONS: { value: PlanEmailLayout; label: string }[] = [
  { value: 'grouped', label: 'Groups → stages' },
  { value: 'groups_only', label: 'Groups only' },
]

interface PlanEmailApprovalModalProps {
  drafts: PlanEmailDraft[]
  /** Called once every draft has been approved or skipped. */
  onFinished: () => void
}

/** Shows plan email drafts one at a time; each is sent only on "Approve & send". */
export function PlanEmailApprovalModal({ drafts, onFinished }: PlanEmailApprovalModalProps) {
  const [index, setIndex] = useState(0)
  const [sending, setSending] = useState(false)
  // Hold / resume emails: To, CC and subject can be changed before sending.
  const [edit, setEdit] = useState<{ to: string; cc: string; subject: string } | null>(null)
  const [layout, setLayout] = useState<PlanEmailLayout>(readLayout)
  const current = drafts[index]
  useEffect(() => {
    setEdit(current && isHoldEmailKind(current.kind)
      ? { to: current.to.join(', '), cc: current.cc.join(', '), subject: current.subject }
      : null)
  }, [current])

  if (drafts.length === 0 || index >= drafts.length) return null
  const draft = drafts[index]
  const label = PLAN_EMAIL_KIND_LABELS[draft.kind] ?? 'Plan email'
  const isHold = isHoldEmailKind(draft.kind)
  // The layout choice is offered only when the plan has stage groups (and the server built the short version).
  const canPickLayout = !isHold && !!draft.has_groups && !!draft.html_groups_only
  const shownHtml = canPickLayout && layout === 'groups_only' ? draft.html_groups_only! : draft.html

  function chooseLayout(next: PlanEmailLayout) {
    setLayout(next)
    try { localStorage.setItem(PLAN_EMAIL_LAYOUT_KEY, next) } catch { /* private mode */ }
  }

  function next() {
    if (index + 1 >= drafts.length) {
      setIndex(0)
      onFinished()
    } else {
      setIndex(index + 1)
    }
  }

  async function approve() {
    setSending(true)
    try {
      if (isHold) {
        if (!draft.project_id || !draft.hold_ids?.length) throw new Error('This email draft is incomplete.')
        await chaptersApi.sendHoldEmail(draft.project_id, {
          kind: draft.kind,
          hold_ids: draft.hold_ids,
          subject: edit?.subject,
          to: edit ? splitEmails(edit.to) : undefined,
          cc: edit ? splitEmails(edit.cc) : undefined,
        })
        toast.success('Email sent')
        next()
        return
      }
      await stageDetailsApi.sendPlanEmail({
        project_code: draft.project_code,
        kind: draft.kind,
        chapters: draft.chapters ?? [],
        reason: draft.reason ?? null,
        ...(draft.stage_edit ? { stage_edit: true } : {}),
        ...(draft.track ? { track: draft.track } : {}),
        ...(canPickLayout ? { layout } : {}),
      })
      toast.success('Email sent')
      next()
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Email not sent — sending failed'))
    } finally {
      setSending(false)
    }
  }

  function skip() {
    toast.info('Email not sent')
    next()
  }

  return (
    <div
      className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label={`${label} email`}
      data-testid="plan-email-approval-modal"
    >
      <div className="bg-card border border-border rounded-xl shadow-2xl max-w-3xl w-full p-6 space-y-4">
        <div className="flex items-center justify-between pb-3 border-b border-border">
          <h3 className="text-base font-semibold text-text flex items-center gap-2">
            <Mail size={18} className="text-primary" />
            {label}
          </h3>
          {drafts.length > 1 && (
            <span className="text-xs font-semibold text-muted" data-testid="plan-email-step">
              Email {index + 1} of {drafts.length}
            </span>
          )}
        </div>
        <p className="text-[11px] text-muted">
          This email has not been sent. Check the draft and click "Approve &amp; send" to send it.
        </p>
        {isHold && edit ? (
          <div className="space-y-1.5 text-xs" data-testid="hold-email-fields">
            {(['to', 'cc', 'subject'] as const).map(f => (
              <label key={f} className="grid grid-cols-[60px_1fr] items-center gap-2">
                <span className="font-semibold text-muted">{f === 'to' ? 'To:' : f === 'cc' ? 'Cc:' : 'Subject:'}</span>
                <input
                  aria-label={f === 'to' ? 'To' : f === 'cc' ? 'Cc' : 'Subject'}
                  value={edit[f]}
                  onChange={e => setEdit({ ...edit, [f]: e.target.value })}
                  className="w-full rounded-md border border-border bg-background px-2 py-1 text-xs text-text"
                />
              </label>
            ))}
          </div>
        ) : (
        <div className="space-y-1 text-xs">
          <div><span className="font-semibold text-muted">To:</span> <span className="text-text">{draft.to.join(', ') || '—'}</span></div>
          <div><span className="font-semibold text-muted">Cc:</span> <span className="text-text">{draft.cc.join(', ') || '—'}</span></div>
          <div><span className="font-semibold text-muted">Subject:</span> <span className="text-text">{draft.subject}</span></div>
        </div>
        )}
        {canPickLayout && (
          <div
            className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface px-3 py-2"
            data-testid="plan-email-layout"
          >
            <span className="text-xs font-semibold text-muted">Schedule layout</span>
            <div role="radiogroup" aria-label="Schedule layout" className="inline-flex overflow-hidden rounded-md border border-border">
              {LAYOUT_OPTIONS.map(o => (
                <button
                  key={o.value}
                  type="button"
                  role="radio"
                  aria-checked={layout === o.value}
                  onClick={() => chooseLayout(o.value)}
                  className={`px-3 py-1 text-xs font-medium transition-colors ${
                    layout === o.value ? 'bg-primary text-white' : 'bg-background text-text hover:bg-surface'
                  }`}
                >
                  {o.label}
                </button>
              ))}
            </div>
            <span className="text-[11px] text-muted">
              {layout === 'grouped' ? 'Each stage group with its stages listed under it' : 'Stage group rows only — shorter email'}
            </span>
          </div>
        )}
        <iframe
          title={`${label} email draft`}
          srcDoc={shownHtml}
          sandbox=""
          className="w-full h-[440px] rounded-lg border border-border bg-background"
        />
        <div className="flex justify-end gap-3 pt-2 border-t border-border">
          <button
            type="button"
            onClick={skip}
            disabled={sending}
            className="px-4 py-2 text-sm font-medium text-text bg-background border border-border rounded-lg hover:bg-surface transition-colors disabled:opacity-50"
          >
            Don't send
          </button>
          <button
            type="button"
            onClick={approve}
            disabled={sending}
            className="px-4 py-2 text-sm font-medium text-white bg-primary rounded-lg hover:bg-primary/90 transition-colors disabled:opacity-50 inline-flex items-center gap-2"
          >
            {sending && <Spinner size="sm" />}
            Approve &amp; send
          </button>
        </div>
      </div>
    </div>
  )
}

/** Mounted once (App): takes queued drafts from the store and shows them for approval. */
export function PlanEmailApprovalHost() {
  const queued = usePlanEmailDraftsStore(s => s.drafts)
  const [batch, setBatch] = useState<PlanEmailDraft[]>([])

  useEffect(() => {
    if (batch.length === 0 && queued.length > 0) {
      setBatch(queued)
      usePlanEmailDraftsStore.getState().clear()
    }
  }, [batch.length, queued])

  if (batch.length === 0) return null
  return <PlanEmailApprovalModal key={batch.map(d => `${d.kind}:${d.chapters?.join(',')}`).join('|')} drafts={batch} onFinished={() => setBatch([])} />
}
