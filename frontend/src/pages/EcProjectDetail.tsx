import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Download, Loader2, Pencil, Trash2 } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import {
  API, EcHeader, STATUS_LABEL, bookName, btn, btnPrimary, card, fmtDur, fmtSize, fmtWhen, getJSON, inputCls, pillCls, sendJSON, statusTone,
  type BatchInfo, type ProjectDetail, type StoredFile,
} from '@/features/ecTool/projects'

type Tab = 'batches' | 'chapters' | 'files' | 'outputs' | 'setup'
const FILE_KIND: Record<string, [string, 'bl' | 'vi' | 'ok' | 'am' | 'gr']> = {
  input: ['Word', 'bl'], template: ['Template', 'vi'], output: ['Output', 'ok'], prev_log: ['Previous log', 'vi'], edited: ['Edited Word', 'ok'],
}
const FILE_STATE: Record<string, [string, 'am' | 'gr']> = { replaced: ['Replaced', 'am'], not_used: ['Not used', 'gr'], duplicate: ['Same file', 'gr'] }

export function EcProjectDetail() {
  const { id } = useParams()
  const pid = Number(id)
  const navigate = useNavigate()
  const [d, setD] = useState<ProjectDetail | null>(null)
  const [tab, setTab] = useState<Tab>('batches')
  const [fkind, setFkind] = useState('')
  useDocumentTitle(`WKH EC Tool — ${d ? d.project.title : 'Project'} — S4Carlisle CMS`)

  const load = () => getJSON<ProjectDetail>(`${API}/projects/${pid}`).then(setD).catch((e) => toast.error(e.message))
  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid])
  // a batch being read: refresh until it finishes
  const running = d?.runs.some((r) => r.status === 'running')
  useEffect(() => {
    if (!running) return
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running])

  if (!d) {
    return <div className="max-w-[1400px] mx-auto p-6 space-y-4"><EcHeader /><div className="text-muted"><Loader2 size={16} className="inline animate-spin" /> Loading…</div></div>
  }
  const p = d.project
  const outputs = d.files.filter((f) => f.role === 'output').sort((a, b) => (b.version ?? 0) - (a.version ?? 0))
  const latest = outputs[0]
  const open = d.batches.find((b) => b.status === 'reading' || b.status === 'review')
  const pct = p.expected_chapters ? Math.min(100, Math.round((100 * p.chapters) / p.expected_chapters)) : null
  const runOf = (b: BatchInfo) => d.runs.find((r) => r.batch_id === b.id && r.kind === 'read')
  const shownFiles = d.files.filter((f) => !fkind || (fkind === 'old' ? f.state !== 'active' : f.role === fkind && f.state === 'active'))
  const nOf = (bid: number | null) => d.batches.find((b) => b.id === bid)?.n

  const remove = async () => {
    if (!window.confirm(`Delete the project “${bookName(p)}”? It is hidden from the lists; its runs stay on the dashboard.`)) return
    try {
      await sendJSON(`${API}/projects/${pid}`, 'DELETE')
      toast.success('Project deleted.')
      navigate('/ec-tool')
    } catch (e: any) {
      toast.error(e.message)
    }
  }

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto p-6 text-text">
      <EcHeader />
      <div className={`${card} flex gap-5 flex-wrap`}>
        <div className="flex-1 min-w-[320px]">
          <div className="text-xs text-muted"><Link to="/ec-tool" className="hover:text-primary">Projects</Link> › {p.title}</div>
          <h2 className="text-lg font-bold m-0 mt-1 flex items-center gap-2 flex-wrap">
            {bookName(p)} <span className={pillCls(statusTone(p.status))}>{STATUS_LABEL[p.status]}</span>
            {!p.can_edit && <span className={pillCls('gr')}>view only</span>}
          </h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-x-6 gap-y-1 mt-2 text-sm">
            {([
              ['Client', `${p.client}${p.client_code ? ` (${p.client_code})` : ''}`], ['ISBN', p.isbn || '—'], ['Author', p.author || '—'], ['Owner', p.owner_name || '—'],
              ['Chapters', `${p.chapters}${p.expected_chapters ? ` of ${p.expected_chapters} expected` : ''}`], ['Batches', String(p.batches ?? 0)],
              ['Latest output', latest ? `v${latest.version} · ${fmtWhen(latest.created_at)}` : '—'], ['Assigned to', p.assignee || '—'],
            ] as const).map(([k, v]) => (
              <div key={k}><div className="text-[11px] uppercase tracking-wider text-muted">{k}</div><div className={k === 'ISBN' ? 'font-mono' : ''}>{v}</div></div>
            ))}
          </div>
          {pct != null && (
            <div className="mt-3 max-w-md">
              <div className="h-2 rounded-full bg-surface border border-border overflow-hidden"><div className="h-full bg-primary" style={{ width: `${pct}%` }} /></div>
              <div className="text-xs text-muted mt-0.5">{p.chapters} / {p.expected_chapters} chapters logged</div>
            </div>
          )}
          {p.output_stale && p.latest_version > 0 && (
            <div className="text-sm mt-3 px-3 py-2 rounded-lg bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              Chapters or values changed after output v{p.latest_version}. Open the workbench and fill the template again to save v{p.latest_version + 1}.
            </div>
          )}
        </div>
        <div className="flex flex-col gap-2 min-w-[220px]">
          {p.can_edit && (open ? (
            <Link to={`/ec-tool/projects/${pid}/batch?b=${open.id}`} className={btnPrimary}>Continue batch {open.n} ({open.status === 'reading' ? 'reading' : 'merge waiting'})</Link>
          ) : (
            <Link to={`/ec-tool/projects/${pid}/batch`} className={btnPrimary}>+ Add batch {(d.batches[0]?.n ?? 0) + 1} (new chapters)</Link>
          ))}
          <Link to={`/ec-tool/projects/${pid}/work`} className={`${btn} justify-center ${!p.chapters ? 'pointer-events-none opacity-50' : ''}`}>
            <Pencil size={14} /> {p.can_edit ? 'Open workbench (steps 2–4)' : 'View values'}
          </Link>
          {latest && <a className={`${btn} justify-center`} href={`${API}/files/${latest.id}`}><Download size={14} /> Download latest (v{latest.version})</a>}
          {p.can_edit && <button type="button" className={`${btn} justify-center text-red-600`} onClick={remove}><Trash2 size={14} /> Delete project</button>}
        </div>
      </div>

      <div className={card}>
        <div className="flex gap-1 border-b border-border mb-3" role="tablist">
          {([
            ['batches', `Batches (${d.batches.length})`], ['chapters', `Chapters (${d.chapters.length})`], ['files', `Files (${d.files.length})`],
            ['outputs', `Outputs (${outputs.length})`], ['setup', 'Setup'],
          ] as const).map(([k, l]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              className={`px-3 py-2 text-sm font-semibold border-b-2 -mb-px ${tab === k ? 'border-primary text-primary' : 'border-transparent text-muted'}`}>{l}</button>
          ))}
        </div>

        {tab === 'batches' && (
          <div className="border-l-2 border-border ml-2 pl-5 space-y-4">
            {!d.batches.length && <div className="text-sm text-muted">No batches yet.</div>}
            {d.batches.map((b) => {
              const r = runOf(b)
              const m = b.summary.merge
              return (
                <div key={b.id} className="relative">
                  <span className={`absolute -left-[27px] top-1 w-3 h-3 rounded-full border-2 ${b.status === 'merged' ? 'bg-emerald-600 border-emerald-600' : 'bg-card border-primary'}`} />
                  <div className="flex items-center gap-2 flex-wrap">
                    <b>Batch {b.n}</b>{b.label && <span className="text-muted">— {b.label}</span>}
                    <span className={pillCls(statusTone(b.status))}>{{ reading: 'Reading', review: 'Merge waiting', merged: 'Merged', failed: 'Failed', discarded: 'Discarded' }[b.status]}</span>
                    {b.output_version && <span className={pillCls('vi')}>made output v{b.output_version}</span>}
                    {(b.status === 'review' || b.status === 'reading') && p.can_edit && <Link className="text-sm text-primary underline" to={`/ec-tool/projects/${pid}/batch?b=${b.id}`}>open</Link>}
                  </div>
                  <div className="text-xs text-muted mt-0.5">
                    Run by {b.user_name || '—'} · started {fmtWhen(r?.started_at, true)} · finished {r?.finished_at ? fmtWhen(r.finished_at, true) : '—'} · <b>{fmtDur(r?.duration_s)}</b> · {b.files} file(s)
                    {b.summary.duplicates?.length ? ` · ${b.summary.duplicates.length} same file(s) not read again` : ''}
                  </div>
                  {r?.error && <div className="text-xs text-red-600 mt-0.5">{r.error}</div>}
                  {m && (
                    <div className="flex flex-wrap gap-1 mt-1.5">
                      {m.new.map((s) => <span key={'n' + s} className={pillCls('vi')}>{s} new</span>)}
                      {m.replaced.map((s) => <span key={'r' + s} className={pillCls('am')}>{s} replaced</span>)}
                      {m.updated.map((s) => <span key={'u' + s} className={pillCls('bl')}>{s} file added</span>)}
                      {m.kept.length > 0 && <span className={pillCls('gr')}>{m.kept.length} kept with edits</span>}
                    </div>
                  )}
                  {m?.lost?.length ? <div className="text-xs text-amber-700 mt-1">Edits that found no place: {m.lost.join('; ')}</div> : null}
                </div>
              )
            })}
            <div className="text-xs text-muted">Project created {fmtWhen(p.created_at)} by {p.owner_name || '—'}</div>
          </div>
        )}

        {tab === 'chapters' && (
          <div className="overflow-auto">
            <table className="w-full text-sm">
              <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
                <tr><th className="px-2 py-2 text-left">Sheet</th><th className="px-2 py-2 text-left">Title</th><th className="px-2 py-2 text-left">Batch</th><th className="px-2 py-2 text-left">File(s)</th>
                  <th className="px-2 py-2 text-right">MSP</th><th className="px-2 py-2 text-right">Refs</th><th className="px-2 py-2 text-right">Tables</th><th className="px-2 py-2 text-right">Item 1</th>
                  <th className="px-2 py-2 text-right">Figs</th><th className="px-2 py-2 text-right">Perms</th><th className="px-2 py-2 text-right">Open flags</th><th className="px-2 py-2 text-left">Review</th></tr>
              </thead>
              <tbody>
                {d.chapters.map((c) => (
                  <tr key={c.sheet} className="border-t border-border">
                    <td className="px-2 py-1.5 whitespace-nowrap">{c.sheet}</td><td className="px-2 py-1.5">{c.title}</td>
                    <td className="px-2 py-1.5 whitespace-nowrap">{c.batch ?? '—'}{c.origin === 'replaced' && <span className={`${pillCls('am')} ml-1`}>replaced</span>}</td>
                    <td className="px-2 py-1.5 text-xs font-mono">{c.files.map((f) => f.split('/').pop()).join(', ')}</td>
                    <td className="px-2 py-1.5 text-right">{c.msp ?? '—'}</td><td className="px-2 py-1.5 text-right">{c.refs ?? '—'}</td><td className="px-2 py-1.5 text-right">{c.tables ?? '—'}</td>
                    <td className="px-2 py-1.5 text-right">{c.boxes}</td><td className="px-2 py-1.5 text-right">{c.figs}</td><td className="px-2 py-1.5 text-right">{c.perms}</td>
                    <td className="px-2 py-1.5 text-right">{c.flags ? <span className={pillCls('am')}>{c.flags}</span> : '—'}</td>
                    <td className="px-2 py-1.5 whitespace-nowrap">
                      {c.pkey && <Link to={`/ec-tool/projects/${pid}/review/${encodeURIComponent(c.pkey)}`} className="text-primary text-xs font-semibold">Review</Link>}
                      {c.reviewed && <span className={`${pillCls('ok')} ml-1`} title={`by ${c.reviewed.by}`}>reviewed</span>}
                    </td>
                  </tr>
                ))}
                {!d.chapters.length && <tr><td colSpan={12} className="px-2 py-4 text-muted">No chapters yet — add a batch.</td></tr>}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'files' && (
          <div className="space-y-2">
            <div className="inline-flex rounded-lg border border-border overflow-hidden">
              {([['', 'All'], ['input', 'Word files'], ['template', 'Template'], ['output', 'Outputs'], ['old', 'Replaced / not used']] as const).map(([k, l]) => (
                <button key={k} type="button" onClick={() => setFkind(k)} className={`px-3 py-1.5 text-xs font-semibold ${fkind === k ? 'bg-primary text-white' : 'bg-card hover:text-primary'}`}>{l}</button>
              ))}
            </div>
            <FileTable files={shownFiles} batchN={nOf} />
            <div className="text-xs text-muted">Stored on the CMS server in the project's folder. Replaced and not-used files are kept, not used.</div>
          </div>
        )}

        {tab === 'outputs' && (
          <table className="w-full text-sm">
            <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
              <tr><th className="px-2 py-2 text-left">Version</th><th className="px-2 py-2 text-left">File</th><th className="px-2 py-2 text-left">After batch</th><th className="px-2 py-2 text-left">When</th><th className="px-2 py-2 text-left">What changed</th><th /></tr>
            </thead>
            <tbody>
              {outputs.map((f, i) => (
                <tr key={f.id} className="border-t border-border align-top">
                  <td className="px-2 py-2 whitespace-nowrap"><b>v{f.version}</b>{i === 0 && <span className={`${pillCls('ok')} ml-1`}>latest</span>}</td>
                  <td className="px-2 py-2 font-mono text-xs">{f.name}</td>
                  <td className="px-2 py-2">{f.note?.batch ?? nOf(f.batch_id) ?? '—'}</td>
                  <td className="px-2 py-2 whitespace-nowrap">{fmtWhen(f.created_at)}</td>
                  <td className="px-2 py-2 text-xs"><Changes now={f.note?.figures} prev={f.note?.previous} /></td>
                  <td className="px-2 py-2"><a className={`${btn} !py-1 !px-2`} href={`${API}/files/${f.id}`} aria-label={`Download v${f.version}`}><Download size={13} /></a></td>
                </tr>
              ))}
              {!outputs.length && <tr><td colSpan={6} className="px-2 py-4 text-muted">No output yet — open the workbench and fill the template.</td></tr>}
            </tbody>
          </table>
        )}

        {tab === 'setup' && <SetupTab d={d} onSaved={load} />}
      </div>
    </div>
  )
}

