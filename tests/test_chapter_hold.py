"""HOLD a chapter (files missing) or the whole project; resume re-plans only the not-completed stages."""
from datetime import date, datetime, timezone

import pytest

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterHold, ChapterInfo, StageDetail
from app.domains.workflow.stage_service import local_date
from app.services import tat_replan

from tests.test_workspace_custody import _make_direct, as_user, mails, world  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def no_peoplehub(monkeypatch):
    monkeypatch.setattr(tat_replan, "load_calendar", lambda: {})


def _at(d: str) -> datetime:
    return tat_replan.at_local(date.fromisoformat(d))


@pytest.fixture()
def hold_world(world):
    """P1: Ch01 in Copyediting (approved plan, saved SLA days), Ch02 elsewhere; an Art chapter too."""
    db = world["db"]
    proj = Project(project_code="P1", project_manager="pm_marcus", status="Active", division_code="CUP",
                   due_date=date(2027, 1, 15), actual_pages=0)
    db.add(proj)
    ce, ts = world["task"], world["ts"]
    ce.planned_start_date, ce.planned_end_date, ce.sla = _at("2026-12-17"), _at("2026-12-22"), 5
    ce.actual_start_date = _at("2026-12-17")
    ts.planned_start_date, ts.planned_end_date, ts.sla = _at("2026-12-23"), _at("2026-12-23"), 1
    qc = StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Quality Control", workflow="WF",
                     planned_start_date=_at("2026-12-24"), planned_end_date=_at("2026-12-28"), sla=2, stage_status="Pending")
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch02", workflow="WF", stage_name="Copyediting", status="In-progress"))
    ch2 = StageDetail(client="CUP", project="P1", chapters="Ch02", stage_name="Copyediting", workflow="WF",
                      planned_start_date=_at("2026-12-17"), planned_end_date=_at("2026-12-22"), sla=5, stage_status="In-progress")
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch 01 - Art", workflow="WF", stage_name="Copyediting", status="In-progress"))
    art = StageDetail(client="CUP", project="P1", chapters="Ch 01 - Art", stage_name="Copyediting", workflow="WF",
                      planned_start_date=_at("2026-12-18"), planned_end_date=_at("2026-12-21"), sla=2, stage_status="In-progress",
                      custody_status="unassigned")
    db.add_all([qc, ch2, art])
    db.commit()
    _make_direct(world)
    ch1 = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()
    return {**world, "proj": proj, "qc": qc, "ch2": ch2, "art": art, "ch1": ch1}


def _dates(db, sid):
    r = db.get(StageDetail, sid)
    return local_date(r.planned_start_date).isoformat(), local_date(r.planned_end_date).isoformat()


