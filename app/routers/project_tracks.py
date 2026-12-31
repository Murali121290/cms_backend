"""/api/v2 — samples, trial projects, and adding / removing stages after the plan is approved.

  GET  /projects/{id}/sample-workflows          this client's sample workflows (Workflow Management, Track = Sample)
  PUT  /projects/{id}/sample-workflow           the PM's Sample workflow (all unplanned samples, or chosen ones)
  POST /projects/{id}/samples                   (no UI) add "Ch NN - Sample" directly — samples come in through MA
  POST /projects/trial                          a trial project (sample job before the book is awarded)
  POST /projects/{id}/convert-to-production     trial → production (creates the chapters its samples are for)
  POST /projects/{id}/stage-edits/preview       what adding / removing a stage would do (nothing saved)
  POST /projects/{id}/stage-edits               do it (project copy of the workflow; see stage_edits)

Who: the project's PM, an Admin or a PM-level manager — never the Estimation Team (access.can_send_inputs).
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.models import User
from app.domains.projects.models import Project
from app.domains.workflow import access, samples, stage_edits
from app.services import file_service

router = APIRouter(tags=["Samples · Stage edits"])


def _project(db: Session, project_id: int) -> Project:
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return p


def _ensure_can_plan(db: Session, user: User, project: Project, action: str) -> None:
    access.ensure_not_estimation(user, action)
    if not access.can_send_inputs(db, user, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Only the project's PM, a Manager or an Admin can {action}.")


# ── samples ───────────────────────────────────────────────────────────────────

class SampleIn(BaseModel):
    chapter: Optional[str] = None     # "01" / "1" / "Book" (or empty = whole book)
    workflow: str
    due_date: Optional[date] = None
    title: Optional[str] = None


@router.get("/projects/{project_id}/sample-workflows")
def list_sample_workflows(project_id: int, db: Session = Depends(database.get_db),
                          user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    return {"kind": samples.project_kind(p), "workflows": samples.sample_workflows(db, p)}


@router.get("/clients/{client_id}/sample-workflows")
def list_client_sample_workflows(client_id: int, db: Session = Depends(database.get_db),
                                 user: User = Depends(access.require_workflow_actor)):
    """For a new trial project (no project yet): the sample workflows mapped to this client's division."""
    from types import SimpleNamespace
    from app.domains.clients.models import Client
    client = db.get(Client, client_id)
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client not found.")
    division = (client.division or "").strip() or None
    return {"workflows": samples.sample_workflows(db, SimpleNamespace(division_code=division))}


class SampleWorkflowIn(BaseModel):
    workflow: str
    chapters: Optional[list[str]] = None   # None → the project's Sample workflow + every unplanned sample


@router.put("/projects/{project_id}/sample-workflow")
def set_sample_workflow(project_id: int, body: SampleWorkflowIn, db: Session = Depends(database.get_db),
                        user: User = Depends(access.require_workflow_actor)):
    """The PM chooses the Sample workflow (Step A after approval / a sample's row on the Planning page)."""
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "choose the Sample workflow")
    return samples.set_sample_workflow(db, p, workflow=body.workflow, chapters=body.chapters, actor=user.username)


@router.post("/projects/{project_id}/samples")
def add_sample(project_id: int, body: SampleIn, db: Session = Depends(database.get_db),
               user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "add a sample")
    ci = samples.add_sample(db, p, chapter=body.chapter, workflow=body.workflow, due=body.due_date,
                            title=body.title, actor=user.username, upload_dir=file_service.UPLOAD_DIR)
    return {"id": ci.id, "chapter": ci.chapters, "workflow": ci.workflow, "stage_name": ci.stage_name,
            "message": f"{ci.chapters} added, running {ci.workflow}"}


class TrialIn(BaseModel):
    code: str
    client_id: int
    title: Optional[str] = None
    author_name: Optional[str] = None
    project_manager: Optional[str] = None
    due_date: Optional[date] = None
    # Older clients may still send these; samples now come in through Inputs → MA → chapter mapping.
    workflow: Optional[str] = None
    chapters: Optional[list[str]] = None


@router.post("/projects/trial")
def create_trial(body: TrialIn, db: Session = Depends(database.get_db),
                 user: User = Depends(access.require_workflow_actor)):
    access.ensure_not_estimation(user, "create a trial project")
    p = samples.create_trial(db, actor_user=user, data=body.model_dump(), upload_dir=file_service.UPLOAD_DIR)
    return {"id": p.id, "code": p.project_code, "kind": p.kind}


@router.post("/projects/{project_id}/convert-to-production")
def convert_to_production(project_id: int, db: Session = Depends(database.get_db),
                          user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "convert the trial")
    out = samples.convert_to_production(db, p, actor=user.username, upload_dir=file_service.UPLOAD_DIR)
    return {**out, "id": p.id, "kind": p.kind, "status": p.status,
            "message": "Converted to production — choose the workflows and approve the plan on the Planning page."}


# ── add / remove stages after approval ───────────────────────────────────────

class StageEditIn(BaseModel):
    action: str                       # add | remove
    stage: str
    after: Optional[str] = None       # add: the stage it comes after
    track: Optional[str] = None       # manuscript | art | design | sample (whole track) …
    chapters: Optional[list[str]] = None  # … or these chapters
    keep_dates: bool = False
    reopen_completed: bool = False    # add after the last stage: reopen completed chapters there
    reason: Optional[str] = None


def _edit_kw(body: StageEditIn) -> dict:
    return {"action": body.action, "stage": body.stage, "after": body.after, "track": body.track,
            "chapters": body.chapters, "keep_dates": body.keep_dates,
            "reopen_completed": body.reopen_completed}


