import smtplib
import socket
import struct
import ssl
from email.message import EmailMessage
from typing import Optional
import logging
from app.core.config import get_settings

logger = logging.getLogger(__name__)


def resolve_hostname_fallback(hostname: str) -> str:
    """
    Attempts standard socket resolution first.
    If DNS resolution fails (e.g. Errno -5 in Docker where 127.0.0.11 fails to route external queries),
    queries fallback DNS servers directly over UDP port 53.
    """
    try:
        infos = socket.getaddrinfo(hostname, None)
        if infos:
            return hostname
    except Exception:
        pass

    dns_servers = ['10.1.1.65', '10.1.1.17', '8.8.8.8', '1.1.1.1']
    for dns_ip in dns_servers:
        try:
            tid = 0x1234
            flags = 0x0100
            packet = struct.pack('!HHHHHH', tid, flags, 1, 0, 0, 0)
            qname = b''.join(bytes([len(p)]) + p.encode('ascii') for p in hostname.split('.')) + bytes([0])
            packet += qname + struct.pack('!HH', 1, 1)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(2.0)
            sock.sendto(packet, (dns_ip, 53))
            data, _ = sock.recvfrom(1024)
            sock.close()
            ancount = struct.unpack('!H', data[6:8])[0]
            offset = 12 + len(qname) + 4
            for _ in range(ancount):
                if offset >= len(data):
                    break
                if data[offset] & 0xc0 == 0xc0:
                    offset += 2
                else:
                    while offset < len(data) and data[offset] != 0:
                        offset += 1 + data[offset]
                    offset += 1
                atype, aclass, ttl, rdlength = struct.unpack('!HHIH', data[offset:offset+10])
                offset += 10
                if atype == 1 and rdlength == 4:
                    resolved_ip = socket.inet_ntoa(data[offset:offset+4])
                    logger.info("Resolved %s -> %s via fallback DNS %s", hostname, resolved_ip, dns_ip)
                    return resolved_ip
                offset += rdlength
        except Exception:
            continue
    return hostname


def get_smtp_client():
    """
    Constructs an authenticated SMTP / SMTP_SSL client with DNS fallback resilience.
    """
    settings = get_settings()
    raw_host = getattr(settings, 'SMTP_HOST', 'localhost')
    target_host = resolve_hostname_fallback(raw_host)
    port = int(getattr(settings, 'SMTP_PORT', 25))
    use_ssl = getattr(settings, 'SMTP_USE_SSL', False)
    use_tls = getattr(settings, 'SMTP_USE_TLS', False)
    smtp_user = getattr(settings, 'SMTP_USERNAME', None)
    smtp_pass = getattr(settings, 'SMTP_PASSWORD', None)

    if use_ssl:
        server = smtplib.SMTP_SSL(target_host, port, timeout=15)
    else:
        server = smtplib.SMTP(target_host, port, timeout=15)

    server._host = raw_host
    server.ehlo(raw_host)

    if not use_ssl and use_tls:
        context = ssl.create_default_context()
        server.starttls(context=context)
        server.ehlo(raw_host)

    if smtp_user and smtp_pass:
        server.login(smtp_user, smtp_pass)

    return server


def send_email(
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str = None,
    cc_emails: Optional[list] = None,
    attachments: Optional[list[dict]] = None
):
    settings = get_settings()
    smtp_from = getattr(settings, 'SMTP_FROM', 'noreply@example.com')
    smtp_user = getattr(settings, 'SMTP_USERNAME', None)

    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = smtp_from
    msg['To'] = to_email
    if cc_emails:
        msg['Cc'] = ", ".join(cc_emails) if isinstance(cc_emails, (list, tuple)) else str(cc_emails)

    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype='html')

    if attachments:
        for att in attachments:
            content = att.get('content')
            filename = att.get('filename', 'attachment')
            maintype = att.get('maintype', 'application')
            subtype = att.get('subtype', 'octet-stream')
            if content:
                msg.add_attachment(content, maintype=maintype, subtype=subtype, filename=filename)

    to_list = [e.strip() for e in to_email.split(',') if e.strip()] if isinstance(to_email, str) else list(to_email)
    cc_list = [e.strip() for e in (cc_emails if isinstance(cc_emails, (list, tuple)) else str(cc_emails).split(','))] if cc_emails else []
    all_recipients = to_list + cc_list

    try:
        server = get_smtp_client()
        with server:
            server.send_message(msg, to_addrs=all_recipients)
        logger.info(f"Sent email to {to_email} (cc: {cc_emails}) with subject: {subject}")
        print(f"SUCCESS: Sent email to {to_email} (cc: {cc_emails}) with subject: {subject}")
        return True
    except smtplib.SMTPAuthenticationError as e:
        logger.error(f"SMTP Authentication failed for {smtp_user}: {str(e)}. Check credentials or use App Password for Office 365.")
        print(f"FAILED: Authentication error. For Office 365, use an App Password instead of regular password.")
        return False
    except smtplib.SMTPException as e:
        logger.error(f"SMTP error sending to {to_email}: {str(e)}")
        print(f"FAILED to send email to {to_email}. SMTP Error: {str(e)}")
        return False
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {str(e)}")
        print(f"FAILED to send email to {to_email}. Error: {str(e)}")
        return False


