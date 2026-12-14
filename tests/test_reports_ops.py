"""Operations report (/api/v2/reports/ops): role-scoped Overview, open-to-all Current Schedules, admin preview."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import models
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, RolesMaster, StageDetail

NOW = datetime.now(timezone.utc)


def _stage(db, name, roles, owner_username=None, level=1):
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, owner_username, active_status) "
                    "VALUES (:n, :n, :r, :o, 1)"), {"n": name, "r": roles, "o": owner_username})


def _user(db, username, role, team, access=("CUP", "OUP"), **kw):
    u = models.User(username=username, email=f"{username}@example.com", password_hash="x", role=role, team=team,
                    first_name=username.title(), customer_access=list(access), **kw)
    db.add(u)
    return u


@pytest.fixture()
def ops(db_session):
    db = db_session
    _stage(db, "Copyediting", '["Copyeditor"]', owner_username="ce_owner")
    _stage(db, "Typesetting", '["Compositor"]', owner_username="ts_owner")
    _stage(db, "Delivery", '["Project Manager"]', owner_username="__project_pm__")
    for name, team in [("Copyeditor", "Editorial"), ("Editorial Manager", "Editorial"), ("Compositor", "Production"),
                       ("Project Manager", "Project Management"), ("CEO", "Leadership")]:
        db.add(RolesMaster(role_name=name, team=team))
    people = {
        "admin": _user(db, "boss", "Admin", "Admin", access=(), access_level="Admin"),
        "ceo": _user(db, "ceo", "CEO", "Leadership"),
        "pm_a": _user(db, "pm_a", "Project Manager", "Project Management"),
        "pm_b": _user(db, "pm_b", "Project Manager", "Project Management"),
        "ed_mgr": _user(db, "ed_mgr", "Editorial Manager", "Editorial"),
        "ce_owner": _user(db, "ce_owner", "Copyeditor", "Editorial"),
        "ts_owner": _user(db, "ts_owner", "Compositor", "Production"),
        "kavya": _user(db, "kavya", "Copyeditor", "Editorial"),
        "bala": _user(db, "bala", "Compositor", "Production"),
        "oup_only": _user(db, "oup_only", "Copyeditor", "Editorial", access=("OUP",)),
        "no_access": _user(db, "no_access", "Copyeditor", "Editorial", access=()),
    }
    db.commit()
    db.add_all([
        Project(project_code="PA", project_title="Book A", client_name="CUP", division_code="CUP", project_manager="pm_a",
                status="Active", project_type="Book", category="STM", actual_pages=0),
        Project(project_code="PB", project_title="Book B", client_name="OUP", division_code="OUP", project_manager="pm_b",
                status="Hold", project_type="Journal", category="Law", actual_pages=0),
        Project(project_code="PX", project_title="Deleted", client_name="CUP", division_code="CUP", project_manager="pm_a",
                status="Active", actual_pages=0, is_deleted=True),
    ])

    def chapter(project, ch, stage, assignee, history, client, pm, delayed=False, status="In-progress", pages=20):
        wf = "WF-A" if project == "PA" else "WF-B"
        db.add(ChapterInfo(client=client, project=project, chapters=ch, stage_name=stage, current_assignee_name=assignee,
                           status=status, manuscript_pages=pages, project_manager_name=pm, stage_level=1))
        for lvl, (st, who) in enumerate(history, start=1):
            db.add(StageDetail(client=client, project=project, chapters=ch, stage_name=st, stage_level=lvl, workflow=wf,
                               assignee_name=who, stage_status="Completed", actual_start_date=NOW - timedelta(days=5),
                               actual_end_date=NOW - timedelta(days=1), planned_start_date=NOW - timedelta(days=6),
                               planned_end_date=NOW - timedelta(days=1)))
        if stage:
            lvl = len(history) + 1
            db.add(StageDetail(client=client, project=project, chapters=ch, stage_name=stage, stage_level=lvl, workflow=wf,
                               assignee_name=assignee, stage_status="In-progress", delayed=delayed, delay_days=3 if delayed else None,
                               planned_start_date=NOW - timedelta(days=1), planned_end_date=NOW + timedelta(days=3)))

    chapter("PA", "Ch01", "Copyediting", "kavya", [], "CUP", "pm_a")
    chapter("PA", "Ch02", "Typesetting", "bala", [("Copyediting", "kavya")], "CUP", "pm_a", delayed=True)
    chapter("PA", "Ch03", "Copyediting", None, [], "CUP", "pm_a")
    chapter("PB", "Ch01", "Typesetting", "bala", [("Copyediting", "kavya")], "OUP", "pm_b")
    chapter("PB", "Ch02", None, None, [("Copyediting", "kavya"), ("Typesetting", "bala"), ("Delivery", "pm_b")], "OUP", "pm_b",
            status="Completed")
    chapter("PX", "Ch01", "Copyediting", "kavya", [], "CUP", "pm_a")
    db.commit()
    return {"db": db, **people}


@pytest.fixture()
def as_user(auth_cookie_client):
    return lambda u: auth_cookie_client(u)


def _ov(client, **params):
    r = client.get("/api/v2/reports/ops/overview", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _keys(payload):
    return {(c["project"], c["chapter"]) for c in payload["chapters"]}


def test_requires_login(client):
    assert client.get("/api/v2/reports/ops/overview").status_code == 401
    assert client.get("/api/v2/reports/ops/schedules").status_code == 401


def test_lenses_per_person(ops, as_user):
    kinds = lambda u: [l["lens"] for l in as_user(ops[u]).get("/api/v2/reports/ops/lenses").json()["lenses"]]  # noqa: E731
    assert kinds("admin")[0] == "exec"
    assert kinds("ceo")[0] == "exec"
    assert "pm" in kinds("pm_a")
    assert "manager" in kinds("ed_mgr")
    assert "owner" in kinds("ce_owner")
    assert kinds("kavya") == ["operator"]
    # PeopleHub: role stays generic, designation carries CEO / COO
    ph = _user(ops["db"], "ph_coo", "Employee", "Leadership", designation="Chief Operating Officer")
    ops["db"].commit()
    assert as_user(ph).get("/api/v2/reports/ops/lenses").json()["lenses"][0]["lens"] == "exec"
    assert len(_ov(as_user(ph))["chapters"]) == 5
    admin = as_user(ops["admin"]).get("/api/v2/reports/ops/lenses").json()
    assert admin["is_admin"] and any(p["lens"] == "pm" and p["as_user"] == "pm_b" for p in admin["previews"])
    assert as_user(ops["kavya"]).get("/api/v2/reports/ops/lenses").json()["previews"] == []


def test_exec_sees_whole_company_but_not_deleted_projects(ops, as_user):
    p = _ov(as_user(ops["admin"]))
    assert _keys(p) == {("PA", "Ch01"), ("PA", "Ch02"), ("PA", "Ch03"), ("PB", "Ch01"), ("PB", "Ch02")}
    assert [s["name"] for s in p["stages"]] == ["Copyediting", "Typesetting", "Delivery"]
    by = {(c["project"], c["chapter"]): c for c in p["chapters"]}
    assert by[("PA", "Ch02")]["status"] == "Delayed" and by[("PA", "Ch03")]["status"] == "Waiting"
    assert by[("PB", "Ch02")]["status"] == "Completed" and by[("PB", "Ch02")]["stage_index"] == 3
    assert by[("PA", "Ch02")]["history"][0] == "kavya"


def test_pm_sees_only_own_projects(ops, as_user):
    p = _ov(as_user(ops["pm_a"]), lens="pm")
    assert {k[0] for k in _keys(p)} == {"PA"}
    assert {x["code"] for x in p["projects"]} == {"PA"}
    assert "pm_b" not in p["people"] or all(c["pm"] != "pm_b" for c in p["chapters"])


def test_stage_owner_sees_own_stage_and_names_are_masked_elsewhere(ops, as_user):
    p = _ov(as_user(ops["ts_owner"]), lens="owner")
    assert _keys(p) == {("PA", "Ch02"), ("PB", "Ch01")}
    for c in p["chapters"]:
        assert c["history"][0] == ""             # Copyediting done, but who did it is hidden
    assert p["stage_totals"][0]["total"] == 2    # counts only for other stages
    assert "kavya" not in p["people"]


def test_manager_sees_team_stages_and_people(ops, as_user):
    p = _ov(as_user(ops["ed_mgr"]), lens="manager")
    assert _keys(p) == {("PA", "Ch01"), ("PA", "Ch03")}
    assert set(p["scope_people"]) >= {"kavya", "ce_owner"} and "bala" not in p["scope_people"]


def test_operator_sees_only_own_chapters_and_no_project_aggregates(ops, as_user):
    p = _ov(as_user(ops["kavya"]))
    assert _keys(p) == {("PA", "Ch01")}
    assert p["projects"][0]["total"] is None
    assert p["scope_people"] == ["kavya"]


def test_client_access_limits_every_lens(ops, as_user):
    p = _ov(as_user(ops["oup_only"]), lens="operator")
    assert _keys(p) == set()



def test_lens_not_held_and_preview_rules(ops, as_user):
    kavya = as_user(ops["kavya"])
    assert kavya.get("/api/v2/reports/ops/overview", params={"lens": "pm"}).status_code == 403
    assert kavya.get("/api/v2/reports/ops/overview", params={"lens": "operator", "as_user": "bala"}).status_code == 403
    admin = as_user(ops["admin"])
    p = _ov(admin, lens="pm", as_user="pm_b")
    assert {k[0] for k in _keys(p)} == {"PB"} and p["lens"]["preview"] is True
    p = _ov(admin, lens="manager", team="Production")
    assert _keys(p) == {("PA", "Ch02"), ("PB", "Ch01")}
    assert admin.get("/api/v2/reports/ops/overview", params={"lens": "pm", "as_user": "kavya"}).status_code == 400


def test_summary_card_numbers(ops, as_user):
    s = as_user(ops["admin"]).get("/api/v2/reports/ops/summary").json()
    assert s["lens"]["lens"] == "exec"
    assert (s["projects"], s["open_chapters"], s["delayed"]) == (2, 4, 1)
    assert as_user(ops["kavya"]).get("/api/v2/reports/ops/summary").json()["open_chapters"] == 1


def test_stage_owner_gets_completion_counts_for_own_stage_only(ops, as_user):
    p = _ov(as_user(ops["ce_owner"]), lens="owner")
    assert set(p["stage_completions"]) == {"0"}            # Copyediting only
    assert sum(p["stage_completions"]["0"].values()) == 3  # PA Ch02, PB Ch01, PB Ch02 finished Copyediting
    assert _ov(as_user(ops["admin"]))["stage_completions"] is None


def test_current_schedules_same_full_data_for_everyone(ops, as_user):
    rows = lambda u: [(r["project"], r["chapter"], r["assignee"]) for r in  # noqa: E731
                      as_user(ops[u]).get("/api/v2/reports/ops/schedules").json()["rows"]]
    assert rows("kavya") == rows("pm_a") == rows("ts_owner") == rows("ceo")
    # client access does not limit Current Schedules: restricted and no-access users see everything too
    assert rows("oup_only") == rows("no_access") == rows("kavya")
    assert len(rows("kavya")) == 5 and {r[0] for r in rows("no_access")} == {"PA", "PB"}


def test_current_schedules_filters_summary_and_export(ops, as_user):
    c = as_user(ops["kavya"])
    s = c.get("/api/v2/reports/ops/schedules").json()
    assert set(s["options"]["project_statuses"]) >= {"Active", "Hold", "Planning"}
    assert {x["name"]: x["chapters"] for x in s["summary"]} == {"Copyediting": 2, "Typesetting": 2, "Completed": 1}
    assert s["total_mss_pages"] == 100
    held = c.get("/api/v2/reports/ops/schedules", params={"project_status": ["Hold"]}).json()
    assert {r["project"] for r in held["rows"]} == {"PB"}
    assert c.get("/api/v2/reports/ops/schedules", params={"stage": "Typesetting", "chapter_status": "Delayed"}).json()["total"] == 1
    na = c.get("/api/v2/reports/ops/schedules", params={"not_allocated": True}).json()
    assert [(r["project"], r["chapter"]) for r in na["rows"]] == [("PA", "Ch03")]
    assert c.get("/api/v2/reports/ops/schedules", params={"department": ["Production"]}).json()["total"] == 2
    x = c.get("/api/v2/reports/ops/schedules/export.xlsx", params={"project_status": ["Active"]})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    from openpyxl import load_workbook
    import io
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws.max_row == 1 + 3 and ws["B2"].value == "PA" and ws["G2"].value == "WF-A"


def test_current_schedules_workflow_filter_and_cascade_options(ops, as_user):
    c = as_user(ops["kavya"])
    o = c.get("/api/v2/reports/ops/schedules").json()["options"]
    assert o["workflows"] == ["WF-A", "WF-B"]
    assert {p["code"]: p["workflows"] for p in o["projects"]} == {"PA": ["WF-A"], "PB": ["WF-B"]}
    assert o["workflow_stages"]["WF-A"] == ["Copyediting", "Typesetting"]
    assert o["workflow_stages"]["WF-B"] == ["Copyediting", "Typesetting", "Delivery"]
    assert "Editorial" in o["stage_teams"]["Copyediting"]  # kavya's team, working there
    assert "Production" in o["stage_teams"]["Typesetting"]
    wb = c.get("/api/v2/reports/ops/schedules", params={"workflow": "WF-B"}).json()
    assert {r["project"] for r in wb["rows"]} == {"PB"} and {r["workflow"] for r in wb["rows"]} == {"WF-B"}
    # a stage's team finds its chapters even before anyone is assigned (PA Ch03 waits in Copyediting)
    ce_team = next(s["team"] for s in wb["stages"] if s["name"] == "Copyediting")
    assert ce_team in o["stage_teams"]["Copyediting"]
    ed = c.get("/api/v2/reports/ops/schedules", params={"department": [ce_team]}).json()
    assert ("PA", "Ch03") in {(r["project"], r["chapter"]) for r in ed["rows"]}
