"""Who may act on which workflow stage.

Single source of truth for workspace scoping, used by the dashboard (what you see) and by the stage
mutations (what you may change). Before this module existed the scoping logic was copy-pasted three
times inside dashboard_service and the mutations in api_v1 had no checks at all.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable, Optional

from fastapi import Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.auth.rbac_config import get_user_access_level
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.workflow.models import StageMaster

# Roles the dashboard treats as managers / team leads (kept from the original dashboard_service).
MANAGER_ROLES = {"admin", "editorial manager", "project manager", "senior project manager", "asst general manager"}
TEAMLEAD_ROLES = {"team lead - editorial", "team lead - prediting", "team lead - language editing"}


def parse_stage_roles(raw) -> list[str]:
    """StageMaster.roles is an ARRAY on Postgres but arrives as JSON text / char lists on SQLite."""
    roles = raw or []
    if isinstance(roles, list) and len(roles) >= 2 and roles[0] == "[" and roles[-1] == "]":
        try:
            roles = json.loads("".join(roles))
        except Exception:
            pass
    elif isinstance(roles, str):
        try:
            roles = json.loads(roles)
        except Exception:
            roles = [roles]
    if not isinstance(roles, list):
        roles = [roles]
    return [str(r).strip() for r in roles if r and str(r).strip()]


def _norm(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def primary_role(user: User) -> str:
    return _norm(user.role or user.designation)


def user_role_names(user: User) -> set[str]:
    names = {_norm(user.role), _norm(user.designation)}
    extra = getattr(user, "additional_roles", None)
    if isinstance(extra, list):
        names.update(_norm(r) for r in extra if isinstance(r, str))
    names.discard("")
    return names


def dashboard_role_type(user: User) -> str:
    role = primary_role(user)
    # Admins always get the all-stages overview, whatever their role/designation text says.
    if role in MANAGER_ROLES or get_user_access_level(user) == "Admin":
        return "manager"
    if role in TEAMLEAD_ROLES:
        return "teamlead"
    return "user"


def is_admin(user: Optional[User]) -> bool:
    return bool(user) and get_user_access_level(user) == "Admin"


def is_manager_level(user: Optional[User]) -> bool:
    # "Estimation Manager" reads as Manager level but manages no stages.
    return bool(user) and get_user_access_level(user) in ("Admin", "Manager") and not is_estimation_user(user)


@dataclass
class StageScope:
    """Stages a viewer oversees and the people working in them."""
    stage_names: set[str] = field(default_factory=set)
    member_role_names: set[str] = field(default_factory=set)
    all_stages: bool = False

    def covers(self, stage_name: str) -> bool:
        return self.all_stages or stage_name in self.stage_names


def active_stages(db: Session) -> list[StageMaster]:
    return db.query(StageMaster).filter(StageMaster.active_status == True).all()  # noqa: E712


def stage_owner_matches(stage: StageMaster, user: User) -> bool:
    """Stage Master "Owner stage" (owner_designation) vs the user's Role field only (not the HR designation)."""
    owner = _norm(stage.owner_designation).replace("-", " ").replace("_", " ")
    role = _norm(user.role).replace("-", " ").replace("_", " ")
    return bool(owner) and owner == role


# Stages owned by a PM role (e.g. Job Initiation, owner = "Project Manager") are owned per project: the owner of a
# chapter there is its project's PM (projects.project_manager), not whichever PM the user table returns first.
PM_OWNER_ROLES = {"project manager", "senior project manager", "asst general manager"}


def _owner_key(value: Optional[str]) -> str:
    return " ".join(_norm(value).replace("-", " ").replace("_", " ").split())


def owner_is_project_pm(stage: Optional[StageMaster]) -> bool:
    return bool(stage) and _owner_key(stage.owner_designation) in PM_OWNER_ROLES


# StageMaster.owner_username value meaning "the PM mapped on each project" (Stage Management: "Project's PM (per project)").
PROJECT_PM_OWNER = "__project_pm__"


def client_code_key(code: Optional[str]) -> str:
    """Client codes (customer_access / projects.division_code / clients.division / StageMaster.client_owners keys)
    are matched case- and space-insensitively: "CGRN 001" == "cgrn001"."""
    return "".join(str(code or "").split()).lower()


