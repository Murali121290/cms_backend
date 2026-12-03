"""Footnotes and endnotes survive the review editor round trip (docx → XHTML → docx)."""
from __future__ import annotations

import os
import re
import sys

import pytest
from lxml import etree

sys.path.insert(0, os.path.dirname(__file__))
from notes_fixture import build_notes_docx, read_part  # noqa: E402

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine  # noqa: E402
from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine  # noqa: E402
from app.processing import word_notes  # noqa: E402

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture
def docx_path(tmp_path):
    return build_notes_docx(str(tmp_path / "notes.docx"))


def _convert(path) -> str:
    return DocxToXhtmlRunsEngine().convert(path)


def _save(tmp_path, html: str, docx: str, username="S4c_TE", records=None) -> str:
    _save_engine(tmp_path, html, docx, username, records)
    return docx


def _save_engine(tmp_path, html: str, docx: str, username="S4c_TE", records=None):
    hp = tmp_path / "edit.html"
    hp.write_text(html, encoding="utf-8")
    engine = XhtmlToDocxDeltaEngine()
    engine.convert(str(hp), docx, username=username, comment_records=records)
    return engine


def _with_note_comment(html: str):
    """What the review service does with Word's comment range markers: a comment span."""
    from app.processing.word_comments import CommentRecord
    html, n = re.subn(
        r'<span data-word-comment-start="7"></span>(.*?)<span data-word-comment-end="7"></span>',
        r'<span data-comment-id="c7">\1</span>', html, count=1, flags=re.S)
    assert n == 1
    rec = CommentRecord(uuid="c7", text="Check this source", author="Dr. Smith", initials="DS",
                        date="2026-01-01T00:00:00Z", parent_uuid=None, resolved=False, deleted=False, wid=7)
    return html, [rec]


def _refs(xml: str) -> list:
    return re.findall(r'<w:(footnote|endnote)Reference[^>]*w:id="(-?\d+)"', xml)


def _note_text(xml: str, kind: str, nid: str) -> str:
    root = etree.fromstring(xml.encode("utf-8"))
    for n in root.findall(f"{W}{kind}"):
        if n.get(f"{W}id") == nid:
            return "".join(t.text or "" for t in n.iter(f"{W}t"))
    return ""


def _ids(xml: str, kind: str) -> list:
    root = etree.fromstring(xml.encode("utf-8"))
    return [n.get(f"{W}id") for n in root.findall(f"{W}{kind}") if not n.get(f"{W}type")]


# ── Import ──────────────────────────────────────────────────────────────────

def test_labels_follow_word_numbering(docx_path):
    from docx import Document
    labels = word_notes.note_labels(Document(docx_path))
    assert labels[("footnote", "1")] == "1"
    assert labels[("footnote", "2")] == "2"
    assert labels[("footnote", "3")] == "*"          # custom mark, uses no number
    assert labels[("footnote", "5")] == "3"          # table cell comes before the last paragraph
    assert labels[("footnote", "4")] == "4"
    assert labels[("endnote", "1")] == "i"           # endnotes default to lowerRoman
    assert labels[("endnote", "2")] == "ii"


@pytest.mark.parametrize("n,fmt,out", [
    (1, "decimal", "1"), (3, "lowerLetter", "c"), (27, "lowerLetter", "aa"), (2, "upperLetter", "B"),
    (4, "lowerRoman", "iv"), (9, "upperRoman", "IX"), (1, "chicago", "*"), (2, "chicago", "†"),
    (5, "chicago", "**"),
])
def test_format_number(n, fmt, out):
    assert word_notes.format_number(n, fmt) == out


