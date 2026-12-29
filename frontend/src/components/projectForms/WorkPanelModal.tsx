import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { getApiErrorMessage } from '@/api/client'
import { projectFormsApi, type Instruction, type ProjectQuery } from '@/api/projectForms'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { toast } from '@/store/useToastStore'
import { useRBAC } from '@/hooks/useRBAC'
import { ALL_STAGES, QUERY_STATUS_LABEL } from '@/utils/formStages'

interface Props {
  open: boolean
  onClose: () => void
  /** Project id or code. */
  project: string | number
  chapter: string
  /** The Stage Management stage the chapter is in (mapped to its form stage by the server). */
  stageName: string
  /** Move flow: show "Continue" (to the mail draft) instead of "Continue working"; enabled once the gate is clear. */
  onContinue?: () => void
  continueLabel?: string
  /** Does the server require the viewer's acknowledgement for this move? (default true) */
  requireAck?: boolean
  /** Stage the chapter moves to next: a new query defaults to that team. */
  nextStage?: string | null
  /** Label of the plain close button (default "Continue working"). */
  closeLabel?: string
}

export const QUERY_TONE: Record<string, string> = {
  Open: 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200',
  Answered: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200',
  WithPM: 'bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-200',
  Sent: 'bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-200',
  Resolved: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200',
}

export function QueryStatusPill({ status }: { status: string }) {
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${QUERY_TONE[status] ?? ''}`}>{QUERY_STATUS_LABEL[status] ?? status}</span>
}

function InstructionCard({ i }: { i: Instruction }) {
  const fresh = !i.acked
  return (
    <div className={`rounded-lg border border-border border-l-4 ${i.priority === 'High' ? 'border-l-red-500' : 'border-l-sky-500'} p-3 text-sm`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex flex-wrap items-center gap-1">
          <span className="rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold">{i.source}</span>
          {i.priority === 'High' && <span className="rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-700">High</span>}
          {fresh && i.flag && <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold text-white ${i.flag === 'NEW' ? 'bg-red-600' : 'bg-amber-600'}`}>{i.flag}</span>}
        </span>
        <span className="text-xs text-muted">v{i.version}{i.reference ? ` · ${i.reference}` : ''}</span>
      </div>
      <p className="mt-1 whitespace-pre-wrap">{i.text}</p>
      <div className="mt-1 text-xs text-muted">
        {i.created_by}{i.chapters ? ` · only chapters ${i.chapters.join(', ')}` : ''}
        {i.has_attachment && <> · <a className="text-primary underline" href={projectFormsApi.instructionAttachmentUrl(i.id)} target="_blank" rel="noreferrer">📎 {i.attachment_name}</a></>}
      </div>
    </div>
  )
}

