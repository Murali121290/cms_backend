"""Repair of DOCX files the old delta save filled with duplicated text.

The damaged file holds stale copies of paragraphs next to the edited ones (the
old save wrote blocks over other paragraphs and inserted them again). The editor
HTML of the last save decides what the document is: the repair keeps the copy
carrying the edits, drops the stale ones and keeps everything else as it is.
"""

import copy
import re
import zipfile

from docx import Document
from lxml import etree

from app.processing.docx_duplicate_repair import (
    duplicate_count,
    repair_docx_from_html,
    verify_against_html,
)
from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _texts(path):
    body = etree.fromstring(zipfile.ZipFile(path).read("word/document.xml")).find(W + "body")
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in body if p.tag == W + "p"]


def _chapter(tmp_path):
    src = str(tmp_path / "ch.docx")
    doc = Document()
    doc.add_paragraph("REVIEW QUESTIONS")
    for q in range(1, 4):
        doc.add_paragraph(f"{q}. Question number {q} about the patient assessment findings?")
    doc.add_paragraph("REFERENCES")
    doc.add_paragraph("Author, A. (2024). A reference title for the chapter. Publisher.")
    doc.add_paragraph("TABLE 8.1 CAPTION FOR THE FIRST TABLE")
    doc.add_table(rows=1, cols=2).cell(0, 0).text = "cell text"
    doc.save(src)
    html_path = str(tmp_path / "ch.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(DocxToXhtmlRunsEngine().convert(src))
    return src, html_path


def _damage(src, out):
    """What the old save did: copies of the questions again before the table caption."""
    with zipfile.ZipFile(src) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    root = etree.fromstring(parts["word/document.xml"])
    body = root.find(W + "body")
    paras = [p for p in body if p.tag == W + "p"]
    caption = next(p for p in paras if "TABLE 8.1" in "".join(t.text or "" for t in p.iter(W + "t")))
    for p in paras[1:4]:
        caption.addprevious(copy.deepcopy(p))
    caption.addprevious(etree.Element(W + "p"))  # and a stray empty paragraph
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)


def test_repair_drops_stale_copies_and_matches_the_html(tmp_path):
    src, html = _chapter(tmp_path)
    clean = _texts(src)
    broken = str(tmp_path / "broken.docx")
    _damage(src, broken)
    assert len(duplicate_count(broken, html)["extra"]) == 3

    out = str(tmp_path / "repaired.docx")
    res = repair_docx_from_html(broken, html, out)
    assert res.ok and res.written, res
    assert res.dropped_stale == 3 and not res.lost and not res.unmatched_html
    assert _texts(out) == clean
    assert not duplicate_count(out, html)["extra"]
    assert all(ok for _, ok, _ in verify_against_html(out, html))
    Document(out)  # opens


def test_clean_file_is_left_alone(tmp_path):
    src, html = _chapter(tmp_path)
    res = repair_docx_from_html(src, html, str(tmp_path / "out.docx"))
    assert res.ok and not res.written
    assert re.search("no duplicates", res.reason)


def test_text_found_only_in_the_docx_is_never_dropped(tmp_path):
    """HTML that does not describe the DOCX (stale or wrong file): refuse, write nothing."""
    src, html = _chapter(tmp_path)
    doc = Document(src)
    doc.add_paragraph("A paragraph that exists only in the DOCX, nowhere in the editor HTML.")
    doc.save(src)
    broken = str(tmp_path / "broken.docx")
    _damage(src, broken)
    res = repair_docx_from_html(broken, html, str(tmp_path / "out.docx"))
    assert not res.written and res.lost
