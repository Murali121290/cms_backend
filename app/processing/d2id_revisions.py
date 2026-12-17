import json
import logging
import os
import re
import tempfile
import zipfile
from pathlib import Path

from app.core.paths import DATA_DIR, UPLOADS_DIR

logger = logging.getLogger("app.processing")

REVISION_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def get_d2id_revisions_dir() -> Path:
    """Return the shared runtime directory where d2id revision maps are stored."""
    return DATA_DIR / "d2id" / "revisions"


def save_revision_json_bytes(
    raw_bytes: bytes,
    revisions_dir: Path | None = None,
    log: logging.Logger | None = None,
) -> str | None:
    """
    Parse a d2id revision.json payload and persist it as <revisions_dir>/<id>.json.
    Returns the revision id if saved, or None if invalid.
    """
    active_logger = log or logger
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        active_logger.warning(f"Failed to parse d2id revision.json: {exc}")
        return None

    if not isinstance(data, dict):
        active_logger.warning("Skipping d2id revision.json: root JSON value is not an object")
        return None

    rev_id = data.get("id")
    if not isinstance(rev_id, str) or not REVISION_ID_RE.match(rev_id):
        active_logger.warning(f"Skipping d2id revision.json: invalid or missing 'id' ({rev_id!r})")
        return None

    target_dir = Path(revisions_dir) if revisions_dir is not None else get_d2id_revisions_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"{rev_id}.json"

    fd, tmp_path = tempfile.mkstemp(dir=str(target_dir), prefix=f".{rev_id}_", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out_f:
            out_f.write(raw_bytes)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    active_logger.info(f"Saved d2id revision map: {target_path}")
    return rev_id


def save_revision_json_from_zip(
    zf: zipfile.ZipFile,
    revisions_dir: Path | None = None,
    log: logging.Logger | None = None,
) -> str | None:
    """
    Extract revision.json (or *_revision.json fallback) from a conversion ZIP
    and save it under revisions/<id>.json.
    """
    names = [n for n in zf.namelist() if not n.endswith("/") and not n.endswith("\\")]
    candidate = next(
        (n for n in names if os.path.basename(n).lower() == "revision.json"),
        None,
    )
    if candidate is None:
        candidate = next(
            (n for n in names if os.path.basename(n).lower().endswith("_revision.json")),
            None,
        )
    if candidate is None:
        return None

    return save_revision_json_bytes(zf.read(candidate), revisions_dir=revisions_dir, log=log)


def backfill_existing_revisions(
    uploads_dir: Path | None = None,
    revisions_dir: Path | None = None,
    log: logging.Logger | None = None,
) -> int:
    """
    Scan existing chapter Stages/R*/revision.json files and copy any missing
    entries into revisions/<id>.json. Returns count of newly indexed revisions.
    """
    active_logger = log or logger
    root_uploads = Path(uploads_dir) if uploads_dir is not None else UPLOADS_DIR
    target_dir = Path(revisions_dir) if revisions_dir is not None else get_d2id_revisions_dir()
    if not root_uploads.exists():
        return 0

    copied = 0
    skip_dirs = {"archive", "_work", "manuscript", "xml", "indesign", "art", "artfile", "links"}
    for current_root, dirs, files in os.walk(root_uploads):
        dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
        parent_name = os.path.basename(os.path.dirname(current_root)).lower()
        curr_name = os.path.basename(current_root).lower()
        if parent_name != "stages" and curr_name != "proof":
            continue
        for fname in files:
            low = fname.lower()
            if low != "revision.json" and not low.endswith("_revision.json"):
                continue
            rev_file = Path(current_root) / fname
            try:
                raw_bytes = rev_file.read_bytes()
                data = json.loads(raw_bytes.decode("utf-8"))
                rev_id = data.get("id") if isinstance(data, dict) else None
                if isinstance(rev_id, str) and REVISION_ID_RE.match(rev_id):
                    dest = target_dir / f"{rev_id}.json"
                    if not dest.exists():
                        if save_revision_json_bytes(raw_bytes, revisions_dir=target_dir, log=active_logger):
                            copied += 1
            except Exception as exc:
                active_logger.debug(f"Skipping unreadable revision file {rev_file}: {exc}")
    return copied


def resolve_revision_json_path(
    rev_id: str,
    revisions_dir: Path | None = None,
    uploads_dir: Path | None = None,
) -> Path | None:
    """
    Return the path to <revisions_dir>/<rev_id>.json if valid and present.
    Falls back to backfilling from Stages/R*/revision.json if not yet indexed.
    """
    if not isinstance(rev_id, str) or not REVISION_ID_RE.match(rev_id):
        return None

    target_dir = Path(revisions_dir) if revisions_dir is not None else get_d2id_revisions_dir()
    target_path = target_dir / f"{rev_id}.json"
    if target_path.is_file():
        return target_path

    backfill_existing_revisions(uploads_dir=uploads_dir, revisions_dir=target_dir)
    return target_path if target_path.is_file() else None
