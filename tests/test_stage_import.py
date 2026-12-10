"""Stage Management › Import stages from Excel: SPC- stages + workflow, existing stages untouched."""
import io

import openpyxl
import pytest
from sqlalchemy import text

from app import models
from app.domains.clients.models import Client
from app.domains.workflow.models import StageMaster, WorkflowMaster
from app.services import tat

SHEET = [
    ("Job Initiation", "PM", "2 days"),
    ("Manuscript Analysis", "Ashok", "2 days"),
    ("Pre-editing", "Sangeetha", "125 pages/day"),
    ("Copyediting", "PM", "150 pages/week"),
    ("Typesetting", "ilayaraja", "50 pages/day"),
    ("R2 Editorial proof reading", "Mahalaskmi", "80 proof pages/day"),
    ("R2 EPR PM review", "PM", "1 days"),
    ("R2 EPR corrections to comp", "ilayaraja", "250 corrections in 2 days"),
    ("rPTR review by Springer", "Springer", "1 day"),
    ("R2 corrections To PM", "PM", 1),
]


def _xlsx(rows, title="Springer-stage master"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    ws.append(["Stages", "Stage owners", "TAT for each stage"])
    for r in rows:
        ws.append(list(r))
    wb.create_sheet("Sheet2")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def sqlite_arrays(monkeypatch):
    """The SQLite test database has no ARRAY type: store StageMaster.roles / processing_actions as JSON text."""
    import json
    from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY
    from sqlalchemy.types import ARRAY

    def bind(self, dialect):
        if dialect.name != "sqlite":
            return orig_bind[type(self)](self, dialect)
        return lambda v: None if v is None else json.dumps(list(v))

    def result(self, dialect, coltype):
        if dialect.name != "sqlite":
            return orig_result[type(self)](self, dialect, coltype)
        def load(v):
            if isinstance(v, str):
                v = json.loads(v) if v.strip().startswith(("[", "{")) else [v]
            return list(v) if isinstance(v, list) else ([] if v in ({}, None) else v)
        return load

    orig_bind = {c: c.bind_processor for c in (ARRAY, PG_ARRAY)}
    orig_result = {c: c.result_processor for c in (ARRAY, PG_ARRAY)}
    for c in (ARRAY, PG_ARRAY):
        monkeypatch.setattr(c, "bind_processor", bind)
        monkeypatch.setattr(c, "result_processor", result)


@pytest.fixture()
def world(db_session):
    db = db_session
    for name, roles, sla, pages in [
        ("Job Initiation", '["Project Manager", "Manuscript Analysis Operator"]', 1, None),
        ("Manuscript Analysis", '["Project Manager", "Manuscript Analysis Manager"]', 2, None),
        ("Pre-editing", '["Team Lead - Prediting", "Pre Editor"]', 3, 100),
        ("Copyediting", '["Team Lead - Language Editing", "Language Editor"]', 5, None),
        ("Typesetting", '["Production Manager", "Compositor"]', 5, None),
        ("Proofreading", '["Quality Controller", "Production Manager"]', 2, None),
    ]:
        db.execute(text("INSERT INTO stage_master (stage_name, description, roles, sla_level1, sla_level2, sla_level3, "
                        "pages_level1, pages_level2, pages_level3, active_status) VALUES (:n, :n, :r, :s, :s, :s, :p, :p, :p, 1)"),
                   {"n": name, "r": roles, "s": sla, "p": pages})
    db.add(Client(category_type="organization", contact_type="Customer", company="Springer Publishing Company", division="SPR001",
                  email="springer@example.com"))
    people = {
        "admin": models.User(username="boss", email="boss@example.com", password_hash="x", role="Admin", access_level="Admin"),
        "pm": models.User(username="pm_a", email="pm@example.com", password_hash="x", role="Project Manager"),
    }
    for u, first, last, role in [("sangeetha_a", "Sangeetha", "A", "Team Lead - Prediting"),
                                 ("umasangeetha", "Umasangeetha", "P", None),
                                 ("ilayaraja", "Ilayaraja", "P", "Admin"),
                                 ("mahalakshmi", "Mahalakshmi", "G", None),
                                 ("ashok_v", "Ashok", "V", "Project Manager")]:
        db.add(models.User(username=u, email=f"{u}@example.com", password_hash="x", first_name=first, last_name=last, role=role))
    db.add_all(people.values())
    db.add(WorkflowMaster(workflow_name="WF-12", stage_name="Copyediting", next_stage=None, division_codes=["SPR001"]))
    db.commit()
    return {"db": db, **people}


def _preview(client, content=None, **form):
    data = {"prefix": "SPC-", "workflow_name": "Springer", "client_code": "spr 001", **form}
    return client.post("/api/v2/stages/import/preview", data=data,
                       files={"file": ("Springer_Workflow stages.xlsx", content or _xlsx(SHEET),
                                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


def test_preview_reads_the_sheet_and_saves_nothing(world, auth_cookie_client):
    db = world["db"]
    r = _preview(auth_cookie_client(world["admin"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sheet"] == "Springer-stage master" and body["client_code"] == "SPR001"
    assert body["counts"] == {"create": 9, "update": 0, "reuse": 0, "shared": 1, "duplicate": 0}
    assert body["sheets"] == [{"title": "Springer-stage master", "rows": 10}]
    rows = {x["sheet_name"]: x for x in body["rows"]}
    assert rows["Manuscript Analysis"]["stage_name"] == "Manuscript Analysis" and rows["Manuscript Analysis"]["action"] == "shared"
    pe = rows["Pre-editing"]
    assert pe["stage_name"] == "SPC-Pre-editing" and pe["owner_username"] == "sangeetha_a"   # not Umasangeetha
    assert pe["roles"] == ["Team Lead - Prediting", "Pre Editor"] and pe["roles_from"] == "Pre-editing"
    assert rows["Copyediting"]["owner_username"] == "__project_pm__"
    assert rows["Copyediting"]["roles"][:2] == ["Project Manager", "Senior Project Manager"]
    assert "Language Editor" in rows["Copyediting"]["roles"]
    assert rows["Copyediting"]["rule"]["kind"] == "pages_per_week"
    ts = rows["Typesetting"]
    assert ts["owner_username"] == "ilayaraja" and "Admin" not in ts["roles"] and any("Admin" in f for f in ts["owner_flags"])
    assert rows["R2 Editorial proof reading"]["owner_username"] == "mahalakshmi"           # typo in the sheet
    assert rows["R2 Editorial proof reading"]["roles_from"] == "Proofreading"
    assert rows["R2 EPR corrections to comp"]["rule"]["kind"] == "corrections"
    assert rows["R2 EPR corrections to comp"]["roles_from"] == "Typesetting"
    assert rows["rPTR review by Springer"]["owner_username"] == "__project_pm__"
    assert rows["R2 corrections To PM"]["rule"] == {"kind": "days", "levels": [1.0, 1.0, 1.0]}
    assert db.query(StageMaster).filter(StageMaster.stage_name.like("SPC-%")).count() == 0


def test_apply_creates_prefixed_stages_and_workflow_without_touching_existing(world, auth_cookie_client):
    db = world["db"]
    client = auth_cookie_client(world["admin"])
    existing = {s.stage_name: (s.sla_level2, s.pages_level2, list(s.roles or []), s.tat_rule) for s in db.query(StageMaster).all()}
    body = _preview(client).json()
    rows = [{k: x[k] for k in ("sheet_name", "stage_name", "action", "owner_username", "rule", "roles", "in_workflow")} for x in body["rows"]]
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "Springer", "client_code": "SPR001", "rows": rows})
    assert r.status_code == 200, r.text
    res = r.json()
    assert len(res["created"]) == 9 and res["workflow_stages"] == 10 and res["existing_changed"] == 0
    db.expire_all()
    for s in db.query(StageMaster).filter(~StageMaster.stage_name.like("SPC-%")).all():
        assert (s.sla_level2, s.pages_level2, list(s.roles or []), s.tat_rule) == existing[s.stage_name]
    ce = db.query(StageMaster).filter_by(stage_name="SPC-Copyediting").one()
    assert ce.tat_rule["kind"] == "pages_per_week" and ce.owner_username == "__project_pm__" and ce.active_status
    assert tat.stage_days(tat.effective_rule(ce), 1, {"pages": 78})[0] == 3
    assert ce.pages_level2 == 30                                    # legacy columns kept in step
    assert ce.owner_designation == "Project Manager" and ce.direct_move is True
    pe_st = db.query(StageMaster).filter_by(stage_name="SPC-Pre-editing").one()
    assert pe_st.owner_designation == "Team Lead - Prediting" and pe_st.direct_move is True
    ts_st = db.query(StageMaster).filter_by(stage_name="SPC-Typesetting").one()
    assert ts_st.owner_designation == "Production Manager"          # owner is Admin -> first team role
    wf = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="Springer").all()}
    assert wf["SPC-Job Initiation"].previous_stage is None and wf["SPC-Job Initiation"].next_stage == "Manuscript Analysis"
    assert wf["Manuscript Analysis"].next_stage == "SPC-Pre-editing"
    assert wf["SPC-R2 corrections To PM"].next_stage is None
    assert wf["SPC-Pre-editing"].division_codes == ["SPR001"]

    # Re-import: existing stages and workflows are never changed. Existing SPC- stages are reused as they are
    # (a different TAT in the sheet is only flagged); an existing workflow name is refused, even with replace.
    changed = [r for r in SHEET if r[0] != "Typesetting"] + [("Typesetting", "ilayaraja", "60 pages/day")]
    body2 = _preview(client, _xlsx(changed)).json()
    assert body2["counts"]["reuse"] == 9 and body2["counts"]["update"] == 0 and body2["workflow_exists"] is True
    ts2 = next(x for x in body2["rows"] if x["sheet_name"] == "Typesetting")
    assert ts2["action"] == "reuse" and any("different owner or TAT" in f for f in ts2["owner_flags"])
    rows2 = [{k: x[k] for k in ("sheet_name", "stage_name", "action", "owner_username", "rule", "roles", "in_workflow")} for x in body2["rows"]]
    before = {s.stage_name: (s.tat_rule, list(s.roles or []), s.owner_username) for s in db.query(StageMaster).all()}
    for replace in (False, True):
        r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "Springer", "client_code": "SPR001",
                                                             "replace_workflow": replace, "rows": rows2})
        assert r.status_code == 422 and "already exists" in r.json()["detail"]
    # a stale "update" row from an old client is applied as reuse too
    rows2 = [{**x, "action": "update"} if x["action"] == "reuse" else x for x in rows2]
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "Springer 2", "client_code": "SPR001", "rows": rows2})
    assert r.status_code == 200, r.text
    assert r.json()["updated"] == [] and len(r.json()["reused"]) == 9 and not r.json()["created"]
    db.expire_all()
    assert {s.stage_name: (s.tat_rule, list(s.roles or []), s.owner_username) for s in db.query(StageMaster).all()} == before
    assert db.query(StageMaster).filter(StageMaster.stage_name.like("SPC-%")).count() == 9
    assert db.query(WorkflowMaster).filter_by(workflow_name="Springer").count() == 10
    assert db.query(WorkflowMaster).filter_by(workflow_name="Springer 2").count() == 10


