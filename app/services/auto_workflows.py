"""Choose and apply a project's workflows from its project type once Manuscript Analysis is completed.

Full service / Only typesetting / Reprint / Re-edition plan Manuscript, plus Art when MA found art and Design when
MA found design files; Only copyediting plans Manuscript; Only art process plans Art; Design only plans Design.
For each track the client's workflow tagged for the type (Workflow Builder › "Use for project types") is applied with
the same step as Step A on the Planning page, so the PM opens Planning with stage groups, stages and end dates.

Nothing is applied when the type is an older one (TX, FB…), when the PM already chose workflows, or when a needed
track has no tagged workflow: the picks and the reason are kept in ``file_details.auto_workflows`` and Step A shows
them ("Chosen from project type · Change" / "Pick one"). Emails are not sent here.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.workflow import project_types as pt
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo, WorkflowMaster

log = logging.getLogger(__name__)


def found_tracks(db: Session, project) -> tuple[bool, bool]:
    """(MA found art, MA found design): art chapters exist / a Design chapter or Design files exist."""
    from app import models
    code = project.project_code or project.code
    labels = [c for (c,) in db.query(ChapterInfo.chapters).filter(ChapterInfo.project == code).all()]
    has_art = any(stage_service.chapter_track(c) == "art" for c in labels)
    has_design = any(stage_service.chapter_track(c) == "design" for c in labels) or db.query(models.File.id).filter(
        models.File.project_id == project.id, models.File.category == "Design").first() is not None
    return has_art, has_design


def plan_for(db: Session, project) -> dict[str, Any]:
    """{project_type, has_art, has_design, tracks: {track: {workflow, options, reason}}} — nothing is saved."""
    has_art, has_design = found_tracks(db, project)
    rows = db.query(WorkflowMaster).filter(WorkflowMaster.project_code.is_(None)).all()
    picks = pt.pick_workflows(project.project_type, project.division_code, rows, has_art=has_art, has_design=has_design)
    return {"project_type": (project.project_type or "").strip().upper(), "has_art": has_art,
            "has_design": has_design, "tracks": picks}


def _actor(db: Session, username: str):
    from app import models
    u = db.query(models.User).filter(models.User.username == username).first() if username else None
    return u or SimpleNamespace(id=None, username=username or "system", role=None, access_level=None, team=None)


def _save(db: Session, project, meta: dict) -> None:
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    fd["auto_workflows"] = meta
    project.file_details = fd
    flag_modified(project, "file_details")
    db.commit()


def apply_after_ma(db: Session, project, actor_username: str = "system") -> Optional[dict]:
    """Run after the first MA batch is completed. Returns the saved ``auto_workflows`` entry, or None when the
    project type does not choose workflows."""
    code = (project.project_type or "").strip().upper()
    if code not in pt.SERVICE_TYPES:
        return None
    fd = project.file_details if isinstance(project.file_details, dict) else {}
    plan = plan_for(db, project)
    meta: dict[str, Any] = {**plan, "applied": False, "error": None,
                            "at": datetime.now(timezone.utc).isoformat(), "by": actor_username}
    existing = fd.get("track_workflows") if isinstance(fd.get("track_workflows"), dict) else {}
    if any(v for k, v in existing.items() if k != "sample"):
        meta["error"] = "The PM already chose the workflows."
        _save(db, project, meta)
        return meta
    missing = [t for t, v in plan["tracks"].items() if not v["workflow"]]
    if not plan["tracks"] or missing:
        meta["error"] = ("No track to plan for this project type." if not plan["tracks"] else
                         "No workflow tagged for " + ", ".join(missing) + " — pick it in Step A.")
        _save(db, project, meta)
        return meta

    from fastapi import HTTPException
    from app.routers.api_v2 import ApplyWorkflowsRequest, api_v2_apply_workflows
    tracks = {t: v["workflow"] for t, v in plan["tracks"].items()}
    # art_rows not sent: the art chapters MA created are kept (one per manuscript chapter only when there are none)
    try:
        api_v2_apply_workflows(project.id, ApplyWorkflowsRequest(tracks=tracks, skipped_stages={}),
                               db=db, user=_actor(db, actor_username))
        meta["applied"] = True
    except HTTPException as exc:
        db.rollback()
        meta["error"] = str(exc.detail)
    except Exception as exc:  # noqa: BLE001 — never break MA completion
        db.rollback()
        log.warning("auto workflows failed for %s: %s", project.project_code, exc)
        meta["error"] = "Could not apply the workflows — pick them in Step A."
    db.refresh(project)
    _save(db, project, meta)
    return meta
