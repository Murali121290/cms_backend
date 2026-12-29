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
    questions = [p for p in paras if "Question number" in "".join(t.text or "" for t in p.iter(W + "t"))]
    for p in questions:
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


def _rewrite(path, fn):
    with zipfile.ZipFile(path) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    root = etree.fromstring(parts["word/document.xml"])
    fn(root.find(W + "body"))
    parts["word/document.xml"] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)


def _para_text(p):
    return "".join(t.text or "" for t in p.iter(W + "t"))


def test_content_controls_and_top_level_bookmarks_are_kept(tmp_path):
    """Complete-book files: a block content control (sdt) and bookmarks right in the body."""
    src = str(tmp_path / "book.docx")
    doc = Document()
    doc.add_paragraph("CONTENTS")
    doc.add_paragraph("Chapter one ........ 1")
    doc.add_paragraph("REVIEW QUESTIONS")
    for q in range(1, 4):
        doc.add_paragraph(f"{q}. Question number {q} about the patient assessment findings?")
    doc.add_paragraph("REFERENCES")
    doc.add_paragraph("TABLE 8.1 CAPTION FOR THE FIRST TABLE")
    doc.add_table(rows=1, cols=2).cell(0, 0).text = "cell text"
    doc.save(src)

    def build(body):
        paras = [p for p in body if p.tag == W + "p"]
        sdt = etree.Element(W + "sdt")
        etree.SubElement(etree.SubElement(sdt, W + "sdtPr"), W + "alias").set(W + "val", "Table of Contents")
        content = etree.SubElement(sdt, W + "sdtContent")
        paras[0].addprevious(sdt)
        content.append(paras[0])
        content.append(paras[1])
        empty = etree.Element(W + "sdt")  # a content control with no paragraph
        etree.SubElement(empty, W + "sdtPr")
        etree.SubElement(empty, W + "sdtContent")
        sdt.addnext(empty)
        refs = next(p for p in paras if _para_text(p) == "REFERENCES")
        bs = etree.Element(W + "bookmarkStart")
        bs.set(W + "id", "900")
        bs.set(W + "name", "_Ref_refs")
        be = etree.Element(W + "bookmarkEnd")
        be.set(W + "id", "900")
        refs.addprevious(bs)
        refs.addnext(be)
    _rewrite(src, build)

    html = str(tmp_path / "book.html")
    with open(html, "w", encoding="utf-8") as f:
        f.write(DocxToXhtmlRunsEngine().convert(src))
    broken = str(tmp_path / "broken.docx")
    _damage(src, broken)
    assert len(duplicate_count(broken, html)["extra"]) == 3

    out = str(tmp_path / "repaired.docx")
    res = repair_docx_from_html(broken, html, out)
    assert res.ok and res.written, res
    assert res.dropped_stale == 3 and not res.lost and not res.unmatched_html
    body = etree.fromstring(zipfile.ZipFile(out).read("word/document.xml")).find(W + "body")
    sdts = body.findall(W + "sdt")
    assert len(sdts) == 2
    assert [_para_text(p) for p in sdts[0].iter(W + "p")] == ["CONTENTS", "Chapter one ........ 1"]
    assert [b.get(W + "name") for b in body.iter(W + "bookmarkStart")].count("_Ref_refs") == 1
    assert [_para_text(p) for p in body if p.tag == W + "p"].count(
        "1. Question number 1 about the patient assessment findings?") == 1
    assert all(ok for _, ok, _ in verify_against_html(out, html))
    Document(out)


def test_empty_editor_line_without_a_docx_paragraph_does_not_block(tmp_path):
    src, html = _chapter(tmp_path)
    text = open(html, encoding="utf-8").read()
    text = text.replace("<p", "<p><br></p><p", 1)  # the editor added an empty line at the top
    with open(html, "w", encoding="utf-8") as f:
        f.write(text)
    broken = str(tmp_path / "broken.docx")
    _damage(src, broken)
    res = repair_docx_from_html(broken, html, str(tmp_path / "out.docx"))
    assert res.ok and res.written, res
    assert not res.unmatched_html


