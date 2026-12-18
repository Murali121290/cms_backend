import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, Loader2 } from 'lucide-react'
import { resolveBook, saveBook, type Book, type BookKey } from './BookDetails'

// ---- /api/v2/ec-tool/build → castoff, POST /api/v2/ec-tool/castoff (castoff.py)
type Num = number | string // a number, or "#DIV/0!" where Excel would show it
export interface CastoffRow {
  n: number
  title: string
  msp: number
  refs: number
  tables: number
  item1: number
  item2: number
  figs: number
  images: number
  typed: number
  R: Num
  R_all: Num
}
export interface CastoffData {
  spec: Record<string, number | null | string>
  logged: number
  rows: CastoffRow[]
  totals: Record<'msp' | 'refs' | 'tables' | 'item1' | 'item2' | 'figs' | 'images' | 'typed', number>
  pages: Record<'I5' | 'I6' | 'I8' | 'I11', Num>
  pages_all_images: Record<'I5' | 'I6' | 'I8' | 'I11', Num>
  untyped: number
  status: 'over' | 'under' | 'within' | 'error'
  under_share: number
  estimate: TrimEstimate | null
  calc: Record<string, Record<string, Num>>
}
export interface TrimEstimate {
  msp_pp: number
  refs_pp: number
  tables_pp: number
  figs_pp: number
  text: string
}

export const f2 = (x: Num | undefined) => (typeof x === 'number' ? x.toFixed(2) : x ?? '')
export const sgn = (x: Num | undefined) => (typeof x === 'number' && x > 0 ? '+' : '') + f2(x)

/** One line for step 4 and the status pill. */
export function castoffSummary(d: CastoffData, budget: string): string {
  const i8 = d.pages.I8
  const est = typeof i8 === 'number' ? Math.round(i8) : i8
  if (d.status === 'error') return 'Cast-off: spec values missing — the estimate shows #DIV/0! (as Excel would)'
  const what = { over: 'over budget — alert your team', under: `more than ${Math.round(d.under_share * 100)}% under budget — alert your team`, within: 'within budget' }[d.status]
  return `Cast-off: estimated ${est} pages${budget ? ` vs ${budget} budgeted` : ''} (difference ${sgn(d.pages.I11)}) — ${what}`
}

const SPEC: { k: BookKey; label: string; cell: string; step?: string }[] = [
  { k: 'msp_pp', label: '# MSP/PP', cell: 'E4', step: '0.25' },
  { k: 'refs_pp', label: '# Refs/PP', cell: 'E5' },
  { k: 'tables_pp', label: '# Tables/PP', cell: 'E6', step: '0.5' },
  { k: 'figs_pp', label: '# Figs/PP', cell: 'E7', step: '0.5' },
  { k: 'item1_pp', label: '# Item 1', cell: 'E8' },
  { k: 'item2_pp', label: '# Item 2', cell: 'E9' },
  { k: 'chapters', label: 'Total # chapters', cell: 'I4' },
  { k: 'fm', label: 'FM and Ix pages', cell: 'I7' },
  { k: 'budget', label: 'Contracted / budgeted #', cell: 'I10' },
]
const CALC_KEYS: BookKey[] = ['trim', ...SPEC.map((s) => s.k)]

const inputCls = 'w-full px-2 py-1 text-sm rounded-md bg-surface border border-border focus:outline-none focus:border-primary'

