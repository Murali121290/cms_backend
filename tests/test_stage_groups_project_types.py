"""Stage groups (Stage Master default + per-workflow override), workflow project types, the stage import's
Stage Group column and the Springer workbook backfill (dry run / apply)."""
import io
from types import SimpleNamespace

import openpyxl
import pytest

from app.domains.workflow.models import StageMaster, WorkflowMaster
from app.domains.workflow import project_types as pt
from app.services import stage_group_backfill as backfill

# Reuse the Springer import fixtures (SQLite ARRAY shim, users, base stages, client SPR001).
from tests.test_stage_import import sqlite_arrays, world, _preview  # noqa: F401


def _book(sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, header, rows in sheets:
        ws = wb.create_sheet(title)
        ws.append(header)
        for r in rows:
            ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── project types → workflows ────────────────────────────────────────────────────────────────

def _wf(name, track, types, divs=("SPR001",), active=True, project_code=None):
    return SimpleNamespace(workflow_name=name, track=track, project_types=list(types), division_codes=list(divs),
                           active_status=active, project_code=project_code)


def test_tracks_for_each_type():
    # Full service / typesetting / reprint / re-edition: all three tracks, whatever MA found
    all3 = ["manuscript", "art", "design"]
    assert pt.tracks_for("FULL_SERVICE", has_art=True, has_design=True) == all3
    assert pt.tracks_for("FULL_SERVICE", has_art=False, has_design=False) == all3
    assert pt.tracks_for("TYPESETTING", has_art=True, has_design=False) == all3
    assert pt.tracks_for("REPRINT", has_art=False, has_design=True) == all3
    assert pt.tracks_for("RE_EDITION", has_art=False, has_design=False) == all3
    assert pt.tracks_for("COPYEDITING", has_art=True, has_design=True) == ["manuscript"]
    assert pt.tracks_for("ART_PROCESS", has_art=False, has_design=False) == ["art"]
    assert pt.tracks_for("DESIGN_ONLY", has_art=True, has_design=False) == ["design"]
    assert pt.tracks_for("FB", has_art=True, has_design=True) == []          # older types: manual Step A
    assert pt.tracks_for(None, has_art=True, has_design=True) == []


def test_pick_workflows_uses_the_clients_tagged_workflows():
    rows = [
        _wf("SPC-Full-Book", "manuscript", ["FULL_SERVICE", "REPRINT"]),
        _wf("SPC-Art", "art", ["FULL_SERVICE", "TYPESETTING"]),
        _wf("SPC-Design", "design", ["FULL_SERVICE"]),
        _wf("WF-10", "manuscript", ["TYPESETTING"], divs=()),                  # open to every client
        _wf("BEP-Full", "manuscript", ["FULL_SERVICE"], divs=("BEP001",)),     # another client
        _wf("Old", "manuscript", ["FULL_SERVICE"], active=False),
        _wf("SPC-Full-Book · P1 · v1", "manuscript", ["FULL_SERVICE"], project_code="P1"),
    ]
    full = pt.pick_workflows("FULL_SERVICE", "spr001", rows, has_art=False, has_design=False)
    assert {t: v["workflow"] for t, v in full.items()} == {"manuscript": "SPC-Full-Book", "art": "SPC-Art",
                                                          "design": "SPC-Design"}
    assert full["manuscript"]["options"] == ["SPC-Full-Book"]
    ts = pt.pick_workflows("TYPESETTING", "SPR001", rows, has_art=False, has_design=True)
    assert ts["manuscript"]["workflow"] == "WF-10"                             # fallback to the all-client workflow
    assert ts["design"]["workflow"] is None and "pick one" in ts["design"]["reason"]
    assert pt.pick_workflows("FB", "SPR001", rows, has_art=True, has_design=True) == {}


def test_clean_project_types():
    assert pt.clean_project_types(["reprint", "FULL_SERVICE", "Reprint"]) == ["FULL_SERVICE", "REPRINT"]
    with pytest.raises(ValueError):
        pt.clean_project_types(["FULL_SERVICE", "NOPE"])


# ── API: stage group on Stage Master, project types + per-stage group on workflows ────────────

def test_stage_master_group_set_and_cleared(world, auth_cookie_client):
    client = auth_cookie_client(world["admin"])
    r = client.put("/api/v1/stages/Copyediting", json={"stage_group": "  Language   Editing "})
    assert r.status_code == 200, r.text
    assert r.json()["stage_group"] == "Language Editing"
    assert client.put("/api/v1/stages/Copyediting", json={"description": "x"}).json()["stage_group"] == "Language Editing"
    assert client.put("/api/v1/stages/Copyediting", json={"stage_group": ""}).json()["stage_group"] is None


def _chain(names, groups=None):
    groups = groups or {}
    out = []
    for i, n in enumerate(names):
        e = {"stage_name": n, "previous_stage": names[i - 1] if i else None,
             "next_stage": names[i + 1] if i + 1 < len(names) else None}
        if n in groups:
            e["stage_group"] = groups[n]
        out.append(e)
    return out


def test_workflow_project_types_and_group_overrides_survive_edits(world, auth_cookie_client):
    db = world["db"]
    client = auth_cookie_client(world["admin"])
    names = ["Job Initiation", "Pre-editing", "Copyediting"]
    r = client.post("/api/v1/workflows", json={
        "workflow_name": "SPC-Art", "division_codes": ["SPR001"], "track": "art",
        "project_types": ["ART_PROCESS", "full_service"],
        "stages": _chain(names, {"Job Initiation": "Art"}),
    })
    assert r.status_code in (200, 201), r.text
    rows = {x["stage_name"]: x for x in client.get("/api/v1/workflows/SPC-Art").json()}
    assert rows["Job Initiation"]["stage_group"] == "Art" and rows["Pre-editing"]["stage_group"] is None
    assert all(x["project_types"] == ["FULL_SERVICE", "ART_PROCESS"] for x in rows.values())

    # An older editor sends no project_types and no stage_group: both are kept
    r = client.put("/api/v1/workflows/SPC-Art", json={"description": "edited", "stages": _chain(names)})
    assert r.status_code == 200, r.text
    db.expire_all()
    saved = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="SPC-Art").all()}
    assert saved["Job Initiation"].stage_group == "Art"
    assert all(w.project_types == ["FULL_SERVICE", "ART_PROCESS"] for w in saved.values())

    # Explicit values replace them (null group = back to the Stage Master group; [] = not chosen automatically)
    r = client.put("/api/v1/workflows/SPC-Art", json={
        "project_types": [], "stages": _chain(names, {"Job Initiation": None, "Copyediting": "Language Editing"})})
    assert r.status_code == 200, r.text
    db.expire_all()
    saved = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="SPC-Art").all()}
    assert saved["Job Initiation"].stage_group is None and saved["Copyediting"].stage_group == "Language Editing"
    assert all(w.project_types == [] for w in saved.values())

    bad = client.put("/api/v1/workflows/SPC-Art", json={"project_types": ["NOPE"], "stages": _chain(names)})
    assert bad.status_code == 422


