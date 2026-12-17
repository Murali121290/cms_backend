"""Workspace redesign: Hybrid PM rights on PM stages, per-client owners on stage infos, the project portfolio,
and team managers (a manager sees every stage of their team; several managers can share one team)."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail, WorkflowMaster

from tests.test_workspace_custody import _stage, _user, as_user  # noqa: F401  (fixtures)


@pytest.fixture()
def team_world(db_session):
    db = db_session
    _stage(db, "Alpha", '["Copyeditor"]', owner="Copyeditor")
    _stage(db, "Beta", '["Copyeditor"]', owner="Copyeditor")
    _stage(db, "Gamma", '["Copyeditor"]', owner="Project Manager")
    _stage(db, "Delta", '["Copyeditor"]', owner="Copyeditor")
    _stage(db, "Typeset", '["Compositor"]', owner="Production Manager")
    db.commit()
    db.execute(text("UPDATE stage_master SET owner_username='priya' WHERE stage_name='Alpha'"))
    db.execute(text("UPDATE stage_master SET owner_username='kumar' WHERE stage_name='Beta'"))
    db.execute(text("UPDATE stage_master SET owner_username='__project_pm__' WHERE stage_name='Gamma'"))
    db.execute(text("UPDATE stage_master SET owner_username='kumar', client_owners='{\"CX\": \"priya\"}' WHERE stage_name='Delta'"))
    db.execute(text("UPDATE stage_master SET owner_username='prodmgr' WHERE stage_name='Typeset'"))
    db.add(WorkflowMaster(workflow_name="WF", stage_name="Delta", next_stage="Typeset"))
    db.add(WorkflowMaster(workflow_name="WF", stage_name="Typeset", previous_stage="Delta"))
    people = {
        "priya": _user(db, "priya", "Copyeditor", first_name="Priya"),
        "kumar": _user(db, "kumar", "Copyeditor"),
        "ravi": _user(db, "ravi", "Project Manager", team="Project Management Team", access_level="Manager"),
        "hpm": _user(db, "hpm", "Project Manager", team="Project Management Team", access_level="Manager", first_name="Nandini"),
        "edmgr": _user(db, "edmgr", "Editorial Manager", access_level="Manager"),
        "prodmgr": _user(db, "prodmgr", "Production Manager", team="Production Team", access_level="Manager"),
        "prodmgr2": _user(db, "prodmgr2", "Production Manager", team="Production Team", access_level="Manager"),
        "comp": _user(db, "comp", "Compositor", team="Production Team"),
        "admin": _user(db, "boss", "Admin", access_level="Admin", team="Admin Team"),
    }
    db.add_all([Project(project_code="P1", project_manager="ravi", hybrid_project_manager="hpm", division_code="CA",
                        status="Active", project_title="Book One"),
                Project(project_code="P2", project_manager="ravi", division_code="CX", status="Active")])
    now = datetime.now(timezone.utc)
    rows = {}
    for proj in ("P1", "P2"):
        client = "CA" if proj == "P1" else "CX"
        for st in ("Alpha", "Beta", "Gamma", "Delta", "Typeset"):
            ch = f"{proj}-{st}"
            db.add(ChapterInfo(client=client, project=proj, chapters=ch, workflow="WF", stage_name=st, status="In-progress"))
            rows[(proj, st)] = StageDetail(client=client, project=proj, chapters=ch, stage_name=st, workflow="WF",
                                           planned_start_date=now - timedelta(days=3), planned_end_date=now + timedelta(days=2),
                                           stage_status="In-progress", custody_status="unassigned")
    # One completed row and one late row on P1.
    rows[("P1", "Alpha")].stage_status = "Completed"
    rows[("P1", "Alpha")].custody_status = "transitioned"
    rows[("P1", "Alpha")].actual_end_date = now - timedelta(days=1)
    rows[("P1", "Beta")].planned_end_date = now - timedelta(days=2)
    db.add_all(rows.values())
    db.commit()
    return {"db": db, **people}


def _data(client) -> dict:
    r = client.get("/api/v2/dashboard/workspaces")
    assert r.status_code == 200, r.text
    return r.json()


def _seen(data) -> set[tuple[str, str]]:
    return {(i["project"], i["stage_name"]) for i in (data.get("pipeline") or {}).get("items") or []}


def test_hybrid_pm_can_manage_pm_stage_of_their_project(team_world, as_user):
    data = _data(as_user(team_world["hpm"]))
    items = {(i["project"], i["stage_name"]): i for i in data["pipeline"]["items"]}
    assert ("P1", "Gamma") in items and ("P2", "Gamma") not in items
    assert items[("P1", "Gamma")]["can_manage"] is True
    assert items[("P1", "Gamma")]["hybrid_pm_username"] == "hpm"
    assert items[("P1", "Gamma")]["hybrid_pm_name"].startswith("Nandini")


def test_primary_pm_still_manages_pm_stage(team_world, as_user):
    items = {(i["project"], i["stage_name"]): i for i in _data(as_user(team_world["ravi"]))["pipeline"]["items"]}
    assert items[("P1", "Gamma")]["can_manage"] is True and items[("P2", "Gamma")]["can_manage"] is True


def test_stage_infos_expose_client_owners(team_world, as_user):
    stages = {s["stage_name"]: s for s in _data(as_user(team_world["admin"]))["pipeline"]["stages"]}
    assert stages["Delta"]["client_owners"] == {"CX": "Priya"}
    assert stages["Alpha"]["client_owners"] == {}


def test_project_portfolio_counts(team_world, as_user):
    data = _data(as_user(team_world["admin"]))
    projects = {p["code"]: p for p in data["pipeline"]["projects"]}
    assert set(projects) == {"P1", "P2"}
    p1 = projects["P1"]
    assert (p1["open_count"], p1["done_count"], p1["delayed_count"]) == (4, 1, 1)
    assert p1["title"] == "Book One" and p1["pm_username"] == "ravi" and p1["hpm_username"] == "hpm"
    assert (projects["P2"]["open_count"], projects["P2"]["done_count"]) == (5, 0)
    # Busiest first.
    assert [p["code"] for p in data["pipeline"]["projects"]] == ["P2", "P1"]


def test_admin_gets_every_team_for_the_team_filter(team_world, as_user):
    teams = {t["team"]: set(t["stage_names"]) for t in _data(as_user(team_world["admin"]))["pipeline"]["teams"]}
    # Gamma is per-project (PM) and left out; the seed's own editorial stages may be there too.
    assert {"Alpha", "Beta", "Delta"} <= teams["Editorial Team"] and "Gamma" not in teams["Editorial Team"]
    assert teams["Production Team"] == {"Typeset"}
    assert "Admin Team" not in teams


def test_editorial_manager_sees_every_editorial_team_stage(team_world, as_user):
    data = _data(as_user(team_world["edmgr"]))
    pipe = data["pipeline"]
    assert pipe["team_name"] == "Editorial Team"
    assert {"Alpha", "Beta", "Delta"} <= set(pipe["team_stage_names"]) and "Gamma" not in pipe["team_stage_names"]
    assert _seen(data) == {(p, s) for p in ("P1", "P2") for s in ("Alpha", "Beta", "Delta")}
    stages = {s["stage_name"]: s for s in pipe["stages"]}
    assert all(stages[s]["can_manage"] for s in ("Alpha", "Beta", "Delta"))


def test_production_managers_share_their_team(team_world, as_user):
    for who in ("prodmgr", "prodmgr2"):
        data = _data(as_user(team_world[who]))
        pipe = data["pipeline"]
        assert pipe["team_name"] == "Production Team"
        assert _seen(data) == {("P1", "Typeset"), ("P2", "Typeset")}      # not the editorial stages
        managers = {m["username"]: m["stage_names"] for m in pipe["team_managers"]}
        assert managers == {"prodmgr": ["Typeset"], "prodmgr2": []}


def test_incoming_lists_chapters_one_step_before_the_team(team_world, as_user):
    pipe = _data(as_user(team_world["prodmgr"]))["pipeline"]
    incoming = {(i["project"], i["stage_name"]): i for i in pipe["incoming"]}
    assert set(incoming) == {("P1", "Delta"), ("P2", "Delta")}
    assert all(i["can_manage"] is False and i["next_stage"] == "Typeset" for i in incoming.values())


def test_pm_is_not_a_team_manager(team_world, as_user):
    pipe = _data(as_user(team_world["ravi"]))["pipeline"]
    assert pipe["team_name"] is None and pipe["team_stage_names"] == [] and pipe["incoming"] == []
