"""Intake and Manuscript Analysis helpers for MA-first projects & batches."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from fastapi import UploadFile
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app import models
from app.domains.projects.models import Project
from app.domains.workflow import custody, stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster
from app.services import file_naming, file_service
from app.utils.timezone import now_ist_naive


def parse_ma_due(ma_due_str: Optional[str], sla_days: int = 2) -> datetime:
    if ma_due_str and ma_due_str.strip():
        cleaned = ma_due_str.strip().replace("Z", "+00:00")
        if len(cleaned) == 10 and "T" not in cleaned:
            # A date only ("2026-12-18") = the end of that working day, local time — not midnight UTC
            # (05:30 IST), which is already past on the due day and breaks planned_end >= planned_start.
            try:
                from app.services import tat_replan
                return tat_replan.at_local(date.fromisoformat(cleaned))
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            try:
                d = date.fromisoformat(ma_due_str.strip())
                return datetime.combine(d, time.min, tzinfo=timezone.utc)
            except ValueError:
                pass
    # No date given: the MA TAT in working days (start day = day 1, same calendar as the Planning page)
    from app.domains.workflow import stage_service
    from app.services import tat_replan
    days = max(1, int(sla_days or 2))
    due_day = tat_replan.due_after(stage_service.today_local(), days, tat_replan.load_calendar())
    return tat_replan.at_local(due_day)


# The MA team's due date is fixed: always 2 working days from today (no due-date input; the MA TAT rule
# and any date sent by an older page are not used).
MA_DUE_WORKING_DAYS = 2


def fixed_ma_due() -> datetime:
    """End of the 2nd working day from today (today = day 1), local time, same calendar as Planning."""
    return parse_ma_due(None, sla_days=MA_DUE_WORKING_DAYS)


def fixed_ma_due_iso() -> str:
    return fixed_ma_due().date().isoformat()


def get_ma_stage(db: Session) -> Optional[StageMaster]:
    return (
        db.query(StageMaster)
        .filter(StageMaster.stage_name == "Manuscript Analysis", StageMaster.active_status == True)  # noqa: E712
        .first()
    )


def _category_disk_folder(file_type: str) -> str:
    if file_type in {"Manuscript", "Sample"}:  # a sample's files are its manuscript
        return "Manuscript"
    if file_type == "Art":
        return "Art"
    if file_type == "Design":
        return "Design"
    if file_type == "Cover":
        return "Cover"
    return "Misc"


def _ensure_chapter_folder_path(
    db: Session,
    *,
    project_id: int,
    chapter_id: int,
    category: str,
    rel_dir: str,
    batch_folder: Optional[str] = None,
) -> Optional[int]:
    """Create nested ChapterFolder records for `[batch_folder/]rel_dir` and return the deepest folder_id."""
    segs = [s.strip() for s in (rel_dir or "").replace("\\", "/").split("/") if s.strip() and s.strip() not in (".", "..")]
    # Avoid duplicating top-level category folder name inside itself (e.g. Manuscript/Ch1 -> Ch1)
    if segs and segs[0].lower() == category.lower():
        segs = segs[1:]
    if batch_folder:
        if not segs or segs[0].lower() != batch_folder.lower():
            segs = [batch_folder, *segs]
    parent_id: Optional[int] = None
    for seg in segs:
        q = db.query(models.ChapterFolder).filter(
            models.ChapterFolder.chapter_id == chapter_id,
            models.ChapterFolder.category == category,
            models.ChapterFolder.name == seg,
        )
        q = q.filter(models.ChapterFolder.parent_id.is_(None)) if parent_id is None else q.filter(
            models.ChapterFolder.parent_id == parent_id
        )
        folder = q.first()
        if not folder:
            folder = models.ChapterFolder(
                project_id=project_id,
                chapter_id=chapter_id,
                category=category,
                parent_id=parent_id,
                name=seg[:120],
            )
            db.add(folder)
            db.flush()
        parent_id = folder.id
    return parent_id


def _iter_extracted_uploads(uploads: Iterable[UploadFile]) -> tuple[str, list[tuple[str, str]]]:
    """Extract ZIPs and copy loose uploads into a temp dir. Returns (temp_dir, [(rel_path, abs_path), ...])."""
    temp_dir = tempfile.mkdtemp(prefix="ma_intake_")
    collected: list[tuple[str, str]] = []
    seen_rel: set[str] = set()

    for up in uploads:
        if not up or not up.filename:
            continue
        fname = os.path.basename(up.filename)
        if fname.lower().endswith(".zip"):
            zip_tmp = os.path.join(temp_dir, f"__upload_{len(collected)}_{fname}")
            try:
                up.file.seek(0)
            except Exception:
                pass
            with open(zip_tmp, "wb") as out:
                shutil.copyfileobj(up.file, out)
            extract_dir = os.path.join(temp_dir, f"extract_{len(collected)}")
            os.makedirs(extract_dir, exist_ok=True)
            with zipfile.ZipFile(zip_tmp, "r") as zf:
                zf.extractall(extract_dir)
            for root, _, filenames in os.walk(extract_dir):
                if "__MACOSX" in root:
                    continue
                for f in filenames:
                    if f.startswith("."):
                        continue
                    abs_p = os.path.join(root, f)
                    rel_p = os.path.relpath(abs_p, extract_dir).replace("\\", "/")
                    if rel_p not in seen_rel:
                        seen_rel.add(rel_p)
                        collected.append((rel_p, abs_p))
        else:
            if fname.startswith("."):
                continue
            abs_p = os.path.join(temp_dir, fname)
            try:
                up.file.seek(0)
            except Exception:
                pass
            with open(abs_p, "wb") as out:
                shutil.copyfileobj(up.file, out)
            if fname not in seen_rel:
                seen_rel.add(fname)
                collected.append((fname, abs_p))

    return temp_dir, collected


def ingest_inputs_for_ma(
    db: Session,
    project: Project,
    *,
    uploads: Iterable[UploadFile],
    chapter_label: str = "Inputs",
    chapter_title: str = "Project Input",
    ma_due_str: Optional[str] = None,
    batch_no: Optional[int] = None,
    uploaded_by_id: Optional[int] = None,
    actor_username: str = "system",
    commit: bool = True,
    parallel_stages: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Unpack inputs into `<client>/<code>/Inputs/batch{N}/...`, reusing the single Inputs ChapterInfo + per-batch MA StageDetail."""
    effective_batch = int(batch_no) if (batch_no and int(batch_no) >= 1) else 1
    batch_folder = f"batch{effective_batch}"
    sd_chapter_label = "Inputs" if effective_batch == 1 else f"Inputs B{effective_batch}"
    chapter_label = "Inputs"

    ma_stage = get_ma_stage(db)
    ma_due_dt = fixed_ma_due()  # always 2 working days; ma_due_str is ignored (kept for older callers)

    owner_user = stage_service.stage_owner_user(
        db,
        ma_stage or "Manuscript Analysis",
        project_code=project.project_code,
        client=project.division_code,
    )
    owner_username = owner_user.username if owner_user else None

    inputs_ci = (
        db.query(ChapterInfo)
        .filter(ChapterInfo.project == project.project_code, ChapterInfo.chapters == "Inputs")
        .first()
    )
    if not inputs_ci:
        inputs_ci = ChapterInfo(
            client=project.division_code or "",
            project=project.project_code,
            chapters="Inputs",
            chapter_title=chapter_title,
            workflow="",
            status="In-progress",
            complexity_level=getattr(project, "composition", None) or "Medium",
            stage_level=1,
            stage_name="Manuscript Analysis",
            due_date=ma_due_dt,
            published_status="Draft",
            priority=getattr(project, "priority", None) or "Normal",
            project_manager_name=project.project_manager,
            current_assignee_name=owner_username,
        )
        db.add(inputs_ci)
        db.flush()
    else:
        inputs_ci.chapter_title = chapter_title
        inputs_ci.stage_name = "Manuscript Analysis"
        inputs_ci.status = "In-progress"
        inputs_ci.due_date = ma_due_dt
        if owner_username and not inputs_ci.current_assignee_name:
            inputs_ci.current_assignee_name = owner_username

    existing_sd = stage_service.get_detail(db, project.project_code, sd_chapter_label, "Manuscript Analysis")
    now_utc = datetime.now(timezone.utc)
    if not existing_sd:
        sd = StageDetail(
            client=project.division_code or "",
            project=project.project_code,
            chapters=sd_chapter_label,
            project_manager_name=project.project_manager,
            assignee_name=owner_username,
            planned_start_date=now_utc,
            planned_end_date=max(ma_due_dt, now_utc),  # a due date already past (or earlier today) can't end before the start
            actual_start_date=now_utc if owner_username else None,
            stage_name="Manuscript Analysis",
            workflow="",
            complexity_level=getattr(project, "composition", None) or "Medium",
            stage_level=1,
            stage_status="In-progress",
            custody_status=custody.IN_PROGRESS if owner_username else custody.UNASSIGNED,
            assigned_by=actor_username if owner_username else None,
            priority=getattr(project, "priority", None) or "Normal",
            history=[],
        )
        custody.record_event(
            sd,
            "assign" if owner_username else "arrived",
            actor_username,
            to_status=sd.custody_status,
            extra={"assignee": owner_username, "inputs_chapter": sd_chapter_label, "batch_folder": batch_folder},
            at=now_utc,
        )
        db.add(sd)
        db.flush()

    # Stages in parallel with MA on the same files (CE assessment, Art Analysis: clients set up in Stage
    # Management; the PM can untick per batch). None = all of the client's.
    from app.services import parallel_stages as _par
    par_states = _par.start_tasks(db, project, batch_no=effective_batch, actor_username=actor_username,
                                  only=parallel_stages)

    client_folder = project.client_name or "unknown"
    project_code = project.project_code or project.code
    inputs_root = os.path.join(file_service.UPLOAD_DIR, client_folder, project_code, "Inputs", batch_folder)
    os.makedirs(inputs_root, exist_ok=True)

    fmt = file_naming.get_format_for_project(db, project)
    naming_rule = fmt.rule if fmt else None
    temp_dir, extracted = _iter_extracted_uploads(uploads)
    created_files: list[models.File] = []
    initial_draft: list[dict[str, Any]] = []
    try:
        for rel_path, src_path in extracted:
            fname = os.path.basename(rel_path)
            guess = file_naming.classify_input(fname, rel_path, naming_rule)
            disk_cat = _category_disk_folder(guess["type"])
            rel_dir = os.path.dirname(rel_path)
            folder_id = _ensure_chapter_folder_path(
                db,
                project_id=project.id,
                chapter_id=inputs_ci.id,
                category=disk_cat,
                rel_dir=rel_dir,
                batch_folder=batch_folder,
            )

            sub_on_disk = rel_dir
            if sub_on_disk:
                parts = [p for p in sub_on_disk.replace("\\", "/").split("/") if p]
                if parts and parts[0].lower() == disk_cat.lower():
                    parts = parts[1:]
                sub_on_disk = os.path.join(*parts) if parts else ""
            dest_dir = os.path.join(inputs_root, disk_cat, sub_on_disk) if sub_on_disk else os.path.join(inputs_root, disk_cat)
            os.makedirs(dest_dir, exist_ok=True)

            dest_path = os.path.join(dest_dir, fname)
            # Disambiguate rare duplicate relative filenames inside this batch folder
            if os.path.exists(dest_path):
                stem, ext = os.path.splitext(fname)
                idx = 2
                while os.path.exists(os.path.join(dest_dir, f"{stem}_{idx}{ext}")):
                    idx += 1
                fname = f"{stem}_{idx}{ext}"
                dest_path = os.path.join(dest_dir, fname)

            shutil.copy2(src_path, dest_path)
            ext = Path(fname).suffix.lstrip(".").lower()
            db_file = models.File(
                project_id=project.id,
                chapter_id=inputs_ci.id,
                filename=fname,
                file_type=ext or "dat",
                category="Input",
                path=dest_path,
                version=1,
                is_original=True,
                folder_id=folder_id,
                uploaded_at=now_ist_naive(),
                uploaded_by_id=uploaded_by_id,
            )
            db.add(db_file)
            db.flush()
            created_files.append(db_file)
            initial_draft.append({
                "file_id": db_file.id,
                "original_filename": fname,
                "rel_path": rel_path,
                "batch_no": effective_batch,
                "batch_folder": batch_folder,
                "disk_category": disk_cat,
                "status": "original",
                "not_needed": False,
                "type": guess["type"],
                "part": guess["part"],
                "nn": guess["nn"],
                "letter": guess["letter"],
                "fig": guess["fig"],
                "new_name": "",
                "article_author": "",
                "article_type": "",
                "doi": "",
            })
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    ma_meta = dict(fd.get("ma_first") or {})
    ma_meta["enabled"] = True
    due_iso = ma_due_dt.date().isoformat()
    batches = dict(ma_meta.get("batches") or {})
    batch_entry = {
        "batch_no": effective_batch,
        "folder": batch_folder,
        "chapter": sd_chapter_label,
        "step": "analysis",
        "due": due_iso,
        "started_at": now_utc.isoformat(),
        "owner": owner_username,
        "assignee": owner_username,
        "qa_assignee": None,
        "draft": initial_draft,
        "created_chapters": [],
    }
    batches[str(effective_batch)] = batch_entry
    ma_meta["batches"] = batches
    if effective_batch == 1:
        ma_meta["step"] = "analysis"
        ma_meta["due"] = due_iso
        ma_meta["started_at"] = now_utc.isoformat()
        ma_meta["owner"] = owner_username
        ma_meta["assignee"] = owner_username
        ma_meta["draft"] = initial_draft
    fd["ma_first"] = ma_meta
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:
        pass

    if commit:
        db.commit()
        db.refresh(inputs_ci)

    return {
        "inputs_chapter": inputs_ci,
        "files": created_files,
        "owner": owner_user,
        "ma_due": ma_due_dt,
        "batch_no": effective_batch,
        "batch_folder": batch_folder,
        "sd_chapter_label": sd_chapter_label,
        "parallel_stages": par_states,
    }