def test_chapter_hold_blocks_moves_and_resume_replans_only_that_chapter(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pm, lead, emp = as_user(w["pm"]), as_user(w["lead"]), as_user(w["emp"])
    pid, cid = w["proj"].id, w["ch1"].id
    ch2_before, art_before = _dates(db, w["ch2"].id), _dates(db, w["art"].id)
    plan_before = {s: _dates(db, w[s].id) for s in ("task", "ts", "qc")}

    # a copyeditor (not owner, not PM) can't hold
    assert emp.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "Fig 3.2 missing"}).status_code == 403
    # reason is required
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": " "}).status_code == 422
    # only the PM / Admin can — not the stage owner
    assert lead.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "x"}).status_code == 403
    r = pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "Fig 3.2 and Table 3.1 missing"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ChapterInfo, cid).status == "Hold"
    assert {s: _dates(db, w[s].id) for s in ("task", "ts", "qc")} == plan_before   # dates unchanged

    # moving it on is blocked
    r = lead.post(f"/api/v2/workspace/tasks/{w['task'].id}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 409 and "on hold" in r.text

    holds = pm.get(f"/api/v2/projects/{pid}/holds").json()
    assert holds["project_hold"] is None and holds["chapter_holds"][0]["reason"] == "Fig 3.2 and Table 3.1 missing"

    # preview saves nothing
    pv = pm.post(f"/api/v2/projects/{pid}/chapters/{cid}/resume/preview", json={"resume_date": "2026-12-28"}).json()
    assert [(s["stage_name"], s["start"], s["due"]) for s in pv["stages"]] == [
        ("Copyediting", "2026-12-28", "2027-01-01"),      # keeps its 5 days
        ("Typesetting", "2027-01-02", "2027-01-02"),      # Sat 2 Jan = 1st Saturday, working
        ("Quality Control", "2027-01-04", "2027-01-05"),
    ]
    db.expire_all()
    assert {s: _dates(db, w[s].id) for s in ("task", "ts", "qc")} == plan_before

    r = pm.post(f"/api/v2/projects/{pid}/chapters/{cid}/resume", json={"resume_date": "2026-12-28", "note": "Figures received"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _dates(db, w["task"].id) == ("2026-12-28", "2027-01-01")
    assert _dates(db, w["qc"].id) == ("2027-01-04", "2027-01-05")
    assert db.get(ChapterInfo, cid).status == "In-progress"
    # other chapters untouched
    assert _dates(db, w["ch2"].id) == ch2_before and _dates(db, w["art"].id) == art_before
    h = db.query(ChapterHold).one()
    assert h.resolved_by == "pm_marcus" and h.resolution_note == "Figures received"
    assert any(e.get("action") == "replanned" for e in (db.get(StageDetail, w["task"].id).history or []))

    # a second hold of the same chapter keeps both rows
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "Author query"}).status_code == 200
    assert db.query(ChapterHold).filter_by(project="P1", chapters="Ch01").count() == 2


def test_completed_stages_never_change_on_resume(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pm = as_user(w["pm"])
    # Copyediting done; the chapter is in Typesetting when held
    ce = db.get(StageDetail, w["task"].id)
    ce.stage_status, ce.actual_end_date = "Completed", _at("2026-12-22")
    w["ch1"].stage_name = "Typesetting"
    db.commit()
    done = _dates(db, ce.id)
    assert pm.post(f"/api/v2/projects/{w['proj'].id}/chapters/hold", json={"chapter_ids": [w["ch1"].id], "reason": "Proof missing"}).status_code == 200
    r = pm.post(f"/api/v2/projects/{w['proj'].id}/chapters/{w['ch1'].id}/resume", json={"resume_date": "2026-12-29"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert _dates(db, ce.id) == done
    assert _dates(db, w["ts"].id) == ("2026-12-29", "2026-12-29")
    assert _dates(db, w["qc"].id) == ("2026-12-30", "2026-12-31")


def test_project_hold_blocks_all_tracks_and_resume_moves_by_held_working_days(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pm, lead, emp = as_user(w["pm"]), as_user(w["lead"]), as_user(w["emp"])
    pid = w["proj"].id
    assert emp.post(f"/api/v2/projects/{pid}/hold", json={"reason": "Scope"}).status_code == 403
    r = pm.post(f"/api/v2/projects/{pid}/hold", json={"reason": "Client to confirm scope"})
    assert r.status_code == 200 and r.json()["status"] == "On Hold"
    h = db.query(ChapterHold).filter_by(scope="project").one()
    h.held_at = _at("2026-12-10")        # held Thu 10 Dec
    db.commit()
    before = {k: _dates(db, w[k].id) for k in ("task", "ts", "qc", "ch2", "art")}

    # manuscript and art moves blocked
    r = lead.post(f"/api/v2/workspace/tasks/{w['task'].id}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 409 and "Project is on hold" in r.text
    r = lead.post(f"/api/v2/workspace/tasks/{w['art'].id}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 409
    # a chapter can't be held on top of a project hold
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [w["ch1"].id], "reason": "x"}).status_code == 409

    # resume on Thu 17 Dec: 10, 11, 14, 15, 16 = 5 working days (Sat 12 = 2nd Saturday)
    pv = pm.post(f"/api/v2/projects/{pid}/resume/preview", json={"resume_date": "2026-12-17", "extend_due": True}).json()
    assert pv["held_days"] == 5
    assert pv["project_due_after"] == tat_replan.add_working_days(date(2027, 1, 15), 5).isoformat()
    assert {t["track"] for t in pv["tracks"]} == {"manuscript", "art"}
    db.expire_all()
    assert {k: _dates(db, w[k].id) for k in before} == before   # preview saves nothing

    r = pm.post(f"/api/v2/projects/{pid}/resume", json={"resume_date": "2026-12-17", "extend_due": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    shift = lambda d: tat_replan.add_working_days(date.fromisoformat(d), 5).isoformat()  # noqa: E731
    # Ch01 Copyediting was in progress: starts on the resume date; its due moves by 5 working days
    assert _dates(db, w["task"].id) == ("2026-12-17", shift(before["task"][1]))
    for k in ("ts", "qc", "ch2", "art"):
        assert _dates(db, w[k].id) == (shift(before[k][0]), shift(before[k][1])), k
    proj = db.get(Project, pid)
    assert proj.status == "Active" and proj.due_date == tat_replan.add_working_days(date(2027, 1, 15), 5)
    assert db.query(ChapterHold).filter_by(scope="project").one().resolved_at is not None


def test_chapter_on_its_own_hold_stays_held_after_project_resume(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pm = as_user(w["pm"])
    pid = w["proj"].id
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [w["ch1"].id], "reason": "Fig missing"}).status_code == 200
    assert pm.post(f"/api/v2/projects/{pid}/hold", json={"reason": "Client"}).status_code == 200
    ch1_before = _dates(db, w["task"].id)
    assert pm.post(f"/api/v2/projects/{pid}/resume", json={"resume_date": "2026-12-17"}).status_code == 200
    db.expire_all()
    assert db.get(ChapterInfo, w["ch1"].id).status == "Hold"
    assert _dates(db, w["task"].id) == ch1_before


def test_held_chapter_files_are_frozen(hold_world, as_user):
    """Chapter or project on hold: writing the chapter's files is refused (409), even for the PM / owner."""
    from fastapi import HTTPException
    from app.services import chapter_hold
    w, db = hold_world, hold_world["db"]
    pm = as_user(w["pm"])
    pid, ch1 = w["proj"].id, w["ch1"]
    ch2 = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch02").one()
    chapter_hold.ensure_not_frozen(db, ch1)   # not held: fine

    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [ch1.id], "reason": "Fig missing"}).status_code == 200
    with pytest.raises(HTTPException) as e:
        chapter_hold.ensure_not_frozen(db, ch1)
    assert e.value.status_code == 409 and e.value.detail["code"] == "CHAPTER_ON_HOLD"
    chapter_hold.ensure_not_frozen(db, ch2)   # other chapters still writable
    chapter_hold.ensure_not_frozen(db, ch1, w["pm"])   # the project's PM keeps file access
    with pytest.raises(HTTPException):
        chapter_hold.ensure_not_frozen(db, ch1, w["lead"])   # the stage owner doesn't
    r = as_user(w["lead"]).post(f"/api/v2/projects/{pid}/chapters/{ch1.id}/files/upload", data={"category": "Manuscript"},
                                files={"files": ("a.docx", b"x", "application/octet-stream")})
    assert r.status_code == 409 and "on hold" in r.text

    assert pm.post(f"/api/v2/projects/{pid}/chapters/{ch1.id}/hold/close", json={"resume_date": "2026-12-28"}).status_code == 200
    assert pm.post(f"/api/v2/projects/{pid}/hold", json={"reason": "Client"}).status_code == 200
    with pytest.raises(HTTPException) as e:
        chapter_hold.ensure_not_frozen(db, ch2)
    assert e.value.detail["code"] == "PROJECT_ON_HOLD"
    inputs = ChapterInfo(client="CUP", project="P1", chapters="Inputs", workflow="WF", status="In-progress")
    db.add(inputs)
    db.commit()
    chapter_hold.ensure_not_frozen(db, inputs)   # project inputs are never frozen


def test_resume_via_planning_closes_hold_without_changing_dates(hold_world, as_user):
    """Planning page path: the PM re-approves the new dates there, then closes the hold — dates are not touched here."""
    w, db = hold_world, hold_world["db"]
    pm, emp = as_user(w["pm"]), as_user(w["emp"])
    pid, cid = w["proj"].id, w["ch1"].id
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "Fig missing"}).status_code == 200
    before = {k: _dates(db, w[k].id) for k in ("task", "ts", "qc")}

    assert emp.post(f"/api/v2/projects/{pid}/chapters/{cid}/hold/close", json={}).status_code == 403
    r = pm.post(f"/api/v2/projects/{pid}/chapters/{cid}/hold/close", json={"resume_date": "2026-12-28", "note": "Figs in"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ChapterInfo, cid).status == "In-progress"
    assert {k: _dates(db, w[k].id) for k in before} == before
    h = db.query(ChapterHold).one()
    assert h.resolved_at is not None and h.resolution_note == "Figs in"
    assert local_date(h.resume_date).isoformat() == "2026-12-28"
    # closing again: not on hold
    assert pm.post(f"/api/v2/projects/{pid}/chapters/{cid}/hold/close", json={}).status_code == 409

    # project: close restores the previous status, dates untouched
    assert pm.post(f"/api/v2/projects/{pid}/hold", json={"reason": "Client"}).status_code == 200
    assert emp.post(f"/api/v2/projects/{pid}/hold/close", json={}).status_code == 403
    r = pm.post(f"/api/v2/projects/{pid}/hold/close", json={"resume_date": "2026-12-17"})
    assert r.status_code == 200 and r.json()["status"] == "Active"
    db.expire_all()
    assert {k: _dates(db, w[k].id) for k in before} == before
