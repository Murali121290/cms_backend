import json
import logging
import os
import re
import csv
from datetime import datetime, timezone
from sqlalchemy import func

from app.core.celery_app import celery_app
from app.database import SessionLocal
from app.domains.books_on_demand.config import (
    BOD_BOOK_STEM_SUFFIX,
    BOD_COVER_EXTENSIONS,
    BOD_COVER_STEM_SUFFIX,
    BOD_CSV_DELIMITERS,
    BOD_CSV_EXTENSIONS,
    BOD_CSV_FIELD_PATTERNS,
    BOD_CSV_STRING_FIELDS,
    BOD_DAILY_SUMMARY_SKIP_WEEKDAY,
    BOD_DAILY_SUMMARY_WINDOW_MINUTES,
    BOD_DEFAULT_ANALYSIS_STAGE,
    BOD_DEFAULT_INITIAL_STAGE,
    BOD_DEFAULT_JOB_STATUS,
    BOD_DEFAULT_STAGES_CSV,
    BOD_DEFAULT_STORED_CSV_SOURCE,
    BOD_DEFAULT_UPLOAD_FOLDER,
    BOD_DUE_DAYS_IMAGE,
    BOD_DUE_DAYS_TEXT,
    BOD_EMPTY_LANGUAGE_SENTINEL,
    BOD_FTP_DEFAULT_DIR,
    BOD_FTP_DEFAULT_PORT,
    BOD_FTP_DEFAULT_TIMEOUT,
    BOD_FTP_DEFAULT_TIMEZONE,
    BOD_FTP_STATE_FILENAME,
    BOD_INPUT_DATE_FORMAT,
    BOD_LANGUAGE_CODE_MAP,
    BOD_PDF_EXTENSIONS,
    BOD_PDF_SAMPLE_PAGES,
    BOD_PDF_TYPE_IMAGE,
    BOD_PDF_TYPE_TEXT,
    BOD_PRIORITY_FASTRACK_VALUE,
    BOD_PROJECT_ROOT_DIR,
    BOD_REMARK_COVER_MISSING,
    BOD_REMARK_PDF_NOT_IN_CSV,
    BOD_REMARK_PDF_NOT_RECEIVED,
    BOD_BOOK_STATUS_NOT_RECEIVED,
    BOD_BOOK_STATUS_RECEIVED,
    BOD_EMPTY_PDF_MIN_BYTES,
    BOD_EMPTY_PDF_QUERY,
    BOD_REMARK_PDF_ZERO_KB,
    BOD_REPORT_DATE_FORMAT,
    BOD_STATUS_NOT_RECEIVED,
    BOD_STATUS_RECEIVED,
    BOD_TIMEZONE,
    BOD_TIMEZONE_NAME,
    BOD_UPLOAD_SUBDIR,
    to_bod_language_code,
)
from app.domains.books_on_demand.models import BodJob, BodCsvEntry
from app.domains.books_on_demand.services.ftp_service import BodFtpService
from app.domains.books_on_demand.utils import calculate_bod_due_date, calculate_bod_fastrack_date, ensure_auto_queries, migrate_sent_queries, dedupe_auto_queries
from app.domains.books_on_demand.config import BOD_AUTO_QUERY_STAGE, BOD_PRODUCTION_STAGE
from app.domains.notifications.email_service import (
    send_bod_new_job_email,
    send_bod_daily_receipt_summary_email,
    send_bod_csv_fetch_acknowledgement_email,
)
from app.core.config import get_settings

logger = logging.getLogger("app.worker.bod")

KOLKATA_TZ = BOD_TIMEZONE


def _is_cover_image_file(filename: str | None) -> bool:
    return bool(filename and filename.strip().lower().endswith(BOD_COVER_EXTENSIONS))


def _extract_isbn_from_filename(filename: str | None) -> str:
    """
    Extract a 10- or 13-digit ISBN from a filename.
    If the stem contains '_', inspect the prefix before the first '_' first
    (e.g. '0220756597_1_1_B.pdf' or '0220756597_C.jpeg' -> '0220756597'),
    otherwise fall back to digits across the full stem.
    """
    stem = os.path.basename((filename or "").strip()).rsplit(".", 1)[0]
    if not stem:
        return ""
    if "_" in stem:
        prefix = stem.split("_", 1)[0].strip()
        if prefix and re.fullmatch(r"[\d-]+", prefix):
            prefix_digits = "".join(ch for ch in prefix if ch.isdigit())
            if len(prefix_digits) in (10, 13):
                return prefix_digits
    digits = "".join(ch for ch in stem if ch.isdigit())
    return digits if len(digits) in (10, 13) else ""


def _find_matching_cover_in_ftp_files(
    all_ftp_files: list[str],
    pdf_project_name: str,
    matched_isbn: str | None = None,
    pdf_filename: str | None = None,
) -> str | None:
    """
    Find a matching .jpg/.jpeg cover file in FTP directory listing by exact stem
    or matching 10/13-digit ISBN prefix (e.g. '0220756597_1_1_C.jpg',
    '0220756597_1_1_C.jpeg', '0220756597_C.jpeg').
    """
    cover_candidates = [f for f in all_ftp_files if _is_cover_image_file(f)]
    if not cover_candidates:
        return None

    by_lower = {f.lower(): f for f in cover_candidates}
    for ext in BOD_COVER_EXTENSIONS:
        hit = by_lower.get(f"{pdf_project_name}{ext}".lower())
        if hit:
            return hit

    isbn = (matched_isbn or "").strip()
    if len(isbn) not in (10, 13) or not isbn.isdigit():
        isbn = _extract_isbn_from_filename(pdf_filename or pdf_project_name)
    if not isbn:
        return None

    preferred_stems: list[str] = []
    if pdf_project_name.lower().endswith(BOD_BOOK_STEM_SUFFIX):
        preferred_stems.append(f"{pdf_project_name[:-len(BOD_BOOK_STEM_SUFFIX)]}{BOD_COVER_STEM_SUFFIX}")
    preferred_stems.extend([f"{isbn}{BOD_COVER_STEM_SUFFIX}", isbn])

    for stem in preferred_stems:
        for ext in BOD_COVER_EXTENSIONS:
            hit = by_lower.get(f"{stem}{ext}".lower())
            if hit:
                return hit

    for ext in BOD_COVER_EXTENSIONS:
        for f in cover_candidates:
            if f.lower().endswith(ext) and _extract_isbn_from_filename(f) == isbn:
                return f
    return None


def _move_ftp_file_to_project_prod(
    ftp: BodFtpService,
    target_dir: str,
    prod_base: str,
    ref_dt: datetime,
    project_name: str,
    filenames: list[str],
) -> None:
    """Move processed FTP input file(s) into {prod_base}/YYYY/MM/DD/{project_name}/."""
    project_prod_dir = (
        f"{prod_base}/{ref_dt.strftime('%Y')}/{ref_dt.strftime('%m')}/{ref_dt.strftime('%d')}/{project_name}"
    )
    try:
        ftp.ensure_dir(project_prod_dir)
        ftp.ftp.cwd("/")
        for fname in filenames:
            if not fname:
                continue
            remote_input = f"{target_dir.strip('/')}/{fname}" if target_dir != "/" else f"/{fname}"
            remote_prod = f"{project_prod_dir}/{fname}"
            try:
                ftp.rename_or_move(remote_input, remote_prod)
            except Exception as mv_err:
                logger.warning(f"Could not move {fname} to {project_prod_dir}: {mv_err}")
    except Exception as move_err:
        logger.error(f"Failed moving {filenames} to {project_prod_dir} on FTP: {move_err}")
    finally:
        try:
            ftp.ftp.cwd("/")
            ftp.ftp.cwd(target_dir)
        except Exception:
            pass


def _extract_valid_isbn_digits(raw_val: str) -> str:
    """Strip hyphens/whitespace and return 10- or 13-digit ISBN/eISBN, rejecting scientific notation."""
    cleaned = (raw_val or "").strip()
    if not cleaned or "e+" in cleaned.lower() or "e-" in cleaned.lower():
        return ""
    digits = "".join(ch for ch in cleaned.replace("-", "") if ch.isdigit())
    return digits if len(digits) in (10, 13) else ""


def _detect_csv_delimiter(first_line: str) -> str:
    """Detect delimiter (comma, tab, semicolon, pipe) ignoring characters inside quoted fields."""
    best_delim = BOD_CSV_DELIMITERS[0]
    best_count = 1
    for cand in BOD_CSV_DELIMITERS:
        try:
            cols = len(next(csv.reader([first_line], delimiter=cand), []))
            if cols > best_count:
                best_count = cols
                best_delim = cand
        except Exception:
            continue
    return best_delim


