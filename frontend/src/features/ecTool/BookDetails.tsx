import { useEffect, useMemo, useState } from 'react'
import { XlGrid, XlStyles, type SheetGrid } from './XlPreview'

// Book details → the WK template's hand-filled header cells (xlsx_patch.HEADER_CELLS)
export type BookKey =
  | 'updated' | 'title' | 'editor' | 'trim'
  | 'msp_pp' | 'refs_pp' | 'tables_pp' | 'figs_pp' | 'item1_pp' | 'item2_pp'
  | 'chapters' | 'fm' | 'budget'
  | 'division' | 'perm_updated' | 'restrict' | 'perm_author' | 'perm_title' | 'isbn' | 'pm' | 'block'
export type Book = Record<BookKey, string> & { parts_style?: string }

// how a figure with parts is written in the chapter art log (xlsx_patch.PARTS_STYLES); not a template cell
export const PARTS_STYLES: { v: string; label: string }[] = [
  { v: 'dash', label: 'Figure 1.3 A-D (one row)' },
  { v: 'paren', label: 'Figure 1.3 (A-D) (one row)' },
  { v: 'rows', label: 'One row per part (1.3A, 1.3B…)' },
]

const MS = 'MS LOG'
const PL = 'Permissions Log'
const DIVISIONS = ['Health Professions', 'Medical Education', 'Medical Practice', 'Nursing Education', 'Nursing Practice']
const RESTRICT = [
  'No assets have any types of restrictions for use in other LWW publications.',
  'Some assets have at least one type of restriction for use in other LWW publications.',
  'All assets have at least one type of restriction for use in other LWW publications.',
]
const TRIMS = ['8 3/8 X 10 7/8', '8 1/2 X 11', '7 X 10', '6 X 9', '7 3/8 X 9 1/8']

interface Field {
  k: BookKey
  label: string
  cell: string
  type?: 'date' | 'number'
  full?: boolean
  options?: string[]
  list?: string[]
  ph?: string
  hint?: string
  same?: BookKey // empty → copies this MS LOG field
}
interface Section {
  title: string
  sheet: string
  note?: string
  spec?: boolean
  fields: Field[]
}
const SECTIONS: Section[] = [
  {
    title: 'MS LOG · Title block', sheet: MS, fields: [
      { k: 'updated', label: 'Last updated', cell: 'D1', type: 'date' },
      { k: 'trim', label: 'Trim size', cell: 'B7', list: TRIMS },
      { k: 'title', label: 'Title', cell: 'B3', full: true, ph: 'e.g. Foundations of Osteopathic Medicine, 5e' },
      { k: 'editor', label: 'Editor / Author', cell: 'B5', full: true, ph: 'e.g. Rebecca Giusti' },
    ],
  },
  {
    title: 'MS LOG · Spec information', sheet: MS, note: 'per printed page', spec: true, fields: [
      { k: 'msp_pp', label: '# MSP/PP', cell: 'E4', type: 'number' },
      { k: 'refs_pp', label: '# Refs/PP', cell: 'E5', type: 'number' },
      { k: 'tables_pp', label: '# Tables/PP', cell: 'E6', type: 'number' },
      { k: 'figs_pp', label: '# Figs/PP', cell: 'E7', type: 'number' },
      { k: 'item1_pp', label: '# Item 1', cell: 'E8', type: 'number' },
      { k: 'item2_pp', label: '# Item 2', cell: 'E9', type: 'number' },
    ],
  },
  {
    title: 'MS LOG · Page counts', sheet: MS, fields: [
      { k: 'chapters', label: 'Total # chapters', cell: 'I4', type: 'number' },
      { k: 'fm', label: 'FM and Ix page # estimate', cell: 'I7', type: 'number' },
      { k: 'budget', label: 'Contracted / budgeted #', cell: 'I10', type: 'number', hint: 'Difference (I11) = Estimated total − this' },
    ],
  },
  {
    title: 'Permissions Log · Header', sheet: PL, fields: [
      { k: 'division', label: 'Division', cell: 'H1', options: DIVISIONS },
      { k: 'perm_updated', label: 'Last updated', cell: 'L1', type: 'date', same: 'updated' },
      { k: 'restrict', label: 'Restrictions for this title (PM to choose)', cell: 'G2', options: RESTRICT, full: true },
      { k: 'perm_author', label: 'Author', cell: 'F3', same: 'editor', full: true },
      { k: 'perm_title', label: 'Title, Edition', cell: 'F4', same: 'title', full: true },
      { k: 'isbn', label: 'ISBN', cell: 'L3', ph: '978-…' },
      { k: 'pm', label: 'PM name', cell: 'L4' },
      { k: 'block', label: 'Electronic block list', cell: 'H5', full: true, ph: 'Blocked items, separated by commas' },
    ],
  },
]
const FIELDS: (Field & { sheet: string })[] = SECTIONS.flatMap((s) => s.fields.map((f) => ({ ...f, sheet: s.sheet })))

