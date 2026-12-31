import os
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
import zoneinfo

from app.domains.books_on_demand.config import (
    BOD_DUE_DAYS_IMAGE,
    BOD_DUE_DAYS_TEXT,
    BOD_FASTRACK_DEFAULT_DAYS,
    BOD_TIMEZONE,
)

LOCAL_TZ = BOD_TIMEZONE


def _add_working_days(from_date: Optional[datetime], days: int) -> datetime:
    """Add business days (Monday to Friday) to from_date in BOD timezone."""
    if from_date is None:
        base_dt = datetime.now(LOCAL_TZ)
    elif from_date.tzinfo is not None:
        base_dt = from_date.astimezone(LOCAL_TZ)
    else:
        base_dt = from_date.replace(tzinfo=LOCAL_TZ)

    current = base_dt
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() < 5:  # 0 = Monday .. 4 = Friday
            added += 1
    return current


def calculate_bod_due_date(
    pdf_type: Optional[str],
    page_count: Optional[int] = None,
    from_date: Optional[datetime] = None,
) -> datetime:
    """
    Calculate BOD Job due date counting only business days (Monday to Friday):
    Text PDF: 4 working days
    Image PDF: 7 working days
    """
    is_image = bool(pdf_type and "image" in str(pdf_type).lower())
    days = BOD_DUE_DAYS_IMAGE if is_image else BOD_DUE_DAYS_TEXT
    return _add_working_days(from_date, days)


def calculate_bod_fastrack_date(from_date: Optional[datetime] = None) -> datetime:
    """
    Calculate default Fastrack target date (2 working days) for both Image and Text PDFs.
    """
    return _add_working_days(from_date, BOD_FASTRACK_DEFAULT_DAYS)


