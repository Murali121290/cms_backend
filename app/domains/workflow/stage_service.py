"""Stage assignment / transition / date-shift logic.

Moved out of app.domains.workflow.api_v1 so the v1 routes, the v2 transition-email + bulk-transition
endpoints and the new /api/v2/workspace endpoints share one implementation. Routers stay thin and do
authentication; this module does validation, the state changes and the custody bookkeeping.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.workflow import custody
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster
from app.utils.timezone import get_app_timezone

logger = logging.getLogger(__name__)

MAX_BULK_TARGETS = 500
MAX_SHIFT_DAYS = 365


# ── time helpers ──────────────────────────────────────────────────────────────

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """DB values come back aware (Postgres) or naive (SQLite / legacy writes); naive means UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def local_date(dt: Optional[datetime]) -> Optional[date]:
    """Calendar day in the app timezone (Asia/Kolkata by default). Due dates are whole days."""
    if dt is None:
        return None
    return as_utc(dt).astimezone(get_app_timezone()).date()


def today_local() -> date:
    return datetime.now(get_app_timezone()).date()


def _iso_day(value) -> Optional[date]:
    if not value:
        return None
    try:
        return local_date(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def stage_due_date(sd) -> Optional[date]:
    """The stage's planned due day (the budget the planner set), independent of later assignment edits.

    Assigning a chapter may pull its working due date in; the stage due stays the planner's value:
    the latest planning change in history, else the due recorded before the first assignment edit,
    else the current planned end, else planned start + SLA days.
    """
    baseline: Optional[date] = None
    from_assign: Optional[date] = None
    for ev in sd.history or []:
        if not isinstance(ev, dict):
            continue
        after = ev.get("after")
        if isinstance(after, dict) and "planned_end_date" in after:  # planning adjustment
            baseline = _iso_day(after.get("planned_end_date"))
            from_assign = None
        elif ev.get("type") == "custody" and ev.get("stage_due") and from_assign is None and baseline is None:
            from_assign = _iso_day(ev.get("stage_due"))
    due = baseline or from_assign or local_date(sd.planned_end_date)
    if due is None and sd.sla is not None:
        start = local_date(sd.planned_start_date) or local_date(sd.actual_start_date)
        if start:
            due = start + timedelta(days=int(sd.sla))
    return due


GENERIC_HANDBACK_CHECKLIST = [
    {"key": "track_changes", "label": "Track changes reviewed and clean", "kind": "confirm"},
    {"key": "author_queries", "label": "Author queries inserted and numbered", "kind": "confirm"},
    {"key": "style_sheet", "label": "Style sheet updated with new decisions", "kind": "confirm"},
]


def _c(key: str, label: str) -> dict:
    return {"key": key, "label": label, "kind": "confirm"}


def _q(key: str, label: str) -> dict:
    return {"key": key, "label": label, "kind": "question"}


_EDITING_CHECKLIST = [
    _c("track_changes", "Track changes reviewed and clean"),
    _c("author_queries", "Author queries inserted and numbered"),
    _c("style_sheet", "Style sheet updated"),
    _q("query", "Any query for the stage owner?"),
]

# Seeded when the column is created (startup DDL in app.main; alembic 0076 keeps its own frozen copy).
DEFAULT_HANDBACK_CHECKLISTS = {
    "Pre-editing": [
        _c("qa_ran", "Pre-editing QA ran"),
        _c("figures_tagged", "Figures tagged"),
        _c("tables_tagged", "Tables tagged"),
        _c("references_validated", "References validated"),
        _q("missing_item", "Any missing item?"),
        _q("query", "Any query?"),
    ],
    "Copyediting": _EDITING_CHECKLIST,
    "Language Editing": _EDITING_CHECKLIST,
    "Technical Editing": _EDITING_CHECKLIST,
}


def is_direct_move(db: Session, stage_name: Optional[str]) -> bool:
    """Single-person stage (Stage Management → Direct move): no assign / hand back / QA, just move on."""
    if not stage_name:
        return False
    st = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    return bool(getattr(st, "direct_move", False))


def handback_checklist(stage_row) -> list[dict]:
    """The stage's hand-back checklist, or the generic one when the stage has none."""
    items = [i for i in (getattr(stage_row, "handback_checklist", None) or []) if isinstance(i, dict) and i.get("label")]
    return items or [dict(i) for i in GENERIC_HANDBACK_CHECKLIST]


def is_generic_checklist(stage_row) -> bool:
    return not any(isinstance(i, dict) and i.get("label") for i in (getattr(stage_row, "handback_checklist", None) or []))


def last_handback_checklist(sd) -> list[dict]:
    """Answers given at the latest hand-back (label/kind/answer/detail), for the reviewer."""
    for ev in reversed(sd.history or []):
        if isinstance(ev, dict) and ev.get("type") == "custody" and ev.get("action") == "handback":
            return list(ev.get("checklist") or [])
    return []


def max_assign_due(sd) -> Optional[date]:
    """Latest due date an assignee may be given: the stage due, but never before today (overdue stages → today)."""
    due = stage_due_date(sd)
    return max(due, today_local()) if due else None


def parse_client_dt(value: Optional[str]) -> Optional[datetime]:
    """ISO timestamp from the client. Invalid input is a 422, not silently 'now' (old behaviour)."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Invalid date/time: {value!r}")
    return as_utc(parsed)


def is_past_due(sd: StageDetail, today: Optional[date] = None) -> bool:
    """Open and its due day has passed. A chapter due today is not late yet."""
    if sd.stage_status == "Completed":
        return False
    due = local_date(sd.planned_end_date)
    return bool(due and due < (today or today_local()))


def completion_delay_days(sd: StageDetail) -> Optional[int]:
    if sd.stage_status != "Completed" or not sd.actual_end_date or not sd.planned_end_date:
        return None
    return max(0, (local_date(sd.actual_end_date) - local_date(sd.planned_end_date)).days)


def batch_display_no(no) -> int:
    """Shown number of a stored batch number. The first delivery (stored 1) is the Project launch, not a batch,
    so stored 2 is shown as Batch 1, stored 3 as Batch 2, ... Stored numbers / folders (batch1/, batch2/) unchanged."""
    try:
        n = int(no or 1)
    except (TypeError, ValueError):
        n = 1
    return max(0, n - 1)


def batch_display(no, word: str = "Batch") -> str:
    """'Project launch' for the first delivery, else f'{word} {n-1}' (e.g. stored 2 -> 'Batch 1')."""
    shown = batch_display_no(no)
    return "Project launch" if shown < 1 else f"{word} {shown}"


def chapter_label(chapters: Optional[str]) -> str:
    """Display name for a chapter: "01" -> "Chapter 01", "00"/"0" -> "Book", "Inputs" -> "Inputs (whole project)"."""
    import re
    raw = (chapters or "").strip()
    if raw.lower() == "inputs":
        return "Inputs (whole project)"
    m = re.match(r"^inputs\s+b(\d+)$", raw, re.IGNORECASE)
    if m:
        return f"Inputs · {batch_display(m.group(1))}"
    if raw.isdigit():
        return "Book" if int(raw) == 0 else f"Chapter {raw}"
    return raw


# ── lookups / validation ──────────────────────────────────────────────────────

def get_detail(db: Session, project: str, chapters: str, stage_name: str) -> Optional[StageDetail]:
    return db.execute(
        select(StageDetail).where(
            StageDetail.project == project,
            StageDetail.chapters == chapters,
            StageDetail.stage_name == stage_name,
        ).order_by(StageDetail.id)
    ).scalars().first()


def require_stage(db: Session, stage_name: str) -> StageMaster:
    st = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    if not st:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown stage: {stage_name}")
    return st


def validate_assignee(db: Session, username: Optional[str]) -> Optional[User]:
    if not username:
        return None
    user = db.execute(select(User).where(User.username == username)).scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"User {username!r} does not exist.")
    if user.active_status is False:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"User {username!r} is inactive.")
    return user


def ensure_role_allowed(db: Session, person: Optional[User], stage_name: str) -> None:
    """The assignee's Role (User Management) must be one of the stage's Roles (Stage Management).
    No Admin exception: Admin is assignable only where the stage lists it. A stage with no roles configured
    has no restriction."""
    if person is None:
        return
    from app.domains.workflow.access import parse_stage_roles

    st = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    norm = lambda v: "".join((v or "").lower().split())  # noqa: E731 — same normalisation as the project page
    allowed = {norm(r) for r in parse_stage_roles(st.roles)} if st else set()
    if allowed and norm(person.role) not in allowed:
        name = " ".join(p for p in (person.first_name, person.last_name) if p) or person.username
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{name}'s role ({person.role or 'none'}) isn't one of the roles for {stage_name} in Stage Management.",
        )


# ── live rows: a stage row is workable only while the chapter is in that stage ─────────────────────
# stages_details holds one row per chapter x stage, pre-created at planning time for every stage, so a row
# existing doesn't mean the chapter is there. chapter_details.stage_name is the "where is it now" pointer.

NOT_AT_STAGE = "NOT_AT_STAGE"


def current_stages(db: Session, keys: Iterable[tuple[str, str]]) -> dict[tuple[str, str], Optional[str]]:
    """(project, chapters) -> chapter's current stage, in one query."""
    keys = set(keys)
    if not keys:
        return {}
    rows = db.execute(
        select(ChapterInfo.project, ChapterInfo.chapters, ChapterInfo.stage_name).where(
            ChapterInfo.project.in_({k[0] for k in keys}), ChapterInfo.chapters.in_({k[1] for k in keys}))
    ).all()
    return {(p, c): s for p, c, s in rows if (p, c) in keys}


def is_live(sd: StageDetail, current: dict[tuple[str, str], Optional[str]]) -> bool:
    """Completed rows always count (history). Open rows only when the chapter is at that stage.
    Chapters without a chapter_details row / stage (legacy data) are treated as live, not hidden."""
    if sd.stage_status == "Completed":
        return True
    # Inputs rows: Manuscript Analysis and the stages run in parallel with it on the same files (CE assessment,
    # Art Analysis) are all open at once, so each is live while open
    if chapter_track(sd.chapters) == "intake":
        return True
    key = (sd.project, sd.chapters)
    if key not in current or not current[key]:
        return True
    return current[key] == sd.stage_name


def filter_live(db: Session, rows: list[StageDetail]) -> list[StageDetail]:
    current = current_stages(db, ((r.project, r.chapters) for r in rows))
    return [r for r in rows if is_live(r, current)]


def ensure_live(db: Session, sd: StageDetail) -> None:
    current = current_stages(db, [(sd.project, sd.chapters)])
    if not is_live(sd, current):
        where = current.get((sd.project, sd.chapters))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": NOT_AT_STAGE,
            "message": f"{chapter_label(sd.chapters)} is still in {where}. It can't be worked in {sd.stage_name} until it is moved there.",
            "current_stage": where,
        })


