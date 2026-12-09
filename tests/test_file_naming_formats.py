"""Tests for File Naming Formats (migration seed, naming rules, API, Excel import/export, linking)."""
from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import models
from app.domains.auth import security
from app.domains.clients.models import Client, FileNamingFormat
from app.domains.projects.models import Project
from app.scripts.link_file_naming import run_link
from app.services import file_naming


def _auth_client(client, db_session, *, role: str = "Admin", username: str = "admin_fn"):
    user = db_session.query(models.User).filter(models.User.username == username).first()
    if not user:
        user = models.User(
            username=username,
            email=f"{username}@example.com",
            password_hash="x",
            role=role,
            access_level="Admin" if role == "Admin" else "Employee",
            active_status=True,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
    file_naming.seed_default_file_naming_formats(db_session)
    token = security.create_access_token({"sub": user.username, "user_id": user.id})
    client.cookies.set("access_token", token)
    return client


def test_seed_has_general_plus_19_formats(app_env):
    db = app_env["SessionLocal"]()
    try:
        file_naming.seed_default_file_naming_formats(db)
        rows = db.query(FileNamingFormat).all()
        assert len(rows) == 20
        generals = [r for r in rows if r.is_general]
        assert len(generals) == 1
        assert generals[0].name == "General"
        # Idempotent second call creates 0
        assert file_naming.seed_default_file_naming_formats(db) == []
    finally:
        db.close()


def test_naming_tokens_modifiers_manual_and_fallback():
    proj = SimpleNamespace(
        project_code="TEST_124590",
        isbn_no="9781284338119",
        file_details={"author": "Ali Hashemi, PhD", "job_no": "124590", "job_id": "dclp7e", "client_id": "P6347"},
    )
    by_name = {d["name"]: d["rule"] for d in file_naming.DEFAULT_FILE_NAMING_FORMATS}

    # LWW: {author_last}{isbn}-ch{nn:3} and Art {base}-f{fig}
    ch01 = file_naming.suggest_name(by_name["LWW"], proj, {"type": "Manuscript", "part": "CH", "nn": "1", "filename": "ch1.docx"})
    assert ch01 == "Hashemi9781284338119-ch001.docx"
    art11 = file_naming.suggest_name(
        by_name["LWW"], proj, {"type": "Art", "part": "CH", "nn": "1", "fig": "1.1", "filename": "Fig 1.1.eps"},
        chapter_base_override="Hashemi9781284338119-ch001",
    )
    assert art11 == "Hashemi9781284338119-ch001-f1.1.eps"

    # KH: :first3 + :last5
    kh = file_naming.suggest_name(by_name["KH"], proj, {"type": "Manuscript", "part": "CH", "nn": "01", "filename": "ch1.doc"})
    assert kh == "Has38119_Ch01.doc"

    # Artech House: :nospace
    proj_space = SimpleNamespace(project_code="P1", isbn_no="", file_details={"author": "De La Cruz", "job_no": "111111"})
    artech = file_naming.suggest_name(
        {"job_folder": "{author_last}_{job_no}", "chapter": "{author_last:nospace}{nn}", "parts": {}, "art": "{base}_F{fig}", "manual": False, "case": "keep"},
        proj_space,
        {"type": "Manuscript", "part": "CH", "nn": "02", "author_last": "Van Der Berg", "filename": "c2.docx"},
    )
    assert artech == "VanDerBerg02.docx"

    # Emond: {job_id:prefix}
    emond_fm = file_naming.suggest_name(by_name["Emond"], proj, {"type": "Manuscript", "part": "FM", "filename": "fm.docx"})
    emond_ch = file_naming.suggest_name(by_name["Emond"], proj, {"type": "Manuscript", "part": "CH", "nn": "01", "filename": "c1.docx"})
    assert emond_fm == "dclp7-00fm.docx"
    assert emond_ch == "dclp7-01.docx"

    # HSP journal: {job_id:prefix}_{article_author}_{doi:last8}
    hsp = file_naming.suggest_name(
        by_name["HSP"],
        SimpleNamespace(project_code="AMA01", isbn_no="", file_details={"job_id": "AMA-001", "job_no": "001"}),
        {"type": "Manuscript", "part": "CH", "nn": "01", "article_author": "Began", "doi": "10.1000/PICD9625", "filename": "art.docx"},
    )
    assert hsp == "AMA_Began_PICD9625_01.docx"

    # HK: {client_id}
    assert file_naming.suggest_name(by_name["HK"], proj, {"type": "Manuscript", "part": "CH", "nn": "01", "filename": "a.docx"}) == "P6347_chap01.docx"

    # Appendix {letter} + case upper/lower
    app = file_naming.suggest_name(
        {**by_name["General"], "case": "lower"},
        proj,
        {"type": "Manuscript", "part": "Appendix", "letter": "B", "filename": "AppB.DOCX"},
    )
    assert app == "9781284338119_appb.DOCX"  # extension always kept

    # Manual returns empty string
    assert file_naming.suggest_name(by_name["Class UK"], proj, {"type": "Manuscript", "part": "CH", "nn": "01", "filename": "c1.docx"}) == ""

    # No rule at all falls back to original filename
    assert file_naming.suggest_name(None, proj, {"type": "Manuscript", "part": "CH", "nn": "01", "filename": "orig.docx"}) == "orig.docx"


def test_file_naming_crud_validation_and_conflicts(client, db_session):
    _auth_client(client, db_session)

    # List returns General + 19
    res = client.get("/api/v2/file-naming-formats")
    assert res.status_code == 200
    data = res.json()
    assert len(data["formats"]) == 20
    assert data["formats"][0]["is_general"] is True

    # Unknown token -> 422
    bad_tok = client.post("/api/v2/file-naming-formats", json={
        "name": "BadTok",
        "client_codes": [],
        "kind": "book",
        "rule": {"job_folder": "{author_last}_{job_no}", "chapter": "{bogus_tok}_{nn}", "parts": {}, "art": "{base}_F{fig}", "manual": False, "case": "keep"},
    })
    assert bad_tok.status_code == 422
    assert "{bogus_tok}" in bad_tok.json()["detail"]

    # Chapter missing {nn} (non-manual) -> 422
    no_nn = client.post("/api/v2/file-naming-formats", json={
        "name": "NoNN",
        "client_codes": [],
        "kind": "book",
        "rule": {"job_folder": "{author_last}_{job_no}", "chapter": "{isbn}_CH", "parts": {}, "art": "{base}_F{fig}", "manual": False, "case": "keep"},
    })
    assert no_nn.status_code == 422

    # Create valid format linked to TEST01
    created = client.post("/api/v2/file-naming-formats", json={
        "name": "CustomPress",
        "client_codes": ["TEST01"],
        "kind": "book",
        "rule": {"job_folder": "{author_last}_{job_no}", "chapter": "CP_{nn}", "parts": {"FM": "CP_FM"}, "art": "{base}_F{fig}", "manual": False, "case": "keep"},
    })
    assert created.status_code == 201
    cid = created.json()["id"]

    # Duplicate client code across formats -> 409 naming the other format
    dup_code = client.post("/api/v2/file-naming-formats", json={
        "name": "OtherPress",
        "client_codes": ["test01"],
        "kind": "book",
        "rule": {"job_folder": "{author_last}_{job_no}", "chapter": "OP_{nn}", "parts": {}, "art": "{base}_F{fig}", "manual": False, "case": "keep"},
    })
    assert dup_code.status_code == 409
    assert "CustomPress" in dup_code.json()["detail"]

    # General cannot be deleted or linked to clients
    gen_id = data["formats"][0]["id"]
    assert client.delete(f"/api/v2/file-naming-formats/{gen_id}").status_code == 422
    assert client.put(f"/api/v2/file-naming-formats/{gen_id}", json={
        "name": "General",
        "client_codes": ["TEST02"],
        "kind": "book",
        "rule": data["formats"][0]["rule"],
    }).status_code == 422

    # Preview matches suggest_name
    prev = client.post("/api/v2/file-naming-formats/preview", json={
        "rule": created.json()["rule"],
        "sample": {"isbn": "9781284338119", "author": "Hashemi", "job_no": "124590"},
    })
    assert prev.status_code == 200
    assert prev.json()["examples"]["ch01"] == "CP_01.docx"
    assert prev.json()["examples"]["FM"] == "CP_FM.docx"
    assert prev.json()["examples"]["Art fig 1.1"] == "CP_01_F1.1.eps"

    # for-project returns CustomPress when division_code=TEST01, else General after delete
    p = Project(project_code="PRJ_FN_1", project_title="Test", division_code="TEST01", xml_standard="NLM")
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    pid = p.id

    fp = client.get(f"/api/v2/file-naming-formats/for-project/{pid}")
    assert fp.status_code == 200
    assert fp.json()["format"]["name"] == "CustomPress"

    # Duplicate endpoint
    duped = client.post(f"/api/v2/file-naming-formats/{cid}/duplicate")
    assert duped.status_code == 201
    assert duped.json()["name"] == "CustomPress (Copy)"

    # Delete CustomPress -> project falls back to General
    assert client.delete(f"/api/v2/file-naming-formats/{cid}").status_code == 200
    fp2 = client.get(f"/api/v2/file-naming-formats/for-project/{pid}")
    assert fp2.json()["format"]["name"] == "General"


def test_excel_import_dry_run_apply_and_export_roundtrip(client, db_session):
    _auth_client(client, db_session)

    # Export current formats
    exp = client.get("/api/v2/file-naming-formats/export")
    assert exp.status_code == 200
    assert len(exp.content) > 500

    # Build an xlsx modifying LWW and adding BrandNewPub
    wb = openpyxl.load_workbook(BytesIO(exp.content))
    ws = wb.active
    # Find LWW column and change File name row (row 3)
    for col_idx in range(2, ws.max_column + 1):
        if ws.cell(row=1, column=col_idx).value == "LWW":
            ws.cell(row=3, column=col_idx).value = "{author_last}_{isbn}_CH{nn}"
    new_col = ws.max_column + 1
    ws.cell(row=1, column=new_col).value = "BrandNewPub"
    ws.cell(row=2, column=new_col).value = "{job_no}_{author_last}"
    ws.cell(row=3, column=new_col).value = "BNP_{nn}"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    # Dry-run
    dry = client.post(
        "/api/v2/file-naming-formats/import",
        files={"file": ("Client-wise Details.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert dry.status_code == 200
    djson = dry.json()
    assert djson["applied"] is False
    assert [x["name"] for x in djson["new"]] == ["BrandNewPub"]
    assert [x["name"] for x in djson["changed"]] == ["LWW"]
    assert len(djson["unchanged"]) >= 18

    # Apply
    applied = client.post(
        "/api/v2/file-naming-formats/import?apply=true",
        files={"file": ("Client-wise Details.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert applied.status_code == 200
    assert applied.json()["applied"] is True

    # Confirm persisted
    listed = client.get("/api/v2/file-naming-formats").json()["formats"]
    names = {f["name"]: f for f in listed}
    assert "BrandNewPub" in names
    assert names["LWW"]["rule"]["chapter"] == "{author_last}_{isbn}_CH{nn}"


def test_link_script_dry_run_and_apply(app_env):
    db = app_env["SessionLocal"]()
    try:
        file_naming.seed_default_file_naming_formats(db)
        db.add(Client(category_type="organization", contact_type="Customer", company="Wolters Kluwer Health", division="LWW001", email="a@lww.com"))
        db.add(Client(category_type="organization", contact_type="Customer", company="Springer Publishing", division="SPRNY00", email="b@spr.com"))
        db.commit()

        dry = run_link(db, apply=False)
        matched_names = {item["format"].name for item in dry["matched"]}
        assert "LWW" in matched_names
        assert "Springer" in matched_names
        # Not saved in dry run
        lww = db.query(FileNamingFormat).filter(FileNamingFormat.name == "LWW").first()
        assert lww.client_codes == []

        run_link(db, apply=True)
        db.refresh(lww)
        assert lww.client_codes == ["LWW001"]
    finally:
        db.close()
