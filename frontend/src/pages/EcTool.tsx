import { useEffect, useMemo, useRef, useState } from 'react'
import {
  FileSpreadsheet, Upload, X, Play, Download, Loader2, CheckCircle2, AlertTriangle, ChevronRight, RefreshCw,
} from 'lucide-react'
import { useDocumentTitle } from '@/hooks/useDocumentTitle'
import { toast } from '@/store/useToastStore'
import { BookDetails, emptyBook, loadBook, resolveBook, type Book } from '@/features/ecTool/BookDetails'
import { Link } from 'react-router-dom'
import { API, bookName, type Project } from '@/features/ecTool/projects'
import { ChapterReview } from '@/features/ecTool/ChapterReview'
import { XlWorkbook, type Grids } from '@/features/ecTool/XlPreview'
import { Castoff, castoffSummary, type CastoffData, type TrimEstimate } from '@/features/ecTool/Castoff'
import { readArtFiles, type ArtFileMeta, type ArtHeader } from '@/features/ecTool/artHeaders'
import {
  BookSetup, FilesSheets, PickupPanel, loadSetup, saveSetup, mspPayload,
  type Setup, type MspMethodInfo, type Grouping, type Overrides, type PickupResult, type PickupSuggestion,
} from '@/features/ecTool/BookSetup'

// ---- API types (app/domains/post_prod/ec_tool)
interface Evidence {
  p?: number | null
  text?: string | null
  rule: string
  items?: string[]
  first?: string
  last?: string
}
interface Perm {
  type: string
  num: string
  cap: string
  credit: string
  cls: string
  likely: string
  src: string
  include: boolean
  ai?: 'confirmed' | 'different' | 'added' | 'unverified'
  ai_credit?: string
  pickup?: string
}
interface ArtCheck {
  level: 'rd' | 'am' | 'ok' | 'bl'
  msg: string
}
interface Art {
  label: string
  type: string
  note: string
  pickup?: string
  // art files matched by /art-match (art_files.py)
  files?: { name: string; part: string; h: ArtHeader | null }[]
  sug?: string
  sug_why?: string
  checks?: ArtCheck[]
  size?: string
}
interface ArtMatch {
  unmatched: { name: string; h: ArtHeader | null; ch: number | null; why: string }[]
  skipped: { name: string; why: string }[]
}
interface Note {
  type: string
  num: string
  text: string
  src: string
}
interface Flag {
  area: string
  msg: string
  done: boolean
}
interface Chapter {
  file: string
  n: number | null
  id?: string | number | null
  slot?: number
  sheet_name?: string
  rel?: string
  files?: string[]
  item1_split?: Record<string, number>
  sheet: string | null
  title: string
  author: string
  msp: number | null
  words: number
  refs: number | null
  tables: number | null
  boxes: number
  item1_label: string
  item2?: number
  item2_label?: string
  figs: string[]
  art: Art[]
  perms: Perm[]
  notes?: Note[]
  flags: Flag[]
  ev: Record<string, Evidence>
  errors: string[]
  ai?: { model: string; items: number; confirmed: number; different: number; added: number; unverified: number; error?: string }
  pkey?: string
  reviewed?: { by: string; at: string } | null
  rrev?: number
}
interface CellWrite {
  sheet: string
  cell: string
  value: string | number
  skipped?: string
}
interface Comparison {
  error?: string
  cells: { ch: number; cell: string; field: string; ours: string; expected: string; ok: boolean }[]
  figs: { ch: number; ours: string[]; expected: string[]; ok: boolean }[]
  perms: { ch: number; type: string; num: string; ours: string; expected: string; state: 'ok' | 'credit' | 'miss' | 'extra' }[]
  perm_stats: { expected: number; found: number; credit_match: number; extra: number }
}
interface BuildResult {
  filename: string
  xlsx_base64: string
  writes: CellWrite[]
  warnings: string[]
  sanity: { dropdowns_kept: boolean; external_links: number; custom_xml: number; recalc_on_open: boolean; opens: boolean; open_error?: string }
  comparison: Comparison | null
  grids?: Grids | null
  castoff?: CastoffData | null
}

const XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
const DEFAULT_ITEM_TYPES = ['Figure', 'Table', 'Box', 'Quote of 50 or more words', 'Other feature', 'No perms needed', 'Photo']
const DEFAULT_ART_TYPES = ['1/c', '2/c', '4/c', 'BW', 'CP']

const STEPS = [
  { n: 1, title: 'Input', sub: 'Template + Word chapters + book details' },
  { n: 2, title: 'Extract', sub: 'Values found in each Word file' },
  { n: 3, title: 'Review', sub: 'Word file side by side: add / remove, mark reviewed' },
  { n: 4, title: 'Fill template', sub: 'Values written to template cells' },
  { n: 5, title: 'Output', sub: 'Download + checks' },
]

const FIELDS: { cell: string; key: keyof Chapter; label: string; numeric?: boolean }[] = [
  { cell: 'H1', key: 'id', label: 'Chapter / section #' },
  { cell: 'H2', key: 'title', label: 'Chapter title' },
  { cell: 'H3', key: 'author', label: 'Author(s)' },
  { cell: 'B6', key: 'msp', label: 'MSP (manuscript pages)', numeric: true },
  { cell: 'B7', key: 'refs', label: '# references', numeric: true },
  { cell: 'B8', key: 'tables', label: '# tables', numeric: true },
  { cell: 'B9', key: 'boxes', label: '# Item 1', numeric: true },
  { cell: 'C9', key: 'item1_label', label: 'Item 1 label' },
  { cell: 'B10', key: 'item2', label: '# Item 2 (unnumbered tables)', numeric: true },
  { cell: 'C10', key: 'item2_label', label: 'Item 2 label' },
]

function base64ToBlob(b64: string, type: string): Blob {
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return new Blob([bytes], { type })
}

function downloadBlob(name: string, blob: Blob) {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.URL.revokeObjectURL(url)
}

async function postForm<T>(url: string, fd: FormData): Promise<T> {
  const res = await fetch(url, { method: 'POST', body: fd })
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      const data = await res.json()
      msg = typeof data.detail === 'string' ? data.detail : msg
    } catch {
      /* not JSON */
    }
    throw new Error(msg)
  }
  return res.json()
}

const pill = (tone: 'ok' | 'am' | 'rd' | 'gr' | 'pr') =>
  ({
    ok: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300',
    am: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
    rd: 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300',
    gr: 'bg-surface text-muted border border-border',
    pr: 'bg-primary/10 text-primary',
  })[tone] + ' inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full whitespace-nowrap'

const inputCls = 'w-full px-2.5 py-1.5 text-sm rounded-lg bg-surface border border-border focus:outline-none focus:border-primary'
const btn = 'inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg border border-border hover:border-primary hover:text-primary disabled:opacity-50'
const btnPrimary = 'inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-primary text-white text-sm font-semibold hover:opacity-90 disabled:opacity-50'

