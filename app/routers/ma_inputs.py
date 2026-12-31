"""Manuscript Analysis Inputs API: Steps ① Analyse & update, ② Prepare & create chapters, ③ Complete."""
from __future__ import annotations

import os
import re
import shutil
import uuid
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File as FastAPIFile, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app import database, models
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.files import version_service
from app.domains.projects.models import Project
from app.domains.workflow import access, stage_service
from app.domains.workflow.models import ChapterInfo
from app.services import file_naming, file_service, ma_intake
from app.utils.downloads import content_disposition
from app.utils.timezone import now_ist_naive

router = APIRouter(prefix="/projects/{project_id}/inputs", tags=["MA Inputs"])


def _require_user(user):
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return user


def _load_project_and_access(
    db: Session,
    project_id: int,
    viewer,
    *,
    require_open: bool = False,
    require_manage: bool = False,
    batch: Optional[int] = None,
) -> tuple[Project, dict[str, Any], str, Optional[ChapterInfo]]:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    state, ch_label = ma_intake.inputs_batch_state(project, batch)
    can_manage = (
        access.is_admin(viewer)
        or access.is_user_project_pm(db, viewer, project.project_code)
        or access.can_manage_row(db, viewer, "Manuscript Analysis", project.project_code, project.division_code)
    )
    can_work = can_manage or (
        not require_manage
        and ma_intake.is_assigned_to_batch(db, project, viewer.username, batch_no=batch or 1, sd_chapter=ch_label)
    )
    if not can_work:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to Manuscript Analysis inputs.")

    inputs_ci = (
        db.query(ChapterInfo)
        .filter(ChapterInfo.project == project.project_code, ChapterInfo.chapters == ch_label)
        .first()
    )
    if not inputs_ci and ch_label != "Inputs":
        inputs_ci = (
            db.query(ChapterInfo)
            .filter(ChapterInfo.project == project.project_code, ChapterInfo.chapters == "Inputs")
            .first()
        )
    if require_open and state.get("step") == "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Manuscript Analysis is already completed.")
    return project, state, ch_label, inputs_ci


def _save_batch_state(project: Project, batch: Optional[int], updater) -> None:
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    ma_meta = dict(fd.get("ma_first") or {})
    effective_batch = int(batch) if (batch is not None and int(batch) >= 1) else 1
    batches = dict(ma_meta.get("batches") or {})
    b_entry = dict(batches.get(str(effective_batch)) or {})
    if effective_batch == 1 and not b_entry:
        b_entry = {
            "batch_no": 1,
            "folder": "batch1",
            "chapter": "Inputs",
            "step": ma_meta.get("step") or "analysis",
            "due": ma_meta.get("due"),
            "owner": ma_meta.get("owner"),
            "assignee": ma_meta.get("assignee") or ma_meta.get("owner"),
            "qa_assignee": ma_meta.get("qa_assignee"),
            "draft": list(ma_meta.get("draft") or []),
            "created_chapters": list(ma_meta.get("created_chapters") or []),
        }
    updater(b_entry)
    batches[str(effective_batch)] = b_entry
    ma_meta["batches"] = batches
    if effective_batch == 1:
        updater(ma_meta)
    fd["ma_first"] = ma_meta
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:
        pass


def _next_chapter_suggestion(db: Session, project: Project, batch: Optional[int]) -> int:
    """For Batch 2+, suggest starting after the highest existing numeric chapter on the project."""
    if not batch or int(batch) <= 1:
        return 1
    existing = db.query(ChapterInfo.chapters).filter(ChapterInfo.project == project.project_code).all()
    nums = [int(c) for (c,) in existing if c and str(c).strip().isdigit() and int(c) > 0]
    return (max(nums) + 1) if nums else 1


def _existing_manuscript_chapters(db: Session, project: Project, inputs_ci_id: Optional[int]) -> set[str]:
    rows = db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
    out: set[str] = set()
    for ch in rows:
        if inputs_ci_id is not None and ch.id == inputs_ci_id:
            continue
        if stage_service.chapter_track(ch.chapters) == "manuscript":
            out.add(ch.chapters)
    return out


def _user_display(u: Optional[models.User]) -> Optional[str]:
    if not u:
        return None
    full = f"{u.first_name or ''} {u.last_name or ''}".strip()
    return full or u.username


