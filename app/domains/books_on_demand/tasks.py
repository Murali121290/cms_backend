import json
import logging
import os
import re
import csv
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import func

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")
from app.core.celery_app import celery_app
from app.database import SessionLocal
from app.domains.books_on_demand.models import BodJob, BodCsvEntry
from app.domains.books_on_demand.services.ftp_service import BodFtpService
from app.domains.books_on_demand.utils import calculate_bod_due_date
from app.domains.notifications.email_service import (
    send_bod_new_job_email,
    send_bod_daily_receipt_summary_email,
    send_bod_csv_fetch_acknowledgement_email,
)
from app.core.config import get_settings

logger = logging.getLogger("app.worker.bod")

_COVER_EXTENSIONS = (".jpg", ".jpeg")


def _is_cover_image_file(filename: str | None) -> bool:
    return bool(filename and filename.strip().lower().endswith(_COVER_EXTENSIONS))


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
    for ext in _COVER_EXTENSIONS:
        hit = by_lower.get(f"{pdf_project_name}{ext}".lower())
        if hit:
            return hit

    isbn = (matched_isbn or "").strip()
    if len(isbn) not in (10, 13) or not isbn.isdigit():
        isbn = _extract_isbn_from_filename(pdf_filename or pdf_project_name)
    if not isbn:
        return None

    preferred_stems: list[str] = []
    if pdf_project_name.lower().endswith("_b"):
        preferred_stems.append(f"{pdf_project_name[:-2]}_C")
    preferred_stems.extend([f"{isbn}_C", isbn])

    for stem in preferred_stems:
        for ext in _COVER_EXTENSIONS:
            hit = by_lower.get(f"{stem}{ext}".lower())
            if hit:
                return hit

    for ext in _COVER_EXTENSIONS:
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
    """Detect delimiter (comma, tab, semicolon) ignoring characters inside quoted fields."""
    best_delim = ","
    best_count = 1
    for cand in (",", "\t", ";"):
        try:
            cols = len(next(csv.reader([first_line], delimiter=cand), []))
            if cols > best_count:
                best_count = cols
                best_delim = cand
        except Exception:
            continue
    return best_delim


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
            isbn_col = None
            eisbn_col = None
            filename_col = None
            pages_col = None
            pdf_type_col = None
            lang_col = None

            for col in reader.fieldnames:
                if not col:
                    continue
                cl = col.strip()
                if re.search(r'\be-?isbn\b', cl, re.IGNORECASE):
                    eisbn_col = col
                elif re.search(r'\b(?:p-?isbn|print\s*isbn|isbn)\b', cl, re.IGNORECASE):
                    isbn_col = col
                elif re.search(r'\b(?:file\s*name|filename|file)\b', cl, re.IGNORECASE):
                    filename_col = col
                elif re.search(r'\b(?:pages?|page\s*count)\b', cl, re.IGNORECASE):
                    pages_col = col
                elif re.search(r'\b(?:pdf\s*type|type)\b', cl, re.IGNORECASE):
                    pdf_type_col = col
                elif re.search(r'\b(?:lang|language)\b', cl, re.IGNORECASE):
                    lang_col = col

            for row in reader:
                raw_isbn = str(row.get(isbn_col, "") or "").strip() if isbn_col else ""
                raw_eisbn = str(row.get(eisbn_col, "") or "").strip() if eisbn_col else ""
                raw_fn = str(row.get(filename_col, "") or "").strip() if filename_col else ""

                # PDF filename prefix (before '_') is the 10- or 13-digit print ISBN
                fn_digits = _extract_isbn_from_filename(raw_fn) if raw_fn else ""

                isbn_digits = _extract_valid_isbn_digits(raw_isbn)
                if not isbn_digits and ("e+" in raw_isbn.lower() or not raw_isbn) and len(fn_digits) in (10, 13):
                    isbn_digits = fn_digits

                eisbn_digits = _extract_valid_isbn_digits(raw_eisbn)

                # Do NOT treat random numbers like "3" from "Demo_Book_3.pdf" as an ISBN!
                if not isbn_digits and not eisbn_digits and not raw_fn:
                    continue

                # Parse optional columns
                pages_val = None
                if pages_col and row.get(pages_col):
                    p_digits = "".join(ch for ch in str(row.get(pages_col)) if ch.isdigit())
                    if p_digits:
                        pages_val = int(p_digits)

                ptype_val = str(row.get(pdf_type_col, "") or "").strip() if pdf_type_col else None
                lang_val = str(row.get(lang_col, "") or "").strip() if lang_col else None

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
                        "pages": pages_val,
                        "pdf_type": ptype_val or None,
                        "language": lang_val or None,
                        "extra_data": {
                            (k.strip() if isinstance(k, str) else k): (v.strip() if isinstance(v, str) else v)
                            for k, v in row.items()
                            if k is not None
                        },
                    })
                else:
                    clean_extra = {
                        (k.strip() if isinstance(k, str) else k): (v.strip() if isinstance(v, str) else v)
                        for k, v in row.items()
                        if k is not None
                    }
                    entry = BodCsvEntry(
                        isbn=isbn_digits or None,
                        eisbn=eisbn_digits or None,
                        raw_filename=raw_fn or None,
                        source_csv_filename=source_csv_filename,
                        pages=pages_val,
                        pdf_type=ptype_val or None,
                        language=lang_val or None,
                        extra_data=clean_extra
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


def _sync_csv_metadata_to_job(
    job: BodJob,
    csv_entry: BodCsvEntry | None,
    pdf_isbn: str | None = None,
    matched_isbn: str | None = None,
    override_language: bool = False,
) -> bool:
    """Populate missing isbn/eisbn and CSV metadata onto an existing BodJob."""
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
        if not csv_entry.matched_job_id:
            csv_entry.matched_job_id = job.id
            changed = True
        if csv_entry.pages and not job.pdf_page_count:
            job.pdf_page_count = csv_entry.pages
            changed = True
        if csv_entry.pdf_type and not job.pdf_type:
            job.pdf_type = csv_entry.pdf_type
            changed = True
        csv_lang = (csv_entry.language or "").strip()
        if csv_lang and csv_lang.lower() != "none":
            if override_language or not job.pdf_language or job.pdf_language == "None":
                if job.pdf_language != csv_lang:
                    job.pdf_language = csv_lang
                    changed = True

    return changed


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
    return os.path.join(bod_upload_dir, ".ftp_last_fetch.json")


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
            "timezone": "Asia/Kolkata",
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


@celery_app.task(acks_late=True)
def watch_ftp_for_new_pdfs():
    logger.info("Starting FTP watch for Books on Demand PDFs...")
    db = SessionLocal()
    settings = get_settings()
    upload_dir = getattr(settings, "UPLOAD_FOLDER", "/opt/cms_runtime/data/uploads")
    bod_upload_dir = os.path.join(upload_dir, "bod")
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
                port=getattr(settings, "BOD_FTP_PORT", 21),
                timeout=getattr(settings, "BOD_FTP_TIMEOUT", 15),
                use_tls=getattr(settings, "BOD_FTP_USE_TLS", True),
                passive=getattr(settings, "BOD_FTP_PASSIVE", True),
                ssl_verify=getattr(settings, "BOD_FTP_SSL_VERIFY", True),
                ca_file=getattr(settings, "BOD_FTP_CA_FILE", None) or None
            ) as ftp:
                target_dir = settings.BOD_FTP_BASE_PATH if settings.BOD_FTP_BASE_PATH else "BOD"
                raw_prod_base = getattr(settings, "BOD_FTP_PRODUCTION_PATH", None)
                prod_base = raw_prod_base.strip().strip('/') if isinstance(raw_prod_base, str) else ""
                try:
                    ftp.ftp.cwd(target_dir)
                except Exception as e:
                    logger.error(f"Failed to change directory to BOD on FTP {settings.BOD_FTP_HOST}: {str(e)}")
                    return
                    
                state_path = _ftp_state_path(bod_upload_dir)
                last_fetch_dt, seen_at_last_ts = _load_ftp_fetch_state(db, state_path)

                ftp_server_tz = getattr(settings, "BOD_FTP_TIMEZONE", "UTC") or "UTC"
                all_ftp_mtimes = ftp.list_files_with_mtime(server_timezone=ftp_server_tz)
                all_ftp_files = list(all_ftp_mtimes.keys())
                pdfs = [
                    f for f in all_ftp_files
                    if f.lower().endswith('.pdf')
                    and _is_ftp_file_newer_than_last_fetch(f, all_ftp_mtimes.get(f), last_fetch_dt, seen_at_last_ts)
                ]
                csv_files = [
                    f for f in all_ftp_files
                    if f.lower().endswith('.csv')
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

                stages_str = settings.BOD_CUSTOM_STAGES if settings.BOD_CUSTOM_STAGES else "Add job,Job Analysis,Production,QC,Ready to Dispatch,Archive"
                stages = [s.strip() for s in stages_str.split(",")]
                add_job_stage = stages[0] if len(stages) > 0 else "Add job"
                job_analysis_stage = stages[1] if len(stages) > 1 else "Job Analysis"

                # 1. Advance pending 'Add job' items matching stored CSV entries to 'Job Analysis',
                # and backfill missing isbn/eisbn/metadata on active already-uploaded jobs.
                active_sync_jobs = db.query(BodJob).filter(
                    BodJob.is_deleted == False,
                    (BodJob.current_stage_name == add_job_stage) | (BodJob.isbn == None) | (BodJob.eisbn == None),
                ).all()

                now_utc = datetime.now(timezone.utc)
                now_iso = now_utc.isoformat()

                for existing_job in active_sync_jobs:
                    pdf_name = existing_job.pdf_filename
                    pdf_isbn = _extract_isbn_from_filename(pdf_name) or None
                    matched_isbn, csv_entry = _find_matching_isbn_for_pdf(db, pdf_name)
                    is_add_job = existing_job.current_stage_name == add_job_stage

                    if is_add_job and matched_isbn:
                        src_csv = csv_entry.source_csv_filename if csv_entry else "stored_csv"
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
                    project_name = pdf_name.rsplit('.', 1)[0]
                    
                    project_dir = os.path.join(bod_upload_dir, "BOD", project_name)
                    os.makedirs(project_dir, exist_ok=True)
                    
                    local_path = os.path.join(project_dir, pdf_name)
                    ftp.download_file(pdf_name, local_path)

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
                    
                    csv_lang = (csv_entry.language or "").strip() if csv_entry else ""
                    if csv_lang.lower() == "none":
                        csv_lang = ""

                    page_count = None
                    pdf_type = None
                    pdf_language = csv_lang if csv_lang else "None"
                    try:
                        import fitz
                        doc = fitz.open(local_path)
                        page_count = doc.page_count
                        
                        pdf_type = "Image PDF"
                        text_content = ""
                        for i in range(min(5, doc.page_count)):
                            page = doc[i]
                            text = page.get_text().strip()
                            if text:
                                pdf_type = "Text PDF"
                                if csv_lang:
                                    break
                                text_content += text + " "
                        
                        if not csv_lang and text_content:
                            try:
                                from langdetect import detect
                                code = detect(text_content)
                                from app.core.config import LANGUAGE_MAP
                                pdf_language = LANGUAGE_MAP.get(code, code.upper())
                            except Exception:
                                pass
                                
                        doc.close()
                    except Exception as e:
                        logger.error(f"Failed to extract page count and type for {pdf_name}: {e}")

                    if csv_entry:
                        if not page_count and csv_entry.pages:
                            page_count = csv_entry.pages
                        if not pdf_type and csv_entry.pdf_type:
                            pdf_type = csv_entry.pdf_type
                    
                    # Determine stage:
                    # If matching ISBN is found in stored CSV, move directly to 'Job Analysis', and calculate due date from now_utc.
                    # If matching CSV/ISBN is not present, stay in 'Add job' with no due date set yet.
                    src_csv = csv_entry.source_csv_filename if csv_entry else "stored_csv"
                    if matched_isbn:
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
                        status="Active",
                        created_at=now_utc,
                        due_date=calculated_due_date
                    )
                    db.add(new_job)
                    db.commit()
                    db.refresh(new_job)

                    if csv_entry:
                        csv_entry.matched_job_id = new_job.id
                        db.commit()
                    db.commit()
                    db.refresh(new_job)
                    
                    if settings.BOD_MANAGER_EMAIL:
                        send_bod_new_job_email(
                            settings.BOD_MANAGER_EMAIL,
                            new_job.project_name,
                            pdf_name,
                            cover_filename=cover_filename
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

                    job_dir = os.path.dirname(matching_job.pdf_filepath) if matching_job.pdf_filepath else os.path.join(bod_upload_dir, "BOD", matching_job.project_name)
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
        row_date_display = matched_job.created_at.astimezone(kolkata_tz).strftime("%m/%d/%Y")
    elif entry_created_local:
        row_date_display = entry_created_local.strftime("%m/%d/%Y")
    else:
        row_date_display = fallback_date

    isbn_display = entry.isbn or extra.get("ISBN") or extra.get("PISBN") or "-"
    pages_display = str(entry.pages) if entry.pages else (str(matched_job.pdf_page_count) if matched_job and matched_job.pdf_page_count else "-")
    type_display = entry.pdf_type or (matched_job.pdf_type if matched_job else "-") or "-"
    lang_display = entry.language or (matched_job.pdf_language if matched_job and matched_job.pdf_language != "None" else "-") or "-"
    alt_text_display = extra.get("Alt Text Available?") or extra.get("Alt Text") or "Not Received"

    if matched_job:
        has_cover = bool(matched_job.cover_filename and matched_job.cover_filepath and os.path.exists(matched_job.cover_filepath))
        cover_display = "Received" if has_cover else "Not Received"
        file_size_display = _get_file_size_kb(matched_job.pdf_filepath)
        remarks = "" if has_cover else "Cover Image Missing"
    else:
        cover_display = "Not Received"
        file_size_display = "-"
        remarks = "PDF Not Received"

    return {
        "date": row_date_display,
        "isbn": isbn_display,
        "title": "-",
        "pages": pages_display,
        "input_type": type_display,
        "cover": cover_display,
        "language": lang_display,
        "file_size_kb": file_size_display,
        "alt_text": alt_text_display,
        "remarks": remarks,
    }


def _send_fetched_csv_acknowledgements(
    db,
    settings,
    fetched_csv_batches: list[tuple[str, list[dict]]],
):
    """Send an acknowledgement summary email for each CSV fetched in the current poll."""
    manager_email = getattr(settings, "BOD_MANAGER_EMAIL", None)
    if not manager_email:
        logger.warning("BOD_MANAGER_EMAIL is not configured. Skipping CSV fetch acknowledgement email.")
        return

    from zoneinfo import ZoneInfo
    kolkata_tz = ZoneInfo("Asia/Kolkata")
    display_date = datetime.now(kolkata_tz).strftime("%m/%d/%Y")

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
                        pages=item.get("pages"),
                        pdf_type=item.get("pdf_type"),
                        language=item.get("language"),
                        extra_data=item.get("extra_data"),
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
                        dup_date = dup_dt.strftime("%m/%d/%Y")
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
                f"Sending BOD CSV fetch acknowledgement for '{csv_name}' to {manager_email} ({len(ack_rows)} rows)..."
            )
            send_bod_csv_fetch_acknowledgement_email(
                manager_email=manager_email,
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
        # Determine target date window (in Asia/Kolkata timezone: UTC+5:30)
        from zoneinfo import ZoneInfo
        kolkata_tz = ZoneInfo("Asia/Kolkata")
        now_local = datetime.now(kolkata_tz)

        if target_date_str:
            try:
                ref_date = datetime.strptime(target_date_str, "%Y-%m-%d").date()
            except Exception:
                ref_date = now_local.date()
        else:
            ref_date = now_local.date()
            # If scheduled automatically (no target_date_str provided) and today is Sunday, skip
            if ref_date.weekday() == 6:  # 6 = Sunday
                logger.info(f"Today is {ref_date.strftime('%A')}. Skipping BOD daily receipt summary.")
                return {"status": "skipped", "reason": "sunday", "date": ref_date.isoformat()}
            
            # Guard against Celery Beat catch-up triggers:
            # If triggered without explicit date, ensure current local time is within 30 minutes of configured schedule time
            summary_time_str = getattr(settings, "BOD_DAILY_SUMMARY_TIME", None)
            if summary_time_str and str(summary_time_str).strip():
                try:
                    s_hour, s_minute = [int(p) for p in str(summary_time_str).strip().split(":", 1)]
                    # Allow execution within a 30-minute window of the scheduled time
                    scheduled_minutes = s_hour * 60 + s_minute
                    current_minutes = now_local.hour * 60 + now_local.minute
                    diff = abs(current_minutes - scheduled_minutes)
                    if diff > 30:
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

        display_date = ref_date.strftime("%m/%d/%Y")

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
            cover_display = "Received" if has_cover else "Not Received"
            file_size_display = _get_file_size_kb(job.pdf_filepath)
            job_date_str = job.created_at.astimezone(kolkata_tz).strftime("%m/%d/%Y") if job.created_at else display_date

            summary_rows.append({
                "date": job_date_str,
                "isbn": job.eisbn or job.project_name or "-",
                "title": "-",
                "pages": str(job.pdf_page_count) if job.pdf_page_count else "-",
                "input_type": job.pdf_type or "-",
                "cover": cover_display,
                "language": job.pdf_language if job.pdf_language and job.pdf_language != "None" else "-",
                "file_size_kb": file_size_display,
                "alt_text": "Not Received",
                "remarks": "PDF Not Listed in CSV"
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

