"""Saved DOCX files must open in Microsoft Word.

LibreOffice and python-docx accept these files; Word refused them with
"cannot be opened because there are problems with the contents":
  * comments.xml named an undeclared prefix (wp14) in mc:Ignorable,
  * <w:highlight> appended after <w:rPrChange>, <w:rFonts> after <w:sz>,
  * <w:rPr> after <w:tblPr> in a table style,
  * <w:trackRevisions> appended at the end of settings.xml,
  * duplicate bookmark / revision ids from the delta save.
"""

import collections
import os
import re
import tempfile
import zipfile

import lxml.html
from docx import Document
from lxml import etree

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
from app.processing.ooxml_order import normalize_docx_file, normalize_part
from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % WNS
HEAD = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WNS}" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'mc:Ignorable="w14 wp14">')


def _names(el):
    return [etree.QName(c).localname for c in el]


def test_run_properties_go_back_to_schema_order():
    xml = (HEAD + '<w:body><w:p><w:r><w:rPr>'
           '<w:rStyle w:val="citebib"/><w:sz w:val="24"/><w:rFonts w:ascii="Arial"/>'
           '<w:rPrChange w:id="1" w:author="a"><w:rPr/></w:rPrChange>'
           '<w:highlight w:val="green"/>'
           '</w:rPr><w:t>x</w:t></w:r></w:p></w:body></w:document>').encode()
    new, fixes = normalize_part("word/document.xml", xml)
    root = etree.fromstring(new)
    rpr = root.find(f".//{W}r/{W}rPr")
    assert _names(rpr) == ["rStyle", "rFonts", "sz", "highlight", "rPrChange"]
    # undeclared wp14 dropped, declared w14 kept
    assert root.get("{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable") == "w14"
    assert fixes >= 2
    assert normalize_part("word/document.xml", new) == (None, 0)  # idempotent


def test_table_style_and_settings_order():
    styles = (f'<w:styles xmlns:w="{WNS}"><w:style w:type="table" w:styleId="TableGrid">'
              '<w:name w:val="Table Grid"/><w:pPr/><w:tblPr/><w:rPr/></w:style></w:styles>').encode()
    new, _ = normalize_part("word/styles.xml", styles)
    assert _names(etree.fromstring(new).find(f"{W}style")) == ["name", "pPr", "rPr", "tblPr"]

    settings = (f'<w:settings xmlns:w="{WNS}" '
                'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
                '<w:zoom w:percent="100"/><w:defaultTabStop w:val="720"/><m:mathPr/>'
                '<w:listSeparator w:val=","/><w:trackRevisions/></w:settings>').encode()
    new, _ = normalize_part("word/settings.xml", settings)
    assert _names(etree.fromstring(new)) == ["zoom", "trackRevisions", "defaultTabStop", "mathPr", "listSeparator"]


def _ids(path):
    body = etree.fromstring(zipfile.ZipFile(path).read("word/document.xml")).find(f"{W}body")
    bms = [e.get(W + "id") for e in body.iter(W + "bookmarkStart")]
    revs = [e.get(W + "id") for e in body.iter(W + "ins", W + "del", W + "rPrChange")]
    return bms, revs


def test_delta_save_gives_every_bookmark_and_revision_its_own_id(tmp_path):
    path = str(tmp_path / "ch.docx")
    doc = Document()
    for i in range(12):
        doc.add_paragraph(f"Paragraph {i} has several words that the editor will change today.")
    doc.save(path)

    root = lxml.html.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", DocxToXhtmlRunsEngine().convert(path)))
    paras = [p for p in root.iter("p") if p.get("data-para-idx") is not None]
    for i, p in enumerate(paras):
        # an insertion, a deletion and a named bookmark in every paragraph
        ins = etree.SubElement(p, "ins", {"class": "tc-insert", "data-author": "Ed"})
        ins.text = f" added{i}"
        d = etree.SubElement(p, "del", {"class": "tc-delete", "data-author": "Ed"})
        d.text = " gone"
        a = etree.SubElement(p, "a", {"data-bookmark": f"ref_{i}", "data-bookmark-role": "existing"})
        a.text = f" ref{i}"
    fd, html_path = tempfile.mkstemp(suffix=".html")
    os.close(fd)
    try:
        open(html_path, "w", encoding="utf-8").write(etree.tostring(root, encoding="unicode", method="html"))
        XhtmlToDocxDeltaEngine().convert(html_path, path, username="Ed")
    finally:
        os.remove(html_path)

    bms, revs = _ids(path)
    assert len(revs) >= 24
    dup_b = [k for k, n in collections.Counter(bms).items() if n > 1]
    dup_r = [k for k, n in collections.Counter(revs).items() if n > 1]
    assert not dup_b, f"duplicate bookmark ids {dup_b}"
    assert not dup_r, f"duplicate revision ids {dup_r}"
    # the save already left everything in Word's order
    assert normalize_docx_file(path) == 0
    settings = etree.fromstring(zipfile.ZipFile(path).read("word/settings.xml"))
    assert settings.find(W + "trackRevisions") is not None
