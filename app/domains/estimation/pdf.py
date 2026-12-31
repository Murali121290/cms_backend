"""Estimate PDF on the server (same Pathfinder layout as the browser's "Generate PDF" in estimationPrint.ts),
so it can be attached to the mail sent to the PM. HTML → PDF with headless Chromium."""
import base64
from pathlib import Path
import html
import logging
import os
import re
import subprocess
import tempfile
import urllib.request

logger = logging.getLogger(__name__)

CSS = """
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
  td.amt { white-space: nowrap } td.desc { text-align: left }
  .cat { color: #1d4ed8; font-weight: bold; text-decoration: underline }
  .notes { font-size: 9px; font-weight: bold; margin-left: 10px }
  .head2 { display: flex; justify-content: space-between; margin: 10px 0 14px }
  .head2 h2 { margin: 0 0 4px; font-size: 15px }
  .small { display: grid; grid-template-columns: auto 1fr; column-gap: 6px; font-size: 10px; row-gap: 2px }
  .small b { text-align: right }
  h2.sec { font-size: 16px; margin: 26px 0 12px 8px }
"""


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""))


def _num(v) -> str:
    return f"{float(v or 0):,.2f}"


def _qty(v) -> str:
    if v is None:
        return ""
    f = float(v)
    return str(int(f)) if f.is_integer() else _num(f)


def _amt(cur, v) -> str:
    return f'<span class="cur">{_e(cur)}</span><span>{_num(v)}</span>'


def _logo_src(url: str, app_url: str) -> str:
    """The logo as a data: URI (Chromium runs offline here); '' if it can't be fetched."""
    if not url:
        return ""
    if url.startswith("data:"):
        return url
    full = url if re.match(r"^https?://", url) else app_url.rstrip("/") + "/" + url.lstrip("/")
    try:
        with urllib.request.urlopen(full, timeout=4) as r:
            kind = r.headers.get_content_type() or "image/png"
            return f"data:{kind};base64,{base64.b64encode(r.read()).decode()}"
    except Exception:
        logger.warning("Estimate PDF: logo %s could not be loaded", full)
        return ""


def estimate_html(project: dict, est: dict, company: dict, app_url: str) -> str:
    p, e, co, cur = project, est, company or {}, est["currency"]
    logo = _logo_src(co.get("logo_url") or "", app_url)
    kv = [("Date Of Estimation", e.get("display_date") or ""), ("Customer #", p.get("customer_no") or ""),
          ("Vendor #", p.get("vendor_no") or ""), ("Customer P.O.", p.get("po") or ""),
          ("S4Carlisle Job #", p["code"]), ("Type", "Estimation")]
    bill_lines = p.get("bill_to") or [p.get("client") or ""]
    cover = f"""
    <div class="topbar"></div>
    <div class="docno">Estimation Number: {_e(e['estimation_no'])}</div>
    <div class="row">
      <div>{f'<img class="logo" src="{logo}">' if logo else ''}
        {('<div class="addr">' + '<br>'.join(_e(a) for a in co.get('address') or []) + '</div>') if co.get('address') else ''}</div>
      <div class="kv">{''.join(f'<b>{_e(k)}:</b><span>{_e(v)}</span>' for k, v in kv)}</div>
    </div>
    <div class="bill">
      <b>Bill To:</b><span>{'<br>'.join(_e(x) for x in bill_lines)}</span>
      <b>Attention:</b><span>{_e(p.get('attention'))}</span>
      <b>Author:</b><span>{_e(p.get('author'))}</span>
      <b>Title:</b><span>{_e(p.get('title'))}</span>
      <b>Copyright:</b><span>{_e(p.get('copyright'))}</span>
      <b>ISBN - 10 / 13:</b><span>/ {_e(p.get('isbn'))}</span>
    </div><hr>
    <h2 class="sec" style="margin-left:40px">Estimation Summary</h2>
    <table class="grid" style="width:200px;margin-left:40px"><tr><th>Estimate</th></tr><tr><td class="c">{_e(cur)} {_num(e['total'])}</td></tr></table>"""

    rows, last = [], None
    for r in e.get("items") or []:
        first = r["category"] != last
        last = r["category"]
        rows.append(f"""<tr><td class="c" style="vertical-align:bottom">{_qty(r['quantity'])}</td><td></td>
          <td class="desc">{f'<div class="cat">{_e(r["category"])}</div>' if first else ''}<div style="margin-left:24px">{_e(r['item'])}</div>{f'<div class="notes">Notes: {_e(r["note"])}</div>' if r.get('note') else ''}</td>
          <td class="amt" style="vertical-align:bottom">{_amt(cur, r['price'])}</td><td class="amt" style="vertical-align:bottom">{_amt(cur, float(r['price']) * float(r['quantity']))}</td><td></td><td></td><td></td></tr>""")
    detail = f"""
    <div class="head2">
      <div><h2>{_e(co.get('name'))}</h2><div class="small"><b>Author:</b><span>{_e(p.get('author'))}</span><b>Title:</b><span>{_e(p.get('title'))}</span></div></div>
      <div><h2>Estimation Number: {_e(e['estimation_no'])}</h2><div class="small"><b>S4Carlisle Job #:</b><span>{_e(p['code'])}</span><b>Copyright:</b><span>{_e(p.get('copyright'))}</span><b>ISBN - 10 / 13:</b><span>/ {_e(p.get('isbn'))}</span></div></div>
    </div>
    <table class="grid">
      <tr><th style="width:55px">Estimate Qty</th><th style="width:55px">Invoice Qty</th><th>Description</th><th style="width:90px">Unit Price</th><th style="width:100px">Estimate</th><th style="width:80px">Actual</th><th style="width:80px">Previously Invoiced</th><th style="width:80px">Invoice Total</th></tr>
      {''.join(rows)}
      <tr><td colspan="3" style="border:0"></td><td class="r"><b>Sub-Total</b></td><td class="amt"><b>{_e(cur)} {_num(e['total'])}</b></td><td colspan="3" style="border:0"></td></tr>
    </table>"""
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>Estimation {_e(e["estimation_no"])}</title>'
            f'<style>{CSS}</style></head><body><div class="page">{cover}</div><div class="page">{detail}</div></body></html>')


