import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, FileDown, Plus, RotateCcw, Save, Sparkles, Trash2, Wand2 } from 'lucide-react'
import { getApiErrorMessage } from '@/api/client'
import { billingApi, openBillingNotesPdf, openInvoicePdf, type BillingResponse, type Invoice, type InvoiceLine } from '@/api/estimations'
import { FullPageSpinner, Spinner } from '@/components/ui/Spinner'
import { toast } from '@/store/useToastStore'
import { useEstimationSettings } from './useEstimationSettings'
import { useConfirm } from './useConfirm'

const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const inputCls = 'border border-slate-300 rounded px-2 h-8 bg-white text-xs focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:bg-slate-50'
const btn = 'inline-flex items-center gap-1 text-sm rounded-md px-3 py-2 disabled:opacity-50'

function useBilling(projectId: number) {
  const [data, setData] = useState<BillingResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { billingApi.get(projectId).then(setData).catch(e => setError(getApiErrorMessage(e))) }, [projectId])
  return { data, setData, error }
}

async function run<T>(fn: () => Promise<T>, ok: string, setBusy: (b: boolean) => void): Promise<T | null> {
  setBusy(true)
  try { const r = await fn(); toast.success(ok); return r } catch (e) { toast.error(getApiErrorMessage(e)); return null } finally { setBusy(false) }
}

function Closed({ error }: { error: string }) {
  return <div className="p-10 text-center text-sm text-muted">{error}</div>
}

