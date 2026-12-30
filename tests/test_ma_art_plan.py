"""MA team fills the art plan (part · no/letter · art count · path) → PM plans it in Step A → art chapters."""
from __future__ import annotations

import pytest

from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo
from app.services import art_labels

from tests.test_ma_first import _login_as, _make_docx_bytes, _setup_world
from tests.test_project_intake import _create, _mails


@pytest.mark.parametrize("part,no,label,title", [
    ("CH", "1", "Ch 01 - Art", "Chapter 01 Art"),
    ("CH", "00", "Book 00 - Art", "Book 00 Art"),
    ("Book", "", "Book 00 - Art", "Book 00 Art"),
    ("FM", "", "FM - Art", "Front matter Art"),
    ("BM", "", "BM - Art", "Back matter Art"),
    ("App", "b", "App B - Art", "Appendix B Art"),
    ("PT", "2", "PT 02 - Art", "Part 02 Art"),
    ("Appendix", "C", "App C - Art", "Appendix C Art"),   # input-file Part names work too
    ("Complete Book", "", "Book 00 - Art", "Book 00 Art"),
])
def test_art_label_and_round_trip(part, no, label, title):
    assert art_labels.art_label(part, no) == (label, title)
    p, n = art_labels.parse_art_label(label)
    assert art_labels.art_label(p, n)[0] == label


@pytest.mark.parametrize("part,no", [("CH", ""), ("CH", "x"), ("App", ""), ("App", "AB"), ("PT", "0"), ("Cover", "1")])
def test_art_label_refuses_bad_rows(part, no):
    with pytest.raises(art_labels.ArtLabelError):
        art_labels.art_label(part, no)


def test_ma_create_chapters_names_appendix_and_part_art():
    from app.services.ma_intake import _resolve_chapter_number

    assert _resolve_chapter_number({"type": "Art", "part": "Appendix", "letter": "b"})[0] == "App B - Art"
    assert _resolve_chapter_number({"type": "Art", "part": "PT", "nn": "2"})[0] == "PT 02 - Art"
    assert _resolve_chapter_number({"type": "Art", "part": "FM"})[0] == "FM - Art"
    assert _resolve_chapter_number({"type": "Art", "part": "Index"})[0] == "BM - Art"
    assert _resolve_chapter_number({"type": "Art", "part": "CH", "nn": "4"})[0] == "Ch 04 - Art"
    assert _resolve_chapter_number({"type": "Art", "part": "Complete Book"})[0] == "Book 00 - Art"


def test_art_plan_summary_line():
    assert art_labels.art_plan_summary([]) == ""
    rows = [{"part": "Book", "art": 120}, {"part": "CH", "no": "01", "art": 64}, {"part": "FM", "art": None}]
    assert art_labels.art_plan_summary(rows) == "Art plan: 3 art chapters, 184 art (Book Art – 120)."


PLAN = [
    {"part": "Book", "art": 120, "path": r"\\nas\ART\Book"},
    {"part": "FM", "art": 6, "path": r"\\nas\ART\FM"},
    {"part": "CH", "no": "1", "art": 64, "path": r"\\nas\ART\Ch01"},
    {"part": "CH", "no": "02", "art": 78},
    {"part": "App", "no": "a", "art": 12},
    {"part": "App", "no": "B", "art": 9},
    {"part": "PT", "no": "1", "art": 4},
    {"part": "BM", "art": 10, "path": r"\\nas\ART\BM"},
]