def test_import_emits_note_refs_and_sections(docx_path):
    html = _convert(docx_path)
    assert 'class="note-ref" data-note="footnote" data-note-id="3" data-label="*" data-custom-mark="*"' in html
    assert re.search(r'<ins class="tc-insert"[^>]*Dr\. Smith[^>]*><sup class="note-ref"[^>]*data-note-id="4"', html)
    assert '<section class="notes" data-note="footnote" data-num-fmt="decimal"' in html
    assert '<section class="notes" data-note="endnote" data-num-fmt="lowerRoman"' in html
    assert 'data-note-para="1"' in html                              # second paragraph of note 2
    assert 'class="FootnoteText"' in html                             # real style, not "Normal"
    assert '<a href="https://example.org/">' in html                  # link resolved in footnotes part
    assert 'data-word-comment-start="7"' in html                      # comment range inside a note
    assert "x=2" in html                                              # equation inside a note
    assert "NotesContainer" not in html and "fnpara_bm_" not in html


# ── Save ────────────────────────────────────────────────────────────────────

def test_unchanged_save_keeps_every_reference_and_note(tmp_path, docx_path):
    before_doc = read_part(docx_path, "word/document.xml")
    before_fn = read_part(docx_path, "word/footnotes.xml")
    before_en = read_part(docx_path, "word/endnotes.xml")
    html, records = _with_note_comment(_convert(docx_path))
    _save(tmp_path, html, docx_path, records=records)
    after_doc = read_part(docx_path, "word/document.xml")
    after_fn = read_part(docx_path, "word/footnotes.xml")
    assert _refs(after_doc) == _refs(before_doc)
    for nid in ("1", "2", "3", "4", "5"):
        assert _note_text(after_fn, "footnote", nid) == _note_text(before_fn, "footnote", nid)
    for nid in ("1", "2"):
        assert _note_text(read_part(docx_path, "word/endnotes.xml"), "endnote", nid) == _note_text(before_en, "endnote", nid)
    # no note text leaked into the body
    for text in ("Smith 2020", "Second paragraph of note two", "First endnote"):
        assert text not in after_doc
    # custom mark, tracked reference, note marks, author change, equation, link, comment
    assert 'w:customMarkFollows="1"' in after_doc
    assert re.search(r'<w:ins [^>]*w:author="Dr\. Smith"[^>]*>\s*<w:r>.*?<w:footnoteReference w:id="4"', after_doc, re.S)
    assert after_fn.count("<w:footnoteRef/>") == 5
    assert re.search(r'<w:ins [^>]*w:author="Dr\. Smith"', after_fn)
    assert "<m:oMath" in after_fn
    assert "<w:hyperlink" in after_fn
    assert 'w:commentRangeStart w:id="7"' in after_fn
    assert 'w:commentReference w:id="7"' in after_fn
    assert "Check this source" in read_part(docx_path, "word/comments.xml")


def test_editor_html_shape_saves_cleanly(tmp_path, docx_path):
    """What the editor sends back: notes wrapped in heading/body divs, a label span per
    note, and an empty paragraph after the last section."""
    html = _convert(docx_path)
    html = re.sub(r'(<section [^>]*>)', r'\1<div class="notes-heading" contenteditable="false">Footnotes</div><div class="notes-body">', html)
    html = html.replace("</section>", "</div></section>")
    html = re.sub(r'(<div class="note" [^>]*data-label="([^"]*)"[^>]*>)',
                  r'\1<span class="note-label" contenteditable="false">\2</span><div class="note-body">', html)
    html = re.sub(r'(<p [^>]*data-note-para="\d+">.*?</p>)(?=</div>)', r'\1</div>', html)
    html = html.replace("</body>", "<p></p></body>")
    before_paras = read_part(docx_path, "word/document.xml").count("<w:p>") + read_part(docx_path, "word/document.xml").count("<w:p ")
    _save(tmp_path, html, docx_path)
    doc = read_part(docx_path, "word/document.xml")
    fn = read_part(docx_path, "word/footnotes.xml")
    assert doc.count("<w:p>") + doc.count("<w:p ") == before_paras
    assert "Footnotes" not in doc and "Footnotes" not in fn
    assert _note_text(fn, "footnote", "2").count("Second paragraph of note two.") == 1
    assert len(_refs(doc)) == 7


