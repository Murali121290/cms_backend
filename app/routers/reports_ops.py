"""/api/v2/reports/ops — the Operations report (Overview, Current Schedules, Daily Operations).

Overview / Daily: role-scoped on the server (see app.domains.reports.ops_lens).
Current Schedules: the same full data (all projects, all clients) for every signed-in user.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.models import User
from app.domains.reports import ops_lens, ops_service
from app.domains.reports.ops_service import ScheduleFilters
from app.domains.reports.schemas import LensesOut, OverviewOut, SchedulesOut
from app.domains.workflow import access
from app.utils.downloads import content_disposition

router = APIRouter(prefix="/reports/ops", tags=["Reports · Operations"])


@router.get("/lenses", response_model=LensesOut)
def list_lenses(db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    stages = access.active_stages(db)
    roles_team = ops_lens.role_team_map(db)
    own = ops_lens.lenses_for(db, user, stages=stages, roles_team=roles_team)
    is_admin = ops_lens.is_admin_user(user)
    previews = []
    if is_admin:
        previews = [{**o, "preview": True} for o in ops_lens.preview_options(db, stages, roles_team)]
    return {"username": user.username, "name": ops_lens.full_name(user), "is_admin": is_admin,
            "lenses": [ops_service._lens_out(l) for l in own], "previews": previews}


@router.get("/overview", response_model=OverviewOut)
def get_overview(lens: Optional[str] = None, as_user: Optional[str] = None, team: Optional[str] = None,
                 db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    ln, target = ops_lens.resolve_lens(db, user, lens, as_user, team)
    return ops_service.overview(db, ln, target)


@router.get("/summary")
def get_summary(db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    """The 4 numbers on the Reports dashboard card, for the user's first (widest) view."""
    ln, target = ops_lens.resolve_lens(db, user, None)
    data = ops_service.overview(db, ln, target)
    end = len(data["stages"])
    today = date.fromisoformat(data["today"])
    open_chs = [c for c in data["chapters"] if c["stage_index"] < end]

    def due_soon(c) -> bool:
        if not c["planned_end"]:
            return False
        n = (date.fromisoformat(c["planned_end"]) - today).days
        return 0 <= n <= 7

    return {"lens": ops_service._lens_out(ln),
            "projects": len({c["project"] for c in data["chapters"]}), "open_chapters": len(open_chs),
            "delayed": sum(1 for c in open_chs if c["status"] == ops_service.DELAYED),
            "due_7_days": sum(1 for c in open_chs if due_soon(c))}


def _filters(client: Optional[str] = None, project_type: Optional[str] = None, project_group: Optional[str] = None,
             project_status: list[str] = Query(default=[]), workflow: Optional[str] = None,
             stage: Optional[str] = None, due_status: Optional[str] = None, q: Optional[str] = None,
             chapter_status: Optional[str] = None, priority: Optional[str] = None,
             department: list[str] = Query(default=[]), not_allocated: bool = False,
             track: list[str] = Query(default=[]), include_trial: bool = False) -> ScheduleFilters:
    return ScheduleFilters(client=client or None, project_type=project_type or None, project_group=project_group or None,
                           project_status=[s for s in project_status if s], workflow=workflow or None,
                           stage=stage or None, due_status=due_status or None, q=(q or "").strip() or None,
                           chapter_status=chapter_status or None, priority=priority or None,
                           departments=[d for d in department if d], not_allocated=not_allocated,
                           tracks=[t.strip().lower() for t in track if t and t.strip()], include_trial=include_trial)


@router.get("/schedules", response_model=SchedulesOut)
def get_schedules(f: ScheduleFilters = Depends(_filters), page: int = 1, page_size: int = 100,
                  db: Session = Depends(database.get_db), user: User = Depends(access.require_workflow_actor)):
    return ops_service.schedules(db, user, f, page, page_size)


@router.get("/schedules/export.xlsx")
def export_schedules(f: ScheduleFilters = Depends(_filters), db: Session = Depends(database.get_db),
                     user: User = Depends(access.require_workflow_actor)):
    data = ops_service.schedules_xlsx(db, user, f)
    name = f"current_schedules_{date.today().isoformat()}.xlsx"
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": content_disposition(name)})
