"""Instruction Sheet + Query Form use each project's own stage groups (Track › Group, PM-owned stages → PM)."""
import json

import pytest
from sqlalchemy import text

from app import models
from app.domains.project_forms import groups as G, service as svc
from app.domains.project_forms.models import InstructionAck, ProjectInstruction, ProjectQuery
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, WorkflowMaster

PM_OWNER = "__project_pm__"

# workflow → [(stage, group, pm_owned)] in order (a BEP-like project, see stage_group_forms_sample.html)
FLOWS = {
    "MS": ("manuscript", [("Job Initiation", "Input", True), ("Manuscript Analysis", "Input", False),
                          ("CE-Cleanup", "Language Editing", False), ("AU Review", "Language Editing", True),
                          ("Typesetting", "FIrstProof", False), ("Indexing", "Revise 1", False),
                          ("Revise 1 corrections", "Revise 1", False), ("Alt text", "AltText", False),
                          ("Digital delivery", "Digital Delivery", False)]),
    "ART": ("art", [("Art Assessment", "Art", False), ("Final Art to PM", "Art", True)]),
    "DES": ("design", [("Design", "Design", False), ("Cover design", "Cover", False),
                       ("Design Delivery", "Final", True)]),
}


def _stage(db, name, group, pm_owned):
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, owner_designation, owner_username, "
                    "stage_group, sla_level1, active_status) VALUES (:n, :n, :r, :o, :u, :g, 3, 1)"),
               {"n": name, "r": json.dumps(["Copyeditor"]), "o": "Project Manager" if pm_owned else "Copyeditor",
                "u": PM_OWNER if pm_owned else "ce_lead", "g": group})


@pytest.fixture()
def bep(db_session):
    db = db_session
    for wf, (track, stages) in FLOWS.items():
        for n, (name, group, pm) in enumerate(stages):
            _stage(db, name, group, pm)
    db.commit()
    for wf, (track, stages) in FLOWS.items():
        names = [s[0] for s in stages]
        for n, name in enumerate(names):
            db.add(WorkflowMaster(workflow_name=wf, stage_name=name, track=track,
                                  previous_stage=names[n - 1] if n else None,
                                  next_stage=names[n + 1] if n < len(names) - 1 else None))
    for u, role in (("pm_marcus", "Project Manager"), ("ce_priya", "Copyeditor"), ("ce_lead", "Team Lead")):
        db.add(models.User(username=u, email=f"{u}@example.com", password_hash="x", role=role, team="Editorial"))
    db.add(Project(project_code="BEP1", client_name="BEP", project_manager="pm_marcus", project_title="Book",
                   workflow_name="MS"))
    db.add_all([ChapterInfo(client="BEP", project="BEP1", chapters="01", workflow="MS", stage_name="CE-Cleanup"),
                ChapterInfo(client="BEP", project="BEP1", chapters="02", workflow="MS", stage_name="AU Review"),
                ChapterInfo(client="BEP", project="BEP1", chapters="Book 00 - Art", workflow="ART",
                            stage_name="Final Art to PM"),
                ChapterInfo(client="BEP", project="BEP1", chapters="Design", workflow="DES", stage_name="Cover design")])
    db.commit()
    return db


def test_project_groups_follow_the_workflows_pm_stages_to_pm_index_separate(bep):
    pg = G.project_groups(bep, "BEP1")
    assert not pg.legacy
    assert pg.keys == ["Input", "Language Editing", "FIrstProof", "Index", "Revise 1", "AltText", "Digital Delivery",
                       "Art", "Design", "Cover", "PM"]
    assert "Final" not in pg.keys                                   # only PM-owned stages: hidden
    assert pg.get("PM").stages == ["Job Initiation", "AU Review", "Final Art to PM", "Design Delivery"]
    assert pg.get("Index").stages == ["Indexing"]
    assert pg.get("Input").stages == ["Manuscript Analysis"]
    assert [pg.label(k) for k in ("Language Editing", "Art", "Cover", "PM")] == \
        ["Manuscript › Language Editing", "Art › Art", "Design › Cover", "PM"]


