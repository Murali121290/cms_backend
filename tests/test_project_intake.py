"""Project intake: Estimation creates without inputs → PM sends to MA (path or files) → MA → PM plans by track."""
from __future__ import annotations

import os

from app import models
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail
from app.services import project_intake, tat

from tests.test_ma_first import _login_as, _make_docx_bytes, _setup_world


def _mails(monkeypatch):
    sent = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    return sent


def _est_users(db):
    out = {}
    for uname, role in [("megha", "Estimation Manager"), ("ravi_est", "Estimation Operator"), ("priya_est", "Estimation Operator")]:
        u = models.User(username=uname, email=f"{uname}@example.com", password_hash="x", role=role,
                        team="Estimation Team", active_status=True, first_name=uname.title())
        db.add(u)
        out[uname] = u
    db.commit()
    return out


def _create(client, lww, code, **extra):
    data = {"code": code, "title": "Clinical Handbook", "client_id": str(lww.id), "client_name": "LWW Health",
            "division_code": "LWW001", "project_manager": "pm_u", **extra}
    return client.post("/api/v2/projects/bootstrap", data=data)


def test_estimation_creates_without_inputs_and_pm_gets_it(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    est = _est_users(db_session)
    sent = _mails(monkeypatch)

    _login_as(client, est["megha"])
    # Even if a ZIP / workflow is sent, the Estimation Team creates "PM adds later".
    res = _create(client, lww, "SPR_2026_014", workflow_name="Non-XML Workflow",
                  manuscript_workflow_name="Non-XML Workflow")
    assert res.status_code == 200, res.text
    proj = db_session.query(Project).filter(Project.project_code == "SPR_2026_014").first()
    assert proj.workflow_name in (None, "")
    assert proj.file_details["intake"]["manuscript"]["state"] == "awaiting_pm"
    assert proj.file_details["intake"]["created_by"] == "megha"
    assert proj.file_details.get("track_workflows") == {}
    assert "ma_first" not in proj.file_details
    assert db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_2026_014").count() == 0
    assert db_session.query(StageDetail).filter(StageDetail.project == "SPR_2026_014").count() == 0
    assert project_intake.status_of(proj)["label"] == "Awaiting inputs (PM)"

    # PM is required
    bad = client.post("/api/v2/projects/bootstrap", data={"code": "SPR_NOPM", "client_id": str(lww.id)})
    assert bad.status_code == 400 and "PM" in bad.text

    # The PM sees it; Estimation can't send it to MA or plan it.
    _login_as(client, users["pm_u"])
    assert any(p["id"] == proj.id for p in client.get("/api/v2/projects").json()["projects"])
    _login_as(client, est["megha"])
    assert client.post(f"/api/v2/projects/{proj.id}/inputs/send", data={"path": r"\\share\x"}).status_code == 403
    assert client.post(f"/api/v2/projects/{proj.id}/apply-workflows",
                       json={"tracks": {"manuscript": "Non-XML Workflow"}}).status_code == 403
    assert client.patch(f"/api/v2/projects/{proj.id}/track-workflows",
                        json={"track": "manuscript", "workflow_name": "Non-XML Workflow"}).status_code == 403
    assert client.put(f"/api/v2/projects/{proj.id}", json={"status": "Active"}).status_code == 403


def test_estimation_visibility_and_edit_until_handoff(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    est = _est_users(db_session)
    _mails(monkeypatch)

    _login_as(client, est["ravi_est"])
    p_ravi = _create(client, lww, "EST_RAVI").json()["project"]["id"]
    _login_as(client, est["priya_est"])
    p_priya = _create(client, lww, "EST_PRIYA").json()["project"]["id"]
    _login_as(client, users["pm_u"])
    p_pm = _create(client, lww, "PM_OWN", inputs_later="true").json()["project"]["id"]

    def ids():
        return {p["id"] for p in client.get("/api/v2/projects").json()["projects"]}

    # Operator: own only. Manager: every Estimation Team project, not the PM's own.
    _login_as(client, est["ravi_est"])
    assert ids() == {p_ravi}
    _login_as(client, est["megha"])
    assert ids() == {p_ravi, p_priya}

    # Edit rights before hand-off: Operator own only, Manager any Estimation project.
    _login_as(client, est["ravi_est"])
    assert client.put(f"/api/v2/projects/{p_ravi}", json={"priority": "High"}).status_code == 200
    assert client.put(f"/api/v2/projects/{p_priya}", json={"priority": "High"}).status_code == 403
    _login_as(client, est["megha"])
    assert client.put(f"/api/v2/projects/{p_priya}", json={"project_manager": "pm_u", "priority": "Low"}).status_code == 200

    # Hand-off: the PM sends to MA → the Operator is read-only; the Estimation Manager can still edit
    # project information (but never status / workflow).
    _login_as(client, users["pm_u"])
    assert client.post(f"/api/v2/projects/{p_ravi}/inputs/send", data={"path": r"\\nas\in\x"}).status_code == 200
    _login_as(client, est["ravi_est"])
    assert client.put(f"/api/v2/projects/{p_ravi}", json={"priority": "Low"}).status_code == 403
    _login_as(client, est["megha"])
    assert client.put(f"/api/v2/projects/{p_ravi}", json={"priority": "Low"}).status_code == 200
    assert client.put(f"/api/v2/projects/{p_ravi}", json={"status": "Active"}).status_code == 403
    # Admin keeps full access.
    _login_as(client, users["admin_u"])
    assert client.put(f"/api/v2/projects/{p_ravi}", json={"priority": "Low"}).status_code == 200


def test_send_by_path_ma_uploads_completes_and_pm_plans_tracks(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    sent = _mails(monkeypatch)

    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "SPR_PATH", inputs_later="true").json()["project"]["id"]

    # Need files or a path
    assert client.post(f"/api/v2/projects/{pid}/inputs/send", data={}).status_code == 422
    share = r"\\nas01\springer\SPR_PATH\incoming"
    res = client.post(f"/api/v2/projects/{pid}/inputs/send",
                      data={"path": share, "note": "Ch 7 comes later", "ma_due": "2026-12-14"})
    assert res.status_code == 200, res.text
    assert res.json()["batch_no"] == 1 and res.json()["file_count"] == 0

    db_session.expire_all()
    proj = db_session.get(Project, pid)
    ms = proj.file_details["intake"]["manuscript"]
    assert ms["state"] == "with_team" and ms["path"] == share and ms["note"] == "Ch 7 comes later" and ms["by"] == "pm_u"
    inputs_ci = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Inputs").first()
    assert inputs_ci.input_path == share and inputs_ci.input_note == "Ch 7 comes later"
    assert inputs_ci.stage_name == "Manuscript Analysis"
    sd = db_session.query(StageDetail).filter(StageDetail.project == "SPR_PATH").one()
    assert sd.assignee_name == "ashok"
    from app.services import file_service
    assert os.path.isdir(os.path.join(file_service.UPLOAD_DIR, "LWW Health", "SPR_PATH", "Inputs", "batch1"))
    assert db_session.query(models.File).filter(models.File.project_id == pid).count() == 0

    trig = next(m for m in sent if "Manuscript Analysis Triggered" in m["subject"])
    assert "ashok@example.com" in trig["to_email"]
    assert share in trig["text_body"] and "Ch 7 comes later" in trig["text_body"]
    assert "Input path" in trig["html_body"]

    # A second send while MA still has batch 1 is refused.
    assert client.post(f"/api/v2/projects/{pid}/inputs/send", data={"path": share}).status_code == 409

    # MA (Ashok) sees the path, uploads fresh files into the empty folder (added directly), creates chapters.
    _login_as(client, users["ashok"])
    inp = client.get(f"/api/v2/projects/{pid}/inputs").json()
    assert inp["source_path"] == share and inp["files"] == []
    up = client.post(f"/api/v2/projects/{pid}/inputs/upload-updated", files=[
        ("files", ("chap 1 Introduction.docx", _make_docx_bytes("Ch 1"), "application/octet-stream")),
        ("files", ("ch02_Methods.docx", _make_docx_bytes("Ch 2"), "application/octet-stream")),
        ("files", ("ch03_Results.docx", _make_docx_bytes("Ch 3"), "application/octet-stream")),
    ])
    assert up.status_code == 200, up.text
    assert up.json()["added"] == 3 and up.json()["unmatched"] == []
    assert len(client.get(f"/api/v2/projects/{pid}/inputs").json()["files"]) == 3
    assert client.post(f"/api/v2/projects/{pid}/inputs/step", json={"step": "prepare"}).status_code == 200
    mk = client.post(f"/api/v2/projects/{pid}/inputs/create-chapters")
    assert mk.status_code == 200, mk.text
    comp = client.post(f"/api/v2/projects/{pid}/inputs/complete", json={"no_queries": True})
    assert comp.status_code == 200, comp.text

    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert proj.file_details["intake"]["manuscript"]["state"] == "with_pm"
    assert project_intake.status_of(proj)["label"] == "Ready for planning"
    # No stages planned by MA completion (only the Inputs MA row).
    assert {s.chapters for s in db_session.query(StageDetail).filter(StageDetail.project == "SPR_PATH").all()} == {"Inputs"}

    # PM: Save plan without a Manuscript workflow is refused; Art without rows is refused.
    _login_as(client, users["pm_u"])
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={"tracks": {"art": "Art-01"}}).status_code == 422
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"}, "art_rows": []}).status_code == 422
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"no": "abc", "art": 3}]}).status_code == 422

    res = client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01", "design": "Design Workflow"},
        "art_rows": [{"no": "1", "art": 24}, {"no": "03", "art": 6}],
        "design_title": "Cover + interior",
    })
    assert res.status_code == 200, res.text
    db_session.expire_all()
    rows = {c.chapters: c for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH").all()}
    assert {"Ch 01 - Art", "Ch 03 - Art"} <= set(rows) and "Ch 02 - Art" not in rows
    assert rows["Ch 01 - Art"].tat_counts["counts"]["art_planned"] == 24
    assert rows["Ch 01 - Art"].workflow == "Art-01" and rows["Ch 01 - Art"].stage_name == "Art Assessment"
    assert rows["Design"].workflow == "Design Workflow" and rows["Design"].chapter_title == "Cover + interior"
    assert rows["01"].workflow == "Non-XML Workflow"

    # Re-plan Art: drop chapter 03, change the count.
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"no": "01", "art": 30}]}).status_code == 200
    db_session.expire_all()
    labels = {c.chapters for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH").all()}
    assert "Ch 03 - Art" not in labels
    ch1_art = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Ch 01 - Art").one()
    assert ch1_art.tat_counts["counts"]["art_planned"] == 30

    # Complete-book art: chapter 00 → "Book 00 - Art" / "Book 00 Art", with its count and the path to the files.
    book_path = r"\\nas01\springer\SPR_PATH\Art\Complete"
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"no": "01", "art": 30}, {"no": "00", "art": 120, "path": book_path}]}).status_code == 200
    db_session.expire_all()
    book = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Book 00 - Art").one()
    assert book.chapter_title == "Book 00 Art"
    assert book.tat_counts["counts"]["art_planned"] == 120
    assert book.input_path == book_path and book.workflow == "Art-01"
    assert db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Ch 00 - Art").count() == 0
    # "00" and "0" are the same row.
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"no": "00", "art": 1}, {"no": "0", "art": 2}]}).status_code == 422
    # Back to Ch 01 only for the rest of the test.
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"no": "01", "art": 30}]}).status_code == 200
    db_session.expire_all()
    assert db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Book 00 - Art").count() == 0

    # Approving the plan marks the intake Planned.
    assert client.put(f"/api/v2/projects/{pid}", json={"status": "Active"}).status_code == 200
    db_session.expire_all()
    assert project_intake.status_of(db_session.get(Project, pid))["label"] == "Planned"

    # New chapters later by path → the next batch to the MA team; the planned project stays planned.
    share2 = r"\\nas01\springer\SPR_PATH\CH31-CH35"
    res = client.post(f"/api/v2/projects/{pid}/inputs/send", data={"path": share2, "note": "5 new chapters"})
    assert res.status_code == 200, res.text
    assert res.json()["batch_no"] == 2
    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert project_intake.status_of(proj)["label"] == "Planned"
    assert proj.file_details["intake"]["manuscript"]["path"] == share   # batch 1's record is untouched
    from app.services import ma_intake
    by_no = {b["batch_no"]: b for b in ma_intake.list_ma_batches(proj)}
    assert by_no[2]["source_path"] == share2 and by_no[2]["note"] == "5 new chapters" and by_no[2]["sent_by"] == "pm_u"
    assert by_no[1]["source_path"] == share

    # New Art chapters by path: chapter · art count · path; pending planning on the Art workflow.
    url = f"/api/v2/projects/{pid}/chapters/from-path"
    bad = [
        {"track": "art", "rows": []},
        {"track": "art", "rows": [{"no": "x", "art": 3, "path": r"\\a"}]},
        {"track": "art", "rows": [{"no": "05", "art": -1, "path": r"\\a"}]},
        {"track": "art", "rows": [{"no": "05", "art": 3, "path": " "}]},
        {"track": "art", "rows": [{"no": "05", "art": 3, "path": r"\\a"}, {"no": "5", "art": 1, "path": r"\\b"}]},
        {"track": "art", "rows": [{"no": "01", "art": 3, "path": r"\\a"}]},        # Ch 01 - Art exists
        {"track": "design"},
        {"track": "xml", "path": r"\\a"},
    ]
    for body in bad:
        assert client.post(url, json=body).status_code == 422, body
    res = client.post(url, json={"track": "art", "note": "EPS inside", "rows": [
        {"no": "4", "art": 12, "path": r"\\nas01\art\CH04"}, {"no": "05", "art": 24, "path": r"\\nas01\art\CH05"},
        {"no": "00", "art": 80, "path": r"\\nas01\art\Book"}]})
    assert res.status_code == 200, res.text
    assert res.json()["created"] == ["Ch 04 - Art", "Ch 05 - Art", "Book 00 - Art"]
    db_session.expire_all()
    book = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Book 00 - Art").one()
    assert book.chapter_title == "Book 00 Art" and book.input_path == r"\\nas01\art\Book"
    assert res.json()["redirect"] == f"/projects/{pid}/planning?track=art"
    db_session.expire_all()
    c5 = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Ch 05 - Art").one()
    assert c5.input_path == r"\\nas01\art\CH05" and c5.input_note == "EPS inside" and c5.status == "Received"
    assert c5.tat_counts["counts"]["art_planned"] == 24 and c5.workflow == "Art-01"
    assert ch1_art.id == db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH",
                                                              ChapterInfo.chapters == "Ch 01 - Art").one().id

    # Design by path: saved on the Design chapter (title = the item).
    res = client.post(url, json={"track": "design", "title": "Revised cover", "path": r"\\nas01\design\cover-v2",
                                 "note": "client mark-up"})
    assert res.status_code == 200, res.text
    assert res.json()["redirect"] == f"/projects/{pid}/planning?track=design"
    db_session.expire_all()
    d = db_session.query(ChapterInfo).filter(ChapterInfo.project == "SPR_PATH", ChapterInfo.chapters == "Design").one()
    assert d.input_path == r"\\nas01\design\cover-v2" and d.chapter_title == "Revised cover"

    # Only the PM side may add chapters this way.
    _login_as(client, users["ashok"])
    assert client.post(url, json={"track": "design", "path": r"\\x"}).status_code == 403


