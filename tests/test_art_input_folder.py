"""Art track Input folder (category "Art Input"): the art as received from MA / the PM.

PM, Manager or Admin may change it; the art team only views it and uses "Copy to Art" (Input keeps the originals).
"""
from app import models
from app.services import art_input, file_service
from app.domains.post_prod.figure_pdf.service import art_source_categories

from tests.test_chapter_hold import hold_world, no_peoplehub  # noqa: F401  (fixtures)
from tests.test_workspace_custody import as_user, mails, world  # noqa: F401  (fixtures)


def _art_chapter(db):
    from app.domains.workflow.models import ChapterInfo
    return db.query(ChapterInfo).filter_by(project="P1", chapters="Ch 01 - Art").one()


def _upload(client, pid, cid, name, category, body=b"img"):
    return client.post(f"/api/v2/projects/{pid}/chapters/{cid}/files/upload", data={"category": category},
                       files={"files": (name, body, "application/octet-stream")})


def _files(db, cid, category):
    db.expire_all()
    return db.query(models.File).filter_by(chapter_id=cid, category=category).order_by(models.File.filename).all()


def test_category_is_normalized():
    for raw in ("Art Input", "art input", "art_input", "ArtInput"):
        assert file_service.normalize_category(raw) == "Art Input"
    assert file_service.normalize_category("Input") != "Art Input"     # Inputs chapter keeps "Input"
    assert art_input.is_input("art input") and not art_input.is_input("Art")


def test_only_pm_manager_admin_change_input_and_copy_keeps_originals(hold_world, as_user, tmp_path, monkeypatch):
    w, db = hold_world, hold_world["db"]
    monkeypatch.setattr(art_input, "UPLOAD_DIR", str(tmp_path))
    pid, cid = w["proj"].id, _art_chapter(db).id
    pm, emp = as_user(w["pm"]), as_user(w["emp"])

    assert _upload(emp, pid, cid, "fig1.eps", "Art Input").status_code == 403
    r = _upload(pm, pid, cid, "fig1.eps", "Art Input")
    assert r.status_code == 200, r.text
    assert _upload(pm, pid, cid, "fig2.eps", "Art Input").status_code == 200
    inputs = _files(db, cid, "Art Input")
    assert [f.filename for f in inputs] == ["fig1.eps", "fig2.eps"]

    # The art team can't rename or delete an Input file.
    f1 = inputs[0]
    assert emp.patch(f"/api/v2/files/{f1.id}/rename", json={"new_name": "x"}).status_code == 403

    # Copy one selected file, then all: duplicates are skipped, Input keeps the originals.
    url = f"/api/v2/projects/{pid}/chapters/{cid}/art-input/copy-to-art"
    r = pm.post(url, json={"file_ids": [f1.id]})
    assert r.status_code == 200, r.text
    assert r.json()["copied"] == ["fig1.eps"]
    r = pm.post(url, json={"file_ids": None})
    assert r.json()["copied"] == ["fig2.eps"]
    assert r.json()["skipped"] == [{"filename": "fig1.eps", "reason": "already in Art"}]
    art = _files(db, cid, "Art")
    assert [f.filename for f in art] == ["fig1.eps", "fig2.eps"]
    assert all(f.version == 1 and f.is_original for f in art)
    assert [f.filename for f in _files(db, cid, "Art Input")] == ["fig1.eps", "fig2.eps"]
    with open(art[0].path, "rb") as fh:
        assert fh.read() == b"img"

    # Figure tools read Art when it has originals, otherwise fall back to Input.
    assert art_source_categories(art) == {"art"}
    assert art_source_categories(_files(db, cid, "Art Input")) == {"art", "art input"}


def test_admin_can_change_input(hold_world, as_user):
    w, db = hold_world, hold_world["db"]
    pid, cid = w["proj"].id, _art_chapter(db).id
    assert _upload(as_user(w["admin"]), pid, cid, "a.tif", "Art Input").status_code == 200
    assert art_input.can_write(db, w["admin"], w["proj"]) and art_input.can_write(db, w["pm"], w["proj"])
    assert not art_input.can_write(db, w["emp"], w["proj"])


def test_ma_create_chapters_puts_art_into_input(client, db_session, monkeypatch):
    """MA "Prepare & create chapters": files typed Art land in the art chapter's Input folder as originals."""
    from app.domains.workflow.models import ChapterInfo
    from app.domains.projects.models import Project
    from tests.test_ma_first import _login_as, _setup_world
    from tests.test_ma_inputs_preview import _bootstrap, _row

    users, lww_client = _setup_world(db_session)
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)
    _login_as(client, users["pm_u"])
    proj_id = _bootstrap(client, lww_client)
    _login_as(client, users["ashok"])
    base = f"/api/v2/projects/{proj_id}/inputs"
    assert client.post(f"{base}/step", json={"step": "prepare"}).status_code == 200

    rows = []
    for r in client.get(base).json()["files"]:
        if r["filename"] == "KEYWORDS.docx":
            rows.append(_row(r, type="Art", part="CH", nn="01", fig="1.1"))
        else:
            rows.append(_row(r, part="Complete Book" if "Manuscript" in r["filename"] else "BCC", nn=""))
    res = client.post(f"{base}/create-chapters", json={"rows": rows})
    assert res.status_code == 200, res.text

    code = db_session.get(Project, proj_id).project_code
    art_ch = db_session.query(ChapterInfo).filter(ChapterInfo.project == code,
                                                  ChapterInfo.chapters.like("%Art%")).one()
    files = db_session.query(models.File).filter(models.File.chapter_id == art_ch.id).all()
    assert files and {f.category for f in files} == {"Art Input"}
    assert all(f.is_original for f in files)
