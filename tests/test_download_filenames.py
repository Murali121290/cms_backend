"""B1: downloads carry a meaningful filename (RFC 6266 Content-Disposition)."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from urllib.parse import unquote

from app.utils.downloads import bulk_zip_name, content_disposition


def _utf8_name(cd: str) -> str:
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd)
    assert m, cd
    return unquote(m.group(1))


def test_content_disposition_spaces_and_commas():
    cd = content_disposition("My Chapter 1, final.docx")
    assert cd.startswith("attachment; ")
    assert 'filename="My Chapter 1, final.docx"' in cd
    assert _utf8_name(cd) == "My Chapter 1, final.docx"


def test_content_disposition_unicode_has_ascii_fallback():
    cd = content_disposition("Résumé – Kapitel 2.pdf", inline=True)
    assert cd.startswith("inline; ")
    fallback = re.search(r'filename="([^"]*)"', cd).group(1)
    assert fallback.isascii() and fallback.endswith(".pdf")
    assert _utf8_name(cd) == "Résumé – Kapitel 2.pdf"
    assert cd.encode("latin-1")  # header value must be encodable


def test_content_disposition_strips_quotes_paths_and_empty():
    cd = content_disposition('a"b\\c/evil".txt')
    assert '"' not in re.search(r'filename="(.*)"; filename\*', cd).group(1)
    assert content_disposition("").startswith('attachment; filename="file"')
    assert 'filename="' in content_disposition("日本語.docx")


def test_bulk_zip_name():
    when = datetime(2026, 12, 7)
    assert bulk_zip_name("Test_123456", "1", "InDesign", when) == "Test_123456_Ch01_InDesign_20261207.zip"
    assert bulk_zip_name("Test_123456", None, "bulk", when) == "Test_123456_bulk_20261207.zip"
    assert bulk_zip_name("Test 1", "Front matter", None, when) == "Test_1_Front_matter_20261207.zip"


def test_api_v2_file_download_names(auth_cookie_client, admin_user, file_record_factory):
    rec, _ = file_record_factory(filename="Chapter 01 – Été.docx")
    client = auth_cookie_client(admin_user)
    res = client.get(f"/api/v2/files/{rec.id}/download")
    assert res.status_code == 200
    cd = res.headers["content-disposition"]
    assert cd.startswith("attachment;")
    assert _utf8_name(cd) == "Chapter 01 – Été.docx"


def test_api_v2_inline_download_keeps_name(auth_cookie_client, admin_user, file_record_factory, temp_upload_root):
    rec, _ = file_record_factory(filename="proof 01.pdf", category="Proof")
    client = auth_cookie_client(admin_user)
    res = client.get(f"/api/v2/files/{rec.id}/download", params={"inline": True})
    assert res.status_code == 200
    cd = res.headers["content-disposition"]
    assert cd.startswith("inline;")
    assert 'filename="proof 01.pdf"' in cd


def test_web_download_file_quoted(auth_cookie_client, admin_user, file_record_factory):
    rec, _ = file_record_factory(filename="a b, c.docx")
    client = auth_cookie_client(admin_user)
    res = client.get(f"/projects/files/{rec.id}/download")
    assert res.status_code == 200
    assert 'filename="a b, c.docx"' in res.headers["content-disposition"]


def test_chapter_bulk_zip_name(auth_cookie_client, admin_user, project_record, chapter_record, file_record_factory):
    file_record_factory(filename="one file.docx", category="Manuscript")
    client = auth_cookie_client(admin_user)
    res = client.post(
        f"/api/v2/uploads/{project_record.id}/chapter/{chapter_record.number}/bulk-download",
        json={"files": [{"subfolder": "Manuscript", "file_name": "one file.docx"}]},
    )
    assert res.status_code == 200, res.text
    cd = res.headers["content-disposition"]
    today = datetime.now().strftime("%Y%m%d")
    assert _utf8_name(cd) == f"{project_record.code}_Ch01_Manuscript_{today}.zip"
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        assert any(n.endswith("one file.docx") for n in zf.namelist())