def ensure_chapter_at_stage(db: Session, project: str, chapters: str, stage_name: str) -> None:
    """Same rule for callers that address a stage by name (project page assign)."""
    where = current_stages(db, [(project, chapters)]).get((project, chapters))
    if where and where != stage_name:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": NOT_AT_STAGE,
            "message": f"{chapter_label(chapters)} is still in {where}. Assign it in {stage_name} after it is moved there.",
            "current_stage": where,
        })


def chapter_info(db: Session, project: str, chapters: str) -> Optional[ChapterInfo]:
    return db.execute(
        select(ChapterInfo).where(ChapterInfo.project == project, ChapterInfo.chapters == chapters)
    ).scalars().first()


def _new_detail(db: Session, project: str, chapters: str, stage_name: str, *, client: Optional[str] = None,
                workflow: Optional[str] = None) -> StageDetail:
    """Create a missing stage row with the chapter's real client/workflow (was client=project)."""
    require_stage(db, stage_name)
    info = chapter_info(db, project, chapters)
    sd = StageDetail(
        client=client or (info.client if info else None) or project,
        project=project,
        chapters=chapters,
        stage_name=stage_name,
        workflow=workflow or (info.workflow if info else None) or "Workflow1",
        project_manager_name=info.project_manager_name if info else None,
        custody_status=custody.UNASSIGNED,
        history=[],
    )
    db.add(sd)
    return sd


