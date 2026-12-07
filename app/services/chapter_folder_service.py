"""Virtual sub-folders inside a chapter's category folder (Manuscript, XML, InDesign, Proof, Final delivery, ...).

Folders live only in the database (``chapter_folders``); files stay where they are on disk and point at their folder
with ``files.folder_id``. ``files.category`` is never changed by folder operations, so processing, combine book and
the has_* flags keep working.
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.services.file_service import normalize_category

MAX_NAME_LEN = 120
_BAD_CHARS = re.compile(r'[/\\:*?"<>|]')


def _err(code: int, err_code: str, message: str, **extra) -> HTTPException:
    detail = {"code": err_code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=code, detail=detail)


def clean_name(raw: Optional[str]) -> str:
    """Trim and validate a folder name (422 on anything a file system or a zip would choke on)."""
    name = (raw or "").strip()
    if not name:
        raise _err(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_FOLDER_NAME", "Folder name can't be empty.")
    if len(name) > MAX_NAME_LEN:
        raise _err(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_FOLDER_NAME",
                   f"Folder name can be at most {MAX_NAME_LEN} characters.")
    if name in (".", ".."):
        raise _err(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_FOLDER_NAME", "Folder name can't be '.' or '..'.")
    if _BAD_CHARS.search(name):
        raise _err(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_FOLDER_NAME",
                   'Folder name can\'t contain any of / \\ : * ? " < > |')
    return name


def folder_category(raw: Optional[str]) -> str:
    cat = normalize_category((raw or "").strip())
    if not cat:
        raise _err(status.HTTP_422_UNPROCESSABLE_ENTITY, "INVALID_CATEGORY", "Category is required.")
    return cat


def same_category(a: Optional[str], b: Optional[str]) -> bool:
    """Category match as the folder rules see it: normalized and case-insensitive
    (Design track categories such as 'template/Common Art' are stored as typed)."""
    return normalize_category(a or "").strip().lower() == normalize_category(b or "").strip().lower()


def get_folder(db: Session, chapter_id: int, folder_id: int) -> models.ChapterFolder:
    folder = db.get(models.ChapterFolder, folder_id)
    if folder is None or folder.chapter_id is None or int(folder.chapter_id) != int(chapter_id):
        raise _err(status.HTTP_404_NOT_FOUND, "FOLDER_NOT_FOUND", "Folder not found.")
    return folder


def ensure_unique(db: Session, *, chapter_id: int, category: str, parent_id: Optional[int], name: str,
                  exclude_id: Optional[int] = None) -> None:
    q = db.query(models.ChapterFolder.id).filter(
        models.ChapterFolder.chapter_id == chapter_id,
        func.lower(models.ChapterFolder.category) == category.lower(),
        func.lower(models.ChapterFolder.name) == name.lower(),
    )
    q = q.filter(models.ChapterFolder.parent_id.is_(None)) if parent_id is None else q.filter(
        models.ChapterFolder.parent_id == parent_id)
    if exclude_id is not None:
        q = q.filter(models.ChapterFolder.id != exclude_id)
    if q.first() is not None:
        raise _err(status.HTTP_409_CONFLICT, "FOLDER_EXISTS", "A folder with this name already exists here.")


def is_descendant_or_self(db: Session, folder_id: int, candidate_id: Optional[int]) -> bool:
    """True when ``candidate_id`` is ``folder_id`` or sits somewhere below it."""
    seen: set[int] = set()
    cur = candidate_id
    while cur is not None and cur not in seen:
        if cur == folder_id:
            return True
        seen.add(cur)
        row = db.get(models.ChapterFolder, cur)
        cur = row.parent_id if row is not None else None
    return False


def contents_count(db: Session, folder_id: int) -> tuple[int, int]:
    files = db.query(func.count(models.File.id)).filter(models.File.folder_id == folder_id).scalar() or 0
    subs = db.query(func.count(models.ChapterFolder.id)).filter(models.ChapterFolder.parent_id == folder_id).scalar() or 0
    return int(files), int(subs)


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def folder_path(db: Session, folder_id: Optional[int], cache: Optional[dict] = None) -> str:
    """'Figures/Chapter 1' for a folder (root first); '' for None. ``cache`` maps id -> path across calls."""
    if folder_id is None:
        return ""
    if cache is not None and folder_id in cache:
        return cache[folder_id]
    parts: list[str] = []
    seen: set[int] = set()
    cur = folder_id
    while cur is not None and cur not in seen:
        seen.add(cur)
        row = db.get(models.ChapterFolder, cur)
        if row is None:
            break
        parts.append(row.name)
        cur = row.parent_id
    path = "/".join(reversed(parts))
    if cache is not None:
        cache[folder_id] = path
    return path