def test_unchanged_save_keeps_note_settings(tmp_path, docx_path):
    def strip(x):  # every save switches Track Changes on in settings.xml; nothing else may change
        return x.replace("<w:trackRevisions/>", "")
    before = read_part(docx_path, "word/settings.xml")
    before_doc = read_part(docx_path, "word/document.xml")
    _save(tmp_path, _convert(docx_path), docx_path)
    assert strip(read_part(docx_path, "word/settings.xml")) == strip(before)
    assert "footnotePr" not in read_part(docx_path, "word/document.xml") and "footnotePr" not in before_doc


def test_edit_in_footnote_is_tracked_with_stage_author(tmp_path, docx_path):
    html = _convert(docx_path)
    html = html.replace("Smith 2020, p. 4.",
                        'Smith 2020, <del class="tc-delete" data-author="S4c_TE">p.</del>'
                        '<ins class="tc-insert" data-author="S4c_TE">page</ins> 4.', 1)
    _save(tmp_path, html, docx_path)
    fn = read_part(docx_path, "word/footnotes.xml")
    root = etree.fromstring(fn.encode("utf-8"))
    note1 = next(n for n in root.findall(f"{W}footnote") if n.get(f"{W}id") == "1")
    xml1 = etree.tostring(note1, encoding="unicode")
    assert 'w:author="S4c_TE"' in xml1 and "<w:delText>p.</w:delText>" in xml1 and ">page<" in xml1
    assert "page" not in read_part(docx_path, "word/document.xml")


def test_new_paragraph_and_removed_paragraph_in_note(tmp_path, docx_path):
    html = _convert(docx_path)
    html = re.sub(r'<p class="FootnoteText"[^>]*data-note-para="1">.*?</p>', "", html, count=1)
    html = html.replace("A starred note.</span></p>",
                        'A starred note.</span></p><p class="FootnoteText" data-style-label="FootnoteText">Extra line.</p>', 1)
    _save(tmp_path, html, docx_path)
    fn = read_part(docx_path, "word/footnotes.xml")
    assert "Second paragraph of note two" not in fn
    assert "Extra line." in _note_text(fn, "footnote", "3")


def test_insert_new_footnote_tracked(tmp_path, docx_path):
    html = _convert(docx_path)
    html = html.replace(
        "Intro paragraph without notes.</span>",
        'Intro paragraph without notes.</span><ins class="tc-insert" data-author="S4c_LE">'
        '<sup class="note-ref" data-note="footnote" data-note-id="new-a1" data-label="1">1</sup></ins>', 1)
    html = html.replace(
        '<section class="notes" data-note="footnote"',
        '<section class="notes" data-note="footnote"', 1)
    html = html.replace(
        '<div class="note" data-note="footnote" data-note-id="1"',
        '<div class="note" data-note="footnote" data-note-id="new-a1" data-label="1">'
        '<p class="FootnoteText" data-style-label="FootnoteText"> A new note.</p></div>'
        '<div class="note" data-note="footnote" data-note-id="1"', 1)
    _save(tmp_path, html, docx_path, username="S4c_LE")
    doc = read_part(docx_path, "word/document.xml")
    fn = read_part(docx_path, "word/footnotes.xml")
    assert "6" in _ids(fn, "footnote")
    assert "A new note." in _note_text(fn, "footnote", "6")
    assert re.search(r'<w:ins [^>]*w:author="S4c_LE"[^>]*>\s*<w:r>.*?<w:footnoteReference w:id="6"', doc, re.S)
    assert "<w:footnoteRef/>" in fn.split('w:id="6"', 1)[1]