def _normalize_bod_language(raw_lang: str | None) -> str | None:
    """Convert BOD CSV / ISO language codes (e.g. 'ger', 'nob') to full language names."""
    val = (raw_lang or "").strip()
    if not val or val.lower() == BOD_EMPTY_LANGUAGE_SENTINEL.lower():
        return None
    lower = val.lower()
    if lower in BOD_LANGUAGE_CODE_MAP:
        return BOD_LANGUAGE_CODE_MAP[lower]
    from app.core.config import LANGUAGE_MAP
    if lower in LANGUAGE_MAP:
        return LANGUAGE_MAP[lower]
    return val


def _prepare_csv_lines_and_delimiter(csv_content: str) -> tuple[list[str], str]:
    """Normalize BOM/blank lines and unwrap whole-line quoted CSV/TSV exports (e.g. Excel single-cell pastes)."""
    lines = [ln for ln in (csv_content or "").lstrip("\ufeff").strip().splitlines() if ln.strip()]
    if not lines:
        return [], ","

    delimiter = _detect_csv_delimiter(lines[0])
    parsed_header = next(csv.reader([lines[0]], delimiter=delimiter), [])
    if len(parsed_header) == 1:
        unwrapped_delim = _detect_csv_delimiter(parsed_header[0])
        if len(next(csv.reader([parsed_header[0]], delimiter=unwrapped_delim), [])) > 1:
            unwrapped_lines = []
            for ln in lines:
                cells = next(csv.reader([ln], delimiter=delimiter), [])
                unwrapped_lines.append(cells[0] if len(cells) == 1 else ln)
            return unwrapped_lines, unwrapped_delim

    return lines, delimiter


def _parse_and_store_csv_entries(db, csv_content: str, source_csv_filename: str) -> list[dict]:
    """
    Parses CSV content and stores new rows/ISBNs into bod_csv_entries table.
    If an entry with the same ISBN/eISBN or filename already exists, it does NOT overwrite
    the existing DB record and marks the item as duplicate for acknowledgement reporting.
    Supports comma, tab, and semicolon delimited files.
    """
    parsed_records: list[dict] = []
    seen_isbns: set[str] = set()
    seen_eisbns: set[str] = set()
    seen_filenames: set[str] = set()
    try:
        lines, delimiter = _prepare_csv_lines_and_delimiter(csv_content)
        if not lines:
            return []

        reader = csv.DictReader(lines, delimiter=delimiter)
        if reader.fieldnames:
            col_map: dict[str, str] = {}
            for col in reader.fieldnames:
                if not col:
                    continue
                cl = col.strip()
                for field_name, pattern in BOD_CSV_FIELD_PATTERNS:
                    if pattern.search(cl):
                        col_map[field_name] = col
                        break

            def _cell(row_dict: dict, field_name: str) -> str:
                header = col_map.get(field_name)
                return str(row_dict.get(header, "") or "").strip() if header else ""

            for row in reader:
                raw_isbn = _cell(row, "isbn")
                raw_eisbn = _cell(row, "eisbn")
                raw_fn = _cell(row, "raw_filename")

                # PDF filename prefix (before '_') is the 10- or 13-digit print ISBN
                fn_digits = _extract_isbn_from_filename(raw_fn) if raw_fn else ""

                isbn_digits = _extract_valid_isbn_digits(raw_isbn)
                if not isbn_digits and ("e+" in raw_isbn.lower() or not raw_isbn) and len(fn_digits) in (10, 13):
                    isbn_digits = fn_digits

                eisbn_digits = _extract_valid_isbn_digits(raw_eisbn)

                # Do NOT treat random numbers like "3" from "Demo_Book_3.pdf" as an ISBN!
                if not isbn_digits and not eisbn_digits and not raw_fn:
                    continue

                # Parse optional mapped CSV columns
                mapped_vals: dict[str, str | None] = {
                    field_name: (_cell(row, field_name) or None)
                    for field_name in BOD_CSV_STRING_FIELDS
                }
                mapped_vals["language"] = _normalize_bod_language(mapped_vals.get("language"))

                clean_extra = {
                    (k.strip() if isinstance(k, str) else k): (v.strip() if isinstance(v, str) else v)
                    for k, v in row.items()
                    if k is not None
                }

                # Look up existing entry strictly by unique ISBN / eISBN when available
                # (fall back to raw_filename only if row has no valid ISBN); never overwrite duplicates
                existing = None
                is_in_csv_dup = False
                if isbn_digits:
                    existing = db.query(BodCsvEntry).filter(BodCsvEntry.isbn == isbn_digits).first()
                    is_in_csv_dup = isbn_digits in seen_isbns
                if existing is None and eisbn_digits:
                    existing = db.query(BodCsvEntry).filter(BodCsvEntry.eisbn == eisbn_digits).first()
                    is_in_csv_dup = is_in_csv_dup or (eisbn_digits in seen_eisbns)
                if existing is None and not isbn_digits and not eisbn_digits and raw_fn:
                    existing = db.query(BodCsvEntry).filter(BodCsvEntry.raw_filename.ilike(raw_fn)).first()
                    is_in_csv_dup = raw_fn.lower() in seen_filenames

                if existing is not None or is_in_csv_dup:
                    parsed_records.append({
                        "entry": None,
                        "existing_id": existing.id if existing else None,
                        "is_duplicate": True,
                        "duplicate_source": (
                            existing.source_csv_filename
                            if existing and existing.source_csv_filename
                            else source_csv_filename
                        ),
                        "duplicate_created_at": (
                            existing.created_at.isoformat()
                            if existing and existing.created_at
                            else None
                        ),
                        "isbn": isbn_digits or None,
                        "eisbn": eisbn_digits or None,
                        "raw_filename": raw_fn or None,
                        **mapped_vals,
                        "extra_data": clean_extra,
                    })
                else:
                    entry = BodCsvEntry(
                        isbn=isbn_digits or None,
                        eisbn=eisbn_digits or None,
                        raw_filename=raw_fn or None,
                        source_csv_filename=source_csv_filename,
                        extra_data=clean_extra,
                        **mapped_vals,
                    )
                    db.add(entry)
                    if isbn_digits:
                        seen_isbns.add(isbn_digits)
                    if eisbn_digits:
                        seen_eisbns.add(eisbn_digits)
                    if not isbn_digits and not eisbn_digits and raw_fn:
                        seen_filenames.add(raw_fn.lower())
                    parsed_records.append({"entry": entry, "is_duplicate": False})

            db.commit()
            result: list[dict] = []
            for rec in parsed_records:
                if rec["is_duplicate"]:
                    rec_out = {k: v for k, v in rec.items() if k != "entry"}
                    result.append(rec_out)
                elif rec["entry"] is not None and rec["entry"].id is not None:
                    result.append({"entry_id": rec["entry"].id, "is_duplicate": False})
            return result
    except Exception as e:
        logger.error(f"Error parsing and storing CSV entries from {source_csv_filename}: {e}")
        db.rollback()
    return []


_BOD_JOB_CSV_METADATA_FIELDS = ("title", "author", "publisher", "bod_country", "version")


def _is_csv_priority_fastrack(priority: str | None) -> bool:
    return (priority or "").strip().upper() == BOD_PRIORITY_FASTRACK_VALUE


def _has_priority_history_entry(due_date_history: list | None) -> bool:
    for item in due_date_history or []:
        for chg in (item.get("changes") or []) if isinstance(item, dict) else []:
            if isinstance(chg, dict) and chg.get("field") == "Priority":
                return True
    return False


