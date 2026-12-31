"""HOLD a chapter (files missing) or a whole project (all tracks), and resume it.

Holding never changes planned dates; it only blocks moving the chapter(s) on. Resuming re-plans the stages that
are not completed, in working days (same calendar as the Planning page, app/services/tat_replan.py):

* chapter resume: the held stage starts on the resume date and keeps its approved length (saved SLA days); every
  later not-completed stage follows on the next working day with its own saved length. Only that chapter changes.
* project resume: every not-completed stage of every chapter (Manuscript, Art, Design) moves forward by the number
  of working days the project was on hold; a stage that was in progress starts on the resume date. Chapters on
  their own hold stay on hold (their own Resume re-plans them).

Completed stages never change. The days on hold therefore don't count as delay.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.workflow import custody, stage_service
from app.domains.workflow.models import ChapterHold, ChapterInfo, StageDetail
from app.services import tat_replan

CHAPTER, PROJECT = "chapter", "project"
HOLD_STATUS = "Hold"
PROJECT_HOLD_STATUS = "On Hold"
MAX_REASON = 2000


# ── lookups ───────────────────────────────────────────────────────────────────

def open_project_hold(db: Session, project: str) -> Optional[ChapterHold]:
    return db.execute(select(ChapterHold).where(
        ChapterHold.project == project, ChapterHold.scope == PROJECT, ChapterHold.resolved_at.is_(None),
    ).order_by(ChapterHold.id.desc())).scalars().first()


def open_chapter_hold(db: Session, project: str, chapters: str) -> Optional[ChapterHold]:
    return db.execute(select(ChapterHold).where(
        ChapterHold.project == project, ChapterHold.scope == CHAPTER, ChapterHold.chapters == chapters,
        ChapterHold.resolved_at.is_(None),
    ).order_by(ChapterHold.id.desc())).scalars().first()


def open_holds(db: Session, project: str) -> list[ChapterHold]:
    return list(db.execute(select(ChapterHold).where(
        ChapterHold.project == project, ChapterHold.resolved_at.is_(None),
    ).order_by(ChapterHold.id)).scalars())


def ensure_movable(db: Session, project: Optional[str], chapters: Optional[str]) -> None:
    """409 while the project or this chapter is on hold (moves, bulk moves, task assignment)."""
    if not project:
        return
    ph = open_project_hold(db, project)
    if ph:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"Project is on hold — resume first ({ph.reason}).")
    if chapters:
        ch = open_chapter_hold(db, project, chapters)
        if ch:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail=f"{chapters} is on hold — resolve first ({ch.reason}).")


def ensure_not_frozen(db: Session, chapter, user=None) -> None:
    """409 when a chapter's files are frozen: the project or this chapter is on hold. Project Inputs are not frozen,
    and the project's PM (PM-level) and Admin keep access to the files."""
    if chapter is None or not getattr(chapter, "project", None):
        return
    if stage_service.chapter_track(chapter.chapters) == "intake":
        return
    if user is not None:
        from app.domains.workflow import access as _access
        if _access.is_admin(user):
            return
        proj = _project(db, chapter.project)
        if proj is not None and _access.can_send_inputs(db, user, proj):
            return
    ph = open_project_hold(db, chapter.project)
    if ph:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "PROJECT_ON_HOLD", "message": f"Project is on hold — files are frozen until it is resumed ({ph.reason})."})
    ch = open_chapter_hold(db, chapter.project, chapter.chapters)
    if ch:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "CHAPTER_ON_HOLD", "message": f"{chapter.chapters} is on hold — files are frozen until it is resumed ({ch.reason})."})


def serialize(h: ChapterHold) -> dict:
    return {
        "id": h.id, "scope": h.scope, "project": h.project, "chapters": h.chapters, "stage_name": h.stage_name,
        "reason": h.reason, "held_by": h.held_by,
        "held_at": h.held_at.isoformat() if h.held_at else None,
        "resolved_by": h.resolved_by, "resolved_at": h.resolved_at.isoformat() if h.resolved_at else None,
        "resume_date": stage_service.local_date(h.resume_date).isoformat() if h.resume_date else None,
        "resolution_note": h.resolution_note,
    }


def _reason(text: Optional[str]) -> str:
    r = (text or "").strip()
    if not r:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter what is missing / why.")
    return r[:MAX_REASON]


