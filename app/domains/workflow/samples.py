"""Client samples: a Sample track linked to a chapter (like Art), each sample on its own client sample workflow.

  "Ch 01 - Sample" belongs to Chapter 01, "Book - Sample" to the whole book (stage_service.chapter_track).
  Sample workflows are WorkflowMaster rows with track = 'sample', mapped to the client's division (division_codes).
  The sample's workflow is stored on its own ChapterInfo.workflow — never the project's track default.

Trial projects (projects.kind = "trial") are sample jobs before the book is awarded; convert_to_production turns
one into a production project and creates the manuscript chapters its samples are for.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo, WorkflowMaster
from app.domains.workflow.stage_edits import chain

KINDS = ("production", "trial")


def _bad(msg: str, code: int = 422):  # 422 Unprocessable (name differs across Starlette versions)
    raise HTTPException(status_code=code, detail=msg)


def project_kind(project) -> str:
    k = (getattr(project, "kind", None) or "production").strip().lower()
    return k if k in KINDS else "production"


def _mapped(row: WorkflowMaster, division: Optional[str]) -> bool:
    divs = {str(d).strip().lower() for d in (row.division_codes or []) if d and str(d).strip()}
    return not divs or (division or "").strip().lower() in divs


def sample_workflows(db: Session, project) -> list[dict]:
    """This client's sample workflows (track = 'sample', active, not a project copy), with their stages in order."""
    rows = db.execute(select(WorkflowMaster).where(WorkflowMaster.track == "sample",
                                                   WorkflowMaster.project_code.is_(None))).scalars().all()
    names: list[str] = []
    for r in rows:
        if r.active_status is not False and _mapped(r, project.division_code) and r.workflow_name not in names:
            names.append(r.workflow_name)
    return [{"name": n, "stages": chain(db, n)} for n in sorted(names, key=str.lower)]


def sample_chapters(db: Session, project_code: str) -> list[ChapterInfo]:
    cis = db.execute(select(ChapterInfo).where(ChapterInfo.project == project_code)).scalars().all()
    return sorted([c for c in cis if stage_service.chapter_track(c.chapters) == "sample"],
                  key=lambda c: stage_service.chapter_sort_key(c.chapters))


def check_sample_workflow(db: Session, project, workflow: Optional[str]) -> str:
    """The workflow, if it is one of this client's sample workflows (Workflow Management, Track = Sample); else 422."""
    wf = (workflow or "").strip()
    if not wf:
        _bad("Choose the Sample workflow.")
    if wf not in {w["name"] for w in sample_workflows(db, project)}:
        _bad(f"{wf!r} is not a sample workflow of this client. Create one in Workflow Management with Track = Sample.")
    return wf


def _planned_labels(db: Session, project_code: str) -> set[str]:
    from app.domains.workflow.models import StageDetail
    return {c for (c,) in db.execute(select(StageDetail.chapters).where(StageDetail.project == project_code)).all()}


def set_sample_workflow(db: Session, project, *, workflow: str, chapters: Optional[list[str]] = None,
                        actor: str) -> dict:
    """Samples come in through Inputs → MA → chapter mapping like chapters; the PM chooses their workflow.

    chapters None → the project's Sample workflow (track_workflows["sample"]) and every sample not planned yet;
    chapters given → only those samples (a book needing two kinds of sample). Planned samples never change here
    (that is Edit stages)."""
    wf = check_sample_workflow(db, project, workflow)
    planned = _planned_labels(db, project.project_code)
    samples = sample_chapters(db, project.project_code)
    if chapters is not None:
        want = {str(c).strip() for c in chapters if str(c).strip()}
        unknown = want - {s.chapters for s in samples}
        if unknown:
            _bad(f"Not a sample of this project: {', '.join(sorted(unknown))}.")
        samples = [s for s in samples if s.chapters in want]
        locked = [s.chapters for s in samples if s.chapters in planned]
        if locked:
            _bad(f"{', '.join(locked)} already planned — use Edit stages to change it.", status.HTTP_409_CONFLICT)
    first = chain(db, wf)
    changed = []
    for s in samples:
        if s.chapters in planned:
            continue
        s.workflow = wf
        s.stage_name = first[0] if first else s.stage_name
        changed.append(s.chapters)
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    if chapters is None:
        tw = dict(fd.get("track_workflows") or {}) if isinstance(fd.get("track_workflows"), dict) else {}
        tw["sample"] = wf
        fd["track_workflows"] = tw
    hist = list(fd.get("workflow_history") or [])
    hist.append({"tracks": {"sample": wf}, "chapters": changed, "changed_by": actor,
                 "timestamp": datetime.now(timezone.utc).isoformat()})
    fd["workflow_history"] = hist
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()
    return {"workflow": wf, "chapters": changed}


