"""Samples (chapter-linked, own workflow each), trial projects, and adding / removing stages after approval."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import models
from app.domains.clients.models import Client
from app.domains.projects.models import Project
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, WorkflowMaster

NOW = datetime.now(timezone.utc)


def _wf(db, name, stages, *, track=None, divs=("SPC",)):
    for i, st in enumerate(stages):
        db.add(WorkflowMaster(workflow_name=name, stage_name=st, previous_stage=stages[i - 1] if i else None,
                              next_stage=stages[i + 1] if i < len(stages) - 1 else None, division_codes=list(divs),
                              active_status=True, track=track))


@pytest.fixture()
def world(db_session, tmp_path, monkeypatch):
    from app.services import file_service
    monkeypatch.setattr(file_service, "UPLOAD_DIR", str(tmp_path))
    db = db_session
    for st in ("Job Initiation", "Pre-editing", "Fact Check", "Language Editing", "Typesetting", "Indexing",
               "Design Sample", "Sample typesetting", "Sample to PM", "Client review"):
        db.execute(text("INSERT INTO stage_master (stage_name, description, roles, active_status) "
                        "VALUES (:n, :n, '[]', 1)"), {"n": st})
    _wf(db, "WF-M", ["Job Initiation", "Pre-editing", "Language Editing", "Typesetting", "Indexing"], track="manuscript")
    _wf(db, "SPC-Design Sample", ["Job Initiation", "Design Sample", "Sample to PM", "Client review"], track="sample")
    _wf(db, "SPC-Typesetting Sample", ["Job Initiation", "Sample typesetting", "Sample to PM"], track="sample")
    _wf(db, "BEP-Sample", ["Job Initiation", "Sample to PM"], track="sample", divs=("BEP",))
    admin = models.User(username="boss", email="boss@example.com", password_hash="x", role="Admin", team="Admin",
                        first_name="Boss", access_level="Admin")
    pm = models.User(username="pm_x", email="pm_x@example.com", password_hash="x", role="Copyeditor", team="Editorial",
                     first_name="Other")
    db.add_all([admin, pm])
    client = Client(category_type="organization", contact_type="Customer", company="Springer", division="SPC",
                    email="spc@example.com")
    db.add(client)
    p = Project(project_code="BK1", project_title="Book 1", client_name="Springer", division_code="SPC",
                project_manager="boss", status="Active", actual_pages=0,
                workflow_name="WF-M", file_details={"track_workflows": {"manuscript": "WF-M"}})
    db.add(p)
    db.commit()

    def chapter(no, done: list[str], current: str | None, status="In-progress"):
        db.add(ChapterInfo(client="SPC", project="BK1", chapters=no, chapter_title=f"Chapter {no}",
                           stage_name=current, status=status,
                           workflow="WF-M", stage_level=1))
        names = ["Job Initiation", "Pre-editing", "Language Editing", "Typesetting", "Indexing"]
        for lvl, st in enumerate(names, start=1):
            is_done, is_cur = st in done, st == current
            db.add(StageDetail(client="SPC", project="BK1", chapters=no, stage_name=st, stage_level=lvl,
                               workflow="WF-M", stage_status="Completed" if is_done else "In-progress",
                               actual_start_date=NOW - timedelta(days=3) if (is_done or is_cur) else None,
                               actual_end_date=NOW - timedelta(days=1) if is_done else None,
                               planned_start_date=NOW + timedelta(days=lvl * 2),
                               planned_end_date=NOW + timedelta(days=lvl * 2 + 1)))

    chapter("01", ["Job Initiation", "Pre-editing", "Language Editing", "Typesetting", "Indexing"], None, status="complete")
    chapter("02", ["Job Initiation", "Pre-editing"], "Language Editing")
    chapter("03", [], "Job Initiation")
    db.commit()
    return {"db": db, "admin": admin, "pm": pm, "project": p, "client": client}


@pytest.fixture()
def as_user(auth_cookie_client):
    return lambda u: auth_cookie_client(u)


# ── track rule ────────────────────────────────────────────────────────────────

def test_track_rule():
    t = stage_service.chapter_track
    assert t("Ch 01 - Sample") == "sample" and t("Book - Sample") == "sample" and t("Sample 01") == "sample"
    assert t("Ch 01 - Art") == "art" and t("Design") == "design" and t("01") == "manuscript"
    assert stage_service.linked_chapter("Ch 1 - Sample") == "01"
    assert stage_service.linked_chapter("Book - Sample") == "Book"
    assert stage_service.sample_label("3") == "Ch 03 - Sample" and stage_service.sample_label("Book") == "Book - Sample"
    # front / back matter samples
    assert stage_service.sample_label("FM") == "FM - Sample" and stage_service.sample_label("bm") == "BM - Sample"
    assert t("FM - Sample") == "sample" and t("BM - Sample") == "sample"
    assert stage_service.linked_chapter("FM - Sample") == "FM" and stage_service.linked_chapter("BM - Sample") == "BM"
    with pytest.raises(ValueError):
        stage_service.sample_label("x")


# ── samples ───────────────────────────────────────────────────────────────────

def test_sample_workflows_are_the_clients_only(world, as_user):
    c = as_user(world["admin"])
    r = c.get(f"/api/v2/projects/{world['project'].id}/sample-workflows")
    assert r.status_code == 200, r.text
    assert [w["name"] for w in r.json()["workflows"]] == ["SPC-Design Sample", "SPC-Typesetting Sample"]
    assert r.json()["workflows"][0]["stages"][1] == "Design Sample"


def test_two_samples_run_different_workflows(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    r1 = c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "1", "workflow": "SPC-Design Sample",
                                                         "due_date": (NOW + timedelta(days=10)).date().isoformat()})
    assert r1.status_code == 200, r1.text
    r2 = c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "02", "workflow": "SPC-Typesetting Sample"})
    assert r2.status_code == 200, r2.text
    assert r1.json()["chapter"] == "Ch 01 - Sample" and r2.json()["chapter"] == "Ch 02 - Sample"
    db.expire_all()
    rows = lambda ch: {s.stage_name for s in db.query(StageDetail).filter_by(project="BK1", chapters=ch)}  # noqa: E731
    assert rows("Ch 01 - Sample") == {"Job Initiation", "Design Sample", "Sample to PM", "Client review"}
    assert rows("Ch 02 - Sample") == {"Job Initiation", "Sample typesetting", "Sample to PM"}
    ci = db.query(ChapterInfo).filter_by(project="BK1", chapters="Ch 01 - Sample").one()
    assert ci.workflow == "SPC-Design Sample" and ci.stage_name == "Job Initiation"
    # the project's track workflows are untouched (a second sample never overwrites the first)
    assert db.get(Project, pid).file_details["track_workflows"] == {"manuscript": "WF-M"}
    # duplicate / other client's workflow / missing chapter / not allowed
    assert c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "01", "workflow": "SPC-Design Sample"}).status_code == 409
    assert c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "03", "workflow": "BEP-Sample"}).status_code == 422
    assert c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "09", "workflow": "SPC-Design Sample"}).status_code == 422
    assert as_user(world["pm"]).post(f"/api/v2/projects/{pid}/samples",
                                     json={"chapter": "03", "workflow": "SPC-Design Sample"}).status_code == 403


def test_trial_create_and_convert(world, as_user):
    """A trial is only the project (MA-first, Planning); its samples come in through Inputs → MA → mapping."""
    db = world["db"]
    c = as_user(world["admin"])
    r = c.post("/api/v2/projects/trial", json={"code": "SPC_Trial_1", "client_id": world["client"].id,
                                               "due_date": (NOW + timedelta(days=30)).date().isoformat()})
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    p = db.get(Project, tid)
    assert p.kind == "trial" and p.division_code == "SPC" and p.status == "Planning"
    assert p.file_details["ma_first"]["enabled"] is True
    assert db.query(ChapterInfo).filter_by(project="SPC_Trial_1").count() == 0
    # samples arrive later (as chapter mapping would create them); the plan is kept on convert
    db.add(ChapterInfo(client="SPC", project="SPC_Trial_1", chapters="Ch 01 - Sample", chapter_title="S",
                       workflow="", status="Received", stage_level=1))
    p.status = "Active"
    db.commit()
    r = c.post(f"/api/v2/projects/{tid}/convert-to-production")
    assert r.status_code == 200, r.text
    assert r.json()["created_chapters"] == []
    db.expire_all()
    p = db.get(Project, tid)
    assert p.kind == "production" and p.status == "Active"
    assert [c.chapters for c in db.query(ChapterInfo).filter_by(project="SPC_Trial_1")] == ["Ch 01 - Sample"]
    assert c.post(f"/api/v2/projects/{tid}/convert-to-production").status_code == 409


def _mapped_sample(db, project_code, label, workflow=""):
    """A sample as chapter mapping (Type = Sample) creates it: no plan rows, workflow from the track or empty."""
    ci = ChapterInfo(client="SPC", project=project_code, chapters=label, chapter_title=label, workflow=workflow,
                     status="Received", stage_level=1)
    db.add(ci)
    db.commit()
    return ci


def test_pm_chooses_sample_workflow(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    s1 = _mapped_sample(db, "BK1", "Ch 02 - Sample")
    s2 = _mapped_sample(db, "BK1", "Ch 03 - Sample")
    url = f"/api/v2/projects/{pid}/sample-workflow"
    # not this client's / not a sample workflow
    assert c.put(url, json={"workflow": "BEP-Sample"}).status_code == 422
    assert c.put(url, json={"workflow": "WF-M"}).status_code == 422
    assert as_user(world["pm"]).put(url, json={"workflow": "SPC-Design Sample"}).status_code == 403
    # the project's Sample workflow → every unplanned sample
    r = c.put(url, json={"workflow": "SPC-Design Sample"})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["chapters"]) == ["Ch 02 - Sample", "Ch 03 - Sample"]
    db.expire_all()
    assert db.get(Project, pid).file_details["track_workflows"]["sample"] == "SPC-Design Sample"
    assert db.get(ChapterInfo, s1.id).workflow == "SPC-Design Sample"
    assert db.get(ChapterInfo, s1.id).stage_name == "Job Initiation"
    # one sample switched to another sample workflow (a book needing two kinds of sample)
    r = c.put(url, json={"workflow": "SPC-Typesetting Sample", "chapters": ["Ch 03 - Sample"]})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ChapterInfo, s2.id).workflow == "SPC-Typesetting Sample"
    assert db.get(ChapterInfo, s1.id).workflow == "SPC-Design Sample"
    assert db.get(Project, pid).file_details["track_workflows"]["sample"] == "SPC-Design Sample"
    # once planned it can't change here (Edit stages does that)
    db.add(StageDetail(client="SPC", project="BK1", chapters="Ch 03 - Sample", stage_name="Job Initiation",
                       stage_level=1, workflow="SPC-Typesetting Sample", stage_status="In-progress",
                       planned_start_date=NOW, planned_end_date=NOW + timedelta(days=1)))
    db.commit()
    assert c.put(url, json={"workflow": "SPC-Design Sample", "chapters": ["Ch 03 - Sample"]}).status_code == 409
    r = c.put(url, json={"workflow": "SPC-Typesetting Sample"})
    assert r.json()["chapters"] == ["Ch 02 - Sample"]
    assert c.put(url, json={"workflow": "SPC-Design Sample", "chapters": ["07"]}).status_code == 422


def test_step_a_sample_track_is_optional_and_applied(world, as_user):
    db = world["db"]
    c = as_user(world["admin"])
    p = Project(project_code="BK2", project_title="Book 2", client_name="Springer", division_code="SPC",
                client_id=world["client"].id, project_manager="boss", status="Planning", actual_pages=0,
                file_details={"ma_first": {"enabled": True, "step": "done", "batches": {}}})
    db.add(p)
    db.commit()
    s = _mapped_sample(db, "BK2", "Ch 01 - Sample")
    url = f"/api/v2/projects/{p.id}/apply-workflows"
    # samples only (live chapters come later): some track must be chosen; Manuscript isn't required yet
    r = c.post(url, json={"tracks": {}, "skipped_stages": {}})
    assert r.status_code == 422 and "at least one track" in r.text
    assert c.post(url, json={"tracks": {"sample": "BEP-Sample"}, "skipped_stages": {}}).status_code == 422
    r = c.post(url, json={"tracks": {"sample": "SPC-Design Sample"}, "skipped_stages": {}})
    assert r.status_code == 200, r.text
    db.expire_all()
    p = db.get(Project, p.id)
    assert p.file_details["track_workflows"]["sample"] == "SPC-Design Sample"
    assert "Manuscript Analysis" in p.file_details["skipped_stages"]["sample"]
    assert db.get(ChapterInfo, s.id).workflow == "SPC-Design Sample"
    # once a manuscript chapter exists, the Manuscript workflow is required again
    db.add(ChapterInfo(client="SPC", project="BK2", chapters="01", chapter_title="C1", workflow="",
                       status="Received", stage_level=1))
    db.commit()
    r = c.post(url, json={"tracks": {"sample": "SPC-Design Sample"}, "skipped_stages": {}})
    assert r.status_code == 422 and "Manuscript" in r.text
    r = c.post(url, json={"tracks": {"sample": "SPC-Design Sample", "manuscript": "WF-M"}, "skipped_stages": {}})
    assert r.status_code == 200, r.text
    # the Sample workflow is optional: a new sample without one is left as it is
    s2 = _mapped_sample(db, "BK2", "Ch 02 - Sample")
    r = c.post(url, json={"tracks": {"manuscript": "WF-M"}, "skipped_stages": {}})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert (db.get(ChapterInfo, s2.id).workflow or "") == ""


def test_samples_first_then_live_chapters(world, as_user):
    """Samples planned first make the project Active; the live chapters (with art created at MA Complete, before
    any Art workflow exists) still get their workflows in Step A, and their first plan is the Project launch."""
    db = world["db"]
    c = as_user(world["admin"])
    _wf(db, "ART-WF", ["Job Initiation", "Art Assessment"], track="art")
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, active_status) "
                    "VALUES ('Art Assessment', 'Art Assessment', '[]', 1)"))
    p = Project(project_code="BK3", project_title="Book 3", client_name="Springer", division_code="SPC",
                client_id=world["client"].id, project_manager="boss", status="Active", actual_pages=0,
                file_details={"ma_first": {"enabled": True, "step": "done", "batches": {}},
                              "track_workflows": {"sample": "SPC-Design Sample"}})
    db.add(p)
    db.commit()
    _mapped_sample(db, "BK3", "Ch 01 - Sample", workflow="SPC-Design Sample")
    db.add(StageDetail(client="SPC", project="BK3", chapters="Ch 01 - Sample", stage_name="Job Initiation",
                       stage_level=1, workflow="SPC-Design Sample", stage_status="In-progress",
                       planned_start_date=NOW, planned_end_date=NOW + timedelta(days=1)))
    db.add(ChapterInfo(client="SPC", project="BK3", chapters="01", chapter_title="C1", workflow="",
                       status="Received", stage_level=1))
    db.commit()

    # MA Complete of batch 2 with art, no Art workflow yet: the art chapter is created, workflow left empty
    from app.routers import ma_inputs
    state = {"batch_art": {"rows": [{"part": "CH", "no": "01", "label": "Ch 01 - Art", "art": 12, "path": ""}]},
             "created_chapters": ["01"]}
    monkey_saved = []
    orig = ma_inputs._save_batch_state
    ma_inputs._save_batch_state = lambda project, batch, fn: monkey_saved.append(fn)
    try:
        made = ma_inputs._create_batch_art_chapters(db, p, state, 2)
    finally:
        ma_inputs._save_batch_state = orig
    db.commit()
    assert made == ["Ch 01 - Art"]
    art = db.query(ChapterInfo).filter_by(project="BK3", chapters="Ch 01 - Art").one()
    assert (art.workflow or "") == "" and art.tat_counts["counts"]["art_planned"] == 12

    # Step A is still open for the live chapters (only samples were planned)
    r = c.post(f"/api/v2/projects/{p.id}/apply-workflows",
               json={"tracks": {"manuscript": "WF-M", "art": "ART-WF"}, "skipped_stages": {}})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(ChapterInfo).filter_by(project="BK3", chapters="01").one().workflow == "WF-M"
    assert db.query(ChapterInfo).filter_by(project="BK3", chapters="Ch 01 - Art").one().workflow == "ART-WF"
    assert db.get(Project, p.id).file_details["track_workflows"]["sample"] == "SPC-Design Sample"

    # their first plan is the Project launch, not a batch
    d = (NOW + timedelta(days=2)).isoformat()
    r = c.post("/api/v1/stage-details/plan", json={
        "client": "SPC", "project": "BK3", "workflow": "WF-M", "complexity_level": None,
        "project_manager_name": "boss", "notify": False,
        "items": [{"chapters": "01", "stage_name": "Job Initiation", "workflow": "WF-M", "sla": 1,
                   "planned_start_date": d, "planned_end_date": d}]})
    assert r.status_code == 200, r.text
    db.expire_all()
    batches = db.get(Project, p.id).file_details.get("batches") or []
    assert [(b["kind"], b.get("launch")) for b in batches] == [("chapter", True)]

    # now manuscript work is planned: Step A is locked
    r = c.post(f"/api/v2/projects/{p.id}/apply-workflows",
               json={"tracks": {"manuscript": "WF-M"}, "skipped_stages": {}})
    assert r.status_code == 409


def test_project_summary_has_kind_and_eisbn(world, as_user):
    db, pid = world["db"], world["project"].id
    p = db.get(Project, pid)
    p.file_details = {**p.file_details, "ebook_isbn": "9781111111111"}
    db.commit()
    body = as_user(world["admin"]).get(f"/api/v2/projects/{pid}").json()
    proj = body.get("project", body)
    assert proj["kind"] == "production" and proj["eisbn_no"] == "9781111111111"


def test_reports_hide_samples_and_trials_by_default(world, as_user):
    c = as_user(world["admin"])
    pid = world["project"].id
    assert c.post(f"/api/v2/projects/{pid}/samples", json={"chapter": "01", "workflow": "SPC-Design Sample"}).status_code == 200
    r = c.post("/api/v2/projects/trial", json={"code": "TR1", "client_id": world["client"].id})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/v2/projects/{r.json()['id']}/samples",
                  json={"chapter": "01", "workflow": "SPC-Design Sample"}).status_code == 200
    rows = lambda **p: {(r["project"], r["chapter"]) for r in  # noqa: E731
                        c.get("/api/v2/reports/ops/schedules", params=p).json()["rows"]}
    default = rows()
    assert ("BK1", "02") in default and ("BK1", "Ch 01 - Sample") not in default and ("TR1", "Ch 01 - Sample") not in default
    assert rows(track="sample") == {("BK1", "Ch 01 - Sample")}
    assert rows(track="sample", include_trial="true") == {("BK1", "Ch 01 - Sample"), ("TR1", "Ch 01 - Sample")}
    data = c.get("/api/v2/reports/ops/schedules", params={"track": "sample"}).json()
    assert "sample" in data["options"]["tracks"] and data["options"]["has_trial"] is True
    assert data["rows"][0]["track"] == "sample"


# ── stage edits ───────────────────────────────────────────────────────────────

def _edit(c, pid, path="", **body):
    return c.post(f"/api/v2/projects/{pid}/stage-edits{path}", json=body)


def test_add_stage_moves_only_chapters_not_past_it(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    body = {"action": "add", "stage": "Fact Check", "after": "Pre-editing", "track": "manuscript"}
    pv = _edit(c, pid, "/preview", **body)
    assert pv.status_code == 200, pv.text
    assert [a["chapter"] for a in pv.json()["affected"]] == ["03"]
    reasons = {n["chapter"]: n["reason"] for n in pv.json()["not_affected"]}
    assert reasons == {"01": "completed", "02": "already past Pre-editing"}
    assert _edit(c, pid, **body).status_code == 422          # reason is required
    r = _edit(c, pid, **body, reason="Client asked for a fact check")
    assert r.status_code == 200, r.text
    copy = r.json()["affected"][0]["to_workflow"]
    assert copy == "WF-M · BK1 · v1"
    db.expire_all()
    ci3 = db.query(ChapterInfo).filter_by(project="BK1", chapters="03").one()
    assert ci3.workflow == copy
    assert {s.workflow for s in db.query(StageDetail).filter_by(project="BK1", chapters="03")} == {copy}
    assert db.query(StageDetail).filter_by(project="BK1", chapters="03", stage_name="Fact Check").count() == 1
    assert stage_service.next_stage_name(db, copy, "Pre-editing") == "Fact Check"
    # chapter 02 and the shared workflow are untouched
    assert db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one().workflow == "WF-M"
    assert stage_service.next_stage_name(db, "WF-M", "Pre-editing") == "Language Editing"
    # the copy is private: hidden from Workflow Management / pickers, but readable by name
    names = {w["workflow_name"] for w in c.get("/api/v1/workflows/all").json()}
    assert copy not in names and "WF-M" in names
    assert c.get(f"/api/v1/workflows/{copy}").status_code == 200
    p = db.get(Project, pid)
    assert p.file_details["track_workflows"]["manuscript"] == copy
    assert p.file_details["stage_edits_history"][-1]["chapters"] == ["03"]


def test_remove_stage_keeps_history_and_versions(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    r = _edit(c, pid, action="remove", stage="Indexing", track="manuscript", reason="Client does the index")
    assert r.status_code == 200, r.text
    assert sorted(a["chapter"] for a in r.json()["affected"]) == ["02", "03"]
    db.expire_all()
    assert db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Indexing").count() == 0
    assert db.query(StageDetail).filter_by(project="BK1", chapters="01", stage_name="Indexing").count() == 1
    v1 = db.query(ChapterInfo).filter_by(project="BK1", chapters="03").one().workflow
    assert v1 == "WF-M · BK1 · v1"
    # removing the stage a chapter is in is refused for that chapter
    r = _edit(c, pid, "/preview", action="remove", stage="Language Editing", chapters=["02"])
    assert r.json()["affected"] == [] and "already in or past" in r.json()["not_affected"][0]["reason"]
    assert _edit(c, pid, action="remove", stage="Language Editing", chapters=["02"], reason="x").status_code == 409
    # a second edit makes v2 for chapter 03 only
    r = _edit(c, pid, action="remove", stage="Typesetting", chapters=["03"], reason="Typeset by client")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(ChapterInfo).filter_by(project="BK1", chapters="03").one().workflow == "WF-M · BK1 · v2"
    assert db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one().workflow == v1
    assert db.query(WorkflowMaster).filter_by(workflow_name="WF-M · BK1 · v2").count() == 3


def test_stage_edit_drafts_schedule_revised_mail(world, as_user, app_env, monkeypatch):
    from app.domains.notifications import email_service
    from app.domains.workflow.models import StageTransitionConfig
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    db, pid = world["db"], world["project"].id
    db.add(models.User(username="fc_lead", email="fc_lead@example.com", password_hash="x", role="Editor",
                       team="T", active_status=True, first_name="Fc"))
    db.execute(text("UPDATE stage_master SET owner_username='fc_lead', group_email='fc-team@example.com' "
                    "WHERE stage_name='Fact Check'"))
    db.add(StageTransitionConfig(client_code="SPC", stages_config={
        "Plan Updated": {"enabled": True, "to": ["{workflow_stage_owners}"], "cc": ["{project_manager_email}"]}}))
    db.commit()
    r = _edit(as_user(world["admin"]), pid, action="add", stage="Fact Check", after="Pre-editing",
              track="manuscript", reason="Client asked for a fact check")
    assert r.status_code == 200, r.text
    drafts = r.json()["email_drafts"]
    assert [d["kind"] for d in drafts] == ["plan_updated"] and drafts[0]["stage_edit"] is True
    d = drafts[0]
    assert "fc_lead@example.com" in d["to"] and "fc-team@example.com" in d["to"]
    assert "Stage added" in d["html"] and "Fact Check" in d["html"] and "after Pre-editing" in d["html"]
    assert "Schedule revised - Stage added — Fact Check" in d["subject"] and "Schedule revised" in d["html"]
    assert "a stage was added" in d["html"]
    assert sent == []   # a draft only: the PM approves it in the popup


def test_add_after_last_stage_can_reopen_completed_chapters(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    body = {"action": "add", "stage": "Fact Check", "after": "Indexing", "track": "manuscript"}
    pv = _edit(c, pid, "/preview", **body).json()
    assert sorted(a["chapter"] for a in pv["affected"]) == ["02", "03"]          # not finished yet
    assert "Reopen completed chapters" in pv["not_affected"][0]["reason"]          # 01 is complete
    pv = _edit(c, pid, "/preview", **body, reopen_completed=True).json()
    assert {a["chapter"]: a["reopened"] for a in pv["affected"]} == {"01": True, "02": False, "03": False}
    done_before = {r.stage_name: (r.stage_status, r.actual_end_date) for r in
                   db.query(StageDetail).filter_by(project="BK1", chapters="01")}
    r = _edit(c, pid, **body, reopen_completed=True, reason="Client wants a final fact check")
    assert r.status_code == 200, r.text
    db.expire_all()
    ci = db.query(ChapterInfo).filter_by(project="BK1", chapters="01").one()
    assert ci.stage_name == "Fact Check" and ci.status == "In-progress"
    fc = db.query(StageDetail).filter_by(project="BK1", chapters="01", stage_name="Fact Check").one()
    assert fc.stage_status == "In-progress" and fc.actual_start_date is not None and fc.planned_end_date
    # finished stages untouched
    for row in db.query(StageDetail).filter_by(project="BK1", chapters="01"):
        if row.stage_name != "Fact Check":
            assert (row.stage_status, row.actual_end_date) == done_before[row.stage_name]
    assert stage_service.next_stage_name(db, ci.workflow, "Indexing") == "Fact Check"
    assert db.get(Project, pid).file_details["stage_edits_history"][-1]["reopened"] == ["01"]


def test_stage_edits_need_pm_manager_or_admin(world, as_user):
    r = _edit(as_user(world["pm"]), world["project"].id, "/preview", action="remove", stage="Indexing", track="manuscript")
    assert r.status_code == 403


def test_add_after_a_finished_current_stage_moves_the_chapter_and_unskips(world, as_user):
    """Chapter 02 finished Language Editing but did not move yet; Fact Check was skipped in Step A."""
    db, pid = world["db"], world["project"].id
    le = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Language Editing").one()
    le.stage_status, le.actual_end_date, le.custody_status = "Completed", NOW, "transitioned"
    p = db.get(Project, pid)
    p.file_details = {**p.file_details, "skipped_stages": {"manuscript": ["Fact Check", "Indexing"]}}
    db.commit()
    c = as_user(world["admin"])
    body = {"action": "add", "stage": "Fact Check", "after": "Language Editing", "chapters": ["02"]}
    pv = _edit(c, pid, "/preview", **body).json()
    assert [a["chapter"] for a in pv["affected"]] == ["02"]
    r = _edit(c, pid, **body, reason="Client wants a fact check")
    assert r.status_code == 200, r.text
    db.expire_all()
    ci = db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one()
    assert ci.stage_name == "Fact Check" and ci.status == "In-progress"
    fc = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Fact Check").one()
    assert fc.actual_start_date is not None
    assert db.get(Project, pid).file_details["skipped_stages"]["manuscript"] == ["Indexing"]
    assert stage_service.next_stage_name(db, ci.workflow, "Fact Check", project_code="BK1", chapter="02") == "Typesetting"


def _finish_language_editing(db, custody_status):
    le = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Language Editing").one()
    le.stage_status, le.actual_end_date, le.custody_status = "Completed", NOW, custody_status
    db.commit()


def test_any_edit_moves_on_a_chapter_left_on_a_finished_stage(world, as_user):
    """Blakey_190874: the last stage was finished (transitioned, nowhere to go), stages came later; the next
    Edit stages — even further down the chain — moves the chapter into its next stage."""
    db, pid = world["db"], world["project"].id
    _finish_language_editing(db, "transitioned")
    r = _edit(as_user(world["admin"]), pid, action="add", stage="Fact Check", after="Typesetting", chapters=["02"],
              reason="PM review at the end")
    assert r.status_code == 200, r.text
    db.expire_all()
    ci = db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one()
    assert ci.stage_name == "Typesetting" and ci.status == "In-progress"
    ts = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Typesetting").one()
    assert ts.actual_start_date is not None and ts.custody_status == "unassigned"
    assert any(e.get("action") == "arrived" for e in ts.history or [])


def test_ready_to_move_chapter_is_left_for_the_pm(world, as_user):
    db, pid = world["db"], world["project"].id
    _finish_language_editing(db, "qa_approved")
    r = _edit(as_user(world["admin"]), pid, action="add", stage="Fact Check", after="Language Editing",
              chapters=["02"], reason="Fact check before typesetting")
    assert r.status_code == 200, r.text
    db.expire_all()
    ci = db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one()
    assert ci.stage_name == "Language Editing"                       # the PM's move takes it on
    assert stage_service.next_stage_name(db, ci.workflow, "Language Editing") == "Fact Check"
    fc = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Fact Check").one()
    assert fc.actual_start_date is None