def stage_client_owners(stage: Optional[StageMaster]) -> dict[str, str]:
    """StageMaster.client_owners as a clean {client_code: username} dict (JSON text tolerated)."""
    raw = getattr(stage, "client_owners", None) if stage else None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = None
    if not isinstance(raw, dict):
        return {}
    return {str(k).strip(): str(v).strip() for k, v in raw.items()
            if k and v and str(k).strip() and str(v).strip()}


def stage_client_owner(stage: Optional[StageMaster], client_code: Optional[str]) -> Optional[str]:
    """Username owning this stage for the given client (Stage Management "Owner by client"), or None."""
    key = client_code_key(client_code)
    if not key:
        return None
    for code, username in stage_client_owners(stage).items():
        if client_code_key(code) == key:
            return username
    return None


def project_client_code(db: Session, project_code: Optional[str], client: Optional[str] = None) -> Optional[str]:
    """The project's client code: projects.division_code, else its Client row's division, else `client`
    (e.g. StageDetail.client)."""
    if project_code:
        from app.domains.projects.models import Project
        proj = db.query(Project).filter(Project.project_code == project_code).first()
        if proj:
            code = (proj.division_code or "").strip()
            if code:
                return code
            if proj.client_id:
                from app.domains.clients.models import Client
                row = db.get(Client, proj.client_id)
                code = (getattr(row, "division", None) or "").strip() if row else ""
                if code:
                    return code
    return (client or "").strip() or None


def stage_owner_username(stage: Optional[StageMaster], client_code: Optional[str] = None) -> Optional[str]:
    """The named stage owner set in Stage Management (a username or PROJECT_PM_OWNER), or None when not set.
    With a client code, that client's owner ("Owner by client") wins over the default owner."""
    if client_code:
        per_client = stage_client_owner(stage, client_code)
        if per_client:
            return per_client
    value = (getattr(stage, "owner_username", None) or "").strip() if stage else ""
    return value or None


def owner_per_project(stage: Optional[StageMaster]) -> bool:
    """True when the stage's owner is the project's PM: the named owner is the PM sentinel, or (no named owner)
    the owner role is a PM role."""
    named = stage_owner_username(stage)
    if named:
        return named == PROJECT_PM_OWNER
    return owner_is_project_pm(stage)


def backfill_stage_owner_usernames(conn) -> int:
    """One-time fill of stage_master.owner_username from the owner role (alembic 0088 / startup DDL):
    PM-role stages -> PROJECT_PM_OWNER; exactly one active user whose Role matches owner_designation -> that
    username; otherwise left empty (shown as "Not set"). Only touches rows whose owner_username is empty.
    `conn` is a SQLAlchemy Connection or Session. Returns the number of stages filled."""
    from sqlalchemy import text

    stages = conn.execute(text(
        "SELECT id, owner_designation FROM stage_master WHERE owner_username IS NULL OR owner_username = ''"
    )).fetchall()
    if not stages:
        return 0
    users = conn.execute(text("SELECT username, role FROM users WHERE active_status = :t"), {"t": True}).fetchall()
    by_role: dict[str, list[str]] = {}
    for username, role in users:
        key = _owner_key(role)
        if key and username:
            by_role.setdefault(key, []).append(username)
    filled = 0
    for stage_id, designation in stages:
        key = _owner_key(designation)
        if not key:
            continue
        if key in PM_OWNER_ROLES:
            value = PROJECT_PM_OWNER
        else:
            matches = by_role.get(key, [])
            if len(matches) != 1:
                continue
            value = matches[0]
        conn.execute(text("UPDATE stage_master SET owner_username = :v WHERE id = :id"), {"v": value, "id": stage_id})
        filled += 1
    return filled


def is_named_stage_owner(db: Session, stage: Optional[StageMaster], user: Optional[User],
                         project_code: Optional[str], client: Optional[str] = None) -> bool:
    """The user is the stage owner picked in Stage Management (or the project's PM for a "Project's PM" stage).
    For a client listed under "Owner by client" that client's owner is the stage owner; the default owner
    owns every other client."""
    if not stage or not user or not user.username:
        return False
    client_code = project_client_code(db, project_code, client) if stage_client_owners(stage) else None
    named = stage_owner_username(stage, client_code)
    if not named:
        return False
    if named == PROJECT_PM_OWNER:
        return is_user_project_pm(db, user, project_code)
    return named == user.username