def _format_bod_subject(subject: str) -> str:
    """Prefix BOD email subjects with '[Testing] ' when ENVIRONMENT is not 'production'."""
    import os
    env = os.getenv("ENVIRONMENT", "development").strip().lower()
    if env != "production" and not subject.startswith("[Testing]"):
        return f"[Testing] {subject}"
    return subject


def send_bod_new_job_email(
    manager_email: str,
    project_name: str,
    pdf_filename: str,
    cover_filename: str = None,
    is_fastrack: bool = False,
    fastrack_date: str = None,
    fastrack_note: str = None,
    pdf_zero_kb: bool = False,
):
    subject = _format_bod_subject(f"Books on Demand - Action Required: New Project Ingested [{project_name}]")

    # The PDF is 0 KB: the job is put on Hold in Add job until a corrected PDF is uploaded
    zero_kb_line_txt = ""
    zero_kb_html = ""
    if pdf_zero_kb:
        zero_kb_line_txt = "\n- PDF Status: 0 KB (PDF is empty). Job is on Hold in Add job until the corrected PDF is uploaded."
        zero_kb_html = (
            '<p style="margin: 5px 0 0 0;"><strong style="color: #b91c1c;">PDF Status:</strong> '
            '<span style="color: #b91c1c; font-weight: bold;">0 KB (PDF is empty)</span> '
            '&mdash; job is on <strong>Hold</strong> in Add job until the corrected PDF is uploaded.</p>'
        )

    # Fastrack is set when the CSV priority is Y (or the job was created as Fastrack)
    fastrack_line_txt = ""
    fastrack_html = ""
    if is_fastrack:
        fastrack_date_txt = f" (expected by {fastrack_date})" if fastrack_date else ""
        note_txt = f"\n- Note: {fastrack_note}" if fastrack_note else ""
        fastrack_line_txt = f"\n- Priority: FASTRACK{fastrack_date_txt}{note_txt}"
        note_html = (
            f'<p style="margin: 3px 0 0 0; font-size: 12px; color: #555;"><em>Note: {fastrack_note}</em></p>'
            if fastrack_note else ""
        )
        fastrack_html = (
            f'<p style="margin: 5px 0 0 0;"><strong style="color: #b45309;">Priority:</strong> '
            f'<span style="color: #b45309; font-weight: bold;">FASTRACK</span>'
            f'{" — expected by " + fastrack_date if fastrack_date else ""}</p>'
            f'{note_html}'
        )
    
    cover_line_txt = f"\n- Cover Image: {cover_filename}" if cover_filename else ""
    cover_line_html = f'<p style="margin: 5px 0 0 0;"><strong>Cover Image:</strong> {cover_filename}</p>' if cover_filename else ''

    text_body = f"""Hello,

A new Books on Demand project has been successfully ingested into the system and requires assignment.

Project Details:
- Project Name: {project_name}
- Source File: {pdf_filename}{cover_line_txt}{fastrack_line_txt}{zero_kb_line_txt}

Please log in to Inkflow to assign this project to a team member to begin the Production stage.

Best regards,
S4Carlisle Automated System
"""

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">New Project Assignment Required</h2>
        <p>Hello,</p>
        <p>A new Books on Demand project has been successfully ingested into the system and requires assignment.</p>
        
        <div style="background-color: #f8f9fa; border-left: 4px solid #0056b3; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 8px 0;"><strong>Project Name:</strong> {project_name}</p>
            <p style="margin: 0 0 8px 0;"><strong>Source File:</strong> {pdf_filename}</p>
            {cover_line_html}
            {fastrack_html}
            {zero_kb_html}
        </div>
        
        <p>Please log in to Inkflow to assign this project to a team member so they can begin the Production stage.</p>
        
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    send_email(manager_email, subject, text_body, html_body)


def send_bod_qc_ready_email(manager_email: str, project_name: str, epub_filename: str):
    subject = _format_bod_subject(f"Books on Demand - Action Required: Project Ready for QC [{project_name}]")
    
    text_body = f"""Hello,

The Production stage for the following Books on Demand project has been completed. The generated EPUB is now ready for Quality Control (QC).

Project Details:
- Project Name: {project_name}
- EPUB File: {epub_filename}

Please log in to Inkflow to assign this project to a QC specialist.

Best regards,
S4Carlisle Automated System
"""

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">Project Ready for QC</h2>
        <p>Hello,</p>
        <p>The Production stage for the following Books on Demand project has been completed. The generated EPUB is now ready for Quality Control (QC).</p>
        
        <div style="background-color: #f8f9fa; border-left: 4px solid #28a745; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 10px 0;"><strong>Project Name:</strong> {project_name}</p>
            <p style="margin: 0;"><strong>EPUB File:</strong> {epub_filename}</p>
        </div>
        
        <p>Please log in to Inkflow to assign this project to a QC specialist.</p>
        
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    send_email(manager_email, subject, text_body, html_body)


