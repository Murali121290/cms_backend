"""Stage owner (person) + group email from Stage Management drive every stage email:
resolver, transition recipients, planning approved, project created, access, backfill, settings API."""
import pytest
from sqlalchemy import text

from app import models
from app.domains.projects.models import Project
from app.domains.workflow import access, stage_service
from app.domains.workflow.models import StageMaster, StageTransitionConfig, WorkflowMaster

PM = access.PROJECT_PM_OWNER


def _stage(db, name, owner_role=None, owner_username=None, group_email=None):
    db.execute(
        text("INSERT INTO stage_master (stage_name, description, roles, owner_designation, owner_username, group_email, "
             "sla_level1, active_status) VALUES (:n, :n, '[]', :o, :u, :g, 3, 1)"),
        {"n": name, "o": owner_role, "u": owner_username, "g": group_email},
    )


def _user(db, username, role, active=True, first_name=None):
    u = models.User(username=username, email=f"{username}@example.com", password_hash="x", role=role,
                    team="Editorial Team", active_status=active, first_name=first_name)
    db.add(u)
    return u


@pytest.fixture()
def world(db_session):
    db = db_session
    for un, role in [("le_ramya", "Team Lead - LE"), ("le_other", "Team Lead - LE"), ("pre_lead", "Team Lead - Pre"),
                     ("pm_anna", "Project Manager"), ("pm_bob", "Project Manager"), ("pm_hyb", "Project Manager"),
                     ("qc_only", "QC Lead"), ("boss", "Admin")]:
        _user(db, un, role, first_name=un.split("_")[-1].title())
    db.commit()
    _stage(db, "Job Initiation", "Project Manager", PM, "ji-team@example.com")
    _stage(db, "Pre-editing", "Team Lead - Pre", "pre_lead", "pre-team@example.com")
    _stage(db, "Language Editing", "Team Lead - LE", "le_ramya", "le-team@example.com")
    _stage(db, "QC", "QC Lead", None, "qc-team@example.com")  # owner not set -> group only, no role fallback
    db.commit()
    for stage, prev, nxt in [("Job Initiation", None, "Pre-editing"), ("Pre-editing", "Job Initiation", "Language Editing"),
                             ("Language Editing", "Pre-editing", "QC"), ("QC", "Language Editing", None)]:
        db.add(WorkflowMaster(workflow_name="WF", stage_name=stage, previous_stage=prev, next_stage=nxt))
    db.add(Project(project_code="P1", project_title="Book One", client_name="CUP", division_code="CUP",
                   workflow_name="WF", project_manager="pm_anna", hybrid_project_manager="pm_hyb", xml_standard="NLM"))
    db.add(Project(project_code="P2", project_title="Book Two", client_name="CUP", division_code="CUP",
                   workflow_name="WF", xml_standard="NLM"))  # no PM
    db.commit()
    return db


@pytest.fixture()
def mails(monkeypatch):
    sent = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    return sent


def _config(db, client, stages, workflow=None):
    db.add(StageTransitionConfig(client_code=client, workflow_name=workflow, stages_config=stages))
    db.commit()


# ── resolver ─────────────────────────────────────────────────────────────────

def test_resolver_named_owner_pm_sentinel_and_unset(world):
    db = world
    assert stage_service.stage_owner_user(db, "Language Editing", "P1").username == "le_ramya"
    # Project's PM: the PM mapped on that project (+ hybrid), never every PM
    assert [u.username for u in stage_service.stage_owner_users(db, "Job Initiation", "P1")] == ["pm_anna", "pm_hyb"]
    assert stage_service.stage_owner_user(db, "Job Initiation", "P1").username == "pm_anna"
    assert stage_service.stage_owner_users(db, "Job Initiation", "P2") == []
    # Not set -> None, even though exactly one user holds the role (no role fallback for recipients)
    assert stage_service.stage_owner_user(db, "QC", "P1") is None
    assert stage_service.stage_recipients(db, "QC", "P1") == ([], "qc-team@example.com")
    assert stage_service.stage_recipients(db, "Language Editing", "P1") == (["le_ramya@example.com"], "le-team@example.com")
    assert stage_service.stage_recipients(db, "Job Initiation", "P1") == (
        ["pm_anna@example.com", "pm_hyb@example.com"], "ji-team@example.com")
    assert stage_service.stage_recipients(db, "Job Initiation", "P2") == ([], "ji-team@example.com")


