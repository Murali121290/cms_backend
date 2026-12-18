import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Loader2, Plus, X } from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import {
  API, EcHeader, STATUS_LABEL, bookName, btn, btnPrimary, card, fmtWhen, getJSON, inputCls, pillCls, sendJSON, statusTone,
  type Project,
} from '@/features/ecTool/projects'

interface ClientOpt { id: number; name: string; code: string | null }

/** EC Tool home: every book (project) the user ran, or the team's (client access decides which). */
export function EcProjects() {
  useDocumentTitle('WKH EC Tool — Projects — S4Carlisle CMS')
  const navigate = useNavigate()
  const [scope, setScope] = useState<'me' | 'team'>(() => (localStorage.getItem('ecTool.scope') as 'me' | 'team') || 'me')
  const [rows, setRows] = useState<Project[] | null>(null)
  const [q, setQ] = useState('')
  const [client, setClient] = useState('')
  const [status, setStatus] = useState('')
  const [adding, setAdding] = useState(false)

  const load = () => {
    setRows(null)
    getJSON<Project[]>(`${API}/projects?scope=${scope}`).then(setRows).catch((e) => {
      setRows([])
      toast.error(e.message)
    })
  }
  useEffect(() => {
    localStorage.setItem('ecTool.scope', scope)
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope])

  const clients = useMemo(() => [...new Set((rows ?? []).map((p) => p.client))].sort(), [rows])
  const shown = (rows ?? []).filter((p) => {
    const running = p.last_run?.status === 'running'
    if (client && p.client !== client) return false
    if (status === 'running' ? !running : status && p.status !== status) return false
    const hay = `${p.title} ${p.isbn ?? ''} ${p.client} ${p.author ?? ''}`.toLowerCase()
    return !q || hay.includes(q.toLowerCase())
  })

  return (
    <div className="space-y-4 max-w-[1400px] mx-auto p-6 text-text">
      <EcHeader />
      <div className={card}>
        <div className="flex items-center gap-2 flex-wrap mb-3">
          <div className="inline-flex rounded-lg border border-border overflow-hidden" role="radiogroup" aria-label="Whose projects">
            {(['me', 'team'] as const).map((s) => (
              <button key={s} type="button" role="radio" aria-checked={scope === s} onClick={() => setScope(s)}
                className={`px-3.5 py-1.5 text-sm font-semibold ${scope === s ? 'bg-primary text-white' : 'bg-card hover:text-primary'}`}>
                {s === 'me' ? 'My projects' : 'Team'}
              </button>
            ))}
          </div>
          <input className={`${inputCls} w-64`} placeholder="Search title, ISBN, client…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search projects" />
          <select className={inputCls} value={client} onChange={(e) => setClient(e.target.value)} aria-label="Client">
            <option value="">All clients</option>
            {clients.map((c) => <option key={c}>{c}</option>)}
          </select>
          <select className={inputCls} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="">Any status</option>
            <option value="new">New</option>
            <option value="in_progress">In progress</option>
            <option value="running">Running now</option>
            <option value="complete">Complete</option>
          </select>
          <span className="flex-1" />
          <button type="button" className={btnPrimary} onClick={() => setAdding(true)}><Plus size={16} /> New project</button>
        </div>
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted">
              <tr>
                <th className="px-2 py-2 text-left">Book</th><th className="px-2 py-2 text-left">Client</th><th className="px-2 py-2 text-left">ISBN</th>
                <th className="px-2 py-2 text-right">Batches</th><th className="px-2 py-2 text-right">Chapters</th><th className="px-2 py-2 text-left">Last run</th>
                <th className="px-2 py-2 text-left">Latest output</th><th className="px-2 py-2 text-left">Status</th><th className="px-2 py-2 text-left">Owner</th><th />
              </tr>
            </thead>
            <tbody>
              {rows === null && (
                <tr><td colSpan={10} className="px-2 py-6 text-center text-muted"><Loader2 size={16} className="inline animate-spin" /> Loading…</td></tr>
              )}
              {rows !== null && !shown.length && (
                <tr><td colSpan={10} className="px-2 py-6 text-center text-muted">
                  {rows.length ? 'No projects match.' : scope === 'me' ? 'No projects yet — click “New project”.' : 'No projects for your clients yet.'}
                </td></tr>
              )}
              {shown.map((p) => {
                const running = p.last_run?.status === 'running'
                return (
                  <tr key={p.id} className="border-t border-border cursor-pointer hover:bg-primary/5" onClick={() => navigate(`/ec-tool/projects/${p.id}`)}>
                    <td className="px-2 py-2"><span className="font-semibold">{p.title}</span>{p.edition && <span className="text-muted"> {p.edition}e</span>}</td>
                    <td className="px-2 py-2">{p.client}</td>
                    <td className="px-2 py-2 font-mono text-xs">{p.isbn || '—'}</td>
                    <td className="px-2 py-2 text-right">{p.batches ?? 0}</td>
                    <td className="px-2 py-2 text-right">{p.chapters}{p.expected_chapters ? ` / ${p.expected_chapters}` : ''}</td>
                    <td className="px-2 py-2 whitespace-nowrap">{fmtWhen(p.last_run?.started_at)}</td>
                    <td className="px-2 py-2">
                      {p.latest_version ? (
                        <span>v{p.latest_version}{p.output_stale && <span className={`${pillCls('am')} ml-1`} title="Edited or new chapters since this output">out of date</span>}</span>
                      ) : <span className="text-muted">—</span>}
                    </td>
                    <td className="px-2 py-2">
                      {running ? <span className={pillCls('bl')}><Loader2 size={11} className="animate-spin" /> Running</span>
                        : <span className={pillCls(statusTone(p.status))}>{STATUS_LABEL[p.status]}</span>}
                    </td>
                    <td className="px-2 py-2 whitespace-nowrap">{p.owner_name || '—'}{!p.can_edit && <span className={`${pillCls('gr')} ml-1`}>view only</span>}</td>
                    <td className="px-2 py-2 text-right">
                      {p.can_edit && (
                        <Link to={`/ec-tool/projects/${p.id}/batch`} className={`${btn} !py-1 !px-2 text-xs`} onClick={(e) => e.stopPropagation()}>+ Batch</Link>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {rows !== null && <div className="text-xs text-muted mt-2">{shown.length} project(s) · {scope === 'me' ? 'yours (owner or assignee)' : 'your clients (client access in User details)'}</div>}
      </div>
      {adding && <NewProject projects={rows ?? []} onClose={() => setAdding(false)} onCreated={(p) => navigate(`/ec-tool/projects/${p.id}/batch`)} />}
    </div>
  )
}

function NewProject({ projects, onClose, onCreated }: { projects: Project[]; onClose: () => void; onCreated: (p: Project) => void }) {
  const [clients, setClients] = useState<ClientOpt[]>([])
  const [f, setF] = useState({ client_id: 0, title: '', edition: '', isbn: '', author: '', expected: '', assignee: '', copy: 0 })
  const [tpl, setTpl] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    getJSON<ClientOpt[]>(`${API}/clients`).then((cs) => {
      setClients(cs)
      const wk = cs.find((c) => (c.code || '').toUpperCase() === 'KLUPA02') ?? cs[0]
      if (wk) setF((x) => ({ ...x, client_id: x.client_id || wk.id }))
    }).catch((e) => toast.error(e.message))
  }, [])
  const set = (k: keyof typeof f, v: string | number) => setF((x) => ({ ...x, [k]: v }))
  const create = async () => {
    if (!f.title.trim()) return void toast.error('Give the book title.')
    setBusy(true)
    try {
      const p = await sendJSON<Project>(`${API}/projects`, 'POST', {
        client_id: f.client_id || null, title: f.title, edition: f.edition, isbn: f.isbn, author: f.author,
        expected_chapters: f.expected ? Number(f.expected) : null, assignee: f.assignee, copy_setup_from: f.copy || null,
        // MS LOG / Permissions Log header values (BookDetails keys), used by every output of the project
        setup: { book: { title: f.edition ? `${f.title}, ${f.edition}e` : f.title, editor: f.author, isbn: f.isbn, chapters: f.expected } },
      })
      if (tpl) {
        const fd = new FormData()
        fd.append('file', tpl)
        const res = await fetch(`${API}/projects/${p.id}/template`, { method: 'POST', body: fd })
        if (!res.ok) toast.error('The template could not be saved — the bundled one is used.')
      }
      toast.success('Project created. Add its first batch of chapters.')
      onCreated(p)
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }
  const row = 'grid grid-cols-[150px_1fr] gap-3 items-center'
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-start justify-center pt-16" role="dialog" aria-modal="true" aria-label="New project">
      <div className="bg-card rounded-2xl shadow-xl w-[640px] max-w-[94vw] p-5 space-y-3 text-text">
        <div className="flex items-center"><div className="font-semibold text-lg flex-1">New project</div><button type="button" onClick={onClose} aria-label="Close"><X size={18} /></button></div>
        <p className="text-xs text-muted m-0">One project per book and edition. Book details, setup and template are kept with it and used for every batch.</p>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-client">Client</label>
          <select id="np-client" className={inputCls} value={f.client_id} onChange={(e) => set('client_id', Number(e.target.value))}>
            {clients.map((c) => <option key={c.id} value={c.id}>{c.name}{c.code ? ` (${c.code})` : ''}</option>)}
          </select></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-title">Book title</label><input id="np-title" className={inputCls} value={f.title} onChange={(e) => set('title', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-ed">Edition</label><input id="np-ed" className={`${inputCls} w-24`} value={f.edition} onChange={(e) => set('edition', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-isbn">ISBN</label><input id="np-isbn" className={`${inputCls} w-56`} value={f.isbn} onChange={(e) => set('isbn', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-au">Author / editor</label><input id="np-au" className={inputCls} value={f.author} onChange={(e) => set('author', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-exp">Chapters expected</label><input id="np-exp" type="number" min={0} className={`${inputCls} w-24`} value={f.expected} onChange={(e) => set('expected', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-as">Assign to</label><input id="np-as" className={inputCls} placeholder="(you)" value={f.assignee} onChange={(e) => set('assignee', e.target.value)} /></div>
        <div className={row}><label className="text-sm text-muted" htmlFor="np-copy">Setup</label>
          <select id="np-copy" className={inputCls} value={f.copy} onChange={(e) => set('copy', Number(e.target.value))}>
            <option value={0}>Defaults (words ÷ 250, chapters)</option>
            {projects.map((p) => <option key={p.id} value={p.id}>Copy from: {bookName(p)}</option>)}
          </select></div>
        <div className={row}><span className="text-sm text-muted">Template</span>
          <div className="flex items-center gap-2 text-sm">
            <label className={btn}><input type="file" accept=".xlsx" className="hidden" data-testid="np-template" onChange={(e) => setTpl(e.target.files?.[0] ?? null)} />Choose .xlsx…</label>
            <span className="text-muted">{tpl ? tpl.name : 'Bundled WK MS / Art / Perm Log'}</span>
          </div></div>
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" className={btn} onClick={onClose}>Cancel</button>
          <button type="button" className={btnPrimary} onClick={create} disabled={busy}>{busy ? <Loader2 size={15} className="animate-spin" /> : <Plus size={15} />} Create and add batch 1</button>
        </div>
      </div>
    </div>
  )
}

export default EcProjects
