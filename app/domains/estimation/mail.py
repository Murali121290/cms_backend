"""Email to the PM when an estimate is sent to them: the estimate PDF attached (items are only in the PDF).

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

    text = f"""{test_txt}Dear {pm_name},

Please find attached the {'revised ' if resend else ''}estimate {no} for the project below.

Client  : {project.get('client') or '-'}
Project : {project['code']}
Title   : {title}
Author  : {project.get('author') or '-'}

Regards,
S4Carlisle Estimation Team
"""

    test_html = (f'<p style="color:#b45309;font-size:12px;margin:0 0 12px 0;">[TEST MAIL – in live this mail goes to {_e(intended_for)}]</p>'
                 if intended_for else "")
    body = f"""<!DOCTYPE html><html><body style="font-family:Calibri,Arial,sans-serif;font-size:14px;color:#000;line-height:1.45;">
{test_html}<p>Dear {_e(pm_name)},</p>
<p>Please find attached the {'revised ' if resend else ''}estimate <b>{_e(no)}</b> for the project below.</p>
<p style="margin:0;"><b>Client:</b> {_e(project.get('client') or '-')}<br><b>Project:</b> {_e(project['code'])}<br><b>Title:</b> {_e(title)}<br><b>Author:</b> {_e(project.get('author') or '-')}</p>
<p></p>
<p>Regards,<br>S4Carlisle Estimation Team</p>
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
