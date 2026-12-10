"""Plan emails: Project launch · New chapter batch · New Art batch · Plan updated.
Drafts only on the triggering actions (nothing sent until POST /stage-details/plan-email/send), recipients per
track, change detection, batch numbering, Art auto-plan, template upgrade, old -> new dates."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import models
from app.domains.projects.models import Project
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageTransitionConfig, WorkflowMaster

ENABLED = {"enabled": True, "to": ["{workflow_stage_owners}"], "cc": ["{project_manager_email}"]}


def _stage(db, name, owner, group):
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, owner_username, group_email, "
                    "sla_level1, active_status) VALUES (:n, :n, '[]', :u, :g, 2, 1)"),
               {"n": name, "u": owner, "g": group})


def _wf(db, name, stages):
    for i, st in enumerate(stages):
        db.add(WorkflowMaster(workflow_name=name, stage_name=st, previous_stage=stages[i - 1] if i else None,
                              next_stage=stages[i + 1] if i + 1 < len(stages) else None))


@pytest.fixture()
def world(db_session, monkeypatch, app_env):
    db = db_session
    for un in ("pm_anna", "pre_lead", "le_lead", "art_lead", "des_lead"):
        db.add(models.User(username=un, email=f"{un}@example.com", password_hash="x", role="Editor",
                           team="T", active_status=True, first_name=un.split("_")[0].title()))
    db.commit()
    _stage(db, "Pre-editing", "pre_lead", "pre-team@example.com")
    _stage(db, "Language Editing", "le_lead", "le-team@example.com")
    _stage(db, "Art Assessment", "art_lead", "art-team@example.com")
    _stage(db, "Art QC", "art_lead", None)
    _stage(db, "Design clean-up", "des_lead", None)
    db.commit()
    _wf(db, "WF", ["Pre-editing", "Language Editing"])
    _wf(db, "ART", ["Art Assessment", "Art QC"])
    _wf(db, "DES", ["Design clean-up"])
    db.add(Project(project_code="P1", code="P1", project_title="Book One", client_name="CUP", division_code="CUP",
                   workflow_name="WF", project_manager="pm_anna", xml_standard="NLM",
                   file_details={"track_workflows": {"manuscript": "WF", "art": "ART", "design": "DES"}}))
    db.commit()
    return db


@pytest.fixture()
def mails(monkeypatch):
    sent = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    return sent


def _config(db, stages, client="CUP"):
    db.add(StageTransitionConfig(client_code=client, stages_config=stages))
    db.commit()


def _day(n):
    return (datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(days=n)).isoformat()


def _items(chapter, wf, stages, offset=0):
    return [{"chapters": chapter, "stage_name": st, "workflow": wf, "sla": 2,
             "planned_start_date": _day(offset + 2 * i), "planned_end_date": _day(offset + 2 * i + 2)}
            for i, st in enumerate(stages)]


MS = ["Pre-editing", "Language Editing"]
ART = ["Art Assessment", "Art QC"]


def _plan(client, items, reason=None, notify=True):
    r = client.post("/api/v1/stage-details/plan", json={
        "client": "CUP", "project": "P1", "workflow": "WF", "complexity_level": None, "project_manager_name": "pm_anna",
        "reason": reason, "items": items, "notify": notify})
    assert r.status_code == 200, r.text
    return r.json()


def _project(db):
    db.expire_all()
    return db.query(Project).filter_by(project_code="P1").first()


# ── change detection + drafts (nothing sent) ─────────────────────────────────

def test_plan_save_drafts_per_kind_and_nothing_sent(world, client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED})

    # 1. First save -> launch (Batch 1 + Art batch 1 recorded)
    res = _plan(client, _items("01", "WF", MS) + _items("02", "WF", MS) + _items("Ch 01 - Art", "ART", ART))
    assert isinstance(res["items"], list) and len(res["items"]) == 6
    assert [d["kind"] for d in res["email_drafts"]] == ["launch"]
    launch = res["email_drafts"][0]
    assert launch["subject"] == "New Title: CUP | P1: Book One | Launch"
    assert "New Title: CUP | P1: Book One | Launch" in launch["html"]
    assert "Project Code:" not in launch["html"]
    assert "Project Title" not in launch["html"]  # already in the header
    assert "At a glance" in launch["html"] and "Planning schedule" in launch["html"]
    assert "Manuscript · Chapters 01 – 02" in launch["html"] and "Art ·" in launch["html"]
    assert "Batch 1" not in launch["html"]
    assert "Owner" in launch["html"]  # Stage · Start · Due · Owner
    assert mails == []
    p = _project(db)
    assert [(b["kind"], b["no"], b["chapters"]) for b in stage_service.project_batches(p)] == [
        ("art", 1, ["Ch 01 - Art"]), ("chapter", 1, ["01", "02"])]

    # 2. New manuscript chapter -> chapter_batch with only that chapter, manuscript workflow owners only
    res = _plan(client, _items("03", "WF", MS))
    assert [d["kind"] for d in res["email_drafts"]] == ["chapter_batch"]
    cb = res["email_drafts"][0]
    assert cb["chapters"] == ["03"]
    assert "Batch 1 - 1 new chapter - Plan updated" in cb["subject"]  # first delivery = Project launch
    assert set(cb["to"]) == {"pre_lead@example.com", "pre-team@example.com", "le_lead@example.com", "le-team@example.com"}
    assert "art_lead@example.com" not in cb["to"] + cb["cc"] and "des_lead@example.com" not in cb["to"]
    assert cb["cc"] == ["pm_anna@example.com"]
    html = cb["html"]
    assert "Chapters in Batch 1" in html and "Schedule for Batch 1" in html and "Batch history" in html
    assert "Art Assessment" not in html and "Design" not in html
    assert "Plan changes" not in html
    assert "Project now has <b>3 chapters</b> (<b>Project launch + 1 batch</b>)" in html
    assert "Project launch" in html and "Batch 2" not in html
    assert mails == []

    # launch goes to every track's stage owners + group mails (Manuscript, Art, Design), each address once
    assert launch["to"] == ["pre_lead@example.com", "pre-team@example.com", "le_lead@example.com",
                            "le-team@example.com", "art_lead@example.com", "art-team@example.com",
                            "des_lead@example.com"]
    assert launch["cc"] == ["pm_anna@example.com"]

    # 3. New Art chapter -> art_batch, Art workflow owners only
    res = _plan(client, _items("Ch 02 - Art", "ART", ART))
    assert [d["kind"] for d in res["email_drafts"]] == ["art_batch"]
    ab = res["email_drafts"][0]
    assert set(ab["to"]) == {"art_lead@example.com", "art-team@example.com"}
    assert "Art batch 1" in ab["subject"] and "Art schedule" in ab["html"] and "Pre-editing" not in ab["html"]

    # 4. Date-only change on an existing chapter -> plan_updated with old -> new
    moved = _items("01", "WF", MS)
    moved[1]["planned_end_date"] = _day(10)
    res = _plan(client, moved, reason="Author late")
    assert [d["kind"] for d in res["email_drafts"]] == ["plan_updated"]
    pu = res["email_drafts"][0]
    assert "Re-approved" in pu["subject"]
    assert "Changed dates" in pu["html"] and "line-through" in pu["html"]
    assert "05 Dec 2026" in pu["html"] and "11 Dec 2026" in pu["html"] and "Author late" in pu["html"]
    assert mails == []

    # Silent save -> no drafts, batches still recorded
    res = _plan(client, _items("04", "WF", MS), notify=False)
    assert res["email_drafts"] == []
    assert stage_service.project_batches(_project(db), "chapter")[-1]["chapters"] == ["04"]
    assert mails == []


def test_send_endpoint_same_batch_and_overrides(world, client, auth_cookie_client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan(client, _items("01", "WF", MS))
    draft = _plan(client, _items("02", "WF", MS))["email_drafts"][0]
    n_batches = len(stage_service.project_batches(_project(db)))
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    c = auth_cookie_client(pm)

    r = c.post("/api/v1/stage-details/plan-email/send", json={
        "project_code": "P1", "kind": draft["kind"], "chapters": draft["chapters"]})
    assert r.status_code == 200, r.text
    assert r.json()["sent"] is True and r.json()["subject"] == draft["subject"]
    assert len(mails) == 1 and "Batch 1" in mails[0]["subject"]
    assert len(stage_service.project_batches(_project(db))) == n_batches  # no new batch

    r = c.post("/api/v1/stage-details/plan-email/send", json={
        "project_code": "P1", "kind": "chapter_batch", "chapters": ["02"], "subject": "Custom",
        "to": ["x@example.com", "x@example.com"], "cc": ["y@example.com"]})
    assert r.status_code == 200
    assert r.json() == {"sent": True, "subject": "Custom", "to": ["x@example.com"], "cc": ["y@example.com"]}
    assert mails[-1]["to_email"] == "x@example.com" and mails[-1]["cc_emails"] == ["y@example.com"]

    assert c.post("/api/v1/stage-details/plan-email/send", json={"project_code": "P1", "kind": "bogus"}).status_code == 400
    assert client.post("/api/v1/stage-details/plan-email/send",
                       json={"project_code": "P1", "kind": "launch"}).status_code == 401


def test_disabled_template_means_no_draft_and_no_send(world, client, auth_cookie_client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED, "Chapter Batch Planned": {"enabled": False}})
    assert [d["kind"] for d in _plan(client, _items("01", "WF", MS))["email_drafts"]] == ["launch"]
    assert _plan(client, _items("02", "WF", MS))["email_drafts"] == []
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    r = auth_cookie_client(pm).post("/api/v1/stage-details/plan-email/send",
                                    json={"project_code": "P1", "kind": "chapter_batch", "chapters": ["02"]})
    assert r.status_code == 404
    assert mails == []


def test_no_config_no_draft(world, client):
    assert _plan(client, _items("01", "WF", MS))["email_drafts"] == []


# ── preview ──────────────────────────────────────────────────────────────────

def test_preview_kinds(world, client, auth_cookie_client):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan(client, _items("01", "WF", MS) + _items("Ch 01 - Art", "ART", ART))
    _plan(client, _items("Ch 03 - Art", "ART", ART) + _items("Ch 04 - Art", "ART", ART))
    c = auth_cookie_client(db.query(models.User).filter_by(username="pm_anna").first())
    r = c.get("/api/v1/stage-details/planning-email-preview",
              params={"project": "P1", "kind": "art_batch", "chapters": "Ch 03 - Art,Ch 04 - Art"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"subject", "to", "cc", "html_body", "body_text"} <= set(body)
    assert "Art batch 1" in body["subject"] and set(body["to"]) == {"art_lead@example.com", "art-team@example.com"}
    assert "03 – 04" in body["html_body"]
    # default (no kind) keeps working
    assert c.get("/api/v1/stage-details/planning-email-preview", params={"project": "P1"}).status_code == 200
    assert c.get("/api/v1/stage-details/planning-email-preview",
                 params={"project": "P1", "kind": "nope"}).status_code == 422


# ── Art upload auto-plan ─────────────────────────────────────────────────────

def _art_upload(c, pid, number, send_email=None):
    data = {"number": number}
    if send_email is not None:
        data["send_email"] = "true" if send_email else "false"
    return c.post(f"/api/v2/projects/{pid}/chapters/create-with-art", data=data,
                  files={"file": ("fig1.eps", b"x", "application/octet-stream")})


def test_art_upload_creates_plan_and_draft(world, client, auth_cookie_client, mails, temp_upload_root):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan(client, _items("01", "WF", MS))
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    c = auth_cookie_client(pm)
    pid = _project(db).id

    r = _art_upload(c, pid, "1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapters"] == "Ch 01 - Art"
    assert body["plan_rows_created"] == 2 and body["email_queued"] is False
    assert [d["kind"] for d in body["email_drafts"]] == ["art_batch"]
    d = body["email_drafts"][0]
    assert set(d["to"]) == {"art_lead@example.com", "art-team@example.com"}
    assert "1 chapter, 1 figure" in d["subject"] and "eps 1" in d["html"]
    assert mails == []
    db.expire_all()
    assert {s.stage_name for s in db.query(StageDetail).filter_by(project="P1", chapters="Ch 01 - Art")} == set(ART)

    r = _art_upload(c, pid, "2", send_email=False)
    assert r.json()["plan_rows_created"] == 2 and r.json()["email_drafts"] == []
    assert mails == []
    assert [b["no"] for b in stage_service.project_batches(_project(db), "art")] == [1, 2]


def test_art_upload_without_art_workflow_is_skipped(world, auth_cookie_client, mails, temp_upload_root):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    p = _project(db)
    p.file_details = {"track_workflows": {"manuscript": "WF"}}
    db.commit()
    c = auth_cookie_client(db.query(models.User).filter_by(username="pm_anna").first())
    r = _art_upload(c, p.id, "1")
    assert r.status_code == 200, r.text
    assert r.json()["plan_rows_created"] == 0 and r.json()["email_drafts"] == []
    assert r.json()["plan_skipped_reason"]
    db.expire_all()
    assert db.query(StageDetail).filter_by(project="P1").count() == 0
    assert mails == []


# ── batch numbering ──────────────────────────────────────────────────────────

def test_record_batch_existing_project_and_revision(world):
    db = world
    for ch in ("01", "02"):
        db.add(StageDetail(client="CUP", project="P1", chapters=ch, stage_name="Pre-editing", stage_status="In-progress"))
    db.commit()
    p = _project(db)
    assert stage_service.record_batch(db, p, "chapter", ["03"], label="W1") == 2  # existing chapters -> Batch 1
    assert stage_service.record_batch(db, p, "chapter", ["03"]) == 2               # revision: same batch
    assert stage_service.record_batch(db, p, "chapter", ["04", "05"]) == 3
    assert stage_service.record_batch(db, p, "art", ["Ch 01 - Art"]) == 1           # separate counter
    db.commit()
    got = [(b["kind"], b["no"], b["chapters"], b["label"]) for b in stage_service.project_batches(_project(db))]
    assert got[1:4] == [("chapter", 1, ["01", "02"], "Existing chapters"), ("chapter", 2, ["03"], "W1"),
                        ("chapter", 3, ["04", "05"], got[3][3])]


# ── templates ────────────────────────────────────────────────────────────────

def test_upgrade_copies_planning_approved(world):
    from app.domains.workflow.transition_settings_api import PLAN_EVENT_KEYS, migrate_planning_event_templates
    db = world
    _config(db, {"Planning Approved": {"enabled": False, "to": ["a@example.com"], "cc": []},
                 "Plan Updated": {"enabled": True, "subject": "mine", "body": "b"}})
    _config(db, {"Pre-editing": {"enabled": True}}, client="OTHER")
    assert migrate_planning_event_templates(db) == 1
    assert migrate_planning_event_templates(db) == 0  # idempotent
    cfg = db.query(StageTransitionConfig).filter_by(client_code="CUP").first()
    db.refresh(cfg)
    for key in PLAN_EVENT_KEYS:
        assert key in cfg.stages_config
    assert cfg.stages_config["Project Launch"]["enabled"] is False
    assert cfg.stages_config["Project Launch"]["to"] == ["a@example.com"]
    assert cfg.stages_config["Plan Updated"]["subject"] == "mine"  # never overwritten
    other = db.query(StageTransitionConfig).filter_by(client_code="OTHER").first()
    assert "Project Launch" not in other.stages_config


def test_settings_get_lists_plan_templates(world, client):
    data = client.get("/api/v1/settings/stage-transitions/default").json()["stages"]
    for key in ("Project Launch", "Chapter Batch Planned", "Art Batch Planned", "Plan Updated", "Project Created"):
        assert key in data and data[key]["enabled"] is False
        assert data[key]["to"] == ["{workflow_stage_owners}"]
    assert "{batch_chapters_table}" in data["Chapter Batch Planned"]["body"]
    keys = {v["key"] for v in client.get("/api/v1/settings/stage-transitions/variables").json()}
    assert {"{batch_label}", "{batch_chapters_table}", "{batch_schedule_table}", "{plan_changes_table}",
            "{art_summary_table}", "{track_summary}"} <= keys


# ── old -> new dates from history ────────────────────────────────────────────

def test_ensure_rows_writes_history_used_by_plan_updated(world):
    from app.domains.workflow.api_v1 import plan_due_changes
    from app.routers.api_v2 import _ensure_workflow_stage_details_for_chapter
    db = world
    p = _project(db)
    ch = ChapterInfo(client="CUP", project="P1", chapters="05", workflow="WF", status="In-progress")
    db.add(ch)
    db.commit()
    due1 = datetime(2026, 12, 20, 18, tzinfo=timezone.utc)
    _ensure_workflow_stage_details_for_chapter(db, p, ch, workflow_name="WF", due_utc=due1)
    due2 = datetime(2026, 12, 27, 18, tzinfo=timezone.utc)
    _ensure_workflow_stage_details_for_chapter(db, p, ch, workflow_name="WF", due_utc=due2,
                                               explicit_due_update=True, actor_username="pm_anna")
    db.expire_all()
    sds = db.query(StageDetail).filter_by(project="P1", chapters="05").all()
    le = next(s for s in sds if s.stage_name == "Language Editing")
    entry = [h for h in le.history if "before" in h][-1]
    assert entry["changed_by"] == "pm_anna"
    assert entry["before"]["planned_end_date"].startswith("2026-12-20")
    assert entry["after"]["planned_end_date"].startswith("2026-12-27")
    changes = plan_due_changes(sds)
    old, new = changes[("manuscript", "Language Editing")]
    assert old.date().isoformat() == "2026-12-20" and new.date().isoformat() == "2026-12-27"


# ── launch title: no repeated project code ──────────────────────────────────

def test_title_helpers():
    from app.domains.workflow.api_v1 import _client_short, _edition_short, _title_line
    assert _client_short("Wolters Kluwer Health", "KLUPA02") == "WKH"
    assert _client_short("Common Ground Research Networks", "CGRN 001") == "CGRN"
    assert _client_short("Business Expert Press") == "BEP"
    assert _client_short("", "KLUPA02") == "KLUPA"
    assert _edition_short("5th Edition") == "5e"
    assert _edition_short("3") == "3e"
    assert _edition_short("Fifth") == "5e"
    assert _edition_short("1") == "" and _edition_short(None) == "" and _edition_short("First Edition") == ""
    assert _edition_short("Revised") == "Revised"
    assert _title_line("Hashemi_190827", "MRI: The Basics", "5th Edition") == "Hashemi_190827: MRI: The Basics, 5e"
    assert _title_line("Test_Dec_12345", "Test_Dec_12345") == "Test_Dec_12345"
    assert _title_line("Test_Dec_12345", " test_dec_12345 ") == "Test_Dec_12345"
    assert _title_line("P1", "", "2") == "P1, 2e"
    assert _title_line("T1", "Study Guide, 11e: Patient Care", "11th Edition") == "T1: Study Guide, 11e: Patient Care"
    assert _title_line("T1", "Basics, 3rd Edition", "3") == "T1: Basics, 3rd Edition"


def test_ma_first_inputs_row_does_not_turn_launch_into_batch(world, client):
    """An MA-first project already has its 'Inputs' Manuscript Analysis row before the PM's first plan."""
    db = world
    _stage(db, "Manuscript Analysis", "pre_lead", None)
    db.commit()
    db.add(StageDetail(project="P1", chapters="Inputs", stage_name="Manuscript Analysis", client="CUP",
                       workflow="", stage_status="Completed"))
    db.commit()
    _config(db, {"Planning Approved": ENABLED})
    res = _plan(client, _items("01", "WF", MS) + _items("02", "WF", MS))
    assert [d["kind"] for d in res["email_drafts"]] == ["launch"]
    assert "Batch 0" not in res["email_drafts"][0]["html"]
    res = _plan(client, _items("03", "WF", MS))
    cb = res["email_drafts"][0]
    assert cb["kind"] == "chapter_batch" and "Batch 1" in cb["subject"]