# ── workflow graph ────────────────────────────────────────────────────────────

def workflow_rows(db: Session, workflow: Optional[str]) -> dict[str, WorkflowMaster]:
    if not workflow:
        return {}
    rows = db.execute(select(WorkflowMaster).where(WorkflowMaster.workflow_name == workflow)).scalars().all()
    return {r.stage_name: r for r in rows}


def downstream_stages(rows: dict[str, WorkflowMaster], stage_name: str) -> list[str]:
    out, seen = [], set()
    cur = rows.get(stage_name)
    while cur and cur.next_stage and cur.next_stage not in seen:
        seen.add(cur.next_stage)
        out.append(cur.next_stage)
        cur = rows.get(cur.next_stage)
    return out


def project_skipped_stages(db: Session, project_code: Optional[str], chapter: Optional[str] = None) -> set[str]:
    """Return the set of stage names skipped for this chapter's track on `project_code`."""
    if not project_code:
        return set()
    from app.domains.projects.models import Project
    proj = db.query(Project).filter(Project.project_code == project_code).first()
    if not proj:
        return set()
    fd = getattr(proj, "file_details", None) or {}
    if not isinstance(fd, dict):
        return set()
    skipped_cfg = fd.get("skipped_stages") or {}
    if not isinstance(skipped_cfg, dict):
        return set()
    track = chapter_track(chapter)
    raw = skipped_cfg.get(track)
    if raw is None and track == "manuscript":
        raw = skipped_cfg.get("manuscript")
    return {str(st).strip() for st in (raw or []) if st}


def next_stage_name(
    db: Session,
    workflow: Optional[str],
    stage_name: str,
    *,
    project_code: Optional[str] = None,
    chapter: Optional[str] = None,
) -> Optional[str]:
    rows = workflow_rows(db, workflow)
    row = rows.get(stage_name)
    if not row:
        return None
    skipped = project_skipped_stages(db, project_code, chapter) if project_code else set()
    nxt = row.next_stage
    seen: set[str] = {stage_name}
    while nxt and nxt in skipped and nxt not in seen:
        seen.add(nxt)
        nxt_row = rows.get(nxt)
        nxt = nxt_row.next_stage if nxt_row else None
    return nxt


# ── stage owner ───────────────────────────────────────────────────────────────

def _stage_record(db: Session, stage) -> Optional[StageMaster]:
    if stage is None or isinstance(stage, StageMaster):
        return stage
    if not stage:
        return None
    return db.execute(select(StageMaster).where(StageMaster.stage_name == stage)).scalars().first()


def stage_owner_users(db: Session, stage, project_code: Optional[str] = None,
                      client: Optional[str] = None) -> list[User]:
    """Active users named as the stage owner in Stage Management.

    Order: the owner for the project's client (StageMaster.client_owners; client code = projects.division_code,
    else the Client row's division, else `client`, e.g. StageDetail.client) → the default owner
    (StageMaster.owner_username) → none.
    "Project's PM (per project)" → the project's PM, plus the hybrid PM when set (primary PM first); never every PM.
    A named user → that user while active. Not set / inactive → [] (no role/designation fallback).
    """
    from app.domains.workflow import access

    stage_rec = _stage_record(db, stage)
    if stage_rec is not None and access.stage_client_owners(stage_rec):
        client_code = access.project_client_code(db, project_code, client)
        per_client = access.stage_client_owner(stage_rec, client_code)
        if per_client:
            user = db.execute(select(User).where(User.username == per_client, User.active_status == True)).scalars().first()  # noqa: E712
            if user:
                return [user]
            logger.warning("Stage %r: client owner %r for client %r is not an active user; using the default owner",
                           stage_rec.stage_name, per_client, client_code)
    named = access.stage_owner_username(stage_rec)
    if not named:
        return []
    if named == access.PROJECT_PM_OWNER:
        primary = access.project_pm_username(db, project_code)
        names = access.project_pm_usernames(db, project_code)
        if not names:
            return []
        users = db.execute(
            select(User).where(User.username.in_(names), User.active_status == True).order_by(User.id)  # noqa: E712
        ).scalars().all()
        return sorted(users, key=lambda u: 0 if u.username == primary else 1)
    user = db.execute(select(User).where(User.username == named, User.active_status == True)).scalars().first()  # noqa: E712
    return [user] if user else []


