import { useEffect, useMemo, useRef, useState, type ReactElement } from 'react'
import { Info } from 'lucide-react'

// ---- grid data from /api/v2/ec-tool/build (preview.py) and /header-preview
export interface XlCell {
  v?: string
  f?: string
  b?: 1
  bg?: string
  al?: 'center' | 'right'
  w?: 1
  miss?: 1
}
export interface SheetGrid {
  name: string
  rows: (number | null)[]
  cols: number
  widths: number[]
  cells: Record<string, XlCell>
  merged: string[]
  writes: number
}
export interface Grids {
  sheets: SheetGrid[]
  total: number
  other: { sheet: string; cell: string; value: string | number }[]
}
export interface GridView {
  cols: boolean
  wrap: boolean
}

export const colLetter = (n: number) => {
  let s = ''
  while (n) {
    const m = (n - 1) % 26
    s = String.fromCharCode(65 + m) + s
    n = (n - m - 1) / 26
  }
  return s
}
export const parseRef = (ref: string): [number, number] => {
  const m = ref.match(/^([A-Z]+)(\d+)$/)
  if (!m) return [0, 0]
  let c = 0
  for (const ch of m[1]) c = c * 26 + ch.charCodeAt(0) - 64
  return [c, +m[2]]
}

const XL_CSS = `
.ecxl{border-collapse:separate;border-spacing:0;font-family:Calibri,"Segoe UI",sans-serif;font-size:13px;table-layout:fixed;color:#1f2937;background:#fff}
.ecxl th,.ecxl td{border-right:1px solid #d4d4d4;border-bottom:1px solid #d4d4d4;height:22px;padding:1px 5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:0}
.ecxl thead th{position:sticky;top:0;z-index:3;background:#f3f3f3;color:#444;font-weight:400;text-align:center;font-size:12px}
.ecxl th.rn{position:sticky;left:0;z-index:2;background:#f3f3f3;color:#444;font-weight:400;text-align:center;font-size:12px}
.ecxl thead th.rn{z-index:4}
.ecxl th.hc{background:#d3e7d9;color:#217346;font-weight:600}
.ecxl td{cursor:cell}
.ecxl td.b{font-weight:700}.ecxl td.c{text-align:center}.ecxl td.r{text-align:right}
.ecxl td.f{color:#6b7280;font-style:italic}.ecxl td.lk{color:#0b6b3a;background:#f0faf3}
.ecxl td.wr{white-space:pre-wrap;word-break:break-word;vertical-align:top;height:auto;line-height:1.3;padding:3px 6px;text-overflow:clip}
.ecxl td.w{background:#c6efce!important;color:#006100;font-weight:600;box-shadow:inset 0 0 0 1px #8fd19e}
.ecxl td.in{background:#eef3fb!important;box-shadow:inset 0 0 0 1px #c7d6ee}
.ecxl td.miss{background:#fff4e5!important;color:#b45309;font-style:italic;box-shadow:inset 0 0 0 1px #f5c27a}
.ecxl td.calc{background:#dbeafe!important;color:#1e40af;font-weight:600;font-style:normal;box-shadow:inset 0 0 0 1px #93c5fd}
.ecxl td.sel{outline:2px solid #217346;outline-offset:-2px}
.ecxl tr.gap td,.ecxl tr.gap th{height:16px;background:repeating-linear-gradient(45deg,#fafafa,#fafafa 6px,#f0f0f0 6px,#f0f0f0 12px);color:#999;font-size:11px;text-align:center}
.ecxl-tabs{display:flex;align-items:stretch;border-top:1px solid #c6c6c6;background:#f3f3f3;overflow-x:auto;font-family:Calibri,"Segoe UI",sans-serif}
.ecxl-tabs button{border:0;border-right:1px solid #d0d0d0;background:none;padding:6px 14px;cursor:pointer;font-size:13px;white-space:nowrap;color:#333}
.ecxl-tabs button.on{background:#fff;color:#217346;font-weight:700;box-shadow:inset 0 -3px 0 #217346}
.ecxl-tabs button span{margin-left:6px;font-size:10.5px;background:#c6efce;color:#006100;border-radius:8px;padding:0 6px;font-weight:700}
`
export function XlStyles() {
  return <style>{XL_CSS}</style>
}

