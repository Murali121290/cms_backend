"""Planning page by track: a track's change mails only that track's workflow owners; launch still goes to all;
a track planned after the launch (Design, Samples) gets its own "planned" mail; start date per track."""
from app import models
from tests.test_plan_emails import (ART, ENABLED, MS, _config, _day, _items, _plan, _project, mails, world)  # noqa: F401

DES = ["Design clean-up"]
MS_OWNERS = {"pre_lead@example.com", "pre-team@example.com", "le_lead@example.com", "le-team@example.com"}
ART_OWNERS = {"art_lead@example.com", "art-team@example.com"}


def _plan_track(client, items, track=None, reason=None):
    r = client.post("/api/v1/stage-details/plan", json={
        "client": "CUP", "project": "P1", "workflow": "WF", "project_manager_name": "pm_anna",
        "reason": reason, "items": items, "notify": True, **({"track": track} if track else {})})
    assert r.status_code == 200, r.text
    return r.json()["email_drafts"]


def test_launch_to_all_then_each_track_to_its_own_owners(world, client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    # Manuscripts approved first → Project launch to every track's owners
    d = _plan_track(client, _items("01", "WF", MS), track="manuscript")
    assert [x["kind"] for x in d] == ["launch"]
    assert {"art_lead@example.com", "des_lead@example.com"} <= set(d[0]["to"])

    # Design approved later → "Design planned" to Design owners only
    d = _plan_track(client, _items("Design", "DES", DES), track="design")
    assert [(x["kind"], x.get("track")) for x in d] == [("track_planned", "design")]
    assert d[0]["to"] == ["des_lead@example.com"] and d[0]["cc"] == ["pm_anna@example.com"]
    assert "Design plan created" in d[0]["subject"] and "Design clean-up" in d[0]["html"]
    assert "Pre-editing" not in d[0]["html"]

    # Art approved later → Art batch (Art owners only, as before)
    d = _plan_track(client, _items("Ch 01 - Art", "ART", ART), track="art")
    assert [x["kind"] for x in d] == ["art_batch"] and set(d[0]["to"]) == ART_OWNERS

    # Adjust plan — Art: Art dates move → "Plan updated" to Art owners only, Art rows only
    moved = _items("Ch 01 - Art", "ART", ART)
    moved[1]["planned_end_date"] = _day(12)
    d = _plan_track(client, moved, track="art", reason="Figures late")
    assert [(x["kind"], x.get("track")) for x in d] == [("plan_updated", "art")]
    pu = d[0]
    assert set(pu["to"]) == ART_OWNERS and pu["cc"] == ["pm_anna@example.com"]
    assert "Art" in pu["subject"] and "Art QC" in pu["html"]
    assert "Pre-editing" not in pu["html"] and "Design clean-up" not in pu["html"]
    assert mails == []


def test_track_inferred_from_changed_chapters(world, client):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan_track(client, _items("01", "WF", MS) + _items("Design", "DES", DES))
    moved = _items("01", "WF", MS)
    moved[0]["planned_end_date"] = _day(5)
    d = _plan_track(client, moved, reason="Author late")      # no track sent: only manuscript dates changed
    assert [(x["kind"], x.get("track")) for x in d] == [("plan_updated", "manuscript")]
    assert set(d[0]["to"]) == MS_OWNERS


def test_send_endpoint_rebuilds_the_track_mail(world, client, auth_cookie_client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan_track(client, _items("01", "WF", MS))
    d = _plan_track(client, _items("Design", "DES", DES), track="design")[0]
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    r = auth_cookie_client(pm).post("/api/v1/stage-details/plan-email/send", json={
        "project_code": "P1", "kind": d["kind"], "chapters": d["chapters"], "track": d["track"]})
    assert r.status_code == 200, r.text
    assert mails[-1]["to_email"] == "des_lead@example.com"


def test_samples_first_are_not_the_launch(world, client):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    p = _project(db)
    p.file_details = {**p.file_details, "track_workflows": {**p.file_details["track_workflows"], "sample": "WF"}}
    db.commit()
    d = _plan_track(client, _items("Ch 01 - Sample", "WF", MS), track="sample")
    assert [(x["kind"], x.get("track")) for x in d] == [("track_planned", "sample")]
    d = _plan_track(client, _items("01", "WF", MS), track="manuscript")
    assert [x["kind"] for x in d] == ["launch"]


def test_track_start_dates_and_recipients(world, auth_cookie_client):
    db = world
    p = _project(db)
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    pm.role = "Admin"
    db.commit()
    c = auth_cookie_client(pm)
    r = c.put(f"/api/v2/projects/{p.id}/track-start", json={"track": "art", "start_date": "2027-01-04"})
    assert r.status_code == 200, r.text
    assert r.json()["track_start_dates"]["art"] == "2027-01-04" and r.json()["track_start_dates"]["manuscript"] is None
    r = c.put(f"/api/v2/projects/{p.id}/track-start", json={"same_for_all": True, "start_date": "2026-12-30"})
    assert set(r.json()["track_start_dates"].values()) == {"2026-12-30"} and r.json()["same_for_all"] is True
    assert c.get(f"/api/v2/projects/{p.id}/track-start").json()["same_for_all"] is True
    assert c.put(f"/api/v2/projects/{p.id}/track-start", json={"track": "bogus"}).status_code == 422

    r = c.get(f"/api/v2/projects/{p.id}/plan-recipients", params={"track": "art"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert {x["email"] for x in body["to"]} == ART_OWNERS
    assert body["cc"][0]["email"] == "pm_anna@example.com"
    assert "des_lead@example.com" in {x["email"] for x in body["not_mailed"]}
    assert next(x["name"] for x in body["to"] if x["email"] == "art_lead@example.com") == "Art"


def test_preview_shows_unsaved_dates_for_the_track_only(world, client, auth_cookie_client, mails):
    db = world
    _config(db, {"Planning Approved": ENABLED})
    _plan_track(client, _items("01", "WF", MS) + _items("Ch 01 - Art", "ART", ART))
    moved = _items("Ch 01 - Art", "ART", ART)
    moved[1]["planned_end_date"] = _day(14)
    pm = db.query(models.User).filter_by(username="pm_anna").first()
    r = auth_cookie_client(pm).post("/api/v1/stage-details/planning-email-preview", json={
        "project": "P1", "workflow": "WF", "reason": "Figures late", "track": "art", "items": moved})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert set(pv["to"]) == ART_OWNERS                       # the same people the re-approval mails
    assert pv["subject"].endswith("Art")
    assert "No due dates changed" not in pv["html_body"]      # the unsaved date shows as changed
    assert ART[1] in pv["html_body"] and "Pre-editing" not in pv["html_body"]
    # nothing saved, nothing sent
    sd = db.query(models.StageDetail).filter_by(chapters="Ch 01 - Art", stage_name=ART[1]).first()
    db.refresh(sd)
    assert sd.planned_end_date.date().isoformat() != _day(14)[:10]
    assert mails == []
