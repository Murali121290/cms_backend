import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Plus, Save, Trash2 } from 'lucide-react'
import { getApiErrorMessage } from '@/api/client'
import { estimationsApi, type CategorySetting, type CompanyEstimation, type CompanyInvoice } from '@/api/estimations'
import { Modal } from '@/components/ui/Modal'
import { toast } from '@/store/useToastStore'
import { useEstimationSettings } from './useEstimationSettings'

const inp = 'border border-slate-300 rounded px-2 h-8 bg-white text-xs w-full focus:outline-none focus:ring-2 focus:ring-primary/40'
const TABS = [['categories', 'Categories & rates'], ['lists', 'Types & currencies'], ['company_estimation', 'Estimate company'], ['company_invoice', 'Invoice company']] as const

/** Edit everything the estimate / invoice uses: it is stored in estimation_settings, nothing is in code. */
export function EstimationSettingsModal({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) {
  const { data } = useEstimationSettings()
  const qc = useQueryClient()
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('categories')
  const [cats, setCats] = useState<CategorySetting[]>([])
  const [types, setTypes] = useState('')
  const [curs, setCurs] = useState('')
  const [est, setEst] = useState<CompanyEstimation | null>(null)
  const [inv, setInv] = useState<CompanyInvoice | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!data || !isOpen) return
    setCats(data.categories.map(c => ({ ...c })))
    setTypes(data.types.join('\n')); setCurs(data.currencies.join('\n'))
    setEst({ ...data.company_estimation }); setInv({ ...data.company_invoice, pay_by: data.company_invoice.pay_by.map(r => [...r] as [string, string]) })
  }, [data, isOpen])

  const save = async (key: string, value: unknown) => {
    setBusy(true)
    try { await estimationsApi.updateSetting(key, value); await qc.invalidateQueries({ queryKey: ['estimation-settings'] }); toast.success('Saved') }
    catch (e) { toast.error(getApiErrorMessage(e)) } finally { setBusy(false) }
  }
  const lines = (t: string) => t.split('\n').map(x => x.trim()).filter(Boolean)
  const SaveBtn = ({ onClick }: { onClick: () => void }) => (
    <div className="flex justify-end mt-3"><button type="button" disabled={busy} onClick={onClick} className="inline-flex items-center gap-1 text-sm rounded-md px-3 py-2 bg-primary text-white disabled:opacity-50"><Save size={14} /> Save</button></div>
  )

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Estimation settings" size="2xl">
      <div className="flex border-b border-border mb-4">
        {TABS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setTab(k)} className={`px-3 py-2 text-xs font-semibold border-b-2 -mb-px ${tab === k ? 'border-primary text-primary' : 'border-transparent text-slate-500'}`}>{l}</button>
        ))}
      </div>

      {tab === 'categories' && (
        <div className="text-xs">
          <p className="text-muted mb-2">Picking a category in an estimate fills in this item, price and unit. "Per page" takes the book's page count as quantity.</p>
          <table className="w-full">
            <thead className="bg-slate-50 text-slate-600"><tr><th className="text-left px-1 py-1">Category</th><th className="text-left px-1 py-1">Default item</th><th className="text-right px-1 py-1 w-24">Price</th><th className="text-left px-1 py-1 w-24">Unit</th><th className="px-1 py-1 w-16">Per page</th><th className="w-8" /></tr></thead>
            <tbody>
              {cats.map((c, i) => {
                const set = (p: Partial<CategorySetting>) => setCats(cs => cs.map((x, j) => j === i ? { ...x, ...p } : x))
                return (
                  <tr key={i} className="border-t border-border">
                    <td className="px-1 py-1"><input className={inp} value={c.name} onChange={e => set({ name: e.target.value })} /></td>
                    <td className="px-1 py-1"><input className={inp} value={c.item} onChange={e => set({ item: e.target.value })} /></td>
                    <td className="px-1 py-1"><input type="number" min={0} step="0.01" className={inp + ' text-right'} value={c.price} onChange={e => set({ price: Number(e.target.value) })} /></td>
                    <td className="px-1 py-1"><input className={inp} value={c.unit} onChange={e => set({ unit: e.target.value })} /></td>
                    <td className="px-1 py-1 text-center"><input type="checkbox" checked={c.per_page} onChange={e => set({ per_page: e.target.checked })} /></td>
                    <td className="px-1"><button type="button" aria-label="Remove category" onClick={() => setCats(cs => cs.filter((_, j) => j !== i))} className="p-1 text-red-600 hover:bg-red-50 rounded"><Trash2 size={13} /></button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <button type="button" onClick={() => setCats(cs => [...cs, { name: '', item: '', price: 0, unit: '', per_page: false }])} className="mt-2 inline-flex items-center gap-1 border border-slate-300 rounded-md px-3 py-1.5"><Plus size={13} /> Add category</button>
          <SaveBtn onClick={() => save('categories', cats.filter(c => c.name.trim()))} />
        </div>
      )}

      {tab === 'lists' && (
        <div className="grid grid-cols-2 gap-4 text-xs">
          <label className="flex flex-col gap-1 font-semibold">Types (one per line)<textarea className="border border-slate-300 rounded p-2 h-40 font-normal" value={types} onChange={e => setTypes(e.target.value)} /></label>
          <label className="flex flex-col gap-1 font-semibold">Currencies (one per line)<textarea className="border border-slate-300 rounded p-2 h-40 font-normal" value={curs} onChange={e => setCurs(e.target.value)} /></label>
          <div className="col-span-2"><SaveBtn onClick={async () => { await save('types', lines(types)); await save('currencies', lines(curs)) }} /></div>
        </div>
      )}

      {tab === 'company_estimation' && est && (
        <div className="grid grid-cols-[150px_1fr] gap-2 items-center text-xs">
          <b>Company name</b><input className={inp} value={est.name} onChange={e => setEst({ ...est, name: e.target.value })} />
          <b className="self-start pt-1">Address (lines)</b><textarea className="border border-slate-300 rounded p-2 h-20" value={est.address.join('\n')} onChange={e => setEst({ ...est, address: e.target.value.split('\n') })} />
          <b>Logo URL</b><input className={inp} value={est.logo_url} onChange={e => setEst({ ...est, logo_url: e.target.value })} placeholder="/logo.png" />
          <span /><SaveBtn onClick={() => save('company_estimation', { ...est, address: est.address.map(x => x.trim()).filter(Boolean) })} />
        </div>
      )}

      {tab === 'company_invoice' && inv && (
        <div className="grid grid-cols-[150px_1fr] gap-2 items-center text-xs">
          <b>Company name</b><input className={inp} value={inv.name} onChange={e => setInv({ ...inv, name: e.target.value })} />
          <b>"Signed for" line</b><input className={inp} value={inv.sign_for} onChange={e => setInv({ ...inv, sign_for: e.target.value })} />
          <b>Signatory</b><input className={inp} value={inv.signatory} onChange={e => setInv({ ...inv, signatory: e.target.value })} />
          <b>Signatory title</b><input className={inp} value={inv.signatory_title} onChange={e => setInv({ ...inv, signatory_title: e.target.value })} />
          <b>Logo URL</b><input className={inp} value={inv.logo_url} onChange={e => setInv({ ...inv, logo_url: e.target.value })} placeholder="/logo.png" />
          <b>Signature image URL</b><input className={inp} value={inv.signature_url} onChange={e => setInv({ ...inv, signature_url: e.target.value })} placeholder="/invoice-signature.png (optional)" />
          <b>Payment heading</b><input className={inp} value={inv.pay_by_title} onChange={e => setInv({ ...inv, pay_by_title: e.target.value })} />
          <b className="self-start pt-1">Payment details</b>
          <div className="space-y-1">
            {inv.pay_by.map(([k, v], i) => (
              <div key={i} className="flex gap-1">
                <input className={inp + ' w-48'} value={k} placeholder="Label" onChange={e => setInv({ ...inv, pay_by: inv.pay_by.map((r, j) => j === i ? [e.target.value, r[1]] : r) })} />
                <input className={inp} value={v} placeholder="Value" onChange={e => setInv({ ...inv, pay_by: inv.pay_by.map((r, j) => j === i ? [r[0], e.target.value] : r) })} />
                <button type="button" aria-label="Remove line" onClick={() => setInv({ ...inv, pay_by: inv.pay_by.filter((_, j) => j !== i) })} className="p-1 text-red-600 hover:bg-red-50 rounded"><Trash2 size={13} /></button>
              </div>
            ))}
            <button type="button" onClick={() => setInv({ ...inv, pay_by: [...inv.pay_by, ['', '']] })} className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-3 py-1"><Plus size={13} /> Add line</button>
          </div>
          <span /><SaveBtn onClick={() => save('company_invoice', { ...inv, pay_by: inv.pay_by.filter(([k, v]) => k.trim() || v.trim()) })} />
        </div>
      )}
    </Modal>
  )
}