def test_resolve_by_designation_prefers_named_owner(world):
    db = world
    # Two users hold "Team Lead - LE": the named owner wins over the role match
    assert stage_service.resolve_stage_owner_by_designation(db, "Language Editing", "P1").username == "le_ramya"
    db.query(StageMaster).filter(StageMaster.stage_name == "Language Editing").update({"owner_username": "le_other"})
    db.commit()
    assert stage_service.resolve_stage_owner_by_designation(db, "Language Editing", "P1").username == "le_other"
    # Not set: role match kept for display/access only
    assert stage_service.resolve_stage_owner_by_designation(db, "QC", "P1").username == "qc_only"
    # Project's PM without a project PM -> nobody
    assert stage_service.resolve_stage_owner_by_designation(db, "Job Initiation", "P2") is None


# ── access ───────────────────────────────────────────────────────────────────

def test_named_owner_can_manage_rows(world):
    db = world
    owner = db.query(models.User).filter_by(username="le_ramya").first()
    other = db.query(models.User).filter_by(username="pre_lead").first()
    db.query(StageMaster).filter(StageMaster.stage_name == "QC").update({"owner_username": "pre_lead"})
    db.commit()
    assert access.can_manage_row(db, other, "QC", "P1") is True          # named owner, role doesn't match
    assert access.can_manage_row(db, owner, "QC", "P1") is False
    hyb = db.query(models.User).filter_by(username="pm_hyb").first()
    bob = db.query(models.User).filter_by(username="pm_bob").first()
    assert access.can_manage_row(db, hyb, "Job Initiation", "P1") is True
    assert access.can_manage_row(db, bob, "Job Initiation", "P1") is False


# ── transition emails ────────────────────────────────────────────────────────

def test_transition_recipients_ignore_client_json_owner(world):
    from app.routers.api_v2 import _resolve_transition_extra_vars
    db = world
    _config(db, "CUP", {
        "Pre-editing": {"enabled": True, "stage_owner_username": "le_other", "stage_owner_email": "json@example.com",
                        "stage_group_email": "json-group@example.com", "stage_owner_mode": "user_only"},
        "Language Editing": {"enabled": True, "stage_owner_username": "le_other", "stage_owner_mode": "group_only"},
    })
    project = db.query(Project).filter_by(project_code="P1").first()
    v = _resolve_transition_extra_vars(db, "CUP", "Pre-editing", "Language Editing", project, None, workflow_name="WF")
    assert v["{next_stage_owner_email}"] == "le_ramya@example.com"
    assert v["{next_stage_group_email}"] == "le-team@example.com"
    assert v["{next_stage_owner_emails}"] == "le_ramya@example.com, le-team@example.com"
    assert v["{stage_owner_email}"] == "pre_lead@example.com"
    assert v["{stage_group_email}"] == "pre-team@example.com"
    assert "json" not in " ".join(v.values())

    # Project's PM stage -> the project's PM (+ hybrid) and the group email
    v = _resolve_transition_extra_vars(db, "CUP", "Job Initiation", "Pre-editing", project, None, workflow_name="WF")
    assert v["{stage_owner_emails}"] == "pm_anna@example.com, pm_hyb@example.com, ji-team@example.com"
    # Owner not set -> group email only
    v = _resolve_transition_extra_vars(db, "CUP", "Language Editing", "QC", project, None, workflow_name="WF")
    assert v["{next_stage_owner_emails}"] == "qc-team@example.com"
    assert "qc_only" not in " ".join(v.values())  # no role fallback