def _build_rows_payload(
    db: Session,
    project: Project,
    state: dict[str, Any],
    inputs_ci: Optional[ChapterInfo],
    batch: Optional[int],
) -> dict[str, Any]:
    fmt = file_naming.get_format_for_project(db, project)
    rule = dict(fmt.rule or {}) if fmt else None

    effective_batch = int(batch) if (batch and int(batch) >= 1) else 1
    draft_list: list[dict[str, Any]] = [dict(x) for x in (state.get("draft") or []) if isinstance(x, dict)]
    draft_by_id = {int(x["file_id"]): x for x in draft_list if x.get("file_id") is not None}

    # Collect file_ids owned by other batches when all batches share the single Inputs ChapterInfo
    other_batch_fids: set[int] = set()
    fd_meta = project.file_details.get("ma_first") if isinstance(project.file_details, dict) else {}
    raw_batches = (fd_meta or {}).get("batches") if isinstance(fd_meta, dict) else {}
    if isinstance(raw_batches, dict):
        for bk, bval in raw_batches.items():
            if str(bk).isdigit() and int(bk) != effective_batch and isinstance(bval, dict):
                for row in (bval.get("draft") or []):
                    if isinstance(row, dict) and row.get("file_id") is not None:
                        other_batch_fids.add(int(row["file_id"]))

    file_ids = list(draft_by_id.keys())
    if inputs_ci:
        ci_files = db.query(models.File).filter(models.File.chapter_id == inputs_ci.id).all()
        batch_marker = f"{os.sep}batch{effective_batch}{os.sep}"
        batch_marker_alt = f"/batch{effective_batch}/"
        has_batch_folders_in_paths = any(
            ("/batch" in (f.path or "").replace("\\", "/")) for f in ci_files
        )
        for f in ci_files:
            if f.id in draft_by_id or f.id in other_batch_fids:
                continue
            norm_path = (f.path or "").replace("\\", "/")
            if has_batch_folders_in_paths:
                if batch_marker_alt not in norm_path and not (effective_batch == 1 and "/batch" not in norm_path):
                    continue
            elif effective_batch > 1 and inputs_ci.chapters == "Inputs":
                continue
            guess = file_naming.classify_input(f.filename, rule=rule)
            entry = {
                "file_id": f.id,
                "original_filename": f.filename,
                "status": "original",
                "not_needed": False,
                "type": guess["type"],
                "part": guess["part"],
                "nn": guess["nn"],
                "letter": guess["letter"],
                "fig": guess["fig"],
                "new_name": "",
            }
            draft_list.append(entry)
            draft_by_id[f.id] = entry
            file_ids.append(f.id)

    files_map = {
        f.id: f
        for f in (db.query(models.File).filter(models.File.id.in_(file_ids)).all() if file_ids else [])
    }

    # For Batch 2+, continue chapter numbers from existing chapters if nn wasn't classified
    start_nn = _next_chapter_suggestion(db, project, batch)
    auto_seq = start_nn

    # First pass: determine Manuscript rows so Art rows can use {base}
    prepared: list[dict[str, Any]] = []
    ms_base_by_ch: dict[str, str] = {}
    for entry in draft_list:
        fid = entry.get("file_id")
        f = files_map.get(fid)
        if not f:
            continue
        row_type = entry.get("type") or "Manuscript"
        part = entry.get("part") or ("CH" if row_type in {"Manuscript", "Art", "Sample"} else "")
        nn = str(entry.get("nn") or "").strip()
        if batch and int(batch) > 1 and row_type == "Manuscript" and part == "CH" and not nn:
            nn = f"{auto_seq:02d}"
            auto_seq += 1

        row_ctx = {
            **entry,
            "file_id": f.id,
            "filename": f.filename,
            "type": row_type,
            "part": part,
            "nn": nn,
        }
        prepared.append((entry, f, row_ctx))

    # Compute manuscript suggestions & bases first
    for _entry, _f, row_ctx in prepared:
        if row_ctx["type"] == "Manuscript" and not row_ctx.get("not_needed"):
            suggested = file_naming.suggest_name(rule, project, row_ctx)
            effective = (row_ctx.get("new_name") or "").strip() or suggested
            key = row_ctx["nn"].zfill(2) if row_ctx["part"] == "CH" and row_ctx["nn"].isdigit() else row_ctx["part"]
            if key and effective and not (key == "Complete Book" and key in ms_base_by_ch):
                ms_base_by_ch[key] = os.path.splitext(os.path.basename(effective))[0]

    out_rows: list[dict[str, Any]] = []
    for entry, f, row_ctx in prepared:
        base_override = None
        if row_ctx["type"] == "Art":
            key = row_ctx["nn"].zfill(2) if row_ctx["part"] == "CH" and row_ctx["nn"].isdigit() else row_ctx["part"]
            base_override = ms_base_by_ch.get(key)
        suggested = file_naming.suggest_name(rule, project, row_ctx, chapter_base_override=base_override)
        edited = (entry.get("new_name") or "").strip()
        effective_name = edited or suggested

        versions = version_service.get_versions_for_file(db, file_id=f.id)
        out_rows.append({
            "file_id": f.id,
            "chapter_id": f.chapter_id,
            "filename": f.filename,
            "original_filename": entry.get("original_filename") or f.filename,
            "version": f.version or 1,
            "versions": [
                {
                    "id": v.id,
                    "version_num": v.version_num,
                    "filename": os.path.basename(v.path or ""),
                    "uploaded_at": v.uploaded_at.isoformat() if v.uploaded_at else None,
                }
                for v in versions
            ],
            "status": entry.get("status") or ("updated" if (f.version or 1) > 1 else "original"),
            "updated_by": entry.get("updated_by") or _user_display(f.uploaded_by),
            "updated_at": entry.get("updated_at") or (f.uploaded_at.isoformat() if f.uploaded_at else None),
            "not_needed": bool(entry.get("not_needed")),
            "type": row_ctx["type"],
            "part": row_ctx["part"],
            "nn": row_ctx["nn"],
            "letter": row_ctx.get("letter") or "",
            "fig": row_ctx.get("fig") or "",
            "article_author": row_ctx.get("article_author") or "",
            "article_type": row_ctx.get("article_type") or "",
            "doi": row_ctx.get("doi") or "",
            "suggested": suggested,
            "new_name": effective_name,
            "edited": bool(edited and edited != suggested),
        })

    existing_chs = _existing_manuscript_chapters(db, project, inputs_ci.id if inputs_ci else None) if (batch and int(batch) > 1) else set()
    # Chapters this batch created itself are not "already existing" (Sync / Re-check after Create Chapters).
    own = {str(c).strip() for c in (state.get("created_chapters") or []) if c}
    existing_chs = {c for c in existing_chs if c.strip() not in own}
    all_chs = db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
    # Samples already on the project (any batch, or added by hand) can't be mapped again.
    existing_samples = {
        c.chapters for c in all_chs
        if c.chapters and stage_service.chapter_track(c.chapters) == "sample" and c.chapters.strip() not in own
    }
    validation = file_naming.validate(out_rows, existing_chapters=existing_chs, existing_samples=existing_samples)
    for r in out_rows:
        r["warnings"] = validation["row_issues"].get(r["file_id"], [])

    # Count created chapters
    if batch and int(batch) > 1:
        created_chs = list(state.get("created_chapters") or [])
    else:
        created_chs = [c.chapters for c in all_chs if stage_service.chapter_track(c.chapters) == "manuscript"]
        # Samples this batch mapped (not ones added by hand) count too, so a samples-only batch can complete.
        created_chs += [c for c in (state.get("created_chapters") or [])
                        if stage_service.chapter_track(c) == "sample" and c not in created_chs]

    batches_summary = ma_intake.list_ma_batches(project)
    cur_batch_summary = next((b for b in batches_summary if b["batch_no"] == effective_batch), None)
    blocked_by_batch = cur_batch_summary.get("blocked_by_batch") if cur_batch_summary else None

    return {
        "project_id": project.id,
        "project_code": project.project_code,
        "batch": effective_batch,
        "batch_folder": state.get("folder") or f"batch{effective_batch}",
        "chapter_label": inputs_ci.chapters if inputs_ci else "Inputs",
        "sd_chapter_label": state.get("chapter") or ("Inputs" if effective_batch <= 1 else f"Inputs B{effective_batch}"),
        "step": state.get("step") or "analysis",
        "due": state.get("due"),
        "owner": state.get("owner"),
        "assignee": state.get("assignee") or state.get("owner"),
        "qa_assignee": state.get("qa_assignee"),
        # Where the PM said the files are (Give path); instructions only, the folder starts empty.
        "source_path": state.get("source_path"),
        "note": state.get("note"),
        "sent_by": state.get("sent_by"),
        "blocked_by_batch": blocked_by_batch,
        "batches": batches_summary,
        "ma_first": project.file_details.get("ma_first") if isinstance(project.file_details, dict) else {},
        "format": {"id": fmt.id, "name": fmt.name, "kind": fmt.kind} if fmt else None,
        "rule": rule,
        "files": out_rows,
        "errors": validation["errors"],
        "warnings": validation["warnings"],
        "created_chapters": created_chs,
        # Art for the PM. mode "plan": the first plan (project-wide, filled into Planning Step A → Art track);
        # mode "batch": art that came with this batch (created as art chapters on Complete & Notify PM).
        **_art_payload(db, project, state, effective_batch, out_rows),
    }


