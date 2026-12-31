import { useCallback, useEffect, useState } from 'react'
import { Calculator, CheckCircle2, FileDown, History, Mail, Send, X } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { Spinner } from '@/components/ui/Spinner'
import { getApiErrorMessage } from '@/api/client'
import { estimationsApi, lastSendMail, openEstimatePdf, type EstimationResponse } from '@/api/estimations'
import { toast } from '@/store/useToastStore'


const STATUS_STYLE: Record<string, string> = {
  draft: 'bg-slate-100 text-slate-600 border-slate-200',
  submitted: 'bg-violet-50 text-violet-700 border-violet-200',
  approved: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  sent_to_pm: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  accepted: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  returned: 'bg-red-50 text-red-700 border-red-200',
}

const money = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const when = (iso?: string | null) => iso ? new Date(iso).toLocaleString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''

const ACTION_LABEL: Record<string, string> = {
  created: 'Created', saved: 'Saved', submitted: 'Submitted for approval', approved: 'Approved',
  returned_to_operator: 'Returned to operator', reopened: 'Reopened', sent_to_pm: 'Sent to PM', revised: 'Revised',
  mail_sent: 'Mail sent', mail_failed: 'Mail failed',
  pm_accepted: 'PM accepted', pm_extras: 'PM asked for extra items', pm_sent_back: 'PM sent it back',
}

interface Props {
  projectId: number | string
  isOpen: boolean
  onClose: () => void
}

