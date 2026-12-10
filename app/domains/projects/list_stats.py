"""Extra per-project numbers for the projects list (grid / list / table views).

Additive only: these values are sent as NEW fields next to the existing project summary
(chapter_status_counts, current_stages, ms_pages, proof_pages, wms_chapter_total). Existing fields
such as chapter_count, estimated_pages and actual_pages are not touched.

Everything is computed for a whole page of projects with a fixed number of grouped queries (no N+1).
"""
from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import Iterable

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app import models
from app.domains.workflow import custody
from app.domains.workflow.models import ChapterInfo, StageDetail

logger = logging.getLogger(__name__)

STATUS_KEYS = ("not_started", "in_progress", "with_qa", "ready_to_move", "completed")

# chapter_details rows that are support tracks, not chapters of the book.
_NON_CHAPTER_NAMES = {"ce support"}

# Lazily backfill page_count for at most this many legacy Proof PDFs per request.
_MAX_LAZY_PAGE_COUNTS = 50


def _is_chapter(name: str | None) -> bool:
    from app.domains.workflow import stage_service
    low = (name or "").strip().lower()
    if low in _NON_CHAPTER_NAMES:
        return False
    return stage_service.chapter_track(name) != "intake"


def _empty() -> dict:
    return {
        "chapter_status_counts": {k: 0 for k in STATUS_KEYS},
        "current_stages": [],
        "ms_pages": None,
        "proof_pages": None,
        "wms_chapter_total": 0,
    }


def _bucket(chapter_status: str | None, stage_row) -> str:
    st = (chapter_status or "").strip().lower()
    if st in ("complete", "completed"):
        return "completed"
    if stage_row is None:
        return "not_started"
    cs = custody.effective_custody(stage_row)
    return {
        custody.UNASSIGNED: "not_started",
        custody.IN_PROGRESS: "in_progress",
        custody.RETURNED: "with_qa",
        custody.APPROVED: "ready_to_move",
        custody.TRANSITIONED: "completed",
    }.get(cs, "not_started")


class _StageRow:
    """Light stand-in for StageDetail so custody.effective_custody can be reused on query tuples."""
    __slots__ = ("custody_status", "stage_status", "assignee_name")

    def __init__(self, custody_status, stage_status, assignee_name):
        self.custody_status = custody_status
        self.stage_status = stage_status
        self.assignee_name = assignee_name


def compute_project_list_stats(db: Session, projects: Iterable) -> dict[int, dict]:
    """Return {project.id: {chapter_status_counts, current_stages, ms_pages, proof_pages, wms_chapter_total}}."""
    projects = list(projects)
    out: dict[int, dict] = {p.id: _empty() for p in projects}
    code_to_id = {}
    for p in projects:
        code = getattr(p, "project_code", None) or getattr(p, "code", None)
        if code:
            code_to_id[code] = p.id
    if not code_to_id:
        return out
    codes = list(code_to_id)

    try:
        # 1. Chapters of every project on the page.
        chapters = (
            db.query(ChapterInfo.id, ChapterInfo.project, ChapterInfo.chapters, ChapterInfo.stage_name,
                     ChapterInfo.status, ChapterInfo.manuscript_pages)
            .filter(ChapterInfo.project.in_(codes))
            .all()
        )
        chapters = [c for c in chapters if _is_chapter(c.chapters)]

        # 2. The stage row of each chapter's current stage (latest row wins).
        stage_rows = (
            db.query(StageDetail.id, StageDetail.project, StageDetail.chapters, StageDetail.custody_status,
                     StageDetail.stage_status, StageDetail.assignee_name)
            .join(ChapterInfo, and_(
                StageDetail.project == ChapterInfo.project,
                StageDetail.chapters == ChapterInfo.chapters,
                StageDetail.stage_name == ChapterInfo.stage_name,
            ))
            .filter(ChapterInfo.project.in_(codes))
            .order_by(StageDetail.id)
            .all()
        )
        current_row = {}
        for r in stage_rows:
            current_row[(r.project, r.chapters)] = _StageRow(r.custody_status, r.stage_status, r.assignee_name)

        # 3. Latest Proof PDF per chapter.
        chapter_ids = [c.id for c in chapters]
        latest_proof: dict = {}
        if chapter_ids:
            proofs = (
                db.query(models.File.id, models.File.chapter_id, models.File.page_count, models.File.path,
                         models.File.uploaded_at)
                .filter(
                    models.File.chapter_id.in_(chapter_ids),
                    models.File.category == "Proof",
                    func.lower(models.File.filename).like("%.pdf"),
                )
                .all()
            )
            for f in proofs:
                key = (f.uploaded_at is not None, f.uploaded_at or 0, f.id)
                prev = latest_proof.get(f.chapter_id)
                if prev is None or key > prev[0]:
                    latest_proof[f.chapter_id] = (key, f)
        proof_pages_by_chapter = _proof_pages(db, {cid: f for cid, (_, f) in latest_proof.items()})
    except Exception as exc:
        logger.warning("project list stats failed: %s", exc)
        return out

    stage_counter: dict[int, Counter] = defaultdict(Counter)
    for c in chapters:
        pid = code_to_id.get(c.project)
        if pid is None:
            continue
        entry = out[pid]
        entry["wms_chapter_total"] += 1
        bucket = _bucket(c.status, current_row.get((c.project, c.chapters)))
        entry["chapter_status_counts"][bucket] += 1
        if bucket != "completed" and c.stage_name:
            stage_counter[pid][c.stage_name] += 1
        if c.manuscript_pages:
            entry["ms_pages"] = (entry["ms_pages"] or 0) + int(c.manuscript_pages)
        pages = proof_pages_by_chapter.get(c.id)
        if pages:
            entry["proof_pages"] = (entry["proof_pages"] or 0) + int(pages)

    for pid, counter in stage_counter.items():
        out[pid]["current_stages"] = [
            {"stage": stage, "count": n}
            for stage, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    return out


def _proof_pages(db: Session, latest: dict) -> dict:
    """{chapter_id: page_count}; counts legacy Proof PDFs (page_count NULL) once and stores the result."""
    from app.domains.files.page_count import count_pdf_pages

    result = {}
    tried = 0
    updates = {}
    for chapter_id, f in latest.items():
        pages = f.page_count
        if pages is None and tried < _MAX_LAZY_PAGE_COUNTS:
            tried += 1
            pages = count_pdf_pages(f.path)
            if pages is not None:
                updates[f.id] = pages
        if pages:
            result[chapter_id] = pages
    if updates:
        try:
            for file_id, pages in updates.items():
                db.query(models.File).filter(models.File.id == file_id).update(
                    {models.File.page_count: pages}, synchronize_session=False)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.debug("page_count backfill failed: %s", exc)
    return result