def add_sample(db: Session, project, *, chapter: Optional[str], workflow: str, due: Optional[date],
               title: Optional[str], actor: str, upload_dir: str) -> ChapterInfo:
    """Create "Ch NN - Sample" on `workflow` and plan its stages now (samples don't wait for the Planning page)."""
    from app.domains.chapters import service as chapter_service
    from app.routers.api_v2 import _ensure_workflow_stage_details_for_chapter

    try:
        label = stage_service.sample_label(chapter)
    except ValueError as exc:
        _bad(str(exc))
    wf = check_sample_workflow(db, project, workflow)
    if db.execute(select(ChapterInfo.id).where(ChapterInfo.project == project.project_code,
                                               ChapterInfo.chapters == label)).first():
        _bad(f"{label} already exists.", status.HTTP_409_CONFLICT)
    if project_kind(project) == "production" and label != "Book - Sample":
        no = stage_service.linked_chapter(label)
        has = {c.chapters.zfill(2) for c in db.execute(select(ChapterInfo).where(
               ChapterInfo.project == project.project_code)).scalars()
               if c.chapters and c.chapters.isdigit() and stage_service.chapter_track(c.chapters) == "manuscript"}
        if has and no not in has:
            _bad(f"This book has no Chapter {no}. Pick one of its chapters, or Whole book.")

    res = chapter_service.create_chapter(db, project_id=project.id, number=label,
                                         title=(title or "").strip() or f"{label}", upload_dir=upload_dir,
                                         status="In-progress", workflow_name=wf)
    ci = res["chapter"]
    due_utc = None
    if due:
        from app.services import tat_replan
        due_utc = tat_replan.at_local(due)
        ci.due_date = due_utc
    _ensure_workflow_stage_details_for_chapter(db, project, ci, workflow_name=wf, due_utc=due_utc,
                                               actor_username=actor)
    db.refresh(ci)
    return ci


def create_trial(db: Session, *, actor_user, data: dict, upload_dir: str):
    """A trial project (sample job before the book is awarded). Only the project is created: the samples come in
    like chapters — Inputs → MA team → chapter mapping (Type = Sample) → Step A (Sample workflow) → Planning."""
    from app.domains.clients.models import Client
    from app.domains.projects import service as project_service
    from app.domains.projects.models import Project

    code = (data.get("code") or "").strip()
    if not code:
        _bad("Give the project code.")
    if db.execute(select(Project.id).where(Project.project_code == code)).first():
        _bad(f"Project {code} already exists.", status.HTTP_409_CONFLICT)
    client = db.get(Client, data.get("client_id")) if data.get("client_id") else None
    if client is None:
        _bad("Choose the client.")
    division = (client.division or "").strip() or None

    # Same folders as any project; no chapters yet; Planning like an MA-first project waiting for inputs.
    project = project_service.create_project_with_initial_files(
        db, code=code, title=(data.get("title") or "").strip() or code, client_name=client.company,
        xml_standard="N/A", chapter_count=0, files=None, upload_dir=upload_dir,
        uploaded_by_id=getattr(actor_user, "id", None), skip_planning=True)
    project.client_id = client.id
    project.division_code = division
    project.author_name = (data.get("author_name") or "").strip() or None
    project.project_manager = (data.get("project_manager") or "").strip() or getattr(actor_user, "username", None)
    project.priority = project.priority or "Normal"
    project.kind = "trial"
    project.status = "Planning"
    due = data.get("due_date")
    if due:
        from app.services import tat_replan
        project.due_date = tat_replan.at_local(due)
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    fd["trial"] = {"created_by": getattr(actor_user, "username", None),
                   "created_at": datetime.now(timezone.utc).isoformat()}
    fd.setdefault("ma_first", {"enabled": True, "step": "done", "due": None, "draft": [], "batches": {}})
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()
    db.refresh(project)
    return project


def convert_to_production(db: Session, project, *, actor: str, upload_dir: str) -> dict:
    """Trial → production (the client awarded the book): kind = production; status, plan and samples stay.
    The live chapters then come in like any batch — Inputs → MA team → chapter mapping → Planning."""
    if project_kind(project) != "trial":
        _bad("Only a trial project can be converted.", status.HTTP_409_CONFLICT)
    project.kind = "production"
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    trial = dict(fd.get("trial") or {})
    trial.update({"converted_by": actor, "converted_at": datetime.now(timezone.utc).isoformat()})
    fd["trial"] = trial
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()
    db.refresh(project)
    return {"created_chapters": []}
