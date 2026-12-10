"""Corrections count on the move into a corrections stage, and re-planning the chapter's remaining stages.

A stage whose TAT kind is "corrections" is planned on its estimate (e.g. 250 corrections → 2 days). When a chapter
is moved INTO such a stage, the mover enters the real count; this module stores it in
ChapterInfo.tat_counts.corrections[stage] and re-chains only this chapter's remaining StageDetail planned dates in
working days (Sundays, 2nd/4th Saturdays and PeopleHub holidays are off — same calendar as the Planning page).
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.domains.workflow import stage_service
from app.domains.workflow.models import StageDetail, StageMaster
from app.services import tat

logger = logging.getLogger(__name__)

MAX_CORRECTIONS = 100_000


# ── calendar ──────────────────────────────────────────────────────────────────

def load_calendar() -> dict:
    try:
        from app.db.peoplehub_db import get_peoplehub_holidays_and_overrides
        return get_peoplehub_holidays_and_overrides() or {}
    except Exception as exc:  # PeopleHub unreachable: weekends only
        logger.info("Holiday calendar unavailable: %s", exc)
        return {}


def _calendar_sets(cal: Optional[dict]) -> tuple[set[str], set[str], set[str]]:
    cal = cal or {}
    hol = {str(h.get("date", "")).split("T")[0].strip() for h in cal.get("holidays") or []}
    off, on = set(), set()
    for o in cal.get("overrides") or []:
        d = str(o.get("date", "")).split("T")[0].strip()
        t = str(o.get("override_type") or "").strip().lower()
        if t in ("working day", "working"):
            on.add(d)
        elif t == "holiday":
            off.add(d)
    return hol, off, on


def is_day_off(d: date, cal: Optional[dict] = None) -> bool:
    hol, off, on = _calendar_sets(cal)
    key = d.isoformat()
    if key in on:
        return False
    if key in off or key in hol:
        return True
    wd = d.weekday()  # Mon=0 … Sun=6
    if wd == 6:
        return True
    if wd == 5 and math.ceil(d.day / 7) in (2, 4):
        return True
    return False


def ensure_working_day(d: date, cal: Optional[dict] = None) -> date:
    while is_day_off(d, cal):
        d += timedelta(days=1)
    return d


def next_working_day(d: date, cal: Optional[dict] = None) -> date:
    return ensure_working_day(d + timedelta(days=1), cal)


def due_after(start: date, days: int, cal: Optional[dict] = None) -> date:
    """Start day counts as day 1 (Planning page slaDueDate). 0 or 1 day → due the start day."""
    d = ensure_working_day(start, cal)
    for _ in range(max(0, days - 1)):
        d = next_working_day(d, cal)
    return d


def add_working_days(d: date, n: int, cal: Optional[dict] = None) -> date:
    """n working days after `d` (the day itself not counted)."""
    d = ensure_working_day(d, cal)
    for _ in range(max(0, n)):
        d = next_working_day(d, cal)
    return d


def working_days_between(a: date, b: date, cal: Optional[dict] = None) -> int:
    """Working days from `a` (included) up to `b` (excluded)."""
    n, d = 0, a
    while d < b:
        if not is_day_off(d, cal):
            n += 1
        d += timedelta(days=1)
    return n


def at_local(day: date, hour: int = 18) -> datetime:
    """The local day at `hour`:00 as a UTC datetime."""
    tz = stage_service.get_app_timezone()
    return datetime.combine(day, time(hour, 0), tzinfo=tz).astimezone(stage_service.utc_now().tzinfo)


def _at_local(day: date, ref: Optional[datetime]) -> datetime:
    """The day as a UTC datetime, keeping the existing row's local time of day (else 18:00 local)."""
    tz = stage_service.get_app_timezone()
    t = stage_service.as_utc(ref).astimezone(tz).time() if ref else time(18, 0)
    return datetime.combine(day, t, tzinfo=tz).astimezone(stage_service.utc_now().tzinfo)


# ── rules ─────────────────────────────────────────────────────────────────────

def _project(db: Session, code: str):
    from app.domains.projects.models import Project
    return db.query(Project).filter(Project.project_code == code).first()


