"""A delta save must keep the document's own formatting.

Publisher styles are often cancelled by direct formatting (a 50pt white chapter
style shown as Times New Roman 12 black). The save used to rebuild every run
from the few CSS properties the editor shows, so that direct formatting was lost
and the publisher style came through; page breaks inside paragraphs vanished.
Now a run is rebuilt from the original rPr (data-rpr) plus the user's changes,
and break-only paragraphs round-trip as page-break blocks.
"""

import os
import re
import tempfile

import lxml.html
from docx import Document
from docx.enum.text import WD_BREAK, WD_COLOR_INDEX
from docx.shared import Pt, RGBColor
from lxml import etree

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_VOLATILE = re.compile(r'\s(?:w:rsid\w*|w14:\w+)="[^"]*"')


def _build(path):
    doc = Document()
    st = doc.styles.add_style("PubHead", 1)
    st.font.size = Pt(50)
    st.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    st.font.name = "Arial"
    p = doc.add_paragraph(style="PubHead")
    r = p.add_run("Chapter Title")
    r.font.size = Pt(12)
    r.font.name = "Times New Roman"
    r.font.color.rgb = RGBColor(0, 0, 0)
    p = doc.add_paragraph()
    for text, bold, mark in (("Plain start ", False, False), ("bold middle", True, False),
                             (" marked end", False, True)):
        run = p.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        run.bold = bold or None
        if mark:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.add_paragraph("After the break.")
    doc.save(path)


def _body(path):
    return Document(path).element.body


def _run_props(path):
    """Per paragraph: (text, canonical rPr) of every run that shows text or a break."""
    out = []
    for p in _body(path).iter(W + "p"):
        runs = []
        for r in p.iter(W + "r"):
            text = "".join(t.text or "" for t in r.iter(W + "t"))
            brk = [b.get(W + "type") for b in r.iter(W + "br")]
            if not text and not brk:
                continue
            rpr = r.find(W + "rPr")
            xml = "" if rpr is None else _VOLATILE.sub("", etree.tostring(rpr, encoding="unicode"))
            runs.append((text, tuple(brk), xml))
        out.append(runs)
    return out


def _page_breaks(path):
    return sum(1 for b in _body(path).iter(W + "br") if b.get(W + "type") == "page")


def _save(html, docx_path):
    fd, html_path = tempfile.mkstemp(suffix=".html")
    os.close(fd)
    try:
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html)
        XhtmlToDocxDeltaEngine().convert(html_path, docx_path, username="Tester")
    finally:
        os.remove(html_path)


def _run_rpr_with_text(path, needle):
    for r in _body(path).iter(W + "r"):
        if needle in "".join(t.text or "" for t in r.iter(W + "t")):
            return r.find(W + "rPr")
    raise AssertionError(f"no run with {needle!r}")


def test_no_edit_save_keeps_every_run_and_the_page_break(tmp_path):
    src = str(tmp_path / "ch.docx")
    _build(src)
    before = _run_props(src)
    for _ in range(2):  # the second save must not drift either
        _save(DocxToXhtmlRunsEngine().convert(src), src)
        assert _run_props(src) == before
        assert _page_breaks(src) == 1


def test_editing_text_keeps_the_run_font(tmp_path):
    src = str(tmp_path / "ch.docx")
    _build(src)
    root = lxml.html.fromstring(DocxToXhtmlRunsEngine().convert(src))
    span = next(s for s in root.iter("span") if s.get("data-run") and s.text == "Plain start ")
    span.text = "Plain start, now longer "
    strong = next(root.iter("strong"))  # un-bold "bold middle"
    strong.drop_tag()
    _save(lxml.html.tostring(root, encoding="unicode"), src)

    rpr = _run_rpr_with_text(src, "now longer")
    assert rpr is not None
    fonts = rpr.find(W + "rFonts")
    assert fonts is not None and fonts.get(W + "ascii") == "Times New Roman"
    assert rpr.find(W + "sz").get(W + "val") == "24"

    rpr = _run_rpr_with_text(src, "bold middle")
    b = rpr.find(W + "b")
    assert b is None or b.get(W + "val") in ("0", "false")
    assert rpr.find(W + "rFonts").get(W + "ascii") == "Times New Roman"

    # the chapter title still cancels the 50pt white publisher style
    title = _run_rpr_with_text(src, "Chapter Title")
    assert title.find(W + "sz").get(W + "val") == "24"
    assert title.find(W + "color").get(W + "val") == "000000"
    assert _page_breaks(src) == 1


def test_html_from_before_page_break_blocks_keeps_the_break(tmp_path):
    """Cached editor HTML showed the break-only paragraph as an empty <p>."""
    src = str(tmp_path / "ch.docx")
    _build(src)
    html = DocxToXhtmlRunsEngine().convert(src)
    html = html.replace('<div class="page-break" data-type="page-break"><span>Page Break</span></div>',
                        '<p class="Normal" data-para-idx="2"></p>')
    _save(html, src)
    assert _page_breaks(src) == 1


def test_page_break_added_in_editor_is_written_once(tmp_path):
    src = str(tmp_path / "ch.docx")
    _build(src)
    root = lxml.html.fromstring(DocxToXhtmlRunsEngine().convert(src))
    first = next(root.iter("p"))
    brk = lxml.html.fromstring('<div class="page-break" data-type="page-break"><span>Page Break</span></div>')
    first.addnext(brk)
    _save(lxml.html.tostring(root, encoding="unicode"), src)
    assert _page_breaks(src) == 2
    paras = list(_body(src).iter(W + "p"))
    texts = ["".join(t.text or "" for t in p.iter(W + "t")) for p in paras]
    breaks = [i for i, p in enumerate(paras)
              if any(b.get(W + "type") == "page" for b in p.iter(W + "br"))]
    assert breaks[0] == texts.index("Chapter Title") + 1
