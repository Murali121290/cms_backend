"""Stages in parallel with MA on the same input files: CE assessment (text files) and Art Analysis (art files)
(app/services/parallel_stages.py)."""
import io

import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile
from sqlalchemy import text

from app import models
from app.domains.workflow import stage_service
from app.domains.workflow.models import StageDetail
from app.services import ma_intake
from app.services import parallel_stages as par
from tests.test_plan_emails import ART, MS, _items, _project, _stage, _wf, mails, world  # noqa: F401

CE, AA = "CE assessment", "Art Analysis"


def _setup(db, clients='["CUP"]'):
    for un, first in (("madhu", "Madhu"), ("samson", "Samson")):
        db.add(models.User(username=un, email=f"{un}@example.com", password_hash="x", role="Editor",
                           team="T", active_status=True, first_name=first))
    db.commit()
    _stage(db, "Manuscript Analysis", "pm_anna", None)
    _stage(db, CE, "madhu", None)
    _stage(db, AA, "samson", None)
    _stage(db, "CUP-CE assessment", "madhu", None)
    _stage(db, "CUP-Art Analysis", "samson", None)
    db.execute(text("UPDATE stage_master SET parallel_with_ma = 1, clients = :c WHERE stage_name IN (:a, :b)"),
               {"c": clients, "a": CE, "b": AA})
    db.commit()
    _wf(db, "WFCE", ["CUP-CE assessment", "Pre-editing", "Language Editing"])
    _wf(db, "ARTA", ["CUP-Art Analysis", "Art Assessment", "Art QC"])
    db.commit()


def _send(db, only=None):
    files = [UploadFile(filename=n, file=io.BytesIO(b"x")) for n in ("ch01_Intro.docx", "ch02_Culture.docx", "fig1_1.tif")]
    res = ma_intake.ingest_inputs_for_ma(db, _project(db), uploads=files, actor_username="pm_anna",
                                         parallel_stages=only)
    db.commit()
    return res


def _plan(client, items, **extra):
    return client.post("/api/v1/stage-details/plan", json={
        "client": "CUP", "project": "P1", "workflow": "WF", "project_manager_name": "pm_anna",
        "items": items, "notify": False, **extra})


def _ma_done(db):
    p = _project(db)
    fd = dict(p.file_details)
    fd["ma_first"] = {**fd["ma_first"], "step": "done", "completed_by": "pm_anna",
                      "batches": {"1": {**fd["ma_first"]["batches"]["1"], "step": "done"}}}
    p.file_details = fd
    db.commit()


def _fill(db, stage, level, summary):
    p = _project(db)
    kind = par.get_state(p, 1, stage)["kind"]
    ids = [f["file_id"] for f in par.batch_files(db, p, 1, kind)]
    par.save_draft(p, 1, stage, files={str(i): {"level": level} for i in ids}, summary=summary, actor="x")
    db.commit()


def test_send_creates_ma_ce_and_art_tasks_on_the_same_files(world, temp_upload_root):
    db = world
    _setup(db)
    res = _send(db)
    assert {(s["stage"], s["kind"], s["owner"]) for s in res["parallel_stages"]} == {(CE, "ce", "madhu"), (AA, "art", "samson")}
    rows = {(r.chapters, r.stage_name): r for r in db.query(StageDetail).filter_by(project="P1").all()}
    assert ("Inputs", "Manuscript Analysis") in rows
    assert rows[("Inputs", CE)].assignee_name == "madhu" and rows[("Inputs", AA)].assignee_name == "samson"
    p = _project(db)
    assert [f["filename"] for f in par.batch_files(db, p, 1, "ce")] == ["ch01_Intro.docx", "ch02_Culture.docx"]
    assert [f["filename"] for f in par.batch_files(db, p, 1, "art")] == ["fig1_1.tif"]
    # Their workflow copies are skipped for their tracks, like MA
    sk = p.file_details["skipped_stages"]
    assert "CUP-CE assessment" in sk["manuscript"] and "CUP-Art Analysis" in sk["art"]
    assert "CUP-Art Analysis" not in sk["manuscript"]
    assert stage_service.next_stage_name(db, "WFCE", "CUP-CE assessment", project_code="P1", chapter="01") == "Pre-editing"


def test_trigger_mail_goes_to_ma_and_both_parallel_owners(world, temp_upload_root):
    from app.domains.workflow.api_v1 import send_ma_triggered_email
    db = world
    _setup(db)
    _send(db)
    res = send_ma_triggered_email(_project(db).id, batch_no=1, file_count=3, db=db, dry_run=True)
    assert {"madhu@example.com", "samson@example.com"} <= set(res["to"])
    assert "CE assessment (parallel)" in res["body_text"] and "Samson" in res["body_text"]


def test_pm_can_untick_one_and_unset_clients_get_none(world, temp_upload_root):
    db = world
    _setup(db)
    assert [s["stage"] for s in _send(db, only=[AA])["parallel_stages"]] == [AA]
    assert db.query(StageDetail).filter_by(project="P1", stage_name=CE).count() == 0
    db.execute(text("UPDATE stage_master SET clients = '[\"BEP\"]' WHERE parallel_with_ma = 1"))
    db.commit()
    assert par.stages_for(db, _project(db)) == []