def generate_bod_history_csv(job, target_dir: str) -> str:
    """
    Generates the standard BOD history.csv for the given job in target_dir.
    Format:
    Project|Status|Format|Layout|User|Correction Type|Correction Request|File Size|Conformity level WCAG|Level of Complexity|Non-Accessible Elements|Primary Content Type|Content Type
    {isbn}|y|ePub all|Reflowable||||{file_size}|A|simple|n|textual|textual visual
    """
    # Primary source: bod_jobs.isbn
    isbn_val = (
        (getattr(job, "isbn", None) or "").strip()
        or (getattr(job, "project_name", None) or "").strip()
        or (getattr(job, "epub_filename", None) or "").rsplit(".", 1)[0].strip()
    )

    file_size = 0
    epub_fp = getattr(job, "epub_filepath", None)
    pdf_fp = getattr(job, "pdf_filepath", None)
    if epub_fp and os.path.exists(epub_fp):
        try:
            file_size = os.path.getsize(epub_fp)
        except Exception:
            file_size = 0
    elif pdf_fp and os.path.exists(pdf_fp):
        try:
            file_size = os.path.getsize(pdf_fp)
        except Exception:
            file_size = 0

    file_size_str = str(file_size) if file_size > 0 else "1111"

    # # Determine WCAG conformance level from ACE report if available (disabled; using EPUB image alt-text coverage)
    # wcag_conformance = None
    # ace_candidates = []
    # if getattr(job, "ace_report_filepath", None) and os.path.exists(job.ace_report_filepath):
    #     ace_candidates.append(job.ace_report_filepath)
    # folder_name = getattr(job, "project_name", None) or (job.pdf_filename.rsplit('.', 1)[0] if getattr(job, "pdf_filename", None) else f"bod_job_{getattr(job, 'id', '')}")
    # folder_name_clean = re.sub(r'[^a-zA-Z0-9_\-]', '_', folder_name)
    # from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
    # validator_ace_json = os.path.join(UPLOAD_DIR, folder_name_clean, "ace", "report.json")
    # if os.path.exists(validator_ace_json):
    #     ace_candidates.append(validator_ace_json)
    # if folder_name != folder_name_clean:
    #     alt_ace_json = os.path.join(UPLOAD_DIR, folder_name, "ace", "report.json")
    #     if os.path.exists(alt_ace_json):
    #         ace_candidates.append(alt_ace_json)
    # import json
    # for ace_p in ace_candidates:
    #     try:
    #         with open(ace_p, "r", encoding="utf-8", errors="replace") as f_ace:
    #             ace_data = json.load(f_ace)
    #         conf_val = ace_data.get("conformance_level") or ace_data.get("data", {}).get("report", {}).get("conformance_level")
    #         if conf_val and conf_val.strip().lower() not in ("none", ""):
    #             wcag_conformance = conf_val.strip()
    #             break
    #     except Exception:
    #         pass

    # Determine WCAG conformance level from EPUB image alt-text coverage
    wcag_conformance = "A"
    if epub_fp and os.path.exists(epub_fp):
        try:
            import zipfile
            from bs4 import BeautifulSoup
            total_images = 0
            missing_alt = 0
            with zipfile.ZipFile(epub_fp, "r") as zf:
                for name in zf.namelist():
                    if name.lower().endswith((".xhtml", ".html", ".htm")):
                        xsoup = BeautifulSoup(zf.read(name).decode("utf-8", errors="replace"), "html.parser")
                        for img in xsoup.find_all("img"):
                            total_images += 1
                            if not (img.get("alt") or "").strip():
                                missing_alt += 1
            if total_images == 0 or missing_alt == 0:
                wcag_conformance = "AA"
            elif missing_alt >= 5:
                wcag_conformance = "None"
            else:
                wcag_conformance = "A"
        except Exception:
            pass

    history_header = "Project|Status|Format|Layout|User|Correction Type|Correction Request|File Size|Conformity level WCAG|Level of Complexity|Non-Accessible Elements|Primary Content Type|Content Type"
    history_row = f"{isbn_val}|y|ePub all|Reflowable||||{file_size_str}|{wcag_conformance}|simple|n|textual|textual visual"
    history_row_clean = history_row.replace("\r", " ").replace("\n", " ").strip()
    history_csv_content = f"{history_header}\n{history_row_clean}\n"

    os.makedirs(target_dir, exist_ok=True)
    history_csv_filepath = os.path.join(target_dir, "history.csv")
    with open(history_csv_filepath, "w", encoding="utf-8") as f_hist:
        f_hist.write(history_csv_content)

    return history_csv_filepath



def _query_record(key: str, text: str, stage_name: str, now_iso: str) -> dict:
    return {
        "id": f"AQ-{key}",
        "type": "Query",
        "status": "Open",
        "query_key": key,
        "query_reason": text,
        "created_by": "System",
        "created_at": now_iso,
        "stage_at_hold": stage_name,
        "resolution_notes": None,
        "resolved_by": None,
        "resolved_at": None,
        "attachments": [],
    }


def _is_job_field_empty(job, field: str) -> bool:
    from app.domains.books_on_demand.config import BOD_EMPTY_LANGUAGE_SENTINEL

    if field == "cover":
        path = getattr(job, "cover_filepath", None)
        return not (path and os.path.exists(path))
    value = getattr(job, field, None)
    if field == "pdf_language":
        return str(value or "").strip().lower() in ("", "-", BOD_EMPTY_LANGUAGE_SENTINEL.lower())
    return not str(value or "").strip()


