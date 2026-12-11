"""Tests for distinguishing tool (S4c_TE / S4c_LE) vs human (S4c_<first_name>) tracked changes."""
from __future__ import annotations

import logging
import uuid
import zipfile
from types import SimpleNamespace
from lxml import etree

from docx import Document

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS}


def test_human_author_helper_and_stage_separation():
    from app.core.review_stages import human_author, initials_for, stage_of_author

    assert human_author(SimpleNamespace(first_name="Murali", username="murali.b")) == "S4c_Murali"
    assert human_author(SimpleNamespace(first_name=" Mary  Jane ", username="mj")) == "S4c_Mary_Jane"
    assert human_author(SimpleNamespace(first_name="", username="alex")) == "S4c_alex"
    assert human_author(SimpleNamespace(first_name="S4c_Jane", username="jane")) == "S4c_Jane"
    assert human_author(None) == "S4c_User"

    assert stage_of_author("S4c_Murali") is None
    assert stage_of_author("S4c_TE") == "te"
    assert stage_of_author("S4c_LE") == "le"
    assert initials_for("S4c_Murali") == "SM"


def test_save_author_uses_human_author_fallback_on_te_and_le():
    from app.routers.api_v2 import _save_author

    viewer = SimpleNamespace(first_name="Murali", username="murali.b")
    assert _save_author("te", viewer) == "S4c_Murali"
    assert _save_author("le", viewer) == "S4c_Murali"
    assert _save_author("tagging", viewer) == "S4c_tagging"
    assert _save_author("reference", viewer) == "S4c_Reference"


def test_fixer_stamps_s4c_te_instead_of_ai_consistency_checker(tmp_path):
    from app.processing.manuscript_core.fixer import apply_fixes_targeted

    src = tmp_path / "in.docx"
    out = tmp_path / "out.docx"
    doc = Document()
    doc.add_paragraph("Approximately 25 percent of patients improved.")
    doc.save(src)

    apply_fixes_targeted(
        src,
        out,
        [
            {
                "para_index": 0,
                "match_start": 14,
                "surface": "25 percent",
                "replacement": "25%",
                "source": "body",
                "region": "body",
                "rule_id": "pct_symbol",
            }
        ],
    )

    with zipfile.ZipFile(out) as z:
        root = etree.fromstring(z.read("word/document.xml"))

    dels = root.findall(".//w:del", NS)
    ins = root.findall(".//w:ins", NS)
    assert dels and ins
    assert all(d.get(f"{{{W_NS}}}author") == "S4c_TE" for d in dels)
    assert all(i.get(f"{{{W_NS}}}author") == "S4c_TE" for i in ins)


def test_delta_roundtrip_preserves_mixed_tool_human_and_original_authors(tmp_path):
    from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
    from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine

    docx_path = tmp_path / "sample.docx"
    doc = Document()
    doc.add_paragraph("25 percent of data was reviewed.")
    doc.save(docx_path)

    # Generate run-anchored XHTML first (same flow as editor load)
    initial_html = DocxToXhtmlRunsEngine().convert(str(docx_path), file_id=1)
    edited_html = initial_html.replace(
        "25 percent",
        '<del class="tc-delete" data-author="S4c_TE">25 percent</del>'
        '<ins class="tc-insert" data-author="S4c_TE">25%</ins>',
        1,
    ).replace(
        "data was",
        '<del class="tc-delete" data-author="S4c_LE">data was</del>'
        '<ins class="tc-insert" data-author="S4c_LE">data were</ins>',
        1,
    ).replace(
        "reviewed.",
        'reviewed<ins class="tc-insert" data-author="S4c_Murali"> carefully</ins>.',
        1,
    )

    html_path = tmp_path / "edited.html"
    html_path.write_text(edited_html, encoding="utf-8")

    XhtmlToDocxDeltaEngine().convert(str(html_path), str(docx_path), username="S4c_Murali")

    with zipfile.ZipFile(docx_path) as z:
        root = etree.fromstring(z.read("word/document.xml"))

    ins_authors = {
        "".join(i.itertext()): i.get(f"{{{W_NS}}}author")
        for i in root.findall(".//w:ins", NS)
    }
    del_authors = {
        "".join(d.itertext()): d.get(f"{{{W_NS}}}author")
        for d in root.findall(".//w:del", NS)
    }
    assert ins_authors["25%"] == "S4c_TE"
    assert del_authors["25 percent"] == "S4c_TE"
    assert ins_authors["data were"] == "S4c_LE"
    assert del_authors["data was"] == "S4c_LE"
    assert ins_authors[" carefully"] == "S4c_Murali"

    # Reload into XHTML and confirm data-author survives
    reloaded = DocxToXhtmlRunsEngine().convert(str(docx_path), file_id=1)
    assert 'data-author="S4c_TE"' in reloaded
    assert 'data-author="S4c_LE"' in reloaded
    assert 'data-author="S4c_Murali"' in reloaded
