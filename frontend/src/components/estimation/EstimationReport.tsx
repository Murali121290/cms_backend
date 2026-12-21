import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import api, { getApiErrorMessage } from '@/api/client'
import { FullPageSpinner } from '@/components/ui/Spinner'

interface MonthCell { sent: number; invoiced: number; sent_count: number; invoice_count: number }
interface PendingBook { project_id: number; code: string; title: string; estimation_no: string; currency: string; total: number; invoiced: number; pending: number; sent_at: string | null }
interface ProjectRow { project_id: number; code: string; title: string; client: string; estimation_no: string; currency: string; status: string; status_label: string; total: number; invoiced: number; pending: number | null; invoice_count: number; created_at: string | null }
const STATUS_CLS: Record<string, string> = {
  draft: 'bg-slate-100 text-slate-700 border-slate-200', submitted: 'bg-violet-50 text-violet-700 border-violet-200',
  approved: 'bg-indigo-50 text-indigo-700 border-indigo-200', sent_to_pm: 'bg-blue-50 text-blue-700 border-blue-200',
  returned: 'bg-red-50 text-red-700 border-red-200', accepted: 'bg-emerald-50 text-emerald-700 border-emerald-200',
}
interface Report {
  year: number
  years: number[]
  months: Record<string, MonthCell[]>
  now: Record<string, { pending: number; draft: number }>
  pending_books: PendingBook[]
  projects: ProjectRow[]
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** Monthly money: what was sent to the PM, what was invoiced (gained), and what is still pending. Estimation team only. */
export function EstimationReport({ onOpen }: { onOpen: (projectId: number) => void }) {
  const [year, setYear] = useState(new Date().getFullYear())
  const rep = useQuery({
    queryKey: ['estimation-report', year],
    queryFn: () => api.get<Report>('/estimations/report', { params: { year } }).then(r => r.data),
  })
  const currencies = rep.data ? [...new Set([...Object.keys(rep.data.months), ...Object.keys(rep.data.now)])] : []
  const [cur, setCur] = useState('')
  const [projMonth, setProjMonth] = useState(-1)
  useEffect(() => { if (currencies.length && !currencies.includes(cur)) setCur(currencies[0]) }, [currencies.join(), cur])

  if (rep.isLoading) return <FullPageSpinner />
  if (rep.isError) return <div className="p-8 text-center text-muted">{getApiErrorMessage(rep.error)}</div>
  const d = rep.data!
  const months: MonthCell[] = d.months[cur] ?? MONTHS.map(() => ({ sent: 0, invoiced: 0, sent_count: 0, invoice_count: 0 }))
  const now = d.now[cur] ?? { pending: 0, draft: 0 }
  const sum = (k: keyof MonthCell) => months.reduce((a, m) => a + (m[k] as number), 0)
  const max = Math.max(1, ...months.map(m => Math.max(m.invoiced, m.sent)))
  const thisMonth = new Date().getFullYear() === d.year ? new Date().getMonth() : -1
  const pending = d.pending_books.filter(b => b.currency === cur)
  const monthOf = (b: ProjectRow) => b.created_at ? new Date(b.created_at) : null
  const projRows = d.projects.filter(b => b.currency === cur && monthOf(b)?.getFullYear() === d.year
    && (projMonth === -1 || monthOf(b)!.getMonth() === projMonth))
  const projGroups = MONTHS.map((_, i) => ({ i, rows: projRows.filter(b => monthOf(b)!.getMonth() === i) })).filter(g => g.rows.length).reverse()
  const invState = (b: ProjectRow) => b.status !== 'sent_to_pm' && b.status !== 'accepted' ? '—' : b.invoiced <= 0 ? 'Not invoiced' : (b.pending ?? 0) > 0.005 ? 'Partially invoiced' : 'Fully invoiced'

  const Kpi = ({ label, value, note, cls }: { label: string; value: number; note: string; cls: string }) => (
    <div className={`bg-white border border-border border-l-4 ${cls} rounded-lg px-4 py-3`}>
      <div className="text-[10px] uppercase tracking-wide text-muted">{label}</div>
      <div className="font-serif text-2xl mt-0.5 tabular-nums">{cur} {money(value)}</div>
      <div className="text-xs text-muted mt-0.5">{note}</div>
    </div>
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-sm text-slate-600">Year
          <select value={year} onChange={e => setYear(Number(e.target.value))} className="ml-2 border border-slate-300 rounded-md h-9 px-2 text-sm bg-white">
            {[...new Set([new Date().getFullYear(), ...d.years])].sort((a, b) => b - a).map(y => <option key={y}>{y}</option>)}
          </select>
        </label>
        {currencies.length > 1 && (
          <label className="text-sm text-slate-600">Currency
            <select value={cur} onChange={e => setCur(e.target.value)} className="ml-2 border border-slate-300 rounded-md h-9 px-2 text-sm bg-white">
              {currencies.map(c => <option key={c}>{c}</option>)}
            </select>
          </label>
        )}
        <span className="text-xs text-muted">Amounts are shown per currency; they are never added across currencies.</span>
      </div>

      {!cur ? <div className="bg-white border border-border rounded-xl p-10 text-center text-muted">No estimates yet.</div> : <>
        <div className="grid gap-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))' }}>
          <Kpi label={`Gained (invoiced) · ${d.year}`} value={sum('invoiced')} note={`${sum('invoice_count')} invoice(s)`} cls="border-l-emerald-500" />
          <Kpi label={`Sent to PM · ${d.year}`} value={sum('sent')} note={`${sum('sent_count')} estimate(s) sent`} cls="border-l-teal-600" />
          <Kpi label="Pending to invoice · now" value={now.pending} note="Sent, not invoiced yet" cls="border-l-amber-500" />
          <Kpi label="In draft · now" value={now.draft} note="Not sent to the PM yet" cls="border-l-slate-400" />
        </div>

        <div className="bg-white border border-border rounded-xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="font-serif text-lg m-0">Month by month · {d.year}</h3>
            <div className="flex gap-4 text-xs text-slate-600">
              <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-emerald-500" /> Gained (invoiced)</span>
              <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-teal-200" /> Sent to PM</span>
            </div>
          </div>
          <div className="grid grid-cols-12 gap-2 items-end h-44 border-b border-slate-200">
            {months.map((m, i) => (
              <div key={i} className="h-full flex items-end justify-center gap-0.5"
                title={`${MONTHS[i]}: gained ${cur} ${money(m.invoiced)} · sent ${cur} ${money(m.sent)}`}>
                <div className="w-1/3 max-w-4 rounded-t bg-emerald-500" style={{ height: `${(m.invoiced / max) * 100}%`, minHeight: m.invoiced ? 3 : 0 }} />
                <div className="w-1/3 max-w-4 rounded-t bg-teal-200" style={{ height: `${(m.sent / max) * 100}%`, minHeight: m.sent ? 3 : 0 }} />
              </div>
            ))}
          </div>
          <div className="grid grid-cols-12 gap-2 mt-1.5">
            {MONTHS.map((l, i) => <div key={l} className={`text-center text-[11px] ${i === thisMonth ? 'font-bold text-primary' : 'text-muted'}`}>{l}</div>)}
          </div>

          <table className="w-full mt-5 text-sm">
            <thead><tr className="text-[11px] uppercase text-muted border-b border-slate-200">
              <th className="text-left py-2 font-semibold">Month</th>
              <th className="text-right py-2 font-semibold">Sent to PM</th>
              <th className="text-right py-2 font-semibold">Estimates sent</th>
              <th className="text-right py-2 font-semibold">Gained (invoiced)</th>
              <th className="text-right py-2 font-semibold">Invoices</th>
            </tr></thead>
            <tbody>
              {months.map((m, i) => (
                <tr key={i} className={`border-b border-slate-100 ${i === thisMonth ? 'bg-primary/5' : ''} ${!m.sent && !m.invoiced ? 'text-slate-400' : ''}`}>
                  <td className="py-1.5">{MONTHS[i]} {d.year}{i === thisMonth && <span className="ml-2 text-[10px] text-primary font-semibold">THIS MONTH</span>}</td>
                  <td className="text-right tabular-nums">{money(m.sent)}</td>
                  <td className="text-right tabular-nums">{m.sent_count}</td>
                  <td className="text-right tabular-nums font-semibold text-emerald-700">{money(m.invoiced)}</td>
                  <td className="text-right tabular-nums">{m.invoice_count}</td>
                </tr>
              ))}
              <tr className="font-semibold border-t-2 border-slate-300">
                <td className="py-2">Total {d.year}</td>
                <td className="text-right tabular-nums">{money(sum('sent'))}</td>
                <td className="text-right tabular-nums">{sum('sent_count')}</td>
                <td className="text-right tabular-nums text-emerald-700">{money(sum('invoiced'))}</td>
                <td className="text-right tabular-nums">{sum('invoice_count')}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div className="bg-white border border-border rounded-xl p-5">
          <h3 className="font-serif text-lg m-0 mb-3">Pending to invoice <span className="text-sm text-muted font-sans">({pending.length})</span></h3>
          {!pending.length ? <p className="text-sm text-muted m-0">Nothing pending – every sent estimate is fully invoiced.</p> : (
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] uppercase text-muted border-b border-slate-200">
                <th className="text-left py-2 font-semibold">Book</th><th className="text-left py-2 font-semibold">Estimate</th>
                <th className="text-right py-2 font-semibold">Estimate total</th><th className="text-right py-2 font-semibold">Invoiced</th>
                <th className="text-right py-2 font-semibold">Pending</th><th />
              </tr></thead>
              <tbody>
                {pending.map(b => (
                  <tr key={b.project_id} className="border-b border-slate-100">
                    <td className="py-2"><div className="font-medium">{b.title}</div><div className="text-xs text-muted font-mono">{b.code}</div></td>
                    <td className="font-mono">{b.estimation_no}</td>
                    <td className="text-right tabular-nums">{money(b.total)}</td>
                    <td className="text-right tabular-nums">{money(b.invoiced)}</td>
                    <td className="text-right tabular-nums font-semibold text-amber-700">{money(b.pending)}</td>
                    <td className="text-right"><button type="button" onClick={() => onOpen(b.project_id)} className="text-xs text-primary hover:underline">Open →</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="bg-white border border-border rounded-xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 className="font-serif text-lg m-0">Monthly Project Summary</h3>
              <p className="text-xs text-muted m-0 mt-0.5">{projRows.length} estimate(s) · estimate value, amount invoiced and balance pending for each project</p>
            </div>
            <label className="text-sm text-slate-600">Month
              <select value={projMonth} onChange={e => setProjMonth(Number(e.target.value))} className="ml-2 border border-slate-300 rounded-md h-8 px-2 text-sm bg-white">
                <option value={-1}>All months {d.year}</option>
                {MONTHS.map((m, i) => <option key={m} value={i}>{m} {d.year}</option>)}
              </select>
            </label>
          </div>
          {!projRows.length ? <p className="text-sm text-muted m-0">No estimates in {projMonth === -1 ? d.year : `${MONTHS[projMonth]} ${d.year}`}.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="text-[11px] uppercase text-muted border-b border-slate-200">
                  <th className="text-left py-2 px-3 font-semibold">Project / Book</th>
                  <th className="text-left py-2 px-3 font-semibold">Client</th><th className="text-left py-2 px-3 font-semibold">Estimate</th>
                  <th className="text-left py-2 px-3 font-semibold">Status</th><th className="text-right py-2 px-3 font-semibold whitespace-nowrap">Estimate total</th>
                  <th className="text-right py-2 px-3 font-semibold whitespace-nowrap">Gained (invoiced)</th><th className="text-right py-2 px-3 font-semibold whitespace-nowrap">Pending</th>
                  <th className="text-left py-2 px-3 font-semibold">Invoicing</th><th />
                </tr></thead>
                <tbody>
                  {projGroups.map(g => { const sumG = (f: (b: ProjectRow) => number) => money(g.rows.reduce((a, b) => a + f(b), 0)); return [
                    <tr key={`h${g.i}`} className="bg-slate-50 border-y border-slate-200">
                      <td colSpan={9} className="py-1.5 px-1 text-xs font-semibold uppercase tracking-wide text-slate-700">{MONTHS[g.i]} {d.year} <span className="text-muted font-normal normal-case">· {g.rows.length} estimate(s)</span></td>
                    </tr>,
                    ...g.rows.map(b => (
                    <tr key={b.project_id} className="border-b border-slate-100 hover:bg-slate-50">
                      <td className="py-2.5 px-3 max-w-[340px]">
                        <div className="font-mono font-semibold text-slate-900">{b.code}</div>
                        <div className="text-xs text-muted truncate" title={b.title}>{b.title}</div>
                      </td>
                      <td className="px-3 text-slate-600 whitespace-nowrap">{b.client || '—'}</td>
                      <td className="px-3 font-mono whitespace-nowrap">{b.estimation_no}</td>
                      <td className="px-3"><span className={`text-[11px] px-2 py-0.5 rounded-full border whitespace-nowrap ${STATUS_CLS[b.status] ?? STATUS_CLS.draft}`}>{b.status_label}</span></td>
                      <td className="px-3 text-right tabular-nums">{money(b.total)}</td>
                      <td className="px-3 text-right tabular-nums font-semibold text-emerald-700">{money(b.invoiced)}</td>
                      <td className="px-3 text-right tabular-nums text-amber-700">{b.pending == null ? <span className="text-slate-300">–</span> : money(b.pending)}</td>
                      <td className="px-3 text-xs whitespace-nowrap">{invState(b) === '—' ? <span className="text-slate-300">–</span> : <span className={invState(b) === 'Fully invoiced' ? 'text-emerald-700' : 'text-amber-700'}>{invState(b)}</span>}</td>
                      <td className="px-3 text-right whitespace-nowrap"><button type="button" onClick={() => onOpen(b.project_id)} className="text-xs text-primary hover:underline">Open →</button></td>
                    </tr>
                  )),
                    <tr key={`t${g.i}`} className="text-xs font-semibold text-slate-600">
                      <td className="py-1.5 px-3" colSpan={4}>{MONTHS[g.i]} total</td>
                      <td className="px-3 text-right tabular-nums">{sumG(b => b.total)}</td>
                      <td className="px-3 text-right tabular-nums text-emerald-700">{sumG(b => b.invoiced)}</td>
                      <td className="px-3 text-right tabular-nums text-amber-700">{sumG(b => b.pending ?? 0)}</td>
                      <td colSpan={2} />
                    </tr>,
                  ] })}
                  <tr className="font-semibold border-t-2 border-slate-300">
                    <td className="py-2 px-3" colSpan={4}>Total {projMonth === -1 ? d.year : `${MONTHS[projMonth]} ${d.year}`}</td>
                    <td className="px-3 text-right tabular-nums">{money(projRows.reduce((a, b) => a + b.total, 0))}</td>
                    <td className="px-3 text-right tabular-nums text-emerald-700">{money(projRows.reduce((a, b) => a + b.invoiced, 0))}</td>
                    <td className="px-3 text-right tabular-nums text-amber-700">{money(projRows.reduce((a, b) => a + (b.pending ?? 0), 0))}</td>
                    <td colSpan={2} />
                  </tr>
                </tbody>
              </table>
            </div>
          )}
        </div>
      </>}
    </div>
  )
}
