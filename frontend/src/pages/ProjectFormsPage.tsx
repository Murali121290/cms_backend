import { useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { getApiErrorMessage } from '@/api/client'
import { projectFormsApi, type Instruction, type InstructionInput, type ProjectQuery } from '@/api/projectForms'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { QueryStatusPill } from '@/components/projectForms/WorkPanelModal'
import { GroupOptions, useProjectGroups, type ProjectGroups } from '@/components/projectForms/groups'
import { toast } from '@/store/useToastStore'
import { useRBAC } from '@/hooks/useRBAC'
import {
  ALL_STAGES, QUERY_STATUS_LABEL, STAGE_CHECKLIST, boxRows, checklistRows, cleanLines,
  parseChapters, suggestFromEmail,
} from '@/utils/formStages'

type Tab = 'instructions' | 'add' | 'queries'

const cell = 'border border-border px-2 py-1.5 align-top'
const head = 'sticky top-0 z-10 border border-border bg-accent px-2 py-1.5 text-left text-xs font-semibold'
const inputCls = 'w-full rounded-md border border-border bg-card px-2 py-1 text-sm'

/** Project Instruction Sheet + Query Form (/projects/:projectId/forms?tab=…). */
export function ProjectFormsPage() {
  const { projectId = '', clientId } = useParams()
  const [sp, setSp] = useSearchParams()
  const navigate = useNavigate()
  const tab = (sp.get('tab') as Tab) || 'instructions'
  const setTab = (t: Tab) => setSp(p => { p.set('tab', t); return p }, { replace: true })
  const back = clientId ? `/clients/${clientId}/projects/${projectId}` : `/projects/${projectId}`

  const sheet = useQuery({ queryKey: ['project-instructions', projectId], queryFn: () => projectFormsApi.instructions(projectId) })
  const queries = useQuery({ queryKey: ['project-queries', projectId], queryFn: () => projectFormsApi.queries(projectId) })
  const code = sheet.data?.project_code ?? queries.data?.project_code ?? ''
  const canEdit = !!sheet.data?.can_edit
  const withPm = (queries.data?.queries ?? []).filter(q => q.status === 'WithPM').length
  const groups = useProjectGroups(projectId)

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-card px-6 py-3">
        <div>
          <button className="text-xs text-muted hover:underline" onClick={() => navigate(back)}>← Back to project</button>
          <h1 className="text-lg font-bold">{code || 'Project'} · Instructions &amp; queries</h1>
          {!groups.legacy && <div className="text-xs text-muted">Stages = this project&apos;s own stage groups ({groups.forms.length - 1} groups + PM). PM-owned stages count as PM.</div>}
        </div>
        <div className="flex gap-2 text-xs">
          <a className="rounded-md border border-border px-2 py-1 hover:bg-accent" href={projectFormsApi.instructionsExportUrl(projectId)}>⬇ Instruction Sheet (Excel)</a>
          <a className="rounded-md border border-border px-2 py-1 hover:bg-accent" href={projectFormsApi.queriesExportUrl(projectId)}>⬇ Query Form (Excel)</a>
        </div>
      </div>
      <div className="flex gap-1 border-b border-border bg-card px-6" role="tablist">
        {([['instructions', 'Instruction Sheet'], ...(canEdit ? [['add', '+ Add instructions (no PO / gaps)']] : []), ['queries', 'Query Form']] as [Tab, string][]).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`border-b-2 px-3 py-2 text-sm font-semibold ${tab === k ? 'border-primary text-text' : 'border-transparent text-muted hover:text-text'}`}>
            {label}{k === 'queries' && withPm > 0 && <span className="ml-1 rounded-full bg-violet-600 px-1.5 text-[11px] text-white">{withPm}</span>}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-auto p-6">
        {tab === 'instructions' && <InstructionSheet projectId={projectId} canEdit={canEdit} rows={sheet.data?.instructions ?? []}
          hasPo={!!sheet.data?.has_po} resolved={(queries.data?.queries ?? []).filter(q => q.status === 'Resolved' && q.customer_response && !q.instruction_id)}
          loading={sheet.isLoading} onAdd={() => setTab('add')} />}
        {tab === 'add' && canEdit && <AddInstructions projectId={projectId} code={code} onDone={() => setTab('instructions')} />}
        {tab === 'queries' && <QueryForm projectId={projectId} data={queries.data} loading={queries.isLoading} />}
      </div>
    </div>
  )
}

// ── Instruction Sheet ─────────────────────────────────────────────────────────────────────────

