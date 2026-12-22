import { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { ArrowLeft, Calculator, CheckCircle2, History, Plus, RotateCcw, Save, Search, Send, Trash2, X } from 'lucide-react'
import api, { getApiErrorMessage } from '@/api/client'
import { estimationsApi, lastSendMail, openEstimatePdf, type EstimationItem, type EstimationResponse } from '@/api/estimations'
import { Modal } from '@/components/ui/Modal'
import { Spinner, FullPageSpinner } from '@/components/ui/Spinner'
import { toast } from '@/store/useToastStore'
import { BillingNotesTab, InvoiceTab } from '@/components/estimation/EstimationBilling'
import { useConfirm, type ConfirmOptions } from '@/components/estimation/useConfirm'
import { useEstimationSettings } from '@/components/estimation/useEstimationSettings'
import { EstimationSettingsModal } from '@/components/estimation/EstimationSettingsModal'
import { EstimationReport } from '@/components/estimation/EstimationReport'

interface BookRow {
  id: number
  code: string
  title: string
  client?: string | null
  pm_name?: string | null
  pages: number
  estimation_no: string
  status: string | null
  status_label: string
  pm_response?: string | null
  total?: number | null
  currency?: string | null
}


/** Book-list badge: what the Estimation team should read at a glance. */
function badge(b: { status: string | null; pm_response?: string | null }) {
  const s = b.status
  const [label, cls] =
    !s ? ['Not estimated', 'bg-orange-50 text-orange-700 border-orange-200']
    : s === 'sent_to_pm' || s === 'accepted' ? ['Sent to PM', 'bg-emerald-50 text-emerald-700 border-emerald-200']
    : s === 'returned' ? ['Returned to operator', 'bg-red-50 text-red-700 border-red-200']
    : s === 'submitted' ? ['Waiting approval', 'bg-violet-50 text-violet-700 border-violet-200']
    : s === 'approved' ? ['Approved', 'bg-teal-50 text-teal-700 border-teal-200']
    : ['Draft', 'bg-slate-100 text-slate-600 border-slate-200']
  return { label, cls }
}

const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const when = (iso?: string | null) => iso ? new Date(iso).toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
const inputCls = 'border border-slate-300 rounded px-2 h-8 bg-white text-xs focus:outline-none focus:ring-2 focus:ring-primary/40 disabled:bg-slate-50 disabled:text-slate-500'

export function BookEstimation() {
  const [params, setParams] = useSearchParams()
  const projectParam = params.get('project')
  const qc = useQueryClient()

  const books = useQuery({
    queryKey: ['estimation-books'],
    queryFn: () => api.get<BookRow[]>('/estimations/books').then(r => r.data),
  })

  const [q, setQ] = useState('')
  const [flt, setFlt] = useState('')
  const [pickTitle, setPickTitle] = useState<string | null>(null)
  const [showSettings, setShowSettings] = useState(false)
  const view = params.get('view') === 'report' ? 'report' : 'books'
  const [layout, setLayout] = useState<'table' | 'cards'>(() => (localStorage.getItem('est-layout') as 'table' | 'cards') || 'table')
  useEffect(() => { localStorage.setItem('est-layout', layout) }, [layout])
  const [sort, setSort] = useState<{ k: keyof BookRow; asc: boolean }>({ k: 'code', asc: true })
  const meta = useEstimationSettings().data

  const grouped = useMemo(() => {
    const m = new Map<string, BookRow[]>()
    for (const b of books.data ?? []) m.set(b.title, [...(m.get(b.title) ?? []), b])
    return [...m.entries()]
  }, [books.data])

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const b of books.data ?? []) { const l = badge(b).label; c[l] = (c[l] ?? 0) + 1 }
    return c
  }, [books.data])

  const visible = grouped.filter(([t, rows]) => {
    const hay = (t + ' ' + rows.map(r => `${r.code} ${r.client ?? ''} ${r.pm_name ?? ''} ${r.estimation_no}`).join(' ')).toLowerCase()
    return hay.includes(q.toLowerCase()) && (!flt || rows.some(r => badge(r).label === flt))
  })

  const openProject = (id: number) => { setPickTitle(null); setParams({ project: String(id) }) }
  const backToList = () => { setParams({}); qc.invalidateQueries({ queryKey: ['estimation-books'] }) }

  if (projectParam) return <EstimateEditor projectId={Number(projectParam)} onBack={backToList} />

  if (books.isLoading) return <FullPageSpinner />
  if (books.isError) return <div className="p-8 text-center text-muted">{getApiErrorMessage(books.error)}</div>

  const tiles: [string, string][] = [
    ['Not estimated', 'border-l-orange-500'], ['Draft', 'border-l-slate-400'], ['Waiting approval', 'border-l-violet-500'],
    ['Approved', 'border-l-teal-500'], ['Returned to operator', 'border-l-red-500'], ['Sent to PM', 'border-l-emerald-500'],
  ]

  return (
    <div className="p-6 space-y-5">
      <div className="rounded-xl bg-gradient-to-r from-[#0b2e3a] to-[#0f4152] text-white px-6 py-5 flex justify-between items-center">
        <div>
          <h1 className="font-serif text-2xl font-semibold m-0">Book Estimation</h1>
          <p className="text-sm text-white/70 mt-1">Pick a book, pick its project code, and the estimate fills in from the project.</p>
        </div>
        <div className="text-right"><div className="text-[10px] uppercase tracking-wider text-white/60">Open estimates</div>
          <div className="font-serif text-3xl">{(books.data ?? []).filter(b => b.status && b.status !== 'accepted' && b.status !== 'sent_to_pm').length}</div></div>
      </div>

      <div className="flex border-b border-border">
        {([['books', 'Books'], ['report', 'Report']] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => setParams(k === 'report' ? { view: 'report' } : {})}
            className={`px-5 py-2.5 text-xs font-semibold uppercase tracking-wide border-b-2 -mb-px ${view === k ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>{l}</button>
        ))}
      </div>

      {view === 'report' ? <EstimationReport onOpen={openProject} /> : <>
      <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))' }}>
        {tiles.map(([l, cls]) => (
          <button key={l} type="button" onClick={() => setFlt(f => f === l ? '' : l)}
            className={`text-left bg-white border border-border border-l-4 ${cls} rounded-lg px-3 py-2.5 hover:shadow-sm ${flt === l ? 'ring-2 ring-primary/40' : ''}`}>
            <div className="text-[10px] uppercase tracking-wide text-muted">{l}</div>
            <div className="font-serif text-2xl mt-0.5">{counts[l] ?? 0}</div>
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search book, project code, customer, PM…"
            className="border border-slate-300 rounded-md pl-8 pr-3 h-9 w-80 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-primary/40" />
        </div>
        {flt && <button type="button" onClick={() => setFlt('')} className="text-xs text-primary inline-flex items-center gap-1"><X size={12} /> {flt}</button>}
        <span className="text-xs text-muted">{visible.length} books</span>
        <div className="inline-flex rounded-md border border-slate-300 overflow-hidden text-xs">
          {(['table', 'cards'] as const).map(l => (
            <button key={l} type="button" onClick={() => setLayout(l)}
              className={`px-3 h-8 capitalize ${layout === l ? 'bg-primary text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}>{l}</button>
          ))}
        </div>
        <span className="flex-1" />
        {meta?.manager && <button type="button" onClick={() => setShowSettings(true)} className="text-sm border border-slate-300 rounded-md px-3 h-9 bg-white hover:bg-slate-50">⚙ Settings</button>}
      </div>
      <EstimationSettingsModal isOpen={showSettings} onClose={() => setShowSettings(false)} />

      {layout === 'table' ? (() => {
        const rows = visible.flatMap(([, rs]) => rs).filter(r => !flt || badge(r).label === flt)
          .sort((a, b) => {
            const x = a[sort.k] ?? '', y = b[sort.k] ?? ''
            const c = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })
            return sort.asc ? c : -c
          })
        const H = ({ k, label, right }: { k: keyof BookRow; label: string; right?: boolean }) => (
          <th className={`py-2.5 px-3 font-semibold cursor-pointer select-none hover:text-slate-900 ${right ? 'text-right' : 'text-left'}`}
            onClick={() => setSort(s => ({ k, asc: s.k === k ? !s.asc : true }))}>
            {label}{sort.k === k ? (sort.asc ? ' ▲' : ' ▼') : ''}
          </th>
        )
        return (
          <div className="bg-white border border-border rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] uppercase text-muted bg-slate-50 border-b border-slate-200">
                <H k="code" label="Project code" /><H k="title" label="Book" /><H k="client" label="Client" /><H k="pm_name" label="PM" />
                <H k="pages" label="Pages" right /><H k="estimation_no" label="Estimate No" /><H k="status_label" label="Status" /><H k="total" label="Total" right />
              </tr></thead>
              <tbody>
                {rows.map(r => {
                  const b = badge(r)
                  return (
                    <tr key={r.id} onClick={() => openProject(r.id)} className="border-b border-slate-100 hover:bg-primary/5 cursor-pointer">
                      <td className="py-2.5 px-3 font-mono font-semibold text-primary">{r.code}</td>
                      <td className="px-3 max-w-[320px] truncate" title={r.title}>{r.title}</td>
                      <td className="px-3 text-slate-600">{r.client || '—'}</td>
                      <td className="px-3 text-slate-600">{r.pm_name || '—'}</td>
                      <td className="px-3 text-right tabular-nums">{r.pages || '—'}</td>
                      <td className="px-3 font-mono">{r.estimation_no}</td>
                      <td className="px-3"><span className={`text-[11px] px-2 py-0.5 rounded-full border whitespace-nowrap ${b.cls}`}>{b.label}</span></td>
                      <td className="px-3 text-right tabular-nums">{r.total != null ? `${r.currency} ${money(r.total)}` : '—'}</td>
                    </tr>
                  )
                })}
                {!rows.length && <tr><td colSpan={8} className="py-10 text-center text-muted">No books match.</td></tr>}
              </tbody>
            </table>
          </div>
        )
      })() : (
      <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))' }}>
        {visible.map(([title, rows]) => {
          const shown = rows.find(r => r.status) ?? rows[0]
          const b = badge(shown)
          return (
            <button key={title} type="button" onClick={() => rows.length === 1 ? openProject(rows[0].id) : setPickTitle(title)}
              className="text-left bg-white border border-border rounded-lg p-4 hover:border-primary hover:shadow-md transition">
              <h3 className="font-serif font-semibold text-[15px] leading-snug text-slate-900">{title}</h3>
              <div className="text-xs text-muted mt-1">{rows.length} project code{rows.length > 1 ? 's' : ''} · {rows[0].client || '—'}</div>
              <div className="mt-2.5 flex items-center gap-2">
                <span className={`text-[11px] px-2 py-0.5 rounded-full border ${b.cls}`}>{b.label}</span>
                {shown.total != null && <span className="text-xs text-muted tabular-nums">{shown.currency} {money(shown.total)}</span>}
              </div>
            </button>
          )
        })}
      </div>
      )}

      <Modal isOpen={!!pickTitle} onClose={() => setPickTitle(null)} title={pickTitle ?? ''} size="lg">
        <p className="text-xs text-muted mb-3">Select the project code. Its details load from the projects table.</p>
        <div className="space-y-2">
          {grouped.find(([t]) => t === pickTitle)?.[1].map(r => (
            <button key={r.id} type="button" onClick={() => openProject(r.id)}
              className="w-full flex items-center gap-3 border border-border rounded-md p-3 text-left hover:border-primary hover:bg-primary/5">
              <div className="flex-1 min-w-0">
                <div className="font-mono font-semibold text-sm">{r.code}</div>
                <div className="text-xs text-muted">{r.client || '—'} · PM {r.pm_name || '—'} · {r.pages || '—'} pages</div>
              </div>
              <span className={`text-[11px] px-2 py-0.5 rounded-full border ${badge(r).cls}`}>{badge(r).label}</span>
              <span className="text-xs text-muted font-mono">→ {r.estimation_no}</span>
            </button>
          ))}
        </div>
      </Modal>
      </>}
    </div>
  )
}

