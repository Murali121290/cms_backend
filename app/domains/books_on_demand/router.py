from fastapi import APIRouter, Body, Depends, HTTPException, UploadFile, File, BackgroundTasks, Form, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from typing import List, Dict, Any, Optional
import json
import os
import re
import shutil
import logging
import mimetypes
from urllib.parse import quote
from datetime import datetime, timezone, timedelta
import zoneinfo

LOCAL_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")

def get_local_now() -> datetime:
    """Returns the current datetime in the local timezone (Asia/Kolkata)."""
    return datetime.now(LOCAL_TZ)

def get_local_iso() -> str:
    """Returns the current local ISO timestamp with timezone."""
    return get_local_now().isoformat()


from app.database import get_db, SessionLocal
from app.domains.books_on_demand.models import BodJob, BodCsvEntry
from app.domains.books_on_demand.services.ftp_service import BodFtpService
from app.domains.books_on_demand.utils import (
    calculate_bod_due_date,
    calculate_bod_fastrack_date,
    generate_bod_history_csv,
)
from app.domains.notifications.email_service import (
    send_bod_customer_queries_email,
    send_bod_qc_ready_email,
    send_bod_new_job_email,
    send_bod_job_completed_email,
    send_bod_bulk_dispatch_summary_email,
    send_bod_ready_to_dispatch_email,
    send_bod_fastrack_alert_email
)
from pydantic import BaseModel
from app.domains.auth.security import get_current_user_from_cookie
from app.core.config import get_settings
from app.domains.books_on_demand.config import (
    BOD_DEFAULT_STAGES_CSV,
    BOD_DELETE_ROLES,
    BOD_FASTRACK_ROLES,
    BOD_ROLE_STAGE_ACCESS,
    BOD_AUTO_QUERY_STAGE,
    BOD_AUTO_QUERY_TYPE,
    BOD_QUERY_CATALOG,
)

def _resolve_delivery_subdir_fmt(job, settings) -> str:
    """Use Correction_%Y_%m_%d for revised/reopened dispatches, else BOD_FTP_DELIVERY_SUBDIR_FORMAT."""
    if job is not None and (
        (getattr(job, "reopen_count", 0) or 0) > 0
        or bool(getattr(job, "reopen_history", None))
    ):
        return "Correction_%Y_%m_%d"
    return (getattr(settings, "BOD_FTP_DELIVERY_SUBDIR_FORMAT", "dispatch_%Y_%m_%d") or "").strip()


router = APIRouter()
logger = logging.getLogger(__name__)


def _extract_isbn_digits_from_text(candidate: str | None) -> str:
    """Extract 10- or 13-digit ISBN (preferring prefix before '_') from a filename or project name."""
    text_val = (candidate or "").strip()
    if not text_val:
        return ""
    stem = os.path.basename(text_val).rsplit(".", 1)[0]
    if "_" in stem:
        prefix = stem.split("_", 1)[0].strip()
        if prefix.isdigit() and len(prefix) in (10, 13):
            return prefix
    m_isbn = re.search(r"(\d{10,13})", text_val)
    return m_isbn.group(1) if m_isbn else ""


def _resolve_job_isbn(job: BodJob) -> str:
    """Resolve the canonical 10/13-digit ISBN string for a BOD job (DB isbn > PDF filename/project name > stem)."""
    isbn = (getattr(job, "isbn", None) or "").strip()
    if isbn:
        return isbn
    for candidate in (job.pdf_filename, job.project_name):
        extracted = _extract_isbn_digits_from_text(candidate)
        if extracted:
            return extracted
    if job.pdf_filename:
        return job.pdf_filename.rsplit('.', 1)[0].strip()
    if job.project_name:
        return str(job.project_name).strip()
    return ""


_resolve_job_eisbn = _resolve_job_isbn


def _normalize_bod_role(value) -> str:
    return re.sub(r"[\s\-_]", "", str(value).lower())


def _bod_role_names(user) -> set:
    """Normalised role names of a user: main roles, additional roles, role, designation, access level."""
    names = set()
    for r in getattr(user, "roles", None) or []:
        name = getattr(r, "name", r)
        if isinstance(name, str):
            names.add(_normalize_bod_role(name))
    for extra in getattr(user, "additional_roles", None) or []:
        if isinstance(extra, str):
            names.add(_normalize_bod_role(extra))
    for attr in ("role", "designation", "access_level"):
        value = getattr(user, attr, None)
        if isinstance(value, str) and value:
            names.add(_normalize_bod_role(value))
    return names


def _bod_can(user, role_keys: list) -> bool:
    """Admin, or a user holding one of the given roles (from config)."""
    names = _bod_role_names(user)
    if any("admin" in n for n in names):
        return True
    return bool(names & {_normalize_bod_role(k) for k in role_keys})


def _bod_stage_access(user) -> set | None:
    """
    Stages of BOD jobs this user may see. None means no restriction (Admin/Manager or
    a user without any BOD role mapping, i.e. existing behaviour).
    """
    names = _bod_role_names(user)
    if any(("admin" in n or "manager" in n) for n in names):
        return None
    settings = get_settings()
    configured_stages = [
        st.strip() for st in (settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV).split(",") if st.strip()
    ]
    allowed = set()
    matched = False
    for role_key, stages in BOD_ROLE_STAGE_ACCESS.items():
        if role_key in names:
            matched = True
            allowed |= set(configured_stages) if stages == "ALL" else set(stages)
    return allowed if matched else None


def _bod_assignee_stages(user, configured_stages: list) -> set:
    """Stages where this user may be an assignee: all for Admin/Manager, else only stages their BOD role allows."""
    names = _bod_role_names(user)
    if any(("admin" in n or "manager" in n) for n in names):
        return set(configured_stages)
    allowed = set()
    for role_key, stages in BOD_ROLE_STAGE_ACCESS.items():
        if role_key in names:
            allowed |= set(configured_stages) if stages == "ALL" else set(stages)
    return allowed


@router.get("/assignees")
def list_bod_assignees(db: Session = Depends(get_db), current_user = Depends(get_current_user_from_cookie)):
    """Active users with BOD customer access, with the BOD stages each may be assigned to."""
    from app.domains.auth.models import User
    settings = get_settings()
    configured_stages = [
        st.strip() for st in (settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV).split(",") if st.strip()
    ]
    result = []
    for u in db.query(User).filter(User.is_active == True).all():
        if "BOD" not in (u.customer_access or []):
            continue
        result.append({
            "user_name": u.username,
            "first_name": u.first_name or "",
            "last_name": u.last_name or "",
            "stages": sorted(_bod_assignee_stages(u, configured_stages)),
        })
    return result


@router.get("/permissions")
def get_bod_permissions(current_user = Depends(get_current_user_from_cookie)):
    """What the current user may do on the BOD page (roles come from config.py)."""
    return {
        "can_delete": _bod_can(current_user, BOD_DELETE_ROLES),
        "can_fastrack": _bod_can(current_user, BOD_FASTRACK_ROLES),
    }


def _job_pdf_is_zero_kb(job: BodJob) -> bool:
    """True when the job's PDF is missing or shows as 0 KB (under 512 bytes)."""
    path = job.pdf_filepath
    return (not path) or (not os.path.exists(path)) or os.path.getsize(path) < 512


def _resolve_job_epub_version(job: BodJob) -> str:
    """EPUB version used in the file name ({ISBN}_{version}_epub_all.epub). Taken from bod_jobs.version, defaults to '1'."""
    return (getattr(job, "version", None) or "").strip() or "1"


def _mark_production_work_started(job: BodJob, db: Session, force: bool = False) -> None:
    """Mark Production stage as In Progress (pdf_downloaded=True) if the job is in Production."""
    if job.current_stage_name != "Production":
        return
    history = dict(job.stage_history) if job.stage_history else {}
    prod_data = dict(history.get("Production", {}) or {})
    if force or not prod_data.get("pdf_downloaded"):
        prod_data["pdf_downloaded"] = True
        prod_data["pdf_downloaded_at"] = datetime.now(timezone.utc).isoformat()
        history["Production"] = prod_data
        job.stage_history = history
        flag_modified(job, "stage_history")
        db.commit()


@router.get("/csv-pending")
def list_csv_pending(db: Session = Depends(get_db), current_user = Depends(get_current_user_from_cookie)):
    """CSV manifest entries whose PDF has not been received yet (no active job matched)."""
    from app.domains.books_on_demand.models import BodCsvEntry
    from app.domains.books_on_demand.tasks import _resolve_matched_job_for_csv_entry

    allowed = _bod_stage_access(current_user)
    if allowed is not None and "Add job" not in allowed:
        return {"count": 0, "items": []}

    items = []
    for entry in db.query(BodCsvEntry).order_by(BodCsvEntry.id.asc()).all():
        if _resolve_matched_job_for_csv_entry(db, entry) is not None:
            continue
        items.append({
            "id": entry.id,
            "isbn": entry.isbn,
            "eisbn": entry.eisbn,
            "title": entry.title,
            "author": entry.author,
            "language": entry.language,
            "raw_filename": entry.raw_filename,
            "source_csv_filename": entry.source_csv_filename,
            "publisher": entry.publisher,
            "bod_country": entry.bod_country,
            "type": entry.type,
            "client": entry.client,
            "version": entry.version,
            "doi": entry.doi,
            "priority": entry.priority,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
        })
    return {"count": len(items), "items": items}


@router.delete("/csv-pending/{entry_id}")
def delete_csv_pending(
    entry_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie),
):
    """Delete a CSV row that is still waiting for its PDF."""
    from app.domains.books_on_demand.models import BodCsvEntry
    from app.domains.books_on_demand.tasks import _resolve_matched_job_for_csv_entry

    entry = db.query(BodCsvEntry).filter(BodCsvEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="CSV entry not found")
    if _resolve_matched_job_for_csv_entry(db, entry) is not None:
        raise HTTPException(status_code=400, detail="CSV entry is already matched to a PDF job")
    db.delete(entry)
    db.commit()
    return {"message": "CSV entry deleted"}


@router.post("/csv-pending/{entry_id}/match")
def match_csv_pending(
    entry_id: int,
    background_tasks: BackgroundTasks,
    job_id: int = Body(..., embed=True),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie),
):
    """Attach a waiting CSV row to a PDF job that is still in 'Add job' (no CSV yet), then move it to Job Analysis."""
    from app.domains.books_on_demand.models import BodCsvEntry
    from app.domains.books_on_demand.tasks import (
        _resolve_matched_job_for_csv_entry,
        _sync_csv_metadata_to_job,
    )

    entry = db.query(BodCsvEntry).filter(BodCsvEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="CSV entry not found")
    if _resolve_matched_job_for_csv_entry(db, entry) is not None:
        raise HTTPException(status_code=400, detail="CSV entry is already matched to a PDF job")

    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.current_stage_name != "Add job":
        raise HTTPException(status_code=400, detail="Job is not waiting for a CSV")

    entry.matched_job_id = job.id
    _sync_csv_metadata_to_job(job, entry, override_language=False)
    db.commit()
    db.refresh(job)
    return _advance_job_logic(job, background_tasks, db)


@router.get("/jobs")
def list_jobs(status: str = None, db: Session = Depends(get_db), current_user = Depends(get_current_user_from_cookie)):
    """List all Books on Demand jobs with optional filtering."""
    query = db.query(BodJob).filter(BodJob.is_deleted == False)
    if status:
        query = query.filter(BodJob.status == status)
    
    jobs = query.all()

    # If user has Customer role (and not Customer Manager / Admin), show only jobs assigned to them
    user_roles = {str(r).strip().lower() for r in (getattr(current_user, "roles", None) or [])}
    if getattr(current_user, "role", None):
        user_roles.add(str(current_user.role).strip().lower())
    if "customer" in user_roles and not (user_roles & {"customer manager", "admin", "accessibility specialist manager"}):
        uname = (getattr(current_user, "username", None) or "").strip().lower()
        allowed_names = {uname} if uname else set()
        jobs = [
            j for j in jobs
            if (getattr(j, "bod_assignee", None) or "").strip().lower() in allowed_names
        ]
    allowed_stages = _bod_stage_access(current_user)
    if allowed_stages is not None:
        jobs = [j for j in jobs if j.current_stage_name in allowed_stages]
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")

    # Serialize to include client_name and deliverable readiness flags
    result = []
    for job in jobs:
        prod_info = (job.stage_history or {}).get("Production", {})
        pdf_downloaded = bool(prod_info.get("pdf_downloaded") or prod_info.get("pdf_downloaded_at"))

        has_epub = bool(job.epub_filepath and os.path.exists(job.epub_filepath))
        has_ace = bool(job.ace_report_filepath and os.path.exists(job.ace_report_filepath))
        has_epubcheck = bool(job.epubcheck_report_filepath and os.path.exists(job.epubcheck_report_filepath))
        resolved_css_path = _resolve_bod_css_report_path(job, None, settings, sync_to_bod=False)
        has_css_report = bool(resolved_css_path)

        bod_proj_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name) if job.project_name else None
        history_csv_path = os.path.join(bod_proj_dir, "history.csv") if bod_proj_dir else None
        has_history_csv = bool(history_csv_path and os.path.exists(history_csv_path))
        if not has_history_csv and job.epub_filepath:
            alt_csv = os.path.join(os.path.dirname(job.epub_filepath), "history.csv")
            has_history_csv = os.path.exists(alt_csv)

        is_dispatchable = bool(
            has_epub and has_ace and has_epubcheck and has_history_csv
        )

        job_dict = {
            "id": job.id,
            "project_name": job.project_name,
            "pdf_filename": job.pdf_filename,
            "pdf_filepath": job.pdf_filepath,
            "isbn": getattr(job, "isbn", None),
            "eisbn": getattr(job, "eisbn", None),
            "title": getattr(job, "title", None),
            "author": getattr(job, "author", None),
            "publisher": getattr(job, "publisher", None),
            "bod_country": getattr(job, "bod_country", None),
            "cover_filename": getattr(job, "cover_filename", None),
            "cover_filepath": getattr(job, "cover_filepath", None),
            "pdf_page_count": job.pdf_page_count,
            "pdf_type": job.pdf_type,
            "pdf_language": job.pdf_language,
            "complexity": job.complexity,
            "epub_filename": job.epub_filename,
            "epub_filepath": job.epub_filepath,
            "has_epub": has_epub,
            "has_ace": has_ace,
            "has_epubcheck": has_epubcheck,
            "has_css_report": has_css_report,
            "has_history_csv": has_history_csv,
            "is_dispatchable": is_dispatchable,
            "current_stage_index": job.current_stage_index,
            "current_stage_name": job.current_stage_name,
            "current_assignee": job.current_assignee,
            "assigned_users": job.assigned_users,
            "stage_history": job.stage_history,
            "status": job.status,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "due_date": job.due_date,
            "due_date_history": job.due_date_history,
            "client_name": "BOD",
            "pdf_downloaded": pdf_downloaded,
            "pdf_downloaded_at": prod_info.get("pdf_downloaded_at"),
            "ace_report_filepath": job.ace_report_filepath,
            "ace_report_filename": os.path.basename(job.ace_report_filepath) if job.ace_report_filepath else None,
            "dispatched_by": job.dispatched_by,
            "dispatched_at": job.dispatched_at,
            "is_fastrack": bool(job.is_fastrack),
            "fastrack_requested_date": job.fastrack_requested_date,
            "revision": job.revision,
            "version": getattr(job, "version", None) or job.revision,
            "epub_version": _resolve_job_epub_version(job),
            "pdf_zero_kb": _job_pdf_is_zero_kb(job),
            "reopen_history": job.reopen_history or [],
            "reopen_draft": job.reopen_draft or [],
            "file_history": job.file_history or [],
            "hold_support_history": job.hold_support_history or [],
            "epubcheck_report_filepath": job.epubcheck_report_filepath,
            "epubcheck_report_filename": os.path.basename(job.epubcheck_report_filepath) if job.epubcheck_report_filepath else None,
            "css_report_filepath": resolved_css_path,
            "css_report_filename": (
                f"{job.project_name}_css_report.html"
                if resolved_css_path and os.path.basename(resolved_css_path) == "report.html" and job.project_name
                else (os.path.basename(resolved_css_path) if resolved_css_path else None)
            ),
        }
        result.append(job_dict)
    return result