DESIGN = [("Job Initiation", "PM", "2 days"), ("Design Sample", "Sangeetha", "3 days"),
          ("Design Sample to PM", "PM", "1 days"), ("Design Clean-up", "Sangeetha", "7 days"),
          ("Design Delivery", "PM", "1 days")]
ART_SHEET = [("Job Initiation", "PM", "2 days"), ("Art Assessement", "Ashok", "2 days"),
             ("Art Assessement To PM", "PM", "2 days"),
             ("Art Processing", "Ashok", "Varies per count (10 simple redraws/40 image conversions per day)"),
             ("Art To PM", "PM", "2 days"), ("Art corrections", "Ashok", "1 days"), ("Art Delivery", "PM", "1 days")]


def _workbook(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets:
        ws = wb.create_sheet(title)
        ws.append(["Stages", "Stage owners", "TAT for each stage"])
        for r in rows:
            ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_design_and_art_sheets_share_job_initiation(world, auth_cookie_client):
    db = world["db"]
    client = auth_cookie_client(world["admin"])
    book = _workbook([("Springer-stage master", SHEET), ("Springer-Design stage Master", DESIGN),
                      ("Springer-Art stage Master", ART_SHEET)])
    cols = ("sheet_name", "stage_name", "action", "owner_username", "rule", "roles", "in_workflow")

    # sheet 1 by default; all three sheets listed
    body = _preview(client, book).json()
    assert body["sheet"] == "Springer-stage master"
    assert [s["title"] for s in body["sheets"]] == ["Springer-stage master", "Springer-Design stage Master",
                                                    "Springer-Art stage Master"]
    rows = [{k: x[k] for k in cols} for x in body["rows"]]
    assert client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "SPC-Full",
                                                            "client_code": "SPR001", "rows": rows}).status_code == 200
    db.expire_all()
    ji_roles = list(db.query(StageMaster).filter_by(stage_name="SPC-Job Initiation").one().roles or [])

    # Art sheet: Job Initiation reused unchanged, "Assessement" fixed, both art rates read
    art = _preview(client, book, sheet="Springer-Art stage Master", workflow_name="SPC-Art").json()
    assert art["sheet"] == "Springer-Art stage Master" and len(art["rows"]) == 7
    by = {x["sheet_name"]: x for x in art["rows"]}
    assert by["Job Initiation"]["action"] == "reuse"
    assert by["Art Assessement"]["stage_name"] == "SPC-Art Assessment" and by["Art Assessement"]["name_fixed"]
    assert by["Art Assessement To PM"]["stage_name"] == "SPC-Art Assessment To PM"
    rule = by["Art Processing"]["rule"]
    assert [(c["key"], c["levels"][0]) for c in rule["counts"]] == [("redraws", 10.0), ("conversions", 40.0)]
    assert tat.stage_days(rule, 1, {"counts": {tat.ART_PLANNED_KEY: 24}})[0] == 3
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "SPC-Art", "client_code": "SPR001",
                                                         "rows": [{k: x[k] for k in cols} for x in art["rows"]]})
    assert r.status_code == 200, r.text
    assert r.json()["reused"] == ["SPC-Job Initiation"] and len(r.json()["created"]) == 6
    db.expire_all()
    assert list(db.query(StageMaster).filter_by(stage_name="SPC-Job Initiation").one().roles or []) == ji_roles
    wf = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="SPC-Art").all()}
    assert len(wf) == 7 and wf["SPC-Job Initiation"].next_stage == "SPC-Art Assessment"
    assert wf["SPC-Art Delivery"].next_stage is None and wf["SPC-Art Processing"].division_codes == ["SPR001"]

    # Design sheet: borrows the Design clean-up kind of roles; Job Initiation again reused
    des = _preview(client, book, sheet="Springer-Design stage Master", workflow_name="SPC-Design").json()
    assert {x["sheet_name"]: x["action"] for x in des["rows"]}["Job Initiation"] == "reuse"
    assert des["counts"]["create"] == 4
    assert _preview(client, book, sheet="Nope").status_code == 422


