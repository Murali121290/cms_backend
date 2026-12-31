import api from './client'

export interface EstimationItem {
  id?: number
  line_item_no?: string | null
  category: string
  item: string
  type?: string | null
  price: number
  unit?: string | null
  quantity: number
  total?: number
  note?: string | null
  added_by_pm?: boolean
}

export interface Estimation {
  id: number
  estimation_no: string
  revision: number
  currency: string
  display_date?: string | null
  status: 'draft' | 'submitted' | 'approved' | 'sent_to_pm' | 'accepted' | 'returned'
  status_label: string
  via_operator: boolean
  total: number
  created_by?: string | null
  approved_by?: string | null
  sent_by?: string | null
  sent_at?: string | null
  pm_name?: string | null
  pm_response?: 'accepted' | 'sent_back' | 'extras' | null
  pm_comment?: string | null
  pm_responded_at?: string | null
  items: EstimationItem[]
  history: { at: string | null; user: string | null; action: string; detail: string | null }[]
}

export interface EstimationProject {
  id: number
  code: string
  title: string
  author?: string | null
  isbn?: string | null
  client?: string | null
  pm?: string | null
  pm_name?: string | null
  due_date?: string | null
  pages: number
  actual_pages?: number
  chapters: number
  status?: string | null
  customer_no?: string | null
  attention?: string | null
  copyright?: number | string | null
  edition?: string | null
  po?: string | null
  vendor_no?: string | null
  bill_to?: string[]
}

export interface EstimationCan {
  team: boolean
  manager: boolean
  pm: boolean
  edit: boolean
  submit: boolean
  send: boolean
  approve: boolean
  return_to_operator: boolean
  reopen: boolean
  revise: boolean
}

export interface EstimationResponse {
  project: EstimationProject
  estimation: Estimation | null
  suggested_no?: string | null
  can: EstimationCan
}

export interface ExtraItem {
  category: string
  item: string
  unit?: string
  quantity: number
  note?: string
}

export interface CategorySetting { name: string; item: string; price: number; unit: string; per_page: boolean }
export interface CompanyEstimation { name: string; address: string[]; logo_url: string }
export interface CompanyInvoice { name: string; sign_for: string; signatory: string; signatory_title: string; pay_by_title: string; pay_by: [string, string][]; logo_url: string; signature_url: string }
export interface EstimationSettings {
  categories: CategorySetting[]
  types: string[]
  currencies: string[]
  company_estimation: CompanyEstimation
  company_invoice: CompanyInvoice
}

/** What happened to the PM mail of the latest send: none (Send without mail), sending, sent, failed. */
export function lastSendMail(history: Estimation['history'] | undefined): 'none' | 'sending' | 'sent' | 'failed' | null {
  const h = history || []
  let i = -1
  h.forEach((x, n) => { if (x.action === 'sent_to_pm') i = n })
  if (i < 0) return null
  if ((h[i].detail || '').includes('without mail')) return 'none'
  const after = h.slice(i + 1).find(x => x.action === 'mail_sent' || x.action === 'mail_failed')
  return after ? (after.action === 'mail_sent' ? 'sent' : 'failed') : 'sending'
}

export const estimationsApi = {
  meta: () => api.get<EstimationSettings & { team: boolean; manager: boolean }>('/estimations/meta').then(r => r.data),
  updateSetting: (key: string, value: unknown) => api.put<EstimationSettings>(`/estimations/settings/${key}`, value).then(r => r.data),
  forProject: (projectId: number | string) => api.get<EstimationResponse>(`/estimations/project/${projectId}`).then(r => r.data),
  save: (projectId: number | string, body: { currency: string; display_date?: string | null; items: EstimationItem[] }) =>
    api.put<EstimationResponse>(`/estimations/project/${projectId}`, body).then(r => r.data),
  action: (projectId: number | string, body: { action: string; comment?: string; no_mail?: boolean; extras?: ExtraItem[] }) =>
    api.post<EstimationResponse>(`/estimations/project/${projectId}/action`, body).then(r => r.data),
}

export interface BillingNote { id: number; user: string | null; username: string | null; date: string | null; note: string; chargeable: boolean }
export interface BillingLine { id: number; category: string; item: string; type?: string | null; price: number; unit?: string | null; quantity: number; note?: string | null; actual_quantity: number | null; per_page?: boolean }
export interface InvoiceLine { line_item_no?: string | null; category: string; item: string; type?: string | null; price: number; unit?: string | null; quantity: number; total?: number; est_total?: number | null; note?: string | null }
export interface Invoice { id: number; invoice_no: string; invoice_date: string; currency: string; total: number; kind: 'F' | 'P'; terms?: string | null; created_by?: string | null; items: InvoiceLine[] }
export interface BillingResponse {
  project: EstimationProject
  estimation_no: string
  currency: string
  est_total: number
  actual_pages?: number
  ms_pages?: number
  invoiced_total: number
  remaining: number
  invoice_status: string
  can_invoice: boolean
  notes: BillingNote[]
  lines: BillingLine[]
  invoices: Invoice[]
}

export const billingApi = {
  get: (pid: number) => api.get<BillingResponse>(`/estimations/project/${pid}/billing`).then(r => r.data),
  addNote: (pid: number, note: string, chargeable: boolean) => api.post<BillingResponse>(`/estimations/project/${pid}/notes`, { note, chargeable }).then(r => r.data),
  updateNotes: (pid: number, notes: { id: number; note: string; chargeable: boolean }[]) => api.put<BillingResponse>(`/estimations/project/${pid}/notes`, { notes }).then(r => r.data),
  deleteNotes: (pid: number, ids: number[]) => api.delete<BillingResponse>(`/estimations/project/${pid}/notes`, { params: { ids: ids.join(',') } }).then(r => r.data),
  saveActuals: (pid: number, lines: { id: number; actual_quantity: number | null }[]) => api.put<BillingResponse>(`/estimations/project/${pid}/actuals`, { lines }).then(r => r.data),
  createInvoice: (pid: number, body: { invoice_date: string; currency: string; terms?: string; items: InvoiceLine[] }) => api.post<BillingResponse>(`/estimations/project/${pid}/invoices`, body).then(r => r.data),
  deleteInvoice: (pid: number, id: number) => api.delete<BillingResponse>(`/estimations/project/${pid}/invoices/${id}`).then(r => r.data),
}

/** Opens the estimate PDF (built on the server – the same file the PM gets by mail) in a new tab. */
export const openEstimatePdf = (projectId: number | string) =>
  window.open(`/api/v2/estimations/project/${projectId}/pdf?t=${Date.now()}`, '_blank')

/** Billing Notes / Invoice PDFs, built on the server in the same layout as the estimate. */
export const openBillingNotesPdf = (projectId: number | string) =>
  window.open(`/api/v2/estimations/project/${projectId}/billing/pdf?t=${Date.now()}`, '_blank')
export const openInvoicePdf = (projectId: number | string, invoiceId: number) =>
  window.open(`/api/v2/estimations/project/${projectId}/invoices/${invoiceId}/pdf?t=${Date.now()}`, '_blank')