# ── stage import: optional "Stage Group" column ───────────────────────────────────────────────

def test_import_reads_stage_group_column(world, auth_cookie_client):
    db = world["db"]
    client = auth_cookie_client(world["admin"])
    db.query(StageMaster).filter_by(stage_name="Manuscript Analysis").one()
    content = _book([("Springer-stage master", ["Stage Group", "Stages", "Stage owners", "TAT for each stage"], [
        ("PM Stages", "Job Initiation", "PM", "2 days"),
        ("PM Stages", "Manuscript Analysis", "Ashok", "2 days"),
        ("Pre-editing", "Pre-editing", "Sangeetha", "125 pages/day"),
        ("Language Editing", "Copyediting", "PM", "150 pages/week"),
    ])])
    body = _preview(client, content).json()
    rows = {x["sheet_name"]: x for x in body["rows"]}
    assert rows["Pre-editing"]["stage_group"] == "Pre-editing" and rows["Manuscript Analysis"]["stage_group"] == "PM Stages"
    payload = [{k: x.get(k) for k in ("sheet_name", "stage_name", "action", "owner_username", "rule", "roles",
                                       "in_workflow", "stage_group")} for x in body["rows"]]
    r = client.post("/api/v2/stages/import/apply", json={"prefix": "SPC-", "workflow_name": "Springer",
                                                         "client_code": "SPR001", "rows": payload})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(StageMaster).filter_by(stage_name="SPC-Copyediting").one().stage_group == "Language Editing"
    assert db.query(StageMaster).filter_by(stage_name="Manuscript Analysis").one().stage_group is None  # shared: untouched
    wf = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="Springer").all()}
    assert wf["Manuscript Analysis"].stage_group == "PM Stages"      # kept on the workflow only
    assert wf["SPC-Copyediting"].stage_group is None                 # same as Stage Master: no override

    # the 3-column sheet still imports (group column is optional)
    assert _preview(client).status_code == 200


