"""Helpers for file download responses (meaningful filenames, RFC 6266 headers)."""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime
from urllib.parse import quote

_FALLBACK_NAME = "file"


def _ascii_fallback(name: str) -> str:
    """ASCII-only version of ``name`` that is safe inside a quoted header value."""
    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    # Drop characters that break a quoted-string or are illegal in filenames.
    ascii_name = re.sub(r'[\x00-\x1f\x7f"\\/:*?<>|;]', "_", ascii_name).strip()
    stem, ext = os.path.splitext(ascii_name)
    if not stem.strip(" ._"):
        orig_ext = os.path.splitext(name)[1]
        ext = orig_ext if orig_ext.isascii() else ext
        ascii_name = f"{_FALLBACK_NAME}{ext}"
    return ascii_name


def content_disposition(name: str | None, inline: bool = False) -> str:
    """Build a Content-Disposition value with both ``filename=`` and ``filename*=``.

    ``filename="..."`` is an ASCII fallback (quoted, so spaces and commas are safe);
    ``filename*=UTF-8''...`` carries the exact name, including non-ASCII characters.
    """
    disposition = "inline" if inline else "attachment"
    clean = os.path.basename((name or "").replace("\\", "/")).strip()
    clean = re.sub(r"[\x00-\x1f\x7f]", "", clean)
    if not clean:
        clean = _FALLBACK_NAME
    fallback = _ascii_fallback(clean)
    encoded = quote(clean, safe="!#$&+-.^_`|~")
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"


def _slug(part: str | None) -> str:
    text = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "", str(part or "")).strip()
    return re.sub(r"\s+", "_", text)


def bulk_zip_name(
    job_code: str | None,
    chapter: str | None = None,
    folder: str | None = None,
    when: datetime | None = None,
) -> str:
    """``{JobCode}_{Ch01}_{Folder}_{YYYYMMDD}.zip`` (empty parts are skipped)."""
    ch = _slug(chapter)
    if ch and ch.isdigit():
        ch = f"Ch{int(ch):02d}"
    parts = [_slug(job_code), ch, _slug(folder), (when or datetime.now()).strftime("%Y%m%d")]
    return "_".join(p for p in parts if p) + ".zip"
