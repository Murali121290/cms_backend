"""Part C: the Art folder is the only home for InDesign art.

- Engines no longer copy art into InDesign/artfile or InDesign/Links (server call mocked).
- The zip sent to the InDesign server still carries artfile/<art> from the Art folder,
  including project-level "Book 00 - Art/Art".
- pack_chapter_art / readers use the Art folder, with old adjacent folders as fallback.
- "Download with links" = INDD + Links/ from Art.
- dedupe_indesign_art: dry-run reports only; --apply deletes only identical copies.
"""
from __future__ import annotations

import io
import logging
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import models
from app.services import file_service

log = logging.getLogger("test")


# ── helpers ──────────────────────────────────────────────────────────────────

def _project_dir(root: Path, project) -> Path:
    return root / (project.client_name or "unknown") / project.code


def _write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _out_zip(*names: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n in names:
            zf.writestr(n, b"generated")
    return buf.getvalue()


class _FakeServer:
    """Captures the zip the engine sends; answers with a zip holding an INDD + PDF."""

    def __init__(self, response_names=("out.indd", "out.pdf")):
        self.sent_names: list[str] = []
        self.response = SimpleNamespace(status_code=200, content=_out_zip(*response_names), text="")

    def post(self, url, params=None, files=None, timeout=None):
        payload = files["file"][1]
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            self.sent_names = zf.namelist()
        return self.response


def _patch_engine(monkeypatch, module, server: _FakeServer):
    lock = SimpleNamespace(acquire=lambda blocking=False: True, release=lambda: None)
    monkeypatch.setattr(module.redis, "from_url", lambda url: SimpleNamespace(lock=lambda *a, **k: lock))
    monkeypatch.setattr(module.requests, "post", server.post)
    monkeypatch.setattr(
        module, "get_settings",
        lambda: SimpleNamespace(INDESIGN_SERVER_URL="http://indesign.local", REDIS_URL="redis://x"),
    )


@pytest.fixture()
def book_art(temp_upload_root, project_record):
    """Project-level art: {project}/Book 00 - Art/Art/fig1.tif (no chapter Art folder)."""
    pdir = _project_dir(temp_upload_root, project_record)
    _write(pdir / "Book 00 - Art" / "Art" / "fig1.tif", b"FIG1")
    return pdir


@pytest.fixture()
def template_record(db_session, temp_upload_root, project_record):
    pdir = _project_dir(temp_upload_root, project_record)
    tpl = _write(pdir / "Design" / "template" / "InDesign" / "book.indt", b"TPL")
    rec = models.File(
        project_id=project_record.id, filename="book.indt", category="Design",
        file_type="application/octet-stream", path=str(tpl), version=1,
    )
    db_session.add(rec)
    db_session.commit()
    db_session.refresh(rec)
    return rec


def _source_record(db_session, temp_upload_root, project_record, chapter_record, name, category):
    pdir = _project_dir(temp_upload_root, project_record)
    src = _write(pdir / chapter_record.number / category / name, b"SRC")
    rec = models.File(
        project_id=project_record.id, chapter_id=chapter_record.id, filename=name,
        category=category, file_type="application/octet-stream", path=str(src), version=1,
    )
    db_session.add(rec)
    db_session.commit()
    db_session.refresh(rec)
    return rec, src


# ── pack_chapter_art ─────────────────────────────────────────────────────────

def test_pack_chapter_art_finds_project_level_book_art(tmp_path, book_art, project_record):
    chapter_dir = book_art / "01"
    chapter_dir.mkdir(parents=True, exist_ok=True)
    _write(book_art / "Design" / "Common Art" / "logo.eps", b"LOGO")
    zpath = tmp_path / "a.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        n = file_service.pack_chapter_art(zf, str(book_art), str(chapter_dir), "01", prefix="artfile")
    names = zipfile.ZipFile(zpath).namelist()
    assert n == 2
    assert "artfile/fig1.tif" in names
    assert "artfile/logo.eps" in names


def test_pack_chapter_art_uses_legacy_folder_only_without_art(tmp_path):
    project_dir = tmp_path / "C" / "P"
    chapter_dir = project_dir / "01"
    legacy = _write(chapter_dir / "InDesign" / "Links" / "old.tif", b"OLD").parent
    zpath = tmp_path / "b.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        file_service.pack_chapter_art(
            zf, str(project_dir), str(chapter_dir), "01",
            prefix="artfile", fallback_dirs=[str(legacy)],
        )
    assert zipfile.ZipFile(zpath).namelist() == ["artfile/old.tif"]

    # Once a real Art folder exists, the legacy copy is ignored.
    _write(chapter_dir / "Art" / "new.tif", b"NEW")
    zpath2 = tmp_path / "c.zip"
    with zipfile.ZipFile(zpath2, "w") as zf:
        file_service.pack_chapter_art(
            zf, str(project_dir), str(chapter_dir), "01",
            prefix="artfile", fallback_dirs=[str(legacy)],
        )
    assert zipfile.ZipFile(zpath2).namelist() == ["artfile/new.tif"]


