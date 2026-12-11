"""Each archived file version keeps the name and time of the person who uploaded *that* version,
not the person who replaced it."""
from datetime import datetime

from app import models
from app.domains.files import version_service
from app.domains.workflow.models import ChapterInfo

from tests.test_chapter_hold import hold_world, no_peoplehub  # noqa: F401  (fixtures)
from tests.test_workspace_custody import as_user, mails, world  # noqa: F401  (fixtures)


def _upload(client, pid, cid, body=b"x"):
    r = client.post(f"/api/v2/projects/{pid}/chapters/{cid}/files/upload", data={"category": "Manuscript"},
                    files={"files": ("ch01.docx", body, "application/octet-stream")})
    assert r.status_code == 200, r.text


def test_archived_version_keeps_its_own_uploader(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pid, cid = w["proj"].id, w["ch1"].id
    lead, admin = w["lead"], w["admin"]

    _upload(as_user(lead), pid, cid, b"v1")
    f = db.query(models.File).filter_by(chapter_id=cid, filename="ch01.docx").one()
    assert f.version == 1 and f.uploaded_by_id == lead.id
    v1_time = f.uploaded_at

    _upload(as_user(admin), pid, cid, b"v2")
    db.expire_all()
    f = db.get(models.File, f.id)
    assert f.version == 2 and f.uploaded_by_id == admin.id      # current = the new uploader
    v1 = db.query(models.FileVersion).filter_by(file_id=f.id, version_num=1).one()
    assert v1.uploaded_by_id == lead.id                          # v1 = who really uploaded it
    assert v1.uploaded_at.replace(tzinfo=None) == v1_time.replace(tzinfo=None)

    _upload(as_user(lead), pid, cid, b"v3")
    db.expire_all()
    f = db.get(models.File, f.id)
    v2 = db.query(models.FileVersion).filter_by(file_id=f.id, version_num=2).one()
    assert f.version == 3 and f.uploaded_by_id == lead.id
    assert v2.uploaded_by_id == admin.id


def test_archive_without_known_uploader_stays_empty(hold_world, tmp_path):
    db = hold_world["db"]
    ch = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()
    src = tmp_path / "legacy.docx"
    src.write_bytes(b"old")
    f = models.File(project_id=hold_world["proj"].id, chapter_id=ch.id, filename="legacy.docx", category="Manuscript",
                    path=str(src), version=4, uploaded_by_id=None, uploaded_at=datetime(2026, 1, 5, 10, 0))
    db.add(f)
    db.commit()
    entry = version_service.archive_existing_file(db, existing_file=f, base_path=str(tmp_path),
                                                  uploaded_by_id=hold_world["admin"].id)
    assert entry.version_num == 4
    assert entry.uploaded_by_id is None                         # unknown, never the replacer
    assert entry.uploaded_at == datetime(2026, 1, 5, 10, 0)     # when v4 was uploaded, not "now"
    assert f.uploaded_by_id == hold_world["admin"].id           # the new current version is the replacer's
