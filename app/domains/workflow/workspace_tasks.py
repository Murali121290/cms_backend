"""Workspace task actions (custody lifecycle) and the stage schedule.

Routers in app/routers/workspace_v2.py call these; they authenticate, this module authorises,
validates the state machine, writes, audits and queues notifications.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable, Optional

from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.workflow import access, custody, stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster
from app.utils.timezone import get_app_timezone

logger = logging.getLogger(__name__)

MAX_SCHEDULE_ROWS = 1000
MAX_SCHEDULE_DAYS = 120


# ── helpers ───────────────────────────────────────────────────────────────────

def serialize(db: Session, sd: StageDetail) -> dict:
    from app.domains.projects.dashboard_service import WorkspaceContext
    ctx = WorkspaceContext(db)
    ctx.preload([sd])
    return ctx.item(sd)


def _serializer(db: Session) -> Callable[[StageDetail], dict]:
    return lambda sd: serialize(db, sd)


def load_task(db: Session, task_id: int) -> StageDetail:
    sd = db.get(StageDetail, task_id)
    if not sd:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    return sd


def release_chapter_locks(db: Session, sd: StageDetail, *, keep_user_id: Optional[int] = None) -> int:
    """Clear editor check-outs on the chapter's files when custody changes hands (hand back, review, move,
    reassign), so a file is never left locked by someone who no longer holds the chapter. No commit."""
    from app.domains.files import lock_service

    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    if not info:
        return 0
    # Closes each lock session as custody_change (time recorded); processing jobs keep their lock.
    return lock_service.release_for_custody_change(db, info.id, keep_user_id=keep_user_id)


def _ensure_custody_stage(db: Session, sd: StageDetail) -> None:
    """Assign / hand back / QA don't apply to direct-move (single-person) stages."""
    if stage_service.is_direct_move(db, sd.stage_name):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"{sd.stage_name} moves chapters directly — use Move to next stage.")


def _ensure_manage(db: Session, actor: User, sd: StageDetail) -> None:
    if not access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"You don't manage the {sd.stage_name} stage.")


def _user(db: Session, username: Optional[str]) -> Optional[User]:
    if not username:
        return None
    return db.execute(select(User).where(User.username == username)).scalars().first()


def _name(u: Optional[User], fallback: Optional[str] = None) -> str:
    if not u:
        return fallback or "—"
    return f"{u.first_name or ''} {u.last_name or ''}".strip() or u.username


def _send_later(background: Optional[BackgroundTasks], to: list[str], subject: str, body: str, cc: Optional[list[str]] = None,
                html: Optional[str] = None) -> None:
    """Queue an email after the response; delivery problems are logged, never surfaced as errors."""
    to = [e for e in dict.fromkeys(to) if e]
    cc = [e for e in dict.fromkeys(cc or []) if e and e not in to]
    if not to:
        return

    def _job():
        try:
            from app.domains.notifications.email_service import send_email
            send_email(to_email=", ".join(to), subject=subject, text_body=body, html_body=html, cc_emails=cc or None)
        except Exception as exc:  # pragma: no cover - SMTP is environment specific
            logger.warning("Workspace notification not sent (%s): %s", subject, exc)

    if background is not None:
        background.add_task(_job)
    else:
        _job()


# ── assign ────────────────────────────────────────────────────────────────────

def check_assign_due(sd: StageDetail, new_due: date) -> None:
    """An assignee's due date must fall between today and the stage due date (the stage's day budget)."""
    today = stage_service.today_local()
    if new_due < today:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The due date can't be in the past.")
    cap = stage_service.max_assign_due(sd)
    if cap and new_due > cap:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"The due date can't be after the {sd.stage_name} stage due date ({cap.strftime('%d %b %Y')}).")


def validate_qa(db: Session, sd: StageDetail, qa: Optional[str], worker: Optional[str]) -> Optional[User]:
    """The QA person must be an active user allowed in the stage, and not the worker."""
    if not qa:
        return None
    if worker and qa == worker:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The QA person can't be the same as the worker.")
    person = stage_service.validate_assignee(db, qa)
    stage_service.ensure_role_allowed(db, person, sd.stage_name)
    return person


def assign_task(db: Session, actor: User, task_id: int, *, assignee: Optional[str], priority: Optional[str] = None,
                planned_end_date: Optional[datetime] = None, notes: Optional[str] = None, notify: bool = True,
                expected: Optional[str] = None, background: Optional[BackgroundTasks] = None,
                qa_assignee: Optional[str] = None) -> StageDetail:
    """Assign the worker (and the QA person). From Unassigned a QA person is required; on a reassign the
    current QA person is kept unless a new one is given. Unassigning clears both.

    Direct-move (single-person) stage: the stage owner assigns a team member with no QA person; that member
    moves the chapter to the next stage when they finish (see can_move)."""
    sd = load_task(db, task_id)
    direct = stage_service.is_direct_move(db, sd.stage_name)
    _ensure_manage(db, actor, sd)
    if assignee:  # no assigning before the chapter reaches the stage; clearing an early assignment is fine
        stage_service.ensure_live(db, sd)
        if stage_service.chapter_track(sd.chapters) != "intake":
            from app.services import chapter_hold
            chapter_hold.ensure_movable(db, sd.project, sd.chapters)
    ser = _serializer(db)
    custody.check_expected(sd, expected, ser)
    before = custody.ensure_allowed(sd, "assign", ser)
    person = stage_service.validate_assignee(db, assignee)
    stage_service.ensure_role_allowed(db, person, sd.stage_name)
    old_qa = sd.qa_assignee
    new_qa = None if direct else ((qa_assignee or sd.qa_assignee) if assignee else None)
    if assignee and not new_qa and not direct:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Pick a QA person for this chapter.")
    qa_person = validate_qa(db, sd, new_qa, assignee)

    due_extra: dict = {}
    if planned_end_date:
        if planned_end_date.tzinfo is None:  # the UI sends a local "YYYY-MM-DDT23:59:59" (end of the due day)
            planned_end_date = get_app_timezone().localize(planned_end_date)
        new_due = stage_service.local_date(planned_end_date)
        if new_due != stage_service.local_date(sd.planned_end_date):
            stage_due = stage_service.stage_due_date(sd)
            check_assign_due(sd, new_due)
            # Remember the planner's stage due so later edits are still capped by it, not by this date.
            due_extra = {"stage_due": stage_due.isoformat() if stage_due else None,
                         "due": new_due.isoformat()}

    old = sd.assignee_name
    sd.assignee_name = assignee
    sd.qa_assignee = new_qa
    if assignee and not sd.actual_start_date:
        sd.actual_start_date = stage_service.utc_now()
    if priority:
        sd.priority = priority
    if due_extra:
        sd.planned_end_date = stage_service.as_utc(planned_end_date)
        # A chapter that arrived before its planned start can be given a due date before that start:
        # it has started now, so pull the planned start in (stages_details requires end >= start).
        start = stage_service.as_utc(sd.planned_start_date)
        if start and sd.planned_end_date < start:
            new_start = min(start, stage_service.utc_now(), sd.planned_end_date)
            due_extra["planned_start_moved_from"] = start.isoformat()
            sd.planned_start_date = new_start
    if notes is not None:
        sd.assignment_notes = notes.strip() or None
    after = custody.IN_PROGRESS if assignee else custody.UNASSIGNED
    custody.set_status(sd, after)
    sd.assigned_by = actor.username if assignee else sd.assigned_by
    custody.record_event(sd, "assign" if assignee else "unassign", actor.username, from_status=before, to_status=after,
                         notes=notes, extra={"assignee": assignee, "previous_assignee": old, "priority": sd.priority,
                                             "qa_assignee": new_qa, "previous_qa": old_qa, **due_extra})
    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    if not info and stage_service.chapter_track(sd.chapters) == "intake":
        info = stage_service.chapter_info(db, sd.project, "Inputs")
    if info and info.stage_name == sd.stage_name:
        info.current_assignee_name = assignee
    # The MA batch's assignee (not a stage run in parallel with MA on the same Inputs row, e.g. CE assessment)
    if stage_service.chapter_track(sd.chapters) == "intake" and sd.stage_name == "Manuscript Analysis":
        import re as _re
        from app.domains.projects.models import Project
        from sqlalchemy.orm.attributes import flag_modified
        proj = db.query(Project).filter(Project.project_code == sd.project).first()
        if proj:
            m = _re.match(r"^inputs\s+b(\d+)$", (sd.chapters or "").strip(), _re.IGNORECASE)
            b_no = int(m.group(1)) if m else 1
            fd = dict(proj.file_details or {}) if isinstance(proj.file_details, dict) else {}
            ma_meta = dict(fd.get("ma_first") or {})
            batches = dict(ma_meta.get("batches") or {})
            b_entry = dict(batches.get(str(b_no)) or {})
            b_entry["assignee"] = assignee
            b_entry["qa_assignee"] = new_qa
            batches[str(b_no)] = b_entry
            ma_meta["batches"] = batches
            if b_no == 1:
                ma_meta["assignee"] = assignee
                ma_meta["qa_assignee"] = new_qa
            fd["ma_first"] = ma_meta
            proj.file_details = fd
            try:
                flag_modified(proj, "file_details")
            except Exception:
                pass
    if assignee != old:
        release_chapter_locks(db, sd, keep_user_id=person.id if person else None)
    db.commit()
    db.refresh(sd)

    if notify and person and assignee != old:
        send_assignment_email(db, actor, person, [sd], background)
    if notify and qa_person and (new_qa != old_qa or assignee != old):
        send_qa_assignment_email(db, actor, qa_person, [sd], background)
    return sd