def test_delete_reference_without_tracking_removes_note(tmp_path, docx_path):
    html = _convert(docx_path)
    html = re.sub(r'<sup class="note-ref" data-note="footnote" data-note-id="1"[^>]*>.*?</sup>', "", html, count=1)
    html = re.sub(r'<div class="note" data-note="footnote" data-note-id="1".*?</div>', "", html, count=1, flags=re.S)
    _save(tmp_path, html, docx_path)
    assert ("footnote", "1") not in _refs(read_part(docx_path, "word/document.xml"))
    assert "1" not in _ids(read_part(docx_path, "word/footnotes.xml"), "footnote")


def test_tracked_deletion_keeps_reference_and_note(tmp_path, docx_path):
    html = _convert(docx_path)
    html = re.sub(r'(<sup class="note-ref" data-note="footnote" data-note-id="1"[^>]*>.*?</sup>)',
                  r'<del class="tc-delete" data-author="S4c_TE">\1</del>', html, count=1)
    _save(tmp_path, html, docx_path)
    doc = read_part(docx_path, "word/document.xml")
    assert re.search(r'<w:del [^>]*w:author="S4c_TE"[^>]*>\s*<w:r>.*?<w:footnoteReference w:id="1"', doc, re.S)
    assert "1" in _ids(read_part(docx_path, "word/footnotes.xml"), "footnote")


def test_resolve_accept_deleted_reference_removes_note(tmp_path, docx_path):
    from docx import Document
    from app.processing.tracked_changes_resolve import resolve_tracked_changes_in_doc
    html = _convert(docx_path)
    html = re.sub(r'(<sup class="note-ref" data-note="footnote" data-note-id="1"[^>]*>.*?</sup>)',
                  r'<del class="tc-delete" data-author="S4c_TE">\1</del>', html, count=1)
    _save(tmp_path, html, docx_path)
    d = Document(docx_path)
    assert resolve_tracked_changes_in_doc(d, "accept", authors=["S4c_TE"]) >= 1
    out = str(tmp_path / "accepted.docx")
    d.save(out)
    assert ("footnote", "1") not in _refs(read_part(out, "word/document.xml"))
    assert "1" not in _ids(read_part(out, "word/footnotes.xml"), "footnote")
    # rejecting the author's inserted reference (footnote 4) removes that note too
    d = Document(docx_path)
    resolve_tracked_changes_in_doc(d, "reject", authors=["Dr. Smith"])
    d.save(out)
    assert "4" not in _ids(read_part(out, "word/footnotes.xml"), "footnote")
    assert "Added by the author" not in read_part(out, "word/footnotes.xml")


def test_resolve_in_footnote_is_saved(tmp_path, docx_path):
    from docx import Document
    from app.processing.tracked_changes_resolve import resolve_tracked_changes_in_doc
    d = Document(docx_path)
    resolve_tracked_changes_in_doc(d, "reject", change_ids=["w901"])
    out = str(tmp_path / "r.docx")
    d.save(out)
    assert " study" not in _note_text(read_part(out, "word/footnotes.xml"), "footnote", "2")


def test_number_format_change_is_written(tmp_path, docx_path):
    html = _convert(docx_path)
    html = html.replace('data-note="footnote" data-num-fmt="decimal" data-num-start="1" data-num-restart="continuous"',
                        'data-note="footnote" data-num-fmt="lowerLetter" data-num-start="1" data-num-restart="eachPage"', 1)
    html = html.replace('data-note="endnote" data-num-fmt="lowerRoman"', 'data-note="endnote" data-num-fmt="decimal"', 1)
    _save(tmp_path, html, docx_path)
    settings = read_part(docx_path, "word/settings.xml")
    doc = read_part(docx_path, "word/document.xml")
    assert '<w:numFmt w:val="lowerLetter"/>' in settings and '<w:numRestart w:val="eachPage"/>' in settings
    assert re.search(r'<w:sectPr.*<w:footnotePr>.*lowerLetter.*</w:footnotePr>', doc, re.S)
    assert re.search(r'<w:endnotePr>.*<w:numFmt w:val="decimal"/>', settings, re.S)
    assert _refs(doc).count(("footnote", "1")) == 1
    html2 = _convert(docx_path)
    assert 'data-note-id="2" data-label="b"' in html2