def _resume_day(value: Optional[date], cal: dict) -> date:
    return tat_replan.ensure_working_day(value or stage_service.today_local(), cal)


def _held_day(h: ChapterHold) -> date:
    return stage_service.local_date(h.held_at) or stage_service.today_local()


def _is_done(sd: StageDetail) -> bool:
    return (sd.stage_status or "").lower() in ("completed", "complete") or bool(sd.actual_end_date)


def _length(sd: StageDetail, cal: dict) -> int:
    """The stage's approved length in working days (saved SLA, else its planned span, else 1)."""
    if sd.sla and sd.sla > 0:
        return int(sd.sla)
    ps, pe = stage_service.local_date(sd.planned_start_date), stage_service.local_date(sd.planned_end_date)
    if ps and pe and pe >= ps:
        return max(1, tat_replan.working_days_between(ps, pe, cal) + (0 if tat_replan.is_day_off(pe, cal) else 1))
    return 1


def _iso(d: Optional[date]) -> Optional[str]:
    return d.isoformat() if d else None


def _project(db: Session, code: str):
    from app.domains.projects.models import Project
    return db.query(Project).filter(Project.project_code == code).first()


def _project_due(db: Session, code: str) -> Optional[date]:
    p = _project(db, code)
    d = getattr(p, "due_date", None) if p else None
    if isinstance(d, datetime):
        return stage_service.local_date(d)
    return d


def _set_dates(sd: StageDetail, start: date, due: date, actor: Optional[str], reason: str) -> None:
    before = (stage_service.local_date(sd.planned_start_date), stage_service.local_date(sd.planned_end_date))
    sd.planned_start_date = tat_replan._at_local(start, sd.planned_start_date)
    sd.planned_end_date = tat_replan._at_local(due, sd.planned_end_date)
    if sd.planned_end_date < sd.planned_start_date:
        sd.planned_end_date = sd.planned_start_date
    custody.record_event(sd, "replanned", actor, to_status=sd.custody_status, extra={
        "message": reason,
        "planned_start": {"from": _iso(before[0]), "to": start.isoformat()},
        "planned_end": {"from": _iso(before[1]), "to": due.isoformat()},
    })


# ── chapter hold ──────────────────────────────────────────────────────────────

def hold_chapters(db: Session, project: str, chapters: list[ChapterInfo], reason: str, actor: Optional[str]) -> list[ChapterHold]:
    """Put chapters on hold (no commit). Dates don't change."""
    why = _reason(reason)
    if open_project_hold(db, project):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The whole project is already on hold.")
    out = []
    for info in chapters:
        if open_chapter_hold(db, project, info.chapters):
            continue  # already on hold
        h = ChapterHold(scope=CHAPTER, project=project, chapters=info.chapters, stage_name=info.stage_name,
                        reason=why, prev_status=info.status, held_by=actor, held_at=stage_service.utc_now())
        db.add(h)
        info.status = HOLD_STATUS
        out.append(h)
    return out


def _chapter_plan(db: Session, project: str, info: ChapterInfo, stage_name: Optional[str], start: date, cal: dict) -> list[dict]:
    """New dates for the chapter's not-completed stages from `stage_name` on, starting `start`."""
    rows = stage_service.workflow_rows(db, info.workflow)
    first = stage_name or info.stage_name
    names = [first] + (stage_service.downstream_stages(rows, first) if first in rows else [])
    try:
        skipped = set(stage_service.project_skipped_stages(db, project, info.chapters) or [])
    except Exception:
        skipped = set()
    names = [n for i, n in enumerate(names) if i == 0 or n not in skipped]
    details = {d.stage_name: d for d in db.execute(select(StageDetail).where(
        StageDetail.project == project, StageDetail.chapters == info.chapters,
        StageDetail.stage_name.in_(names))).scalars()}
    out, cursor = [], start
    for name in names:
        sd = details.get(name)
        if sd is None or _is_done(sd):
            continue
        n = _length(sd, cal)
        due = tat_replan.due_after(cursor, n, cal)
        out.append({
            "stage_name": name, "days": n, "row_id": sd.id,
            "old_start": _iso(stage_service.local_date(sd.planned_start_date)),
            "old_due": _iso(stage_service.local_date(sd.planned_end_date)),
            "start": cursor.isoformat(), "due": due.isoformat(),
        })
        cursor = tat_replan.next_working_day(due, cal)
    return out


