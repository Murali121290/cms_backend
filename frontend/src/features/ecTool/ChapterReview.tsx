// EC Tool chapter review (31-Dec-2026): the chapter's Word file in OnlyOffice next to the tool's result.
// API: app/domains/post_prod/ec_tool/review_api.py. Selection link: frontend/public/ec_oo_plugin (hidden OnlyOffice plugin).
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CheckCircle2, ChevronLeft, ChevronRight, Download, Loader2, RefreshCw, Save, Search } from 'lucide-react'
import { useOnlyOfficeScript } from '@/features/editor/useOnlyOfficeScript'
import { toast } from '@/store/useToastStore'
import { API, btn, btnPrimary, getJSON, inputCls, pillCls, sendJSON, type ProjectDetail } from './projects'

interface Version { id: number; version: number; name: string; by: string; at: string | null; size: number; received: boolean }
interface ReviewFile { rel: string; name: string; versions: Version[]; latest: number }
interface FilesResp { files: ReviewFile[]; can_edit: boolean; reviewed: { by: string; at: string } | null }
interface OOConfig { config: any; onlyoffice_public_url: string; can_edit: boolean; key: string; version: number; latest: number }
interface EditedFile { rel: string; name: string; file_id: number; version: number; by: string; at: string | null }
interface Art { kind?: string; num?: string; label: string; parts?: string; type?: string; note?: string; legend?: string; review?: { by: string } }
interface Perm { type: string; num: string; cap?: string; credit: string; include: boolean; src?: string; review?: { by: string }; edited?: { by: string } }
interface Flag { area: string; msg: string; done?: boolean }
interface Chapter {
  pkey: string; sheet: string; title: string; author: string; msp: number | null; refs: number | null; tables: number | null
  boxes: number; item1_label: string; item2?: number; item2_label?: string; art: Art[]; perms: Perm[]; flags: Flag[]
  ev?: Record<string, { rule?: string; text?: string }>; reviewed?: { by: string; at: string } | null; review_fields?: Record<string, unknown>
  art_removed?: Art[]
}

const FIELDS: { k: keyof Chapter; cell: string; label: string; num?: boolean }[] = [
  { k: 'title', cell: 'H2', label: 'Title' }, { k: 'author', cell: 'H3', label: 'Author(s)' },
  { k: 'msp', cell: 'B6', label: 'MSP', num: true }, { k: 'refs', cell: 'B7', label: 'References', num: true },
  { k: 'tables', cell: 'B8', label: 'Tables', num: true }, { k: 'boxes', cell: 'B9', label: 'Item 1', num: true },
  { k: 'item1_label', cell: 'C9', label: 'Item 1 label' }, { k: 'item2', cell: 'B10', label: 'Item 2 (unnumbered tables)', num: true },
  { k: 'item2_label', cell: 'C10', label: 'Item 2 label' },
]
const ADD_AS: [string, string][] = [
  ['author', 'Author (H3)'], ['title', 'Title (H2)'], ['Figure', 'Figure'], ['perm', 'Permission credit'], ['item2', 'Unnumbered table (Item 2 +1)'],
  ['item1', 'Box (Item 1 +1)'], ['Algorithm', 'Algorithm'], ['Diagram', 'Diagram'], ['Animation', 'Animation'], ['Video', 'Video'], ['UnFig', 'Unnumbered figure'],
  ['Visual abstract', 'Visual abstract'],
]
/** Permission row types: anything the tool missed can be logged by hand (1-Jan-2027). */
export const PERM_KINDS: [string, string][] = [
  ['Figure', 'Figure'], ['Table', 'Table'], ['Box', 'Box'], ['Photo', 'Photo'], ['UnFig', 'Unnumbered figure'], ['Visual abstract', 'Visual abstract'],
  ['Algorithm', 'Algorithm'], ['Diagram', 'Diagram'], ['Animation', 'Animation'], ['Video', 'Video'],
  ['Unnumbered table', 'Unnumbered table'], ['Unnumbered box', 'Unnumbered box'], ['Other', 'Other feature'],
]
const ART_PERM = ['UnFig', 'Visual abstract', 'Algorithm', 'Diagram', 'Animation', 'Video']
const UNNUM = ['UnFig', 'Unnumbered table', 'Unnumbered box']
/** 1.3 · 2.2-1 · 1.1.1, with an optional 'Figure' / 'Table' word in front */
export const PERM_NUM = /^\s*(fig(?:ure)?\.?|table|box|photo)?\s*(\d+(?:\s*[.\-\u2013]\s*\d+){1,2}[A-Za-z]?)?\s*$/i
/** The (type, number) the log shows for a row added in review, as the server writes it (blank = unnumbered, numbered by the server). */
export function permKey(kind: string, num: string): { type: string; num: string } {
  if (kind === 'Unnumbered table') return { type: 'Table', num: `Unnum table ${num}` }
  if (kind === 'Unnumbered box') return { type: 'Box', num: `Unnum box ${num}` }
  if (ART_PERM.includes(kind)) return { type: 'Figure', num: `${kind} ${num}` }
  if (kind === 'Other') return { type: 'Other feature', num }
  return { type: kind, num }
}
type Tab = 'details' | 'art' | 'perms'