@router.get("/jobs/dispatch-email-defaults")
def get_dispatch_email_defaults(current_user = Depends(get_current_user_from_cookie)):
    """Returns default To, CC, and customer contact for dispatch summary email previews."""
    settings = get_settings()
    to_email = getattr(settings, "BOD_CUSTOMER_EMAIL", None) or os.getenv("BOD_CUSTOMER_EMAIL") or settings.BOD_MANAGER_EMAIL or ""
    from app.domains.notifications.email_service import _bod_cc_emails
    cc_list = _bod_cc_emails() or []
    customer_contact = os.getenv("BOD_CUSTOMER_CONTACT") or "Customer"
    delivery_dir = (getattr(settings, "BOD_FTP_DELIVERY_PATH", "") or "").strip()
    delivery_subdir_fmt = _resolve_delivery_subdir_fmt(job if "job" in locals() else None, settings)
    if delivery_dir and delivery_subdir_fmt:
        from app.domains.books_on_demand.config import BOD_TIMEZONE
        today_dispatch_dir = datetime.now(BOD_TIMEZONE).strftime(delivery_subdir_fmt)
        delivery_dir = f"{delivery_dir.rstrip('/')}/{today_dispatch_dir}"
    return {
        "to_email": to_email,
        "cc_emails": ", ".join(cc_list),
        "customer_contact": customer_contact,
        "delivery_path": delivery_dir,
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: Session = Depends(get_db)):
    """Get a specific BOD job."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    prod_info = (job.stage_history or {}).get("Production", {})
    pdf_downloaded = bool(prod_info.get("pdf_downloaded") or prod_info.get("pdf_downloaded_at"))
    resolved_css_path = _resolve_bod_css_report_path(job, None, get_settings(), sync_to_bod=False)

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_proj_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name) if job.project_name else None
    history_csv_path = os.path.join(bod_proj_dir, "history.csv") if bod_proj_dir else None
    has_history_csv = bool(history_csv_path and os.path.exists(history_csv_path))

    csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.matched_job_id == job.id).first()
    if not csv_entry and job.isbn:
        csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.isbn == job.isbn).first()
    if not csv_entry and job.eisbn:
        csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.eisbn == job.eisbn).first()

    return {
        "id": job.id,
        "project_name": job.project_name,
        "pdf_filename": job.pdf_filename,
        "pdf_filepath": job.pdf_filepath,
        "isbn": getattr(job, "isbn", None),
        "eisbn": getattr(job, "eisbn", None),
        "title": getattr(job, "title", None),
        "author": getattr(job, "author", None),
        "publisher": getattr(job, "publisher", None),
        "bod_country": getattr(job, "bod_country", None),
        "cover_filename": getattr(job, "cover_filename", None),
        "cover_filepath": getattr(job, "cover_filepath", None),
        "pdf_page_count": job.pdf_page_count,
        "pdf_type": job.pdf_type,
        "pdf_language": job.pdf_language,
        "complexity": job.complexity,
        "epub_filename": job.epub_filename,
        "epub_filepath": job.epub_filepath,
        "current_stage_index": job.current_stage_index,
        "current_stage_name": job.current_stage_name,
        "current_assignee": job.current_assignee,
        "assigned_users": job.assigned_users,
        "stage_history": job.stage_history,
        "status": job.status,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "due_date": job.due_date,
        "due_date_history": job.due_date_history,
        "client_name": "BOD",
        "pdf_downloaded": pdf_downloaded,
        "csv_extra_data": csv_entry.extra_data if csv_entry else None,
        "source_csv_filename": csv_entry.source_csv_filename if csv_entry else None,
        "pdf_downloaded_at": prod_info.get("pdf_downloaded_at"),
        "ace_report_filepath": job.ace_report_filepath,
        "ace_report_filename": os.path.basename(job.ace_report_filepath) if job.ace_report_filepath else None,
        "dispatched_by": job.dispatched_by,
        "dispatched_at": job.dispatched_at,
        "is_fastrack": bool(job.is_fastrack),
        "fastrack_requested_date": job.fastrack_requested_date,
        "revision": job.revision,
        "version": getattr(job, "version", None) or job.revision,
        "epub_version": _resolve_job_epub_version(job),
        "pdf_zero_kb": _job_pdf_is_zero_kb(job),
        "reopen_history": job.reopen_history or [],
        "file_history": job.file_history or [],
        "hold_support_history": job.hold_support_history or [],
        "query_catalog": BOD_QUERY_CATALOG,
        "epubcheck_report_filepath": job.epubcheck_report_filepath,
        "epubcheck_report_filename": os.path.basename(job.epubcheck_report_filepath) if job.epubcheck_report_filepath else None,
        "css_report_filepath": (resolved_css := _resolve_bod_css_report_path(job, None, settings, sync_to_bod=False)),
        "css_report_filename": (
            f"{job.project_name}_css_report.html"
            if resolved_css and os.path.basename(resolved_css) == "report.html" and job.project_name
            else (os.path.basename(resolved_css) if resolved_css else None)
        ),
        "has_css_report": bool(resolved_css),
        "has_history_csv": has_history_csv,
        "history_csv_filename": "history.csv" if has_history_csv else None
    }

def _sync_ignored_issues_to_bod(
    job: BodJob,
    settings,
    ev_project_id: Optional[str] = None,
    stage_name: Optional[str] = None,
) -> Optional[str]:
    """Copies ignored_issues.json from epub_validator into the BOD job folder, named by stage if provided."""
    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR as EV_UPLOAD_DIR
    except Exception:
        return None

    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    if not job.project_name:
        return None
    bod_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name)
    os.makedirs(bod_dir, exist_ok=True)

    if stage_name == "Production":
        dest_filename = "ignored_issues_production.json"
    elif stage_name == "QC":
        dest_filename = "ignored_issues_QC.json"
    else:
        dest_filename = "ignored_issues.json"
    dest_path = os.path.join(bod_dir, dest_filename)

    candidates = []
    for c in (ev_project_id, _resolve_job_isbn(job), job.isbn, job.project_name):
        if c and c not in candidates:
            candidates.append(c)

    for cand in candidates:
        src_path = os.path.join(EV_UPLOAD_DIR, cand, "ignored_issues.json")
        if os.path.isfile(src_path):
            shutil.copy2(src_path, dest_path)
            return dest_path
    return dest_path if os.path.isfile(dest_path) else None


@router.get("/ignored-issues-report")
def get_ignored_issues_report(
    format: str = "json",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    received_start_date: Optional[str] = None,
    received_end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie),
):
    """Consolidated report of all ignored epub_validator issues for dispatched BOD jobs (optionally filtered by dispatch date)."""
    import json
    from app.domains.books_on_demand.config import BOD_TIMEZONE
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR as EV_UPLOAD_DIR
    except Exception:
        EV_UPLOAD_DIR = None

    query = db.query(BodJob).filter(BodJob.is_deleted == False)
    if start_date or end_date:
        query = query.filter(BodJob.dispatched_at.isnot(None))
    jobs = query.order_by(BodJob.dispatched_at.desc(), BodJob.id.desc()).all()

    items = []
    for job in jobs:
        if start_date or end_date:
            if not job.dispatched_at:
                continue
            disp_dt = job.dispatched_at
            if disp_dt.tzinfo is None:
                disp_dt = disp_dt.replace(tzinfo=timezone.utc)
            disp_ymd = disp_dt.astimezone(BOD_TIMEZONE).strftime("%Y-%m-%d")
            if start_date and disp_ymd < start_date:
                continue
            if end_date and disp_ymd > end_date:
                continue
        if received_start_date or received_end_date:
            if not job.created_at:
                continue
            rec_dt = job.created_at
            if rec_dt.tzinfo is None:
                rec_dt = rec_dt.replace(tzinfo=timezone.utc)
            rec_ymd = rec_dt.astimezone(BOD_TIMEZONE).strftime("%Y-%m-%d")
            if received_start_date and rec_ymd < received_start_date:
                continue
            if received_end_date and rec_ymd > received_end_date:
                continue

        stage_sources: list[tuple[str, list]] = []
        bod_candidates = []
        for c in (job.project_name, _resolve_job_isbn(job), job.isbn):
            if c and c not in bod_candidates:
                bod_candidates.append(c)
        for cand_dir in bod_candidates:
            bod_dir = os.path.join(upload_dir, "bod", "BOD", cand_dir)
            for fname, stg in (
                ("ignored_issues_QC.json", "QC"),
                ("ignored_issues_production.json", "Production"),
                ("ignored_issues.json", ""),
            ):
                fpath = os.path.join(bod_dir, fname)
                if os.path.isfile(fpath):
                    try:
                        with open(fpath, "r", encoding="utf-8") as f:
                            loaded = json.load(f)
                        if isinstance(loaded, list):
                            stage_sources.append((stg, loaded))
                    except Exception:
                        pass
            if stage_sources:
                break

        if not stage_sources and EV_UPLOAD_DIR:
            for cand in (_resolve_job_isbn(job), job.isbn, job.project_name):
                if not cand:
                    continue
                ev_path = os.path.join(EV_UPLOAD_DIR, cand, "ignored_issues.json")
                if os.path.isfile(ev_path):
                    try:
                        with open(ev_path, "r", encoding="utf-8") as f:
                            loaded = json.load(f)
                        if isinstance(loaded, list):
                            stage_sources.append(("", loaded))
                        break
                    except Exception:
                        pass

        for stg, data in stage_sources:
            for entry in data:
                if not isinstance(entry, dict):
                    continue
                items.append({
                    "job_id": job.id,
                    "isbn": job.isbn or _resolve_job_isbn(job),
                    "title": job.title or job.project_name,
                    "project_name": job.project_name,
                    "stage": stg,
                    "status": job.status or "Active",
                    "received_date": (
                        (job.created_at.replace(tzinfo=timezone.utc) if job.created_at.tzinfo is None else job.created_at)
                        .astimezone(BOD_TIMEZONE)
                        .strftime("%Y-%m-%d")
                        if job.created_at
                        else ""
                    ),
                    "rule_id": entry.get("rule_id"),
                    "file_name": entry.get("file_name"),
                    "line_number": entry.get("line_number"),
                    "snippet": entry.get("snippet"),
                    "reason": entry.get("reason"),
                })

    if format.lower() in ("xlsx", "excel"):
        import io
        from fastapi.responses import Response
        from openpyxl import Workbook
        from openpyxl.styles import Font

        wb = Workbook()
        ws = wb.active
        ws.title = "Ignore Analysis"
        headers = ["ISBN", "Title", "Project Name", "Stage", "Status", "Received Date", "Rule ID", "File Name", "Line Number", "Snippet", "Reason"]
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for item in items:
            ws.append([
                item.get("isbn"),
                item.get("title"),
                item.get("project_name"),
                item.get("stage"),
                item.get("status"),
                item.get("received_date"),
                item.get("rule_id"),
                item.get("file_name"),
                item.get("line_number"),
                item.get("snippet"),
                item.get("reason"),
            ])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="bod_ignored_issues_report.xlsx"'},
        )

    if format.lower() == "csv":
        import csv
        import io
        from fastapi.responses import Response
        output = io.StringIO()
        fieldnames = ["job_id", "isbn", "title", "project_name", "stage", "status", "rule_id", "file_name", "line_number", "snippet", "reason"]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(items)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="bod_ignored_issues_report.csv"'},
        )

    return {"total": len(items), "items": items}


@router.get("/jobs/{job_id}/ignored-issues")
def get_job_ignored_issues(
    job_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie),
):
    """Returns ignored epub_validator issues for a single BOD job."""
    import json
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR as EV_UPLOAD_DIR
    except Exception:
        EV_UPLOAD_DIR = None

    stage_sources: list[tuple[str, list]] = []
    bod_candidates = []
    for c in (job.project_name, _resolve_job_isbn(job), job.isbn):
        if c and c not in bod_candidates:
            bod_candidates.append(c)
    for cand_dir in bod_candidates:
        bod_dir = os.path.join(upload_dir, "bod", "BOD", cand_dir)
        for fname, stg in (
            ("ignored_issues_QC.json", "QC"),
            ("ignored_issues_production.json", "Production"),
            ("ignored_issues.json", ""),
        ):
            fpath = os.path.join(bod_dir, fname)
            if os.path.isfile(fpath):
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, list):
                        stage_sources.append((stg, loaded))
                except Exception:
                    pass
        if stage_sources:
            break

    if not stage_sources and EV_UPLOAD_DIR:
        for cand in (_resolve_job_isbn(job), job.isbn, job.project_name):
            if not cand:
                continue
            ev_path = os.path.join(EV_UPLOAD_DIR, cand, "ignored_issues.json")
            if os.path.isfile(ev_path):
                try:
                    with open(ev_path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, list):
                        stage_sources.append(("", loaded))
                    break
                except Exception:
                    pass

    items = []
    for stg, data in stage_sources:
        for entry in data:
            if not isinstance(entry, dict):
                continue
            items.append({
                "stage": stg,
                "rule_id": entry.get("rule_id"),
                "file_name": entry.get("file_name"),
                "line_number": entry.get("line_number"),
                "snippet": entry.get("snippet"),
                "reason": entry.get("reason"),
            })
    return {"total": len(items), "items": items}


@router.post("/sync-ignored-issues")
def sync_all_ignored_issues_to_bod(
    db: Session = Depends(get_db),
):
    """One-time / on-demand sync: copies existing ignored_issues.json from epub_validator into each BOD job folder."""
    settings = get_settings()
    jobs = db.query(BodJob).filter(BodJob.is_deleted == False).all()
    synced = 0
    for job in jobs:
        dest = _sync_ignored_issues_to_bod(job, settings)
        if dest:
            synced += 1
    return {"message": f"Synced ignored_issues.json for {synced} job(s)", "synced_count": synced}


@router.get("/jobs/{job_id}/download-source-csv")
def download_source_csv(job_id: int, db: Session = Depends(get_db)):
    """Download the source CSV file (or fallback CSV built from extra_data) for a BOD job."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.matched_job_id == job.id).first()
    if not csv_entry and job.isbn:
        csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.isbn == job.isbn).first()
    if not csv_entry and job.eisbn:
        csv_entry = db.query(BodCsvEntry).filter(BodCsvEntry.eisbn == job.eisbn).first()

    if not csv_entry:
        raise HTTPException(status_code=404, detail="No CSV entry found for this job")

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    src_name = csv_entry.source_csv_filename or f"{job.isbn or job.project_name or f'job_{job.id}'}.csv"

    candidate_paths = [
        os.path.join(upload_dir, "bod", src_name),
        os.path.join(upload_dir, "bod", "BOD", src_name),
        os.path.join(upload_dir, "bod", "BOD", job.project_name or "", src_name),
    ]
    for path in candidate_paths:
        if path and os.path.isfile(path):
            return FileResponse(path=path, filename=os.path.basename(path), media_type="text/csv")

    if isinstance(csv_entry.extra_data, dict) and csv_entry.extra_data:
        import csv
        import io
        from fastapi.responses import Response
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=list(csv_entry.extra_data.keys()))
        writer.writeheader()
        writer.writerow(csv_entry.extra_data)
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{os.path.basename(src_name)}"'},
        )

    raise HTTPException(status_code=404, detail="Source CSV file not found")


@router.get("/jobs/{job_id}/download-pdf")
def download_pdf(job_id: int, db: Session = Depends(get_db)):
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job or not job.pdf_filepath or not os.path.exists(job.pdf_filepath):
        raise HTTPException(status_code=404, detail="PDF not found")

    _mark_production_work_started(job, db)
    return FileResponse(path=job.pdf_filepath, filename=job.pdf_filename, media_type='application/pdf')

@router.get("/jobs/{job_id}/download-cover")
def download_cover(job_id: int, db: Session = Depends(get_db)):
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job or not job.cover_filepath or not os.path.exists(job.cover_filepath):
        raise HTTPException(status_code=404, detail="Cover image not found")
        
    ext = os.path.splitext(job.cover_filename or '')[1].lower()
    media_type = 'image/jpeg' if ext in ('.jpg', '.jpeg') else 'image/png' if ext == '.png' else 'application/octet-stream'
    return FileResponse(path=job.cover_filepath, filename=job.cover_filename or "cover.jpg", media_type=media_type)


@router.get("/jobs/{job_id}/download-source-zip")
def download_source_zip(
    job_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Download Source PDF and Cover Image (when present) bundled as {eisbn}.zip."""
    import tempfile
    import zipfile

    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    has_pdf = bool(job.pdf_filepath and os.path.exists(job.pdf_filepath))
    has_cover = bool(job.cover_filepath and os.path.exists(job.cover_filepath))
    if not has_pdf and not has_cover:
        raise HTTPException(status_code=404, detail="Source PDF and cover image not found on disk")

    isbn_val = _resolve_job_isbn(job) or f"job_{job.id}"
    zip_filename = f"{isbn_val}.zip"

    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp_path = tmp_file.name
    tmp_file.close()

    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zipf:
            if has_pdf:
                pdf_arcname = job.pdf_filename or os.path.basename(job.pdf_filepath)
                zipf.write(job.pdf_filepath, pdf_arcname)

            if has_cover:
                cover_arcname = job.cover_filename or os.path.basename(job.cover_filepath)
                zipf.write(job.cover_filepath, cover_arcname)
    except Exception as exc:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise HTTPException(status_code=500, detail=f"Failed to build source ZIP: {exc}")

    _mark_production_work_started(job, db)
    background_tasks.add_task(os.remove, tmp_path)
    return FileResponse(
        path=tmp_path,
        filename=zip_filename,
        media_type="application/zip",
        background=background_tasks,
    )


@router.post("/jobs/{job_id}/start-work")
def start_work(job_id: int, db: Session = Depends(get_db)):
    """Mark that work on the job in Production has started (e.g. after downloading PDF)."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    _mark_production_work_started(job, db, force=True)
    db.refresh(job)
    return {"message": "Work started", "job": job}

@router.get("/jobs/{job_id}/download-epub")
def download_epub(job_id: int, db: Session = Depends(get_db)):
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job or not job.epub_filepath or not os.path.exists(job.epub_filepath):
        raise HTTPException(status_code=404, detail="EPUB not found")
    return FileResponse(path=job.epub_filepath, filename=job.epub_filename, media_type='application/epub+zip')


@router.get("/jobs/{job_id}/download-package")
def download_package(job_id: int, db: Session = Depends(get_db)):
    """Directly download the already-zipped BOD FTP delivered .zip package."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    isbn_val = _resolve_job_isbn(job)
    candidates = []
    if job.epub_filepath and isbn_val:
        candidates.append(os.path.join(os.path.dirname(job.epub_filepath), f"{isbn_val}.zip"))
    if isbn_val:
        candidates.append(os.path.join("data", "cms_runtime_data", "uploads", "bod", "BOD", isbn_val, f"{isbn_val}.zip"))
    pkg_path = next((p for p in candidates if os.path.exists(p)), None)
    if not pkg_path:
        raise HTTPException(status_code=404, detail="Delivered package (.zip) not found")
    return FileResponse(path=pkg_path, filename=os.path.basename(pkg_path), media_type="application/zip")


@router.get("/jobs/{job_id}/download-ace")
def download_ace(job_id: int, db: Session = Depends(get_db)):
    """Download ACE report for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job or not job.ace_report_filepath or not os.path.exists(job.ace_report_filepath):
        raise HTTPException(status_code=404, detail="ACE report not found")
    return FileResponse(path=job.ace_report_filepath, filename=os.path.basename(job.ace_report_filepath), media_type='application/zip')


def _serve_bod_file(path: str, media_type: str, inline: bool = False) -> FileResponse:
    """Serve a BOD report file either inline (for browser tab viewing) or as an attachment."""
    filename = os.path.basename(path)
    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=path,
        media_type=media_type,
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


@router.get("/jobs/{job_id}/download-epubcheck")
def download_epubcheck(job_id: int, inline: bool = False, db: Session = Depends(get_db)):
    """Download or view Epubcheck report for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job or not job.epubcheck_report_filepath or not os.path.exists(job.epubcheck_report_filepath):
        raise HTTPException(status_code=404, detail="Epubcheck report not found")
    return _serve_bod_file(job.epubcheck_report_filepath, "text/plain; charset=utf-8", inline=inline)


@router.get("/jobs/{job_id}/download-css-report")
def download_css_report(job_id: int, inline: bool = False, db: Session = Depends(get_db)):
    """Download or view CSS Matcher HTML report for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    css_path = _resolve_bod_css_report_path(job, None, get_settings(), db=db, sync_to_bod=True)
    if not css_path or not os.path.exists(css_path):
        raise HTTPException(status_code=404, detail="CSS report not found")
    return _serve_bod_file(css_path, "text/html; charset=utf-8", inline=inline)


def _resolve_bod_css_report_path(
    job: BodJob,
    local_dir: Optional[str],
    settings,
    db: Optional[Session] = None,
    sync_to_bod: bool = True,
) -> Optional[str]:
    """Locate the CSS HTML report for a BOD job, falling back to BOD dir or EPUB Validator."""
    css_path = getattr(job, "css_report_filepath", None)
    if css_path and os.path.isfile(css_path):
        return css_path

    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_project_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name or "")
    for candidate_dir in (local_dir, bod_project_dir):
        if not candidate_dir or not os.path.isdir(candidate_dir):
            continue
        for name in (
            f"{job.project_name}_css_report.html" if job.project_name else "",
            "CSS_report.html",
            "report.html",
        ):
            if name:
                p = os.path.join(candidate_dir, name)
                if os.path.isfile(p):
                    if sync_to_bod and db is not None and not getattr(job, "css_report_filepath", None):
                        job.css_report_filepath = p
                        db.commit()
                    return p

    # Fallback: check EPUB Validator's {folder_name}/css/report.html for jobs synced earlier
    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR as EV_UPLOAD_DIR
        raw_folder = job.project_name or (job.pdf_filename.rsplit('.', 1)[0] if job.pdf_filename else f"bod_job_{job.id}")
        folder_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', raw_folder)
        ev_css_report = os.path.join(EV_UPLOAD_DIR, folder_name, "css", "report.html")
        if os.path.isfile(ev_css_report):
            if not sync_to_bod:
                return ev_css_report
            target_dir = bod_project_dir if (job.project_name or not local_dir) else local_dir
            os.makedirs(target_dir, exist_ok=True)
            dest_name = f"{job.project_name or folder_name}_css_report.html"
            dest_path = os.path.join(target_dir, dest_name)
            shutil.copy2(ev_css_report, dest_path)
            job.css_report_filepath = dest_path
            if db is not None:
                db.commit()
            return dest_path
    except Exception as e:
        logger.warning(f"Fallback CSS report lookup failed for job {getattr(job, 'id', None)}: {e}")
    return None


def _build_dispatch_zip(job: BodJob, settings, db: Optional[Session] = None) -> tuple[str, str]:
    """
    Validate required delivery files and build the dispatch package ZIP archive.
    Includes CSS_report.html whenever a CSS HTML report exists for the job.
    Raises ValueError on missing required files. Returns (zip_filepath, zip_filename).
    """
    has_epub = bool(job.epub_filepath and os.path.exists(job.epub_filepath))
    has_pdf = bool(job.pdf_filepath and os.path.exists(job.pdf_filepath))
    if not (has_epub or has_pdf):
        raise ValueError("ePub file or ePDF is missing.")

    if not (job.ace_report_filepath and os.path.exists(job.ace_report_filepath)):
        raise ValueError("ACE report is missing.")

    if not (job.epubcheck_report_filepath and os.path.exists(job.epubcheck_report_filepath)):
        raise ValueError("EPUBCheck log is missing.")

    isbn_val = _resolve_job_isbn(job)
    if not isbn_val and job.epub_filename:
        isbn_val = _extract_isbn_digits_from_text(job.epub_filename) or job.epub_filename.rsplit('.', 1)[0].strip()
    version_val = _resolve_job_epub_version(job)

    if isbn_val:
        zip_filename = f"{isbn_val}.zip"
    elif job.pdf_filename:
        zip_filename = job.pdf_filename.replace('.pdf', '.zip')
    else:
        zip_filename = (job.epub_filename or f"deliverable_{job.id}").replace('.epub', '.zip')

    if has_epub:
        local_dir = os.path.dirname(job.epub_filepath)
    elif has_pdf:
        local_dir = os.path.dirname(job.pdf_filepath)
    else:
        upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
        local_dir = os.path.join(upload_dir, "bod")
    os.makedirs(local_dir, exist_ok=True)
    zip_filepath = os.path.join(local_dir, zip_filename)

    target_epub_entry_name = f"{isbn_val}_{version_val}_epub_all.epub" if isbn_val else (
        os.path.basename(job.epub_filepath) if has_epub else os.path.basename(job.pdf_filepath)
    )

    history_csv_filepath = os.path.join(local_dir, "history.csv")
    if not os.path.exists(history_csv_filepath):
        upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
        alt_path = os.path.join(upload_dir, "bod", "BOD", job.project_name or "", "history.csv")
        if os.path.exists(alt_path):
            history_csv_filepath = alt_path
        else:
            raise ValueError("history.csv not found. Please complete QC to generate history.csv first.")

    css_report_path = _resolve_bod_css_report_path(job, local_dir, settings, db=db, sync_to_bod=True)

    with zipfile.ZipFile(zip_filepath, 'w', zipfile.ZIP_DEFLATED) as zipf:
        if has_epub:
            zipf.write(job.epub_filepath, target_epub_entry_name)
        elif has_pdf:
            zipf.write(job.pdf_filepath, target_epub_entry_name)
        ace_entry_name = f"{isbn_val}_{version_val}_ACE_report.zip" if isbn_val else "ACE_report.zip"
        epubcheck_entry_name = f"{isbn_val}_{version_val}_EPUB-checker_log.txt" if isbn_val else "EPUB-checker_log.txt"
        zipf.write(job.ace_report_filepath, ace_entry_name)
        zipf.write(job.epubcheck_report_filepath, epubcheck_entry_name)
        if css_report_path:
            css_entry_name = f"{isbn_val}_{version_val}_CSS_report.html" if isbn_val else "CSS_report.html"
            zipf.write(css_report_path, css_entry_name)
        zipf.write(history_csv_filepath, "history.csv")

    return zip_filepath, zip_filename


@router.get("/jobs/{job_id}/download-history-csv")
def download_history_csv(job_id: int, db: Session = Depends(get_db)):
    """Download history.csv for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_proj_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name) if job.project_name else None
    history_csv_path = os.path.join(bod_proj_dir, "history.csv") if bod_proj_dir else None
    if not history_csv_path or not os.path.exists(history_csv_path):
        if job.epub_filepath and os.path.exists(job.epub_filepath):
            history_csv_path = os.path.join(os.path.dirname(job.epub_filepath), "history.csv")
    if not history_csv_path or not os.path.exists(history_csv_path):
        raise HTTPException(
            status_code=404,
            detail="history.csv not found. Please complete QC to generate history.csv first."
        )
    return FileResponse(path=history_csv_path, filename="history.csv", media_type="text/csv")


@router.get("/jobs/{job_id}/download-dispatch-package")
def download_dispatch_package(job_id: int, db: Session = Depends(get_db)):
    """
    Builds and downloads the full dispatch package ZIP containing:
      1. ePub file OR ePDF ({ISBN}_{version}_epub_all.epub)
      2. history.csv (with WCAG Conformance level)
      3. ACE_report.zip
      4. EPUB-checker_log.txt
      5. CSS_report.html (when present)
    Allows the user to inspect the exact archive that will be sent to the FTP server.
    """
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    try:
        zip_filepath, zip_filename = _build_dispatch_zip(job, get_settings(), db=db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Cannot build package: {e}")

    return FileResponse(path=zip_filepath, filename=zip_filename, media_type="application/zip")


@router.get("/jobs/{job_id}/view-history-csv")
def view_history_csv(job_id: int, db: Session = Depends(get_db)):
    """View content of history.csv for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_proj_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name) if job.project_name else None
    history_csv_path = os.path.join(bod_proj_dir, "history.csv") if bod_proj_dir else None
    if not history_csv_path or not os.path.exists(history_csv_path):
        if job.epub_filepath and os.path.exists(job.epub_filepath):
            history_csv_path = os.path.join(os.path.dirname(job.epub_filepath), "history.csv")
    if not history_csv_path or not os.path.exists(history_csv_path):
        target_dir = bod_proj_dir or (os.path.dirname(job.epub_filepath) if job.epub_filepath and os.path.exists(job.epub_filepath) else (os.path.dirname(job.pdf_filepath) if job.pdf_filepath and os.path.exists(job.pdf_filepath) else os.path.join(upload_dir, "bod", "BOD", f"bod_job_{job.id}")))
        try:
            history_csv_path = generate_bod_history_csv(job, target_dir)
        except Exception as e:
            logger.error(f"Error generating history.csv for job {job_id}: {e}")
    if not history_csv_path or not os.path.exists(history_csv_path):
        raise HTTPException(status_code=404, detail="history.csv could not be located or generated")
    with open(history_csv_path, "r", encoding="utf-8") as f:
        content = f.read()
    return {"content": content, "filename": "history.csv"}