def send_bod_bulk_dispatch_summary_email(
    recipient_email: str,
    dispatched_jobs: list[dict],
    dispatch_mode: str = "FTP",
    delivery_path: str = "",
    customer_contact: str = "",
    cc_emails: list[str] | None = None,
):
    """Send 1 combined summary email to the customer for a bulk dispatch batch."""
    if not recipient_email or not dispatched_jobs:
        return False

    import os
    from datetime import datetime
    from app.domains.books_on_demand.config import BOD_TIMEZONE, BOD_REPORT_DATE_FORMAT

    contact = (customer_contact or os.getenv("BOD_CUSTOMER_CONTACT") or "Customer").strip()
    date_str = datetime.now(BOD_TIMEZONE).strftime(BOD_REPORT_DATE_FORMAT)
    subject = _format_bod_subject("Books on Demand - Dispatch Summary")
    title_phrase = "title has" if len(dispatched_jobs) == 1 else "titles have"

    lines = [
        f"- ISBN: {j.get('isbn') or '-'} | Title: {j.get('title') or j.get('project_name') or '-'} | Pages: {j.get('pages') if j.get('pages') is not None else '-'}"
        for j in dispatched_jobs
    ]
    path_line_text = f"\nFTP Path: {delivery_path}\n" if delivery_path else "\n"
    text_body = (
        f"Books on Demand – Dispatch Summary (Date: {date_str})\n\n"
        f"Dear {contact},\n\n"
        f"The following {title_phrase} been dispatched via {dispatch_mode}:\n"
        f"{path_line_text}\n"
        + "\n".join(lines)
        + "\n\nBest regards,\nS4Carlisle Automated System\n"
    )

    def _render_notes_html(job_dict: dict) -> str:
        notes = job_dict.get("delivery_notes") or []
        if not notes:
            return "-"
        items = "".join(
            f"<li style='margin-bottom: 2px;'>{str(n.get('text') or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')}"
            + (f" <span style='color:#64748b;'>[{n.get('image_filename')}]</span>" if n.get("image_filename") else "")
            + "</li>"
            for n in notes
            if n.get("text") or n.get("image_filename")
        )
        return f"<ul style='margin:0; padding-left:16px;'>{items}</ul>" if items else "-"

    rows_html = "".join(
        f"<tr>"
        f"<td style=\"padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; vertical-align: top;\">{j.get('isbn') or '-'}</td>"
        f"<td style=\"padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; vertical-align: top; word-break: break-word;\">{j.get('title') or j.get('project_name') or '-'}</td>"
        f"<td style=\"padding: 8px 10px; border: 1px solid #e2e8f0; text-align: center; vertical-align: top;\">{j.get('pages') if j.get('pages') is not None else '-'}</td>"
        f"<td style=\"padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; vertical-align: top; word-break: break-word; overflow-wrap: anywhere;\">{_render_notes_html(j)}</td>"
        f"</tr>"
        for j in dispatched_jobs
    )
    subtitle_text = f"FTP Path: {delivery_path}" if delivery_path else f"Dispatch Mode: {dispatch_mode}"
    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; background-color: #f4f6f9; margin: 0; padding: 20px;">
        <div style="max-width: 700px; margin: 0 auto; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; overflow: hidden;">
          <table style="width: 100%; border-collapse: collapse; background-color: #1e3a8a;" bgcolor="#1e3a8a">
            <tr>
              <td style="vertical-align: middle; padding: 18px 24px; background-color: #1e3a8a;" bgcolor="#1e3a8a">
                <div style="font-size: 20px; font-weight: bold; color: #ffffff; margin: 0;">Books on Demand – Dispatch Summary</div>
                <div style="font-size: 13px; color: #dbeafe; margin-top: 4px;">{subtitle_text}</div>
              </td>
              <td style="vertical-align: middle; text-align: right; white-space: nowrap; padding: 18px 24px; background-color: #1e3a8a;" bgcolor="#1e3a8a">
                <span style="display: inline-block; background-color: #3b5998; color: #ffffff; font-size: 12px; font-weight: bold; padding: 6px 12px; border-radius: 4px;">Date: {date_str}</span>
              </td>
            </tr>
          </table>
          <div style="padding: 20px 24px;">
            <p style="margin-top: 0;">Dear {contact},</p>
            <p>The following {title_phrase} been dispatched via {dispatch_mode}:</p>
            <table style="width: 100%; table-layout: fixed; border-collapse: collapse; margin: 16px 0; font-size: 14px;">
              <thead>
                <tr style="background-color: #f8fafc;">
                  <th style="width: 19%; padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; color: #1e293b;">ISBN</th>
                  <th style="width: 24%; padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; color: #1e293b;">Title</th>
                  <th style="width: 10%; padding: 8px 10px; border: 1px solid #e2e8f0; text-align: center; color: #1e293b;">Pages</th>
                  <th style="width: 47%; padding: 8px 10px; border: 1px solid #e2e8f0; text-align: left; color: #1e293b;">Delivery Notes</th>
                </tr>
              </thead>
              <tbody>
                {rows_html}
              </tbody>
            </table>
            <p style="color: #64748b; font-size: 13px; margin-bottom: 0;">Best regards,<br/>S4Carlisle Automated System</p>
          </div>
        </div>
      </body>
    </html>
    """
    attachments: list[dict] = []
    for j in dispatched_jobs:
        notes_dir = j.get("delivery_notes_dir")
        if not notes_dir:
            continue
        for n in (j.get("delivery_notes") or []):
            saved = n.get("saved_filename")
            if not saved:
                continue
            img_path = os.path.join(notes_dir, os.path.basename(saved))
            if os.path.isfile(img_path):
                import mimetypes
                ctype, _ = mimetypes.guess_type(img_path)
                maintype, subtype = (ctype.split("/", 1) if ctype and "/" in ctype else ("image", "png"))
                with open(img_path, "rb") as f:
                    attachments.append({
                        "content": f.read(),
                        "filename": n.get("image_filename") or os.path.basename(img_path),
                        "maintype": maintype,
                        "subtype": subtype,
                    })

    resolved_cc = cc_emails if cc_emails is not None else _bod_cc_emails()
    return bool(send_email(recipient_email, subject, text_body, html_body, cc_emails=resolved_cc, attachments=attachments or None))


def send_bod_job_completed_email(manager_email: str, project_name: str, epub_filename: str):
    subject = _format_bod_subject(f"Books on Demand - Project Completed [{project_name}]")
    
    text_body = f"""Hello,

