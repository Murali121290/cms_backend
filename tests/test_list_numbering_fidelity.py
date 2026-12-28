"""The editor shows numbers and bullets exactly as Word does.

* Word autonumbering (numPr on the paragraph or its style) -> a real <ol>/<ul>,
  opening at the number Word shows (a list continued after other paragraphs).
* A number or bullet typed as text ("1.", "•") -> a plain paragraph, text kept.
  Style-name guesses ("-NL-", "LL2", "-BL") used to wrap these in an HTML list,
  and the editor CSS added a counter/bullet too: "1. 1. ..." in the editor.
"""

import re

from docx import Document

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine


def _body(html):
    return html[html.index("<body"):]


def test_typed_numbers_and_bullets_stay_text_without_html_list(tmp_path):
    path = str(tmp_path / "typed.docx")
    doc = Document()
    for name in ("RQ-NL-FIRST", "RQ-LL2-MID", "BL-FIRST", "OBJ-NL-MID", "NumberList"):
        doc.styles.add_style(name, 1)
    doc.add_paragraph("1.\tMr. Hart is on the unit.", style="RQ-NL-FIRST")
    doc.add_paragraph("Heberden nodes present", style="RQ-LL2-MID")
    doc.add_paragraph("•\tCannabis, caffeine", style="BL-FIRST")
    doc.add_paragraph("1\tIdentify health promotion", style="OBJ-NL-MID")
    doc.add_paragraph("2. Typed number", style="NumberList")
    doc.save(path)

    body = _body(DocxToXhtmlRunsEngine().convert(path))
    assert "<ol" not in body and "<ul" not in body and "<li" not in body
    text = re.sub(r"<[^>]+>", "", body)
    for typed in ("1.\tMr. Hart", "•\tCannabis", "1\tIdentify", "2. Typed number"):
        assert typed in text


def test_word_autonumbering_is_a_list_with_words_numbers(tmp_path):
    path = str(tmp_path / "auto.docx")
    doc = Document()
    # python-docx's "List Number" style carries Word numbering (numPr in the style)
    doc.add_paragraph("First step", style="List Number")
    doc.add_paragraph("Second step", style="List Number")
    doc.add_paragraph("A note between the steps.")
    doc.add_paragraph("Third step", style="List Number")
    doc.save(path)

    body = _body(DocxToXhtmlRunsEngine().convert(path))
    lists = re.findall(r"<ol\b[^>]*>", body)
    assert len(lists) == 2
    assert 'start="' not in lists[0]
    assert 'start="3"' in lists[1]  # Word continues the list: 3, not 1
    assert body.count("<li>") == 3


def test_numbering_switched_off_is_not_a_list(tmp_path):
    from docx.oxml import parse_xml

    path = str(tmp_path / "off.docx")
    doc = Document()
    p = doc.add_paragraph("Not numbered", style="List Number")
    p._p.get_or_add_pPr().append(parse_xml(
        '<w:numPr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:ilvl w:val="0"/><w:numId w:val="0"/></w:numPr>'))
    doc.save(path)
    body = _body(DocxToXhtmlRunsEngine().convert(path))
    assert "<ol" not in body and "<li" not in body
