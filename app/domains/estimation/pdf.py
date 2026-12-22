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
  .card .kv { display: grid; grid-template-columns: 78px 1fr; row-gap: 3px }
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
    p, e, co, cur = project, est, company or {}, est["currency"]
    logo = _logo_src(co.get("logo_url") or "", app_url)
    items = e.get("items") or []
    cats: dict = {}
    for r in items:
        cats.setdefault(r["category"], []).append(r)
    body_rows, n = [], 0
    for cat, rs in cats.items():
        body_rows.append(f'<tr class="cat"><td colspan="5">{_e(cat)}</td></tr>')
        sub = 0.0
        for r in rs:
            n += 1
            line = float(r["price"]) * float(r["quantity"])
            sub += line
            type_html = f'<div class="note">{_e(r["type"])}</div>' if r.get("type") else ""
            note_html = f'<div class="note">Note: {_e(r["note"])}</div>' if r.get("note") else ""
            body_rows.append(
                f'<tr><td style="width:28px;color:#9ca3af">{n}</td>'
                f'<td>{_e(r["item"])}{type_html}'
                f'{note_html}</td>'
                f'<td class="r">{_num(r["price"])}</td><td class="r">{_qty(r["quantity"])} {_e(r.get("unit") or "")}</td>'
                f'<td class="r">{_num(line)}</td></tr>')
    bill = "<br>".join(_e(x) for x in (p.get("bill_to") or [p.get("client") or ""]))
    addr = " · ".join(_e(a) for a in co.get("address") or [])
    doc_kv = _filled([("Date", _dmy(e.get("display_date"))), ("Type", "Estimation"), ("Job #", p["code"]),
                      ("Customer #", p.get("customer_no"))]) + [
              ("Vendor #", p.get("vendor_no") or ""), ("Customer P.O.", p.get("po") or "")]   # always shown, blank if none
    proj_kv = [("Title", p.get("title")), ("Edition", p.get("edition") or ""), ("Author", p.get("author")), ("ISBN", p.get("isbn") or "—"),
               ("Copyright", p.get("copyright") or "—")]
    summary_rows = "".join(
        f'<tr><td>{_e(cat)}</td><td class="r">{len(rs)}</td>'
        f'<td class="r">{_num(sum(float(x["price"]) * float(x["quantity"]) for x in rs))}</td></tr>'
        for cat, rs in cats.items())
    kv = lambda rows: "".join(f"<span>{_e(k)}</span><span>{_e(v)}</span>" for k, v in rows)
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Estimate {_e(e['estimation_no'])}</title>
<style>{MODERN_CSS}</style></head><body><div class="sheet">
  <div class="head">
    <div>{f'<img src="{logo}">' if logo else f'<b style="font-size:18px">{_e(co.get("name"))}</b>'}
      <div class="co">{_e(co.get('name'))}<br>{addr}</div></div>
    <div class="doc"><h1>ESTIMATE</h1><div class="no">No. {_e(e['estimation_no'])}</div>
      <table>{''.join(f'<tr><td>{_e(k)}</td><td><b>{_e(v)}</b></td></tr>' for k, v in doc_kv)}</table></div>
  </div>
  <div class="cards">
    <div class="card"><h3>Bill to</h3><div style="line-height:1.5">{bill}</div>
      {f'<div style="margin-top:6px;color:#6b7280">Attn: <span style="color:#1f2937">{_e(p.get("attention"))}</span></div>' if p.get('attention') else ''}</div>
    <div class="card"><h3>Project</h3><div class="kv">{kv(proj_kv)}</div></div>
  </div>
  <div class="summary">
    <h2>Estimation Summary</h2>
    <table class="items">
      <thead><tr><th>Category</th><th class="r">Items</th><th class="r">Amount ({_e(cur)})</th></tr></thead>
      <tbody>{summary_rows}
        <tr class="sumtotal"><td>Estimate</td><td class="r">{n}</td><td class="r">{_e(cur)} {_num(e['total'])}</td></tr></tbody>
    </table>
  </div>
  <h2 class="detail">Estimation Details</h2>
  <table class="items">
    <thead><tr><th>#</th><th>Description</th><th class="r">Unit price ({_e(cur)})</th><th class="r">Quantity</th><th class="r">Amount ({_e(cur)})</th></tr></thead>
    <tbody>{''.join(body_rows)}</tbody>
  </table>
  <div class="totals"><table>
    <tr><td>Items</td><td class="r">{n}</td></tr>
    <tr class="grand"><td>Total</td><td class="r">{_e(cur)} {_num(e['total'])}</td></tr>
  </table></div>
