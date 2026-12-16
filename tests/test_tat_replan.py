"""Corrections count on the move into a Corrections stage: saved and previewed; the approved dates stay."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster
from app.services import tat_replan

from tests.test_workspace_custody import _make_direct, as_user, mails, world  # noqa: F401  (fixtures)

CORR = {"kind": "corrections", "levels": [250, 250, 250], "per_days": 2, "estimate": 250}


@pytest.fixture(autouse=True)
def no_peoplehub(monkeypatch):
    monkeypatch.setattr(tat_replan, "load_calendar", lambda: {})


@pytest.fixture()
def corr_world(world):
    db = world["db"]
    ts = db.query(StageMaster).filter(StageMaster.stage_name == "Typesetting").first()
    ts.tat_rule = dict(CORR)
    qc = db.query(StageMaster).filter(StageMaster.stage_name == "Quality Control").first()
    qc.tat_rule = {"kind": "days", "levels": [2, 2, 2]}
    now = datetime.now(timezone.utc)
    q = StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Quality Control", workflow="WF",
                    planned_start_date=now + timedelta(days=5), planned_end_date=now + timedelta(days=6), stage_status="Pending")
    # another chapter: must keep its dates
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch02", workflow="WF", stage_name="Copyediting", status="In-progress"))
    other = StageDetail(client="CUP", project="P1", chapters="Ch02", stage_name="Typesetting", workflow="WF",
                        planned_start_date=now + timedelta(days=1), planned_end_date=now + timedelta(days=4), stage_status="Pending")
    db.add_all([q, other])
    db.commit()
    _make_direct(world)
    return {**world, "qc": q, "other": other}


def test_calendar_rules():
    assert tat_replan.is_day_off(date(2026, 12, 13))        # Sunday
    assert tat_replan.is_day_off(date(2026, 12, 12))        # 2nd Saturday
    assert not tat_replan.is_day_off(date(2026, 12, 5))     # 1st Saturday
    assert tat_replan.is_day_off(date(2026, 12, 10), {"holidays": [{"date": "2026-12-10"}]})
    assert not tat_replan.is_day_off(date(2026, 12, 13), {"overrides": [{"date": "2026-12-13", "override_type": "Working Day"}]})
    # start day counts as day 1; Fri 11 Dec + 2 days â†’ Mon 14 (12 = 2nd Sat, 13 = Sun)
    assert tat_replan.due_after(date(2026, 12, 11), 2) == date(2026, 12, 14)
    assert tat_replan.due_after(date(2026, 12, 11), 0) == date(2026, 12, 11)


def test_preview_says_count_is_needed(corr_world, as_user):
    lead = as_user(corr_world["lead"])
    p = lead.get(f"/api/v2/workspace/tasks/{corr_world['task'].id}/move-next/preview").json()
    assert p["next_stage"] == "Typesetting"
    assert p["corrections_required"] is True and p["corrections_estimate"] == 250


def test_move_without_count_is_422(corr_world, as_user):
    lead = as_user(corr_world["lead"])
    r = lead.post(f"/api/v2/workspace/tasks/{corr_world['task'].id}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 422 and "corrections" in r.text.lower()
    db = corr_world["db"]
    db.expire_all()
    assert db.get(StageDetail, corr_world["task"].id).custody_status == "unassigned"   # nothing moved


def test_replan_preview_then_move_keeps_the_approved_dates(corr_world, as_user, mails):
    """A delay stays a delay: the count is saved and shown as a suggestion; no planned date changes."""
    db, t = corr_world["db"], corr_world["task"].id
    lead = as_user(corr_world["lead"])
    other_due = db.get(StageDetail, corr_world["other"].id).planned_end_date
    before = {sid: (db.get(StageDetail, sid).planned_start_date, db.get(StageDetail, sid).planned_end_date)
              for sid in (corr_world["ts"].id, corr_world["qc"].id)}

    r = lead.get(f"/api/v2/workspace/tasks/{t}/move-next/replan", params={"corrections": 600})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["days"] == 5 and pv["how"] == "600 corrections ÷ 250 per 2 days = 5 d"
    assert [s["stage_name"] for s in pv["stages"]] == ["Typesetting", "Quality Control"]
    assert pv["stages"][1]["days"] == 2

    mails.clear()
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "unassigned", "corrections": 600})
    assert r.status_code == 200, r.text
    db.expire_all()
    info = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()
    assert info.tat_counts["corrections"]["Typesetting"] == 600
    ts = db.get(StageDetail, corr_world["ts"].id)
    # planned dates unchanged (this chapter and the other one)
    for sid, (ps, pe) in before.items():
        row = db.get(StageDetail, sid)
        assert (row.planned_start_date, row.planned_end_date) == (ps, pe)
    assert db.get(StageDetail, corr_world["other"].id).planned_end_date == other_due
    # history + email say the count was entered and the dates were not changed
    assert any(e.get("action") == "corrections_entered" for e in (ts.history or []))
    assert mails and "Corrections entered" in mails[0]["text_body"] and "not changed" in mails[0]["text_body"]


def test_change_count_on_chapter_page(corr_world, as_user):
    db, t = corr_world["db"], corr_world["task"].id
    lead, ts_lead = as_user(corr_world["lead"]), as_user(corr_world["ts_lead"])
    assert lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "unassigned", "corrections": 250}).status_code == 200
    ch_id = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one().id
    task = ts_lead.get(f"/api/v2/workspace/chapters/{ch_id}/task").json()
    assert task["corrections"] == {"count": 250, "estimate": 250, "can_change": True}

    ts_id = corr_world["ts"].id
    r = ts_lead.post(f"/api/v2/workspace/tasks/{ts_id}/corrections", json={"corrections": 1000})
    assert r.status_code == 200, r.text
    assert r.json()["days"] == 8
    db.expire_all()
    assert db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one().tat_counts["corrections"]["Typesetting"] == 1000
    # a non-corrections stage refuses
    assert lead.post(f"/api/v2/workspace/tasks/{t}/corrections", json={"corrections": 5}).status_code in (403, 422)


def test_group_move_takes_one_count_per_chapter(corr_world, as_user):
    db = corr_world["db"]
    lead = as_user(corr_world["lead"])
    t = corr_world["task"].id
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "move_next", "task_ids": [t], "notify": False})
    assert r.json()["results"][0]["status"] != "ok"
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "move_next", "task_ids": [t], "notify": False,
                                                        "corrections": {str(t): 500}})
    assert r.json()["results"][0]["status"] == "ok", r.text
    db.expire_all()
    assert db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one().tat_counts["corrections"]["Typesetting"] == 500


def test_non_corrections_move_unchanged(world, as_user):
    _make_direct(world)
    lead = as_user(world["lead"])
    p = lead.get(f"/api/v2/workspace/tasks/{world['task'].id}/move-next/preview").json()
    assert p["corrections_required"] is False
    r = lead.post(f"/api/v2/workspace/tasks/{world['task'].id}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text