def get_stage(db: Session, stage_name: Optional[str]) -> Optional[StageMaster]:
    if not stage_name:
        return None
    return db.query(StageMaster).filter(StageMaster.stage_name == stage_name).first()


def project_pm_username(db: Session, project_code: Optional[str]) -> Optional[str]:
    if not project_code:
        return None
    from app.domains.projects.models import Project
    proj = db.query(Project).filter(Project.project_code == project_code).first()
    return (proj.project_manager or None) if proj else None


def project_pm_usernames(db: Session, project_code: Optional[str]) -> set[str]:
    """Returns all PM usernames allowed access to this project (primary PM and hybrid PM)."""
    if not project_code:
        return set()
    from app.domains.projects.models import Project
    proj = db.query(Project).filter(Project.project_code == project_code).first()
    if not proj:
        return set()
    pms = set()
    if proj.project_manager:
        pms.add(proj.project_manager)
    if getattr(proj, "hybrid_project_manager", None):
        pms.add(proj.hybrid_project_manager)
    return pms


def is_user_project_pm(db: Session, user: Optional[User], project_code: Optional[str]) -> bool:
    """Checks whether the user is the project manager or hybrid project manager for the project."""
    if not user or not user.username or not project_code:
        return False
    return user.username in project_pm_usernames(db, project_code)


def restricted_to_own_projects(stage: Optional[StageMaster], user: Optional[User]) -> bool:
    """True when the user holds this stage's PM owner role, so they own it only for projects where they are the PM.
    Admins, and managers with another role (e.g. Senior PM / AGM on a "Project Manager" stage), keep every project."""
    return bool(user) and owner_is_project_pm(stage) and stage_owner_matches(stage, user) and not _is_admin_role(user)


def _has_open_inputs_manage_access(db: Session, user: Optional[User], project_code: Optional[str],
                                   client: Optional[str] = None) -> bool:
    """True when the project has an open Inputs row (Manuscript Analysis stage) and `user` can manage it."""
    if not user or not project_code:
        return False
    from app.domains.workflow.models import ChapterInfo
    open_inputs = db.query(ChapterInfo).filter(
        ChapterInfo.project == project_code,
        ChapterInfo.stage_name == "Manuscript Analysis",
    ).all()
    for ch in open_inputs:
        if (ch.chapters or "").strip().lower().startswith("inputs"):
            return can_manage_row(db, user, "Manuscript Analysis", project_code, client or getattr(ch, "client", None))
    return False


def can_manage_row(db: Session, user: Optional[User], stage_name: str, project_code: Optional[str],
                   client: Optional[str] = None) -> bool:
    """can_manage_stage for one chapter: on a per-project stage a PM manages only their own projects' chapters."""
    if not user:
        return False
    stage = get_stage(db, stage_name)
    # The named stage owner (Stage Management; the client's owner for that client's rows) receives the stage
    # emails, so they may act on the stage's rows too.
    if is_named_stage_owner(db, stage, user, project_code, client):
        return True
    # Project's PM can also act on the Inputs / Manuscript Analysis row when an Inputs row exists.
    if stage_name == "Manuscript Analysis" and is_user_project_pm(db, user, project_code):
        from app.domains.workflow.models import ChapterInfo
        has_inputs = any(
            (c.chapters or "").strip().lower().startswith("inputs")
            for c in db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all()
        )
        if has_inputs:
            return True
    if restricted_to_own_projects(stage, user):
        return is_user_project_pm(db, user, project_code)
    return can_manage_stage(db, user, stage_name)


def owned_scope(db: Session, user: User, stages: Optional[list[StageMaster]] = None) -> StageScope:
    """Every stage whose Stage Master owner designation is one of the user's roles (an owner may hold several)."""
    stages = stages if stages is not None else active_stages(db)
    scope = StageScope()
    for st in stages:
        if stage_owner_matches(st, user):
            scope.stage_names.add(st.stage_name)
            scope.member_role_names.update(r.lower() for r in parse_stage_roles(st.roles))
    scope.member_role_names.discard(_norm(user.role))
    return scope


