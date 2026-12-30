"""Client samples go through the same MA route as chapters: Inputs -> MA -> mapping (Type = Sample) -> Complete."""
from __future__ import annotations

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo
from app.services import file_naming

from tests.test_ma_batch_art import _start_batch
from tests.test_ma_first import _login_as, _setup_world
from tests.test_project_intake import _create, _mails


def test_sample_naming_rules():
    assert file_naming.classify_input("Blakey_Ch3_sample.docx")["type"] == "Sample"
    assert file_naming.classify_input("Blakey_Ch3_sample.docx")["nn"] == "03"
    assert file_naming.classify_input("Sampled_ch01.docx")["type"] == "Manuscript"
    assert file_naming.classify_input("sample_fig1.tif")["type"] == "Art"   # only manuscript files

    row = {"type": "Sample", "part": "CH", "nn": "3", "filename": "x.docx"}
    assert file_naming.suggest_name({"chapter": "{job_no}_C{nn}"}, {}, row) == "Ch 03 - Sample.docx"
    assert file_naming.suggest_name(None, {}, {**row, "part": "FM"}) == "FM - Sample.docx"
    assert file_naming.sample_chapter_label({"part": "Book"}) == "Book - Sample"

    rows = [
        {"file_id": 1, "type": "Sample", "part": "CH", "nn": "03", "new_name": "a.docx"},
        {"file_id": 2, "type": "Sample", "part": "CH", "nn": "3", "new_name": "b.docx"},
        {"file_id": 3, "type": "Sample", "part": "BM", "new_name": "c.docx"},
        {"file_id": 4, "type": "Sample", "part": "Index", "new_name": "d.docx"},
        {"file_id": 5, "type": "Sample", "part": "CH", "nn": "", "new_name": "e.docx"},
    ]
    v = file_naming.validate(rows, existing_samples={"BM - Sample"})
    assert any("Duplicate sample: Ch 03 - Sample" in m for m in v["row_issues"][1])
    assert any("already exists" in m for m in v["row_issues"][3])
    assert 4 in v["row_issues"] and 5 in v["row_issues"]
    # A sample doesn't count as a manuscript chapter (no clash with chapter 03).
    ok = file_naming.validate([{"file_id": 1, "type": "Sample", "part": "CH", "nn": "03", "new_name": "a.docx"}],
                              existing_chapters={"03"})
    assert not ok["errors"]


def test_samples_only_batch_maps_and_completes(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    sent = _mails(monkeypatch)

    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "SAMPLE_MA", inputs_later="true").json()["project"]["id"]
    q = _start_batch(client, users, pid, 1, ["Blakey_Ch3_sample.docx", "Blakey_FM_sample.docx"])

    inp = client.get(f"/api/v2/projects/{pid}/inputs{q}").json()
    by_name = {r["filename"]: r for r in inp["files"]}
    ch3 = by_name["Blakey_Ch3_sample.docx"]
    fm = by_name["Blakey_FM_sample.docx"]
    assert ch3["type"] == "Sample" and ch3["new_name"] == "Ch 03 - Sample.docx"
    # MA team sets the FM row explicitly (Type Sample, Part FM).
    rows = [
        {"file_id": ch3["file_id"], "type": "Sample", "part": "CH", "nn": "03"},
        {"file_id": fm["file_id"], "type": "Sample", "part": "FM", "nn": ""},
    ]
    prev = client.post(f"/api/v2/projects/{pid}/inputs/preview{q}", json={"rows": rows})
    assert prev.status_code == 200, prev.text
    assert {f["suggested"] for f in prev.json()["files"]} == {"Ch 03 - Sample.docx", "FM - Sample.docx"}
    assert not prev.json()["errors"], prev.json()["errors"]

    mk = client.post(f"/api/v2/projects/{pid}/inputs/create-chapters{q}", json={"rows": rows})
    assert mk.status_code == 200, mk.text
    assert set(mk.json()["sample_chapters"]) == {"Ch 03 - Sample", "FM - Sample"}

    db_session.expire_all()
    project = db_session.get(Project, pid)
    chs = {c.chapters: c for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == project.project_code)}
    assert "Ch 03 - Sample" in chs and "FM - Sample" in chs
    assert "03" not in chs and "FM" not in chs                       # no manuscript chapters made
    assert (chs["Ch 03 - Sample"].workflow or "") == ""             # PM chooses the Sample workflow in Step A
    files = [f for f in chs["Ch 03 - Sample"].files if f.category == "Manuscript"]
    assert files and files[0].filename == "Ch 03 - Sample.docx"
    created = project.file_details["ma_first"]["batches"]["1"]["created_chapters"]
    assert "Ch 03 - Sample" in created and "FM - Sample" in created

    inp = client.get(f"/api/v2/projects/{pid}/inputs{q}").json()
    assert set(inp["created_chapters"]) >= {"Ch 03 - Sample", "FM - Sample"}
    assert not inp["errors"], inp["errors"]                          # Sync / Re-check: own samples are fine

    sent.clear()
    done = client.post(f"/api/v2/projects/{pid}/inputs/complete", json={"no_queries": True})
    assert done.status_code == 200, done.text
    db_session.expire_all()
    project = db_session.get(Project, pid)
    skipped = project.file_details["skipped_stages"]
    assert "Manuscript Analysis" in skipped["sample"]
    assert "Manuscript Analysis" in skipped["manuscript"] and "Manuscript Analysis" in skipped["art"]


def test_complete_without_chapters_or_samples_still_blocked(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "SAMPLE_NONE", inputs_later="true").json()["project"]["id"]
    _start_batch(client, users, pid, 1, ["notes.txt"])
    res = client.post(f"/api/v2/projects/{pid}/inputs/complete", json={"no_queries": True})
    assert res.status_code == 409 and "Create chapters first" in res.json()["detail"]


def test_mapping_a_sample_that_already_exists_is_blocked(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "SAMPLE_DUP", inputs_later="true").json()["project"]["id"]
    project = db_session.get(Project, pid)
    db_session.add(ChapterInfo(client=project.division_code or "", project=project.project_code,
                               chapters="Ch 03 - Sample", chapter_title="Ch 03 - Sample", status="In-progress"))
    db_session.commit()
    q = _start_batch(client, users, pid, 1, ["Blakey_Ch3_sample.docx"])
    inp = client.get(f"/api/v2/projects/{pid}/inputs{q}").json()
    assert any("Ch 03 - Sample already exists" in e for e in inp["errors"]), inp["errors"]
    assert client.post(f"/api/v2/projects/{pid}/inputs/create-chapters{q}").status_code == 422