/** The project's estimate, from the DB. View only: the PM gets the PDF by mail and can download it here. */
export function EstimateDialog({ projectId, isOpen, onClose }: Props) {
  const [data, setData] = useState<EstimationResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [showHistory, setShowHistory] = useState(false)

  const load = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      setData(await estimationsApi.forProject(projectId))
    } catch (e) {
      setData(null); setError(getApiErrorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [projectId])

  useEffect(() => {
    if (isOpen) { setShowHistory(false); load() }
  }, [isOpen, load])

  const act = async (action: string) => {
    setBusy(true)
    try {
      const res = await estimationsApi.action(projectId, { action })
      setData(res)
      toast.success({ send: 'Sent to the PM – the PDF is being mailed', approve: 'Approved' }[action] || 'Done')
    } catch (e) {
      toast.error(getApiErrorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const e = data?.estimation
  const p = data?.project
  const can = data?.can
  const sent = e?.status === 'sent_to_pm' || e?.status === 'accepted'
  const lastMail = e?.history.find(h => h.action === 'mail_sent' || h.action === 'mail_failed')

  return (
    <Modal isOpen={isOpen} onClose={onClose} size="2xl" title="Book Estimate" zClass="z-50">
      {loading && <div className="py-10 flex justify-center"><Spinner /></div>}

      {!loading && error && (
        <div className="py-10 text-center">
          <Calculator size={32} className="mx-auto text-muted mb-3" />
          <p className="font-medium text-slate-700">No estimate yet</p>
          <p className="text-sm text-muted mt-1">{error}</p>
        </div>
      )}

      {!loading && data && !e && (
        <div className="py-10 text-center">
          <Calculator size={32} className="mx-auto text-muted mb-3" />
          <p className="font-medium text-slate-700">No estimate yet for {p?.code}</p>
          <p className="text-sm text-muted mt-1">Estimation No# will be <b className="font-mono">{data.suggested_no}</b> once the Estimation team creates it.</p>
        </div>
      )}

      {!loading && p && e && (
        <div className="space-y-4 text-sm">
          {/* header */}
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="text-xs text-muted">
                {e.sent_by ? <>Sent by {e.sent_by} · {when(e.sent_at)}</> : <>Created by {e.created_by}</>}
              </div>
              <h3 className="font-serif text-lg font-semibold text-slate-900 leading-snug">{p.title}</h3>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                <span>Project: <b className="font-mono">{p.code}</b></span>
                <span className="text-blue-700 font-semibold">Estimation No#: <b className="font-mono text-slate-900 bg-blue-50 border border-blue-200 rounded px-2 py-0.5">{e.estimation_no}</b></span>
              </div>
              <div className="text-xs text-muted mt-1">
                Customer: {p.client || '—'} · Pages: {p.pages || '—'} · PM: {p.pm_name || '—'}{p.due_date ? ` · Due ${p.due_date}` : ''}
              </div>
            </div>
            <div className="text-right">
              <span className={`inline-block text-xs font-medium px-2 py-0.5 rounded-full border ${STATUS_STYLE[e.status] || STATUS_STYLE.draft}`}>{e.status_label}</span>
              <div className="text-2xl font-bold text-blue-700 mt-1 tabular-nums">{e.currency} {money(e.total)}</div>
            </div>
          </div>

          {sent && (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 text-emerald-800 px-3 py-2 flex items-center gap-2">
              <Mail size={15} className="shrink-0" />
              <span>Sent to <b>{p.pm_name}</b>{e.sent_at ? ` on ${when(e.sent_at)}` : ''}{({ none: ' – no mail was sent (sent without mail).', sending: ' – the estimate PDF is being mailed to them.', sent: ' – the estimate PDF was mailed to them.', failed: ' – the mail could not be sent.' } as Record<string, string>)[lastSendMail(e.history) || 'sent']}
                {lastMail?.action === 'mail_failed' && <b className="text-red-700"> The last mail could not be sent.</b>}</span>
            </div>
          )}

          {/* items */}
          <div className="overflow-x-auto border border-border rounded-md">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th className="text-left px-2 py-2">Sl.No</th><th className="text-left px-2 py-2">Category</th><th className="text-left px-2 py-2">Item</th>
                  <th className="text-left px-2 py-2">Type</th><th className="text-right px-2 py-2">Price</th><th className="text-left px-2 py-2">Unit</th>
                  <th className="text-right px-2 py-2">Quantity</th><th className="text-right px-2 py-2">Total</th><th className="text-left px-2 py-2">Note</th>
                </tr>
              </thead>
              <tbody>
                {e.items.map((it, i) => (
                  <tr key={it.id ?? i} className="border-t border-border">
                    <td className="px-2 py-1.5">{i + 1}</td>
                    <td className="px-2 py-1.5">{it.category}</td>
                    <td className="px-2 py-1.5">{it.item}</td>
                    <td className="px-2 py-1.5">{it.type || '—'}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{money(it.price)}</td>
                    <td className="px-2 py-1.5">{it.unit || ''}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{it.quantity}</td>
                    <td className="px-2 py-1.5 text-right tabular-nums">{money(it.total ?? it.price * it.quantity)}</td>
                    <td className="px-2 py-1.5">{it.note || ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="border-t border-border pt-3 flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-muted m-0">View only. Prices are set by the Estimation team.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={!p.pages} title={p.pages ? undefined : 'Estimated pages is 0 – update the estimated page count first.'} onClick={() => openEstimatePdf(projectId)}
                className="inline-flex items-center gap-1 px-3 py-2 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-sm font-medium disabled:opacity-50">
                <FileDown size={14} /> Download PDF
              </button>
              {can?.approve && <button type="button" disabled={busy} onClick={() => act('approve')} className="inline-flex items-center gap-1 px-3 py-2 rounded-md bg-emerald-600 text-white text-sm font-medium disabled:opacity-50"><CheckCircle2 size={14} /> Approve</button>}
              {can?.send && <button type="button" disabled={busy} onClick={() => act('send')} className="inline-flex items-center gap-1 px-3 py-2 rounded-md bg-primary text-white text-sm font-medium disabled:opacity-50"><Send size={14} /> Send to PM ({p.pm_name})</button>}
            </div>
          </div>

          {/* history */}
          <div className="border-t border-border pt-2">
            <button type="button" onClick={() => setShowHistory(v => !v)} className="inline-flex items-center gap-1 text-xs text-muted hover:text-primary">
              {showHistory ? <X size={12} /> : <History size={12} />} {showHistory ? 'Hide history' : `History (${e.history.length})`}
            </button>
            {showHistory && (
              <ol className="mt-2 border-l-2 border-slate-200 pl-3 space-y-2">
                {e.history.map((h, i) => (
                  <li key={i}>
                    <div className="text-[11px] text-muted">{when(h.at)} · {h.user}</div>
                    <div className="text-xs"><b>{ACTION_LABEL[h.action] || h.action}</b>{h.detail ? ` – ${h.detail}` : ''}</div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      )}
    </Modal>
  )
}