function InstructionSheet({ projectId, canEdit, rows, hasPo, resolved, loading, onAdd }: {
  projectId: string; canEdit: boolean; rows: Instruction[]; hasPo: boolean; resolved: ProjectQuery[]; loading: boolean; onAdd: () => void
}) {
  const qc = useQueryClient()
  const pg = useProjectGroups(projectId)
  const [f, setF] = useState({ stage: '', source: '', status: '', text: '' })
  const [adding, setAdding] = useState(false)
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const poCount = rows.filter(r => r.source === 'PO').length
  const reload = () => { void qc.invalidateQueries({ queryKey: ['project-instructions', projectId] }); void qc.invalidateQueries({ queryKey: ['project-queries', projectId] }) }
  const drafts = rows.filter(r => r.status === 'Draft').length
  const shown = rows.filter(r => (!f.stage || r.form_stage === f.stage) && (!f.source || r.source === f.source)
    && (!f.status || r.status === f.status) && (!f.text || `${r.text} ${r.reference ?? ''}`.toLowerCase().includes(f.text.toLowerCase())))

  const save = async (i: Instruction, patch: Partial<InstructionInput>) => {
    try {
      const r = await projectFormsApi.updateInstruction(i.id, patch)
      toast.success(r.version > i.version ? `Changed → v${r.version}. The stage must acknowledge it again.` : 'Saved')
      reload()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not save')) }
  }
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); toast.success(ok); reload() } catch (e) { toast.error(getApiErrorMessage(e, 'Failed')) }
  }
  const remove = (what: { ids?: number[]; source?: 'PO' }, count: number, label: string) => {
    if (!count || !window.confirm(`Remove ${label}? Drafts are deleted; published rows are taken off the sheet (their acknowledgement history is kept).`)) return
    void run(async () => { await projectFormsApi.removeInstructions(projectId, what); setPicked(new Set()) }, `${count} instruction(s) removed`)
  }
  const togglePick = (id: number) => setPicked(p => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n })

  let n = 0
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="text-xs text-muted">
          {rows.length} instructions · {drafts} draft. Anything not specific to one stage is for <b>All stages</b>; every stage reads and acknowledges it.
          {canEdit ? ' Editing a published row raises its version and the stage must acknowledge it again.' : ''}
        </div>
        {canEdit && (
          <div className="flex flex-wrap gap-2">
            {picked.size > 0 && <Button size="sm" variant="danger" onClick={() => remove({ ids: [...picked] }, picked.size, `${picked.size} selected instruction(s)`)}>Remove selected ({picked.size})</Button>}
            {poCount > 0 && <Button size="sm" variant="outline" onClick={() => remove({ source: 'PO' }, poCount, `all ${poCount} instruction(s) that came from the PO`)}>Remove all from PO ({poCount})</Button>}
            {hasPo && <Button size="sm" variant="outline" onClick={() => run(() => projectFormsApi.draftFromPo(projectId), 'Drafts rebuilt from the PO')}>Re-draft from PO</Button>}
            <Button size="sm" variant="outline" onClick={onAdd}>Checklist / copy / email…</Button>
            <Button size="sm" variant="secondary" onClick={() => setAdding(true)}>+ Add instruction</Button>
            <Button size="sm" disabled={!drafts} onClick={() => run(() => projectFormsApi.publish(projectId), `${drafts} instruction(s) published`)}>Publish{drafts ? ` (${drafts} draft)` : ''}</Button>
          </div>
        )}
      </div>

      <StageStrip rows={rows} pg={pg} />

      {loading ? <div className="text-sm text-muted">Loading…</div> : !rows.length ? (
        <div className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted">
          No instructions yet. {canEdit ? 'Projects created from a PO get drafts automatically; otherwise use “Checklist / copy / email…” or “+ Add instruction”.' : 'The PM has not published any.'}
        </div>
      ) : (
        <div className="max-h-[65vh] overflow-auto rounded-lg border border-border">
          <table className="w-max min-w-full border-collapse text-sm">
            <thead>
              <tr>{['#', 'To stage', 'Instruction', 'Source', 'Reference', 'Applies to', 'Priority', 'Attachment', 'Added by', 'Ver', 'Status', 'Acknowledged', ''].map(h => <th key={h} className={head}>{h}</th>)}</tr>
              <tr>
                <th className={head} />
                <th className={head}><select aria-label="Filter stage" className={inputCls} value={f.stage} onChange={e => setF({ ...f, stage: e.target.value })}><option value="">All</option><GroupOptions pg={pg} withAll /></select></th>
                <th className={head}><input aria-label="Filter text" className={inputCls} placeholder="Filter" value={f.text} onChange={e => setF({ ...f, text: e.target.value })} /></th>
                <th className={head}><select aria-label="Filter source" className={inputCls} value={f.source} onChange={e => setF({ ...f, source: e.target.value })}><option value="">All</option>{['Client', 'PM', 'PO'].map(s => <option key={s}>{s}</option>)}</select></th>
                <th className={head} colSpan={6} />
                <th className={head}><select aria-label="Filter status" className={inputCls} value={f.status} onChange={e => setF({ ...f, status: e.target.value })}><option value="">All</option><option>Draft</option><option>Published</option></select></th>
                <th className={head} colSpan={2} />
              </tr>
            </thead>
            <tbody>
              {[...pg.sheet, ...Array.from(new Set(shown.map(r => r.form_stage))).filter(s => !pg.sheet.includes(s))].map(stage => {
                const g = shown.filter(r => r.form_stage === stage)
                if (!g.length) return null
                return [
                  <tr key={`g-${stage}`}><td colSpan={13} className="border border-border bg-amber-50 px-2 py-1 text-xs font-bold uppercase tracking-wide dark:bg-amber-900/20" title={pg.hint(stage)}>{pg.label(stage)} · {g.length}</td></tr>,
                  ...g.map(i => {
                    n += 1
                    const ackUsers = Array.from(new Set(i.acks.map(a => a.username)))
                    return (
                      <tr key={i.id} className={i.status === 'Draft' ? 'bg-bg' : ''}>
                        <td className={`${cell} whitespace-nowrap text-center text-xs text-muted`}>
                          {canEdit && <input type="checkbox" className="mr-1 align-middle" aria-label={`Select instruction ${n}`} checked={picked.has(i.id)} onChange={() => togglePick(i.id)} />}{n}
                        </td>
                        <td className={cell}>{canEdit ? (
                          <select aria-label="To stage" className={inputCls} value={i.form_stage} onChange={e => save(i, { form_stage: e.target.value })}><GroupOptions pg={pg} withAll current={i.form_stage} /></select>
                        ) : <span title={pg.hint(i.form_stage)}>{i.form_stage_label ?? pg.label(i.form_stage)}</span>}</td>
                        <td className={`${cell} min-w-[360px] max-w-[520px]`}>{canEdit ? (
                          <textarea aria-label="Instruction" className={`${inputCls} min-h-[56px]`} defaultValue={i.text} key={`${i.id}-${i.version}-${i.updated_at}`}
                            onBlur={e => e.target.value.trim() !== i.text && save(i, { text: e.target.value })} />
                        ) : <span className="whitespace-pre-wrap">{i.text}</span>}</td>
                        <td className={cell}>{canEdit ? (
                          <select aria-label="Source" className={inputCls} value={i.source} onChange={e => save(i, { source: e.target.value as Instruction['source'] })}>{['Client', 'PM', 'PO'].map(s => <option key={s}>{s}</option>)}</select>
                        ) : i.source}</td>
                        <td className={`${cell} max-w-[220px] text-xs`}>{canEdit ? (
                          <input aria-label="Reference" className={inputCls} defaultValue={i.reference ?? ''} key={`r-${i.id}-${i.updated_at}`} onBlur={e => e.target.value !== (i.reference ?? '') && save(i, { reference: e.target.value })} />
                        ) : i.reference}</td>
                        <td className={cell}>{canEdit ? (
                          <input aria-label="Applies to" className={`${inputCls} w-24`} defaultValue={i.chapters ? i.chapters.join(', ') : 'All'} key={`c-${i.id}-${i.updated_at}`}
                            onBlur={e => { const v = parseChapters(e.target.value); if (JSON.stringify(v) !== JSON.stringify(i.chapters)) void save(i, { chapters: v ?? [] }) }} />
                        ) : (i.chapters ? i.chapters.join(', ') : 'All')}</td>
                        <td className={cell}>{canEdit ? (
                          <select aria-label="Priority" className={inputCls} value={i.priority} onChange={e => save(i, { priority: e.target.value as Instruction['priority'] })}><option>Normal</option><option>High</option></select>
                        ) : i.priority}</td>
                        <td className={`${cell} text-xs`}>
                          {i.has_attachment && <a className="text-primary underline" href={projectFormsApi.instructionAttachmentUrl(i.id)} target="_blank" rel="noreferrer">📎 {i.attachment_name}</a>}
                          {canEdit && <label className="ml-1 cursor-pointer text-muted hover:text-text">{i.has_attachment ? '↺' : '+ file'}<input type="file" className="hidden"
                            onChange={e => { const file = e.target.files?.[0]; if (file) void run(() => projectFormsApi.attachInstruction(i.id, file), 'File attached') }} /></label>}
                        </td>
                        <td className={`${cell} text-xs`}>{i.created_by}</td>
                        <td className={`${cell} text-xs`}>v{i.version}</td>
                        <td className={`${cell} text-xs`}>
                          <span className={`rounded-full px-2 py-0.5 font-semibold ${i.status === 'Draft' ? 'bg-accent text-muted' : 'bg-emerald-100 text-emerald-800'}`}>{i.status}</span>
                          {i.flag && <span title={i.flag === 'CHECK' ? 'Its old stage matched none of this project’s groups: moved to All stages. Pick the right stage.' : undefined}
                            className={`ml-1 rounded-full px-2 py-0.5 font-semibold text-white ${i.flag === 'NEW' ? 'bg-red-600' : i.flag === 'CHECK' ? 'bg-violet-600' : 'bg-amber-600'}`}>{i.flag}</span>}
                        </td>
                        <td className={`${cell} text-xs`} title={ackUsers.join(', ')}>{i.status === 'Draft' ? '–' : ackUsers.length ? ackUsers.join(', ') : <span className="text-muted">nobody yet</span>}</td>
                        <td className={cell}>{canEdit && <button className="px-1 font-bold text-red-600" title="Remove" aria-label="Remove instruction"
                          onClick={() => window.confirm('Remove this instruction?') && run(() => projectFormsApi.deleteInstruction(i.id), 'Removed')}>✕</button>}</td>
                      </tr>
                    )
                  }),
                ]
              })}
            </tbody>
          </table>
        </div>
      )}

      {canEdit && resolved.length > 0 && <CustomerAnswers projectId={projectId} rows={resolved} onDone={reload} />}
      {adding && <AddOneModal projectId={projectId} onClose={() => setAdding(false)} onDone={reload} />}
    </div>
  )
}

