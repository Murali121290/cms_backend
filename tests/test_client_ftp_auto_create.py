from datetime import datetime
from pathlib import Path
import zipfile

from app.domains.clients.ftp_service import (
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