def resume_chapter_preview(db: Session, project: str, info: ChapterInfo, resume_date: Optional[date],
                           cal: Optional[dict] = None) -> dict:
    cal = tat_replan.load_calendar() if cal is None else cal
    h = open_chapter_hold(db, project, info.chapters)
    if not h:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{info.chapters} is not on hold.")
    day = _resume_day(resume_date, cal)
    stages = _chapter_plan(db, project, info, h.stage_name, day, cal)
    finish = stages[-1]["due"] if stages else None
    proj_due = _project_due(db, project)
    return {
        "hold": serialize(h), "resume_date": day.isoformat(),
        "held_days": tat_replan.working_days_between(_held_day(h), day, cal),
        "stages": stages, "finish": finish, "project_due": _iso(proj_due),
        "exceeds_project_due": bool(finish and proj_due and finish > proj_due.isoformat()),
    }


def resume_chapter(db: Session, project: str, info: ChapterInfo, resume_date: Optional[date], note: Optional[str],
                   actor: Optional[str]) -> dict:
    """Re-plan only this chapter's not-completed stages from the resume date; close the hold (no commit)."""
    if open_project_hold(db, project):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The whole project is on hold — resume the project first.")
    cal = tat_replan.load_calendar()
    plan = resume_chapter_preview(db, project, info, resume_date, cal)
    rows = {r.id: r for r in db.execute(select(StageDetail).where(
        StageDetail.id.in_([s["row_id"] for s in plan["stages"]]))).scalars()}
    for s in plan["stages"]:
        sd = rows.get(s["row_id"])
        if sd is not None:
            _set_dates(sd, date.fromisoformat(s["start"]), date.fromisoformat(s["due"]), actor, "Resumed from hold")
    h = open_chapter_hold(db, project, info.chapters)
    h.resolved_by, h.resolved_at = actor, stage_service.utc_now()
    h.resume_date = tat_replan.at_local(date.fromisoformat(plan["resume_date"]), 9)
    h.resolution_note = (note or "").strip()[:MAX_REASON] or None
    info.status = h.prev_status if h.prev_status and h.prev_status != HOLD_STATUS else "In-progress"
    plan["hold"] = serialize(h)
    return plan


# ── project hold ──────────────────────────────────────────────────────────────

def hold_project(db: Session, project, reason: str, actor: Optional[str]) -> ChapterHold:
    """Hold every chapter of the project on all tracks (no commit). Dates don't change."""
    why = _reason(reason)
    code = project.project_code
    if open_project_hold(db, code):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The project is already on hold.")
    h = ChapterHold(scope=PROJECT, project=code, chapters=None, reason=why, prev_status=project.status,
                    held_by=actor, held_at=stage_service.utc_now())
    db.add(h)
    project.status = PROJECT_HOLD_STATUS
    return h


def _project_shift(db: Session, code: str, held: date, day: date, cal: dict) -> tuple[int, list[dict]]:
    n = tat_replan.working_days_between(held, day, cal)
    own_hold = {h.chapters for h in open_holds(db, code) if h.scope == CHAPTER}
    out = []
    for sd in db.execute(select(StageDetail).where(StageDetail.project == code).order_by(StageDetail.id)).scalars():
        if _is_done(sd) or sd.chapters in own_hold:
            continue
        ps, pe = stage_service.local_date(sd.planned_start_date), stage_service.local_date(sd.planned_end_date)
        if not ps or not pe:
            continue
        in_progress = bool(sd.actual_start_date)
        new_s = day if in_progress else tat_replan.add_working_days(ps, n, cal)
        new_e = tat_replan.add_working_days(pe, n, cal)
        if new_e < new_s:
            new_e = new_s
        out.append({"row_id": sd.id, "chapters": sd.chapters, "stage_name": sd.stage_name,
                    "track": stage_service.chapter_track(sd.chapters),
                    "old_start": ps.isoformat(), "old_due": pe.isoformat(),
                    "start": new_s.isoformat(), "due": new_e.isoformat()})
    return n, out