function FilePick({
  label, hint, accept, multiple, files, setFiles, testId, maxChips,
}: {
  testId: string
  maxChips?: number
  label: string
  hint: string
  accept: string
  multiple?: boolean
  files: File[]
  setFiles: (f: File[]) => void
}) {
  const ref = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const add = (list: FileList | null) => {
    if (!list) return
    const picked = Array.from(list)
    setFiles(multiple ? [...files.filter((f) => !picked.some((p) => p.name === f.name)), ...picked] : picked.slice(0, 1))
  }
  return (
    <div className="space-y-2">
      <div className="text-xs font-semibold text-muted uppercase tracking-wider">{label}</div>
      <div
        role="button"
        tabIndex={0}
        onClick={() => ref.current?.click()}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && ref.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          add(e.dataTransfer.files)
        }}
        className={`flex flex-col items-center justify-center gap-1 border-2 border-dashed rounded-xl px-4 py-5 cursor-pointer text-sm transition-colors ${
          over ? 'border-primary bg-primary/5' : 'border-border hover:border-primary'
        }`}
      >
        <Upload size={18} className="text-muted" />
        <span className="text-text">{hint}</span>
        <input ref={ref} data-testid={testId} type="file" accept={accept} multiple={multiple} className="hidden" onChange={(e) => add(e.target.files)} />
      </div>
      {files.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {maxChips !== undefined && files.length > maxChips && (
            <span className="text-xs px-2 py-1 text-muted">+{files.length - maxChips} more</span>
          )}
          {(maxChips !== undefined ? files.slice(0, maxChips) : files).map((f) => (
            <span key={f.name} className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-md bg-surface border border-border">
              {f.name}
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((x) => x !== f))} className="text-muted hover:text-red-600">
                <X size={12} />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

/** '2100×1575 px · 300 dpi · CMYK · 7.0 × 5.3 in' / 'vector · 7.0 × 5.0 in · Spot (Black, PANTONE 300 C)' */
function artDesc(h: ArtHeader | null | undefined): string {
  if (!h) return 'header not readable'
  if (h.vec) {
    const size = h.wpt ? `${((h.wpt ?? 0) / 72).toFixed(1)} × ${((h.hpt ?? 0) / 72).toFixed(1)} in` : 'size not read'
    return `vector · ${size} · ${h.mode}${h.plates?.length ? ` (${h.plates.join(', ')})` : ''}`
  }
  const dpi = h.dpi || 72
  return `${h.w}×${h.h} px · ${dpi} dpi${h.dpiGuess ? ' (assumed)' : ''} · ${h.mode} · ${((h.w ?? 0) / dpi).toFixed(1)} × ${((h.h ?? 0) / dpi).toFixed(1)} in`
}

function EvidenceLine({ ev }: { ev?: Evidence }) {
  if (!ev) return null
  return (
    <div className="mt-1 space-y-1">
      {ev.text && (
        <div className="font-mono text-[12px] bg-slate-900 text-slate-200 rounded-md px-2 py-1 whitespace-pre-wrap break-words">
          {ev.p != null && <span className="text-slate-400">¶{ev.p} </span>}
          {ev.text}
        </div>
      )}
      {ev.first && (
        <div className="font-mono text-[11px] text-muted truncate" title={`${ev.first}\n…\n${ev.last}`}>
          first: {ev.first} · last: {ev.last}
        </div>
      )}
      {ev.items && ev.items.length > 0 && <div className="text-[11px] text-muted">{ev.items.join(', ')}</div>}
      <div className="text-[12px] text-muted">{ev.rule}</div>
    </div>
  )
}

/**
 * The EC Tool workbench. Without projectId: a one-off run (nothing saved). With projectId: the project's chapters
 * (every merged batch) are loaded, step 2 edits are saved to the project, and step 3 saves the next output version.
 */
export function EcTool({ projectId }: { projectId?: number } = {}) {
  useDocumentTitle('WKH EC Tool — S4Carlisle CMS')
  const [proj, setProj] = useState<Project | null>(null)
  const [saved, setSaved] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle')
  const [version, setVersion] = useState<number | null>(null)
  const loadedRef = useRef(false)
  const [step, setStep] = useState(1)
  const [template, setTemplate] = useState<File[]>([])
  const [docs, setDocs] = useState<File[]>([])
  const [expected, setExpected] = useState<File[]>([])
  const [running, setRunning] = useState<'extract' | 'build' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [chapters, setChapters] = useState<Chapter[]>([])
  const [itemTypes, setItemTypes] = useState<string[]>(DEFAULT_ITEM_TYPES)
  const [artTypes, setArtTypes] = useState<string[]>(DEFAULT_ART_TYPES)
  const [sel, setSel] = useState(0)
  const [tab, setTab] = useState<'values' | 'perms' | 'art' | 'flags'>('values')
  const [result, setResult] = useState<BuildResult | null>(null)
  const [stale, setStale] = useState(false)
  const [aiInfo, setAiInfo] = useState<{ available: boolean; model: string }>({ available: false, model: '' })
  const [useAi, setUseAi] = useState(false)
  const [book, setBookState] = useState<Book>(loadBook)
  const [co, setCo] = useState<CastoffData | null>(null)
  const [estimates, setEstimates] = useState<Record<string, TrimEstimate>>({})
  const [focus, setFocus] = useState<{ sheet: string; cell: string; n: number } | null>(null)
  const [artFiles, setArtFiles] = useState<File[]>([])
  const [artMeta, setArtMeta] = useState<ArtFileMeta[]>([])
  const [artMatch, setArtMatch] = useState<ArtMatch | null>(null)
  const [sizeToG, setSizeToG] = useState(true)
  const dirRef = useRef<HTMLInputElement>(null)
  const docDirRef = useRef<HTMLInputElement>(null)
  const [setup, setSetupState] = useState<Setup>(() => loadSetup(loadBook().title))
  const [mspMethods, setMspMethods] = useState<Record<string, MspMethodInfo>>({})
  const [prevFile, setPrevFile] = useState<File | null>(null)
  const [perFile, setPerFile] = useState<Chapter[]>([])
  const [grouping, setGrouping] = useState<Grouping | null>(null)
  const [overrides, setOverrides] = useState<Overrides>({})
  const [regrouping, setRegrouping] = useState(false)
  const [pickups, setPickups] = useState<PickupResult | null>(null)
  const setSetup = (s: Setup) => {
    setSetupState(s)
    saveSetup(book.title, s)
    if (projectId && proj?.can_edit) {
      // the project keeps its setup: the server reads structure / naming / msp for every batch
      fetch(`${API}/projects/${projectId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ setup: { ...(proj.setup || {}), ui: s, structure: s.structure, naming: s.naming, msp: mspPayload(s) } }),
      }).then(async (r) => r.ok && setProj(await r.json())).catch(() => {})
    }
  }

  // project mode: load the project's merged chapters and its saved edits
  useEffect(() => {
    if (!projectId) return
    loadedRef.current = false
    fetch(`${API}/projects/${projectId}/state`)
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Could not load the project (${r.status})`)
        return r.json()
      })
      .then((d: { project: Project; chapters: Chapter[]; files: Chapter[]; grouping: Grouping | null; overrides: Overrides; art_meta: ArtFileMeta[]; pickups: PickupResult | null; book: Partial<Book> }) => {
        setProj(d.project)
        setChapters(d.chapters)
        setPerFile(d.files)
        setGrouping(d.grouping)
        setOverrides(d.overrides || {})
        setArtMeta(d.art_meta || [])
        setPickups(d.pickups)
        setBookState({ ...emptyBook(), ...(d.book || {}) } as Book)
        setSetupState({ ...loadSetup(''), ...((d.project.setup || {}).ui || {}) })
        setVersion(d.project.latest_version || null)
        setSel(0)
        setStep(d.chapters.length ? 2 : 1)
        setTimeout(() => (loadedRef.current = true), 0)
      })
      .catch((e) => setError(e.message))
  }, [projectId])

  // project mode: step 2 edits are saved to the project as the user works
  useEffect(() => {
    if (!projectId || !loadedRef.current || !proj?.can_edit || !chapters.length) return
    setSaved('saving')
    const t = setTimeout(() => {
      fetch(`${API}/projects/${projectId}/state`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapters, art_meta: artMeta, pickups, book }),
      })
        .then(async (r) => {
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'Not saved')
          setSaved('saved')
          const kept: string[] = (await r.json().catch(() => ({}))).kept_review || []
          if (kept.length) reloadChapters(kept)
        })
        .catch((e) => {
          setSaved('error')
          toast.error(`Project not saved: ${e.message}`)
        })
    }, 800)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chapters, artMeta, pickups, book])
  // a chapter changed in Review (or another tab) after this page loaded it: the server kept its copy — take it
  const reloadChapters = (keys: string[]) =>
    fetch(`${API}/projects/${projectId}/state`).then((r) => r.json()).then((d: { chapters: Chapter[] }) => {
      const fresh = new Map(d.chapters.map((c) => [c.pkey, c]))
      setChapters((cs) => cs.map((c) => (c.pkey && keys.includes(c.pkey) && fresh.get(c.pkey) ? fresh.get(c.pkey)! : c)))
      toast.info(`${keys.length} chapter(s) were changed in Review — the page now shows those changes.`)
    }).catch(() => undefined)
  // step 2 edits go to the server before the Review step opens (Review works on the stored chapter)
  const flushSave = async () => {
    if (!projectId || !proj?.can_edit || !chapters.length) return
    try {
      const r = await fetch(`${API}/projects/${projectId}/state`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapters, art_meta: artMeta, pickups, book }),
      })
      const kept: string[] = r.ok ? (await r.json()).kept_review || [] : []
      if (kept.length) await reloadChapters(kept)
    } catch { /* the auto-save shows its own error */ }
  }
  const reviewedCount = chapters.filter((c) => c.reviewed).length
  const allReviewed = !projectId || (chapters.length > 0 && reviewedCount === chapters.length)
  const setBook = (b: Book) => {
    setBookState(b)
    if (result) setStale(true)
  }

  useEffect(() => {
    fetch('/api/v2/ec-tool/options')
      .then((r) => (r.ok ? r.json() : null))
      .then((o) => {
        if (!o) return
        setAiInfo({ available: !!o.ai_available, model: o.ai_model || '' })
        setEstimates(o.trim_estimates || {})
        setMspMethods(o.msp_methods || {})
      })
      .catch(() => {})
  }, [])
  const [writeSheet, setWriteSheet] = useState('')

  const ch = chapters[sel]
  const openFlags = chapters.reduce((n, c) => n + c.flags.filter((f) => !f.done).length, 0)
  const permCount = chapters.reduce((n, c) => n + c.perms.filter((p) => p.include).length, 0)
  const hasArt = artMeta.length > 0
  const [partPick, setPartPick] = useState<Record<string, string>>({})
  // unmatched files of this chapter (or with no chapter at all)
  const unassigned = (artMatch?.unmatched ?? []).filter((u) => u.ch == null || u.ch === ch?.n || !chapters.some((c) => c.n === u.ch))

  const update = (fn: (c: Chapter) => Chapter) => {
    setChapters((cs) => cs.map((c, i) => (i === sel ? fn(c) : c)))
    if (result) setStale(true)
  }

  const runExtract = async () => {
    if (!docs.length) return void toast.error('Add the chapter Word files (.docx, or a .zip of them).')
    setRunning('extract')
    setError(null)
    setResult(null)
    const fd = new FormData()
    // the folder path goes with each file: section and roll-up books are grouped by their folders
    docs.forEach((f) => fd.append('files', f, (f as any).webkitRelativePath || f.name))
    if (useAi) fd.append('ai', 'true')
    fd.append('structure', setup.structure)
    fd.append('naming', setup.naming)
    fd.append('msp', JSON.stringify(mspPayload(setup)))
    try {
      const data = await postForm<{ chapters: Chapter[]; files?: Chapter[]; grouping?: Grouping; conversion?: { converted: number; errors: string[] }; item_types: string[]; art_types: string[] }>('/api/v2/ec-tool/extract', fd)
      let chs = data.chapters
      setPerFile(data.files ?? [])
      setGrouping(data.grouping ?? null)
      setOverrides({})
      if (data.conversion?.errors?.length) toast.error(`.doc conversion: ${data.conversion.errors.slice(0, 3).join('; ')}`)
      chs = (await loadPickups(chs)) ?? chs
      if (artFiles.length) {
        // art files: only the headers are read here, in the browser; the files are not uploaded
        const meta = await readArtFiles(artFiles)
        setArtMeta(meta)
        chs = (await matchArt(chs, meta)) ?? chs
      } else {
        setArtMeta([])
        setArtMatch(null)
      }
      setChapters(chs)
      setItemTypes(data.item_types?.length ? data.item_types : DEFAULT_ITEM_TYPES)
      setArtTypes(data.art_types?.length ? data.art_types : DEFAULT_ART_TYPES)
      setSel(0)
      setTab('values')
      setStep(2)
      toast.success(`${data.chapters.length} chapter file(s) read.`)
    } catch (e: any) {
      setError(e.message)
      toast.error(e.message)
    } finally {
      setRunning(null)
    }
  }

  /** Pickup suggestions from the previous edition log (path or file), if one was given. */
  const loadPickups = async (chs: Chapter[]): Promise<Chapter[] | null> => {
    if (!prevFile && !setup.prevPath.trim()) {
      setPickups(null)
      return null
    }
    const fd = new FormData()
    fd.append('chapters', JSON.stringify(chs.map((c) => ({ id: c.id, n: c.n, slot: c.slot, sheet_name: c.sheet_name, art: c.art.map((a) => ({ label: a.label, legend: (a as any).legend })) }))))
    fd.append('pattern', setup.pattern)
    fd.append('path', setup.prevPath)
    fd.append('author', setup.prevAuthor)
    fd.append('isbn', setup.prevIsbn)
    if (prevFile) fd.append('file', prevFile)
    try {
      const res = await postForm<PickupResult>('/api/v2/ec-tool/pickups', fd)
      setPickups(res)
      if (!setup.prevAuthor && res.prev.surname) setSetup({ ...setup, prevAuthor: res.prev.surname, prevIsbn: setup.prevIsbn || res.prev.isbn })
      toast.success(`Previous log: ${res.suggestions.length} pickup suggestion(s).`)
    } catch (e: any) {
      setPickups(null)
      toast.error(`Previous log: ${e.message}`)
    }
    return null
  }

  const acceptPickups = (items: PickupSuggestion[]) => {
    setChapters((cs) =>
      cs.map((c) => {
        const mine = items.filter((s) => s.slot === c.slot)
        if (!mine.length) return c
        return { ...c, art: c.art.map((a) => ({ ...a, pickup: mine.find((s) => s.label === a.label)?.text ?? a.pickup })) }
      }),
    )
    if (result) setStale(true)
  }

  /** Files → sheets again (structure, a file's role or sheet changed) without reading the files again. */
  const regroup = async (o: Overrides) => {
    setOverrides(o)
    setRegrouping(true)
    try {
      // project mode: the server regroups the project's files and moves the edits with their sheets
      const res = projectId
        ? await fetch(`${API}/projects/${projectId}/regroup`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ overrides: o, structure: setup.structure }),
          })
        : await fetch('/api/v2/ec-tool/regroup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ files: perFile, structure: setup.structure, overrides: o, naming: setup.naming, msp: mspPayload(setup) }),
          })
      if (!res.ok) throw new Error(`Regrouping failed (${res.status})`)
      const d = (await res.json()) as { grouping: Grouping; chapters: Chapter[] }
      let chs = d.chapters
      if (artMeta.length) chs = (await matchArt(chs, artMeta)) ?? chs
      setGrouping(d.grouping)
      setChapters(chs)
      setSel(0)
      if (result) setStale(true)
    } catch (e: any) {
      toast.error(e.message)
    } finally {
      setRegrouping(false)
    }
  }

  const matchArt = async (chs: Chapter[], meta: ArtFileMeta[]): Promise<Chapter[] | null> => {
    try {
      const res = await fetch('/api/v2/ec-tool/art-match', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ chapters: chs, files: meta }),
      })
      if (!res.ok) throw new Error(`Art file matching failed (${res.status})`)
      const d = (await res.json()) as ArtMatch & { chapters: Chapter[] }
      setArtMatch({ unmatched: d.unmatched, skipped: d.skipped })
      return d.chapters
    } catch (e: any) {
      toast.error(e.message)
      return null
    }
  }

  /** Assign an unmatched art file to a figure (or leave it out), then match again. */
  const assignArt = async (name: string, value: string, part: string) => {
    const meta = artMeta.map((m) => {
      if (m.name !== name) return m
      if (value === '__skip') return { ...m, skip: true }
      const [ch, fig] = value.split('|')
      return { ...m, assign_ch: Number(ch), assign: fig, part }
    })
    setArtMeta(meta)
    const chs = await matchArt(chapters, meta)
    if (chs) {
      setChapters(chs)
      if (result) setStale(true)
    }
  }

  const runBuild = async () => {
    setRunning('build')
    setError(null)
    const fd = new FormData()
    // size to column G is a choice in the Art log; file headers are not needed by the workbook
    const out = chapters.map((c) => ({ ...c, art: c.art.map(({ files: _f, checks: _c, ...a }) => ({ ...a, size: sizeToG ? a.size : '' })) }))
    fd.append('chapters', JSON.stringify(out))
    fd.append('book', JSON.stringify(resolveBook(book)))
    if (template[0]) fd.append('template', template[0])
    if (expected[0]) fd.append('expected', expected[0])
    try {
      let data: BuildResult
      if (projectId) {
        // project mode: all the project's chapters (edits saved first), the project's template; saved as the next version
        await fetch(`${API}/projects/${projectId}/state`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ chapters, art_meta: artMeta, pickups, book }),
        })
        const pf = new FormData()
        pf.append('book', JSON.stringify(resolveBook(book)))
        pf.append('size_to_g', String(sizeToG))
        const res = await postForm<BuildResult & { version: number }>(`${API}/projects/${projectId}/build`, pf)
        setVersion(res.version)
        setProj((p) => (p ? { ...p, latest_version: res.version, output_stale: false } : p))
        toast.success(`Output v${res.version} saved to the project.`)
        data = res
      } else {
        data = await postForm<BuildResult>('/api/v2/ec-tool/build', fd)
      }
      setResult(data)
      setCo(data.castoff ?? null)
      setStale(false)
      setWriteSheet('')
      setStep(4)
      if (data.warnings.length) toast.error(`${data.warnings.length} warning(s) — see step 4.`)
      else toast.success(`${data.writes.filter((w) => !w.skipped).length} cells written.`)
    } catch (e: any) {
      setError(e.message)
      toast.error(e.message)
    } finally {
      setRunning(null)
    }
  }

  const download = () => result && downloadBlob(result.filename, base64ToBlob(result.xlsx_base64, XLSX_MIME))

  const reset = () => {
    setStep(1)
    setChapters([])
    setResult(null)
    setCo(null)
    setArtFiles([])
    setArtMeta([])
    setArtMatch(null)
    setPartPick({})
    setDocs([])
    setExpected([])
    setPerFile([])
    setGrouping(null)
    setOverrides({})
    setPickups(null)
    setError(null)
  }

  const goto = (n: number) => {
    if (n === 3 && projectId && chapters.length) return void flushSave().then(() => setStep(3))
    if (n === 1 || (n === 2 && chapters.length) || (n >= 4 && result)) setStep(n)
  }

  const sheets = useMemo(() => [...new Set(result?.writes.map((w) => w.sheet) ?? [])], [result])
  const shownWrites = result?.writes.filter((w) => !writeSheet || w.sheet === writeSheet) ?? []

  return (
    <div className={`space-y-5 mx-auto text-text ${step === 3 ? 'max-w-none px-3 py-4' : 'max-w-[1400px] p-6'}`}>
      <div className="flex items-center gap-2 text-xs text-muted flex-wrap relative z-10" data-testid="ec-crumbs">
        <Link to="/ec-tool" className="hover:text-primary">Projects</Link> ›
        {projectId ? (
          <>
            <Link to={`/ec-tool/projects/${projectId}`} className="hover:text-primary">{proj ? bookName(proj) : '…'}</Link> › Workbench
            {proj && !proj.can_edit && <span className={pill('gr')}>view only — your changes are not saved</span>}
            {proj?.can_edit && saved !== 'idle' && (
              <span className={pill(saved === 'error' ? 'rd' : 'gr')}>{{ saving: 'Saving…', saved: 'Saved to the project', error: 'Not saved', idle: '' }[saved]}</span>
            )}
            {version != null && <span className={pill('pr')}>latest output v{version}</span>}
          </>
        ) : (
          <span>Quick run — nothing is saved; use a project to keep files, batches and outputs</span>
        )}
        <span className="flex-1" />
        <Link to="/ec-tool/dashboard" className="hover:text-primary">Dashboard</Link>
      </div>
      <div className="flex items-center gap-3 border-b border-border/60 pb-4">
        <div className="flex-shrink-0 bg-white rounded-lg px-2 py-1.5 border border-border/60">
          <img src="/portal-assets/s4c-logo.png" alt="S4Carlisle Publishing Services" className="h-9 w-auto block" />
        </div>
        <div className="flex-1">
          <h1 className="text-xl font-bold font-serif text-text m-0">WKH EC Tool</h1>
          <p className="text-sm text-muted m-0">
            Read tagged chapter Word files and fill the WK Manuscript, Art &amp; Permissions Log: chapter sheets, MS LOG and Permissions Log.
          </p>
        </div>
        {step > 1 && !projectId && (
          <button type="button" onClick={reset} className={btn}>
            <RefreshCw size={14} /> New run
          </button>
        )}
      </div>

      {/* step bar */}
      <div className="grid grid-cols-5 rounded-xl overflow-hidden border border-border">
        {STEPS.map((s) => {
          const on = step === s.n
          const done = step > s.n
          const reachable = s.n === 1 || (s.n === 2 && chapters.length > 0) || (s.n === 3 && !!projectId && chapters.length > 0) || (s.n >= 4 && !!result)
          return (
            <button
              key={s.n}
              type="button"
              onClick={() => goto(s.n)}
              disabled={!reachable}
              className={`text-left px-4 py-2.5 border-r border-border last:border-r-0 transition-colors disabled:cursor-not-allowed ${
                on ? 'bg-primary text-white' : done ? 'bg-emerald-50 dark:bg-emerald-500/10' : 'bg-card'
              }`}
            >
              <div className="text-sm font-semibold">
                {s.n} · {s.title}
              </div>
              <div className={`text-xs ${on ? 'text-white/80' : 'text-muted'}`}>{s.n === 3 && !projectId ? 'Projects only (the Word files are kept in a project)' : s.n === 3 && chapters.length ? `${reviewedCount} of ${chapters.length} reviewed` : s.sub}</div>
            </button>
          )
        })}
      </div>

      {error && (
        <div className="flex items-start gap-2 text-sm px-4 py-3 rounded-xl border border-red-200 bg-red-50 text-red-700 dark:bg-red-500/10 dark:border-red-500/30 dark:text-red-300">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" /> {error}
        </div>
      )}

      {/* 1 · INPUT */}
      {step === 1 && projectId && (
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm flex items-center gap-4 flex-wrap" data-testid="project-input">
          <div className="flex-1 min-w-[280px]">
            <div className="font-semibold">Chapters come in batches</div>
            <div className="text-sm text-muted">
              {proj ? `${proj.chapters} chapter sheet(s) in this project.` : ''} New or revised chapter files are added as a batch: only those files are read, and the chapters you
              already reviewed keep their edits. The template is the one in the project's Setup tab.
            </div>
          </div>
          {proj?.can_edit && <Link to={`/ec-tool/projects/${projectId}/batch`} className={btnPrimary}><Upload size={16} /> Add a batch</Link>}
          {chapters.length > 0 && <button type="button" className={btn} onClick={() => setStep(2)}>Values of all chapters →</button>}
        </div>
      )}
      {step === 1 && projectId && (
        <>
          <div className="bg-card border border-border rounded-xl p-5 shadow-sm">
            <BookDetails book={book} setBook={setBook} files={chapters.length} />
          </div>
          <div className="bg-card border border-border rounded-xl p-5 shadow-sm space-y-3">
            <div className="flex items-center gap-3 flex-wrap">
              <div className="font-semibold">Book setup</div>
              <span className="text-xs text-muted">Kept with the project and used for every batch.</span>
              {perFile.length > 0 && proj?.can_edit && (
                <button type="button" className={btn} disabled={regrouping} onClick={() => regroup(overrides).then(() => setStep(2))}>
                  Apply to the project's {perFile.length} file(s)
                </button>
              )}
            </div>
            <BookSetup setup={setup} setSetup={setSetup} methods={mspMethods} prevFile={prevFile} setPrevFile={setPrevFile} />
          </div>
        </>
      )}
      {step === 1 && !projectId && (
        <>
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-5">
            <div className="space-y-2">
              <FilePick
                testId="template-input"
                label="Template (optional)"
                hint={template.length ? 'Replace template' : 'Bundled WK MS / Art / Perm Log — or drop another .xlsx'}
                accept=".xlsx"
                files={template}
                setFiles={setTemplate}
              />
              {!template.length && <div className="text-xs text-muted">Using the bundled template: MS LOG, Ch 1…Ch 250, Permissions Log.</div>}
            </div>
            <FilePick
              testId="docs-input"
              label="Chapter Word files"
              hint="Drop tagged .docx / .doc chapters, .rtf art manuscripts (or a .zip)"
              accept=".docx,.doc,.rtf,.zip"
              multiple
              files={docs}
              setFiles={setDocs}
              maxChips={12}
            />
            <div className="space-y-2">
              <FilePick
                testId="art-input"
                label="Art files (optional)"
                hint={artFiles.length ? `${artFiles.length} art file(s) — add more` : 'Drop art files (.tif .jpg .png .eps .ai .pdf .psd)'}
                accept=".tif,.tiff,.jpg,.jpeg,.png,.eps,.ai,.pdf,.psd"
                multiple
                files={artFiles}
                setFiles={setArtFiles}
                maxChips={8}
              />
              <div className="flex items-center gap-2 flex-wrap text-xs">
                <button type="button" className={btn} onClick={() => dirRef.current?.click()}>Choose a folder…</button>
                <input
                  ref={dirRef}
                  data-testid="art-dir"
                  type="file"
                  multiple
                  className="hidden"
                  {...({ webkitdirectory: '' } as Record<string, string>)}
                  onChange={(e) => {
                    const picked = Array.from(e.target.files || [])
                    setArtFiles([...artFiles.filter((f) => !picked.some((p) => p.name === f.name && (p as any).webkitRelativePath === (f as any).webkitRelativePath)), ...picked])
                  }}
                />
                {artFiles.length > 0 && (
                  <button type="button" className="text-muted hover:text-red-600 underline" onClick={() => setArtFiles([])}>
                    clear {artFiles.length} file(s)
                  </button>
                )}
              </div>
              <div className="text-xs text-muted">
                Only each file's header (size, DPI, colour mode) is read, in your browser — the art files are not uploaded. A .zip: unzip it first and choose the folder.
              </div>
            </div>
            <div className="space-y-2">
              <FilePick
                testId="expected-input"
                label="Expected log (optional, QA)"
                hint="A hand-filled log to compare against"
                accept=".xlsx"
                files={expected}
                setFiles={setExpected}
              />
            </div>
          </div>
          <div className="flex items-center justify-between gap-4 flex-wrap">
            <div className="space-y-1.5">
              <div className="text-xs font-semibold text-muted uppercase tracking-wider">Extraction method</div>
              <div role="radiogroup" aria-label="Extraction method" className="inline-flex rounded-lg border border-border overflow-hidden">
                {(
                  [
                    [false, 'Manual', 'Rule-based extraction from the tags and styles'],
                    [true, 'AI', aiInfo.available ? `Rules + Google Gemini credit check${aiInfo.model ? ` (${aiInfo.model})` : ''}` : 'Not set up on this server (no Gemini API key)'],
                  ] as const
                ).map(([val, label, tip]) => (
                  <button
                    key={label}
                    type="button"
                    role="radio"
                    aria-checked={useAi === val}
                    title={tip}
                    disabled={val && !aiInfo.available}
                    onClick={() => setUseAi(val)}
                    className={`px-4 py-1.5 text-sm font-semibold disabled:opacity-40 disabled:cursor-not-allowed ${
                      useAi === val ? 'bg-primary text-white' : 'bg-card hover:text-primary'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="text-xs text-muted max-w-2xl">
                {useAi
                  ? 'AI: the rules run first, then the chapter text is sent to Google Gemini to read the credit lines. Agreements, differences and new credits are marked; an AI credit that is not printed in the Word file is added switched off.'
                  : aiInfo.available
                    ? 'Manual: values come only from the tags, styles and rules. Nothing leaves the server.'
                    : 'Manual: values come only from the tags, styles and rules. AI is not available: no Gemini API key is set on the server.'}
              </div>
            </div>
            <button type="button" onClick={runExtract} disabled={running !== null || !docs.length} className={btnPrimary}>
              {running === 'extract' ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
              {running === 'extract' ? `Reading ${docs.length} file(s)${useAi ? ' + AI check' : ''}…` : 'Run extraction'}
            </button>
          </div>
        </div>
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm">
          <BookDetails book={book} setBook={setBook} files={docs.length} />
        </div>
        <div className="bg-card border border-border rounded-xl p-5 shadow-sm space-y-3">
          <div className="flex items-center gap-3 flex-wrap">
            <div className="font-semibold">Book setup</div>
            <span className="text-xs text-muted">MS pages, chapter structure and the previous edition log{book.title ? ` — remembered for “${book.title}”` : ''}.</span>
            <button type="button" className={btn} onClick={() => docDirRef.current?.click()}>Choose a chapter folder…</button>
            <input
              ref={docDirRef}
              data-testid="docs-dir"
              type="file"
              multiple
              className="hidden"
              {...({ webkitdirectory: '' } as Record<string, string>)}
              onChange={(e) => {
                // the whole book folder: Word files only, with their folder paths (sections / topic folders)
                const picked = Array.from(e.target.files || []).filter((f) => /\.(docx?|rtf|zip)$/i.test(f.name) && !/^~\$/.test(f.name))
                setDocs([...docs.filter((f) => !picked.some((p) => (p as any).webkitRelativePath === (f as any).webkitRelativePath && p.name === f.name)), ...picked])
              }}
            />
            {perFile.length > 0 && (
              <button type="button" className={btn} disabled={regrouping} onClick={() => regroup(overrides).then(() => setStep(2))}>
                Apply to the {perFile.length} file(s) already read
              </button>
            )}
          </div>
          <BookSetup setup={setup} setSetup={setSetup} methods={mspMethods} prevFile={prevFile} setPrevFile={setPrevFile} />
        </div>
        </>
      )}

      {/* 2 · EXTRACT */}
      {step === 2 && ch && (
        <>
          {grouping && <FilesSheets key={grouping.structure + grouping.rows.length} grouping={grouping} overrides={overrides} onChange={regroup} busy={regrouping} />}
          <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr] gap-4">
            <div className="bg-card border border-border rounded-xl p-3 space-y-1.5 max-h-[680px] overflow-auto">
              <div className="text-xs font-semibold text-muted uppercase tracking-wider px-1 pb-1">
                Chapters ({chapters.length})
              </div>
              {chapters.map((c, i) => {
                const open = c.flags.filter((f) => !f.done).length
                return (
                  <button
                    key={c.file}
                    type="button"
                    onClick={() => setSel(i)}
                    className={`w-full text-left px-3 py-2 rounded-lg border text-sm ${
                      i === sel ? 'border-primary bg-primary/5' : 'border-border hover:border-primary'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{c.sheet ?? 'No chapter #'}</span>
                      {c.errors.length ? (
                        <span className={pill('rd')}>error</span>
                      ) : open ? (
                        <span className={pill('am')}>{open} to review</span>
                      ) : (
                        <span className={pill('ok')}>ok</span>
                      )}
                    </div>
                    <div className="text-xs text-muted truncate" title={c.file}>
                      {c.title || c.file}
                    </div>
                  </button>
                )
              })}
            </div>

            <div className="bg-card border border-border rounded-xl p-4 min-w-0">
              <div className="flex items-center gap-2 mb-3">
                <div className="font-semibold">{ch.sheet ?? ch.file}</div>
                <div className="text-xs text-muted truncate">{ch.file}</div>
                {ch.ai && (
                  <span className={`ml-auto ${pill(ch.ai.error ? 'rd' : ch.ai.different || ch.ai.unverified ? 'am' : 'ok')}`} title={ch.ai.error}>
                    {ch.ai.error
                      ? 'AI check failed'
                      : `AI: ${ch.ai.confirmed} agree · ${ch.ai.different} differ · ${ch.ai.added} new${ch.ai.unverified ? ` · ${ch.ai.unverified} not in file` : ''}`}
                  </span>
                )}
              </div>
              <div className="flex gap-1 border-b border-border mb-3">
                {(
                  [
                    ['values', 'Chapter values'],
                    ['perms', `Permissions (${ch.perms.filter((p) => p.include).length})`],
                    ['art', `Art log (${ch.art.length})`],
                    ['flags', `Review (${ch.flags.filter((f) => !f.done).length})`],
                  ] as const
                ).map(([k, l]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setTab(k)}
                    className={`px-3 py-2 text-sm font-semibold border-b-2 -mb-px ${tab === k ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-text'}`}
                  >
                    {l}
                  </button>
                ))}
              </div>

              {ch.errors.length > 0 && (
                <div className="text-sm text-red-700 dark:text-red-300 mb-3">{ch.errors.join(' · ')}</div>
              )}

              {tab === 'values' && (
                <div className="space-y-2">
                  {FIELDS.map((f) => (
                    <div key={f.cell} className="border border-border rounded-lg px-3 py-2">
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-xs font-bold px-1.5 rounded bg-primary/10 text-primary">{f.cell}</span>
                        <span className="text-sm text-muted w-44 flex-shrink-0">{f.label}</span>
                        <input
                          aria-label={f.label}
                          className={inputCls}
                          type={f.numeric ? 'number' : 'text'}
                          disabled={f.key === 'n'}
                          value={(ch[f.key] as any) ?? ''}
                          onChange={(e) => {
                            const v = e.target.value
                            update((c) => ({ ...c, [f.key]: f.numeric ? (v === '' ? null : Number(v)) : v }))
                          }}
                        />
                      </div>
                      <EvidenceLine ev={ch.ev[f.cell]} />
                      {f.cell === 'B9' && ch.item1_split && Object.values(ch.item1_split).some(Boolean) && (
                        <div data-testid="item1-split" className="flex items-center gap-2 flex-wrap mt-1 text-[12px]">
                          <span className="text-muted">Item 1 counted from:</span>
                          {Object.entries(ch.item1_split).filter(([, v]) => v).map(([k, v]) => (
                            <span key={k} className={pill('gr')}>
                              {v} {k}
                            </span>
                          ))}
                          <span className="text-muted">— change B9 if this book does not count one of them.</span>
                        </div>
                      )}
                      {f.cell === 'B6' && <div className="text-[11px] text-muted">{ch.words.toLocaleString()} body words</div>}
                    </div>
                  ))}
                  <div className="text-xs text-muted">
                    MS LOG: the “Chapter logged?” cell is set to 1 for this chapter; the other MS LOG cells are template formulas.
                  </div>
                </div>
              )}

              {tab === 'art' && pickups && (
                <PickupPanel res={pickups} slot={ch.slot} accepted={(label) => ch.art.find((a) => a.label === label)?.pickup} onAccept={acceptPickups} />
              )}

              {(tab === 'perms' || tab === 'art') && (ch.notes?.length ?? 0) > 0 && (
                <div data-testid="word-notes" className="mb-3 border border-blue-200 dark:border-blue-500/30 rounded-lg bg-blue-50/60 dark:bg-blue-500/10 px-3 py-2">
                  <div className="text-xs font-semibold text-blue-900 dark:text-blue-200 mb-1">
                    Notes from the Word file ({ch.notes!.length}): comments, pickup tags and legend notes
                  </div>
                  <div className="max-h-[140px] overflow-auto space-y-0.5">
                    {ch.notes!.map((n, i) => (
                      <div key={i} className="text-[12.5px]">
                        <span className="font-semibold">{n.type} {n.num}</span> <span className="text-muted">· {n.src}:</span> {n.text}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {tab === 'perms' && (
                <div className="overflow-auto max-h-[600px] border border-border rounded-lg">
                  <table className="w-full text-sm">
                    <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
                      <tr>
                        <th className="px-2 py-2 text-left">Log</th>
                        <th className="px-2 py-2 text-left">C · Item type</th>
                        <th className="px-2 py-2 text-left">D · #</th>
                        <th className="px-2 py-2 text-left">G · Legend / title</th>
                        <th className="px-2 py-2 text-left">H · Credit line</th>
                        <th className="px-2 py-2 text-left">Class</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ch.perms.length === 0 && (
                        <tr>
                          <td colSpan={6} className="px-3 py-4 text-center text-muted">No credit lines found in this chapter.</td>
                        </tr>
                      )}
                      {ch.perms.map((p, i) => {
                        const set = (patch: Partial<Perm>) =>
                          update((c) => ({ ...c, perms: c.perms.map((x, j) => (j === i ? { ...x, ...patch } : x)) }))
                        return (
                          <tr key={`${p.type}-${p.num}-${i}`} className={`border-t border-border align-top ${p.include ? '' : 'opacity-50'}`}>
                            <td className="px-2 py-1.5">
                              <input type="checkbox" aria-label={`Log ${p.type} ${p.num}`} checked={p.include} onChange={(e) => set({ include: e.target.checked })} />
                            </td>
                            <td className="px-2 py-1.5">
                              <select className={inputCls} value={p.type} onChange={(e) => set({ type: e.target.value })}>
                                {[...new Set([...itemTypes, p.type])].map((t) => (
                                  <option key={t}>{t}</option>
                                ))}
                              </select>
                            </td>
                            <td className="px-2 py-1.5 w-20">
                              <input className={inputCls} value={p.num} onChange={(e) => set({ num: e.target.value })} />
                            </td>
                            <td className="px-2 py-1.5 min-w-[220px]">
                              <textarea className={inputCls} rows={2} value={p.cap} onChange={(e) => set({ cap: e.target.value })} />
                            </td>
                            <td className="px-2 py-1.5 min-w-[260px]">
                              <textarea className={inputCls} rows={2} value={p.credit} onChange={(e) => set({ credit: e.target.value })} />
                              <div className="text-[11px] text-muted mt-0.5">
                                from: {p.src}
                                {p.ai === 'confirmed' && <span className={`ml-1 ${pill('ok')}`}>AI agrees</span>}
                                {p.ai === 'added' && <span className={`ml-1 ${pill('pr')}`}>found by AI</span>}
                                {p.ai === 'unverified' && <span className={`ml-1 ${pill('rd')}`}>AI · not in file</span>}
                                {p.src.includes('suggested') && <span className={`ml-1 ${pill('am')}`}>suggested · turn on to log</span>}
                                {p.pickup && <span className={`ml-1 ${pill('pr')}`} title={p.pickup}>pickup: {p.pickup}</span>}
                              </div>
                              {p.ai === 'different' && p.ai_credit && (
                                <div className="text-[11px] mt-1 px-2 py-1 rounded bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
                                  AI reads: {p.ai_credit}{' '}
                                  <button type="button" className="underline font-semibold" onClick={() => set({ credit: p.ai_credit!, ai: 'confirmed' })}>
                                    use this
                                  </button>
                                </div>
                              )}
                            </td>
                            <td className="px-2 py-1.5">
                              <div className="text-xs">{p.cls}</div>
                              <span className={pill(p.likely === 'Yes' ? 'am' : p.likely === 'No' ? 'ok' : 'gr')}>perm: {p.likely}</span>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === 'art' && (
                <div className="space-y-2">
                  <div className="text-xs text-muted">
                    One row per Figure legend, written from A26 on the chapter sheet. The art type is not in the Word file: pick it here, or leave it blank for the coordinator.
                  </div>
                  {ch.art.length > 0 && (
                    <div className="flex items-center gap-2 text-sm flex-wrap">
                      {hasArt && (
                        <button
                          type="button"
                          className={btnPrimary.replace('px-5 py-2', 'px-3 py-1.5')}
                          disabled={!ch.art.some((a) => a.sug && a.type !== a.sug)}
                          onClick={() => update((c) => ({ ...c, art: c.art.map((a) => (a.sug ? { ...a, type: a.sug } : a)) }))}
                        >
                          Accept all suggestions
                        </button>
                      )}
                      <span className="text-muted">Set all to</span>
                      {artTypes.map((t) => (
                        <button key={t} type="button" className={btn} onClick={() => update((c) => ({ ...c, art: c.art.map((a) => ({ ...a, type: t })) }))}>
                          {t}
                        </button>
                      ))}
                      {hasArt && (
                        <label className="ml-auto flex items-center gap-1.5 text-xs text-muted">
                          <input type="checkbox" checked={sizeToG} onChange={(e) => { setSizeToG(e.target.checked); if (result) setStale(true) }} />
                          Write size / DPI / colour mode to G (comments)
                        </label>
                      )}
                    </div>
                  )}
                  <div className="overflow-auto max-h-[560px] border border-border rounded-lg">
                    <table className="w-full text-sm">
                      <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
                        <tr>
                          <th className="px-2 py-2 text-left">A · Figure #</th>
                          {hasArt && <th className="px-2 py-2 text-left">Art files · size · DPI · colour</th>}
                          <th className="px-2 py-2 text-left">Art type (B–F)</th>
                          <th className="px-2 py-2 text-left">G · Note</th>
                          <th className="px-2 py-2 text-left">H · Pickup source</th>
                          {hasArt && <th className="px-2 py-2 text-left">Checks</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {ch.art.length === 0 && (
                          <tr>
                            <td colSpan={hasArt ? 6 : 4} className="px-3 py-4 text-center text-muted">No figure legends in this chapter.</td>
                          </tr>
                        )}
                        {ch.art.map((a, i) => {
                          const set = (patch: Partial<Art>) =>
                            update((c) => ({ ...c, art: c.art.map((x, j) => (j === i ? { ...x, ...patch } : x)) }))
                          return (
                            <tr key={i} className="border-t border-border">
                              <td className="px-2 py-1.5 w-48">
                                <input className={inputCls} value={a.label} onChange={(e) => set({ label: e.target.value })} />
                              </td>
                              {hasArt && (
                                <td className="px-2 py-1.5 text-xs" data-testid={`art-files-${i}`}>
                                  {(a.files ?? []).length === 0 && <span className="text-muted">—</span>}
                                  {(a.files ?? []).map((f) => (
                                    <div key={f.name} className="whitespace-nowrap" title={f.name}>
                                      <span className="font-mono">{f.name.split('/').pop()}</span>{' '}
                                      <span className="text-muted">{artDesc(f.h)}</span>
                                    </div>
                                  ))}
                                </td>
                              )}
                              <td className="px-2 py-1.5">
                                <div className="flex gap-1">
                                  {artTypes.map((t) => (
                                    <button
                                      key={t}
                                      type="button"
                                      onClick={() => set({ type: a.type === t ? '' : t })}
                                      className={`text-xs px-2 py-1 rounded-md border ${a.type === t ? 'bg-primary text-white border-primary' : 'border-border hover:border-primary'} ${
                                        a.sug === t && a.type !== t ? 'ring-2 ring-blue-300' : ''
                                      }`}
                                    >
                                      {t}
                                    </button>
                                  ))}
                                </div>
                                {a.sug && (
                                  <div className="text-[11px] text-muted mt-1">
                                    {a.type === a.sug ? (
                                      '✓ suggestion accepted'
                                    ) : (
                                      <>
                                        suggested <b>{a.sug}</b>: {a.sug_why}{' '}
                                        <button type="button" className="underline font-semibold text-primary" onClick={() => set({ type: a.sug })}>
                                          accept
                                        </button>
                                      </>
                                    )}
                                  </div>
                                )}
                              </td>
                              <td className="px-2 py-1.5">
                                <input className={inputCls} value={a.note} onChange={(e) => set({ note: e.target.value })} />
                                {hasArt && sizeToG && a.size && <div className="text-[11px] text-muted mt-0.5">+ {a.size}</div>}
                              </td>
                              <td className="px-2 py-1.5 w-56">
                                <input
                                  aria-label={`Pickup source ${a.label}`}
                                  className={inputCls}
                                  placeholder="new art"
                                  value={a.pickup ?? ''}
                                  onChange={(e) => set({ pickup: e.target.value })}
                                />
                              </td>
                              {hasArt && (
                                <td className="px-2 py-1.5">
                                  <div className="flex flex-col gap-0.5">
                                    {(a.checks ?? []).map((k, j) => (
                                      <span key={j} className={pill(k.level === 'rd' ? 'rd' : k.level === 'am' ? 'am' : k.level === 'ok' ? 'ok' : 'pr')}>{k.msg}</span>
                                    ))}
                                  </div>
                                </td>
                              )}
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                  {hasArt && unassigned.length > 0 && (
                    <div data-testid="art-unassigned" className="border border-amber-200 dark:border-amber-500/30 bg-amber-50/70 dark:bg-amber-500/10 rounded-lg px-3 py-2 text-sm">
                      <div className="font-semibold text-amber-800 dark:text-amber-300 mb-1">
                        {unassigned.length} art file(s) to assign — not matched to a figure legend
                      </div>
                      <table className="w-full text-sm">
                        <tbody>
                          {unassigned.map((u) => (
                            <tr key={u.name} className="border-t border-amber-200/70 dark:border-amber-500/20">
                              <td className="px-1 py-1 font-mono text-xs">{u.name}</td>
                              <td className="px-1 py-1 text-xs text-muted">{artDesc(u.h)}</td>
                              <td className="px-1 py-1 text-xs">{u.why}</td>
                              <td className="px-1 py-1 whitespace-nowrap">
                                <select aria-label={`Assign ${u.name}`} className="px-1.5 py-1 text-xs rounded-md bg-surface border border-border" defaultValue=""
                                  onChange={(e) => e.target.value && assignArt(u.name, e.target.value, partPick[u.name] || '')}>
                                  <option value="">— assign to —</option>
                                  {chapters.filter((c) => c.n != null).flatMap((c) =>
                                    c.art.map((a) => (
                                      <option key={`${c.n}|${a.label}`} value={`${c.n}|${a.label.split(' ')[0].replace(/[-–]/g, '.')}`}>
                                        Ch {c.n} · Figure {a.label}
                                      </option>
                                    )),
                                  )}
                                  <option value="__skip">Leave out</option>
                                </select>{' '}
                                <select aria-label={`Part for ${u.name}`} className="px-1.5 py-1 text-xs rounded-md bg-surface border border-border"
                                  value={partPick[u.name] || ''} onChange={(e) => setPartPick({ ...partPick, [u.name]: e.target.value })}>
                                  <option value="">no part</option>
                                  {'ABCDEFGH'.split('').map((p) => (
                                    <option key={p}>{p}</option>
                                  ))}
                                </select>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {hasArt && (artMatch?.skipped.length ?? 0) > 0 && (
                    <div className="text-xs text-muted" title={artMatch!.skipped.map((s) => `${s.name}: ${s.why}`).join('\n')}>
                      {artMatch!.skipped.length} file(s) left out (old versions, not art files or left out by you) — hover to see them.
                    </div>
                  )}
                </div>
              )}

              {tab === 'flags' && (
                <div className="space-y-1.5">
                  {ch.flags.length === 0 && <div className="text-sm text-muted">Nothing to review.</div>}
                  {ch.flags.map((f, i) => (
                    <label key={i} className={`flex items-start gap-2 px-3 py-2 rounded-lg border border-border text-sm ${f.done ? 'opacity-60' : ''}`}>
                      <input
                        type="checkbox"
                        className="mt-0.5"
                        checked={f.done}
                        onChange={(e) =>
                          setChapters((cs) => cs.map((c, ci) => (ci === sel ? { ...c, flags: c.flags.map((x, j) => (j === i ? { ...x, done: e.target.checked } : x)) } : c)))
                        }
                      />
                      <span className={pill('pr')}>{f.area}</span>
                      <span className={f.done ? 'line-through' : ''}>{f.msg}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between bg-card border border-border rounded-xl px-4 py-3">
            <div className="text-sm text-muted">
              {chapters.length} chapter(s) · {permCount} permission row(s) · {openFlags} point(s) to review
            </div>
            <div className="flex items-center gap-2">
              {projectId && !allReviewed && <span className="text-xs text-red-700">🔒 Fill template opens when all {chapters.length} chapters are reviewed ({reviewedCount} done)</span>}
              {projectId && <button type="button" className={allReviewed ? btn : btnPrimary} onClick={() => goto(3)}>Review chapters →</button>}
              <button type="button" onClick={runBuild} disabled={running !== null || !allReviewed} className={allReviewed ? btnPrimary : btn} title={allReviewed ? '' : 'Mark every chapter reviewed in step 3 first'}>
                {running === 'build' ? <Loader2 size={16} className="animate-spin" /> : <ChevronRight size={16} />}
                Fill template
              </button>
            </div>
          </div>
        </>
      )}

      {/* 3 · REVIEW: each chapter's Word file next to its values; add what the tool missed, remove what it should not log */}
      {step === 3 && projectId && ch && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-[minmax(150px,1fr)_minmax(0,9fr)] gap-3" data-testid="review-step">
            <div className="bg-card border border-border rounded-xl p-3 space-y-1.5 max-h-[calc(100vh-150px)] overflow-auto">
              <div className="text-xs font-semibold text-muted uppercase tracking-wider px-1 pb-1">
                Chapters ({chapters.length}) · {reviewedCount} reviewed
              </div>
              {chapters.map((c, i) => {
                const open = c.flags.filter((f) => !f.done).length
                return (
                  <button key={c.pkey || c.file} type="button" onClick={() => setSel(i)}
                    className={`w-full text-left px-3 py-2 rounded-lg border text-sm ${i === sel ? 'border-primary bg-primary/5' : 'border-border hover:border-primary'}`}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{c.sheet ?? 'No chapter #'}</span>
                      {c.reviewed ? <span className={pill('ok')}>✔ reviewed</span> : open ? <span className={pill('am')}>{open} to check</span> : <span className={pill('gr')}>not reviewed</span>}
                    </div>
                    <div className="text-xs text-muted truncate" title={c.file}>{c.title || c.file}</div>
                  </button>
                )
              })}
            </div>
            <div className="bg-card border border-border rounded-xl p-2 min-w-0">
              {ch.pkey ? (
                <ChapterReview
                  key={ch.pkey}
                  embedded={{
                    pid: Number(projectId),
                    pkey: ch.pkey,
                    chapter: ch,
                    onChapter: (nc: Chapter) => setChapters((cs) => cs.map((c) => (c.pkey === nc.pkey ? nc : c))),
                    onReviewed: (v) => {
                      if (!v) return
                      const next = chapters.findIndex((c, i) => i > sel && !c.reviewed)
                      if (next >= 0) setSel(next)
                    },
                  }}
                />
              ) : (
                <div className="text-sm text-muted p-6">This chapter has no stored Word file to review.</div>
              )}
            </div>
          </div>
          <div className="flex items-center gap-3 bg-card border border-border rounded-xl px-4 py-3 flex-wrap" data-testid="review-footer">
            <span className="text-sm"><b>{reviewedCount} of {chapters.length}</b> chapters reviewed</span>
            <div className="h-1.5 w-48 bg-border rounded overflow-hidden"><div className="h-full bg-emerald-600" style={{ width: `${(100 * reviewedCount) / Math.max(chapters.length, 1)}%` }} /></div>
            <span className={`text-xs ml-auto ${allReviewed ? 'text-emerald-700' : 'text-red-700'}`}>
              {allReviewed ? '✔ All chapters reviewed' : `🔒 ${chapters.length - reviewedCount} chapter(s) not reviewed — Fill template opens when all are reviewed`}
            </span>
            <button type="button" className={btn} onClick={() => setStep(2)}>← Back to values</button>
            <button type="button" onClick={runBuild} disabled={running !== null || !allReviewed} className={btnPrimary}>
              {running === 'build' ? <Loader2 size={16} className="animate-spin" /> : <ChevronRight size={16} />}
              Fill template
            </button>
          </div>
        </>
      )}

      {/* 4 · FILL TEMPLATE */}
      {step === 4 && result && (
        <div className="space-y-4">
          {stale && (
            <div className="flex items-center gap-2 text-sm px-4 py-2.5 rounded-xl border border-amber-200 bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle size={15} /> Values were edited after this fill.
              <button type="button" onClick={runBuild} className="underline font-semibold">Fill again</button>
            </div>
          )}
          {result.warnings.length > 0 && (
            <div className="bg-card border border-amber-200 rounded-xl p-4 text-sm space-y-1">
              <div className="font-semibold text-amber-700 dark:text-amber-300">Warnings</div>
              {result.warnings.map((w, i) => (
                <div key={i}>• {w}</div>
              ))}
            </div>
          )}
          {co && (
            <Castoff
              chapters={chapters}
              book={book}
              setBook={setBook}
              data={co}
              setData={setCo}
              estimates={estimates}
              onShow={(cell) => setFocus({ sheet: 'MS LOG', cell, n: Date.now() })}
            />
          )}
          {result.grids && <XlWorkbook grids={result.grids} filename={result.filename} calc={co?.calc} focus={focus} />}
          {!result.grids && (
          <div className="bg-card border border-border rounded-xl p-4">
            <div className="flex items-center gap-2 mb-3 flex-wrap">
              <div className="font-semibold">Cells written</div>
              <span className={pill('ok')}>{result.writes.filter((w) => !w.skipped).length} written</span>
              {result.writes.some((w) => w.skipped) && <span className={pill('am')}>{result.writes.filter((w) => w.skipped).length} skipped</span>}
              <select className="ml-auto px-2 py-1 text-sm rounded-lg bg-surface border border-border" value={writeSheet} onChange={(e) => setWriteSheet(e.target.value)}>
                <option value="">All sheets</option>
                {sheets.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </div>
            <div className="overflow-auto max-h-[560px] border border-border rounded-lg">
              <table className="w-full text-sm">
                <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
                  <tr>
                    <th className="px-2 py-2 text-left">Sheet</th>
                    <th className="px-2 py-2 text-left">Cell</th>
                    <th className="px-2 py-2 text-left">Value</th>
                  </tr>
                </thead>
                <tbody>
                  {shownWrites.map((w, i) => (
                    <tr key={i} className="border-t border-border">
                      <td className="px-2 py-1 whitespace-nowrap">{w.sheet}</td>
                      <td className="px-2 py-1 font-mono">{w.cell}</td>
                      <td className={`px-2 py-1 ${w.skipped ? 'text-amber-700' : ''}`}>
                        {String(w.value)}
                        {w.skipped && <span className="ml-2 text-xs">(skipped: {w.skipped})</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          )}
          <div className="flex justify-between">
            <button type="button" className={btn} onClick={() => setStep(2)}>Back to values</button>
            <button type="button" className={btnPrimary} onClick={() => setStep(5)}>
              <ChevronRight size={16} /> Output
            </button>
          </div>
        </div>
      )}

      {/* 5 · OUTPUT */}
      {step === 5 && result && (
        <div className="space-y-4">
          <div className="bg-card border border-border rounded-xl p-5 flex items-center gap-4 flex-wrap">
            <FileSpreadsheet size={28} className="text-emerald-600" />
            <div className="flex-1 min-w-[200px]">
              <div className="font-semibold">{result.filename}</div>
              <div className="text-sm text-muted">
                {projectId && version != null && <span className="font-semibold text-emerald-700 dark:text-emerald-400">Saved to the project as v{version}. </span>}
                {chapters.length} chapter sheet(s), MS LOG and {permCount} Permissions Log row(s).
                {stale && ' Values were edited after this fill: fill again to include them.'}
              </div>
              {co && (
                <div data-testid="castoff-summary" className={`text-sm mt-0.5 ${co.status === 'over' ? 'text-red-600' : co.status === 'under' ? 'text-amber-700' : 'text-muted'}`}>
                  {castoffSummary(co, book.budget)}
                </div>
              )}
            </div>
            {stale && (
              <button type="button" onClick={runBuild} disabled={running !== null} className={btn}>
                <RefreshCw size={14} /> Fill again
              </button>
            )}
            <button type="button" onClick={download} className={btnPrimary}>
              <Download size={16} /> Download workbook
            </button>
          </div>

          <div className="bg-card border border-border rounded-xl p-4">
            <div className="font-semibold mb-2">Workbook checks</div>
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-sm">
              {(
                [
                  ['Opens without error', result.sanity.opens],
                  ['Dropdowns kept (Status, Item type)', result.sanity.dropdowns_kept],
                  [`External links kept (${result.sanity.external_links})`, true],
                  [`Custom XML kept (${result.sanity.custom_xml})`, true],
                  ['Formulas recalculate on open', result.sanity.recalc_on_open],
                ] as const
              ).map(([l, ok]) => (
                <div key={l} className="flex items-center gap-1.5">
                  {ok ? <CheckCircle2 size={15} className="text-emerald-600" /> : <AlertTriangle size={15} className="text-red-600" />}
                  {l}
                </div>
              ))}
            </div>
            {result.sanity.open_error && <div className="text-sm text-red-600 mt-2">{result.sanity.open_error}</div>}
          </div>

          {result.comparison?.error && <div className="text-sm text-red-600">{result.comparison.error}</div>}
          {result.comparison && !result.comparison.error && <CompareView cmp={result.comparison} />}
        </div>
      )}
    </div>
  )
}

function CompareView({ cmp }: { cmp: Comparison }) {
  const [view, setView] = useState<'cells' | 'perms' | 'figs'>('cells')
  const cells = cmp.cells.filter((c) => c.field !== 'MSP')
  const msp = cmp.cells.filter((c) => c.field === 'MSP')
  const s = cmp.perm_stats
  const kpis = [
    ['Chapter cells', `${cells.filter((c) => c.ok).length}/${cells.length}`],
    ['MSP exact', `${msp.filter((c) => c.ok).length}/${msp.length}`],
    ['Perm rows found', `${s.found}/${s.expected}`],
    ['Same credit', `${s.credit_match}/${s.found}`],
    ['Figure lists', `${cmp.figs.filter((f) => f.ok).length}/${cmp.figs.length}`],
  ]
  return (
    <div className="bg-card border border-border rounded-xl p-4 space-y-3">
      <div className="font-semibold">Compared with the expected log</div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
        {kpis.map(([l, v]) => (
          <div key={l} className="border border-border rounded-lg px-3 py-2">
            <div className="text-lg font-bold">{v}</div>
            <div className="text-[11px] uppercase tracking-wider text-muted">{l}</div>
          </div>
        ))}
      </div>
      <div className="flex gap-1 border-b border-border">
        {(
          [
            ['cells', 'Chapter cells'],
            ['perms', 'Permissions Log'],
            ['figs', 'Figure lists'],
          ] as const
        ).map(([k, l]) => (
          <button
            key={k}
            type="button"
            onClick={() => setView(k)}
            className={`px-3 py-2 text-sm font-semibold border-b-2 -mb-px ${view === k ? 'border-primary text-primary' : 'border-transparent text-muted'}`}
          >
            {l}
          </button>
        ))}
      </div>
      <div className="overflow-auto max-h-[520px] border border-border rounded-lg">
        <table className="w-full text-sm">
          <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
            {view === 'cells' && (
              <tr>
                <th className="px-2 py-2 text-left">Ch</th><th className="px-2 py-2 text-left">Cell</th><th className="px-2 py-2 text-left">Tool</th><th className="px-2 py-2 text-left">Expected</th>
              </tr>
            )}
            {view === 'perms' && (
              <tr>
                <th className="px-2 py-2 text-left">Ch</th><th className="px-2 py-2 text-left">Item</th><th className="px-2 py-2 text-left">Tool credit</th><th className="px-2 py-2 text-left">Expected credit</th><th className="px-2 py-2 text-left">Result</th>
              </tr>
            )}
            {view === 'figs' && (
              <tr>
                <th className="px-2 py-2 text-left">Ch</th><th className="px-2 py-2 text-left">Tool</th><th className="px-2 py-2 text-left">Expected</th>
              </tr>
            )}
          </thead>
          <tbody>
            {view === 'cells' &&
              cmp.cells.map((c, i) => (
                <tr key={i} className="border-t border-border">
                  <td className="px-2 py-1">{c.ch}</td>
                  <td className="px-2 py-1 whitespace-nowrap"><span className="font-mono">{c.cell}</span> {c.field}</td>
                  <td className={`px-2 py-1 ${c.ok ? 'bg-emerald-50 dark:bg-emerald-500/10' : 'bg-red-50 dark:bg-red-500/10'}`}>{c.ours}</td>
                  <td className="px-2 py-1">{c.expected}</td>
                </tr>
              ))}
            {view === 'perms' &&
              cmp.perms.map((p, i) => (
                <tr key={i} className="border-t border-border align-top">
                  <td className="px-2 py-1">{p.ch}</td>
                  <td className="px-2 py-1 whitespace-nowrap">{p.type} {p.num}</td>
                  <td className="px-2 py-1">{p.ours}</td>
                  <td className="px-2 py-1">{p.expected}</td>
                  <td className="px-2 py-1">
                    <span className={pill(p.state === 'ok' ? 'ok' : p.state === 'miss' ? 'rd' : 'am')}>
                      {{ ok: 'same', credit: 'credit differs', miss: 'not found', extra: 'extra' }[p.state]}
                    </span>
                  </td>
                </tr>
              ))}
            {view === 'figs' &&
              cmp.figs.map((f, i) => (
                <tr key={i} className="border-t border-border align-top">
                  <td className="px-2 py-1">{f.ch}</td>
                  <td className={`px-2 py-1 ${f.ok ? 'bg-emerald-50 dark:bg-emerald-500/10' : 'bg-red-50 dark:bg-red-500/10'}`}>{f.ours.join(', ')}</td>
                  <td className="px-2 py-1">{f.expected.join(', ')}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default EcTool