# ── Springer workbook backfill ────────────────────────────────────────────────────────────────

def _springer(db):
    for n in ("SPC-Job Initiation", "SPC-Pre-editing", "SPC-Copyediting", "SPC-Art assessment"):
        db.add(StageMaster(stage_name=n, description=n, roles=["Project Manager"], active_status=True))
    db.add(StageMaster(stage_name="SPC-Typesetting", description="x", roles=["Compositor"], active_status=True,
                       stage_group="Production"))   # already set: kept
    db.flush()

    def chain(wf, names, **kw):
        for i, n in enumerate(names):
            db.add(WorkflowMaster(workflow_name=wf, stage_name=n, previous_stage=names[i - 1] if i else None,
                                  next_stage=names[i + 1] if i + 1 < len(names) else None,
                                  division_codes=["SPR001"], **kw))
    chain("SPC-Full-Book", ["SPC-Job Initiation", "Manuscript Analysis", "SPC-Pre-editing", "SPC-Copyediting", "SPC-Typesetting"])
    chain("SPC-Art", ["SPC-Job Initiation", "SPC-Art assessment"])
    chain("SPC-SAMPLE", ["SPC-Job Initiation", "SPC-Pre-editing", "SPC-Sample chapters + FM"], track="sample")
    db.commit()
    head = ["Stage Group", "Stages", "Stage owners", "TAT for each stage"]
    return _book([
        ("Springer-stage master", head, [("PM Stages", "Job Initiation", "PM", 1), ("PM Stages", "Manuscript Analysis", "A", 2),
                                         ("Pre-editing", "Pre-editing", "S", 1), ("Language Editing", "Copyediting", "PM", 1),
                                         ("First Proof", "Typesetting", "I", 1)]),
        ("Springer-Art stage Master", head, [("Art", "Job Initiation", "PM", 1), ("Art", "Art assessment", "A", 1)]),
        ("Springer-Sample Stage Master", head, [("Sample", "Job Initiation", "PM", 1), ("Sample", "Sample Pre-editing", "S", 1),
                                                ("Sample", "Sample Typesetting", "I", 1), ("Sample", "Unknown stage", "I", 1)]),
    ])


def test_backfill_dry_run_then_apply_fills_only_empty_values(world):
    db = world["db"]
    content = _springer(db)
    res = backfill.plan(db, content)
    assert {c["stage"]: c["group"] for c in res["stage_groups"]} == {
        "SPC-Job Initiation": "PM Stages", "SPC-Pre-editing": "Pre-editing", "SPC-Copyediting": "Language Editing",
        "SPC-Art assessment": "Art"}
    assert res["stage_groups_kept"] == [{"stage": "SPC-Typesetting", "current": "Production", "sheet": "First Proof"}]
    assert {(c["workflow"], c["stage"]): c["group"] for c in res["workflow_overrides"]} == {
        ("SPC-Full-Book", "Manuscript Analysis"): "PM Stages",       # shared stage: never on Stage Master
        ("SPC-Art", "SPC-Job Initiation"): "Art",
        ("SPC-SAMPLE", "SPC-Job Initiation"): "Sample",
        ("SPC-SAMPLE", "SPC-Pre-editing"): "Sample",
        ("SPC-SAMPLE", "SPC-Sample chapters + FM"): "Sample",        # workflow-only stage via alias
    }
    assert res["unmatched"] == ["Springer-Sample Stage Master: Unknown stage"]
    tags = {c["workflow"]: c for c in res["workflow_tags"]}
    assert tags["SPC-Full-Book"]["project_types"] == ["FULL_SERVICE", "REPRINT", "RE_EDITION"]
    assert "SPC-SAMPLE" not in tags                                   # track already set, no types
    assert set(res["missing_workflows"]) == {"SPC-Design", "WF-10 Paging Only XML", "WF-04 Copyediting Only"}

    # dry run wrote nothing
    db.expire_all()
    assert db.query(StageMaster).filter(StageMaster.stage_group.isnot(None)).count() == 1
    assert db.query(WorkflowMaster).filter(WorkflowMaster.stage_group.isnot(None)).count() == 0

    saved = backfill.apply(db, res)
    assert saved == {"stage_groups": 4, "workflow_overrides": 5, "workflows_tagged": 2}
    db.expire_all()
    assert db.query(StageMaster).filter_by(stage_name="SPC-Typesetting").one().stage_group == "Production"
    art = {w.stage_name: w for w in db.query(WorkflowMaster).filter_by(workflow_name="SPC-Art").all()}
    assert art["SPC-Job Initiation"].stage_group == "Art" and art["SPC-Art assessment"].stage_group is None
    assert art["SPC-Art assessment"].track == "art" and "ART_PROCESS" in art["SPC-Art assessment"].project_types
    # second run: nothing left to fill
    again = backfill.plan(db, content)
    assert again["stage_groups"] == [] and again["workflow_overrides"] == [] and again["workflow_tags"] == []