/** A first guess at what the selected text is, from its shape. */
const sameNum = (a: string, b: string) => String(a).replace(/[\s\-\u2013]/g, '.').toLowerCase() === String(b).replace(/[\s\-\u2013]/g, '.').toLowerCase()
/** '(From Selvester RH … Association.)' → 'From Selvester RH … Association.' (one wrapping pair only) */
export const unwrap = (t: string) => { const m = t.trim().match(/^\(([\s\S]*)\)(\.?)$/); return m && !/[()]/.test(m[1]) ? m[1].trim() : t.trim() }

const CREDIT_AT = /(?:^|[.;:)\]]\s+|\(\s*)((?:reprinted|reproduced|adapted|modified|redrawn|derived|reused|used with|courtesy|source|data from|from|image (?:originally|created)|originally published|with permission|©|copyright)\b[\s\S]*)$/i

/** A selected legend split into the four permission fields: 'Figure 1.3 Caption. From …' → Figure / 1.3 / Caption. / From … */
export function splitLegend(text: string): { type: string; num: string; cap: string; credit: string } {
  let t = text.replace(/\u00a0/g, ' ').replace(/^(?:\s*<[^>]*>)+/, '').trim()
  let type = '', num = ''
  const m = t.match(/^(fig(?:ure)?\.?|table|box|photo)\s*(\d+(?:\s*[.\-\u2013]\s*\d+){1,2}[A-Za-z]?)\s*[.:]?\s*/i)
  if (m) {
    const w = m[1].toLowerCase()
    type = w.startsWith('fig') ? 'Figure' : w[0].toUpperCase() + w.slice(1)
    num = m[2].replace(/\s+/g, '')
    t = t.slice(m[0].length)
  }
  const c = t.match(CREDIT_AT)
  if (c) {
    const credit = c[1].replace(/\)\s*$/, '').trim()
    return { type, num, cap: t.slice(0, c.index! + c[0].length - c[1].length).replace(/\(\s*$/, '').trim(), credit }
  }
  return m ? { type, num, cap: t.trim(), credit: '' } : { type, num, cap: '', credit: t.trim() }
}

export function guessKind(text: string): string {
  const t = text.trim()
  if (/^(?:<[^>]*>\s*)*fig(?:ure)?\.?\s*\d/i.test(t)) return 'Figure'
  if (/^(?:<[^>]*>\s*)*algorithm\s*\d/i.test(t)) return 'Algorithm'
  if (/^(?:<[^>]*>\s*)*diagram\s*\d/i.test(t)) return 'Diagram'
  if (/\banimation\s*\d/i.test(t)) return 'Animation'
  if (/\bvideo\s*\d/i.test(t)) return 'Video'
  if (/\b(?:from|adapted|modified|reprinted|reproduced|courtesy|derived|reused)\b|©|copyright|permission/i.test(t)) return 'perm'
  if (t.length < 160 && !/\d/.test(t) && /^[A-Z][\w.'’-]+(?:\s+[A-Z][\w.'’-]*)+(?:\s*(?:,|and|&)\s*[A-Z][\w.'’-]+(?:\s+[A-Z][\w.'’-]*)*)*$/.test(t)) return 'author'
  return 'title'
}
const numFrom = (t: string) => (t.match(/(\d+(?:\s*[.\-–]\s*\d+){1,2})/)?.[1] || '').replace(/\s+/g, '').replace('–', '-')
const partsFrom = (t: string) => {
  const found = new Set<string>()
  for (const m of t.matchAll(/(?:^|[\s(;])([A-H])(?=[.:)]\s|[.:)]$|,\s)/g)) found.add(m[1])
  let last = ''
  for (const c of 'ABCDEFGH') { if (found.has(c)) last = c; else break }
  return last && last !== 'A' ? `A-${last}` : ''
}
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '')

/** Commands to the hidden plugin inside OnlyOffice (same origin: BroadcastChannel). */
function pluginSend(msg: Record<string, unknown>) {
  try {
    const bc = new BroadcastChannel('ec-review')
    bc.postMessage({ ...msg, target: 'ec-oo-plugin' })
    bc.close()
  } catch {
    /* no BroadcastChannel: 'show' does nothing, the rest still works */
  }
}

