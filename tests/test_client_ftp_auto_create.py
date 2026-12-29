from datetime import datetime
import ftplib
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from app.domains.clients import ftp_service, tasks
from app.domains.clients.ftp_service import (
    FtpFolderNotFoundError,
    _find_po_file,
    _zip_directory,
    build_project_code,
    slugify_folder_name,
)


def test_slugify_and_project_code():
    assert slugify_folder_name("De Bruin") == "de_bruin"
    assert build_project_code("De Bruin", datetime(2026, 12, 28)) == "de_bruin_28122026"


def test_zip_directory_and_find_po(tmp_path: Path):
    src = tmp_path / "De Bruin"
    src.mkdir()
    po = src / "de Bruin_Transmittal Form.xlsx"
    po.write_bytes(b"dummy-xlsx")
    ms = src / "chapter1.docx"
    ms.write_bytes(b"dummy-docx")

    found_po = _find_po_file([ms, po])
    assert found_po == po

    out_zip = tmp_path / "de_bruin_28122026.zip"
    _zip_directory(src, out_zip)
    assert out_zip.exists()

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
        assert "de Bruin_Transmittal Form.xlsx" in names
        assert "chapter1.docx" in names


def _patch_ftp(monkeypatch, reply: str):
    class FakeFtp:
        def cwd(self, path):
            raise ftplib.error_perm(reply)

        def quit(self):
            pass

    monkeypatch.setattr(
        ftp_service, "load_ftp_configs", lambda: [{"client_code": "ABC001", "remote_folder": "/Missing"}]
    )
    monkeypatch.setattr(ftp_service, "_resolve_client", lambda db, cfg: SimpleNamespace(id=1))
    monkeypatch.setattr(ftp_service, "_load_processed_state", lambda: {})
    monkeypatch.setattr(ftp_service, "_connect_ftp", lambda cfg: FakeFtp())


def test_missing_remote_folder_raises_clear_error(monkeypatch):
    _patch_ftp(monkeypatch, "550 directory not found.")
    with pytest.raises(FtpFolderNotFoundError) as err:
        ftp_service.fetch_client_ftp_folders(None, client_code="ABC001")
    assert "ABC001" in str(err.value)
    assert "/Missing" in str(err.value)


def test_other_ftp_errors_are_not_converted(monkeypatch):
    _patch_ftp(monkeypatch, "530 Not logged in.")
    with pytest.raises(ftplib.error_perm):
        ftp_service.fetch_client_ftp_folders(None, client_code="ABC001")


def test_poll_logs_missing_folder_without_traceback_and_continues(monkeypatch):
    def fake_fetch(db, client_id=None, client_code=None):
        if client_code == "BAD":
            raise FtpFolderNotFoundError("folder missing")
        return {"client_code": client_code, "created": []}

    logged = []
    monkeypatch.setattr(tasks, "SessionLocal", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(tasks, "load_ftp_configs", lambda: [{"client_code": "BAD"}, {"client_code": "GOOD"}])
    monkeypatch.setattr(tasks, "fetch_client_ftp_folders", fake_fetch)
    monkeypatch.setattr(
        tasks,
        "logger",
        SimpleNamespace(
            error=lambda *a: logged.append("error"),
            exception=lambda *a: logged.append("exception"),
        ),
    )

    result = tasks.poll_client_ftp_folders()

    assert logged == ["error"]
    assert result["polled"] == 2
    assert result["results"][0]["error"] == "folder missing"
    assert result["results"][1]["client_code"] == "GOOD"