def pm_project_codes(db: Session, user: Optional[User]) -> set[str]:
    """Projects where the user is the PM or the Hybrid PM."""
    if not user or not user.username:
        return set()
    from app.domains.projects.models import Project
    rows = db.query(Project.project_code).filter(or_(Project.project_manager == user.username,
                                                     Project.hybrid_project_manager == user.username)).all()
    return {code for (code,) in rows if code}


def _default_owner_is(stage: StageMaster, user: User) -> bool:
    """The stage's default owner is this user: the named owner in Stage Management, or (none named) the Stage Master
    owner role — the same rule the owner_username backfill uses. PM-role stages are per project, not per person."""
    named = (getattr(stage, "owner_username", None) or "").strip()
    if named:
        return named == user.username
    return stage_owner_matches(stage, user) and not owner_is_project_pm(stage)


PM_TEAM_ROLES = {"project manager", "senior project manager", "asst general manager"}


def workspace_team_name(user: Optional[User]) -> Optional[str]:
    """The team a team manager oversees in the Workspace, or None.

    A team manager is Manager level, not Admin, and not a PM role (PMs see their projects instead). Editorial
    managers keep the "Editorial Team" mapping manager_scope has always used; everyone else uses their main team
    (users.additional_teams are not counted)."""
    if not user or is_admin(user) or not is_manager_level(user):
        return None
    role = primary_role(user)
    if role in PM_TEAM_ROLES:
        return None
    if "editorial manager" in role:
        return "Editorial Team"
    team = (user.team or "").strip()
    if not team or team.lower() == "admin team":
        return None
    return team


def _stages_for_roles(stages: list[StageMaster], team_roles: set[str]) -> set[str]:
    out: set[str] = set()
    for st in stages:
        if owner_per_project(st):
            continue
        if {r.lower() for r in parse_stage_roles(st.roles)} & team_roles:
            out.add(st.stage_name)
    return out


def team_stage_names(db: Session, team: Optional[str], stages: Optional[list[StageMaster]] = None) -> set[str]:
    """Stages whose Stage Management Roles match a role held by an active member of the team. Per-project stages
    (owner = the project's PM) are left out: those rows belong to each project's PM."""
    if not team:
        return set()
    stages = stages if stages is not None else active_stages(db)
    team_roles = {
        _norm(m.role or m.designation)
        for m in db.query(User).filter(User.team == team, User.active_status == True).all()  # noqa: E712
        if (m.role or m.designation)
    }
    team_roles.discard("")
    return _stages_for_roles(stages, team_roles)


def all_team_stage_names(db: Session, stages: Optional[list[StageMaster]] = None) -> dict[str, set[str]]:
    """Every team (main team of active users, Admin Team left out) -> its stages, as team_stage_names maps them."""
    stages = stages if stages is not None else active_stages(db)
    roles_by_team: dict[str, set[str]] = {}
    for m in db.query(User).filter(User.active_status == True).all():  # noqa: E712
        team = (m.team or "").strip()
        role = _norm(m.role or m.designation)
        if team and role and team.lower() != "admin team":
            roles_by_team.setdefault(team, set()).add(role)
    out = {team: _stages_for_roles(stages, roles) for team, roles in roles_by_team.items()}
    return {team: names for team, names in out.items() if names}


def default_owner_is(stage: StageMaster, user: User) -> bool:
    return _default_owner_is(stage, user)