# ── planning approved ────────────────────────────────────────────────────────

def _planning(**kw):
    from app.domains.workflow.api_v1 import _send_planning_approved_email
    return _send_planning_approved_email(project_code="P1", dry_run=True, **kw)


def test_planning_approved_recipients_from_stage_management(world):
    _config(world, "CUP", {"Planning Approved": {"enabled": True, "to": ["{workflow_stage_owners}"],
                                                 "cc": ["{project_manager_email}"], "subject": "", "body": ""}})
    res = _planning()
    assert res["to"] == ["pm_anna@example.com", "pm_hyb@example.com", "ji-team@example.com",
                         "pre_lead@example.com", "pre-team@example.com",
                         "le_ramya@example.com", "le-team@example.com", "qc-team@example.com"]
    assert "qc_only@example.com" not in res["to"] and "le_other@example.com" not in res["to"]
    assert res["cc"] == []  # PM + hybrid PM already in TO


def test_planning_approved_not_sent_without_entry_or_disabled(world, mails):
    from app.domains.workflow.api_v1 import _send_planning_approved_email
    assert _planning() is None  # no Transition Notifications entry -> no mail
    _send_planning_approved_email(project_code="P1")
    assert mails == []
    _config(world, "CUP", {"Planning Approved": {"enabled": False}})
    assert _planning() is None


# ── project created ──────────────────────────────────────────────────────────

def test_project_created_email(world, mails):
    from app.domains.workflow.api_v1 import send_project_created_email
    db = world
    pid = db.query(Project).filter_by(project_code="P2").first().id
    db.query(Project).filter_by(project_code="P2").update({"project_manager": "pm_bob"})
    db.commit()
    # No entry anywhere -> nothing sent
    assert send_project_created_email(pid) is None and mails == []
    # Default template, disabled -> nothing sent
    _config(db, "default", {"Project Created": {"enabled": False, "to": ["{workflow_stage_owners}"]}})
    assert send_project_created_email(pid) is None and mails == []
    # Enabled
    rec = db.query(StageTransitionConfig).filter_by(client_code="default").first()
    rec.stages_config = {"Project Created": {"enabled": True, "to": ["{workflow_stage_owners}"],
                                             "cc": ["{project_manager_email}"], "subject": "", "body": ""}}
    db.commit()
    res = send_project_created_email(pid)
    assert len(mails) == 1
    assert mails[0]["to_email"] == ("pm_bob@example.com, ji-team@example.com, pre_lead@example.com, "
                                    "pre-team@example.com, le_ramya@example.com, le-team@example.com, qc-team@example.com")
    assert mails[0]["cc_emails"] is None  # PM already in TO via the Project's PM stage
    assert "P2" in mails[0]["subject"] and "Project Title" in mails[0]["text_body"]
    assert res["to"][0] == "pm_bob@example.com"


def test_project_created_sent_on_bootstrap(world, mails, auth_cookie_client):
    db = world
    _config(db, "default", {"Project Created": {"enabled": True, "to": ["{workflow_stage_owners}"],
                                                "cc": ["{project_manager_email}"], "subject": "New {project_code}",
                                                "body": "Hi\n{project_info_table}"}})
    admin = db.query(models.User).filter_by(username="boss").first()
    db.query(models.User).filter_by(username="boss").update({"access_level": "Admin"})
    db.commit()
    r = auth_cookie_client(admin).post("/api/v2/projects/bootstrap", data={
        "code": "NEW1", "title": "New Book", "client_name": "CUP", "xml_standard": "NLM",
        "chapter_count": "1", "workflow_name": "WF", "project_manager": "pm_bob"})
    assert r.status_code == 200, r.text
    sent = [m for m in mails if m["subject"] == "New NEW1"]
    assert len(sent) == 1
    assert "le_ramya@example.com" in sent[0]["to_email"] and "qc-team@example.com" in sent[0]["to_email"]