def test_complete_needs_levels_and_the_last_one_mails_ready_for_planning(world, temp_upload_root, mails):
    db = world
    _setup(db)
    _send(db)
    with pytest.raises(HTTPException) as e:
        par.complete(db, _project(db), 1, CE, actor="madhu")
    assert e.value.status_code == 422
    _fill(db, CE, "medium", {"level": "Medium", "pages_per_day": "35", "style": "Chicago 17"})
    _fill(db, AA, "Redraw", {"level": "Complex", "art_count": 1})
    _ma_done(db)
    par.complete(db, _project(db), 1, CE, actor="madhu")
    assert mails == []                                     # Art Analysis still open: not ready yet
    assert "Art Analysis is still open (Samson" in " ".join(par.mail_lines(db, _project(db), 1))
    par.complete(db, _project(db), 1, AA, actor="samson")
    assert db.query(StageDetail).filter_by(project="P1", stage_name=AA).one().stage_status == "Completed"
    assert len(mails) == 1 and "Ready for planning" in mails[0]["subject"]
    assert "pm_anna@example.com" in mails[0]["to_email"]
    assert "Medium · 35 pages/day · Chicago 17" in mails[0]["text_body"] and "Complex · 1 art" in mails[0]["text_body"]


def test_approval_waits_per_track_unless_the_pm_gives_a_reason(world, client, temp_upload_root):
    db = world
    _setup(db)
    _send(db)
    r = _plan(client, _items("01", "WF", MS))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "PARALLEL_STAGE_OPEN"
    assert [s["stage"] for s in r.json()["detail"]["stages"]] == [CE]        # art stage doesn't hold chapter 01
    _fill(db, CE, "Light", {"level": "Light"})
    par.complete(db, _project(db), 1, CE, actor="madhu", send_mail=False)
    assert _plan(client, _items("01", "WF", MS)).status_code == 200
    r = _plan(client, _items("Ch 01 - Art", "ART", ART))
    assert r.status_code == 409 and [s["stage"] for s in r.json()["detail"]["stages"]] == [AA]
    r = _plan(client, _items("Ch 01 - Art", "ART", ART), parallel_override_reason="Client wants the schedule today")
    assert r.status_code == 200, r.text
    st = par.get_state(_project(db), 1, AA)
    assert st["status"] == "open" and st["override"]["reason"] == "Client wants the schedule today"


def test_parallel_tasks_show_in_my_work_while_ma_is_open(world, temp_upload_root):
    """The Inputs row's current stage is Manuscript Analysis; CE / Art tasks on it are still live (My work)."""
    db = world
    _setup(db)
    _send(db)
    rows = db.query(StageDetail).filter_by(project="P1", chapters="Inputs").all()
    live = {r.stage_name for r in stage_service.filter_live(db, rows)}
    assert {"Manuscript Analysis", CE, AA} <= live
    from app.domains.projects.dashboard_service import _rows
    from datetime import datetime, timedelta, timezone
    mine = _rows(db, datetime.now(timezone.utc) - timedelta(days=30), StageDetail.assignee_name == "madhu")
    assert [r.stage_name for r in mine] == [CE]


def test_only_the_project_launch_gets_parallel_stages(world, temp_upload_root):
    db = world
    _setup(db)
    assert len(_send(db)["parallel_stages"]) == 2            # Project launch (batch 1)
    files = [UploadFile(filename="ch03.docx", file=io.BytesIO(b"x")), UploadFile(filename="fig3_1.tif", file=io.BytesIO(b"x"))]
    res = ma_intake.ingest_inputs_for_ma(db, _project(db), uploads=files, batch_no=2, actor_username="pm_anna")
    db.commit()
    assert res["parallel_stages"] == []                       # "Batch 1" in the UI: MA only
    assert db.query(StageDetail).filter_by(project="P1", chapters="Inputs B2").count() == 1   # just MA
    assert par.batch_states(_project(db), 2) == {}


def test_owner_assigns_a_team_member_who_does_and_completes_it(world, temp_upload_root):
    db = world
    _setup(db)
    db.add(models.User(username="ce_kavi", email="kavi@example.com", password_hash="x", role="Editor",
                       team="T", active_status=True, first_name="Kavi"))
    db.commit()
    _send(db)
    par.assign(db, _project(db), 1, CE, assignee="ce_kavi", actor="madhu")
    db.commit()
    sd = db.query(StageDetail).filter_by(project="P1", chapters="Inputs", stage_name=CE).one()
    assert sd.assignee_name == "ce_kavi"
    ma = db.query(StageDetail).filter_by(project="P1", chapters="Inputs", stage_name="Manuscript Analysis").one()
    assert ma.assignee_name != "ce_kavi"                      # MA's assignee is untouched
    assert par.view(db, _project(db), 1, CE)["assignee"] == "ce_kavi"
    _fill(db, CE, "Light", {"level": "Light"})
    assert par.complete(db, _project(db), 1, CE, actor="ce_kavi", send_mail=False)["status"] == "done"
    with pytest.raises(HTTPException):
        par.assign(db, _project(db), 1, CE, assignee="madhu", actor="madhu")   # done: no reassigning