def stage_owner_user(db: Session, stage, project_code: Optional[str] = None,
                     client: Optional[str] = None) -> Optional[User]:
    """The single stage owner person (client owner, else default; for "Project's PM": the project's primary PM),
    or None."""
    users = stage_owner_users(db, stage, project_code, client)
    return users[0] if users else None


def stage_recipients(db: Session, stage, project_code: Optional[str] = None,
                     client: Optional[str] = None) -> tuple[list[str], Optional[str]]:
    """(owner emails, group email) every stage email goes to. Both come from Stage Management only (the owner
    for the project's client wins over the default owner); a stage without an owner person still mails its
    group email (warning logged). Never a whole role."""
    stage_rec = _stage_record(db, stage)
    if not stage_rec:
        return [], None
    owner_emails: list[str] = []
    for u in stage_owner_users(db, stage_rec, project_code, client):
        email = (u.email or "").strip()
        if email and email.lower() not in {e.lower() for e in owner_emails}:
            owner_emails.append(email)
    group = (stage_rec.group_email or "").strip() or None
    if not owner_emails:
        logger.warning("Stage %r has no stage owner email (Stage Management owner=%r, project=%r); "
                       "sending to the group email only", stage_rec.stage_name,
                       getattr(stage_rec, "owner_username", None), project_code)
    return owner_emails, group


def resolve_stage_owner_by_designation(db: Session, stage_name: str, project_code: Optional[str] = None,
                                       client_identifier: Optional[str] = None) -> Optional[User]:
    """Active user owning a stage.

    The named owner from Stage Management (StageMaster.owner_username) wins; "Project's PM" resolves to the
    project's PM (None without one). Only when no owner person is set does the old role match below apply
    (display / access only — email recipient lists use stage_recipients, which has no role fallback).

    Role match: StageMaster.owner_designation vs the user's Role (User Management), not the HR designation.
    A stage owned by a PM role (e.g. Job Initiation → "Project Manager") is owned per project: the owner is the
    project's PM (projects.project_manager); without a project, or when the project has no active PM, there is
    no single owner (None) rather than an arbitrary PM.
    Otherwise, when several users match: customer_access contains the client/project, then the project's
    team, then the first match.
    """
    from app.domains.workflow import access

    if not stage_name:
        return None
    stage_rec = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    if not stage_rec:
        return None
    if access.stage_client_owners(stage_rec):
        client_owner = access.stage_client_owner(
            stage_rec, access.project_client_code(db, project_code, client_identifier))
        if client_owner:
            owner = db.execute(select(User).where(User.username == client_owner, User.active_status == True)).scalars().first()  # noqa: E712
            if owner:
                return owner
    named = access.stage_owner_username(stage_rec)
    if named:
        owner = stage_owner_user(db, stage_rec, project_code, client_identifier)
        if owner or named == access.PROJECT_PM_OWNER:
            return owner
        # Named owner is inactive / missing: fall through to the role match (display / access only).
    if not (stage_rec.owner_designation or "").strip():
        return None
    target = stage_rec.owner_designation.strip()

    if access.owner_is_project_pm(stage_rec):
        pm = access.project_pm_username(db, project_code)
        if not pm:
            return None
        return db.execute(select(User).where(User.username == pm, User.active_status == True)).scalars().first()  # noqa: E712

    want = access._owner_key(target)
    users = [u for u in db.execute(select(User).where(User.active_status == True).order_by(User.id)).scalars().all()  # noqa: E712
             if access._owner_key(u.role) == want]
    if not users:
        return None
    if len(users) == 1:
        return users[0]

    if client_identifier or project_code:
        for u in users:
            acc = u.customer_access or []
            if isinstance(acc, str):
                try:
                    acc = json.loads(acc)
                except Exception:
                    acc = [acc]
            if isinstance(acc, list) and ((client_identifier and client_identifier in acc) or (project_code and project_code in acc)):
                return u

    if project_code:
        from app.domains.projects.models import Project
        proj = db.execute(select(Project).where(Project.project_code == project_code)).scalars().first()
        team = getattr(proj, "team", None) if proj else None  # Project has no team column today
        if team:
            for u in users:
                if u.team and u.team.lower() == team.lower():
                    return u
    return users[0]