# ── backfill ─────────────────────────────────────────────────────────────────

def test_backfill_rule(world):
    db = world
    _stage(db, "Typesetting", "Team Lead - Pre")        # exactly one active user -> that user
    _stage(db, "Copyediting", "Team Lead - LE")         # two users -> not set
    _stage(db, "Proofing", "Senior Project Manager")    # PM role -> sentinel
    _stage(db, "Index", "Nobody Role")                  # none -> not set
    _stage(db, "Art", None)
    db.commit()
    filled = access.backfill_stage_owner_usernames(db)
    db.commit()
    got = {s.stage_name: s.owner_username for s in db.query(StageMaster).all()}
    assert got["Typesetting"] == "pre_lead"
    assert got["Copyediting"] is None
    assert got["Proofing"] == PM
    assert got["Index"] is None and got["Art"] is None
    assert got["QC"] == "qc_only"  # was empty, one QC Lead
    assert got["Language Editing"] == "le_ramya"  # existing value untouched
    assert filled == 3


# ── stage API + settings API ─────────────────────────────────────────────────

def test_stage_api_owner_username_validation(world, client):
    r = client.put("/api/v1/stages/QC", json={"owner_username": "le_other"})
    assert r.status_code == 200, r.text
    assert r.json()["owner_username"] == "le_other"
    assert client.put("/api/v1/stages/QC", json={"owner_username": PM}).json()["owner_username"] == PM
    assert client.put("/api/v1/stages/QC", json={"owner_username": ""}).json()["owner_username"] is None
    assert client.put("/api/v1/stages/QC", json={"owner_username": "ghost"}).status_code == 422
    world.query(models.User).filter_by(username="le_other").update({"active_status": False})
    world.commit()
    assert client.put("/api/v1/stages/QC", json={"owner_username": "le_other"}).status_code == 422
    listed = {s["stage_name"]: s for s in client.get("/api/v1/stages").json()}
    assert listed["Language Editing"]["owner_username"] == "le_ramya"


def test_settings_get_is_read_only_and_put_ignores_owner_fields(world, client):
    db = world
    _config(db, "CUP", {"Pre-editing": {"enabled": True, "stage_owner_username": "le_other",
                                        "stage_group_email": "json@example.com", "subject": "s", "body": "b"}})
    data = client.get("/api/v1/settings/stage-transitions/CUP").json()
    pre = data["stages"]["Pre-editing"]
    assert pre["stage_owner_username"] == "pre_lead"
    assert pre["stage_owner_email"] == "pre_lead@example.com"
    assert pre["stage_group_email"] == "pre-team@example.com"
    pc = data["stages"]["Project Created"]
    assert pc["enabled"] is False and pc["to"] == ["{workflow_stage_owners}"] and pc["cc"] == ["{project_manager_email}"]

    stages = {"Pre-editing": {**pre, "stage_owner_username": "le_other", "stage_owner_email": "x@example.com",
                              "stage_group_email": "x-group@example.com", "stage_owner_mode": "user_only"},
              "Job Initiation": {"enabled": True, "subject": "s", "body": "b"}}
    r = client.put("/api/v1/settings/stage-transitions/CUP", json={"stages": stages})
    assert r.status_code == 200, r.text
    stored = db.query(StageTransitionConfig).filter_by(client_code="CUP").first()
    db.refresh(stored)
    for key in ("stage_owner_username", "stage_owner_email", "stage_group_email", "stage_owner_mode"):
        assert key not in stored.stages_config["Pre-editing"]
    data = client.get("/api/v1/settings/stage-transitions/CUP").json()
    assert data["stages"]["Pre-editing"]["stage_owner_username"] == "pre_lead"
    ji = data["stages"]["Job Initiation"]
    assert ji["stage_owner_username"] == PM and ji["stage_owner_first_name"] == "Project's PM"
    assert ji["stage_owner_email"] is None and ji["stage_group_email"] == "ji-team@example.com"