// ── Billing Notes tab ───────────────────────────────────────────────────────────────────────────────────────────
export function BillingNotesTab({ projectId }: { projectId: number }) {
  const { data, setData, error } = useBilling(projectId)
  const [busy, setBusy] = useState(false)
  const [confirmUi, confirm] = useConfirm()
  const [text, setText] = useState('')
  const [charge, setCharge] = useState<'' | 'yes' | 'no'>('')
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [edits, setEdits] = useState<Record<number, { note: string; chargeable: boolean }>>({})
  const [actual, setActual] = useState<Record<number, string>>({})

  useEffect(() => {
    if (!data) return
    setActual(Object.fromEntries(data.lines.map(l => [l.id, l.actual_quantity == null ? '' : String(l.actual_quantity)])))
    setEdits({}); setSel(new Set())
  }, [data])

  if (error) return <Closed error={error} />
  if (!data) return <FullPageSpinner />

  const add = async () => {
    if (!charge || !text.trim()) { toast.error('Chargeable / Non-Chargeable and Billing Notes are required.'); return }
    const r = await run(() => billingApi.addNote(projectId, text.trim(), charge === 'yes'), 'Billing note added', setBusy)
    if (r) { setData(r); setText(''); setCharge('') }
  }
  const over = data.lines.filter(l => { const a = Number(actual[l.id]); return actual[l.id] !== '' && l.quantity > 0 && (a - l.quantity) / l.quantity > 0.1 })

  const draftFromOverages = () => {
    const diffs = data.lines
      .map(l => {
        const a = Number(actual[l.id])
        return actual[l.id] !== '' && a > l.quantity ? { l, extra: a - l.quantity, amt: (a - l.quantity) * l.price } : null
      })
      .filter((x): x is { l: typeof data.lines[number]; extra: number; amt: number } => Boolean(x))
    if (!diffs.length) {
      toast.error('No actuals exceed the estimated quantity yet.')
      return
    }
    const summary = diffs.map(d => `${d.l.item}: +${d.extra} ${d.l.unit || 'units'} (${data.currency} ${money(d.amt)})`).join('; ')
    setText(`Additional scope beyond estimate — ${summary}`)
    setCharge('yes')
    toast.success('Drafted billing note from actuals variance')
  }

  const polishNote = () => {
    const raw = text.trim()
    if (!raw) return
    const cleaned = raw
      .replace(/\bhrs?\b/gi, 'hours')
      .replace(/\bfigs?\b/gi, 'figures')
      .replace(/\bpp\b/gi, 'pages')
      .replace(/\balter\b/gi, 'Author alterations')
      .replace(/\s+/g, ' ')
    const formatted = cleaned.charAt(0).toUpperCase() + cleaned.slice(1) + (/[.!?]$/.test(cleaned) ? '' : '.')
    setText(formatted)
    if (!charge) setCharge('yes')
  }

  return (
    <div className="p-5 space-y-6 text-sm">
      {confirmUi}
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>Project Name: <b className="font-mono border border-slate-300 rounded px-2 py-0.5">{data.project.code}</b></div>
        <button type="button" onClick={() => openBillingNotesPdf(projectId)} className={`${btn} border border-slate-300 bg-white hover:bg-slate-50`}><FileDown size={14} /> Generate PDF</button>
      </div>

      <div className="grid grid-cols-[180px_1fr] gap-3 max-w-3xl items-start">
        <b><span className="text-red-600">*</span>Chargeable / Non-Chargeable:</b>
        <div className="flex gap-5">
          <label className="flex items-center gap-2"><input type="radio" name="bc" checked={charge === 'yes'} onChange={() => setCharge('yes')} /> Chargeable</label>
          <label className="flex items-center gap-2"><input type="radio" name="bc" checked={charge === 'no'} onChange={() => setCharge('no')} /> Non Chargeable</label>
        </div>
        <b><span className="text-red-600">*</span>Billing Notes:</b>
        <textarea value={text} onChange={e => setText(e.target.value)} placeholder="e.g. Alter hours - 5" className="border border-slate-300 rounded-md p-2 h-24 focus:outline-none focus:ring-2 focus:ring-primary/40" />
        <span />
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={add} className={`${btn} bg-primary text-white`}><Plus size={14} /> Add</button>
          <button type="button" onClick={() => { setText(''); setCharge('') }} className={`${btn} border border-slate-300 bg-white`}><RotateCcw size={14} /> Reset</button>
        </div>
      </div>

      <div className="border border-border rounded-lg p-3">
        <div className="text-center font-semibold mb-2">Added Billing Notes</div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-slate-600"><tr>
              <th className="px-2 py-2 w-12">Select</th><th className="px-2 py-2 text-left">Employee Name</th><th className="px-2 py-2 text-left">Date Added</th>
              <th className="px-2 py-2 text-left">Added Billing Notes</th><th className="px-2 py-2 text-left">Chargeable / Non Chargeable</th>
            </tr></thead>
            <tbody>
              {data.notes.length === 0 && <tr><td colSpan={5} className="text-center text-muted py-4">No billing notes yet</td></tr>}
              {data.notes.map(n => {
                const v = edits[n.id] ?? { note: n.note, chargeable: n.chargeable }
                const set = (p: Partial<typeof v>) => { setEdits(x => ({ ...x, [n.id]: { ...v, ...p } })); setSel(s => new Set(s).add(n.id)) }
                return (
                  <tr key={n.id} className="border-t border-border">
                    <td className="px-2 py-1 text-center"><input type="checkbox" checked={sel.has(n.id)} onChange={e => setSel(s => { const t = new Set(s); e.target.checked ? t.add(n.id) : t.delete(n.id); return t })} /></td>
                    <td className="px-2 py-1">{n.user}</td>
                    <td className="px-2 py-1">{n.date}</td>
                    <td className="px-2 py-1"><textarea value={v.note} onChange={e => set({ note: e.target.value })} className="border border-slate-300 rounded p-1 w-full h-10" /></td>
                    <td className="px-2 py-1 whitespace-nowrap">
                      <label className="mr-3"><input type="radio" checked={v.chargeable} onChange={() => set({ chargeable: true })} /> Chargeable</label>
                      <label><input type="radio" checked={!v.chargeable} onChange={() => set({ chargeable: false })} /> Non Chargeable</label>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {data.notes.length > 0 && (
          <div className="flex justify-center gap-2 mt-2">
            <button type="button" disabled={busy || !sel.size} onClick={async () => {
              const list = [...sel].map(id => ({ id, ...(edits[id] ?? (({ note, chargeable }) => ({ note, chargeable }))(data.notes.find(n => n.id === id)!)) }))
              const r = await run(() => billingApi.updateNotes(projectId, list), `${list.length} note(s) updated`, setBusy); if (r) setData(r)
            }} className={`${btn} border border-slate-300 bg-white`}>Update</button>
            <button type="button" disabled={busy || !sel.size} onClick={async () => {
              if (!(await confirm({ tone: 'danger', confirmLabel: 'Delete', title: `Delete ${sel.size} note(s)?`, message: 'This cannot be undone.' }))) return
              const r = await run(() => billingApi.deleteNotes(projectId, [...sel]), 'Deleted', setBusy); if (r) setData(r)
            }} className={`${btn} border border-red-300 text-red-700 bg-white`}><Trash2 size={14} /> Delete</button>
          </div>
        )}
      </div>

      <div>
        <h3 className="text-center font-semibold mb-2">Estimation Quantity (Actual)</h3>
        <div className="overflow-x-auto border border-border rounded-md">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-slate-600"><tr>
              <th className="px-2 py-2 text-left">Category</th><th className="px-2 py-2 text-left">Estimation Line Items</th>
              <th className="px-2 py-2 text-right">Quantity</th><th className="px-2 py-2 w-40">Actual Quantity</th><th className="px-2 py-2 w-32">vs Estimate</th>
            </tr></thead>
            <tbody>
              {data.lines.map(l => {
                const raw = actual[l.id] ?? ''
                const pct = raw !== '' && l.quantity > 0 ? (Number(raw) - l.quantity) / l.quantity * 100 : null
                return (
                  <tr key={l.id} className="border-t border-border">
                    <td className="px-2 py-1">{l.category}</td><td className="px-2 py-1">{l.item}</td>
                    <td className="px-2 py-1 text-right tabular-nums">{l.quantity}</td>
                    <td className="px-2 py-1"><input type="number" min={0} step="0.01" value={raw} onChange={e => setActual(a => ({ ...a, [l.id]: e.target.value }))} className={inputCls + ' w-full text-right'} /></td>
                    <td className="px-2 py-1">
                      {pct == null ? null : pct > 10 ? <span className="text-[11px] px-2 py-0.5 rounded-full border bg-red-50 text-red-700 border-red-200">▲ {pct.toFixed(0)}% over</span>
                        : pct < 0 ? <span className="text-[11px] px-2 py-0.5 rounded-full border bg-slate-50 text-slate-600">▼ {(-pct).toFixed(0)}% under</span>
                        : <span className="text-[11px] px-2 py-0.5 rounded-full border bg-emerald-50 text-emerald-700 border-emerald-200">OK</span>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        {over.length > 0 && <p className="text-red-700 font-semibold text-xs mt-2 flex items-center gap-1"><AlertTriangle size={13} /> {over.length} line(s) are more than 10% over the estimate. Tell the PM / client before invoicing.</p>}
        <div className="flex justify-center mt-3">
          <button type="button" disabled={busy} onClick={async () => {
            const lines = data.lines.map(l => ({ id: l.id, actual_quantity: actual[l.id] === '' ? null : Number(actual[l.id]) }))
            const r = await run(() => billingApi.saveActuals(projectId, lines), 'Actual quantities saved', setBusy); if (r) setData(r)
          }} className={`${btn} bg-primary text-white`}><Save size={14} /> Save</button>
        </div>
        <p className="text-xs text-muted text-center mt-1">The actual quantity you save here is the quantity on the next invoice.</p>
      </div>
    </div>
  )
}

// ── Invoice tab ────────────────────────────────────────────────────────────────────────────────────────────────
export function InvoiceTab({ projectId }: { projectId: number }) {
  const cfg = useEstimationSettings().data
  const CATEGORIES = (cfg?.categories ?? []).map(c => c.name)
  const TYPES = cfg?.types ?? []
  const CURRENCIES = cfg?.currencies ?? []
  const { data, setData, error } = useBilling(projectId)
  const [busy, setBusy] = useState(false)
  const [confirmUi, confirm] = useConfirm()
  const [currency, setCurrency] = useState('USD')
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10))
  const [terms, setTerms] = useState('')
  const [showTerms, setShowTerms] = useState(false)
  const [rows, setRows] = useState<(InvoiceLine & { on: boolean })[]>([])
  const [viewId, setViewId] = useState<number | 'new'>('new')

  /** Invoice quantity by the line's unit: print pages -> actual pages; MS pages -> manuscript pages;
   *  per image / cover / each … -> the estimated quantity. A quantity typed in Actuals always wins. */
  const invoiceQty = (l: BillingResponse['lines'][number], d: BillingResponse) => {
    if (l.actual_quantity != null) return l.actual_quantity
    const u = (l.unit || '').toLowerCase()
    if (/\b(ms|mss|manuscript)\b/.test(u)) return d.ms_pages || l.quantity
    if (u.includes('page')) return d.actual_pages || l.quantity
    if (!u) return l.per_page ? (d.actual_pages || 0) : l.quantity
    return l.quantity
  }
  const build = (d: BillingResponse) => {
    setCurrency(d.currency)
    setRows(d.lines.map(l => ({
      category: l.category, item: l.item, type: l.type, price: l.price, unit: l.unit, note: l.note,
      quantity: invoiceQty(l, d), est_total: l.price * l.quantity, on: true,
    })))
  }
  useEffect(() => { if (data) build(data) }, [data])

  const viewing: Invoice | undefined = useMemo(() => data?.invoices.find(v => v.id === viewId), [data, viewId])

  if (error) return <Closed error={error} />
  if (!data) return <FullPageSpinner />

  const total = rows.filter(r => r.on).reduce((a, r) => a + r.price * r.quantity, 0)
  const pct = data.est_total ? Math.min(100, data.invoiced_total / data.est_total * 100) : 0
  const setRow = (i: number, p: Partial<InvoiceLine & { on: boolean }>) => setRows(rs => rs.map((r, j) => j === i ? { ...r, ...p } : r))
  const summary = viewing ? viewing.items : rows.filter(r => r.on)

  return (
    <div className="p-5 space-y-5 text-sm">
      {confirmUi}
      {(() => {
        // Same header as the Estimation tab, with the invoice's numbers (actual pages, invoice total)
        const p = data.project as typeof data.project & Record<string, any>
        const cur = viewing ? viewing.currency : currency
        const invTotal = viewing ? viewing.total : total
        const actual = data.actual_pages || 0
        const chip = (cls: string, txt: any) => <span className={`text-[11px] border rounded-full px-2.5 py-0.5 font-medium ${cls}`}>{txt}</span>
        const invStep = data.invoice_status === 'Fully Invoiced' ? 'Fully Invoiced' : data.invoice_status === 'Partially Invoiced' ? 'Partially Invoiced' : null
        return (
          <div className="-mx-5 -mt-5 bg-slate-50 border-b border-border text-slate-900 px-5 py-4 flex flex-wrap items-center justify-between gap-4 rounded-t-xl">
            <div className="space-y-2 min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs bg-white border border-slate-300 rounded-md px-2.5 py-1 text-slate-800 font-medium">{p.code}</span>
                <span className="font-mono text-sm font-bold bg-teal-50 border border-teal-200 text-teal-800 rounded-md px-2.5 py-1">#{data.estimation_no}</span>
                {viewing && <span className="font-mono text-sm font-bold bg-violet-50 border border-violet-200 text-violet-800 rounded-md px-2.5 py-1">{viewing.invoice_no}</span>}
                {p.project_type && chip('bg-emerald-50 text-emerald-700 border-emerald-200', p.project_type)}
                {p.category && chip('bg-slate-100 text-slate-700 border-slate-300', p.category)}
                {p.priority && chip('bg-amber-50 text-amber-700 border-amber-200', p.priority)}
                {p.copyediting_level && chip('bg-sky-50 text-sky-700 border-sky-200', p.copyediting_level)}
                {p.composition && chip('bg-indigo-50 text-indigo-700 border-indigo-200', `Comp: ${p.composition}`)}
                {p.color && chip('bg-purple-50 text-purple-700 border-purple-200', p.color)}
                {String(p.alt_text || '').toLowerCase() === 'yes' && chip('bg-teal-50 text-teal-700 border-teal-200', 'Alt-Text')}
                {String(p.accessibility || '').toLowerCase() === 'yes' && chip('bg-teal-50 text-teal-700 border-teal-200', 'Accessible')}
              </div>
              <div className="text-base font-semibold text-slate-900 truncate">{p.title}</div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
                <span><b className="text-slate-700 font-medium">Author:</b> {p.author || '—'}</span>
                <span><b className="text-slate-700 font-medium">ISBN:</b> {p.isbn || '—'}</span>
                <span><b className="text-slate-700 font-medium">Customer:</b> {p.client || '—'}</span>
                <span><b className="text-slate-700 font-medium">PM:</b> {p.pm_name || '—'}</span>
                <span><b className="text-slate-700 font-medium">Due:</b> {p.due_date || '—'}</span>
              </div>
            </div>
            <div className="flex flex-col items-end justify-between gap-2 shrink-0">
              <div className="flex items-center gap-3">
                <div className="bg-white border border-border rounded-xl px-4 py-2.5 text-right shadow-sm">
                  <div className="text-[10px] uppercase tracking-wider text-slate-500 font-semibold">Actual Count</div>
                  <div className="text-lg font-bold tabular-nums text-slate-900">{actual || '—'} <span className="text-xs font-normal text-slate-500">Pages</span></div>
                  <div className="text-[10px] text-slate-500 tabular-nums">est. {p.pages || '—'}{data.ms_pages ? ` · MS ${data.ms_pages}` : ''}</div>
                </div>
                <div className="bg-violet-50 border border-violet-200 rounded-xl px-4 py-2.5 text-right shadow-sm">
                  <div className="text-[10px] uppercase tracking-wider text-violet-700 font-semibold">{viewing ? 'Invoice Total' : 'Invoice Total (preview)'}</div>
                  <div className="text-lg font-bold tabular-nums text-violet-900">{cur} {money(invTotal)}</div>
                  <div className="text-[10px] text-violet-700 tabular-nums">of {data.currency} {money(data.est_total)} estimated</div>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px]">
                {['Draft', 'Sent to PM', invStep ?? 'Invoiced'].map((s, i) => (
                  <span key={s} className="inline-flex items-center gap-1">
                    {i > 0 && <span className="text-slate-400">→</span>}
                    <span className={`px-2.5 py-0.5 rounded-full font-medium ${(i === 2 && invStep) || (i === 1 && !invStep) ? 'bg-teal-600 text-white shadow-sm' : 'bg-white border border-slate-200 text-slate-600'}`}>{s}</span>
                  </span>
                ))}
              </div>
            </div>
          </div>
        )
      })()}

      <label className="flex items-center gap-2">Currency :
        <select value={viewing ? viewing.currency : currency} disabled={!!viewing} onChange={e => setCurrency(e.target.value)} className={inputCls + ' h-9 text-sm w-40'}>
          {CURRENCIES.map(c => <option key={c}>{c}</option>)}
        </select>
      </label>

      <div className="border border-slate-300">
        <div className="bg-red-50 text-center font-semibold py-1.5">Invoice Summary</div>
        <div className="bg-teal-100 px-2 py-1 text-xs font-semibold">{viewing ? `${viewing.invoice_no} · ${viewing.kind === 'F' ? 'Final' : 'Partial'}` : 'Final (preview)'}</div>
        <table className="w-full text-xs">
          <thead className="bg-slate-50"><tr><th className="text-left px-2 py-1">Category</th><th className="text-left px-2 py-1">Item</th><th className="text-right px-2 py-1">Rate</th><th className="text-right px-2 py-1">Quantity</th><th className="text-right px-2 py-1">Total</th></tr></thead>
          <tbody>
            {summary.map((r, i) => <tr key={i} className="border-t border-border"><td className="px-2 py-1">{r.category}</td><td className="px-2 py-1">{r.item}</td><td className="px-2 py-1 text-right">{money(r.price)}</td><td className="px-2 py-1 text-right">{money(r.quantity)}</td><td className="px-2 py-1 text-right">{money(r.price * r.quantity)}</td></tr>)}
            <tr className="border-t border-border font-bold"><td className="px-2 py-1" colSpan={4}>TOTAL</td><td className="px-2 py-1 text-right">{money(viewing ? viewing.total : total)}</td></tr>
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap gap-6 items-center">
        <label className="flex items-center gap-2"><b className="text-blue-800">Existing Invoice(s)</b> <span className="text-xs text-muted">(No/Date/Value)</span>:
          <select value={String(viewId)} onChange={e => setViewId(e.target.value === 'new' ? 'new' : Number(e.target.value))} className={inputCls + ' h-9 text-sm'}>
            <option value="new">— New invoice —</option>
            {data.invoices.map(v => <option key={v.id} value={v.id}>{v.invoice_no}/{v.invoice_date}/{money(v.total)}</option>)}
          </select>
        </label>
        <div><b className="text-blue-700">Type:</b> {data.invoice_status}</div>
        <label className="flex items-center gap-2"><b className="text-blue-800">Invoice Display Date:</b>
          <input type="date" value={viewing ? viewing.invoice_date : date} disabled={!!viewing} onChange={e => setDate(e.target.value)} className={inputCls + ' h-9 text-sm'} />
        </label>
      </div>

      <div className="max-w-xl">
        <div className="text-xs text-muted">Invoiced {data.currency} {money(data.invoiced_total)} of {money(data.est_total)} estimated ({data.est_total ? (data.invoiced_total / data.est_total * 100).toFixed(0) : 0}%) · Remaining {data.currency} {money(data.remaining)}</div>
        <div className="h-2.5 bg-slate-200 rounded-full overflow-hidden mt-1"><div className={`h-full ${data.invoiced_total > data.est_total + 0.005 ? 'bg-red-600' : 'bg-emerald-600'}`} style={{ width: `${pct}%` }} /></div>
      </div>

      {!viewing && (
        <>
          <button type="button" onClick={() => setShowTerms(v => !v)} className={`${btn} border border-slate-300 bg-white`}>{showTerms ? 'Disable Terms' : 'Enable Terms'}</button>
          {showTerms && <textarea value={terms} onChange={e => setTerms(e.target.value)} placeholder="Payment terms, e.g. Net 30 days" className="border border-slate-300 rounded-md p-2 w-full h-16" />}
          <div className="overflow-x-auto border border-border rounded-md">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600"><tr>
                <th className="px-2 py-2 text-left w-24">Line Item No.</th><th className="px-2 py-2 text-left w-40">Category</th><th className="px-2 py-2 text-left">Item</th>
                <th className="px-2 py-2 text-left w-28">Type</th><th className="px-2 py-2 text-right w-24">Price</th><th className="px-2 py-2 text-left w-24">Unit</th>
                <th className="px-2 py-2 text-right w-24">Quantity</th><th className="px-2 py-2 text-right w-24">Total (Est.)</th><th className="px-2 py-2 text-right w-24">Total (Inv.)</th>
                <th className="px-2 py-2 text-left w-32">Note</th><th className="w-8" />
              </tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className={`border-t border-border ${r.on ? '' : 'opacity-50'}`}>
                    <td className="px-2 py-1"><input className={inputCls + ' w-full'} value={r.line_item_no ?? ''} onChange={e => setRow(i, { line_item_no: e.target.value })} /></td>
                    <td className="px-2 py-1"><select className={inputCls + ' w-full'} value={r.category} onChange={e => setRow(i, { category: e.target.value })}>{CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></td>
                    <td className="px-2 py-1"><input className={inputCls + ' w-full'} value={r.item} onChange={e => setRow(i, { item: e.target.value })} /></td>
                    <td className="px-2 py-1"><select className={inputCls + ' w-full'} value={r.type ?? ''} onChange={e => setRow(i, { type: e.target.value || null })}><option value="">SELECT</option>{TYPES.map(t => <option key={t}>{t}</option>)}</select></td>
                    <td className="px-2 py-1"><input type="number" min={0} step="0.01" className={inputCls + ' w-full text-right'} value={r.price} onChange={e => setRow(i, { price: Number(e.target.value) })} /></td>
                    <td className="px-2 py-1"><input className={inputCls + ' w-full'} value={r.unit ?? ''} onChange={e => setRow(i, { unit: e.target.value })} /></td>
                    <td className="px-2 py-1"><input type="number" min={0} step="0.01" className={inputCls + ' w-full text-right'} value={r.quantity} onChange={e => setRow(i, { quantity: Number(e.target.value) })} /></td>
                    <td className="px-2 py-1 text-right tabular-nums bg-red-50">{r.est_total != null ? money(r.est_total) : '—'}</td>
                    <td className="px-2 py-1 text-right tabular-nums">{money(r.price * r.quantity)}</td>
                    <td className="px-2 py-1"><input className={inputCls + ' w-full'} value={r.note ?? ''} onChange={e => setRow(i, { note: e.target.value })} /></td>
                    <td className="px-2 py-1 text-center"><input type="checkbox" checked={r.on} title="Include on this invoice" onChange={e => setRow(i, { on: e.target.checked })} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex justify-between items-center">
            <button type="button" onClick={() => setRows(rs => [...rs, { category: CATEGORIES[CATEGORIES.length - 1] ?? '', item: '', type: null, price: 0, unit: '', quantity: 1, note: '', est_total: null, on: true }])} className={`${btn} border border-slate-300 bg-white`}><Plus size={14} /> Add line</button>
            <b className="text-base">Total: {currency} {money(total)}</b>
          </div>
          <p className="text-xs text-muted">Quantities come from the Actual Quantity saved on Billing Notes (else the estimate). Untick a row to leave it out of this invoice. Pink = the estimate's total.</p>
        </>
      )}

      <div className="flex justify-center gap-2 items-center">
        {busy && <Spinner />}
        {!viewing && data.can_invoice && !data.actual_pages && (
          <span className="text-xs font-semibold text-red-600">Actual pages is 0 for this project – update the actual page count before creating an invoice.</span>
        )}
        {!viewing && data.can_invoice && (
          <button type="button" disabled={busy || !data.actual_pages} onClick={async () => {
            const items = rows.filter(r => r.on).map(({ on: _on, ...r }) => r)
            if (!(await confirm({ tone: 'invoice', confirmLabel: 'Create invoice', title: `Create an invoice for ${currency} ${money(total)}?`, message: 'The invoice number is given when you save. Only the latest invoice can be deleted later.' }))) return
            const r = await run(() => billingApi.createInvoice(projectId, { invoice_date: date, currency, terms: showTerms ? terms : undefined, items }), 'Invoice saved', setBusy)
            if (r) { setData(r); setViewId(r.invoices[r.invoices.length - 1].id) }
          }} className={`${btn} bg-primary text-white`}><Save size={14} /> Save invoice</button>
        )}
        {viewing && data.can_invoice && viewing.id === data.invoices[data.invoices.length - 1]?.id && (
          <button type="button" disabled={busy} onClick={async () => {
            if (!(await confirm({ tone: 'danger', confirmLabel: 'Delete invoice', title: `Delete invoice ${viewing.invoice_no}?`, message: 'This cannot be undone.' }))) return
            const r = await run(() => billingApi.deleteInvoice(projectId, viewing.id), 'Invoice deleted', setBusy)
            if (r) { setData(r); setViewId('new') }
          }} className={`${btn} border border-red-300 text-red-700 bg-white`}><Trash2 size={14} /> Delete</button>
        )}
        {viewing && <button type="button" onClick={() => openInvoicePdf(projectId, viewing.id)} className={`${btn} border border-slate-300 bg-white`}><FileDown size={14} /> Generate PDF</button>}
        {!data.can_invoice && <span className="text-xs text-muted">Only the Estimation Manager or an Admin creates invoices.</span>}
      </div>
    </div>
  )
}