def resolve_stage_owners_by_designation(db: Session, stage_name: Optional[str], *,
                                        project_code: Optional[str] = None,
                                        client_identifier: Optional[str] = None) -> list[User]:
    """Return all active Users owning this stage (matching StageMaster.owner_designation against User.role or additional_roles)."""
    from app.domains.workflow import access

    if not stage_name:
        return []
    stage_rec = db.execute(select(StageMaster).where(StageMaster.stage_name == stage_name)).scalars().first()
    if not stage_rec or not (stage_rec.owner_designation or "").strip():
        return []
    want = access._owner_key(stage_rec.owner_designation.strip())

    if access.owner_is_project_pm(stage_rec):
        pm_names = access.project_pm_usernames(db, project_code)
        if not pm_names:
            return []
        return list(
            db.execute(
                select(User).where(User.username.in_(pm_names), User.active_status == True).order_by(User.id)  # noqa: E712
            ).scalars().all()
        )

    matched: list[User] = []
    for u in db.execute(select(User).where(User.active_status == True).order_by(User.id)).scalars().all():  # noqa: E712
        role_keys = {access._owner_key(u.role)}
        extra = getattr(u, "additional_roles", None)
        if isinstance(extra, list):
            role_keys.update(access._owner_key(r) for r in extra if isinstance(r, str))
        role_keys.discard("")
        if want in role_keys:
            matched.append(u)
    return matched


# ── assignment ────────────────────────────────────────────────────────────────

def _sync_custody_on_assign(sd: StageDetail, old_assignee: Optional[str], new_assignee: Optional[str], actor: Optional[str],
                            action: str = "legacy_assign", notes: Optional[str] = None) -> None:
    before = custody.effective_custody(sd)
    if before == custody.TRANSITIONED:
        return  # assignee edits on completed rows don't reopen them
    if not new_assignee:
        after = custody.UNASSIGNED
    elif before == custody.UNASSIGNED or new_assignee != old_assignee:
        after = custody.IN_PROGRESS
    else:
        after = before
    custody.set_status(sd, after)
    if after != before or new_assignee != old_assignee:
        sd.assigned_by = actor if new_assignee else sd.assigned_by
        custody.record_event(sd, "unassign" if not new_assignee else action, actor, from_status=before, to_status=after,
                             notes=notes, extra={"assignee": new_assignee, "previous_assignee": old_assignee})


def _sync_chapter_current_assignee(db: Session, project: str, chapters: str, stage_name: str, assignee: Optional[str]) -> None:
    """Keep ChapterInfo.current_assignee_name aligned with the active stage's assignee."""
    info = chapter_info(db, project, chapters)
    if info and (info.stage_name == stage_name or not info.stage_name):
        info.current_assignee_name = assignee


def assign_stage(db: Session, *, project: str, chapters: str, stage_name: str, assignee: Optional[str],
                 dt: Optional[str] = None, actor: Optional[str] = None) -> StageDetail:
    ensure_role_allowed(db, validate_assignee(db, assignee), stage_name)
    if assignee:  # unassigning a not-yet-reached stage stays allowed (cleanup)
        ensure_chapter_at_stage(db, project, chapters, stage_name)
    when = parse_client_dt(dt) or utc_now()
    sd = get_detail(db, project, chapters, stage_name) or _new_detail(db, project, chapters, stage_name)
    old = sd.assignee_name
    sd.assignee_name = assignee
    if not sd.actual_start_date and not sd.actual_end_date:
        sd.actual_start_date = when
    _sync_custody_on_assign(sd, old, assignee, actor)
    _sync_chapter_current_assignee(db, project, chapters, stage_name, assignee)
    db.commit()
    db.refresh(sd)
    return sd


@dataclass
class AssignTarget:
    project: str
    chapters: str
    stage_name: str


def bulk_assign(db: Session, *, targets: list[AssignTarget], assignee: Optional[str], dt: Optional[str] = None,
                actor: Optional[str] = None) -> list[StageDetail]:
    if len(targets) > MAX_BULK_TARGETS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"At most {MAX_BULK_TARGETS} chapters per request.")
    person = validate_assignee(db, assignee)
    for stage_name in sorted({t.stage_name for t in targets}):
        ensure_role_allowed(db, person, stage_name)
    if assignee:
        current = current_stages(db, ((t.project, t.chapters) for t in targets))
        away = [t for t in targets if current.get((t.project, t.chapters)) not in (None, t.stage_name)]
        if away:
            t = away[0]
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
                "code": NOT_AT_STAGE,
                "message": f"{len(away)} chapter(s) aren't in that stage yet, e.g. {chapter_label(t.chapters)} is still in "
                           f"{current[(t.project, t.chapters)]}. Assign them after they are moved there.",
            })
    when = parse_client_dt(dt) or utc_now()
    keys ={(t.project, t.chapters, t.stage_name) for t in targets}
    existing: dict[tuple[str, str, str], StageDetail] = {}
    if keys:
        rows = db.execute(
            select(StageDetail).where(
                StageDetail.project.in_({k[0] for k in keys}),
                StageDetail.chapters.in_({k[1] for k in keys}),
                StageDetail.stage_name.in_({k[2] for k in keys}),
            ).order_by(StageDetail.id)
        ).scalars().all()
        for r in rows:
            existing.setdefault((r.project, r.chapters, r.stage_name), r)

    out = []
    for t in targets:
        key = (t.project, t.chapters, t.stage_name)
        sd = existing.get(key)
        if sd is None:
            sd = _new_detail(db, t.project, t.chapters, t.stage_name)
            existing[key] = sd
        old = sd.assignee_name
        sd.assignee_name = assignee
        if not sd.actual_start_date and not sd.actual_end_date:
            sd.actual_start_date = when
        _sync_custody_on_assign(sd, old, assignee, actor)
        _sync_chapter_current_assignee(db, t.project, t.chapters, t.stage_name, assignee)
        out.append(sd)
    db.commit()
    for sd in out:
        db.refresh(sd)
    return out