The Books on Demand project has successfully passed Quality Control (QC) and is now marked as Completed (Archived). The final EPUB has been scheduled for FTP delivery.

Project Details:
- Project Name: {project_name}
- EPUB File: {epub_filename}

No further action is required for this project in Inkflow.

Best regards,
S4Carlisle Automated System
"""

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">Project Completed</h2>
        <p>Hello,</p>
        <p>The Books on Demand project has successfully passed Quality Control (QC) and is now marked as Completed (Archived). The final EPUB has been scheduled for FTP delivery.</p>
        
        <div style="background-color: #f8f9fa; border-left: 4px solid #17a2b8; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 10px 0;"><strong>Project Name:</strong> {project_name}</p>
            <p style="margin: 0;"><strong>EPUB File:</strong> {epub_filename}</p>
        </div>
        
        <p>No further action is required for this project in Inkflow.</p>
        
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    send_email(manager_email, subject, text_body, html_body)


def send_bod_ready_to_dispatch_email(manager_email: str, project_name: str, epub_filename: str):
    subject = _format_bod_subject(f"Books on Demand - Ready to Dispatch [{project_name}]")
    
    text_body = f"""Hello,

The Books on Demand project has completed Quality Control (QC) and is now moved to Ready to Dispatch.

Project Details:
- Project Name: {project_name}
- EPUB File: {epub_filename}

This job has been automatically assigned to you for final package inspection and FTP dispatch.

Best regards,
S4Carlisle Automated System
"""

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">Project Ready to Dispatch</h2>
        <p>Hello,</p>
        <p>The Books on Demand project has completed Quality Control (QC) and has moved to <strong>Ready to Dispatch</strong>.</p>
        
        <div style="background-color: #f8f9fa; border-left: 4px solid #10b981; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 10px 0;"><strong>Project Name:</strong> {project_name}</p>
            <p style="margin: 0;"><strong>EPUB File:</strong> {epub_filename}</p>
        </div>
        
        <p>This job has been automatically assigned to you for final package inspection and FTP dispatch.</p>
        
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    send_email(manager_email, subject, text_body, html_body)



def send_bod_fastrack_alert_email(
    manager_email: str,
    project_name: str,
    pdf_filename: str,
    expected_date: str,
    due_date: Optional[str] = None
):
    subject = _format_bod_subject(f"Books on Demand - Action Required: Project Marked as Fastrack [{project_name or pdf_filename}]")
    
    text_body = f"""Hello,

The customer has enabled Fastrack priority for the following Books on Demand project.

Project Details:
- Project Name: {project_name or '-'}
- Source PDF: {pdf_filename}
- Fastrack Requested Date: {expected_date}
- Due Date: {due_date or 'Not specified'}

Please prioritize production and QC to meet the customer's expected date.