class WorkspaceVisibility:
    """What a non-Admin sees in the Workspace: the stages mapped to them (named owner, "Owner by client", or the
    owner role when no owner is named) for the rows they own, every stage of the projects they are PM / Hybrid PM of,
    every stage of their team when they are a team manager, and anything assigned to them (as worker or QA)."""

    def __init__(self, db: Session, user: User, stages: Optional[list[StageMaster]] = None):
        self.db, self.user = db, user
        stages = stages if stages is not None else active_stages(db)
        self.stages = {s.stage_name: s for s in stages}
        self.pm_projects = pm_project_codes(db, user)
        self.team = workspace_team_name(user)
        self.team_stages: set[str] = team_stage_names(db, self.team, stages)
        self.named: set[str] = set(self.team_stages)
        for st in stages:
            per_client = stage_client_owners(st)
            if _default_owner_is(st, user) or user.username in per_client.values():
                self.named.add(st.stage_name)
            elif owner_per_project(st) and self.pm_projects:
                self.named.add(st.stage_name)   # "Project's PM" stage: theirs on their own projects
        self._cache: dict[tuple, bool] = {}

    @property
    def has_scope(self) -> bool:
        return bool(self.named or self.pm_projects)

    def owns_row(self, stage_name: Optional[str], project: Optional[str], client: Optional[str] = None) -> bool:
        if not stage_name or stage_name not in self.named:
            return False
        key = (stage_name, project, client)
        if key not in self._cache:
            st = self.stages.get(stage_name) or get_stage(self.db, stage_name)
            ok = False
            if st is not None:
                code = project_client_code(self.db, project, client) if stage_client_owners(st) else None
                named = stage_owner_username(st, code)
                if named == PROJECT_PM_OWNER or (not named and owner_is_project_pm(st)):
                    ok = project in self.pm_projects
                elif named:
                    ok = named == self.user.username
                else:
                    ok = stage_owner_matches(st, self.user)
            self._cache[key] = ok
        return self._cache[key]

    def row_visible(self, sd) -> bool:
        uname = self.user.username
        if sd.assignee_name == uname or (getattr(sd, "qa_assignee", None) and sd.qa_assignee == uname):
            return True
        if sd.project in self.pm_projects:
            return True
        if sd.stage_name in self.team_stages:
            return True
        return self.owns_row(sd.stage_name, sd.project, getattr(sd, "client", None))


def sees_whole_workspace(user: Optional[User]) -> bool:
    """Only Admin sees every stage and project in the Workspace."""
    return bool(user) and _is_admin_role(user)


def teamlead_scope(db: Session, user: User, stages: Optional[list[StageMaster]] = None) -> StageScope:
    """Same rules the team-lead dashboard has always used:
    1. stages whose StageMaster.roles list the lead's role (+ stages where they are the owner designation);
    2. otherwise, stages whose roles match the roles of people on the lead's team.
    """
    stages = stages if stages is not None else active_stages(db)
    role = primary_role(user)
    scope = StageScope()
    for st in stages:
        roles = parse_stage_roles(st.roles)
        roles_lower = {r.lower() for r in roles}
        if role in roles_lower or stage_owner_matches(st, user):
            scope.stage_names.add(st.stage_name)
            scope.member_role_names.update(roles_lower)
    scope.member_role_names.discard(role)
    if scope.stage_names:
        return scope

    team_roles = {
        _norm(m.role or m.designation)
        for m in db.query(User).filter(User.team == user.team).all()
        if (m.role or m.designation)
    }
    for st in stages:
        roles_lower = {r.lower() for r in parse_stage_roles(st.roles)}
        if roles_lower & team_roles:
            scope.stage_names.add(st.stage_name)
            scope.member_role_names.update(roles_lower)
    scope.member_role_names.discard(role)
    return scope


def manager_scope(db: Session, user: User, stages: Optional[list[StageMaster]] = None) -> StageScope:
    stages = stages if stages is not None else active_stages(db)
    is_editorial = "editorial manager" in primary_role(user) or user.team == "Editorial Team"
    if not is_editorial or is_admin(user):
        return StageScope(stage_names={s.stage_name for s in stages}, all_stages=True)
    team_roles = {
        _norm(m.role or m.designation)
        for m in db.query(User).filter(User.team == "Editorial Team").all()
        if (m.role or m.designation)
    }
    scope = StageScope()
    for st in stages:
        roles_lower = {r.lower() for r in parse_stage_roles(st.roles)}
        if roles_lower & team_roles:
            scope.stage_names.add(st.stage_name)
            scope.member_role_names.update(roles_lower)
    return scope