def build_auto_query_records(existing_history: list | None, stage_name: str, now_iso: str, job=None) -> list[dict]:
    """
    Open 'Query' records for the default queries this job does not already have, for the given stage.
    - Job Analysis: the standard queries, plus conditional ones whose job field is empty.
    - Production: the conditional queries whose check fails (e.g. cover image missing).
    Returns only the new records; the caller appends them to hold_support_history.
    """
    from app.domains.books_on_demand.config import (
        BOD_AUTO_QUERIES,
        BOD_AUTO_QUERY_STAGE,
        BOD_CONDITIONAL_QUERIES,
        BOD_PRODUCTION_CONDITIONAL_QUERIES,
        BOD_PRODUCTION_STAGE,
    )

    # A query keeps its key whatever its type now is (Query, or Hold once sent to the customer)
    existing_keys = {rec.get("query_key") for rec in (existing_history or []) if rec.get("query_key")}
    new_records = []
    if stage_name == BOD_AUTO_QUERY_STAGE:
        for key, text in BOD_AUTO_QUERIES:
            if key not in existing_keys:
                new_records.append(_query_record(key, text, stage_name, now_iso))
        if job is not None:
            for key, text, field in BOD_CONDITIONAL_QUERIES:
                if key not in existing_keys and _is_job_field_empty(job, field):
                    new_records.append(_query_record(key, text, stage_name, now_iso))
    elif stage_name == BOD_PRODUCTION_STAGE and job is not None:
        for key, text, field in BOD_PRODUCTION_CONDITIONAL_QUERIES:
            if key not in existing_keys and _is_job_field_empty(job, field):
                new_records.append(_query_record(key, text, stage_name, now_iso))
    return new_records


def ensure_auto_queries(job, now_iso: str) -> bool:
    """
    Add the default queries for the job's current stage (Job Analysis or Production) if they are missing.
    Safe to call repeatedly: existing queries (open or resolved) are never re-added.
    Returns True if the job was changed (caller commits).
    """
    from sqlalchemy.orm.attributes import flag_modified
    from app.domains.books_on_demand.config import BOD_AUTO_QUERY_STAGE, BOD_PRODUCTION_STAGE

    if job.current_stage_name not in (BOD_AUTO_QUERY_STAGE, BOD_PRODUCTION_STAGE):
        return False
    new_records = build_auto_query_records(job.hold_support_history, job.current_stage_name, now_iso, job=job)
    if not new_records:
        return False
    job.hold_support_history = list(job.hold_support_history or []) + new_records
    flag_modified(job, "hold_support_history")
    return True


CUSTOMER_QUERY_TICKET_PREFIX = "Customer query ("


def migrate_sent_queries(job) -> bool:
    """
    Older builds sent a query to the customer by adding a separate Hold ticket and leaving the query as Query.
    Fold those into the query: it becomes a Hold ticket and the duplicate auto-created ticket is removed.
    Only tickets created by that flow (reason starts with CUSTOMER_QUERY_TICKET_PREFIX) are removed.
    """
    from sqlalchemy.orm.attributes import flag_modified
    from app.domains.books_on_demand.config import BOD_AUTO_QUERY_TYPE

    history = list(job.hold_support_history or [])
    if not any(r.get("type") == BOD_AUTO_QUERY_TYPE and r.get("sent_to_customer") for r in history):
        return False

    duplicate_ids = {
        r.get("customer_ticket_id") for r in history
        if r.get("type") == BOD_AUTO_QUERY_TYPE and r.get("sent_to_customer") and r.get("customer_ticket_id")
    }
    kept = [
        r for r in history
        if not (
            r.get("id") in duplicate_ids
            and r.get("type") == "Hold"
            and str(r.get("query_reason", "")).startswith(CUSTOMER_QUERY_TICKET_PREFIX)
        )
    ]
    for r in kept:
        if r.get("type") == BOD_AUTO_QUERY_TYPE and r.get("sent_to_customer"):
            r["type"] = "Hold"
            r["customer_ticket_id"] = None
    job.hold_support_history = kept
    flag_modified(job, "hold_support_history")
    return True


def dedupe_auto_queries(job) -> bool:
    """
    Keep only the first record for each default query key. An earlier build re-added queries that had been
    converted to Hold, which left duplicates; the first record holds the real history, so later copies go.
    """
    from sqlalchemy.orm.attributes import flag_modified

    history = list(job.hold_support_history or [])
    seen = set()
    kept = []
    for rec in history:
        key = rec.get("query_key")
        if key:
            if key in seen:
                continue
            seen.add(key)
        kept.append(rec)
    if len(kept) == len(history):
        return False
    job.hold_support_history = kept
    flag_modified(job, "hold_support_history")
    return True