def _plan_approved(project: Project) -> bool:
    """Same rule the Planning page uses (alreadyApproved): once the plan is approved the PM owns the art rows."""
    return (project.status or "") in {"Active", "Completed", "On Hold"}


def _art_mode(project: Project, batch_no: int) -> str:
    """"plan" = batch 1 before the plan is approved (Step A); "batch" = a later batch, or anything after approval."""
    return "batch" if (batch_no > 1 or _plan_approved(project)) else "plan"


def _art_plan_of(project: Project) -> dict[str, Any]:
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    ma = fd.get("ma_first") if isinstance(fd.get("ma_first"), dict) else {}
    plan = ma.get("art_plan") if isinstance(ma.get("art_plan"), dict) else {}
    return {
        "rows": list(plan.get("rows") or []),
        "saved_by": plan.get("saved_by"),
        "saved_at": plan.get("saved_at"),
    }


def _batch_art_of(state: dict[str, Any]) -> dict[str, Any]:
    plan = state.get("batch_art") if isinstance(state.get("batch_art"), dict) else {}
    return {
        "rows": list(plan.get("rows") or []),
        "saved_by": plan.get("saved_by"),
        "saved_at": plan.get("saved_at"),
    }


def _existing_art_labels(db: Session, project: Project) -> set[str]:
    return {
        c.chapters for c in db.query(ChapterInfo.chapters).filter(ChapterInfo.project == project.project_code).all()
        if c.chapters and stage_service.chapter_track(c.chapters) == "art"
    }


def _art_payload(db: Session, project: Project, state: dict[str, Any], batch_no: int, out_rows: list[dict]) -> dict[str, Any]:
    mode = _art_mode(project, batch_no)
    if mode == "plan":
        return {"art_plan": _art_plan_of(project), "art_plan_mode": "plan", "art_plan_locked": False,
                "batch_chapters": [], "existing_art_chapters": []}
    # Manuscript chapter numbers in this batch (for the "+ Art for Ch NN" quick-add).
    nos: list[str] = []
    for r in out_rows:
        if r.get("not_needed") or r.get("type") != "Manuscript" or (r.get("part") or "CH") != "CH":
            continue
        nn = str(r.get("nn") or "").strip()
        if nn.isdigit() and int(nn) > 0 and nn.zfill(2) not in nos:
            nos.append(nn.zfill(2))
    for c in (state.get("created_chapters") or []):
        s = str(c).strip()
        if s.isdigit() and int(s) > 0 and s.zfill(2) not in nos:
            nos.append(s.zfill(2))
    own = {str(c) for c in (state.get("created_chapters") or [])}
    return {
        "art_plan": _batch_art_of(state),
        "art_plan_mode": "batch",
        "art_plan_locked": (state.get("step") or "analysis") == "done",
        "batch_chapters": sorted(nos, key=int),
        # Art chapters already on the project (not made by this batch) — can't be added again.
        "existing_art_chapters": sorted(_existing_art_labels(db, project) - own),
    }


class ArtPlanRowPayload(BaseModel):
    part: str = "CH"           # CH | Book | FM | BM | App | PT
    no: Optional[str] = None   # chapter / part number, or appendix letter
    art: Optional[int] = None  # planned art count
    path: Optional[str] = None  # where the art files are


class ArtPlanPayload(BaseModel):
    rows: list[ArtPlanRowPayload] = Field(default_factory=list)


def _create_batch_art_chapters(db: Session, project: Project, state: dict[str, Any], batch: Optional[int]) -> list[str]:
    """Create the art chapters listed for this batch (awaiting planning), with art count and path.

    An art chapter this batch already made from Art files just gets the count and path. Labels go into the
    batch's created_chapters, so the PM sees them with the batch and an art-only batch can complete."""
    from app.routers.api_v2 import resolve_track_workflow
    from app.services import art_labels

    rows = [r for r in (_batch_art_of(state)["rows"]) if isinstance(r, dict) and r.get("label")]
    if not rows:
        return []
    code = project.project_code
    own = {str(c) for c in (state.get("created_chapters") or [])}
    by_label = {
        c.chapters: c for c in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
        if c.chapters and stage_service.chapter_track(c.chapters) == "art"
    }
    clash = [r["label"] for r in rows if r["label"] in by_label and r["label"] not in own]
    if clash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"{', '.join(clash)} already exist{'s' if len(clash) == 1 else ''} — remove from this batch's art.")
    # No Art workflow yet (e.g. only samples were planned so far): the art chapters are still created here, with
    # their art counts, and take the Art workflow when the PM chooses it in Planning Step A.
    wf, start = resolve_track_workflow(db, project, rows[0]["label"])
    wf, start = (wf or ""), (start if wf else None)

    made: list[str] = []
    for r in rows:
        label = r["label"]
        _lbl, title = art_labels.art_label(r.get("part"), r.get("no"))
        ci = by_label.get(label)
        if ci is None:
            ci = ChapterInfo(
                client=project.division_code or "", project=code, chapters=label, chapter_title=title,
                workflow=wf, status="Received", complexity_level=getattr(project, "composition", None) or "Medium",
                stage_level=1, stage_name=start, published_status="Draft",
                priority=getattr(project, "priority", None) or "Normal",
                project_manager_name=getattr(project, "project_manager", None),
            )
            db.add(ci)
        tc = dict(ci.tat_counts or {}) if isinstance(ci.tat_counts, dict) else {}
        counts = dict(tc.get("counts") or {})
        if r.get("art") is not None:
            counts["art_planned"] = int(r["art"])
        tc["counts"] = counts
        ci.tat_counts = tc
        flag_modified(ci, "tat_counts")
        if r.get("path"):
            ci.input_path = r["path"]
        made.append(label)

    def _apply(st: dict[str, Any]):
        cur = list(st.get("created_chapters") or [])
        st["created_chapters"] = cur + [lbl for lbl in made if lbl not in cur]
    _save_batch_state(project, batch, _apply)
    db.flush()
    return made


