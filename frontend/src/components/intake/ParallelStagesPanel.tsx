import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CheckCircle2, Clock, Download, Paperclip, Upload } from 'lucide-react'
import { inputsApi, type MaAssignablePerson, type ParallelPayload, type ParallelStage, type ParallelSummary } from '@/api/inputs'
import { getApiErrorMessage } from '@/api/client'
import { toast } from '@/store/useToastStore'
import { Button } from '@/components/ui/Button'
import { useFirstName } from '@/stores/usersStore'

interface Props {
  projectId: number
  batch?: number
  /** MA step of this batch ('done' when MA is complete) — shown in the status strip */
  maStep?: string
  maDoneBy?: string | null
  /** Only this stage's form (opened from its card in the MA step row): no status strip, no tabs */
  stage?: string
  /** After save / complete / assign (the step row refreshes its cards) */
  onChanged?: () => void
}

type FileEdit = { level: string | null; pages: number | null; notes: string }

const SUMMARY_LABEL: Record<string, string> = {
  language: 'Language quality',
  pages_per_day: 'CE pages / day',
  style: 'Style',
  art_count: 'Art count',
  queries: 'Queries to PM',
  notes: 'Notes',
}

/**
 * Inputs page · stages run at the same time as MA on the same input files (Stage Management: "parallel with
 * MA"), e.g. CE assessment (text files, edit level) and Art Analysis (art files, treatment). Planning waits for
 * them (or the PM approves with a reason).
 */