const today = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
export const emptyBook = (): Book => {
  const b = Object.fromEntries(FIELDS.map((f) => [f.k, ''])) as Book
  return { ...b, updated: today(), msp_pp: '3', refs_pp: '50', tables_pp: '2', figs_pp: '2', item1_pp: '1', item2_pp: '1' }
}
/** The values sent to /build: copied fields filled from their MS LOG field. */
export const resolveBook = (b: Book): Book => {
  const out = { ...b }
  for (const f of FIELDS) if (f.same && !String(out[f.k] || '').trim()) out[f.k] = b[f.same]
  return out
}

// remembered per title in this browser
const STORE = 'ecTool.bookDetails.v1'
type Saved = { last?: Book; byTitle: Record<string, Book> }
const readStore = (): Saved => {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) || '{}')
    return { last: s.last, byTitle: s.byTitle || {} }
  } catch {
    return { byTitle: {} }
  }
}
export const loadBook = (): Book => {
  const last = readStore().last
  return last ? { ...emptyBook(), ...last, updated: today(), perm_updated: '' } : emptyBook()
}
export const saveBook = (b: Book) => {
  try {
    const s = readStore()
    s.last = b
    if (b.title.trim()) s.byTitle[b.title.trim().toLowerCase()] = b
    localStorage.setItem(STORE, JSON.stringify(s))
  } catch {
    /* storage full or blocked: the form still works */
  }
}

const showDate = (v: string) => {
  const m = v.match(/^(\d{4})-(\d{2})-(\d{2})$/)
  return m ? `${+m[2]}/${+m[3]}/${m[1]}` : v
}

const inputCls = 'w-full px-2 py-1 text-sm rounded-md bg-surface border border-border focus:outline-none focus:border-primary'

