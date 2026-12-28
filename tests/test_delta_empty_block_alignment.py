"""Delta save must not copy paragraphs into the wrong place because of empty blocks.

The editor turns the converter's <ol><ol><li> (a list starting at level 2) into
<ol><li><p></p></li></ol><ol><li>: an empty paragraph with no bookmark and no
data-para-idx. Matched by text, an empty block took the first empty paragraph
anywhere further down (a spacer between end tables); the cursor jumped there and
the blocks after it were written over the table captions, so the Review
Questions appeared twice in the DOCX. The save also reopens its cached HTML,
whose data-para-idx no longer fits the DOCX once a paragraph was added.
"""

import collections
import os
import re
import tempfile

import lxml.html
from docx import Document
from lxml import etree

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _build_chapter(path):
    doc = Document()
    doc.add_paragraph("REVIEW QUESTIONS")
    for q in (1, 2, 3):
        doc.add_paragraph(f"{q}. Question number {q} about the patient assessment?")
        for opt in "ABCD":
            doc.add_paragraph(f"{opt}. Answer option {opt} for question {q}.")
    doc.add_paragraph("REFERENCES")
    doc.add_paragraph("Author, A. (2024). Reference title one. Publisher.")
    for t in (1, 2, 3):
        doc.add_paragraph(f"TABLE 8.{t} CAPTION FOR TABLE NUMBER {t}")
        doc.add_paragraph("")  # spacer the editor shows as an empty paragraph
        table = doc.add_table(rows=2, cols=2)
        for r in range(2):
            for c in range(2):
                table.cell(r, c).text = f"Table {t} cell {r}-{c}"
        doc.add_paragraph(f"Source: table source note for table {t}.")
    doc.add_paragraph("BOX 8.1 Screening box title")
    doc.add_paragraph("")
    doc.add_paragraph("Box text paragraph explaining the screening scale.")
    doc.save(path)


def _final_texts(path):
    out = []
    for p in Document(path).element.body.iter(W + "p"):
        parts = []
        for el in p.iter(W + "t"):
            if any(a.tag == W + "del" for a in el.iterancestors()):
                continue
            parts.append(el.text or "")
        out.append(" ".join("".join(parts).split()))
    return out


def _with_editor_placeholders(html):
    """Insert the empty <li><p></p></li> the editor adds before each option list."""
    root = lxml.html.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", html))
    for p in list(root.iter("p")):
        if re.match(r"\d\. Question number", p.text_content().strip()):
            ol = etree.Element("ol", type="a")
            li = etree.SubElement(ol, "li")
            etree.SubElement(li, "p", {"class": "Normal", "data-style-label": "Normal"})
            p.addnext(ol)
    return root


def _save(root, docx_path):
    fd, html_path = tempfile.mkstemp(suffix=".html")
    os.close(fd)
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(etree.tostring(root, encoding="unicode", method="html"))
        XhtmlToDocxDeltaEngine().convert(html_path, docx_path, username="Tester")
    finally:
        os.remove(html_path)


def _dups(texts):
    c = collections.Counter(t for t in texts if t)
    return {t: n for t, n in c.items() if n > 1}


def test_editor_list_placeholders_add_nothing_and_move_nothing(tmp_path):
    docx_path = str(tmp_path / "ch.docx")
    _build_chapter(docx_path)
    before = _final_texts(docx_path)

    root = _with_editor_placeholders(DocxToXhtmlRunsEngine().convert(docx_path))
    _save(root, docx_path)

    after = _final_texts(docx_path)
    assert after == before
    assert not _dups(after)


def test_resave_from_cached_html_keeps_every_paragraph_in_place(tmp_path):
    docx_path = str(tmp_path / "ch.docx")
    _build_chapter(docx_path)
    before = _final_texts(docx_path)

    # Save 1: the user adds a paragraph near the top (shifts every later index).
    root = _with_editor_placeholders(DocxToXhtmlRunsEngine().convert(docx_path))
    first_q = next(p for p in root.iter("p") if p.text_content().startswith("1. Question"))
    new_p = etree.Element("p", {"class": "Normal", "data-style-label": "Normal"})
    ins = etree.SubElement(new_p, "ins", {"class": "tc-insert", "data-author": "Tester"})
    ins.text = "A new paragraph typed in the editor."
    first_q.addprevious(new_p)
    _save(root, docx_path)
    cached = etree.tostring(root, encoding="unicode", method="html")

    # Save 2: the editor reopens the cached HTML (old data-para-idx) and saves again.
    root2 = lxml.html.fromstring(cached)
    _save(root2, docx_path)

    after = _final_texts(docx_path)
    assert not _dups(after), _dups(after)
    expected = list(before)
    expected.insert(expected.index("1. Question number 1 about the patient assessment?"),
                    "A new paragraph typed in the editor.")
    assert after == expected
    # Captions still sit right before their tables.
    body = Document(docx_path).element.body
    for tbl in body.findall(W + "tbl"):
        prev = tbl.getprevious()
        while prev is not None and not "".join(t.text or "" for t in prev.iter(W + "t")).strip():
            prev = prev.getprevious()
        assert "CAPTION FOR TABLE" in "".join(t.text or "" for t in prev.iter(W + "t"))
