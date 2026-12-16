"""Shared file path resolution and SHA-256 fingerprint helpers for check-in and bulk upload."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
from typing import Optional

from app import models

logger = logging.getLogger(__name__)


def resolve_file_path(file_record: models.File) -> Optional[str]:
    """Resolve the physical path on disk for a File row, falling back across UPLOAD_DIR."""
    from app.domains.processing.service import resolve_physical_file_path
    from app.services.file_service import UPLOAD_DIR

    physical = getattr(file_record, "physical_path", None)
    if physical and os.path.exists(physical):
        return physical
    if file_record.path and os.path.isabs(file_record.path) and os.path.exists(file_record.path):
        return file_record.path
    return resolve_physical_file_path(file_record.path, UPLOAD_DIR)


def file_sha256(path: Optional[str]) -> Optional[str]:
    """Return SHA-256 hex digest of path on disk, or None if unreadable."""
    if not path or not os.path.exists(path):
        return None
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def expected_file_fingerprints(target: Optional[str], filename: str) -> list[dict]:
    """Return size/SHA-256 fingerprints for the stored file and, for DOCX, its finalized download copy."""
    if not target or not os.path.exists(target):
        return []
    out: list[dict] = []
    seen: set[tuple[int, str]] = set()
    try:
        raw_size = os.path.getsize(target)
        raw_sha = file_sha256(target)
        if raw_sha:
            seen.add((raw_size, raw_sha))
            out.append({"size": raw_size, "sha256": raw_sha})
    except OSError:
        return out

    if filename.lower().endswith(".docx"):
        fd, tmp_path = tempfile.mkstemp(suffix=".docx", prefix="chk_finalized_")
        os.close(fd)
        try:
            shutil.copyfile(target, tmp_path)
            from app.processing.citation_link_finalizer import finalize_docx_for_export
            finalize_docx_for_export(tmp_path)
            fin_size = os.path.getsize(tmp_path)
            fin_sha = file_sha256(tmp_path)
            if fin_sha and (fin_size, fin_sha) not in seen:
                out.append({"size": fin_size, "sha256": fin_sha})
        except Exception as exc:
            logger.debug("Finalized checksum check skipped for %s: %s", filename, exc)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
    return out


def bytes_match_file(raw: bytes, target: Optional[str], filename: str) -> bool:
    """Return True when uploaded bytes match the current file on disk (or its finalized DOCX download)."""
    candidates = expected_file_fingerprints(target, filename)
    if not candidates:
        return False
    raw_len = len(raw)
    if not any(c["size"] == raw_len for c in candidates):
        return False
    raw_sha = hashlib.sha256(raw).hexdigest()
    return any(c["size"] == raw_len and c["sha256"] == raw_sha for c in candidates)