def list_ma_batches(project: Project) -> list[dict[str, Any]]:
    """Return normalized ordered list of MA batches with sequential lock info (`blocked_by_batch`)."""
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    ma_meta = fd.get("ma_first") if isinstance(fd.get("ma_first"), dict) else {}
    raw_batches = dict(ma_meta.get("batches") or {}) if isinstance(ma_meta.get("batches"), dict) else {}

    out: list[dict[str, Any]] = []
    if "1" not in raw_batches and (ma_meta.get("draft") is not None or ma_meta.get("step") is not None):
        raw_batches["1"] = {
            "batch_no": 1,
            "folder": "batch1",
            "chapter": "Inputs",
            "step": ma_meta.get("step") or "analysis",
            "due": ma_meta.get("due"),
            "owner": ma_meta.get("owner"),
            "assignee": ma_meta.get("assignee") or ma_meta.get("owner"),
            "qa_assignee": ma_meta.get("qa_assignee"),
            "draft": ma_meta.get("draft") or [],
            "created_chapters": ma_meta.get("created_chapters") or [],
        }

    nums = sorted(int(k) for k in raw_batches.keys() if str(k).isdigit())
    prev_done = True
    prev_no: Optional[int] = None
    for b_no in nums:
        entry = dict(raw_batches.get(str(b_no)) or {})
        step = entry.get("step") or "analysis"
        blocked_by = prev_no if (b_no > 1 and not prev_done) else None
        out.append({
            "batch_no": b_no,
            "folder": entry.get("folder") or f"batch{b_no}",
            "chapter": entry.get("chapter") or ("Inputs" if b_no == 1 else f"Inputs B{b_no}"),
            "step": step,
            "due": entry.get("due"),
            "owner": entry.get("owner"),
            "assignee": entry.get("assignee") if "assignee" in entry else entry.get("owner"),
            "qa_assignee": entry.get("qa_assignee"),
            "file_count": len(entry.get("draft") or []),
            "created_chapters": list(entry.get("created_chapters") or []),
            "blocked_by_batch": blocked_by,
            "source_path": entry.get("source_path"),
            "note": entry.get("note"),
            "sent_by": entry.get("sent_by"),
        })
        prev_done = (step == "done")
        prev_no = b_no
    return out


