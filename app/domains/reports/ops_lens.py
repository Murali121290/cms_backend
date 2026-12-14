"""Who sees what in the Operations report.

A *lens* is one way of looking at the operations data. A user may hold several (a PM who also owns a stage gets
both); the report asks for one and the server checks it against `resolve_lenses`. Admins may preview any other
person's lens (`as_user` / `team`), which is logged.

    exec      Admin, CEO, COO                        whole company
    senior    Asst General Manager / General Manager  whole company, grouped by PM
    manager   Manager access level / "... Manager"    stages of their team + the team's people
    owner     named stage owner / owner by client     the stages they own
    pm        PM or Hybrid PM of a project            their projects
    operator  everyone                                chapters assigned to them (worker or QA)

Client access (users.customer_access) is applied on top of every lens by `allowed_project_codes`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.auth.rbac_config import get_user_access_level
from app.domains.workflow import access
from app.domains.workflow.models import RolesMaster, StageMaster

log = logging.getLogger("reports.ops")

LENS_KINDS = ("exec", "senior", "manager", "owner", "pm", "operator")
# CEO / COO come from PeopleHub (users.designation; role may also say so). user_role_names() covers both fields.
EXEC_ROLES = {"ceo", "coo", "chief executive officer", "chief operating officer"}
SENIOR_ROLES = {"asst general manager", "general manager", "assistant general manager"}
NOT_TEAM_MANAGER = ("project manager", "general manager", "estimation")


@dataclass
class Lens:
    kind: str
    username: str
    label: str
    team: Optional[str] = None
    preview: bool = False
    stage_names: set[str] = field(default_factory=set)   # manager / owner
    project_codes: set[str] = field(default_factory=set)  # pm

    def key(self) -> dict:
        return {"lens": self.kind, "as_user": self.username, "team": self.team}


def _norm(v: Optional[str]) -> str:
    return " ".join((v or "").strip().lower().replace("-", " ").replace("_", " ").split())


def full_name(u: Optional[User]) -> str:
    if not u:
        return ""
    return " ".join(p for p in (u.first_name, u.last_name) if p).strip() or u.username


def is_admin_user(user: User) -> bool:
    return access._is_admin_role(user)


def role_team_map(db: Session) -> dict[str, str]:
    return {_norm(r.role_name): (r.team or "").strip() for r in db.query(RolesMaster).all() if r.role_name}


def user_team(db: Session, user: User, roles_team: Optional[dict[str, str]] = None) -> str:
    if (user.team or "").strip():
        return user.team.strip()
    roles_team = roles_team if roles_team is not None else role_team_map(db)
    return roles_team.get(_norm(user.role), "")


def team_stage_names(db: Session, team: str, stages: Optional[list[StageMaster]] = None,
                     roles_team: Optional[dict[str, str]] = None) -> set[str]:
    """Stages a team works on: a stage role belongs to the team (Roles master), or a member of the team holds
    one of the stage roles (same fallback the team-lead dashboard uses)."""
    if not team:
        return set()
    stages = stages if stages is not None else access.active_stages(db)
    roles_team = roles_team if roles_team is not None else role_team_map(db)
    tkey = _norm(team)
    member_roles = {_norm(m.role or m.designation) for m in db.query(User).filter(User.team == team).all()
                    if (m.role or m.designation)}
    out = set()
    for st in stages:
        roles = {_norm(r) for r in access.parse_stage_roles(st.roles)}
        if any(_norm(roles_team.get(r, "")) == tkey for r in roles) or (roles & member_roles):
            out.add(st.stage_name)
    return out


def owned_stage_names(user: User, stages: list[StageMaster]) -> set[str]:
    """Stages where the user is the named owner, an owner for some client, or (no named owner) holds the owner role.
    "Project's PM" stages are left to the PM lens."""
    out = set()
    for st in stages:
        if access._default_owner_is(st, user) or user.username in access.stage_client_owners(st).values():
            out.add(st.stage_name)
    return out


def _is_team_manager(user: User) -> bool:
    """A team head: a "... Manager" role (not PM / GM / Estimation), or Manager access level without a PM role."""
    if access.is_estimation_user(user):
        return False
    roles = access.user_role_names(user)
    if any("manager" in r and not any(x in r for x in NOT_TEAM_MANAGER) for r in roles):
        return True
    return (get_user_access_level(user) == "Manager" and not is_admin_user(user)
            and not any("manager" in r for r in roles))


def lenses_for(db: Session, user: User, *, preview: bool = False, stages: Optional[list[StageMaster]] = None,
               roles_team: Optional[dict[str, str]] = None) -> list[Lens]:
    """The lenses this user holds themselves (no previews)."""
    stages = stages if stages is not None else access.active_stages(db)
    roles_team = roles_team if roles_team is not None else role_team_map(db)
    roles = {_norm(r) for r in access.user_role_names(user)}
    name = full_name(user)
    out: list[Lens] = []
    if is_admin_user(user) or roles & EXEC_ROLES:
        out.append(Lens("exec", user.username, "CEO / COO — whole company", preview=preview))
    if roles & SENIOR_ROLES:
        out.append(Lens("senior", user.username, "Senior Manager — all PMs", preview=preview))
    if _is_team_manager(user):
        team = user_team(db, user, roles_team)
        if team:
            out.append(Lens("manager", user.username, f"Manager — {team}", team=team, preview=preview,
                            stage_names=team_stage_names(db, team, stages, roles_team)))
    owned = owned_stage_names(user, stages)
    if owned:
        out.append(Lens("owner", user.username, "Stage owner — " + ", ".join(sorted(owned)), preview=preview,
                        stage_names=owned))
    pm_codes = access.pm_project_codes(db, user)
    if pm_codes:
        out.append(Lens("pm", user.username, "PM — " + ("my projects" if not preview else name), preview=preview,
                        project_codes=pm_codes))
    out.append(Lens("operator", user.username, "Operator — " + ("my work" if not preview else name), preview=preview))
    return out


def preview_options(db: Session, stages: list[StageMaster], roles_team: dict[str, str]) -> list[dict]:
    """Admin-only "Preview as" list: every team with stages, every PM, every stage owner, every person with work."""
    from app.domains.projects.models import Project
    from app.domains.workflow.models import StageDetail

    users = {u.username: u for u in db.query(User).filter(User.active_status == True).all()}  # noqa: E712
    opts: list[dict] = [{"lens": "senior", "as_user": None, "team": None, "label": "Senior Manager — all PMs"}]
    teams = sorted({t for t in roles_team.values() if t})
    for t in teams:
        if team_stage_names(db, t, stages, roles_team):
            opts.append({"lens": "manager", "as_user": None, "team": t, "label": f"Manager — {t}"})
    pms = set()
    for pm, hpm in db.query(Project.project_manager, Project.hybrid_project_manager).filter(Project.is_deleted != True).all():  # noqa: E712
        pms.update(x for x in (pm, hpm) if x)
    for u in sorted(pms, key=lambda x: full_name(users.get(x)) or x):
        opts.append({"lens": "pm", "as_user": u, "team": None, "label": f"PM — {full_name(users.get(u)) or u}"})
    owners = set()
    for st in stages:
        named = (st.owner_username or "").strip()
        if named and named != access.PROJECT_PM_OWNER:
            owners.add(named)
        owners.update(access.stage_client_owners(st).values())
    for u in sorted(owners, key=lambda x: full_name(users.get(x)) or x):
        opts.append({"lens": "owner", "as_user": u, "team": None, "label": f"Stage owner — {full_name(users.get(u)) or u}"})
    workers = {a for (a,) in db.query(StageDetail.assignee_name).filter(StageDetail.assignee_name.isnot(None)).distinct().all()}
    for u in sorted(workers, key=lambda x: full_name(users.get(x)) or x):
        if u in users:
            opts.append({"lens": "operator", "as_user": u, "team": None, "label": f"Operator — {full_name(users.get(u))}"})
    return opts


def resolve_lens(db: Session, viewer: User, kind: Optional[str], as_user: Optional[str] = None,
                 team: Optional[str] = None) -> tuple[Lens, User]:
    """The lens a request asks for, checked. Returns (lens, the user whose view it is)."""
    stages = access.active_stages(db)
    roles_team = role_team_map(db)
    own = lenses_for(db, viewer, stages=stages, roles_team=roles_team)
    if not kind:
        return own[0], viewer
    if kind not in LENS_KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown view '{kind}'.")
    target = viewer
    previewing = bool(as_user and as_user != viewer.username) or (kind == "manager" and team and
                                                                  team != user_team(db, viewer, roles_team))
    if previewing:
        if not is_admin_user(viewer):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="Only administrators can preview another person's view.")
        log.info("reports.ops preview: admin=%s lens=%s as_user=%s team=%s", viewer.username, kind, as_user, team)
        if kind == "manager" and team:
            return Lens("manager", viewer.username, f"Manager — {team}", team=team, preview=True,
                        stage_names=team_stage_names(db, team, stages, roles_team)), viewer
        if kind == "senior":
            return Lens("senior", viewer.username, "Senior Manager — all PMs", preview=True), viewer
        target = db.query(User).filter(User.username == as_user).first()
        if not target:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User '{as_user}' not found.")
        for ln in lenses_for(db, target, preview=True, stages=stages, roles_team=roles_team):
            if ln.kind == kind:
                return ln, target
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"{as_user} has no '{kind}' view.")
    if kind == "senior" and is_admin_user(viewer) and not any(l.kind == "senior" for l in own):
        return Lens("senior", viewer.username, "Senior Manager — all PMs", preview=True), viewer
    for ln in own:
        if ln.kind == kind:
            return ln, viewer
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"You don't have the '{kind}' view.")


# ── client access ─────────────────────────────────────────────────────────────

def allowed_project_codes(db: Session, user: User) -> Optional[set[str]]:
    """Projects the user may see by client access (users.customer_access). None = every project (Admin).
    Same matching as GET /api/v1/stage-details: a token matches the client's company / division / name or the
    project's client name / division code. Deleted projects are never included."""
    from app.domains.clients.models import Client
    from app.domains.projects.models import Project

    if is_admin_user(user):
        return None
    tokens = {c.strip().lower() for c in (getattr(user, "customer_access", None) or [])
              if isinstance(c, str) and c.strip()}
    if not tokens:
        return set()
    client_ids = set()
    for cid, comp, div, name_comp in db.query(Client.id, Client.company, Client.division, Client.name_company).all():
        row = {t.strip().lower() for t in (comp, div, name_comp) if isinstance(t, str) and t.strip()}
        if row & tokens:
            client_ids.add(cid)
            tokens |= row
    out = set()
    for code, cid, cname, dcode in db.query(Project.project_code, Project.client_id, Project.client_name,
                                            Project.division_code).filter(Project.is_deleted != True).all():  # noqa: E712
        if not code:
            continue
        if cid in client_ids or any(isinstance(v, str) and v.strip().lower() in tokens for v in (cname, dcode)):
            out.add(code)
    return out
