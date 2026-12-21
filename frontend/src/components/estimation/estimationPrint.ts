/**
 * Printable Estimation / Billing Notes / Invoice pages, laid out like Pathfinder's PDFs.
 * They open in a new tab and call print(): choose "Save as PDF".

 * Company names, addresses, bank details, signatory, logo and signature come from the estimation_settings table.
 */
import type { BillingResponse, Estimation, EstimationProject, EstimationSettings, Invoice } from '@/api/estimations'
import { toast } from '@/store/useToastStore'


const esc = (v: unknown) => String(v ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!))
const num = (v: number) => v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const qty = (v: number | null | undefined) => v == null ? '' : (Number.isInteger(v) ? String(v) : num(v))
const amt = (cur: string, v: number | null | undefined) => v == null ? '' : `<span class="cur">${esc(cur)}</span><span>${num(v)}</span>`
const jobNo = (code: string) => (code.match(/(\d+)(?!.*\d)/)?.[1]) ?? code

const CSS = `
  @page { size: A4; margin: 14mm 14mm 16mm }
  * { box-sizing: border-box }
  body { font-family: Arial, Helvetica, sans-serif; color: #000; font-size: 11px; margin: 0 }
  .page { page-break-after: always; min-height: 262mm; position: relative }
  .page:last-child { page-break-after: auto }
  .topbar { height: 3px; background: linear-gradient(90deg, #e11d48, #6366f1); margin-bottom: 26px }
  .docno { text-align: right; font-size: 15px; font-weight: bold; margin: 8px 30px 18px 0 }
  .row { display: flex; justify-content: space-between; align-items: flex-start }
  .logo { width: 250px; margin: 14px 0 0 30px }
  .kv { display: grid; grid-template-columns: auto auto; column-gap: 8px; row-gap: 11px; margin-right: 40px }
  .kv b { text-align: right }
  .addr { margin: 4px 0 0 110px; line-height: 1.25 }
  .bill { display: grid; grid-template-columns: 110px 1fr; column-gap: 6px; row-gap: 4px; margin: 26px 0 0 40px }
  .bill b { text-align: right }
  hr { border: 0; border-top: 1.5px solid #000; margin: 18px 30px }
  table.grid { border-collapse: collapse; width: 100% }
  table.grid th, table.grid td { border: 1px solid #000; padding: 2px 4px }
  table.grid th { font-weight: bold; text-align: center; font-size: 10px; line-height: 1.05 }
  .c { text-align: center } .r { text-align: right }
  .cur { float: left; margin-right: 4px } td .cur + span { float: right }
  .cat { color: #1d4ed8; font-weight: bold; text-decoration: underline }
  .notes { font-size: 9px; font-weight: bold; margin-left: 10px }
  .summary { width: 430px; margin: 30px auto 0 }
  .payby { position: absolute; left: 0; bottom: 70px; line-height: 1.6 }
  .payby u { font-weight: bold }
  .signfor { position: absolute; right: 0; bottom: 20px; font-weight: bold; font-size: 11.5px }
  .sign { text-align: right; padding: 0 40px; margin-top: 10px }
  .sign img { height: 46px; display: block; margin: 4px 0 4px auto }
  .head2 { display: flex; justify-content: space-between; margin: 10px 0 14px }
  .head2 h2 { margin: 0 0 4px; font-size: 15px }
  .small { display: grid; grid-template-columns: auto 1fr; column-gap: 6px; font-size: 10px; row-gap: 2px }
  .small b { text-align: right }
  h1.bn { font-size: 17px; margin: 22px 0 24px }
  .grey { background: #bdbdbd; padding: 4px 6px; display: grid; grid-template-columns: 160px 1fr; row-gap: 2px; font-size: 12px }
  .grey2 { background: #bdbdbd; padding: 4px 6px; display: grid; grid-template-columns: 60px 1fr 100px 1fr; row-gap: 2px; font-size: 12px }
  h2.sec { font-size: 16px; margin: 26px 0 12px 8px }
  table.plain { width: 100%; border-collapse: collapse; font-size: 12px }
  table.plain th { text-align: left; border-bottom: 1.5px solid #000; padding: 2px 4px }
  table.plain td { padding: 6px 4px }
  table.boxed td { border: 1px solid #000 }
`

