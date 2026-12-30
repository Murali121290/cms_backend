"""Cover track: the book's cover runs on its own "Cover" chapter and workflow, like Design — its own owners,
plan mail, start date, and its files in Cover/Input."""
import os

from app import models
from app.domains.workflow import stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail
from app.services import cover_track, file_naming
from tests.test_plan_emails import ENABLED, MS, _config, _items, _project, _stage, _wf, mails, world  # noqa: F401

COV = ["Cover assessment", "Cover Proof"]


def _with_cover(db):
    db.add(models.User(username="cov_lead", email="cov_lead@example.com", password_hash="x", role="Editor",
                       team="T", active_status=True, first_name="Cov"))
    db.commit()
    _stage(db, "Cover assessment", "cov_lead", None)
    _stage(db, "Cover Proof", "cov_lead", None)
    db.commit()
    _wf(db, "COV", COV)
    p = _project(db)
    p.file_details = {**p.file_details, "track_workflows": {**p.file_details["track_workflows"], "cover": "COV"}}
    db.commit()
    return p


def _plan_track(client, items, track=None, reason=None):
    r = client.post("/api/v1/stage-details/plan", json={
        "client": "CUP", "project": "P1", "workflow": "WF", "project_manager_name": "pm_anna",
        "reason": reason, "items": items, "notify": True, **({"track": track} if track else {})})
    assert r.status_code == 200, r.text
    return r.json()["email_drafts"]


def test_cover_is_its_own_track():
    assert stage_service.chapter_track("Cover") == "cover"
    assert stage_service.chapter_track("Design") == "design"
    assert stage_service.chapter_track("Ch 01 - Art") == "art"
    # MA mapping: files in a "cover" folder / named cover go to the Cover track and keep their name
    assert file_naming.classify_input("cover/Front_cover.indd")["type"] == "Cover"
    assert file_naming.classify_input("Smith_cover.jpg")["type"] == "Art"   # a name alone is not enough
    assert file_naming.classify_input("Cover_design.indd")["type"] == "Design"
    assert file_naming.classify_input("Smith/Covers/back.pdf")["type"] == "Cover"
    assert file_naming.classify_input("Discovery_ch01.docx")["type"] == "Manuscript"
    assert file_naming.classify_input("art/fig1_1.tif")["type"] == "Art"
    assert file_naming.suggest_name(None, None, {"type": "Cover", "filename": "Front.indd"}) == "Front.indd"


def test_cover_chapter_and_input_folder(world, temp_upload_root):
    db = world
    p = _with_cover(db)
    inputs = ChapterInfo(client="CUP", project="P1", chapters="Inputs", chapter_title="Inputs", workflow="")
    db.add(inputs)
    db.flush()
    src = os.path.join(str(temp_upload_root), "front.indd")
    with open(src, "wb") as fh:
        fh.write(b"indd")
    db.add(models.File(project_id=p.id, chapter_id=inputs.id, filename="front.indd", file_type="indd",
                       category=cover_track.COVER_FILE, path=src, version=1))
    db.commit()

    ci = cover_track.ensure_cover_chapter(db, p)
    db.commit()
    assert ci.chapters == "Cover" and ci.workflow == "COV" and ci.stage_name == "Cover assessment"
    f = db.query(models.File).filter_by(chapter_id=ci.id).one()
    assert f.category == "Input" and f.path.replace("\\", "/").endswith("/P1/Cover/Input/front.indd")
    assert os.path.exists(f.path) and os.path.exists(src)        # original stays in Project Input
    cover_track.ensure_cover_chapter(db, p)                       # again: no duplicate
    db.commit()
    assert db.query(models.File).filter_by(chapter_id=ci.id).count() == 1


def test_cover_planned_after_launch_mails_cover_owners_only(world, client, mails):
    db = world
    _with_cover(db)
    _config(db, {"Planning Approved": ENABLED})
    d = _plan_track(client, _items("01", "WF", MS), track="manuscript")
    assert [x["kind"] for x in d] == ["launch"]
    assert "cov_lead@example.com" in d[0]["to"]                   # launch: every track's owners
    d = _plan_track(client, _items("Cover", "COV", COV), track="cover")
    assert [(x["kind"], x.get("track")) for x in d] == [("track_planned", "cover")]
    assert d[0]["to"] == ["cov_lead@example.com"] and "Cover plan created" in d[0]["subject"]
    assert "Pre-editing" not in d[0]["html"]
    assert db.query(StageDetail).filter_by(chapters="Cover").count() == 2
    assert mails == []


def test_cover_track_start_and_recipients(world, auth_cookie_client):
    db = world
    p = _with_cover(db)
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    pm.role = "Admin"
    db.commit()
    c = auth_cookie_client(pm)
    r = c.put(f"/api/v2/projects/{p.id}/track-start", json={"track": "cover", "start_date": "2027-01-05"})
    assert r.status_code == 200, r.text
    assert r.json()["track_start_dates"]["cover"] == "2027-01-05"
    r = c.get(f"/api/v2/projects/{p.id}/plan-recipients", params={"track": "cover"})
    assert {x["email"] for x in r.json()["to"]} == {"cov_lead@example.com"}