# ── transition ────────────────────────────────────────────────────────────────

def transition_stage(db: Session, *, project: str, chapters: str, from_stage: str, to_stage: str,
                     dt: Optional[str] = None, actor: Optional[str] = None, strict: bool = True,
                     auto_assign_owner: bool = True, commit: bool = True) -> StageDetail:
    """Complete `from_stage` and open `to_stage` for one chapter.

    strict=True (public v1 endpoint): the from-row must exist and `to_stage` must be downstream of
    `from_stage` in the chapter's workflow (when the workflow is defined in WorkflowMaster).
    strict=False keeps the lenient legacy behaviour for the v2 transition-email / bulk-transition flows.
    """
    if from_stage == to_stage:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="from_stage and to_stage are the same.")
    from app.services import chapter_hold
    chapter_hold.ensure_movable(db, project, chapters)   # chapter / whole project on hold: 409
    require_stage(db, to_stage)
    when = parse_client_dt(dt) or utc_now()
    from_detail = get_detail(db, project, chapters, from_stage)

    if strict:
        if not from_detail:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail=f"{chapters} has no {from_stage} stage row in project {project}.")
        rows = workflow_rows(db, from_detail.workflow)
        if rows and from_stage in rows and to_stage not in downstream_stages(rows, from_stage):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"{to_stage} does not follow {from_stage} in workflow {from_detail.workflow}.")

    if from_detail:
        before = custody.effective_custody(from_detail)
        from_detail.stage_status = "Completed"
        from_detail.actual_end_date = when
        if from_detail.actual_start_date:
            from_detail.total_time_taken = (when - as_utc(from_detail.actual_start_date)).total_seconds() / 3600.0

        end_day, due_day = local_date(when), local_date(from_detail.planned_end_date)
        if due_day and end_day > due_day:
            from_detail.delayed = True
            from_detail.delay_days = (end_day - due_day).days
        else:
            from_detail.delayed = False
            from_detail.delay_days = 0
        custody.set_status(from_detail, custody.TRANSITIONED)
        custody.record_event(from_detail, "move_next" if before == custody.APPROVED else "legacy_transition", actor,
                             from_status=before, to_status=custody.TRANSITIONED, extra={"to_stage": to_stage}, at=when)

        # Once approved, a delay stays a delay: later stages keep their planned dates (only the PM's
        # Adjust Planning / a hold resume re-plans). The delay is recorded above and in delayed_stages.

        info = chapter_info(db, project, chapters)
        if info:
            try:
                delays = json.loads(info.delayed_stages) if info.delayed_stages else {}
                if not isinstance(delays, dict):
                    delays = {}
            except Exception:
                delays = {}
            if from_detail.delayed:
                delays[from_detail.stage_name] = from_detail.delay_days
            else:
                delays.pop(from_detail.stage_name, None)
            info.delayed_stages = json.dumps(delays)

    to_detail = get_detail(db, project, chapters, to_stage)
    if not to_detail:
        to_detail = _new_detail(db, project, chapters, to_stage,
                                client=from_detail.client if from_detail else None,
                                workflow=from_detail.workflow if from_detail else None)

    wf_stage = workflow_rows(db, to_detail.workflow).get(to_stage)
    is_final = bool(wf_stage and not wf_stage.next_stage)
    if is_final:
        to_detail.stage_status = "Completed"
        to_detail.actual_end_date = when
        custody.set_status(to_detail, custody.TRANSITIONED)
    else:
        to_detail.stage_status = "In-progress"
        to_detail.actual_end_date = None
        # A chapter arriving in a stage waits in the owner's Inbound until someone is assigned.
        custody.set_status(to_detail, custody.UNASSIGNED)
        to_detail.handback_notes = None
        to_detail.handback_at = None
        to_detail.qa_approved_by = None
        to_detail.qa_approved_at = None
    custody.record_event(to_detail, "arrived", actor, to_status=to_detail.custody_status,
                         extra={"from_stage": from_stage}, at=when)

    if auto_assign_owner:
        owner = resolve_stage_owner_by_designation(db, to_stage, project_code=project,
                                                   client_identifier=from_detail.client if from_detail else None)
        if owner:
            # Legacy behaviour: the owner holds the chapter. Custody stays "unassigned" (Inbound).
            to_detail.assignee_name = owner.username
            info = chapter_info(db, project, chapters)
            if info:
                info.current_assignee_name = owner.username

    to_detail.actual_start_date = when
    if commit:
        db.commit()
        db.refresh(to_detail)
    return to_detail


# ── planned-date shift ────────────────────────────────────────────────────────

def shift_planned_dates(db: Session, *, project: str, chapters: str, stage_names: Iterable[str], days: int) -> int:
    if abs(days) > MAX_SHIFT_DAYS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Shift must be within ±{MAX_SHIFT_DAYS} days.")
    rows = db.execute(select(StageDetail).where(
        StageDetail.project == project, StageDetail.chapters == chapters, StageDetail.stage_name.in_(list(stage_names))
    )).scalars().all()
    delta = timedelta(days=days)
    for sd in rows:
        if sd.planned_start_date:
            sd.planned_start_date += delta
        if sd.planned_end_date:
            sd.planned_end_date += delta
    db.commit()
    return len(rows)