def managed_scope(db: Session, user: User, stages: Optional[list[StageMaster]] = None) -> StageScope:
    """Stages this user may manage (assign, review, move on). Empty for plain employees."""
    if is_admin(user):
        stages = stages if stages is not None else active_stages(db)
        return StageScope(stage_names={s.stage_name for s in stages}, all_stages=True)
    kind = dashboard_role_type(user)
    level = get_user_access_level(user)
    if kind == "manager" or level == "Manager":
        return manager_scope(db, user, stages)
    if kind == "teamlead" or level == "TeamLead":
        return teamlead_scope(db, user, stages)
    # Employees who are the configured owner of a stage can still manage that stage.
    stages = stages if stages is not None else active_stages(db)
    return StageScope(stage_names={s.stage_name for s in stages if stage_owner_matches(s, user)})


def can_manage_stage(db: Session, user: Optional[User], stage_name: str, scope: Optional[StageScope] = None) -> bool:
    if not user:
        return False
    scope = scope or managed_scope(db, user)
    return scope.covers(stage_name)


# ── chapter visibility ────────────────────────────────────────────────────────
# Who can see a chapter (project page, chapter folder):
#   * view_all_chapters permission (Admin / Manager / TeamLead access level, PM roles) -> every chapter
#   * the stage owner / lead of the stage the chapter is in now                         -> those chapters
#   * everyone else (employees)                                                         -> only chapters assigned to them

def sees_all_chapters(user: Optional[User]) -> bool:
    from app.domains.auth.rbac_config import has_permission
    return bool(user) and has_permission(user, "view_all_chapters")


def can_view_chapter(db: Session, user: Optional[User], chapter) -> bool:
    if not user or chapter is None:
        return False
    if sees_all_chapters(user) or chapter.current_assignee_name == user.username:
        return True
    if (chapter.chapters or "").strip().lower().startswith("inputs"):
        from app.domains.projects.models import Project
        from app.services import ma_intake
        proj = db.query(Project).filter(Project.project_code == chapter.project).first()
        if proj and ma_intake.is_assigned_to_batch(db, proj, user.username):
            return True
    if bool(chapter.stage_name) and can_manage_row(db, user, chapter.stage_name, chapter.project,
                                                   getattr(chapter, "client", None)):
        return True
    return _has_open_inputs_manage_access(db, user, chapter.project, getattr(chapter, "client", None))


def _is_admin_role(user: User) -> bool:
    return "".join((user.role or "").lower().split()) == "admin" or is_admin(user)


def can_write_chapter(db: Session, user: Optional[User], chapter) -> bool:
    """Who may change a chapter's files while it sits in a stage: the assignee, the owner/lead of that stage,
    or Admin. Everyone else (PMs included) is read-only. Chapters outside the stage workflow (no stage and no
    assignee: legacy/virtual folders) keep today's behaviour."""
    if not user:
        return False
    if chapter is None:
        return True
    if not chapter.stage_name and not chapter.current_assignee_name:
        return True
    if chapter.current_assignee_name == user.username or _is_admin_role(user):
        return True
    if (chapter.chapters or "").strip().lower().startswith("inputs") and chapter.stage_name == "Manuscript Analysis":
        from app.domains.projects.models import Project
        from app.services import ma_intake
        proj = db.query(Project).filter(Project.project_code == chapter.project).first()
        if proj and ma_intake.is_assigned_to_batch(db, proj, user.username):
            return True
        return can_manage_row(db, user, chapter.stage_name, chapter.project, getattr(chapter, "client", None))
    return bool(chapter.stage_name) and leads_stage(db, user, chapter.stage_name, chapter.project)


def leads_stage(db: Session, user: User, stage_name: str, project_code: Optional[str] = None) -> bool:
    """Owner (Stage Master owner designation = user's role) or team lead of the stage. Unlike can_manage_stage this
    does NOT include managers/PMs who oversee every stage: they keep workflow rights but files stay read-only.
    On a per-project stage (owner = a PM role) the owner is only the chapter's project PM."""
    if owned_scope(db, user).covers(stage_name):
        stage = get_stage(db, stage_name)
        if restricted_to_own_projects(stage, user) and project_code is not None:
            return is_user_project_pm(db, user, project_code)
        return True
    if dashboard_role_type(user) == "teamlead" or get_user_access_level(user) == "TeamLead":
        return teamlead_scope(db, user).covers(stage_name)
    return False