def inputs_batch_state(project: Project, batch_no: Optional[int] = None) -> tuple[dict[str, Any], str]:
    """Return (state_dict, stage_detail_chapter_label) for Batch 1 or Batch N."""
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    ma_meta = fd.get("ma_first") if isinstance(fd.get("ma_first"), dict) else {}
    batches = ma_meta.get("batches") or {}
    if batch_no is None or int(batch_no) <= 1:
        b1 = dict(batches.get("1") or {}) if isinstance(batches, dict) else {}
        merged = dict(ma_meta)
        for k, v in b1.items():
            if v is not None:
                merged[k] = v
        merged.setdefault("folder", "batch1")
        merged.setdefault("batch_no", 1)
        return merged, "Inputs"
    b_state = dict(batches.get(str(batch_no)) or {})
    b_state.setdefault("folder", f"batch{batch_no}")
    b_state.setdefault("batch_no", int(batch_no))
    return b_state, f"Inputs B{batch_no}"


def ensure_previous_batch_done(project: Project, batch_no: Optional[int]) -> None:
    """Block advancing Batch N until Batch N-1 has completed (step == 'done')."""
    if not batch_no or int(batch_no) <= 1:
        return
    prev_no = int(batch_no) - 1
    batches = list_ma_batches(project)
    prev_entry = next((b for b in batches if b["batch_no"] == prev_no), None)
    if prev_entry and (prev_entry.get("step") or "analysis") != "done":
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"Complete {stage_service.batch_display(prev_no)} first before advancing "
                    f"{stage_service.batch_display(batch_no)}."),
        )


