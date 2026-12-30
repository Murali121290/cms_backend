import { useEffect, useMemo, useState } from 'react'
import { Plus, X } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { getApiErrorMessage } from '@/api/client'
import { projectTracksApi, type StageEditRequest, type StageEditResult } from '@/api/projectTracks'
import { toast } from '@/store/useToastStore'
import { formatDmy } from './format'
import { showPlanEmailDrafts } from '@/features/projects/usePlanEmailApproval'
import { nextRound, parseRound, roundBase } from '@/utils/stageRounds'

type Track = 'manuscript' | 'art' | 'design' | 'cover' | 'sample'
const TRACK_LABEL: Record<Track, string> = { manuscript: 'Manuscripts', art: 'Art Tracks', design: 'Design', cover: 'Cover', sample: 'Samples' }

/**
 * Add or remove a stage after the plan is approved. The project gets its own copy of the workflow; only the
 * chapters the change applies to move to it (a chapter already past the point keeps its workflow), so completed
 * work is never touched. The preview shows who is affected and how the dates move before anything is saved.
 */
export function EditStagesDialog({
  open, onClose, projectId, track, stages, allStageNames, stageScopeLabel, chapters, initialChapters, onDone,
}: {
  open: boolean
  onClose: () => void
  projectId: number
  track: Track
  /** The track's current stages, in order. */
  stages: string[]
  /** Stages that can be added: those in this client's workflows (or every stage when the client has none mapped). */
  allStageNames: string[]
  /** e.g. "Springer's workflows" — shown under the picker */
  stageScopeLabel?: string
  /** Chapters of this track (labels), for "chosen chapters". */
  chapters: string[]
  /** Open on these chapters (e.g. one sample). */
  initialChapters?: string[]
  onDone: () => void
}) {
  const [action, setAction] = useState<'add' | 'remove'>('add')
  const [stage, setStage] = useState('')
  const [after, setAfter] = useState('')
  const [scope, setScope] = useState<'track' | 'chapters'>('track')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [keepDates, setKeepDates] = useState(false)
  const [reopen, setReopen] = useState(false)
  const [reason, setReason] = useState('')
  const [preview, setPreview] = useState<StageEditResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [stageQuery, setStageQuery] = useState('')

  useEffect(() => {
    if (!open) return
    setAction('add'); setStage(''); setAfter(stages[stages.length > 1 ? stages.length - 2 : 0] ?? '')
    setScope(initialChapters?.length ? 'chapters' : 'track')
    setPicked(new Set(initialChapters ?? []))
    setKeepDates(false); setReopen(false); setReason(''); setPreview(null); setStageQuery('')
  }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  // rounds are added with ↻ Repeat, not picked from the list
  const addable = useMemo(() => allStageNames.filter(s => !stages.includes(s) && !parseRound(s)).sort((a, b) => a.localeCompare(b)), [allStageNames, stages])
  const repeating = action === 'add' && Boolean(parseRound(stage)) && !stages.includes(stage)
  const filteredAddable = useMemo(() => {
    const words = stageQuery.trim().toLowerCase().split(/\s+/).filter(Boolean)
    return words.length ? addable.filter(s => words.every(w => s.toLowerCase().includes(w))) : addable
  }, [addable, stageQuery])

  // Adding after the last stage can reopen chapters that already finished the track.
  const afterLast = action === 'add' && Boolean(after) && after === stages[stages.length - 1]
  const request: StageEditRequest = {
    action, stage, after: action === 'add' ? after : null, keep_dates: keepDates,
    ...(afterLast && reopen ? { reopen_completed: true } : {}),
    ...(scope === 'track' ? { track } : { chapters: [...picked] }),
  }
  const ready = Boolean(stage) && (action === 'remove' || Boolean(after)) && (scope === 'track' || picked.size > 0)

  // any change to the request invalidates the preview
  useEffect(() => { setPreview(null) }, [action, stage, after, scope, picked, keepDates, reopen])

  async function runPreview() {
    setBusy(true)
    try {
      setPreview(await projectTracksApi.previewStageEdit(projectId, request))
    } catch (e) {
      toast.error(getApiErrorMessage(e, 'Could not preview the change.'))
    } finally {
      setBusy(false)
    }
  }

  async function save() {
    setBusy(true)
    try {
      const r = await projectTracksApi.applyStageEdit(projectId, { ...request, reason: reason.trim() })
      toast.success(r.message || 'Stages changed')
      // "Schedule revised" mail to every stage owner — approve & send in the usual popup
      showPlanEmailDrafts(r.email_drafts)
      onDone()
      onClose()
    } catch (e) {
      toast.error(getApiErrorMessage(e, 'Could not change the stages.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal isOpen={open} onClose={() => { if (!busy) onClose() }} size="xl" title={`Edit stages · ${TRACK_LABEL[track]}`}
      description="Add or remove a stage after the plan is approved. Completed and in-progress stages are never changed; chapters already past the point keep their workflow.">
      <div className="space-y-4 text-sm">
        {/* pipeline: ✕ removes a stage, ＋ adds one after it */}
        <div className="flex flex-wrap items-center gap-1" data-testid="edit-stages-pipeline">
          {stages.map(s => (
            <span key={s} className="inline-flex items-center gap-1">
              <span className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs ${action === 'remove' && stage === s ? 'border-red-300 bg-red-50 text-red-700 line-through' : 'border-border bg-card'}`}>
                {s}
                <button type="button" aria-label={`Repeat ${s}`} title={`Repeat ${s} — adds ${nextRound(s, stages)} (same owner & TAT)`}
                  onClick={() => { setAction('add'); setStage(nextRound(s, stages)); if (!after) setAfter(stages[stages.length - 1] ?? s) }}
                  className="text-muted hover:text-violet-700">↻</button>
                <button type="button" aria-label={`Remove ${s}`} title={`Remove ${s}`}
                  onClick={() => { setAction('remove'); setStage(s) }}
                  className="text-muted hover:text-red-600"><X size={12} /></button>
              </span>
              <button type="button" aria-label={`Add a stage after ${s}`} title={`Add a stage after ${s}`}
                onClick={() => { setAction('add'); setAfter(s); if (stages.includes(stage)) setStage('') }}
                className={`rounded-full border px-1 py-0.5 ${action === 'add' && after === s ? 'border-emerald-400 bg-emerald-50 text-emerald-700' : 'border-dashed border-border text-muted hover:text-primary'}`}>
                <Plus size={11} />
              </button>
            </span>
          ))}
        </div>

        {repeating && (
          <p className="rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-xs text-violet-800" data-testid="repeat-note">
            ↻ Repeat <b>{roundBase(stage)}</b>: adds <b>{stage}</b> after <b>{after || '…'}</b>, with the same owner and TAT.
            Only this project changes; the completed round keeps its dates and history.
          </p>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block">
            <span className="block text-xs font-semibold text-muted mb-1">Change</span>
            <select aria-label="Change" value={action} onChange={e => { setAction(e.target.value as 'add' | 'remove'); setStage('') }}
              className="w-full rounded-lg border border-border px-3 py-2 bg-card">
              <option value="add">Add a stage</option>
              <option value="remove">Remove a stage</option>
            </select>
          </label>
          {action === 'add' ? (
            <>
              <div className="block sm:row-span-2">
                <span className="block text-xs font-semibold text-muted mb-1">New stage</span>
                <input
                  aria-label="Find a stage"
                  value={stageQuery}
                  onChange={e => setStageQuery(e.target.value)}
                  placeholder="Type to filter…"
                  className="w-full rounded-lg border border-border px-3 py-2 bg-card"
                />
                <div role="listbox" aria-label="New stage" className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-border bg-card">
                  {filteredAddable.map(s => (
                    <button
                      key={s}
                      type="button"
                      role="option"
                      aria-selected={stage === s}
                      onClick={() => setStage(s)}
                      className={`block w-full text-left px-3 py-1.5 text-xs ${stage === s ? 'bg-primary text-white' : 'hover:bg-surface'}`}
                    >
                      {s}
                    </button>
                  ))}
                  {filteredAddable.length === 0 && (
                    <p className="px-3 py-2 text-xs text-muted">{addable.length ? 'No stage matches.' : 'No other stage in this client\'s workflows.'}</p>
                  )}
                </div>
                <p className="mt-1 text-[11px] text-muted">
                  {stage ? <>Selected: <b className="text-text">{stage}</b> · </> : null}
                  {filteredAddable.length} of {addable.length} stages{stageScopeLabel ? ` from ${stageScopeLabel}` : ''}
                </p>
              </div>
              <label className="block">
                <span className="block text-xs font-semibold text-muted mb-1">Comes after</span>
                <select aria-label="Comes after" value={after} onChange={e => setAfter(e.target.value)}
                  className="w-full rounded-lg border border-border px-3 py-2 bg-card">
                  {stages.map(s => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            </>
          ) : (
            <label className="block">
              <span className="block text-xs font-semibold text-muted mb-1">Stage to remove</span>
              <select aria-label="Stage to remove" value={stage} onChange={e => setStage(e.target.value)}
                className="w-full rounded-lg border border-border px-3 py-2 bg-card">
                <option value="">Choose…</option>
                {stages.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            </label>
          )}
        </div>

        <div className="space-y-1">
          <span className="block text-xs font-semibold text-muted">Apply to</span>
          <label className="mr-4 inline-flex items-center gap-1.5 text-xs">
            <input type="radio" checked={scope === 'track'} onChange={() => setScope('track')} /> All {TRACK_LABEL[track].toLowerCase()} that haven't passed this point
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs">
            <input type="radio" checked={scope === 'chapters'} onChange={() => setScope('chapters')} /> Chosen chapters
          </label>
          {scope === 'chapters' && (
            <div className="flex flex-wrap gap-2 pt-1">
              {chapters.map(c => (
                <label key={c} className="inline-flex items-center gap-1 text-xs rounded border border-border px-2 py-0.5">
                  <input type="checkbox" checked={picked.has(c)} onChange={e => {
                    const next = new Set(picked)
                    if (e.target.checked) next.add(c); else next.delete(c)
                    setPicked(next)
                  }} /> {c}
                </label>
              ))}
            </div>
          )}
        </div>

        <label className="inline-flex items-center gap-1.5 text-xs">
          <input type="checkbox" checked={keepDates} onChange={e => setKeepDates(e.target.checked)} />
          Keep the current planned dates (don't move later stages)
        </label>

        {afterLast && (
          <label className="flex items-start gap-1.5 text-xs rounded-lg border border-amber-200 bg-amber-50/60 px-2.5 py-2">
            <input type="checkbox" className="mt-0.5" checked={reopen} onChange={e => setReopen(e.target.checked)} />
            <span>
              <b>Reopen completed chapters</b> — chapters that already finished {after} move on to the new stage,
              starting today. Their finished stages and history stay as they are.
            </span>
          </label>
        )}

        {preview && (
          <div className="rounded-lg border border-border" data-testid="stage-edit-preview">
            <table className="w-full text-xs">
              <thead className="bg-surface text-muted">
                <tr><th className="text-left px-2 py-1">Chapter</th><th className="text-left px-2 py-1">Now in</th>
                  <th className="text-left px-2 py-1">Finish</th><th className="text-left px-2 py-1">Shift</th></tr>
              </thead>
              <tbody>
                {preview.affected.map(a => (
                  <tr key={a.chapter} className="border-t border-border">
                    <td className="px-2 py-1 font-medium">{a.chapter}</td>
                    <td className="px-2 py-1">{a.current_stage || '—'}{a.reopened && <span className="ml-1 rounded bg-amber-100 px-1 text-[10px] text-amber-800">reopened</span>}</td>
                    <td className="px-2 py-1">{formatDmy(a.finish_old)} → {formatDmy(a.finish_new)}</td>
                    <td className={`px-2 py-1 ${a.shift_days && a.shift_days > 0 ? 'text-red-600' : a.shift_days && a.shift_days < 0 ? 'text-emerald-700' : 'text-muted'}`}>
                      {a.shift_days == null ? '—' : a.shift_days === 0 ? 'no change' : `${a.shift_days > 0 ? '+' : ''}${a.shift_days} day${Math.abs(a.shift_days) === 1 ? '' : 's'}`}
                    </td>
                  </tr>
                ))}
                {preview.affected.length === 0 && (
                  <tr><td colSpan={4} className="px-2 py-2 text-amber-700">No chapter can take this change.</td></tr>
                )}
              </tbody>
            </table>
            {preview.not_affected.length > 0 && (
              <div className="border-t border-border px-2 py-1.5 text-[11px] text-muted">
                Not affected: {preview.not_affected.map(n => `${n.chapter} (${n.reason})`).join(' · ')}
              </div>
            )}
          </div>
        )}

        <label className="block">
          <span className="block text-xs font-semibold text-muted mb-1">Reason (kept in the project history)</span>
          <textarea aria-label="Reason" value={reason} onChange={e => setReason(e.target.value)} rows={2}
            className="w-full rounded-lg border border-border px-3 py-2 bg-card" placeholder="e.g. Client asked for a fact check" />
        </label>

        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy}
            className="px-3 py-1.5 rounded-lg border border-border text-xs font-medium hover:bg-surface">Cancel</button>
          <button type="button" onClick={runPreview} disabled={busy || !ready}
            className="px-3 py-1.5 rounded-lg border border-primary text-primary text-xs font-medium hover:bg-primary/5 disabled:opacity-50">
            Preview
          </button>
          <button type="button" onClick={save}
            disabled={busy || !preview || preview.affected.length === 0 || !reason.trim()}
            title={!preview ? 'Preview first' : !reason.trim() ? 'Give a reason' : undefined}
            className="px-3 py-1.5 rounded-lg bg-primary text-white text-xs font-medium hover:bg-primary/90 disabled:opacity-50">
            {busy ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