def test_owner_shown_by_first_and_last_name(world, client):
    from app.routers.api_v2 import _resolve_transition_extra_vars
    db = world
    db.query(models.User).filter_by(username="le_ramya").update({"first_name": "Ramya", "last_name": "T"})
    db.query(models.User).filter_by(username="pre_lead").update({"first_name": None, "last_name": None})
    db.commit()
    _config(db, "CUP", {"Language Editing": {"enabled": True, "subject": "s", "body": "b"},
                        "Pre-editing": {"enabled": True, "subject": "s", "body": "b"}})
    data = client.get("/api/v1/settings/stage-transitions/CUP").json()["stages"]
    le = data["Language Editing"]
    assert (le["stage_owner_first_name"], le["stage_owner_last_name"], le["stage_owner_full_name"]) == ("Ramya", "T", "Ramya T")
    assert data["Pre-editing"]["stage_owner_full_name"] == "pre_lead"  # no name -> username
    project = db.query(Project).filter_by(project_code="P1").first()
    v = _resolve_transition_extra_vars(db, "CUP", "Pre-editing", "Language Editing", project, None, workflow_name="WF")
    assert v["{next_stage_owner_name}"] == "Ramya T"
    assert v["{stage_owner_name}"] == "pre_lead"
    v = _resolve_transition_extra_vars(db, "CUP", "Job Initiation", "Pre-editing", project, None, workflow_name="WF")
    assert v["{stage_owner_name}"] == "Anna"  # Project's PM -> the project's PM by name


# ══ Phase 2 — stage owner by client ══════════════════════════════════════════

def _client(db, division, company):
    from app.domains.clients.models import Client
    c = Client(category_type="organization", contact_type="Customer", company=company, division=division,
               email=f"{company.lower()}@example.com")
    db.add(c)
    db.flush()
    return c


def _set_client_owners(db, stage, mapping):
    db.query(StageMaster).filter(StageMaster.stage_name == stage).update({"client_owners": mapping},
                                                                         synchronize_session=False)
    db.commit()
    db.expire_all()


@pytest.fixture()
def world2(world):
    db = world
    for un in ("sar_p", "vin_m"):
        _user(db, un, "Production Manager", first_name=un.split("_")[0].title())
    _client(db, "BEP001", "Bloomsbury")
    cg = _client(db, "CGRN 001", "Cengage")
    _client(db, "CUP", "Cambridge")
    db.add(Project(project_code="P3", project_title="Book Three", client_name="Bloomsbury", division_code="BEP001",
                   workflow_name="WF", project_manager="pm_bob", xml_standard="NLM"))
    # No division_code: the client code comes from the Client row ("CGRN 001")
    db.add(Project(project_code="P4", project_title="Book Four", client_name="Cengage", client_id=cg.id,
                   workflow_name="WF", project_manager="pm_bob", xml_standard="NLM"))
    db.commit()
    # Keys matched case-/space-insensitively
    _set_client_owners(db, "Language Editing", {" bep001": "sar_p", "cgrn001": "vin_m"})
    _set_client_owners(db, "Job Initiation", {"BEP001": "sar_p"})
    return db


