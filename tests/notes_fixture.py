"""Builds a .docx with real footnotes and endnotes for the notes round-trip tests."""
from __future__ import annotations

import io
import zipfile

from docx import Document

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = f'xmlns:w="{W}" xmlns:r="{R}" xmlns:m="{M}"'


def _ref(kind: str, nid: int, custom: str | None = None) -> str:
    tag = "footnoteReference" if kind == "footnote" else "endnoteReference"
    style = "FootnoteReference" if kind == "footnote" else "EndnoteReference"
    if custom:
        return (f'<w:r><w:rPr><w:rStyle w:val="{style}"/></w:rPr>'
                f'<w:{tag} w:customMarkFollows="1" w:id="{nid}"/><w:t>{custom}</w:t></w:r>')
    return f'<w:r><w:rPr><w:rStyle w:val="{style}"/></w:rPr><w:{tag} w:id="{nid}"/></w:r>'


def _t(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _mark(kind: str) -> str:
    tag = "footnoteRef" if kind == "footnote" else "endnoteRef"
    style = "FootnoteReference" if kind == "footnote" else "EndnoteReference"
    return f'<w:r><w:rPr><w:rStyle w:val="{style}"/></w:rPr><w:{tag}/></w:r>'


def _np(kind: str, inner: str, first: bool = True) -> str:
    style = "FootnoteText" if kind == "footnote" else "EndnoteText"
    return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
            f'{_mark(kind) + _t(" ") if first else ""}{inner}</w:p>')


SEPARATORS = {
    "footnote": ('<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
                 '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'),
    "endnote": ('<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>'
                '<w:endnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:endnote>'),
}

OMML = '<m:oMath><m:r><m:t>x=2</m:t></m:r></m:oMath>'


def build_notes_docx(path: str) -> str:
    """Three footnotes (one with two paragraphs, one with mark *), two lowerRoman endnotes.

    Footnote 2 holds a comment range, an author's tracked insertion, an equation and a
    hyperlink; footnote 4 is referenced from inside a tracked insertion; footnote 5 sits
    in a table cell.
    """
    doc = Document()
    doc.add_paragraph("Intro paragraph without notes.")
    doc.add_paragraph("First note here")
    doc.add_paragraph("Second note and star")
    doc.add_paragraph("Endnotes go here and there")
    tbl = doc.add_table(rows=1, cols=1)
    tbl.cell(0, 0).paragraphs[0].add_run("Cell text")
    doc.add_paragraph("Inserted ref paragraph")
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)

    with zipfile.ZipFile(buf) as z:
        parts = {n: z.read(n) for n in z.namelist()}

    xml = parts["word/document.xml"].decode("utf-8")
    xml = xml.replace(f'xmlns:w="{W}"', f'xmlns:w="{W}" xmlns:m="{M}"', 1) if 'xmlns:m=' not in xml else xml
    xml = xml.replace("<w:t>First note here</w:t></w:r>",
                      "<w:t>First note here</w:t></w:r>" + _ref("footnote", 1), 1)
    xml = xml.replace("<w:t>Second note and star</w:t></w:r>",
                      "<w:t>Second note and star</w:t></w:r>" + _ref("footnote", 2) + _t(" plus") + _ref("footnote", 3, "*"), 1)
    xml = xml.replace("<w:t>Endnotes go here and there</w:t></w:r>",
                      "<w:t>Endnotes go here and there</w:t></w:r>" + _ref("endnote", 1) + _t(" and") + _ref("endnote", 2), 1)
    xml = xml.replace("<w:t>Cell text</w:t></w:r>", "<w:t>Cell text</w:t></w:r>" + _ref("footnote", 5), 1)
    xml = xml.replace("<w:t>Inserted ref paragraph</w:t></w:r>",
                      '<w:t>Inserted ref paragraph</w:t></w:r><w:ins w:id="900" w:author="Dr. Smith" '
                      'w:date="2026-01-01T00:00:00Z">' + _ref("footnote", 4) + '</w:ins>', 1)
    parts["word/document.xml"] = xml.encode("utf-8")

    fn = [
        _np("footnote", _t("Smith 2020, p. 4.")),
        _np("footnote",
            '<w:commentRangeStart w:id="7"/>' + _t("See the original")
            + '<w:commentRangeEnd w:id="7"/><w:r><w:commentReference w:id="7"/></w:r>'
            + '<w:ins w:id="901" w:author="Dr. Smith" w:date="2026-01-01T00:00:00Z">' + _t(" study") + '</w:ins>'
            + _t(" with ") + OMML
            + '<w:hyperlink r:id="rIdLink1">' + _t("example.org") + '</w:hyperlink>'),
        _np("footnote", _t("Second paragraph of note two."), first=False),
        _np("footnote", _t("A starred note.")),
        _np("footnote", _t("Added by the author.")),
        _np("footnote", _t("Note in a table.")),
    ]
    footnotes = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes {NS}>'
                 + SEPARATORS["footnote"]
                 + f'<w:footnote w:id="1">{fn[0]}</w:footnote>'
                 + f'<w:footnote w:id="2">{fn[1]}{fn[2]}</w:footnote>'
                 + f'<w:footnote w:id="3">{fn[3]}</w:footnote>'
                 + f'<w:footnote w:id="4">{fn[4]}</w:footnote>'
                 + f'<w:footnote w:id="5">{fn[5]}</w:footnote>'
                 + '</w:footnotes>')
    endnotes = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:endnotes {NS}>'
                + SEPARATORS["endnote"]
                + f'<w:endnote w:id="1">{_np("endnote", _t("First endnote."))}</w:endnote>'
                + f'<w:endnote w:id="2">{_np("endnote", _t("Second endnote."))}</w:endnote>'
                + '</w:endnotes>')
    parts["word/footnotes.xml"] = footnotes.encode("utf-8")
    parts["word/endnotes.xml"] = endnotes.encode("utf-8")
    parts["word/_rels/footnotes.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdLink1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        'Target="https://example.org/" TargetMode="External"/></Relationships>').encode("utf-8")

    comments = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments {NS}>'
                '<w:comment w:id="7" w:author="Dr. Smith" w:initials="DS" w:date="2026-01-01T00:00:00Z">'
                '<w:p><w:r><w:t>Check this source</w:t></w:r></w:p></w:comment></w:comments>')
    parts["word/comments.xml"] = comments.encode("utf-8")

    rels = parts["word/_rels/document.xml.rels"].decode("utf-8")
    rels = rels.replace(
        "</Relationships>",
        '<Relationship Id="rIdFn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>'
        '<Relationship Id="rIdEn" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes" Target="endnotes.xml"/>'
        '<Relationship Id="rIdCm" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        "</Relationships>")
    parts["word/_rels/document.xml.rels"] = rels.encode("utf-8")

    ct = parts["[Content_Types].xml"].decode("utf-8")
    ct = ct.replace(
        "</Types>",
        '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
        '<Override PartName="/word/endnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"/>'
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        "</Types>")
    parts["[Content_Types].xml"] = ct.encode("utf-8")

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in parts.items():
            out.writestr(name, data)
    return path


def read_part(path: str, name: str) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8") if name in z.namelist() else ""
