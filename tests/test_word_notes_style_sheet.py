"""Footnote / endnote numbering in the Editorial Style Sheet: export, import, customer sheets, applied to files."""
from __future__ import annotations

import io
import os
import sys

import docx

sys.path.insert(0, os.path.dirname(__file__))
from notes_fixture import build_notes_docx, read_part  # noqa: E402

from app.processing import word_notes  # noqa: E402
from app.services import stylesheet_docx_export as exp  # noqa: E402
from app.services import stylesheet_docx_import as imp  # noqa: E402

NN = {"footnote": {"num_fmt": "chicago", "num_restart": "eachPage"}}


def _data(nn=None) -> dict:
    profile = {"book_type": "textbook"}
    if nn:
        profile["note_numbering"] = nn
    return {"id": 4, "name": "Notes", "content_hash": "h", "ce_rules": {}, "style_profile": profile}


def _units_row(d):
    t = next(t for t in d.tables if imp._table_key(t) == exp.CAP_UNITS)
    return next(r for r in t.rows if r.cells[0].text == exp.NOTE_NUMBERING_LABEL)


def _save(d) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_row_is_exported_and_reads_back_without_changes():
    data = _data(NN)
    content = exp.build_style_sheet_docx(data, {})
    row = _units_row(docx.Document(io.BytesIO(content)))
    assert row.cells[1].text == "Footnotes: *, †, ‡ (restart each page)"
    assert imp.preview_docx_changes(content, data)["changes"] == []
    assert _units_row(docx.Document(io.BytesIO(exp.build_style_sheet_docx(_data(), {})))).cells[1].text == "—"


def test_edited_row_becomes_a_setting_change():
    data = _data(NN)
    d = docx.Document(io.BytesIO(exp.build_style_sheet_docx(data, {})))
    _units_row(d).cells[1].paragraphs[0].runs[0].text = "Footnotes: a, b, c (continuous); Endnotes: 1, 2, 3"
    result = imp.preview_docx_changes(_save(d), data)
    ch = next(c for c in result["changes"] if c["id"] == "setting:note_numbering")
    assert ch["after"] == "Footnotes: a, b, c (continuous); Endnotes: 1, 2, 3 (continuous)"
    _, profile, _ = imp.apply_docx_changes(data, result["changes"], [ch["id"]])
    assert profile["note_numbering"] == {"footnote": {"num_fmt": "lowerLetter", "num_restart": "continuous"},
                                         "endnote": {"num_fmt": "decimal"}}
    assert not any("Units and conventions" in w for w in result["warnings"])


def test_customer_sheet_row_is_matched():
    from app.processing.manuscript_core.parsers.lww_sheet import SpecRow, match_spec_rows
    rows = [SpecRow(section="Notes", label="Footnotes", house="Symbols (*, †), restart on each page", book_specific=""),
            SpecRow(section="Notes", label="Endnotes", house="Arabic numerals", book_specific="")]
    _, unresolved, profile = match_spec_rows(rows, "ama")
    assert profile["note_numbering"] == {"footnote": {"num_fmt": "chicago", "num_restart": "eachPage"},
                                         "endnote": {"num_fmt": "decimal"}}
    assert unresolved == []


def test_applied_once_to_a_file_with_notes(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    d = docx.Document(p)
    assert word_notes.apply_style_sheet_numbering(d, NN)
    d.save(p)
    assert '<w:numFmt w:val="chicago"/>' in read_part(p, "word/settings.xml")
    labels = word_notes.note_labels(docx.Document(p))
    assert labels[("footnote", "1")] == "*" and labels[("footnote", "2")] == "†"
    # the file now sets its own numbering: a later style sheet change does not overwrite it
    d = docx.Document(p)
    assert not word_notes.apply_style_sheet_numbering(d, {"footnote": {"num_fmt": "decimal"}})


def test_file_with_its_own_numbering_is_left_alone(tmp_path):
    p = build_notes_docx(str(tmp_path / "n.docx"))
    d = docx.Document(p)
    word_notes.set_note_properties(d, "endnote", num_fmt="upperRoman")
    assert word_notes.has_explicit_note_settings(d)
    assert not word_notes.apply_style_sheet_numbering(d, NN)
