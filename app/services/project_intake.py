"""Project intake: Estimation creates a project without inputs → PM sends the manuscript to MA → MA → PM plans.

State lives in projects.file_details["intake"]:
    {created_by, created_role, created_team, created_at,
     manuscript: {state, path, note, due, by, at, batch}, planned_at, planned_by}
manuscript.state: awaiting_pm (just created) → with_team (sent to MA) → with_pm (MA completed) → planned.
Projects without "intake" are untouched by everything here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm.attributes import flag_modified

ESTIMATION_TEAM = "Estimation Team"
ESTIMATION_MANAGER = "Estimation Manager"
ESTIMATION_OPERATOR = "Estimation Operator"
_EST_ROLES = {ESTIMATION_MANAGER.lower(), ESTIMATION_OPERATOR.lower()}

AWAITING_PM = "awaiting_pm"
WITH_TEAM = "with_team"
WITH_PM = "with_pm"
PLANNED = "planned"


def _roles(user) -> set[str]:
    names = {(getattr(user, "role", None) or "").strip().lower(), (getattr(user, "designation", None) or "").strip().lower()}
    extra = getattr(user, "additional_roles", None)
    if isinstance(extra, list):
        names.update((r or "").strip().lower() for r in extra if isinstance(r, str))
    names.discard("")
    return names


def _is_admin(user) -> bool:
    from app.domains.auth.rbac_config import get_user_access_level
    return bool(user) and get_user_access_level(user) == "Admin"


def is_estimation_user(user) -> bool:
    """An Estimation Manager / Operator (and not an Admin). Their role is the only thing that makes them one:
    a PM who also sits in the Estimation Team keeps the PM's rights."""
    if not user or _is_admin(user):
        return False
    primary = (getattr(user, "role", None) or getattr(user, "designation", None) or "").strip().lower()
    return primary in _EST_ROLES


def is_estimation_manager(user) -> bool:
    return is_estimation_user(user) and ESTIMATION_MANAGER.lower() in _roles(user)


def get_intake(project) -> Optional[dict]:
    fd = getattr(project, "file_details", None)
    intake = fd.get("intake") if isinstance(fd, dict) else None
    return intake if isinstance(intake, dict) else None


def ms_state(project) -> Optional[str]:
    intake = get_intake(project)
    ms = (intake or {}).get("manuscript")
    return ms.get("state") if isinstance(ms, dict) else None


def _save(project, intake: dict) -> None:
    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    fd["intake"] = intake
    project.file_details = fd
    try:
        flag_modified(project, "file_details")
    except Exception:
        pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def start(project, user) -> dict:
    """New project without inputs: waiting for the PM to send the manuscript to MA."""
    intake = {
        "created_by": getattr(user, "username", None),
        "created_role": getattr(user, "role", None) or getattr(user, "designation", None),
        "created_team": getattr(user, "team", None),
        "created_at": _now(),
        "manuscript": {"state": AWAITING_PM},
    }
    _save(project, intake)
    return intake


def mark_sent(project, *, by: str, path: Optional[str], note: Optional[str], due: Optional[str], batch: int,
              file_count: int) -> None:
    """PM sent the manuscript to the MA team. Only projects that started without inputs carry intake state."""
    intake = get_intake(project)
    if intake is None:
        return
    if ((intake.get("manuscript") or {}).get("state") or AWAITING_PM) != AWAITING_PM:
        return  # only the first send moves the intake; later batches (Batch 2, 3…) never reopen it
    intake = dict(intake)
    intake["manuscript"] = {
        "state": WITH_TEAM, "path": path or None, "note": note or None, "due": due or None,
        "by": by, "at": _now(), "batch": batch, "files": file_count,
    }
    _save(project, intake)


def mark_back_with_pm(project, by: str) -> None:
    intake = get_intake(project)
    if intake is None:
        return
    intake = dict(intake)
    ms = dict(intake.get("manuscript") or {})
    if ms.get("state") == PLANNED:
        return
    ms.update({"state": WITH_PM, "done_by": by, "done_at": _now()})
    intake["manuscript"] = ms
    _save(project, intake)


def mark_planned(project, by: str) -> None:
    intake = get_intake(project)
    if intake is None:
        return
    intake = dict(intake)
    ms = dict(intake.get("manuscript") or {})
    ms["state"] = PLANNED
    intake["manuscript"] = ms
    intake["planned_at"] = _now()
    intake["planned_by"] = by
    _save(project, intake)


def created_by_estimation(project) -> bool:
    intake = get_intake(project) or {}
    return (intake.get("created_role") or "").strip().lower() in _EST_ROLES or intake.get("created_team") == ESTIMATION_TEAM


def estimation_can_see(user, project) -> bool:
    """Manager: every project the Estimation Team created. Operator: their own."""
    intake = get_intake(project) or {}
    if intake.get("created_by") and intake.get("created_by") == getattr(user, "username", None):
        return True
    return is_estimation_manager(user) and created_by_estimation(project)


def can_edit_estimation_project(user, project) -> bool:
    """May an Estimation user edit this project's details? Only until the PM sends it to MA (hand-off),
    the Manager on any Estimation Team project, the Operator on their own. Admins always may."""
    if _is_admin(user):
        return True
    if not is_estimation_user(user):
        return False
    if ms_state(project) not in (None, AWAITING_PM) or get_intake(project) is None:
        return False
    return estimation_can_see(user, project)


def status_of(project) -> Optional[dict[str, Any]]:
    """Chip for list / project page: None for projects without intake."""
    state = ms_state(project)
    labels = {
        AWAITING_PM: "Awaiting inputs (PM)",
        WITH_TEAM: "With MA",
        WITH_PM: "Ready for planning",
        PLANNED: "Planned",
    }
    return {"state": state, "label": labels[state]} if state in labels else None
