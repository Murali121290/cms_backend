"""Rename a file: history stays on the same row (v10 renamed -> v11); stage owner / project PM / Admin only."""
import os

from app import models
from app.domains.workflow.models import ChapterInfo

from tests.test_chapter_hold import hold_world, no_peoplehub  # noqa: F401  (fixtures)
from tests.test_workspace_custody import _user, as_user, mails, world  # noqa: F401  (fixtures)


def _upload(client, pid, cid, name="ch01.docx", body=b"x"):
    r = client.post(f"/api/v2/projects/{pid}/chapters/{cid}/files/upload", data={"category": "Manuscript"},
                    files={"files": (name, body, "application/octet-stream")})
    assert r.status_code == 200, r.text


def _file(db, cid, name):
    db.expire_all()
    return db.query(models.File).filter_by(chapter_id=cid, filename=name).one_or_none()


def test_rename_keeps_history_and_continues_the_version_chain(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pid, cid = w["proj"].id, w["ch1"].id
    lead = as_user(w["lead"])
    for body in (b"v1", b"v2", b"v3"):
        _upload(lead, pid, cid, body=body)
    f = _file(db, cid, "ch01.docx")
    assert f.version == 3
    old_path = f.path if os.path.isabs(f.path) else None

    r = as_user(w["pm"]).patch(f"/api/v2/files/{f.id}/rename", json={"new_name": "ch01_edited"})
    assert r.status_code == 200, r.text
    assert r.json()["filename"] == "ch01_edited.docx" and r.json()["version"] == 4

    f = _file(db, cid, "ch01_edited.docx")
    assert f is not None and f.version == 4 and f.uploaded_by_id == w["pm"].id
    assert _file(db, cid, "ch01.docx") is None
    assert os.path.exists(f.path)
    if old_path:
        assert not os.path.exists(old_path)
    with open(f.path, "rb") as fh:
        assert fh.read() == b"v3"                        # same content, new name
    v3 = db.query(models.FileVersion).filter_by(file_id=f.id, version_num=3).one()
    assert v3.reason == "Renamed to ch01_edited.docx"
    assert v3.uploaded_by_id == w["lead"].id           # v3 was the lead's upload
    assert os.path.basename(v3.path) == "ch01_v3.docx"  # archived under the old name
    assert db.query(models.FileVersion).filter_by(file_id=f.id).count() == 3

    # Uploading under the new name continues the same chain.
    _upload(lead, pid, cid, name="ch01_edited.docx", body=b"v5")
    f = _file(db, cid, "ch01_edited.docx")
    assert f.version == 5

    # The file list offers the action only to people who may use it.
    from app.routers.api_v2 import _serialize_file_record
    db.info.pop("can_rename_cache", None)
    assert "rename" in _serialize_file_record(f, viewer=w["pm"], db=db).available_actions
    assert "rename" not in _serialize_file_record(f, viewer=w["emp"], db=db).available_actions


def test_who_can_rename(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pid, cid = w["proj"].id, w["ch1"].id
    _upload(as_user(w["lead"]), pid, cid)
    f = _file(db, cid, "ch01.docx")
    other_pm = _user(db, "pm_other", "Project Manager", team="PM Team")
    hybrid = _user(db, "pm_hybrid", "Project Manager", team="PM Team")
    w["proj"].hybrid_project_manager = "pm_hybrid"
    db.commit()

    def rename(user, name):
        return as_user(user).patch(f"/api/v2/files/{f.id}/rename", json={"new_name": name})

    assert rename(w["emp"], "x1").status_code == 403         # a worker
    assert rename(other_pm, "x2").status_code == 403         # PM of another project
    assert rename(w["ts_lead"], "x3").status_code == 403     # owner of a different stage
    assert rename(w["lead"], "a1").status_code == 200        # stage owner of the current stage
    assert rename(hybrid, "a2").status_code == 200           # hybrid PM
    assert rename(w["pm"], "a3").status_code == 200          # PM
    assert rename(w["admin"], "a4").status_code == 200       # Admin
    assert _file(db, cid, "a4.docx").version == 5


def test_rename_refusals(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pid, cid = w["proj"].id, w["ch1"].id
    lead, pm = as_user(w["lead"]), as_user(w["pm"])
    _upload(lead, pid, cid, name="a.docx")
    _upload(lead, pid, cid, name="b.docx")
    a = _file(db, cid, "a.docx")

    def rename(name, who=pm):
        return who.patch(f"/api/v2/files/{a.id}/rename", json={"new_name": name})

    assert rename("").status_code == 400
    assert rename("bad/name").status_code == 400
    assert rename("a").status_code == 400                   # unchanged
    assert rename("a.docx").status_code == 400              # typed extension ignored -> unchanged
    assert rename("B").status_code == 409                   # b.docx exists (case-insensitive)

    # On hold: the stage owner is frozen out, the PM is not.
    assert pm.post(f"/api/v2/projects/{pid}/chapters/hold", json={"chapter_ids": [cid], "reason": "x"}).status_code == 200
    assert rename("c", who=lead).status_code == 409
    assert rename("c").status_code == 200


def test_project_level_and_inputs_files(hold_world, as_user, tmp_path):
    w, db = hold_world, hold_world["db"]
    p = tmp_path / "brief.pdf"
    p.write_bytes(b"x")
    from app.domains.workflow.models import StageMaster
    if not db.query(StageMaster).filter_by(stage_name="Manuscript Analysis").first():
        db.add(StageMaster(stage_name="Manuscript Analysis", active_status=True))
        db.commit()
    proj_file = models.File(project_id=w["proj"].id, chapter_id=None, filename="brief.pdf", category="Misc",
                            file_type="pdf", path=str(p), version=1)
    inputs = ChapterInfo(client="CUP", project="P1", chapters="Inputs", workflow="WF",
                         stage_name="Manuscript Analysis", status="In-progress")
    db.add_all([proj_file, inputs])
    db.commit()
    q = tmp_path / "in.docx"
    q.write_bytes(b"x")
    in_file = models.File(project_id=w["proj"].id, chapter_id=inputs.id, filename="in.docx", category="Manuscript",
                          file_type="docx", path=str(q), version=1)
    db.add(in_file)
    db.commit()

    assert as_user(w["lead"]).patch(f"/api/v2/files/{proj_file.id}/rename", json={"new_name": "b2"}).status_code == 403
    assert as_user(w["pm"]).patch(f"/api/v2/files/{proj_file.id}/rename", json={"new_name": "b2"}).status_code == 200
    r = as_user(w["pm"]).patch(f"/api/v2/files/{in_file.id}/rename", json={"new_name": "in2"})
    assert r.status_code == 409 and "Manuscript Analysis" in r.text