def resume_project_preview(db: Session, project, resume_date: Optional[date], extend_due: bool = False,
                           cal: Optional[dict] = None) -> dict:
    cal = tat_replan.load_calendar() if cal is None else cal
    code = project.project_code
    h = open_project_hold(db, code)
    if not h:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The project is not on hold.")
    day = _resume_day(resume_date, cal)
    n, rows = _project_shift(db, code, _held_day(h), day, cal)
    tracks: dict[str, dict] = {}
    for r in rows:
        t = tracks.setdefault(r["track"], {"track": r["track"], "chapters": set(), "stages": 0,
                                            "last_due_before": None, "last_due_after": None})
        t["chapters"].add(r["chapters"])
        t["stages"] += 1
        t["last_due_before"] = max(filter(None, [t["last_due_before"], r["old_due"]]))
        t["last_due_after"] = max(filter(None, [t["last_due_after"], r["due"]]))
    order = {"manuscript": 0, "art": 1, "design": 2, "cover": 3}
    track_list = sorted(({**t, "chapters": len(t["chapters"])} for t in tracks.values()),
                        key=lambda t: order.get(t["track"], 9))
    due = _project_due(db, code)
    new_due = tat_replan.add_working_days(due, n, cal) if (due and extend_due) else due
    finish = max((r["due"] for r in rows), default=None)
    return {
        "hold": serialize(h), "resume_date": day.isoformat(), "held_days": n, "tracks": track_list,
        "project_due": _iso(due), "project_due_after": _iso(new_due),
        "exceeds_project_due": bool(finish and new_due and finish > new_due.isoformat()),
        "chapters_on_own_hold": sorted({x.chapters for x in open_holds(db, code) if x.scope == CHAPTER}),
        "rows": rows,
    }


def resume_project(db: Session, project, resume_date: Optional[date], extend_due: bool, note: Optional[str],
                   actor: Optional[str]) -> dict:
    """Move every not-completed stage by the held working days; restore the project status (no commit)."""
    cal = tat_replan.load_calendar()
    plan = resume_project_preview(db, project, resume_date, extend_due, cal)
    rows = {r.id: r for r in db.execute(select(StageDetail).where(
        StageDetail.id.in_([r["row_id"] for r in plan["rows"]]))).scalars()}
    for r in plan["rows"]:
        sd = rows.get(r["row_id"])
        if sd is not None:
            _set_dates(sd, date.fromisoformat(r["start"]), date.fromisoformat(r["due"]), actor, "Project resumed from hold")
    if extend_due and plan["project_due_after"]:
        project.due_date = date.fromisoformat(plan["project_due_after"])
    h = open_project_hold(db, project.project_code)
    h.resolved_by, h.resolved_at = actor, stage_service.utc_now()
    h.resume_date = tat_replan.at_local(date.fromisoformat(plan["resume_date"]), 9)
    h.resolution_note = (note or "").strip()[:MAX_REASON] or None
    project.status = h.prev_status if h.prev_status and h.prev_status != PROJECT_HOLD_STATUS else "Active"
    plan["hold"] = serialize(h)
    return plan


# ── resume through the Planning page ──────────────────────────────────────────
# The PM sets the received date of the current stage on the Planning page and re-approves the not-completed stages
# (that saves the new dates). These only close the hold and restore the status — no dates change here.

def _close(h: ChapterHold, resume_date: Optional[date], note: Optional[str], actor: Optional[str]) -> None:
    day = resume_date or stage_service.today_local()
    h.resolved_by, h.resolved_at = actor, stage_service.utc_now()
    h.resume_date = tat_replan.at_local(day, 9)
    h.resolution_note = (note or "").strip()[:MAX_REASON] or None


def close_chapter_hold(db: Session, project: str, info: ChapterInfo, resume_date: Optional[date],
                       note: Optional[str], actor: Optional[str]) -> dict:
    """Close the chapter's hold after its re-plan was approved (no commit)."""
    if open_project_hold(db, project):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The whole project is on hold — resume the project first.")
    h = open_chapter_hold(db, project, info.chapters)
    if not h:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{info.chapters} is not on hold.")
    _close(h, resume_date, note, actor)
    if info.status == HOLD_STATUS:
        info.status = h.prev_status if h.prev_status and h.prev_status != HOLD_STATUS else "In-progress"
    return serialize(h)


def close_project_hold(db: Session, project, resume_date: Optional[date], note: Optional[str],
                       actor: Optional[str]) -> dict:
    """Close the project hold after the re-plan was approved; restore the project status (no commit)."""
    h = open_project_hold(db, project.project_code)
    if not h:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The project is not on hold.")
    _close(h, resume_date, note, actor)
    project.status = h.prev_status if h.prev_status and h.prev_status != PROJECT_HOLD_STATUS else "Active"
    return serialize(h)