@router.get("/report")
def get_customer_report(
    status: str = None, 
    start_date: str = None, 
    end_date: str = None, 
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Dynamic customer report with detailed process info and filtering."""
    query = db.query(BodJob).filter(BodJob.is_deleted == False)
    
    if status and status != 'all':
        query = query.filter(BodJob.status == status)
        
    if start_date:
        try:
            start_date_clean = start_date.replace('Z', '+00:00')
            sd = datetime.fromisoformat(start_date_clean)
            query = query.filter(BodJob.created_at >= sd)
        except ValueError as e:
            logger.error(f"Error parsing start_date {start_date}: {e}")
            
    if end_date:
        try:
            end_date_clean = end_date.replace('Z', '+00:00')
            ed = datetime.fromisoformat(end_date_clean)
            query = query.filter(BodJob.created_at <= ed)
        except ValueError as e:
            logger.error(f"Error parsing end_date {end_date}: {e}")
            
    jobs = query.all()

    # If user has Customer role (and not Customer Manager / Admin), show only jobs assigned to them
    user_roles = {str(r).strip().lower() for r in (getattr(current_user, "roles", None) or [])}
    if getattr(current_user, "role", None):
        user_roles.add(str(current_user.role).strip().lower())
    if "customer" in user_roles and not (user_roles & {"customer manager", "admin", "accessibility specialist manager"}):
        uname = (getattr(current_user, "username", None) or "").strip().lower()
        allowed_names = {uname} if uname else set()
        jobs = [
            j for j in jobs
            if (getattr(j, "bod_assignee", None) or "").strip().lower() in allowed_names
        ]
    
    report = []
    for job in jobs:
        customer_due = job.due_date

        report.append({
            "id": job.id,
            "client_name": "BOD",
            "project_name": job.project_name,
            "pdf_filename": job.pdf_filename,
            "isbn": getattr(job, "isbn", None),
            "eisbn": getattr(job, "eisbn", None),
            "title": getattr(job, "title", None),
            "author": getattr(job, "author", None),
            "publisher": getattr(job, "publisher", None),
            "bod_country": getattr(job, "bod_country", None),
            "cover_filename": getattr(job, "cover_filename", None),
            "cover_filepath": getattr(job, "cover_filepath", None),
            "pdf_type": job.pdf_type,
            "pdf_language": job.pdf_language,
            "complexity": job.complexity,
            "pdf_page_count": job.pdf_page_count,
            "epub_filename": job.epub_filename,
            "current_stage": job.current_stage_name,
            "status": job.status,
            "stage_history": job.stage_history,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "due_date": customer_due,
            "internal_due_date": job.due_date,
            "customer_due_date": customer_due,
            "is_fastrack": bool(job.is_fastrack),
            "fastrack_requested_date": job.fastrack_requested_date,
            "revision": job.revision,
            "version": getattr(job, "version", None) or job.revision,
            "reopen_history": job.reopen_history or [],
            "reopen_draft": job.reopen_draft or [],
            "due_date_history": job.due_date_history,
            "hold_support_history": job.hold_support_history or [],
            "bod_review_status": getattr(job, "bod_review_status", None),
            "bod_assignee": getattr(job, "bod_assignee", None),
            "bod_assignee_history": getattr(job, "bod_assignee_history", None) or [],
            "approved_on": getattr(job, "approved_on", None),
        })
    return {"jobs": report}


@router.delete("/jobs/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db), current_user = Depends(get_current_user_from_cookie)):
    """Delete a job and its associated files. Only Admins can do this."""
    if not _bod_can(current_user, BOD_DELETE_ROLES):
        raise HTTPException(status_code=403, detail="You are not allowed to delete BOD jobs")
        
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    job.is_deleted = True
    db.commit()
    
    # Clean up local project files and any linked EPUB validator files
    import os, shutil, re
    if job.pdf_filepath:
        project_dir = os.path.dirname(job.pdf_filepath)
        if os.path.exists(project_dir):
            try:
                shutil.rmtree(project_dir, ignore_errors=True)
            except Exception as e:
                print(f"Error removing {project_dir}: {e}")

    if job.epub_filepath:
        epub_dir = os.path.dirname(job.epub_filepath)
        if os.path.exists(epub_dir):
            try:
                shutil.rmtree(epub_dir, ignore_errors=True)
            except Exception as e:
                print(f"Error removing {epub_dir}: {e}")

    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
        from app.domains.post_prod.epub_validator.services import ev_projects_db
        from app.domains.post_prod.epub_validator.models import EvProject

        folder_name = job.project_name or (job.pdf_filename.rsplit('.', 1)[0] if job.pdf_filename else f"bod_job_{job.id}")
        folder_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name)

        ev_proj = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
        if ev_proj:
            ev_projects_db.hard_delete_project(db, project_id=ev_proj.id)

        validator_disk_folder = os.path.join(UPLOAD_DIR, folder_name)
        if os.path.exists(validator_disk_folder):
            shutil.rmtree(validator_disk_folder, ignore_errors=True)
    except Exception as e:
        print(f"Error cleaning up EPUB validator project for deleted BOD job {job.id}: {e}")
            
    return {"status": "success"}


class BodFastrackToggleRequest(BaseModel):
    is_fastrack: bool
    fastrack_requested_date: Optional[str] = None
    reason: Optional[str] = None


@router.put("/jobs/{job_id}/fastrack")
def toggle_fastrack(
    job_id: int,
    payload: BodFastrackToggleRequest,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Enable, update, or disable fastrack status for a BOD job, tracking changes in due_date_history."""
    if not _bod_can(current_user, BOD_FASTRACK_ROLES):
        raise HTTPException(status_code=403, detail="You are not allowed to change Fastrack for BOD jobs")
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    old_fastrack = bool(job.is_fastrack)
    old_date = job.fastrack_requested_date
    new_fastrack = bool(payload.is_fastrack)
    new_date = None

    if new_fastrack:
        if payload.fastrack_requested_date:
            try:
                # Handle pure date "YYYY-MM-DD"
                clean_date = payload.fastrack_requested_date.split('T')[0]
                new_date = datetime.strptime(clean_date, "%Y-%m-%d")
            except Exception as e:
                logger.error(f"Error parsing fastrack_requested_date {payload.fastrack_requested_date}: {e}")
                new_date = None

    # Determine changes
    changes = []
    if old_fastrack != new_fastrack:
        changes.append({
            "field": "Priority",
            "old": "Fastrack" if old_fastrack else "Normal",
            "new": "Fastrack" if new_fastrack else "Normal"
        })

    old_date_str = old_date.strftime("%d %b %Y") if old_date else None
    new_date_str = new_date.strftime("%d %b %Y") if new_date else None
    if old_date_str != new_date_str:
        changes.append({
            "field": "Fastrack Date",
            "old": old_date_str,
            "new": new_date_str
        })

    # Update job state
    job.is_fastrack = new_fastrack
    job.fastrack_requested_date = new_date

    # Record history if changes occurred
    if changes:
        fn = (getattr(current_user, "first_name", None) or "").strip() if current_user else ""
        ln = (getattr(current_user, "last_name", None) or "").strip() if current_user else ""
        if fn and ln:
            full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
        else:
            full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "System")) if current_user else "System"

        reason = (payload.reason or "").strip()
        if not reason:
            if not new_fastrack:
                reason = "Turned off Fastrack"
            elif not old_fastrack:
                reason = "Enabled Fastrack"
            else:
                reason = "Updated Fastrack expected date"

        history_entry = {
            "changes": changes,
            "reason": reason,
            "changed_by": full_name,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        if new_date:
            history_entry["date"] = new_date.strftime("%Y-%m-%d")

        history = list(job.due_date_history) if job.due_date_history else []
        history.append(history_entry)
        job.due_date_history = history
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    # Notify BOD Manager if Fastrack is enabled
    if job.is_fastrack and job.fastrack_requested_date:
        settings = get_settings()
        if settings.BOD_MANAGER_EMAIL:
            try:
                formatted_expected = job.fastrack_requested_date.strftime("%d %b %Y")
                formatted_due = job.due_date.strftime("%d %b %Y") if job.due_date else "Not set"
                send_bod_fastrack_alert_email(
                    manager_email=settings.BOD_MANAGER_EMAIL,
                    project_name=job.project_name or "",
                    pdf_filename=job.pdf_filename,
                    expected_date=formatted_expected,
                    due_date=formatted_due
                )
            except Exception as e:
                logger.error(f"Failed to send fastrack notification email to {settings.BOD_MANAGER_EMAIL}: {e}")

    return {
        "status": "success",
        "job_id": job.id,
        "is_fastrack": bool(job.is_fastrack),
        "fastrack_requested_date": job.fastrack_requested_date.strftime("%Y-%m-%d") if job.fastrack_requested_date else None,
        "due_date_history": job.due_date_history
    }


class BodDueDateRequest(BaseModel):
    due_date: str | None
    reason: str


class BodHoldSupportRequest(BaseModel):
    status: str # "Hold", "Support", or "Active"
    description: str # query reason or resolution notes


@router.patch("/jobs/{job_id}/hold-support/{record_index}")
def edit_open_hold_support_query(
    job_id: int,
    record_index: int,
    notes: Optional[str] = Form(None),
    query_reason: Optional[str] = Form(None),
    removed_attachments: Optional[str] = Form(None),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Admin-only: edit an open query's text/notes and optionally attach files."""
    if not current_user or (getattr(current_user, "role", "") or "").lower() != "admin":
        raise HTTPException(status_code=403, detail="Only admin users can edit open queries")

    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    history = list(job.hold_support_history or [])
    if record_index < 0 or record_index >= len(history):
        raise HTTPException(status_code=404, detail="Query record not found")

    rec = dict(history[record_index] or {})
    if rec.get("resolved_at"):
        raise HTTPException(status_code=400, detail="Only open queries can be edited")

    if notes is not None:
        val = notes.strip()
        if rec.get("query_key"):
            rec["finding"] = val
            if "customer_question" in rec:
                rec["customer_question"] = val
        else:
            rec["notes"] = val
            if "query_reason" in rec:
                rec["query_reason"] = val
            if "customer_question" in rec:
                rec["customer_question"] = val
        conv = list(rec.get("conversation") or [])
        for entry in reversed(conv):
            if isinstance(entry, dict) and entry.get("role") == "team":
                entry["message"] = val
                break
        if conv:
            rec["conversation"] = conv
        thread = list(rec.get("thread") or [])
        for entry in reversed(thread):
            if isinstance(entry, dict) and entry.get("role") == "team":
                entry["text"] = val
                break
        if thread:
            rec["thread"] = thread
    if query_reason is not None:
        rec["query_reason"] = query_reason.strip()

    if removed_attachments:
        import json
        try:
            removed_list = json.loads(removed_attachments)
            if isinstance(removed_list, list) and removed_list:
                removed_set = set(str(x) for x in removed_list)
                rec["attachments"] = [
                    att for att in (rec.get("attachments") or [])
                    if (att.get("saved_filename") or att.get("filename")) not in removed_set
                ]
        except Exception:
            pass

    if files:
        settings = get_settings()
        upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
        rec_id = rec.get("id") or f"HS-{job_id}-{record_index + 1}"
        project_name = job.project_name or str(job.id)
        att_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "hold_attachments", str(rec_id))
        os.makedirs(att_dir, exist_ok=True)
        allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".xlsx", ".xls", ".csv", ".doc", ".docx"}
        existing_atts = list(rec.get("attachments") or [])
        for f in files:
            if not f or not f.filename:
                continue
            orig_name = os.path.basename(f.filename)
            _, ext = os.path.splitext(orig_name)
            if ext.lower() not in allowed_extensions:
                continue
            saved_name = f"{rec_id}_{orig_name}"
            dest_path = os.path.join(att_dir, saved_name)
            with open(dest_path, "wb") as out:
                shutil.copyfileobj(f.file, out)
            file_size = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
            existing_atts.append({
                "filename": orig_name,
                "saved_filename": saved_name,
                "filepath": dest_path,
                "size": file_size,
            })
        rec["attachments"] = existing_atts

    rec["edited_by"] = current_user.username
    rec["edited_at"] = datetime.now(timezone.utc).isoformat()

    history[record_index] = rec
    job.hold_support_history = history
    flag_modified(job, "hold_support_history")
    db.commit()
    db.refresh(job)
    return {"message": "Open query updated", "job": job}