function Changes({ now, prev }: { now?: Record<string, number>; prev?: Record<string, number> | null }) {
  if (!now) return <span className="text-muted">—</span>
  const items: [string, string][] = [['sheets', 'chapter sheets'], ['msp', 'MS pages'], ['figures', 'figures'], ['perms', 'permission rows'], ['flags', 'open flags']]
  if (!prev) return <span>First output: {items.map(([k, l]) => `${now[k]} ${l}`).join(' · ')}</span>
  const diff = items.filter(([k]) => now[k] !== prev[k]).map(([k, l]) => {
    const dlt = Math.round((now[k] - prev[k]) * 100) / 100
    return `${l} ${prev[k]} → ${now[k]} (${dlt > 0 ? '+' : ''}${dlt})`
  })
  return <span>{diff.length ? diff.join(' · ') : 'Same counts as the previous version (values edited)'}</span>
}

function FileTable({ files, batchN }: { files: StoredFile[]; batchN: (id: number | null) => number | undefined }) {
  return (
    <table className="w-full text-sm">
      <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
        <tr><th className="px-2 py-2 text-left">File</th><th className="px-2 py-2 text-left">Kind</th><th className="px-2 py-2 text-left">Batch</th><th className="px-2 py-2 text-right">Size</th><th className="px-2 py-2 text-left">Stored</th><th /></tr>
      </thead>
      <tbody>
        {files.map((f) => {
          const [kl, kt] = FILE_KIND[f.role] ?? [f.role, 'gr']
          const st = FILE_STATE[f.state]
          return (
            <tr key={f.id} className={`border-t border-border ${f.state !== 'active' ? 'text-muted' : ''}`}>
              <td className="px-2 py-1.5 font-mono text-xs" title={f.rel}>{f.rel}</td>
              <td className="px-2 py-1.5"><span className={pillCls(kt)}>{kl}{f.version ? ` v${f.version}` : ''}</span>{st && <span className={`${pillCls(st[1])} ml-1`} title={typeof f.note === 'string' ? f.note : ''}>{st[0]}</span>}</td>
              <td className="px-2 py-1.5">{batchN(f.batch_id) ?? '—'}</td>
              <td className="px-2 py-1.5 text-right whitespace-nowrap">{fmtSize(f.size)}</td>
              <td className="px-2 py-1.5 whitespace-nowrap">{fmtWhen(f.created_at)}</td>
              <td className="px-2 py-1.5"><a className={`${btn} !py-1 !px-2`} href={`${API}/files/${f.id}`} aria-label={`Download ${f.name}`}><Download size={13} /></a></td>
            </tr>
          )
        })}
        {!files.length && <tr><td colSpan={6} className="px-2 py-4 text-muted">No files.</td></tr>}
      </tbody>
    </table>
  )
}