def set_qa_task(db: Session, actor: User, task_id: int, *, qa_assignee: str, notify: bool = True,
                background: Optional[BackgroundTasks] = None) -> StageDetail:
    """Stage owner changes the QA person (In progress or Assigned to QA). If the chapter is already with QA,
    it moves to the new QA person straight away."""
    sd = load_task(db, task_id)
    _ensure_custody_stage(db, sd)
    _ensure_manage(db, actor, sd)
    stage_service.ensure_live(db, sd)
    cur = custody.effective_custody(sd)
    if cur not in (custody.IN_PROGRESS, custody.RETURNED):
        raise custody.conflict(sd, f"Can't change the QA person of a task that is {cur.replace('_', ' ')}.", serialize(db, sd))
    qa_person = validate_qa(db, sd, qa_assignee, sd.assignee_name)
    old_qa = sd.qa_assignee
    if old_qa == qa_assignee:
        return sd
    sd.qa_assignee = qa_assignee
    custody.record_event(sd, "set_qa", actor.username, from_status=cur, to_status=cur,
                         extra={"qa_assignee": qa_assignee, "previous_qa": old_qa})
    if cur == custody.RETURNED:
        info = stage_service.chapter_info(db, sd.project, sd.chapters)
        if info and info.stage_name == sd.stage_name:
            info.current_assignee_name = qa_assignee
        release_chapter_locks(db, sd, keep_user_id=qa_person.id if qa_person else None)
    db.commit()
    db.refresh(sd)
    if notify and qa_person:
        send_qa_assignment_email(db, actor, qa_person, [sd], background, waiting=cur == custody.RETURNED)
    return sd


def send_qa_assignment_email(db: Session, actor: User, person: User, rows: list[StageDetail],
                             background: Optional[BackgroundTasks] = None, waiting: bool = False) -> None:
    """Tell the QA person which chapters they will QA (one email per person)."""
    if not person or not person.email or not rows:
        return
    projects = sorted({r.project for r in rows})
    label = stage_service.chapter_label
    what = label(rows[0].chapters) if len(rows) == 1 else f"{len(rows)} chapters"
    lines = "\n".join(f"- {label(r.chapters)} ({r.project}) · {r.stage_name} · worker {_name(_user(db, r.assignee_name), r.assignee_name)}"
                      for r in rows)
    lead = ("These chapters are waiting for your QA review now:" if waiting
            else "You are the QA person for these chapters. They come to you automatically when the worker hands back:")
    _send_later(background, [person.email], f"[{', '.join(projects)}] QA for {what} · {rows[0].stage_name}",
                f"Hi {_name(person)},\n\n{_name(actor)} set you as QA.\n{lead}\n\n{lines}\n\nRegards,\nS4C Ninja Inkflow")


def send_assignment_email(db: Session, actor: User, person: User, rows: list[StageDetail],
                          background: Optional[BackgroundTasks] = None) -> None:
    """One email per person, listing every chapter just assigned to them (bulk = one mail, not one per chapter).

    TO: the assignee. CC: the team group email of each stage involved (StageMaster.group_email).
    """
    if not person or not person.email or not rows:
        return
    from html import escape
    from app.domains.projects.dashboard_service import WorkspaceContext
    stage_names = sorted({r.stage_name for r in rows})
    projects = sorted({r.project for r in rows})
    groups = [st.group_email for st in db.execute(select(StageMaster).where(StageMaster.stage_name.in_(stage_names))).scalars().all()
              if st.group_email]
    ctx = WorkspaceContext(db)
    ctx.preload(rows)

    def line(r: StageDetail) -> dict:
        due = stage_service.local_date(r.planned_end_date)
        return {"chapter": stage_service.chapter_label(r.chapters), "project": r.project, "client": ctx.client_name(r),
                "stage": r.stage_name, "priority": r.priority or "Normal", "due": due.strftime("%d %b %Y") if due else "Not set",
                "notes": r.assignment_notes or ""}

    lines = [line(r) for r in sorted(rows, key=lambda r: (r.project, r.chapters))]
    n = len(lines)
    what = lines[0]["chapter"] if n == 1 else f"{n} chapters"
    subject = f"[{', '.join(projects)}] {what} assigned to you · {', '.join(stage_names)}"

    text = [f"Hi {_name(person)},", "", f"{_name(actor)} assigned you " + ("this chapter:" if n == 1 else f"these {n} chapters:"), ""]
    for ln in lines:
        text.append(f"- {ln['chapter']} · {ln['project']} ({ln['client']}) · {ln['stage']} · Priority {ln['priority']} · Due {ln['due']}")
        if ln["notes"]:
            text.append(f"    Instructions: {ln['notes']}")
    text += ["", "Open your workspace to start.", "", "Regards,", "S4C Ninja Inkflow", "", "This is an automated message."]

    td = "padding:6px 10px;border-bottom:1px solid #e5e7eb"
    rows_html = "".join(
        f"<tr><td style='{td}'><b>{escape(ln['chapter'])}</b></td>"
        f"<td style='{td}'>{escape(ln['project'])}<br><span style='color:#6b7280'>{escape(ln['client'])}</span></td>"
        f"<td style='{td}'>{escape(ln['stage'])}</td><td style='{td}'>{escape(ln['priority'])}</td>"
        f"<td style='{td};white-space:nowrap'>{escape(ln['due'])}</td><td style='{td};color:#374151'>{escape(ln['notes'])}</td></tr>"
        for ln in lines
    )
    head = "".join(f"<th align='left' style='padding:6px 10px;background:#f3f4f6;font-size:12px'>{h}</th>"
                   for h in ("Chapter", "Project", "Stage", "Priority", "Due", "Instructions"))
    html = (
        "<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#111827'>"
        f"<p>Hi {escape(_name(person))},</p>"
        f"<p>{escape(_name(actor))} assigned you " + ("this chapter:" if n == 1 else f"these {n} chapters:") + "</p>"
        f"<table cellspacing='0' style='border-collapse:collapse;border:1px solid #e5e7eb'><tr>{head}</tr>{rows_html}</table>"
        "<p>Open your workspace to start.</p><p>Regards,<br>S4C Ninja Inkflow</p>"
        "<p style='color:#6b7280;font-size:12px'>This is an automated message.</p></div>"
    )
    _send_later(background, [person.email], subject, "\n".join(text), cc=groups, html=html)