# ── engines: no artfile/Links copies, zip still has artfile/ ─────────────────

def test_word_to_indesign_does_not_copy_art(monkeypatch, db_session, temp_upload_root, project_record,
                                            chapter_record, book_art, template_record):
    from app.processing import word_to_indesign_engine as mod

    server = _FakeServer()
    _patch_engine(monkeypatch, mod, server)
    rec, src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.docx", "Manuscript")

    mod.WordToInDesignEngine().process_document(
        db_session, str(src), rec, template_file_id=template_record.id,
        user_id=None, upload_dir=str(temp_upload_root), logger=log,
    )

    assert "artfile/fig1.tif" in server.sent_names
    indesign_dir = book_art / "01" / "InDesign"
    assert sorted(os.listdir(indesign_dir)) == ["ch01.indd"]
    assert not (book_art / "01" / "Art").exists()  # no copy into chapter/Art


def test_xml_to_indesign_does_not_copy_art(monkeypatch, db_session, temp_upload_root, project_record,
                                           chapter_record, book_art, template_record):
    from app.processing import xml_to_indesign_engine as mod

    server = _FakeServer()
    _patch_engine(monkeypatch, mod, server)
    rec, src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.xml", "XML")

    mod.XMLToInDesignEngine().process_document(
        db_session, str(src), rec, template_file_id=template_record.id,
        user_id=None, upload_dir=str(temp_upload_root), logger=log,
    )

    assert "artfile/fig1.tif" in server.sent_names
    indesign_dir = book_art / "01" / "InDesign"
    assert sorted(os.listdir(indesign_dir)) == ["ch01.indd"]


def test_xml_to_indesign_raw_fallback_does_not_copy_art(monkeypatch, db_session, temp_upload_root,
                                                        project_record, chapter_record, book_art,
                                                        template_record):
    from app.processing import xml_to_indesign_engine as mod

    server = _FakeServer()
    server.response = SimpleNamespace(status_code=200, content=b"RAW-INDD", text="")
    _patch_engine(monkeypatch, mod, server)
    rec, src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.xml", "XML")

    mod.XMLToInDesignEngine().process_document(
        db_session, str(src), rec, template_file_id=template_record.id,
        user_id=None, upload_dir=str(temp_upload_root), logger=log,
    )
    assert sorted(os.listdir(book_art / "01" / "InDesign")) == ["ch01.indd"]


def test_indesign_to_xml_packs_art_folder(monkeypatch, db_session, temp_upload_root, project_record,
                                          chapter_record, book_art):
    from app.processing import indesign_to_xml_engine as mod

    server = _FakeServer(response_names=("ch01.xml",))
    _patch_engine(monkeypatch, mod, server)
    rec, src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.indd", "InDesign")
    try:
        mod.InDesignToXMLEngine().process_document(
            db_session, str(src), rec, user_id=None, upload_dir=str(temp_upload_root), logger=log,
        )
    except Exception:
        pass  # only the zip sent to the server matters here
    assert "ch01.indd" in server.sent_names
    assert "artfile/fig1.tif" in server.sent_names
    assert not any(n.startswith("Links/") for n in server.sent_names)


def test_indesign_to_xml_old_chapter_with_only_links(monkeypatch, db_session, temp_upload_root,
                                                     project_record, chapter_record):
    from app.processing import indesign_to_xml_engine as mod

    server = _FakeServer(response_names=("ch01.xml",))
    _patch_engine(monkeypatch, mod, server)
    rec, src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.indd", "InDesign")
    _write(src.parent / "Links" / "legacy.tif", b"L")
    try:
        mod.InDesignToXMLEngine().process_document(
            db_session, str(src), rec, user_id=None, upload_dir=str(temp_upload_root), logger=log,
        )
    except Exception:
        pass
    assert "artfile/legacy.tif" in server.sent_names