export function ParallelStagesPanel({ projectId, batch, maStep, maDoneBy, stage: onlyStage, onChanged }: Props) {
  const firstName = useFirstName()
  const [data, setData] = useState<ParallelPayload | null>(null)
  const [active, setActive] = useState<string>('')
  const [files, setFiles] = useState<Record<string, Record<number, FileEdit>>>({})
  const [summary, setSummary] = useState<Record<string, ParallelSummary>>({})
  const [busy, setBusy] = useState(false)
  const [people, setPeople] = useState<Record<string, MaAssignablePerson[]>>({})
  const uploadRef = useRef<HTMLInputElement>(null)

  const seed = useCallback((st: ParallelStage) => {
    setFiles(prev => ({
      ...prev,
      [st.stage]: Object.fromEntries(st.files.map(f => [f.file_id, { level: f.level, pages: f.pages, notes: f.notes }])),
    }))
    setSummary(prev => ({ ...prev, [st.stage]: { ...st.summary } }))
  }, [])

  const load = useCallback(async () => {
    try {
      const r = await inputsApi.parallelStages(projectId, batch)
      setData(r)
      r.stages.forEach(seed)
      setActive(a => (onlyStage && r.stages.some(s => s.stage === onlyStage)
        ? onlyStage
        : r.stages.some(s => s.stage === a) ? a : r.stages[0]?.stage || ''))
    } catch {
      setData(null)
    }
  }, [projectId, batch, seed, onlyStage])

  useEffect(() => { void load() }, [load])

  const st = useMemo(() => data?.stages.find(s => s.stage === active) ?? null, [data, active])
  // The stage's team for the Assigned box (only for whoever may assign)
  useEffect(() => {
    if (!st?.can_assign || st.status === 'done' || people[st.stage]) return
    inputsApi.parallelAssignable(projectId, st.stage, batch)
      .then(r => setPeople(p => ({ ...p, [st.stage]: r.people })))
      .catch(() => setPeople(p => ({ ...p, [st.stage]: [] })))
  }, [st?.stage, st?.can_assign, st?.status, projectId, batch, people])
  if (!data || data.stages.length === 0) return null

  const replace = (next: ParallelStage) => {
    setData(d => (d ? { ...d, stages: d.stages.map(s => (s.stage === next.stage ? { ...next } : s)) } : d))
    seed(next)
    onChanged?.()
  }

  const body = (s: ParallelStage) => ({
    files: Object.fromEntries(Object.entries(files[s.stage] || {}).map(([k, v]) => [k, v])),
    summary: summary[s.stage] || {},
  })

  async function save(s: ParallelStage) {
    setBusy(true)
    try {
      replace(await inputsApi.saveParallelStage(projectId, s.stage, body(s), batch))
      toast.success('Saved')
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Could not save'))
    } finally {
      setBusy(false)
    }
  }

  async function complete(s: ParallelStage) {
    setBusy(true)
    try {
      const r = await inputsApi.completeParallelStage(projectId, s.stage, body(s), batch)
      replace(r)
      toast.success(`${s.stage} completed`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, `Could not complete ${s.stage}`))
    } finally {
      setBusy(false)
    }
  }

  async function assignTo(s: ParallelStage, username: string) {
    setBusy(true)
    try {
      replace(await inputsApi.assignParallelStage(projectId, s.stage, username || null, batch))
      toast.success(username ? `${s.stage} assigned to ${firstName(username)}` : `${s.stage} unassigned`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, `Could not assign ${s.stage}`))
    } finally {
      setBusy(false)
    }
  }

  async function upload(s: ParallelStage, f: File) {
    setBusy(true)
    try {
      replace(await inputsApi.uploadParallelAttachment(projectId, s.stage, f, batch))
      toast.success(`${f.name} uploaded`)
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Upload failed'))
    } finally {
      setBusy(false)
    }
  }

  const allDone = data.stages.every(s => s.status === 'done') && maStep === 'done'

  return (
    <div className={`bg-card border rounded-2xl shadow-sm overflow-hidden ${onlyStage ? 'border-primary/40' : 'border-pink-200'}`} data-testid="parallel-stages">
      {/* Status strip: MA + each parallel stage; planning waits for all */}
      {!onlyStage && (<>
      <div className="px-5 py-3 bg-pink-50/50 border-b border-pink-200 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
        <span className="font-bold text-text">Same files, at the same time:</span>
        <span className="inline-flex items-center gap-1">
          {maStep === 'done' ? <CheckCircle2 size={12} className="text-emerald-600" /> : <Clock size={12} className="text-amber-600" />}
          Manuscript Analysis {maStep === 'done' ? `done${maDoneBy ? ` · ${firstName(maDoneBy)}` : ''}` : 'in progress'}
        </span>
        {data.stages.map(s => (
          <span key={s.stage} className="inline-flex items-center gap-1" data-testid={`parallel-status-${s.kind}`}>
            {s.status === 'done' ? <CheckCircle2 size={12} className="text-emerald-600" /> : <Clock size={12} className="text-amber-600" />}
            {s.stage} {s.status === 'done'
              ? `done · ${firstName(s.completed_by || '')}`
              : `· ${s.assignee ? firstName(s.assignee) : 'unassigned'} · due ${s.due}`}
            {s.override && s.status !== 'done' && <span className="text-muted">(PM approved without it)</span>}
          </span>
        ))}
        <span className={`ml-auto px-2 py-0.5 rounded-full border font-semibold ${allDone ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-800 border-amber-200'}`}>
          {allDone ? 'Ready for planning' : 'Planning opens when all are done'}
        </span>
      </div>

      {/* One tab per parallel stage */}
      <div className="px-5 pt-3 flex gap-2 border-b border-border">
        {data.stages.map(s => (
          <button
            key={s.stage}
            type="button"
            onClick={() => setActive(s.stage)}
            className={`px-3 py-1.5 rounded-t-lg text-xs font-semibold border border-b-0 ${s.stage === active ? 'bg-pink-50 border-pink-200 text-pink-800' : 'border-transparent text-muted hover:text-text'}`}
          >
            {s.kind === 'art' ? '🖼' : '✍'} {s.stage}
          </button>
        ))}
      </div>
      </>)}
      {onlyStage && st && (
        <div className="px-5 py-3 border-b border-border flex items-center gap-2 text-sm font-semibold text-text">
          {st.kind === 'art' ? '🖼' : '✍'} {st.stage}
          <span className="text-xs font-normal text-muted">· at the same time as Manuscript Analysis · due {st.due}</span>
        </div>
      )}

      {st && (
        <div className="p-5 space-y-4 text-xs" data-testid={`parallel-form-${st.kind}`}>
          <div className="flex flex-wrap items-center gap-2 text-muted">
            {st.can_assign && st.status !== 'done' ? (
              <label className="inline-flex items-center gap-1.5 bg-surface border border-border rounded-lg px-2.5 py-1" data-testid="parallel-assign">
                <span>Assigned:</span>
                <select
                  value={st.assignee || ''}
                  disabled={busy}
                  onChange={e => void assignTo(st, e.target.value)}
                  aria-label={`Assign ${st.stage}`}
                  className="bg-transparent text-xs font-semibold text-text focus:outline-none"
                >
                  <option value="">Unassigned</option>
                  {st.assignee && !(people[st.stage] || []).some(p => p.username === st.assignee) && (
                    <option value={st.assignee}>{firstName(st.assignee)}</option>
                  )}
                  {(people[st.stage] || []).map(p => (
                    <option key={p.username} value={p.username}>{p.display_name} ({p.open} open)</option>
                  ))}
                </select>
              </label>
            ) : (
              <span>Assigned: <strong className="text-text">{st.assignee ? firstName(st.assignee) : 'Unassigned'}</strong>{st.owner ? ` · owner ${firstName(st.owner)}` : ''}</span>
            )}
            <span>·</span>
            The same {st.kind === 'art' ? 'art' : 'text'} files the MA team has (Project Input/batch{st.batch_no}).
            {st.status === 'done' && <span className="text-emerald-700 font-semibold">Completed — read only.</span>}
            <a href={inputsApi.parallelDownloadUrl(projectId, st.stage, batch)} className="ml-auto inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-border bg-card hover:bg-surface text-text">
              <Download size={12} /> Download all ({st.files.length})
            </a>
          </div>

          <div className="overflow-x-auto border border-border rounded-xl">
            <table className="w-full">
              <thead>
                <tr className="bg-surface text-left text-[10.5px] uppercase text-muted">
                  <th className="px-3 py-2">File (same as MA)</th>
                  <th className="px-3 py-2">Chapter (from MA)</th>
                  {st.kind === 'ce' && <th className="px-3 py-2">Pages</th>}
                  <th className="px-3 py-2">{st.file_label}</th>
                  <th className="px-3 py-2">Notes</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {st.files.length === 0 && (
                  <tr><td colSpan={6} className="px-3 py-3 text-muted">No {st.kind === 'art' ? 'art' : 'text'} files in this batch yet.</td></tr>
                )}
                {st.files.map(f => {
                  const e = files[st.stage]?.[f.file_id] ?? { level: null, pages: null, notes: '' }
                  const set = (patch: Partial<FileEdit>) => setFiles(prev => ({
                    ...prev, [st.stage]: { ...(prev[st.stage] || {}), [f.file_id]: { ...e, ...patch } },
                  }))
                  const ro = !st.can_edit || st.status === 'done'
                  return (
                    <tr key={f.file_id} className="border-t border-border/60">
                      <td className="px-3 py-2 font-medium text-text">{f.filename}</td>
                      <td className="px-3 py-2 text-muted">{f.chapter || '— not mapped yet'}</td>
                      {st.kind === 'ce' && (
                        <td className="px-3 py-2">
                          <input type="number" min={0} disabled={ro} value={e.pages ?? ''} onChange={ev => set({ pages: ev.target.value === '' ? null : Number(ev.target.value) })}
                            className="w-16 h-7 px-1.5 rounded border border-border bg-surface" aria-label={`Pages ${f.filename}`} />
                        </td>
                      )}
                      <td className="px-3 py-2">
                        <div className="inline-flex rounded-lg border border-border overflow-hidden">
                          {st.file_levels.map(lv => (
                            <button key={lv} type="button" disabled={ro} onClick={() => set({ level: lv })}
                              aria-pressed={e.level === lv}
                              className={`px-2 py-1 text-[11px] ${e.level === lv ? 'bg-pink-700 text-white' : 'bg-card text-text hover:bg-surface'} disabled:cursor-not-allowed`}>
                              {lv}
                            </button>
                          ))}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <input disabled={ro} value={e.notes} onChange={ev => set({ notes: ev.target.value })}
                          className="w-full min-w-[160px] h-7 px-2 rounded border border-border bg-surface" aria-label={`Notes ${f.filename}`} />
                      </td>
                      <td className="px-3 py-2">
                        <a href={inputsApi.parallelDownloadUrl(projectId, st.stage, batch, f.file_id)} title="Download" className="text-muted hover:text-text"><Download size={13} /></a>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {/* Summary */}
          <div className="grid grid-cols-1 md:grid-cols-[180px_1fr] gap-x-4 gap-y-2 items-center max-w-3xl">
            <span className="text-muted">Overall level</span>
            <div className="inline-flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-lg border border-border overflow-hidden">
                {st.summary_levels.map(lv => (
                  <button key={lv} type="button" disabled={!st.can_edit || st.status === 'done'}
                    aria-pressed={summary[st.stage]?.level === lv}
                    onClick={() => setSummary(p => ({ ...p, [st.stage]: { ...(p[st.stage] || {}), level: lv } }))}
                    className={`px-2.5 py-1 text-[11px] ${summary[st.stage]?.level === lv ? 'bg-pink-700 text-white' : 'bg-card text-text hover:bg-surface'}`}>
                    {lv}
                  </button>
                ))}
              </div>
              <span className="text-muted">
                from the files: {Object.entries(st.level_counts).filter(([, n]) => n > 0).map(([k, n]) => `${n} ${k}`).join(' · ') || '—'}
              </span>
            </div>
            {st.summary_fields.map(k => {
              const v = (summary[st.stage] as Record<string, unknown> | undefined)?.[k]
              const set = (val: unknown) => setSummary(p => ({ ...p, [st.stage]: { ...(p[st.stage] || {}), [k]: val } }))
              const ro = !st.can_edit || st.status === 'done'
              return [
                <span key={`${k}-l`} className="text-muted">{SUMMARY_LABEL[k] || k}</span>,
                k === 'pages_per_day' || k === 'art_count' ? (
                  <input key={k} type="number" min={0} disabled={ro} value={(v as number | null) ?? ''}
                    onChange={e => set(e.target.value === '' ? null : Number(e.target.value))}
                    className="w-24 h-7 px-2 rounded border border-border bg-surface" aria-label={SUMMARY_LABEL[k]} />
                ) : k === 'queries' || k === 'notes' ? (
                  <textarea key={k} rows={2} disabled={ro} value={(v as string) ?? ''} onChange={e => set(e.target.value)}
                    className="w-full px-2 py-1 rounded border border-border bg-surface" aria-label={SUMMARY_LABEL[k]} />
                ) : (
                  <input key={k} disabled={ro} value={(v as string) ?? ''} onChange={e => set(e.target.value)}
                    className="w-full h-7 px-2 rounded border border-border bg-surface" aria-label={SUMMARY_LABEL[k]} />
                ),
              ]
            })}
            <span className="text-muted">{st.kind === 'art' ? 'Art log / samples' : 'Style sheet / edited sample'}</span>
            <div className="flex flex-wrap items-center gap-2">
              {st.attachments.map(a => (
                <a key={a.name} href={inputsApi.parallelAttachmentUrl(projectId, st.stage, a.name, batch)} className="inline-flex items-center gap-1 text-primary hover:underline">
                  <Paperclip size={11} /> {a.name}
                </a>
              ))}
              {st.can_edit && st.status !== 'done' && (
                <>
                  <input ref={uploadRef} type="file" className="hidden" onChange={e => { const f = e.target.files?.[0]; if (f) void upload(st, f); e.target.value = '' }} />
                  <button type="button" onClick={() => uploadRef.current?.click()} className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-border bg-card hover:bg-surface">
                    <Upload size={11} /> Upload
                  </button>
                </>
              )}
            </div>
          </div>

          {st.can_edit && st.status !== 'done' && (() => {
            const missingFiles = st.files.filter(f => !files[st.stage]?.[f.file_id]?.level).length
            const missingLevel = !summary[st.stage]?.level
            const todo = [
              missingFiles ? `${st.file_label.toLowerCase()} for ${missingFiles} file${missingFiles === 1 ? '' : 's'}` : '',
              missingLevel ? 'the overall level' : '',
            ].filter(Boolean)
            return (
              <div className="flex flex-wrap items-center justify-end gap-2">
                {todo.length > 0 && <span className="text-amber-700" data-testid="parallel-todo">To complete, choose {todo.join(' and ')}.</span>}
                <Button size="sm" variant="outline" disabled={busy} onClick={() => save(st)}>Save draft</Button>
                <Button size="sm" disabled={busy || todo.length > 0} onClick={() => complete(st)}>✓ Complete {st.stage}</Button>
              </div>
            )
          })()}
          {!st.can_edit && st.status !== 'done' && (
            <p className="text-muted">Only {st.assignee ? firstName(st.assignee) : (st.owner ? firstName(st.owner) : 'the stage owner')} can fill this in.</p>
          )}
        </div>
      )}
    </div>
  )
}