def test_project_without_workflow_stages_keeps_the_old_list(db_session):
    db_session.add(Project(project_code="OLD1", client_name="X", project_title="Old"))
    db_session.commit()
    pg = G.project_groups(db_session, "OLD1")
    assert pg.legacy and pg.keys[0] == "Manuscript Analysis" and pg.keys[-1] == "PM"


@pytest.mark.parametrize("old,new,flagged", [
    ("Language editing", ["Language Editing"], False),
    ("First Proof", ["FIrstProof"], False),
    ("Revise1", ["Revise 1"], False),
    ("Digital", ["AltText", "Digital Delivery"], False),
    ("Art", ["Art"], False),
    ("Design", ["Design"], False),                       # already a group here: kept (idempotent)
    ("Manuscript Analysis", ["Input"], False),
    ("Preediting", ["Language Editing"], False),         # no pre-editing group here
    ("Index", ["Index"], False),
    ("PM", ["PM"], False),
    ("All stages", ["All stages"], False),
    ("Revise2", ["All stages"], True),                  # no Revise 2 group: All stages, flagged
])
def test_translate_legacy(bep, old, new, flagged):
    assert G.translate_legacy(old, G.project_groups(bep, "BEP1")) == (new, flagged)


def test_gate_and_work_panel_use_the_groups(bep):
    db = bep
    for s in ("All stages", "Language Editing", "PM", "Art"):
        db.add(ProjectInstruction(project_code="BEP1", form_stage=s, text=f"note {s}", source="PM", version=1,
                                  status="Published"))
    db.commit()
    g = svc.gate(db, "BEP1", "01", "CE-Cleanup", "ce_priya")
    assert g["form_stage"] == "Language Editing" and g["form_stage_label"] == "Manuscript › Language Editing"
    assert g["pending_acks"] == 2                                   # All stages + Language Editing
    pm = svc.gate(db, "BEP1", "02", "AU Review", "pm_marcus")       # PM-owned stage inside Language Editing
    assert pm["form_stage"] == "PM" and pm["pending_acks"] == 0 and pm["blocked"] is False
    assert svc.stage_form(db, "BEP1", "Design", "Cover design") == "Cover"


def test_queries_route_between_groups(bep):
    db = bep
    pg = G.project_groups(db, "BEP1")
    to = svc.allowed_targets(db, "Language Editing", "01", pg=pg)
    assert "FIrstProof" in to and "Art" in to and "Cover" in to and "PM" in to
    assert "Input" not in to and "Language Editing" not in to       # earlier / itself
    assert "Input" in svc.allowed_targets(db, "Art", "Book 00 - Art", pg=pg)   # Art → manuscript groups
    q = svc.raise_query(db, "BEP1", {"chapter": "01", "from_stage": "Language Editing", "to_stage": "Art",
                                     "text": "Fig 1.2 is blurred"}, "ce_priya")
    assert (q.from_stage, q.to_stage, q.status) == ("Language Editing", "Art", "Open")
    with pytest.raises(Exception):
        svc.raise_query(db, "BEP1", {"chapter": "01", "from_stage": "FIrstProof", "to_stage": "Input",
                                     "text": "backwards"}, "ce_priya")
    # the art chapter sits at a PM-owned stage → it waits (PM sees it in the Query Form)
    assert svc.stage_form(db, "BEP1", "Book 00 - Art", "Final Art to PM") == "PM"
    assert svc.open_for_stage(db, "BEP1", "Book 00 - Art", "PM") == []
    assert [x.id for x in svc.open_for_stage(db, "BEP1", "Book 00 - Art", "Art")] == [q.id]