function SetupTab({ d, onSaved }: { d: ProjectDetail; onSaved: () => void }) {
  const p = d.project
  const [f, setF] = useState({ title: p.title, edition: p.edition ?? '', isbn: p.isbn ?? '', author: p.author ?? '', expected: p.expected_chapters ? String(p.expected_chapters) : '', assignee: p.assignee ?? '', status: p.status })
  const [busy, setBusy] = useState(false)
  const tpl = d.files.find((x) => x.role === 'template' && x.state === 'active')
  const s = p.setup || {}
  const save = async () => {
    setBusy(true)
    try {
      await sendJSON(`${API}/projects/${p.id}`, 'PATCH', { title: f.title, edition: f.edition, isbn: f.isbn, author: f.author,
        expected_chapters: f.expected ? Number(f.expected) : null, assignee: f.assignee, status: f.status })
      toast.success('Saved.')
      onSaved()
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }
  const upload = async (file: File | undefined) => {
    if (!file) return
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch(`${API}/projects/${p.id}/template`, { method: 'POST', body: fd })
    if (res.ok) {
      toast.success('Template replaced — the next output uses it.')
      onSaved()
    } else toast.error('The template could not be saved.')
  }
  const row = 'grid grid-cols-[200px_1fr] gap-3 items-center'
  const ro = !p.can_edit
  return (
    <div className="space-y-2 max-w-3xl">
      {([['title', 'Book title'], ['edition', 'Edition'], ['isbn', 'ISBN'], ['author', 'Author / editor'], ['expected', 'Chapters expected'], ['assignee', 'Assigned to']] as const).map(([k, l]) => (
        <div key={k} className={row}><label className="text-sm text-muted" htmlFor={`su-${k}`}>{l}</label>
          <input id={`su-${k}`} className={inputCls} disabled={ro} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>
      ))}
      <div className={row}><label className="text-sm text-muted" htmlFor="su-status">Status</label>
        <select id="su-status" className={`${inputCls} w-48`} disabled={ro} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value as typeof f.status })}>
          <option value="new">New</option><option value="in_progress">In progress</option><option value="complete">Complete</option>
        </select></div>
      <div className={row}><span className="text-sm text-muted">MS pages / structure</span>
        <span className="text-sm">{s.msp?.method ? `${s.msp.method} ÷ ${s.msp.per_page ?? ''}` : 'words ÷ 250'}, round {s.msp?.round === 0 ? 'none' : s.msp?.round === 2 ? 'half' : s.msp?.round === 4 ? 'quarter' : 'whole page'} · {({ ch: 'chapters', sec: 'sections', roll: 'roll-up' } as Record<string, string>)[s.structure] ?? 'detected from the files'} <span className="text-muted">(changed in the workbench, step 1)</span></span></div>
      <div className={row}><span className="text-sm text-muted">Template</span>
        <span className="text-sm flex items-center gap-2">{tpl ? tpl.name : 'Bundled WK MS / Art / Perm Log'}
          {!ro && <label className={btn}><input type="file" accept=".xlsx" className="hidden" onChange={(e) => upload(e.target.files?.[0])} />Replace…</label>}</span></div>
      {!ro && <div className="pt-2"><button type="button" className={btnPrimary} onClick={save} disabled={busy}>Save</button></div>}
      <div className="text-xs text-muted">Changing the setup or the template marks the latest output out of date; the next fill makes a new version.</div>
    </div>
  )
}

export default EcProjectDetail