def is_assigned_to_batch(
    db: Session,
    project: Project,
    username: Optional[str],
    *,
    batch_no: Optional[int] = None,
    sd_chapter: Optional[str] = None,
) -> bool:
    """True when `username` is assigned as worker or QA on this batch (or open MA batch)."""
    if not username:
        return False
    if batch_no is not None:
        state, ch_label = inputs_batch_state(project, batch_no)
        if username in {state.get("assignee"), state.get("qa_assignee"), state.get("owner")}:
            return True
        sd = stage_service.get_detail(db, project.project_code, sd_chapter or ch_label, "Manuscript Analysis")
        if sd and username in {sd.assignee_name, getattr(sd, "qa_assignee", None)}:
            return True
    else:
        for b in list_ma_batches(project):
            if username in {b.get("assignee"), b.get("qa_assignee")}:
                return True
        inputs_ci = (
            db.query(ChapterInfo)
            .filter(ChapterInfo.project == project.project_code, ChapterInfo.chapters == "Inputs")
            .first()
        )
        if inputs_ci and inputs_ci.current_assignee_name == username:
            return True
    return False


def inputs_substatus_label(project: Project, chapter_label: str, input_files: list[models.File]) -> str:
    """Compute Workspace sub-status label: 'Analysis · X/Y updated', 'Prepare files', 'Waiting for batchN-1', or 'Done'."""
    m = re.match(r"^Inputs B(\d+)$", (chapter_label or "").strip(), re.I)
    batch_no = int(m.group(1)) if m else 1
    state, _ = inputs_batch_state(project, batch_no)
    step = state.get("step") or "analysis"
    if step == "done":
        return "Done"
    if batch_no > 1:
        batches = list_ma_batches(project)
        cur = next((b for b in batches if b["batch_no"] == batch_no), None)
        if cur and cur.get("blocked_by_batch"):
            return f"Waiting for {stage_service.batch_display(cur['blocked_by_batch'])}"
    if step == "prepare":
        return "Prepare files"
    draft_by_id = {int(r["file_id"]): r for r in (state.get("draft") or []) if r.get("file_id") is not None}
    scoped_files = [f for f in input_files if not draft_by_id or f.id in draft_by_id]
    live = [f for f in scoped_files if not draft_by_id.get(f.id, {}).get("not_needed")]
    updated = sum(
        1 for f in live
        if (f.version or 1) > 1 or draft_by_id.get(f.id, {}).get("status") in {"updated", "new"}
    )
    return f"Analysis · {updated}/{len(live)} updated"


