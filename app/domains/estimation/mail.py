"""Email to the PM when an estimate is sent to them: the estimate PDF attached + the items in the mail body.

Settings (row record_type='setting', key='email', edited in the DB / Settings):
    enabled   true/false — send estimate mails at all
    test_to   when filled, EVERY estimate mail goes to this address instead of the PM (for testing)
    app_url   Inkflow address used for the "Open in Inkflow" button
The mail is sent in the background; the result is written to the estimate's history.
"""
import html
import logging
from typing import Optional

from app.database import SessionLocal
from app.domains.notifications.email_service import send_email

logger = logging.getLogger(__name__)


def _e(v) -> str:
    return html.escape(str(v if v not in (None, "") else "—"))


def _money(cur: str, v) -> str:
    return f"{cur} {float(v or 0):,.2f}"


def build_pm_mail(*, pm_name: str, project: dict, est: dict, sender_name: str, app_url: str,
                  intended_for: Optional[str] = None) -> tuple[str, str, str]:
    """→ (subject, text_body, html_body): a plain business mail; the estimate PDF is attached separately."""
    no, cur = est["estimation_no"], est["currency"]
    total = _money(cur, est["total"])
    resend = est.get("revision", 0) > 0
    title = project.get("title") or project["code"]
    subject = f"{'Revised ' if resend else ''}Estimate {no} – {project['code']} – {title}"
    items = est.get("items") or []
    test_txt = f"[TEST MAIL – in live this goes to {intended_for}]\n\n" if intended_for else ""

    lines = "\n".join(f"  {n}. {i['category']} – {i['item']}: {float(i['quantity']):g} {i.get('unit') or ''} x {float(i['price']):,.2f}"
                      f" = {float(i['price']) * float(i['quantity']):,.2f}" for n, i in enumerate(items, 1))
    text = f"""{test_txt}Dear {pm_name},

Please find attached the {'revised ' if resend else ''}estimate {no} for the project below.

Project : {project['code']}
Title   : {title}
Author  : {project.get('author') or '-'}
Client  : {project.get('client') or '-'}

{lines}

Total: {total}

Regards,
{sender_name}
S4Carlisle Estimation Team
"""

    cell = 'style="border:1px solid #cfcfcf;padding:4px 8px;"'
    cell_r = 'style="border:1px solid #cfcfcf;padding:4px 8px;text-align:right;white-space:nowrap;"'
    rows = "".join(
        f"<tr><td {cell}>{n}</td><td {cell}>{_e(i['category'])}</td><td {cell}>{_e(i['item'])}</td>"
        f"<td {cell_r}>{float(i['quantity']):g} {_e(i.get('unit') or '')}</td><td {cell_r}>{float(i['price']):,.2f}</td>"
        f"<td {cell_r}>{float(i['price']) * float(i['quantity']):,.2f}</td></tr>" for n, i in enumerate(items, 1))
    test_html = (f'<p style="color:#b45309;font-size:12px;margin:0 0 12px 0;">[TEST MAIL – in live this mail goes to {_e(intended_for)}]</p>'
                 if intended_for else "")
    body = f"""<!DOCTYPE html><html><body style="font-family:Calibri,Arial,sans-serif;font-size:14px;color:#000;line-height:1.45;">
{test_html}<p>Dear {_e(pm_name)},</p>
<p>Please find attached the {'revised ' if resend else ''}estimate <b>{_e(no)}</b> for the project below.</p>
<p style="margin:0;">Project: {_e(project['code'])}<br>Title: {_e(title)}<br>Author: {_e(project.get('author') or '-')}<br>Client: {_e(project.get('client') or '-')}</p>
<table cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;margin:14px 0;">
  <tr style="background:#f2f2f2;"><th {cell}>#</th><th {cell}>Category</th><th {cell}>Item</th><th {cell_r}>Qty</th><th {cell_r}>Price</th><th {cell_r}>Total</th></tr>
  {rows}
  <tr><td colspan="5" {cell_r}><b>Total</b></td><td {cell_r}><b>{_e(total)}</b></td></tr>
</table>
<p>Regards,<br>{_e(sender_name)}<br>S4Carlisle Estimation Team</p>
</body></html>"""
    return subject, text, body



def send_pm_mail(estimation_id: int, to: str, subject: str, text: str, body: str, sent_by: str,
                 pdf: Optional[dict] = None) -> None:
    """Background task: build the estimate PDF (if asked), send, then note the result in the estimate's history."""
    from app.domains.estimation.models import EstimationHistory
    from app.domains.estimation.pdf import estimate_pdf
    ok, note = False, ""
    try:
        attachments = None
        if pdf:
            fname = f"Estimate_{pdf['est']['estimation_no']}.pdf"
            try:
                attachments = [{"content": estimate_pdf(pdf["project"], pdf["est"], pdf["company"], pdf["app_url"]),
                                "filename": fname, "maintype": "application", "subtype": "pdf"}]
                note = f" with {fname}"
            except Exception:
                logger.exception("Estimate PDF could not be made; sending the mail without it")
                note = " (PDF could not be made – sent without attachment)"
        ok = bool(send_email(to, subject, text, body, attachments=attachments))
    except Exception:  # never let a mail problem break the estimate
        logger.exception("Estimate mail to %s failed", to)
    db = SessionLocal()
    try:
        db.add(EstimationHistory(estimation_id=estimation_id, username=sent_by,
                                 action="mail_sent" if ok else "mail_failed",
                                 detail=f"Email to {to}{note}" + ("" if ok else " could not be sent")))
        db.commit()
    finally:
        db.close()