# ── MA due fixed at 2 working days; workflows chosen from the project type after MA ───────────

def test_ma_due_is_always_two_working_days():
    from app.domains.workflow import stage_service
    from app.services import ma_intake, tat_replan
    want = tat_replan.due_after(stage_service.today_local(), 2, tat_replan.load_calendar())
    assert ma_intake.fixed_ma_due_iso() == want.isoformat()
    assert ma_intake.MA_DUE_WORKING_DAYS == 2


def _project(db, code, ptype, fd=None):
    from app.domains.projects.models import Project
    p = Project(project_code=code, project_title=code, client_name="Springer", division_code="SPR001",
                project_manager="pm_a", status="Planning", actual_pages=0, project_type=ptype,
                file_details=fd or {"ma_first": {"enabled": True, "step": "done"}})
    db.add(p)
    db.commit()
    return p


def test_auto_workflows_after_ma(world, monkeypatch):
    from app.domains.workflow.models import ChapterInfo
    from app.routers import api_v2
    from app.services import auto_workflows
    db = world["db"]
    for name, track, types in [("SPC-Full-Book", "manuscript", ["FULL_SERVICE", "REPRINT"]),
                               ("SPC-Art", "art", ["FULL_SERVICE"]), ("SPC-Design", "design", ["FULL_SERVICE"])]:
        db.add(WorkflowMaster(workflow_name=name, stage_name="Copyediting", division_codes=["SPR001"],
                              track=track, project_types=types))
    db.commit()
    calls = []
    monkeypatch.setattr(api_v2, "api_v2_apply_workflows",
                        lambda project_id, payload, db=None, user=None: calls.append((project_id, payload.tracks, user.username)))

    # older content type: nothing chosen, nothing saved
    old = _project(db, "OLD1", "FB")
    assert auto_workflows.apply_after_ma(db, old, "ma_user") is None and "auto_workflows" not in (old.file_details or {})

    # Full service: manuscript + art + design applied, even though MA found no art or design files
    full = _project(db, "FS1", "FULL_SERVICE")
    db.add(ChapterInfo(client="SPR001", project="FS1", chapters="01", chapter_title="01", workflow=""))
    db.commit()
    meta = auto_workflows.apply_after_ma(db, full, "ma_user")
    assert meta["applied"] is True and meta["error"] is None
    assert calls == [(full.id, {"manuscript": "SPC-Full-Book", "art": "SPC-Art", "design": "SPC-Design"}, "ma_user")]
    db.refresh(full)
    assert full.file_details["auto_workflows"]["tracks"]["art"]["workflow"] == "SPC-Art"

    # Design only: no design workflow tagged → not applied, Step A shows "Pick one"
    d = _project(db, "DO1", "DESIGN_ONLY")
    meta = auto_workflows.apply_after_ma(db, d, "ma_user")
    assert meta["applied"] is False and "design" in meta["error"] and len(calls) == 1

    # the PM already chose: kept as it is
    chosen = _project(db, "RP1", "REPRINT", {"ma_first": {"enabled": True}, "track_workflows": {"manuscript": "Other"}})
    meta = auto_workflows.apply_after_ma(db, chosen, "ma_user")
    assert meta["applied"] is False and "already chose" in meta["error"] and len(calls) == 1