export function Castoff({
  chapters, book, setBook, data, setData, estimates, onShow,
}: {
  chapters: unknown[]
  book: Book
  setBook: (b: Book) => void
  data: CastoffData
  setData: (d: CastoffData) => void
  estimates: Record<string, TrimEstimate>
  onShow: (cell: string) => void
}) {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const key = JSON.stringify([CALC_KEYS.map((k) => book[k]), chapters])
  const first = useRef(key)

  // live estimate: spec edits (and step 2 edits) → POST /castoff, debounced
  useEffect(() => {
    if (key === first.current) return
    const ctl = new AbortController()
    const t = setTimeout(async () => {
      setBusy(true)
      try {
        const res = await fetch('/api/v2/ec-tool/castoff', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ chapters, book: resolveBook(book) }),
          signal: ctl.signal,
        })
        if (!res.ok) throw new Error(`Cast-off failed (${res.status})`)
        setData(await res.json())
        setErr(null)
      } catch (e: any) {
        if (e?.name !== 'AbortError') setErr(e.message)
      } finally {
        setBusy(false)
      }
    }, 300)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps

  const set = (patch: Partial<Book>) => {
    const next = { ...book, ...patch }
    setBook(next)
    saveBook(next)
  }
  const est = estimates[book.trim]
  const trims = [...new Set([book.trim, ...Object.keys(estimates)].filter(Boolean))]
  const p = data.pages
  const a = data.pages_all_images
  const t = data.totals
  const budget = Number(book.budget) || 0
  const tone =
    data.status === 'over'
      ? 'bg-red-50 text-red-700 dark:bg-red-500/15 dark:text-red-300'
      : data.status === 'under'
        ? 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300'
        : data.status === 'within'
          ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300'
          : 'bg-surface text-muted border border-border'
  const statusText =
    data.status === 'over'
      ? `Over budget by ${f2(p.I11)} pages — alert your team`
      : data.status === 'under'
        ? `Under budget by ${typeof p.I11 === 'number' ? (-p.I11).toFixed(2) : p.I11} pages (over ${Math.round(data.under_share * 100)}%) — alert your team`
        : data.status === 'within'
          ? 'Within budget'
          : 'Spec values missing — #DIV/0!'
  const kpi = (label: string, val: string | number, sub: string, cls = '') => (
    <div className={`border rounded-lg px-3 py-2 ${cls || 'border-border'}`}>
      <div className="text-[10.5px] uppercase tracking-wider text-muted">{label}</div>
      <div className="text-lg font-bold leading-tight">{val}</div>
      <div className="text-[11px] text-muted">{sub}</div>
    </div>
  )
  const line = (label: string, ref: string, val: string | number, big = false) => (
    <tr className={`border-t border-border ${big ? 'font-bold' : ''}`}>
      <td className="px-2 py-1.5">
        {label}
        <div className="font-mono text-[10.5px] text-muted font-normal">{ref}</div>
      </td>
      <td className="px-2 py-1.5 text-right whitespace-nowrap">{val}</td>
    </tr>
  )

  return (
    <div data-testid="castoff" className="bg-card border border-border rounded-xl p-4 space-y-3">
      <div className="flex items-center gap-2 flex-wrap">
        <div className="font-semibold text-[15px]">Cast-off</div>
        <span data-testid="castoff-status" className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${tone}`}>{statusText}</span>
        {busy && <Loader2 size={14} className="animate-spin text-muted" />}
        <span className="text-xs text-muted">MS LOG I4–I11, worked out with the template's formulas. Excel recalculates the same values when the file opens.</span>
      </div>
      {err && <div className="text-xs text-red-600">{err}</div>}

      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
        {kpi('Chapters logged', `${data.logged} / ${book.chapters || '?'}`, 'MS LOG D265 vs I4')}
        {kpi('Total MSP', t.msp, 'C10 · given to production')}
        {kpi('References', t.refs, 'column F')}
        {kpi('Tables / Item 1', `${t.tables} / ${t.item1}`, 'C9 · boxes as Item 1')}
        {kpi('Figure images', t.images, `${t.typed} with an art type`, data.untyped ? 'border-amber-300' : '')}
        {kpi('Est. total pages', typeof p.I8 === 'number' ? Math.round(p.I8) : p.I8, 'I8 = I6 + I7')}
        {kpi('Difference', sgn(p.I11), `I11 vs budget ${book.budget || 0}`,
          data.status === 'over' ? 'border-red-300' : data.status === 'under' ? 'border-amber-300' : 'border-emerald-300')}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[300px_1fr_300px] gap-4">
        <div className="space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Spec information (Book details)</div>
          <label className="block text-xs text-muted">
            Trim size <code>B7</code>
            <select aria-label="Trim size" className={inputCls} value={book.trim} onChange={(e) => set({ trim: e.target.value })}>
              {!book.trim && <option value="">—</option>}
              {trims.map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <div className="text-[11.5px] text-muted">{est ? `Instructions tab: ${est.text}` : 'No Instructions tab estimate for this trim size.'}</div>
          <button
            type="button"
            disabled={!est}
            className="w-full text-xs px-2.5 py-1.5 rounded-lg border border-border hover:border-primary hover:text-primary disabled:opacity-50"
            onClick={() => est && set({ msp_pp: String(est.msp_pp), refs_pp: String(est.refs_pp), tables_pp: String(est.tables_pp), figs_pp: String(est.figs_pp) })}
          >
            Use the Instructions tab estimates (first edition, no design yet)
          </button>
          <div className="grid grid-cols-2 gap-2">
            {SPEC.map((s) => (
              <label key={s.k} className={`block text-xs text-muted ${s.k === 'budget' ? 'col-span-2' : ''}`}>
                {s.label} <code>{s.cell}</code>
                <input aria-label={s.label} type="number" step={s.step} className={inputCls} value={book[s.k]} onChange={(e) => set({ [s.k]: e.target.value })} />
              </label>
            ))}
          </div>
          <div className="text-[11.5px] px-2 py-1.5 rounded-md bg-blue-50 text-blue-900 dark:bg-blue-500/10 dark:text-blue-200">
            Edits here change the same fields as in step 1 (Book details). Fill again to write them to the file.
          </div>
        </div>

        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-muted mb-1">
            Estimated page # by chapter <span className="normal-case font-normal">(MS LOG column R)</span>
          </div>
          <div className="overflow-auto max-h-[330px] border border-border rounded-lg">
            <table className="w-full text-sm">
              <thead className="bg-surface text-[11px] uppercase tracking-wider text-muted sticky top-0">
                <tr>
                  {['Ch', 'MSP', 'Refs', 'Tables', 'Item 1', 'Art', 'Est. page #'].map((h) => (
                    <th key={h} className="px-2 py-1.5 text-left">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) => (
                  <tr key={r.n} className="border-t border-border">
                    <td className="px-2 py-1">Ch {r.n}</td>
                    <td className="px-2 py-1">{r.msp}</td>
                    <td className="px-2 py-1">{r.refs}</td>
                    <td className="px-2 py-1">{r.tables}</td>
                    <td className="px-2 py-1">{r.item1}</td>
                    <td className={`px-2 py-1 ${r.images > r.typed ? 'text-amber-700 dark:text-amber-300' : ''}`} title={`${r.images} figure image(s), ${r.typed} with an art type`}>
                      {r.typed}
                      {r.images > r.typed && <small> of {r.images}</small>}
                    </td>
                    <td className="px-2 py-1 font-semibold">{f2(r.R)}</td>
                  </tr>
                ))}
                <tr className="border-t-2 border-border font-semibold bg-surface">
                  <td className="px-2 py-1">Total</td>
                  <td className="px-2 py-1">{t.msp}</td>
                  <td className="px-2 py-1">{t.refs}</td>
                  <td className="px-2 py-1">{t.tables}</td>
                  <td className="px-2 py-1">{t.item1}</td>
                  <td className="px-2 py-1">{t.typed}</td>
                  <td className="px-2 py-1">{f2(p.I5)}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div className="text-[11.5px] text-muted mt-1.5 font-mono">R = MSP/E4 + Refs/E5 + Tables/E6 + Item 1/E8 + Item 2/E9 + Total art/E7</div>
        </div>

        <div className="space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">Page counts</div>
          <table className="w-full text-sm border border-border rounded-lg">
            <tbody>
              {line('Printed pages for chapters', 'I5 = R265', f2(p.I5))}
              {line('Extrapolated total', 'I6 = I5 + (I5/D265)×(I4−D265)', f2(p.I6))}
              {line('FM and Ix page # estimate', 'I7', book.fm || 0)}
              {line('Estimated total # pages', 'I8 = I6 + I7', f2(p.I8), true)}
              {line('Contracted / budgeted #', 'I10', budget)}
              {line('Difference', 'I11 = I8 − I10', sgn(p.I11), true)}
            </tbody>
          </table>
          {data.untyped > 0 && (
            <div data-testid="castoff-untyped" className="flex gap-2 text-[12px] px-2.5 py-2 rounded-md bg-amber-50 text-amber-800 dark:bg-amber-500/10 dark:text-amber-300">
              <AlertTriangle size={14} className="flex-shrink-0 mt-0.5" />
              <span>
                <b>{data.untyped} figure image(s) have no art type yet</b>, so their Total art is 0 and they add no pages. Counted at {book.figs_pp || '?'} per page they
                add {typeof a.I5 === 'number' && typeof p.I5 === 'number' ? (a.I5 - p.I5).toFixed(2) : '#DIV/0!'} pages: estimated total {f2(a.I8)}, difference {sgn(a.I11)}.
                Set the art types in step 2 (Art log).
              </span>
            </div>
          )}
          <div className="text-[12px] px-2.5 py-2 rounded-md bg-blue-50 text-blue-900 dark:bg-blue-500/10 dark:text-blue-200">
            A positive difference means the estimate is over the budgeted page count. If it is over or significantly under, alert your team (Instructions tab).{' '}
            <button type="button" className="underline font-semibold" onClick={() => onShow('I8')}>
              Show in MS LOG
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
