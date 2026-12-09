"""Page count for Proof PDFs (files.page_count, alembic 0087).

A SQLAlchemy listener fills ``File.page_count`` whenever a PDF in the Proof category is inserted or its
path/version changes, so every upload and generation path (api_v2, web, proof engines, ...) is covered
without touching each one. Counting is best-effort: any failure leaves page_count as it was and never
breaks the upload.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from sqlalchemy import event, inspect as sa_inspect

from app import models

logger = logging.getLogger(__name__)

PROOF_CATEGORY = "Proof"


def is_proof_pdf(file_record) -> bool:
    name = (getattr(file_record, "filename", None) or getattr(file_record, "path", None) or "").lower()
    return (getattr(file_record, "category", None) or "") == PROOF_CATEGORY and name.endswith(".pdf")


def _disk_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    try:
        from app.domains.processing.service import resolve_physical_file_path
        from app.integrations.storage.paths import UPLOAD_DIR
        resolved = resolve_physical_file_path(path, UPLOAD_DIR)
    except Exception:
        resolved = path
    return resolved if resolved and os.path.isfile(resolved) else None


def count_pdf_pages(path: Optional[str]) -> Optional[int]:
    """Number of pages in the PDF at ``path`` (absolute or upload-relative), or None if unreadable."""
    disk = _disk_path(path)
    if not disk:
        return None
    try:
        import fitz  # PyMuPDF
        with fitz.open(disk) as doc:
            return int(doc.page_count)
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        return len(PdfReader(disk).pages)
    except Exception as exc:
        logger.debug("page count failed for %s: %s", disk, exc)
        return None


def fill_page_count(file_record) -> None:
    """Set page_count on a Proof PDF row. Never raises."""
    try:
        if not is_proof_pdf(file_record):
            return
        pages = count_pdf_pages(file_record.path)
        if pages is not None:
            file_record.page_count = pages
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("fill_page_count failed: %s", exc)


@event.listens_for(models.File, "before_insert")
def _proof_page_count_on_insert(mapper, connection, target):
    if target.page_count is None:
        fill_page_count(target)


@event.listens_for(models.File, "before_update")
def _proof_page_count_on_update(mapper, connection, target):
    try:
        state = sa_inspect(target)
        changed = any(state.attrs[a].history.has_changes() for a in ("path", "version", "uploaded_at", "category"))
    except Exception:
        changed = False
    if changed or target.page_count is None:
        fill_page_count(target)
