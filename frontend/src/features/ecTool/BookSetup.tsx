import { useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'

// ---- Book setup (step 1): MS-page method, chapter structure, previous edition log — remembered per book title

export type MspMethod = 'words' | 'chars' | 'word_pages' | 'std' | 'layout'
export interface Setup {
  msp: { method: MspMethod; per_page: string; round: string }
  structure: '' | 'ch' | 'sec' | 'roll'
  naming: 'id_title' | 'id'
  prevPath: string
  pattern: string
  prevAuthor: string
  prevIsbn: string
}
export interface MspMethodInfo {
  label: string
  per_page: number | null
}

export const DEFAULT_PATTERN = 'Pick up from {author} {isbn} ch {ch:02} -{label}'
export const emptySetup = (): Setup => ({
  msp: { method: 'words', per_page: '', round: '1' },
  structure: '',
  naming: 'id_title',
  prevPath: '',
  pattern: DEFAULT_PATTERN,
  prevAuthor: '',
  prevIsbn: '',
})

const STORE = 'ecTool.setup.v1'
const read = (): Record<string, Setup> => {
  try {
    return JSON.parse(localStorage.getItem(STORE) || '{}') || {}
  } catch {
    return {}
  }
}
const key = (title: string) => (title || '').trim().toLowerCase() || '__last'
export const loadSetup = (title: string): Setup => {
  const s = read()
  return { ...emptySetup(), ...(s[key(title)] || s.__last || {}) }
}
export const saveSetup = (title: string, setup: Setup) => {
  try {
    const s = read()
    s[key(title)] = setup
    s.__last = setup
    localStorage.setItem(STORE, JSON.stringify(s))
  } catch {
    /* storage blocked: the settings still apply to this run */
  }
}

/** What goes to /extract and /regroup. */
export const mspPayload = (s: Setup) => ({
  method: s.msp.method,
  per_page: s.msp.per_page === '' ? null : Number(s.msp.per_page),
  round: Number(s.msp.round),
})

const FALLBACK_METHODS: Record<MspMethod, MspMethodInfo> = {
  words: { label: 'Body words ÷ words per page', per_page: 250 },
  chars: { label: 'Body characters ÷ characters per page', per_page: 1500 },
  word_pages: { label: "Word's saved page count × body share", per_page: null },
  std: { label: 'Standard manuscript page (12-pt, double-spaced)', per_page: 276 },
  layout: { label: 'Standard layout: set to Times New Roman 12 pt, double-spaced, 1-inch margins, then pages counted', per_page: null },
}
const ROUNDS: [string, string][] = [['1', 'Whole page (up)'], ['2', 'Half page'], ['4', 'Quarter page'], ['-4', 'Nearest ¼'], ['0', 'No rounding']]
const STRUCTURES: [Setup['structure'], string, string][] = [
  ['', 'Detect', 'From the file and folder names'],
  ['ch', 'Chapters', 'One sheet per chapter (Ch 1, Ch 2 …)'],
  ['sec', 'Sections', 'One sheet per section (1.1, 2.27 …), as Restrepo / Sweitzer'],
  ['roll', 'Roll up', 'Topic files added together, one sheet per “Section …” folder (Gomella)'],
]

const inputCls = 'w-full px-2.5 py-1.5 text-sm rounded-lg bg-surface border border-border focus:outline-none focus:border-primary'
const btn = 'inline-flex items-center gap-1.5 text-sm px-3 py-1.5 rounded-lg border border-border hover:border-primary hover:text-primary disabled:opacity-50'
const seg = (on: boolean) =>
  `px-3 py-1.5 text-sm font-semibold ${on ? 'bg-primary text-white' : 'bg-card hover:text-primary'}`
const h = 'text-xs font-semibold text-muted uppercase tracking-wider'

function mspExample(s: Setup, methods: Record<string, MspMethodInfo>): string {
  const m = methods[s.msp.method] || FALLBACK_METHODS[s.msp.method]
  const pp = Number(s.msp.per_page) || m.per_page || 250
  const round = Number(s.msp.round)
  const x = s.msp.method === 'chars' ? 15600 / pp : s.msp.method === 'word_pages' ? 10.4 : s.msp.method === 'layout' ? 10.37 : 2600 / pp
  const v = round < 0 ? Math.round(x * -round) / -round : round ? Math.ceil(x * round - 1e-9) / round : Math.round(x * 100) / 100
  const how = s.msp.method === 'chars' ? `15,600 characters ÷ ${pp}` : s.msp.method === 'word_pages' ? '12 Word pages × 87% body' : s.msp.method === 'layout' ? 'laid out in the standard format: 10 pages + 37% of the last' : `2,600 words ÷ ${pp}`
  return `Example: ${how} = ${x.toFixed(2)} → ${v}`
}

export function BookSetup({
  setup, setSetup, methods, prevFile, setPrevFile,
}: {
  setup: Setup
  setSetup: (s: Setup) => void
  methods: Record<string, MspMethodInfo>
  prevFile: File | null
  setPrevFile: (f: File | null) => void
}) {
  const fileRef = useRef<HTMLInputElement>(null)
  const all = { ...FALLBACK_METHODS, ...methods } as Record<MspMethod, MspMethodInfo>
  const set = (patch: Partial<Setup>) => setSetup({ ...setup, ...patch })
  const setMsp = (patch: Partial<Setup['msp']>) => set({ msp: { ...setup.msp, ...patch } })
  return (
    <div data-testid="book-setup" className="grid grid-cols-1 lg:grid-cols-3 gap-5">
      <div className="space-y-2">
        <div className="font-semibold">MS pages (B6)</div>
        <div className="text-xs text-muted">How manuscript pages are counted. Remembered per book title; the rule is shown with each B6 value.</div>
        <div className={h}>Method</div>
        <div role="radiogroup" aria-label="MS page method" className="space-y-1">
          {(Object.keys(all) as MspMethod[]).map((k) => (
            <label key={k} className="flex items-center gap-2 text-sm cursor-pointer">
              <input type="radio" name="msp-method" checked={setup.msp.method === k} onChange={() => setMsp({ method: k, per_page: '' })} />
              {all[k].label}
            </label>
          ))}
        </div>
        {all[setup.msp.method]?.per_page != null && (
          <label className="flex items-center gap-2 text-sm">
            {setup.msp.method === 'chars' ? 'Characters' : 'Words'} per page
            <input
              aria-label="Per page"
              type="number"
              min={50}
              className={`${inputCls} !w-24`}
              placeholder={String(all[setup.msp.method].per_page)}
              value={setup.msp.per_page}
              onChange={(e) => setMsp({ per_page: e.target.value })}
            />
          </label>
        )}
        {setup.msp.method === 'layout' && (
          <div className="text-xs text-muted">A copy of each chapter is laid out (about 5–20 s per chapter); the Word file itself is not changed.</div>
        )}
        <div className={h}>Round to</div>
        <div role="radiogroup" aria-label="MS page rounding" className="inline-flex rounded-lg border border-border overflow-hidden">
          {ROUNDS.map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={setup.msp.round === v} className={seg(setup.msp.round === v)} onClick={() => setMsp({ round: v })}>
              {l}
            </button>
          ))}
        </div>
        <div className="text-xs text-muted">{mspExample(setup, all)}</div>
      </div>

      <div className="space-y-2">
        <div className="font-semibold">Chapter structure</div>
        <div className="text-xs text-muted">Found from the file and folder names; after reading, the Files → sheets table shows each file's sheet and you can change it.</div>
        <div role="radiogroup" aria-label="Chapter structure" className="space-y-1">
          {STRUCTURES.map(([v, l, tip]) => (
            <label key={l} className="flex items-start gap-2 text-sm cursor-pointer">
              <input type="radio" name="structure" className="mt-1" checked={setup.structure === v} onChange={() => set({ structure: v })} />
              <span>
                <b>{l}</b> <span className="text-muted text-xs">· {tip}</span>
              </span>
            </label>
          ))}
        </div>
        <div className={h}>Section sheet names</div>
        <div role="radiogroup" aria-label="Section sheet names" className="inline-flex rounded-lg border border-border overflow-hidden">
          {(
            [
              ['id_title', '1.1 Mental status exam'],
              ['id', '1.1'],
            ] as const
          ).map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={setup.naming === v} className={seg(setup.naming === v)} onClick={() => set({ naming: v })}>
              {l}
            </button>
          ))}
        </div>
        <div className="text-xs text-muted">.doc files are converted to .docx on the server before reading (the originals are not changed).</div>
      </div>

      <div className="space-y-2">
        <div className="font-semibold">Previous edition log (optional)</div>
        <div className="text-xs text-muted">
          Suggests the art log's <b>H · Pickup info / Source</b>. Give the path to the last edition's log on a shared folder, or choose the file.
        </div>
        <input
          aria-label="Previous log path"
          className={inputCls}
          placeholder="\\fileserver\WK\Hall 11e\Hall_Manuscript and Art Log.xlsx"
          value={setup.prevPath}
          onChange={(e) => set({ prevPath: e.target.value })}
        />
        <div className="flex items-center gap-2 text-sm flex-wrap">
          <span className="text-muted text-xs">or</span>
          <button type="button" className={btn} onClick={() => fileRef.current?.click()}>
            Choose file…
          </button>
          <input
            ref={fileRef}
            data-testid="prev-log-input"
            type="file"
            accept=".xlsx,.xlsm"
            className="hidden"
            onChange={(e) => setPrevFile(e.target.files?.[0] ?? null)}
          />
          {prevFile && (
            <span className="text-xs">
              {prevFile.name}{' '}
              <button type="button" className="text-muted hover:text-red-600 underline" onClick={() => setPrevFile(null)}>
                remove
              </button>
            </span>
          )}
        </div>
        <div className="grid grid-cols-2 gap-2">
          <input aria-label="Previous author" className={inputCls} placeholder="Author (from the log)" value={setup.prevAuthor} onChange={(e) => set({ prevAuthor: e.target.value })} />
          <input aria-label="Previous ISBN" className={inputCls} placeholder="ISBN (from the log)" value={setup.prevIsbn} onChange={(e) => set({ prevIsbn: e.target.value })} />
        </div>
        <div className={h}>Pickup text</div>
        <input aria-label="Pickup pattern" className={`${inputCls} font-mono text-xs`} value={setup.pattern} onChange={(e) => set({ pattern: e.target.value })} />
        <div className="text-xs text-muted">
          {'{author} {isbn} {ch:02} {label}'} are filled in. Matched by chapter + figure number and legend wording (renumbered figures too). Suggestions are shown in step 2, switched off.
        </div>
      </div>
    </div>
  )
}