function Editor({ fid, mode, onReady }: { fid: number; mode: 'view' | 'edit'; onReady: (c: OOConfig) => void }) {
  const [cfg, setCfg] = useState<OOConfig | null>(null)
  const [err, setErr] = useState('')
  const holder = `ec-review-oo-${fid}-${mode}`
  const ed = useRef<any>(null)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    setCfg(null)
    setErr('')
    getJSON<OOConfig>(`${API}/review/files/${fid}/onlyoffice-config?mode=${mode}`)
      .then((c) => { setCfg(c); onReady(c) })
      .catch((e) => setErr(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fid, mode])
  const { loaded, error } = useOnlyOfficeScript(cfg ? `${cfg.onlyoffice_public_url}/web-apps/apps/api/documents/api.js` : '')
  useEffect(() => {
    const outer = box.current
    if (!loaded || !cfg || !window.DocsAPI || !outer) return
    // OnlyOffice replaces its placeholder with an iframe: the placeholder is created here, outside React's
    // tree, so React never tries to remove a node OnlyOffice already swapped out (the 'removeChild' crash)
    const slot = document.createElement('div')
    slot.id = holder
    outer.appendChild(slot)
    try {
      ed.current = new window.DocsAPI.DocEditor(holder, { ...cfg.config, width: '100%', height: '100%' })
    } catch (e: any) {
      setErr(String(e?.message || e))
    }
    return () => {
      try { ed.current?.destroyEditor() } catch { /* already gone */ }
      ed.current = null
      outer.innerHTML = ''
    }
  }, [loaded, cfg, holder])
  if (err || error) return (
    <div className="p-6 text-sm text-red-700 bg-red-50 h-full space-y-1">
      <div>Could not open the Word file in OnlyOffice: {err || 'the editor script did not load'}</div>
      {!err && cfg && (
        <div className="text-xs">
          Tried <code>{cfg.onlyoffice_public_url}/web-apps/apps/api/documents/api.js</code>. The server setting ONLYOFFICE_PUBLIC_URL must be an address
          this browser can reach (not localhost on a shared server); ask the administrator to set it and restart the backend.
        </div>
      )}
    </div>
  )
  if (!cfg || !loaded) return <div className="p-6 text-sm text-muted h-full"><Loader2 size={16} className="inline animate-spin" /> Opening the Word file…</div>
  return <div ref={box} className="w-full h-full [&>*]:w-full [&>*]:h-full" />
}

/** Inside the workbench's Review step: the workbench owns the chapter (one copy) and the chapter list. */
export interface ReviewEmbed {
  pid: number
  pkey: string
  chapter: any
  onChapter: (c: any) => void
  onReviewed?: (reviewed: boolean) => void
}

