"""Changing Part on Prepare & create chapters re-suggests the target name (preview, nothing saved)."""

from tests.test_ma_first import _login_as, _make_docx_bytes, _make_zip_bytes, _setup_world


def _bootstrap(client, lww_client):
    zip_bytes = _make_zip_bytes({
        "AI Risk Manuscript.docx": _make_docx_bytes("Book"),
        "Ibrahim _ BCC_Final.docx": _make_docx_bytes("BCC"),
        "KEYWORDS.docx": _make_docx_bytes("Keys"),
    })
    res = client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "TEST_PREVIEW1",
            "title": "Preview",
            "client_id": str(lww_client.id),
            "client_name": "LWW Health",
            "division_code": "LWW001",
            "project_manager": "pm_u",
            "isbn_no": "9781284338119",
            "ma_first": "true",
            "ma_due": "2099-12-31",
            "extracted_po_data": '{"author_name": "Ali Hashemi, PhD"}',
        },
        files={"zip_file": ("inputs.zip", zip_bytes, "application/zip")},
    )
    assert res.status_code == 200, res.text
    return res.json()["project"]["id"]


PARTS = ["CH", "FM", "BM", "Index", "Reference", "Appendix", "TOC", "Complete Book", "PT", "Spread sheet"]


def test_every_part_gets_its_own_name_in_every_format():
    from app.services import file_naming as fn

    proj = {"isbn_no": "9781234566479", "project_code": "T1", "file_details": {"author": "Jen Ibrahim", "job_no": "190645"}}
    for fmt in fn.DEFAULT_FILE_NAMING_FORMATS:
        rule = fmt["rule"]
        if fmt.get("kind") != "book" or not (rule.get("chapter") or rule.get("parts")):
            continue
        names = [
            fn.suggest_name(rule, proj, {"type": "Manuscript", "part": p, "nn": "01", "letter": "A", "filename": "x.docx"})
            for p in PARTS
        ]
        assert all(names), (fmt["name"], dict(zip(PARTS, names)))
        assert len(set(n.lower() for n in names)) == len(PARTS), (fmt["name"], names)

    bep = next(f for f in fn.DEFAULT_FILE_NAMING_FORMATS if f["name"] == "BEP")["rule"]
    tpl = lambda p, **kw: fn.suggest_name(bep, proj, {"type": "Manuscript", "part": p, "filename": "x.docx", **kw})
    assert tpl("TOC") == "Ibr66479_TOC.docx"
    assert tpl("Appendix", letter="B") == "Ibr66479_AppB.docx"
    assert tpl("PT", nn="2") == "Ibr66479_PT02.docx"
    assert tpl("BCC") == "Ibr66479_BCC.docx"  # the format's own part still wins


def test_two_appendices_or_parts_are_not_duplicate_chapters():
    from app.services import file_naming as fn

    rows = [
        {"file_id": 1, "type": "Manuscript", "part": "Appendix", "letter": "A", "new_name": "a.docx"},
        {"file_id": 2, "type": "Manuscript", "part": "Appendix", "letter": "B", "new_name": "b.docx"},
        {"file_id": 3, "type": "Manuscript", "part": "PT", "nn": "1", "new_name": "p1.docx"},
        {"file_id": 4, "type": "Manuscript", "part": "PT", "nn": "2", "new_name": "p2.docx"},
    ]
    assert fn.validate(rows)["errors"] == []
    rows[1]["letter"] = "A"
    assert any("Duplicate chapter" in e for e in fn.validate(rows)["errors"])


def test_extra_parts_go_to_back_matter_not_chapter_01():
    from app.services.ma_intake import _resolve_chapter_number

    for part in ("Spread sheet", "BCC", "Keyword"):
        assert _resolve_chapter_number({"type": "Manuscript", "part": part})[0] == "BM"
    assert _resolve_chapter_number({"type": "Manuscript", "part": "CH", "nn": "3"})[0] == "03"
    assert _resolve_chapter_number({"type": "Manuscript", "part": "Appendix", "letter": "b"})[0] == "AppB"


def test_ma_triggered_mail_shows_first_name_not_login(client, db_session, monkeypatch):
    from app.domains.notifications import email_service
    from app.domains.workflow.api_v1 import send_ma_triggered_email

    users, lww_client = _setup_world(db_session)
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)
    _login_as(client, users["pm_u"])
    proj_id = _bootstrap(client, lww_client)

    res = send_ma_triggered_email(proj_id, triggered_by="pm_u", dry_run=True, db=db_session)
    assert res is not None
    assert "Triggered by (PM): Pm_U" in res["body_text"]
    assert "Triggered by (PM): pm_u" not in res["body_text"]