Best regards,
S4Carlisle Automated System
"""

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">Project Marked as Fastrack</h2>
        <p>Hello,</p>
        <p>The customer has enabled <strong>Fastrack</strong> priority for the following Books on Demand project.</p>
        
        <div style="background-color: #f8f9fa; border-left: 4px solid #f59e0b; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 10px 0;"><strong>Project Name:</strong> {project_name or '-'}</p>
            <p style="margin: 0 0 10px 0;"><strong>Source PDF:</strong> {pdf_filename}</p>
            <p style="margin: 0 0 10px 0; color: #b45309;"><strong>Fastrack Requested Date:</strong> {expected_date}</p>
            <p style="margin: 0;"><strong>Due Date:</strong> {due_date or 'Not specified'}</p>
        </div>
        
        <p>Please review the job on the Inkflow BOD dashboard and coordinate with the team to meet the requested timeline.</p>
        
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    send_email(manager_email, subject, text_body, html_body)


def _build_bod_email_row_values(idx: int, r: dict, report_date_str: str) -> dict:
    """Normalize one BOD receipt/acknowledgement row for plain text, HTML, and Excel."""
    from app.domains.books_on_demand.config import to_bod_language_code

    return {
        "s_no": idx,
        "rec_date": r.get("rec_date") or r.get("date") or report_date_str,
        "eisbn": r.get("eisbn") or "-",
        "isbn": r.get("isbn") or r.get("pisbn") or "-",
        "title": r.get("title") or "-",
        "pages": r.get("pages") or "-",
        "version": r.get("version") or "-",
        "file_size_kb": r.get("file_size_kb") or "-",
        "language": to_bod_language_code(r.get("language")) or "-",
        "book": r.get("book") or "Not Received",
        "cover": r.get("cover") or "Not Received",
        "alt_text": r.get("alt_text") or "Not Received",
        "remarks": r.get("remarks") or "-",
    }


def _bod_cc_emails() -> Optional[list]:
    """CC recipients for BOD receipt/acknowledgement emails, from BOD_CC_EMAILS (comma-separated)."""
    raw = getattr(get_settings(), "BOD_CC_EMAILS", "") or ""
    cc = [e.strip() for e in raw.split(",") if e.strip()]
    return cc or None


def _send_bod_receipt_table_email(
    *,
    manager_email: str,
    report_date_str: str,
    summary_rows: list[dict],
    subject: str,
    header_title: str,
    header_subtitle: str,
    sheet_title: str,
    excel_filename: str,
    excel_banner_title: str | None = None,
    empty_message: str = "No files or CSV entries to report.",
    include_date_col: bool = True,
):
    """
    Shared HTML + plain-text + Excel summary table sender for BOD receipt/CSV acknowledgement emails.
    """
    all_cols = [
        ("s_no", "S. No.", "S. No.", "center"),
        ("rec_date", "Rec. Date", "Rec. Date", "center"),
        ("eisbn", "ISBN-eBook", "ISBN-eBook", "left"),
        ("isbn", "ISBN Print", "ISBN Print", "left"),
        ("title", "Titel", "Titel", "left"),
        ("language", "Sprache", "Sprache", "left"),
        ("version", "Version", "Version", "center"),
        ("pages", "Pages", "Pages", "center"),
        ("file_size_kb", "File Size (KB)", "File Size (KB)", "right"),
        ("book", "Book", "Book", "center"),
        ("cover", "Cover", "Cover", "center"),
        ("alt_text", "Alt Text", "Alt Text", "center"),
        ("remarks", "Remarks", "Remarks", "left"),
    ]
    cols = [c for c in all_cols if include_date_col or c[0] != "rec_date"]
    normalized_rows = [
        _build_bod_email_row_values(idx, r, report_date_str)
        for idx, r in enumerate(summary_rows, start=1)
    ]

    text_rows = []
    text_rows.append(f"{header_title} - Report Generated: {report_date_str}\n")
    text_rows.append(" | ".join(c[2] for c in cols))
    text_rows.append("-" * (160 if include_date_col else 145))

    html_thead_cells = "".join(
        f'<th class="sticky-th" bgcolor="#f8fafc" style="position: sticky; top: 0; z-index: 2; background-color: #f8fafc; color: #475569; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; padding: 12px; border-bottom: 2px solid #e2e8f0; text-align: {align}; white-space: nowrap;">{html_label}</th>'
        for _, html_label, _, align in cols
    )

    html_table_rows = ""
    for row_values in normalized_rows:
        idx = row_values["s_no"]
        remarks = str(row_values["remarks"])
        remarks_lower = remarks.lower()
        if "duplicate" in remarks_lower:
            badge_style = "display: inline-block; background-color: #ffedd5; color: #9a3412; padding: 3px 8px; border-radius: 4px; font-weight: 600; font-size: 11px;"
        elif "not received" in remarks_lower:
            badge_style = "display: inline-block; background-color: #fee2e2; color: #991b1b; padding: 3px 8px; border-radius: 4px; font-weight: 600; font-size: 11px;"
        elif "cover" in remarks_lower and "missing" in remarks_lower:
            badge_style = "display: inline-block; background-color: #fef3c7; color: #92400e; padding: 3px 8px; border-radius: 4px; font-weight: 600; font-size: 11px;"
        elif "and cover received" in remarks_lower:
            badge_style = "display: inline-block; background-color: #d1fae5; color: #065f46; padding: 3px 8px; border-radius: 4px; font-weight: 600; font-size: 11px;"
        elif "not listed in csv" in remarks_lower or "not in csv" in remarks_lower:
            badge_style = "display: inline-block; background-color: #e0e7ff; color: #3730a3; padding: 3px 8px; border-radius: 4px; font-weight: 600; font-size: 11px;"
        else:
            badge_style = "display: inline-block; background-color: #f3f4f6; color: #3730a3; padding: 3px 8px; border-radius: 4px; font-size: 11px;" if remarks != "-" else "display: inline-block; background-color: #f3f4f6; color: #374151; padding: 3px 8px; border-radius: 4px; font-size: 11px;"

        row_bg = "#ffffff" if idx % 2 != 0 else "#f9fafb"
        text_rows.append(" | ".join(str(row_values[key]) for key, _, _, _ in cols))

        td_cells = []
        for key, _, _, align in cols:
            val = row_values[key]
            align_css = f" text-align: {align};" if align != "left" else ""
            if key == "rec_date":
                td_cells.append(f'<td style="padding: 10px 12px;{align_css} font-size: 12px; color: #4b5563; white-space: nowrap;">{val}</td>')
            elif key in ("eisbn", "isbn"):
                td_cells.append(f'<td style="padding: 10px 12px; font-size: 12px; font-weight: 600; color: #111827; white-space: nowrap;">{val}</td>')
            elif key == "title":
                td_cells.append(f'<td style="padding: 10px 12px; font-size: 12px; color: #1f2937;">{val}</td>')
            elif key == "remarks":
                td_cells.append(f'<td style="padding: 10px 12px; font-size: 12px;"><span style="{badge_style}">{val}</span></td>')
            else:
                td_cells.append(f'<td style="padding: 10px 12px;{align_css} font-size: 12px; color: #4b5563;">{val}</td>')

        html_table_rows += f"""
        <tr style="background-color: {row_bg}; border-bottom: 1px solid #e5e7eb;">
          {''.join(td_cells)}
        </tr>
        """

    if not summary_rows:
        text_rows.append(empty_message)
        html_table_rows = f"""
        <tr>
          <td colspan="{len(cols)}" style="padding: 20px; text-align: center; color: #6b7280; font-size: 13px;">{empty_message}</td>
        </tr>
        """
    else:
        total_pages = sum(int(r.get("pages") or 0) for r in summary_rows if str(r.get("pages") or "").isdigit())
        pages_idx = next((i for i, (k, _, _, _) in enumerate(cols) if k == "pages"), 0)
        rem_cols = len(cols) - pages_idx - 1
        total_cells = (
            (f'<td colspan="{pages_idx}" style="padding: 8px 10px; border: 1px solid #cbd5e1; border-top: 2px solid #94a3b8; background-color: #f8fafc; font-weight: 700; font-size: 12px; text-align: right; color: #1e293b;">Total Pages</td>' if pages_idx > 0 else "")
            + f'<td style="padding: 8px 10px; border: 1px solid #cbd5e1; border-top: 2px solid #94a3b8; background-color: #f8fafc; font-weight: 700; font-size: 12px; text-align: center; color: #1e293b;">{total_pages:,}</td>'
            + (f'<td colspan="{rem_cols}" style="padding: 8px 10px; border: 1px solid #cbd5e1; border-top: 2px solid #94a3b8; background-color: #f8fafc;"></td>' if rem_cols > 0 else "")
        )
        html_table_rows += f"<tr>{total_cells}</tr>"

    text_body = "\n".join(text_rows) + "\n\nBest regards,\nS4Carlisle Automated System"

    html_body = f"""
    <!DOCTYPE html>
    <html>
      <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <meta http-equiv="X-UA-Compatible" content="IE=edge">
        <style>
          body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #1f2937; margin: 0; padding: 24px; background-color: #f3f4f6; -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }}
          .table-wrapper {{ width: 100%; max-width: 100%; max-height: 520px; overflow: auto; -webkit-overflow-scrolling: touch; }}
          .sticky-th {{ position: -webkit-sticky; position: sticky; top: 0; z-index: 2; background-color: #f8fafc; }}
          @media only screen and (max-width: 640px) {{
            .email-body {{ padding: 8px !important; }}
            .header-pad {{ padding: 14px 16px !important; }}
            .header-stack {{ display: block !important; width: 100% !important; text-align: left !important; padding: 0 !important; }}
            .header-date-cell {{ display: block !important; width: 100% !important; text-align: left !important; padding: 10px 0 0 0 !important; }}
            .header-title {{ font-size: 17px !important; }}
            .content-pad {{ padding: 12px !important; }}
            .footer-pad {{ padding: 12px 16px !important; text-align: left !important; }}
          }}
        </style>
      </head>
      <body class="email-body" style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #1f2937; margin: 0; padding: 24px; background-color: #f3f4f6; -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%;">
        <!--[if mso]><table role="presentation" width="1100" align="center" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width: 100%; max-width: 1100px; table-layout: fixed; margin: 0 auto; background-color: #ffffff; border: 1px solid #e5e7eb; border-radius: 8px; border-collapse: collapse;">
          <tr>
            <td class="header-pad" bgcolor="#1e3a8a" style="background-color: #1e3a8a; color: #ffffff; padding: 20px 28px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width: 100%; border-collapse: collapse; border: none;">
                <tr>
                  <td class="header-stack" bgcolor="#1e3a8a" style="background-color: #1e3a8a; border: none; padding: 0; vertical-align: middle;">
                    <h1 class="header-title" style="margin: 0; font-size: 20px; font-weight: 700; letter-spacing: 0.5px; color: #ffffff; line-height: 1.3;">{header_title}</h1>
                    <p style="margin: 4px 0 0 0; font-size: 13px; color: #bfdbfe; line-height: 1.4;">{header_subtitle}</p>
                  </td>
                  <td class="header-date-cell" bgcolor="#1e3a8a" style="background-color: #1e3a8a; border: none; padding: 0 0 0 16px; text-align: right; vertical-align: middle; white-space: nowrap;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" style="border-collapse: collapse; display: inline-table;">
                      <tr>
                        <td bgcolor="#33509d" style="background-color: #33509d; color: #ffffff; padding: 6px 12px; border-radius: 4px; font-size: 13px; font-weight: 600; white-space: nowrap;">Date: {report_date_str}</td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td class="content-pad" style="padding: 20px 24px; background-color: #ffffff;">
              <div class="table-wrapper" style="width: 100%; max-width: 100%; max-height: 520px; overflow: auto; -webkit-overflow-scrolling: touch;">
                <table width="100%" cellpadding="0" cellspacing="0" style="width: 100%; min-width: 720px; border-collapse: collapse; text-align: left;">
                  <thead>
                    <tr>
                      {html_thead_cells}
                    </tr>
                  </thead>
                  <tbody>
                    {html_table_rows}
                  </tbody>
                </table>
              </div>
            </td>
          </tr>
          <tr>
            <td class="footer-pad" bgcolor="#f8fafc" style="padding: 16px 28px; background-color: #f8fafc; border-top: 1px solid #e5e7eb; font-size: 12px; color: #64748b; text-align: right;">
              Generated automatically by <strong>S4Carlisle Automated System</strong>
            </td>
          </tr>
        </table>
        <!--[if mso]></td></tr></table><![endif]-->
      </body>
    </html>
    """

    attachments = []
    try:
        import io
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title[:31]

        num_cols = len(cols)
        last_col_letter = openpyxl.utils.get_column_letter(num_cols)
        banner_text = excel_banner_title or header_title

        thin_black = Side(style="thin", color="000000")
        med_black = Side(style="medium", color="000000")
        thin_white = Side(style="thin", color="FFFFFF")

        banner_fill = PatternFill(start_color="D8E4BC", end_color="D8E4BC", fill_type="solid")
        banner_font = Font(name="Calibri", size=14, bold=True, color="000000")
        header_fill = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        data_font = Font(name="Calibri", size=10, color="000000")

        # Row 1: Merged sage-green title banner across all table columns
        ws.append([banner_text] + [""] * (num_cols - 1))
        ws.merge_cells(f"A1:{last_col_letter}1")
        ws.row_dimensions[1].height = 28
        for col_num in range(1, num_cols + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = banner_fill
            cell.font = banner_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = Border(
                left=med_black if col_num == 1 else None,
                right=med_black if col_num == num_cols else None,
                top=med_black,
                bottom=med_black,
            )

        # Row 2: Navy-blue column header row
        headers = [excel_label for _, _, excel_label, _ in cols]
        ws.append(headers)
        ws.row_dimensions[2].height = 22
        for col_num in range(1, num_cols + 1):
            cell = ws.cell(row=2, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = Border(
                left=med_black if col_num == 1 else thin_white,
                right=med_black if col_num == num_cols else thin_white,
                top=med_black,
                bottom=med_black if not normalized_rows else thin_black,
            )

        # Rows 3..N: Data rows directly beneath headers
        last_data_row = 2 + len(normalized_rows)
        for idx, row_values in enumerate(normalized_rows, start=1):
            current_row = 2 + idx
            row_data = []
            for key, _, _, _ in cols:
                val = row_values[key]
                if key in ("pages", "version", "file_size_kb") and isinstance(val, str) and val.isdigit():
                    row_data.append(int(val))
                else:
                    row_data.append(val)
            ws.append(row_data)

            for col_num, (key, _, _, _) in enumerate(cols, start=1):
                cell = ws.cell(row=current_row, column=col_num)
                cell.font = data_font
                if key in ("eisbn", "isbn"):
                    cell.number_format = "@"
                cell_align = "left" if key == "title" else "center"
                cell.alignment = Alignment(horizontal=cell_align, vertical="center")
                cell.border = Border(
                    left=med_black if col_num == 1 else thin_black,
                    right=med_black if col_num == num_cols else thin_black,
                    top=thin_black,
                    bottom=med_black if current_row == last_data_row else thin_black,
                )

        if summary_rows:
            total_pages = sum(int(r.get("pages") or 0) for r in summary_rows if str(r.get("pages") or "").isdigit())
            pages_idx = next((i for i, (k, _, _, _) in enumerate(cols) if k == "pages"), 0)
            total_row = [
                total_pages if key == "pages" else ("Total Pages" if idx == 0 else "")
                for idx, (key, _, _, _) in enumerate(cols)
            ]
            ws.append(total_row)
            total_row_idx = ws.max_row
            if pages_idx > 1:
                ws.merge_cells(start_row=total_row_idx, start_column=1, end_row=total_row_idx, end_column=pages_idx)
            for col_num in range(1, num_cols + 1):
                c = ws.cell(row=total_row_idx, column=col_num)
                c.font = Font(bold=True)
                c.alignment = Alignment(horizontal="right" if col_num == 1 else "center", vertical="center")
                c.border = Border(
                    left=med_black if col_num == 1 else thin_black,
                    right=med_black if col_num == num_cols else thin_black,
                    top=thin_black,
                    bottom=med_black,
                )

        # Auto-fit column widths based on header + data rows (excluding merged banner row 1)
        for col_num in range(1, num_cols + 1):
            col_letter = openpyxl.utils.get_column_letter(col_num)
            max_len = max(
                len(str(ws.cell(row=r_idx, column=col_num).value or ""))
                for r_idx in range(2, last_data_row + 1)
            )
            ws.column_dimensions[col_letter].width = max(max_len + 4, 10)

        excel_buffer = io.BytesIO()
        wb.save(excel_buffer)
        excel_bytes = excel_buffer.getvalue()

        attachments.append({
            "content": excel_bytes,
            "filename": excel_filename,
            "maintype": "application",
            "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        })
    except Exception as exc:
        logger.error(f"Failed to generate Excel attachment for {header_title}: {exc}")

    send_email(manager_email, _format_bod_subject(subject), text_body, html_body, cc_emails=_bod_cc_emails(), attachments=attachments)


def send_bod_daily_receipt_summary_email(
    manager_email: str,
    report_date_str: str,
    summary_rows: list[dict]
):
    """
    Sends the daily Books on Demand Job Receipt Summary email (e.g. at 6:30 PM).
    """
    from datetime import datetime

    clean_date = report_date_str.replace('/', '-')
    try:
        parsed_dt = datetime.strptime(report_date_str, "%m/%d/%Y")
        banner_date = parsed_dt.strftime("%d-%m-%Y")
        iso_date_label = parsed_dt.strftime("%Y-%m-%d")
    except Exception:
        banner_date = clean_date
        iso_date_label = clean_date

    _send_bod_receipt_table_email(
        manager_email=manager_email,
        report_date_str=report_date_str,
        summary_rows=summary_rows,
        subject=f"Books on Demand \u2013 Job Receipt Summary ({iso_date_label})",
        header_title="Books on Demand \u2013 Job Receipt Summary",
        header_subtitle=f"Daily job receipt summary ({iso_date_label})",
        sheet_title="Job Receipt Summary",
        excel_filename=f"Books_on_Demand_Job_Receipt_Summary_{iso_date_label}.xlsx",
        excel_banner_title=f"BOD JOB RECEIPT SUMMARY - {banner_date}",
        empty_message="No jobs to report.",
        include_date_col=True,
    )


def send_bod_csv_fetch_acknowledgement_email(
    manager_email: str,
    csv_filename: str,
    report_date_str: str,
    summary_rows: list[dict]
):
    """
    Sends an immediate Job Receipt Acknowledgement Summary email when a manifest batch
    is fetched, matching entries against received book and cover files.
    """
    import re
    from datetime import datetime

    date_match = re.search(r"(\d{4})[_-](\d{2})[_-](\d{2})", csv_filename or "")
    if date_match:
        ack_date_label = f"{date_match.group(1)}-{date_match.group(2)}-{date_match.group(3)}"
    else:
        try:
            ack_date_label = datetime.strptime(report_date_str, "%m/%d/%Y").strftime("%Y-%m-%d")
        except Exception:
            ack_date_label = report_date_str.replace("/", "-")

    title_text = f"Books on Demand \u2013 Job Receipt Acknowledgement Summary ({ack_date_label})"
    _send_bod_receipt_table_email(
        manager_email=manager_email,
        report_date_str=report_date_str,
        summary_rows=summary_rows,
        subject=title_text,
        header_title="Books on Demand \u2013 Job Receipt Acknowledgement Summary",
        header_subtitle=f"Manifest: {csv_filename}",
        sheet_title="Job Receipt Acknowledgement",
        excel_filename=f"Books_on_Demand_Job_Receipt_Acknowledgement_Summary_{ack_date_label}.xlsx",
        excel_banner_title=title_text,
        empty_message="No jobs to report.",
        include_date_col=False,
    )


def send_bod_customer_queries_email(customer_email: str, project_name: str, queries: list[dict]) -> bool:
    """
    Email the customer the queries for a BOD job. Each item has 'query_reason' (the check) and 'finding'
    (the team's finding). Returns True if the send succeeded.
    """
    subject = _format_bod_subject(f"Books on Demand - Queries for your review [{project_name}]")
    blocks = []
    for idx, q in enumerate(queries, start=1):
        query_text = str(q.get("query_reason") or "")
        finding = str(q.get("finding") or "").strip()
        block = f"{idx}. {query_text}"
        if finding:
            block += f"\n   Query: {finding}"
        blocks.append(block)
    text_body = (
        "Hello,\n\n"
        "Please review the following queries for your Books on Demand project and reply to each one in Inkflow.\n\n"
        f"Project: {project_name}\n\n"
        + "\n\n".join(blocks)
        + "\n\nBest regards,\nS4Carlisle Automated System\n"
    )

    def _esc(value: str) -> str:
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    items_html = ""
    for q in queries:
        query_text = _esc(str(q.get("query_reason") or ""))
        finding = _esc(str(q.get("finding") or "").strip())
        finding_html = f'<div style="margin-top: 4px;"><strong>Query:</strong> {finding}</div>' if finding else ""
        items_html += f'<li style="margin-bottom: 12px;"><div>{query_text}</div>{finding_html}</li>'

    html_body = f"""
    <html>
      <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6; max-width: 600px; margin: 0 auto; padding: 20px;">
        <h2 style="color: #2c3e50;">Queries for your review</h2>
        <p>Hello,</p>
        <p>Please review the following queries for your Books on Demand project and reply to each one in Inkflow.</p>
        <div style="background-color: #f8f9fa; border-left: 4px solid #f59e0b; padding: 15px; margin: 20px 0;">
            <p style="margin: 0 0 10px 0;"><strong>Project:</strong> {_esc(project_name)}</p>
            <ol style="margin: 0; padding-left: 20px;">{items_html}</ol>
        </div>
        <hr style="border: none; border-top: 1px solid #eaeaea; margin: 30px 0 20px 0;">
        <p style="font-size: 12px; color: #777; margin: 0;">Best regards,<br><strong>S4Carlisle Automated System</strong></p>
      </body>
    </html>
    """
    return bool(send_email(customer_email, subject, text_body, html_body))