function EstimateEditor({ projectId, onBack }: { projectId: number; onBack: () => void }) {
  const [data, setData] = useState<EstimationResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rows, setRows] = useState<EstimationItem[]>([])
  const [currency, setCurrency] = useState('USD')
  const [displayDate, setDisplayDate] = useState(new Date().toISOString().slice(0, 10))
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [sendPreview, setSendPreview] = useState<string | null>(null)   // must stay above the early returns
  const [confirmUi, confirm] = useConfirm()
  const [showHistory, setShowHistory] = useState(false)
  const [comment, setComment] = useState('')
  const cfg = useEstimationSettings().data
  const CATEGORIES = (cfg?.categories ?? []).map(c => c.name)
  const TYPES = cfg?.types ?? []
  const CURRENCIES = cfg?.currencies ?? []
  const catDef = (name: string) => cfg?.categories.find(c => c.name === name)
  const [tab, setTab] = useState<'est' | 'bill' | 'inv'>('est')

  const apply = (res: EstimationResponse) => {
    setData(res); setDirty(false)
    const e = res.estimation
    if (e) {
      setRows(e.items.map(i => ({ ...i })))
      setCurrency(e.currency); if (e.display_date) setDisplayDate(e.display_date)
    } else {
      setRows([])   // the first line is added from the categories in settings
    }
  }

  useEffect(() => {
    estimationsApi.forProject(projectId).then(apply).catch(e => setError(getApiErrorMessage(e)))
  }, [projectId])

  if (error) return <div className="p-8 text-center"><p className="text-muted">{error}</p><button type="button" onClick={onBack} className="mt-3 text-primary text-sm">← Back to books</button></div>
  if (!data) return <FullPageSpinner />

  const { project: p, estimation: e, can } = data
  const total = rows.reduce((a, r) => a + (Number(r.price) || 0) * (Number(r.quantity) || 0), 0)
  const editable = can.edit

  const setRow = (i: number, patch: Partial<EstimationItem>) => { setRows(rs => rs.map((r, j) => j === i ? { ...r, ...patch } : r)); setDirty(true) }
  const setCat = (i: number, c: string) => {
    const d = catDef(c)
    setRow(i, d ? { category: c, item: d.item, price: d.price, unit: d.unit, quantity: d.per_page ? (p.pages || 0) : 1 } : { category: c })
  }

  const save = async (quiet = false) => {
    setBusy(true)
    try {
      const res = await estimationsApi.save(projectId, { currency, display_date: displayDate, items: rows })
      apply(res); if (!quiet) toast.success('Estimate saved')
      return true
    } catch (err) { toast.error(getApiErrorMessage(err)); return false } finally { setBusy(false) }
  }

  // "Send to PM": save first, then show the exact PDF the PM will get, then send
  const openSendPreview = async () => {
    if (editable && (dirty || !e) && !(await save(true))) return
    setSendPreview(`/api/v2/estimations/project/${projectId}/pdf?preview_send=1&t=${Date.now()}`)
  }

  const act = async (action: string, ask?: ConfirmOptions, noMail = false) => {
    if (ask && !(await confirm(ask))) return
    if (editable && (dirty || !e) && !(await save(true))) return
    setBusy(true)
    try {
      const res = await estimationsApi.action(projectId, { action, comment: comment.trim() || undefined, no_mail: noMail || undefined })
      apply(res); setComment('')
      toast.success(noMail ? `Marked as sent to ${p.pm_name} – no mail sent` : { submit: 'Submitted for approval', approve: 'Approved', return: 'Returned to the operator', reopen: 'Reopened', send: `Sent to ${p.pm_name} – the PDF is being mailed`, revise: 'Reopened for changes – the next send is a new revision' }[action] || 'Done')
    } catch (err) { toast.error(getApiErrorMessage(err)) } finally { setBusy(false) }
  }

  const status = e?.status ?? 'draft'
  const fullFlow = e?.via_operator || status === 'submitted' || status === 'approved' || !can.manager
  const steps = fullFlow ? ['draft', 'submitted', 'approved', 'sent_to_pm'] : ['draft', 'sent_to_pm']
  const stepLabel: Record<string, string> = { draft: status === 'returned' ? 'Returned' : 'Draft', submitted: 'Submitted', approved: 'Approved', sent_to_pm: 'Sent to PM' }
  const curStep = status === 'returned' ? 'draft' : status === 'accepted' ? 'sent_to_pm' : status

  return (
    <div className="p-6 space-y-4">
      {confirmUi}
      <Modal isOpen={!!sendPreview} onClose={() => setSendPreview(null)} size="2xl"
        title={`Send to ${p.pm_name}? – this is the PDF they will get`}
        footer={
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-xs text-muted">Total <b className="text-slate-800">{currency} {money(total)}</b> · mailed to {p.pm_name} with this PDF attached. After sending it is locked; use Revise to change it.</span>
            <div className="flex gap-2">
              <button type="button" onClick={() => setSendPreview(null)} className="px-4 py-2 rounded-md border border-slate-300 bg-white text-sm hover:bg-slate-50">Cancel</button>
              <button type="button" disabled={busy} onClick={async () => { setSendPreview(null); await act('send', undefined, true) }}
                title="Mark as Sent to PM in Inkflow only – no email goes out"
                className="px-4 py-2 rounded-md border border-primary text-primary bg-white text-sm font-semibold hover:bg-primary/5 disabled:opacity-50">Send without mail</button>
              <button type="button" disabled={busy} onClick={async () => { setSendPreview(null); await act('send') }}
                className="inline-flex items-center gap-1 px-4 py-2 rounded-md bg-primary text-white text-sm font-semibold disabled:opacity-50"><Send size={14} /> Yes, send</button>
            </div>
          </div>
        }>
        {sendPreview && <iframe title="Estimate PDF preview" src={sendPreview} className="w-full h-[70vh] rounded border border-border bg-slate-100" />}
      </Modal>
      <div className="text-xs text-muted"><button type="button" onClick={onBack} className="text-primary hover:underline">Book Estimation</button> / {p.title} / <b>{{ est: 'Create Project Estimation', bill: 'Billing Notes', inv: 'Create Project Invoice' }[tab]}</b></div>

      <div className="flex border-b border-border">
        {([['est', 'Estimation'], ['bill', 'Billing Notes'], ['inv', 'Invoice']] as const).map(([k, l]) => {
          const locked = k === 'inv' && status !== 'sent_to_pm' && status !== 'accepted'
          return (
            <button key={k} type="button" disabled={locked} onClick={() => setTab(k)}
              title={locked ? 'Opens once the estimate has been sent to the PM' : undefined}
              className={`px-5 py-2.5 text-xs font-semibold uppercase tracking-wide border-b-2 -mb-px ${tab === k ? 'border-primary text-primary' : 'border-transparent text-slate-500 hover:text-slate-800'} disabled:opacity-40 disabled:cursor-not-allowed`}>
              {l}{locked ? ' 🔒' : ''}
            </button>
          )
        })}
      </div>

      {tab === 'bill' && <div className="bg-white border border-border rounded-xl">{e ? <BillingNotesTab projectId={projectId} /> : (
        <div className="p-8 text-center space-y-3">
          <p className="text-sm text-slate-600">Billing notes are kept with the estimate. Save the estimate once (as a draft) and you can add notes here.</p>
          {editable && <button type="button" disabled={busy} onClick={() => save()} className="inline-flex items-center gap-1 text-sm rounded-md px-4 py-2 bg-primary text-white hover:opacity-90 disabled:opacity-50"><Save size={14} /> Save draft now</button>}
        </div>)}</div>}
      {tab === 'inv' && <div className="bg-white border border-border rounded-xl"><InvoiceTab projectId={projectId} /></div>}

      {tab === 'est' && <>
      <div className="bg-white border border-border rounded-xl">
        <div className="p-5 flex flex-wrap justify-between gap-5 border-b border-border">
          <div className="space-y-2 text-sm min-w-0">
            <div className="flex flex-wrap items-center gap-3">
              <span>Project Name: <b className="font-mono border border-slate-300 rounded px-2 py-0.5">{p.code}</b></span>
              <span className="text-blue-700 font-semibold">Estimation No#: <b className="font-mono text-base text-slate-900 bg-blue-50 border border-blue-200 rounded px-2 py-0.5">{e?.estimation_no ?? data.suggested_no}</b></span>
              <span className="text-[10px] bg-emerald-50 text-emerald-700 rounded px-1.5">auto from code</span>
            </div>
            <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-[13px]">
              <dt className="text-muted font-semibold">Title:</dt><dd>{p.title}</dd>
              <dt className="text-muted font-semibold">Author:</dt><dd>{p.author || '—'}</dd>
              <dt className="text-muted font-semibold">ISBN:</dt><dd>{p.isbn || '—'}</dd>
              <dt className="text-muted font-semibold">Customer:</dt><dd>{p.client || '—'}</dd>
              <dt className="text-muted font-semibold">PM:</dt><dd>{p.pm_name || <span className="text-red-600">No PM on this project</span>}</dd>
              <dt className="text-muted font-semibold">Due date:</dt><dd>{p.due_date || '—'}</dd>
            </dl>
          </div>
          <div className="flex flex-col items-end gap-2">
            <div className="border border-slate-800 rounded-md px-6 py-2.5 text-[15px]">Estimated Count : <b>{p.pages || '—'}</b> Pages</div>
            <div className="text-xs text-muted">{p.chapters} chapters</div>
            <div className="flex flex-wrap items-center justify-end gap-1 text-[11px]">
              {steps.map((s, i) => (
                <span key={s} className="inline-flex items-center gap-1">
                  {i > 0 && <span className="text-muted">→</span>}
                  <span className={`px-2.5 py-1 rounded-full ${s === curStep ? 'bg-primary text-white' : 'bg-slate-100 text-slate-500'}`}>{stepLabel[s]}</span>
                </span>
              ))}
            </div>
            <div className="text-[11px] text-muted">{fullFlow ? 'Operator flow – needs Manager approval' : 'Manager flow – no approval step'}</div>
          </div>
        </div>

        <div className="p-5 space-y-4">
          {(status === 'sent_to_pm' || status === 'accepted') && (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 text-emerald-800 px-3 py-2 text-sm">
              Sent to <b>{e?.pm_name}</b>{e?.sent_at ? ` on ${when(e.sent_at)}` : ''}{({ none: ' – no mail was sent (sent without mail).', sending: ' – the estimate PDF is being mailed to them.', sent: ' – the estimate PDF was mailed to them.', failed: ' – the mail could not be sent.' } as Record<string, string>)[lastSendMail(e?.history) || 'sent']} It is locked; use <b>Revise</b> to make changes and send a new revision.
            </div>
          )}

          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2">Currency:
              <select disabled={!editable} value={currency} onChange={ev => { setCurrency(ev.target.value); setDirty(true) }} className={inputCls + ' h-9 text-sm'}>
                {CURRENCIES.map(c => <option key={c}>{c}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2">Estimate Display Date:
              <input type="date" disabled={!editable} value={displayDate} onChange={ev => { setDisplayDate(ev.target.value); setDirty(true) }} className={inputCls + ' h-9 text-sm'} />
            </label>
            {dirty && <span className="text-xs text-amber-700">Unsaved changes</span>}
          </div>

          <div className="overflow-x-auto border border-border rounded-md">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th className="px-2 py-2 text-left w-10">Sl.No</th><th className="px-2 py-2 text-left w-24">Line Item No.</th>
                  <th className="px-2 py-2 text-left w-40">Category</th><th className="px-2 py-2 text-left">Item</th>
                  <th className="px-2 py-2 text-left w-28">Type</th><th className="px-2 py-2 text-right w-24">Price</th>
                  <th className="px-2 py-2 text-left w-24">Unit</th><th className="px-2 py-2 text-right w-24">Quantity</th>
                  <th className="px-2 py-2 text-right w-24">Total</th><th className="px-2 py-2 text-left w-36">Note</th><th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className={`border-t border-border ${r.added_by_pm ? 'bg-amber-50' : ''}`} title={r.added_by_pm ? 'Added by the PM – add the price' : undefined}>
                    <td className="px-2 py-1">{i + 1}</td>
                    <td className="px-2 py-1"><input disabled={!editable} className={inputCls + ' w-full'} value={r.line_item_no ?? ''} onChange={ev => setRow(i, { line_item_no: ev.target.value })} /></td>
                    <td className="px-2 py-1"><select disabled={!editable} className={inputCls + ' w-full'} value={r.category} onChange={ev => setCat(i, ev.target.value)}>{CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></td>
                    <td className="px-2 py-1"><input disabled={!editable} className={inputCls + ' w-full'} value={r.item} onChange={ev => setRow(i, { item: ev.target.value })} /></td>
                    <td className="px-2 py-1"><select disabled={!editable} className={inputCls + ' w-full'} value={r.type ?? ''} onChange={ev => setRow(i, { type: ev.target.value || null })}><option value="">SELECT</option>{TYPES.map(t => <option key={t}>{t}</option>)}</select></td>
                    <td className="px-2 py-1"><input disabled={!editable} type="number" min={0} step="0.01" className={inputCls + ' w-full text-right'} value={r.price} onChange={ev => setRow(i, { price: Number(ev.target.value) })} /></td>
                    <td className="px-2 py-1"><input disabled={!editable} className={inputCls + ' w-full'} value={r.unit ?? ''} onChange={ev => setRow(i, { unit: ev.target.value })} /></td>
                    <td className="px-2 py-1"><input disabled={!editable} type="number" min={0} step="0.01" className={inputCls + ' w-full text-right'} value={r.quantity} onChange={ev => setRow(i, { quantity: Number(ev.target.value) })} /></td>
                    <td className="px-2 py-1 text-right tabular-nums">{money((Number(r.price) || 0) * (Number(r.quantity) || 0))}</td>
                    <td className="px-2 py-1"><input disabled={!editable} className={inputCls + ' w-full'} value={r.note ?? ''} onChange={ev => setRow(i, { note: ev.target.value })} /></td>
                    <td className="px-1">{editable && <button type="button" aria-label="Delete line" onClick={() => { setRows(rs => rs.filter((_, j) => j !== i)); setDirty(true) }} className="p-1 text-red-600 hover:bg-red-50 rounded"><Trash2 size={13} /></button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex justify-between items-center">
            {editable ? (
              <button type="button" disabled={!cfg?.categories.length} onClick={() => { const d = cfg!.categories[0]; setRows(rs => [...rs, { category: d.name, item: d.item, type: null, price: d.price, unit: d.unit, quantity: d.per_page ? (p.pages || 0) : 1, note: '' }]); setDirty(true) }}
                className="inline-flex items-center gap-1 text-xs font-medium border border-slate-300 rounded-md px-3 py-1.5 hover:bg-slate-50"><Plus size={13} /> Add line item</button>
            ) : <span />}
            <div className="text-[15px] font-bold text-violet-700 tabular-nums">Total: {currency} {money(total)}</div>
          </div>
          <p className="text-xs text-muted">Pick a category and the item, price and unit fill in; per-page items take the page count as quantity.</p>
        </div>

        <div className="px-5 py-3 border-t border-border bg-slate-50 rounded-b-xl space-y-2">
          {(can.return_to_operator) && (
            <input value={comment} onChange={ev => setComment(ev.target.value)} placeholder="Comment for the operator (optional)" className={inputCls + ' w-full h-9 text-sm'} />
          )}
          <div className="flex flex-wrap justify-between gap-2">
            <button type="button" onClick={onBack} className="inline-flex items-center gap-1 text-sm border border-slate-300 rounded-md px-3 py-2 bg-white hover:bg-slate-50"><ArrowLeft size={14} /> Back to books</button>
            <div className="flex flex-wrap gap-2 items-center">
              {busy && <Spinner />}
              {!p.pages && <span className="text-xs font-semibold text-red-600 self-center">Estimated pages is 0 – update the estimated page count first.</span>}
              {e && <button type="button" disabled={!p.pages} onClick={() => { if (dirty) { toast.error('Save the estimate first.'); return } openEstimatePdf(projectId) }} className="inline-flex items-center gap-1 text-sm border border-slate-300 rounded-md px-3 py-2 bg-white hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed">⬇ Generate PDF</button>}
              {editable && <button type="button" disabled={busy} onClick={() => save()} className="inline-flex items-center gap-1 text-sm border border-slate-300 rounded-md px-3 py-2 bg-white hover:bg-slate-50 disabled:opacity-50"><Save size={14} /> Save draft</button>}
              {can.submit && <button type="button" disabled={busy} onClick={() => act('submit')} className="inline-flex items-center gap-1 text-sm rounded-md px-3 py-2 bg-primary text-white disabled:opacity-50"><Send size={14} /> Submit for approval</button>}
              {can.return_to_operator && <button type="button" disabled={busy} onClick={() => act('return')} className="inline-flex items-center gap-1 text-sm border border-red-300 text-red-700 rounded-md px-3 py-2 bg-white disabled:opacity-50"><RotateCcw size={14} /> Return to operator</button>}
              {can.approve && <button type="button" disabled={busy} onClick={() => act('approve')} className="inline-flex items-center gap-1 text-sm rounded-md px-3 py-2 bg-emerald-600 text-white disabled:opacity-50"><CheckCircle2 size={14} /> Approve</button>}
              {can.reopen && <button type="button" disabled={busy} onClick={() => act('reopen')} className="inline-flex items-center gap-1 text-sm border border-slate-300 rounded-md px-3 py-2 bg-white disabled:opacity-50">Reopen</button>}
              {can.send && <button type="button" disabled={busy || !p.pm || !p.pages} onClick={openSendPreview} className="inline-flex items-center gap-1 text-sm rounded-md px-3 py-2 bg-primary text-white disabled:opacity-50"><Send size={14} /> Send to PM ({p.pm_name || 'no PM'})</button>}
              {status === 'submitted' && !can.manager && <span className="text-xs text-muted">Waiting for the Estimation Manager to approve</span>}
              {can.revise && <button type="button" disabled={busy} onClick={() => act('revise', {
                tone: 'warning', confirmLabel: 'Yes, revise', title: `Revise estimate ${e?.estimation_no}?`,
                message: <>It goes back to Draft so you can change it. When you send it again it becomes revision <b>R{(e?.revision ?? 0) + 1}</b> and {p.pm_name} gets a new PDF by mail.</>,
              })} className="inline-flex items-center gap-1 text-sm border border-amber-400 text-amber-700 rounded-md px-3 py-2 bg-white hover:bg-amber-50 disabled:opacity-50"><RotateCcw size={14} /> Revise</button>}
              {(status === 'sent_to_pm' || status === 'accepted') && !can.revise && <span className="text-xs text-emerald-700 font-semibold">✔ Sent to {e?.pm_name}. Locked.</span>}
            </div>
          </div>
        </div>
      </div>

      {e && (
        <div className="bg-white border border-border rounded-xl p-4">
          <button type="button" onClick={() => setShowHistory(v => !v)} className="inline-flex items-center gap-1 text-sm text-slate-700 hover:text-primary">
            <History size={14} /> History ({e.history.length})
          </button>
          {showHistory && (
            <ol className="mt-3 border-l-2 border-slate-200 pl-3 space-y-2">
              {e.history.map((h, i) => (
                <li key={i}><div className="text-[11px] text-muted">{when(h.at)} · {h.user}</div><div className="text-xs"><b>{h.action.replace(/_/g, ' ')}</b>{h.detail ? ` – ${h.detail}` : ''}</div></li>
              ))}
            </ol>
          )}
        </div>
      )}
      {!e && <p className="text-xs text-muted flex items-center gap-1"><Calculator size={12} /> Not saved yet – Save draft creates estimate {data.suggested_no}.</p>}
      </>}
    </div>
  )
}