# ── plan batches (Batch 1, Batch 2, … / Art batch 1, …) ───────────────────────
# Stored per project in projects.file_details["batches"] (no migration):
#   [{no, kind: "chapter"|"art", label, chapters: [...], created_at, created_by}]
# Chapter batches and Art batches are numbered separately. A chapter already in a batch of the same kind never
# starts a new batch (revision). Existing projects: their already-planned chapters become Batch 1 the first time a
# batch of that kind is recorded.

BATCH_KINDS = ("chapter", "art")
_BATCH_TRACK = {"chapter": "manuscript", "art": "art"}


_SAMPLE_RE = None


def is_sample_label(label: Optional[str]) -> bool:
    """A sample chapter: "Ch 01 - Sample", "Book - Sample", "Sample 01" (linked to a chapter, like the Art track)."""
    import re
    global _SAMPLE_RE
    if _SAMPLE_RE is None:
        _SAMPLE_RE = re.compile(r"(^sample\b|-\s*sample$)")
    return bool(_SAMPLE_RE.search((label or "").strip().lower()))


def sample_label(chapter: Optional[str]) -> str:
    """Name of the sample for a chapter: "1" / "01" -> "Ch 01 - Sample"; "FM" / "BM" -> "FM - Sample" / "BM - Sample";
    "Book" (or empty) -> "Book - Sample"."""
    import re
    s = (chapter or "").strip()
    if not s or s.lower() == "book":
        return "Book - Sample"
    if s.upper() in ("FM", "BM"):
        return f"{s.upper()} - Sample"
    digits = re.sub(r"\D", "", s)
    if not digits:
        raise ValueError("Give a chapter number (e.g. 01), FM, BM or Book.")
    return f"Ch {digits.zfill(2)} - Sample"


def linked_chapter(label: Optional[str]) -> Optional[str]:
    """Manuscript chapter an Art / Sample item belongs to: "Ch 1 - Sample" -> "01", "FM - Sample" -> "FM",
    "BM - Sample" -> "BM", "Book - Sample" -> "Book"."""
    import re
    s = (label or "").strip()
    m = re.match(r"^ch\s*0*(\d+)\b", s, re.I)
    if m:
        return m.group(1).zfill(2)
    m = re.match(r"^(fm|bm)\b", s, re.I)
    if m:
        return m.group(1).upper()
    return "Book" if re.match(r"^book\b", s, re.I) else None


def chapter_track(label: Optional[str]) -> str:
    """Track of a chapter label: "intake" (Inputs / Inputs B2) | "sample" | "design" | "cover" | "art" | "support" (CE support)
    | "manuscript"."""
    import re
    low = (label or "").strip().lower()
    if low == "inputs" or re.match(r"^inputs(?:\s+b\d+|\s*·\s*batch\s*\d+)$", low):
        return "intake"
    if is_sample_label(low):
        return "sample"
    if low == "design":
        return "design"
    if low == "cover":      # the book's cover: its own track and workflow, like Design
        return "cover"
    if low == "ce support":
        return "support"
    if re.search(r"\bart\b", low):
        return "art"
    return "manuscript"


def chapter_sort_key(label: Optional[str]):
    import re
    s = (label or "").strip()
    m = re.search(r"(\d+)", s)
    if s.isdigit():
        return (0, int(s), s)
    if m and chapter_track(s) == "art":
        return (0, int(m.group(1)), s)
    return (1, 0, s.lower())


def _project_fd(project) -> dict:
    fd = getattr(project, "file_details", None) or {}
    return fd if isinstance(fd, dict) else {}


def project_batches(project, kind: Optional[str] = None) -> list[dict]:
    """Recorded batches of a project (optionally of one kind), oldest first."""
    out = [b for b in (_project_fd(project).get("batches") or []) if isinstance(b, dict)]
    if kind:
        out = [b for b in out if b.get("kind") == kind]
    return sorted(out, key=lambda b: (b.get("kind") or "", int(b.get("no") or 0)))


def _planned_track_chapters(db: Session, project_code: str, track: str) -> list[str]:
    rows = db.execute(select(StageDetail.chapters).where(StageDetail.project == project_code).distinct()).all()
    labels = {(r[0] or "").strip() for r in rows if r[0]}
    return sorted((c for c in labels if chapter_track(c) == track), key=chapter_sort_key)