@router.put("/art-plan")
def save_art_plan(
    project_id: int,
    payload: ArtPlanPayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """MA team saves the art (part · no/letter · art count · path).

    Batch 1 before approval: the art plan the PM sees in Planning Step A.
    A later batch (or after approval): the art that came with this batch, created on Complete & Notify PM."""
    from app.services import art_labels

    viewer = _require_user(user)
    project, state, _ch_label, _inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    batch_no = int(batch) if (batch and int(batch) >= 1) else 1
    mode = _art_mode(project, batch_no)
    if mode == "batch" and (state.get("step") or "analysis") == "done":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This batch is already sent to the PM — the PM changes its art in Planning.")
    existing = _existing_art_labels(db, project) - {str(c) for c in (state.get("created_chapters") or [])} \
        if mode == "batch" else set()

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in payload.rows:
        try:
            label, _title = art_labels.art_label(r.part, r.no)
            part = art_labels.normalize_part(r.part)
        except art_labels.ArtLabelError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
        if r.art is not None and r.art < 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Art count for {label} can't be negative.")
        if label in seen:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"{label} is listed twice in the art plan.")
        seen.add(label)
        if label in existing:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"{label} already exists — upload its files on that chapter.")
        # Store the parsed form so CH 00 is saved as the complete book, letters upper-case, numbers 2-digit.
        p_part, p_no = art_labels.parse_art_label(label) or (part, (r.no or "").strip())
        rows.append({
            "part": p_part,
            "no": p_no,
            "label": label,
            "art": r.art,
            "path": (r.path or "").strip()[:1000],
        })

    entry = {"rows": rows, "saved_by": viewer.username, "saved_at": now_ist_naive().isoformat(timespec="minutes")}
    if mode == "batch":
        def _apply(st: dict[str, Any]):
            st["batch_art"] = entry
        _save_batch_state(project, batch, _apply)
        db.commit()
        return _batch_art_of({"batch_art": entry})

    if _plan_approved(project):  # (mode "plan" is never approved; kept for safety)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Plan approved — the PM changes art chapters in Planning.")
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    ma = dict(fd.get("ma_first") or {}) if isinstance(fd.get("ma_first"), dict) else {}
    ma["art_plan"] = entry
    fd["ma_first"] = ma
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()
    return _art_plan_of(project)