def test_art_days_follow_planned_art_count():
    rule = {"kind": "counts_per_day", "levels": [None, None, None],
            "counts": [{"key": "redraws", "label": "redraws", "levels": [10, 10, 10]},
                       {"key": "conversions", "label": "conversions", "levels": [40, 40, 40]}]}
    days, how, _ = tat.stage_days(rule, 1, {"counts": {"art_planned": 24}})
    assert days == 3 and "24 art ÷ 10/day" in how          # slowest rate: the plan is never short
    days2, _, _ = tat.stage_days(rule, 1, {"counts": {"redraws": 5, "art_planned": 24}})
    assert days2 == 1                                      # detailed counts win over the planned total


def test_existing_upload_flow_has_no_intake(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    from tests.test_ma_first import _make_zip_bytes
    _login_as(client, users["pm_u"])
    res = client.post("/api/v2/projects/bootstrap", data={
        "code": "OLD_FLOW", "client_id": str(lww.id), "client_name": "LWW Health", "division_code": "LWW001",
        "project_manager": "pm_u", "ma_first": "true"},
        files={"zip_file": ("in.zip", _make_zip_bytes({"chap 1.docx": _make_docx_bytes("x")}), "application/zip")})
    assert res.status_code == 200, res.text
    proj = db_session.query(Project).filter(Project.project_code == "OLD_FLOW").first()
    assert "intake" not in proj.file_details and project_intake.status_of(proj) is None
    assert proj.file_details["ma_first"]["step"] == "analysis"


def test_bookmap_art_count_follows_uploaded_art(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "BM_ART", inputs_later="true").json()["project"]["id"]
    art = ChapterInfo(client="LWW001", project="BM_ART", chapters="Ch 01 - Art", workflow="Art-01",
                      tat_counts={"counts": {"art_planned": 5}})
    art2 = ChapterInfo(client="LWW001", project="BM_ART", chapters="Ch 02 - Art", workflow="Art-01",
                       tat_counts={"counts": {"art_planned": 10}})
    db_session.add_all([art, art2])
    db_session.flush()
    for i in range(3):  # the Art team uploaded 3 finished art files for chapter 01
        db_session.add(models.File(project_id=pid, chapter_id=art.id, filename=f"fig1_{i}.eps", file_type="eps",
                                   category="Art", path=f"/tmp/fig1_{i}.eps", version=1))
    db_session.commit()

    body = client.get(f"/api/v2/projects/{pid}/bookmap").json()
    assert body["art_uploaded"] == {"01": 3}
    assert body["art_planned"] == {"01": 5, "02": 10}