def test_art_batch_name_when_no_art_at_launch(world, client):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan(client, _items("01", "WF", MS))                      # launch without Art
    ab = _plan(client, _items("Ch 01 - Art", "ART", ART))["email_drafts"][0]
    assert ab["kind"] == "art_batch" and "Art batch 1" in ab["subject"] and "Project launch" not in ab["subject"]
    p = _project(db)
    assert stage_service.batch_name(p, "art", 1) == "Art batch 1"
    assert stage_service.batch_name(p, "chapter", 1) == "Project launch"


def test_launch_title_when_title_equals_code(world, client):
    db = world
    p = _project(db)
    p.project_title = "P1"
    p.edition = "5th Edition"
    db.commit()
    _config(db, {"Planning Approved": ENABLED})
    launch = _plan(client, _items("01", "WF", MS))["email_drafts"][0]
    assert launch["subject"] == "New Title: CUP | P1, 5e | Launch"
    header = launch["html"].split("Hi Team")[0]
    assert header.count("P1") == 1


def test_launch_project_table_mirrors_project_details(world, client):
    db = world
    p = _project(db)
    p.composition, p.project_type, p.billing_type, p.alt_text = "Medium", "FB", "full", "yes"
    p.customer_contact, p.edition = "ed@example.com", "5th Edition"
    db.commit()
    _config(db, {"Planning Approved": ENABLED})
    html = _plan(client, _items("01", "WF", MS))["email_drafts"][0]["html"]
    body = html.split("Hi Team")[1]
    assert body.upper().count("PROJECT INFORMATION") == 1 and "Publication Details" in body
    assert body.index("Customer Name") < body.index("Division Code") < body.index("Customer Contact") < body.index("Workflow")
    assert ">Medium<" in body and "Level 2" not in body          # composition as stored, like Project Details
    assert "Full Book-FB" in body and ">Full<" in body and ">Yes<" in body
    assert "Project Code" not in body and "Project Title" not in body and "Edition" not in body  # in the header
    assert "Priority" not in body and "Copyediting Level" not in body