def plan_batches(db: Session, project, kind: str, chapters: Iterable[str], label: Optional[str] = None,
                 created_by: Optional[str] = None) -> tuple[int, list[dict], Optional[dict]]:
    """What record_batch would store, without storing it: (batch number for `chapters`, all batches after
    recording, the batch the chapters belong to). Pure; used for previews and by record_batch."""
    if kind not in BATCH_KINDS:
        raise ValueError(f"Unknown batch kind {kind!r}")
    wanted: list[str] = []
    for c in chapters or []:
        c = (c or "").strip()
        if c and c not in wanted:
            wanted.append(c)
    batches = [dict(b) for b in (_project_fd(project).get("batches") or []) if isinstance(b, dict)]
    now_iso = utc_now().isoformat()
    of_kind = [b for b in batches if b.get("kind") == kind]
    if not of_kind:
        existing = [c for c in _planned_track_chapters(db, project.project_code, _BATCH_TRACK[kind]) if c not in wanted]
        if existing:
            created = getattr(project, "created_at", None)
            batches.append({"no": 1, "kind": kind, "label": "Existing chapters", "chapters": existing,
                            "created_at": created.isoformat() if hasattr(created, "isoformat") else now_iso,
                            "created_by": None})
            of_kind = [batches[-1]]
    known: dict[str, dict] = {}
    for b in sorted(of_kind, key=lambda b: int(b.get("no") or 0)):
        for c in b.get("chapters") or []:
            known.setdefault(c, b)
    new = [c for c in wanted if c not in known]
    if not new:
        hits = [known[c] for c in wanted if c in known]
        if hits:
            this = max(hits, key=lambda b: int(b.get("no") or 0))
            return int(this.get("no") or 0), batches, this
        last = max(of_kind, key=lambda b: int(b.get("no") or 0)) if of_kind else None
        return (int(last.get("no") or 0) if last else 0), batches, last
    no = max((int(b.get("no") or 0) for b in of_kind), default=0) + 1
    this = {"no": no, "kind": kind,
            "label": (label or "").strip() or datetime.now(get_app_timezone()).strftime("%d-%b-%y"),
            "chapters": sorted(new, key=chapter_sort_key), "created_at": now_iso, "created_by": created_by}
    batches.append(this)
    return no, batches, this


def record_batch(db: Session, project, kind: str, chapters: Iterable[str], label: Optional[str] = None,
                 created_by: Optional[str] = None) -> int:
    """Record the chapters as the next batch of `kind` ("chapter" | "art") in projects.file_details["batches"]
    and return the batch number (the existing number when every chapter is already in a batch). Does not
    commit; the caller does."""
    from sqlalchemy.orm.attributes import flag_modified

    chapters = list(chapters or [])
    if not chapters:
        return 0
    before = _project_fd(project).get("batches") or []
    no, batches, _ = plan_batches(db, project, kind, chapters, label=label, created_by=created_by)
    if batches != before:
        fd = dict(_project_fd(project))
        fd["batches"] = batches
        project.file_details = fd
        try:
            flag_modified(project, "file_details")
        except Exception:  # transient object
            pass
    return no


def record_launch_batches(db: Session, project, created_by: Optional[str] = None) -> None:
    """Batch 1 (and Art batch 1) = the chapters planned at project launch, marked `launch: True` so they are
    shown as "Project launch", not as a batch. Does not commit."""
    from sqlalchemy.orm.attributes import flag_modified
    for kind in BATCH_KINDS:
        chs = _planned_track_chapters(db, project.project_code, _BATCH_TRACK[kind])
        if chs:
            no = record_batch(db, project, kind, chs, label=None, created_by=created_by)
            fd = dict(_project_fd(project))
            batches = [dict(b) for b in (fd.get("batches") or []) if isinstance(b, dict)]
            for b in batches:
                if b.get("kind") == kind and int(b.get("no") or 0) == no and not b.get("launch"):
                    b["launch"] = True
                    fd["batches"] = batches
                    project.file_details = fd
                    try:
                        flag_modified(project, "file_details")
                    except Exception:  # transient object
                        pass


def launch_offset(project, kind: str) -> int:
    """1 when batch 1 of `kind` is the Project launch (so stored batch 2 is shown as "Batch 1"), else 0.
    Chapter batch 1 is always the launch. Art batch 1 is the launch only when the Art was planned at launch:
    marked `launch`, recorded as "Existing chapters", or recorded with chapter batch 1 (older projects)."""
    if kind == "chapter":
        return 1
    of_kind = project_batches(project, kind)
    first = next((b for b in of_kind if int(b.get("no") or 0) == 1), None)
    if first is None:
        return 0
    if first.get("launch") or first.get("label") == "Existing chapters":
        return 1
    ch1 = next((b for b in project_batches(project, "chapter") if int(b.get("no") or 0) == 1), None)
    if (ch1 or {}).get("launch"):
        return 0  # launch batches are marked now: an unmarked Art batch 1 came after the launch
    # Older projects (no marks): Art batch 1 recorded together with chapter batch 1 was planned at launch.
    try:
        t_art = datetime.fromisoformat(str(first.get("created_at")))
        t_ch = datetime.fromisoformat(str((ch1 or {}).get("created_at")))
        return 1 if abs((t_art - t_ch).total_seconds()) <= 120 else 0
    except (TypeError, ValueError):
        return 0


def batch_name(project, kind: str, no, word: Optional[str] = None) -> str:
    """Display name of plan batch `no` of `kind`: "Project launch", else "Batch N" / "Art batch N"."""
    word = word or ("Art batch" if kind == "art" else "Batch")
    try:
        shown = int(no or 0) - launch_offset(project, kind)
    except (TypeError, ValueError):
        shown = 0
    return "Project launch" if shown < 1 else f"{word} {shown}"


def is_first_plan(db: Session, project, chapters: Iterable[str]) -> bool:
    """True when the project has no chapter batch yet and no plan rows other than `chapters` (=> launch mail)."""
    if project_batches(project, "chapter"):
        return False
    skip = {(c or "").strip() for c in chapters or []}
    for c in _planned_track_chapters(db, project.project_code, "manuscript"):
        if c not in skip:
            return False
    return True