@router.put("/jobs/{job_id}/review-status")
def update_bod_review_status(
    job_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    new_status = (payload.get("status") or "").strip()
    if new_status not in ("WIP", "Revise", "Approved"):
        raise HTTPException(status_code=400, detail="Invalid review status")
    job.bod_review_status = new_status
    if new_status == "Approved":
        job.bod_assignee = None
    now_utc = datetime.now(timezone.utc)
    if new_status == "Approved":
        job.approved_on = now_utc
    notes = (payload.get("notes") or "").strip()
    actor_name = " ".join(
        p for p in [getattr(current_user, "first_name", None), getattr(current_user, "last_name", None)] if p
    ).strip() or getattr(current_user, "username", None)
    review_hist = list(getattr(job, "bod_review_history", None) or [])
    entry = {
        "status": new_status,
        "updated_by": actor_name,
        "updated_at": now_utc.isoformat(),
    }
    if notes:
        entry["notes"] = notes
    review_hist.append(entry)
    job.bod_review_history = review_hist
    flag_modified(job, "bod_review_history")
    db.commit()
    db.refresh(job)
    return {"message": "Review status updated", "bod_review_status": job.bod_review_status, "approved_on": job.approved_on}


@router.get("/customer-assignees")
def get_bod_customer_assignees(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    from app.domains.auth.models import User
    from app.domains.auth.rbac_config import get_user_access_level
    users = db.query(User).filter(User.active_status == True).all()
    result = []
    for u in users:
        is_cust = (get_user_access_level(u) or "").lower() == "customer" or (getattr(u, "role", "") or "").lower() == "customer"
        cust_access = getattr(u, "customer_access", None) or []
        if is_cust and "BOD" in cust_access:
            full_name = " ".join(p for p in [getattr(u, "first_name", None), getattr(u, "last_name", None)] if p).strip()
            result.append({
                "username": u.username,
                "name": full_name or u.username,
                "languages": getattr(u, "languages", None) or [],
            })
    return {"assignees": result}


@router.put("/jobs/{job_id}/bod-assignee")
def update_bod_assignee(
    job_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    assignee = (payload.get("assignee") or "").strip() or None
    job.bod_assignee = assignee
    history = list(getattr(job, "bod_assignee_history", None) or [])
    by_name = getattr(current_user, "username", "Unknown") if current_user else "Unknown"
    history.append({
        "assignee": assignee,
        "assigned_by": by_name,
        "assigned_at": datetime.now(timezone.utc).isoformat(),
    })
    job.bod_assignee_history = history
    flag_modified(job, "bod_assignee_history")
    db.commit()
    db.refresh(job)
    return {"message": "BOD assignee updated", "bod_assignee": job.bod_assignee}


@router.post("/send-review-email")
def send_bod_review_email(
    payload: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    from app.domains.auth.models import User
    from app.domains.notifications.email_service import send_email

    job_ids = payload.get("job_ids") or []
    if not job_ids:
        raise HTTPException(status_code=400, detail="No jobs selected")

    jobs = db.query(BodJob).filter(BodJob.id.in_(job_ids)).all()
    by_assignee: dict[str, list[BodJob]] = {}
    for j in jobs:
        if j.bod_assignee:
            by_assignee.setdefault(j.bod_assignee, []).append(j)

    if not by_assignee:
        raise HTTPException(status_code=400, detail="Selected jobs have no BOD assignee")

    sender_name = " ".join(p for p in [getattr(current_user, "first_name", None), getattr(current_user, "last_name", None)] if p).strip() or getattr(current_user, "username", "System")
    sent_count = 0
    for username, user_jobs in by_assignee.items():
        u = db.query(User).filter(User.username == username).first()
        if not u or not u.email:
            continue
        full_name = " ".join(p for p in [getattr(u, "first_name", None), getattr(u, "last_name", None)] if p).strip() or u.username
        isbns = [j.project_name or (j.pdf_filename or "").split("_")[0] or f"Job #{j.id}" for j in user_jobs]
        isbn_list_text = "\n".join(f"- {isbn}" for isbn in isbns)
        isbn_list_html = "".join(f"<li style='margin:4px 0;'><strong>{isbn}</strong></li>" for isbn in isbns)
        raw_host = (os.getenv("HOST_DOMAIN") or getattr(get_settings(), "HOST_DOMAIN", None) or "http://localhost:8085").strip().rstrip("/")
        base_url = raw_host if raw_host.startswith(("http://", "https://")) else f"https://{raw_host}"
        report_url = f"{base_url}/bod/report"
        text_body = f"Hi {full_name},\n\nBelow books are in review. Please get the files from FTP or in view page of the below url, review them, and update the status:\n\n{report_url}\n\n{isbn_list_text}\n\nBest regards,{sender_name}\nS4Carlisle Automated System"
        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 24px; background: #ffffff; color: #1e293b;">
          <h2 style="margin: 0 0 18px; font-size: 20px; font-weight: 700; color: #1e293b;">Books Ready for Review</h2>
          <p style="margin: 0 0 14px; font-size: 14px; color: #334155;">Hi <strong>{full_name}</strong>,</p>
          <p style="margin: 0 0 18px; font-size: 14px; color: #334155; line-height: 1.55;">
            The following Books on Demand title(s) are now in review.<br/>
            Please get the files from FTP or open the View page at the link below, review them, and update the status.
          </p>
          <div style="border-left: 4px solid #16a34a; background: #f8fafc; padding: 14px 18px; margin: 0 0 18px;">
            <p style="margin: 0 0 8px; font-size: 14px; color: #1e293b;"><strong>Review Portal:</strong> <a href="{report_url}" style="color: #2563eb; text-decoration: underline;">{report_url}</a></p>
            <p style="margin: 0 0 6px; font-size: 14px; color: #1e293b;"><strong>ISBN(s):</strong></p>
            <ul style="margin: 0; padding-left: 20px; font-size: 14px; color: #1e293b;">{isbn_list_html}</ul>
          </div>
          <p style="margin: 0 0 20px; font-size: 14px; color: #334155;">Please log in to the above URL to review and update the status.</p>
          <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 0 0 14px;" />
          <p style="margin: 0; font-size: 12px; color: #64748b; line-height: 1.6;">
            Best regards,<br/>
            <strong>{sender_name}</strong><br/>
            <span style="color: #94a3b8;">S4Carlisle Automated System</span>
          </p>
        </div>
        """
        send_email(
            to_email=u.email,
            subject="Books on Demand: Review & Status Update Required",
            text_body=text_body,
            html_body=html_body,
        )
        sent_at_iso = datetime.now(timezone.utc).isoformat()
        for j in user_jobs:
            hist = list(getattr(j, "bod_assignee_history", None) or [])
            hist.append({
                "assignee": username,
                "email_sent_to": u.email,
                "email_sent_by": sender_name,
                "email_sent_at": sent_at_iso,
            })
            j.bod_assignee_history = hist
            flag_modified(j, "bod_assignee_history")
        sent_count += 1

    db.commit()
    return {"message": f"Review email sent to {sent_count} assignee(s)", "sent_count": sent_count}


@router.put("/jobs/{job_id}/hold-support")
def update_job_hold_support(
    job_id: int,
    status: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Update job status to Hold, Support, or resolve back to Active with reason, screenshot/file attachments, and history."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    target_status = (status or "").strip()
    valid_statuses = ["Hold", "Support", "Active"]
    if target_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}")

    desc = (description or "").strip()
    if not desc:
        raise HTTPException(status_code=400, detail="Description / query reason or resolution is required.")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    old_status = job.status or "Active"
    job.status = target_status
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Update hold_support_history
    hold_history = list(job.hold_support_history) if job.hold_support_history else []

    # If resolving to Active, save resolution files under the open record's folder if it exists
    # Auto-queries are resolved one by one (see resolve_job_query), never through the job-level Hold/Support flow
    open_record = next(
        (item for item in hold_history if item.get("status") == "Open" and item.get("type") != BOD_AUTO_QUERY_TYPE),
        None,
    )
    if target_status == "Active" and open_record:
        record_id = open_record.get("id") or f"HS-{job.id}-{len(hold_history)}"
    else:
        record_id = f"HS-{job.id}-{len(hold_history) + 1}"

    # Handle attachments (screenshots, images, PDFs, sheets, docs)
    saved_attachments = []
    if files:
        settings = get_settings()
        upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
        project_name = job.project_name or str(job.id)
        hold_files_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "hold_attachments", record_id)
        os.makedirs(hold_files_dir, exist_ok=True)

        allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".xlsx", ".xls", ".csv", ".doc", ".docx"}
        for upload_file in files:
            if not upload_file or not upload_file.filename:
                continue
            orig_name = os.path.basename(upload_file.filename)
            _, ext = os.path.splitext(orig_name)
            if ext.lower() not in allowed_extensions:
                continue

            safe_filename = f"{record_id}_{orig_name}"
            dest_path = os.path.join(hold_files_dir, safe_filename)
            with open(dest_path, "wb") as buffer:
                shutil.copyfileobj(upload_file.file, buffer)

            file_size = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
            saved_attachments.append({
                "filename": orig_name,
                "saved_filename": safe_filename,
                "filepath": dest_path,
                "size": file_size,
                "uploaded_at": now_iso
            })

    if target_status in ["Hold", "Support"]:
        # If there was an open item of another type or same type, we resolve it first
        for item in hold_history:
            if item.get("status") == "Open" and item.get("type") != BOD_AUTO_QUERY_TYPE and not item.get("query_key"):
                item["status"] = "Resolved"
                item["resolved_at"] = now_iso
                item["resolved_by"] = full_name
                item["resolution_notes"] = f"Superceded by {target_status}: {desc}"

        # Create new Hold / Support ticket/record
        new_record = {
            "id": record_id,
            "type": target_status,
            "status": "Open",
            "query_reason": desc,
            "created_by": full_name,
            "created_at": now_iso,
            "stage_at_hold": job.current_stage_name,
            "resolution_notes": None,
            "resolved_by": None,
            "resolved_at": None,
            "attachments": saved_attachments,
        }
        hold_history.append(new_record)

        # Unassign the job when placed on Hold or Support
        job.current_assignee = None
        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_assign_history = list(history_list)
        new_assign_history.append({
            "user_id": None,
            "stage": job.current_stage_name,
            "time": now_iso,
            "assigned_by": full_name,
            "action": f"Unassigned on {target_status}: {desc}"
        })
        job.assigned_users = new_assign_history
        flag_modified(job, "assigned_users")

        # Also clear assignee in current stage_history
        if job.stage_history:
            st_history = dict(job.stage_history)
            if job.current_stage_name in st_history:
                st_data = dict(st_history[job.current_stage_name])
                st_data["assignee"] = None
                st_history[job.current_stage_name] = st_data
                job.stage_history = st_history
                flag_modified(job, "stage_history")
    elif target_status == "Active":
        # Resolve any currently Open Hold or Support records
        resolved_any = False
        for item in hold_history:
            if item.get("status") == "Open" and item.get("type") != BOD_AUTO_QUERY_TYPE:
                item["status"] = "Resolved"
                item["resolved_at"] = now_iso
                item["resolved_by"] = full_name
                item["resolution_notes"] = desc
                if saved_attachments:
                    existing_att = item.get("resolution_attachments") or []
                    item["resolution_attachments"] = existing_att + saved_attachments
                resolved_any = True

        if not resolved_any:
            # If no open record was found (e.g. legacy), record a resolution entry
            hold_history.append({
                "id": record_id,
                "type": old_status if old_status in ["Hold", "Support"] else "Status Change",
                "status": "Resolved",
                "query_reason": "Previously marked as hold/support",
                "created_by": full_name,
                "created_at": now_iso,
                "stage_at_hold": job.current_stage_name,
                "resolution_notes": desc,
                "resolved_by": full_name,
                "resolved_at": now_iso,
                "resolution_attachments": saved_attachments,
            })

        # Unassign the job when resolved back to Active (Yet to Start)
        job.current_assignee = None
        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_assign_history = list(history_list)
        new_assign_history.append({
            "user_id": None,
            "stage": job.current_stage_name,
            "time": now_iso,
            "assigned_by": full_name,
            "action": f"Unassigned on Resolve: {desc}"
        })
        job.assigned_users = new_assign_history
        flag_modified(job, "assigned_users")

        if job.stage_history:
            st_history = dict(job.stage_history)
            if job.current_stage_name in st_history:
                st_data = dict(st_history[job.current_stage_name])
                st_data["assignee"] = None
                st_history[job.current_stage_name] = st_data
                job.stage_history = st_history
                flag_modified(job, "stage_history")

    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")

    # 2. Also keep timeline entry in due_date_history for unified auditing
    history_entry = {
        "field": "Status",
        "old_status": old_status,
        "new_status": target_status,
        "reason": desc,
        "action": "Resolve" if target_status == "Active" else f"Report {target_status}",
        "changed_by": full_name,
        "timestamp": now_iso,
        "changes": [
            {
                "field": "Status",
                "old": old_status,
                "new": target_status
            }
        ]
    }
    due_history = list(job.due_date_history) if job.due_date_history else []
    due_history.append(history_entry)
    job.due_date_history = due_history
    flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "job_id": job.id,
        "new_status": job.status,
        "hold_support_history": job.hold_support_history,
        "due_date_history": job.due_date_history
    }


def _sync_hold_status(job, hold_history: list, full_name: str, now_iso: str, reason: str) -> None:
    """
    Keep the job status in step with its open holds: Hold while any hold/support ticket (including a query
    sent to the customer) is open, Active once none are. Only Active and Hold jobs are changed.
    """
    if job.status not in ("Active", "Hold"):
        return
    still_held = any(r.get("status") == "Open" and r.get("type") in ("Hold", "Support") for r in hold_history)
    old_status = job.status
    if still_held and old_status == "Active":
        new_status = "Hold"
    elif not still_held and old_status == "Hold":
        new_status = "Active"
    else:
        return
    job.status = new_status
    due_history = list(job.due_date_history) if job.due_date_history else []
    due_history.append({
        "field": "Status",
        "old_status": old_status,
        "new_status": new_status,
        "reason": reason,
        "action": "Resolve" if new_status == "Active" else "Report Hold",
        "changed_by": full_name,
        "timestamp": now_iso,
        "changes": [{"field": "Status", "old": old_status, "new": new_status}],
    })
    job.due_date_history = due_history
    flag_modified(job, "due_date_history")


@router.put("/jobs/{job_id}/queries/{record_id}/resolve")
def resolve_job_query(
    job_id: int,
    record_id: str,
    description: str = Form(""),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Resolve one auto-raised BOD query (Job Analysis defaults). Other queries and the job status are untouched.
    Resolution notes are optional; without them the query is recorded as resolved with no notes."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    raw_reply = (description or "").strip()

    hold_history = list(job.hold_support_history or [])
    # Default queries, whether still open or already sent to the customer (sent ones are type Hold)
    record = next(
        (
            r for r in hold_history
            if r.get("id") == record_id and r.get("query_key") and r.get("type") in (BOD_AUTO_QUERY_TYPE, "Hold")
        ),
        None,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Query not found")
    if record.get("status") != "Open":
        raise HTTPException(status_code=400, detail="Query is already resolved")
    if record.get("sent_to_customer") and not raw_reply:
        raise HTTPException(status_code=400, detail="Enter the customer's reply before closing this query.")
    desc = raw_reply or "Resolved (no notes)"

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    now_iso = datetime.now(timezone.utc).isoformat()
    record["status"] = "Resolved"
    record["resolution_notes"] = desc
    record["resolved_by"] = full_name
    record["resolved_at"] = now_iso
    conv = list(record.get("conversation") or [])
    conv.append({
        "role": "customer",
        "message": desc,
        "by": full_name,
        "at": now_iso,
    })
    record["conversation"] = conv

    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")
    _sync_hold_status(job, hold_history, full_name, now_iso, desc)
    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "job_id": job.id,
        "record_id": record_id,
        "hold_support_history": job.hold_support_history,
    }


@router.put("/jobs/{job_id}/queries/{record_id}/unresolve")
def unresolve_job_query(
    job_id: int,
    record_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Set a resolved default query back to unresolved. A query sent to the customer stays sent."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    hold_history = list(job.hold_support_history or [])
    record = next(
        (r for r in hold_history if r.get("id") == record_id and r.get("query_key")),
        None,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Query not found")
    if record.get("status") != "Resolved":
        raise HTTPException(status_code=400, detail="Query is not resolved")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    from app.domains.books_on_demand.config import BOD_AUTO_QUERY_TYPE
    now_iso = datetime.now(timezone.utc).isoformat()
    record["type"] = BOD_AUTO_QUERY_TYPE
    record["status"] = "Open"
    record["sent_to_customer"] = False
    record["unresolved_by"] = full_name
    record["unresolved_at"] = now_iso
    record["resolution_notes"] = None
    record["resolved_by"] = None
    record["resolved_at"] = None

    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")
    _sync_hold_status(job, hold_history, full_name, now_iso, "Query reopened")
    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "job_id": job.id,
        "record_id": record_id,
        "hold_support_history": job.hold_support_history,
    }


@router.put("/jobs/{job_id}/hold-tickets/{ticket_id}/answer")
def answer_hold_ticket(
    job_id: int,
    ticket_id: str,
    description: str = Form(...),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """
    Answer one open Hold ticket (customer reply). Only this ticket is resolved; the job goes back to Active
    once no open Hold/Support tickets remain.
    """
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    desc = (description or "").strip()
    if not desc:
        raise HTTPException(status_code=400, detail="Answer is required.")

    hold_history = list(job.hold_support_history or [])
    record = next(
        (r for r in hold_history if r.get("id") == ticket_id and r.get("type") == "Hold"),
        None,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Hold ticket not found")
    if record.get("status") != "Open":
        raise HTTPException(status_code=400, detail="This query is already answered")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    now_iso = datetime.now(timezone.utc).isoformat()

    saved_attachments = []
    allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".xlsx", ".xls", ".csv", ".doc", ".docx"}
    upload_files = [f for f in (files or []) if f and f.filename]
    if upload_files:
        settings = get_settings()
        upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
        project_name = job.project_name or str(job.id)
        hold_files_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "hold_attachments", ticket_id)
        os.makedirs(hold_files_dir, exist_ok=True)
        for upload_file in upload_files:
            orig_name = os.path.basename(upload_file.filename)
            _, ext = os.path.splitext(orig_name)
            if ext.lower() not in allowed_extensions:
                continue
            safe_filename = f"{ticket_id}_{orig_name}"
            dest_path = os.path.join(hold_files_dir, safe_filename)
            with open(dest_path, "wb") as buffer:
                shutil.copyfileobj(upload_file.file, buffer)
            saved_attachments.append({
                "filename": orig_name,
                "saved_filename": safe_filename,
                "filepath": dest_path,
                "size": os.path.getsize(dest_path),
                "uploaded_at": now_iso,
            })

    record["status"] = "Resolved"
    record["resolution_notes"] = desc
    record["resolved_by"] = full_name
    record["resolved_at"] = now_iso
    conv = list(record.get("conversation") or [])
    conv.append({
        "role": "customer",
        "message": desc,
        "by": full_name,
        "at": now_iso,
    })
    record["conversation"] = conv
    if saved_attachments:
        record["resolution_attachments"] = (record.get("resolution_attachments") or []) + saved_attachments

    still_open = any(r.get("status") == "Open" and r.get("type") in ("Hold", "Support") for r in hold_history)
    old_status = job.status or "Active"
    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")

    if not still_open and old_status != "Active":
        job.status = "Active"
        due_history = list(job.due_date_history) if job.due_date_history else []
        due_history.append({
            "field": "Status",
            "old_status": old_status,
            "new_status": "Active",
            "reason": desc,
            "action": "Resolve",
            "changed_by": full_name,
            "timestamp": now_iso,
            "changes": [{"field": "Status", "old": old_status, "new": "Active"}],
        })
        job.due_date_history = due_history
        flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "job_id": job.id,
        "new_status": job.status,
        "hold_support_history": job.hold_support_history,
        "due_date_history": job.due_date_history,
    }


@router.post("/jobs/{job_id}/email-customer-queries")
def email_customer_queries(
    job_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Email the manager every open query that was moved to the customer (BOD_MANAGER_EMAIL)."""
    settings = get_settings()
    manager_email = (getattr(settings, "BOD_MANAGER_EMAIL", "") or "").strip()
    if not manager_email:
        raise HTTPException(status_code=400, detail="BOD_MANAGER_EMAIL is not set in the environment.")

    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    queries = [
        {"query_reason": r.get("query_reason"), "finding": r.get("customer_question")}
        for r in (job.hold_support_history or [])
        if r.get("sent_to_customer") and r.get("status") == "Open"
    ]
    if not queries:
        raise HTTPException(status_code=400, detail="No queries have been moved to the customer.")

    project_name = job.project_name or job.pdf_filename or str(job.id)
    if not send_bod_customer_queries_email(manager_email, project_name, queries):
        raise HTTPException(status_code=502, detail="Email could not be sent. Check the SMTP settings and try again.")

    return {"status": "success", "emailed_to": manager_email, "query_count": len(queries)}


@router.put("/jobs/{job_id}/queries/{record_id}/finding")
def save_query_finding(
    job_id: int,
    record_id: str,
    finding: str = Form(...),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Save the team's finding for one open query. The finding is what gets sent to the customer."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    text = (finding or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Finding is required.")

    hold_history = list(job.hold_support_history or [])
    record = next(
        (r for r in hold_history if r.get("id") == record_id and r.get("type") == BOD_AUTO_QUERY_TYPE),
        None,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Query not found")
    if record.get("status") != "Open" or record.get("sent_to_customer"):
        raise HTTPException(status_code=400, detail="Finding can only be changed on an open query that has not been sent")

    record["finding"] = text
    record["finding_saved_at"] = datetime.now(timezone.utc).isoformat()
    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")
    db.commit()
    db.refresh(job)
    return {"status": "success", "job_id": job.id, "hold_support_history": job.hold_support_history}


@router.put("/jobs/{job_id}/queries/{record_id}/ask-customer")
def ask_customer_about_query(
    job_id: int,
    record_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """
    Send one auto-raised query to the customer. The query itself becomes a Hold ticket (no separate record),
    and the job is put on Hold so it shows on the customer dashboard.
    """
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    hold_history = list(job.hold_support_history or [])
    record = next(
        (r for r in hold_history if r.get("id") == record_id and r.get("type") == BOD_AUTO_QUERY_TYPE),
        None,
    )
    if not record:
        raise HTTPException(status_code=404, detail="Query not found")
    if record.get("status") != "Open":
        raise HTTPException(status_code=400, detail="Query is already resolved")
    if record.get("sent_to_customer"):
        raise HTTPException(status_code=400, detail="Query has already been sent to the customer")
    finding = (record.get("finding") or "").strip()
    if not finding:
        raise HTTPException(status_code=400, detail="Save your finding for this query before asking the customer.")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    now_iso = datetime.now(timezone.utc).isoformat()
    old_status = job.status or "Active"

    # Convert the query into a Hold ticket in place
    record["type"] = "Hold"
    record["customer_question"] = finding
    record["sent_to_customer"] = True
    record["sent_to_customer_at"] = now_iso
    record["customer_ticket_id"] = None
    if not record.get("title") and record.get("query_key"):
        from app.domains.books_on_demand.config import BOD_QUERY_CATALOG
        q_meta = BOD_QUERY_CATALOG.get(record.get("query_key"))
        if q_meta and q_meta.get("title"):
            record["title"] = q_meta["title"]
    conv = list(record.get("conversation") or [])
    conv.append({
        "role": "team",
        "message": finding,
        "by": full_name,
        "at": now_iso,
    })
    record["conversation"] = conv
    job.hold_support_history = hold_history
    flag_modified(job, "hold_support_history")

    # Same side effects as a manual Hold: job status, unassign, audit trail
    job.status = "Hold"
    job.current_assignee = None
    assign_history = list(job.assigned_users) if isinstance(job.assigned_users, list) else []
    assign_history.append({
        "user_id": None,
        "stage": job.current_stage_name,
        "time": now_iso,
        "assigned_by": full_name,
        "action": f"Unassigned on Hold: sent to customer ({record.get('query_key') or record_id})",
    })
    job.assigned_users = assign_history
    flag_modified(job, "assigned_users")
    if job.stage_history and job.current_stage_name in job.stage_history:
        st_history = dict(job.stage_history)
        st_data = dict(st_history[job.current_stage_name])
        st_data["assignee"] = None
        st_history[job.current_stage_name] = st_data
        job.stage_history = st_history
        flag_modified(job, "stage_history")

    due_history = list(job.due_date_history) if job.due_date_history else []
    due_history.append({
        "field": "Status",
        "old_status": old_status,
        "new_status": "Hold",
        "reason": f"Customer query ({record.get('query_key') or record_id}): {record.get('query_reason')}",
        "action": "Report Hold",
        "changed_by": full_name,
        "timestamp": now_iso,
        "changes": [{"field": "Status", "old": old_status, "new": "Hold"}],
    })
    job.due_date_history = due_history
    flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "job_id": job.id,
        "new_status": job.status,
        "hold_support_history": job.hold_support_history,
    }


@router.get("/jobs/{job_id}/hold-attachments/{record_id}/{filename}")
def download_hold_attachment(
    job_id: int,
    record_id: str,
    filename: str,
    db: Session = Depends(get_db)
):
    """Download an attachment uploaded during a Hold / Support ticket."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    project_name = job.project_name or str(job.id)
    hold_files_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "hold_attachments", record_id)

    safe_target = os.path.basename(filename)
    dest_path = os.path.join(hold_files_dir, safe_target)

    if not os.path.exists(dest_path):
        prefixed = f"{record_id}_{safe_target}"
        dest_path_prefixed = os.path.join(hold_files_dir, prefixed)
        if os.path.exists(dest_path_prefixed):
            dest_path = dest_path_prefixed

    # Fallback: if not found directly in record_id folder, search other hold folders for this job
    if not os.path.exists(dest_path) or not os.path.isfile(dest_path):
        base_hold_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "hold_attachments")
        if os.path.exists(base_hold_dir):
            # Check all subdirectories
            for sub_dir in os.listdir(base_hold_dir):
                candidate_dir = os.path.join(base_hold_dir, sub_dir)
                if os.path.isdir(candidate_dir):
                    candidate_file = os.path.join(candidate_dir, safe_target)
                    if os.path.exists(candidate_file) and os.path.isfile(candidate_file):
                        dest_path = candidate_file
                        break
                    # Also try prefixing with sub_dir
                    candidate_prefixed = os.path.join(candidate_dir, f"{sub_dir}_{safe_target}")
                    if os.path.exists(candidate_prefixed) and os.path.isfile(candidate_prefixed):
                        dest_path = candidate_prefixed
                        break

    if not os.path.exists(dest_path) or not os.path.isfile(dest_path):
        raise HTTPException(status_code=404, detail="Attachment not found")

    display_name = safe_target
    if display_name.startswith(f"{record_id}_"):
        display_name = display_name[len(record_id) + 1:]

    content_type, _ = mimetypes.guess_type(dest_path)
    viewable_types = {
        'image/png', 'image/jpeg', 'image/jpg', 'image/gif', 'image/webp', 'image/svg+xml',
        'application/pdf', 'text/plain'
    }

    if content_type in viewable_types:
        ascii_name = display_name.encode('ascii', 'ignore').decode('ascii') or 'file'
        encoded_name = quote(display_name.encode('utf-8'))
        headers = {"Content-Disposition": f'inline; filename="{ascii_name}"; filename*=utf-8\'\'{encoded_name}'}
        return FileResponse(path=dest_path, media_type=content_type, headers=headers)

    return FileResponse(path=dest_path, filename=display_name, media_type=content_type or 'application/octet-stream')


class BodReopenRequest(BaseModel):
    reason: str


@router.post("/jobs/{job_id}/reopen")
def reopen_job(
    job_id: int,
    reason: str = Form(...),
    points_json: Optional[str] = Form(None),
    files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """
    Reopens an already completed job for corrections.
    Accepts correction reason and optional attachments (image, pdf, excel, docx).
    Moves the job to QC stage (YTS unassigned) and updates version (R1, R2, ...).
    """
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    reason_str = (reason or "").strip()
    if not reason_str:
        raise HTTPException(status_code=400, detail="Correction Reason is required to reopen the job")

    if job.status != "Completed" and job.current_stage_name != "Archive":
        raise HTTPException(status_code=400, detail="Only completed jobs can be reopened")

    fn = (getattr(current_user, "first_name", None) or "").strip() if current_user else ""
    ln = (getattr(current_user, "last_name", None) or "").strip() if current_user else ""
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown")) if current_user else "Unknown"

    now_iso = datetime.now(timezone.utc).isoformat()

    # Calculate next version: R1, R2, R3...
    existing_reopens = list(job.reopen_history) if job.reopen_history else []
    next_ver_num = len(existing_reopens) + 1
    new_version = f"R{next_ver_num}"

    # Previous stage/status
    prev_stage = job.current_stage_name
    prev_status = job.status

    # Save uploaded files into project directory
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    project_name = job.project_name or str(job.id)
    reopen_files_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "reopen_attachments", new_version)
    os.makedirs(reopen_files_dir, exist_ok=True)

    saved_attachments = []
    allowed_extensions = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".xlsx", ".xls", ".csv", ".doc", ".docx"}

    for upload_file in files:
        if not upload_file or not upload_file.filename:
            continue
        orig_name = os.path.basename(upload_file.filename)
        _, ext = os.path.splitext(orig_name)
        if ext.lower() not in allowed_extensions:
            continue

        safe_filename = f"{new_version}_{orig_name}"
        dest_path = os.path.join(reopen_files_dir, safe_filename)
        with open(dest_path, "wb") as buffer:
            shutil.copyfileobj(upload_file.file, buffer)

        file_size = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
        saved_attachments.append({
            "filename": orig_name,
            "saved_filename": safe_filename,
            "filepath": dest_path,
            "size": file_size,
            "uploaded_at": now_iso
        })

    # Record in reopen_history
    reopen_entry = {
        "revision": new_version,
        "version": new_version,
        "reason": reason_str,
        "reopened_by": full_name,
        "reopened_at": now_iso,
        "previous_stage": prev_stage,
        "previous_status": prev_status,
        "attachments": saved_attachments
    }
    if points_json:
        try:
            raw_points = json.loads(points_json)
            if isinstance(raw_points, list):
                structured_points = []
                offset = 0
                for idx, rp in enumerate(raw_points):
                    desc = str((rp or {}).get("description") or "").strip()
                    fc = int((rp or {}).get("file_count") or 0)
                    pt_atts = saved_attachments[offset:offset + fc] if fc > 0 else []
                    draft_atts = []
                    settings_obj = get_settings()
                    up_dir = getattr(settings_obj, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
                    draft_dir = os.path.join(up_dir, "bod", "BOD", job.project_name or str(job_id), "reopen_draft")
                    reopen_att_dir = os.path.join(up_dir, "bod", "BOD", job.project_name or str(job_id), "reopen_attachments", new_version)
                    for a in ((rp or {}).get("draft_attachments") or []):
                        if not isinstance(a, dict) or not a.get("saved_filename"):
                            continue
                        sf = os.path.basename(str(a["saved_filename"]))
                        src = os.path.join(draft_dir, sf)
                        if os.path.exists(src):
                            os.makedirs(reopen_att_dir, exist_ok=True)
                            import shutil
                            shutil.move(src, os.path.join(reopen_att_dir, sf))
                        draft_atts.append({"filename": str(a.get("filename") or ""), "saved_filename": sf})
                    pt_atts = [*draft_atts, *pt_atts]
                    offset += max(0, fc)
                    if desc:
                        structured_points.append({
                            "id": f"{new_version}_pt_{idx + 1}",
                            "description": desc,
                            "attachments": pt_atts,
                            "status": "open",
                            "fixed_by": None,
                            "fixed_at": None,
                            "fix_note": None,
                        })
                if structured_points:
                    reopen_entry["points"] = structured_points
        except Exception:
            pass
    existing_reopens.append(reopen_entry)
    job.reopen_history = existing_reopens
    job.reopen_draft = None
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(job, "reopen_history")

    # Delete older EPUB validator output reports (epubcheck, css, ace, validations) on reopen
    try:
        import shutil
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR as EV_UPLOAD_DIR
        ev_folder_name = job.project_name or _resolve_job_isbn(job)
        if ev_folder_name:
            ev_base = os.path.join(EV_UPLOAD_DIR, ev_folder_name)
            for sub in ("epubcheck", "css", "ace", "validations"):
                sub_path = os.path.join(ev_base, sub)
                if os.path.exists(sub_path):
                    shutil.rmtree(sub_path, ignore_errors=True)
    except Exception:
        pass

    job.revision = new_version
    job.bod_review_status = "Revise"
    job.bod_assignee = None

    # Move job to stage: QC, status: Active, current_assignee: None (YTS)
    settings = get_settings()
    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    qc_index = stages.index("QC") if "QC" in stages else 3

    job.current_stage_name = "QC"
    job.current_stage_index = qc_index
    job.current_assignee = None
    job.status = "Active"

    # Preserve previous completed QC stage runs under stage_history without overwriting
    history = dict(job.stage_history) if job.stage_history else {}
    qc_data = dict(history.get("QC", {})) if history.get("QC") else {}

    # Extract existing runs list or initialize with the initial run (R0)
    prev_runs = list(qc_data.get("runs", []))
    if not prev_runs and qc_data.get("start_time"):
        # Save original R0 run before resetting
        prev_runs.append({
            "version": "R0",
            "start_time": qc_data.get("start_time"),
            "end_time": qc_data.get("end_time"),
            "assignee": qc_data.get("assignee")
        })

    # Add the current active cycle entry
    current_run = {
        "version": new_version,
        "start_time": now_iso,
        "end_time": None,
        "assignee": None
    }
    prev_runs.append(current_run)

    # Set QC data with current cycle info and all previous runs preserved
    qc_data["start_time"] = now_iso
    qc_data["end_time"] = None
    qc_data["assignee"] = None
    qc_data["version"] = new_version
    qc_data["runs"] = prev_runs
    history["QC"] = qc_data
    job.stage_history = history
    flag_modified(job, "stage_history")

    # Add assignment history entry
    hist_list = list(job.assigned_users) if job.assigned_users else []
    hist_list.append({
        "user_id": None,
        "stage": "QC",
        "time": now_iso,
        "assigned_by": full_name,
        "action": f"Reopened to QC ({new_version}): {reason}"
    })
    job.assigned_users = hist_list
    flag_modified(job, "assigned_users")

    # Add audit entry in due_date_history
    audit_entry = {
        "field": "Reopen",
        "version": new_version,
        "old_status": prev_status,
        "new_status": "Active",
        "reason": reason_str,
        "action": f"Reopened ({new_version})",
        "changed_by": full_name,
        "timestamp": now_iso,
        "attachments_count": len(saved_attachments),
        "changes": [
            {
                "field": "Stage",
                "old": prev_stage,
                "new": "QC"
            },
            {
                "field": "Status",
                "old": prev_status,
                "new": "Active"
            },
            {
                "field": "Revision",
                "old": job.revision,
                "new": new_version
            }
        ]
    }
    due_history = list(job.due_date_history) if job.due_date_history else []
    due_history.append(audit_entry)
    job.due_date_history = due_history
    flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    return {
        "status": "success",
        "message": f"Job reopened successfully as revision {new_version}",
        "revision": job.revision,
        "version": getattr(job, "version", None) or job.revision,
        "reopen_history": job.reopen_history,
        "job": {
            "id": job.id,
            "revision": job.revision,
            "version": getattr(job, "version", None) or job.revision,
            "status": job.status,
            "current_stage_name": job.current_stage_name,
            "current_assignee": job.current_assignee,
            "reopen_history": job.reopen_history,
            "stage_history": job.stage_history
        }
    }


@router.get("/jobs/{job_id}/reopen-draft")
def get_reopen_draft(
    job_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Fetch the latest draft revise points from DB."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"reopen_draft": job.reopen_draft or []}


@router.put("/jobs/{job_id}/reopen-draft")
def save_reopen_draft(
    job_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Save or clear draft revise points in DB before final submit."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    raw_points = payload.get("points")
    cleaned = []
    for p in (raw_points or []):
        if not isinstance(p, dict):
            continue
        desc = str(p.get("description") or "")
        atts = [
            {"filename": str(a.get("filename") or ""), "saved_filename": str(a.get("saved_filename") or "")}
            for a in (p.get("attachments") or [])
            if isinstance(a, dict) and a.get("saved_filename")
        ]
        if desc.strip() or atts:
            cleaned.append({"description": desc, "attachments": atts})
    job.reopen_draft = cleaned or None
    db.commit()
    return {"reopen_draft": job.reopen_draft or []}


@router.post("/jobs/{job_id}/reopen-draft/upload")
async def upload_reopen_draft_file(
    job_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Upload an attachment for a reopen draft so it persists across refreshes/windows."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    draft_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name or str(job_id), "reopen_draft")
    os.makedirs(draft_dir, exist_ok=True)
    import uuid
    safe_name = os.path.basename(file.filename or "attachment")
    unique_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
    dest = os.path.join(draft_dir, unique_name)
    content = await file.read()
    with open(dest, "wb") as f:
        f.write(content)
    return {"filename": safe_name, "saved_filename": unique_name}


@router.put("/jobs/{job_id}/revise-points/{point_id}")
def update_revise_point(
    job_id: int,
    point_id: str,
    payload: dict,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    new_status = (payload.get("status") or "").strip().lower()
    if new_status not in ("open", "fixed", "verified"):
        raise HTTPException(status_code=400, detail="Invalid point status")

    fn = (getattr(current_user, "first_name", None) or "").strip() if current_user else ""
    ln = (getattr(current_user, "last_name", None) or "").strip() if current_user else ""
    actor_name = (f"{fn} {ln}".strip() if (fn or ln) else getattr(current_user, "username", "Unknown")) if current_user else "Unknown"
    now_iso = datetime.now(timezone.utc).isoformat()
    fix_note = (payload.get("fix_note") or "").strip() or None
    error_category = (payload.get("error_category") or "").strip() or None

    history = list(job.reopen_history or [])
    found = False
    for rev in history:
        pts = rev.get("points")
        if not isinstance(pts, list):
            continue
        for pt in pts:
            if pt.get("id") == point_id:
                pt["status"] = new_status
                if new_status == "fixed":
                    pt["fixed_by"] = actor_name
                    pt["fixed_at"] = now_iso
                    if fix_note is not None:
                        pt["fix_note"] = fix_note
                    if error_category is not None:
                        pt["error_category"] = error_category
                elif new_status == "open":
                    pt["fixed_by"] = None
                    pt["fixed_at"] = None
                found = True
                break
        if found:
            break

    if not found:
        raise HTTPException(status_code=404, detail="Revise point not found")

    job.reopen_history = history
    flag_modified(job, "reopen_history")
    db.commit()
    db.refresh(job)
    return {"message": "Revise point updated", "reopen_history": job.reopen_history}


@router.get("/jobs/{job_id}/reopen-attachments/{version}/{filename}")
def download_reopen_attachment(
    job_id: int,
    version: str,
    filename: str,
    db: Session = Depends(get_db)
):
    """Download an attachment uploaded during a job reopen cycle."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    project_name = job.project_name or str(job.id)
    reopen_files_dir = os.path.join(upload_dir, "bod", "BOD", project_name, "reopen_attachments", version)

    # Sanitize filename
    safe_target = os.path.basename(filename)
    dest_path = os.path.join(reopen_files_dir, safe_target)

    # Also search by matching filename without the prefix if needed
    if not os.path.exists(dest_path):
        prefixed = f"{version}_{safe_target}"
        dest_path_prefixed = os.path.join(reopen_files_dir, prefixed)
        if os.path.exists(dest_path_prefixed):
            dest_path = dest_path_prefixed

    if not os.path.exists(dest_path) or not os.path.isfile(dest_path):
        raise HTTPException(status_code=404, detail="Attachment not found")

    display_name = safe_target
    if display_name.startswith(f"{version}_"):
        display_name = display_name[len(version) + 1:]

    content_type, _ = mimetypes.guess_type(dest_path)
    viewable_types = {
        'image/png', 'image/jpeg', 'image/jpg', 'image/gif', 'image/webp', 'image/svg+xml',
        'application/pdf', 'text/plain'
    }

    if content_type in viewable_types:
        ascii_name = display_name.encode('ascii', 'ignore').decode('ascii') or 'file'
        encoded_name = quote(display_name.encode('utf-8'))
        headers = {"Content-Disposition": f'inline; filename="{ascii_name}"; filename*=utf-8\'\'{encoded_name}'}
        return FileResponse(path=dest_path, media_type=content_type, headers=headers)

    return FileResponse(path=dest_path, filename=display_name, media_type=content_type or 'application/octet-stream')


@router.put("/jobs/{job_id}/due-date")
def update_due_date(
    job_id: int, 
    payload: BodDueDateRequest, 
    db: Session = Depends(get_db), 
    current_user = Depends(get_current_user_from_cookie)
):
    """Update due date of a BOD job (Manager only)."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    new_date = None
    if payload.due_date:
        try:
            new_date = datetime.fromisoformat(payload.due_date.replace('Z', '+00:00'))
            if new_date.tzinfo is None:
                new_date = new_date.replace(tzinfo=LOCAL_TZ)
            else:
                new_date = new_date.astimezone(LOCAL_TZ)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    old_due_local = job.due_date.astimezone(LOCAL_TZ) if (job.due_date and job.due_date.tzinfo) else job.due_date
    old_str = old_due_local.strftime("%d %b %Y") if old_due_local else None
    new_str = new_date.strftime("%d %b %Y") if new_date else None

    changes = [
        {
            "field": "Due Date",
            "old": old_str,
            "new": new_str
        }
    ]

    history_entry = {
        "date": payload.due_date,
        "reason": payload.reason,
        "changed_by": full_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "changes": changes
    }
    
    history = list(job.due_date_history) if job.due_date_history else []
    history.append(history_entry)
    
    job.due_date = new_date
    job.due_date_history = history
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(job, "due_date_history")
    db.commit()
    
    return {"status": "success"}


class BodAnalysisUpdateRequest(BaseModel):
    pdf_page_count: Optional[int] = None
    pdf_type: Optional[str] = None
    pdf_language: Optional[str] = None
    complexity: Optional[str] = None
    isbn: Optional[str] = None
    eisbn: Optional[str] = None
    title: Optional[str] = None
    due_date: Optional[str] = None
    due_date_reason: Optional[str] = None


@router.put("/jobs/{job_id}/analysis")
def update_job_analysis(
    job_id: int, 
    payload: BodAnalysisUpdateRequest, 
    db: Session = Depends(get_db), 
    current_user = Depends(get_current_user_from_cookie)
):
    """Update job analysis step details: Pages, Type, Language, Due Date. Tracks only changed fields in history."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.current_stage_name != "Job Analysis":
        raise HTTPException(status_code=400, detail="Job analysis can only be updated in 'Job Analysis' stage")

    changes = []

    # 1. Pages
    if payload.pdf_page_count is not None and payload.pdf_page_count != job.pdf_page_count:
        old_val = f"{job.pdf_page_count} pages" if job.pdf_page_count is not None else None
        new_val = f"{payload.pdf_page_count} pages"
        changes.append({
            "field": "Pages",
            "old": old_val,
            "new": new_val
        })
        job.pdf_page_count = payload.pdf_page_count

    # Complexity
    if payload.complexity is not None:
        new_comp = payload.complexity.strip() if payload.complexity else None
        old_comp = (job.complexity or "").strip() or None
        if new_comp != old_comp:
            changes.append({
                "field": "Complexity",
                "old": old_comp,
                "new": new_comp,
            })
            job.complexity = new_comp

    # 2. PDF Type
    type_changed = False
    if payload.pdf_type is not None:
        new_type = payload.pdf_type.strip() if payload.pdf_type else ""
        old_type = (job.pdf_type or "").strip()
        if new_type != old_type:
            type_changed = True
            changes.append({
                "field": "PDF Type",
                "old": old_type if old_type else None,
                "new": new_type if new_type else None
            })
            job.pdf_type = new_type or None

    # 3. Language
    if payload.pdf_language is not None:
        new_lang = payload.pdf_language.strip() if payload.pdf_language else ""
        old_lang = (job.pdf_language or "").strip()
        if new_lang != old_lang:
            changes.append({
                "field": "Language",
                "old": old_lang if old_lang else None,
                "new": new_lang if new_lang else None
            })
            job.pdf_language = new_lang or None

    # 4. ISBN & eISBN
    if payload.isbn is not None:
        new_isbn = payload.isbn.strip() if payload.isbn else ""
        old_isbn = (getattr(job, "isbn", None) or "").strip()
        if new_isbn != old_isbn:
            changes.append({
                "field": "ISBN",
                "old": old_isbn if old_isbn else None,
                "new": new_isbn if new_isbn else None
            })
            job.isbn = new_isbn or None

    if payload.eisbn is not None:
        new_eisbn = payload.eisbn.strip() if payload.eisbn else ""
        old_eisbn = (getattr(job, "eisbn", None) or "").strip()
        if new_eisbn != old_eisbn:
            changes.append({
                "field": "eISBN",
                "old": old_eisbn if old_eisbn else None,
                "new": new_eisbn if new_eisbn else None
            })
            job.eisbn = new_eisbn or None

    # 4b. Title
    if payload.title is not None:
        new_title = payload.title.strip() if payload.title else ""
        old_title = (getattr(job, "title", None) or "").strip()
        if new_title != old_title:
            changes.append({
                "field": "Title",
                "old": old_title if old_title else None,
                "new": new_title if new_title else None
            })
            job.title = new_title or None

    # 5. Due Date
    old_due_local = job.due_date.astimezone(LOCAL_TZ) if (job.due_date and job.due_date.tzinfo) else job.due_date
    if payload.due_date is not None and payload.due_date.strip():
        new_due_date = None
        try:
            new_due_date = datetime.fromisoformat(payload.due_date.replace('Z', '+00:00'))
            if new_due_date.tzinfo is None:
                new_due_date = new_due_date.replace(tzinfo=LOCAL_TZ)
            else:
                new_due_date = new_due_date.astimezone(LOCAL_TZ)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format")

        old_ymd = old_due_local.strftime("%Y-%m-%d") if old_due_local else None
        new_ymd = new_due_date.strftime("%Y-%m-%d") if new_due_date else None

        if old_ymd != new_ymd:
            old_str = old_due_local.strftime("%d %b %Y") if old_due_local else None
            new_str = new_due_date.strftime("%d %b %Y") if new_due_date else None
            changes.append({
                "field": "Due Date",
                "old": old_str,
                "new": new_str
            })
            job.due_date = new_due_date
    elif type_changed:
        new_due_date = calculate_bod_due_date(job.pdf_type, job.pdf_page_count, job.created_at)
        new_due_local = new_due_date.astimezone(LOCAL_TZ) if (new_due_date and new_due_date.tzinfo) else new_due_date
        old_ymd = old_due_local.strftime("%Y-%m-%d") if old_due_local else None
        new_ymd = new_due_local.strftime("%Y-%m-%d") if new_due_local else None

        if old_ymd != new_ymd:
            old_str = old_due_local.strftime("%d %b %Y") if old_due_local else None
            new_str = new_due_local.strftime("%d %b %Y") if new_due_local else None
            changes.append({
                "field": "Due Date",
                "old": old_str,
                "new": new_str
            })
            job.due_date = new_due_local

    if changes:
        only_complexity = all(c.get("field") == "Complexity" or c.get("field") == "complexity" for c in changes)
        if not only_complexity and (not payload.due_date_reason or not payload.due_date_reason.strip()):
            raise HTTPException(status_code=400, detail="Update reason is mandatory")

        fn = (getattr(current_user, "first_name", None) or "").strip()
        ln = (getattr(current_user, "last_name", None) or "").strip()
        if fn and ln:
            full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
        else:
            full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

        history_entry = {
            "changes": changes,
            "reason": payload.due_date_reason.strip(),
            "changed_by": full_name,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        if payload.due_date:
            history_entry["date"] = payload.due_date

        history = list(job.due_date_history) if job.due_date_history else []
        history.append(history_entry)
        job.due_date_history = history
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(job, "due_date_history")

    db.commit()
    db.refresh(job)

    prod_info = (job.stage_history or {}).get("Production", {})
    pdf_downloaded = bool(prod_info.get("pdf_downloaded") or prod_info.get("pdf_downloaded_at"))
    resolved_css_path = _resolve_bod_css_report_path(job, None, get_settings(), sync_to_bod=False)

    return {
        "message": "Job analysis updated successfully",
        "job": {
            "id": job.id,
            "pdf_filename": job.pdf_filename,
            "pdf_filepath": job.pdf_filepath,
            "isbn": getattr(job, "isbn", None),
            "eisbn": getattr(job, "eisbn", None),
            "title": getattr(job, "title", None),
            "author": getattr(job, "author", None),
            "publisher": getattr(job, "publisher", None),
            "bod_country": getattr(job, "bod_country", None),
            "pdf_page_count": job.pdf_page_count,
            "pdf_type": job.pdf_type,
            "pdf_language": job.pdf_language,
            "complexity": job.complexity,
            "epub_filename": job.epub_filename,
            "epub_filepath": job.epub_filepath,
            "current_stage_index": job.current_stage_index,
            "current_stage_name": job.current_stage_name,
            "current_assignee": job.current_assignee,
            "assigned_users": job.assigned_users,
            "stage_history": job.stage_history,
            "status": job.status,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "due_date": job.due_date,
            "due_date_history": job.due_date_history,
            "client_name": "BOD",
            "pdf_downloaded": pdf_downloaded,
            "pdf_downloaded_at": prod_info.get("pdf_downloaded_at"),
            "ace_report_filepath": job.ace_report_filepath,
            "ace_report_filename": os.path.basename(job.ace_report_filepath) if job.ace_report_filepath else None,
            "epubcheck_report_filepath": job.epubcheck_report_filepath,
            "epubcheck_report_filename": os.path.basename(job.epubcheck_report_filepath) if job.epubcheck_report_filepath else None,
            "css_report_filepath": resolved_css_path,
            "css_report_filename": (
                f"{job.project_name}_css_report.html"
                if resolved_css_path and os.path.basename(resolved_css_path) == "report.html" and job.project_name
                else (os.path.basename(resolved_css_path) if resolved_css_path else None)
            ),
        }
    }


def _sync_ev_project_assignee(job: BodJob, assignee: Optional[str]) -> None:
    """Keep the linked EPUB validator project's assignee in sync with the BOD job."""
    if not job.project_name:
        return
    try:
        from app.domains.post_prod.epub_validator.services import ev_projects_db
        from app.domains.post_prod.epub_validator.models import EvProject

        ev_db = ev_projects_db.SessionLocal()
        try:
            ev_proj = (
                ev_db.query(EvProject)
                .filter(EvProject.folder_name == job.project_name, EvProject.is_deleted == False)
                .first()
            )
            if ev_proj and ev_proj.assignee != assignee:
                ev_proj.assignee = assignee
                ev_db.commit()
        finally:
            ev_db.close()
    except Exception:
        pass


@router.post("/jobs/{job_id}/assign")
def assign_job(
    job_id: int, 
    payload: Dict[str, Any], 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Assign a user to the current stage of the job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    user_id = payload.get("user_id")
    assigned_by = current_user.username if current_user else "System"

    if not user_id:
        job.current_assignee = None
        
        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_history = list(history_list)
        new_history.append({
            "user_id": None,
            "stage": job.current_stage_name,
            "time": datetime.now(timezone.utc).isoformat(),
            "assigned_by": assigned_by,
            "action": "Unassigned"
        })
        job.assigned_users = new_history
        flag_modified(job, "assigned_users")
        
        history = dict(job.stage_history) if job.stage_history else {}
        stage_data = dict(history.get(job.current_stage_name, {}) or {})
        stage_data["assignee"] = None
        history[job.current_stage_name] = stage_data
        job.stage_history = history
        flag_modified(job, "stage_history")
        
        db.commit()
        db.refresh(job)
        _sync_ev_project_assignee(job, None)
        return {"message": "User unassigned successfully", "job": job}

    job.current_assignee = user_id

    # Update assigned users history
    history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
    new_history = list(history_list)
    new_history.append({
        "user_id": user_id,
        "stage": job.current_stage_name,
        "time": datetime.now(timezone.utc).isoformat(),
        "assigned_by": assigned_by
    })
    job.assigned_users = new_history
    flag_modified(job, "assigned_users")
    
    # Update stage history
    history = dict(job.stage_history) if job.stage_history else {}
    stage_data = dict(history.get(job.current_stage_name, {}) or {})
    stage_data["assignee"] = user_id
    history[job.current_stage_name] = stage_data
    job.stage_history = history
    flag_modified(job, "stage_history")
    
    db.commit()
    db.refresh(job)
    _sync_ev_project_assignee(job, user_id)

    return {"message": "User assigned successfully", "job": job}


class SuspendJobPayload(BaseModel):
    reason: str


@router.post("/jobs/{job_id}/suspend")
def suspend_job(
    job_id: int,
    payload: SuspendJobPayload,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Mark a BOD job as Suspended with a reason so it cannot proceed further."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    reason = (payload.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Suspension reason is required")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    now_iso = datetime.now(timezone.utc).isoformat()
    job.status = "Suspended"
    job.current_assignee = None

    history = dict(job.stage_history) if job.stage_history else {}
    stage_data = dict(history.get(job.current_stage_name, {}) or {})
    stage_data["assignee"] = None
    suspensions = list(stage_data.get("suspensions") or [])
    suspensions.append({
        "reason": reason,
        "suspended_by": full_name,
        "suspended_at": now_iso,
        "revoked_by": None,
        "revoked_at": None,
    })
    stage_data["suspensions"] = suspensions
    history[job.current_stage_name] = stage_data
    job.stage_history = history
    flag_modified(job, "stage_history")

    db.commit()
    db.refresh(job)
    return {"status": "success", "job_id": job.id, "job_status": job.status}


@router.post("/jobs/{job_id}/revoke-suspend")
def revoke_suspend_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Revoke Suspended status on a BOD job and return it to Active."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    fn = (getattr(current_user, "first_name", None) or "").strip()
    ln = (getattr(current_user, "last_name", None) or "").strip()
    if fn and ln:
        full_name = fn if (fn.endswith(f" {ln}") or fn.endswith(ln)) else f"{fn} {ln}"
    else:
        full_name = fn or ln or getattr(current_user, "username", getattr(current_user, "user_name", "Unknown"))

    now_iso = datetime.now(timezone.utc).isoformat()
    job.status = "Active"

    history = dict(job.stage_history) if job.stage_history else {}
    stage_data = dict(history.get(job.current_stage_name, {}) or {})
    suspensions = list(stage_data.get("suspensions") or [])
    for s in reversed(suspensions):
        if not s.get("revoked_at"):
            s["revoked_by"] = full_name
            s["revoked_at"] = now_iso
            break
    stage_data["suspensions"] = suspensions
    history[job.current_stage_name] = stage_data
    job.stage_history = history
    flag_modified(job, "stage_history")

    db.commit()
    db.refresh(job)
    return {"status": "success", "job_id": job.id, "job_status": job.status}


@router.post("/jobs/{job_id}/advance")
def advance_job_stage(job_id: int, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """Advance job to the next stage (e.g., Add job -> Production -> QC -> Archive)."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    return _advance_job_logic(job, background_tasks, db)

def _advance_job_logic(job: BodJob, background_tasks: BackgroundTasks, db: Session):
    settings = get_settings()
    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    
    try:
        curr_idx = stages.index(job.current_stage_name)
    except ValueError:
        curr_idx = job.current_stage_index
    
    if job.status == "Suspended":
        raise HTTPException(status_code=400, detail="Job is Suspended and cannot proceed further.")

    if curr_idx >= len(stages) - 1:
        raise HTTPException(status_code=400, detail="Job is already at the final stage")
        
    # Default queries are raised on entering Job Analysis and must all be resolved before the job can move on
    from app.domains.books_on_demand.config import BOD_AUTO_QUERY_TYPE
    open_auto_queries = [
        r for r in (job.hold_support_history or [])
        if r.get("query_key") and r.get("status") == "Open"
    ]
    if open_auto_queries:
        raise HTTPException(
            status_code=400,
            detail=f"{len(open_auto_queries)} BOD query(ies) still open. Resolve all queries in Hold & Support before advancing.",
        )

    # Mark end time for current stage
    now_iso = datetime.now(timezone.utc).isoformat()
    history = dict(job.stage_history) if job.stage_history else {}
    current_stage = job.current_stage_name
    stage_data = dict(history.get(current_stage, {}) or {})
    stage_data["end_time"] = now_iso
    if job.current_assignee and not stage_data.get("assignee"):
        stage_data["assignee"] = job.current_assignee
    if current_stage == "QC" and "runs" in stage_data:
        runs = list(stage_data.get("runs", []))
        if runs:
            runs[-1]["end_time"] = now_iso
            runs[-1]["assignee"] = job.current_assignee
            stage_data["runs"] = runs
    history[current_stage] = stage_data
    
    # If currently at Ready to Dispatch, advancing requires FTP upload success
    if current_stage == "Ready to Dispatch" or stages[curr_idx + 1] == "Archive":
        success, error = _execute_dispatch_and_upload(job, db, settings)
        if not success:
            raise HTTPException(status_code=400, detail=error or "Failed to upload deliverable to FTP")
        return {"message": "Job dispatched successfully and uploaded to FTP", "job": job}

    if current_stage == "Job Analysis":
        missing_fields = []
        if not (job.eisbn or "").strip():
            missing_fields.append("eISBN")
        if not (job.title or "").strip():
            missing_fields.append("Title")
        if not job.pdf_page_count:
            missing_fields.append("Pages")
        if not (job.pdf_type or "").strip():
            missing_fields.append("PDF Type")
        if not (job.pdf_language or "").strip() or str(job.pdf_language).strip().lower() == "none":
            missing_fields.append("Language")
        if not job.due_date:
            missing_fields.append("Due Date")
        if missing_fields:
            raise HTTPException(
                status_code=400,
                detail=f"All Job Analysis fields are mandatory before advancing to Production. Missing: {', '.join(missing_fields)}",
            )

    # A 0 KB PDF cannot move from Add job to Job Analysis
    if current_stage == "Add job" and stages[curr_idx + 1] == "Job Analysis":
        from app.domains.books_on_demand.tasks import _job_has_csv
        if not _job_has_csv(db, job):
            raise HTTPException(
                status_code=400,
                detail="No CSV row for this job. Add the CSV before moving it to Job Analysis.",
            )
        pdf_path = job.pdf_filepath
        if not pdf_path or not os.path.exists(pdf_path) or os.path.getsize(pdf_path) < 512:
            raise HTTPException(
                status_code=400,
                detail="PDF is 0 KB. Replace the PDF before moving this job to Job Analysis.",
            )

    # Advance
    next_idx = curr_idx + 1
    job.current_stage_index = next_idx
    new_stage = stages[next_idx]
    job.current_stage_name = new_stage
    
    # Set start time for next stage
    new_stage_data = dict(history.get(new_stage, {}) or {})
    new_stage_data["start_time"] = now_iso

    # When moving from 'Add job' to 'Job Analysis', recalculate due date from now (move date)
    if new_stage == "Job Analysis":
        job.due_date = calculate_bod_due_date(job.pdf_type, job.pdf_page_count, datetime.now(timezone.utc))
    
    from sqlalchemy.orm.attributes import flag_modified
    if new_stage == "Ready to Dispatch":
        for rev in (getattr(job, "reopen_history", None) or []):
            for pt in (rev.get("points") or []):
                if (pt.get("status") or "open").lower() != "fixed":
                    raise HTTPException(
                        status_code=400,
                        detail="All revise points must be marked as Fixed before completing QC.",
                    )
        # Auto-assign to BOD Manager (resolved via BOD_MANAGER_EMAIL or fallback to manager username/email)
        from app.domains.auth.models import User
        manager_email = getattr(settings, "BOD_MANAGER_EMAIL", None)
        manager_user = None
        if manager_email:
            manager_user = db.query(User).filter(User.email.ilike(manager_email.strip())).first()
        
        manager_assignee = manager_user.username if manager_user else (manager_email or "System")
        manager_full_name = ""
        if manager_user:
            fn = (manager_user.first_name or "").strip()
            ln = (manager_user.last_name or "").strip()
            manager_full_name = f"{fn} {ln}".strip() or manager_assignee
        else:
            manager_full_name = manager_assignee

        job.current_assignee = manager_assignee
        new_stage_data["assignee"] = manager_assignee

        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_history = list(history_list)
        new_history.append({
            "user_id": manager_assignee,
            "stage": new_stage,
            "time": now_iso,
            "assigned_by": "System",
            "action": f"Auto-assigned to BOD Manager ({manager_full_name}) on move to Ready to Dispatch"
        })
        job.assigned_users = new_history
        flag_modified(job, "assigned_users")
    elif new_stage in ("Production", "QC") or current_stage in ("Production", "QC"):
        # Unassign assignee when moving to Production or QC so the respective team can pick up fresh
        job.current_assignee = None
        new_stage_data["assignee"] = None
        
        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_history = list(history_list)
        new_history.append({
            "user_id": None,
            "stage": new_stage,
            "time": now_iso,
            "assigned_by": "System",
            "action": f"Unassigned on move to {new_stage}"
        })
        job.assigned_users = new_history
        flag_modified(job, "assigned_users")
    elif job.current_assignee and not new_stage_data.get("assignee"):
        new_stage_data["assignee"] = job.current_assignee
        
    history[new_stage] = new_stage_data
    job.stage_history = history
    flag_modified(job, "stage_history")

    # Entering Job Analysis raises the default BOD queries (job status stays as it is)
    if new_stage in (BOD_AUTO_QUERY_STAGE, "Production"):
        from app.domains.books_on_demand.utils import ensure_auto_queries
        ensure_auto_queries(job, now_iso)

    # If moving to Archive, status becomes Completed
    if job.current_stage_index == len(stages) - 1:
        job.status = "Completed"
        job.bod_review_status = "WIP"
        new_stage_data["end_time"] = now_iso
        
    db.commit()
    db.refresh(job)
    
    manager_email = settings.BOD_MANAGER_EMAIL
    
    # Send email if moving to QC, Ready to Dispatch, or Archive
    if job.current_stage_name == "QC" and manager_email:
        send_bod_qc_ready_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)
    elif job.current_stage_name == "Ready to Dispatch" and manager_email:
        send_bod_ready_to_dispatch_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)
    elif job.current_stage_name == "Archive" and manager_email:
        send_bod_job_completed_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)
        
    return {"message": "Job advanced successfully", "job": job}


import zipfile

def _execute_dispatch_and_upload(job: BodJob, db: Session, settings, dispatched_by: str = "System") -> tuple[bool, str | None]:
    """
    Validates required delivery files (EPUB/ePDF, history.csv, ACE report, EPUBCheck log,
    and optional CSS_report.html), packages them into a ZIP, uploads to FTP, and ONLY
    transitions the job to Archive / Completed status after the FTP upload succeeds.
    Returns (success: bool, error_message: str | None).
    """
    if not settings.BOD_FTP_HOST:
        return False, "BOD FTP host is not configured in settings."

    delivery_dir = settings.BOD_FTP_DELIVERY_PATH
    if not delivery_dir:
        return False, "BOD_FTP_DELIVERY_PATH is missing from environment configuration."
    delivery_subdir_fmt = _resolve_delivery_subdir_fmt(job if "job" in locals() else None, settings)
    if delivery_subdir_fmt:
        from app.domains.books_on_demand.config import BOD_TIMEZONE
        today_dispatch_dir = datetime.now(BOD_TIMEZONE).strftime(delivery_subdir_fmt)
        delivery_dir = f"{delivery_dir.rstrip('/')}/{today_dispatch_dir}"

    try:
        zip_filepath, zip_filename = _build_dispatch_zip(job, settings, db=db)
    except ValueError as e:
        return False, f"Cannot dispatch: {e}/Users/hemamalinik/Desktop/Screenshot 2026-12-02 at 10.20.12 AM.png"

    try:
        # Upload to FTP server
        with BodFtpService(
            settings.BOD_FTP_HOST,
            settings.BOD_FTP_USERNAME,
            settings.BOD_FTP_PASSWORD,
            port=getattr(settings, "BOD_FTP_PORT", 21),
            timeout=getattr(settings, "BOD_FTP_TIMEOUT", 30),
            use_tls=getattr(settings, "BOD_FTP_USE_TLS", True),
            passive=getattr(settings, "BOD_FTP_PASSIVE", True),
            ssl_verify=getattr(settings, "BOD_FTP_SSL_VERIFY", True),
            ca_file=getattr(settings, "BOD_FTP_CA_FILE", None) or None
        ) as ftp:
            ftp.ensure_dir(delivery_dir)
            ftp.upload_file(zip_filepath, zip_filename)
            
    except Exception as e:
        logger.error(f"Failed FTP upload for job {job.id} ({job.pdf_filename}): {str(e)}")
        return False, f"FTP upload failed: {str(e)}"

    # ONLY AFTER FTP SUCCEEDS: Update stage to Archive and status to Completed
    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    archive_index = stages.index("Archive") if "Archive" in stages else len(stages) - 1

    now_iso = datetime.now(timezone.utc).isoformat()
    history = dict(job.stage_history) if job.stage_history else {}
    current_stage = job.current_stage_name
    stage_data = history.get(current_stage, {})
    if current_stage == "Ready to Dispatch":
        rtd_runs = list(stage_data.get("runs", []))
        if not rtd_runs and stage_data.get("end_time"):
            rtd_runs.append({
                "version": "R0",
                "start_time": stage_data.get("start_time"),
                "end_time": stage_data.get("end_time"),
                "dispatched_by": stage_data.get("dispatched_by"),
                "assignee": stage_data.get("assignee"),
            })
        rtd_runs.append({
            "version": f"R{len(rtd_runs)}",
            "start_time": stage_data.get("start_time") or now_iso,
            "end_time": now_iso,
            "dispatched_by": dispatched_by,
            "assignee": stage_data.get("assignee") or dispatched_by,
        })
        stage_data["runs"] = rtd_runs
    stage_data["end_time"] = now_iso
    stage_data["dispatched_by"] = dispatched_by
    if not stage_data.get("assignee"):
        stage_data["assignee"] = dispatched_by
    history[current_stage] = stage_data

    # Update job's current assignee to the user who dispatched it
    job.current_assignee = dispatched_by
    job.dispatched_by = dispatched_by
    job.dispatched_at = datetime.now(timezone.utc)
    job.current_stage_index = archive_index
    job.current_stage_name = "Archive"
    job.status = "Completed"
    job.bod_review_status = "WIP"

    new_stage_data = history.get("Archive", {})
    archive_runs = list(new_stage_data.get("runs", []))
    if not archive_runs and new_stage_data.get("end_time"):
        archive_runs.append({
            "version": "R0",
            "start_time": new_stage_data.get("start_time"),
            "end_time": new_stage_data.get("end_time"),
            "dispatched_by": new_stage_data.get("dispatched_by"),
            "assignee": new_stage_data.get("assignee"),
        })
    archive_runs.append({
        "version": f"R{len(archive_runs)}",
        "start_time": now_iso,
        "end_time": now_iso,
        "dispatched_by": dispatched_by,
        "assignee": dispatched_by,
    })
    new_stage_data["runs"] = archive_runs
    new_stage_data["start_time"] = now_iso
    new_stage_data["end_time"] = now_iso
    new_stage_data["dispatched_by"] = dispatched_by
    new_stage_data["assignee"] = dispatched_by
    history["Archive"] = new_stage_data

    from sqlalchemy.orm.attributes import flag_modified
    job.stage_history = history
    flag_modified(job, "stage_history")

    history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
    new_history = list(history_list)
    new_history.append({
        "user_id": dispatched_by,
        "stage": "Ready to Dispatch",
        "time": now_iso,
        "assigned_by": dispatched_by,
        "action": f"Dispatched to FTP by {dispatched_by}"
    })
    job.assigned_users = new_history
    flag_modified(job, "assigned_users")

    db.commit()
    db.refresh(job)

    manager_email = settings.BOD_MANAGER_EMAIL
    if manager_email:
        send_bod_job_completed_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)

    return True, None


class SingleDispatchPayload(BaseModel):
    dispatched_by: Optional[str] = None


@router.post("/jobs/{job_id}/dispatch")
def dispatch_job(
    job_id: int, 
    payload: Optional[SingleDispatchPayload] = None,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Dispatch job to FTP: packages EPUB and QC reports into ZIP, uploads to FTP, and marks job Completed only on success."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status == "Completed" or job.current_stage_name == "Archive":
        raise HTTPException(status_code=400, detail="Job is already completed")

    user_identifier = (payload.dispatched_by if payload and payload.dispatched_by else None) or (current_user.username if current_user else None) or "System"

    settings = get_settings()
    success, error = _execute_dispatch_and_upload(job, db, settings, dispatched_by=user_identifier)
    if not success:
        raise HTTPException(status_code=400, detail=error or "Failed to upload to FTP")

    return {"message": "Job dispatched successfully and uploaded to FTP", "job": job}


@router.post("/jobs/{job_id}/manual-dispatch")
def manual_dispatch_job(
    job_id: int,
    payload: Optional[SingleDispatchPayload] = None,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Manual dispatch: skips FTP upload, marks job Completed/Archive, and returns the dispatch ZIP for download."""
    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status == "Completed" or job.current_stage_name == "Archive":
        raise HTTPException(status_code=400, detail="Job is already completed")

    user_identifier = (payload.dispatched_by if payload and payload.dispatched_by else None) or (current_user.username if current_user else None) or "System"
    settings = get_settings()

    try:
        zip_filepath, zip_filename = _build_dispatch_zip(job, settings, db=db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Cannot dispatch: {e}")

    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    archive_index = stages.index("Archive") if "Archive" in stages else len(stages) - 1

    now_iso = datetime.now(timezone.utc).isoformat()
    history = dict(job.stage_history) if job.stage_history else {}
    current_stage = job.current_stage_name
    stage_data = history.get(current_stage, {})
    if current_stage == "Ready to Dispatch":
        rtd_runs = list(stage_data.get("runs", []))
        if not rtd_runs and stage_data.get("end_time"):
            rtd_runs.append({
                "version": "R0",
                "start_time": stage_data.get("start_time"),
                "end_time": stage_data.get("end_time"),
                "dispatched_by": stage_data.get("dispatched_by"),
                "assignee": stage_data.get("assignee"),
            })
        rtd_runs.append({
            "version": f"R{len(rtd_runs)}",
            "start_time": stage_data.get("start_time") or now_iso,
            "end_time": now_iso,
            "dispatched_by": dispatched_by,
            "assignee": stage_data.get("assignee") or dispatched_by,
        })
        stage_data["runs"] = rtd_runs
    stage_data["end_time"] = now_iso
    stage_data["dispatched_by"] = user_identifier
    if not stage_data.get("assignee"):
        stage_data["assignee"] = user_identifier
    history[current_stage] = stage_data

    job.current_assignee = user_identifier
    job.dispatched_by = user_identifier
    job.dispatched_at = datetime.now(timezone.utc)
    job.current_stage_index = archive_index
    job.current_stage_name = "Archive"
    job.status = "Completed"
    job.bod_review_status = "WIP"

    new_stage_data = history.get("Archive", {})
    new_stage_data["start_time"] = now_iso
    new_stage_data["end_time"] = now_iso
    new_stage_data["dispatched_by"] = user_identifier
    new_stage_data["assignee"] = user_identifier
    history["Archive"] = new_stage_data

    from sqlalchemy.orm.attributes import flag_modified
    job.stage_history = history
    flag_modified(job, "stage_history")

    history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
    new_history = list(history_list)
    new_history.append({
        "user_id": user_identifier,
        "stage": "Ready to Dispatch",
        "time": now_iso,
        "assigned_by": user_identifier,
        "action": f"Manual dispatch (ZIP downloaded) by {user_identifier}"
    })
    job.assigned_users = new_history
    flag_modified(job, "assigned_users")

    db.commit()
    db.refresh(job)

    manager_email = settings.BOD_MANAGER_EMAIL
    if manager_email:
        send_bod_job_completed_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)

    return FileResponse(path=zip_filepath, filename=zip_filename, media_type="application/zip")


class BulkDispatchPayload(BaseModel):
    job_ids: List[int]
    dispatched_by: Optional[str] = None
    send_email: bool = True
    to_email: Optional[str] = None
    cc_emails: Optional[str] = None


@router.post("/jobs/bulk-dispatch")
def bulk_dispatch_jobs(
    payload: BulkDispatchPayload, 
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Bulk dispatch multiple jobs to FTP: only successfully uploaded jobs are marked Completed."""
    if not payload.job_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided")

    user_identifier = (payload.dispatched_by if payload and payload.dispatched_by else None) or (current_user.username if current_user else None) or "System"

    settings = get_settings()
    results = []
    dispatched_summary = []
    success_count = 0
    failed_count = 0

    for jid in payload.job_ids:
        job = db.query(BodJob).filter(BodJob.id == jid, BodJob.is_deleted == False).first()
        if not job:
            results.append({"job_id": jid, "success": False, "error": "Job not found"})
            failed_count += 1
            continue
        if job.status == "Completed" or job.current_stage_name == "Archive":
            results.append({"job_id": jid, "job_name": job.pdf_filename, "success": False, "error": "Job already completed"})
            failed_count += 1
            continue
        if job.current_stage_name != "Ready to Dispatch":
            results.append({"job_id": jid, "job_name": job.pdf_filename, "success": False, "error": f"Job is in '{job.current_stage_name}', not 'Ready to Dispatch'"})
            failed_count += 1
            continue

        success, err = _execute_dispatch_and_upload(job, db, settings, dispatched_by=user_identifier)
        if success:
            success_count += 1
            results.append({"job_id": jid, "job_name": job.pdf_filename, "success": True})
            _base_dir = os.path.dirname(job.pdf_filepath) if job.pdf_filepath else os.path.join(
                getattr(settings, "UPLOAD_DIR", "uploads"), "bod", "BOD", str(job.isbn or job.id)
            )
            dispatched_summary.append({
                "project_name": job.project_name,
                "isbn": job.isbn,
                "title": job.title,
                "pages": job.pdf_page_count,
                "filename": job.epub_filename or job.pdf_filename,
                "delivery_notes": (job.stage_history or {}).get("delivery_notes") or [],
                "delivery_notes_dir": os.path.join(_base_dir, "delivery_notes"),
            })
            if isinstance(job.stage_history, dict) and job.stage_history.get("delivery_notes"):
                archive = list(job.stage_history.get("delivery_notes_history") or [])
                archive.append({
                    "revision": job.revision or "R0",
                    "dispatched_at": datetime.now(timezone.utc).isoformat(),
                    "notes": list(job.stage_history.get("delivery_notes") or []),
                })
                job.stage_history["delivery_notes_history"] = archive
                job.stage_history["delivery_notes"] = []
                from sqlalchemy.orm.attributes import flag_modified
                flag_modified(job, "stage_history")
                db.commit()
        else:
            failed_count += 1
            results.append({"job_id": jid, "job_name": job.pdf_filename, "success": False, "error": err})

    if payload.send_email and dispatched_summary:
        customer_email = (payload.to_email or "").strip() or getattr(settings, "BOD_CUSTOMER_EMAIL", None) or os.getenv("BOD_CUSTOMER_EMAIL") or settings.BOD_MANAGER_EMAIL
        parsed_cc = [e.strip() for e in payload.cc_emails.split(",") if e.strip()] if payload.cc_emails is not None else None
        if customer_email:
            delivery_dir = (getattr(settings, "BOD_FTP_DELIVERY_PATH", "") or "").strip()
            delivery_subdir_fmt = _resolve_delivery_subdir_fmt(job if "job" in locals() else None, settings)
            if delivery_dir and delivery_subdir_fmt:
                from app.domains.books_on_demand.config import BOD_TIMEZONE
                today_dispatch_dir = datetime.now(BOD_TIMEZONE).strftime(delivery_subdir_fmt)
                delivery_dir = f"{delivery_dir.rstrip('/')}/{today_dispatch_dir}"
            send_bod_bulk_dispatch_summary_email(
                customer_email,
                dispatched_summary,
                dispatch_mode="FTP",
                delivery_path=delivery_dir,
                customer_contact=os.getenv("BOD_CUSTOMER_CONTACT", ""),
                cc_emails=parsed_cc,
            )

    return {
        "message": f"Bulk dispatch finished: {success_count} succeeded, {failed_count} failed",
        "success_count": success_count,
        "failed_count": failed_count,
        "results": results
    }


@router.post("/jobs/bulk-manual-dispatch")
def bulk_manual_dispatch_jobs(
    payload: BulkDispatchPayload,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Bulk manual dispatch: skips FTP upload, marks eligible jobs Completed/Archive, and returns a ZIP download."""
    if not payload.job_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided")

    user_identifier = (payload.dispatched_by if payload and payload.dispatched_by else None) or (current_user.username if current_user else None) or "System"
    settings = get_settings()

    built_zips: list[tuple[str, str]] = []
    dispatched_summary: list[dict] = []
    errors: list[str] = []

    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    archive_index = stages.index("Archive") if "Archive" in stages else len(stages) - 1

    for jid in payload.job_ids:
        job = db.query(BodJob).filter(BodJob.id == jid, BodJob.is_deleted == False).first()
        if not job:
            errors.append(f"Job #{jid}: not found")
            continue
        if job.status == "Completed" or job.current_stage_name == "Archive":
            errors.append(f"Job #{jid}: already completed")
            continue
        if job.current_stage_name != "Ready to Dispatch":
            errors.append(f"Job #{jid}: in '{job.current_stage_name}', not 'Ready to Dispatch'")
            continue

        try:
            zip_filepath, zip_filename = _build_dispatch_zip(job, settings, db=db)
        except ValueError as e:
            errors.append(f"Job #{jid}: {e}")
            continue

        now_iso = datetime.now(timezone.utc).isoformat()
        history = dict(job.stage_history) if job.stage_history else {}
        current_stage = job.current_stage_name
        stage_data = history.get(current_stage, {})
        if current_stage == "Ready to Dispatch":
            rtd_runs = list(stage_data.get("runs", []))
            if not rtd_runs and stage_data.get("end_time"):
                rtd_runs.append({
                    "version": "R0",
                    "start_time": stage_data.get("start_time"),
                    "end_time": stage_data.get("end_time"),
                    "dispatched_by": stage_data.get("dispatched_by"),
                    "assignee": stage_data.get("assignee"),
                })
            rtd_runs.append({
                "version": f"R{len(rtd_runs)}",
                "start_time": stage_data.get("start_time") or now_iso,
                "end_time": now_iso,
                "dispatched_by": user_identifier,
                "assignee": stage_data.get("assignee") or user_identifier,
            })
            stage_data["runs"] = rtd_runs
        stage_data["end_time"] = now_iso
        stage_data["dispatched_by"] = user_identifier
        if not stage_data.get("assignee"):
            stage_data["assignee"] = user_identifier
        history[current_stage] = stage_data

        job.current_assignee = user_identifier
        job.dispatched_by = user_identifier
        job.dispatched_at = datetime.now(timezone.utc)
        job.current_stage_index = archive_index
        job.current_stage_name = "Archive"
        job.status = "Completed"
        job.bod_review_status = "WIP"

        new_stage_data = history.get("Archive", {})
        archive_runs = list(new_stage_data.get("runs", []))
        if not archive_runs and new_stage_data.get("end_time"):
            archive_runs.append({
                "version": "R0",
                "start_time": new_stage_data.get("start_time"),
                "end_time": new_stage_data.get("end_time"),
                "dispatched_by": new_stage_data.get("dispatched_by"),
                "assignee": new_stage_data.get("assignee"),
            })
        archive_runs.append({
            "version": f"R{len(archive_runs)}",
            "start_time": now_iso,
            "end_time": now_iso,
            "dispatched_by": user_identifier,
            "assignee": user_identifier,
        })
        new_stage_data["runs"] = archive_runs
        new_stage_data["start_time"] = now_iso
        new_stage_data["end_time"] = now_iso
        new_stage_data["dispatched_by"] = user_identifier
        new_stage_data["assignee"] = user_identifier
        history["Archive"] = new_stage_data

        from sqlalchemy.orm.attributes import flag_modified
        job.stage_history = history
        flag_modified(job, "stage_history")

        history_list = job.assigned_users if isinstance(job.assigned_users, list) else []
        new_history = list(history_list)
        new_history.append({
            "user_id": user_identifier,
            "stage": "Ready to Dispatch",
            "time": now_iso,
            "assigned_by": user_identifier,
            "action": f"Manual dispatch (ZIP downloaded) by {user_identifier}"
        })
        job.assigned_users = new_history
        flag_modified(job, "assigned_users")

        db.commit()
        db.refresh(job)

        manager_email = settings.BOD_MANAGER_EMAIL
        if manager_email:
            send_bod_job_completed_email(manager_email, job.project_name, job.epub_filename or job.pdf_filename)

        built_zips.append((zip_filepath, zip_filename))
        _base_dir = os.path.dirname(job.pdf_filepath) if job.pdf_filepath else os.path.join(
            getattr(settings, "UPLOAD_DIR", "uploads"), "bod", "BOD", str(job.isbn or job.id)
        )
        dispatched_summary.append({
            "project_name": job.project_name,
            "isbn": job.isbn,
            "title": job.title,
            "pages": job.pdf_page_count,
            "filename": job.epub_filename or job.pdf_filename,
            "delivery_notes": (job.stage_history or {}).get("delivery_notes") or [],
            "delivery_notes_dir": os.path.join(_base_dir, "delivery_notes"),
        })
        if isinstance(job.stage_history, dict) and job.stage_history.get("delivery_notes"):
            archive = list(job.stage_history.get("delivery_notes_history") or [])
            archive.append({
                "revision": job.revision or "R0",
                "dispatched_at": datetime.now(timezone.utc).isoformat(),
                "notes": list(job.stage_history.get("delivery_notes") or []),
            })
            job.stage_history["delivery_notes_history"] = archive
            job.stage_history["delivery_notes"] = []
            flag_modified(job, "stage_history")
            db.commit()

    if not built_zips:
        raise HTTPException(status_code=400, detail="; ".join(errors) if errors else "No eligible jobs for manual dispatch")

    if payload.send_email and dispatched_summary:
        customer_email = (payload.to_email or "").strip() or getattr(settings, "BOD_CUSTOMER_EMAIL", None) or os.getenv("BOD_CUSTOMER_EMAIL") or settings.BOD_MANAGER_EMAIL
        parsed_cc = [e.strip() for e in payload.cc_emails.split(",") if e.strip()] if payload.cc_emails is not None else None
        if customer_email:
            delivery_dir = (getattr(settings, "BOD_FTP_DELIVERY_PATH", "") or "").strip()
            delivery_subdir_fmt = _resolve_delivery_subdir_fmt(job if "job" in locals() else None, settings)
            if delivery_dir and delivery_subdir_fmt:
                from app.domains.books_on_demand.config import BOD_TIMEZONE
                today_dispatch_dir = datetime.now(BOD_TIMEZONE).strftime(delivery_subdir_fmt)
                delivery_dir = f"{delivery_dir.rstrip('/')}/{today_dispatch_dir}"
            send_bod_bulk_dispatch_summary_email(
                customer_email,
                dispatched_summary,
                dispatch_mode="FTP",
                delivery_path=delivery_dir,
                customer_contact=os.getenv("BOD_CUSTOMER_CONTACT", ""),
                cc_emails=parsed_cc,
            )

    if len(built_zips) == 1:
        zip_filepath, zip_filename = built_zips[0]
        return FileResponse(path=zip_filepath, filename=zip_filename, media_type="application/zip")

    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bundle_dir = os.path.join(upload_dir, "bod")
    os.makedirs(bundle_dir, exist_ok=True)
    bundle_filename = f"bod_manual_dispatch_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.zip"
    bundle_filepath = os.path.join(bundle_dir, bundle_filename)
    with zipfile.ZipFile(bundle_filepath, 'w', zipfile.ZIP_DEFLATED) as bundle_zip:
        for zpath, zname in built_zips:
            bundle_zip.write(zpath, zname)

    return FileResponse(path=bundle_filepath, filename=bundle_filename, media_type="application/zip")


@router.post("/jobs/{job_id}/upload-qc-reports")
def upload_qc_reports(
    job_id: int,
    ace_report: UploadFile = File(None),
    epubcheck_report: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    """Upload ACE and Epubcheck reports for a job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
        
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    project_dir = os.path.join(upload_dir, "bod", "BOD", job.project_name)
    os.makedirs(project_dir, exist_ok=True)
    
    if ace_report:
        ace_name_lower = (ace_report.filename or "").lower()
        if not (ace_name_lower.endswith("_ace_report.zip") or ace_name_lower.endswith("ace_report.zip") or ace_name_lower.endswith(".zip")):
            raise HTTPException(status_code=400, detail="ACE validation report must be a .zip file (e.g. 'ACE_report.zip' or ending with '_ace_report.zip')")
        ace_path = os.path.join(project_dir, ace_report.filename)
        with open(ace_path, "wb") as buffer:
            shutil.copyfileobj(ace_report.file, buffer)
        job.ace_report_filepath = ace_path
        
    if epubcheck_report:
        epubcheck_name_lower = (epubcheck_report.filename or "").lower()
        if not (epubcheck_name_lower.endswith("_log.txt") or epubcheck_name_lower.endswith("epub-checker_log.txt") or epubcheck_name_lower.endswith(".txt")):
            raise HTTPException(status_code=400, detail="Epubcheck validation report must be a .txt file (e.g. 'EPUB-checker_log.txt' or ending with '_log.txt')")
        epubcheck_path = os.path.join(project_dir, epubcheck_report.filename)
        with open(epubcheck_path, "wb") as buffer:
            shutil.copyfileobj(epubcheck_report.file, buffer)
        job.epubcheck_report_filepath = epubcheck_path
        
    db.commit()
    return {"message": "Reports uploaded successfully"}
@router.post("/jobs/{job_id}/upload-epub")
def upload_epub(
    job_id: int, 
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...), 
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Upload EPUB and advance job to the next stage."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    upload_filename = os.path.basename(file.filename or "").strip()
    if not upload_filename.endswith('.epub'):
        raise HTTPException(status_code=400, detail="File name incorrect. File must be an EPUB (.epub)")

    expected_isbn = _resolve_job_isbn(job)
    expected_filename = f"{expected_isbn}_{_resolve_job_epub_version(job)}_epub_all.epub"
    if not expected_isbn or upload_filename != expected_filename:
        raise HTTPException(
            status_code=400,
            detail=f"File name incorrect. Expected '{expected_filename}'"
        )

    # Reject EPUB file if it exceeds 100 MB
    MAX_EPUB_SIZE_BYTES = 100 * 1024 * 1024  # 100 MB
    try:
        file.file.seek(0, os.SEEK_END)
        file_size = file.file.tell()
        file.file.seek(0)
    except Exception:
        file_size = None

    if file_size is not None and file_size > MAX_EPUB_SIZE_BYTES:
        size_mb = round(file_size / (1024 * 1024), 2)
        raise HTTPException(
            status_code=400,
            detail=f"EPUB file size ({size_mb} MB) exceeds the maximum allowed limit of 100 MB. Please reduce the file size and try again."
        )

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_upload_dir = os.path.join(upload_dir, "bod")
    
    project_dir = os.path.join(bod_upload_dir, "BOD", job.project_name)
    os.makedirs(project_dir, exist_ok=True)

    # Determine user identifier (firstname + lastname preferred, fallback to username)
    user_identifier = None
    if current_user:
        first_name = current_user.get("first_name") if isinstance(current_user, dict) else getattr(current_user, "first_name", None)
        last_name = current_user.get("last_name") if isinstance(current_user, dict) else getattr(current_user, "last_name", None)
        full_name = f"{first_name or ''} {last_name or ''}".strip()
        if full_name:
            user_identifier = full_name
        else:
            user_identifier = current_user.get("username") if isinstance(current_user, dict) else getattr(current_user, "username", None)
    
    if not user_identifier:
        user_identifier = job.current_assignee or "unknown"
        
    user_identifier = re.sub(r'[^a-zA-Z0-9_\-]', '_', user_identifier)

    # If an EPUB already exists for this job, create a backup
    if job.epub_filepath and os.path.exists(job.epub_filepath):
        timestamp_str = get_local_now().strftime("%Y%m%d_%H%M%S")
        old_basename = os.path.basename(job.epub_filepath)
        name_no_ext, ext = os.path.splitext(old_basename)
        if not ext:
            ext = ".epub"
        backup_filename = f"{name_no_ext}_{user_identifier}_{timestamp_str}{ext}"
        
        # 1. Create a dedicated backup folder
        backup_dir = os.path.join(project_dir, "backup")
        os.makedirs(backup_dir, exist_ok=True)
        backup_path = os.path.join(backup_dir, backup_filename)
        
        try:
            shutil.move(job.epub_filepath, backup_path)
            logger.info(f"Backed up existing EPUB to {backup_path}")
            
            # Record in job.file_history
            now_iso = get_local_iso()
            file_hist = list(job.file_history or [])
            file_hist.append({
                "action": "reupload_backup",
                "original_filename": old_basename,
                "backup_filename": backup_filename,
                "backup_filepath": backup_path,
                "new_filename": upload_filename,
                "user": user_identifier,
                "timestamp": now_iso,
                "stage": job.current_stage_name or "QC",
            })
            job.file_history = file_hist
        except Exception as e:
            logger.warning(f"Could not backup existing EPUB before upload: {e}")
    
    local_path = os.path.join(project_dir, upload_filename)
    
    with open(local_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
        
    job.epub_filename = upload_filename
    job.epub_filepath = local_path
    
    # Clean up any previously extracted EPUB validator files & project records
    # so the new EPUB starts completely fresh in EPUB Validator
    try:
        from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
        from app.domains.post_prod.epub_validator.services import ev_projects_db
        from app.domains.post_prod.epub_validator.models import EvProject
        
        validator_folder_name = job.project_name or (job.pdf_filename.rsplit('.', 1)[0] if job.pdf_filename else f"bod_job_{job.id}")
        validator_folder_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', validator_folder_name)
        
        existing_ev_project = db.query(EvProject).filter(
            EvProject.folder_name == validator_folder_name
        ).first()
        
        if existing_ev_project:
            ev_projects_db.hard_delete_project(db, project_id=existing_ev_project.id)
            
        validator_disk_folder = os.path.join(UPLOAD_DIR, validator_folder_name)
        if os.path.exists(validator_disk_folder):
            shutil.rmtree(validator_disk_folder, ignore_errors=True)
    except Exception as e:
        logger.warning(f"Could not reset existing EPUB validator data on reupload: {e}")

    now_iso = datetime.now(timezone.utc).isoformat()
    history = dict(job.stage_history or {})
    
    # Record upload in stage history
    current_stage = job.current_stage_name or "Production"
    stage_data = history.get(current_stage, {})
    stage_data["epub_uploaded_at"] = now_iso
    stage_data["inform_completed_at"] = now_iso
    stage_data["inform_by"] = getattr(current_user, "username", None) or str(getattr(current_user, "id", ""))
    stage_data["epub_filename"] = file.filename
    history[current_stage] = stage_data

    # Do NOT auto-advance to QC on upload. The user remains in Production to open the EPUB Validator,
    # inspect and fix issues, and explicitly click 'Complete Production' when finished.
    from sqlalchemy.orm.attributes import flag_modified

    job.stage_history = history
    job.current_assignee = None
    flag_modified(job, "stage_history")
    db.commit()
    db.refresh(job)
    
    return {"message": "EPUB uploaded successfully", "job": job}


@router.post("/jobs/{job_id}/replace-pdf")
def replace_zero_kb_pdf(
    job_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie),
):
    """
    Replace the PDF of a job whose PDF is 0 KB. Resolves the default hold and,
    if the job is still in Add job, moves it to Job Analysis.
    """
    from app.domains.books_on_demand.tasks import _is_pdf_empty, _replace_zero_kb_pdf

    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.pdf_filepath:
        raise HTTPException(status_code=400, detail="Job has no PDF path")
    # if not _is_pdf_empty(job.pdf_filepath):
    #     raise HTTPException(status_code=400, detail="The current PDF is not 0 KB; replacement is not needed")

    upload_name = os.path.basename(file.filename or "").strip()
    if not upload_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="File must be a PDF (.pdf)")

    expected_name = os.path.basename(job.pdf_filepath)
    if upload_name != expected_name:
        raise HTTPException(
            status_code=400,
            detail=f"Filename mismatch: expected '{expected_name}', got '{upload_name}'",
        )

    content = file.file.read()
    if len(content) < 512:
        raise HTTPException(status_code=400, detail="The uploaded PDF is also 0 KB")

    target_dir = os.path.dirname(job.pdf_filepath)
    os.makedirs(target_dir, exist_ok=True)
    if os.path.exists(job.pdf_filepath):
        backup_dir = os.path.join(target_dir, "backup")
        os.makedirs(backup_dir, exist_ok=True)
        user_identifier = getattr(current_user, "username", None) or str(getattr(current_user, "id", "unknown"))
        safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", user_identifier)
        name_no_ext = os.path.splitext(os.path.basename(job.pdf_filepath))[0]
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_filename = f"{name_no_ext}_{safe_user}_{ts}.pdf"
        shutil.move(job.pdf_filepath, os.path.join(backup_dir, backup_filename))
    new_path = os.path.join(target_dir, upload_name)
    with open(new_path, "wb") as out:
        out.write(content)

    job.pdf_filename = upload_name
    job.pdf_filepath = new_path
    db.commit()

    if not _replace_zero_kb_pdf(None, db, job, upload_name):
        raise HTTPException(status_code=400, detail="The uploaded PDF could not be used")
    return {"message": "PDF replaced", "job": job}


@router.post("/jobs/{job_id}/upload-cover")
def upload_cover(
    job_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user_from_cookie)
):
    """Upload or replace the cover image for a Books on Demand job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    ext = os.path.splitext(file.filename or "")[1].lower()
    allowed_exts = ('.jpg', '.jpeg')
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail=f"Cover file must be an image ({', '.join(allowed_exts)})")

    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_upload_dir = os.path.join(upload_dir, "bod")
    project_dir = os.path.join(bod_upload_dir, "BOD", job.project_name or f"job_{job.id}")
    os.makedirs(project_dir, exist_ok=True)

    # Determine user identifier for backup/audit
    user_identifier = None
    if current_user:
        first_name = current_user.get("first_name") if isinstance(current_user, dict) else getattr(current_user, "first_name", None)
        last_name = current_user.get("last_name") if isinstance(current_user, dict) else getattr(current_user, "last_name", None)
        full_name = f"{first_name or ''} {last_name or ''}".strip()
        user_identifier = full_name or (current_user.get("username") if isinstance(current_user, dict) else getattr(current_user, "username", None))
    if not user_identifier:
        user_identifier = job.current_assignee or "System"

    existing_cover_filename = (
        (job.cover_filename or "").strip()
        or (os.path.basename(job.cover_filepath) if job.cover_filepath else "")
    )
    uploaded_cover_filename = os.path.basename(file.filename or "").strip()

    # Backup existing cover if present
    if job.cover_filepath and os.path.exists(job.cover_filepath):
        timestamp_str = get_local_now().strftime("%Y%m%d_%H%M%S")
        old_basename = os.path.basename(job.cover_filepath)
        name_no_ext, old_ext = os.path.splitext(old_basename)
        backup_filename = f"{name_no_ext}_{re.sub(r'[^a-zA-Z0-9_-]', '_', user_identifier)}_{timestamp_str}{old_ext}"
        backup_dir = os.path.join(project_dir, "backup")
        os.makedirs(backup_dir, exist_ok=True)
        backup_path = os.path.join(backup_dir, backup_filename)
        try:
            shutil.move(job.cover_filepath, backup_path)
            logger.info(f"Backed up existing cover to {backup_path}")
        except Exception as e:
            logger.warning(f"Could not backup existing cover image: {e}")

    # Preserve existing cover filename when replacing; use uploaded filename for first-time upload
    cover_filename = existing_cover_filename or uploaded_cover_filename
    target_cover_path = os.path.join(project_dir, cover_filename)
    with open(target_cover_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    job.cover_filename = cover_filename
    job.cover_filepath = target_cover_path

    # Record in file history
    from sqlalchemy.orm.attributes import flag_modified
    now_iso = datetime.now(timezone.utc).isoformat()
    file_hist = list(job.file_history or [])
    file_hist.append({
        "action": "upload_cover",
        "cover_filename": cover_filename,
        "uploaded_filename": uploaded_cover_filename,
        "cover_filepath": target_cover_path,
        "user": user_identifier,
        "timestamp": now_iso,
        "stage": job.current_stage_name or "Production"
    })
    job.file_history = file_hist
    flag_modified(job, "file_history")

    db.commit()
    db.refresh(job)

    return {
        "status": True,
        "message": "Cover image uploaded successfully",
        "cover_filename": job.cover_filename,
        "job": job
    }


@router.post("/jobs")
def create_job(
    file: UploadFile = File(...),
    cover_file: Optional[UploadFile] = File(None),
    is_fastrack: bool = Form(False),
    db: Session = Depends(get_db)
):
    """Manually upload a PDF to create a Books on Demand job via the UI."""
    if not file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="File must be a PDF")
        
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_upload_dir = os.path.join(upload_dir, "bod")
    
    # Folder is named by ISBN found in the file name; fall back to the file stem
    project_name = _extract_isbn_digits_from_text(file.filename) or file.filename.rsplit('.', 1)[0]

    project_dir = os.path.join(bod_upload_dir, "BOD", project_name)
    os.makedirs(project_dir, exist_ok=True)
    
    local_path = os.path.join(project_dir, file.filename)
    
    with open(local_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
        
    page_count = None
    pdf_type = None
    pdf_language = "None"
    try:
        import fitz
        doc = fitz.open(local_path)
        page_count = doc.page_count
        
        # Determine PDF type and language
        pdf_type = "Image PDF"
        text_content = ""
        for i in range(min(5, doc.page_count)):
            page = doc[i]
            text = page.get_text().strip()
            if text:
                pdf_type = "Text PDF"
                text_content += text + " "
        
        # if text_content:
        #     try:
        #         from langdetect import detect
        #         code = detect(text_content)
        #         from app.core.config import LANGUAGE_MAP
        #         pdf_language = LANGUAGE_MAP.get(code, code.upper())
        #     except Exception:
        #         pass
        
        doc.close()
    except Exception as e:
        logger.error(f"Failed to extract page count and type for {file.filename}: {e}")
        
    stages_str = settings.BOD_CUSTOM_STAGES or BOD_DEFAULT_STAGES_CSV
    stages = [s.strip() for s in stages_str.split(",")]
    first_stage = stages[0]
    
    now_iso = datetime.now(timezone.utc).isoformat()
    now_utc = datetime.now(timezone.utc)
    from datetime import timedelta
    
    initial_history = {
        first_stage: {
            "start_time": now_iso
        }
    }
    
    # Handle optional cover image upload during job creation
    cover_filename = None
    cover_filepath = None
    if cover_file and cover_file.filename:
        c_ext = os.path.splitext(cover_file.filename)[1].lower()
        if c_ext in ('.jpg', '.jpeg'):
            cover_filename = cover_file.filename
            cover_filepath = os.path.join(project_dir, cover_filename)
            with open(cover_filepath, "wb") as c_buf:
                shutil.copyfileobj(cover_file.file, c_buf)

    # Automatically extract 10/13-digit ISBN if present in filename or project_name
    extracted_isbn = None
    for cand in (file.filename, project_name):
        extracted = _extract_isbn_digits_from_text(cand)
        if extracted:
            extracted_isbn = extracted
            break

    from app.domains.books_on_demand.tasks import (
        _apply_version_from_filename,
        _find_matching_isbn_for_pdf,
        _sync_csv_metadata_to_job,
    )
    matched_isbn, matched_csv_entry = _find_matching_isbn_for_pdf(db, file.filename)

    # One active job per ISBN (deleted jobs are ignored)
    isbn_candidates = [x for x in (matched_isbn, extracted_isbn) if x]
    if isbn_candidates:
        duplicate = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            BodJob.isbn.in_(isbn_candidates),
        ).first()
        if duplicate:
            raise HTTPException(
                status_code=400,
                detail=f"A job with ISBN {duplicate.isbn} already exists (job {duplicate.id})",
            )

    new_job = BodJob(
        project_name=project_name,
        pdf_filename=file.filename,
        pdf_filepath=local_path,
        isbn=extracted_isbn,
        cover_filename=cover_filename,
        cover_filepath=cover_filepath,
        pdf_page_count=page_count,
        pdf_type=pdf_type,
        pdf_language=pdf_language,
        current_stage_index=0,
        current_stage_name=first_stage,
        stage_history=initial_history,
        status="Active",
        created_at=now_utc,
        due_date=calculate_bod_due_date(pdf_type, page_count, now_utc),
        is_fastrack=is_fastrack,
        fastrack_requested_date=calculate_bod_fastrack_date(now_utc) if is_fastrack else None,
    )
    _sync_csv_metadata_to_job(
        new_job,
        matched_csv_entry,
        pdf_isbn=extracted_isbn,
        matched_isbn=matched_isbn,
        override_language=False,
    )
    _apply_version_from_filename(new_job, file.filename)
    db.add(new_job)
    db.commit()
    db.refresh(new_job)

    if matched_csv_entry and not matched_csv_entry.matched_job_id:
        matched_csv_entry.matched_job_id = new_job.id
        db.commit()
    
    # Send email
    if settings.BOD_MANAGER_EMAIL:
        send_bod_new_job_email(
            settings.BOD_MANAGER_EMAIL,
            new_job.project_name,
            file.filename,
            cover_filename=cover_filename,
            is_fastrack=bool(new_job.is_fastrack),
            fastrack_date=(
                new_job.fastrack_requested_date.strftime("%d %b %Y")
                if new_job.fastrack_requested_date else None
            ),
            fastrack_note=next(
                (h.get("reason") for h in reversed(new_job.due_date_history or []) if h.get("reason")),
                None,
            ) if new_job.is_fastrack else None,
            pdf_zero_kb=_job_pdf_is_zero_kb(new_job),
        )
    
    return {"message": "Job created successfully", "job": new_job}


@router.post("/jobs/{job_id}/sync-validator")
def sync_job_to_validator(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user_from_cookie)
):
    """
    Sync/export the BOD job's EPUB and PDF into the Post-Prod EPUB Validator workspace
    under client='Books on Demand', client_code='BOD'.
    Returns the EPUB Validator project details so the frontend can redirect directly.
    """
    import zipfile
    from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR, EXTRACT_DIR
    from app.domains.post_prod.epub_validator.services import ev_projects_db
    from app.domains.post_prod.epub_validator.models import EvProject

    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.current_stage_name == "QC":
        history = dict(job.stage_history) if job.stage_history else {}
        qc_data = dict(history.get("QC", {}) or {})
        if not qc_data.get("qc_started"):
            qc_data["qc_started"] = True
            qc_data["qc_started_at"] = datetime.now(timezone.utc).isoformat()
            history["QC"] = qc_data
            job.stage_history = history
            flag_modified(job, "stage_history")
            db.commit()

    if not job.epub_filepath or not os.path.exists(job.epub_filepath):
        raise HTTPException(status_code=400, detail="Processed EPUB not found for this job. Please ensure EPUB is uploaded first.")

    folder_name = job.project_name or (job.pdf_filename.rsplit('.', 1)[0] if job.pdf_filename else f"bod_job_{job.id}")
    folder_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name)

    project_dir = os.path.join(UPLOAD_DIR, folder_name)
    extract_folder = os.path.join(project_dir, EXTRACT_DIR)
    os.makedirs(extract_folder, exist_ok=True)

    # Check if project already exists in ev_projects and is already extracted
    existing_proj = db.query(EvProject).filter(
        EvProject.folder_name == folder_name,
        EvProject.is_deleted == False
    ).first()

    dest_epub_path = os.path.join(extract_folder, job.epub_filename or os.path.basename(job.epub_filepath))
    epub_extract_path = os.path.join(extract_folder, "epub")

    # Only copy and extract if not already extracted or if epub folder is missing
    already_extracted = os.path.exists(epub_extract_path) and any(os.scandir(epub_extract_path))

    if not already_extracted:
        # Copy EPUB file to extract folder
        try:
            shutil.copy2(job.epub_filepath, dest_epub_path)
        except Exception as e:
            logger.error(f"Error copying EPUB to validator folder: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to copy EPUB: {str(e)}")

        # Copy PDF file if available
        if job.pdf_filepath and os.path.exists(job.pdf_filepath):
            dest_pdf_path = os.path.join(extract_folder, job.pdf_filename or os.path.basename(job.pdf_filepath))
            try:
                shutil.copy2(job.pdf_filepath, dest_pdf_path)
            except Exception as e:
                logger.warning(f"Could not copy PDF to validator folder: {e}")

        # Extract EPUB contents into extract/epub/
        if os.path.exists(epub_extract_path):
            shutil.rmtree(epub_extract_path, ignore_errors=True)
        os.makedirs(epub_extract_path, exist_ok=True)

        try:
            with zipfile.ZipFile(dest_epub_path, "r") as epub_ref:
                epub_ref.extractall(epub_extract_path)
        except Exception as e:
            logger.error(f"Failed to unzip EPUB {dest_epub_path}: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to unpack EPUB: {str(e)}")

    # Copy Cover image if available
    if getattr(job, "cover_filepath", None) and os.path.exists(job.cover_filepath):
        _, cover_ext = os.path.splitext(job.cover_filepath)
        dest_cover_path = os.path.join(extract_folder, f"cover{cover_ext.lower() or '.jpg'}")
        try:
            shutil.copy2(job.cover_filepath, dest_cover_path)
        except Exception as e:
            logger.warning(f"Could not copy cover to validator folder: {e}")

    total_files = sum(len(files) for _, _, files in os.walk(epub_extract_path))

    # Priority source: isbn / eisbn from bod_jobs table (always synced to EPUB Validator)
    job_isbn = (getattr(job, "isbn", None) or "").strip() or None
    if not job_isbn:
        job_isbn = _extract_isbn_digits_from_text(job.pdf_filename) or _extract_isbn_digits_from_text(job.project_name) or None
    job_eisbn = (getattr(job, "eisbn", None) or "").strip() or None

    user_id = current_user.get("id") if isinstance(current_user, dict) else getattr(current_user, "id", None)
    username = current_user.get("username") if isinstance(current_user, dict) else getattr(current_user, "username", None)
    assignee_to_set = username or job.current_assignee or None

    if existing_proj:
        existing_proj.epub_path = dest_epub_path
        existing_proj.total_files = total_files
        existing_proj.client = "Books on Demand"
        existing_proj.client_code = "BOD"
        existing_proj.updated_at = datetime.now(timezone.utc)
        if assignee_to_set:
            existing_proj.assignee = assignee_to_set
        # Every time EPUB validator is opened/synced, update isbn and eisbn from BoD
        existing_proj.isbn = job_isbn
        existing_proj.eisbn = job_eisbn
        db.commit()
        db.refresh(existing_proj)
        proj_data = ev_projects_db._serialize(existing_proj)
    else:
        proj_data = ev_projects_db.create_project(
            db,
            client="Books on Demand",
            client_code="BOD",
            project_name=job.project_name or folder_name,
            folder_name=folder_name,
            epub_path=dest_epub_path,
            total_files=total_files,
            user_id=user_id,
            assignee=assignee_to_set,
            isbn=job_isbn,
            eisbn=job_eisbn,
        )

    return {
        "status": True,
        "message": "Job synced to EPUB Validator successfully",
        "project": proj_data,
        "project_id": proj_data.get("id"),
        "folder_name": folder_name
    }


@router.post("/jobs/{job_id}/sync-qc-reports-and-complete")
def sync_qc_reports_and_complete(
    job_id: int,
    background_tasks: BackgroundTasks,
    advance: bool = Query(True, description="Advance job to the next stage after syncing reports"),
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user_from_cookie)
):
    """
    Syncs the latest validated EPUB, ACE report, EPUBCheck report, and CSS HTML report
    from EPUB Validator into the BOD project folder, backs up existing files to _before,
    and optionally advances the stage (only allowed for Production and QC when advance=True).
    """
    import zipfile
    import io
    from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
    from app.domains.post_prod.epub_validator.services.epubcheck_service import get_cached_epubcheck_report, generate_epubcheck_txt_report
    from app.domains.post_prod.epub_validator.services.ace_service import get_ace_report_zip_path, html_report_dir

    job = db.query(BodJob).filter(BodJob.id == job_id, BodJob.is_deleted == False).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if advance and job.current_stage_name not in ("Production", "QC"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot complete stage from EPUB Validator when job is in '{job.current_stage_name}'. Dispatch must be performed from the BOD page.",
        )
    if not advance and job.current_stage_name not in ("Production", "QC", "Ready to Dispatch"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot sync reports from EPUB Validator when job is in '{job.current_stage_name}'.",
        )

    _sync_ignored_issues_to_bod(job, get_settings(), stage_name=job.current_stage_name)

    folder_name = job.project_name or (job.pdf_filename.rsplit('.', 1)[0] if job.pdf_filename else f"bod_job_{job.id}")
    folder_name = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name)

    validator_project_dir = os.path.join(UPLOAD_DIR, folder_name)
    epub_source_dir = os.path.join(validator_project_dir, "extract", "epub")

    if not os.path.exists(epub_source_dir):
        raise HTTPException(status_code=404, detail=f"Validated EPUB source directory not found for '{folder_name}'")

    settings = get_settings()
    bod_upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_project_dir = os.path.join(bod_upload_dir, "bod", "BOD", job.project_name or folder_name)
    os.makedirs(bod_project_dir, exist_ok=True)

    # 1. Prepare _before folder to archive current files
    before_dir = os.path.join(bod_project_dir, "_before")
    os.makedirs(before_dir, exist_ok=True)

    timestamp_suffix = get_local_now().strftime("%Y%m%d_%H%M%S")

    # Archive existing EPUB, ACE, EPUBCheck, and CSS HTML reports into _before
    for existing_path, label in (
        (job.epub_filepath, "EPUB"),
        (job.ace_report_filepath, "ACE report"),
        (job.epubcheck_report_filepath, "Epubcheck report"),
        (getattr(job, "css_report_filepath", None), "CSS report"),
    ):
        if existing_path and os.path.exists(existing_path):
            old_name = os.path.basename(existing_path)
            dest_before = os.path.join(before_dir, f"{old_name}.{timestamp_suffix}")
            try:
                shutil.copy2(existing_path, dest_before)
            except Exception as e:
                logger.warning(f"Could not backup existing {label}: {e}")

    # 2. Package the latest EPUB from validator into bod_project_dir
    target_epub_filename = job.epub_filename or f"{folder_name}.epub"
    target_epub_path = os.path.join(bod_project_dir, target_epub_filename)

    with zipfile.ZipFile(target_epub_path, "w") as zf:
        mimetype_path = os.path.join(epub_source_dir, "mimetype")
        if os.path.isfile(mimetype_path):
            zf.write(mimetype_path, "mimetype", compress_type=zipfile.ZIP_STORED)
        else:
            info = zipfile.ZipInfo("mimetype")
            info.compress_type = zipfile.ZIP_STORED
            zf.writestr(info, "application/epub+zip")
        for root, _, files in os.walk(epub_source_dir):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, epub_source_dir)
                if rel_path != "mimetype":
                    zf.write(full_path, rel_path, compress_type=zipfile.ZIP_DEFLATED)

    job.epub_filename = target_epub_filename
    job.epub_filepath = target_epub_path
    history = dict(job.stage_history or {})
    prod_data = dict(history.get("Production") or {})
    prod_data["inform_completed_at"] = datetime.now(timezone.utc).isoformat()
    history["Production"] = prod_data
    job.stage_history = history
    flag_modified(job, "stage_history")

    # 3. Locate or generate ACE Report ZIP
    try:
        h_dir = html_report_dir(folder_name)
        if h_dir.is_dir():
            ace_zip_source = get_ace_report_zip_path(folder_name)
            if ace_zip_source.is_file():
                ace_filename = f"{job.project_name or folder_name}_ace_report.zip"
                ace_dest_path = os.path.join(bod_project_dir, ace_filename)
                shutil.copy2(str(ace_zip_source), ace_dest_path)
                job.ace_report_filepath = ace_dest_path
    except Exception as e:
        logger.warning(f"ACE report sync skipped: {e}")

    # 4. Locate or generate EPUBCheck Report TXT
    try:
        cached_epubcheck = get_cached_epubcheck_report(folder_name)
        if cached_epubcheck and cached_epubcheck.get("status") != "fatal":
            txt_content, txt_fn, _ = generate_epubcheck_txt_report(folder_name, db)
            epubcheck_filename = f"{job.project_name or folder_name}_log.txt"
            epubcheck_dest_path = os.path.join(bod_project_dir, epubcheck_filename)
            with open(epubcheck_dest_path, "w", encoding="utf-8") as f:
                f.write(txt_content)
            job.epubcheck_report_filepath = epubcheck_dest_path
    except Exception as e:
        logger.warning(f"EPUBCheck report sync skipped: {e}")

    # 4.5 Locate and copy CSS Matcher HTML Report
    try:
        css_report_source = os.path.join(validator_project_dir, "css", "report.html")
        if os.path.isfile(css_report_source):
            css_filename = f"{job.project_name or folder_name}_css_report.html"
            css_dest_path = os.path.join(bod_project_dir, css_filename)
            shutil.copy2(css_report_source, css_dest_path)
            job.css_report_filepath = css_dest_path
    except Exception as e:
        logger.warning(f"CSS report sync skipped: {e}")

    # 5. Generate history.csv for the job (especially important for QC and dispatch)
    try:
        generate_bod_history_csv(job, bod_project_dir)
        logger.info(f"Generated history.csv for job {job.id} ({job.project_name})")
    except Exception as e:
        logger.warning(f"Could not generate history.csv during stage complete: {e}")

    db.commit()
    db.refresh(job)

    # 6. Advance stage only when advance=True (Production -> QC, QC -> Ready to Dispatch)
    current_stage = job.current_stage_name
    if advance:
        if current_stage == "QC":
            for rev in (getattr(job, "reopen_history", None) or []):
                for pt in (rev.get("points") or []):
                    if (pt.get("status") or "open").lower() != "fixed":
                        raise HTTPException(
                            status_code=400,
                            detail="All revise points must be marked as Fixed before completing QC.",
                        )
        _advance_job_logic(job, background_tasks, db)

        # Also unassign the EPUB Validator project record
        from app.domains.post_prod.epub_validator.models import EvProject
        ev_proj = db.query(EvProject).filter(
            EvProject.folder_name == folder_name,
            EvProject.is_deleted == False
        ).first()
        if ev_proj:
            ev_proj.assignee = None
            if current_stage == "Production":
                ev_proj.status = "uploaded"
                ev_proj.validation_status = None
                ev_proj.latest_validation_file = None
            db.commit()

        if current_stage == "Production":
            try:
                for sub in ["ace", "epubcheck", "css", "validations", "output"]:
                    p = os.path.join(validator_project_dir, sub)
                    if os.path.exists(p):
                        shutil.rmtree(p, ignore_errors=True)
                summary_json = os.path.join(validator_project_dir, "summary_cache.json")
                if os.path.exists(summary_json):
                    os.remove(summary_json)
                logger.info(f"Cleared Production validation caches for '{folder_name}' to ensure fresh QC run")
            except Exception as e:
                logger.warning(f"Could not clear validator report subfolders for '{folder_name}': {e}")

        if current_stage == "Production":
            msg = "Production completed! Verified EPUB and reports stored in BOD folder, backup created, and job moved to QC."
        elif current_stage == "QC":
            msg = "QC completed! Verified EPUB and reports stored in BOD folder, backup created, and job moved to Ready to Dispatch."
        else:
            msg = f"Stage '{current_stage}' completed and advanced to '{job.current_stage_name}'."
    else:
        msg = f"QC stages verified and reports synced to BOD folder. Job remains in '{current_stage}'."

    return {
        "status": True,
        "message": msg,
        "job": job
    }


@router.post("/send-daily-summary")
def trigger_daily_summary(
    date: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    Manually triggers the daily BOD Job Receipt Summary email for a given date (default today).
    """
    from app.domains.books_on_demand.tasks import send_bod_daily_receipt_summary
    try:
        res = send_bod_daily_receipt_summary(target_date_str=date)
        return {"status": True, "data": res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



@router.post("/jobs/bulk-download-pdfs")
def bulk_download_bod_pdfs(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Download source PDFs for selected BOD jobs as a single ZIP archive."""
    job_ids = payload.get("job_ids") or []
    if not job_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided")

    jobs = db.query(BodJob).filter(BodJob.id.in_(job_ids)).all()
    if not jobs:
        raise HTTPException(status_code=404, detail="No matching jobs found")

    import io
    buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for j in jobs:
            if j.pdf_filepath and os.path.exists(j.pdf_filepath):
                zf.write(j.pdf_filepath, arcname=os.path.basename(j.pdf_filepath))
                added += 1

    from fastapi import Response

    if added == 0:
        raise HTTPException(status_code=404, detail="No PDF files found on disk for selected jobs")

    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="bod_selected_pdfs.zip"'},
    )


@router.post("/jobs/{job_id}/complete-inform-qc")
def complete_inform_qc(
    job_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Mark In-Form QC as completed in Production so the job moves to Accessibility."""
    from sqlalchemy.orm.attributes import flag_modified

    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.current_stage_name != "Production":
        raise HTTPException(status_code=400, detail="Job must be in Production stage")

    now_iso = datetime.now(timezone.utc).isoformat()
    history = dict(job.stage_history or {})
    prod_data = dict(history.get("Production") or {})
    prod_data["inform_qc_completed"] = True
    prod_data["inform_qc_completed_at"] = now_iso
    prod_data["inform_qc_by"] = getattr(current_user, "username", None) or str(getattr(current_user, "id", ""))
    history["Production"] = prod_data
    job.stage_history = history
    job.current_assignee = None
    flag_modified(job, "stage_history")
    db.commit()
    db.refresh(job)
    return {"status": "ok", "inform_qc_completed_at": now_iso}


@router.get("/jobs/{job_id}/delivery-notes")
def get_bod_delivery_notes(
    job_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Return delivery notes for a BOD job."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    history = dict(job.stage_history or {})
    return {"delivery_notes": list(history.get("delivery_notes") or [])}


@router.put("/jobs/{job_id}/delivery-notes")
def save_bod_delivery_notes(
    job_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Save/update the delivery notes list on a BOD job."""
    from sqlalchemy.orm.attributes import flag_modified

    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    notes = payload.get("delivery_notes")
    if not isinstance(notes, list):
        raise HTTPException(status_code=400, detail="delivery_notes must be a list")

    history = dict(job.stage_history or {})
    history["delivery_notes"] = notes
    audit = list(history.get("delivery_notes_audit") or [])
    audit.append({
        "revision": job.revision or "R0",
        "stage": job.stage,
        "updated_by": getattr(current_user, "username", None) or str(getattr(current_user, "id", "")),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "notes": list(notes),
    })
    history["delivery_notes_audit"] = audit
    job.stage_history = history
    flag_modified(job, "stage_history")
    db.commit()
    db.refresh(job)
    return {"status": "ok", "delivery_notes": notes}


@router.post("/jobs/{job_id}/delivery-notes/upload-image")
def upload_bod_delivery_note_image(
    job_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user_from_cookie),
):
    """Upload an image for a BOD delivery note."""
    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required")

    settings = get_settings()
    base_dir = os.path.dirname(job.pdf_filepath) if job.pdf_filepath else os.path.join(
        getattr(settings, "UPLOAD_DIR", "uploads"),
        "bod",
        "BOD",
        str(job.isbn or job.id),
    )
    notes_dir = os.path.join(base_dir, "delivery_notes")
    os.makedirs(notes_dir, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_name = f"{ts}_{os.path.basename(file.filename)}"
    target_path = os.path.join(notes_dir, safe_name)
    with open(target_path, "wb") as out_f:
        shutil.copyfileobj(file.file, out_f)
    return {"filename": os.path.basename(file.filename), "saved_filename": safe_name}


@router.get("/jobs/{job_id}/delivery-notes/images/{filename}")
def get_bod_delivery_note_image(
    job_id: int,
    filename: str,
    db: Session = Depends(get_db),
):
    """Serve a delivery note image."""
    from fastapi.responses import FileResponse

    job = db.query(BodJob).filter(BodJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    settings = get_settings()
    base_dir = os.path.dirname(job.pdf_filepath) if job.pdf_filepath else os.path.join(
        getattr(settings, "UPLOAD_DIR", "uploads"),
        "bod",
        "BOD",
        str(job.isbn or job.id),
    )
    img_path = os.path.join(base_dir, "delivery_notes", os.path.basename(filename))
    if not os.path.exists(img_path):
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(img_path)