function open(title: string, pages: string[]) {
  const w = window.open('', '_blank')
  if (!w) { toast.error('Allow pop-ups to generate the PDF.'); return }
  const base = window.location.origin
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>${esc(title)}</title><base href="${base}/"><style>${CSS}</style></head>
    <body>${pages.map(p => `<div class="page">${p}</div>`).join('')}
    <script>
      document.querySelectorAll('img[data-optional]').forEach(i => i.onerror = () => i.remove());
      window.onload = () => setTimeout(() => window.print(), 300);
    </script></body></html>`)
  w.document.close()
}

function coverHead(docLabel: string, docNo: string, kv: [string, string][], company: { address?: string[]; logo_url?: string }) {
  return `
    <div class="topbar"></div>
    <div class="docno">${esc(docLabel)}: ${esc(docNo)}</div>
    <div class="row">
      <div>
        ${company.logo_url ? `<img class="logo" src="${esc(company.logo_url)}" alt="">` : ''}
        ${company.address ? `<div class="addr">${company.address.map(esc).join('<br>')}</div>` : ''}
      </div>
      <div class="kv">${kv.map(([k, v]) => `<b>${esc(k)}:</b><span>${esc(v)}</span>`).join('')}</div>
    </div>`
}

function billTo(p: EstimationProject) {
  const lines = p.bill_to?.length ? p.bill_to : [p.client || '']
  return `
    <div class="bill">
      <b>Bill To:</b><span>${lines.map(esc).join('<br>')}</span>
      <b>Attention:</b><span>${esc(p.attention)}</span>
      <b>Author:</b><span>${esc(p.author)}</span>
      <b>Title:</b><span>${esc(p.title)}</span>
      <b>Copyright:</b><span>${esc(p.copyright)}</span>
      <b>ISBN - 10 / 13:</b><span>/ ${esc(p.isbn)}</span>
    </div>`
}

function detailHead(company: string, docLabel: string, docNo: string, p: EstimationProject) {
  return `
    <div class="head2">
      <div><h2>${esc(company)}</h2><div class="small"><b>Author:</b><span>${esc(p.author)}</span><b>Title:</b><span>${esc(p.title)}</span></div></div>
      <div><h2>${esc(docLabel)}: ${esc(docNo)}</h2><div class="small"><b>S4Carlisle Job #:</b><span>${esc(p.code)}</span><b>Copyright:</b><span>${esc(p.copyright)}</span><b>ISBN - 10 / 13:</b><span>/ ${esc(p.isbn)}</span></div></div>
    </div>`
}

/** Groups consecutive lines by category, as Pathfinder prints them (blue underlined heading per category). */
function grouped<T extends { category: string }>(rows: T[], render: (r: T, firstOfCat: boolean) => string) {
  let last = ''
  return rows.map(r => { const first = r.category !== last; last = r.category; return render(r, first) }).join('')
}

// ── 5 & 6: Estimation ──────────────────────────────────────────────────────────────────────────────────────────
export function printEstimation(p: EstimationProject, e: Estimation, cfg: EstimationSettings) {
  const co = cfg.company_estimation
  const cur = e.currency
  const cover = coverHead('Estimation Number', e.estimation_no, [
    ['Date Of Estimation', e.display_date || ''], ['Customer #', p.customer_no || ''], ['Vendor #', p.vendor_no || ''],
    ['Customer P.O.', p.po || ''], ['S4Carlisle Job #', p.code], ['Type', 'Estimation'],
  ], co) + billTo(p) + `<hr>
    <h2 class="sec" style="margin-left:40px">Estimation Summary</h2>
    <table class="grid" style="width:200px;margin-left:40px"><tr><th>Estimate</th></tr><tr><td class="c">${esc(cur)} ${num(e.total)}</td></tr></table>`

  const detail = detailHead(co.name, 'Estimation Number', e.estimation_no, p) + `
    <table class="grid">
      <tr><th style="width:55px">Estimate Qty</th><th style="width:55px">Invoice Qty</th><th>Description</th><th style="width:85px">Unit Price</th><th style="width:85px">Estimate</th><th style="width:80px">Actual</th><th style="width:80px">Previously Invoiced</th><th style="width:80px">Invoice Total</th></tr>
      ${grouped(e.items, (r, first) => `
        <tr><td class="c" style="vertical-align:bottom">${qty(r.quantity)}</td><td></td>
          <td>${first ? `<div class="cat">${esc(r.category)}</div>` : ''}<div style="margin-left:24px">${esc(r.item)}</div>${r.note ? `<div class="notes">Notes: ${esc(r.note)}</div>` : ''}</td>
          <td style="vertical-align:bottom">${amt(cur, r.price)}</td><td style="vertical-align:bottom">${amt(cur, r.price * r.quantity)}</td><td></td><td></td><td></td></tr>`)}
      <tr><td colspan="3" style="border:0"></td><td class="r"><b>Sub-Total</b></td><td><b>${esc(cur)} ${num(e.total)}</b></td><td colspan="3" style="border:0"></td></tr>
    </table>`
  open(`Estimation ${e.estimation_no}`, [cover, detail])
}

// ── 3 & 4: Billing Notes ──────────────────────────────────────────────────────────────────────────────────────
export function printBillingNotes(d: BillingResponse) {
  const p = d.project
  const job = jobNo(p.code)
  const notesTable = (rows: typeof d.notes, boxed: boolean) => `
    <table class="plain ${boxed ? 'boxed' : ''}">
      <tr><th style="width:110px">Date Added</th><th style="width:150px">Employee Name</th><th>Added Billing Notes</th></tr>
      ${rows.length ? rows.map(n => `<tr><td>${esc(n.date)}</td><td>${esc(n.username || n.user)}</td><td>${esc(n.note)}</td></tr>`).join('') : '<tr><td colspan="3" style="color:#666">—</td></tr>'}
    </table>`
  const page1 = `
    <h1 class="bn">Billing Notes</h1>
    <div class="grey"><b>Job #:</b><span>${esc(job)}</span><b>Author:</b><span>${esc(p.author)}</span><b>Title:</b><span>${esc(p.title)}</span><b>ISBN -10/13:</b><span>&nbsp;/ ${esc(p.isbn)}</span></div>
    <h2 class="sec">Chargeable</h2>${notesTable(d.notes.filter(n => n.chargeable), true)}
    <h2 class="sec">NonChargeable</h2>${notesTable(d.notes.filter(n => !n.chargeable), false)}`
  const page2 = `
    <h1 class="bn">Billing Notes</h1>
    <div class="grey2"><b>Job #:</b><span>${esc(job)}</span><b>Author:</b><span>${esc(p.author)}</span><b>Title:</b><span>${esc(p.title)}</span><b>ISBN -10/13:</b><span>&nbsp;/ ${esc(p.isbn)}</span></div>
    <h2 class="sec">Estimate</h2>
    <table class="grid" style="font-size:12px">
      <tr><th style="width:40px">S.No</th><th>Category</th><th>Estimate Line Items</th><th style="width:110px">Quantity</th><th style="width:110px">Actual Quantity</th></tr>
      ${d.lines.map((l, i) => `<tr><td class="c">${i + 1}</td><td>${esc(l.category)}</td><td>${esc(l.item)}</td><td class="r">${qty(l.quantity)}</td><td class="r">${qty(l.actual_quantity)}</td></tr>`).join('')}
    </table>`
  open(`Billing Notes ${p.code}`, [page1, page2])
}

// ── 1 & 2: Invoice ───────────────────────────────────────────────────────────────────────────────────────────
export function printInvoice(d: BillingResponse, v: Invoice, cfg: EstimationSettings) {
  const co = cfg.company_invoice
  const p = d.project
  const cur = v.currency
  const earlier = d.invoices.filter(x => x.id < v.id)
  const prevTotal = earlier.reduce((a, x) => a + x.total, 0)
  const prevFor = (cat: string, item: string) => {
    const s = earlier.flatMap(x => x.items).filter(x => x.category === cat && x.item === item).reduce((a, x) => a + x.price * x.quantity, 0)
    return s || null
  }
  const actualFor = (cat: string, item: string) => d.lines.find(l => l.category === cat && l.item === item)
  const estTotal = v.items.reduce((a, x) => a + (x.est_total ?? 0), 0)
  const actualTotal = v.items.reduce((a, x) => a + x.price * x.quantity, 0)

  const cover = coverHead('Invoice Number', v.invoice_no, [
    ['Date of Invoice', v.invoice_date], ['Customer #', p.customer_no || ''], ['Vendor #', p.vendor_no || ''],
    ['Customer P.O.', p.po || ''], ['S4Carlisle Job #', p.code], ['Type of Invoice', v.kind === 'F' ? 'Final' : 'Partial'],
  ], { logo_url: co.logo_url }) + billTo(p) + `<hr>
    <table class="grid summary">
      <tr><th>Estimate</th><th>Actual</th><th>Previously Invoiced</th><th>Due This Invoice</th></tr>
      <tr><td class="c"><b>${esc(cur)} ${num(d.est_total)}</b></td><td class="c"><b>${esc(cur)} ${num(actualTotal + prevTotal)}</b></td>
        <td class="c"><b>${prevTotal ? `${esc(cur)} ${num(prevTotal)}` : ''}</b></td><td class="c"><b>${esc(cur)} ${num(v.total)}</b></td></tr>
    </table>
    ${v.terms ? `<p style="margin:24px 40px"><b>Terms:</b> ${esc(v.terms)}</p>` : ''}
    ${co.pay_by?.length ? `<div class="payby"><u>${esc(co.pay_by_title)}</u><br>${co.pay_by.map(([k, val]) => `<b>${esc(k)} :</b>${esc(val)}`).join('<br>')}</div>` : ''}
    <div class="signfor">${esc(co.sign_for)}</div>`

  const detail = `
    <div class="sign"><b>${esc(co.sign_for)}</b>
      ${co.signature_url ? `<img data-optional src="${esc(co.signature_url)}" alt="">` : ''}
      <div style="font-weight:bold;font-size:12px">${esc(co.signatory)}</div><div>${esc(co.signatory_title)}</div></div>
    <div style="height:60px"></div>
    ${detailHead(co.name, 'Invoice Number', v.invoice_no, p)}
    <table class="grid">
      <tr><th style="width:50px">Estimate Qty</th><th style="width:50px">Invoice Qty</th><th>Description</th><th style="width:82px">Unit Price</th><th style="width:82px">Estimate</th><th style="width:82px">Actual</th><th style="width:72px">Previously Invoiced</th><th style="width:82px">Invoice Total</th></tr>
      ${grouped(v.items, (x, first) => {
        const line = actualFor(x.category, x.item)
        const estQty = line?.quantity ?? (x.est_total != null && x.price ? x.est_total / x.price : null)
        return `<tr><td class="c" style="vertical-align:bottom">${qty(estQty)}</td><td class="c" style="vertical-align:bottom">${qty(x.quantity)}</td>
          <td>${first ? `<div class="cat">${esc(x.category)}</div>` : ''}<div style="margin-left:4px">${esc(x.item)}</div>${x.note ? `<div class="notes">Notes:&nbsp; ${esc(x.note)}</div>` : ''}</td>
          <td style="vertical-align:bottom">${amt(cur, x.price)}</td><td style="vertical-align:bottom">${amt(cur, x.est_total)}</td>
          <td style="vertical-align:bottom">${amt(cur, x.price * x.quantity)}</td><td style="vertical-align:bottom">${amt(cur, prevFor(x.category, x.item))}</td>
          <td style="vertical-align:bottom">${amt(cur, x.price * x.quantity)}</td></tr>`
      })}
      <tr><td colspan="4" style="border:0"></td><td class="r"><b>${esc(cur)} ${num(estTotal)}</b></td><td class="r"><b>${esc(cur)} ${num(actualTotal)}</b></td>
        <td class="r"><b>${prevTotal ? `${esc(cur)} ${num(prevTotal)}` : ''}</b></td><td class="r"><b>${esc(cur)} ${num(v.total)}</b></td></tr>
    </table>`
  open(`Invoice ${v.invoice_no}`, [cover, detail])
}