def test_client_owner_resolver(world2):
    db = world2
    ss = stage_service
    assert ss.stage_owner_user(db, "Language Editing", "P3").username == "sar_p"
    assert ss.stage_owner_user(db, "Language Editing", "P4").username == "vin_m"   # via Client.division
    assert ss.stage_owner_user(db, "Language Editing", "P1").username == "le_ramya"  # not listed -> default
    assert ss.stage_owner_user(db, "Language Editing", None, "BEP 001").username == "sar_p"  # StageDetail client
    assert ss.stage_recipients(db, "Language Editing", "P3") == (["sar_p@example.com"], "le-team@example.com")
    # Default "Project's PM" still per project for other clients
    assert [u.username for u in ss.stage_owner_users(db, "Job Initiation", "P1")] == ["pm_anna", "pm_hyb"]
    assert [u.username for u in ss.stage_owner_users(db, "Job Initiation", "P3")] == ["sar_p"]
    assert ss.resolve_stage_owner_by_designation(db, "Language Editing", "P3").username == "sar_p"
    assert ss.resolve_stage_owner_by_designation(db, "Language Editing", "P1").username == "le_ramya"
    assert access.stage_owner_username(db.query(StageMaster).filter_by(stage_name="Language Editing").first(),
                                       "CGRN 001") == "vin_m"
    # Inactive client owner -> the default owner
    db.query(models.User).filter_by(username="sar_p").update({"active_status": False})
    db.commit()
    assert ss.stage_owner_user(db, "Language Editing", "P3").username == "le_ramya"


def test_client_owner_access(world2):
    db = world2
    sar = db.query(models.User).filter_by(username="sar_p").first()
    _set_client_owners(db, "QC", {"BEP001": "sar_p"})
    db.query(StageMaster).filter(StageMaster.stage_name == "QC").update({"owner_username": "le_ramya"})
    db.commit()
    ramya = db.query(models.User).filter_by(username="le_ramya").first()
    assert access.can_manage_row(db, sar, "QC", "P3") is True
    assert access.can_manage_row(db, sar, "QC", "P1") is False
    assert access.can_manage_row(db, ramya, "QC", "P1") is True   # default owner keeps the other clients
    assert access.can_manage_row(db, ramya, "QC", "P3") is False  # BEP001 belongs to its client owner
    assert access.can_manage_row(db, sar, "QC", None, "bep001") is True  # StageDetail client fallback


def test_workspace_row_client_owner(world2):
    from types import SimpleNamespace
    from app.domains.projects.dashboard_service import WorkspaceContext
    db = world2
    ctx = WorkspaceContext(db)
    sar = db.query(models.User).filter_by(username="sar_p").first()
    ctx.set_viewer(sar, access.active_stages(db))
    row = SimpleNamespace(stage_name="Language Editing", project="PX", client="BEP001")
    assert ctx.client_owner_username(row) == "sar_p"
    assert ctx.row_can_manage(row) is True
    assert ctx.client_owner_username(SimpleNamespace(stage_name="Language Editing", project="PX", client="CUP")) is None


def test_transition_placeholders_use_client_owner(world2):
    from app.routers.api_v2 import _resolve_transition_extra_vars
    db = world2
    p3 = db.query(Project).filter_by(project_code="P3").first()
    v = _resolve_transition_extra_vars(db, "BEP001", "Pre-editing", "Language Editing", p3, None, workflow_name="WF")
    assert v["{next_stage_owner_email}"] == "sar_p@example.com"
    assert v["{next_stage_owner_emails}"] == "sar_p@example.com, le-team@example.com"
    p1 = db.query(Project).filter_by(project_code="P1").first()
    v = _resolve_transition_extra_vars(db, "CUP", "Pre-editing", "Language Editing", p1, None, workflow_name="WF")
    assert v["{next_stage_owner_email}"] == "le_ramya@example.com"


def test_planning_and_project_created_use_client_owner(world2, mails):
    from app.domains.workflow.api_v1 import _send_planning_approved_email, send_project_created_email
    db = world2
    _config(db, "default", {
        "Planning Approved": {"enabled": True, "to": ["{workflow_stage_owners}"], "cc": [], "subject": "", "body": ""},
        "Project Created": {"enabled": True, "to": ["{workflow_stage_owners}"], "cc": [], "subject": "", "body": ""},
    })
    res = _send_planning_approved_email(project_code="P3", dry_run=True)
    assert res["to"] == ["sar_p@example.com", "ji-team@example.com", "pre_lead@example.com", "pre-team@example.com",
                         "le-team@example.com", "qc-team@example.com"]
    assert "le_ramya@example.com" not in res["to"] and "pm_bob@example.com" not in res["to"]
    pid = db.query(Project).filter_by(project_code="P4").first().id
    send_project_created_email(pid)
    assert len(mails) == 1
    to = mails[0]["to_email"]
    assert "vin_m@example.com" in to and "le_ramya@example.com" not in to and "pm_bob@example.com" in to