def _sync_csv_metadata_to_job(
    job: BodJob,
    csv_entry: BodCsvEntry | None,
    pdf_isbn: str | None = None,
    matched_isbn: str | None = None,
    override_language: bool = False,
) -> bool:
    """Populate missing isbn/eisbn, CSV metadata fields, and priority-based Fastrack onto BodJob."""
    changed = False
    resolved_isbn = (csv_entry.isbn if csv_entry and csv_entry.isbn else None) or pdf_isbn
    if resolved_isbn and not job.isbn:
        job.isbn = resolved_isbn
        changed = True

    resolved_eisbn = csv_entry.eisbn if (csv_entry and csv_entry.eisbn) else None
    if resolved_eisbn:
        if not job.eisbn:
            job.eisbn = resolved_eisbn
            changed = True
        elif job.eisbn in (pdf_isbn, job.isbn):
            job.eisbn = resolved_eisbn
            changed = True

    if csv_entry:
        if job.id and not csv_entry.matched_job_id:
            csv_entry.matched_job_id = job.id
            changed = True

        for field_name in _BOD_JOB_CSV_METADATA_FIELDS:
            val = (getattr(csv_entry, field_name, None) or "").strip()
            if val and not getattr(job, field_name, None):
                setattr(job, field_name, val)
                changed = True

        if _is_csv_priority_fastrack(csv_entry.priority):
            base_dt = job.created_at or datetime.now(timezone.utc)
            if not job.is_fastrack and not _has_priority_history_entry(job.due_date_history):
                fastrack_dt = calculate_bod_fastrack_date(base_dt)
                job.is_fastrack = True
                if not job.fastrack_requested_date:
                    job.fastrack_requested_date = fastrack_dt
                history = list(job.due_date_history) if job.due_date_history else []
                history.append({
                    "changes": [
                        {"field": "Priority", "old": "Normal", "new": "Fastrack"},
                        {"field": "Fastrack Date", "old": None, "new": job.fastrack_requested_date.strftime("%d %b %Y")},
                    ],
                    "date": job.fastrack_requested_date.strftime("%Y-%m-%d"),
                    "reason": f"System update priority based on CSV priority ({csv_entry.priority})",
                    "changed_by": "System",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                job.due_date_history = history
                from sqlalchemy.orm.attributes import flag_modified
                flag_modified(job, "due_date_history")
                changed = True
            elif job.is_fastrack and not job.fastrack_requested_date:
                job.fastrack_requested_date = calculate_bod_fastrack_date(base_dt)
                changed = True

        csv_lang = _normalize_bod_language(csv_entry.language) or ""
        if csv_lang:
            if override_language or not job.pdf_language or job.pdf_language == BOD_EMPTY_LANGUAGE_SENTINEL:
                if job.pdf_language != csv_lang:
                    job.pdf_language = csv_lang
                    changed = True

    return changed


def _apply_version_from_filename(job, pdf_filename: str | None) -> None:
    """
    Fill job.version from the PDF file name when the job has no version yet.
    Name format: {ISBN}_{version}_... (e.g. 9783605093493_1_1_C.pdf -> version '1').
    A CSV version, if already set, is kept.
    """
    if (getattr(job, "version", None) or "").strip():
        return
    stem = os.path.basename((pdf_filename or "").strip()).rsplit(".", 1)[0]
    parts = stem.split("_")
    if len(parts) < 2:
        return
    isbn_digits = "".join(ch for ch in parts[0] if ch.isdigit())
    version = parts[1].strip()
    if len(isbn_digits) in (10, 13) and version.isdigit():
        job.version = version


def _find_matching_isbn_for_pdf(db, pdf_filename: str) -> tuple[str | None, BodCsvEntry | None]:
    """
    Checks if a PDF matches any stored BodCsvEntry in the database.
    The 10- or 13-digit number in the PDF filename is the ISBN; returns the matched
    eISBN (if present on BodCsvEntry, else ISBN) and the matching BodCsvEntry.
    Matches by:
    1. Exact filename match (e.g. raw_filename == 'Demo_Book_1.pdf' or '0220756597_1_1_B.pdf')
    2. Exact 10- or 13-digit ISBN match against BodCsvEntry.isbn (or eisbn fallback)
    """
    clean_pdf_digits = _extract_isbn_from_filename(pdf_filename)

    # 1. Check exact raw_filename match first
    entry = db.query(BodCsvEntry).filter(
        BodCsvEntry.raw_filename.ilike(pdf_filename.strip())
    ).first()
    if entry and (entry.eisbn or entry.isbn):
        return (entry.eisbn or entry.isbn), entry

    # 2. Check by valid 10- or 13-digit ISBN extracted from PDF filename
    if len(clean_pdf_digits) in (10, 13):
        entry = db.query(BodCsvEntry).filter(
            BodCsvEntry.isbn == clean_pdf_digits
        ).first()
        if entry:
            return (entry.eisbn or entry.isbn), entry

        entry = db.query(BodCsvEntry).filter(
            BodCsvEntry.eisbn == clean_pdf_digits
        ).first()
        if entry:
            return entry.eisbn, entry

        # Partial match only when both have valid 10/13-digit ISBN lengths
        all_entries = db.query(BodCsvEntry).filter(
            (BodCsvEntry.isbn != None) | (BodCsvEntry.eisbn != None)
        ).all()
        for e in all_entries:
            for cand in (e.isbn, e.eisbn):
                if cand and len(cand) in (10, 13):
                    if cand in clean_pdf_digits or clean_pdf_digits in cand:
                        return (e.eisbn or e.isbn), e

    return None, None


def _ftp_state_path(bod_upload_dir: str) -> str:
    return os.path.join(bod_upload_dir, BOD_FTP_STATE_FILENAME)


def _load_ftp_fetch_state(db, state_path: str) -> tuple[datetime | None, set[str]]:
    """
    Load (last_fetch_ist, seen_at_last_ts) in Asia/Kolkata timezone from state_path.
    On first run when no state file exists, seed from the latest created_at in
    bod_jobs / bod_csv_entries so previously fetched FTP files are skipped.
    """
    try:
        if os.path.isfile(state_path):
            with open(state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            ts_str = data.get("last_fetch_at") or data.get("last_fetch_utc")
            last_dt = datetime.fromisoformat(ts_str) if ts_str else None
            if last_dt:
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=KOLKATA_TZ)
                else:
                    last_dt = last_dt.astimezone(KOLKATA_TZ)
            seen = set(data.get("seen_at_last_ts") or [])
            return last_dt, seen
    except Exception as e:
        logger.warning(f"Could not read FTP fetch state '{state_path}': {e}")

    # Seed from latest already-ingested record in DB on first run (Asia/Kolkata)
    candidates = []
    for model in (BodJob, BodCsvEntry):
        latest = db.query(func.max(model.created_at)).scalar()
        if latest:
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=KOLKATA_TZ)
            else:
                latest = latest.astimezone(KOLKATA_TZ)
            candidates.append(latest.replace(microsecond=0))
    return (max(candidates) if candidates else None), set()


def _save_ftp_fetch_state(
    state_path: str,
    last_fetch_dt: datetime | None,
    seen_at_last_ts: set[str],
):
    try:
        if last_fetch_dt:
            dt_ist = (
                last_fetch_dt.replace(tzinfo=KOLKATA_TZ)
                if last_fetch_dt.tzinfo is None
                else last_fetch_dt.astimezone(KOLKATA_TZ)
            )
            ts_val = dt_ist.isoformat()
        else:
            ts_val = None
        payload = {
            "last_fetch_at": ts_val,
            "timezone": BOD_TIMEZONE_NAME,
            "seen_at_last_ts": sorted(seen_at_last_ts),
        }
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save FTP fetch state '{state_path}': {e}")


def _is_ftp_file_newer_than_last_fetch(
    filename: str,
    mtime_dt: datetime | None,
    last_fetch_dt: datetime | None,
    seen_at_last_ts: set[str],
) -> bool:
    """Return True if file was uploaded/modified after last_fetch_dt (Asia/Kolkata comparison)."""
    if last_fetch_dt is None or mtime_dt is None:
        return True
    file_ts = (
        mtime_dt.replace(tzinfo=KOLKATA_TZ)
        if mtime_dt.tzinfo is None
        else mtime_dt.astimezone(KOLKATA_TZ)
    ).replace(microsecond=0)
    cutoff_ts = (
        last_fetch_dt.replace(tzinfo=KOLKATA_TZ)
        if last_fetch_dt.tzinfo is None
        else last_fetch_dt.astimezone(KOLKATA_TZ)
    ).replace(microsecond=0)
    if file_ts > cutoff_ts:
        return True
    if file_ts == cutoff_ts and filename not in seen_at_last_ts:
        return True
    return False




def _is_pdf_empty(path: str | None) -> bool:
    """True when the PDF is missing or shows as 0 KB."""
    if not path or not os.path.exists(path):
        return True
    return os.path.getsize(path) < BOD_EMPTY_PDF_MIN_BYTES


def _open_zero_kb_hold(job: BodJob, now_iso: str) -> None:
    """Put a job on Hold with the default query because its PDF is 0 KB. Caller commits."""
    from sqlalchemy.orm.attributes import flag_modified
    history = list(job.hold_support_history) if job.hold_support_history else []
    history.append({
        "id": f"HS-{job.id or 'new'}-{len(history) + 1}",
        "type": "Hold",
        "status": "Open",
        "query_reason": BOD_EMPTY_PDF_QUERY,
        "created_by": "System",
        "created_at": now_iso,
        "stage_at_hold": job.current_stage_name,
    })
    job.hold_support_history = history
    job.status = "Hold"
    flag_modified(job, "hold_support_history")


def _replace_zero_kb_pdf(ftp, db, job: BodJob, pdf_name: str) -> bool:
    """
    Download the re-uploaded PDF over the 0 KB file, resolve the default hold and
    move the job from Add job to Job Analysis. Returns False if the new file is also empty.
    """
    from sqlalchemy.orm.attributes import flag_modified
    import fitz

    if not job.pdf_filepath:
        return False
    local_path = job.pdf_filepath
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    if ftp is not None:
        # FTP path: fetch the re-uploaded file. With ftp=None the caller has already saved it.
        ftp.download_file(pdf_name, local_path)
    if _is_pdf_empty(local_path):
        logger.warning(f"Re-uploaded PDF {pdf_name} is still 0 KB; job {job.id} stays on hold")
        return False

    page_count = None
    pdf_type = None
    try:
        doc = fitz.open(local_path)
        page_count = doc.page_count
        pdf_type = BOD_PDF_TYPE_IMAGE
        for i in range(min(BOD_PDF_SAMPLE_PAGES, doc.page_count)):
            if doc[i].get_text().strip():
                pdf_type = BOD_PDF_TYPE_TEXT
                break
        doc.close()
    except Exception as e:
        logger.error(f"Could not read re-uploaded PDF {pdf_name}: {e}")

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    job.pdf_filepath = local_path
    job.pdf_filename = pdf_name
    job.pdf_page_count = page_count
    job.pdf_type = pdf_type

    # Resolve the default hold(s)
    history = list(job.hold_support_history) if job.hold_support_history else []
    for record in history:
        if record.get("status") == "Open":
            record["status"] = "Resolved"
            record["resolution_notes"] = "PDF re-uploaded to FTP. Hold resolved automatically."
            record["resolved_by"] = "System"
            record["resolved_at"] = now_iso
    job.hold_support_history = history
    flag_modified(job, "hold_support_history")
    job.status = "Active"

    # Move Add job -> Job Analysis
    # Move to Job Analysis only when the job has its CSV row too
    if job.current_stage_name == "Add job" and _job_has_csv(db, job):
        settings = get_settings()
        stages_str = settings.BOD_CUSTOM_STAGES if settings.BOD_CUSTOM_STAGES else BOD_DEFAULT_STAGES_CSV
        stages = [s.strip() for s in stages_str.split(",")]
        analysis_idx = stages.index(BOD_DEFAULT_ANALYSIS_STAGE) if BOD_DEFAULT_ANALYSIS_STAGE in stages else 1
        stage_history = dict(job.stage_history) if job.stage_history else {}
        add_data = dict(stage_history.get("Add job", {}) or {})
        add_data["end_time"] = now_iso
        stage_history["Add job"] = add_data
        analysis_data = dict(stage_history.get(BOD_DEFAULT_ANALYSIS_STAGE, {}) or {})
        analysis_data["start_time"] = now_iso
        stage_history[BOD_DEFAULT_ANALYSIS_STAGE] = analysis_data
        job.stage_history = stage_history
        flag_modified(job, "stage_history")
        job.current_stage_index = analysis_idx
        job.current_stage_name = BOD_DEFAULT_ANALYSIS_STAGE
        job.due_date = calculate_bod_due_date(pdf_type, page_count, now)
        ensure_auto_queries(job, datetime.now(timezone.utc).isoformat())

    db.commit()
    db.refresh(job)
    logger.info(f"Job {job.id}: re-uploaded PDF {pdf_name} replaced the 0 KB file and moved to {BOD_DEFAULT_ANALYSIS_STAGE}")
    return True


def _job_has_csv(db, job: BodJob) -> bool:
    """True when a CSV row exists for this job (linked, or matching its ISBN/eISBN)."""
    ids = [v for v in (job.isbn, job.eisbn) if v]
    cond = BodCsvEntry.matched_job_id == job.id
    if ids:
        cond = cond | BodCsvEntry.isbn.in_(ids) | BodCsvEntry.eisbn.in_(ids)
    return db.query(BodCsvEntry.id).filter(cond).first() is not None


def _find_active_job_by_isbn(db, isbns: list):
    """An active (not deleted) BOD job with one of these ISBNs. ISBN is unique per active job."""
    wanted = [str(i).strip() for i in isbns if i]
    if not wanted:
        return None
    return db.query(BodJob).filter(
        BodJob.is_deleted == False,
        BodJob.isbn.in_(wanted),
    ).first()


def _find_zero_kb_job(db, pdf_name: str, isbns: list):
    """
    An active Add job whose PDF is 0 KB and whose ISBN matches.
    The 10/13-digit number in the file name is the ISBN (not the eISBN).
    """
    wanted = {str(i).strip() for i in isbns if i}
    if not wanted:
        return None
    candidates = db.query(BodJob).filter(BodJob.is_deleted == False).all()
    for job in candidates:
        if not _is_pdf_empty(job.pdf_filepath):
            continue
        if job.isbn and str(job.isbn).strip() in wanted:
            return job
    return None


def _sweep_auto_queries(db) -> int:
    """Give default queries to any job sitting in Job Analysis that is missing them (backfill + safety net)."""
    now_iso = datetime.now(timezone.utc).isoformat()
    changed = 0
    jobs = (
        db.query(BodJob)
        .filter(
            BodJob.is_deleted == False,
            BodJob.current_stage_name.in_([BOD_AUTO_QUERY_STAGE, BOD_PRODUCTION_STAGE]),
        )
        .all()
    )
    for job in jobs:
        if dedupe_auto_queries(job):
            changed += 1
        if migrate_sent_queries(job):
            changed += 1
        if ensure_auto_queries(job, now_iso):
            changed += 1
    if changed:
        db.commit()
    return changed


@celery_app.task(acks_late=True)
def watch_ftp_for_new_pdfs():
    logger.info("Starting FTP watch for Books on Demand PDFs...")
    settings = get_settings()

    # Ensure only one worker runs the FTP watch at a time
    ftp_lock = None
    try:
        import redis
        redis_url = getattr(settings, "REDIS_URL", None) or "redis://localhost:6379/0"
        redis_client = redis.Redis.from_url(redis_url)
        ftp_lock = redis_client.lock("bod:watch_ftp_for_new_pdfs:lock", timeout=300, blocking=False)
        if not ftp_lock.acquire(blocking=False):
            logger.info("Another worker is already running BOD FTP watch. Skipping.")
            return
    except Exception as lock_err:
        logger.warning(f"Could not acquire Redis lock for BOD FTP watch, proceeding without lock: {lock_err}")
        ftp_lock = None

    db = SessionLocal()
    try:
        swept = _sweep_auto_queries(db)
        if swept:
            logger.info(f"Added default BOD queries to {swept} job(s) in {BOD_AUTO_QUERY_STAGE}")
    except Exception:
        db.rollback()
        logger.exception("Failed sweeping default BOD queries")
    upload_dir = getattr(settings, "UPLOAD_FOLDER", None) or BOD_DEFAULT_UPLOAD_FOLDER
    bod_upload_dir = os.path.join(upload_dir, BOD_UPLOAD_SUBDIR)
    os.makedirs(bod_upload_dir, exist_ok=True)
    
    try:
        if not getattr(settings, "BOD_FTP_WATCH_ENABLED", True):
            logger.info("BOD FTP watch is disabled via BOD_FTP_WATCH_ENABLED. Skipping.")
            return

        if not settings.BOD_FTP_HOST:
            logger.error("BOD_FTP_HOST is not set. Skipping FTP watch.")
            return

        try:
            with BodFtpService(
                settings.BOD_FTP_HOST,
                settings.BOD_FTP_USERNAME,
                settings.BOD_FTP_PASSWORD,
                port=getattr(settings, "BOD_FTP_PORT", BOD_FTP_DEFAULT_PORT),
                timeout=getattr(settings, "BOD_FTP_TIMEOUT", BOD_FTP_DEFAULT_TIMEOUT),
                use_tls=getattr(settings, "BOD_FTP_USE_TLS", True),
                passive=getattr(settings, "BOD_FTP_PASSIVE", True),
                ssl_verify=getattr(settings, "BOD_FTP_SSL_VERIFY", True),
                ca_file=getattr(settings, "BOD_FTP_CA_FILE", None) or None
            ) as ftp:
                target_dir = settings.BOD_FTP_BASE_PATH if settings.BOD_FTP_BASE_PATH else BOD_FTP_DEFAULT_DIR
                raw_prod_base = getattr(settings, "BOD_FTP_PRODUCTION_PATH", None)
                prod_base = raw_prod_base.strip().strip('/') if isinstance(raw_prod_base, str) else ""
                try:
                    ftp.ftp.cwd(target_dir)
                except Exception as e:
                    logger.error(f"Failed to change directory to BOD on FTP {settings.BOD_FTP_HOST}: {str(e)}")
                    return

                subdir_fmt = (getattr(settings, "BOD_FTP_DAILY_SUBDIR_FORMAT", "frontlist_%Y_%m_%d") or "").strip()
                if subdir_fmt:
                    today_subdir = datetime.now(KOLKATA_TZ).strftime(subdir_fmt)
                    sub_path = f"{target_dir.rstrip('/')}/{today_subdir}" if target_dir != "/" else f"/{today_subdir}"
                    abs_sub_path = sub_path if sub_path.startswith("/") else f"/{sub_path}"
                    try:
                        ftp.ftp.cwd(abs_sub_path)
                        target_dir = abs_sub_path
                        logger.info(f"Switched to today's BOD FTP folder: {target_dir}")
                    except Exception as e:
                        logger.info(f"Today's BOD subfolder '{today_subdir}' not found in '{target_dir}' ({e}); checking base path.")
                    
                state_path = _ftp_state_path(bod_upload_dir)
                last_fetch_dt, seen_at_last_ts = _load_ftp_fetch_state(db, state_path)

                ftp_server_tz = getattr(settings, "BOD_FTP_TIMEZONE", BOD_FTP_DEFAULT_TIMEZONE) or BOD_FTP_DEFAULT_TIMEZONE
                all_ftp_mtimes = ftp.list_files_with_mtime(server_timezone=ftp_server_tz)
                all_ftp_files = list(all_ftp_mtimes.keys())
                pdfs = [
                    f for f in all_ftp_files
                    if f.lower().endswith(BOD_PDF_EXTENSIONS)
                    and _is_ftp_file_newer_than_last_fetch(f, all_ftp_mtimes.get(f), last_fetch_dt, seen_at_last_ts)
                ]
                csv_files = [
                    f for f in all_ftp_files
                    if f.lower().endswith(BOD_CSV_EXTENSIONS)
                    and _is_ftp_file_newer_than_last_fetch(f, all_ftp_mtimes.get(f), last_fetch_dt, seen_at_last_ts)
                ]
                cover_files = [
                    f for f in all_ftp_files
                    if _is_cover_image_file(f)
                ]
                processed_file_mtimes: list[tuple[str, datetime | None]] = []

                # Pre-download and cache CSV files from FTP, and store/persist all rows into DB
                csv_cache = {}
                fetched_csv_batches: list[tuple[str, list[dict]]] = []
                for csv_name in csv_files:
                    try:
                        # Option C: Store CSV locally in /uploads/bod/
                        local_csv_path = os.path.join(bod_upload_dir, csv_name)
                        ftp.download_file(csv_name, local_csv_path)
                        with open(local_csv_path, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                            csv_cache[csv_name] = content
                            # SCENARIO 1: Store new CSV entries without overwriting duplicates
                            parsed_items = _parse_and_store_csv_entries(db, content, csv_name)
                            fetched_csv_batches.append((csv_name, parsed_items))
                        logger.info(f"Saved CSV file locally at: {local_csv_path}")
                        processed_file_mtimes.append((csv_name, all_ftp_mtimes.get(csv_name)))

                        # Move CSV file on the FTP into configured BOD_FTP_PRODUCTION_PATH if set
                        if prod_base:
                            try:
                                ftp.ensure_dir(prod_base)
                                ftp.ftp.cwd("/")
                                remote_src = f"/{target_dir.strip('/')}/{csv_name}" if target_dir != "/" else f"/{csv_name}"
                                remote_dest = f"/{prod_base}/{csv_name}"
                                ftp.rename_or_move(remote_src, remote_dest, overwrite=True)
                                logger.info(f"Moved CSV on FTP from {remote_src} to {remote_dest}")
                            except Exception as mv_err:
                                logger.warning(f"Could not move CSV {csv_name} to /{prod_base} on FTP: {mv_err}")
                            finally:
                                try:
                                    ftp.ftp.cwd("/")
                                    ftp.ftp.cwd(target_dir)
                                except Exception:
                                    pass
                        else:
                            logger.info(f"BOD_FTP_PRODUCTION_PATH not configured in environment. Skipping FTP move for {csv_name}.")

                    except Exception as err:
                        logger.warning(f"Could not read CSV file {csv_name} from FTP: {err}")

                stages_str = settings.BOD_CUSTOM_STAGES if settings.BOD_CUSTOM_STAGES else BOD_DEFAULT_STAGES_CSV
                stages = [s.strip() for s in stages_str.split(",")]
                add_job_stage = stages[0] if len(stages) > 0 else BOD_DEFAULT_INITIAL_STAGE
                job_analysis_stage = stages[1] if len(stages) > 1 else BOD_DEFAULT_ANALYSIS_STAGE

                # 1. Advance pending 'Add job' items matching stored CSV entries to 'Job Analysis',
                # and backfill missing isbn/eisbn/metadata on active already-uploaded jobs.
                active_sync_jobs = db.query(BodJob).filter(
                    BodJob.is_deleted == False,
                    (
                        (BodJob.current_stage_name == add_job_stage)
                        | (BodJob.isbn == None)
                        | (BodJob.eisbn == None)
                        | (BodJob.title == None)
                        | (BodJob.author == None)
                        | (BodJob.publisher == None)
                        | (BodJob.bod_country == None)
                        | (BodJob.version == None)
                    ),
                ).all()

                now_utc = datetime.now(timezone.utc)
                now_iso = now_utc.isoformat()

                for existing_job in active_sync_jobs:
                    pdf_name = existing_job.pdf_filename
                    pdf_isbn = _extract_isbn_from_filename(pdf_name) or None
                    matched_isbn, csv_entry = _find_matching_isbn_for_pdf(db, pdf_name)
                    is_add_job = existing_job.current_stage_name == add_job_stage

                    if is_add_job and matched_isbn:
                        src_csv = csv_entry.source_csv_filename if csv_entry else BOD_DEFAULT_STORED_CSV_SOURCE
                        _sync_csv_metadata_to_job(
                            existing_job,
                            csv_entry,
                            pdf_isbn=pdf_isbn,
                            matched_isbn=matched_isbn,
                            override_language=True,
                        )
                        logger.info(
                            f"Matching stored CSV entry ({src_csv}) found for existing pending job {existing_job.id} ({pdf_name}). Moving to '{job_analysis_stage}' with ISBN {existing_job.isbn} / eISBN {existing_job.eisbn}."
                        )
                        existing_job.current_stage_name = job_analysis_stage
                        existing_job.current_stage_index = stages.index(job_analysis_stage) if job_analysis_stage in stages else 1
                        existing_job.due_date = calculate_bod_due_date(existing_job.pdf_type, existing_job.pdf_page_count, now_utc)
                        ensure_auto_queries(existing_job, now_iso)

                        history = dict(existing_job.stage_history) if existing_job.stage_history else {}
                        if add_job_stage in history:
                            history[add_job_stage]["end_time"] = now_iso
                        history[job_analysis_stage] = {
                            "start_time": now_iso,
                            "matched_csv": src_csv,
                            "matched_isbn": matched_isbn
                        }
                        existing_job.stage_history = history
                        from sqlalchemy.orm.attributes import flag_modified
                        flag_modified(existing_job, "stage_history")
                        db.commit()
                    elif _sync_csv_metadata_to_job(
                        existing_job,
                        csv_entry,
                        pdf_isbn=pdf_isbn,
                        matched_isbn=matched_isbn,
                        override_language=False,
                    ):
                        logger.info(
                            f"Synced ISBN/CSV metadata onto active job {existing_job.id} ({pdf_name}): isbn={existing_job.isbn}, eisbn={existing_job.eisbn}"
                        )
                        db.commit()

                # 2. Process all incoming PDFs currently on FTP
                for pdf_name in pdfs:
                    # Check if an active (non-deleted) job already exists
                    active_job = db.query(BodJob).filter(
                        BodJob.pdf_filename == pdf_name,
                        BodJob.is_deleted == False
                    ).first()

                    # SCENARIO 2: Extract ISBN from PDF filename and look up matching eISBN in stored CSV entries
                    pdf_isbn = _extract_isbn_from_filename(pdf_name) or None
                    matched_isbn, csv_entry = _find_matching_isbn_for_pdf(db, pdf_name)
                    job_isbn = (csv_entry.isbn if csv_entry and csv_entry.isbn else None) or pdf_isbn
                    job_eisbn = csv_entry.eisbn if (csv_entry and csv_entry.eisbn) else None

                    if active_job:
                        # A job on hold because its PDF was 0 KB: replace it once a non-empty PDF arrives
                        if _is_pdf_empty(active_job.pdf_filepath):
                            if _replace_zero_kb_pdf(ftp, db, active_job, pdf_name):
                                processed_file_mtimes.append((pdf_name, all_ftp_mtimes.get(pdf_name)))
                                continue
                        if _sync_csv_metadata_to_job(
                            active_job,
                            csv_entry,
                            pdf_isbn=pdf_isbn,
                            matched_isbn=matched_isbn,
                            override_language=False,
                        ):
                            db.commit()
                        processed_file_mtimes.append((pdf_name, all_ftp_mtimes.get(pdf_name)))
                        continue

                    # If no active job exists (or previous was soft-deleted), ingest as a new row
                    logger.info(f"Found new PDF for BOD folder: {pdf_name}")
                    # Folder is named by ISBN (CSV ISBN, else the ISBN in the file name); fall back to the file stem
                    project_name = (
                        (csv_entry.isbn if csv_entry and csv_entry.isbn else None)
                        or _extract_isbn_from_filename(pdf_name)
                        or pdf_name.rsplit('.', 1)[0]
                    )

                    project_dir = os.path.join(bod_upload_dir, BOD_PROJECT_ROOT_DIR, project_name)
                    os.makedirs(project_dir, exist_ok=True)
                    
                    local_path = os.path.join(project_dir, pdf_name)
                    ftp.download_file(pdf_name, local_path)

                    # A PDF that is 0 KB (less than 512 bytes, which the UI shows as 0 KB) is not usable.
                    # Such jobs stay in Add job and are not moved to Job Analysis.
                    pdf_is_empty = (not os.path.exists(local_path)) or os.path.getsize(local_path) < 512
                    if pdf_is_empty:
                        logger.warning(f"BOD PDF {pdf_name} is 0 KB; holding job in Add job")
                    else:
                        # A good PDF for a job already held as 0 KB (same ISBN, possibly a different file name):
                        # replace that job's PDF instead of creating a duplicate job.
                        zero_job = _find_zero_kb_job(db, pdf_name, [pdf_isbn, job_isbn])
                        if zero_job:
                            logger.info(f"Re-uploaded PDF {pdf_name} matches 0 KB job {zero_job.id}; replacing it")
                            zero_job.pdf_filename = pdf_name
                            zero_job.pdf_filepath = local_path
                            db.commit()
                            if _replace_zero_kb_pdf(ftp, db, zero_job, pdf_name):
                                processed_file_mtimes.append((pdf_name, all_ftp_mtimes.get(pdf_name)))
                                continue

                    # Look for matching image/cover file (.jpg/.jpeg only, by exact stem or 10/13-digit ISBN prefix)
                    cover_filename = None
                    cover_filepath = None
                    candidate_match = _find_matching_cover_in_ftp_files(
                        all_ftp_files, project_name, matched_isbn=job_isbn, pdf_filename=pdf_name
                    )
                    if candidate_match:
                        cover_filename = candidate_match
                        cover_filepath = os.path.join(project_dir, candidate_match)
                        try:
                            ftp.download_file(candidate_match, cover_filepath)
                            logger.info(f"Found and downloaded matching cover {candidate_match} for {pdf_name}")
                        except Exception as err:
                            logger.error(f"Failed to download matching cover {candidate_match}: {err}")
                            cover_filename = None
                            cover_filepath = None
                    
                    csv_lang = _normalize_bod_language(csv_entry.language) if csv_entry else ""
                    csv_lang = csv_lang or ""

                    page_count = None
                    pdf_type = None
                    pdf_language = csv_lang if csv_lang else BOD_EMPTY_LANGUAGE_SENTINEL
                    try:
                        import fitz
                        doc = fitz.open(local_path)
                        page_count = doc.page_count
                        
                        pdf_type = BOD_PDF_TYPE_IMAGE
                        text_content = ""
                        for i in range(min(BOD_PDF_SAMPLE_PAGES, doc.page_count)):
                            page = doc[i]
                            text = page.get_text().strip()
                            if text:
                                pdf_type = BOD_PDF_TYPE_TEXT
                                if csv_lang:
                                    break
                                text_content += text + " "
                        
                        # if not csv_lang and text_content:
                        #     try:
                        #         from langdetect import detect
                        #         code = detect(text_content)
                        #         from app.core.config import LANGUAGE_MAP
                        #         pdf_language = LANGUAGE_MAP.get(code, code.upper())
                        #     except Exception:
                        #         pass
                                
                        doc.close()
                    except Exception as e:
                        logger.error(f"Failed to extract page count and type for {pdf_name}: {e}")

                    # Determine stage:
                    # If matching ISBN is found in stored CSV, move directly to 'Job Analysis', and calculate due date from now_utc.
                    # If matching CSV/ISBN is not present, stay in 'Add job' with no due date set yet.
                    src_csv = csv_entry.source_csv_filename if csv_entry else BOD_DEFAULT_STORED_CSV_SOURCE
                    if matched_isbn and not pdf_is_empty:
                        initial_stage_name = job_analysis_stage
                        initial_stage_index = stages.index(job_analysis_stage) if job_analysis_stage in stages else 1
                        calculated_due_date = calculate_bod_due_date(pdf_type, page_count, now_utc)
                        initial_history = {
                            add_job_stage: {
                                "start_time": now_iso,
                                "end_time": now_iso
                            },
                            job_analysis_stage: {
                                "start_time": now_iso,
                                "matched_csv": src_csv,
                                "matched_isbn": matched_isbn
                            }
                        }
                    else:
                        initial_stage_name = add_job_stage
                        initial_stage_index = 0
                        calculated_due_date = None  # due date calculated only upon moving to Job Analysis
                        initial_history = {
                            add_job_stage: {
                                "start_time": now_iso
                            }
                        }
                
                    if pdf_is_empty:
                        initial_stage_name = add_job_stage
                        initial_stage_index = 0
                        calculated_due_date = None
                        initial_history = {
                            add_job_stage: {
                                "start_time": now_iso,
                                "remark": "PDF is 0 KB - held in Add job, not moved to Job Analysis",
                            }
                        }

                    # One active job per ISBN: never add a duplicate
                    existing_isbn_job = _find_active_job_by_isbn(db, [pdf_isbn, job_isbn])
                    if existing_isbn_job is not None:
                        logger.warning(
                            f"Skipped {pdf_name}: active job {existing_isbn_job.id} already has ISBN {existing_isbn_job.isbn}"
                        )
                        processed_file_mtimes.append((pdf_name, all_ftp_mtimes.get(pdf_name)))
                        continue

                    new_job = BodJob(
                        project_name=project_name,
                        pdf_filename=pdf_name,
                        pdf_filepath=local_path,
                        isbn=job_isbn,
                        eisbn=job_eisbn,
                        cover_filename=cover_filename,
                        cover_filepath=cover_filepath,
                        pdf_page_count=page_count,
                        pdf_type=pdf_type,
                        pdf_language=pdf_language,
                        current_stage_index=initial_stage_index,
                        current_stage_name=initial_stage_name,
                        stage_history=initial_history,
                        status=BOD_DEFAULT_JOB_STATUS,
                        created_at=now_utc,
                        due_date=calculated_due_date
                    )
                    _sync_csv_metadata_to_job(
                        new_job,
                        csv_entry,
                        pdf_isbn=pdf_isbn,
                        matched_isbn=matched_isbn,
                        override_language=False,
                    )
                    _apply_version_from_filename(new_job, pdf_name)
                    ensure_auto_queries(new_job, now_iso)
                    if pdf_is_empty:
                        _open_zero_kb_hold(new_job, now_iso)
                    db.add(new_job)
                    db.commit()
                    db.refresh(new_job)

                    if csv_entry and not csv_entry.matched_job_id:
                        csv_entry.matched_job_id = new_job.id
                        db.commit()
                    db.refresh(new_job)
                    
                    if settings.BOD_MANAGER_EMAIL:
                        send_bod_new_job_email(
                            settings.BOD_MANAGER_EMAIL,
                            new_job.project_name,
                            pdf_name,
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
                            pdf_zero_kb=bool(pdf_is_empty),
                        )

                    # Move the processed file(s) from input folder to dedicated project folder under BOD_FTP_PRODUCTION_PATH on FTP
                    # Only execute move if BOD_FTP_PRODUCTION_PATH is explicitly configured in env
                    if prod_base:
                        _move_ftp_file_to_project_prod(
                            ftp, target_dir, prod_base, now_utc, project_name,
                            [pdf_name, cover_filename] if cover_filename else [pdf_name],
                        )
                    else:
                        logger.info(f"BOD_FTP_PRODUCTION_PATH not configured in environment. Skipping FTP move for {pdf_name}.")

                    processed_file_mtimes.append((pdf_name, all_ftp_mtimes.get(pdf_name)))

                # 2.5. Attach standalone cover images (.jpg/.jpeg only) to existing active jobs missing a cover
                for cover_name in cover_files:
                    cover_stem = cover_name.rsplit('.', 1)[0]
                    cover_isbn = _extract_isbn_from_filename(cover_name)
                    matching_job = db.query(BodJob).filter(
                        BodJob.project_name.ilike(cover_stem),
                        BodJob.is_deleted == False,
                    ).first()
                    if not matching_job and cover_isbn:
                        matching_job = db.query(BodJob).filter(
                            (BodJob.isbn == cover_isbn) | (BodJob.eisbn == cover_isbn),
                            BodJob.is_deleted == False,
                        ).first()
                    if not matching_job and cover_isbn:
                        active_jobs = db.query(BodJob).filter(BodJob.is_deleted == False).all()
                        matching_job = next(
                            (j for j in active_jobs if _extract_isbn_from_filename(j.pdf_filename) == cover_isbn),
                            None,
                        )
                    if not matching_job:
                        continue

                    if (
                        matching_job.cover_filename
                        and matching_job.cover_filepath
                        and os.path.exists(matching_job.cover_filepath)
                    ):
                        continue

                    job_dir = os.path.dirname(matching_job.pdf_filepath) if matching_job.pdf_filepath else os.path.join(bod_upload_dir, BOD_PROJECT_ROOT_DIR, matching_job.project_name)
                    os.makedirs(job_dir, exist_ok=True)
                    local_cover_path = os.path.join(job_dir, cover_name)
                    try:
                        ftp.download_file(cover_name, local_cover_path)
                        matching_job.cover_filename = cover_name
                        matching_job.cover_filepath = local_cover_path
                        db.commit()
                        logger.info(f"Attached cover {cover_name} to existing BOD job {matching_job.id} ({matching_job.project_name})")
                        if prod_base:
                            _move_ftp_file_to_project_prod(
                                ftp, target_dir, prod_base, now_utc, matching_job.project_name, [cover_name]
                            )
                    except Exception as cov_err:
                        logger.error(f"Failed to download standalone cover {cover_name}: {cov_err}")

                # 3. For every CSV fetched during this poll, send an immediate acknowledgement email
                # listing ONLY that CSV's entries matched against received PDFs and covers.
                if fetched_csv_batches:
                    _send_fetched_csv_acknowledgements(db, settings, fetched_csv_batches)

                # 4. Persist latest fetched timestamp in Asia/Kolkata so future polls only fetch newer FTP uploads
                valid_mtimes = [(n, dt.astimezone(KOLKATA_TZ).replace(microsecond=0)) for n, dt in processed_file_mtimes if dt is not None]
                if valid_mtimes:
                    newest_ts = max(dt for _, dt in valid_mtimes)
                    if last_fetch_dt is None or newest_ts > last_fetch_dt:
                        new_seen = {n for n, dt in valid_mtimes if dt == newest_ts}
                        _save_ftp_fetch_state(state_path, newest_ts, new_seen)
                    elif newest_ts == last_fetch_dt:
                        merged_seen = seen_at_last_ts | {n for n, dt in valid_mtimes if dt == newest_ts}
                        _save_ftp_fetch_state(state_path, newest_ts, merged_seen)
                elif processed_file_mtimes or not os.path.isfile(state_path):
                    fallback_ts = datetime.now(KOLKATA_TZ).replace(microsecond=0)
                    _save_ftp_fetch_state(state_path, last_fetch_dt or fallback_ts, seen_at_last_ts)

        except Exception as e:
            logger.error(f"Error processing FTP for BOD: {str(e)}")
    finally:
        db.close()
        if ftp_lock is not None:
            try:
                ftp_lock.release()
            except Exception:
                pass


def _get_file_size_kb(file_path: str | None) -> str:
    if file_path and os.path.isfile(file_path):
        try:
            return f"{round(os.path.getsize(file_path) / 1024)}"
        except Exception:
            pass
    return "-"


def _resolve_matched_job_for_csv_entry(db, entry: BodCsvEntry) -> BodJob | None:
    """Resolve the active BodJob matching a stored CSV manifest entry."""
    matched_job = None
    if entry.matched_job_id:
        matched_job = db.query(BodJob).filter(
            BodJob.id == entry.matched_job_id,
            BodJob.is_deleted == False,
        ).first()
    if not matched_job and entry.isbn:
        matched_job = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            (BodJob.isbn == entry.isbn) | (BodJob.eisbn == entry.isbn),
        ).first()
    if not matched_job and entry.eisbn:
        matched_job = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            BodJob.eisbn == entry.eisbn,
        ).first()
    if not matched_job and entry.raw_filename:
        matched_job = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            BodJob.pdf_filename == entry.raw_filename,
        ).first()
    if not matched_job and entry.isbn:
        matched_job = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            BodJob.project_name == entry.isbn,
        ).first()
    return matched_job