def _resolve_chapter_number(row: dict[str, Any], *, has_book: bool = False) -> tuple[str, str]:
    """Return (ch_num, ch_title) for a Manuscript, Sample or Art row."""
    row_type = str(row.get("type") or "Manuscript").strip()
    part = str(row.get("part") or "CH").strip()
    nn = str(row.get("nn") or "").strip()
    letter = str(row.get("letter") or "A").strip().upper()
    display_name = str(row.get("new_name") or row.get("filename") or "").strip()

    if row_type == "Sample":
        # Same names as a sample added on the project page (stage_service.sample_label): "Ch 03 - Sample",
        # "FM - Sample", "BM - Sample", "Book - Sample". A complete book in the batch doesn't change it.
        try:
            label = file_naming.sample_chapter_label(row)
        except ValueError:
            return "", ""  # validate() already reports these rows; nothing is created for them
        linked = stage_service.linked_chapter(label)
        title = {"FM": "Front matter sample", "BM": "Back matter sample", "Book": "Book sample"}.get(
            linked or "", f"Chapter {linked} sample")
        return label, title

    if row_type == "Art":
        # Same names as the MA art plan / Planning Step A (app/services/art_labels.py).
        from app.services.art_labels import art_label
        if has_book or nn == "00" or part == "Complete Book":
            return art_label("Book")
        if part == "FM":
            return art_label("FM")
        if part in {"BM", "Index", "Reference", "TOC"} or part not in {"CH", "PT", "Appendix", ""}:
            return art_label("BM")
        if part == "Appendix" and len(letter) == 1 and letter.isalpha():
            return art_label("App", letter)
        if part == "PT" and nn.isdigit() and int(nn) > 0:
            return art_label("PT", nn)
        digits = nn.zfill(2) if nn.isdigit() else (nn or "01")
        return f"Ch {digits} - Art", f"Chapter {digits} Art"

    if part == "FM":
        return "FM", "Front matter"
    if part in {"BM", "Index", "Reference", "TOC"}:
        return "BM", "Back matter"
    if part == "Appendix":
        ch = f"App{letter}" if letter else "Appendix"
        return ch, f"Appendix {letter}"
    if part == "Complete Book" or nn == "00":
        return "00", "Complete Book"
    if has_book and file_naming.is_book_companion(part):
        return "00", "Complete Book"  # BCC / Keyword sit in the complete book's folder
    if part not in {"CH", "PT", ""}:
        # Other parts (Spread sheet, or BCC / Keyword without a complete book) go with back matter,
        # not into chapter 01.
        return "BM", "Back matter"
    digits = nn.zfill(2) if nn.isdigit() else (nn or "01")
    stem = os.path.splitext(os.path.basename(display_name))[0] if display_name else f"Chapter {digits}"
    return digits, stem or f"Chapter {digits}"


def _extract_docx_metrics(docx_path: str) -> tuple[int, int]:
    total_words = 0
    total_pages = 0
    if not os.path.exists(docx_path):
        return 0, 0
    try:
        import docx
        doc = docx.Document(docx_path)
        total_words = sum(len(p.text.split()) for p in doc.paragraphs)
    except Exception:
        pass
    try:
        from lxml import etree as ET
        ns = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
        with zipfile.ZipFile(docx_path) as zf:
            if "docProps/app.xml" in zf.namelist():
                with zf.open("docProps/app.xml") as f:
                    tree = ET.parse(f)
                    pages_el = tree.find(f"{{{ns}}}Pages")
                    if pages_el is not None and pages_el.text:
                        total_pages = int(pages_el.text)
    except Exception:
        pass
    return total_words, total_pages


