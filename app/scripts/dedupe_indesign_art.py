"""Remove duplicate InDesign art copies (``InDesign/artfile`` and ``InDesign/Links``).

The Art folder is the only home for art. Older InDesign generations copied every
chapter's art into ``InDesign/artfile`` and ``InDesign/Links`` (and copied
project-level art into ``chapter/Art``). This script deletes such a copy **only
when an identical file (same name + size + SHA-1) exists in the resolved Art
folder** (or the project's common art). Anything different or missing from Art is
kept and reported. Folders left empty are removed. The real Art folder is never
touched. Files registered in the database (``files.path`` / ``file_versions.path``)
are never deleted.

Dry-run by default (lists chapters, file counts and MB to free)::

    python -m app.scripts.dedupe_indesign_art            # report only
    python -m app.scripts.dedupe_indesign_art --apply    # delete identical copies
    python -m app.scripts.dedupe_indesign_art --root /data/uploads --no-db
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator

from app.services.file_service import (
    resolve_chapter_art_folder,
    resolve_project_common_art_files,
)

COPY_SUBFOLDERS = ("artfile", "links")


@dataclass
class ChapterPlan:
    project_dir: str
    chapter_dir: str
    chapter: str
    art_folder: str | None
    delete: list[str] = field(default_factory=list)
    keep: list[tuple[str, str]] = field(default_factory=list)  # (path, reason)
    bytes_to_free: int = 0

    @property
    def label(self) -> str:
        return f"{os.path.basename(self.project_dir)}/{self.chapter}"


def _norm(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def _sha1(path: str, cache: dict[str, str]) -> str:
    key = _norm(path)
    if key not in cache:
        h = hashlib.sha1()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        cache[key] = h.hexdigest()
    return cache[key]


def _walk_files(folder: str) -> Iterator[str]:
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() != "archive"]
        for f in files:
            yield os.path.join(root, f)


def _child_dir(parent: str, name_lower: str) -> str | None:
    try:
        for entry in os.scandir(parent):
            if entry.is_dir() and entry.name.lower() == name_lower:
                return entry.path
    except OSError:
        return None
    return None


def iter_chapter_dirs(root: str) -> Iterator[tuple[str, str, str]]:
    """Yield ``(project_dir, chapter_dir, chapter_name)`` for every
    ``{root}/{client}/{project}/{chapter}`` folder that has an ``InDesign`` folder."""
    if not os.path.isdir(root):
        return
    for client in sorted(os.scandir(root), key=lambda e: e.name):
        if not client.is_dir():
            continue
        for project in sorted(os.scandir(client.path), key=lambda e: e.name):
            if not project.is_dir():
                continue
            for chapter in sorted(os.scandir(project.path), key=lambda e: e.name):
                if chapter.is_dir() and _child_dir(chapter.path, "indesign"):
                    yield project.path, chapter.path, chapter.name


def plan_chapter(
    project_dir: str,
    chapter_dir: str,
    chapter_name: str,
    registered: set[str] | None = None,
    hash_cache: dict[str, str] | None = None,
) -> ChapterPlan:
    registered = registered or set()
    cache = hash_cache if hash_cache is not None else {}

    # Real art at project level (e.g. "Book 00 - Art/Art") — search without the chapter folder.
    project_art = resolve_chapter_art_folder(project_dir, None, chapter_name)
    chapter_art_dir = _child_dir(chapter_dir, "art")
    art_folder = project_art or resolve_chapter_art_folder(project_dir, chapter_dir, chapter_name)
    plan = ChapterPlan(project_dir, chapter_dir, chapter_name, art_folder)

    # Reference files: basename(lower) -> list of paths (Art folder + common art).
    refs: dict[str, list[str]] = {}
    ref_paths: list[str] = []
    if art_folder and os.path.isdir(art_folder):
        ref_paths.extend(_walk_files(art_folder))
    try:
        ref_paths.extend(resolve_project_common_art_files(project_dir))
    except Exception:
        pass
    for p in ref_paths:
        refs.setdefault(os.path.basename(p).lower(), []).append(p)

    def _check(cand: str) -> str | None:
        """None when ``cand`` is an identical copy of an Art file, else the reason to keep it."""
        if _norm(cand) in registered:
            return "registered in database"
        matches = refs.get(os.path.basename(cand).lower(), [])
        if not matches:
            return "not in Art folder"
        try:
            size = os.path.getsize(cand)
            same = [m for m in matches if _norm(m) != _norm(cand) and os.path.getsize(m) == size]
            if same and any(_sha1(m, cache) == _sha1(cand, cache) for m in same):
                return None
            return "differs from Art folder copy"
        except OSError as exc:
            return f"unreadable: {exc}"

    candidates: list[str] = []
    indesign_dir = _child_dir(chapter_dir, "indesign")
    if indesign_dir:
        for sub in COPY_SUBFOLDERS:
            sub_dir = _child_dir(indesign_dir, sub)
            if sub_dir:
                candidates.extend(_walk_files(sub_dir))

    for cand in sorted(candidates):
        reason = _check(cand)
        if reason is None:
            plan.delete.append(cand)
            plan.bytes_to_free += os.path.getsize(cand)
        else:
            plan.keep.append((cand, reason))

    # chapter/Art is a copy only when the real art lives at project level. It is removed
    # all-or-nothing: a half-emptied chapter/Art would still win over the project art.
    if project_art and chapter_art_dir and _norm(chapter_art_dir) != _norm(project_art):
        art_files = sorted(_walk_files(chapter_art_dir))
        reasons = {f: _check(f) for f in art_files}
        if art_files and all(r is None for r in reasons.values()):
            for f in art_files:
                plan.delete.append(f)
                plan.bytes_to_free += os.path.getsize(f)
        else:
            for f, r in reasons.items():
                plan.keep.append((f, r or "chapter Art folder has other files"))
    return plan


def _remove_empty_dirs(start: str, stop: str) -> None:
    """Remove ``start`` and its empty parents up to (not including) ``stop``."""
    cur = os.path.abspath(start)
    stop = os.path.abspath(stop)
    while cur.startswith(stop + os.sep) and cur != stop:
        try:
            if os.listdir(cur):
                return
            os.rmdir(cur)
        except OSError:
            return
        cur = os.path.dirname(cur)


def apply_plan(plan: ChapterPlan) -> int:
    removed = 0
    dirs: set[str] = set()
    for path in plan.delete:
        try:
            os.remove(path)
            removed += 1
            dirs.add(os.path.dirname(path))
        except OSError:
            continue
    for d in sorted(dirs, key=len, reverse=True):
        _remove_empty_dirs(d, plan.chapter_dir)
    return removed


def load_registered_paths() -> set[str]:
    """Physical paths referenced by the database (never deleted)."""
    from app import models
    from app.database import SessionLocal
    from app.domains.processing.service import resolve_physical_file_path
    from app.services.file_service import UPLOAD_DIR

    paths: set[str] = set()
    db = SessionLocal()
    try:
        for (p,) in db.query(models.File.path).filter(models.File.path.isnot(None)):
            paths.add(_norm(resolve_physical_file_path(p, UPLOAD_DIR)))
        for (p,) in db.query(models.FileVersion.path).filter(models.FileVersion.path.isnot(None)):
            paths.add(_norm(resolve_physical_file_path(p, UPLOAD_DIR)))
    finally:
        db.close()
    return paths


def run(
    root: str,
    apply: bool = False,
    registered: Iterable[str] | None = None,
    out: Callable[[str], None] = print,
) -> dict:
    registered_set = {_norm(p) for p in (registered or [])}
    cache: dict[str, str] = {}
    totals = {"chapters": 0, "files": 0, "bytes": 0, "kept": 0, "deleted": 0}
    mode = "APPLY" if apply else "DRY-RUN"
    out(f"[{mode}] Scanning {root}")
    for project_dir, chapter_dir, chapter_name in iter_chapter_dirs(root):
        plan = plan_chapter(project_dir, chapter_dir, chapter_name, registered_set, cache)
        if not plan.delete and not plan.keep:
            continue
        totals["chapters"] += 1
        totals["files"] += len(plan.delete)
        totals["bytes"] += plan.bytes_to_free
        totals["kept"] += len(plan.keep)
        out(
            f"{plan.label}: {len(plan.delete)} duplicate file(s), "
            f"{plan.bytes_to_free / (1024 * 1024):.1f} MB; kept {len(plan.keep)} "
            f"(art: {plan.art_folder or 'not found'})"
        )
        for path, reason in plan.keep:
            out(f"    keep {os.path.relpath(path, chapter_dir)} ({reason})")
        if apply:
            totals["deleted"] += apply_plan(plan)
    out(
        f"[{mode}] {totals['chapters']} chapter(s), {totals['files']} duplicate file(s), "
        f"{totals['bytes'] / (1024 * 1024):.1f} MB to free, {totals['kept']} kept"
        + (f", {totals['deleted']} deleted" if apply else " (run with --apply to delete)")
    )
    return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="delete identical copies (default: dry-run)")
    parser.add_argument("--root", default=None, help="uploads root (default: UPLOAD_DIR)")
    parser.add_argument("--no-db", action="store_true", help="do not read registered file paths from the database")
    args = parser.parse_args(argv)

    from app.services.file_service import UPLOAD_DIR

    registered: set[str] = set()
    if not args.no_db:
        try:
            registered = load_registered_paths()
        except Exception as exc:  # pragma: no cover - environment dependent
            print(f"Could not read the database ({exc}); use --no-db to run without it.", file=sys.stderr)
            return 2
    run(args.root or UPLOAD_DIR, apply=args.apply, registered=registered)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
