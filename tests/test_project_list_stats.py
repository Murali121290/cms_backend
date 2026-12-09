"""Projects list: additive B5/B6 fields (chapter status, current stages, MS/Proof pages) + Proof PDF page_count."""
from pathlib import Path

import pytest
from sqlalchemy import text

from app import models
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail

EXISTING_FIELDS = (
    "id", "code", "title", "project_code", "project_title", "client_id", "client_name", "xml_standard", "status",
    "chapter_count", "file_count", "estimated_pages", "actual_pages", "manuscript_pages", "due_date",
    "due_date_history", "is_delayed",
)


def _make_pdf(path: Path, pages: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    import fitz  # PyMuPDF (requirements.txt)
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page()
    doc.save(str(path))
    doc.close()
    return path


def _stage(db, name):
    db.execute(text("INSERT INTO stage_master (stage_name, description, roles, active_status) VALUES (:n, :n, '[]', 1)"),
               {"n": name})


@pytest.fixture()
def world(db_session, temp_upload_root):
    db = db_session
    for s in ("Language Editing", "Manuscript Analysis", "Typesetting"):
        _stage(db, s)
    db.commit()
    project = Project(code="WMS1", project_code="WMS1", title="WMS Book", client_name="CUP", xml_standard="NLM",
                      status="In Progress", estimated_pages=400, actual_pages=0)
    db.add(project)
    db.commit()

    def ch(name, stage, status="In-progress", ms=None):
        db.add(ChapterInfo(client="CUP", project="WMS1", chapters=name, workflow="WF", stage_name=stage,
                           status=status, manuscript_pages=ms))

    def sd(name, stage, custody, assignee=None, stage_status="In-progress"):
        db.add(StageDetail(client="CUP", project="WMS1", chapters=name, stage_name=stage, workflow="WF",
                           custody_status=custody, assignee_name=assignee, stage_status=stage_status))

    # Non-numeric WMS chapter names: chapter_count (existing) stays 0, wms_chapter_total shows the real number.
    ch("Ch1", "Language Editing", ms=100); sd("Ch1", "Language Editing", "unassigned")
    ch("Ch2", "Language Editing", ms=80); sd("Ch2", "Language Editing", "in_progress")
    ch("Ch3", "Language Editing", ms=50); sd("Ch3", "Language Editing", "returned_for_review")
    ch("Ch4", "Manuscript Analysis"); sd("Ch4", "Manuscript Analysis", "qa_approved")
    ch("Ch5", "Typesetting", status="complete"); sd("Ch5", "Typesetting", "transitioned", stage_status="Completed")
    ch("Ch6", "Typesetting")  # no stage row yet
    ch("CE support", "Language Editing", ms=999)  # support track: excluded
    db.commit()
    db.refresh(project)
    return {"db": db, "project": project, "upload": temp_upload_root}


def _proof(db, project, chapter, path, name, uploaded_at=None):
    rec = models.File(project_id=project.id, chapter_id=chapter.id, filename=name, file_type="application/pdf",
                      category="Proof", path=str(path), version=1, uploaded_at=uploaded_at)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec


def test_proof_pdf_page_count_set_on_insert(world):
    db, project = world["db"], world["project"]
    chapter = db.query(ChapterInfo).filter_by(project="WMS1", chapters="Ch1").one()
    pdf = _make_pdf(world["upload"] / "WMS1" / "Ch1" / "Proof" / "ch1.pdf", 3)
    rec = _proof(db, project, chapter, pdf, "ch1.pdf")
    assert rec.page_count == 3

    # A newer version replacing the file updates the count.
    _make_pdf(pdf, 5)
    rec.version = 2
    db.commit()
    db.refresh(rec)
    assert rec.page_count == 5


def test_page_count_not_set_for_non_proof_or_broken_files(world):
    db, project = world["db"], world["project"]
    chapter = db.query(ChapterInfo).filter_by(project="WMS1", chapters="Ch1").one()
    pdf = _make_pdf(world["upload"] / "WMS1" / "Ch1" / "Manuscript" / "x.pdf", 2)
    rec = models.File(project_id=project.id, chapter_id=chapter.id, filename="x.pdf", category="Manuscript",
                      path=str(pdf), version=1)
    db.add(rec)
    db.commit()
    assert rec.page_count is None

    broken = world["upload"] / "WMS1" / "Ch1" / "Proof" / "broken.pdf"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_bytes(b"not a pdf")
    rec2 = _proof(db, project, chapter, broken, "broken.pdf")  # must not raise
    assert rec2.page_count is None


def test_project_list_new_fields(world, auth_cookie_client, admin_user):
    from datetime import datetime, timedelta
    db, project = world["db"], world["project"]
    ch1 = db.query(ChapterInfo).filter_by(project="WMS1", chapters="Ch1").one()
    ch2 = db.query(ChapterInfo).filter_by(project="WMS1", chapters="Ch2").one()
    old = datetime(2026, 1, 1)
    _proof(db, project, ch1, _make_pdf(world["upload"] / "p" / "ch1_v1.pdf", 4), "ch1_v1.pdf", uploaded_at=old)
    _proof(db, project, ch1, _make_pdf(world["upload"] / "p" / "ch1_v2.pdf", 6), "ch1_v2.pdf",
           uploaded_at=old + timedelta(days=1))
    _proof(db, project, ch2, _make_pdf(world["upload"] / "p" / "ch2.pdf", 10), "ch2.pdf", uploaded_at=old)

    client = auth_cookie_client(admin_user)
    res = client.get("/api/v2/projects")
    assert res.status_code == 200
    p = next(x for x in res.json()["projects"] if x["id"] == project.id)

    assert p["chapter_status_counts"] == {
        "not_started": 2, "in_progress": 1, "with_qa": 1, "ready_to_move": 1, "completed": 1,
    }
    assert p["current_stages"] == [
        {"stage": "Language Editing", "count": 3},
        {"stage": "Manuscript Analysis", "count": 1},
        {"stage": "Typesetting", "count": 1},
    ]
    assert p["ms_pages"] == 230
    assert p["proof_pages"] == 16  # latest proof of Ch1 (6) + Ch2 (10)
    assert p["wms_chapter_total"] == 6

    # Existing fields keep their values.
    assert p["chapter_count"] == 0
    assert p["estimated_pages"] == 400
    assert p["actual_pages"] == 0
    for f in EXISTING_FIELDS:
        assert f in p

    # Same fields on the by-client list used by the Projects views (grid / list / table).
    from app.domains.clients.models import Client
    cl = Client(category_type="organization", contact_type="Customer", company="CUP", division="CUP",
                email="cup@example.com")
    db.add(cl)
    db.commit()
    res2 = client.get(f"/api/v2/projects/client/{cl.id}")
    assert res2.status_code == 200
    p2 = next(x for x in res2.json() if x["id"] == project.id)
    for key in ("chapter_status_counts", "current_stages", "ms_pages", "proof_pages", "wms_chapter_total",
                "chapter_count", "estimated_pages", "actual_pages"):
        assert p2[key] == p[key]


def test_project_list_legacy_proof_without_page_count_is_backfilled(world, auth_cookie_client, admin_user):
    db, project = world["db"], world["project"]
    ch1 = db.query(ChapterInfo).filter_by(project="WMS1", chapters="Ch1").one()
    rec = _proof(db, project, ch1, _make_pdf(world["upload"] / "p" / "legacy.pdf", 7), "legacy.pdf")
    db.execute(text("UPDATE files SET page_count = NULL WHERE id = :i"), {"i": rec.id})
    db.commit()

    client = auth_cookie_client(admin_user)
    p = next(x for x in client.get("/api/v2/projects").json()["projects"] if x["id"] == project.id)
    assert p["proof_pages"] == 7
    db.expire_all()
    assert db.get(models.File, rec.id).page_count == 7


def test_project_without_chapters_has_empty_stats(db_session, auth_cookie_client, admin_user):
    project = Project(code="EMPTY1", project_code="EMPTY1", title="Empty", client_name="X", xml_standard="NLM")
    db_session.add(project)
    db_session.commit()
    client = auth_cookie_client(admin_user)
    p = next(x for x in client.get("/api/v2/projects").json()["projects"] if x["id"] == project.id)
    assert p["chapter_status_counts"] == {
        "not_started": 0, "in_progress": 0, "with_qa": 0, "ready_to_move": 0, "completed": 0,
    }
    assert p["current_stages"] == []
    assert p["ms_pages"] is None and p["proof_pages"] is None
    assert p["wms_chapter_total"] == 0