@router.get("")
def get_project_inputs(
    project_id: int,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, state, _ch_label, inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    return _build_rows_payload(db, project, state, inputs_ci, batch)


@router.get("/download")
def download_project_inputs(
    project_id: int,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, ch_label, inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    if not inputs_ci:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inputs folder not found.")

    fmt = file_naming.get_format_for_project(db, project)
    job_folder = file_naming.render_job_folder(fmt.rule if fmt else None, project)
    suffix = f"_Batch{batch}_Inputs.zip" if batch and int(batch) > 1 else "_Inputs.zip"
    zip_name = f"{job_folder}{suffix}"

    effective_batch = int(batch) if (batch and int(batch) >= 1) else 1
    draft_fids = [
        int(r["file_id"]) for r in (_state.get("draft") or [])
        if isinstance(r, dict) and r.get("file_id") is not None
    ]
    q = db.query(models.File).filter(models.File.chapter_id == inputs_ci.id)
    if draft_fids:
        q = q.filter(models.File.id.in_(draft_fids))
    files = q.all()
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            if f.path and os.path.exists(f.path):
                arc = f"{job_folder}/{f.filename}"
                zf.write(f.path, arcname=arc)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition(zip_name),
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/upload-updated")
async def upload_updated_inputs(
    project_id: int,
    batch: Optional[int] = Query(None),
    files: list[UploadFile] = FastAPIFile(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, state, ch_label, inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    if not inputs_ci:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inputs folder not found.")

    effective_batch = int(batch) if (batch and int(batch) >= 1) else 1
    batch_folder = state.get("folder") or f"batch{effective_batch}"
    draft_fids = [
        int(r["file_id"]) for r in (state.get("draft") or [])
        if isinstance(r, dict) and r.get("file_id") is not None
    ]
    q = db.query(models.File).filter(models.File.chapter_id == inputs_ci.id)
    if draft_fids:
        q = q.filter(models.File.id.in_(draft_fids))
    input_files = q.all()
    if not draft_fids and (effective_batch > 1 or state.get("source_path")):
        # Nothing in this batch yet: don't match against other batches' files in the shared Inputs folder.
        input_files = [f for f in input_files if f"/{batch_folder}/" in (f.path or "").replace("\\", "/")]
    temp_dir, extracted = ma_intake._iter_extracted_uploads(files)

    client_folder = project.client_name or "unknown"
    project_code = project.project_code or project.code
    staging_root = os.path.join(file_service.UPLOAD_DIR, client_folder, project_code, "Inputs", batch_folder, "_staging")
    os.makedirs(staging_root, exist_ok=True)

    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    now_iso = stage_service.utc_now().isoformat()
    actor_disp = _user_display(viewer) or viewer.username

    try:
        draft_updates: dict[int, dict[str, Any]] = {}
        for _rel_path, src_path in extracted:
            up_name = os.path.basename(src_path)
            hit = file_naming.match_updated(up_name, input_files)
            if hit is not None:
                base_dir = os.path.dirname(hit.path) if hit.path else os.path.join(
                    file_service.UPLOAD_DIR, client_folder, project_code, ch_label, "Manuscript"
                )
                version_service.archive_existing_file(
                    db,
                    existing_file=hit,
                    base_path=base_dir,
                    uploaded_by_id=viewer.id,
                    reason="MA updated upload",
                )
                dest_dir = os.path.dirname(hit.path) if hit.path else base_dir
                os.makedirs(dest_dir, exist_ok=True)
                dest_path = os.path.join(dest_dir, up_name)
                shutil.copy2(src_path, dest_path)
                hit.version = (hit.version or 1) + 1
                hit.filename = up_name
                hit.file_type = Path(up_name).suffix.lstrip(".").lower() or hit.file_type
                hit.path = dest_path
                hit.uploaded_by_id = viewer.id
                hit.uploaded_at = now_ist_naive()

                draft_updates[hit.id] = {
                    "status": "updated",
                    "updated_by": actor_disp,
                    "updated_at": now_iso,
                }
                matched.append({
                    "uploaded_name": up_name,
                    "file_id": hit.id,
                    "matched_filename": hit.filename,
                    "version": hit.version,
                })
            else:
                token = str(uuid.uuid4())
                staged_dir = os.path.join(staging_root, token)
                os.makedirs(staged_dir, exist_ok=True)
                staged_path = os.path.join(staged_dir, up_name)
                shutil.copy2(src_path, staged_path)
                unmatched.append({"name": up_name, "staging_id": token})

        if draft_updates:
            def _apply(st: dict[str, Any]):
                draft = [dict(r) for r in (st.get("draft") or [])]
                for r in draft:
                    if r.get("file_id") in draft_updates:
                        r.update(draft_updates[r["file_id"]])
                st["draft"] = draft

            _save_batch_state(project, batch, _apply)
        db.commit()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if not input_files and unmatched:
        # Empty folder (PM gave a path): these are the fresh inputs, nothing to match them against.
        res = resolve_unmatched_inputs(
            project_id,
            [ResolveItem(name=u["name"], action="new", staging_id=u["staging_id"]) for u in unmatched],
            batch=batch, db=db, user=viewer,
        )
        return {"matched": [], "unmatched": [], "added": res.get("added", 0)}
    return {"matched": matched, "unmatched": unmatched}


class ResolveItem(BaseModel):
    name: str
    action: str  # "new" | "replace"
    file_id: Optional[int] = None
    staging_id: Optional[str] = None


@router.post("/resolve")
def resolve_unmatched_inputs(
    project_id: int,
    items: list[ResolveItem],
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, ch_label, inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    if not inputs_ci:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Inputs folder not found.")

    effective_batch = int(batch) if (batch and int(batch) >= 1) else 1
    batch_folder = _state.get("folder") or f"batch{effective_batch}"
    client_folder = project.client_name or "unknown"
    project_code = project.project_code or project.code
    inputs_root = os.path.join(file_service.UPLOAD_DIR, client_folder, project_code, "Inputs", batch_folder)
    staging_root = os.path.join(inputs_root, "_staging")
    now_iso = stage_service.utc_now().isoformat()
    actor_disp = _user_display(viewer) or viewer.username

    added_entries: list[dict[str, Any]] = []
    updated_entries: dict[int, dict[str, Any]] = {}

    for item in items:
        staged_path = None
        if item.staging_id:
            cand = os.path.join(staging_root, item.staging_id, os.path.basename(item.name))
            if os.path.exists(cand):
                staged_path = cand
        if not staged_path and os.path.exists(staging_root):
            for root, _, fns in os.walk(staging_root):
                if os.path.basename(item.name) in fns:
                    staged_path = os.path.join(root, os.path.basename(item.name))
                    break

        fname = os.path.basename(item.name)
        if item.action == "replace":
            if not item.file_id:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="file_id required for replace.")
            target = db.query(models.File).filter(models.File.id == item.file_id, models.File.chapter_id == inputs_ci.id).first()
            if not target:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Target input file {item.file_id} not found.")
            base_dir = os.path.dirname(target.path) if target.path else os.path.join(inputs_root, "Manuscript")
            version_service.archive_existing_file(
                db, existing_file=target, base_path=base_dir, uploaded_by_id=viewer.id, reason="MA replace"
            )
            os.makedirs(base_dir, exist_ok=True)
            dest_path = os.path.join(base_dir, fname)
            if staged_path and os.path.exists(staged_path):
                shutil.move(staged_path, dest_path)
            else:
                with open(dest_path, "wb") as out:
                    out.write(b"")
            target.version = (target.version or 1) + 1
            target.filename = fname
            target.file_type = Path(fname).suffix.lstrip(".").lower() or target.file_type
            target.path = dest_path
            target.uploaded_by_id = viewer.id
            target.uploaded_at = now_ist_naive()
            updated_entries[target.id] = {"status": "updated", "updated_by": actor_disp, "updated_at": now_iso}
        elif item.action == "new":
            fmt = file_naming.get_format_for_project(db, project)
            guess = file_naming.classify_input(fname, rule=fmt.rule if fmt else None)
            disk_cat = ma_intake._category_disk_folder(guess["type"])
            folder_id = ma_intake._ensure_chapter_folder_path(
                db,
                project_id=project.id,
                chapter_id=inputs_ci.id,
                category=disk_cat,
                rel_dir="",
                batch_folder=batch_folder,
            )
            dest_dir = os.path.join(inputs_root, disk_cat)
            os.makedirs(dest_dir, exist_ok=True)
            dest_path = os.path.join(dest_dir, fname)
            if staged_path and os.path.exists(staged_path):
                shutil.move(staged_path, dest_path)
            else:
                with open(dest_path, "wb") as out:
                    out.write(b"")
            db_file = models.File(
                project_id=project.id,
                chapter_id=inputs_ci.id,
                filename=fname,
                file_type=Path(fname).suffix.lstrip(".").lower() or "dat",
                category="Input",
                path=dest_path,
                version=1,
                is_original=True,
                folder_id=folder_id,
                uploaded_by_id=viewer.id,
                uploaded_at=now_ist_naive(),
            )
            db.add(db_file)
            db.flush()
            added_entries.append({
                "file_id": db_file.id,
                "original_filename": fname,
                "disk_category": disk_cat,
                "status": "new",
                "updated_by": actor_disp,
                "updated_at": now_iso,
                "not_needed": False,
                "type": guess["type"],
                "part": guess["part"],
                "nn": guess["nn"],
                "letter": guess["letter"],
                "fig": guess["fig"],
                "new_name": "",
            })
        else:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid resolve action: {item.action!r}")

    def _apply(st: dict[str, Any]):
        draft = [dict(r) for r in (st.get("draft") or [])]
        for r in draft:
            if r.get("file_id") in updated_entries:
                r.update(updated_entries[r["file_id"]])
        draft.extend(added_entries)
        st["draft"] = draft

    _save_batch_state(project, batch, _apply)
    db.commit()
    return {"resolved": len(items), "added": len(added_entries), "replaced": len(updated_entries)}


class PatchInputPayload(BaseModel):
    not_needed: bool


@router.patch("/{file_id}")
def patch_input_file(
    project_id: int,
    file_id: int,
    payload: PatchInputPayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, _ch_label, _inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )

    def _apply(st: dict[str, Any]):
        draft = [dict(r) for r in (st.get("draft") or [])]
        found = False
        for r in draft:
            if r.get("file_id") == file_id:
                r["not_needed"] = payload.not_needed
                found = True
        if not found:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Input row not found.")
        st["draft"] = draft

    _save_batch_state(project, batch, _apply)
    db.commit()
    return {"file_id": file_id, "not_needed": payload.not_needed}


class StepPayload(BaseModel):
    step: str


@router.post("/step")
def set_inputs_step(
    project_id: int,
    payload: StepPayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, _ch_label, _inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    if payload.step not in {"analysis", "prepare"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Step must be 'analysis' or 'prepare'.")
    if payload.step == "prepare":
        ma_intake.ensure_previous_batch_done(project, batch)

    def _apply(st: dict[str, Any]):
        st["step"] = payload.step
        if payload.step == "prepare":
            st["analysis_done_at"] = stage_service.utc_now().isoformat()
            st["analysis_done_by"] = viewer.username

    _save_batch_state(project, batch, _apply)
    db.commit()
    return {"step": payload.step}


class DraftRowPayload(BaseModel):
    file_id: int
    type: str = "Manuscript"
    part: str = "CH"
    nn: str = ""
    letter: str = ""
    fig: str = ""
    new_name: str = ""
    not_needed: bool = False
    article_author: str = ""
    article_type: str = ""
    doi: str = ""


class DraftSavePayload(BaseModel):
    rows: list[DraftRowPayload] = Field(default_factory=list)


def _merge_draft(db: Session, current: Any, by_id: dict, inputs_ci: Optional[ChapterInfo]) -> list[dict[str, Any]]:
    """Apply edited rows to the batch draft.

    Files listed straight from the Inputs folder are not in the draft yet; they are added here
    so their edits (Part, No., name) are not dropped and re-guessed as "CH".
    """
    draft: list[dict[str, Any]] = []
    for r in (current or []):
        if not isinstance(r, dict):
            continue
        row = dict(r)
        patch = by_id.get(row.get("file_id"))
        if patch:
            row.update(patch.model_dump())
        draft.append(row)
    known = {r.get("file_id") for r in draft}
    extra_ids = [fid for fid in by_id if fid not in known]
    if extra_ids and inputs_ci:
        for f in db.query(models.File).filter(models.File.id.in_(extra_ids), models.File.chapter_id == inputs_ci.id).all():
            draft.append({"original_filename": f.filename, "status": "original", **by_id[f.id].model_dump()})
    return draft


@router.put("/draft")
def save_inputs_draft(
    project_id: int,
    payload: DraftSavePayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, _ch_label, inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    by_id = {r.file_id: r for r in payload.rows}

    def _apply(st: dict[str, Any]):
        st["draft"] = _merge_draft(db, st.get("draft"), by_id, inputs_ci)

    _save_batch_state(project, batch, _apply)
    db.commit()
    return {"saved": len(payload.rows)}


@router.post("/preview")
def preview_inputs_draft(
    project_id: int,
    payload: DraftSavePayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Suggested names + validation for unsaved edits. Saves nothing.

    A row sent with an empty ``new_name`` gets the suggestion for its (new) type/part/number,
    so changing Part re-names the file instead of keeping the old suggestion.
    """
    viewer = _require_user(user)
    project, state, _ch_label, inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    by_id = {r.file_id: r for r in payload.rows}
    draft = _merge_draft(db, state.get("draft"), by_id, inputs_ci)
    return _build_rows_payload(db, project, {**state, "draft": draft}, inputs_ci, batch)


class CreateChaptersPayload(BaseModel):
    rows: Optional[list[DraftRowPayload]] = None


@router.post("/create-chapters")
def create_chapters_from_inputs(
    project_id: int,
    payload: Optional[CreateChaptersPayload] = None,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, state, _ch_label, inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    ma_intake.ensure_previous_batch_done(project, batch)
    if (state.get("step") or "analysis") != "prepare":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Create chapters is only allowed in step 'prepare'.",
        )

    if payload and payload.rows:
        by_id = {r.file_id: r for r in payload.rows}

        def _apply(st: dict[str, Any]):
            st["draft"] = _merge_draft(db, st.get("draft"), by_id, inputs_ci)

        _save_batch_state(project, batch, _apply)
        db.flush()
        state, _ = ma_intake.inputs_batch_state(project, batch)

    built = _build_rows_payload(db, project, state, inputs_ci, batch)
    if built["errors"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="; ".join(built["errors"]),
        )

    file_ids = [r["file_id"] for r in built["files"]]
    files_map = {
        f.id: f
        for f in (db.query(models.File).filter(models.File.id.in_(file_ids)).all() if file_ids else [])
    }

    rows_for_creation = []
    for r in built["files"]:
        f = files_map.get(r["file_id"])
        if not f:
            continue
        rows_for_creation.append({
            **r,
            "file_record": f,
        })

    result = ma_intake.create_chapters_from_files(
        db,
        project,
        rows_for_creation,
        viewer_id=viewer.id,
        upload_dir=file_service.UPLOAD_DIR,
        source_mode="ma_inputs",
        inputs_chapter_id=inputs_ci.id if inputs_ci else None,
        batch_no=batch if (batch and int(batch) >= 1) else 1,
    )
    db.commit()
    return result


class AssignInputsPayload(BaseModel):
    assignee: Optional[str] = None
    qa_assignee: Optional[str] = None


@router.get("/assignable")
def list_assignable_ma_people(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    _load_project_and_access(db, project_id, viewer)
    from app.domains.workflow import workspace_tasks
    return {"people": workspace_tasks._stage_people(db, "Manuscript Analysis")}


@router.post("/assign")
def assign_inputs_batch(
    project_id: int,
    payload: AssignInputsPayload,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, ch_label, inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, require_manage=True, batch=batch
    )
    effective_batch = int(batch) if (batch and int(batch) >= 1) else 1
    assignee = (payload.assignee or "").strip() or None
    qa_assignee = (payload.qa_assignee or "").strip() or None
    if assignee:
        person = stage_service.validate_assignee(db, assignee)
        stage_service.ensure_role_allowed(db, person, "Manuscript Analysis")

    from app.domains.workflow import custody
    now = stage_service.utc_now()
    sd = stage_service.get_detail(db, project.project_code, ch_label, "Manuscript Analysis")
    if sd:
        before = custody.effective_custody(sd)
        old_assignee = sd.assignee_name
        sd.assignee_name = assignee
        if qa_assignee is not None or not assignee:
            sd.qa_assignee = qa_assignee if assignee else None
        if assignee and not sd.actual_start_date:
            sd.actual_start_date = now
        after = custody.IN_PROGRESS if assignee else custody.UNASSIGNED
        custody.set_status(sd, after)
        sd.assigned_by = viewer.username if assignee else sd.assigned_by
        custody.record_event(
            sd,
            "assign" if assignee else "unassign",
            viewer.username,
            from_status=before,
            to_status=after,
            extra={"assignee": assignee, "previous_assignee": old_assignee, "batch_no": effective_batch},
            at=now,
        )

    def _apply(st: dict[str, Any]):
        st["assignee"] = assignee
        if qa_assignee is not None or not assignee:
            st["qa_assignee"] = qa_assignee if assignee else None

    _save_batch_state(project, effective_batch, _apply)

    if inputs_ci:
        batches = ma_intake.list_ma_batches(project)
        open_batches = [b for b in batches if b.get("step") != "done"]
        if open_batches and open_batches[0]["batch_no"] == effective_batch:
            inputs_ci.current_assignee_name = assignee

    db.commit()
    return {
        "batch": effective_batch,
        "assignee": assignee,
        "qa_assignee": qa_assignee,
        "batches": ma_intake.list_ma_batches(project),
    }


@router.post("/send")
def send_inputs_to_ma(
    project_id: int,
    background_tasks: BackgroundTasks,
    path: Optional[str] = Form(None),
    note: Optional[str] = Form(None),
    ma_due: Optional[str] = Form(None),
    parallel_stages: Optional[str] = Form(None),   # JSON list of the parallel stages kept ticked; omitted = all
    files: Optional[list[UploadFile]] = FastAPIFile(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """PM → MA team: upload the manuscript files or give the path where they are (shown as instructions; the
    system never reads the share). Creates Inputs/batch{N} (empty when only a path is given) and the MA task,
    and emails the MA team with the path and note."""
    from app.domains.workflow.api_v1 import queue_ma_triggered_email
    from app.services import project_intake

    viewer = _require_user(user)
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if not access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the project's PM can send the manuscript to the MA team.")

    uploads = [f for f in (files or []) if f and f.filename]
    path = (path or "").strip() or None
    note = (note or "").strip() or None
    if not uploads and not path:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Upload the files or give the path to them.")
    open_batch = next((b for b in ma_intake.list_ma_batches(project) if b.get("step") != "done"), None)
    if open_batch:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"{stage_service.batch_display(open_batch['batch_no'])} is still with the MA team.")

    ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
    res = ma_intake.ingest_ma_batch(
        db, project, uploads=uploads, ma_due_str=ma_due, uploaded_by_id=viewer.id, actor_username=viewer.username,
        parallel_stages=_parse_stage_list(parallel_stages),
    )
    batch_no = int(res["batch_no"])
    file_count = len(res.get("files") or [])

    def _apply(st: dict[str, Any]):
        st["source_path"] = path
        st["note"] = note
        st["sent_by"] = viewer.username
    _save_batch_state(project, batch_no, _apply)
    inputs_ci = res.get("inputs_chapter")
    if inputs_ci is not None:
        inputs_ci.input_path = path
        inputs_ci.input_note = note
    due_iso = res["ma_due"].date().isoformat() if res.get("ma_due") else ma_due
    project_intake.mark_sent(project, by=viewer.username, path=path, note=note, due=due_iso, batch=batch_no,
                             file_count=file_count)
    db.commit()

    queue_ma_triggered_email(background_tasks, project.id, batch_no=batch_no, file_count=file_count,
                             ma_due=due_iso, triggered_by=viewer.username)
    return {
        "batch_no": batch_no,
        "folder": res.get("batch_folder"),
        "file_count": file_count,
        "path": path,
        "note": note,
        "due": due_iso,
        "intake": project_intake.get_intake(project),
        "parallel_stages": [{k: s.get(k) for k in ("stage", "kind", "owner", "due")} for s in res.get("parallel_stages") or []],
    }


class CompleteIn(BaseModel):
    no_queries: bool = False     # Step ③: "No queries for this batch" ticked


@router.post("/complete")
def complete_project_inputs(
    project_id: int,
    batch: Optional[int] = Query(None),
    body: Optional[CompleteIn] = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, state, _ch_label, _inputs_ci = _load_project_and_access(
        db, project_id, viewer, require_open=True, batch=batch
    )
    from app.services import ma_queries
    ma_queries.ensure_checked(db, project, bool(body and body.no_queries))
    batch_no = int(batch) if (batch and int(batch) >= 1) else 1
    if _art_mode(project, batch_no) == "batch":
        ma_intake.ensure_previous_batch_done(project, batch_no)
        _create_batch_art_chapters(db, project, state, batch)
    return ma_intake.complete_inputs_task(
        db,
        project,
        batch_no=batch if (batch and int(batch) > 1) else None,
        actor_username=viewer.username,
        send_mail=True,
    )


# ── Step ③ Queries (Query Form rows raised from MA's form row) ──────────────────────────────────

@router.get("/ma-queries")
def get_ma_queries(
    project_id: int,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    project, _state, _ch_label, _inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    from app.services import ma_queries
    return ma_queries.payload(db, project)


@router.post("/ma-queries/send")
def send_new_ma_queries(
    project_id: int,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """After MA is complete: send the MA queries not mailed yet to the PM (short mail)."""
    viewer = _require_user(user)
    project, _state, _ch_label, _inputs_ci = _load_project_and_access(db, project_id, viewer, batch=batch)
    from app.services import ma_queries
    return ma_queries.send_new_queries_mail(db, project, viewer.username)



# ── Stages in parallel with MA on the same input files: CE assessment, Art Analysis (app/services/parallel_stages.py)

def _parse_stage_list(raw: Optional[str]) -> Optional[list[str]]:
    """Form value: a JSON list (or comma list) of the parallel stages the PM kept ticked; omitted = all."""
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return []
    try:
        import json
        val = json.loads(raw)
        if isinstance(val, list):
            return [str(v) for v in val]
    except ValueError:
        pass
    return [p.strip() for p in raw.split(",") if p.strip()]


class ParallelSaveIn(BaseModel):
    files: Optional[dict[str, dict[str, Any]]] = None    # {file_id: {level, pages, notes}}
    summary: Optional[dict[str, Any]] = None             # {level, language, pages_per_day, style, art_count, queries, notes}


def _par_project(db: Session, project_id: int) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return project


def _par_can_edit(db: Session, viewer, project: Project, b: int, stage: str) -> bool:
    """The stage's owner (or its manager), the task's assignee, or an Admin."""
    from app.services import parallel_stages as par
    st = par.get_state(project, b, stage) or {}
    sd = stage_service.get_detail(db, project.project_code, "Inputs" if b == 1 else f"Inputs B{b}", stage)
    return bool(
        access.is_admin(viewer)
        or access.can_manage_row(db, viewer, stage, project.project_code, project.division_code)
        or (st.get("owner") and st.get("owner") == viewer.username)
        or (sd is not None and sd.assignee_name == viewer.username)
    )


def _par_access(db: Session, project_id: int, viewer, batch: Optional[int], stage: Optional[str] = None,
                *, write: bool = False):
    """Read: the PM, MA managers, and anyone who can edit one of the batch's parallel stages. Write: see
    _par_can_edit for that stage."""
    from app.services import parallel_stages as par
    project = _par_project(db, project_id)
    b = int(batch) if (batch and int(batch) >= 1) else 1
    if stage is not None and not par.get_state(project, b, stage):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"No {stage} for this batch.")
    if write:
        if not _par_can_edit(db, viewer, project, b, stage or ""):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Only the {stage} owner can change it.")
        return project, b
    names = [stage] if stage else list(par.batch_states(project, b))
    ok = (access.is_user_project_pm(db, viewer, project.project_code)
          or access.can_manage_row(db, viewer, "Manuscript Analysis", project.project_code, project.division_code)
          or any(_par_can_edit(db, viewer, project, b, n) for n in names))
    if not ok:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to these inputs.")
    return project, b


@router.get("/parallel")
def get_parallel_stages(
    project_id: int,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """This batch's parallel stages (with each one's form), and the client's set-up stages (for the send box)."""
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project = _par_project(db, project_id)
    b = int(batch) if (batch and int(batch) >= 1) else 1
    # Only the Project launch gets them: nothing to offer once its inputs were sent, or for later batches
    launch_sent = bool(ma_intake.list_ma_batches(project))
    available = [] if (b != 1 or launch_sent) else [
        {"stage": s.stage_name, "kind": par.kind_of(s.stage_name), "owner": par.owner_of(db, project, s)}
        for s in par.stages_for(db, project)]
    if not par.batch_states(project, b):
        # Nothing started yet: only who would get it (PM's send box)
        if not (access.is_admin(viewer) or access.is_user_project_pm(db, viewer, project.project_code)
                or access.can_send_inputs(db, viewer, project)):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to these inputs.")
        return {"batch_no": b, "stages": [], "available": available}
    _par_access(db, project_id, viewer, b)
    stages = [{**par.view(db, project, b, n), "can_edit": _par_can_edit(db, viewer, project, b, n),
               "can_assign": _par_can_assign(db, viewer, project, b, n)}
              for n in par.batch_states(project, b)]
    return {"batch_no": b, "stages": stages, "available": available}


class ParallelAssignIn(BaseModel):
    assignee: Optional[str] = None


def _par_can_assign(db: Session, viewer, project: Project, b: int, stage: str) -> bool:
    """Admin, the project's PM, the stage's owner / manager (like the MA batch's Assigned box)."""
    from app.services import parallel_stages as par
    st = par.get_state(project, b, stage) or {}
    return bool(
        access.is_admin(viewer)
        or access.is_user_project_pm(db, viewer, project.project_code)
        or access.can_manage_row(db, viewer, stage, project.project_code, project.division_code)
        or (st.get("owner") and st.get("owner") == viewer.username)
    )


@router.get("/parallel/{stage}/assignable")
def list_parallel_assignable(
    project_id: int,
    stage: str,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """The stage's team (its Stage Management roles), lightest open load first."""
    viewer = _require_user(user)
    _par_access(db, project_id, viewer, batch, stage)
    from app.domains.workflow import workspace_tasks
    return {"people": workspace_tasks._stage_people(db, stage)}


@router.post("/parallel/{stage}/assign")
def assign_parallel_stage(
    project_id: int,
    stage: str,
    payload: ParallelAssignIn,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage)
    if not _par_can_assign(db, viewer, project, b, stage):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Only the {stage} owner can assign it.")
    par.assign(db, project, b, stage, assignee=payload.assignee, actor=viewer.username)
    db.commit()
    return {**par.view(db, project, b, stage), "can_edit": _par_can_edit(db, viewer, project, b, stage),
            "can_assign": True}


@router.put("/parallel/{stage}")
def save_parallel_stage(
    project_id: int,
    stage: str,
    payload: ParallelSaveIn,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage, write=True)
    par.save_draft(project, b, stage, files=payload.files, summary=payload.summary, actor=viewer.username)
    db.commit()
    return {**par.view(db, project, b, stage), "can_edit": True}


@router.post("/parallel/{stage}/complete")
def complete_parallel_stage(
    project_id: int,
    stage: str,
    payload: Optional[ParallelSaveIn] = None,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage, write=True)
    if payload and (payload.files is not None or payload.summary is not None):
        par.save_draft(project, b, stage, files=payload.files, summary=payload.summary, actor=viewer.username)
    res = par.complete(db, project, b, stage, actor=viewer.username)
    return {**par.view(db, project, b, stage), "can_edit": True, "mailed": res.get("mailed")}


@router.post("/parallel/{stage}/attachments")
def upload_parallel_attachment(
    project_id: int,
    stage: str,
    file: UploadFile = FastAPIFile(...),
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Style sheet / edited sample / art log: saved in Project Input/batchN/Assessments/<stage>/."""
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage, write=True)
    name = os.path.basename((file.filename or "").replace("\\", "/")).strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="File name missing.")
    folder = par.attachment_dir(project, b, stage)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, name)
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)
    par.add_attachment(project, b, stage, name=name, path=dest, actor=viewer.username)
    db.commit()
    return {**par.view(db, project, b, stage), "can_edit": True}


@router.get("/parallel/{stage}/attachments/{name}")
def download_parallel_attachment(
    project_id: int,
    stage: str,
    name: str,
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage)
    att = next((a for a in (par.get_state(project, b, stage) or {}).get("attachments") or [] if a.get("name") == name), None)
    if not att or not os.path.exists(att.get("path") or ""):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
    return StreamingResponse(open(att["path"], "rb"), media_type="application/octet-stream",
                             headers={"Content-Disposition": content_disposition(name),
                                      "Access-Control-Expose-Headers": "Content-Disposition"})


@router.get("/parallel/{stage}/download")
def download_parallel_files(
    project_id: int,
    stage: str,
    file_id: Optional[int] = Query(None),
    batch: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """One file (file_id) or all this stage's files as a zip: the same files MA has."""
    viewer = _require_user(user)
    from app.services import parallel_stages as par
    project, b = _par_access(db, project_id, viewer, batch, stage)
    kind = (par.get_state(project, b, stage) or {}).get("kind") or par.kind_of(stage)
    ids = [f["file_id"] for f in par.batch_files(db, project, b, kind)]
    if file_id is not None:
        if file_id not in ids:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
        ids = [file_id]
    rows = [r for r in db.query(models.File).filter(models.File.id.in_(ids or [-1])).all()
            if r.path and os.path.exists(r.path)]
    if file_id is not None:
        if not rows:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
        return StreamingResponse(open(rows[0].path, "rb"), media_type="application/octet-stream",
                                 headers={"Content-Disposition": content_disposition(rows[0].filename),
                                          "Access-Control-Expose-Headers": "Content-Disposition"})
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            zf.write(r.path, arcname=r.filename)
    buf.seek(0)
    tag = re.sub(r"[^A-Za-z0-9]+", "_", stage).strip("_")
    zip_name = f"{project.project_code}_{'Batch' + str(b) + '_' if b > 1 else ''}{tag}_files.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": content_disposition(zip_name),
                                      "Access-Control-Expose-Headers": "Content-Disposition"})