def html_to_pdf(doc: str) -> bytes:
    """Render HTML to PDF bytes with headless Chromium (installed in the backend image)."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = os.path.join(tmp, "doc.html"), os.path.join(tmp, "doc.pdf")
        doc = html_with_title_font(doc)
        with open(src, "w", encoding="utf-8") as f:
            f.write(doc)
        subprocess.run(["chromium", "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                        f"--user-data-dir={tmp}/profile", f"--print-to-pdf={out}", f"file://{src}"],
                       check=True, capture_output=True, timeout=90)
        with open(out, "rb") as f:
            return f.read()


def estimate_pdf(project: dict, est: dict, company: dict, app_url: str) -> bytes:
    """The estimate PDF used everywhere (mail attachment, Generate / Download PDF): the modern layout."""
    return estimate_pdf_modern(project, est, company, app_url)


# ── modern layout ───────────────────────────────────────────────────────────────────────────────────────────────
MODERN_CSS = """
  @page { size: A4; margin: 12mm 0 18mm }
  * { box-sizing: border-box }
  body { font-family: 'Segoe UI', Arial, Helvetica, sans-serif; color: #1f2937; font-size: 10.5px; margin: 0 }
  .sheet { padding: 0 16mm }
  .head { display: flex; justify-content: space-between; align-items: flex-start; padding: 2mm 0 6mm }
  .head img { height: 54px }
  .head .co { font-size: 9.5px; color: #6b7280; margin-top: 6px; line-height: 1.45 }
  .doc { text-align: right }
  .doc h1 { margin: 0; font-size: 28px; letter-spacing: 0; color: #0f4c5c; font-weight: 700;
            font-family: "Times New Roman", "PdfTimes", serif }
  .doc .no { font-size: 13px; font-weight: 700; margin-top: 2px }
  .doc table { margin: 8px 0 0 auto; border-collapse: collapse; font-size: 10px }
  .doc td { padding: 1.5px 0 1.5px 10px } .doc td:first-child { color: #6b7280; text-align: right }
  .cards { display: grid; grid-template-columns: 1fr 1.25fr; gap: 10px; margin-bottom: 14px }
  .card { border: 1px solid #e5e7eb; border-radius: 6px; padding: 9px 12px; background: #fafafa }
  .card h3 { margin: 0 0 6px; font-size: 9px; letter-spacing: 1.2px; text-transform: uppercase; color: #1d6f7a }
  .card .kv { display: grid; grid-template-columns: 110px 1fr; column-gap: 10px; row-gap: 3px }
  .card .kv span:nth-child(odd) { color: #6b7280 }
  table.items { width: 100%; border-collapse: collapse }
  table.items thead { display: table-header-group }          /* header repeats on every page */
  table.items tr { page-break-inside: avoid; break-inside: avoid }
  tr.cat { page-break-after: avoid; break-after: avoid }    /* a category heading never ends a page */
  tr.sub { page-break-before: avoid; break-before: avoid }  /* a subtotal never starts a page */
  table.items th { background: #0f4c5c; color: #fff; font-size: 9px; letter-spacing: .6px; text-transform: uppercase;
                   padding: 7px 8px; text-align: left }
  table.items th.r, table.items td.r { text-align: right; white-space: nowrap }
  table.items td { padding: 6px 8px; border-bottom: 1px solid #eef0f2; vertical-align: top }
  tr.cat td { background: #eef6f7; color: #0f4c5c; font-weight: 700; font-size: 10px; padding: 5px 8px; border-bottom: 0 }
  tr.sub td { color: #6b7280; font-size: 9.5px; border-bottom: 1px solid #d1d5db }
  .note { font-size: 9px; color: #6b7280; margin-top: 2px }
  .summary { margin-top: 18px; break-inside: avoid; page-break-inside: avoid }
  h2.detail { font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: #0f4c5c; margin: 22px 0 6px;
              break-after: avoid; page-break-after: avoid }
  .summary h2 { font-size: 12px; letter-spacing: .08em; text-transform: uppercase; color: #0f4c5c; margin: 0 0 6px }
  .summary tr.sumtotal td { font-weight: 700; background: #eef6f7; color: #0f4c5c; border-top: 1.5px solid #0f4c5c }
  .totals { display: flex; justify-content: flex-end; margin-top: 12px; break-inside: avoid; page-break-inside: avoid }
  .totals table { border-collapse: collapse; min-width: 240px }
  .totals td { padding: 5px 10px } .totals td.r { text-align: right; white-space: nowrap }
  .grand td { background: #0f4c5c; color: #fff; font-weight: 800; font-size: 13px }
"""


def _dmy(v) -> str:
    """2026-12-21 → 21-DEC-2026 (anything else is shown as it is)."""
    try:
        from datetime import datetime
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").strftime("%d-%b-%Y").upper()
    except (TypeError, ValueError):
        return str(v or "")


def _filled(rows):
    """Header rows with a value only – empty ones are not printed."""
    return [(k, v) for k, v in rows if v not in (None, "", "—")]


def estimate_html_modern(project: dict, est: dict, company: dict, app_url: str) -> str:
    p, e, co = project, est, company
    cur = e["currency"]
    no = e["estimation_no"]
    logo = _logo_src(co.get("logo_url") or co.get("logo") or "", app_url)
    bill = "<br>".join(_e(x) for x in (p.get("bill_to") or [p.get("client") or ""]))
    groups: dict[str, list] = {}
    for r in e["items"]:
        groups.setdefault(r["category"], []).append(r)

    detail_rows = []
    for cat, items in groups.items():
        detail_rows.append(
            f'<tr style="background:#f1f5f9"><td colspan="4" style="font-weight:700;color:#1e5aa8;padding:6px 8px;border-bottom:1px solid #cbd5e1">{_e(cat)}</td></tr>'
        )
        for r in items:
            line = float(r["price"]) * float(r["quantity"])
            note_html = f'<div style="color:#64748b;font-size:10px;margin-top:2px">{_e(r["note"])}</div>' if r.get("note") else ""
            detail_rows.append(
                f'<tr>'
                f'<td style="padding:6px 8px;border-bottom:1px solid #e2e8f0">{_e(r["item"])}{note_html}</td>'
                f'<td class="r" style="padding:6px 8px;border-bottom:1px solid #e2e8f0">{_qty(r["quantity"])}</td>'
                f'<td class="r" style="padding:6px 8px;border-bottom:1px solid #e2e8f0">{_num(r["price"])}</td>'
                f'<td class="r" style="padding:6px 8px;border-bottom:1px solid #e2e8f0">{_num(line)}</td>'
                f'</tr>'
            )

    remarks = _e((e.get("notes") or "").strip())
    remarks_html = (
        f'<div style="margin-top:14px;background:#f8fafc;border-left:3px solid #e67e22;padding:8px 12px">'
        f'<div style="font-size:9px;font-weight:700;color:#475569;text-transform:uppercase;margin-bottom:3px">REMARKS</div>'
        f'<div style="font-size:11px;color:#1e293b">{remarks}</div></div>'
        if remarks else ""
    )

    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Estimate {_e(no)}</title>
<style>
  @page {{ size: A4; margin: 14mm 14mm 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: Arial, Helvetica, sans-serif; color: #1e293b; font-size: 11px; line-height: 1.4; margin: 0; }}
  .r {{ text-align: right; font-variant-numeric: tabular-nums; }}
  table {{ width: 100%; border-collapse: collapse; }}
</style></head><body>
  <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #e2e8f0;padding-bottom:10px;margin-bottom:14px">
    <div>
      {f'<img src="{_e(logo)}" alt="{_e(co["name"])}" style="height:44px;margin-bottom:4px"><br>' if logo else f'<div style="font-size:18px;font-weight:700;color:#1e5aa8">{_e(co["name"])}</div>'}
      <div style="font-size:10px;font-weight:700;color:#334155">{_e(co["name"])}</div>
      <div style="font-size:9.5px;color:#64748b">{"<br>".join(_e(a) for a in co.get("address") or [])}</div>
    </div>
    <div style="text-align:right">
      <div style="font-size:24px;font-weight:700;color:#1e5aa8;letter-spacing:1px">ESTIMATION</div>
      <div style="font-size:12px;color:#64748b;margin-top:2px">No. <span style="color:#e67e22;font-weight:700">{_e(no)}</span></div>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:1.1fr 1fr;gap:16px;margin-bottom:14px">
    <div style="background:#f1f5f9;border-left:3px solid #1e5aa8;padding:10px 12px">
      <div style="font-size:9px;font-weight:700;color:#475569;text-transform:uppercase;margin-bottom:4px">BILL TO</div>
      <div style="font-size:11.5px;font-weight:700;color:#0f172a">{bill}</div>
      <div style="font-size:10.5px;color:#334155;margin-top:4px">Attention: {_e(p.get('attention') or '—')}</div>
    </div>
    <table style="font-size:10.5px">
      <tr><td style="color:#64748b;padding:2px 6px">Date of Estimation</td><td style="font-weight:600;padding:2px 0">{_e(_dmy(e.get("display_date") or e["created_at"]))}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Customer #</td><td style="font-weight:600;padding:2px 0">{_e(p.get("customer_no") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Vendor #</td><td style="font-weight:600;padding:2px 0">{_e(p.get("vendor_no") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Customer P.O.</td><td style="font-weight:600;padding:2px 0">{_e(p.get("po") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">S4Carlisle Job #</td><td style="font-weight:600;padding:2px 0">{_e(p["code"])}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Type</td><td style="font-weight:600;padding:2px 0">{_e(p.get("project_type") or "Book Estimation")}</td></tr>
    </table>
  </div>

  <div style="border-top:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;padding:8px 0;margin-bottom:14px">
    <div style="font-size:9px;font-weight:700;color:#64748b;text-transform:uppercase">TITLE</div>
    <div style="font-size:13px;font-weight:700;color:#0f172a;margin-bottom:6px">{_e(p["title"])}</div>
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;font-size:10.5px">
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">AUTHOR</div><div style="font-weight:600">{_e(p.get("author") or "—")}</div></div>
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">ISBN-10 / 13</div><div style="font-weight:600">{_e(p.get("isbn") or "—")}</div></div>
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">COPYRIGHT</div><div style="font-weight:600">{_e(p.get("copyright") or "—")}</div></div>
    </div>
  </div>

  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px">
    <div>
      <div style="font-size:13px;font-weight:700;color:#1e5aa8">Estimation summary</div>
      <div style="font-size:10px;color:#64748b">Services estimated for the title above, based on the quantities and unit prices listed below.</div>
    </div>
    <div style="min-width:190px;text-align:center;border:1px solid #fed7aa">
      <div style="background:#e67e22;color:#fff;font-size:9.5px;font-weight:700;padding:4px 10px;text-transform:uppercase">ESTIMATE ({_e(cur)})</div>
      <div style="background:#fef3e7;color:#e67e22;font-size:16px;font-weight:700;padding:6px 10px">{_num(e["total"])}</div>
    </div>
  </div>

  <div style="font-size:11.5px;font-weight:700;color:#1e5aa8;text-transform:uppercase;margin-bottom:6px">ESTIMATION DETAILS</div>
  <table>
    <thead>
      <tr style="background:#1e5aa8;color:#fff;font-size:10px">
        <th style="text-align:left;padding:6px 8px">Description</th>
        <th class="r" style="padding:6px 8px;width:70px">Qty</th>
        <th class="r" style="padding:6px 8px;width:85px">Unit Price</th>
        <th class="r" style="padding:6px 8px;width:95px">Estimate</th>
      </tr>
    </thead>
    <tbody>
      {''.join(detail_rows)}
      <tr style="background:#eff6ff;font-weight:700">
        <td colspan="3" class="r" style="padding:7px 8px;color:#1e5aa8">Sub-Total ({_e(cur)})</td>
        <td class="r" style="padding:7px 8px;color:#1e5aa8">{_num(e["total"])}</td>
      </tr>
    </tbody>
  </table>
  {remarks_html}
</body></html>"""


def _times_font_css() -> str:
    """Times New Roman Bold look for the document title: Liberation Serif Bold (same metrics as Times New Roman,
    SIL Open Font License, bundled in ./fonts) embedded, because the server has no Times New Roman."""
    try:
        path = Path(__file__).with_name("fonts") / "LiberationSerif-Bold.ttf"
        data = base64.b64encode(path.read_bytes()).decode()
        return f'@font-face {{ font-family: "PdfTimes"; font-weight: 700; src: url(data:font/ttf;base64,{data}) format("truetype") }}'
    except OSError:
        return ""


HEADINGS_CSS = """
  .card h3, table.items th, h2.detail, .summary h2, h2.sec, .strip span {
    font-family: "Times New Roman", "PdfTimes", serif; font-weight: 700; letter-spacing: 0 }
  .card h3 { font-size: 11px } table.items th { font-size: 10.5px }
  h2.detail, .summary h2, h2.sec { font-size: 15px } .strip span { font-size: 10px }
"""


def html_with_title_font(html: str) -> str:
    """All headings in Times New Roman Bold style, no extra letter gaps (added last, so it wins)."""
    html = html.replace("<style>", "<style>" + _times_font_css(), 1)
    return html.replace("</style>", HEADINGS_CSS + "</style>", 1)


def _stamp_pages(pdf: bytes, left: str, right: str, sign: "dict | None" = None) -> bytes:
    """On every page: the colour band at the top and a footer line with `left` and "`right` · Page X of Y".
    sign = {for, image (data: URI or ''), name, title}: the signature block at the bottom right of every page."""
    import fitz  # PyMuPDF
    sig_img = None
    if sign and (sign.get("image") or "").startswith("data:"):
        try:
            sig_img = base64.b64decode(sign["image"].split(",", 1)[1])
        except Exception:
            sig_img = None
    doc = fitz.open(stream=pdf, filetype="pdf")
    total = len(doc)
    for i, page in enumerate(doc, 1):
        w, h = page.rect.width, page.rect.height
        for x0, x1, col in ((0, w * .6, (0.06, 0.30, 0.36)), (w * .6, w * .85, (0.11, 0.44, 0.48)), (w * .85, w, (0.89, 0.39, 0.08))):
            page.draw_rect(fitz.Rect(x0, 0, x1, 5), color=None, fill=col)
        y = h - 28
        page.draw_line(fitz.Point(45, y - 8), fitz.Point(w - 45, y - 8), color=(0.9, 0.91, 0.92), width=0.6)
        page.insert_text(fitz.Point(45, y), left[:110], fontsize=7, color=(0.6, 0.62, 0.66))
        tag = f"{right}  ·  Page {i} of {total}"
        page.insert_text(fitz.Point(w - 45 - fitz.get_text_length(tag, fontsize=7), y), tag, fontsize=7, color=(0.6, 0.62, 0.66))
        if sign:
            right_x, top = w - 45, y - 100                 # block sits just above the footer line
            def line(text, yy, size, bold=False, color=(0.12, 0.16, 0.22)):
                if text:
                    font = "hebo" if bold else "helv"
                    page.insert_text(fitz.Point(right_x - fitz.get_text_length(text, fontname=font, fontsize=size), yy),
                                     text, fontname=font, fontsize=size, color=color)
            line(sign.get("for"), top + 10, 8, True)
            if sig_img:
                page.insert_image(fitz.Rect(right_x - 110, top + 16, right_x, top + 56), stream=sig_img, keep_proportion=True)
            line(sign.get("name"), top + 68, 8, True)
            line(sign.get("title"), top + 79, 7.5, False, (0.42, 0.45, 0.5))
    out = doc.tobytes()
    doc.close()
    return out


def estimate_pdf_modern(project: dict, est: dict, company: dict, app_url: str) -> bytes:
    co = company or {}
    left = " · ".join([co.get("name") or ""] + list(co.get("address") or []))
    return _stamp_pages(html_to_pdf(estimate_html_modern(project, est, company, app_url)), left, f"Estimate {est['estimation_no']}")


# ── shared pieces for Invoice / Billing Notes (same look as the estimate) ─────────────────────────────────────
EXTRA_CSS = """
  .strip { display: grid; grid-template-columns: repeat(4, 1fr); border: 1px solid #e5e7eb; border-radius: 6px; margin-bottom: 14px; overflow: hidden }
  .strip div { padding: 8px 12px; border-right: 1px solid #e5e7eb } .strip div:last-child { border-right: 0; background: #0f4c5c; color: #fff }
  .strip span { display: block; font-size: 8.5px; letter-spacing: 1px; text-transform: uppercase; color: #6b7280 }
  .strip div:last-child span { color: #cde7ea }
  .strip b { font-size: 13px }
  h2.sec { font-size: 11px; letter-spacing: 1.2px; text-transform: uppercase; color: #1d6f7a; margin: 16px 0 6px }
  .empty { color: #9ca3af; font-style: italic }
  .badge { display: inline-block; padding: 1px 7px; border-radius: 9px; font-size: 8.5px; font-weight: 700 }
  .b-ok { background: #dcfce7; color: #166534 } .b-up { background: #fef3c7; color: #92400e } .b-down { background: #e0f2fe; color: #075985 }
  .bottom { display: flex; flex-direction: column; gap: 22px; margin-top: 18px; break-inside: avoid; page-break-inside: avoid }
  .bottom .card { width: 100% }
  .sign { text-align: right; padding-top: 4px } .sign img { height: 46px; display: block; margin: 6px 0 4px auto }
  .terms { margin-top: 12px; padding: 8px 12px; border-left: 3px solid #1d6f7a; background: #f8fafc; break-inside: avoid }
"""


def _modern_head(co: dict, logo: str, doc_title: str, doc_no: str, kv: list) -> str:
    addr = " · ".join(_e(a) for a in co.get("address") or [])
    brand = f'<img src="{logo}">' if logo else f'<b style="font-size:18px">{_e(co.get("name"))}</b>'
    return f"""<div class="head">
    <div>{brand}<div class="co">{_e(co.get('name'))}{'<br>' + addr if addr else ''}</div></div>
    <div class="doc"><h1>{_e(doc_title)}</h1><div class="no">No. {_e(doc_no)}</div>
      <table>{''.join(f'<tr><td>{_e(k)}</td><td><b>{_e(v)}</b></td></tr>' for k, v in kv)}</table></div>
  </div>"""


def _modern_cards(p: dict, with_bill: bool = True) -> str:
    kv = "".join(f"<span>{_e(k)}</span><span>{_e(v)}</span>" for k, v in [
        ("Title", p.get("title")), ("Edition", p.get("edition") or ""), ("Author", p.get("author")), ("ISBN", p.get("isbn") or "—"),
        ("Copyright", p.get("copyright") or "—")])
    bill = "<br>".join(_e(x) for x in (p.get("bill_to") or [p.get("client") or ""]))
    attn = f'<div style="margin-top:6px;color:#6b7280">Attn: <span style="color:#1f2937">{_e(p.get("attention"))}</span></div>' if p.get("attention") else ""
    left = f'<div class="card"><h3>Bill to</h3><div style="line-height:1.5">{bill}</div>{attn}</div>' if with_bill else ""
    return f'<div class="cards" style="{"" if with_bill else "grid-template-columns:1fr"}">{left}<div class="card"><h3>Project</h3><div class="kv">{kv}</div></div></div>'


def _doc(title: str, inner: str) -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{_e(title)}</title><style>{MODERN_CSS}{EXTRA_CSS}</style></head>'
            f'<body><div class="sheet">{inner}</div></body></html>')


def _footer_left(co: dict) -> str:
    return " · ".join([co.get("name") or ""] + list(co.get("address") or []))


# ── Invoice ────────────────────────────────────────────────────────────────────────────────────────────────────
def invoice_pdf(billing: dict, invoice_id: int, company: dict, app_url: str) -> bytes:
    p, co = billing["project"], company
    v = next((x for x in billing["invoices"] if x["id"] == invoice_id), None)
    if not v:
        raise ValueError("Invoice not found")
    cur = billing["currency"]
    logo = _logo_src(co.get("logo_url") or co.get("logo") or "", app_url)
    bill = "<br>".join(_e(x) for x in (p.get("bill_to") or [p.get("client") or ""]))
    prior = [x for x in billing["invoices"] if x["id"] < invoice_id]
    prev_total = sum(x["total"] for x in prior)
    est_qty = {(i["category"], i["item"]): i["quantity"] for i in (billing.get("est_items") or [])}
    est_amt = {(i["category"], i["item"]): float(i["price"]) * float(i["quantity"]) for i in (billing.get("est_items") or [])}
    prev_for = lambda cat, item: sum(i["price"] * i["quantity"] for o in prior for i in o["items"]
                                     if i["category"] == cat and i["item"] == item)

    groups: dict[str, list] = {}
    for x in v["items"]:
        groups.setdefault(x["category"], []).append(x)

    rows = []
    tot_est = 0.0
    tot_act = 0.0
    tot_prev = 0.0
    tot_due = 0.0
    for cat, items in groups.items():
        rows.append(
            f'<tr style="background:#f1f5f9"><td colspan="8" style="font-weight:700;color:#1e5aa8;padding:6px 8px;border-bottom:1px solid #cbd5e1">{_e(cat)}</td></tr>'
        )
        for x in items:
            amount = float(x["price"]) * float(x["quantity"])
            prev = float(prev_for(x["category"], x["item"]))
            eq = est_qty.get((x["category"], x["item"]))
            ea = float(est_amt.get((x["category"], x["item"]), 0.0))
            tot_est += ea
            tot_act += amount
            tot_prev += prev
            tot_due += amount
            note = f'<div style="color:#64748b;font-size:9.5px;margin-top:2px">{_e(x["note"])}</div>' if x.get("note") else ""
            rows.append(
                f'<tr>'
                f'<td style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_e(x["item"])}{note}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_qty(eq) if eq is not None else "—"}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_qty(x["quantity"])}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_num(x["price"])}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_num(ea)}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_num(amount)}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0">{_num(prev) if prev else "0.00"}</td>'
                f'<td class="r" style="padding:5px 6px;border-bottom:1px solid #e2e8f0;font-weight:600">{_num(amount)}</td>'
                f'</tr>'
            )

    sig = _logo_src(co.get("signature_url") or "", app_url) if co.get("signature_url") else ""
    sign_for_txt = re.sub(r"^\s*for\s+", "", co.get("sign_for") or co.get("name") or "", flags=re.I)   # settings may already start with "for"
    sign_html = (
        f'<div style="text-align:center">'
        f'<div style="font-size:10px;font-weight:700;color:#0f172a;margin-bottom:6px">for {_e(sign_for_txt.upper())}</div>'
        f'{f"<img src={chr(34)}{_e(sig)}{chr(34)} style={chr(34)}height:42px;margin:2px auto{chr(34)}>" if sig else "<div style=height:42px></div>"}'
        f'<div style="font-size:11px;font-weight:700;color:#0f172a">{_e(co.get("signatory") or "Nandakumar Ramachandran")}</div>'
        f'<div style="font-size:10px;color:#475569">{_e(co.get("signatory_title") or "Chief Operating Officer")}</div>'
        f'</div>'
    )

    # Bank / payment box: only what the Billing Location's settings hold (nothing hard-coded)
    pay = [r for r in (co.get("pay_by") or []) if isinstance(r, (list, tuple)) and len(r) >= 2 and str(r[1]).strip()]
    bank_html = (
        '<div style="background:#f1f5f9;border-left:3px solid #e67e22;padding:10px 12px;font-size:9.5px">'
        f'<div style="font-size:9px;font-weight:700;color:#475569;text-transform:uppercase;margin-bottom:4px">{_e(co.get("pay_by_title") or "Payment information")}</div>'
        '<table style="font-size:9.5px">'
        + "".join(f'<tr><td style="color:#64748b;width:95px;padding:1px 0;vertical-align:top">{_e(k)}</td><td style="font-weight:600">{_e(val)}</td></tr>' for k, val in pay)
        + '</table></div>'
    ) if pay else '<div></div>'

    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Invoice {_e(v['invoice_no'])}</title>
<style>
  @page {{ size: A4; margin: 14mm 14mm 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: Arial, Helvetica, sans-serif; color: #1e293b; font-size: 10.5px; line-height: 1.35; margin: 0; }}
  .r {{ text-align: right; font-variant-numeric: tabular-nums; }}
  table {{ width: 100%; border-collapse: collapse; }}
  /* one page tall, so the wire info + signature block sits at the bottom of the page (above the footer line) */
  .sheet {{ min-height: 262mm; display: flex; flex-direction: column; }}
  .sheet-bottom {{ margin-top: auto; break-inside: avoid; page-break-inside: avoid; }}
</style></head><body><div class="sheet">
  <div style="display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #e2e8f0;padding-bottom:10px;margin-bottom:12px">
    <div>
      {f'<img src="{_e(logo)}" alt="{_e(co["name"])}" style="height:44px;margin-bottom:4px"><br>' if logo else f'<div style="font-size:18px;font-weight:700;color:#1e5aa8">{_e(co["name"])}</div>'}
      <div style="font-size:10px;font-weight:700;color:#334155">{_e(co["name"])}</div>
      <div style="font-size:9.5px;color:#64748b">{"<br>".join(_e(a) for a in co.get("address") or [])}</div>
    </div>
    <div style="text-align:right">
      <div style="font-size:24px;font-weight:700;color:#1e5aa8;letter-spacing:1px">INVOICE</div>
      <div style="font-size:12px;color:#64748b;margin-top:2px">No. <span style="color:#e67e22;font-weight:700">{_e(v["invoice_no"])}</span></div>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:1.1fr 1fr;gap:16px;margin-bottom:12px">
    <div style="background:#f1f5f9;border-left:3px solid #1e5aa8;padding:10px 12px">
      <div style="font-size:9px;font-weight:700;color:#475569;text-transform:uppercase;margin-bottom:4px">BILL TO</div>
      <div style="font-size:11px;font-weight:700;color:#0f172a">{bill}</div>
      <div style="font-size:10px;color:#334155;margin-top:4px">Attention: {_e(p.get('attention') or '—')}</div>
    </div>
    <table style="font-size:10px">
      <tr><td style="color:#64748b;padding:2px 6px">Date of Invoice</td><td style="font-weight:600;padding:2px 0">{_e(_dmy(v.get("invoice_date") or v.get("display_date") or v.get("created_at") or ""))}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Customer #</td><td style="font-weight:600;padding:2px 0">{_e(p.get("customer_no") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Vendor #</td><td style="font-weight:600;padding:2px 0">{_e(p.get("vendor_no") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Customer P.O.</td><td style="font-weight:600;padding:2px 0">{_e(p.get("po") or "—")}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">S4Carlisle Job #</td><td style="font-weight:600;padding:2px 0">{_e(p["code"])}</td></tr>
      <tr><td style="color:#64748b;padding:2px 6px">Type of Invoice</td><td style="font-weight:600;padding:2px 0">{_e(v.get("invoice_type") or "Final")}</td></tr>
    </table>
  </div>

  <div style="border-top:1px solid #e2e8f0;border-bottom:1px solid #e2e8f0;padding:7px 0;margin-bottom:12px">
    <div style="font-size:9px;font-weight:700;color:#64748b;text-transform:uppercase">TITLE</div>
    <div style="font-size:12.5px;font-weight:700;color:#0f172a;margin-bottom:5px">{_e(p["title"])}</div>
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;font-size:10px">
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">AUTHOR</div><div style="font-weight:600">{_e(p.get("author") or "—")}</div></div>
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">ISBN-10 / 13</div><div style="font-weight:600">{_e(p.get("isbn") or "—")}</div></div>
      <div><div style="font-size:9px;color:#64748b;text-transform:uppercase">COPYRIGHT</div><div style="font-weight:600">{_e(p.get("copyright") or "—")}</div></div>
    </div>
  </div>

  <div style="display:grid;grid-template-columns:repeat(4,1fr);gap:0;margin-bottom:14px;border:1px solid #cbd5e1">
    <div style="text-align:center;border-right:1px solid #cbd5e1">
      <div style="background:#1e5aa8;color:#fff;font-size:9px;font-weight:700;padding:4px 6px">ESTIMATE ({_e(cur)})</div>
      <div style="background:#f8fafc;color:#1e5aa8;font-size:14px;font-weight:700;padding:6px">{_num(billing["est_total"])}</div>
    </div>
    <div style="text-align:center;border-right:1px solid #cbd5e1">
      <div style="background:#1e5aa8;color:#fff;font-size:9px;font-weight:700;padding:4px 6px">ACTUAL ({_e(cur)})</div>
      <div style="background:#f8fafc;color:#1e5aa8;font-size:14px;font-weight:700;padding:6px">{_num(v["total"])}</div>
    </div>
    <div style="text-align:center;border-right:1px solid #cbd5e1">
      <div style="background:#1e5aa8;color:#fff;font-size:9px;font-weight:700;padding:4px 6px">PREVIOUSLY INVOICED</div>
      <div style="background:#f8fafc;color:#1e5aa8;font-size:14px;font-weight:700;padding:6px">{_num(prev_total)}</div>
    </div>
    <div style="text-align:center">
      <div style="background:#e67e22;color:#fff;font-size:9px;font-weight:700;padding:4px 6px">DUE THIS INVOICE ({_e(cur)})</div>
      <div style="background:#fef3e7;color:#e67e22;font-size:14px;font-weight:700;padding:6px">{_num(v["total"])}</div>
    </div>
  </div>

  <div style="font-size:11px;font-weight:700;color:#1e5aa8;text-transform:uppercase;margin-bottom:5px">INVOICE DETAILS</div>
  <table>
    <thead>
      <tr style="background:#1e5aa8;color:#fff;font-size:9.5px">
        <th style="text-align:left;padding:6px">Description</th>
        <th class="r" style="padding:6px">Estimate Qty</th>
        <th class="r" style="padding:6px">Invoice Qty</th>
        <th class="r" style="padding:6px">Unit Price</th>
        <th class="r" style="padding:6px">Estimate</th>
        <th class="r" style="padding:6px">Actual</th>
        <th class="r" style="padding:6px">Prev. Invoiced</th>
        <th class="r" style="padding:6px">Invoice Total</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows)}
      <tr style="background:#eff6ff;font-weight:700;font-size:10px">
        <td colspan="4" class="r" style="padding:7px 6px;color:#1e5aa8">Total ({_e(cur)})</td>
        <td class="r" style="padding:7px 6px;color:#1e5aa8">{_num(tot_est)}</td>
        <td class="r" style="padding:7px 6px;color:#1e5aa8">{_num(tot_act)}</td>
        <td class="r" style="padding:7px 6px;color:#1e5aa8">{_num(tot_prev)}</td>
        <td class="r" style="padding:7px 6px;color:#1e5aa8">{_num(tot_due)}</td>
      </tr>
    </tbody>
  </table>

  <div class="sheet-bottom" style="display:grid;grid-template-columns:1.2fr 1fr;gap:18px;padding-top:16px;align-items:end">
    {bank_html}
    {sign_html}
  </div>
</div></body></html>"""
    return _stamp_pages(html_to_pdf(doc), _footer_left(co), f"Invoice {v['invoice_no']}")


def billing_notes_pdf(billing: dict, company: dict, app_url: str) -> bytes:
    from datetime import date
    p, co = billing["project"], company or {}
    logo = _logo_src(co.get("logo_url") or "", app_url)
    head = _modern_head(co, logo, "BILLING NOTES", p["code"], [
        *_filled([("Date", _dmy(date.today().isoformat())), ("Job #", p["code"]), ("Customer #", p.get("customer_no")),
                  ("Estimate", billing.get("estimation_no")),
                  ("Estimate total", f"{billing['currency']} {_num(billing['est_total'])}"), ("Invoicing", billing.get("invoice_status"))])])

    def notes_table(rows):
        if not rows:
            return '<p class="empty">No notes.</p>'
        body = "".join(f'<tr><td style="white-space:nowrap">{_e(r["date"])}</td><td style="white-space:nowrap">{_e(r["user"] or r["username"])}</td>'
                       f'<td>{_e(r["note"])}</td></tr>' for r in rows)
        return (f'<table class="items"><thead><tr><th style="width:80px">Date</th><th style="width:130px">Added by</th><th>Note</th></tr></thead>'
                f'<tbody>{body}</tbody></table>')

    ch = [r for r in billing["notes"] if r["chargeable"]]
    nch = [r for r in billing["notes"] if not r["chargeable"]]
    lines = []
    for i, l in enumerate(billing["lines"], 1):
        a, q = l.get("actual_quantity"), l["quantity"]
        if a is None:
            badge = '<span class="badge" style="background:#f3f4f6;color:#6b7280">not entered</span>'
        elif abs(a - q) < 1e-9:
            badge = '<span class="badge b-ok">as estimated</span>'
        else:
            pct = ((a - q) / q * 100) if q else 0
            badge = f'<span class="badge {"b-up" if a > q else "b-down"}">{"+" if a > q else ""}{_qty(a - q)} ({pct:+.0f}%)</span>'
        lines.append(f'<tr><td style="color:#9ca3af">{i}</td><td>{_e(l["category"])}</td><td>{_e(l["item"])}</td>'
                     f'<td class="r">{_qty(q)} {_e(l.get("unit") or "")}</td><td class="r">{_qty(a) if a is not None else "—"}</td><td class="r">{badge}</td></tr>')
    actuals = (f'<table class="items"><thead><tr><th>#</th><th>Category</th><th>Line item</th><th class="r">Estimated</th>'
               f'<th class="r">Actual</th><th class="r">Difference</th></tr></thead><tbody>{"".join(lines)}</tbody></table>')
    inner = (head + _modern_cards(p, with_bill=False)
             + f'<h2 class="sec">Chargeable ({len(ch)})</h2>' + notes_table(ch)
             + f'<h2 class="sec">Non-chargeable ({len(nch)})</h2>' + notes_table(nch)
             + '<h2 class="sec">Estimate vs actual</h2>' + actuals)
    return _stamp_pages(html_to_pdf(_doc(f"Billing Notes {p['code']}", inner)), _footer_left(co), f"Billing Notes {p['code']}")
