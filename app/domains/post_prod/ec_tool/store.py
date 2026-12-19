"""Where EC Tool projects keep their files: <root>/p<id>/batch_<n>/input/…, template/, outputs/, state.json.

Every path is built from ids and cleaned names, so nothing from an upload can leave the project folder.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from app.core.paths import UPLOADS_DIR


def root() -> Path:
    return Path(os.getenv("EC_TOOL_STORE") or (UPLOADS_DIR / "ec_tool")).resolve()


def project_dir(pid: int) -> Path:
    return root() / f"p{int(pid)}"


def safe_rel(name: str) -> str:
    parts = [re.sub(r"[\x00-\x1f<>:\"|?*]", "_", p) for p in re.split(r"[\\/]+", name or "") if p and p not in (".", "..")]
    return "/".join(parts) or "upload"


def inside(base: Path, rel: str) -> Path:
    p = (base / safe_rel(rel)).resolve()
    if base.resolve() not in p.parents and p != base.resolve():
        raise ValueError("path outside the project folder")
    return p


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def save(base: Path, rel: str, data: bytes) -> Path:
    p = inside(base, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def rel_to_root(p: Path) -> str:
    return str(p.resolve().relative_to(root()))


def abs_path(stored: str) -> Path:
    p = (root() / stored).resolve()
    if root() not in p.parents:
        raise ValueError("bad stored path")
    return p


# ---- merged chapter state (gzip JSON; a big book's state is several MB)

def _state_path(pid: int) -> Path:
    return project_dir(pid) / "state.json.gz"


def load_state(pid: int) -> dict:
    p = _state_path(pid)
    if not p.exists():
        return {"files": [], "chapters": [], "overrides": {}, "grouping": None, "art_meta": [], "pickups": None}
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return json.load(f)


def save_state(pid: int, state: dict) -> None:
    p = _state_path(pid)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, p)


def batch_json(pid: int, n: int, name: str, data: dict | None = None) -> dict | None:
    """Read (data None) or write a batch's working JSON (the files it read, its merge plan)."""
    p = project_dir(pid) / f"batch_{int(n)}" / f"{name}.json.gz"
    if data is None:
        if not p.exists():
            return None
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def purge(pid: int) -> None:
    shutil.rmtree(project_dir(pid), ignore_errors=True)