def create_chapters_from_files(
    db: Session,
    project: Project,
    rows: list[dict[str, Any]],
    *,
    viewer_id: Optional[int] = None,
    upload_dir: Optional[str] = None,
    source_mode: str = "ma_inputs",
    inputs_chapter_id: Optional[int] = None,
    batch_no: Optional[int] = None,
) -> dict[str, Any]:
    """Create chapters from either MA Inputs rows or File Mapping rows (shared helper)."""
    from app.domains.chapters import service as chapter_service
    from app.routers.api_v2 import resolve_track_workflow

    root_upload = upload_dir or file_service.UPLOAD_DIR
    client_folder = project.client_name or "unknown"
    project_code = project.project_code or project.code

    def get_or_create_chapter(ch_num: str, ch_title: str) -> ChapterInfo:
        chapter = (
            db.query(ChapterInfo)
            .filter(ChapterInfo.project == project_code, ChapterInfo.chapters == ch_num)
            .first()
        )
        if not chapter:
            wf_name, start_stage = resolve_track_workflow(db, project, ch_num)
            chapter = ChapterInfo(
                client=project.division_code or "",
                project=project_code,
                chapters=ch_num,
                chapter_title=ch_title,
                workflow=wf_name,
                status="Received",
                complexity_level=getattr(project, "composition", None) or "Medium",
                stage_level=1,
                stage_name=start_stage,
                published_status="Draft",
                priority=getattr(project, "priority", None) or "Normal",
                project_manager_name=getattr(project, "project_manager", None) or None,
            )
            db.add(chapter)
            db.flush()
        return chapter

    has_book = any(
        (r.get("type") == "Manuscript") and (r.get("part") == "Complete Book" or str(r.get("nn") or "") == "00")
        for r in rows
        if not r.get("not_needed")
    )
    # BCC / Keyword sent in a later batch still join the complete book made earlier.
    book_exists = has_book or bool(
        db.query(ChapterInfo).filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "00").first()
    )

    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    track_wfs = fd.get("track_workflows") if isinstance(fd.get("track_workflows"), dict) else {}
    has_design_wf = bool(track_wfs.get("design")) or bool(
        db.query(ChapterInfo).filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "Design").first()
    )

    has_cover_wf = bool(track_wfs.get("cover")) or bool(
        db.query(ChapterInfo).filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "Cover").first()
    )

    ms_chapters_created: list[str] = []
    sample_chapters_created: list[str] = []
    art_chapters_created: list[str] = []
    design_files: list[str] = []
    docx_by_chapter: dict[str, list[str]] = {}
    renames = dict(fd.get("ma_renames") or {})

    for row in rows:
        if row.get("not_needed"):
            continue
        row_type = str(row.get("type") or "Manuscript").strip()
        if row_type == "Other":
            continue

        file_rec: Optional[models.File] = row.get("file_record")

        if row_type == "Cover":
            # Cover files: wait in Project Input until the project has a Cover workflow (Step A), then they are
            # copied into the Cover chapter's Input folder (app/services/cover_track.py).
            if file_rec is not None:
                from app.services import cover_track as _cover
                file_rec.category = _cover.COVER_FILE
                if has_cover_wf:
                    cover_ci = _cover.get_or_create_cover_chapter(db, project)
                    _cover.copy_into_cover_input(db, project, cover_ci, file_rec, name=row.get("new_name"),
                                                 viewer_id=viewer_id, root=root_upload)
            continue

        if row_type == "Design":
            if file_rec is not None:
                file_rec.category = "Design"
                target_name = os.path.basename((row.get("new_name") or file_rec.filename or "").strip() or file_rec.filename)
                design_files.append(target_name)
                if has_design_wf:
                    design_ci = get_or_create_chapter("Design", "Design")
                    if file_rec.chapter_id != design_ci.id:
                        dest_dir = os.path.join(root_upload, client_folder, project_code, "Design", "InDesign")
                        os.makedirs(dest_dir, exist_ok=True)
                        dest_path = os.path.join(dest_dir, target_name)
                        if file_rec.path and os.path.exists(file_rec.path) and os.path.abspath(file_rec.path) != os.path.abspath(dest_path):
                            shutil.copy2(file_rec.path, dest_path)
                        existing_df = (
                            db.query(models.File)
                            .filter(
                                models.File.project_id == project.id,
                                models.File.chapter_id == design_ci.id,
                                models.File.filename == target_name,
                            )
                            .first()
                        )
                        if not existing_df:
                            db.add(models.File(
                                project_id=project.id,
                                chapter_id=design_ci.id,
                                filename=target_name,
                                file_type=Path(target_name).suffix.lstrip(".").lower() or (file_rec.file_type or "indd"),
                                category="Design",
                                path=dest_path,
                                version=1,
                                is_original=False,
                                folder_id=None,
                                uploaded_at=now_ist_naive(),
                                uploaded_by_id=viewer_id,
                            ))
                        else:
                            existing_df.path = dest_path
            continue

        ch_num, ch_title = _resolve_chapter_number(
            row, has_book=book_exists if row_type == "Manuscript" else has_book)
        if not ch_num:
            continue

        file_cat = "Manuscript"  # also a Sample's files: the sample chapter's Manuscript folder
        if row_type == "Art":
            # art as received goes to the art chapter's Input folder; Art is the art team's working folder
            file_cat = file_service.ART_INPUT
        elif row_type == "XML":
            file_cat = "XML"
        elif row_type in {"InDesign", "Design"}:
            file_cat = "Design"

        if source_mode == "finalize_mapping":
            src_path = row.get("src_path")
            if not src_path or not os.path.exists(src_path):
                continue
            chapter = get_or_create_chapter(ch_num, ch_title)
            dest_dir = os.path.join(root_upload, client_folder, project_code, ch_num, file_cat)
            os.makedirs(dest_dir, exist_ok=True)
            fname = os.path.basename(row.get("new_name") or row.get("filename") or os.path.basename(src_path))
            dest_path = os.path.join(dest_dir, fname)
            shutil.copy2(src_path, dest_path)
            db_file = models.File(
                project_id=project.id,
                chapter_id=chapter.id,
                filename=fname,
                file_type=str(row.get("file_type") or Path(fname).suffix.lstrip(".")).lower(),
                category=file_cat,
                path=dest_path,
                version=1,
                uploaded_at=now_ist_naive(),
                uploaded_by_id=viewer_id,
            )
            db.add(db_file)
            if file_cat == "Manuscript" and fname.lower().endswith(".docx"):
                docx_by_chapter.setdefault(ch_num, []).append(dest_path)
        else:
            if file_rec is None:
                continue

            chapter = get_or_create_chapter(ch_num, ch_title)
            old_name = file_rec.filename
            new_name = os.path.basename((row.get("new_name") or old_name or "").strip() or old_name)
            dest_dir = os.path.join(root_upload, client_folder, project_code, ch_num, file_cat)
            os.makedirs(dest_dir, exist_ok=True)
            dest_path = os.path.join(dest_dir, new_name)
            if file_rec.path and os.path.exists(file_rec.path) and os.path.abspath(file_rec.path) != os.path.abspath(dest_path):
                shutil.copy2(file_rec.path, dest_path)

            if old_name != new_name:
                renames[str(file_rec.id)] = {
                    "original": row.get("original_filename") or old_name,
                    "previous": old_name,
                    "final": new_name,
                }

            existing_copy = (
                db.query(models.File)
                .filter(
                    models.File.project_id == project.id,
                    models.File.chapter_id == chapter.id,
                    models.File.filename == new_name,
                )
                .first()
            )
            if not existing_copy:
                copy_rec = models.File(
                    project_id=project.id,
                    chapter_id=chapter.id,
                    filename=new_name,
                    file_type=Path(new_name).suffix.lstrip(".").lower() or (file_rec.file_type or "dat"),
                    category=file_cat,
                    path=dest_path,
                    version=1,
                    # received art is an original (else a .png/.jpg would be listed under Converted)
                    is_original=file_cat == file_service.ART_INPUT,
                    folder_id=None,
                    uploaded_at=now_ist_naive(),
                    uploaded_by_id=viewer_id,
                )
                db.add(copy_rec)
                db.flush()
                if file_cat == "Manuscript" and new_name.lower().endswith(".docx"):
                    docx_by_chapter.setdefault(ch_num, []).append(dest_path)
            else:
                existing_copy.path = dest_path

            if row_type == "Sample":
                if ch_num not in sample_chapters_created:
                    sample_chapters_created.append(ch_num)
            elif file_cat == "Manuscript" and ch_num not in ms_chapters_created:
                ms_chapters_created.append(ch_num)
            elif file_cat == file_service.ART_INPUT and ch_num not in art_chapters_created:
                art_chapters_created.append(ch_num)

    if renames:
        fd["ma_renames"] = renames
        project.file_details = fd
        try:
            flag_modified(project, "file_details")
        except Exception:
            pass

    effective_batch = int(batch_no) if (batch_no and int(batch_no) >= 1) else 1
    if ms_chapters_created or sample_chapters_created:
        ma_meta = dict(fd.get("ma_first") or {})
        batches = dict(ma_meta.get("batches") or {})
        b_entry = dict(batches.get(str(effective_batch)) or {})
        existing_chs = list(b_entry.get("created_chapters") or [])
        for c in ms_chapters_created + sample_chapters_created:
            if c not in existing_chs:
                existing_chs.append(c)
        b_entry["created_chapters"] = existing_chs
        batches[str(effective_batch)] = b_entry
        ma_meta["batches"] = batches
        fd["ma_first"] = ma_meta
        project.file_details = fd
        try:
            flag_modified(project, "file_details")
        except Exception:
            pass

    db.flush()

    if docx_by_chapter:
        ci_records = db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all()
        ci_dict = {ci.chapters: ci for ci in ci_records if ci.chapters}
        for ch_no, paths in docx_by_chapter.items():
            ci_rec = ci_dict.get(ch_no)
            if not ci_rec:
                continue
            words_sum = 0
            pages_sum = 0
            for dp in paths:
                w, p = _extract_docx_metrics(dp)
                words_sum += w
                pages_sum += p
            ci_rec.word_count = (ci_rec.word_count or 0) + words_sum
            ci_rec.manuscript_pages = (ci_rec.manuscript_pages or 0) + pages_sum

    total_chapters = chapter_service.sync_project_chapter_count(db, project)
    db.flush()
    return {
        "created_chapters": total_chapters,
        "ms_chapters": ms_chapters_created,
        "sample_chapters": sample_chapters_created,
        "art_chapters": art_chapters_created,
        "design_files": design_files,
    }