def write_denied_message(db: Session, chapter) -> str:
    from app.domains.workflow.stage_service import chapter_label
    who = chapter.current_assignee_name
    if who:
        u = db.query(User).filter(User.username == who).first()
        name = (" ".join(p for p in ((u.first_name if u else None), (u.last_name if u else None)) if p)) or who
        held = f"is assigned to {name}" + (f" in {chapter.stage_name}" if chapter.stage_name else "")
    else:
        held = f"isn't assigned to anyone yet in {chapter.stage_name}"
    return (f"{chapter_label(chapter.chapters)} {held}. Only the assignee, the stage owner or Admin can change "
            f"its files; you can still view and download them.")


def ensure_can_write_chapter(db: Session, user: Optional[User], chapter) -> None:
    if not can_write_chapter(db, user, chapter):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"code": "CHAPTER_READ_ONLY", "message": write_denied_message(db, chapter)})
    # On hold (chapter or whole project): the chapter's files are frozen, except for the project's PM and Admin.
    from app.services import chapter_hold
    chapter_hold.ensure_not_frozen(db, chapter, user)


def ensure_can_write_file(db: Session, user: Optional[User], file_record) -> None:
    """For endpoints that change a file: resolve its chapter and apply can_write_chapter."""
    if file_record is None or not getattr(file_record, "chapter_id", None):
        return
    from app.domains.workflow.models import ChapterInfo
    ensure_can_write_chapter(db, user, db.get(ChapterInfo, file_record.chapter_id))


def ensure_can_write_file_id(db: Session, user: Optional[User], file_id: int) -> None:
    from app.models import File
    ensure_can_write_file(db, user, db.get(File, file_id))


def visible_stage_names(db: Session, user: User) -> Optional[set[str]]:
    """Stages whose chapters this user sees as a stage owner/lead; None = all stages."""
    scope = managed_scope(db, user)
    return None if scope.all_stages else set(scope.stage_names)


# ── FastAPI dependencies / guards ─────────────────────────────────────────────

def require_workflow_actor(user: Optional[User] = Depends(get_current_user_from_cookie)) -> User:
    """Any signed-in, active user. Finer checks happen per stage in the service layer."""
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in to change workflow data.")
    if getattr(user, "active_status", True) is False:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account is inactive.")
    return user


def require_admin_actor(user: User = Depends(require_workflow_actor)) -> User:
    if not is_admin(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only administrators can do this.")
    return user


def ensure_can_manage(db: Session, user: User, stage_names: Iterable[str]) -> None:
    scope = managed_scope(db, user)
    denied = sorted({s for s in stage_names if not scope.covers(s)})
    if denied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You don't manage the stage{'s' if len(denied) > 1 else ''}: {', '.join(denied)}.",
        )


# ── Project intake (Estimation Team) ────────────────────────────────────────────────────────────────────────────

def is_estimation_user(user: Optional[User]) -> bool:
    from app.services import project_intake
    return project_intake.is_estimation_user(user)


def can_edit_estimation_project(user: Optional[User], project) -> bool:
    """Estimation Manager: any Estimation Team project; Operator: own projects; both only until the PM sends the
    manuscript to MA. Admins always."""
    from app.services import project_intake
    return project_intake.can_edit_estimation_project(user, project)


def can_send_inputs(db: Session, user: Optional[User], project) -> bool:
    """Send the manuscript to MA / plan: the project's PM, an Admin, or a PM-level manager. Never the Estimation Team."""
    if not user or is_estimation_user(user):
        return False
    if is_admin(user) or is_user_project_pm(db, user, project.project_code):
        return True
    return primary_role(user) in MANAGER_ROLES


def can_edit_project_info(db: Session, user: Optional[User], project) -> bool:
    """Edit project information (everything except project code and client): the project's PM / Hybrid PM,
    any Estimation Manager, or an Admin. An Estimation Operator: their own project until hand-off."""
    from app.services import project_intake
    if not user:
        return False
    if is_admin(user) or project_intake.is_estimation_manager(user):
        return True
    if project_intake.is_estimation_user(user):
        return project_intake.can_edit_estimation_project(user, project)
    return is_user_project_pm(db, user, project.project_code)


def ensure_not_estimation(user: Optional[User], action: str = "do this") -> None:
    if is_estimation_user(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"The Estimation Team can't {action}; the project's PM does.")
