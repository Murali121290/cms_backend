// EC Tool projects: shared types, API calls and small pieces for the Projects, Project, Batch and Dashboard pages.
// API: app/domains/post_prod/ec_tool/projects_api.py
import { NavLink } from 'react-router-dom'

export const API = '/api/v2/ec-tool'

export interface RunInfo {
  id: number
  project_id: number
  batch_id: number | null
  kind: 'read' | 'build'
  status: 'running' | 'done' | 'failed'
  progress: number
  message: string | null
  user_id: number | null
  user_name: string | null
  files: number
  chapters: number
  started_at: string
  finished_at: string | null
  duration_s: number | null
  error: string | null
  output_version: number | null
  project_title?: string
  project_edition?: string | null
  client?: string
  batch?: BatchInfo
}

export interface Conflict {
  key: string
  sheet: string
  new: FileBrief[]
  old: FileBrief[]
}
export interface FileBrief {
  rel: string
  file: string
  batch: number | null
  words: number
  figs: number
  refs: number | null
  tables: number | null
  title: string
}

export interface MergeSummary {
  new: string[]
  replaced: string[]
  updated: string[]
  kept: string[]
  lost: string[]
  dropped_old: string[]
  not_used: string[]
}

export interface BatchInfo {
  id: number
  n: number
  label: string | null
  status: 'reading' | 'review' | 'merged' | 'failed' | 'discarded'
  user_name: string | null
  files: number
  n_new: number
  n_replaced: number
  n_updated: number
  n_kept: number
  summary: {
    duplicates?: string[]
    plan?: { conflicts: Conflict[]; new_keys: string[]; updated_keys: string[]; sheets: Record<string, string>; conversion?: { converted: number; errors: string[] } }
    merge?: MergeSummary
    decisions?: Record<string, string>
  }
  output_version: number | null
  created_at: string
  merged_at: string | null
}

export interface Project {
  id: number
  client: string
  client_code: string | null
  title: string
  edition: string | null
  isbn: string | null
  author: string | null
  expected_chapters: number | null
  assignee: string | null
  setup: Record<string, any>
  chapters: number
  latest_version: number
  output_stale: boolean
  status: 'new' | 'in_progress' | 'complete'
  owner_id: number | null
  owner_name: string | null
  created_at: string
  updated_at: string
  mine: boolean
  can_edit: boolean
  files_purged: boolean
  last_run: RunInfo | null
  batches: number | null
}

export interface StoredFile {
  id: number
  batch_id: number | null
  role: 'input' | 'template' | 'output' | 'prev_log'
  rel: string
  name: string
  size: number
  version: number | null
  state: 'active' | 'replaced' | 'not_used' | 'duplicate'
  note: any
  created_at: string
}

export interface LightChapter {
  sheet: string
  title: string
  author: string
  files: string[]
  batch: number | null
  batches: number[]
  origin: 'new' | 'replaced' | 'updated' | 'kept' | null
  msp: number | null
  refs: number | null
  tables: number | null
  boxes: number
  figs: number
  perms: number
  flags: number
  pkey?: string
  reviewed?: { by: string; at: string } | null
}

export interface ProjectDetail {
  project: Project
  batches: BatchInfo[]
  runs: RunInfo[]
  files: StoredFile[]
  chapters: LightChapter[]
}

async function failText(res: Response): Promise<string> {
  try {
    const d = await res.json()
    if (typeof d.detail === 'string') return d.detail
  } catch {
    /* not JSON */
  }
  return `Request failed (${res.status})`
}

export async function getJSON<T>(url: string): Promise<T> {
  const res = await fetch(url)
  if (!res.ok) throw new Error(await failText(res))
  return res.json()
}

export async function sendJSON<T>(url: string, method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', body?: unknown): Promise<T> {
  const res = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!res.ok) throw new Error(await failText(res))
  return res.json()
}

export async function sendForm<T>(url: string, fd: FormData): Promise<T> {
  const res = await fetch(url, { method: 'POST', body: fd })
  if (!res.ok) throw new Error(await failText(res))
  return res.json()
}