def test_ma_saves_art_plan_pm_applies_it(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    sent = _mails(monkeypatch)

    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "ART_PLAN1", inputs_later="true").json()["project"]["id"]
    assert client.post(f"/api/v2/projects/{pid}/inputs/send",
                       data={"path": r"\\nas\in", "ma_due": "2099-12-31"}).status_code == 200

    _login_as(client, users["ashok"])
    assert client.post(f"/api/v2/projects/{pid}/inputs/upload-updated", files=[
        ("files", ("ch01_Intro.docx", _make_docx_bytes("Ch 1"), "application/octet-stream")),
    ]).status_code == 200
    assert client.post(f"/api/v2/projects/{pid}/inputs/step", json={"step": "prepare"}).status_code == 200

    url = f"/api/v2/projects/{pid}/inputs/art-plan"
    # Bad rows are refused and nothing is saved.
    assert client.put(url, json={"rows": [{"part": "CH", "no": "00"}, {"part": "Book"}]}).status_code == 422
    assert client.put(url, json={"rows": [{"part": "App", "no": "A"}, {"part": "App", "no": "a"}]}).status_code == 422
    assert client.put(url, json={"rows": [{"part": "App"}]}).status_code == 422
    assert client.put(url, json={"rows": [{"part": "CH", "no": "3", "art": -1}]}).status_code == 422
    assert client.get(f"/api/v2/projects/{pid}/inputs").json()["art_plan"]["rows"] == []

    res = client.put(url, json={"rows": PLAN})
    assert res.status_code == 200, res.text
    saved = res.json()
    assert saved["saved_by"] == "ashok" and saved["saved_at"]
    assert [r["label"] for r in saved["rows"]] == [
        "Book 00 - Art", "FM - Art", "Ch 01 - Art", "Ch 02 - Art", "App A - Art", "App B - Art", "PT 01 - Art", "BM - Art"]
    assert saved["rows"][2] == {"part": "CH", "no": "01", "label": "Ch 01 - Art", "art": 64, "path": r"\\nas\ART\Ch01"}
    inp = client.get(f"/api/v2/projects/{pid}/inputs").json()
    assert inp["art_plan"]["rows"] == saved["rows"] and inp["art_plan_locked"] is False

    # Completing MA: the PM's mail carries the art-plan line.
    assert client.post(f"/api/v2/projects/{pid}/inputs/create-chapters").status_code == 200
    assert client.post(f"/api/v2/projects/{pid}/inputs/complete", json={"no_queries": True}).status_code == 200
    done = next(m for m in sent if "Completed" in m["subject"])
    assert "Art plan: 8 art chapters, 303 art (Book Art – 120)." in done["text_body"]

    # Book Map shows the MA plan's art counts before the PM plans them.
    _login_as(client, users["pm_u"])
    bm = client.get(f"/api/v2/projects/{pid}/bookmap").json()["art_planned"]
    assert bm == {"00": 120, "FM - Art": 6, "01": 64, "02": 78, "App A - Art": 12, "App B - Art": 9,
                  "PT 01 - Art": 4, "BM - Art": 10}

    # PM applies the rows Planning filled from the plan (part · no · art · path).
    art_rows = [{"part": r["part"], "no": r["no"], "art": r["art"], "path": r["path"]} for r in saved["rows"]]
    res = client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"}, "art_rows": art_rows})
    assert res.status_code == 200, res.text
    db_session.expire_all()
    art = {c.chapters: c for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == "ART_PLAN1").all()
           if c.chapters.endswith("- Art")}
    assert set(art) == {r["label"] for r in saved["rows"]}
    assert art["App A - Art"].chapter_title == "Appendix A Art"
    assert art["PT 01 - Art"].chapter_title == "Part 01 Art"
    assert art["FM - Art"].tat_counts["counts"]["art_planned"] == 6 and art["FM - Art"].input_path == r"\\nas\ART\FM"
    assert art["BM - Art"].workflow == "Art-01"

    # The PM changes a count in Planning → the Book Map follows the planned count, not the MA plan.
    art_rows[1]["art"] = 8   # FM
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"}, "art_rows": art_rows}).status_code == 200
    assert client.get(f"/api/v2/projects/{pid}/bookmap").json()["art_planned"]["FM - Art"] == 8

    # Removing rows on re-plan deletes the empty art chapters.
    keep = [r for r in art_rows if r["part"] in ("CH", "Book")]
    assert client.post(f"/api/v2/projects/{pid}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow", "art": "Art-01"}, "art_rows": keep}).status_code == 200
    db_session.expire_all()
    left = {c.chapters for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == "ART_PLAN1").all()
            if c.chapters.endswith("- Art")}
    assert left == {"Book 00 - Art", "Ch 01 - Art", "Ch 02 - Art"}

    # Plan approved → the MA art plan is read-only.
    assert client.put(f"/api/v2/projects/{pid}", json={"status": "Active"}).status_code == 200
    _login_as(client, users["ashok"])
    assert client.get(f"/api/v2/projects/{pid}/inputs").json()["art_plan_locked"] is True
    assert client.put(url, json={"rows": PLAN}).status_code == 409
    db_session.expire_all()
    assert len(db_session.get(Project, pid).file_details["ma_first"]["art_plan"]["rows"]) == 8