def test_transition_settings_list_every_workflow_stage(world, auth_cookie_client, client):
    db = world["db"]
    db.add(WorkflowMaster(workflow_name="WF-12", stage_name="Typesetting", previous_stage="Copyediting", next_stage=None,
                          division_codes=["SPR001"]))
    db.query(WorkflowMaster).filter_by(workflow_name="WF-12", stage_name="Copyediting").update({"next_stage": "Typesetting"})
    db.commit()
    body = client.get("/api/v1/settings/stage-transitions/SPR001", params={"workflow_name": "WF-12"}).json()
    assert body["auto_added"] == ["Copyediting", "Typesetting"]
    ce = body["stages"]["Copyediting"]
    assert ce["enabled"] is True and ce["to"] == ["{next_stage_owner_emails}"]
    assert ce["cc"] == ["{project_manager_email}", "{stage_owner_emails}"]
    # saved -> stored, no longer "auto"
    stages = {k: {kk: v[kk] for kk in ("enabled", "custom_message", "to", "cc", "subject", "body")} for k, v in body["stages"].items()}
    r = client.put("/api/v1/settings/stage-transitions/SPR001", json={"workflow_name": "WF-12", "stages": stages})
    assert r.status_code == 200, r.text
    again = client.get("/api/v1/settings/stage-transitions/SPR001", params={"workflow_name": "WF-12"}).json()
    assert again["auto_added"] == [] and "Typesetting" in again["stages"]
    # no workflow chosen -> nothing added
    assert client.get("/api/v1/settings/stage-transitions/SPR001").json()["auto_added"] == []