def _build_csv_entry_summary_row(
    entry: BodCsvEntry,
    matched_job: BodJob | None,
    fallback_date: str,
    kolkata_tz,
) -> dict:
    """Build one receipt/acknowledgement table row for a CSV entry matched with its PDF job."""
    entry_created_local = entry.created_at.astimezone(kolkata_tz) if entry.created_at else None
    extra = entry.extra_data or {}

    if matched_job and matched_job.created_at:
        row_date_display = matched_job.created_at.astimezone(kolkata_tz).strftime(BOD_REPORT_DATE_FORMAT)
    elif entry_created_local:
        row_date_display = entry_created_local.strftime(BOD_REPORT_DATE_FORMAT)
    else:
        row_date_display = fallback_date

    eisbn_display = entry.eisbn or extra.get("ISBN-eBook") or extra.get("eISBN") or (matched_job.eisbn if matched_job else None) or "-"
    isbn_display = entry.isbn or extra.get("ISBN Print") or extra.get("ISBN") or extra.get("PISBN") or (matched_job.isbn if matched_job else None) or "-"
    title_display = entry.title or extra.get("Titel") or extra.get("Title") or (matched_job.title if matched_job and matched_job.title else None) or "-"
    pages_display = str(matched_job.pdf_page_count) if matched_job and matched_job.pdf_page_count else (str(extra.get("Pages")).strip() if extra.get("Pages") else "-")
    version_display = entry.version or extra.get("Version") or (matched_job.version if matched_job and matched_job.version else (matched_job.revision if matched_job and matched_job.revision else None)) or "-"
    lang_display = (
        to_bod_language_code(entry.language)
        or to_bod_language_code(matched_job.pdf_language if matched_job else None)
        or "-"
    )
    alt_text_display = extra.get("Alt Text Available?") or extra.get("Alt Text") or BOD_STATUS_NOT_RECEIVED

    if matched_job:
        has_cover = bool(matched_job.cover_filename and matched_job.cover_filepath and os.path.exists(matched_job.cover_filepath))
        book_display = BOD_BOOK_STATUS_RECEIVED
        cover_display = BOD_STATUS_RECEIVED if has_cover else BOD_STATUS_NOT_RECEIVED
        file_size_display = _get_file_size_kb(matched_job.pdf_filepath)
        remark_parts = []
        if _is_pdf_empty(matched_job.pdf_filepath):
            remark_parts.append(BOD_REMARK_PDF_ZERO_KB)
        if not has_cover:
            remark_parts.append(BOD_REMARK_COVER_MISSING)
        remarks = "; ".join(remark_parts)
    else:
        book_display = BOD_BOOK_STATUS_NOT_RECEIVED
        cover_display = BOD_STATUS_NOT_RECEIVED
        file_size_display = "-"
        remarks = BOD_REMARK_PDF_NOT_RECEIVED

    return {
        "rec_date": row_date_display,
        "date": row_date_display,
        "eisbn": eisbn_display,
        "isbn": isbn_display,
        "title": title_display,
        "pages": pages_display,
        "version": version_display,
        "file_size_kb": file_size_display,
        "language": lang_display,
        "book": book_display,
        "cover": cover_display,
        "alt_text": alt_text_display,
        "remarks": remarks,
    }