export function BookDetails({ book, setBook, files }: { book: Book; setBook: (b: Book) => void; files: number }) {
  const [grids, setGrids] = useState<Record<string, SheetGrid> | null>(null)
  const [tab, setTab] = useState(MS)
  const [hot, setHot] = useState<string | null>(null)
  const saved = useMemo(() => Object.values(readStore().byTitle).map((b) => b.title), [book.title]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    fetch('/api/v2/ec-tool/header-preview')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d?.sheets && setGrids(d.sheets))
      .catch(() => {})
  }, [])

  const resolved = resolveBook(book)
  const set = (k: BookKey, v: string) => {
    let next = { ...book, [k]: v }
    if (k === 'title') {
      // a title saved before: bring back its details (the date stays today's)
      const prev = readStore().byTitle[v.trim().toLowerCase()]
      if (prev && v.trim().toLowerCase() !== book.title.trim().toLowerCase()) next = { ...emptyBook(), ...prev, title: v, updated: book.updated, perm_updated: '' }
    }
    setBook(next)
    saveBook(next)
  }
  const focus = (f: Field & { sheet: string }) => {
    setTab(f.sheet)
    setHot(f.cell)
  }
  const inputs = Object.fromEntries(FIELDS.filter((f) => f.sheet === tab).map((f) => [f.cell, f.type === 'date' ? showDate(resolved[f.k]) : resolved[f.k]]))
  const count = (sheet: string) => FIELDS.filter((f) => f.sheet === sheet && String(resolved[f.k] || '').trim()).length

  const fieldEl = (f: Field & { sheet: string }) => {
    const id = `ec-book-${f.k}`
    const common = { id, onFocus: () => focus(f), className: inputCls }
    return (
      <div key={f.k} className={`flex flex-col gap-0.5 ${f.full ? 'col-span-2' : ''}`}>
        <label htmlFor={id} className="flex justify-between gap-1.5 text-xs text-text">
          <span>{f.label}</span>
          <code className="text-[10.5px] px-1.5 rounded bg-primary/10 text-primary font-bold">{f.cell}</code>
        </label>
        {f.options ? (
          <select {...common} value={book[f.k]} onChange={(e) => set(f.k, e.target.value)}>
            <option value="">—</option>
            {f.options.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
        ) : (
          <>
            <input
              {...common}
              type={f.type || 'text'}
              value={book[f.k]}
              placeholder={f.same ? (f.type === 'date' ? '' : book[f.same] || 'same as MS LOG') : f.ph}
              list={f.k === 'title' ? 'ec-book-titles' : f.list ? `ec-book-${f.k}-list` : undefined}
              onChange={(e) => set(f.k, e.target.value)}
              className={`${inputCls} ${f.type === 'number' ? 'text-center' : ''}`}
            />
            {f.list && (
              <datalist id={`ec-book-${f.k}-list`}>
                {f.list.map((o) => (
                  <option key={o} value={o} />
                ))}
              </datalist>
            )}
          </>
        )}
        {f.k === 'chapters' && <span className="text-[11px] text-muted">The whole book, not just this upload ({files} file(s)).</span>}
        {f.hint && <span className="text-[11px] text-muted">{f.hint}</span>}
        {f.same && <span className="text-[11px] text-muted">{String(book[f.k] || '').trim() ? 'edited' : 'copied from MS LOG — type to change'}</span>}
      </div>
    )
  }

  return (
    <div className="space-y-3" data-testid="book-details">
      <XlStyles />
      <datalist id="ec-book-titles">
        {saved.map((t) => (
          <option key={t} value={t} />
        ))}
      </datalist>
      <div className="flex items-center gap-2 flex-wrap">
        <div className="font-semibold">Book details</div>
        <span className="text-sm text-muted">Header fields filled by hand today. They are written to MS LOG and the Permissions Log.</span>
        <button
          type="button"
          className="ml-auto text-xs px-2.5 py-1 rounded-lg border border-border hover:border-primary hover:text-primary"
          onClick={() => {
            const b = emptyBook()
            setBook(b)
            saveBook(b)
          }}
        >
          Clear
        </button>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-[440px_1fr] gap-4 items-start">
        <div className="space-y-3">
          {SECTIONS.map((s) => (
            <div key={s.title} className="border border-border rounded-lg">
              <div className="flex justify-between px-3 py-1.5 bg-surface border-b border-border rounded-t-lg text-sm font-semibold">
                {s.title}
                {s.note && <span className="text-[11px] font-normal text-muted">{s.note}</span>}
              </div>
              <div className={`p-3 grid gap-2 ${s.spec ? 'grid-cols-6' : 'grid-cols-2'}`}>
                {FIELDS.filter((f) => s.fields.some((x) => x.k === f.k)).map(fieldEl)}
              </div>
            </div>
          ))}
          <div className="border border-border rounded-lg">
            <div className="px-3 py-1.5 bg-surface border-b border-border rounded-t-lg text-sm font-semibold">Chapter sheets · Art log</div>
            <div className="p-3 flex flex-col gap-0.5">
              <label htmlFor="ec-book-parts_style" className="text-xs text-text">Figures with parts</label>
              <select
                id="ec-book-parts_style"
                className={inputCls}
                value={book.parts_style || 'dash'}
                onChange={(e) => {
                  const next = { ...book, parts_style: e.target.value }
                  setBook(next)
                  saveBook(next)
                }}
              >
                {PARTS_STYLES.map((o) => (
                  <option key={o.v} value={o.v}>{o.label}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="text-[11px] text-muted">Remembered in this browser: type a saved title to bring its details back.</div>
        </div>
        <div className="border border-[#c6c6c6] rounded-md overflow-hidden xl:sticky xl:top-3">
          <div className="flex items-center gap-2 px-3 py-1.5 border-b border-[#c6c6c6] bg-[#fafafa] text-xs text-gray-500 flex-wrap">
            <b className="text-[#217346]">{tab}</b> header preview
            <span className="ml-auto flex gap-3">
              <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border" style={{ background: '#c6efce', borderColor: '#8fd19e' }} />From this form</span>
              <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border" style={{ background: '#eef3fb', borderColor: '#c7d6ee' }} />Empty entry cell</span>
            </span>
          </div>
          {grids?.[tab] ? (
            <XlGrid sheet={grids[tab]} sel={hot} inputs={inputs} maxHeight={470} />
          ) : (
            <div className="p-6 text-sm text-gray-500 bg-white">Loading the template header…</div>
          )}
          <div className="ecxl-tabs" role="tablist" aria-label="Header sheets">
            {[MS, PL].map((n) => (
              <button key={n} type="button" role="tab" aria-selected={n === tab} className={n === tab ? 'on' : ''} onClick={() => { setTab(n); setHot(null) }}>
                {n}
                <span>{count(n)}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
