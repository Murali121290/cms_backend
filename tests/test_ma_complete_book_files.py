"""A complete book made of several files (manuscript + BCC + Keyword) goes into one chapter folder."""

from app.domains.workflow.models import ChapterInfo
from app.domains.projects.models import Project
from app.models import File
from app.services import file_naming as fn
from app.services.ma_intake import _resolve_chapter_number
from tests.test_ma_first import _login_as, _setup_world
from tests.test_ma_inputs_preview import _bootstrap, _row

BEP = next(f for f in fn.DEFAULT_FILE_NAMING_FORMATS if f["name"] == "BEP")["rule"]
LWW = next(f for f in fn.DEFAULT_FILE_NAMING_FORMATS if f["name"] == "LWW")["rule"]


def test_bcc_and_keyword_files_are_recognised_only_when_the_format_has_them():
    assert fn.classify_input("Allen_BCC.docx", rule=BEP)["part"] == "BCC"
    assert fn.classify_input("Allen_Keywords.docx", rule=BEP)["part"] == "Keyword"
    assert fn.classify_input("Allen_BCC.docx", rule=LWW)["part"] == "CH"
    assert fn.classify_input("Allen_BCC.docx")["part"] == "CH"


def test_companions_join_the_complete_book():
    for part in ("BCC", "Keyword"):
        row = {"type": "Manuscript", "part": part}
        assert _resolve_chapter_number(row, has_book=True) == ("00", "Complete Book")
        assert _resolve_chapter_number(row)[0] == "BM"


def test_several_complete_book_files_need_different_names():
    rows = [
        {"file_id": 1, "type": "Manuscript", "part": "Complete Book", "new_name": "a.docx"},
        {"file_id": 2, "type": "Manuscript", "part": "Complete Book", "new_name": "b.docx"},
    ]
    assert fn.validate(rows)["errors"] == []
    rows[1]["new_name"] = "a.docx"
    assert fn.validate(rows)["errors"] == ["Duplicate filename: a.docx"]


def test_create_chapters_puts_all_three_files_in_one_folder(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: None)
    _login_as(client, users["pm_u"])
    proj_id = _bootstrap(client, lww_client)
    _login_as(client, users["ashok"])
    base = f"/api/v2/projects/{proj_id}/inputs"
    assert client.post(f"{base}/step", json={"step": "prepare"}).status_code == 200

    parts = {"AI Risk Manuscript.docx": "Complete Book", "Ibrahim _ BCC_Final.docx": "BCC", "KEYWORDS.docx": "Keyword"}
    rows = [_row(r, part=parts[r["filename"]], nn="") for r in client.get(base).json()["files"]]
    res = client.post(f"{base}/create-chapters", json={"rows": rows})
    assert res.status_code == 200, res.text

    code = db_session.get(Project, proj_id).project_code
    chapters = db_session.query(ChapterInfo).filter(ChapterInfo.project == code, ChapterInfo.chapters != "Inputs").all()
    assert [c.chapters for c in chapters] == ["00"]
    files = db_session.query(File).filter(File.chapter_id == chapters[0].id).all()
    assert len({f.filename for f in files}) == 3
    assert {f.category for f in files} == {"Manuscript"}

    # The mail names the book chapters in words; the stored names do not change.
    from app.domains.workflow.api_v1 import send_ma_completed_email
    db_session.add(ChapterInfo(client="LWW001", project=code, chapters="Book 00 - Art", chapter_title="Art", workflow=""))
    db_session.commit()
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    send_ma_completed_email(db_session, db_session.get(Project, proj_id), actor="ashok")
    assert ">Complete Book</td>" in sent[0]["html_body"] and ">Book Art</td>" in sent[0]["html_body"]
    assert ">00</td>" not in sent[0]["html_body"] and "Book 00" not in sent[0]["html_body"]
    assert "- Complete Book (" in sent[0]["text_body"] and "- Book Art (" in sent[0]["text_body"]
    assert db_session.get(ChapterInfo, chapters[0].id).chapters == "00"


def test_art_without_a_figure_number_keeps_its_name():
    proj = {"isbn_no": "9781234594271", "file_details": {"author": "San Allen"}}
    names = ["San Allen Author Photo.png", "Allen FINAL.jpg", "Allen FINAL.pdf RGB.pdf", "Allen FINAL WEB COVER.jpg",
             "Allen FINAL.svg", "Allen FINAL.pdf CMYK.pdf"]
    rows = []
    for i, name in enumerate(names):
        row = {**fn.classify_input(name, f"Allen/Art Files/{name}", BEP), "file_id": i, "filename": name}
        assert row["type"] == "Art"
        row["new_name"] = fn.suggest_name(BEP, proj, row)
        rows.append(row)
    assert [r["new_name"] for r in rows] == names
    assert fn.validate(rows)["errors"] == []
    # With a figure number the client's art pattern still applies.
    fig = {"type": "Art", "part": "CH", "nn": "01", "fig": "1.1", "filename": "x.tif"}
    assert fn.suggest_name(BEP, proj, fig) == "All94271_Ch01_F1.1.tif"
    # With a complete book in the batch the art goes to the book's art folder.
    assert _resolve_chapter_number(rows[0], has_book=True)[0] == "Book 00 - Art"