/** SHA-256 of a file, in the browser (to spot a file the project already has before uploading it). */
export async function fileHash(f: File): Promise<string> {
  try {
    const buf = await f.arrayBuffer()
    const h = await crypto.subtle.digest('SHA-256', buf)
    return Array.from(new Uint8Array(h)).map((b) => b.toString(16).padStart(2, '0')).join('')
  } catch {
    return ''
  }
}

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const pad = (n: number) => String(n).padStart(2, '0')

/** '18-Dec-26 14:20' in the user's local time. */
export function fmtWhen(iso: string | null | undefined, withSeconds = false): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return '—'
  return `${pad(d.getDate())}-${MON[d.getMonth()]}-${String(d.getFullYear()).slice(2)} ${pad(d.getHours())}:${pad(d.getMinutes())}${withSeconds ? ':' + pad(d.getSeconds()) : ''}`
}

export function fmtDur(s: number | null | undefined): string {
  if (s == null) return '—'
  const t = Math.round(s)
  if (t < 60) return `${t} s`
  if (t < 3600) return `${Math.floor(t / 60)} m ${pad(t % 60)} s`
  return `${Math.floor(t / 3600)} h ${pad(Math.floor((t % 3600) / 60))} m`
}

export function fmtSize(b: number): string {
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${Math.round(b / 1024)} KB`
  return `${(b / 1024 / 1024).toFixed(1)} MB`
}

export const bookName = (p: { title: string; edition?: string | null }) => `${p.title}${p.edition ? `, ${p.edition}e` : ''}`

export const tone = {
  ok: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300',
  am: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
  rd: 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300',
  bl: 'bg-primary/10 text-primary',
  vi: 'bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
  gr: 'bg-surface text-muted border border-border',
}
export const pillCls = (t: keyof typeof tone) => `${tone[t]} inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-full whitespace-nowrap`
export const btn = 'inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg border border-border hover:border-primary hover:text-primary disabled:opacity-50'
export const btnPrimary = 'inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-primary text-white text-sm font-semibold hover:opacity-90 disabled:opacity-50'
export const inputCls = 'px-2.5 py-1.5 text-sm rounded-lg bg-surface border border-border focus:outline-none focus:border-primary'
export const card = 'bg-card border border-border rounded-xl p-4 shadow-sm'

export const STATUS_LABEL: Record<Project['status'], string> = { new: 'New', in_progress: 'In progress', complete: 'Complete' }
export const statusTone = (s: string): keyof typeof tone =>
  ({ complete: 'ok', done: 'ok', merged: 'ok', in_progress: 'bl', running: 'bl', reading: 'bl', review: 'am', failed: 'rd', new: 'gr', discarded: 'gr' } as Record<string, keyof typeof tone>)[s] ?? 'gr'

/** Header and the EC Tool's own tabs: Projects · Dashboard · Quick run. */
export function EcHeader({ sub }: { sub?: string }) {
  const tab = ({ isActive }: { isActive: boolean }) =>
    `px-3.5 py-2.5 text-sm font-semibold border-b-2 -mb-px ${isActive ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-primary'}`
  return (
    <div>
      <div className="flex items-center gap-3 pb-3">
        <div className="flex-shrink-0 bg-white rounded-lg px-2 py-1.5 border border-border/60">
          <img src="/portal-assets/s4c-logo.png" alt="S4Carlisle Publishing Services" className="h-9 w-auto block" />
        </div>
        <div className="flex-1">
          <h1 className="text-xl font-bold font-serif text-text m-0">WKH EC Tool</h1>
          <p className="text-sm text-muted m-0">{sub ?? 'Read tagged chapter Word files and fill the WK Manuscript, Art & Permissions Log.'}</p>
        </div>
      </div>
      <nav className="flex gap-1 border-b border-border" aria-label="EC Tool">
        <NavLink to="/ec-tool" end className={tab}>Projects</NavLink>
        <NavLink to="/ec-tool/dashboard" className={tab}>Dashboard</NavLink>
        <span className="flex-1" />
        <NavLink to="/ec-tool/run" className={tab} title="Today's one-off run: nothing is saved">Quick run (not saved)</NavLink>
      </nav>
    </div>
  )
}
