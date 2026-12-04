"""The review pages check and fix footnote / endnote text (Technical Review fixer)."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from notes_fixture import W, build_notes_docx, read_part  # noqa: E402

from app.processing.manuscript_core.extractor import extract_segments  # noqa: E402
from app.processing.manuscript_core.fixer import (  # noqa: E402
    apply_fixes_targeted, apply_fixes_to_docx, apply_te_highlights_to_docx,
)


def _seg(segments, source, para_index):
    return next(s for s in segments if s.source == source and s.para_index == para_index)


def test_note_segment_keeps_paragraphs_apart(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    segs = extract_segments(Path(p), 0, "ch")
    two = _seg(segs, "footnote", 10002)
    assert "example.org\nSecond paragraph of note two." in two.text   # not glued together
    assert _seg(segs, "endnote", 20001).text == "First endnote."


def test_targeted_fix_lands_in_the_right_note_paragraph(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    segs = extract_segments(Path(p), 0, "ch")
    two = _seg(segs, "footnote", 10002)
    start = two.text.index("paragraph")
    out = tmp_path / "out.docx"
    apply_fixes_targeted(Path(p), out, [{
        "para_index": 10002, "match_start": start, "surface": "paragraph", "replacement": "para",
        "source": "footnote", "region": "body",
    }])
    fn = read_part(str(out), "word/footnotes.xml")
    assert re.search(r"<w:delText[^>]*>paragraph</w:delText>", fn)
    assert re.search(r"<w:t[^>]*>para</w:t>", fn)
    assert "<w:del " not in read_part(str(out), "word/document.xml")


def test_body_fix_never_lands_in_a_note(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    out = tmp_path / "out.docx"
    # body paragraph 1 is "First note here"; footnotes.xml paragraph 1 must stay untouched
    apply_fixes_targeted(Path(p), out, [{
        "para_index": 1, "match_start": 0, "surface": "First", "replacement": "1st",
        "source": "body", "region": "body",
    }, {
        "para_index": 3, "match_start": 0, "surface": "Smith", "replacement": "SMITH",
        "source": "body", "region": "body",
    }])
    assert "<w:del " not in read_part(str(out), "word/footnotes.xml")


def test_bulk_fix_applies_inside_notes(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    out = tmp_path / "out.docx"
    apply_fixes_to_docx(Path(p), out, [{"pattern": re.compile(r"\bendnote\b"), "replacement": "end note",
                                        "rule_id": "t1", "region": "body"}])
    en = read_part(str(out), "word/endnotes.xml")
    assert re.search(r"<w:delText[^>]*>endnote</w:delText>", en)


def test_language_review_reads_and_edits_note_paragraphs(tmp_path):
    from app.processing import word_notes
    from app.processing.language_editing import docx_io
    p = build_notes_docx(str(tmp_path / "n.docx"))
    doc, paras = docx_io.read_paragraphs(p)
    idx = word_notes.note_para_index("footnote", 2, 1)
    text = dict(paras)[idx]
    assert text.startswith("Second paragraph of note two")
    assert word_notes.note_para_index("endnote", 1, 0) in dict(paras)
    assert all(i < 10_000_000 for i, t in paras if "note here" in t)  # body stays body
    para = docx_io.paragraph_at(doc, idx)
    start = text.index("paragraph")
    docx_io.apply_tracked_change(para, start=start, end=start + len("paragraph"), new_text="para", author="S4c_LE")
    out = str(tmp_path / "le.docx")
    doc.save(out)
    fn = read_part(out, "word/footnotes.xml")
    assert re.search(r'<w:del [^>]*w:author="S4c_LE"', fn)
    assert re.search(r"<w:delText[^>]*>paragraph</w:delText>", fn)
    assert "S4c_LE" not in read_part(out, "word/document.xml")


def test_reference_validation_checks_citations_in_notes(tmp_path):
    from docx import Document
    from app.processing import word_notes
    from app.processing.legacy.validation_core import CitationProcessor
    p = build_notes_docx(str(tmp_path / "n.docx"))
    doc = Document(p)
    note = word_notes.find_note(doc, "footnote", 1)
    para = word_notes.note_paragraph(note.findall(f"{{{W}}}p")[0], word_notes.notes_part(doc, "footnote"))
    para.add_run(" See (Jones, 2019) and (Brown, 2018).")
    for t in ("<ref-open>", "Brown, A. (2018). A title. Journal of Things, 1, 2-3.", "<ref-close>"):
        doc.add_paragraph(t)
    doc.save(p)

    proc = CitationProcessor(p)
    proc.run()
    idx = word_notes.note_para_index("footnote", 1, 0)
    missing = [i for i in proc._issues if i["type"] == "missing"]
    assert any(i["para_idx"] == idx and "Jones" in i["raw"] for i in missing)
    assert not any("Brown" in i["raw"] for i in missing)
    out = str(tmp_path / "rv.docx")
    proc.save(out)
    assert "Jones" in read_part(out, "word/footnotes.xml")


def test_structuring_cross_reference_styles_text_in_notes(tmp_path):
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from app.processing import word_notes
    from app.utils.utils.structuring_lib.styler import _split_cross_reference_runs
    p = build_notes_docx(str(tmp_path / "n.docx"))
    doc = Document(p)
    doc.styles.add_style("xref-fig", WD_STYLE_TYPE.CHARACTER)
    paras = [pp for _i, pp, kind, nid in word_notes.iter_note_paragraphs(doc) if kind == "footnote" and nid == "3"]
    paras[0].add_run(" See Figure 2.")
    _split_cross_reference_runs(paras[0], re.compile(r"Figure \d+"), "xref-fig")
    out = str(tmp_path / "st.docx")
    doc.save(out)
    fn = read_part(out, "word/footnotes.xml")
    assert re.search(r'<w:rStyle w:val="xref-fig"/></w:rPr><w:t[^>]*>Figure 2</w:t>', fn)
    assert fn.count('<w:pStyle w:val="FootnoteText"/>') == 6   # notes keep their style
    assert "<w:footnoteRef/>" in fn


def test_editor_html_gives_note_paragraphs_their_index(tmp_path):
    from app.processing import word_notes
    from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
    p = build_notes_docx(str(tmp_path / "n.docx"))
    html = DocxToXhtmlRunsEngine().convert(p)
    assert f'data-para-idx="{word_notes.note_para_index("footnote", 2, 1)}"' in html
    assert word_notes.parse_note_para_index(20_001_000) == ("endnote", "1", 0)
    assert word_notes.parse_note_para_index(42) is None


def test_highlight_without_replacement_reaches_notes(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    out = str(tmp_path / "hl.docx")
    apply_te_highlights_to_docx(p, out, [{"pattern": re.compile(r"starred"), "region": "body"}])
    assert "w:highlight" in read_part(out, "word/footnotes.xml")