def _send_fetched_csv_acknowledgements(
    db,
    settings,
    fetched_csv_batches: list[tuple[str, list[dict]]],
):
    """Send an acknowledgement summary email for each CSV fetched in the current poll."""
    customer_email = getattr(settings, "BOD_CUSTOMER_EMAIL", None)
    if not customer_email:
        logger.warning("BOD_CUSTOMER_EMAIL is not configured. Skipping CSV fetch acknowledgement email.")
        return

    kolkata_tz = BOD_TIMEZONE
    display_date = datetime.now(kolkata_tz).strftime(BOD_REPORT_DATE_FORMAT)

    for csv_name, parsed_items in fetched_csv_batches:
        try:
            ack_rows = []
            lookup_ids = [
                item.get("entry_id") or item.get("existing_id")
                for item in parsed_items
                if (item.get("entry_id") or item.get("existing_id")) is not None
            ]
            entries_by_id = (
                {e.id: e for e in db.query(BodCsvEntry).filter(BodCsvEntry.id.in_(lookup_ids)).all()}
                if lookup_ids
                else {}
            )

            for item in parsed_items:
                if item.get("is_duplicate"):
                    existing_entry = entries_by_id.get(item.get("existing_id"))
                    transient_entry = BodCsvEntry(
                        isbn=item.get("isbn"),
                        eisbn=item.get("eisbn"),
                        raw_filename=item.get("raw_filename"),
                        source_csv_filename=csv_name,
                        extra_data=item.get("extra_data"),
                        **{f: item.get(f) for f in BOD_CSV_STRING_FIELDS},
                    )
                    matched_job = _resolve_matched_job_for_csv_entry(
                        db, existing_entry or transient_entry
                    )
                    row = _build_csv_entry_summary_row(transient_entry, matched_job, display_date, kolkata_tz)
                    dup_src = item.get("duplicate_source") or (
                        existing_entry.source_csv_filename if existing_entry else None
                    ) or csv_name
                    if existing_entry and existing_entry.created_at:
                        dup_dt = (
                            existing_entry.created_at.astimezone(kolkata_tz)
                            if existing_entry.created_at.tzinfo
                            else existing_entry.created_at
                        )
                        dup_date = dup_dt.strftime(BOD_REPORT_DATE_FORMAT)
                    else:
                        dup_date = display_date
                    row["remarks"] = f"Duplicate ({dup_src}, {dup_date})"
                    ack_rows.append(row)
                else:
                    entry = entries_by_id.get(item.get("entry_id"))
                    if not entry:
                        continue
                    matched_job = _resolve_matched_job_for_csv_entry(db, entry)
                    if matched_job:
                        _sync_csv_metadata_to_job(
                            matched_job,
                            entry,
                            pdf_isbn=_extract_isbn_from_filename(matched_job.pdf_filename) or None,
                            matched_isbn=(entry.eisbn or entry.isbn),
                        )
                    ack_rows.append(_build_csv_entry_summary_row(entry, matched_job, display_date, kolkata_tz))
            db.commit()

            logger.info(
                f"Sending BOD CSV fetch acknowledgement for '{csv_name}' to {customer_email} ({len(ack_rows)} rows)..."
            )
            send_bod_csv_fetch_acknowledgement_email(
                manager_email=customer_email,
                csv_filename=csv_name,
                report_date_str=display_date,
                summary_rows=ack_rows,
            )
        except Exception as mail_err:
            logger.error(f"Failed to send BOD CSV fetch acknowledgement for '{csv_name}': {mail_err}")