def test_stage_api_client_owners_validation(world2, client):
    r = client.put("/api/v1/stages/Language Editing",
                   json={"client_owners": {" bep 001 ": "sar_p", "cgrn001": "vin_m", "CUP": ""}})
    assert r.status_code == 200, r.text
    assert r.json()["client_owners"] == {"BEP001": "sar_p", "CGRN 001": "vin_m"}  # canonical codes, empty dropped
    listed = {s["stage_name"]: s for s in client.get("/api/v1/stages").json()}
    assert listed["Language Editing"]["client_owners"] == {"BEP001": "sar_p", "CGRN 001": "vin_m"}
    assert listed["QC"]["client_owners"] == {}
    bad = [{"BEP001": "ghost"}, {"NOPE01": "sar_p"}, {"BEP001": PM}]
    for payload in bad:
        assert client.put("/api/v1/stages/QC", json={"client_owners": payload}).status_code == 422, payload
    world2.query(models.User).filter_by(username="vin_m").update({"active_status": False})
    world2.commit()
    assert client.put("/api/v1/stages/QC", json={"client_owners": {"CUP": "vin_m"}}).status_code == 422
    # Saving the stage with its unchanged (now inactive) entry still works
    r = client.put("/api/v1/stages/Language Editing",
                   json={"client_owners": {"BEP001": "sar_p", "CGRN 001": "vin_m"}, "description": "x"})
    assert r.status_code == 200, r.text
    assert client.put("/api/v1/stages/Language Editing", json={"client_owners": None}).json()["client_owners"] == {}


def test_settings_get_lists_client_owners(world2, client):
    db = world2
    db.query(models.User).filter_by(username="sar_p").update({"first_name": "Saranya", "last_name": "P"})
    db.commit()
    _config(db, "CUP", {"Language Editing": {"enabled": True, "subject": "s", "body": "b"}})
    le = client.get("/api/v1/settings/stage-transitions/CUP").json()["stages"]["Language Editing"]
    assert le["stage_owner_username"] == "le_ramya"
    assert le["stage_client_owners"] == [
        {"client_code": "bep001", "client_name": "Bloomsbury", "username": "sar_p", "full_name": "Saranya P",
         "email": "sar_p@example.com"},
        {"client_code": "cgrn001", "client_name": "Cengage", "username": "vin_m", "full_name": "Vin",
         "email": "vin_m@example.com"},
    ]
    stages = {"Language Editing": {**le, "stage_client_owners": [{"client_code": "X", "username": "y"}]}}
    assert client.put("/api/v1/settings/stage-transitions/CUP", json={"stages": stages}).status_code == 200
    stored = db.query(StageTransitionConfig).filter_by(client_code="CUP").first()
    db.refresh(stored)
    assert "stage_client_owners" not in stored.stages_config["Language Editing"]


def test_migration_0089_idempotent(tmp_path):
    import importlib.util
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    path = __import__("pathlib").Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0089_stage_client_owners.py"
    spec = importlib.util.spec_from_file_location("mig0089", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "0088_stage_owner_username"
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE stage_master (id INTEGER PRIMARY KEY, stage_name VARCHAR(100))"))
        conn.execute(sa.text("INSERT INTO stage_master (stage_name) VALUES ('QC')"))
        with Operations.context(MigrationContext.configure(conn)):
            mig.upgrade()
            mig.upgrade()  # second run is a no-op
        cols = {c["name"] for c in sa.inspect(conn).get_columns("stage_master")}
        assert "client_owners" in cols
        assert conn.execute(sa.text("SELECT client_owners FROM stage_master")).scalar() == "{}"
