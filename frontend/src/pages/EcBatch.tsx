import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { CheckCircle2, Loader2, Upload, X } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import {
  API, EcHeader, bookName, btn, btnPrimary, card, fileHash, fmtDur, fmtSize, fmtWhen, getJSON, inputCls, pillCls, sendForm, sendJSON,
  type BatchInfo, type MergeSummary, type Project, type RunInfo,
} from '@/features/ecTool/projects'

const STEPS = [
  ['Upload', 'New chapter files'],
  ['Read', 'Runs on the server'],
  ['Merge', 'Repeats: replace or keep'],
  ['Review & fill', 'Steps 2–4 on all chapters'],
] as const

interface Check { name: string; state: 'same' | 'repeat' | 'new'; msg: string }
const WORD = /\.(docx?|rtf|zip)$/i

/** Add a batch of chapter files to a project: upload → read (background) → merge → workbench. */
export function EcBatch() {
  const { id } = useParams()
  const pid = Number(id)
  const [sp] = useSearchParams()
  const navigate = useNavigate()
  const [project, setProject] = useState<Project | null>(null)
  const [step, setStep] = useState(0)
  const [files, setFiles] = useState<File[]>([])
  const [checks, setChecks] = useState<Record<string, Check>>({})
  const [label, setLabel] = useState('')
  const [ai, setAi] = useState(false)
  const [run, setRun] = useState<RunInfo | null>(null)
  const [batch, setBatch] = useState<BatchInfo | null>(null)
  const [decisions, setDecisions] = useState<Record<string, 'replace' | 'keep'>>({})
  const [merged, setMerged] = useState<MergeSummary | null>(null)
  const [busy, setBusy] = useState(false)
  const pick = useRef<HTMLInputElement>(null)
  const dir = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  useDocumentTitle(`WKH EC Tool — ${project ? project.title : 'Project'} — new batch — S4Carlisle CMS`)

  useEffect(() => {
    getJSON<{ project: Project; batches: BatchInfo[]; runs: RunInfo[] }>(`${API}/projects/${pid}`)
      .then((d) => {
        setProject(d.project)
        const resume = Number(sp.get('b')) || d.batches.find((b) => b.status === 'reading' || b.status === 'review')?.id
        const b = d.batches.find((x) => x.id === resume)
        if (b && (b.status === 'reading' || b.status === 'review')) {
          setBatch(b)
          setRun(d.runs.find((r) => r.batch_id === b.id && r.kind === 'read') ?? null)
          setStep(b.status === 'reading' ? 1 : 2)
        }
      })
      .catch((e) => toast.error(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid])

  // reading: poll the run until it is done or failed
  useEffect(() => {
    if (step !== 1 || !run || run.status !== 'running') return
    const t = setInterval(async () => {
      try {
        const r = await getJSON<RunInfo>(`${API}/runs/${run.id}`)
        setRun(r)
        if (r.batch) setBatch(r.batch)
      } catch {
        /* next tick */
      }
    }, 1500)
    return () => clearInterval(t)
  }, [step, run])

  // conflicts default to Replace
  useEffect(() => {
    const cs = batch?.summary.plan?.conflicts ?? []
    setDecisions((d) => Object.fromEntries(cs.map((c) => [c.key, d[c.key] ?? 'replace'])))
  }, [batch])

  const add = async (list: File[]) => {
    const picked = list.filter((f) => WORD.test(f.name) && !/^~\$/.test(f.name))
    if (!picked.length) return void toast.error('Choose Word chapters (.docx, .doc, .rtf) or a .zip.')
    const keyOf = (f: File) => (f as any).webkitRelativePath || f.name
    const next = [...files.filter((f) => !picked.some((p) => keyOf(p) === keyOf(f))), ...picked]
    setFiles(next)
    try {
      const sums = await Promise.all(picked.map(async (f) => ({ name: keyOf(f), size: f.size, sha256: f.size < 60e6 ? await fileHash(f) : '' })))
      const res = await sendJSON<Check[]>(`${API}/projects/${pid}/precheck`, 'POST', { files: sums })
      setChecks((c) => ({ ...c, ...Object.fromEntries(res.map((x) => [x.name, x])) }))
    } catch {
      /* the real check happens after reading */
    }
  }

  const start = async () => {
    if (!files.length) return
    setBusy(true)
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f, (f as any).webkitRelativePath || f.name))
    fd.append('label', label)
    if (ai) fd.append('ai', 'true')
    try {
      const res = await sendForm<{ batch: BatchInfo; run: RunInfo }>(`${API}/projects/${pid}/batches`, fd)
      setBatch(res.batch)
      setRun(res.run)
      setStep(1)
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }

  const doMerge = async () => {
    if (!batch) return
    setBusy(true)
    try {
      const res = await sendJSON<{ batch: BatchInfo; summary: MergeSummary }>(`${API}/batches/${batch.id}/merge`, 'POST', { decisions })
      setBatch(res.batch)
      setMerged(res.summary)
      setStep(3)
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }

  const discard = async () => {
    if (!batch || !window.confirm(`Discard batch ${batch.n}? Its files stay stored but are not used.`)) return
    try {
      await sendJSON(`${API}/batches/${batch.id}/discard`, 'POST')
      navigate(`/ec-tool/projects/${pid}`)
    } catch (e: any) {
      toast.error(e.message)
    }
  }

  const plan = batch?.summary.plan
  const conflicts = plan?.conflicts ?? []
  const nRep = conflicts.filter((c) => decisions[c.key] !== 'keep').length
  const failed = run?.status === 'failed'
  const nBefore = project?.chapters ?? 0

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto p-6 text-text">
      <EcHeader />
      <div className="text-xs text-muted">
        <Link to="/ec-tool" className="hover:text-primary">Projects</Link> › <Link to={`/ec-tool/projects/${pid}`} className="hover:text-primary">{project ? bookName(project) : '…'}</Link> › {batch ? `Batch ${batch.n}` : 'New batch'}
      </div>
      <div className="grid grid-cols-4 rounded-xl overflow-hidden border border-border">
        {STEPS.map(([t, s], i) => (
          <div key={t} className={`px-4 py-2.5 border-r border-border last:border-r-0 ${i === step ? 'bg-primary text-white' : i < step ? 'bg-emerald-50 dark:bg-emerald-500/10' : 'bg-card'}`}>
            <div className="text-sm font-semibold">{i + 1} · {t}</div>
            <div className={`text-xs ${i === step ? 'text-white/80' : 'text-muted'}`}>{s}</div>
          </div>
        ))}
      </div>

      {step === 0 && (
        <div className={`${card} space-y-3`}>
          <div className="flex items-center gap-3 flex-wrap">
            <div className="font-semibold">New batch</div>
            <input className={`${inputCls} w-80`} placeholder="Label (optional), e.g. Ch 17–24 + revised 9" value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Batch label" />
            <label className="text-sm flex items-center gap-1.5"><input type="checkbox" checked={ai} onChange={(e) => setAi(e.target.checked)} /> AI credit check (Gemini)</label>
          </div>
          <div
            data-testid="batch-drop"
            onDragOver={(e) => { e.preventDefault(); setOver(true) }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); add(Array.from(e.dataTransfer.files)) }}
            className={`border-2 border-dashed rounded-xl p-6 text-center ${over ? 'border-primary bg-primary/5' : 'border-border bg-surface'}`}
          >
            <Upload size={22} className="mx-auto text-muted" />
            <div className="font-semibold mt-1">Drop Word chapters, a folder or a .zip here</div>
            <div className="text-xs text-muted">.docx, .doc, .rtf art manuscripts · the project's setup and template are used</div>
            <div className="flex gap-2 justify-center mt-3">
              <button type="button" className={btn} onClick={() => pick.current?.click()}>Choose files…</button>
              <button type="button" className={btn} onClick={() => dir.current?.click()}>Choose a folder…</button>
            </div>
            <input ref={pick} data-testid="batch-files" type="file" multiple accept=".docx,.doc,.rtf,.zip" className="hidden" onChange={(e) => add(Array.from(e.target.files || []))} />
            <input ref={dir} type="file" multiple className="hidden" {...({ webkitdirectory: '' } as Record<string, string>)} onChange={(e) => add(Array.from(e.target.files || []))} />
          </div>
          {files.length > 0 && (
            <table className="w-full text-sm">
              <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
                <tr><th className="px-2 py-2 text-left">File</th><th className="px-2 py-2 text-right">Size</th><th className="px-2 py-2 text-left">Already in the project?</th><th /></tr>
              </thead>
              <tbody>
                {files.map((f) => {
                  const k = (f as any).webkitRelativePath || f.name
                  const c = checks[k]
                  return (
                    <tr key={k} className="border-t border-border">
                      <td className="px-2 py-1.5 font-mono text-xs">{k}</td>
                      <td className="px-2 py-1.5 text-right whitespace-nowrap">{fmtSize(f.size)}</td>
                      <td className="px-2 py-1.5">
                        {!c ? <span className="text-muted text-xs">checking…</span>
                          : c.state === 'new' ? <span className={pillCls('vi')}>new</span>
                            : <span className={pillCls(c.state === 'same' ? 'gr' : 'am')}>{c.msg}</span>}
                      </td>
                      <td className="px-2 py-1.5 text-right"><button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((x) => x !== f))}><X size={14} /></button></td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
          <div className="text-xs text-muted">The project's setup ({project?.setup?.structure ? ({ ch: 'chapters', sec: 'sections', roll: 'roll-up' } as Record<string, string>)[project.setup.structure] : 'structure from the files'}, MS pages {project?.setup?.msp?.method ?? 'words'} ÷ {project?.setup?.msp?.per_page ?? 250}) is used. Files are stored with the project.</div>
          <div className="flex justify-between">
            <Link to={`/ec-tool/projects/${pid}`} className={btn}>Cancel</Link>
            <button type="button" className={btnPrimary} disabled={!files.length || busy} onClick={start}>
              {busy ? <Loader2 size={15} className="animate-spin" /> : null} Upload and read {files.length || ''} file(s)
            </button>
          </div>
        </div>
      )}

      {step === 1 && run && (
        <div className={`${card} space-y-3`}>
          <div className="font-semibold">{failed ? 'Reading failed' : run.status === 'done' ? 'Files read' : `Reading ${run.files} file(s)`}</div>
          <div className="text-xs text-muted">Started {fmtWhen(run.started_at, true)} by {run.user_name} · you can leave this page: the run continues and shows on the Dashboard.</div>
          <div className="h-2 rounded-full bg-surface border border-border overflow-hidden"><div className={`h-full ${failed ? 'bg-red-500' : 'bg-primary'}`} style={{ width: `${Math.round((run.progress || 0) * 100)}%` }} /></div>
          <div className="flex items-center gap-2 text-sm">
            {run.status === 'running' && <Loader2 size={14} className="animate-spin" />}
            {run.status === 'done' && <CheckCircle2 size={14} className="text-emerald-600" />}
            <span>{run.message}</span><span className="flex-1" /><span className="text-muted text-xs">{fmtDur(run.duration_s)}</span>
          </div>
          {failed && <div className="text-sm text-red-600">{run.error}</div>}
          {run.status === 'done' && (
            <div className="text-sm px-3 py-2 rounded-lg bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
              Finished {fmtWhen(run.finished_at, true)} · <b>{fmtDur(run.duration_s)}</b> · {run.chapters} sheet(s) in this batch · {conflicts.length} already in the project
              {batch?.summary.duplicates?.length ? ` · ${batch.summary.duplicates.length} same file(s) skipped` : ''}
              {plan?.conversion?.errors?.length ? ` · conversion: ${plan.conversion.errors.slice(0, 2).join('; ')}` : ''}
            </div>
          )}
          <div className="flex justify-between">
            {failed ? <button type="button" className={btn} onClick={discard}>Discard batch</button> : <Link to={`/ec-tool/projects/${pid}`} className={btn}>Back to project</Link>}
            <button type="button" className={btnPrimary} disabled={run.status !== 'done'} onClick={() => setStep(2)}>Next: merge →</button>
          </div>
        </div>
      )}

      {step === 2 && batch && plan && (
        <div className={`${card} space-y-3`}>
          <div className="font-semibold">{conflicts.length ? `${conflicts.length} sheet(s) are already in the project` : 'No chapter of this batch is in the project yet'}</div>
          {conflicts.length > 0 && (
            <p className="text-xs text-muted m-0">
              <b>Replace</b>: the new file is used, and your step 2 edits on that sheet are put back where the same figure or row still exists. <b>Keep old</b>: the new file is stored but not used.
            </p>
          )}
          {conflicts.map((c) => (
            <div key={c.key} className="grid grid-cols-1 md:grid-cols-[90px_1fr_1fr_190px] gap-3 items-center border border-border rounded-xl p-3" data-testid={`conflict-${c.sheet}`}>
              <b>{c.sheet}</b>
              <div className="text-xs"><div className="text-muted uppercase tracking-wider text-[10px]">In the project</div>
                {c.old.map((o) => <div key={o.rel}>{o.rel.split('/').pop()} · batch {o.batch ?? '?'} · {o.figs} figs · refs {o.refs ?? '—'}</div>)}</div>
              <div className="text-xs"><div className="text-muted uppercase tracking-wider text-[10px]">This batch</div>
                {c.new.map((o) => <div key={o.rel}>{o.rel.split('/').pop()} · {o.figs} figs · refs {o.refs ?? '—'}</div>)}</div>
              <div className="inline-flex rounded-lg border border-border overflow-hidden" role="radiogroup" aria-label={`${c.sheet}: replace or keep`}>
                {(['replace', 'keep'] as const).map((v) => (
                  <button key={v} type="button" role="radio" aria-checked={decisions[c.key] === v} onClick={() => setDecisions({ ...decisions, [c.key]: v })}
                    className={`px-3 py-1.5 text-sm font-semibold ${decisions[c.key] === v ? 'bg-primary text-white' : 'bg-card hover:text-primary'}`}>{v === 'replace' ? 'Replace' : 'Keep old'}</button>
                ))}
              </div>
            </div>
          ))}
          {conflicts.length > 1 && (
            <div className="flex gap-2">
              <button type="button" className={btn} onClick={() => setDecisions(Object.fromEntries(conflicts.map((c) => [c.key, 'replace'])))}>Replace all</button>
              <button type="button" className={btn} onClick={() => setDecisions(Object.fromEntries(conflicts.map((c) => [c.key, 'keep'])))}>Keep all old</button>
            </div>
          )}
          <div className="grid grid-cols-2 md:grid-cols-5 gap-2 pt-1">
            {([
              ['kept, with your edits', nBefore - nRep - plan.updated_keys.length],
              ['new', plan.new_keys.length],
              ['replaced', nRep],
              ['file added to a sheet', plan.updated_keys.length],
              ['sheets after merge', nBefore + plan.new_keys.length],
            ] as const).map(([l, v]) => (
              <div key={l} className="border border-border rounded-lg px-3 py-2 text-center"><div className="text-xl font-bold">{Math.max(0, v)}</div><div className="text-[11px] text-muted">{l}</div></div>
            ))}
          </div>
          {plan.new_keys.length > 0 && <div className="text-xs text-muted">New: {plan.new_keys.map((k) => plan.sheets[k] ?? k).join(', ')}</div>}
          <div className="flex justify-between">
            <button type="button" className={btn} onClick={discard}>Discard batch</button>
            <button type="button" className={btnPrimary} disabled={busy} onClick={doMerge}>{busy && <Loader2 size={15} className="animate-spin" />} Merge into the project →</button>
          </div>
        </div>
      )}

      {step === 3 && batch && (
        <div className={`${card} space-y-3`}>
          <div className="font-semibold flex items-center gap-2"><CheckCircle2 size={18} className="text-emerald-600" /> Batch {batch.n} merged</div>
          {merged && (
            <div className="flex flex-wrap gap-1">
              {merged.new.map((s) => <span key={'n' + s} className={pillCls('vi')}>{s} new</span>)}
              {merged.replaced.map((s) => <span key={'r' + s} className={pillCls('am')}>{s} replaced</span>)}
              {merged.updated.map((s) => <span key={'u' + s} className={pillCls('bl')}>{s} file added</span>)}
              {merged.kept.length > 0 && <span className={pillCls('gr')}>{merged.kept.length} kept with edits</span>}
            </div>
          )}
          {merged?.lost?.length ? <div className="text-sm text-amber-700">Edits that found no place (listed as flags on the sheet): {merged.lost.join('; ')}</div> : null}
          <p className="text-sm text-muted m-0">Next: review the values of all chapters (step 2), fill the template (step 3) and save the output as the next version (step 4).</p>
          <div className="flex justify-between">
            <Link to={`/ec-tool/projects/${pid}`} className={btn}>Back to project</Link>
            <Link to={`/ec-tool/projects/${pid}/work`} className={btnPrimary}>Open the workbench →</Link>
          </div>
        </div>
      )}
    </div>
  )
}

export default EcBatch