</div></body></html>"""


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
    p, co = billing["project"], company or {}
    v = next(x for x in billing["invoices"] if x["id"] == invoice_id)
    cur = v["currency"]
    earlier = [x for x in billing["invoices"] if x["id"] < v["id"]]
    prev_total = sum(x["total"] for x in earlier)
    prev_for = lambda cat, item: sum(i["price"] * i["quantity"] for x in earlier for i in x["items"] if i["category"] == cat and i["item"] == item)
    est_qty = {(l["category"], l["item"]): l["quantity"] for l in billing["lines"]}
    logo = _logo_src(co.get("logo_url") or "", app_url)

    head = _modern_head(co, logo, "INVOICE", v["invoice_no"], [
        *_filled([("Date", _dmy(v["invoice_date"])), ("Type", "Final" if v["kind"] == "F" else "Partial"), ("Job #", p["code"]),
                  ("Estimate", billing.get("estimation_no")), ("Customer #", p.get("customer_no"))]),
        ("Vendor #", p.get("vendor_no") or ""), ("Customer P.O.", p.get("po") or "")])   # always shown, blank if none
    actual_all = prev_total + v["total"]
    strip = (f'<div class="strip"><div><span>Estimate</span><b>{_e(cur)} {_num(billing["est_total"])}</b></div>'
             f'<div><span>Actual to date</span><b>{_e(cur)} {_num(actual_all)}</b></div>'
             f'<div><span>Previously invoiced</span><b>{_e(cur)} {_num(prev_total)}</b></div>'
             f'<div><span>Due this invoice</span><b>{_e(cur)} {_num(v["total"])}</b></div></div>')

    cats: dict = {}
    for x in v["items"]:
        cats.setdefault(x["category"], []).append(x)
    rows, n = [], 0
    for cat, xs in cats.items():
        rows.append(f'<tr class="cat"><td colspan="7">{_e(cat)}</td></tr>')
        for x in xs:
            n += 1
            amount = x["price"] * x["quantity"]
            prev = prev_for(x["category"], x["item"])
            eq = est_qty.get((x["category"], x["item"]))
            note = f'<div class="note">Note: {_e(x["note"])}</div>' if x.get("note") else ""
            rows.append(f'<tr><td style="width:24px;color:#9ca3af">{n}</td><td>{_e(x["item"])}{note}</td>'
                        f'<td class="r">{_qty(eq) if eq is not None else "—"}</td><td class="r">{_qty(x["quantity"])} {_e(x.get("unit") or "")}</td>'
                        f'<td class="r">{_num(x["price"])}</td><td class="r">{_num(prev) if prev else "—"}</td><td class="r">{_num(amount)}</td></tr>')
    table = f"""<table class="items">
    <thead><tr><th>#</th><th>Description</th><th class="r">Est. qty</th><th class="r">Invoice qty</th><th class="r">Unit price</th>
      <th class="r">Prev. invoiced</th><th class="r">Amount ({_e(cur)})</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
  <div class="totals"><table>
    <tr><td>Estimate total</td><td class="r">{_e(cur)} {_num(billing['est_total'])}</td></tr>
    <tr><td>Previously invoiced</td><td class="r">{_e(cur)} {_num(prev_total)}</td></tr>
    <tr class="grand"><td>Due this invoice</td><td class="r">{_e(cur)} {_num(v['total'])}</td></tr>
  </table></div>"""
    terms = f'<div class="terms"><b>Terms:</b> {_e(v["terms"])}</div>' if v.get("terms") else ""
    pay = co.get("pay_by") or []
    pay_html = (f'<div class="card"><h3>{_e(co.get("pay_by_title") or "Payment details")}</h3><div class="kv" style="grid-template-columns:170px 1fr">'
                + "".join(f"<span>{_e(k)}</span><span>{_e(val)}</span>" for k, val in pay) + "</div></div>") if pay else "<div></div>"
    sig = _logo_src(co.get("signature_url") or "", app_url) if co.get("signature_url") else ""
    sign_html = (f'<div class="sign"><b>{_e(co.get("sign_for"))}</b>{f"<img src={chr(34)}{sig}{chr(34)}>" if sig else "<div style=height:46px></div>"}'
                 f'<div style="font-weight:700">{_e(co.get("signatory"))}</div><div style="color:#6b7280">{_e(co.get("signatory_title"))}</div></div>')
    doc = _doc(f"Invoice {v['invoice_no']}", head + _modern_cards(p) + strip + table + terms + f'<div class="bottom">{pay_html}</div>')
    doc = doc.replace("</style>", "@page { margin: 12mm 0 44mm }</style>", 1)   # room for the signature on every page
    sign = {"for": co.get("sign_for"), "image": sig, "name": co.get("signatory"), "title": co.get("signatory_title")}
    return _stamp_pages(html_to_pdf(doc), _footer_left(co), f"Invoice {v['invoice_no']}", sign)


# ── Billing Notes ──────────────────────────────────────────────────────────────────────────────────────────────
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