def test_upgrade_rewrites_only_untouched_launch_subject(world):
    from app.domains.workflow.transition_settings_api import migrate_planning_event_templates
    db = world
    old = "New title - {client_name} - {project_code} : {project_title} - Project launch"
    _config(db, {"Project Launch": {"enabled": True, "subject": old}})
    _config(db, {"Project Launch": {"enabled": True, "subject": "My own {project_code}"}}, client="OTHER")
    assert migrate_planning_event_templates(db) == 1
    db.expire_all()
    rows = {r.client_code: r.stages_config for r in db.query(StageTransitionConfig).all()}
    assert rows["CUP"]["Project Launch"]["subject"] == "New Title: {client_short} | {project_title_line} | Launch"
    assert rows["CUP"]["Project Launch"]["enabled"] is True
    assert rows["OTHER"]["Project Launch"]["subject"] == "My own {project_code}"


def test_upgrade_turns_ma_triggered_detail_lines_into_table(world):
    from app.domains.workflow.transition_settings_api import (
        _OLD_MA_DETAILS_LINES,
        migrate_planning_event_templates,
    )
    db = world
    body = "Hi {ma_owner},\n\n" + _OLD_MA_DETAILS_LINES + "\nThanks"
    done = "Hi {pm_name},\n{summary_line}\n\n{created_chapters_table}\n\nCompleted by: {actor}\nPlease plan."
    _config(db, {
        "Manuscript Analysis Triggered": {"enabled": True, "body": body},
        "Manuscript Analysis Completed": {"enabled": True, "body": done},
    })
    _config(db, {"Manuscript Analysis Triggered": {"enabled": True, "body": "Folder: mine\nThanks"}}, client="OTHER")
    assert migrate_planning_event_templates(db) == 1
    db.expire_all()
    rows = {r.client_code: r.stages_config for r in db.query(StageTransitionConfig).all()}
    assert rows["CUP"]["Manuscript Analysis Triggered"]["body"] == "Hi {ma_owner},\n\n{ma_details_table}\n\nThanks"
    assert rows["CUP"]["Manuscript Analysis Completed"]["body"] == (
        "Hi {pm_name},\n{summary_line}\n\n{ma_details_table}\n\n{created_chapters_table}\n\nPlease plan."
    )
    assert rows["OTHER"]["Manuscript Analysis Triggered"]["body"] == "Folder: mine\nThanks"
    assert migrate_planning_event_templates(db) == 0
