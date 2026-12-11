"""Sub-folders inside chapter category folders (chapter_folders + files.folder_id)."""
import io
import zipfile

import pytest

from app import models


@pytest.fixture()
def admin(auth_cookie_client, admin_user):
    return auth_cookie_client(admin_user)


@pytest.fixture()
def base(project_record, chapter_record):
    return f"/api/v2/projects/{project_record.id}/chapters/{chapter_record.id}"


def _mk(client, base, name, category="Manuscript", parent_id=None):
    body = {"category": category, "name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    return client.post(f"{base}/folders", json=body)


def _folders(client, base):
    r = client.get(f"{base}/folders")
    assert r.status_code == 200, r.text
    return {f["id"]: f for f in r.json()["folders"]}


def test_create_nested_folders_and_list_counts(admin, base, file_record_factory, db_session):
    figs = _mk(admin, base, "  Figures ")
    assert figs.status_code == 201, figs.text
    figs = figs.json()
    assert figs["name"] == "Figures" and figs["category"] == "Manuscript" and figs["parent_id"] is None
    ch1 = _mk(admin, base, "Chapter 1", parent_id=figs["id"]).json()
    deep = _mk(admin, base, "Deep", parent_id=ch1["id"])
    assert deep.status_code == 201

    rec, _ = file_record_factory(filename="a.docx")
    rec.folder_id = figs["id"]
    db_session.commit()

    listed = _folders(admin, base)
    assert len(listed) == 3
    assert listed[figs["id"]]["file_count"] == 1
    assert listed[figs["id"]]["folder_count"] == 1
    assert listed[ch1["id"]]["folder_count"] == 1

    # the file list carries folder_id
    files = admin.get(f"{base}/files").json()["files"]
    assert next(f for f in files if f["id"] == rec.id)["folder_id"] == figs["id"]


def test_final_delivery_category_is_normalized(admin, base):
    r = _mk(admin, base, "Print", category="Final Delivery")
    assert r.status_code == 201
    assert r.json()["category"] == "Misc"


def test_duplicate_sibling_name_conflict_case_insensitive(admin, base):
    assert _mk(admin, base, "Figures").status_code == 201
    r = _mk(admin, base, "figures")
    assert r.status_code == 409
    assert r.json()["detail"]["message"] == "A folder with this name already exists here."
    # same name in another category or under another parent is fine
    assert _mk(admin, base, "Figures", category="XML").status_code == 201


@pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", "x:y", "q?", "..", ".", "x" * 121, 'a"b', "a|b", "a<b"])
def test_invalid_names_rejected(admin, base, bad):
    r = _mk(admin, base, bad)
    assert r.status_code == 422, (bad, r.text)


def test_parent_must_be_same_category(admin, base):
    parent = _mk(admin, base, "Figures").json()
    r = _mk(admin, base, "Sub", category="XML", parent_id=parent["id"])
    assert r.status_code == 422


def test_rename_and_move_folder_with_cycle_check(admin, base):
    a = _mk(admin, base, "A").json()
    b = _mk(admin, base, "B").json()
    c = _mk(admin, base, "C", parent_id=a["id"]).json()

    r = admin.patch(f"{base}/folders/{a['id']}", json={"name": "Art refs"})
    assert r.status_code == 200 and r.json()["name"] == "Art refs"

    # rename to sibling's name → 409
    assert admin.patch(f"{base}/folders/{a['id']}", json={"name": "b"}).status_code == 409

    # move B under A
    r = admin.patch(f"{base}/folders/{b['id']}", json={"parent_id": a["id"]})
    assert r.status_code == 200 and r.json()["parent_id"] == a["id"]

    # cycles: into itself / into a descendant
    assert admin.patch(f"{base}/folders/{a['id']}", json={"parent_id": a["id"]}).status_code == 422
    assert admin.patch(f"{base}/folders/{a['id']}", json={"parent_id": c["id"]}).status_code == 422

    # back to the top level
    r = admin.patch(f"{base}/folders/{b['id']}", json={"parent_id": None})
    assert r.status_code == 200 and r.json()["parent_id"] is None

    # cross-category move refused
    x = _mk(admin, base, "X", category="XML").json()
    assert admin.patch(f"{base}/folders/{b['id']}", json={"parent_id": x["id"]}).status_code == 422


def test_delete_non_empty_conflict_then_empty_ok(admin, base, file_record_factory, db_session):
    figs = _mk(admin, base, "Figures").json()
    _mk(admin, base, "Sub", parent_id=figs["id"])
    rec, _ = file_record_factory(filename="a.docx")
    rec.folder_id = figs["id"]
    db_session.commit()

    r = admin.delete(f"{base}/folders/{figs['id']}")
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "FOLDER_NOT_EMPTY"
    assert detail["file_count"] == 1 and detail["folder_count"] == 1
    assert detail["message"] == "Can't delete 'Figures' — it has 1 file and 1 folder. Move or delete them first."

    # empty it
    assert admin.post(f"{base}/files/move", json={"file_ids": [rec.id], "folder_id": None}).status_code == 200
    sub_id = next(f["id"] for f in _folders(admin, base).values() if f["name"] == "Sub")
    assert admin.delete(f"{base}/folders/{sub_id}").status_code == 204
    assert admin.delete(f"{base}/folders/{figs['id']}").status_code == 204
    assert _folders(admin, base) == {}


def test_upload_into_folder_and_replacement_moves(admin, base, db_session, chapter_record):
    figs = _mk(admin, base, "Figures").json()
    r = admin.post(f"{base}/files/upload", data={"category": "Manuscript", "folder_id": str(figs["id"])},
                   files={"files": ("in_folder.docx", b"x", "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["uploaded"][0]["file"]["folder_id"] == figs["id"]

    # same name at top level first, then replace into the folder → moved into the folder
    r = admin.post(f"{base}/files/upload", data={"category": "Manuscript"},
                   files={"files": ("top.docx", b"1", "application/octet-stream")})
    assert r.json()["uploaded"][0]["file"]["folder_id"] is None
    r = admin.post(f"{base}/files/upload", data={"category": "Manuscript", "folder_id": str(figs["id"])},
                   files={"files": ("top.docx", b"2", "application/octet-stream")})
    up = r.json()["uploaded"][0]
    assert up["operation"] == "replaced" and up["file"]["folder_id"] == figs["id"]


def test_upload_folder_wrong_category_or_unknown(admin, base):
    xml = _mk(admin, base, "XmlOnly", category="XML").json()
    r = admin.post(f"{base}/files/upload", data={"category": "Manuscript", "folder_id": str(xml["id"])},
                   files={"files": ("a.docx", b"x", "application/octet-stream")})
    assert r.status_code == 422
    r = admin.post(f"{base}/files/upload", data={"category": "Manuscript", "folder_id": "999999"},
                   files={"files": ("a.docx", b"x", "application/octet-stream")})
    assert r.status_code == 404


def test_move_files_rules(admin, base, file_record_factory, chapter_factory, project_record, user_factory, db_session):
    figs = _mk(admin, base, "Figures").json()
    ms, _ = file_record_factory(filename="ms.docx")
    xml, _ = file_record_factory(filename="x.xml", category="XML")
    other_ch = chapter_factory(number="02", title="Chapter 02")
    foreign, _ = file_record_factory(filename="other.docx", chapter=other_ch)

    r = admin.post(f"{base}/files/move", json={"file_ids": [ms.id], "folder_id": figs["id"]})
    assert r.status_code == 200 and r.json()["moved"] == 1
    db_session.refresh(ms)
    assert ms.folder_id == figs["id"]
    assert ms.category == "Manuscript"  # category untouched

    # wrong category
    r = admin.post(f"{base}/files/move", json={"file_ids": [xml.id], "folder_id": figs["id"]})
    assert r.status_code == 422
    # file from another chapter
    r = admin.post(f"{base}/files/move", json={"file_ids": [foreign.id], "folder_id": figs["id"]})
    assert r.status_code == 404

    # checked out by someone else → refused per file, the rest still moves
    other = user_factory("someone_else")
    locked, _ = file_record_factory(filename="locked.docx", checked_out_by=other)
    locked.lock_kind = "download"
    free, _ = file_record_factory(filename="free.docx")
    db_session.commit()
    r = admin.post(f"{base}/files/move", json={"file_ids": [locked.id, free.id], "folder_id": figs["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["moved"] == 1 and body["refused"] == 1
    refused = next(x for x in body["results"] if x["status"] == "refused")
    assert refused["file_id"] == locked.id and refused["code"] == "LOCKED_BY_OTHER"
    db_session.refresh(locked)
    db_session.refresh(free)
    assert locked.folder_id is None and free.folder_id == figs["id"]


def test_read_only_user_gets_403_on_every_write(auth_cookie_client, admin, base, viewer_user, admin_user,
                                                chapter_record, file_record_factory, db_session):
    figs = _mk(admin, base, "Figures").json()
    rec, _ = file_record_factory(filename="ro.docx")
    # The chapter is with someone else → the viewer may look but not change its files.
    chapter_record.current_assignee_name = admin_user.username
    db_session.commit()

    ro = auth_cookie_client(viewer_user)
    # can still see folders
    listed = ro.get(f"{base}/folders")
    assert listed.status_code == 200
    assert listed.json()["can_write"] is False
    assert len(listed.json()["folders"]) == 1

    calls = [
        ro.post(f"{base}/folders", json={"category": "Manuscript", "name": "New"}),
        ro.patch(f"{base}/folders/{figs['id']}", json={"name": "Renamed"}),
        ro.delete(f"{base}/folders/{figs['id']}"),
        ro.post(f"{base}/files/move", json={"file_ids": [rec.id], "folder_id": figs["id"]}),
        ro.delete(f"/api/v2/files/{rec.id}"),
    ]
    for r in calls:
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "CHAPTER_READ_ONLY"
    assert db_session.get(models.File, rec.id) is not None


def test_project_bulk_download_keeps_folder_paths(admin, base, project_record, chapter_record, file_record_factory,
                                                 db_session):
    project_record.project_code = project_record.code
    db_session.commit()
    figs = _mk(admin, base, "Figures").json()
    ch1 = _mk(admin, base, "Chapter 1", parent_id=figs["id"]).json()
    nested, _ = file_record_factory(filename="nested.docx")
    top, _ = file_record_factory(filename="top.docx")
    nested.folder_id = ch1["id"]
    db_session.commit()

    r = admin.post(f"/api/v2/projects/{project_record.id}/bulk-download",
                   json={"chapter_ids": [chapter_record.id], "categories": ["Manuscript"]})
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "01/Manuscript/Figures/Chapter 1/nested.docx" in names
    assert "01/Manuscript/top.docx" in names


def test_chapter_bulk_download_keeps_folder_paths(admin, base, project_record, chapter_record, file_record_factory,
                                                 db_session):
    figs = _mk(admin, base, "Figures").json()
    nested, _ = file_record_factory(filename="nested.docx")
    nested.folder_id = figs["id"]
    db_session.commit()

    r = admin.post(f"/api/v2/uploads/{project_record.id}/chapter/{chapter_record.number}/bulk-download",
                   json={"files": [{"subfolder": "Manuscript", "file_name": "nested.docx"}]})
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == ["Manuscript/Figures/nested.docx"]


# ── Art track and Design (both are chapter_details rows opened on the chapter page) ──

def test_art_track_folders_upload_and_move(admin, project_record, chapter_factory, file_record_factory, db_session,
                                           temp_upload_root):
    art_ch = chapter_factory(number="Art 01", title="Art 01")
    base = f"/api/v2/projects/{project_record.id}/chapters/{art_ch.id}"
    figs = _mk(admin, base, "Figures", category="Art")
    assert figs.status_code == 201, figs.text
    figs = figs.json()
    assert figs["category"] == "Art"

    r = admin.post(f"{base}/files/upload", data={"category": "Art", "folder_id": str(figs["id"])},
                   files={"files": ("fig1.png", b"png", "image/png")})
    assert r.status_code == 200, r.text
    up = r.json()["uploaded"][0]["file"]
    assert up["folder_id"] == figs["id"] and up["category"] == "Art"
    # folders are virtual: the file is stored in the normal Art folder on disk
    rec = db_session.get(models.File, up["id"])
    assert rec.path.replace("\\", "/").endswith(f"/{art_ch.number}/Art/fig1.png")

    other, _ = file_record_factory(chapter=art_ch, filename="fig2.eps", category="Art")
    r = admin.post(f"{base}/files/move", json={"file_ids": [other.id], "folder_id": figs["id"]})
    assert r.status_code == 200 and r.json()["moved"] == 1
    assert _folders(admin, base)[figs["id"]]["file_count"] == 2


def test_design_template_folders(admin, project_record, chapter_factory, file_record_factory, db_session):
    design = chapter_factory(number="Design", title="Design")
    base = f"/api/v2/projects/{project_record.id}/chapters/{design.id}"
    common = _mk(admin, base, "Logos", category="template/Common Art")
    assert common.status_code == 201, common.text
    common = common.json()
    assert common["category"] == "template/Common Art"
    # duplicate check ignores case of the category too
    assert _mk(admin, base, "logos", category="Template/Common Art").status_code == 409
    assert _mk(admin, base, "Presets", category="Print Preset").status_code == 201

    r = admin.post(f"{base}/files/upload", data={"category": "template/Common Art", "folder_id": str(common["id"])},
                   files={"files": ("logo.ai", b"ai", "application/octet-stream")})
    assert r.status_code == 200, r.text
    up = r.json()["uploaded"][0]["file"]
    assert up["folder_id"] == common["id"]
    assert up["category"] == "template/Common Art"  # category untouched → common-art lookups unaffected

    # a Design InDesign file can't go into a Common Art folder
    indd, _ = file_record_factory(chapter=design, filename="book.indt", category="InDesign")
    r = admin.post(f"{base}/files/move", json={"file_ids": [indd.id], "folder_id": common["id"]})
    assert r.status_code == 422
    # a file stored with different case still matches its category
    cased, _ = file_record_factory(chapter=design, filename="old_logo.eps", category="Template/Common Art")
    r = admin.post(f"{base}/files/move", json={"file_ids": [cased.id], "folder_id": common["id"]})
    assert r.status_code == 200 and r.json()["moved"] == 1