def test_convert_project_rewrites_old_rows_and_is_idempotent(bep):
    db = bep
    rows = {s: ProjectInstruction(project_code="BEP1", form_stage=s, text=s, source="PO", version=1, status="Draft")
            for s in ("Language editing", "Digital", "Revise2", "All stages")}
    db.add_all(rows.values())
    db.flush()
    db.add(ProjectQuery(project_code="BEP1", chapter="01", query_no=1, from_stage="Language editing",
                        to_stage="Art", text="?", status="Open"))
    db.add(InstructionAck(instruction_id=rows["Language editing"].id, version=1, project_code="BEP1", chapter="01",
                          form_stage="Language editing", username="ce_priya"))
    db.commit()
    first = G.convert_project(db, "BEP1")
    assert first == {"instructions": 3, "copied": 1, "flagged": 1, "queries": 1, "acks": 1}
    got = sorted((i.form_stage, i.text, i.flag) for i in db.query(ProjectInstruction).filter_by(project_code="BEP1"))
    assert got == sorted([("Language Editing", "Language editing", None), ("AltText", "Digital", None),
                          ("Digital Delivery", "Digital", None), ("All stages", "Revise2", "CHECK"),
                          ("All stages", "All stages", None)])
    q = db.query(ProjectQuery).filter_by(project_code="BEP1").one()
    assert (q.from_stage, q.to_stage) == ("Language Editing", "Art")
    assert G.convert_project(db, "BEP1") == {"instructions": 0, "copied": 0, "flagged": 0, "queries": 0, "acks": 0}


def test_old_names_still_match_before_conversion(bep):
    """A row saved with an old name (not yet converted) still reaches the right group."""
    db = bep
    db.add(ProjectInstruction(project_code="BEP1", form_stage="Language editing", text="x", source="PM", version=1,
                              status="Published"))
    db.add(ProjectQuery(project_code="BEP1", chapter="01", query_no=1, from_stage="Manuscript Analysis",
                        to_stage="Language editing", text="?", status="Open"))
    db.commit()
    g = svc.gate(db, "BEP1", "01", "CE-Cleanup", "ce_priya")
    assert g["pending_acks"] == 1 and g["open_queries"] == 1


def test_form_groups_and_settings_endpoints(bep, auth_cookie_client, admin_user):
    c = auth_cookie_client(admin_user)
    r = c.get("/api/v2/projects/BEP1/form-groups")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["legacy"] is False and [g["key"] for g in body["groups"]][:3] == ["Input", "Language Editing", "FIrstProof"]
    assert body["groups"][-1] == {"key": "PM", "label": "PM", "track": "pm",
                                  "stages": ["Job Initiation", "AU Review", "Final Art to PM", "Design Delivery"],
                                  "workflows": ["MS", "ART", "DES"]}
    ch = {c_["chapter"]: c_ for c_ in c.get("/api/v2/projects/BEP1/form-chapters").json()["chapters"]}
    assert ch["01"]["form_stage"] == "Language Editing" and ch["Design"]["form_stage_label"] == "Design › Cover"
    assert "PM" in ch["01"]["allowed_to"]["Language Editing"]
    routes = c.get("/api/v2/project-forms/routes", params={"workflow": "MS"}).json()
    assert routes["legacy"] is False and "Language Editing" in routes["from"] and "PM" not in routes["from"]
    r = c.put("/api/v2/project-forms/routes", json={"workflow": "MS", "matrix": {"FIrstProof": {"Language Editing": True}}})
    assert r.status_code == 200 and r.json()["matrix"]["FIrstProof"]["Language Editing"] is True
    sm = c.get("/api/v2/project-forms/stage-map", params={"workflow": "MS"}).json()["stages"]
    by = {s["stage_name"]: s for s in sm}
    assert by["AU Review"]["form_stage"] == "PM" and by["Indexing"]["form_stage_label"] == "Manuscript › Index"
    assert any(w["workflow"] == "ART" for w in c.get("/api/v2/project-forms/workflows").json()["workflows"])
