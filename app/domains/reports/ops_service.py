"""Operations report data: projects, chapters, stages and people, scoped per lens on the server.

Chapters come from ChapterInfo (current stage / assignee / status / due / MSS pages / priority) joined with
StageDetail (one row per chapter per stage: assignee, planned / actual dates, delayed). Stage order = average
stage_level of the stage's rows, then Stage Master order.

Only rows inside the requested lens leave the server. Manager / stage-owner views get names only for their own
stages; operators get only their own chapters and their own name in the history.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.projects.models import Project
from app.domains.reports import ops_lens
from app.domains.reports.ops_lens import Lens, _norm, full_name
from app.domains.workflow import access
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster
from app.domains.workflow.stage_service import chapter_track, local_date, today_local

COMPLETED, DELAYED, HOLD, WAITING, IN_PROGRESS = "Completed", "Delayed", "Hold", "Waiting", "In progress"


@dataclass
class Stage:
    name: str
    short: str
    team: str
    owner: Optional[str]
    client_owners: list[str]
    workers: set[str] = field(default_factory=set)


@dataclass
class Chap:
    id: Optional[int]
    project: str
    chapter: str
    title: str
    client: str
    pm: Optional[str]
    hpm: Optional[str]
    si: int
    status: str
    assignee: Optional[str]
    qa: Optional[str]
    delay_days: int
    planned_start: Optional[date]
    planned_end: Optional[date]
    received: Optional[date]
    mss: int
    priority: str
    department: str
    history: list[Optional[str]]
    ends: dict[int, date]
    ptype: str
    pgroup: str
    pstatus: str
    workflow: str = ""
    track: str = "manuscript"   # manuscript | art | design | sample | intake | support (stage_service.chapter_track)
    trial: bool = False         # the project is a trial (sample job before the book is awarded)

    @property
    def production(self) -> bool:
        """Counts in production views (KPIs, delays, workload): not a sample, not on a trial project."""
        return not self.trial and self.track != "sample"


@dataclass
class World:
    today: date
    stages: list[Stage]
    projects: dict[str, Project]
    chapters: list[Chap]
    users: dict[str, User]
    roles_team: dict[str, str]
    wf_stages: dict[str, set[str]] = field(default_factory=dict)  # workflow -> stage names (Workflow Master + actual rows)

    @property
    def end(self) -> int:
        return len(self.stages)


DEFAULT_WORKFLOW = "Workflow1"  # column default on chapter / stage rows; means "not set"


def _wf(v: Optional[str]) -> str:
    v = (v or "").strip()
    return "" if v == DEFAULT_WORKFLOW else v


def _short(name: str) -> str:
    return "".join(w[0] for w in re.split(r"[\s\-/&]+", name) if w)[:4].upper()


def _d(v) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return local_date(v if v.tzinfo else v.replace(tzinfo=timezone.utc))
    if isinstance(v, date):
        return v
    return None


def _iso(v: Optional[date]) -> Optional[str]:
    return v.isoformat() if v else None


def _in_chunks(values: list[str], n: int = 900) -> Iterable[list[str]]:
    for i in range(0, len(values), n):
        yield values[i:i + n]


def load_world(db: Session, allowed: Optional[set[str]]) -> World:
    """Every chapter of the (non-deleted) projects in `allowed` (None = all projects)."""
    today = today_local()
    q = db.query(Project).filter(Project.is_deleted != True)  # noqa: E712
    projects = {p.project_code: p for p in q.all() if p.project_code and (allowed is None or p.project_code in allowed)}
    codes = list(projects)
    sds: list[StageDetail] = []
    cis: list[ChapterInfo] = []
    for chunk in _in_chunks(codes):
        sds += db.query(StageDetail).filter(StageDetail.project.in_(chunk)).all()
        cis += db.query(ChapterInfo).filter(ChapterInfo.project.in_(chunk)).all()
    users = {u.username: u for u in db.query(User).all()}
    roles_team = ops_lens.role_team_map(db)

    masters = db.query(StageMaster).order_by(StageMaster.id).all()
    m_by = {m.stage_name: m for m in masters}
    m_ix = {m.stage_name: i for i, m in enumerate(masters)}
    levels: dict[str, list[int]] = {}
    for r in sds:
        if r.stage_name:
            levels.setdefault(r.stage_name, []).append(r.stage_level if r.stage_level is not None else 99)
    for c in cis:
        if c.stage_name and c.stage_name not in levels:
            levels[c.stage_name] = [c.stage_level if c.stage_level is not None else 99]
    names = sorted(levels, key=lambda n: (sum(levels[n]) / len(levels[n]), m_ix.get(n, 999), n))
    stages: list[Stage] = []
    for n in names:
        m = m_by.get(n)
        roles = access.parse_stage_roles(m.roles) if m else []
        team = next((roles_team[_norm(r)] for r in roles if roles_team.get(_norm(r))), "") or \
            (roles_team.get(_norm(m.owner_designation), "") if m else "")
        stages.append(Stage(name=n, short=_short(n), team=team, owner=(m.owner_username or None) if m else None,
                            client_owners=list(access.stage_client_owners(m).values()) if m else []))
    s_ix = {s.name: i for i, s in enumerate(stages)}
    end = len(stages)

    def dept(u: Optional[str]) -> str:
        usr = users.get(u) if u else None
        if not usr:
            return ""
        return (usr.team or "").strip() or roles_team.get(_norm(usr.role), "")

    rows_by: dict[tuple, dict[str, StageDetail]] = {}
    keys: dict[tuple, Optional[ChapterInfo]] = {}
    for r in sds:
        k = (r.project, r.chapters)
        rows_by.setdefault(k, {})[r.stage_name] = r
        keys.setdefault(k, None)
        if r.assignee_name and r.stage_name in s_ix:
            stages[s_ix[r.stage_name]].workers.add(r.assignee_name)
    for c in cis:
        keys[(c.project, c.chapters)] = c

    wf_stages: dict[str, set[str]] = {}
    for m in db.query(WorkflowMaster).filter(WorkflowMaster.active_status == True).all():  # noqa: E712
        if _wf(m.workflow_name) and m.stage_name:
            wf_stages.setdefault(_wf(m.workflow_name), set()).add(m.stage_name)
    for r in sds:
        if _wf(r.workflow) and r.stage_name:
            wf_stages.setdefault(_wf(r.workflow), set()).add(r.stage_name)

    chapters: list[Chap] = []
    for (code, chn), ci in keys.items():
        if not end:
            break
        p = projects[code]
        rows = rows_by.get((code, chn), {})
        cur = ci.stage_name if ci else None
        if not cur:
            open_rows = sorted((r for r in rows.values() if not re.search("complet", (r.stage_status or ""), re.I)),
                               key=lambda r: s_ix.get(r.stage_name, 999))
            cur = open_rows[0].stage_name if open_rows else None
        stat = _norm(ci.status if ci else "")
        done = bool(re.search(r"complet|deliver", stat)) or (not cur and bool(rows))
        si = end if done else s_ix.get(cur, 0) if cur else 0
        sd = rows.get(stages[si].name) if si < end else None
        history = [((rows[s.name].assignee_name or "") if (i < si and s.name in rows) else None)
                   for i, s in enumerate(stages)]
        ends = {s_ix[r.stage_name]: _d(r.actual_end_date) for r in rows.values()
                if r.actual_end_date and r.stage_name in s_ix}
        assignee = ((ci.current_assignee_name if ci else None) or (sd.assignee_name if sd else None)) if si < end else None
        pe = _d(sd.planned_end_date) if sd and sd.planned_end_date else _d(ci.due_date if ci else None)
        ps = _d(sd.planned_start_date) if sd else None
        status, dd = COMPLETED, 0
        if si < end:
            if "hold" in stat or "query" in stat:
                status = HOLD
            elif (sd and sd.delayed) or (pe and pe < today):
                status, dd = DELAYED, (sd.delay_days if sd and sd.delay_days else ((today - pe).days if pe else 0))
            elif not assignee:
                status = WAITING
            else:
                status = IN_PROGRESS
        first = next(iter(rows.values()), None)
        received = _d(ci.created_at) if ci else (_d(first.created_at) if first else None)
        workflow = (_wf(ci.workflow) if ci else "") or next((_wf(r.workflow) for r in rows.values() if _wf(r.workflow)), "") \
            or _wf(p.workflow_name)
        if workflow and cur:
            wf_stages.setdefault(workflow, set()).add(cur)
        chapters.append(Chap(
            id=ci.id if ci else None, project=code, chapter=chn, title=(ci.chapter_title if ci else "") or "",
            client=p.client_name or (ci.client if ci else "") or (first.client if first else "") or "",
            pm=p.project_manager or (ci.project_manager_name if ci else None), hpm=p.hybrid_project_manager,
            si=si, status=status, assignee=assignee, qa=(sd.qa_assignee if sd else None), delay_days=dd or 0,
            planned_start=ps, planned_end=pe, received=received, mss=int((ci.manuscript_pages if ci else 0) or 0),
            priority=(ci.priority if ci else "") or "", department=dept(assignee), history=history, ends=ends,
            ptype=p.project_type or "", pgroup=p.category or "", pstatus=p.status or "", workflow=workflow,
            track=chapter_track(chn), trial=(getattr(p, "kind", None) or "production") == "trial"))
    chapters.sort(key=lambda c: (c.project, _natural(c.chapter)))
    return World(today=today, stages=stages, projects=projects, chapters=chapters, users=users, roles_team=roles_team,
                 wf_stages=wf_stages)


def _natural(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


# ── serialisation helpers ────────────────────────────────────────────────────

def _chapter_out(c: Chap, history: Optional[list[Optional[str]]] = None) -> dict:
    return {"id": c.id, "project": c.project, "chapter": c.chapter, "title": c.title, "client": c.client,
            "pm": c.pm, "hybrid_pm": c.hpm, "stage_index": c.si, "status": c.status, "assignee": c.assignee,
            "delay_days": c.delay_days, "planned_start": _iso(c.planned_start), "planned_end": _iso(c.planned_end),
            "received": _iso(c.received), "mss_pages": c.mss, "priority": c.priority, "department": c.department,
            "project_type": c.ptype, "project_group": c.pgroup, "project_status": c.pstatus, "workflow": c.workflow,
            "track": c.track, "trial": c.trial,
            "history": c.history if history is None else history,
            "ends": {str(i): d.isoformat() for i, d in c.ends.items() if d}}


def _stage_out(w: World, i: int, in_scope: bool, workers: bool) -> dict:
    s = w.stages[i]
    return {"index": i, "name": s.name, "short": s.short, "team": s.team, "owner": s.owner, "in_scope": in_scope,
            "workers": sorted(s.workers) if workers else []}


def _people(w: World, names: Iterable[Optional[str]]) -> dict:
    out = {}
    for u in names:
        if not u or u in out or u == access.PROJECT_PM_OWNER:
            continue
        usr = w.users.get(u)
        out[u] = {"name": full_name(usr) or u, "role": (usr.role or "") if usr else "",
                  "team": ((usr.team or "").strip() or w.roles_team.get(_norm(usr.role), "")) if usr else ""}
    return out


def _project_out(w: World, code: str, with_aggregates: bool, by_code: dict[str, list[Chap]]) -> dict:
    p = w.projects[code]
    out = {"code": code, "title": p.project_title or "", "client": p.client_name or "", "pm": p.project_manager,
           "hybrid_pm": p.hybrid_project_manager, "due_date": _iso(_d(p.due_date)), "project_type": p.project_type or "",
           "project_group": p.category or "", "project_status": p.status or ""}
    if with_aggregates:
        chs = by_code.get(code, [])
        by_stage: dict[str, int] = {}
        for c in chs:
            by_stage[str(c.si)] = by_stage.get(str(c.si), 0) + 1
        out.update(total=len(chs), done=sum(1 for c in chs if c.si == w.end),
                   delayed=sum(1 for c in chs if c.status == DELAYED), by_stage=by_stage)
    return out


def _lens_out(lens: Lens) -> dict:
    return {"lens": lens.kind, "as_user": lens.username, "team": lens.team, "label": lens.label, "preview": lens.preview}


# ── Operations Overview / Daily (role-scoped) ────────────────────────────────

def overview(db: Session, lens: Lens, target: User) -> dict:
    w = load_world(db, ops_lens.allowed_project_codes(db, target))
    # Production only: samples and trial projects don't count in KPIs, delays or workload.
    w.chapters = [c for c in w.chapters if c.production]
    w.projects = {k: p for k, p in w.projects.items() if (getattr(p, "kind", None) or "production") != "trial"}
    end, u = w.end, target.username
    by_code: dict[str, list[Chap]] = {}
    for c in w.chapters:
        by_code.setdefault(c.project, []).append(c)
    stage_ix = {s.name: i for i, s in enumerate(w.stages)}
    scoped_stages = {stage_ix[n] for n in lens.stage_names if n in stage_ix}

    if lens.kind in ("exec", "senior"):
        chs, in_scope, names_ok = w.chapters, set(range(end)), lambda i: True
    elif lens.kind == "pm":
        chs = [c for c in w.chapters if c.project in lens.project_codes]
        in_scope, names_ok = set(range(end)), lambda i: True
    elif lens.kind in ("manager", "owner"):
        chs = [c for c in w.chapters if c.si in scoped_stages]
        in_scope, names_ok = scoped_stages, (lambda i: i in scoped_stages)
    else:  # operator
        chs = [c for c in w.chapters if c.si < end and (c.assignee == u or c.qa == u)]
        in_scope = {c.si for c in chs}
        names_ok = lambda i: False  # noqa: E731

    out_chs = []
    for c in chs:
        if lens.kind == "operator":
            hist = [(h if h == u else ("" if h is not None else None)) for h in c.history]
        elif lens.kind in ("manager", "owner"):
            hist = [(h if (h is None or names_ok(i)) else "") for i, h in enumerate(c.history)]
        else:
            hist = None
        out_chs.append(_chapter_out(c, hist))

    codes = sorted({c.project for c in chs})
    projects = [_project_out(w, code, lens.kind != "operator", by_code) for code in codes]

    # people in scope
    if lens.kind in ("exec", "senior"):
        scope_people = sorted({c.assignee for c in chs if c.assignee} | {x for s in w.stages for x in s.workers})
    elif lens.kind == "pm":
        scope_people = sorted({c.assignee for c in chs if c.assignee})
    elif lens.kind == "manager":
        tkey = _norm(lens.team)
        scope_people = sorted(x for x, usr in w.users.items() if usr.active_status and _norm(usr.team) == tkey
                              or (usr.active_status and not (usr.team or "").strip()
                                  and _norm(w.roles_team.get(_norm(usr.role), "")) == tkey))
    elif lens.kind == "owner":
        scope_people = sorted({x for i in scoped_stages for x in w.stages[i].workers} | {c.assignee for c in chs if c.assignee})
    else:
        scope_people = [u]

    stage_totals = None
    if lens.kind in ("manager", "owner"):
        stage_totals = [{"total": 0, "delayed": 0, "waiting": 0, "hold": 0} for _ in range(end)]
        for c in w.chapters:
            if c.si < end:
                t = stage_totals[c.si]
                t["total"] += 1
                t["delayed"] += c.status == DELAYED
                t["waiting"] += c.status == WAITING
                t["hold"] += c.status == HOLD

    # Stage steps finished per day in the lens's own stages (counts only): chapters that already moved on are not
    # sent to manager / owner views, so Daily Operations needs these to count "completed that day".
    stage_completions = None
    if lens.kind in ("manager", "owner"):
        stage_completions = {}
        for c in w.chapters:
            for i, d in c.ends.items():
                if i in scoped_stages and d and (w.today - d).days <= 90:
                    day = stage_completions.setdefault(str(i), {})
                    day[d.isoformat()] = day.get(d.isoformat(), 0) + 1

    workers_ok = lens.kind != "operator"
    stages = [_stage_out(w, i, i in in_scope, workers_ok and (lens.kind in ("exec", "senior", "pm") or i in scoped_stages))
              for i in range(end)]
    referenced = set(scope_people)
    for c in out_chs:
        referenced.update([c["assignee"], c["pm"], c["hybrid_pm"]])
        referenced.update(h for h in c["history"] if h)
    for p in projects:
        referenced.update([p["pm"], p["hybrid_pm"]])
    for s in stages:
        referenced.add(s["owner"])
        referenced.update(s["workers"])
    return {"lens": _lens_out(lens), "viewer": u, "today": w.today.isoformat(), "stages": stages,
            "stage_totals": stage_totals, "stage_completions": stage_completions, "projects": projects, "chapters": out_chs,
            "people": _people(w, referenced), "scope_people": scope_people}


# ── Current Schedules (same full data for every signed-in user) ──────────────

@dataclass
class ScheduleFilters:
    client: Optional[str] = None
    project_type: Optional[str] = None
    project_group: Optional[str] = None
    project_status: list[str] = field(default_factory=list)
    workflow: Optional[str] = None
    stage: Optional[str] = None            # stage name, or "Completed"
    due_status: Optional[str] = None       # overdue | today | week | future | done
    q: Optional[str] = None
    chapter_status: Optional[str] = None
    priority: Optional[str] = None
    departments: list[str] = field(default_factory=list)  # assignee's team, or the team of the chapter's current stage
    not_allocated: bool = False
    # Track filter: empty = production tracks (everything except Sample). Trial projects only with include_trial.
    tracks: list[str] = field(default_factory=list)
    include_trial: bool = False


def _match(w: World, c: Chap, f: ScheduleFilters) -> bool:
    end = w.end
    if c.trial and not f.include_trial:
        return False
    if f.tracks:
        if c.track not in f.tracks:
            return False
    elif c.track == "sample":
        return False
    if f.not_allocated:
        return c.si < end and not c.department
    if f.client and c.client != f.client:
        return False
    if f.project_type and c.ptype != f.project_type:
        return False
    if f.project_group and c.pgroup != f.project_group:
        return False
    if f.project_status and c.pstatus not in f.project_status:
        return False
    if f.workflow and c.workflow != f.workflow:
        return False
    if f.stage:
        if f.stage == COMPLETED:
            if c.si != end:
                return False
        elif c.si >= end or w.stages[c.si].name != f.stage:
            return False
    if f.due_status:
        d = (c.planned_end - w.today).days if c.planned_end else None
        ok = {"overdue": c.si < end and d is not None and d < 0, "today": c.si < end and d == 0,
              "week": c.si < end and d is not None and 0 <= d <= 7, "future": c.si < end and d is not None and d > 7,
              "done": c.si == end}.get(f.due_status, True)
        if not ok:
            return False
    if f.chapter_status and c.status != f.chapter_status:
        return False
    if f.q:
        title = w.projects[c.project].project_title or ""
        if f.q.lower() not in f"{c.project} {title}".lower():
            return False
    if f.priority and c.priority != f.priority:
        return False
    if f.departments and c.department not in f.departments and \
            not (c.si < end and w.stages[c.si].team in f.departments):
        return False
    return True


def _cascade(w: World) -> dict:
    """What the filter form needs to narrow its lists: client / project → workflow → stage → team."""
    wfs: dict[str, set[str]] = {}
    stage_teams: dict[str, set[str]] = {s.name: ({s.team} if s.team else set()) for s in w.stages}
    for c in w.chapters:
        if c.workflow:
            wfs.setdefault(c.project, set()).add(c.workflow)
        if c.si < w.end and c.department:
            stage_teams[w.stages[c.si].name].add(c.department)
    known = {s.name for s in w.stages}
    used = {wf for v in wfs.values() for wf in v}
    return {
        "projects": [{"code": code, "title": p.project_title or "", "client": p.client_name or "",
                      "workflows": sorted(wfs.get(code, set()))}
                     for code, p in sorted(w.projects.items())],
        "workflow_stages": {wf: [s.name for s in w.stages if s.name in w.wf_stages.get(wf, set()) & known]
                            for wf in sorted(used)},
        "stage_teams": {k: sorted(v) for k, v in stage_teams.items()},
    }


def schedules_rows(db: Session, viewer: User, f: ScheduleFilters) -> tuple[World, list[Chap]]:
    # Open to every signed-in user: all projects and all clients, no client-access limit.
    w = load_world(db, None)
    return w, [c for c in w.chapters if _match(w, c, f)]


def schedules(db: Session, viewer: User, f: ScheduleFilters, page: int = 1, page_size: int = 100) -> dict:
    w, rows = schedules_rows(db, viewer, f)
    end = w.end
    summary: dict[int, list[int]] = {}
    for c in rows:
        s = summary.setdefault(c.si, [0, 0])
        s[0] += 1
        s[1] += c.mss
    summ = [{"index": i, "name": w.stages[i].name, "chapters": v[0], "mss_pages": v[1]}
            for i, v in sorted(summary.items()) if i < end]
    uniq = lambda vals: sorted({v for v in vals if v})  # noqa: E731
    known_status = {"Active", "Planning", "Hold"}
    options = {"clients": uniq(c.client for c in w.chapters),
               "project_types": uniq(c.ptype for c in w.chapters),
               "project_groups": uniq(c.pgroup for c in w.chapters),
               "project_statuses": [s for s in uniq([*(p.status for p in w.projects.values()), *known_status]) if s.strip().lower() not in ("completed", "complete")],
               "stages": [s.name for s in w.stages],
               "priorities": uniq(c.priority for c in w.chapters),
               "departments": uniq([*(c.department for c in w.chapters), *(s.team for s in w.stages)]),
               "workflows": uniq(c.workflow for c in w.chapters),
               "tracks": [t for t in ("manuscript", "art", "design", "cover", "sample") if any(c.track == t for c in w.chapters)],
               "has_trial": any(c.trial for c in w.chapters),
               **_cascade(w)}
    rows = sorted(
        (c for c in rows if str(c.status or "").strip().lower() not in ("completed", "complete")),
        key=lambda c: ((c.client or "").lower(), (c.project or "").lower()),
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 1000))
    chunk = rows[(page - 1) * page_size: page * page_size]
    refs = set()
    for c in chunk:
        refs.update([c.assignee, c.pm])
    for s in w.stages:
        refs.add(s.owner)
    return {"today": w.today.isoformat(), "total": len(rows), "total_mss_pages": sum(c.mss for c in rows),
            "page": page, "page_size": page_size, "summary": summ, "options": options,
            "stages": [_stage_out(w, i, True, False) for i in range(end)],
            "rows": [{**_chapter_out(c), "project_due_date": _iso(_d(getattr(w.projects.get(c.project), "due_date", None)))} for c in chunk], "people": _people(w, refs)}


EXPORT_HEAD = ["Client", "Project", "Received Date", "Project Manager", "Chapter Title", "Priority", "Stage", "Assignee",
               "Planned Start Date", "Planned Completion Date", "MSS Pages", "Project Type", "Project Group",
               "Project Status", "Chapter Status", "Printer Date"]


def schedules_xlsx(db: Session, viewer: User, f: ScheduleFilters) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    w, rows = schedules_rows(db, viewer, f)
    rows = sorted(
        (c for c in rows if str(c.status or "").strip().lower() not in ("completed", "complete")),
        key=lambda c: ((c.client or "").lower(), (c.project or "").lower()),
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Current Schedules"
    ws.append(EXPORT_HEAD)
    ws.row_dimensions[1].height = 28
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
    def _dmy(val: str | None) -> str:
        if not val:
            return ""
        parts = str(val).split("T")[0].split("-")
        return f"{parts[2]}-{parts[1]}-{parts[0]}" if len(parts) == 3 and len(parts[0]) == 4 else str(val)

    for c in rows:
        usr = w.users.get(c.assignee) if c.assignee else None
        pm_usr = w.users.get(c.pm) if c.pm else None
        raw_status = "Waiting for allocation" if str(c.status or "").strip().lower() == "waiting" else c.status
        status_val = f"Delay ({c.delay_days}d)" if c.delay_days else raw_status
        printer_date = _dmy(_iso(_d(getattr(w.projects.get(c.project), "due_date", None))))
        ws.append([c.client, c.project, _dmy(c.received), full_name(pm_usr) or (c.pm or ""), c.title, c.priority,
                   w.stages[c.si].name if c.si < w.end else COMPLETED, full_name(usr) or (c.assignee or ""),
                   _dmy(c.planned_start), _dmy(c.planned_end), c.mss, c.ptype, c.pgroup, c.pstatus,
                   status_val, printer_date])
    for col, width in zip("ABCDEFGHIJKLMNOP", (22, 14, 28, 14, 20, 14, 10, 20, 20, 14, 16, 10, 12, 18, 14, 22)):
        ws.column_dimensions[col].width = width
    status_col = EXPORT_HEAD.index("Chapter Status") + 1
    delay_fill = PatternFill(start_color="FECACA", end_color="FECACA", fill_type="solid")
    delay_font = Font(bold=True, color="991B1B")
    center_cols = {EXPORT_HEAD.index("MSS Pages") + 1}
    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    grid_side = Side(style="thin", color="CBD5E1")
    grid_border = Border(left=grid_side, right=grid_side, top=grid_side, bottom=grid_side)
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=1, max_col=len(EXPORT_HEAD)):
        for cell in row:
            cell.border = grid_border
            if cell.row > 1:
                cell.alignment = align_center if cell.column in center_cols else align_left
                if cell.column == status_col and str(cell.value or "").strip().lower().startswith(("delay", "delayed")):
                    cell.fill = delay_fill
                    cell.font = delay_font
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