@celery_app.task(acks_late=True)
def send_bod_daily_receipt_summary(target_date_str: str | None = None):
    """
    Daily task scheduled at 6:30 PM (or manually triggered) to send
    BOD Job Receipt Summary to BOD_MANAGER_EMAIL.
    
    Includes:
    1. CSV entries received today (matched with arriving PDFs/covers).
    2. Any PDFs received directly today that were not listed in the CSV.
    
    Remarks:
    - 'PDF Not Received' (ISBN in CSV, but PDF has not arrived on FTP)
    - 'Cover Image Missing' (PDF arrived, but cover image was not found)
    - '' (Both PDF and cover image arrived)
    - 'PDF Not Listed in CSV' (PDF received on FTP, but not in today's CSV)
    """
    logger.info("Generating BOD daily receipt summary...")
    db = SessionLocal()
    settings = get_settings()

    manager_email = getattr(settings, "BOD_MANAGER_EMAIL", None)
    if not manager_email:
        logger.warning("BOD_MANAGER_EMAIL is not configured. Skipping daily summary email.")
        db.close()
        return

    try:
        now_utc = datetime.now(timezone.utc)
        kolkata_tz = BOD_TIMEZONE
        now_local = datetime.now(kolkata_tz)

        if target_date_str:
            try:
                ref_date = datetime.strptime(target_date_str, BOD_INPUT_DATE_FORMAT).date()
            except Exception:
                ref_date = now_local.date()
        else:
            ref_date = now_local.date()
            # If scheduled automatically (no target_date_str provided) and today is Sunday, skip
            if ref_date.weekday() == BOD_DAILY_SUMMARY_SKIP_WEEKDAY:
                logger.info(f"Today is {ref_date.strftime('%A')}. Skipping BOD daily receipt summary.")
                return {"status": "skipped", "reason": "sunday", "date": ref_date.isoformat()}
            
            # Guard against Celery Beat catch-up triggers:
            # If triggered without explicit date, ensure current local time is within configured schedule window
            summary_time_str = getattr(settings, "BOD_DAILY_SUMMARY_TIME", None)
            if summary_time_str and str(summary_time_str).strip():
                try:
                    s_hour, s_minute = [int(p) for p in str(summary_time_str).strip().split(":", 1)]
                    scheduled_minutes = s_hour * 60 + s_minute
                    current_minutes = now_local.hour * 60 + now_local.minute
                    diff = abs(current_minutes - scheduled_minutes)
                    if diff > BOD_DAILY_SUMMARY_WINDOW_MINUTES:
                        logger.warning(
                            f"Skipping catch-up/stale execution: current time {now_local.strftime('%H:%M')} "
                            f"is not near scheduled BOD_DAILY_SUMMARY_TIME {summary_time_str}."
                        )
                        return {
                            "status": "skipped",
                            "reason": "outside_scheduled_window",
                            "current_time": now_local.strftime("%H:%M"),
                            "scheduled_time": summary_time_str
                        }
                except Exception as ex:
                    logger.warning(f"Could not parse BOD_DAILY_SUMMARY_TIME for window check: {ex}")

        display_date = ref_date.strftime(BOD_REPORT_DATE_FORMAT)

        # Start and end of today in local time, converted to UTC
        start_of_day_local = datetime(ref_date.year, ref_date.month, ref_date.day, 0, 0, 0, tzinfo=kolkata_tz)
        end_of_day_local = datetime(ref_date.year, ref_date.month, ref_date.day, 23, 59, 59, tzinfo=kolkata_tz)
        start_utc = start_of_day_local.astimezone(timezone.utc)
        end_utc = end_of_day_local.astimezone(timezone.utc)

        # 1. Fetch CSV entries to report:
        # - Any CSV entry received on target date
        # - OR any older CSV entry that is STILL pending (matched_job_id is None / PDF Not Received)
        # - OR any older CSV entry whose matching PDF arrived today!
        all_csv_entries = db.query(BodCsvEntry).order_by(BodCsvEntry.id.asc()).all()

        # 2. Fetch BodJobs ingested today
        jobs_today = db.query(BodJob).filter(
            BodJob.is_deleted == False,
            BodJob.created_at >= start_utc,
            BodJob.created_at <= end_utc
        ).order_by(BodJob.id.asc()).all()
        jobs_today_ids = {j.id for j in jobs_today}

        summary_rows = []
        matched_job_ids = set()

        # Filter relevant CSV entries according to Option 1:
        # - Entry was received today
        # - OR Entry was received earlier, but is STILL pending (PDF Not Received)
        # - OR Entry was received earlier, but its file arrived today!
        for entry in all_csv_entries:
            is_entry_today = bool(entry.created_at and start_utc <= entry.created_at <= end_utc)
            matched_job = _resolve_matched_job_for_csv_entry(db, entry)
            is_job_today = bool(matched_job and matched_job.id in jobs_today_ids)

            # Inclusion criteria for Option 1:
            # 1) Entry arrived today
            # 2) Older entry whose file arrived today
            # 3) Older entry that still has no file arrived
            if not (is_entry_today or is_job_today or matched_job is None):
                # Older entry whose file already arrived on a previous day -> skip
                continue

            if matched_job:
                matched_job_ids.add(matched_job.id)

            summary_rows.append(_build_csv_entry_summary_row(entry, matched_job, display_date, kolkata_tz))

        # Process any standalone PDFs received today that were NOT in any CSV entry
        for job in jobs_today:
            if job.id in matched_job_ids:
                continue

            has_cover = bool(job.cover_filename and job.cover_filepath and os.path.exists(job.cover_filepath))
            cover_display = BOD_STATUS_RECEIVED if has_cover else BOD_STATUS_NOT_RECEIVED
            file_size_display = _get_file_size_kb(job.pdf_filepath)
            job_date_str = job.created_at.astimezone(kolkata_tz).strftime(BOD_REPORT_DATE_FORMAT) if job.created_at else display_date

            summary_rows.append({
                "rec_date": job_date_str,
                "date": job_date_str,
                "eisbn": job.eisbn or "-",
                "isbn": job.isbn or job.project_name or "-",
                "title": job.title or "-",
                "pages": str(job.pdf_page_count) if job.pdf_page_count else "-",
                "version": job.version or job.revision or "-",
                "file_size_kb": file_size_display,
                "language": (
                    to_bod_language_code(job.pdf_language)
                    if job.pdf_language and job.pdf_language != BOD_EMPTY_LANGUAGE_SENTINEL
                    else "-"
                ),
                "book": BOD_BOOK_STATUS_RECEIVED,
                "cover": cover_display,
                "alt_text": BOD_STATUS_NOT_RECEIVED,
                "remarks": "; ".join(
                    [BOD_REMARK_PDF_NOT_IN_CSV]
                    + ([BOD_REMARK_PDF_ZERO_KB] if _is_pdf_empty(job.pdf_filepath) else [])
                ),
            })

        logger.info(f"Sending BOD daily receipt summary to {manager_email} with {len(summary_rows)} rows...")
        send_bod_daily_receipt_summary_email(
            manager_email=manager_email,
            report_date_str=display_date,
            summary_rows=summary_rows
        )
        logger.info("BOD daily receipt summary email sent successfully!")
        return {"status": "sent", "rows_count": len(summary_rows), "date": display_date}

    except Exception as e:
        logger.error(f"Failed to generate and send BOD daily receipt summary email: {e}")
        raise
    finally:
        db.close()

