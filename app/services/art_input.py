"""The Input folder of an art chapter (File.category "Art Input").

It holds the art as received: copied from MA's Project Input (MA "Prepare & create chapters", files typed Art)
or uploaded by the PM. The art team works in the Art folder and keeps Input untouched:

  * upload / replace / rename / delete in Input: the project's PM, a Manager or an Admin (access.can_send_inputs)
  * everyone who can open the chapter: view, download, and "Copy to Art" (a copy; Input keeps the original)
"""
from __future__ import annotations

import os
import shutil
from typing import Iterable, Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services.file_service import ART_INPUT, UPLOAD_DIR, normalize_category
from app.utils.timezone import now_ist_naive


def is_input(category: Optional[str]) -> bool:
    return normalize_category(category or "") == ART_INPUT


def can_write(db: Session, user, project) -> bool:
    if user is None or project is None:
        return False
    from app.domains.workflow import access
    try:
        return bool(access.can_send_inputs(db, user, project))
    except Exception:
        return bool(access.is_admin(user))


def ensure_can_write(db: Session, user, project_id: Optional[int]) -> None:
    from app.domains.projects.models import Project
    project = db.get(Project, project_id) if project_id else None
    if not can_write(db, user, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="The Input folder keeps the art as received: only the project's PM, a Manager or "
                                   "an Admin can change it. Use “Copy to Art” to work on a file.")


def copy_to_art(db: Session, *, project, chapter_id: int, file_ids: Optional[Iterable[int]],
                actor_user_id: Optional[int]) -> dict:
    """Copy Input files into the chapter's Art folder as new working files (v1). Input keeps the originals.
    A file whose name is already in Art is skipped (never overwritten)."""
    q = db.query(models.File).filter(models.File.chapter_id == chapter_id,
                                     func.lower(models.File.category) == ART_INPUT.lower())
    if file_ids is not None:
        wanted = {int(i) for i in file_ids}
        q = q.filter(models.File.id.in_(wanted)) if wanted else q.filter(False)
    sources = q.order_by(models.File.filename).all()
    in_art = {(f.filename or "").lower() for f in db.query(models.File).filter(
        models.File.chapter_id == chapter_id, func.lower(models.File.category) == "art").all()}
    from app.domains.workflow.models import ChapterInfo
    chapter = db.get(ChapterInfo, chapter_id)
    label = (chapter.chapters if chapter is not None else str(chapter_id)) or str(chapter_id)
    dest_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.project_code or project.code, label, "Art")
    copied, skipped = [], []
    for f in sources:
        name = f.filename or os.path.basename(f.path or "")
        if not name:
            continue
        if name.lower() in in_art:
            skipped.append({"filename": name, "reason": "already in Art"})
            continue
        if not f.path or not os.path.exists(f.path):
            skipped.append({"filename": name, "reason": "file missing on disk"})
            continue
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, name)
        if os.path.abspath(dest) != os.path.abspath(f.path):
            shutil.copy2(f.path, dest)
        row = models.File(project_id=f.project_id, chapter_id=chapter_id, filename=name, file_type=f.file_type,
                          category="Art", path=dest, version=1, is_original=True, folder_id=None,
                          uploaded_at=now_ist_naive(), uploaded_by_id=actor_user_id)
        db.add(row)
        in_art.add(name.lower())
        copied.append(name)
    db.flush()
    return {"copied": copied, "skipped": skipped}