# ── "Download with links" ────────────────────────────────────────────────────

def test_download_with_links_package(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                     project_record, chapter_record, book_art):
    rec, _src = _source_record(db_session, temp_upload_root, project_record, chapter_record, "My Chapter 01.indd", "InDesign")
    client = auth_cookie_client(admin_user)

    res = client.get(f"/api/v2/files/{rec.id}/download", params={"package": 1})
    assert res.status_code == 200, res.text
    assert "application/zip" in res.headers["content-type"]
    cd = res.headers["content-disposition"]
    assert cd.startswith("attachment;")
    assert 'filename="My Chapter 01_package.zip"' in cd
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = zf.namelist()
    assert "My Chapter 01.indd" in names
    assert "Links/fig1.tif" in names
    # Nothing was written next to the INDD.
    assert sorted(os.listdir(book_art / "01" / "InDesign")) == ["My Chapter 01.indd"]

    # Without ?package=1 the plain file is served.
    plain = client.get(f"/api/v2/files/{rec.id}/download")
    assert plain.status_code == 200
    assert plain.content == b"SRC"


# ── bulk zips: Links/ beside each chapter's .indd ────────────────────────────

def _zip_names(res) -> list[str]:
    assert res.status_code == 200, res.text
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        return zf.namelist()


def test_project_bulk_zip_adds_links_beside_indd(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                                 project_record, chapter_record, book_art):
    project_record.project_code = project_record.code
    db_session.commit()
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.indd", "InDesign")
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.docx", "Manuscript")
    client = auth_cookie_client(admin_user)

    names = _zip_names(client.post(
        f"/api/v2/projects/{project_record.id}/bulk-download",
        json={"chapter_ids": [chapter_record.id], "categories": ["InDesign", "Manuscript"]},
    ))
    assert "01/InDesign/ch01.indd" in names
    assert "01/InDesign/Links/fig1.tif" in names
    assert "01/Manuscript/ch01.docx" in names
    assert len(names) == len(set(names))
    assert not any(n.startswith("01/Manuscript/Links") for n in names)
    # Nothing written to disk next to the INDD.
    assert sorted(os.listdir(book_art / "01" / "InDesign")) == ["ch01.indd"]

    # InDesign not requested -> no Links.
    names = _zip_names(client.post(
        f"/api/v2/projects/{project_record.id}/bulk-download",
        json={"chapter_ids": [chapter_record.id], "categories": ["Manuscript"]},
    ))
    assert names == ["01/Manuscript/ch01.docx"]


def test_project_bulk_zip_no_links_without_indd(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                                project_record, chapter_record, book_art):
    project_record.project_code = project_record.code
    db_session.commit()
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.idml", "InDesign")
    client = auth_cookie_client(admin_user)

    names = _zip_names(client.post(
        f"/api/v2/projects/{project_record.id}/bulk-download",
        json={"chapter_ids": [chapter_record.id], "categories": ["InDesign"]},
    ))
    assert names == ["01/InDesign/ch01.idml"]


def test_chapter_bulk_zip_adds_links_beside_indd(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                                 project_record, chapter_record, book_art):
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.indd", "InDesign")
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.docx", "Manuscript")
    client = auth_cookie_client(admin_user)
    url = f"/api/v2/uploads/{project_record.id}/chapter/{chapter_record.number}/bulk-download"

    names = _zip_names(client.post(url, json={"files": [
        {"subfolder": "InDesign", "file_name": "ch01.indd"},
        {"subfolder": "Manuscript", "file_name": "ch01.docx"},
    ]}))
    assert sorted(names) == ["InDesign/Links/fig1.tif", "InDesign/ch01.indd", "Manuscript/ch01.docx"]

    # No .indd requested -> no Links.
    names = _zip_names(client.post(url, json={"files": [{"subfolder": "Manuscript", "file_name": "ch01.docx"}]}))
    assert names == ["Manuscript/ch01.docx"]


def test_legacy_chapter_zip_adds_links_beside_indd(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                                   project_record, chapter_record, book_art):
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.indd", "InDesign")
    # An old on-disk Links copy is zipped as before and not duplicated.
    _write(book_art / "01" / "InDesign" / "Links" / "fig1.tif", b"OLD")
    _write(book_art / "Book 00 - Art" / "Art" / "fig2.tif", b"FIG2")
    client = auth_cookie_client(admin_user)

    names = _zip_names(client.get(f"/projects/{project_record.id}/chapter/{chapter_record.id}/download"))
    assert "InDesign/ch01.indd" in names
    assert "InDesign/Links/fig2.tif" in names  # from the Art folder, built on the fly
    assert not (book_art / "01" / "InDesign" / "Links" / "fig2.tif").exists()
    assert names.count("InDesign/Links/fig1.tif") == 1
    assert len(names) == len(set(names))