def test_stale_copy_in_a_hidden_merged_cell_is_cleared(tmp_path):
    """The old save could write a block into a merged-cell continuation the editor never shows."""
    src = str(tmp_path / "ch.docx")
    doc = Document()
    doc.add_paragraph("REVIEW QUESTIONS")
    for q in range(1, 4):
        doc.add_paragraph(f"{q}. Question number {q} about the patient assessment findings?")
    doc.add_paragraph("TABLE 8.1 CAPTION FOR THE FIRST TABLE")
    t = doc.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "Prostatitis"
    t.cell(1, 0).text = "Rectal prolapse"
    t.cell(0, 1).merge(t.cell(1, 1)).text = "Inflammation or infection of the prostate gland."
    doc.add_paragraph("BPH, benign prostatic hypertrophy; DRE, digital rectal examination.")
    doc.save(src)
    html = str(tmp_path / "ch.html")
    with open(html, "w", encoding="utf-8") as f:
        f.write(DocxToXhtmlRunsEngine().convert(src))

    broken = str(tmp_path / "broken.docx")
    _damage(src, broken)

    def into_hidden_cell(body):
        note = next(p for p in body if p.tag == W + "p" and _para_text(p).startswith("BPH"))
        cont = [tc for tc in body.iter(W + "tc")
                if tc.find(W + "tcPr/" + W + "vMerge") is not None
                and tc.find(W + "tcPr/" + W + "vMerge").get(W + "val") != "restart"][0]
        for p in cont.findall(W + "p"):
            cont.remove(p)
        cont.append(copy.deepcopy(note))
    _rewrite(broken, into_hidden_cell)

    out = str(tmp_path / "repaired.docx")
    res = repair_docx_from_html(broken, html, out)
    assert res.ok and res.written, res
    assert res.cleared_merged_cells == 1
    body = etree.fromstring(zipfile.ZipFile(out).read("word/document.xml")).find(W + "body")
    assert sum(_para_text(p).startswith("BPH") for p in body.iter(W + "p")) == 1
    assert all(ok for _, ok, _ in verify_against_html(out, html))


def test_save_guard_refuses_a_write_that_duplicates_and_keeps_the_old_docx(tmp_path):
    import pytest
    from app.processing.docx_duplicate_repair import DuplicateWriteError, guarded_convert

    src, html = _chapter(tmp_path)
    before = open(src, "rb").read()
    with pytest.raises(DuplicateWriteError) as e:
        guarded_convert(lambda: _damage(src, src), src, html)  # a save that writes copies
    assert len(e.value.texts) == 3
    assert open(src, "rb").read() == before
    assert not (tmp_path / "ch.docx.presave").exists()


def test_save_guard_lets_a_normal_save_and_old_damage_through(tmp_path):
    from app.processing.docx_duplicate_repair import guarded_convert

    src, html = _chapter(tmp_path)
    _damage(src, src)  # damage from an older save, already in the file

    def edit():  # an ordinary save: change one word
        _rewrite(src, lambda body: next(t for t in body.iter(W + "t") if t.text == "REFERENCES")
                 .set("{http://www.w3.org/XML/1998/namespace}space", "preserve"))
    guarded_convert(edit, src, html)  # no exception
    assert not (tmp_path / "ch.docx.presave").exists()


def test_save_guard_restores_the_docx_when_the_save_crashes(tmp_path):
    import pytest
    from app.processing.docx_duplicate_repair import guarded_convert

    src, html = _chapter(tmp_path)
    before = open(src, "rb").read()

    def crash():
        open(src, "wb").write(b"half written")
        raise ValueError("engine failed")
    with pytest.raises(ValueError):
        guarded_convert(crash, src, html)
    assert open(src, "rb").read() == before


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
