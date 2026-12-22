"""DOCX → XHTML import: bulk-insertion artifact detection.

Field case: a DOCX was saved by a reviewer such that a mechanical wrap
produced hundreds of ``w:ins`` elements sharing the SAME (author,
timestamp-second) and covering essentially the entire body text. The
editor then rendered the whole document as one green underlined
insertion, even though the review sidebar showed only one legitimate
finding. No human workflow emits that shape — Word stamps a distinct
second per typing session, and a real wholesale rewrite would still
leave the pre-existing author's unchanged runs outside the w:ins.

The detector in ``app.processing.docx_to_xhtml_runs`` identifies the
signature (count ≥ 50 AND coverage ≥ 90 % of body text) and, on import,
unwraps those w:ins so the text renders as plain content. Genuine
revisions — w:del inside, w:ins with a different author/timestamp —
keep their revision marks. These tests lock in that invariant and
guard against regressions on normal files.
"""
from __future__ import annotations

import pytest

from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from lxml import etree

from app.processing.docx_to_xhtml_runs import (
    DocxToXhtmlRunsEngine,
    _detect_bulk_insert_signatures,
    _BULK_INS_MIN_COUNT,
    unwrap_bulk_insertions_in_doc,
)


def _add_ins_run(para, text: str, author: str, date: str, wid: int) -> None:
    """Append a <w:ins><w:r><w:t>text</w:t></w:r></w:ins> block to para."""
    ins = OxmlElement("w:ins")
    ins.set(qn("w:id"), str(wid))
    ins.set(qn("w:author"), author)
    ins.set(qn("w:date"), date)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    r.append(t)
    ins.append(r)
    para._p.append(ins)


def _add_plain_run(para, text: str) -> None:
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    r.append(t)
    para._p.append(r)


def _add_del_run(para, text: str, author: str, date: str, wid: int) -> None:
    d = OxmlElement("w:del")
    d.set(qn("w:id"), str(wid))
    d.set(qn("w:author"), author)
    d.set(qn("w:date"), date)
    r = OxmlElement("w:r")
    dt = OxmlElement("w:delText")
    dt.text = text
    r.append(dt)
    d.append(r)
    para._p.append(d)


def _build_bulk_doc() -> Document:
    """Many w:ins with the SAME (author, date) covering 100 % of text."""
    doc = Document()
    for i in range(_BULK_INS_MIN_COUNT + 10):
        p = doc.add_paragraph()
        p._p.remove(p._p.find(qn("w:pPr"))) if p._p.find(qn("w:pPr")) is not None else None
        _add_ins_run(p, f"body text paragraph {i}", "Bulk Author", "2026-01-01T00:00:00Z", i)
    return doc


def _build_normal_doc_with_small_ins() -> Document:
    """Realistic editing: plain body + a few short legitimate w:ins."""
    doc = Document()
    for i in range(30):
        p = doc.add_paragraph()
        _add_plain_run(p, f"body paragraph {i} with plenty of regular unmarked prose. " * 4)
    # Three small insertions by one author at one timestamp — still well
    # under the signature threshold.
    tail = doc.add_paragraph()
    _add_plain_run(tail, "Prefix text.")
    _add_ins_run(tail, " inserted.", "Reviewer A", "2026-01-01T00:00:00Z", 1)
    return doc


def test_detector_fires_on_bulk_wrap():
    doc = _build_bulk_doc()
    sigs = _detect_bulk_insert_signatures(doc)
    assert sigs == {("Bulk Author", "2026-01-01T00:00:00Z")}, sigs


def test_detector_silent_on_normal_edits():
    doc = _build_normal_doc_with_small_ins()
    sigs = _detect_bulk_insert_signatures(doc)
    assert sigs == set(), f"detector should not fire on light editing: {sigs}"


def test_import_unwraps_bulk_ins_and_preserves_text():
    """The HTML output must contain no <ins> wrappers for bulk signatures,
    but every character of the body text must still be present."""
    doc = _build_bulk_doc()
    # Round-trip via a saved-and-reopened path to exercise the engine
    # exactly as production does.
    import io
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    # DocxToXhtmlRunsEngine.convert takes a path; dump to a temp file.
    import tempfile, os
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as fh:
        fh.write(buf.getvalue())
        tmp_path = fh.name
    try:
        html = DocxToXhtmlRunsEngine().convert(tmp_path)
    finally:
        os.unlink(tmp_path)

    assert html.count("<ins ") == 0, "bulk-wrap w:ins must be unwrapped on import"
    # Each paragraph's body text survives.
    assert "body text paragraph 0" in html
    assert f"body text paragraph {_BULK_INS_MIN_COUNT + 9}" in html


