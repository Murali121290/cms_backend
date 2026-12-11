"""Workspace shows each person only the stages mapped to them (Stage Management), every stage of the projects
they are PM / Hybrid PM of, and their own tasks. Only Admin sees everything."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail

from tests.test_workspace_custody import _stage, _user, as_user  # noqa: F401  (fixtures)


@pytest.fixture()
def scope_world(db_session):
    db = db_session
    _stage(db, "Alpha", '["Copyeditor"]', owner="Copyeditor")
    _stage(db, "Beta", '["Copyeditor"]', owner="Copyeditor")
    _stage(db, "Gamma", '["Copyeditor"]', owner="Project Manager")
    _stage(db, "Delta", '["Copyeditor"]', owner="Copyeditor")
    db.commit()
    db.execute(text("UPDATE stage_master SET owner_username='priya' WHERE stage_name='Alpha'"))
    db.execute(text("UPDATE stage_master SET owner_username='kumar' WHERE stage_name='Beta'"))
    db.execute(text("UPDATE stage_master SET owner_username='__project_pm__' WHERE stage_name='Gamma'"))
    db.execute(text("UPDATE stage_master SET owner_username='kumar', client_owners='{\"CX\": \"priya\"}' WHERE stage_name='Delta'"))
    people = {
        "priya": _user(db, "priya", "Copyeditor"),
        "kumar": _user(db, "kumar", "Copyeditor"),
        "worker": _user(db, "worker", "Copyeditor"),
        "ravi": _user(db, "ravi", "Project Manager", team="PM Team"),
        "sara": _user(db, "sara", "Project Manager", team="PM Team"),
        "lead": _user(db, "lead", "Team Lead - Editorial"),
        "admin": _user(db, "boss", "Admin", access_level="Admin"),
    }
    db.add_all([Project(project_code="P1", project_manager="ravi", division_code="CA", status="Active"),
                Project(project_code="P2", project_manager="sara", division_code="CX", status="Active")])
    now = datetime.now(timezone.utc)
    rows = {}
    for proj in ("P1", "P2"):
        client = "CA" if proj == "P1" else "CX"
        for st in ("Alpha", "Beta", "Gamma", "Delta"):
            ch = f"{proj}-{st}"
            db.add(ChapterInfo(client=client, project=proj, chapters=ch, workflow="WF", stage_name=st, status="In-progress"))
            rows[(proj, st)] = StageDetail(client=client, project=proj, chapters=ch, stage_name=st, workflow="WF",
                                           planned_start_date=now - timedelta(days=1), planned_end_date=now + timedelta(days=2),
                                           stage_status="In-progress", custody_status="unassigned")
    rows[("P2", "Beta")].assignee_name = "worker"
    db.add_all(rows.values())
    db.commit()
    return {"db": db, **people}


def _seen(client) -> tuple[dict, set[tuple[str, str]]]:
    r = client.get("/api/v2/dashboard/workspaces")
    assert r.status_code == 200, r.text
    data = r.json()
    items = (data.get("pipeline") or {}).get("items") or []
    return data, {(i["project"], i["stage_name"]) for i in items}


def test_stage_owner_sees_only_their_mapped_stages(scope_world, as_user):
    data, seen = _seen(as_user(scope_world["priya"]))
    # Alpha for every project; Delta only for client CX (P2), where she is the client's owner.
    assert seen == {("P1", "Alpha"), ("P2", "Alpha"), ("P2", "Delta")}
    assert {s["stage_name"] for s in data["pipeline"]["stages"]} == {"Alpha", "Delta"}

    _, seen = _seen(as_user(scope_world["kumar"]))
    assert seen == {("P1", "Beta"), ("P2", "Beta"), ("P1", "Delta")}


def test_pm_sees_mapped_stages_plus_their_projects(scope_world, as_user):
    data, seen = _seen(as_user(scope_world["ravi"]))
    assert data["manager_workspace"] is None                 # no longer the all-users manager board
    assert seen == {("P1", s) for s in ("Alpha", "Beta", "Gamma", "Delta")}
    _, seen = _seen(as_user(scope_world["sara"]))
    assert seen == {("P2", s) for s in ("Alpha", "Beta", "Gamma", "Delta")}


def test_nothing_mapped_gives_only_my_tasks(scope_world, as_user):
    data, seen = _seen(as_user(scope_world["lead"]))
    assert data["role"] == "user" and data["no_mapped_stages"] is True and not seen
    data, _ = _seen(as_user(scope_world["worker"]))
    assert [(a["project"], a["stage_name"]) for a in data["user_workspace"]["assignments"]] == [("P2", "Beta")]


def test_admin_still_sees_everything(scope_world, as_user):
    _, seen = _seen(as_user(scope_world["admin"]))
    assert len(seen) == 8
