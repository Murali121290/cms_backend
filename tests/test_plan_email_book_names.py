"""The four plan mails name the whole book in words: "00" -> "Complete Book", "Book 00 - Art" -> "Book Art"."""
import re

import pytest
from sqlalchemy.orm.attributes import flag_modified

from app.domains.workflow import api_v1
from app.domains.workflow.models import ChapterInfo
from tests.test_plan_emails import ART, ENABLED, MS, _config, _items, _plan, _project, mails, world  # noqa: F401


@pytest.fixture()
def book(world, client):  # noqa: F811
    _config(world, {"Planning Approved": ENABLED})
    _plan(client, _items("00", "WF", MS) + _items("Book 00 - Art", "ART", ART))
    for name in ("00", "Book 00 - Art"):
        if not world.query(ChapterInfo).filter_by(project="P1", chapters=name).first():
            world.add(ChapterInfo(client="CUP", project="P1", chapters=name, chapter_title=name, workflow="WF"))
    p = _project(world)
    p.file_details = {**p.file_details, "stage_edits_history": [{
        "action": "add", "stage": "Language Editing", "after": "Pre-editing", "workflows": ["WF"],
        "chapters": ["00"], "not_affected": [{"chapter": "Book 00 - Art", "reason": "other track"}]}]}
    flag_modified(p, "file_details")
    world.commit()
    return world


@pytest.mark.parametrize("kind,chapters,extra,expected", [
    ("launch", None, {}, ["Manuscript · Complete Book", "Art · Book Art"]),
    ("chapter_batch", ["00"], {}, ["<b>Complete Book</b>"]),
    ("art_batch", ["Book 00 - Art"], {}, ["<b>Book Art</b>", ">Complete Book</td>"]),
    ("plan_updated", None, {"stage_edit": True}, [">Complete Book</td>", "Book Art (other track)"]),
])
def test_mail_uses_book_names(book, mails, kind, chapters, extra, expected):  # noqa: F811
    res = api_v1.send_plan_email("P1", kind, chapters=chapters, dry_run=True, **extra)
    assert res and "error" not in res, res
    for text in expected:
        assert text in res["html_body"], (kind, text)
        assert re.sub(r"<[^>]*>|^>|</?td$", "", text) in res["body_text"], (kind, text)
    for part in (res["subject"], res["body_text"], re.sub(r"<[^>]+>", "|", res["html_body"])):
        assert not re.search(r"Book 00|Chapters 00|(?<![\w:.#-])00(?![\w:.])", part), (kind, part)
    assert mails == []


def test_chapter_range_keeps_numbers_together():
    r = api_v1._chapter_range
    assert r(["00"]) == "Complete Book"
    assert r(["03", "00", "01", "02"]) == "Complete Book, 01 – 03"
    assert r(["Book 00 - Art", "Ch 01 - Art", "Ch 02 - Art"]) == "Book Art, 01 – 02"
    assert r(["01", "02"]) == "01 – 02"
    assert r(["FM", "01"]) == "01, FM"
