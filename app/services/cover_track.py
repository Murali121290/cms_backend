"""Cover track: the book's cover runs on its own chapter ("Cover") and its own workflow, like Design.

Folders of the Cover chapter (uploads/<client>/<project>/Cover/<folder>):
  Input          — the cover files as received (MA chapter mapping Type = Cover, or the PM)
  InDesign       — cover working files (front, spine, back)
  Images         — cover photos / artwork
  Font
  Pdf            — cover proofs
  Misc           — "Final delivery": the print-ready cover
The page lists these folders for the Cover chapter (frontend fileManagerConfig COVER_FOLDER_CONFIG).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app import models
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo
from app.services import file_service

COVER = "Cover"
COVER_INPUT = "Input"       # File.category of the Cover chapter's Input folder
COVER_FILE = "Cover"        # File.category of a cover file still waiting in Project Input


def cover_input_dir(project, root: Optional[str] = None) -> str:
    code = project.project_code or project.code
    return os.path.join(root or file_service.UPLOAD_DIR, project.client_name or "unknown", code, COVER, COVER_INPUT)


def _now():
    from app.utils.timezone import now_ist_naive
    return now_ist_naive()


def get_or_create_cover_chapter(db: Session, project) -> ChapterInfo:
    """The project's "Cover" chapter, on the project's Cover workflow (track_workflows["cover"])."""
    from app.routers.api_v2 import resolve_track_workflow
    code = project.project_code or project.code
    ci = db.query(ChapterInfo).filter(ChapterInfo.project == code, ChapterInfo.chapters == COVER).first()
    wf, start = resolve_track_workflow(db, project, COVER)
    if ci is None:
        ci = ChapterInfo(
            client=project.division_code or "", project=code, chapters=COVER, chapter_title=COVER,
            workflow=wf, status="In-progress", stage_level=1, stage_name=start,
            priority=getattr(project, "priority", None) or "Normal",
            project_manager_name=getattr(project, "project_manager", None),
        )
        db.add(ci)
        db.flush()
    elif wf and not db.query(models.StageDetail.id).filter(
            models.StageDetail.project == code, models.StageDetail.chapters == COVER).first():
        ci.workflow, ci.stage_name = wf, start   # not planned yet: follows the chosen workflow
    return ci


def copy_into_cover_input(db: Session, project, cover_ci: ChapterInfo, src: models.File, *, name: Optional[str] = None,
                          viewer_id: Optional[int] = None, root: Optional[str] = None) -> None:
    """Copy one received cover file into Cover/Input (the original stays where it is)."""
    target = os.path.basename((name or src.filename or "").strip() or src.filename)
    dest_dir = cover_input_dir(project, root)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, target)
    if src.path and os.path.exists(src.path) and os.path.abspath(src.path) != os.path.abspath(dest):
        shutil.copy2(src.path, dest)
    have = db.query(models.File).filter(models.File.project_id == project.id, models.File.chapter_id == cover_ci.id,
                                        models.File.category == COVER_INPUT, models.File.filename == target).first()
    if have:
        have.path = dest
        return
    db.add(models.File(
        project_id=project.id, chapter_id=cover_ci.id, filename=target,
        file_type=Path(target).suffix.lstrip(".").lower() or (src.file_type or ""),
        category=COVER_INPUT, path=dest, version=1, is_original=False, folder_id=None,
        uploaded_at=_now(), uploaded_by_id=viewer_id,
    ))


def ensure_cover_chapter(db: Session, project, *, viewer_id: Optional[int] = None) -> ChapterInfo:
    """Create / update the Cover chapter and copy the cover files waiting in Project Input into Cover/Input."""
    ci = get_or_create_cover_chapter(db, project)
    code = project.project_code or project.code
    intake_ids = [c.id for c in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
                  if stage_service.chapter_track(c.chapters) == "intake"]
    if intake_ids:
        for f in db.query(models.File).filter(models.File.project_id == project.id,
                                              models.File.chapter_id.in_(intake_ids),
                                              models.File.category == COVER_FILE).all():
            copy_into_cover_input(db, project, ci, f, viewer_id=viewer_id)
    return ci