@router.post("/projects/{project_id}/stage-edits/preview")
def preview_stage_edit(project_id: int, body: StageEditIn, db: Session = Depends(database.get_db),
                       user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "change stages")
    return stage_edits.preview(db, p, **_edit_kw(body))


@router.post("/projects/{project_id}/stage-edits")
def apply_stage_edit(project_id: int, body: StageEditIn, db: Session = Depends(database.get_db),
                     user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "change stages")
    out = stage_edits.apply(db, p, actor=user.username, reason=body.reason or "", **_edit_kw(body))
    # "Schedule revised" mail to every stage owner (draft — the PM approves it in the popup, like plan mails)
    from app.domains.workflow.api_v1 import plan_email_drafts
    moved = [a["chapter"] for a in (out.get("affected") or [])]
    operator = " ".join(x for x in ((user.first_name or "").strip(), (user.last_name or "").strip()) if x) or user.username
    # only the edited track's workflow owners hear about it
    from app.domains.workflow import stage_service
    tracks = {stage_service.chapter_track(c) for c in moved} or ({body.track} if body.track else set())
    track = body.track or (next(iter(tracks)) if len(tracks) == 1 else None)
    out["email_drafts"] = plan_email_drafts(p.project_code, [("plan_updated", moved)], reason=body.reason or None,
                                            operator=operator, stage_edit=True, track=track)
    return out


# ── Planning page by track: start date per track, who a track's mails go to ─────

_TRACKS = ("manuscript", "art", "design", "cover", "sample")


class TrackStartIn(BaseModel):
    track: Optional[str] = None       # manuscript | art | design | sample
    start_date: Optional[date] = None  # None clears the track's own date (it uses the project start again)
    same_for_all: bool = False        # "Same start date for all tracks": one date for every track


def _track_starts(p: Project) -> dict:
    fd = p.file_details if isinstance(p.file_details, dict) else {}
    starts = fd.get("track_start_dates") if isinstance(fd.get("track_start_dates"), dict) else {}
    return {"track_start_dates": {t: starts.get(t) for t in _TRACKS}, "same_for_all": bool(fd.get("track_start_same"))}


@router.get("/projects/{project_id}/track-start")
def get_track_start(project_id: int, db: Session = Depends(database.get_db),
                    user: User = Depends(access.require_workflow_actor)):
    return _track_starts(_project(db, project_id))


@router.put("/projects/{project_id}/track-start")
def set_track_start(project_id: int, body: TrackStartIn, db: Session = Depends(database.get_db),
                    user: User = Depends(access.require_workflow_actor)):
    """Start date of one track's schedule (Planning page), or of every track when same_for_all."""
    from sqlalchemy.orm.attributes import flag_modified
    p = _project(db, project_id)
    _ensure_can_plan(db, user, p, "change the start date")
    if not body.same_for_all and body.track not in _TRACKS:
        raise HTTPException(status_code=422, detail=f"Track must be one of {', '.join(_TRACKS)}.")
    fd = dict(p.file_details or {}) if isinstance(p.file_details, dict) else {}
    starts = dict(fd.get("track_start_dates") or {}) if isinstance(fd.get("track_start_dates"), dict) else {}
    value = body.start_date.isoformat() if body.start_date else None
    for t in (_TRACKS if body.same_for_all else (body.track,)):
        if value:
            starts[t] = value
        else:
            starts.pop(t, None)
    fd["track_start_dates"] = starts
    fd["track_start_same"] = bool(body.same_for_all)
    p.file_details = fd
    flag_modified(p, "file_details")
    db.commit()
    return _track_starts(p)


@router.get("/projects/{project_id}/plan-recipients")
def plan_recipients(project_id: int, track: str, db: Session = Depends(database.get_db),
                    user: User = Depends(access.require_workflow_actor)):
    """Who a track's "Plan updated" / "Schedule revised" mail goes to: that track's workflow stage owners (To),
    the PM (CC), and the other tracks' owners who are not mailed."""
    from app.domains.workflow.api_v1 import _project_pm_contacts, track_owner_emails
    if track not in _TRACKS:
        raise HTTPException(status_code=422, detail=f"Track must be one of {', '.join(_TRACKS)}.")
    p = _project(db, project_id)
    names = {(u.email or "").lower(): (" ".join(x for x in ((u.first_name or "").strip(), (u.last_name or "").strip()) if x)
                                       or u.username)
             for u in db.query(User).filter(User.email.isnot(None)).all()}

    def people(emails):
        return [{"email": e, "name": names.get(e.lower()) or e} for e in emails]

    to = track_owner_emails(db, p, track)
    in_to = {e.lower() for e in to}
    others: list[str] = []
    for t in _TRACKS:
        if t == track:
            continue
        for e in track_owner_emails(db, p, t):
            if e.lower() not in in_to and e.lower() not in {o.lower() for o in others}:
                others.append(e)
    pm_email, pm_name, hybrid = _project_pm_contacts(db, p)
    # Same as the mail: someone already in To (a PM who owns a stage) is not repeated in CC
    cc = [{"email": e, "name": (pm_name if e == pm_email else names.get(e.lower()) or e)}
          for e in (pm_email, hybrid) if e and e.lower() not in in_to]
    return {"track": track, "to": people(to), "cc": cc, "not_mailed": people(others)}


@router.get("/projects/{project_id}/stage-edits")
def stage_edit_history(project_id: int, db: Session = Depends(database.get_db),
                       user: User = Depends(access.require_workflow_actor)):
    p = _project(db, project_id)
    fd = p.file_details if isinstance(p.file_details, dict) else {}
    return {"history": list(reversed(fd.get("stage_edits_history") or []))}
