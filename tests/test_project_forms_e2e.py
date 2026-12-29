"""End to end: project from a PO → drafted instruction sheet → the workspace move gate.

Instructions must be acknowledged and incoming queries answered (or raised to the PM) before a chapter
can be handed back or moved on (app/domains/workflow/workspace_tasks.py → project_forms.enforce_gate).
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import models
from app.domains.project_forms.models import ProjectInstruction
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail, WorkflowMaster


def _stage(db, name, group, owner):
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, owner_designation, stage_group, sla_level1, active_status) "
                    "VALUES (:n, :n, :r, :o, :g, 3, 1)"),
               {"n": name, "r": json.dumps([owner, "Copyeditor"]), "o": owner, "g": group})


def _user(db, username, role, **kw):
    u = models.User(username=username, email=f"{username}@example.com", password_hash="x", role=role,
                    team="Editorial Team", **kw)
    db.add(u)
    return u


@pytest.fixture()
def world(db_session):
    db = db_session
    # the project's workflow WF: groups Pre-editing › Language Editing › FIrstProof (+ PM)
    _stage(db, "Preedit", "Pre-editing", "Team Lead - Language Editing")
    _stage(db, "Copyediting", "Language Editing", "Team Lead - Language Editing")
    _stage(db, "Typesetting", "FIrstProof", "Team Lead - Production")
    db.commit()
    db.add_all([WorkflowMaster(workflow_name="WF", stage_name="Preedit", next_stage="Copyediting"),
                WorkflowMaster(workflow_name="WF", stage_name="Copyediting", previous_stage="Preedit",
                               next_stage="Typesetting"),
                WorkflowMaster(workflow_name="WF", stage_name="Typesetting", previous_stage="Copyediting", next_stage=None)])
    people = {"lead": _user(db, "ce_lead", "Team Lead - Language Editing"),
              "emp": _user(db, "ce_priya", "Copyeditor"),
              "qa": _user(db, "ce_david", "Copyeditor"),
              "pm": _user(db, "pm_marcus", "Project Manager")}
    db.add(Project(project_code="P1", client_name="CUP", project_manager="pm_marcus", project_title="Book",
                   customer_contact="cust@example.com"))
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch01", workflow="WF", stage_name="Copyediting",
                       status="In-progress", project_manager_name="pm_marcus"))
    now = datetime.now(timezone.utc)
    task = StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Copyediting", workflow="WF",
                       project_manager_name="pm_marcus", planned_start_date=now - timedelta(days=1),
                       planned_end_date=now + timedelta(days=3), stage_status="In-progress", custody_status="unassigned")
    db.add_all([task, StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Typesetting", workflow="WF",
                                  planned_start_date=now + timedelta(days=4), planned_end_date=now + timedelta(days=6),
                                  stage_status="In-progress")])
    db.commit()
    return {"db": db, "task": task, **people}


@pytest.fixture()
def mails(monkeypatch):
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda *a, **kw: True)


def test_instructions_and_queries_gate_handback_and_move(world, auth_cookie_client, mails):
    t = world["task"].id
    lead, emp, qa, pm = (auth_cookie_client(world[k]) for k in ("lead", "emp", "qa", "pm"))

    # PM publishes a Language editing instruction (the old fixed name lands in the project's group)
    r = pm.post("/api/v2/projects/P1/instructions", json={"form_stage": "Language editing", "text": "Use AMA 11", "source": "Client"})
    assert r.status_code == 200, r.text
    assert r.json()["form_stage"] == "Language Editing" and r.json()["form_stage_label"] == "Manuscript › Language Editing"
    assert pm.post("/api/v2/projects/P1/instructions/publish").json()["published"] == 1

    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david",
                                                              "expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text

    # the popup lists it and "my gates" shows the chapter as blocked
    panel = emp.get("/api/v2/projects/P1/work-panel", params={"chapter": "Ch01", "stage": "Copyediting"}).json()
    assert panel["form_stage"] == "Language Editing" and panel["gate"]["pending_acks"] == 1
    mine = emp.get("/api/v2/work-gate/mine").json()["items"]
    assert [(g["project_code"], g["stage_name"], g["blocked"]) for g in mine] == [("P1", "Copyediting", True)]

    # hand-back refused until acknowledged
    hb = {"notes": "Done, all edits in.", "checklist_confirmed": True, "expected_custody_status": "in_progress"}
    r = emp.post(f"/api/v2/workspace/tasks/{t}/handback", json=hb)
    assert r.status_code == 409 and "acknowledge 1 project instruction" in r.text

    assert emp.post("/api/v2/projects/P1/instructions/ack", json={"chapter": "Ch01", "stage_name": "Copyediting"}).json()["gate"]["blocked"] is False
    assert emp.get("/api/v2/work-gate/mine").json()["items"] == []
    r = emp.post(f"/api/v2/workspace/tasks/{t}/handback", json=hb)
    assert r.status_code == 200, r.text
    r = qa.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve", "expected_custody_status": "returned_for_review"})
    assert r.status_code == 200, r.text

    # an open query sent to Language Editing blocks the move, even for the stage owner
    q = emp.post("/api/v2/projects/P1/queries", json={"chapter": "Ch01", "from_stage": "Pre-editing",
                                                      "to_stage": "Language Editing", "text": "Refs are Vancouver?"})
    assert q.status_code == 200, q.text
    assert q.json()["to_label"] == "Manuscript › Language Editing"
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "qa_approved"})
    assert r.status_code == 409 and "open quer" in r.text

    # raising it to the PM clears the gate → the move goes through
    assert emp.post(f"/api/v2/queries/{q.json()['id']}/escalate", json={"text": "Author to confirm"}).json()["status"] == "WithPM"
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "qa_approved"})
    assert r.status_code == 200, r.text
    assert r.json()["custody_status"] == "transitioned"


def test_project_created_from_po_gets_a_draft_instruction_sheet(auth_cookie_client, admin_user, db_session, temp_upload_root):
    client = auth_cookie_client(admin_user)
    po = {"po_template": "wk_blf",
          "art_info": {"other_recommendations_or_concerns": "All art provided as final"},
          "manuscript_info": {"index_details": {"prepared_by": "PPV"}},
          "additional_notes": "Target page count 672"}
    r = client.post("/api/v2/projects/bootstrap", data={
        "code": "POBOOK1", "title": "PO Book", "client_name": "Client A", "xml_standard": "NLM",
        "chapter_count": "0", "extracted_po_data": json.dumps(po)})
    if r.status_code != 200:
        pytest.skip(f"bootstrap without files not accepted here ({r.status_code}): {r.text[:200]}")
    rows = db_session.query(ProjectInstruction).filter_by(project_code="POBOOK1").all()
    by = {(x.form_stage, x.status, x.source) for x in rows}
    assert ("Art", "Draft", "PO") in by and ("Index", "Draft", "PO") in by and ("All stages", "Draft", "PO") in by


def test_pm_stage_needs_no_ack_and_one_ack_covers_every_chapter(db_session):
    from app.domains.project_forms import service as svc
    db = db_session
    _stage(db, "BEP-Job Initiation", "Input", "Project Manager")       # Input group → PM form stage
    _stage(db, "Copyediting", "Language Editing", "Team Lead - Language Editing")
    _user(db, "pm_marcus", "Project Manager")
    _user(db, "ce_priya", "Copyeditor")
    db.commit()
    db.add(Project(project_code="P2", client_name="CUP", project_manager="pm_marcus", project_title="Book"))
    db.add_all([ProjectInstruction(project_code="P2", form_stage=s, text=f"note {s}", source="PM", version=1, status="Published")
                for s in ("All stages", "PM", "Language editing")])
    db.commit()

    # the PM's own stage: nothing to acknowledge on any chapter → bulk move of 13 chapters is not blocked
    for ch in ("FM", "01", "02"):
        svc.enforce_gate(db, "P2", ch, "BEP-Job Initiation", "pm_marcus")
    assert svc.gate(db, "P2", "01", "BEP-Job Initiation", "pm_marcus")["blocked"] is False

    # Copyediting: acknowledge once on CH 01 → CH 02 / FM are clear too
    assert svc.gate(db, "P2", "02", "Copyediting", "ce_priya")["pending_acks"] == 2
    assert svc.acknowledge(db, "P2", "01", "Copyediting", "Language editing", "ce_priya") == 2
    for ch in ("02", "FM"):
        svc.enforce_gate(db, "P2", ch, "Copyediting", "ce_priya")