def complete_inputs_task(
    db: Session,
    project: Project,
    *,
    batch_no: Optional[int] = None,
    actor_username: str = "system",
    send_mail: bool = True,
) -> dict[str, Any]:
    """Complete the Inputs (or batch N) MA task, add MA to skipped_stages, and email the PM."""
    from fastapi import HTTPException, status

    effective_batch = int(batch_no) if (batch_no and int(batch_no) >= 1) else 1
    ensure_previous_batch_done(project, effective_batch)

    state, ch_label = inputs_batch_state(project, effective_batch)
    project_code = project.project_code or project.code

    # Ensure at least one manuscript or sample chapter exists (for this batch if batch_no > 1, else on the
    # project). A samples-only batch (client samples first, live chapters later) completes like any other.
    if effective_batch > 1:
        batch_chs = state.get("created_chapters") or []
        has_ms = bool(batch_chs)
    else:
        all_chs = db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all()
        batch_samples = {str(c) for c in (state.get("created_chapters") or [])
                         if stage_service.chapter_track(str(c)) == "sample"}
        has_ms = any(
            stage_service.chapter_track(c.chapters) == "manuscript" or c.chapters in batch_samples
            for c in all_chs
        )

    if not has_ms:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Create chapters first",
        )

    now = stage_service.utc_now()
    sd = stage_service.get_detail(db, project_code, ch_label, "Manuscript Analysis")
    if sd and sd.stage_status != "Completed":
        before = custody.effective_custody(sd)
        sd.stage_status = "Completed"
        sd.actual_end_date = now
        if sd.actual_start_date:
            sd.total_time_taken = (now - stage_service.as_utc(sd.actual_start_date)).total_seconds() / 3600.0
        due = stage_service.local_date(sd.planned_end_date)
        end_day = stage_service.local_date(now)
        if due and end_day > due:
            sd.delayed = True
            sd.delay_days = (end_day - due).days
        else:
            sd.delayed = False
            sd.delay_days = 0
        custody.set_status(sd, custody.TRANSITIONED)
        custody.record_event(
            sd,
            "move_next",
            actor_username,
            from_status=before,
            to_status=custody.TRANSITIONED,
            extra={"inputs_complete": True, "batch_no": effective_batch},
            at=now,
        )

    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    ma_meta = dict(fd.get("ma_first") or {})
    batches = dict(ma_meta.get("batches") or {})
    b_entry = dict(batches.get(str(effective_batch)) or {})
    b_entry["batch_no"] = effective_batch
    b_entry.setdefault("folder", f"batch{effective_batch}")
    b_entry["step"] = "done"
    b_entry["completed_at"] = now.isoformat()
    b_entry["completed_by"] = actor_username
    batches[str(effective_batch)] = b_entry
    ma_meta["batches"] = batches
    if effective_batch == 1:
        ma_meta["step"] = "done"
        ma_meta["completed_at"] = now.isoformat()
        ma_meta["completed_by"] = actor_username
    fd["ma_first"] = ma_meta

    inputs_ci = (
        db.query(ChapterInfo)
        .filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "Inputs")
        .first()
    )
    if inputs_ci:
        open_other = [
            (int(k), v)
            for k, v in batches.items()
            if str(k).isdigit() and int(k) != effective_batch and (v or {}).get("step") != "done"
        ]
        if open_other:
            open_other.sort(key=lambda kv: kv[0])
            inputs_ci.status = "In-progress"
            inputs_ci.current_assignee_name = open_other[0][1].get("assignee") or open_other[0][1].get("owner")
        else:
            inputs_ci.status = "complete"
            inputs_ci.current_assignee_name = None

    skipped = dict(fd.get("skipped_stages") or {})
    for track_key in ("manuscript", "art", "sample"):
        cur_list = list(skipped.get(track_key) or [])
        if "Manuscript Analysis" not in cur_list:
            cur_list.append("Manuscript Analysis")
        skipped[track_key] = cur_list
    fd["skipped_stages"] = skipped

    hist = list(fd.get("skipped_stages_history") or [])
    hist.append({
        "changed_at": now.isoformat(),
        "changed_by": actor_username,
        "reason": f"Manuscript Analysis completed ({stage_service.batch_display(effective_batch)})",
        "skipped_stages": skipped,
    })
    fd["skipped_stages_history"] = hist
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:
        pass
    # Projects created without inputs: back with the PM for planning (no stages are created here).
    from app.services import project_intake
    project_intake.mark_back_with_pm(project, actor_username)

    db.commit()

    # Service project types (Full service, Only typesetting…): choose and apply the workflows now, so the PM opens
    # Planning with stage groups, stages and end dates. Older types: the PM chooses in Step A as before.
    auto_wf: Optional[dict] = None
    if effective_batch == 1:
        try:
            from app.services import auto_workflows
            auto_wf = auto_workflows.apply_after_ma(db, project, actor_username)
        except Exception as exc:  # noqa: BLE001 — never break MA completion
            import logging
            logging.getLogger(__name__).warning("auto workflows failed for %s: %s", project_code, exc)
            db.rollback()

    email_result: Optional[dict] = None
    if send_mail:
        try:
            from app.domains.workflow.api_v1 import send_ma_completed_email
            summary_line = (
                f"{stage_service.batch_display(effective_batch)} chapters are ready for planning."
                if effective_batch > 1
                else "Chapters have been created for the Project launch (source copies kept in Project Input) and are awaiting planning."
            )
            email_result = send_ma_completed_email(
                db,
                project,
                batch_no=effective_batch,
                summary_line=summary_line,
                actor=actor_username,
            )
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("send_ma_completed_email failed for %s: %s", project_code, exc)

    return {
        "status": "ok",
        "step": "done",
        "batch_no": effective_batch,
        "chapter": ch_label,
        "email_sent": bool(email_result and email_result.get("to")),
        "notified_to": (email_result or {}).get("to") or [],
        "auto_workflows": auto_wf,
    }