def test_legacy_chapter_zip_no_links_without_indd(auth_cookie_client, admin_user, db_session, temp_upload_root,
                                                  project_record, chapter_record, book_art):
    _source_record(db_session, temp_upload_root, project_record, chapter_record, "ch01.docx", "Manuscript")
    client = auth_cookie_client(admin_user)

    names = _zip_names(client.get(f"/projects/{project_record.id}/chapter/{chapter_record.id}/download"))
    assert names == ["Manuscript/ch01.docx"]


# ── dedupe script ────────────────────────────────────────────────────────────

def _dedupe_tree(root: Path):
    pdir = root / "Client" / "P1"
    _write(pdir / "Book 00 - Art" / "Art" / "fig1.tif", b"FIG1")
    _write(pdir / "Book 00 - Art" / "Art" / "fig2.tif", b"FIG2")
    ch = pdir / "01"
    _write(ch / "InDesign" / "ch01.indd", b"INDD")
    _write(ch / "InDesign" / "artfile" / "fig1.tif", b"FIG1")       # identical -> delete
    _write(ch / "InDesign" / "Links" / "fig1.tif", b"FIG1")         # identical -> delete
    _write(ch / "InDesign" / "Links" / "fig2.tif", b"CHANGED")      # differs  -> keep
    _write(ch / "InDesign" / "Links" / "extra.tif", b"EXTRA")       # not in Art -> keep
    _write(ch / "Art" / "fig1.tif", b"FIG1")                        # copied chapter/Art -> delete
    _write(ch / "Art" / "fig2.tif", b"FIG2")
    return pdir, ch


def test_dedupe_dry_run_reports_only(tmp_path):
    from app.scripts import dedupe_indesign_art as dd

    _pdir, ch = _dedupe_tree(tmp_path)
    lines: list[str] = []
    totals = dd.run(str(tmp_path), apply=False, out=lines.append)
    assert totals["files"] == 4  # artfile/fig1, Links/fig1, Art/fig1, Art/fig2
    assert totals["kept"] == 2
    assert totals["deleted"] == 0
    assert (ch / "InDesign" / "artfile" / "fig1.tif").exists()
    assert (ch / "Art" / "fig1.tif").exists()
    assert any("DRY-RUN" in line for line in lines)


def test_dedupe_apply_removes_only_identical_copies(tmp_path):
    from app.scripts import dedupe_indesign_art as dd

    pdir, ch = _dedupe_tree(tmp_path)
    totals = dd.run(str(tmp_path), apply=True, out=lambda _l: None)
    assert totals["deleted"] == 4
    assert not (ch / "InDesign" / "artfile").exists()          # emptied folder removed
    assert not (ch / "InDesign" / "Links" / "fig1.tif").exists()
    assert (ch / "InDesign" / "Links" / "fig2.tif").read_bytes() == b"CHANGED"
    assert (ch / "InDesign" / "Links" / "extra.tif").exists()
    assert not (ch / "Art").exists()                            # copied chapter/Art removed
    assert (ch / "InDesign" / "ch01.indd").exists()
    # The real Art folder is untouched.
    assert sorted(os.listdir(pdir / "Book 00 - Art" / "Art")) == ["fig1.tif", "fig2.tif"]


def test_dedupe_keeps_registered_and_partial_chapter_art(tmp_path):
    from app.scripts import dedupe_indesign_art as dd

    _pdir, ch = _dedupe_tree(tmp_path)
    _write(ch / "Art" / "own.tif", b"OWN")  # chapter/Art has its own art -> keep it whole
    registered = [str(ch / "InDesign" / "artfile" / "fig1.tif")]
    totals = dd.run(str(tmp_path), apply=True, registered=registered, out=lambda _l: None)
    assert totals["deleted"] == 1  # only Links/fig1.tif
    assert (ch / "InDesign" / "artfile" / "fig1.tif").exists()
    assert sorted(os.listdir(ch / "Art")) == ["fig1.tif", "fig2.tif", "own.tif"]