def test_apply_rejects_rows_without_owner_or_tat_and_requires_prefix(world, auth_cookie_client):
    client = auth_cookie_client(world["admin"])
    bad = [{"sheet_name": "X", "action": "create", "owner_username": None, "rule": {"kind": "days", "levels": [1, 1, 1]}}]
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "rows": bad})
    assert r.status_code == 422 and "owner" in r.json()["detail"]
    bad = [{"sheet_name": "X", "action": "create", "owner_username": "pm_a", "rule": None}]
    assert client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "rows": bad}).status_code == 422
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "", "rows": []})
    assert r.status_code == 422 and "prefix" in r.json()["detail"]
    assert world["db"].query(StageMaster).filter(StageMaster.stage_name.like("SPC-%")).count() == 0


def test_only_settings_users_can_import(world, auth_cookie_client):
    r = _preview(auth_cookie_client(world["pm"]))
    assert r.status_code == 403


def test_bad_files(world, auth_cookie_client):
    client = auth_cookie_client(world["admin"])
    r = client.post("/api/v2/stages/import/preview", data={"prefix": "SPC-"}, files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 422
    wb = openpyxl.Workbook()
    wb.active.append(["Name", "Who"])
    buf = io.BytesIO()
    wb.save(buf)
    r = _preview(client, buf.getvalue())
    assert r.status_code == 422 and "Stages" in r.json()["detail"]
    csv = "Stages,Stage owners,TAT for each stage\nPre-editing,Sangeetha,125 pages/day\n".encode()
    r = client.post("/api/v2/stages/import/preview", data={"prefix": "SPC-"}, files={"file": ("s.csv", csv, "text/csv")})
    assert r.status_code == 200 and r.json()["rows"][0]["stage_name"] == "SPC-Pre-editing"


def test_stage_api_saves_tat_and_client_tat(world, auth_cookie_client):
    client = auth_cookie_client(world["admin"])
    r = client.put("/api/v2/stages/Copyediting", json={
        "tat_rule": {"kind": "pages_per_week", "levels": [150, 150, 150]},
        "client_tat": {"spr001": {"kind": "days", "levels": [4, 4, 4]}}})
    if r.status_code == 404:
        r = client.put("/api/v1/stages/Copyediting", json={
            "tat_rule": {"kind": "pages_per_week", "levels": [150, 150, 150]},
            "client_tat": {"spr001": {"kind": "days", "levels": [4, 4, 4]}}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tat_rule"]["kind"] == "pages_per_week" and body["client_tat"] == {"SPR001": {"kind": "days", "levels": [4, 4, 4]}}
    assert body["pages_level2"] == 30
    bad = client.put(r.request.url.path, json={"tat_rule": {"kind": "monthly"}})
    assert bad.status_code == 422
    bad = client.put(r.request.url.path, json={"client_tat": {"NOPE": {"kind": "days", "levels": [1, 1, 1]}}})
    assert bad.status_code == 422