def test_ma_completed_mail_shows_first_name_not_login(client, db_session, monkeypatch):
    from app.domains.notifications import email_service
    from app.domains.projects.models import Project
    from app.domains.workflow.api_v1 import send_ma_completed_email

    users, lww_client = _setup_world(db_session)
    _login_as(client, users["pm_u"])
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)
    proj_id = _bootstrap(client, lww_client)

    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    send_ma_completed_email(db_session, db_session.get(Project, proj_id), actor="ashok")
    assert sent, "MA completed mail was not built"
    assert "Completed by: Ashok" in sent[0]["text_body"]
    assert "Completed by: ashok" not in sent[0]["text_body"]


def _row(r, **kw):
    out = {k: r.get(k) or "" for k in ("type", "part", "nn", "letter", "fig", "article_author", "article_type", "doi")}
    out.update(file_id=r["file_id"], new_name="", not_needed=False)
    out.update(kw)
    return out


def test_changing_part_resuggests_names_without_saving(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)

    _login_as(client, users["pm_u"])
    proj_id = _bootstrap(client, lww_client)
    _login_as(client, users["ashok"])
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/step", json={"step": "prepare"}).status_code == 200

    before = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    by_name = {r["filename"]: r for r in before["files"]}
    book, bcc, keys = by_name["AI Risk Manuscript.docx"], by_name["Ibrahim _ BCC_Final.docx"], by_name["KEYWORDS.docx"]

    rows = [_row(book, part="Index"), _row(bcc, part="BM"), _row(keys, part="FM")]
    prev = client.post(f"/api/v2/projects/{proj_id}/inputs/preview", json={"rows": rows})
    assert prev.status_code == 200, prev.text
    out = {r["file_id"]: r for r in prev.json()["files"]}
    names = {out[r["file_id"]]["new_name"] for r in rows}
    assert len(names) == 3, names  # one name per part, no duplicates
    assert out[bcc["file_id"]]["new_name"] == out[bcc["file_id"]]["suggested"]
    assert out[keys["file_id"]]["new_name"].endswith(".docx") and out[keys["file_id"]]["warnings"] == []
    assert prev.json()["errors"] == []

    # A name the user typed is kept as-is.
    rows[0]["new_name"] = "My_Book.docx"
    kept = client.post(f"/api/v2/projects/{proj_id}/inputs/preview", json={"rows": rows}).json()
    assert next(r for r in kept["files"] if r["file_id"] == book["file_id"])["new_name"] == "My_Book.docx"

    # Preview saved nothing.
    again = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    assert {r["file_id"]: r["part"] for r in again["files"]} == {r["file_id"]: r["part"] for r in before["files"]}


def test_edits_to_files_not_in_draft_are_saved_and_used(client, db_session, monkeypatch):
    """Files listed straight from the Inputs folder (no draft row) must keep their Part on save/create."""
    import copy

    from sqlalchemy.orm.attributes import flag_modified

    from app.models import Project

    users, lww_client = _setup_world(db_session)
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)

    _login_as(client, users["pm_u"])
    proj_id = _bootstrap(client, lww_client)
    _login_as(client, users["ashok"])
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/step", json={"step": "prepare"}).status_code == 200

    proj = db_session.get(Project, proj_id)
    fd = copy.deepcopy(proj.file_details)
    fd["ma_first"]["draft"] = []
    for b in (fd["ma_first"].get("batches") or {}).values():
        b["draft"] = []
    proj.file_details = fd
    flag_modified(proj, "file_details")
    db_session.commit()

    listed = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    assert listed["errors"]  # all guessed as CH → duplicates
    by_name = {r["filename"]: r for r in listed["files"]}
    rows = [
        _row(by_name["AI Risk Manuscript.docx"], part="Index"),
        _row(by_name["Ibrahim _ BCC_Final.docx"], part="BM"),
        _row(by_name["KEYWORDS.docx"], part="FM"),
    ]

    assert client.put(f"/api/v2/projects/{proj_id}/inputs/draft", json={"rows": rows}).status_code == 200
    saved = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    assert saved["errors"] == []
    assert sorted(r["part"] for r in saved["files"]) == ["BM", "FM", "Index"]

    mk = client.post(f"/api/v2/projects/{proj_id}/inputs/create-chapters", json={"rows": rows})
    assert mk.status_code == 200, mk.text