function StageStrip({ rows, pg }: { rows: { form_stage: string; status?: string }[]; pg: ProjectGroups }) {
  const all = rows.filter(r => r.form_stage === ALL_STAGES).length
  return (
    <div className="flex flex-wrap gap-1 text-xs">
      {pg.sheet.map(s => {
        const n = rows.filter(r => r.form_stage === s).length
        const gap = !n && s !== ALL_STAGES
        return (
          <span key={s} title={`${pg.label(s)}${s === ALL_STAGES ? '' : ` · ${pg.hint(s)}`}`} className={`flex items-center gap-1 rounded-md border px-2 py-0.5 ${gap ? 'border-red-300 bg-red-50 text-red-700 dark:bg-red-900/20' : 'border-emerald-300 bg-emerald-50 dark:bg-emerald-900/20'}`}>
            <b>{pg.short(s)}</b>{s === ALL_STAGES ? `${n} → every stage` : n ? n : `only All (${all})`}
          </span>
        )
      })}
    </div>
  )
}

function AddOneModal({ projectId, onClose, onDone }: { projectId: string; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState({ form_stage: ALL_STAGES, source: 'Client' as 'Client' | 'PM', text: '', reference: '', chapters: '', priority: 'Normal' as 'Normal' | 'High' })
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const pg = useProjectGroups(projectId)
  const submit = async () => {
    if (!v.text.trim()) { toast.error('Type the instruction'); return }
    setBusy(true)
    try {
      const i = await projectFormsApi.addInstruction(projectId, { ...v, chapters: parseChapters(v.chapters), publish: true })
      if (file) await projectFormsApi.attachInstruction(i.id, file)
      toast.success('Instruction added and published (marked NEW)')
      onDone(); onClose()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not add')) } finally { setBusy(false) }
  }
  return (
    <Modal isOpen onClose={onClose} title="Add instruction" size="lg"
      footer={<div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={submit} disabled={busy}>Add &amp; publish</Button></div>}>
      <div className="grid gap-3 text-sm">
        <div className="grid grid-cols-2 gap-3">
          <label className="grid gap-1 text-xs font-semibold text-muted">To stage<select className={inputCls} value={v.form_stage} onChange={e => setV({ ...v, form_stage: e.target.value })}><GroupOptions pg={pg} withAll /></select></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">Source<select className={inputCls} value={v.source} onChange={e => setV({ ...v, source: e.target.value as 'Client' | 'PM' })}><option>Client</option><option>PM</option></select></label>
        </div>
        <label className="grid gap-1 text-xs font-semibold text-muted">Instruction<textarea className={`${inputCls} min-h-[90px]`} value={v.text} onChange={e => setV({ ...v, text: e.target.value })} /></label>
        <div className="grid grid-cols-2 gap-3">
          <label className="grid gap-1 text-xs font-semibold text-muted">Reference<input className={inputCls} value={v.reference} onChange={e => setV({ ...v, reference: e.target.value })} placeholder="e.g. Client email 20 Dec" /></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">Applies to chapters<input className={inputCls} value={v.chapters} onChange={e => setV({ ...v, chapters: e.target.value })} placeholder="All, or 01, 02" /></label>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <label className="grid gap-1 text-xs font-semibold text-muted">Priority<select className={inputCls} value={v.priority} onChange={e => setV({ ...v, priority: e.target.value as 'Normal' | 'High' })}><option>Normal</option><option>High</option></select></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">Attachment<input type="file" onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
        </div>
      </div>
    </Modal>
  )
}

function CustomerAnswers({ projectId, rows, onDone }: { projectId: string; rows: ProjectQuery[]; onDone: () => void }) {
  const [stage, setStage] = useState<Record<number, string>>({})
  const pg = useProjectGroups(projectId)
  return (
    <section className="rounded-lg border border-border bg-card p-4">
      <h2 className="font-bold">Customer answers you can add to the sheet</h2>
      <p className="mb-2 text-xs text-muted">When an answer should apply from now on, add it as a Client instruction. The stages it targets then acknowledge it.</p>
      <table className="w-full border-collapse text-sm">
        <thead><tr>{['Query', 'Customer answer', 'Add to stage', ''].map(h => <th key={h} className={head}>{h}</th>)}</tr></thead>
        <tbody>{rows.map(q => (
          <tr key={q.id}>
            <td className={cell}>{q.label} {q.q_label} · {q.text}</td>
            <td className={`${cell} font-semibold`}>{q.customer_response}</td>
            <td className={cell}><select aria-label="Add to stage" className={inputCls} value={stage[q.id] ?? (q.escalated_from || q.from_stage)} onChange={e => setStage({ ...stage, [q.id]: e.target.value })}><GroupOptions pg={pg} withAll current={q.escalated_from || q.from_stage} /></select></td>
            <td className={cell}><Button size="sm" onClick={async () => {
              try { await projectFormsApi.addToInstructions(q.id, stage[q.id] ?? (q.escalated_from || q.from_stage)); toast.success('Added as a Client instruction (NEW)'); onDone() }
              catch (e) { toast.error(getApiErrorMessage(e, 'Could not add')) }
            }}>Add to instruction sheet</Button></td>
          </tr>
        ))}</tbody>
      </table>
    </section>
  )
}

// ── Add instructions when the PO says nothing ────────────────────────────────────────────────

interface DraftRow { form_stage: string; text: string; source: 'Client' | 'PM'; how: string; file?: File | null }

export function AddInstructions({ projectId, code, onDone }: { projectId: string; code: string; onDone: () => void }) {
  const qc = useQueryClient()
  const [way, setWay] = useState<'check' | 'copy' | 'email' | 'file'>('check')
  const [rows, setRows] = useState<DraftRow[]>([])
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [email, setEmail] = useState('')
  // ③ Paste client email: the email stays whole; its parts go into one box per stage
  const emailRef = useRef<HTMLTextAreaElement>(null)
  const [boxes, setBoxes] = useState<Record<string, string>>({})
  const [perLine, setPerLine] = useState(false)
  const [keepWhole, setKeepWhole] = useState(false)
  const [emailSource, setEmailSource] = useState<'Client' | 'PM'>('Client')
  const [dropOn, setDropOn] = useState('')
  const [fromCode, setFromCode] = useState('')
  const [src, setSrc] = useState<Instruction[] | null>(null)
  const [pick, setPick] = useState<Record<number, boolean>>({})
  const [file, setFile] = useState<File | null>(null)
  const [fileStages, setFileStages] = useState<string[]>([ALL_STAGES])
  const [busy, setBusy] = useState(false)
  const pg = useProjectGroups(projectId)
  const add = (r: DraftRow[]) => { setRows(x => [...x, ...r]); toast.success(`${r.length} row(s) added to the draft`) }

  const ways: [typeof way, string, string][] = [
    ['check', '① Stage checklist', 'Short questions per stage with quick picks. Each answer becomes an instruction.'],
    ['copy', '② Copy from a project', 'The previous edition or a similar project. Copied as drafts.'],
    ['email', '③ Paste client email', 'Keep the email whole; put each part into the box of the stage it is for.'],
    ['file', '④ Attach client file', 'A style sheet or spec goes to the chosen stages as “See attached”.'],
  ]

  const loadSource = async () => {
    try { const d = await projectFormsApi.instructions(fromCode.trim()); setSrc(d.instructions); setPick(Object.fromEntries(d.instructions.map(i => [i.id, true]))) }
    catch (e) { toast.error(getApiErrorMessage(e, 'Project not found')) }
  }
  const copy = async () => {
    const ids = (src ?? []).filter(i => pick[i.id]).map(i => i.id)
    try { const r = await projectFormsApi.copyFrom(projectId, fromCode.trim(), ids); toast.success(`${r.copied} instruction(s) copied as drafts`); void qc.invalidateQueries({ queryKey: ['project-instructions', projectId] }); onDone() }
    catch (e) { toast.error(getApiErrorMessage(e, 'Could not copy')) }
  }
  const create = async () => {
    setBusy(true)
    let done = 0
    try {
      for (const r of rows) {
        const i = await projectFormsApi.addInstruction(projectId, { form_stage: r.form_stage, text: r.text, source: r.source, reference: r.how })
        if (r.file) {
          try { await projectFormsApi.attachInstruction(i.id, r.file) }
          catch (e) { await projectFormsApi.deleteInstruction(i.id).catch(() => undefined); throw e }   // no "See attached" row without its file
        }
        done += 1
      }
      toast.success(`${rows.length} draft instruction(s) created. Review and publish them on the Instruction Sheet.`)
      setRows([])
      onDone()
    } catch (e) {
      // Keep only the rows not saved yet, so "Create" again doesn't duplicate the ones that went through
      setRows(rs => rs.slice(done))
      toast.error(`${done ? `${done} created; ` : ''}${getApiErrorMessage(e, 'Could not create the drafts')}`)
    } finally {
      setBusy(false)
      void qc.invalidateQueries({ queryKey: ['project-instructions', projectId] })
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-lg border border-amber-400 bg-amber-50 p-3 text-xs dark:bg-amber-900/20">
        For a PO that gives nothing (unrecognised template, a short PO, or an email order) or leaves stages empty. Stages left empty still get the <b>All stages</b> instructions.
      </div>
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {ways.map(([k, t, d]) => (
          <button key={k} aria-pressed={way === k} onClick={() => setWay(k)}
            className={`rounded-lg border p-3 text-left ${way === k ? 'border-primary bg-accent ring-1 ring-primary' : 'border-border bg-card'}`}>
            <b className="block text-sm">{t}</b><span className="text-xs text-muted">{d}</span>
          </button>
        ))}
      </div>

      <div className="rounded-lg border border-border bg-card p-4">
        {way === 'check' && (
          <>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {Object.entries(STAGE_CHECKLIST).map(([stage, qs]) => (
                <div key={stage} className="rounded-lg border border-border bg-bg p-3">
                  <h3 className="mb-2 text-sm font-bold">{pg.label(pg.fromLegacy(stage))}
                    {!pg.legacy && pg.fromLegacy(stage) !== stage && <span className="ml-1 text-[11px] font-normal text-muted">({stage})</span>}</h3>
                  {qs.map(([q, picks], i) => {
                    const k = `${stage}|${i}`
                    return (
                      <div key={k} className="mb-2 grid gap-1">
                        <label className="text-xs font-semibold text-muted" htmlFor={k}>{q}</label>
                        <input id={k} className={inputCls} value={answers[k] ?? ''} onChange={e => setAnswers({ ...answers, [k]: e.target.value })} placeholder="Type, or pick below" />
                        {picks && <div className="flex flex-wrap gap-1">{picks.map(p => (
                          <button key={p} className="rounded-full border border-border bg-card px-2 py-0.5 text-[11px] hover:border-primary"
                            onClick={() => { const cur = (answers[k] ?? '').trim(); setAnswers({ ...answers, [k]: cur && !cur.includes(p) ? `${cur}; ${p}` : p }) }}>{p}</button>
                        ))}</div>}
                      </div>
                    )
                  })}
                </div>
              ))}
            </div>
            <div className="mt-3"><Button onClick={() => { const r = checklistRows(answers).map(x => ({ ...x, form_stage: pg.fromLegacy(x.form_stage) })); if (!r.length) { toast.error('Answer at least one question'); return } add(r.map(x => ({ ...x, source: 'PM', how: 'Stage checklist' }))); setAnswers({}) }}>Add answered questions to draft</Button></div>
          </>
        )}
        {way === 'copy' && (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end gap-2">
              <label className="grid gap-1 text-xs font-semibold text-muted">Project code to copy from<input className={inputCls} value={fromCode} onChange={e => setFromCode(e.target.value)} placeholder="e.g. previous edition's code" /></label>
              <Button variant="outline" onClick={loadSource} disabled={!fromCode.trim()}>Load</Button>
            </div>
            {src && (src.length ? (
              <>
                <table className="w-full border-collapse text-sm"><thead><tr>{['Copy', 'To stage', 'Instruction'].map(h => <th key={h} className={head}>{h}</th>)}</tr></thead>
                  <tbody>{src.map(i => (
                    <tr key={i.id}><td className={`${cell} text-center`}><input type="checkbox" aria-label="Copy" checked={!!pick[i.id]} onChange={e => setPick({ ...pick, [i.id]: e.target.checked })} /></td>
                      <td className={cell}>{i.form_stage_label ?? i.form_stage}</td><td className={cell}>{i.text}</td></tr>
                  ))}</tbody></table>
                <div><Button onClick={copy}>Copy ticked ({Object.values(pick).filter(Boolean).length}) as drafts</Button></div>
              </>
            ) : <div className="text-sm text-muted">That project has no instructions.</div>)}
          </div>
        )}
        {way === 'email' && (() => {
          const appendTo = (stage: string, text: string) => {
            const incoming = cleanLines(text)
            if (!incoming.length) return
            setBoxes(b => {
              const cur = (b[stage] ?? '').split('\n').map(x => x.trim()).filter(Boolean)
              const next = [...cur, ...incoming.filter(t => !cur.includes(t))]
              return { ...b, [stage]: next.join('\n') }
            })
          }
          const sendSelection = (stage: string) => {
            const t = emailRef.current
            const sel = t ? t.value.substring(t.selectionStart, t.selectionEnd) : ''
            if (!sel.trim()) { toast.error('Select some text in the email first'); return }
            appendTo(stage, sel)
          }
          const draft = boxRows(boxes, perLine, pg.sheet)
          const filled = pg.sheet.filter(st => (boxes[st] ?? '').trim()).length
          const total = draft.length + (keepWhole && email.trim() ? 1 : 0)
          const toDraft = () => {
            const today = new Date().toLocaleDateString('en-GB').replace(/\//g, '-')
            const r: DraftRow[] = draft.map(d => ({ ...d, source: emailSource, how: 'Client email' }))
            if (keepWhole && email.trim()) r.unshift({ form_stage: ALL_STAGES, text: email.trim(), source: emailSource, how: `Client email ${today} (whole)` })
            if (!r.length) { toast.error('Fill at least one stage box'); return }
            add(r); setBoxes({}); setEmail(''); setKeepWhole(false)
          }
          return (
            <div className="grid gap-4 xl:grid-cols-[minmax(320px,1fr)_1.4fr]">
              <div className="flex flex-col gap-2">
                <label className="text-xs font-semibold text-muted" htmlFor="client-email">Client email (stays whole — nothing is split)</label>
                <textarea id="client-email" ref={emailRef} className={`${inputCls} min-h-[340px] font-mono text-xs`} value={email}
                  onChange={e => setEmail(e.target.value)} placeholder="Paste the client's email here" />
                <div className="text-xs text-muted"><b>Select</b> text in the email, then send it to a stage (or drag it onto a box):</div>
                <div className="flex flex-wrap gap-1">{pg.sheet.map(st => (
                  <button key={st} onClick={() => sendSelection(st)} aria-label={`Send selection to ${st}`} title={pg.label(st)}
                    className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold hover:bg-accent ${st === ALL_STAGES ? 'border-primary text-primary' : 'border-border'}`}>→ {pg.short(st)}</button>
                ))}</div>
                <label className="flex items-center gap-2 text-xs text-muted">
                  <input type="checkbox" checked={keepWhole} onChange={e => setKeepWhole(e.target.checked)} /> Also keep the whole email as one <b>All stages</b> reference
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="outline" disabled={!email.trim()} onClick={() => {
                    const r = suggestFromEmail(email, boxes, pg.fromLegacy); setBoxes(r.boxes)
                    if (r.added) toast.success(`${r.added} line(s) suggested — check each box`); else toast.info('No instruction lines found: select text and send it to a stage')
                  }}>✨ Suggest stages from keywords</Button>
                  <span className="text-xs text-muted">optional — only the instruction lines; greetings and signatures stay out</span>
                </div>
              </div>
              <div className="flex flex-col gap-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-muted">Instructions by stage — one box per stage; type or paste into any box</span>
                  <span className="text-xs text-muted">{filled} of {pg.sheet.length} stages filled</span>
                </div>
                <div className="grid gap-2 md:grid-cols-2">
                  {pg.sheet.map(st => {
                    const v = boxes[st] ?? ''
                    return (
                      <div key={st}
                        onDragOver={e => { e.preventDefault(); setDropOn(st) }} onDragLeave={() => setDropOn('')}
                        onDrop={e => { e.preventDefault(); setDropOn(''); appendTo(st, e.dataTransfer.getData('text')) }}
                        className={`rounded-lg border p-2 ${st === ALL_STAGES ? 'border-primary bg-amber-50/60 md:col-span-2 dark:bg-amber-900/10' : 'border-border bg-card'} ${v.trim() ? 'border-l-4 border-l-emerald-600' : ''} ${dropOn === st ? 'outline-dashed outline-2 outline-primary' : ''}`}>
                        <div className="mb-1 flex items-center justify-between gap-2">
                          <b className="text-xs">{st === ALL_STAGES ? 'All stages — every team' : pg.label(st)}</b>
                          <span className="flex items-center gap-2 text-right text-[11px] text-muted">{pg.hint(st)}
                            {v && <button className="hover:text-text" onClick={() => setBoxes(b => ({ ...b, [st]: '' }))}>clear</button>}</span>
                        </div>
                        <textarea aria-label={`Instructions for ${st}`} className={`${inputCls} min-h-[56px] text-xs`} value={v}
                          onChange={e => setBoxes(b => ({ ...b, [st]: e.target.value }))}
                          placeholder={st === ALL_STAGES ? 'Anything for every stage…' : `Nothing for ${pg.label(st)} (still gets All stages)`} />
                      </div>
                    )
                  })}
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-1 text-xs text-muted">Source
                    <select className={inputCls} value={emailSource} onChange={e => setEmailSource(e.target.value as 'Client' | 'PM')}><option>Client</option><option>PM</option></select>
                  </label>
                  <label className="flex items-center gap-1 text-xs text-muted"><input type="checkbox" checked={perLine} onChange={e => setPerLine(e.target.checked)} /> one instruction per line inside a box</label>
                  <Button onClick={toDraft} disabled={!total}>Add {total} instruction{total === 1 ? '' : 's'} to draft ↓</Button>
                </div>
              </div>
            </div>
          )
        })()}
        {way === 'file' && (
          <div className="flex flex-wrap items-end gap-4">
            <label className="grid gap-1 text-xs font-semibold text-muted">Client file<input type="file" onChange={e => setFile(e.target.files?.[0] ?? null)} /></label>
            <div>
              <div className="mb-1 text-xs font-semibold text-muted">Applies to</div>
              <div className="flex flex-wrap gap-1">{pg.sheet.map(s => (
                <button key={s} aria-pressed={fileStages.includes(s)} onClick={() => setFileStages(fileStages.includes(s) ? fileStages.filter(x => x !== s) : [...fileStages, s])} title={pg.hint(s)}
                  className={`rounded-full border px-2 py-0.5 text-[11px] ${fileStages.includes(s) ? 'border-primary bg-accent' : 'border-border'}`}>{pg.label(s)}</button>
              ))}</div>
            </div>
            <Button disabled={!file || !fileStages.length} onClick={() => { add(fileStages.map(s => ({ form_stage: s, text: `See attached: ${file!.name}`, source: 'Client', how: 'Attachment', file }))); setFile(null) }}>Add “See attached”</Button>
          </div>
        )}
      </div>

      <div className="rounded-lg border border-border bg-card p-4">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <div><h2 className="font-bold">Draft for {code} ({rows.length})</h2><div className="text-xs text-muted">Edit, change the stage, or remove rows, then create the drafts.</div></div>
          <Button onClick={create} disabled={!rows.length || busy}>Create draft instructions ({rows.length})</Button>
        </div>
        <StageStrip rows={rows} pg={pg} />
        {rows.length > 0 && (
          <table className="mt-2 w-full border-collapse text-sm">
            <thead><tr>{['To stage', 'Instruction', 'Source', 'Added via', ''].map(h => <th key={h} className={head}>{h}</th>)}</tr></thead>
            <tbody>{rows.map((r, idx) => (
              <tr key={idx}>
                <td className={cell}><select aria-label="To stage" className={inputCls} value={r.form_stage} onChange={e => setRows(rows.map((x, j) => j === idx ? { ...x, form_stage: e.target.value } : x))}><GroupOptions pg={pg} withAll current={r.form_stage} /></select></td>
                <td className={cell}><input aria-label="Instruction" className={inputCls} value={r.text} onChange={e => setRows(rows.map((x, j) => j === idx ? { ...x, text: e.target.value } : x))} /></td>
                <td className={cell}><select aria-label="Source" className={inputCls} value={r.source} onChange={e => setRows(rows.map((x, j) => j === idx ? { ...x, source: e.target.value as 'Client' | 'PM' } : x))}><option>Client</option><option>PM</option></select></td>
                <td className={`${cell} text-xs text-muted`}>{r.how}</td>
                <td className={cell}><button className="font-bold text-red-600" aria-label="Remove row" onClick={() => setRows(rows.filter((_, j) => j !== idx))}>✕</button></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </div>
  )
}

// ── Query Form ────────────────────────────────────────────────────────────────────────────────

function QueryForm({ projectId, data, loading }: {
  projectId: string
  data?: { project_code: string; is_pm: boolean; customer_contact: string | null; queries: ProjectQuery[] }
  loading: boolean
}) {
  const qc = useQueryClient()
  const reload = () => { void qc.invalidateQueries({ queryKey: ['project-queries', projectId] }); void qc.invalidateQueries({ queryKey: ['project-instructions', projectId] }) }
  const all = useMemo(() => data?.queries ?? [], [data])
  const isPm = !!data?.is_pm
  const [f, setF] = useState({ chapter: '', from: '', to: '', status: '', text: '' })
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [sending, setSending] = useState(false)
  const [answers, setAnswers] = useState<Record<number, string>>({})
  const pg = useProjectGroups(projectId)
  const [nq, setNq] = useState({ chapter: '', from_stage: '', to_stage: '', location: '', text: '' })
  // Chapter picker: the project's uploaded chapters; picking one fills From (its current stage) and To (next allowed)
  const chaptersQ = useQuery({ queryKey: ['form-chapters', projectId], queryFn: () => projectFormsApi.formChapters(projectId) })
  const chapters = chaptersQ.data?.chapters ?? []
  const picked = chapters.find(c => c.chapter === nq.chapter)
  const fromOptions: string[] = picked ? Object.keys(picked.allowed_to) : pg.forms.filter(s => s !== 'PM')
  const toOptions: string[] = picked ? picked.allowed_to[nq.from_stage] ?? [] : pg.forms.filter(s => s !== nq.from_stage)
  // nothing picked yet: the first group / the next one
  const fromValue = nq.from_stage || fromOptions[0] || ''
  const toValue = nq.to_stage || (picked ? toOptions[0] : pg.forms[pg.forms.indexOf(fromValue) + 1]) || ''
  const pickChapter = (ch: string) => {
    const c = chapters.find(x => x.chapter === ch)
    if (!c) { setNq({ ...nq, chapter: ch }); return }
    const from = c.form_stage && c.allowed_to[c.form_stage] ? c.form_stage : (c.allowed_to[nq.from_stage] ? nq.from_stage : Object.keys(c.allowed_to)[0])
    const tos = c.allowed_to[from] ?? []
    setNq({ ...nq, chapter: ch, from_stage: from, to_stage: tos.includes(nq.to_stage) ? nq.to_stage : tos[0] ?? '' })
  }
  const pickFrom = (from: string) => {
    const tos: string[] = picked ? picked.allowed_to[from] ?? [] : pg.forms.filter(s => s !== from)
    setNq({ ...nq, from_stage: from, to_stage: tos.includes(nq.to_stage) ? nq.to_stage : tos[0] ?? '' })
  }

  const inbox = all.filter(q => q.status === 'WithPM' || q.status === 'Sent')
  // Remove: PM / Admin any query; whoever raised it, their own while still Open
  const { viewer } = useRBAC()
  const canRemove = (q: ProjectQuery) => isPm || (q.status === 'Open' && q.raised_by === viewer?.username)
  const [rm, setRm] = useState<Set<number>>(new Set())
  const removeQueries = async (ids: number[]) => {
    if (!ids.length || !window.confirm(`Remove ${ids.length} quer${ids.length === 1 ? 'y' : 'ies'}? This cannot be undone.`)) return
    try {
      await projectFormsApi.removeQueries(projectId, ids)
      toast.success(`${ids.length} quer${ids.length === 1 ? 'y' : 'ies'} removed`)
      setRm(new Set()); setSel(new Set()); reload()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not remove')) }
  }
  const shown = all.filter(q => (!f.chapter || q.label.toLowerCase().includes(f.chapter.toLowerCase())) && (!f.from || q.from_stage === f.from)
    && (!f.to || q.to_stage === f.to) && (!f.status || q.status === f.status) && (!f.text || q.text.toLowerCase().includes(f.text.toLowerCase())))

  const resolve = async (q: ProjectQuery) => {
    const t = (answers[q.id] ?? '').trim()
    if (!t) { toast.error("Type the customer's answer"); return }
    try { await projectFormsApi.resolve(q.id, t); toast.success(`${q.q_label} resolved`); reload() } catch (e) { toast.error(getApiErrorMessage(e, 'Could not resolve')) }
  }
  const raise = async () => {
    try {
      await projectFormsApi.raiseQuery(projectId, { ...nq, from_stage: fromValue, to_stage: toValue })
      toast.success(`Query sent to ${pg.label(toValue)}`); setNq({ ...nq, from_stage: fromValue, to_stage: toValue, text: '', location: '' }); reload()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not raise the query')) }
  }

  if (loading) return <div className="text-sm text-muted">Loading…</div>
  return (
    <div className="flex flex-col gap-4">
      {isPm && (
        <section className="rounded-lg border border-border bg-card p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div><h2 className="font-bold">PM inbox</h2><p className="text-xs text-muted">Queries raised to the PM. Send them to the customer, then type the customer&apos;s answer.</p></div>
            <Button disabled={!sel.size} onClick={() => setSending(true)}>Send to customer{sel.size ? ` (${sel.size})` : ''}</Button>
          </div>
          {!inbox.length ? <div className="text-sm text-muted">Nothing waiting for the PM.</div> : (
            <table className="w-full border-collapse text-sm">
              <thead><tr>{['', 'Chapter', 'Q#', 'From', 'Location', 'Query', 'Status', "Customer's answer"].map(h => <th key={h} className={head}>{h}</th>)}</tr></thead>
              <tbody>{inbox.map(q => (
                <tr key={q.id}>
                  <td className={`${cell} text-center`}>{q.status === 'WithPM' && <input type="checkbox" aria-label={`Select ${q.q_label}`} checked={sel.has(q.id)}
                    onChange={e => { const s = new Set(sel); if (e.target.checked) s.add(q.id); else s.delete(q.id); setSel(s) }} />}</td>
                  <td className={cell}>{q.label}</td><td className={cell}><b>{q.q_label}</b></td>
                  <td className={cell}>{q.from_label ?? pg.label(q.from_stage)}{q.escalated_from && <div className="text-xs text-muted">raised to PM by {pg.label(q.escalated_from)}</div>}</td>
                  <td className={cell}>{q.location}</td>
                  <td className={`${cell} max-w-[420px]`}>{q.text}{q.stage_response && <div className="text-xs text-muted">{q.stage_response}</div>}</td>
                  <td className={cell}><QueryStatusPill status={q.status} /></td>
                  <td className={`${cell} min-w-[260px]`}>
                    <div className="flex gap-1">
                      <input aria-label="Customer's answer" className={inputCls} value={answers[q.id] ?? ''} onChange={e => setAnswers({ ...answers, [q.id]: e.target.value })} placeholder="Customer's answer" />
                      <Button size="sm" onClick={() => resolve(q)}>Resolve</Button>
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </section>
      )}

      <section className="rounded-lg border border-border bg-card p-4">
        <h2 className="mb-2 font-bold">Raise a query</h2>
        <div className="grid gap-2 md:grid-cols-[120px_180px_180px_160px_1fr_auto] md:items-end">
          <label className="grid gap-1 text-xs font-semibold text-muted">Chapter
            {chapters.length ? (
              <select className={inputCls} value={nq.chapter} onChange={e => pickChapter(e.target.value)} aria-label="Chapter">
                <option value="">Select chapter…</option>
                {chapters.map(c => (
                  <option key={c.chapter} value={c.chapter}>
                    {c.label.replace(/^.*? - /, '')}{c.title ? ` · ${c.title}` : ''}{c.stage_name ? ` (${c.stage_name}${c.form_stage && !pg.legacy ? ` · ${pg.label(c.form_stage)}` : ''})` : ''}
                  </option>
                ))}
              </select>
            ) : (
              <input className={inputCls} value={nq.chapter} onChange={e => setNq({ ...nq, chapter: e.target.value })}
                placeholder={chaptersQ.isLoading ? 'Loading…' : '01 / Ch 01 - Art'} title="No chapters uploaded yet: type the chapter" />
            )}
          </label>
          <label className="grid gap-1 text-xs font-semibold text-muted">From stage<select className={inputCls} value={fromValue} onChange={e => pickFrom(e.target.value)} title={pg.hint(fromValue)}>{fromOptions.map(s => <option key={s} value={s} title={pg.hint(s)}>{pg.label(s)}{picked?.form_stage === s ? ' (current)' : ''}</option>)}</select></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">To stage<select className={inputCls} value={toValue} onChange={e => setNq({ ...nq, from_stage: fromValue, to_stage: e.target.value })} disabled={picked && !toOptions.length} title={pg.hint(toValue)}>
            {picked && !toOptions.length && <option value="">No route from {pg.label(fromValue)}</option>}
            <GroupOptions pg={pg} keys={toOptions.filter(s => s !== '*')} />
          </select></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">Location<input className={inputCls} value={nq.location} onChange={e => setNq({ ...nq, location: e.target.value })} /></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">Query<input className={inputCls} value={nq.text} onChange={e => setNq({ ...nq, text: e.target.value })} /></label>
          <Button onClick={raise} disabled={!nq.chapter.trim() || !nq.text.trim() || !toValue}>+ Raise</Button>
        </div>
        <p className="mt-1 text-xs text-muted">
          {chapters.length ? `${chapters.length} chapters from the uploaded files. Picking a chapter sets From to its current stage; To lists only the routes allowed for that chapter (From → To matrix).`
            : 'No chapters uploaded yet: type the chapter. Only routes switched on in the From → To matrix are accepted.'}
        </p>
      </section>

      <section className="rounded-lg border border-border bg-card p-4">
        <div className="mb-2 flex items-center justify-between"><h2 className="font-bold">Query Form – all chapters</h2><span className="flex items-center gap-2 text-xs text-muted">{rm.size > 0 && <Button size="sm" variant="danger" onClick={() => removeQueries([...rm])}>Remove selected ({rm.size})</Button>}{shown.length} of {all.length} rows</span></div>
        <div className="max-h-[60vh] overflow-auto rounded-lg border border-border">
          <table className="w-max min-w-full border-collapse text-sm">
            <thead>
              <tr>{['#', 'Chapter', 'Q#', 'From', 'To', 'Location', 'Query', 'Raised by', 'Status', 'Stage response', 'Customer answer', ''].map(h => <th key={h} className={head}>{h}</th>)}</tr>
              <tr>
                <th className={head} />
                <th className={head}><input aria-label="Filter chapter" className={inputCls} value={f.chapter} onChange={e => setF({ ...f, chapter: e.target.value })} placeholder="Filter" /></th>
                <th className={head} />
                <th className={head}><select aria-label="Filter from" className={inputCls} value={f.from} onChange={e => setF({ ...f, from: e.target.value })}><option value="">All</option><GroupOptions pg={pg} /></select></th>
                <th className={head}><select aria-label="Filter to" className={inputCls} value={f.to} onChange={e => setF({ ...f, to: e.target.value })}><option value="">All</option><GroupOptions pg={pg} /></select></th>
                <th className={head} />
                <th className={head}><input aria-label="Filter query" className={inputCls} value={f.text} onChange={e => setF({ ...f, text: e.target.value })} placeholder="Filter" /></th>
                <th className={head} />
                <th className={head}><select aria-label="Filter status" className={inputCls} value={f.status} onChange={e => setF({ ...f, status: e.target.value })}><option value="">All</option>{Object.entries(QUERY_STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></th>
                <th className={head} colSpan={3} />
              </tr>
            </thead>
            <tbody>
              {!shown.length && <tr><td colSpan={12} className="p-6 text-center text-sm text-muted">No queries.</td></tr>}
              {shown.map((q, idx) => (
                <tr key={q.id}>
                  <td className={`${cell} whitespace-nowrap text-center text-xs text-muted`}>
                    {canRemove(q) && <input type="checkbox" className="mr-1 align-middle" aria-label={`Select ${q.label} ${q.q_label}`} checked={rm.has(q.id)}
                      onChange={() => setRm(p => { const n = new Set(p); if (n.has(q.id)) n.delete(q.id); else n.add(q.id); return n })} />}{idx + 1}
                  </td>
                  <td className={cell}>{q.label}</td><td className={cell}><b>{q.q_label}</b></td>
                  <td className={cell}>{q.from_label ?? pg.label(q.from_stage)}</td><td className={cell}>{q.to_label ?? pg.label(q.to_stage)}</td><td className={cell}>{q.location}</td>
                  <td className={`${cell} max-w-[380px] whitespace-pre-wrap`}>{q.text}</td>
                  <td className={`${cell} text-xs`}>{q.raised_by}</td>
                  <td className={cell}><QueryStatusPill status={q.status} /></td>
                  <td className={`${cell} max-w-[280px] text-xs`}>{q.stage_response}{q.responded_by ? ` — ${q.responded_by}` : ''}</td>
                  <td className={`${cell} max-w-[280px] text-xs`}>{q.customer_response}</td>
                  <td className={`${cell} whitespace-nowrap text-xs`}>
                    {q.has_attachment && <a className="text-primary underline" href={projectFormsApi.queryAttachmentUrl(q.id)} target="_blank" rel="noreferrer">📎</a>}
                    {canRemove(q) && <button className="ml-1 px-1 font-bold text-red-600" title="Remove query" aria-label={`Remove ${q.label} ${q.q_label}`} onClick={() => removeQueries([q.id])}>✕</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {sending && <SendDialog projectId={projectId} rows={all.filter(q => sel.has(q.id))} defaultTo={data?.customer_contact ?? ''}
        onClose={() => setSending(false)} onSent={() => { setSel(new Set()); reload() }} />}
    </div>
  )
}

function SendDialog({ projectId, rows, defaultTo, onClose, onSent }: { projectId: string; rows: ProjectQuery[]; defaultTo: string; onClose: () => void; onSent: () => void }) {
  const [to, setTo] = useState(defaultTo)
  const [cc, setCc] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async () => {
    setBusy(true)
    try {
      const r = await projectFormsApi.send(projectId, rows.map(q => q.id), to, cc.split(/[,;\s]+/).filter(Boolean))
      toast.success(`${r.sent} quer${r.sent === 1 ? 'y' : 'ies'} sent to ${to}`)
      onSent(); onClose()
    } catch (e) { toast.error(getApiErrorMessage(e, 'Could not send')) } finally { setBusy(false) }
  }
  return (
    <Modal isOpen onClose={onClose} title="Send queries to customer" size="2xl"
      footer={<div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button onClick={send} disabled={busy || !to.includes('@')}>Send email</Button></div>}>
      <div className="grid gap-3 text-sm">
        <div className="grid grid-cols-2 gap-3">
          <label className="grid gap-1 text-xs font-semibold text-muted">To (PIS customer contact)<input className={inputCls} value={to} onChange={e => setTo(e.target.value)} /></label>
          <label className="grid gap-1 text-xs font-semibold text-muted">CC (you are copied automatically)<input className={inputCls} value={cc} onChange={e => setCc(e.target.value)} placeholder="name@client.com, …" /></label>
        </div>
        <table className="w-full border-collapse text-sm">
          <thead><tr>{['Chapter', 'Q#', 'Location', 'Query'].map(h => <th key={h} className={head}>{h}</th>)}</tr></thead>
          <tbody>{rows.map(q => <tr key={q.id}><td className={cell}>{q.label}</td><td className={cell}>{q.q_label}</td><td className={cell}>{q.location}</td><td className={cell}>{q.text}</td></tr>)}</tbody>
        </table>
        <div className="text-xs text-muted">📎 The same rows are attached as an Excel file.</div>
      </div>
    </Modal>
  )
}

export default ProjectFormsPage