function IncomingQuery({ q, onDone, here }: { q: ProjectQuery; onDone: () => void; here?: string }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const open = q.status === 'Open'
  const act = async (kind: 'respond' | 'escalate') => {
    if (kind === 'respond' && !text.trim()) { toast.error('Type a response first'); return }
    setBusy(true)
    try {
      if (kind === 'respond') await projectFormsApi.respond(q.id, text)
      else await projectFormsApi.escalate(q.id, text)
      toast.success(kind === 'respond' ? `${q.q_label} answered` : `${q.q_label} raised to the PM`)
      onDone()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not save')) } finally { setBusy(false) }
  }
  return (
    <div className={`rounded-lg border border-border border-l-4 p-3 text-sm ${open ? 'border-l-amber-500' : q.status === 'WithPM' ? 'border-l-violet-500' : 'border-l-emerald-500'}`}>
      <div className="flex items-center justify-between gap-2"><b>{q.q_label} · from {q.from_label ?? q.from_stage}</b><QueryStatusPill status={q.status} /></div>
      <div className="text-xs text-muted">{q.raised_by} · {q.location || '—'}{here && q.label !== here && <> · <b className="text-text">raised on {q.label.replace(/^.*? - /, '')}</b></>}</div>
      <p className="mt-1 whitespace-pre-wrap">{q.text}</p>
      {open ? (
        <>
          <textarea className="mt-2 w-full rounded-md border border-border bg-card p-2 text-sm" rows={2} value={text}
            onChange={e => setText(e.target.value)} placeholder="Your response (what you did / the answer)" aria-label={`Response to ${q.q_label}`} />
          <div className="mt-1 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => act('respond')} disabled={busy}>✓ Respond</Button>
            <Button size="sm" variant="outline" onClick={() => act('escalate')} disabled={busy}>⇢ Raise to PM (customer must answer)</Button>
          </div>
        </>
      ) : (q.stage_response || q.customer_response) && (
        <div className="mt-1 text-xs text-muted">↳ {q.customer_response ? `Customer: ${q.customer_response}` : `${q.responded_by}: ${q.stage_response}`}</div>
      )}
    </div>
  )
}

/** Opens when an employee starts work: ① acknowledge the instructions, ② answer / raise queries. */
export function WorkPanelModal({ open, onClose, project, chapter, stageName, onContinue, continueLabel, requireAck = true, closeLabel, nextStage }: Props) {
  const qc = useQueryClient()
  const key = ['work-panel', String(project), chapter, stageName, nextStage ?? '']
  const { data, refetch, isLoading } = useQuery({
    queryKey: key, enabled: open,
    queryFn: () => projectFormsApi.workPanel(project, chapter, stageName, nextStage),
  })
  const [step, setStep] = useState<'I' | 'Q'>('I')
  const [ticked, setTicked] = useState(false)
  const [newQ, setNewQ] = useState({ to: '', location: '', text: '' })
  const pendingAcks = requireAck ? data?.gate.pending_acks ?? 0 : 0
  const unread = data?.gate.pending_acks ?? 0
  const openQs = data?.gate.open_queries ?? 0

  useEffect(() => {
    if (!data) return
    // Moving with everything read: open on the queries (answer them, or raise one to the next team)
    setStep(!data.instructions.length || (onContinue && !data.gate.pending_acks) ? 'Q' : 'I')
    const next = data.next_form_stage && data.allowed_to.includes(data.next_form_stage) ? data.next_form_stage : null
    setNewQ(n => ({ ...n, to: next ?? (n.to && data.allowed_to.includes(n.to) ? n.to : (data.allowed_to[0] ?? '')) }))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.chapter, data?.stage_name])

  const refresh = async () => {
    await refetch()
    void qc.invalidateQueries({ queryKey: ['work-gate-mine'] })
    void qc.invalidateQueries({ queryKey: ['project-queries'] })
  }

  const ack = async () => {
    try {
      await projectFormsApi.acknowledge(project, chapter, stageName)
      toast.success('Instructions acknowledged')
      setTicked(false)
      await refresh()
      setStep('Q')
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not acknowledge')) }
  }

  const raise = async () => {
    if (!data?.form_stage) return
    if (!newQ.text.trim()) { toast.error('Type the query'); return }
    try {
      await projectFormsApi.raiseQuery(project, { chapter, from_stage: data.form_stage, to_stage: newQ.to, text: newQ.text, location: newQ.location })
      toast.success(`Query sent to ${newQ.to}`)
      setNewQ(n => ({ ...n, text: '', location: '' }))
      await refresh()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not raise the query')) }
  }

  const { viewer } = useRBAC()
  const removeOwn = async (q: ProjectQuery) => {
    if (!window.confirm(`Remove ${q.q_label}?`)) return
    try { await projectFormsApi.deleteQuery(q.id); toast.success(`${q.q_label} removed`); await refresh() }
    catch (e) { toast.error(getApiErrorMessage(e, 'Could not remove')) }
  }

  // "Track › Group" of the project's stage groups (server labels; the old fixed names show as they are)
  const lab = (k?: string | null) => (k ? data?.groups?.find(g => g.key === k)?.label ?? k : '')
  // the server sends only the instructions for All stages + this form stage (an unconverted old name counts too)
  const groups = data ? [ALL_STAGES, data.form_stage].filter(Boolean).map(s => ({
    s: s as string, label: s === ALL_STAGES ? ALL_STAGES : lab(s),
    rows: data.instructions.filter(i => (s === ALL_STAGES) === (i.form_stage === ALL_STAGES)),
  })) : []

  return (
    <Modal isOpen={open} onClose={onClose} size="2xl"
      title={data ? `${data.label} · ${data.stage_name}` : 'Instructions & queries'}
      description={data ? (data.form_stage ? `Form stage: ${data.form_stage_label ?? lab(data.form_stage)}. Read and acknowledge the instructions first, then deal with the queries.` : 'This stage is not mapped to an Instruction Sheet / Query Form stage (Settings › Instructions & queries).') : undefined}
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <span className="text-xs">
            {pendingAcks ? <span className="rounded-full bg-red-600 px-2 py-0.5 font-semibold text-white">{pendingAcks} instruction(s) to acknowledge</span>
              : openQs ? <span className="rounded-full bg-amber-100 px-2 py-0.5 font-semibold text-amber-800">{openQs} quer{openQs === 1 ? 'y' : 'ies'} to answer</span>
              : <span className="rounded-full bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-800">Ready: you can hand back / move the chapter</span>}
          </span>
          {onContinue ? (
            <span className="flex gap-2">
              <Button variant="secondary" onClick={onClose}>Cancel</Button>
              <Button onClick={onContinue} disabled={!data || pendingAcks > 0 || openQs > 0}
                title={pendingAcks || openQs ? 'Acknowledge the instructions and answer / raise the open queries first' : undefined}>
                {continueLabel ?? 'Continue →'}
              </Button>
            </span>
          ) : <Button variant="secondary" onClick={onClose}>{closeLabel ?? 'Continue working'}</Button>}
        </div>
      }>
      {isLoading || !data ? <div className="p-6 text-center text-sm text-muted">Loading…</div> : (
        <div className="flex flex-col gap-3">
          <div className="flex gap-1 border-b border-border" role="tablist">
            <button role="tab" aria-selected={step === 'I'} onClick={() => setStep('I')}
              className={`border-b-2 px-3 py-2 text-sm font-semibold ${step === 'I' ? 'border-primary text-text' : 'border-transparent text-muted'}`}>
              ① Instructions {unread ? `(${unread} new)` : data.instructions.length ? '✓' : ''}
            </button>
            <button role="tab" aria-selected={step === 'Q'} disabled={pendingAcks > 0} onClick={() => setStep('Q')}
              className={`border-b-2 px-3 py-2 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${step === 'Q' ? 'border-primary text-text' : 'border-transparent text-muted'}`}>
              ② Queries {openQs ? `(${openQs} open)` : ''}{pendingAcks ? ' 🔒' : ''}
            </button>
          </div>

          {step === 'I' ? (
            <div className="flex flex-col gap-3">
              {!data.instructions.length && <div className="rounded-lg border border-border p-4 text-sm text-muted">No instructions have been published for this stage yet.</div>}
              {groups.filter(g => g.rows.length).map(g => (
                <div key={g.s} className="flex flex-col gap-2">
                  <h3 className="text-sm font-bold">{g.s === ALL_STAGES ? 'All stages – every stage' : `${g.label} – your stage`}</h3>
                  {g.rows.map(i => <InstructionCard key={i.id} i={i} />)}
                </div>
              ))}
              {data.instructions.length > 0 && (unread ? (
                <div className="flex flex-col gap-2 rounded-lg border-2 border-primary bg-accent p-3">
                  <label className="flex items-center gap-2 text-sm font-semibold">
                    <input type="checkbox" className="h-5 w-5" checked={ticked} onChange={e => setTicked(e.target.checked)} />
                    I have read these {data.instructions.length} instructions and will follow them.
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button onClick={ack} disabled={!ticked}>Acknowledge &amp; continue to queries →</Button>
                    {!pendingAcks && <Button variant="ghost" onClick={() => setStep('Q')}>Skip: not needed for this move</Button>}
                  </div>
                </div>
              ) : (
                <div className="rounded-lg border border-emerald-500 bg-emerald-50 p-3 text-sm font-semibold text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-200">
                  ✓ You have acknowledged all {data.instructions.length} instructions for this chapter.
                </div>
              ))}
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              <section className="rounded-lg border border-border bg-bg p-3">
                <h3 className="mb-2 text-sm font-bold">Queries sent to {lab(data.form_stage)} ({data.incoming.length})</h3>
                {!data.incoming.length && <div className="text-sm text-muted">None 👍</div>}
                <div className="flex flex-col gap-2">{data.incoming.map(q => <IncomingQuery key={q.id} q={q} onDone={refresh} here={data.label} />)}</div>
              </section>
              <section className="rounded-lg border border-border bg-bg p-3">
                <h3 className="mb-2 text-sm font-bold">
                  Raise a new query from {lab(data.form_stage)}
                  {data.next_form_stage && data.allowed_to.includes(data.next_form_stage) && <span className="ml-1 font-normal text-muted">· next team: {lab(data.next_form_stage)}{onContinue ? ' (optional, before you move)' : ''}</span>}
                </h3>
                {data.allowed_to.length ? (
                  <div className="flex flex-col gap-2">
                    <div className="grid gap-2 sm:grid-cols-[200px_1fr]">
                      <label className="flex flex-col gap-1 text-xs font-semibold text-muted">To stage
                        <select className="rounded-md border border-border bg-card p-1.5 text-sm text-text" value={newQ.to} onChange={e => setNewQ({ ...newQ, to: e.target.value })}>
                          {data.allowed_to.map(s => <option key={s} value={s} title={data.groups?.find(g => g.key === s)?.stages.join(', ')}>{lab(s)}{s === data.next_form_stage ? ' (next team)' : ''}</option>)}
                        </select>
                      </label>
                      <label className="flex flex-col gap-1 text-xs font-semibold text-muted">Location
                        <input className="rounded-md border border-border bg-card p-1.5 text-sm text-text" value={newQ.location} onChange={e => setNewQ({ ...newQ, location: e.target.value })} placeholder="p. / para / Fig" />
                      </label>
                    </div>
                    <textarea className="rounded-md border border-border bg-card p-2 text-sm" rows={2} value={newQ.text}
                      onChange={e => setNewQ({ ...newQ, text: e.target.value })} placeholder="Type the query" aria-label="New query" />
                    <div><Button size="sm" onClick={raise}>+ Raise query</Button> <span className="text-xs text-muted">The To list comes from the From → To matrix.</span></div>
                  </div>
                ) : <div className="text-sm text-muted">This stage has no To stages in the matrix.</div>}
              </section>
              {data.raised.length > 0 && (
                <section className="rounded-lg border border-border bg-bg p-3">
                  <h3 className="mb-2 text-sm font-bold">Queries raised by {lab(data.form_stage)} ({data.raised.length})</h3>
                  {data.raised.map(q => (
                    <div key={q.id} className="mt-1 text-xs text-muted">
                      {q.q_label} → <b className="text-text">{q.to_label ?? lab(q.to_stage)}</b> <QueryStatusPill status={q.status} /> {q.text}
                      {(data.is_pm || (q.status === 'Open' && q.raised_by === viewer?.username)) && (
                        <button className="ml-1 px-1 font-bold text-red-600" title="Remove query" aria-label={`Remove ${q.q_label}`} onClick={() => removeOwn(q)}>✕</button>
                      )}
                      {(q.customer_response || q.stage_response) && <div>↳ {q.customer_response ? `Customer: ${q.customer_response}` : `${q.responded_by}: ${q.stage_response}`}</div>}
                    </div>
                  ))}
                </section>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