def next_ma_batch_number(db: Session, project: Project) -> int:
    """Compute next batch number using stage_service.plan_batches + existing ma_first batches."""
    planned_batches = stage_service.project_batches(project, "chapter")
    max_planned = max((int(b.get("no") or 0) for b in planned_batches), default=0)

    fd = project.file_details if isinstance(project.file_details, dict) else {}
    ma_meta = fd.get("ma_first") if isinstance(fd.get("ma_first"), dict) else {}
    ma_batches = ma_meta.get("batches") if isinstance(ma_meta.get("batches"), dict) else {}
    max_ma = max((int(k) for k in ma_batches.keys() if str(k).isdigit()), default=0)

    # Check if Batch 1 already exists (via Inputs chapter or existing manuscript chapters)
    has_batch_1 = bool(max_planned >= 1) or bool(
        db.query(ChapterInfo.id)
        .filter(
            ChapterInfo.project == project.project_code,
            ChapterInfo.chapters == "Inputs",
        )
        .first()
    ) or any(
        stage_service.chapter_track(c.chapters) == "manuscript"
        for c in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
    )

    highest = max(max_planned, max_ma, 1 if has_batch_1 else 0)
    return highest + 1


def ingest_ma_batch(
    db: Session,
    project: Project,
    *,
    uploads: Iterable[UploadFile],
    ma_due_str: Optional[str] = None,
    uploaded_by_id: Optional[int] = None,
    actor_username: str = "system",
    parallel_stages: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Unpack batch N into single ChapterInfo('Inputs') under `batch{N}/` + one MA StageDetail."""
    batch_no = next_ma_batch_number(db, project)
    res = ingest_inputs_for_ma(
        db,
        project,
        uploads=uploads,
        chapter_label="Inputs",
        chapter_title="Project Input",
        ma_due_str=ma_due_str,
        batch_no=batch_no,
        uploaded_by_id=uploaded_by_id,
        actor_username=actor_username,
        commit=True,
        parallel_stages=parallel_stages,
    )
    res["batch_no"] = batch_no
    res["chapter_label"] = "Inputs"
    return res