// ---- Files → sheets (step 2): each uploaded file's role and target sheet, editable → /regroup

export interface GroupRow {
  rel: string
  file: string
  role: string
  role_label: string
  why: string
  key: string | null
  sheet: string | null
  logged: boolean
  words: number
  converted: boolean
}
export interface Grouping {
  structure: 'ch' | 'sec' | 'roll'
  auto: 'ch' | 'sec' | 'roll'
  why: string
  rows: GroupRow[]
}
export type Overrides = Record<string, { role?: string; sheet?: string }>

const ROLES: [string, string][] = [
  ['chapter', 'Chapter'], ['topic', 'Topic'], ['figures', 'Figures doc'], ['references', 'References'], ['tables', 'Tables'],
  ['front', 'Front matter'], ['glossary', 'Glossary'], ['appendix', 'Appendix'], ['notes', 'Notes'], ['index', 'Index'], ['skip', 'Skip'],
]

export function FilesSheets({
  grouping, overrides, onChange, busy,
}: {
  grouping: Grouping
  overrides: Overrides
  onChange: (o: Overrides) => void
  busy: boolean
}) {
  const [open, setOpen] = useState(grouping.structure !== 'ch' || grouping.rows.some((r) => !r.logged))
  const notLogged = grouping.rows.filter((r) => !r.logged).length
  const sheets = new Set(grouping.rows.filter((r) => r.logged).map((r) => r.sheet))
  const set = (rel: string, patch: { role?: string; sheet?: string }) => onChange({ ...overrides, [rel]: { ...overrides[rel], ...patch } })
  return (
    <div data-testid="files-sheets" className="bg-card border border-border rounded-xl p-4 space-y-2">
      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" className="font-semibold hover:text-primary" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? '▾' : '▸'} Files → sheets
        </button>
        <span className="text-xs text-muted">
          {grouping.rows.length} file(s) → {sheets.size} sheet(s){notLogged ? ` · ${notLogged} not logged` : ''} · {grouping.why}
        </span>
        {busy && <Loader2 size={14} className="animate-spin text-muted" />}
      </div>
      {open && (
        <div className="overflow-auto max-h-[360px] border border-border rounded-lg">
          <table className="w-full text-sm">
            <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
              <tr>
                <th className="px-2 py-2 text-left">File</th>
                <th className="px-2 py-2 text-left">Role</th>
                <th className="px-2 py-2 text-left">Sheet</th>
                <th className="px-2 py-2 text-right">Words</th>
                <th className="px-2 py-2 text-left">Why</th>
              </tr>
            </thead>
            <tbody>
              {grouping.rows.map((r) => (
                <tr key={r.rel} className={`border-t border-border ${r.logged ? '' : 'opacity-60'}`}>
                  <td className="px-2 py-1 max-w-[340px] truncate" title={r.rel}>
                    {r.rel}
                    {r.converted && <span className="ml-1 text-[11px] text-amber-700 dark:text-amber-300">(.doc converted)</span>}
                  </td>
                  <td className="px-2 py-1">
                    <select
                      aria-label={`Role of ${r.file}`}
                      className="px-1.5 py-1 text-sm rounded bg-surface border border-border"
                      value={r.role}
                      onChange={(e) => set(r.rel, { role: e.target.value })}
                    >
                      {ROLES.map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="px-2 py-1">
                    <input
                      aria-label={`Sheet of ${r.file}`}
                      className="px-1.5 py-1 text-sm rounded bg-surface border border-border w-48"
                      defaultValue={r.sheet ?? ''}
                      placeholder="choose a sheet"
                      onBlur={(e) => e.target.value !== (r.sheet ?? '') && set(r.rel, { sheet: e.target.value })}
                      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
                    />
                  </td>
                  <td className="px-2 py-1 text-right tabular-nums">{r.words ? r.words.toLocaleString() : ''}</td>
                  <td className="px-2 py-1 text-xs text-muted">{r.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ---- Pickup suggestions (step 2, Art log): from the previous edition log, switched off until accepted

export interface PickupSuggestion {
  slot: number
  sheet: string
  label: string
  prev_ch: string
  text: string
  from: string
  score: number
  why: string
  strong: boolean
}
export interface PickupResult {
  source: string
  prev: { title: string; isbn: string; author: string; surname: string; n_art: number; n_perm: number; n_chapters: number }
  pattern: string
  suggestions: PickupSuggestion[]
  unmatched_prev: Record<string, string[]>
}

export function PickupPanel({
  res, slot, accepted, onAccept,
}: {
  res: PickupResult
  slot: number | null | undefined
  accepted: (label: string) => string | undefined
  onAccept: (items: PickupSuggestion[]) => void
}) {
  const mine = res.suggestions.filter((s) => s.slot === slot)
  const open = mine.filter((s) => accepted(s.label) !== s.text)
  const strong = open.filter((s) => s.strong)
  const lost = Object.entries(res.unmatched_prev).filter(([ch]) => mine.some((s) => s.prev_ch === ch) || false)
  if (!mine.length && !lost.length) {
    return <div className="text-xs text-muted mb-2">Previous log ({res.source}): no pickup match for this sheet.</div>
  }
  return (
    <div data-testid="pickup-panel" className="mb-3 border border-violet-200 dark:border-violet-500/30 rounded-lg bg-violet-50/60 dark:bg-violet-500/10 px-3 py-2 space-y-1.5">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-xs font-semibold text-violet-900 dark:text-violet-200">
          Pickup: {mine.length} suggested from {res.prev.surname || res.prev.title || res.source}
          {res.prev.isbn ? ` ${res.prev.isbn}` : ' (no ISBN — type it in Book setup)'}
        </span>
        <button type="button" className={btn} disabled={!strong.length} onClick={() => onAccept(strong)} title="Accepts matches of 80% or more">
          Accept all ({strong.length})
        </button>
        <span className="text-xs text-muted">Nothing is written to H until you accept. Weak matches (under 80%) are accepted one by one.</span>
      </div>
      <div className="max-h-[180px] overflow-auto">
        <table className="w-full text-[12.5px]">
          <tbody>
            {mine.map((s) => {
              const done = accepted(s.label) === s.text
              return (
                <tr key={s.label} className="border-t border-violet-200/60 dark:border-violet-500/20">
                  <td className="py-1 pr-2 font-semibold whitespace-nowrap">{s.label}</td>
                  <td className="py-1 pr-2 font-mono">{s.text}</td>
                  <td className={`py-1 pr-2 text-xs ${s.strong ? 'text-muted' : 'text-amber-700 dark:text-amber-300'}`}>{s.why}</td>
                  <td className="py-1 text-right">
                    {done ? (
                      <span className="text-xs text-emerald-700 dark:text-emerald-300">accepted</span>
                    ) : (
                      <button type="button" className="text-xs underline hover:text-primary" onClick={() => onAccept([s])}>
                        Accept
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {lost.map(([ch, labels]) => (
        <div key={ch} className="text-xs text-muted">
          Old log ch {ch}: no new figure matched {labels.join(', ')}
        </div>
      ))}
    </div>
  )
}