# ── hand back / review ────────────────────────────────────────────────────────

def can_handback(db: Session, actor: User, sd: StageDetail) -> bool:
    return sd.assignee_name == actor.username or access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client)


def can_review(db: Session, actor: User, sd: StageDetail) -> bool:
    """The chapter's QA person or the stage owner may approve / send back."""
    return bool(sd.qa_assignee) and sd.qa_assignee == actor.username or access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client)


def can_move(db: Session, actor: User, sd: StageDetail) -> bool:
    """Stage owner / lead / Admin may move a chapter on; in a direct-move (single-person) stage the person
    the chapter is assigned to may move it too. Worker + QA stages stay owner-only."""
    if access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client):
        return True
    return bool(sd.assignee_name) and sd.assignee_name == actor.username and stage_service.is_direct_move(db, sd.stage_name)


def _set_holder(db: Session, sd: StageDetail, username: Optional[str]) -> None:
    """Who holds the chapter right now (chapter page access, 'my chapters', file rights follow this)."""
    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    if info and info.stage_name == sd.stage_name:
        info.current_assignee_name = username


CHECKLIST_DETAIL_MIN = 3


def check_handback_checklist(db: Session, sd: StageDetail, answers: Optional[list[dict]],
                             checklist_confirmed: bool) -> list[dict]:
    """Validate the answers against the stage's checklist; return the recorded lines (label/kind/answer/detail).

    confirm items must be ticked; question items answered yes/no, "yes" with a short detail.
    Older clients that send only checklist_confirmed are accepted for stages on the generic list.
    """
    stage = db.execute(select(StageMaster).where(StageMaster.stage_name == sd.stage_name)).scalars().first()
    items = stage_service.handback_checklist(stage)
    if answers is None:
        if checklist_confirmed and stage_service.is_generic_checklist(stage):
            return [{**i, "answer": True, "detail": None} for i in items]
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Complete the {sd.stage_name} checklist before handing back.")
    given = {str(a.get("key")): a for a in answers if isinstance(a, dict)}
    out: list[dict] = []
    for it in items:
        a = given.get(it["key"]) or {}
        ans, detail = a.get("answer"), (a.get("detail") or "").strip() or None
        if it.get("kind") == "question":
            if ans not in ("yes", "no"):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Answer “{it['label']}” before handing back.")
            if ans == "yes" and len(detail or "") < CHECKLIST_DETAIL_MIN:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Say what it is for “{it['label']}”.")
            out.append({"key": it["key"], "label": it["label"], "kind": "question", "answer": ans, "detail": detail if ans == "yes" else None})
        else:
            if ans is not True:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Confirm “{it['label']}” before handing back.")
            out.append({"key": it["key"], "label": it["label"], "kind": "confirm", "answer": True, "detail": None})
    return out


def checklist_summary(lines: list[dict]) -> str:
    """Question answers as text for the note/email, e.g. 'Any missing item: Yes — Fig 3 missing'."""
    return "\n".join(
        f"{ln['label'].rstrip('?').strip()}: " + (f"Yes — {ln.get('detail') or ''}".rstrip(" —") if ln.get("answer") == "yes" else "No")
        for ln in lines if ln.get("kind") == "question"
    )


