"""Sub-folders inside a chapter's category folders (Manuscript, XML, InDesign, Proof, Final delivery, ...).

Mounted under /api/v2 (see app.main). Folders are virtual (database only): files stay on disk where they are and
``files.category`` is never changed, so processing / combine book / has_* flags are unaffected. Every write needs the
same right as changing the chapter's files (assignee / QA holder, stage owner or lead, Admin).
"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import database, models
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.files import lock_service
from app.domains.workflow import access as wf_access
from app.services import chapter_folder_service as svc

logger = logging.getLogger(__name__)
router = APIRouter()


# ── schemas ───────────────────────────────────────────────────────────────────

class FolderCreate(BaseModel):
    category: str
    name: str
    parent_id: Optional[int] = None


class FolderUpdate(BaseModel):
    name: Optional[str] = None
    # parent_id: send null to move the folder to the category's top level; omit to keep it where it is.
    parent_id: Optional[int] = Field(default=None)


class MoveFilesRequest(BaseModel):
    file_ids: list[int]
    folder_id: Optional[int] = None


# ── helpers ───────────────────────────────────────────────────────────────────

def _require_user(user):
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={"code": "AUTH_REQUIRED", "message": "Authentication required."})
    return user


def _get_chapter(db: Session, project_id: int, chapter_id: int) -> models.ChapterInfo:
    chapter = db.get(models.ChapterInfo, chapter_id)
    if chapter is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "CHAPTER_NOT_FOUND", "message": "Chapter not found."})
    pid = getattr(chapter, "project_id", None)
    if pid is not None and int(pid) != int(project_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "CHAPTER_NOT_FOUND", "message": "Chapter not found."})
    return chapter


def _writable_chapter(db: Session, viewer, project_id: int, chapter_id: int) -> models.ChapterInfo:
    chapter = _get_chapter(db, project_id, chapter_id)
    wf_access.ensure_can_write_chapter(db, viewer, chapter)
    return chapter


def _serialize(folder: models.ChapterFolder, file_counts: dict, folder_counts: dict) -> dict:
    return {
        "id": folder.id,
        "chapter_id": folder.chapter_id,
        "category": folder.category,
        "parent_id": folder.parent_id,
        "name": folder.name,
        "file_count": int(file_counts.get(folder.id, 0)),
        "folder_count": int(folder_counts.get(folder.id, 0)),
        "created_at": folder.created_at.isoformat() if folder.created_at else None,
        "updated_at": folder.updated_at.isoformat() if folder.updated_at else None,
    }


def _serialize_one(db: Session, folder: models.ChapterFolder) -> dict:
    files, subs = svc.contents_count(db, folder.id)
    return _serialize(folder, {folder.id: files}, {folder.id: subs})


def validate_upload_folder(db: Session, *, project_id: int, chapter_id: int, category: str, folder_id: int) -> models.ChapterFolder:
    """Upload into a sub-folder: it must belong to this chapter and to the category being uploaded into."""
    _get_chapter(db, project_id, chapter_id)
    folder = svc.get_folder(db, chapter_id, folder_id)
    if not svc.same_category(folder.category, category):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
            "code": "FOLDER_CATEGORY_MISMATCH",
            "message": f"Folder '{folder.name}' belongs to {folder.category}, not {category}.",
        })
    return folder


# ── folders ───────────────────────────────────────────────────────────────────

@router.get("/projects/{project_id}/chapters/{chapter_id}/folders")
def list_folders(project_id: int, chapter_id: int, db: Session = Depends(database.get_db),
                 user=Depends(get_current_user_from_cookie)):
    _require_user(user)
    chapter = _get_chapter(db, project_id, chapter_id)
    folders = (db.query(models.ChapterFolder)
               .filter(models.ChapterFolder.chapter_id == chapter.id)
               .order_by(models.ChapterFolder.category, func.lower(models.ChapterFolder.name))
               .all())
    ids = [f.id for f in folders]
    file_counts: dict = {}
    folder_counts: dict = {}
    if ids:
        file_counts = dict(db.query(models.File.folder_id, func.count(models.File.id))
                           .filter(models.File.folder_id.in_(ids)).group_by(models.File.folder_id).all())
        for f in folders:
            if f.parent_id is not None:
                folder_counts[f.parent_id] = folder_counts.get(f.parent_id, 0) + 1
    return {
        "folders": [_serialize(f, file_counts, folder_counts) for f in folders],
        "can_write": wf_access.can_write_chapter(db, user, chapter),
    }


@router.post("/projects/{project_id}/chapters/{chapter_id}/folders", status_code=status.HTTP_201_CREATED)
def create_folder(project_id: int, chapter_id: int, payload: FolderCreate, db: Session = Depends(database.get_db),
                  user=Depends(get_current_user_from_cookie)):
    viewer = _require_user(user)
    chapter = _writable_chapter(db, viewer, project_id, chapter_id)
    category = svc.folder_category(payload.category)
    name = svc.clean_name(payload.name)
    if payload.parent_id is not None:
        parent = svc.get_folder(db, chapter.id, payload.parent_id)
        if not svc.same_category(parent.category, category):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "code": "FOLDER_CATEGORY_MISMATCH",
                "message": f"The parent folder belongs to {parent.category}, not {category}.",
            })
    svc.ensure_unique(db, chapter_id=chapter.id, category=category, parent_id=payload.parent_id, name=name)
    project_id_value = getattr(chapter, "project_id", None) or project_id
    folder = models.ChapterFolder(
        project_id=project_id_value,
        chapter_id=chapter.id,
        category=category,
        parent_id=payload.parent_id,
        name=name,
        created_by_id=viewer.id,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return _serialize_one(db, folder)


@router.patch("/projects/{project_id}/chapters/{chapter_id}/folders/{folder_id}")
def update_folder(project_id: int, chapter_id: int, folder_id: int, payload: FolderUpdate,
                  db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_user(user)
    chapter = _writable_chapter(db, viewer, project_id, chapter_id)
    folder = svc.get_folder(db, chapter.id, folder_id)

    new_name = folder.name if payload.name is None else svc.clean_name(payload.name)
    move = "parent_id" in payload.model_fields_set
    new_parent = payload.parent_id if move else folder.parent_id

    if move and new_parent is not None:
        if svc.is_descendant_or_self(db, folder.id, new_parent):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "code": "FOLDER_CYCLE",
                "message": "A folder can't be moved into itself or one of its own sub-folders.",
            })
        parent = svc.get_folder(db, chapter.id, new_parent)
        if not svc.same_category(parent.category, folder.category):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "code": "FOLDER_CATEGORY_MISMATCH",
                "message": f"Folders can only be moved within {folder.category}.",
            })

    if new_name != folder.name or new_parent != folder.parent_id:
        svc.ensure_unique(db, chapter_id=chapter.id, category=folder.category, parent_id=new_parent,
                          name=new_name, exclude_id=folder.id)
        folder.name = new_name
        folder.parent_id = new_parent
        db.commit()
        db.refresh(folder)
    return _serialize_one(db, folder)


@router.delete("/projects/{project_id}/chapters/{chapter_id}/folders/{folder_id}",
               status_code=status.HTTP_204_NO_CONTENT)
def delete_folder(project_id: int, chapter_id: int, folder_id: int, db: Session = Depends(database.get_db),
                  user=Depends(get_current_user_from_cookie)):
    viewer = _require_user(user)
    chapter = _writable_chapter(db, viewer, project_id, chapter_id)
    folder = svc.get_folder(db, chapter.id, folder_id)
    files, subs = svc.contents_count(db, folder.id)
    if files or subs:
        inside = " and ".join(p for p in (
            svc.plural(files, "file") if files else "",
            svc.plural(subs, "folder") if subs else "",
        ) if p)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "FOLDER_NOT_EMPTY",
            "message": f"Can't delete '{folder.name}' — it has {inside}. Move or delete them first.",
            "file_count": files,
            "folder_count": subs,
        })
    db.delete(folder)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── move files ────────────────────────────────────────────────────────────────

@router.post("/projects/{project_id}/chapters/{chapter_id}/files/move")
def move_files(project_id: int, chapter_id: int, payload: MoveFilesRequest, db: Session = Depends(database.get_db),
               user=Depends(get_current_user_from_cookie)):
    """Move files into a folder (or back to the category top level with folder_id = null).

    Files must belong to this chapter (404 otherwise) and to the folder's category (422). A file someone else has
    checked out, or that is being processed, is refused on its own; the others still move.
    """
    viewer = _require_user(user)
    chapter = _writable_chapter(db, viewer, project_id, chapter_id)
    if not payload.file_ids:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail={"code": "NO_FILES", "message": "Select at least one file to move."})

    target = svc.get_folder(db, chapter.id, payload.folder_id) if payload.folder_id is not None else None

    files = db.query(models.File).filter(models.File.id.in_(payload.file_ids)).all()
    by_id = {f.id: f for f in files}
    missing = [fid for fid in payload.file_ids if fid not in by_id or by_id[fid].chapter_id != chapter.id]
    if missing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={
            "code": "FILE_NOT_FOUND",
            "message": "Some files were not found in this chapter.",
            "file_ids": missing,
        })
    if target is not None:
        wrong = [f.id for f in files if not svc.same_category(f.category, target.category)]
        if wrong:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={
                "code": "FOLDER_CATEGORY_MISMATCH",
                "message": f"Only {target.category} files can be moved into '{target.name}'.",
                "file_ids": wrong,
            })

    results = []
    for fid in payload.file_ids:
        f = by_id[fid]
        try:
            lock_service.assert_can_modify(db, f, viewer)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            results.append({"file_id": f.id, "filename": f.filename, "status": "refused",
                            "code": detail.get("code", "LOCKED_BY_OTHER"), "message": detail.get("message")})
            continue
        new_folder = target.id if target is not None else None
        f.folder_id = new_folder
        results.append({"file_id": f.id, "filename": f.filename, "status": "moved", "folder_id": new_folder})
    db.commit()
    return {
        "folder_id": target.id if target is not None else None,
        "moved": sum(1 for r in results if r["status"] == "moved"),
        "refused": sum(1 for r in results if r["status"] == "refused"),
        "results": results,
    }