/** One sheet as an Excel grid. `inputs` marks entry cells (book details): filled → green, empty → blue. */
export function XlGrid({
  sheet, sel, onPick, view = { cols: false, wrap: false }, only = false, primary, inputs, linked, calc, maxHeight = 560,
}: {
  sheet: SheetGrid
  /** formula cells worked out by the cast-off (MS LOG Q/R, I5–I11, C9, C10): shown in blue with the value */
  calc?: Record<string, string | number>
  sel?: string | null
  onPick?: (ref: string) => void
  view?: GridView
  only?: boolean
  primary?: number[]
  inputs?: Record<string, string>
  linked?: (sheet: string, f: string) => string | undefined
  maxHeight?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!sel || !ref.current) return
    const td = ref.current.querySelector<HTMLElement>(`td[data-r="${sel}"]`)
    td?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [sel, sheet.name])

  const cells = useMemo(() => {
    if (!inputs) return sheet.cells
    const out = { ...sheet.cells }
    for (const [r, v] of Object.entries(inputs)) {
      const d = { ...(out[r] || {}) }
      delete d.w
      if (v !== '' && v != null) Object.assign(d, { v, w: 1 })
      else Object.assign(d, { v: '', in: 1 })
      out[r] = d
    }
    return out
  }, [sheet, inputs])

  const keys = Object.keys(cells)
  const pos: Record<string, [number, number]> = {}
  for (const k of keys) pos[k] = parseRef(k)
  const marked = (k: string) => !!(cells[k].w || cells[k].miss)
  const wrows = new Set(keys.filter(marked).map((k) => pos[k][1]))
  const wcols = new Set(keys.filter(marked).map((k) => pos[k][0]))
  const all = Array.from({ length: sheet.cols }, (_, i) => i + 1)
  const vis = view.cols ? primary || all.filter((c) => wcols.has(c)) : all
  const visSet = new Set(vis)
  const hasVisible = (r: number) => keys.some((k) => pos[k][1] === r && visSet.has(pos[k][0]) && (cells[k].v || cells[k].f))
  let rows = only ? sheet.rows.filter((r) => r && wrows.has(r)) : sheet.rows
  if (view.cols) rows = rows.filter((r) => r === null || hasVisible(r))
  const width = (c: number) => {
    const base = sheet.widths[c - 1] ?? 65
    if (!view.wrap) return base
    const longest = Math.max(0, ...keys.filter((k) => pos[k][0] === c && cells[k].w).map((k) => String(cells[k].v || '').length))
    return Math.max(base, Math.min(longest > 60 ? 460 : longest * 8 + 24, 460), 56)
  }
  const span: Record<string, [number, number]> = {}
  const hidden = new Set<string>()
  if (!only && !view.cols)
    for (const m of sheet.merged) {
      const [a, b] = m.split(':')
      const [c1, r1] = parseRef(a)
      const [c2, r2] = parseRef(b)
      span[a] = [r2 - r1 + 1, c2 - c1 + 1]
      for (let r = r1; r <= r2; r++) for (let c = c1; c <= c2; c++) if (r !== r1 || c !== c1) hidden.add(colLetter(c) + r)
    }
  const selc = sel ? parseRef(sel) : null

  const body: ReactElement[] = []
  let prev: number | null = null
  rows.forEach((r, i) => {
    if (r === null || (only && prev !== null && r !== prev + 1)) {
      body.push(
        <tr key={`g${i}`} className="gap">
          <th className="rn">⋮</th>
          <td colSpan={vis.length}>{r === null ? 'rows skipped — the art log continues to the totals rows below' : ''}</td>
        </tr>,
      )
      if (r === null) {
        prev = null
        return
      }
    }
    prev = r
    const tds: ReactElement[] = []
    for (const c of vis) {
      const rf = colLetter(c) + r
      if (hidden.has(rf)) continue
      const d = (cells[rf] || {}) as XlCell & { in?: 1 }
      const cv = calc?.[rf]
      const pv = cv !== undefined ? String(cv) : d.f && linked ? linked(sheet.name, d.f) : undefined
      const txt = pv !== undefined ? pv : d.v ?? ''
      const cls = [
        d.b && 'b', d.al === 'center' && 'c', d.al === 'right' && 'r', d.f && cv === undefined && 'f', cv !== undefined ? 'calc' : pv !== undefined && 'lk',
        d.w && 'w', d.in && 'in', d.miss && 'miss', sel === rf && 'sel', (view.wrap || String(txt).length > 40) && 'wr',
      ].filter(Boolean).join(' ')
      const sp = span[rf]
      tds.push(
        <td
          key={rf}
          data-r={rf}
          className={cls}
          style={d.bg && !d.w ? { background: d.bg } : undefined}
          rowSpan={sp?.[0]}
          colSpan={sp?.[1]}
          title={d.f || String(txt)}
          onClick={() => onPick?.(rf)}
        >
          {txt}
        </td>,
      )
    }
    body.push(
      <tr key={r}>
        <th className={`rn ${selc && selc[1] === r ? 'hc' : ''}`}>{r}</th>
        {tds}
      </tr>,
    )
  })

  return (
    <div ref={ref} className="overflow-auto bg-white" style={{ maxHeight }}>
      <table className="ecxl">
        <colgroup>
          <col style={{ width: 44 }} />
          {vis.map((c) => (
            <col key={c} style={{ width: width(c) }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            <th className="rn" />
            {vis.map((c) => (
              <th key={c} className={selc && selc[0] === c ? 'hc' : ''}>
                {colLetter(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{body}</tbody>
      </table>
    </div>
  )
}

// ---- step 3: the filled workbook
const PRIMARY: Record<string, number[]> = { 'Permissions Log': [2, 3, 4, 7, 8] } // B chapter · C type · D item # · G legend · H credit
const NOTE_COL: Record<string, number> = { 'Permissions Log': 26 } // Z comments
const LABEL: Record<string, string> = { H1: 'chapter #', H2: 'title', H3: 'author' }

export function XlWorkbook({
  grids, filename, calc, focus,
}: {
  grids: Grids
  filename: string
  /** sheet → cell → value worked out by the cast-off */
  calc?: Record<string, Record<string, string | number>>
  /** jump to a cell from outside (cast-off "Show in MS LOG"); n changes on every request */
  focus?: { sheet: string; cell: string; n: number } | null
}) {
  // chapter sheets: #, title and author live in H1–H3; mark a missing one so it is visible
  const sheets = useMemo(
    () =>
      grids.sheets.map((s) => {
        if (!/^Ch /.test(s.name)) return s
        const cells = { ...s.cells }
        for (const r of ['H1', 'H2', 'H3'])
          if (!cells[r]?.v) cells[r] = { v: `(no ${LABEL[r]} tag in the Word file — type it in step 2)`, miss: 1 }
        return { ...s, cells }
      }),
    [grids],
  )
  const WV = useMemo(() => {
    const m: Record<string, string> = {}
    for (const s of grids.sheets) for (const [k, d] of Object.entries(s.cells)) if (d.w) m[`${s.name}!${k}`] = d.v ?? ''
    return m
  }, [grids])
  const linked = (sheet: string, f: string) => {
    let m = f.match(/^='?([^'!]+)'?!\$?([A-Z]+)\$?(\d+)$/)
    if (m) return WV[`${m[1]}!${m[2]}${m[3]}`]
    m = f.match(/^=\$?([A-Z]+)\$?(\d+)$/)
    return m ? WV[`${sheet}!${m[1]}${m[2]}`] : undefined
  }

  const [cur, setCur] = useState(0)
  const [sel, setSel] = useState<string | null>(null)
  const [only, setOnly] = useState(false)
  const [mode, setMode] = useState<'grid' | 'list'>('grid')
  const [views, setViews] = useState<Record<string, GridView>>({})
  const [listSheet, setListSheet] = useState('')
  const s = sheets[Math.min(cur, sheets.length - 1)]
  const view = views[s.name] || (PRIMARY[s.name] ? { cols: true, wrap: true } : { cols: false, wrap: false })
  const setView = (v: Partial<GridView>) => setViews((x) => ({ ...x, [s.name]: { ...view, ...v } }))
  const writes = Object.keys(s.cells)
    .filter((k) => s.cells[k].w)
    .sort((a, b) => {
      const [c1, r1] = parseRef(a)
      const [c2, r2] = parseRef(b)
      return r1 - r2 || c1 - c2
    })
  const firstWrite = (i: number) => {
    const ws = Object.keys(sheets[i].cells).filter((k) => sheets[i].cells[k].w)
    ws.sort((a, b) => parseRef(a)[1] - parseRef(b)[1] || parseRef(a)[0] - parseRef(b)[0])
    setSel(ws[0] || null)
  }
  const jump = (dir: 1 | -1) => {
    if (!writes.length) return
    const i = sel ? writes.indexOf(sel) : -1
    setSel(writes[(i + dir + writes.length) % writes.length] ?? writes[0])
  }
  useEffect(() => firstWrite(0), [grids]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!focus) return
    const i = sheets.findIndex((x) => x.name === focus.sheet)
    if (i < 0) return
    setMode('grid')
    setCur(i)
    setOnly(false)
    setViews((x) => ({ ...x, [focus.sheet]: { cols: false, wrap: false } }))
    setSel(focus.cell)
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps

  const sc = calc?.[s.name]
  const d = sel ? s.cells[sel] || {} : {}
  const cv = sel ? sc?.[sel] : undefined
  const pv = cv !== undefined ? String(cv) : d.f ? linked(s.name, d.f) : undefined
  const nc = NOTE_COL[s.name]
  const note = sel && nc && view.cols ? s.cells[colLetter(nc) + parseRef(sel)[1]]?.v : ''
  const isCh = /^Ch /.test(s.name)
  const missing = isCh ? ['H1', 'H2', 'H3'].filter((r) => s.cells[r]?.miss).map((r) => `${r} ${LABEL[r]}`) : []
  const chk = 'flex items-center gap-1.5 text-xs text-text'
  const btn = 'text-xs px-2.5 py-1 rounded-lg border border-border hover:border-primary hover:text-primary'
  const listRows = sheets.flatMap((x) =>
    listSheet && x.name !== listSheet ? [] : Object.keys(x.cells).filter((k) => x.cells[k].w).map((k) => ({ sheet: x.name, cell: k, value: x.cells[k].v })),
  )

  return (
    <div className="bg-card border border-border rounded-xl p-4 space-y-3">
      <XlStyles />
      <div className="flex items-center gap-2 flex-wrap">
        <div className="font-semibold">Filled template</div>
        <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">{grids.total} cells written</span>
        <span className="text-[11px] px-2 py-0.5 rounded-full border border-border text-muted">{filename}</span>
        <div className="flex gap-3 text-xs text-muted ml-auto items-center flex-wrap">
          <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border" style={{ background: '#c6efce', borderColor: '#8fd19e' }} />Written by EC Tool</span>
          <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border border-border bg-white" /><em>ƒx</em> Template formula</span>
          <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border border-border" style={{ background: '#f0faf3' }} /><em>ƒx</em> Formula showing a written value</span>
          {calc && <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border" style={{ background: '#dbeafe', borderColor: '#93c5fd' }} /><em>ƒx</em> Worked out here (cast-off)</span>}
          <span><i className="inline-block w-3.5 h-3 align-[-2px] mr-1 border border-border" style={{ background: '#ffff00' }} />Template highlight</span>
        </div>
        <div role="tablist" className="inline-flex rounded-lg border border-border overflow-hidden">
          {(['grid', 'list'] as const).map((m) => (
            <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)} className={`px-3 py-1 text-xs font-semibold ${mode === m ? 'bg-primary text-white' : 'bg-card'}`}>
              {m === 'grid' ? 'Grid' : 'List'}
            </button>
          ))}
        </div>
      </div>

      {mode === 'grid' ? (
        <>
          <div className="flex items-center gap-4 flex-wrap">
            <label className={chk}><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Show only rows with written cells</label>
            <label className={chk}><input type="checkbox" checked={view.cols} onChange={(e) => setView({ cols: e.target.checked })} /> {PRIMARY[s.name] ? 'Only the log columns (B, C, D, G, H)' : 'Only columns with written data'}</label>
            <label className={chk}><input type="checkbox" checked={view.wrap} onChange={(e) => setView({ wrap: e.target.checked })} /> Wrap text (show full text)</label>
            <span className="ml-auto flex items-center gap-1.5 text-xs text-muted">
              Jump to: <button type="button" className={btn} onClick={() => jump(-1)}>◀ previous write</button>
              <button type="button" className={btn} onClick={() => jump(1)}>next write ▶</button>
            </span>
          </div>
          {isCh && (
            <div data-testid="ch-note" className="flex items-center gap-2.5 text-[12.5px] px-3 py-2 rounded-lg border border-blue-200 bg-blue-50 text-blue-900 dark:bg-blue-500/10 dark:border-blue-500/30 dark:text-blue-200">
              <Info size={15} className="flex-shrink-0" />
              <span>
                <b>Chapter #, title and author are written to H1 · H2 · H3</b>, beside the labels in column A, as in the WK final log. MS LOG reads them with <code>='{s.name}'!H1</code>, H2, H3.
                {missing.length > 0 && <b className="text-amber-700 dark:text-amber-300"> Not in the Word file: {missing.join(', ')}.</b>}
              </span>
              <button type="button" className={`${btn} ml-auto whitespace-nowrap`} onClick={() => setSel('H1')}>Show H1–H3</button>
            </div>
          )}
          <div className="border border-[#c6c6c6] rounded-md overflow-hidden">
            <div className="flex items-stretch border-b border-[#c6c6c6] bg-white text-[13px] text-gray-800" style={{ fontFamily: 'Calibri,"Segoe UI",sans-serif' }}>
              <div className="w-[84px] border-r border-[#c6c6c6] px-2 py-1.5 font-semibold">{sel || ''}</div>
              <div className="w-9 border-r border-[#c6c6c6] py-1.5 text-center italic text-gray-500" style={{ fontFamily: 'Georgia,serif' }}>ƒx</div>
              <div data-testid="xl-formula" className="flex-1 px-2.5 py-1.5 truncate">
                {d.f ? d.f + (pv !== undefined ? `   →   ${pv}` : '') : d.v ?? ''}
                {note ? `      ·  ${colLetter(nc)}${parseRef(sel!)[1]} (Comments): ${note}` : ''}
              </div>
              <div className="px-2.5 py-1.5 border-l border-[#c6c6c6] text-xs whitespace-nowrap">
                {!sel ? null : d.w ? (
                  <span className="font-semibold text-emerald-700">Written by EC Tool</span>
                ) : d.miss ? (
                  <span className="font-semibold text-amber-700">Left empty · flagged for review</span>
                ) : cv !== undefined ? (
                  <span className="font-semibold text-blue-700">Template formula · worked out here (cast-off)</span>
                ) : pv !== undefined ? (
                  <span className="text-emerald-700">Template formula · shows the written value</span>
                ) : d.f ? (
                  <span className="text-gray-500">Template formula · recalculates in Excel</span>
                ) : (
                  <span className="text-gray-500">{d.v ? 'Template text' : 'Empty'}</span>
                )}
              </div>
            </div>
            <XlGrid sheet={s} sel={sel} onPick={setSel} view={view} only={only} primary={PRIMARY[s.name]} linked={linked} calc={sc} />
            <div className="ecxl-tabs" role="tablist" aria-label="Sheets">
              {sheets.map((x, i) => (
                <button key={x.name} type="button" role="tab" aria-selected={i === cur} className={i === cur ? 'on' : ''} onClick={() => { setCur(i); firstWrite(i) }}>
                  {x.name}
                  {x.writes > 0 && <span>{x.writes}</span>}
                </button>
              ))}
              {grids.other.length > 0 && (
                <div className="ml-auto px-3 py-1.5 text-xs text-gray-500 whitespace-nowrap">
                  Also written: {grids.other.map((o) => `${o.sheet}!${o.cell} = “${o.value}”`).join(', ')}
                </div>
              )}
            </div>
          </div>
        </>
      ) : (
        <>
          <select className="px-2 py-1 text-sm rounded-lg bg-surface border border-border" value={listSheet} onChange={(e) => setListSheet(e.target.value)} aria-label="Sheet">
            <option value="">All sheets</option>
            {sheets.map((x) => (
              <option key={x.name}>{x.name}</option>
            ))}
          </select>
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
                {listRows.map((w) => (
                  <tr
                    key={`${w.sheet}!${w.cell}`}
                    className="border-t border-border hover:bg-surface cursor-pointer"
                    onClick={() => {
                      setCur(sheets.findIndex((x) => x.name === w.sheet))
                      setSel(w.cell)
                      setMode('grid')
                    }}
                  >
                    <td className="px-2 py-1 whitespace-nowrap">{w.sheet}</td>
                    <td className="px-2 py-1 font-mono">{w.cell}</td>
                    <td className="px-2 py-1">{w.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}