def test_old_page_without_note_refs_keeps_references(tmp_path, docx_path):
    """XHTML cached by the old importer: references are plain superscript ids, notes a div."""
    html = _convert(docx_path)
    html = re.sub(r'<sup class="note-ref"[^>]*data-note-id="(\d+)"[^>]*>.*?</sup>', r"<sup>\1</sup>", html)
    html = re.sub(r"<section .*?</section>", "", html, flags=re.S)
    html = html.replace("</body>", '<p data-bookmark="fnpara_bm_1234abcd">Smith 2020, p. 4.</p></body>')
    _save(tmp_path, html, docx_path)
    doc = read_part(docx_path, "word/document.xml")
    assert sorted(_refs(doc)) == sorted([("footnote", "1"), ("footnote", "2"), ("footnote", "3"),
                                         ("endnote", "1"), ("endnote", "2"), ("footnote", "5"), ("footnote", "4")])
    assert "Smith 2020" not in doc
    assert len(_ids(read_part(docx_path, "word/footnotes.xml"), "footnote")) == 5


def test_notes_part_saved_through_python_docx(docx_path, tmp_path):
    from docx import Document
    d = Document(docx_path)
    note = word_notes.find_note(d, "footnote", "1")
    note.find(f".//{W}t").text = "Changed."
    out = str(tmp_path / "o.docx")
    d.save(out)
    assert "Changed." in read_part(out, "word/footnotes.xml")
    assert word_notes.count_notes(Document(out)) == {"footnote": 5, "endnote": 2}


def test_save_reports_note_events_for_the_audit(tmp_path, docx_path):
    html = _convert(docx_path)
    assert _save_engine(tmp_path, html, docx_path).note_events == []          # unchanged save: nothing

    html = _convert(docx_path)
    html = html.replace(
        "Intro paragraph without notes.</span>",
        'Intro paragraph without notes.</span><ins class="tc-insert" data-author="S4c_LE">'
        '<sup class="note-ref" data-note="footnote" data-note-id="new-a1" data-label="1">1</sup></ins>', 1)
    html = html.replace(
        '<div class="note" data-note="footnote" data-note-id="1"',
        '<div class="note" data-note="footnote" data-note-id="new-a1" data-label="1">'
        '<p class="FootnoteText" data-style-label="FootnoteText"> A new note.</p></div>'
        '<div class="note" data-note="footnote" data-note-id="1"', 1)
    html = re.sub(r'(<sup class="note-ref" data-note="endnote" data-note-id="2"[^>]*>.*?</sup>)',
                  r'<del class="tc-delete" data-author="S4c_LE">\1</del>', html, count=1)
    html = html.replace('data-note="endnote" data-num-fmt="lowerRoman"', 'data-note="endnote" data-num-fmt="decimal"', 1)
    events = _save_engine(tmp_path, html, docx_path, username="S4c_LE").note_events
    assert {"action": "add_note", "detail": "Footnote 1 added"} in events
    assert {"action": "delete_note", "detail": "Endnote ii deleted (tracked)"} in events
    assert {"action": "note_format", "detail": "Endnotes: 1, 2, 3"} in events

    html = _convert(docx_path)
    html = re.sub(r'<sup class="note-ref" data-note="footnote" data-note-id="3"[^>]*>.*?</sup>', "", html, count=1)
    html = re.sub(r'<div class="note" data-note="footnote" data-note-id="3".*?</div>', "", html, count=1, flags=re.S)
    events = _save_engine(tmp_path, html, docx_path).note_events
    assert events == [{"action": "delete_note", "detail": "Footnote * deleted"}]