export function ChapterReview({ embedded }: { embedded?: ReviewEmbed } = {}) {
  const { id, pkey: rawKey } = useParams()
  const pid = embedded ? embedded.pid : Number(id)
  const pkey = embedded ? embedded.pkey : decodeURIComponent(rawKey || '')
  const navigate = useNavigate()
  const [proj, setProj] = useState<ProjectDetail | null>(null)
  const [chState, setChState] = useState<Chapter | null>(null)
  const ch: Chapter | null = embedded ? (embedded.chapter as Chapter) : chState
  const setCh = (c: Chapter | null) => (embedded ? c && embedded.onChapter(c) : setChState(c))
  const [files, setFiles] = useState<FilesResp | null>(null)
  const [fileIx, setFileIx] = useState(0)
  const [verId, setVerId] = useState<number | null>(null)
  const [oo, setOo] = useState<OOConfig | null>(null)
  const [saving, setSaving] = useState(false)
  const [savedNote, setSavedNote] = useState('')
  const [tab, setTab] = useState<Tab>('details')
  const [sel, setSel] = useState('')
  const [linkOn, setLinkOn] = useState(false)
  const [addAs, setAddAs] = useState('title')
  const [addNum, setAddNum] = useState('')
  const [addParts, setAddParts] = useState('')
  const [permType, setPermType] = useState('Figure')
  const [permCap, setPermCap] = useState('')
  const [permCredit, setPermCredit] = useState('')
  const [dup, setDup] = useState<{ type: string; num: string } | null>(null)  // 'Figure 1.11 already exists' — replace / add another / cancel
  const [editIx, setEditIx] = useState<number | null>(null)
  const [ed, setEd] = useState({ type: 'Figure', num: '', cap: '', credit: '' })
  const capRef = useRef<HTMLTextAreaElement>(null)
  const [edited, setEdited] = useState<EditedFile[]>([])
  const [showEdited, setShowEdited] = useState(false)
  const [busy, setBusy] = useState(false)

  const loadChapter = useCallback(async () => {
    if (embedded) return
    const st = await getJSON<{ chapters: Chapter[] }>(`${API}/projects/${pid}/state`)
    setCh(st.chapters.find((c) => c.pkey === pkey) || null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid, pkey, !!embedded])
  const loadFiles = useCallback(async () => {
    const f = await getJSON<FilesResp>(`${API}/projects/${pid}/review/${encodeURIComponent(pkey)}/files`)
    setFiles(f)
    return f
  }, [pid, pkey])
  const loadEdited = useCallback(() => getJSON<{ files: EditedFile[] }>(`${API}/projects/${pid}/edited-files`).then((r) => setEdited(r.files)), [pid])

  useEffect(() => {
    if (!embedded) getJSON<ProjectDetail>(`${API}/projects/${pid}`).then(setProj).catch((e) => toast.error(e.message))
    loadEdited().catch(() => undefined)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pid, loadEdited])
  useEffect(() => {
    if (!embedded) setCh(null)
    setFiles(null); setEditIx(null); setDup(null); setFileIx(0); setVerId(null); setSavedNote('')
    loadChapter().catch((e) => toast.error(e.message))
    loadFiles().catch((e) => toast.error(e.message))
  }, [loadChapter, loadFiles])

  // the selection link: the plugin posts the selected text (window message, and BroadcastChannel as a fallback)
  useEffect(() => {
    const take = (d: any) => {
      if (!d || d.source !== 'ec-oo-plugin') return
      if (d.type === 'ready') setLinkOn(true)
      if (d.type === 'selection') {
        setLinkOn(true)
        setSel(d.text || '')
      }
      if (d.type === 'found' && !d.found) toast.info(`Not found in the document: “${String(d.text).slice(0, 60)}”`)
    }
    const onMsg = (e: MessageEvent) => take(e.data)
    window.addEventListener('message', onMsg)
    let bc: BroadcastChannel | null = null
    try { bc = new BroadcastChannel('ec-review'); bc.onmessage = (e) => take(e.data) } catch { bc = null }
    return () => { window.removeEventListener('message', onMsg); bc?.close() }
  }, [])
  useEffect(() => {
    if (!sel) return
    setAddAs(guessKind(sel))
    setAddNum(numFrom(sel))
    setAddParts(partsFrom(sel))
    const lg = splitLegend(sel)
    if (lg.type) setPermType(lg.type)
    if (lg.num) setAddNum(lg.num)
    setPermCap(lg.cap)
    setPermCredit(lg.credit)
  }, [sel])

  const file = files?.files[fileIx]
  const fid = verId ?? file?.latest ?? null
  const isLatest = !!file && fid === file.latest
  // edit only (31-Dec-2026): the latest version opens for editing; an older version, or a user who cannot change the project, read-only
  const mode: 'view' | 'edit' = isLatest && files?.can_edit ? 'edit' : 'view'
  const chapters = proj?.chapters.filter((c) => c.pkey) || []
  const at = chapters.findIndex((c) => c.pkey === pkey)
  const go = (k?: string) => k && navigate(`/ec-tool/projects/${pid}/review/${encodeURIComponent(k)}`)
  const openFlags = (ch?.flags || []).filter((f) => !f.done)

  const patch = async (body: Record<string, unknown>, ok?: string) => {
    try {
      const r = await sendJSON<{ chapter: Chapter }>(`${API}/projects/${pid}/review/${encodeURIComponent(pkey)}`, 'PATCH', body)
      setCh(r.chapter)
      if (ok) toast.success(ok)
      return true
    } catch (e: any) {
      toast.error(e.message)
      return false
    }
  }

  const save = async () => {
    if (!oo || !file) return
    setSaving(true)
    try {
      const before = file.versions.length
      const r = await sendJSON<{ no_changes: boolean }>(`${API}/review/files/${oo.latest}/save`, 'POST', { key: oo.key })
      if (r.no_changes) {
        toast.info('No changes since the last saved version.')
        return
      }
      for (let i = 0; i < 15; i++) {  // OnlyOffice sends the file to the server in a moment
        await new Promise((res) => setTimeout(res, 1500))
        const f = await loadFiles()
        const n = f.files[fileIx]?.versions.length || 0
        if (n > before) {
          setSavedNote(`Saved as version ${n}.`)
          toast.success(`Saved ${file.name} as version ${n}.`)
          loadEdited().catch(() => undefined)
          setVerId(null)
          return
        }
      }
      toast.info('OnlyOffice is still saving — the new version shows up in the list in a moment.')
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setSaving(false)
    }
  }

  const reread = async () => {
    setBusy(true)
    try {
      const r = await sendJSON<{ chapter: Chapter }>(`${API}/projects/${pid}/review/${encodeURIComponent(pkey)}/reread`, 'POST')
      setCh(r.chapter)
      setSavedNote('')
      toast.success('Chapter read again from the latest version — your review edits are kept.')
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setBusy(false)
    }
  }

  const add = async (replace?: boolean) => {
    const text = sel.trim()
    if (!ch || (addAs === 'perm' ? !permCredit.trim() : !text)) return
    let ok = false
    if (addAs === 'author' || addAs === 'title') ok = await patch({ set: { [addAs]: text } }, `${addAs === 'author' ? 'Author' : 'Title'} set from the selection.`)
    else if (addAs === 'item2') ok = await patch({ set: { item2: (ch.item2 || 0) + 1, item2_label: (ch.item2 || 0) + 1 > 1 ? 'Unnumbered tables' : 'Unnumbered table' } }, 'Item 2 +1.')
    else if (addAs === 'item1') ok = await patch({ set: { boxes: (ch.boxes || 0) + 1, item1_label: ch.item1_label || 'Unnumbered boxes' } }, 'Item 1 +1.')
    else if (addAs === 'perm') {
      // 'Figure 1.3' / 'Table 2.1' typed in the number box: the word sets the type, only the number is kept
      // 'Figure 1.3' / 'Table 2.1' typed in the number box: the word sets the type; 2.2-1 and 1.1.1 are numbers too;
      // unnumbered kinds may be left blank (the next number is given)
      const m = permType === 'Other' ? ['', '', addNum.trim()] : addNum.match(PERM_NUM)
      if (!m || (!m[2] && !UNNUM.includes(permType))) return toast.error('Type the number this credit belongs to (e.g. 1.3, 2.2-1 or 1.1.1).')
      const word = (m[1] || '').toLowerCase()
      const kind = word.startsWith('fig') ? 'Figure' : word ? word[0].toUpperCase() + word.slice(1) : permType
      const num = (m[2] || '').replace(/\s+/g, '')
      const key = permKey(kind, num)
      if (replace === undefined && num && ch.perms.some((p) => p.include && p.type === key.type && sameNum(p.num, key.num))) {
        setDup(key)  // ask first: replace the existing row, or add another
        return
      }
      setDup(null)
      ok = await patch({ add_perm: { type: kind, num, cap: permCap.trim(), credit: permCredit.trim(), ...(replace ? { replace: true } : {}) } },
        replace ? `${key.type} ${key.num}: caption and credit replaced.` : `Permission row added for ${num ? `${key.type} ${key.num}` : kind}.`)
      if (ok) { setPermCap(''); setPermCredit(''); setTab('perms') }
    } else {
      if (!addNum && addAs !== 'UnFig') return toast.error('Type the number (e.g. 13.4).')
      ok = await patch({ add_art: { kind: addAs, num: addNum, parts: addAs === 'Figure' ? addParts : '', legend: text } }, `${addAs} ${addNum} added to the art log.`)
    }
    if (ok) setSel('')
  }

  const startEdit = (i: number) => {
    const p = ch!.perms[i]
    setEd({ type: p.type, num: p.num, cap: p.cap || '', credit: p.credit || '' })
    setEditIx(i)
  }
  // 'Split here': everything after the cursor in the caption goes to the start of the credit line
  const splitHere = () => {
    const pos = capRef.current?.selectionStart ?? ed.cap.length
    const moved = ed.cap.slice(pos).trim()
    if (!moved) return toast.info('Put the cursor in the caption where the credit starts.')
    setEd({ ...ed, cap: ed.cap.slice(0, pos).trim(), credit: unwrap(`${moved} ${ed.credit}`.trim()) })
  }
  const saveEdit = async () => {
    if (editIx === null || !ch) return
    const p = ch.perms[editIx]
    const ok = await patch({ edit_perm: { idx: editIx, type: p.type, num: p.num, cap: ed.cap, credit: ed.credit, new_type: ed.type, new_num: ed.num } },
      `${p.type} ${p.num}: caption and credit saved.`)
    if (ok) setEditIx(null)
  }

  const askSelection = () => {
    pluginSend({ type: 'getSelection' })
    if (!linkOn) {
      navigator.clipboard?.readText().then((t) => t && setSel(t)).catch(() => toast.info('Copy the text in the document (Ctrl+C), then paste it in the box.'))
    }
  }

  const valueOf = (k: keyof Chapter) => (ch?.[k] as any) ?? ''
  const versions = file?.versions || []
  const tabBtn = (t: Tab, l: string) => (
    <button type="button" onClick={() => setTab(t)} className={`px-3 py-1.5 text-xs font-semibold border-b-2 -mb-px ${tab === t ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-primary'}`}>{l}</button>
  )

  return (
    <div className={`flex flex-col ${embedded ? 'h-[calc(100vh-150px)] min-h-[640px]' : 'h-[calc(100vh-64px)] p-3'} gap-2`} data-testid="chapter-review">
      <div className="flex items-center gap-2 flex-wrap">
        {embedded ? <b className="text-sm">{ch?.sheet} <span className="font-normal text-muted">{ch?.title}</span></b> : <>
        <Link to={`/ec-tool/projects/${pid}`} className="text-sm text-muted hover:text-primary">← {proj?.project.title || 'Project'}</Link>
        <select aria-label="Chapter" className={inputCls} value={pkey} onChange={(e) => go(e.target.value)}>
          {chapters.map((c) => <option key={c.pkey} value={c.pkey}>{c.sheet} — {c.title}</option>)}
          {!chapters.length && <option value={pkey}>{ch?.sheet || pkey}</option>}
        </select>
        <button type="button" className={btn} aria-label="Previous chapter" disabled={at <= 0} onClick={() => go(chapters[at - 1]?.pkey)}><ChevronLeft size={14} /></button>
        <button type="button" className={btn} aria-label="Next chapter" disabled={at < 0 || at >= chapters.length - 1} onClick={() => go(chapters[at + 1]?.pkey)}><ChevronRight size={14} /></button>
        </>}
        <div className="ml-auto flex items-center gap-2 relative">
          <button type="button" className={btn} onClick={() => setShowEdited((v) => !v)}><Download size={14} /> Updated Word files ({edited.length})</button>
          {showEdited && (
            <div className="absolute right-0 top-9 z-20 w-[440px] bg-card border border-border rounded-xl shadow-lg p-3 space-y-2" data-testid="edited-files">
              {!edited.length && <div className="text-sm text-muted">No chapter file was edited in review yet.</div>}
              {edited.map((f) => (
                <div key={f.file_id} className="flex items-center gap-2 text-sm">
                  <span className="font-mono text-xs truncate flex-1">{f.name}</span>
                  <span className={pillCls('bl')}>v{f.version}</span>
                  <span className="text-[11px] text-muted whitespace-nowrap">{f.by} · {when(f.at)}</span>
                  <a className="text-primary text-xs" href={`${API}/files/${f.file_id}`}>download</a>
                </div>
              ))}
              {!!edited.length && <a className={btnPrimary} href={`${API}/projects/${pid}/edited-files.zip`}><Download size={14} /> Download all as ZIP</a>}
              <div className="text-[11px] text-muted">Latest version of each edited file, under the name it was received with; tracked changes kept.</div>
            </div>
          )}
          <button type="button" className={ch?.reviewed ? btnPrimary : btn} disabled={!files?.can_edit} onClick={async () => { const v = !ch?.reviewed; if (await patch({ reviewed: v }, v ? 'Chapter marked reviewed.' : 'Review tick removed.')) embedded?.onReviewed?.(v) }}>
            <CheckCircle2 size={14} /> {ch?.reviewed ? `Reviewed by ${ch.reviewed.by}` : 'Mark chapter reviewed'}
          </button>
        </div>
      </div>

      <div className={`flex-1 min-h-0 grid grid-cols-1 gap-3 ${embedded ? 'lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : 'xl:grid-cols-[1fr_420px]'}`}>
        {/* left: the Word file */}
        <div className="border border-border rounded-xl overflow-hidden flex flex-col min-h-[480px]">
          <div className="flex items-center gap-2 px-3 py-2 border-b border-border bg-surface flex-wrap">
            <b className="text-xs">ONLYOFFICE</b>
            {files && files.files.length > 1 && (
              <select aria-label="File" className={inputCls} value={fileIx} onChange={(e) => { setFileIx(Number(e.target.value)); setVerId(null) }}>
                {files.files.map((f, i) => <option key={f.rel} value={i}>{f.name}</option>)}
              </select>
            )}
            {file && <span className="font-mono text-xs">{file.name}</span>}
            {versions.length > 0 && (
              <select aria-label="Version" className={inputCls} value={fid ?? ''} onChange={(e) => { const v = Number(e.target.value); setVerId(v === file?.latest ? null : v) }}>
                {versions.map((v) => <option key={v.id} value={v.id}>v{v.version} · {v.received ? 'received' : `${v.by}, ${when(v.at)}`}</option>)}
              </select>
            )}
            {mode === 'edit' && <button type="button" className={btnPrimary} disabled={saving || !oo?.can_edit} onClick={save}>{saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} Save as new version</button>}
            {mode === 'edit' ? <span className="text-[11px] text-muted">Track changes is on.</span>
              : file && <span className="text-[11px] text-muted">{isLatest ? 'Read-only: only the owner, assignee or an Admin can edit.' : 'Older version: read-only.'}</span>}
          </div>
          {savedNote && (
            <div className="px-3 py-1.5 text-xs bg-emerald-50 text-emerald-800 border-b border-emerald-200 flex items-center gap-2">
              {savedNote} The values on the right are from the earlier reading.
              <button type="button" className="underline" disabled={busy} onClick={reread}>{busy ? 'Reading…' : 'Re-read this chapter'}</button>
            </div>
          )}
          <div className="flex-1 min-h-0">
            {fid ? <Editor key={`${fid}-${mode}`} fid={fid} mode={mode} onReady={setOo} /> : <div className="p-6 text-sm text-muted">{files && !files.files.length ? 'The Word file is not stored in this project.' : 'Loading…'}</div>}
          </div>
        </div>

        {/* right: the tool's result */}
        <div className="border border-border rounded-xl flex flex-col min-h-0 overflow-hidden">
          <div className="flex items-center gap-1 px-2 border-b border-border">
            {tabBtn('details', 'Details')}{tabBtn('art', `Art (${ch?.art.length ?? 0})`)}{tabBtn('perms', `Perms (${ch?.perms.filter((p) => p.include).length ?? 0})`)}
            <button type="button" className="ml-auto text-xs text-muted hover:text-primary inline-flex items-center gap-1" disabled={busy || !files?.can_edit} onClick={reread}><RefreshCw size={12} /> Re-read</button>
          </div>
          <div className="flex-1 overflow-auto p-3 space-y-3 text-sm">
            {!ch && <div className="text-muted"><Loader2 size={14} className="inline animate-spin" /> Loading the chapter…</div>}
            {ch && openFlags.length > 0 && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 space-y-1" data-testid="review-flags">
                <div className="text-xs font-semibold text-amber-800">⚠ {openFlags.length} to check</div>
                {openFlags.slice(0, 12).map((f, i) => {
                  const q = f.msg.match(/(?:Figure|Table|Fig\.?)\s*\d+[.\-]\d+/i)?.[0]
                  return (
                    <div key={i} className="text-[12px] text-amber-900 flex gap-1">
                      <span className="flex-1"><b>{f.area}:</b> {f.msg}</span>
                      {q && <button type="button" className="text-primary whitespace-nowrap" onClick={() => pluginSend({ type: 'find', text: q })}><Search size={11} className="inline" /> show</button>}
                    </div>
                  )
                })}
              </div>
            )}
            {ch && tab === 'details' && FIELDS.map((f) => (
              <div key={f.cell} className="space-y-0.5">
                <label className="flex items-center gap-2 text-xs">
                  <code className="text-[10.5px] px-1.5 rounded bg-primary/10 text-primary font-bold">{f.cell}</code>{f.label}
                  {ch.review_fields && f.k in ch.review_fields && <span className={pillCls('vi')}>set in review</span>}
                </label>
                <input aria-label={f.label} className={`${inputCls} w-full`} type={f.num ? 'number' : 'text'} defaultValue={valueOf(f.k)} key={`${f.cell}-${valueOf(f.k)}`}
                  disabled={!files?.can_edit}
                  onBlur={(e) => {
                    const v = f.num ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value
                    if (String(v ?? '') !== String(valueOf(f.k))) patch({ set: { [f.k]: v } }, `${f.cell} saved.`)
                  }} />
                {ch.ev?.[f.cell]?.rule && <div className="text-[11px] text-muted">How: {ch.ev[f.cell].rule}</div>}
              </div>
            ))}
            {ch && tab === 'art' && (
              <table className="w-full text-xs">
                <tbody>
                  {ch.art.map((a, i) => (
                    <tr key={i} className="border-t border-border">
                      <td className="py-1 pr-2 whitespace-nowrap font-semibold">{a.kind && a.kind !== 'Figure' ? `${a.kind} ` : ''}{a.label}</td>
                      <td className="py-1 pr-2 text-muted">{a.note}{a.review && <span className={`${pillCls('vi')} ml-1`}>added in review</span>}</td>
                      <td className="py-1 text-right whitespace-nowrap">
                        <button type="button" className="text-primary" onClick={() => pluginSend({ type: 'find', text: `${a.kind && a.kind !== 'Figure' ? a.kind : 'Figure'} ${a.num || a.label.split(' ')[0]}` })}>⤴ show</button>
                        {a.review && files?.can_edit && <button type="button" className="ml-2 text-red-600" onClick={() => patch({ remove_review: { art: a.label } })}>remove</button>}
                        {!a.review && files?.can_edit && <button type="button" className="ml-2 text-red-600"
                          onClick={() => patch({ remove_art: { kind: a.kind || 'Figure', label: a.label, remove: true } }, `${a.kind && a.kind !== 'Figure' ? a.kind : 'Figure'} ${a.label} removed — it is not written to the art log.`)}>remove</button>}
                      </td>
                    </tr>
                  ))}
                  {(ch.art_removed || []).map((a, i) => (
                    <tr key={`x${i}`} className="border-t border-border text-muted line-through" data-testid="art-removed">
                      <td className="py-1 pr-2 whitespace-nowrap font-semibold">{a.kind && a.kind !== 'Figure' ? `${a.kind} ` : ''}{a.label}</td>
                      <td className="py-1 pr-2">removed in review</td>
                      <td className="py-1 text-right whitespace-nowrap" style={{ textDecoration: 'none' }}>
                        {files?.can_edit && <button type="button" className="text-primary"
                          onClick={() => patch({ remove_art: { kind: a.kind || 'Figure', label: a.label, remove: false } }, `${a.label} back in the art log.`)}>undo</button>}
                      </td>
                    </tr>
                  ))}
                  {!ch.art.length && <tr><td className="text-muted py-2">No art rows.</td></tr>}
                </tbody>
              </table>
            )}
            {ch && tab === 'perms' && (
              <table className="w-full text-xs">
                <tbody>
                  {ch.perms.map((p, i) => editIx === i ? (
                    <tr key={i} className="border-t border-border align-top bg-primary/5" data-testid="perm-edit">
                      <td colSpan={3} className="py-2 space-y-1">
                        <div className="flex gap-2 items-center">
                          <select aria-label="Edit type" className={inputCls} value={ed.type} disabled={!p.review} onChange={(e) => setEd({ ...ed, type: e.target.value })}>
                            {['Figure', 'Table', 'Box', 'Photo'].map((t) => <option key={t}>{t}</option>)}
                          </select>
                          <input aria-label="Edit number" className={`${inputCls} w-20`} value={ed.num} disabled={!p.review} onChange={(e) => setEd({ ...ed, num: e.target.value })} />
                          {!p.review && <span className="text-muted">type and number as read from the file</span>}
                        </div>
                        <label className="block text-muted">Caption</label>
                        <textarea ref={capRef} aria-label="Edit caption" className={`${inputCls} w-full h-14`} value={ed.cap} onChange={(e) => setEd({ ...ed, cap: e.target.value })} />
                        <button type="button" className="text-primary" onClick={splitHere} title="Click in the caption where the credit starts, then press this">Split here ↓ (text after the cursor goes to the credit line)</button>
                        <label className="block text-muted">Credit line</label>
                        <textarea aria-label="Edit credit line" className={`${inputCls} w-full h-16`} value={ed.credit} onChange={(e) => setEd({ ...ed, credit: e.target.value })} />
                        <div className="flex gap-2 justify-end">
                          <button type="button" className={btn} onClick={() => setEditIx(null)}>Cancel</button>
                          <button type="button" className={btnPrimary} disabled={!ed.credit.trim()} onClick={saveEdit}>Save</button>
                        </div>
                      </td>
                    </tr>
                  ) : (
                    <tr key={i} className={`border-t border-border align-top ${p.include ? '' : 'text-muted line-through'}`}>
                      <td className="py-1 pr-2 whitespace-nowrap font-semibold">{p.type} {p.num}</td>
                      <td className="py-1 pr-2">{p.cap && <div className="text-muted">{p.cap}</div>}{p.credit}
                        {p.review && <span className={`${pillCls('vi')} ml-1`}>added in review</span>}
                        {p.edited && !p.review && <span className={`${pillCls('vi')} ml-1`}>edited in review</span>}</td>
                      <td className="py-1 text-right whitespace-nowrap">
                        {files?.can_edit && p.include && <button type="button" className="text-primary" onClick={() => startEdit(i)}>edit</button>}
                        {files?.can_edit && (p.review
                          ? <button type="button" className="ml-2 text-red-600" onClick={() => patch({ remove_review: { perm: [p.type, p.num] } })}>remove</button>
                          : <button type="button" className={`ml-2 ${p.include ? 'text-red-600' : 'text-primary'} no-underline`} style={{ textDecoration: 'none' }}
                              onClick={() => patch({ include_perm: { idx: i, type: p.type, num: p.num, include: !p.include } }, p.include ? `${p.type} ${p.num} removed — it is not written to the log.` : `${p.type} ${p.num} back in.`)}>
                              {p.include ? 'remove' : 'undo'}</button>)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {/* add what the tool missed, from the text selected in the document */}
          <div className="border-t border-border p-3 space-y-2 bg-surface" data-testid="add-from-selection">
            <div className="flex items-center gap-2 text-xs">
              <b>+ Add from selection</b>
              <span className={pillCls(linkOn ? 'ok' : 'gr')}>Selection link {linkOn ? 'ON' : 'off'}</span>
              <button type="button" className="ml-auto text-primary" onClick={askSelection}>Use selection</button>
            </div>
            <textarea aria-label="Selected text" className={`${inputCls} w-full h-16 text-xs`} placeholder="Select text in the document (or paste it here)" value={sel} onChange={(e) => setSel(e.target.value)} />
            <div className="flex items-center gap-2 flex-wrap">
              <select aria-label="Add as" className={inputCls} value={addAs} onChange={(e) => setAddAs(e.target.value)}>
                {ADD_AS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              {!['author', 'title', 'item1', 'item2', 'perm'].includes(addAs) && (
                <input aria-label="Number" className={`${inputCls} w-24`} placeholder="13.4" value={addNum} onChange={(e) => setAddNum(e.target.value)} />
              )}
              {addAs === 'Figure' && <input aria-label="Parts" className={`${inputCls} w-20`} placeholder="A-D" value={addParts} onChange={(e) => setAddParts(e.target.value)} />}
              {addAs !== 'perm' && <button type="button" className={btnPrimary} disabled={!sel.trim() || !files?.can_edit} onClick={() => add()}>Add</button>}
            </div>
            {addAs === 'perm' && (
              <div className="grid grid-cols-[5.5rem_1fr] gap-x-2 gap-y-1 items-center text-xs" data-testid="perm-fields">
                <label htmlFor="perm-type">Type</label>
                <select id="perm-type" aria-label="Type" className={`${inputCls} w-40`} value={permType} onChange={(e) => setPermType(e.target.value)}>
                  {PERM_KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
                <label htmlFor="perm-num">Number</label>
                <input id="perm-num" aria-label="Number" className={`${inputCls} w-32`} placeholder={UNNUM.includes(permType) ? 'blank = next' : permType === 'Other' ? 'name / number' : '1.3 · 2.2-1 · 1.1.1'} value={addNum} onChange={(e) => setAddNum(e.target.value)} />
                <label htmlFor="perm-cap">Caption</label>
                <input id="perm-cap" aria-label="Caption" className={inputCls} placeholder="Caption / title" value={permCap} onChange={(e) => setPermCap(e.target.value)} />
                <label htmlFor="perm-credit">Credit line</label>
                <textarea id="perm-credit" aria-label="Credit line" className={`${inputCls} h-12`} placeholder="From … / Courtesy of … / Reprinted with permission …" value={permCredit} onChange={(e) => setPermCredit(e.target.value)} />
                <span />
                <div><button type="button" className={btnPrimary} disabled={!permCredit.trim() || (!addNum.trim() && !UNNUM.includes(permType)) || !files?.can_edit} onClick={() => add()}>Add permission row</button></div>
                {dup && (
                  <div className="col-span-2 border border-amber-300 bg-amber-50 rounded p-2 space-y-1" role="alertdialog" aria-label="Row exists">
                    <div><b>{dup.type} {dup.num}</b> already has a permission row. Replace its caption and credit line?</div>
                    <div className="flex gap-2">
                      <button type="button" className={btnPrimary} onClick={() => add(true)}>Replace it</button>
                      <button type="button" className={btn} onClick={() => add(false)}>Add as another row</button>
                      <button type="button" className={btn} onClick={() => setDup(null)}>Cancel</button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