def handback_task(db: Session, actor: User, task_id: int, *, notes: str, checklist_confirmed: bool = False,
                  checklist: Optional[list[dict]] = None, expected: Optional[str] = None,
                  background: Optional[BackgroundTasks] = None, notify: bool = True) -> StageDetail:
    sd = load_task(db, task_id)
    _ensure_custody_stage(db, sd)
    if not can_handback(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the assigned person or the stage owner can hand this back.")
    stage_service.ensure_live(db, sd)
    from app.domains.project_forms import service as project_forms   # instructions acknowledged, queries answered
    project_forms.enforce_gate(db, sd.project, sd.chapters, sd.stage_name, actor.username,
                               check_ack=actor.username == sd.assignee_name)
    lines = check_handback_checklist(db, sd, checklist, checklist_confirmed)
    ser = _serializer(db)
    custody.check_expected(sd, expected, ser)
    before = custody.ensure_allowed(sd, "handback", ser)
    now = stage_service.utc_now()
    summary = checklist_summary(lines)
    sd.handback_notes = notes.strip() + (f"\n\n{summary}" if summary else "")
    sd.handback_at = now
    custody.set_status(sd, custody.RETURNED)
    custody.record_event(sd, "handback", actor.username, from_status=before, to_status=custody.RETURNED, notes=sd.handback_notes,
                         extra={"checklist": lines, "qa_assignee": sd.qa_assignee}, at=now)
    if sd.qa_assignee:  # the chapter goes to the QA person automatically
        _set_holder(db, sd, sd.qa_assignee)
    release_chapter_locks(db, sd)
    db.commit()
    db.refresh(sd)

    if notify:
        send_handback_email(db, actor, [sd], background)
    return sd


def send_handback_email(db: Session, actor: User, rows: list[StageDetail], background: Optional[BackgroundTasks] = None) -> None:
    """One email per reviewer: the QA person (CC stage owner + team list), or the stage owner when no QA is set."""
    groups: dict[tuple, list[StageDetail]] = {}
    for sd in rows:
        owner = stage_service.resolve_stage_owner_by_designation(db, sd.stage_name, project_code=sd.project, client_identifier=sd.client)
        qa = _user(db, sd.qa_assignee)
        groups.setdefault((qa.email if qa else None, owner.email if owner else None, sd.stage_name), []).append(sd)
    for (qa_email, owner_email, stage_name), sds in groups.items():
        stage = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
        projects = sorted({s.project for s in sds})
        what = sds[0].chapters if len(sds) == 1 else f"{len(sds)} chapters"
        lines = [f"- {s.chapters} ({s.project})\n    {s.handback_notes or ''}" for s in sorted(sds, key=lambda s: (s.project, s.chapters))]
        body = (f"{_name(actor)} handed back " + ("this chapter" if len(sds) == 1 else f"these {len(sds)} chapters")
                + f" for QA in {stage_name}:\n\n" + "\n".join(lines) + "\n")
        group_email = stage.group_email if stage else None
        if qa_email:
            _send_later(background, [qa_email], f"[{', '.join(projects)}] {what} assigned to you for QA · {stage_name}", body,
                        cc=[owner_email, group_email])
        else:
            _send_later(background, [owner_email, group_email], f"[{', '.join(projects)}] {what} ready for review · {stage_name}", body)


def send_rework_email(db: Session, actor: User, rows: list[StageDetail], background: Optional[BackgroundTasks] = None) -> None:
    """One email per assignee listing every chapter sent back to them."""
    by_person: dict[str, list[StageDetail]] = {}
    for sd in rows:
        if sd.assignee_name:
            by_person.setdefault(sd.assignee_name, []).append(sd)
    for username, sds in by_person.items():
        person = _user(db, username)
        if not (person and person.email):
            continue
        projects = sorted({s.project for s in sds})
        what = sds[0].chapters if len(sds) == 1 else f"{len(sds)} chapters"
        lines = "\n".join(f"- {s.chapters} ({s.project}) · {s.stage_name}" for s in sds)
        qa_cc = [u.email for u in (_user(db, q) for q in {s.qa_assignee for s in sds if s.qa_assignee}) if u and u.email and u.username != actor.username]
        _send_later(background, [person.email], f"[{', '.join(projects)}] {what} sent back for rework · {sds[0].stage_name}",
                    f"{_name(actor)} sent back for rework:\n{lines}\n\nWhat needs fixing:\n{sds[0].rework_notes or ''}\n", cc=qa_cc)


def review_task(db: Session, actor: User, task_id: int, *, decision: str, notes: Optional[str],
                expected: Optional[str] = None, background: Optional[BackgroundTasks] = None,
                notify: bool = True) -> StageDetail:
    sd = load_task(db, task_id)
    _ensure_custody_stage(db, sd)
    if not can_review(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the chapter's QA person or the stage owner can review it.")
    stage_service.ensure_live(db, sd)
    ser = _serializer(db)
    custody.check_expected(sd, expected, ser)
    notes = (notes or "").strip() or None
    now = stage_service.utc_now()
    if decision == "approve":
        before = custody.ensure_allowed(sd, "approve", ser)
        sd.qa_approved_by = actor.username
        sd.qa_approved_at = now
        custody.set_status(sd, custody.APPROVED)
        custody.record_event(sd, "approve", actor.username, from_status=before, to_status=custody.APPROVED, notes=notes, at=now)
    else:
        if not notes:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Say what needs fixing when sending work back.")
        before = custody.ensure_allowed(sd, "rework", ser)
        sd.rework_notes = notes
        sd.rework_count = (sd.rework_count or 0) + 1
        sd.qa_approved_by = None
        sd.qa_approved_at = None
        custody.set_status(sd, custody.IN_PROGRESS)
        custody.record_event(sd, "rework", actor.username, from_status=before, to_status=custody.IN_PROGRESS, notes=notes, at=now)
        _set_holder(db, sd, sd.assignee_name)  # back to the worker
    release_chapter_locks(db, sd)
    db.commit()
    db.refresh(sd)

    if decision == "rework" and notify:
        send_rework_email(db, actor, [sd], background)
    return sd


# ── move to next stage ────────────────────────────────────────────────────────

@dataclass
class MovePlan:
    sd: StageDetail
    next_stage: Optional[str]
    next_owner: Optional[User]
    to: list[dict]
    cc: list[dict]
    subject: str
    late_days: int


def _recipient(u: Optional[User]) -> Optional[dict]:
    if u and u.email:
        return {"username": u.username, "name": _name(u), "email": u.email}
    return None


def _client_template(db: Session, actor: User, sd: StageDetail, next_stage: str) -> Optional[dict]:
    """Recipients/subject from the client's StageTransitionConfig, if one exists (same as the chapter page)."""
    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    if not info:
        return None
    try:
        from app.routers.api_v2 import api_v2_get_chapter_transition_config
        cfg = api_v2_get_chapter_transition_config(chapter_id=info.id, next_stage=next_stage, db=db, user=actor)
    except Exception as exc:
        logger.info("No client transition template for %s/%s: %s", sd.project, sd.chapters, exc)
        return None
    if not getattr(cfg, "has_config", False):
        return None
    return {"to": list(cfg.to or []), "cc": list(cfg.cc or []), "subject": cfg.subject or ""}


def _move_cc_people(db: Session, actor: User, sd: StageDetail) -> list[User]:
    """Always copied on a move-to-next-stage email, whatever the client template says: the current stage
    owner, the person who moved it, and the chapter's assignee (in a direct-move stage the team member moves
    their own chapter, so both they and the owner see the hand-off)."""
    owner = stage_service.resolve_stage_owner_by_designation(db, sd.stage_name, project_code=sd.project, client_identifier=sd.client)
    return [u for u in (owner, actor, _user(db, sd.assignee_name)) if u is not None]


def plan_move(db: Session, actor: User, sd: StageDetail) -> MovePlan:
    nxt = stage_service.next_stage_name(db, sd.workflow, sd.stage_name, project_code=sd.project, chapter=sd.chapters)
    late = 0
    due = stage_service.local_date(sd.planned_end_date)
    if due:
        late = max(0, (stage_service.today_local() - due).days)
    if not nxt:
        pm = _user(db, sd.project_manager_name)
        to = [r for r in [_recipient(pm)] if r]
        cc = [r for r in (_recipient(u) for u in _move_cc_people(db, actor, sd))
              if r and r["email"] not in {t["email"] for t in to}]
        cc = [r for i, r in enumerate(cc) if r["email"] not in {x["email"] for x in cc[:i]}]
        return MovePlan(sd, None, None, to, cc, f"[{sd.project}] {sd.chapters} completed", late)

    owner = stage_service.resolve_stage_owner_by_designation(db, nxt, project_code=sd.project, client_identifier=sd.client)
    next_stage_row = db.execute(select(StageMaster).where(StageMaster.stage_name == nxt)).scalars().first()
    cur_owner = stage_service.resolve_stage_owner_by_designation(db, sd.stage_name, project_code=sd.project, client_identifier=sd.client)
    pm = _user(db, sd.project_manager_name)

    to = [r for r in [_recipient(owner)] if r]
    if next_stage_row and next_stage_row.group_email:
        to.append({"username": None, "name": f"{nxt} team", "email": next_stage_row.group_email})
    cc = [r for r in [_recipient(pm), _recipient(cur_owner), _recipient(actor)] if r]
    subject = f"[{sd.project}] {sd.chapters} ready for {nxt}"

    tpl = _client_template(db, actor, sd, nxt)
    if tpl:
        to = [{"username": None, "name": None, "email": e} for e in tpl["to"]] or to
        cc = [{"username": None, "name": None, "email": e} for e in tpl["cc"]] or cc
        subject = tpl["subject"] or subject
    cc += [r for r in (_recipient(u) for u in _move_cc_people(db, actor, sd)) if r]

    seen: set[str] = set()
    to = [r for r in to if not (r["email"] in seen or seen.add(r["email"]))]
    cc = [r for r in cc if not (r["email"] in seen or seen.add(r["email"]))]
    return MovePlan(sd, nxt, owner, to, cc, subject, late)


def move_preview(db: Session, actor: User, task_id: int) -> dict:
    sd = load_task(db, task_id)
    if not can_move(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the person this chapter is with or the stage owner can move it.")
    plan = plan_move(db, actor, sd)
    return {
        "task_id": sd.id,
        "from_stage": sd.stage_name,
        "next_stage": plan.next_stage,
        "next_owner_username": plan.next_owner.username if plan.next_owner else None,
        "next_owner_name": _name(plan.next_owner) if plan.next_owner else None,
        "to": plan.to,
        "cc": plan.cc,
        "subject": plan.subject,
        "late_days": plan.late_days,
        **_corrections_info(db, sd, plan.next_stage),
    }


def _corrections_info(db: Session, sd: StageDetail, next_stage: Optional[str]) -> dict:
    """Next stage is a Corrections stage: the mover must enter the count (default = the stage's estimate)."""
    from app.services import tat_replan
    rule = tat_replan.needs_corrections(db, next_stage, sd.project)
    if not rule:
        return {"corrections_required": False}
    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    saved = (((info.tat_counts if info else None) or {}).get("corrections") or {}).get(next_stage)
    return {
        "corrections_required": True,
        "corrections_estimate": int(rule.get("estimate") or 0) or None,
        "corrections_per_days": rule.get("per_days"),
        "corrections_saved": saved,
    }


def replan_preview(db: Session, actor: User, task_id: int, corrections: int, *, current: bool = False) -> dict:
    """Live re-plan table: this chapter's remaining stages, planned due vs new due.
    current=False: moving into the next stage (from today). current=True: changing the count of the corrections
    stage the chapter is in now (from the day it entered the stage)."""
    from app.services import tat_replan
    sd = load_task(db, task_id)
    if not can_move(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the person this chapter is with or the stage owner can change it.")
    if current:
        stage, start = sd.stage_name, stage_service.local_date(sd.actual_start_date)
    else:
        stage = stage_service.next_stage_name(db, sd.workflow, sd.stage_name, project_code=sd.project, chapter=sd.chapters)
        start = None
    if not tat_replan.needs_corrections(db, stage, sd.project):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{stage or 'The next stage'} is not a corrections stage.")
    return tat_replan.replan_preview(db, project=sd.project, chapters=sd.chapters, workflow=sd.workflow,
                                     from_stage=stage, corrections=tat_replan.validate_count(corrections), start=start)


def current_corrections(db: Session, sd: Optional[StageDetail]) -> Optional[dict]:
    """The chapter is in a Corrections stage: its count (None = still on the estimate) and the estimate."""
    from app.services import tat_replan
    if sd is None or custody.effective_custody(sd) == custody.TRANSITIONED:
        return None
    rule = tat_replan.needs_corrections(db, sd.stage_name, sd.project)
    if not rule:
        return None
    info = stage_service.chapter_info(db, sd.project, sd.chapters)
    saved = (((info.tat_counts if info else None) or {}).get("corrections") or {}).get(sd.stage_name)
    return {"count": saved, "estimate": int(rule.get("estimate") or 0) or None}


def change_corrections(db: Session, actor: User, task_id: int, corrections: int) -> dict:
    """Fix the corrections count of the stage the chapter is in (dates stay; the PM applies it in Adjust Planning)."""
    from app.services import tat_replan
    sd = load_task(db, task_id)
    if not can_move(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the person this chapter is with or the stage owner can change it.")
    if not current_corrections(db, sd):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{sd.stage_name} is not an open corrections stage.")
    plan = tat_replan.suggest_count(db, project=sd.project, chapters=sd.chapters, workflow=sd.workflow,
                                    stage_name=sd.stage_name, corrections=tat_replan.validate_count(corrections),
                                    actor=actor.username, start=stage_service.local_date(sd.actual_start_date))
    db.commit()
    return plan


def move_next(db: Session, actor: User, task_id: int, *, notify: bool = True, expected: Optional[str] = None,
              background: Optional[BackgroundTasks] = None, corrections: Optional[int] = None) -> StageDetail:
    sd = load_task(db, task_id)
    if not can_move(db, actor, sd):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the person this chapter is with or the stage owner can move it.")
    stage_service.ensure_live(db, sd)
    ser = _serializer(db)
    custody.check_expected(sd, expected, ser)
    direct = stage_service.is_direct_move(db, sd.stage_name)
    if direct:  # single-person stage: move on from any open status, no QA step
        if custody.effective_custody(sd) == custody.TRANSITIONED:
            raise custody.conflict(sd, "This chapter has already left the stage.", ser(sd))
    else:
        custody.ensure_allowed(sd, "move_next", ser)
    from app.domains.project_forms import service as project_forms   # no open queries left for this stage
    project_forms.enforce_gate(db, sd.project, sd.chapters, sd.stage_name, actor.username, check_ack=direct)

    if stage_service.chapter_track(sd.chapters) == "intake":
        import re
        from app.domains.projects.models import Project
        from app.services import ma_intake
        project = db.query(Project).filter(Project.project_code == sd.project).first()
        if not project:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
        m = re.match(r"^inputs\s+b(\d+)$", (sd.chapters or "").strip(), re.IGNORECASE)
        b_no = int(m.group(1)) if m else None
        if sd.stage_name != "Manuscript Analysis":
            # A stage run in parallel with MA (CE assessment, Art Analysis): its own completion (form filled in)
            from app.services import parallel_stages
            parallel_stages.complete(db, project, b_no or 1, sd.stage_name, actor=actor.username, send_mail=notify)
            db.refresh(sd)
            return sd
        ma_intake.complete_inputs_task(db, project, batch_no=b_no, actor_username=actor.username, send_mail=notify)
        db.refresh(sd)
        return sd

    from app.services import chapter_hold
    chapter_hold.ensure_movable(db, sd.project, sd.chapters)   # on hold: 409 (also the final stage)
    plan = plan_move(db, actor, sd)

    from app.services import tat_replan
    corr_rule = tat_replan.needs_corrections(db, plan.next_stage, sd.project) if plan.next_stage else None
    if corr_rule:
        if corrections is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Enter the number of corrections for {plan.next_stage}.")
        corrections = tat_replan.validate_count(corrections)
    replan = None

    if plan.next_stage:
        stage_service.transition_stage(db, project=sd.project, chapters=sd.chapters, from_stage=sd.stage_name,
                                       to_stage=plan.next_stage, actor=actor.username, strict=True, commit=False)
        info = stage_service.chapter_info(db, sd.project, sd.chapters)
        if info:
            info.stage_name = plan.next_stage
        if corr_rule:
            db.flush()
            # Save the count only — dates change when the PM re-approves (shown as "TAT now" on Planning)
            replan = tat_replan.suggest_count(db, project=sd.project, chapters=sd.chapters, workflow=sd.workflow,
                                              stage_name=plan.next_stage, corrections=corrections, actor=actor.username)
    else:
        # Final stage of the workflow: complete it here.
        before = custody.effective_custody(sd)
        now = stage_service.utc_now()
        sd.stage_status = "Completed"
        sd.actual_end_date = now
        due = stage_service.local_date(sd.planned_end_date)
        sd.delay_days = max(0, (stage_service.local_date(now) - due).days) if due else 0
        sd.delayed = bool(sd.delay_days)
        custody.set_status(sd, custody.TRANSITIONED)
        custody.record_event(sd, "move_next", actor.username, from_status=before, to_status=custody.TRANSITIONED,
                             extra={"to_stage": None}, at=now)
        info = stage_service.chapter_info(db, sd.project, sd.chapters)
        if info:
            info.status = "complete"
            info.current_assignee_name = None
    release_chapter_locks(db, sd)
    db.commit()
    db.refresh(sd)

    if notify:
        due_next = None
        if plan.next_stage:
            nxt_row = stage_service.get_detail(db, sd.project, sd.chapters, plan.next_stage)
            due_next = stage_service.local_date(nxt_row.planned_end_date) if nxt_row else None
        body = (
            f"Hi,\n\n{sd.chapters} ({sd.project}) has completed {sd.stage_name}"
            + (f" ({_name(actor)}).\n" if direct else f" and was QA-approved by {_name(actor)}.\n")
            + (f"It is now waiting in {plan.next_stage}" + (f", planned due {due_next.isoformat()}" if due_next else "") + ".\n"
               if plan.next_stage else "This was the final stage of the workflow.\n")
            + (f"\nThe stage finished {plan.late_days} day(s) late.\n" if plan.late_days else "")
            + (tat_replan.replan_table_text(replan) if replan else "")
            + "\nRegards,\nS4C Ninja Inkflow\n\nThis is an automated message."
        )
        _send_later(background, [r["email"] for r in plan.to], plan.subject, body, [r["email"] for r in plan.cc])
    return sd


# ── bulk ──────────────────────────────────────────────────────────────────────

HANDBACK_MIN_NOTES = 15
REWORK_MIN_NOTES = 5   # same as the UI (frontend/src/features/workspace/constants.ts)

OPEN_STATUSES = (custody.UNASSIGNED, custody.IN_PROGRESS, custody.RETURNED, custody.APPROVED)

BULK_ELIGIBLE = {
    "assign": (custody.UNASSIGNED, custody.IN_PROGRESS),
    "handback": (custody.IN_PROGRESS,),
    "approve": (custody.RETURNED,),
    "rework": (custody.RETURNED,),
    "move_next": (custody.APPROVED,),
}


def bulk(db: Session, actor: User, *, action: str, task_ids: list[int], assignee: Optional[str], notify: bool,
         background: Optional[BackgroundTasks] = None, notes: Optional[str] = None, checklist_confirmed: bool = False,
         item_notes: Optional[dict[int, str]] = None, planned_end_date: Optional[datetime] = None,
         checklist_by_stage: Optional[dict[str, list[dict]]] = None, qa_assignee: Optional[str] = None,
         email: Optional[dict] = None, corrections: Optional[dict[int, int]] = None) -> list[dict]:
    person = stage_service.validate_assignee(db, assignee) if action == "assign" else None
    shared = (notes or "").strip()
    if action == "handback":
        if checklist_by_stage is None and not checklist_confirmed:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Confirm the checklist before handing back.")
        if len(shared) < HANDBACK_MIN_NOTES:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Add a note of at least {HANDBACK_MIN_NOTES} characters for the reviewer.")
    if action == "rework" and len(shared) < REWORK_MIN_NOTES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Say what needs fixing when sending work back.")
    item_notes = item_notes or {}
    newly_assigned: list[StageDetail] = []
    new_qa_rows: dict[str, list[StageDetail]] = {}
    moved: list[tuple[StageDetail, str, Optional[str]]] = []
    handed_back: list[StageDetail] = []
    reworked: list[StageDetail] = []
    results = []
    for task_id in dict.fromkeys(task_ids):
        try:
            sd = load_task(db, task_id)
            if action == "handback":
                allowed, msg = can_handback(db, actor, sd), "Only the assigned person or the stage owner can hand this back."
            elif action in ("approve", "rework"):
                allowed, msg = can_review(db, actor, sd), "Only the chapter's QA person or the stage owner can review it."
            elif action == "move_next":
                allowed, msg = can_move(db, actor, sd), "Only the person this chapter is with or the stage owner can move it."
            else:
                allowed, msg = access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client), f"You don't manage {sd.stage_name}."
            if not allowed:
                results.append({"task_id": task_id, "status": "forbidden", "message": msg})
                continue
            cur = custody.effective_custody(sd)
            direct = stage_service.is_direct_move(db, sd.stage_name)
            if direct and action not in ("move_next", "assign"):  # no hand back / QA in a single-person stage
                results.append({"task_id": task_id, "status": "skipped", "item": serialize(db, sd),
                                "message": f"{sd.stage_name} has no QA step — the assigned person moves it to the next stage."})
                continue
            eligible = OPEN_STATUSES if (direct and action == "move_next") else BULK_ELIGIBLE[action]
            if cur not in eligible:
                results.append({"task_id": task_id, "status": "skipped", "message": f"Task is {cur.replace('_', ' ')}.", "item": serialize(db, sd)})
                continue
            if action == "assign":
                previous = sd.assignee_name
                previous_qa = sd.qa_assignee
                sd = assign_task(db, actor, task_id, assignee=assignee, planned_end_date=planned_end_date if assignee else None,
                                 notify=False, expected=cur, background=background, qa_assignee=qa_assignee)
                if assignee and previous != assignee:
                    newly_assigned.append(sd)
                if sd.qa_assignee and (sd.qa_assignee != previous_qa or previous != assignee):
                    new_qa_rows.setdefault(sd.qa_assignee, []).append(sd)
            elif action == "handback":
                extra = (item_notes.get(task_id) or "").strip()
                answers = None if checklist_by_stage is None else checklist_by_stage.get(sd.stage_name)
                if checklist_by_stage is not None and answers is None:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                        detail=f"Complete the {sd.stage_name} checklist before handing back.")
                sd = handback_task(db, actor, task_id, notes=shared + (f"\n\n{extra}" if extra else ""),
                                   checklist_confirmed=checklist_confirmed, checklist=answers,
                                   expected=cur, background=background, notify=False)
                handed_back.append(sd)
            elif action == "approve":
                sd = review_task(db, actor, task_id, decision="approve", notes=None, expected=cur, background=background)
            elif action == "rework":
                sd = review_task(db, actor, task_id, decision="rework", notes=shared, expected=cur, background=background, notify=False)
                reworked.append(sd)
            else:
                from_stage = sd.stage_name
                to_stage = stage_service.next_stage_name(db, sd.workflow, sd.stage_name, project_code=sd.project, chapter=sd.chapters)
                # An edited group email replaces the per-chapter hand-off mails (sent once after the loop).
                sd = move_next(db, actor, task_id, notify=notify and email is None, expected=cur, background=background,
                               corrections=(corrections or {}).get(task_id))
                moved.append((sd, from_stage, to_stage))
            results.append({"task_id": task_id, "status": "ok", "item": serialize(db, sd)})
        except HTTPException as exc:
            db.rollback()
            kind = {404: "error", 403: "forbidden", 409: "conflict"}.get(exc.status_code, "error")
            msg = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
            results.append({"task_id": task_id, "status": kind, "message": msg})
        except Exception as exc:  # keep going; report the failure for this row only
            db.rollback()
            logger.exception("Bulk %s failed for task %s", action, task_id)
            results.append({"task_id": task_id, "status": "error", "message": str(exc)})
    # One email per recipient listing every chapter, instead of one email per chapter.
    if notify and person and newly_assigned:
        send_assignment_email(db, actor, person, newly_assigned, background)
    if notify:
        for qa_name, qa_rows in new_qa_rows.items():
            send_qa_assignment_email(db, actor, _user(db, qa_name), qa_rows, background)
    if notify and handed_back:
        send_handback_email(db, actor, handed_back, background)
    if notify and reworked:
        send_rework_email(db, actor, reworked, background)
    if notify and email is not None and moved:
        send_group_move_email(db, actor, moved, email, background)
    return results


def send_group_move_email(db: Session, actor: User, moved: list[tuple[StageDetail, str, Optional[str]]], email: dict,
                          background: Optional[BackgroundTasks] = None) -> None:
    """One hand-off email for a group move, with the To/Cc/Subject/Body the user edited (same layout as the
    chapter page's bulk transition mail: chapter table, next-stage due dates, shipment notes)."""
    from app.routers.api_v2 import (_format_multi_chapter_email, _prepare_transition_email_content,
                                    _resolve_next_stage_due_date, _sort_chapter_key)
    clean = lambda xs: [e.strip() for e in (xs or []) if e and "@" in e and "{" not in e and "}" not in e]  # noqa: E731
    to, cc = clean(email.get("to")), clean(email.get("cc"))
    if not to:
        logger.warning("Group move email skipped: no valid To address (%s)", email.get("to"))
        return
    notes = (email.get("shipment_notes") or "").strip() or None
    rows = []
    for sd, from_stage, to_stage in moved:
        label = stage_service.chapter_label(sd.chapters)
        try:
            due = _resolve_next_stage_due_date(db, sd.project, sd.chapters, to_stage or "")
        except Exception:  # due date is informational only
            due = ""
        rows.append({"chapter": label.replace("Chapter ", "") if label.startswith("Chapter ") else label,
                     "stage": f"{from_stage} → {to_stage}" if to_stage else f"{from_stage} → Completed",
                     "from_stage": from_stage, "to_stage": to_stage or "", "due_date": due, "notes": notes or "—"})
    rows.sort(key=lambda r: _sort_chapter_key(r.get("chapter", "")))
    subject, body = email.get("subject") or "", email.get("body") or ""
    if len(rows) > 1:
        subject, body = _format_multi_chapter_email(subject, body, moved[0][0].chapters, rows)
    plain, html = _prepare_transition_email_content(body_template=body, chapter_rows=rows, shipment_notes=notes,
                                                    next_stage=rows[0]["to_stage"] if rows else None)
    # Always copy the stage owner, the person who moved them and each chapter's assignee (e.g. the team member
    # who moved their own chapters in a direct-move stage).
    for sd, _from, _to in moved:
        for u in _move_cc_people(db, actor, sd):
            em = (u.email or "").strip()
            if "@" in em and em.lower() not in {e.lower() for e in to + cc}:
                cc.append(em)
    _send_later(background, to, subject or f"{len(rows)} chapter(s) moved to the next stage", plain, cc=cc, html=html)


# ── activity ──────────────────────────────────────────────────────────────────

def _event_text(ev: dict, names: dict[str, str]) -> str:
    action = ev.get("action")
    who = lambda u: names.get(u, u) if u else "Unassigned"  # noqa: E731
    notes = f" — “{ev['notes']}”" if ev.get("notes") else ""
    if action in ("assign", "legacy_assign"):
        prev = ev.get("previous_assignee")
        txt = f"Reassigned from {who(prev)} to {who(ev.get('assignee'))}" if prev and prev != ev.get("assignee") else f"Assigned to {who(ev.get('assignee'))}"
        return txt + (f" · {ev['priority']}" if ev.get("priority") and ev.get("priority") != "Normal" else "") + notes
    if action == "unassign":
        return f"Unassigned (was {who(ev.get('previous_assignee'))})"
    if action == "handback":
        return "Handed back for review" + notes
    if action == "approve":
        return "QA approved" + notes
    if action == "rework":
        return "Sent back for rework" + notes
    if action in ("move_next", "legacy_transition"):
        return f"Moved to {ev['to_stage']}" if ev.get("to_stage") else "Marked complete"
    if action == "arrived":
        return f"Arrived from {ev['from_stage']}" if ev.get("from_stage") else "Arrived"
    return custody.ACTION_LABELS.get(action or "", action or "Updated")


def activity(db: Session, actor: User, task_id: int) -> dict:
    sd = load_task(db, task_id)
    if sd.assignee_name != actor.username and not access.can_manage_row(db, actor, sd.stage_name, sd.project, sd.client) and not access.is_manager_level(actor):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can't view this task's history.")
    history = list(sd.history or [])
    usernames = {u for ev in history for u in (ev.get("by"), ev.get("assignee"), ev.get("previous_assignee")) if u}
    names = {u.username: _name(u) for u in db.execute(select(User).where(User.username.in_(usernames or {""}))).scalars().all()}
    events = []
    for ev in history:
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "custody":
            events.append({"at": ev.get("at"), "actor": ev.get("by"), "kind": "custody",
                           "action": ev.get("action"), "text": _event_text(ev, names)})
        elif "before" in ev and "after" in ev:  # planning change written by /stage-details/plan
            b, a = ev.get("before") or {}, ev.get("after") or {}
            due_b, due_a = (b.get("planned_end_date") or "")[:10], (a.get("planned_end_date") or "")[:10]
            events.append({"at": ev.get("changed_at"), "actor": ev.get("changed_by"), "kind": "planning", "action": "replan",
                           "text": f"Planned dates changed{f' ({due_b} → {due_a})' if due_b != due_a else ''}: {ev.get('reason') or 'planning adjustment'}"})
        else:
            events.append({"at": ev.get("at") or ev.get("changed_at"), "actor": ev.get("by") or ev.get("changed_by"),
                           "kind": "other", "action": None, "text": str(ev.get("reason") or ev.get("text") or "Updated")})
    events.sort(key=lambda e: e["at"] or "", reverse=True)
    return {"task": serialize(db, sd), "events": events}


# ── schedule ──────────────────────────────────────────────────────────────────

def schedule(db: Session, actor: User, stage_name: str, date_from: date, date_to: date, include_completed: bool) -> dict:
    if date_to < date_from:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="date_to is before date_from.")
    if (date_to - date_from).days > MAX_SCHEDULE_DAYS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Pick a range of at most {MAX_SCHEDULE_DAYS} days.")
    stage_service.require_stage(db, stage_name)
    if not access.can_manage_stage(db, actor, stage_name) and not access.is_manager_level(actor):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"You don't manage the {stage_name} stage.")

    tz = get_app_timezone()
    # Whole local days, compared in UTC (what the DB stores).
    start = stage_service.as_utc(tz.localize(datetime.combine(date_from, time.min)))
    end = stage_service.as_utc(tz.localize(datetime.combine(date_to + timedelta(days=1), time.min)))
    # A row overlaps the window when it starts (planned or actual) before the window ends and has not
    # finished (planned or actual) before the window starts. Open rows always reach "today".
    starts_before_end = or_(StageDetail.planned_start_date < end, StageDetail.actual_start_date < end,
                            and_(StageDetail.planned_start_date.is_(None), StageDetail.actual_start_date.is_(None)))
    ends_after_start = or_(StageDetail.stage_status != "Completed", StageDetail.actual_end_date >= start,
                           and_(StageDetail.actual_end_date.is_(None), StageDetail.planned_end_date >= start))
    conds = [StageDetail.stage_name == stage_name, starts_before_end, ends_after_start]
    if not include_completed:
        conds.append(StageDetail.stage_status != "Completed")
    rows = db.query(StageDetail).filter(*conds).order_by(StageDetail.planned_start_date, StageDetail.id).limit(MAX_SCHEDULE_ROWS + 1).all()
    if not access.sees_whole_workspace(actor):
        # Same rule as the Workspace board: mapped stages, own projects (PM), own tasks.
        vis = access.WorkspaceVisibility(db, actor)
        rows = [r for r in rows if vis.row_visible(r)]
    truncated = len(rows) > MAX_SCHEDULE_ROWS
    rows = rows[:MAX_SCHEDULE_ROWS]

    from app.domains.projects.dashboard_service import WorkspaceContext
    ctx = WorkspaceContext(db)
    ctx.set_viewer(actor, access.active_stages(db))
    ctx.preload(rows)
    return {"stage_name": stage_name, "date_from": start, "date_to": end, "items": [ctx.item(r) for r in rows], "truncated": truncated}


# ── chapter page: the chapter's task in its current stage ─────────────────────

def _stage_people(db: Session, stage: str) -> list[dict]:
    """People who may be assigned in a stage (its Stage Management roles only), lightest open load first."""
    st = db.execute(select(StageMaster).where(StageMaster.stage_name == stage)).scalars().first()
    norm = lambda v: "".join((v or "").lower().split())  # noqa: E731 (same rule as ensure_role_allowed)
    roles = {norm(r) for r in access.parse_stage_roles(st.roles)} if st else set()
    users = [u for u in db.query(User).filter(User.active_status == True).all()  # noqa: E712
             if not roles or norm(u.role) in roles]
    names = [u.username for u in users]
    open_rows = stage_service.filter_live(db, db.query(StageDetail).filter(
        StageDetail.assignee_name.in_(names or [""]), StageDetail.stage_status != "Completed").all())
    from app.domains.projects.dashboard_service import WorkspaceContext
    ctx = WorkspaceContext(db)
    ctx.preload(open_rows)
    load: dict[str, list[int]] = {}
    for r in open_rows:
        if custody.effective_custody(r) in (custody.IN_PROGRESS, custody.RETURNED):
            acc = load.setdefault(r.assignee_name, [0, 0])
            acc[0] += 1
            acc[1] += ctx.meta(r)["manuscript_pages"]
    people = [{"username": u.username, "display_name": _name(u),
               "open": load.get(u.username, [0, 0])[0], "pages": load.get(u.username, [0, 0])[1]} for u in users]
    people.sort(key=lambda p: (p["open"], p["pages"], p["display_name"].lower()))
    return people


def project_tasks(db: Session, actor: User, project_id: int) -> dict:
    """Every chapter's task in the stage it is in now, for the group moves on the project chapter page.

    One row per chapter the viewer can see; per-stage rights and assignable people are computed once.
    """
    from app.domains.projects.models import Project
    from app.domains.projects.dashboard_service import WorkspaceContext
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    code = project.project_code
    chapters = [c for c in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
                if c.stage_name and access.can_view_chapter(db, actor, c)]
    rows = (db.query(StageDetail).filter(StageDetail.project == code)
            .order_by((StageDetail.stage_status == "Completed").asc(), StageDetail.id.desc()).all())
    current: dict[tuple[str, str], StageDetail] = {}
    for sd in rows:  # first hit per (chapter, stage) = open row, newest first
        current.setdefault((sd.chapters, sd.stage_name), sd)

    ctx = WorkspaceContext(db)
    picked = [(c, current.get((c.chapters, c.stage_name))) for c in chapters]
    ctx.preload([sd for _, sd in picked if sd])
    manage: dict[str, bool] = {}
    out_items = []
    for c, sd in picked:
        if c.stage_name not in manage:
            manage[c.stage_name] = access.can_manage_row(db, actor, c.stage_name, code)
        if not sd:
            continue
        out_items.append({"chapter_id": c.id, "item": ctx.item(sd), "can_manage": manage[c.stage_name],
                          "is_assignee": sd.assignee_name == actor.username,
                          "is_qa": bool(sd.qa_assignee) and sd.qa_assignee == actor.username})
    people = {stage: _stage_people(db, stage) for stage, ok in manage.items() if ok}
    owners = {}
    for stage in manage:
        try:  # only a label in the hand-back dialog: never fail the whole page over it
            owner = stage_service.resolve_stage_owner_by_designation(db, stage, project_code=code, client_identifier=project.client_name)
        except Exception:
            logger.exception("Stage owner lookup failed for %s / %s", code, stage)
            owner = None
        owners[stage] = _name(owner) if owner else None
    # Chapters whose files this viewer may change (Bulk Upload lists only these; the upload endpoint enforces it too).
    writable = [c.id for c in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
                if access.can_write_chapter(db, actor, c)]
    return {"project_id": project.id, "tasks": out_items, "people": people, "owners": owners,
            "writable_chapter_ids": writable}


def chapter_task(db: Session, actor: User, chapter_id: int) -> dict:
    """What the workflow bar on the chapter folder page needs: the live task, the viewer's rights and the
    people who can be assigned in this stage (Stage Management roles + Admin role), lightest load first."""
    chapter = db.get(ChapterInfo, chapter_id)
    if not chapter:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found.")
    if not access.can_view_chapter(db, actor, chapter):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This chapter isn't assigned to you.")

    stage = chapter.stage_name
    out = {"chapter_id": chapter.id, "stage_name": stage, "item": None, "can_manage": False, "is_assignee": False,
           "can_write": access.can_write_chapter(db, actor, chapter), "owner_name": None, "people": []}
    if not stage:
        return out
    sd = (db.query(StageDetail)
          .filter(StageDetail.project == chapter.project, StageDetail.chapters == chapter.chapters, StageDetail.stage_name == stage)
          .order_by((StageDetail.stage_status == "Completed").asc(), StageDetail.id.desc()).first())
    can_manage = access.can_manage_row(db, actor, stage, chapter.project, chapter.client)
    owner = stage_service.resolve_stage_owner_by_designation(db, stage, project_code=chapter.project, client_identifier=chapter.client)
    out.update(can_manage=can_manage, owner_name=_name(owner) if owner else None)
    if not sd:
        return out
    out["item"] = serialize(db, sd)
    out["is_assignee"] = sd.assignee_name == actor.username
    out["is_qa"] = bool(sd.qa_assignee) and sd.qa_assignee == actor.username
    corr = current_corrections(db, sd)
    if corr:
        out["corrections"] = {**corr, "can_change": can_move(db, actor, sd)}

    if can_manage:
        out["people"] = _stage_people(db, stage)
    return out