def test_import_preserves_genuine_ins_and_del_alongside_bulk():
    """Mix a bulk signature with a DIFFERENT-author w:ins and a w:del.
    Only the bulk signature should be unwrapped; the genuine revisions stay."""
    doc = _build_bulk_doc()
    # Append one paragraph with a non-bulk w:ins and a w:del.
    extra = doc.add_paragraph()
    _add_plain_run(extra, "surrounding ")
    _add_ins_run(extra, "legit-ins", "Other Author", "2026-06-15T12:00:00Z", 9001)
    _add_del_run(extra, "legit-del", "Other Author", "2026-06-15T12:00:00Z", 9002)

    import io, tempfile, os
    buf = io.BytesIO(); doc.save(buf); buf.seek(0)
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as fh:
        fh.write(buf.getvalue()); tmp_path = fh.name
    try:
        html = DocxToXhtmlRunsEngine().convert(tmp_path)
    finally:
        os.unlink(tmp_path)

    # Bulk ins gone; exactly one genuine <ins> and one <del> remain.
    assert html.count("<ins ") == 1, html
    assert html.count("<del ") == 1, html
    assert "legit-ins" in html
    assert "legit-del" in html
    assert 'data-author="Other Author"' in html
    assert 'data-author="Bulk Author"' not in html


def test_unwrap_in_place_removes_only_bulk_signatures():
    """The in-place unwrap helper (used by the delta save path) must
    remove only bulk-signature w:ins and leave genuine revisions in
    place. Run against the bulk doc + one extra non-bulk w:ins + one
    w:del, same shape as the live pipeline sees."""
    doc = _build_bulk_doc()
    extra = doc.add_paragraph()
    _add_plain_run(extra, "prefix ")
    _add_ins_run(extra, "legit", "Other", "2026-06-15T12:00:00Z", 9001)
    _add_del_run(extra, "legit-del", "Other", "2026-06-15T12:00:00Z", 9002)

    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    before_ins = len(doc.element.body.findall(f".//{qn('w:ins')}"))
    before_del = len(doc.element.body.findall(f".//{qn('w:del')}"))
    assert before_ins == _BULK_INS_MIN_COUNT + 10 + 1
    assert before_del == 1

    removed = unwrap_bulk_insertions_in_doc(doc)
    assert removed == _BULK_INS_MIN_COUNT + 10

    after_ins = doc.element.body.findall(f".//{qn('w:ins')}")
    after_del = doc.element.body.findall(f".//{qn('w:del')}")
    assert len(after_ins) == 1, [e.get(qn('w:author')) for e in after_ins]
    assert after_ins[0].get(qn("w:author")) == "Other"
    assert len(after_del) == 1
    # Body text of every bulk paragraph still present
    body_text = "".join(doc.element.body.itertext())
    assert "body text paragraph 0" in body_text
    assert "prefix" in body_text


def test_unwrap_no_op_when_no_bulk_signature():
    doc = _build_normal_doc_with_small_ins()
    removed = unwrap_bulk_insertions_in_doc(doc)
    assert removed == 0
    from docx.oxml.ns import qn
    assert len(doc.element.body.findall(f".//{qn('w:ins')}")) == 1


def test_normal_docs_get_zero_signature_hits():
    """A file with no bulk signature must come out exactly as before —
    the pre-fix tests covering the ins/del emission paths still hold."""
    doc = _build_normal_doc_with_small_ins()
    import io, tempfile, os
    buf = io.BytesIO(); doc.save(buf); buf.seek(0)
    with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as fh:
        fh.write(buf.getvalue()); tmp_path = fh.name
    try:
        html = DocxToXhtmlRunsEngine().convert(tmp_path)
    finally:
        os.unlink(tmp_path)

    # Small legitimate insertion is still rendered as <ins>.
    assert html.count("<ins ") == 1
    assert "inserted." in html
