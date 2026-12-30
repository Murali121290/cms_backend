"""Art that comes with a later MA batch: MA adds it on the batch, Complete creates the art chapters, the PM plans."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo

from tests.test_ma_first import _login_as, _make_docx_bytes, _setup_world
from tests.test_project_intake import _create, _mails


def _art(db, code):
    db.expire_all()
    return {c.chapters: c for c in db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
            if c.chapters.endswith("- Art")}


def _start_batch(client, users, pid, batch, files):
    _login_as(client, users["pm_u"])
    res = client.post(f"/api/v2/projects/{pid}/inputs/send", data={"path": rf"\\nas\B{batch}", "ma_due": "2099-12-31"})
    assert res.status_code == 200, res.text
    assert res.json()["batch_no"] == batch
    _login_as(client, users["ashok"])
    q = f"?batch={batch}"
    if files:
        up = client.post(f"/api/v2/projects/{pid}/inputs/upload-updated{q}", files=[
            ("files", (name, _make_docx_bytes(name), "application/octet-stream")) for name in files])
        assert up.status_code == 200, up.text
    assert client.post(f"/api/v2/projects/{pid}/inputs/step{q}", json={"step": "prepare"}).status_code == 200
    return q


def test_batch_art_same_other_and_art_only(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    sent = _mails(monkeypatch)

    # Batch 1 → planned with Ch 01 - Art, plan approved.
    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "BATCH_ART", inputs_later="true").json()["project"]["id"]
    _start_batch(client, users, pid, 1, ["ch01_Intro.docx"])
    q1 = "?batch=1"
    assert client.post(f"/api/v2/projects/{pid}/inputs/create-chapters").status_code == 200
    assert client.post(f"/api/v2/projects/{pid}/inputs/complete", json={"no_queries": True}).status_code == 200
    _login_as(client, users["pm_u"])
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"},
        "art_rows": [{"part": "CH", "no": "01", "art": 5}]}).status_code == 200
    assert client.put(f"/api/v2/projects/{pid}", json={"status": "Active"}).status_code == 200
    _login_as(client, users["ashok"])
    inp1 = client.get(f"/api/v2/projects/{pid}/inputs{q1}").json()
    assert inp1["art_plan_mode"] == "batch" and inp1["art_plan_locked"] is True   # batch 1 is done

    # ── Case A + B: Batch 2 brings Ch 61, 62 with art for 61 and for another chapter (70).
    q = _start_batch(client, users, pid, 2, ["ch61_Heart.docx", "ch62_Lungs.docx"])
    mk = client.post(f"/api/v2/projects/{pid}/inputs/create-chapters{q}")
    assert mk.status_code == 200, mk.text
    inp = client.get(f"/api/v2/projects/{pid}/inputs{q}").json()
    assert inp["art_plan_mode"] == "batch" and inp["art_plan_locked"] is False
    assert inp["batch_chapters"] == ["61", "62"]
    assert "Ch 01 - Art" in inp["existing_art_chapters"]
    # The batch's own new chapters are not "already existing" after Create Chapters.
    assert not any("already exists" in e for e in inp["errors"]), inp["errors"]
    assert not any("already exists" in w for r in inp["files"] for w in r["warnings"])

    url = f"/api/v2/projects/{pid}/inputs/art-plan{q}"
    bad = client.put(url, json={"rows": [{"part": "CH", "no": "1", "art": 3}]})
    assert bad.status_code == 422 and "already exists" in bad.json()["detail"]
    ok = client.put(url, json={"rows": [
        {"part": "CH", "no": "61", "art": 18, "path": r"\\nas\B2\Art\Ch61"},
        {"part": "CH", "no": "70", "art": 15},
    ]})
    assert ok.status_code == 200, ok.text
    assert [r["label"] for r in ok.json()["rows"]] == ["Ch 61 - Art", "Ch 70 - Art"]
    assert "Ch 61 - Art" not in _art(db_session, "BATCH_ART")       # nothing made before Complete

    sent.clear()
    assert client.post(f"/api/v2/projects/{pid}/inputs/complete{q}", json={"no_queries": True}).status_code == 200, "complete batch 2"
    art = _art(db_session, "BATCH_ART")
    assert {"Ch 61 - Art", "Ch 70 - Art"} <= set(art)
    c61 = art["Ch 61 - Art"]
    assert c61.tat_counts["counts"]["art_planned"] == 18 and c61.input_path == r"\\nas\B2\Art\Ch61"
    assert c61.workflow == "Art-01" and c61.chapter_title == "Chapter 61 Art"
    assert art["Ch 70 - Art"].tat_counts["counts"]["art_planned"] == 15
    proj = db_session.get(Project, pid)
    created2 = proj.file_details["ma_first"]["batches"]["2"]["created_chapters"]
    assert {"61", "62", "Ch 61 - Art", "Ch 70 - Art"} <= set(created2)
    mail = next(m for m in sent if "Completed" in m["subject"])
    assert "Art in this batch: Ch 61 - Art (18), Ch 70 - Art (15)." in mail["text_body"]
    # Sent to the PM → the batch art is read-only for MA.
    assert client.put(url, json={"rows": []}).status_code == 409
    # Book Map shows the counts.
    _login_as(client, users["pm_u"])
    bm = client.get(f"/api/v2/projects/{pid}/bookmap").json()["art_planned"]
    assert bm["61"] == 18 and bm["70"] == 15

    # ── Case C: Batch 3 is art only (Ch 72 art by path) — completes without manuscript chapters.
    q = _start_batch(client, users, pid, 3, [])
    url3 = f"/api/v2/projects/{pid}/inputs/art-plan{q}"
    assert client.post(f"/api/v2/projects/{pid}/inputs/complete{q}", json={"no_queries": True}).status_code == 409   # nothing yet
    assert client.put(url3, json={"rows": [{"part": "CH", "no": "70", "art": 1}]}).status_code == 422  # made in batch 2
    assert client.put(url3, json={"rows": [{"part": "CH", "no": "72", "art": 9, "path": r"\\nas\B3\Ch72"},
                                           {"part": "App", "no": "a", "art": 4}]}).status_code == 200
    res = client.post(f"/api/v2/projects/{pid}/inputs/complete{q}", json={"no_queries": True})
    assert res.status_code == 200, res.text
    art = _art(db_session, "BATCH_ART")
    assert art["Ch 72 - Art"].input_path == r"\\nas\B3\Ch72" and art["App A - Art"].chapter_title == "Appendix A Art"

    # ── Case D: Batch 4 with no art — unchanged, no art chapters made.
    before = set(_art(db_session, "BATCH_ART"))
    q = _start_batch(client, users, pid, 4, ["ch63_Kidney.docx"])
    assert client.post(f"/api/v2/projects/{pid}/inputs/create-chapters{q}").status_code == 200
    assert client.post(f"/api/v2/projects/{pid}/inputs/complete{q}", json={"no_queries": True}).status_code == 200
    assert set(_art(db_session, "BATCH_ART")) == before


def test_batch_art_without_an_art_workflow_waits_for_step_a(db_session):
    """No Art workflow yet: the art chapters are still created on Complete & Notify PM (with their art count);
    the PM chooses the Art workflow afterwards in Planning Step A."""
    from app.routers.ma_inputs import _create_batch_art_chapters

    _setup_world(db_session)
    proj = Project(project_code="NO_ART_WF", client_name="LWW Health", division_code="LWW001", status="Active",
                   project_manager="pm_u", file_details={"ma_first": {"batches": {"2": {"step": "prepare"}}}})
    db_session.add(proj)
    db_session.commit()
    state = {"step": "prepare", "batch_art": {"rows": [{"part": "CH", "no": "70", "label": "Ch 70 - Art", "art": 3}]}}
    assert _create_batch_art_chapters(db_session, proj, state, 2) == ["Ch 70 - Art"]
    db_session.commit()
    ci = db_session.query(ChapterInfo).filter_by(project="NO_ART_WF", chapters="Ch 70 - Art").one()
    assert (ci.workflow or "") == "" and ci.tat_counts["counts"]["art_planned"] == 3