def stage_rule(db: Session, stage_name: Optional[str], project_code: str) -> Optional[dict]:
    if not stage_name:
        return None
    sm = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    if not sm:
        return None
    proj = _project(db, project_code)
    return tat.effective_rule(sm, getattr(proj, "division_code", None) if proj else None)


def needs_corrections(db: Session, stage_name: Optional[str], project_code: str) -> Optional[dict]:
    """The corrections rule of `stage_name` for this project, or None when the stage isn't a corrections stage."""
    rule = stage_rule(db, stage_name, project_code)
    return rule if rule and rule.get("kind") == "corrections" else None


def validate_count(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Enter the number of corrections.")
    if n < 0 or n > MAX_CORRECTIONS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Corrections must be between 0 and {MAX_CORRECTIONS}.")
    return n


def _chapter_input(info, stage_name: str, corrections: Optional[int] = None) -> dict:
    tc = (info.tat_counts if info else None) or {}
    pages = getattr(info, "manuscript_pages", None) if info else None
    # Art files found (0 = none uploaded yet, not "zero art": then the PM's planned art count is used)
    art_files = getattr(info, "art_count", None) if info is not None else None
    counts = {"conversions": art_files} if art_files else {}
    counts.update(tc.get("counts") or {})
    corr = corrections if corrections is not None else (tc.get("corrections") or {}).get(stage_name)
    return {"pages": pages, "proof_pages": tc.get("proof_pages"), "counts": counts, "corrections": corr}


# ── re-plan ───────────────────────────────────────────────────────────────────

def replan_preview(db: Session, *, project: str, chapters: str, workflow: Optional[str], from_stage: str,
                   corrections: int, start: Optional[date] = None, cal: Optional[dict] = None) -> dict:
    """What re-planning would do: `from_stage` (the corrections stage) starts `start` (default today) with
    `corrections`, then each later stage of the chapter's workflow follows on the next working day."""
    cal = load_calendar() if cal is None else cal
    info = stage_service.chapter_info(db, project, chapters)
    proj = _project(db, project)
    level = tat.level_index(getattr(proj, "composition", None) if proj else None)
    client = getattr(proj, "division_code", None) if proj else None

    rows = stage_service.workflow_rows(db, workflow)
    names = [from_stage] + (stage_service.downstream_stages(rows, from_stage) if from_stage in rows else [])
    try:
        skipped = set(stage_service.project_skipped_stages(db, project, chapters) or [])
    except Exception:
        skipped = set()
    names = [n for i, n in enumerate(names) if i == 0 or n not in skipped]

    masters = {m.stage_name: m for m in db.execute(select(StageMaster).where(StageMaster.stage_name.in_(names))).scalars()}
    details = {d.stage_name: d for d in db.execute(select(StageDetail).where(
        StageDetail.project == project, StageDetail.chapters == chapters, StageDetail.stage_name.in_(names))).scalars()}

    out: list[dict] = []
    cursor = ensure_working_day(start or stage_service.today_local(), cal)
    how_first, days_first = "", None
    for i, name in enumerate(names):
        rule = tat.effective_rule(masters.get(name), client)
        days, how, est = tat.stage_days(rule, level, _chapter_input(info, name, corrections if i == 0 else None))
        n_days = int(math.ceil(days)) if days else 0
        if days is None:  # no TAT: keep the stage's current length
            sd = details.get(name)
            ps, pe = (stage_service.local_date(sd.planned_start_date), stage_service.local_date(sd.planned_end_date)) if sd else (None, None)
            n_days = max(1, (pe - ps).days + 1) if ps and pe else 1
        due = due_after(cursor, n_days, cal)
        sd = details.get(name)
        old_due = stage_service.local_date(sd.planned_end_date) if sd else None
        out.append({
            "stage_name": name, "days": n_days, "how": how, "estimated": bool(est) and i > 0,
            "start": cursor.isoformat(), "due": due.isoformat(),
            "old_due": old_due.isoformat() if old_due else None,
        })
        if i == 0:
            how_first, days_first = how, n_days
        cursor = next_working_day(due, cal)

    finish_old = next((r["old_due"] for r in reversed(out) if r["old_due"]), None)
    finish_new = out[-1]["due"] if out else None
    shift = None
    if finish_old and finish_new:
        shift = (date.fromisoformat(finish_new) - date.fromisoformat(finish_old)).days
    return {
        "stage_name": from_stage, "corrections": corrections, "days": days_first, "how": how_first,
        "stages": out, "finish_old": finish_old, "finish_new": finish_new, "finish_shift_days": shift,
    }


def save_count(db: Session, *, project: str, chapters: str, stage_name: str, corrections: int) -> None:
    info = stage_service.chapter_info(db, project, chapters)
    if not info:
        return
    tc = dict(info.tat_counts or {})
    corr = dict(tc.get("corrections") or {})
    corr[stage_name] = corrections
    tc["corrections"] = corr
    info.tat_counts = tc
    flag_modified(info, "tat_counts")


def apply_replan(db: Session, *, project: str, chapters: str, workflow: Optional[str], stage_name: str,
                 corrections: int, actor: Optional[str], start: Optional[date] = None) -> dict:
    """Save the count and re-chain this chapter's remaining planned dates (no commit)."""
    save_count(db, project=project, chapters=chapters, stage_name=stage_name, corrections=corrections)
    plan = replan_preview(db, project=project, chapters=chapters, workflow=workflow, from_stage=stage_name,
                          corrections=corrections, start=start)
    details = {d.stage_name: d for d in db.execute(select(StageDetail).where(
        StageDetail.project == project, StageDetail.chapters == chapters,
        StageDetail.stage_name.in_([s["stage_name"] for s in plan["stages"]]))).scalars()}
    for s in plan["stages"]:
        sd = details.get(s["stage_name"])
        if not sd:
            continue
        sd.planned_start_date = _at_local(date.fromisoformat(s["start"]), sd.planned_start_date)
        sd.planned_end_date = _at_local(date.fromisoformat(s["due"]), sd.planned_end_date)
    first = details.get(stage_name)
    if first is not None:
        from app.domains.workflow import custody
        shift = plan.get("finish_shift_days")
        msg = f"{stage_name}: {corrections} corrections → {plan['days']} day(s)"
        if shift:
            msg += f", finish {'+' if shift > 0 else ''}{shift} day(s)"
        custody.record_event(first, "replanned", actor, to_status=first.custody_status,
                             extra={"corrections": corrections, "days": plan["days"], "finish_shift_days": shift,
                                    "message": msg})
        plan["message"] = msg
    return plan


def suggest_count(db: Session, *, project: str, chapters: str, workflow: Optional[str], stage_name: str,
                  corrections: int, actor: Optional[str], start: Optional[date] = None) -> dict:
    """Save the count only; the planned dates stay as approved (a delay stays a delay).

    Returns what re-planning *would* give, so the PM sees it as a "TAT now Nd" suggestion on the Planning page
    and applies it with Adjust Planning + re-approve. No commit.
    """
    save_count(db, project=project, chapters=chapters, stage_name=stage_name, corrections=corrections)
    plan = replan_preview(db, project=project, chapters=chapters, workflow=workflow, from_stage=stage_name,
                          corrections=corrections, start=start)
    plan["applied"] = False
    msg = f"{stage_name}: {corrections} corrections → TAT {plan['days']} day(s); planned dates unchanged"
    plan["message"] = msg
    first = stage_service.get_detail(db, project, chapters, stage_name)
    if first is not None:
        from app.domains.workflow import custody
        custody.record_event(first, "corrections_entered", actor, to_status=first.custody_status,
                             extra={"corrections": corrections, "days": plan["days"], "message": msg})
    return plan


def replan_table_text(plan: dict) -> str:
    """Plain-text block for the move email: the re-plan, or (not applied) the PM's suggestion."""
    if not plan or not plan.get("stages"):
        return ""
    if plan.get("applied") is False:
        return (f"\nCorrections entered ({plan.get('message') or ''}).\n"
                "The planned dates are not changed; the PM can apply the new TAT with Adjust Planning.\n")
    lines = [f"\nRe-planned ({plan.get('message') or ''}):"]
    for s in plan["stages"]:
        old = s.get("old_due") or "—"
        lines.append(f"  {s['stage_name']}: {old} → {s['due']} ({s['days']} d)")
    return "\n".join(lines) + "\n"
