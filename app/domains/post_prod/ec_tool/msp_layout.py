"""MSP by real page layout (POC rule, 31-Dec-2026).

POC: "Counts text pages to the nearest quarter page on the MSP standard (double-spaced, 1-inch margins,
12-point Times New Roman)". A *copy* of the chapter is set to that standard and laid out by LibreOffice;
its pages are counted, the last one as a fraction. The source file is never changed.

On the copy:
  * tracked changes accepted (deletions and moved-from text dropped, insertions kept);
  * pictures, Word tables, endnote references, the References / Legends part and tag-only lines removed,
    tags such as <H1> taken out of the text;
  * every run Times New Roman 12 pt, every paragraph double-spaced with no space before / after,
    US Letter with 1-inch margins, one column, no header / footer.

Without Times New Roman on the server, a Times-metric font is used (Liberation Serif through
LibreOffice's own substitution, or Nimbus Roman): same widths, same line breaks.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from collections import Counter
from pathlib import Path

from lxml import etree

from .msp import end_index

logger = logging.getLogger("app.post_prod.ec_tool")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}
TIMEOUT = 180
_LOCK = threading.Lock()  # one LibreOffice layout at a time: it is CPU-heavy and a shared profile would clash
_FONT: list[str] = []

TAG = re.compile(r"<[^<>]{1,60}>")


def q(tag: str) -> str:
    return f"{{{W}}}{tag}"


def available() -> bool:
    return bool(shutil.which("soffice") or shutil.which("libreoffice"))


def layout_font() -> str:
    """The font the copy is set in: Times New Roman when LibreOffice can stand in a Times-metric font for it."""
    if _FONT:
        return _FONT[0]
    font = "Times New Roman"
    try:
        fams = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=20).stdout
        if not re.search(r"(?im)^(?:times new roman|liberation serif)\b", fams) and re.search(r"(?im)^nimbus roman\b", fams):
            font = "Nimbus Roman"  # LibreOffice would otherwise fall back to DejaVu Serif, ~25% wider (31-Dec test)
    except (OSError, subprocess.SubprocessError):
        pass
    _FONT.append(font)
    return font


def _ptext(p) -> str:
    return "".join(t.text or "" for t in p.iter(q("t")))


# ---- what the file looks like now (for the B6 evidence)

def _font_name(rf) -> str | None:
    if rf is None:
        return None
    return rf.get(q("ascii")) or rf.get(q("hAnsi")) or ("theme font" if rf.get(q("asciiTheme")) or rf.get(q("hAnsiTheme")) else None)


def found_format(doc, styles) -> dict:
    fonts: Counter = Counter()
    sizes: Counter = Counter()
    default_font, default_size, default_line = None, None, None
    if styles is not None:
        default_font = _font_name(styles.find("w:docDefaults/w:rPrDefault/w:rPr/w:rFonts", NS))
        sz = styles.find("w:docDefaults/w:rPrDefault/w:rPr/w:sz", NS)
        if sz is not None:
            default_size = sz.get(q("val"))
        normal = styles.find("w:style[@w:styleId='Normal']", NS)
        for node in (styles.find("w:docDefaults/w:pPrDefault/w:pPr/w:spacing", NS),
                     normal.find("w:pPr/w:spacing", NS) if normal is not None else None):
            if node is not None and node.get(q("line")):
                default_line = node.get(q("line"))
        if normal is not None:
            default_font = _font_name(normal.find("w:rPr/w:rFonts", NS)) or default_font
            sz = normal.find("w:rPr/w:sz", NS)
            default_size = (sz.get(q("val")) if sz is not None else None) or default_size
    for r in doc.iter(q("r")):
        n = sum(len(t.text or "") for t in r.iter(q("t")))
        if not n:
            continue
        fonts[_font_name(r.find("w:rPr/w:rFonts", NS)) or default_font or "unknown"] += n
        sz = r.find("w:rPr/w:sz", NS)
        sizes[(sz.get(q("val")) if sz is not None else None) or default_size or "?"] += n
    line = default_line
    lines = Counter(sp.get(q("line")) for sp in doc.iter(q("spacing")) if sp.getparent().tag == q("pPr") and sp.get(q("line")))
    if lines:
        line = lines.most_common(1)[0][0]
    mar = doc.find(".//w:body/w:sectPr/w:pgMar", NS)
    margins = None
    if mar is not None:
        try:
            margins = round(min(int(mar.get(q(a)) or 1440) for a in ("top", "bottom", "left", "right")) / 1440, 2)
        except ValueError:
            margins = None
    font = fonts.most_common(1)[0][0] if fonts else (default_font or "?")
    size = sizes.most_common(1)[0][0] if sizes else default_size
    size_pt = (int(size) / 2) if size and str(size).isdigit() else None
    spacing = None
    if line and str(line).lstrip("-").isdigit():
        spacing = round(int(line) / 240, 2)
    standard = (bool(re.match(r"(?i)times", font or "")) and size_pt == 12 and spacing is not None and spacing >= 1.95
                and margins is not None and abs(margins - 1) < 0.05)
    return {"font": font, "size": size_pt, "spacing": spacing, "margins": margins, "standard": standard}


# ---- the copy

def _strip(doc) -> None:
    body = doc.find("w:body", NS)
    for tag in ("del", "moveFrom"):
        for e in list(doc.iter(q(tag))):
            e.getparent().remove(e)
    for tag in ("ins", "moveTo"):
        for e in list(doc.iter(q(tag))):
            par = e.getparent()
            i = par.index(e)
            for ch in list(e):
                par.insert(i, ch)
                i += 1
            par.remove(e)
    for tag in ("drawing", "pict", "object", "endnoteReference", "headerReference", "footerReference"):
        for e in list(doc.iter(q(tag))):
            e.getparent().remove(e)
    # the body ends at the References / Legends heading (top-level paragraphs only: a Word-table cell never ends it)
    kids = [k for k in body if k.tag == q("p")]
    stop = end_index([_ptext(k) for k in kids])
    if stop is not None:
        go = False
        for k in list(body):
            if k is kids[stop]:
                go = True
            if go and k.tag != q("sectPr"):
                body.remove(k)
    for t in list(body.iter(q("tbl"))):
        if t.getparent() is not None:
            t.getparent().remove(t)
    for p in list(body.iter(q("p"))):
        text = _ptext(p)
        if "<" not in text:
            continue
        clean = TAG.sub("", text)
        if not clean.strip():
            p.getparent().remove(p)
            continue
        ts = list(p.iter(q("t")))  # a tag can run across several runs: put the cleaned text in the first one
        ts[0].text = clean
        ts[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        for t in ts[1:]:
            t.text = ""


def _format(root, font: str) -> None:
    for rf in root.iter(q("rFonts")):
        rf.attrib.clear()
        for a in ("ascii", "hAnsi", "cs", "eastAsia"):
            rf.set(q(a), font)
    for t in ("sz", "szCs"):
        for e in root.iter(q(t)):
            e.set(q("val"), "24")
    for tag in ("w", "kern", "fitText"):  # character scaling / fitting changes widths
        for e in list(root.iter(q(tag))):
            if e.getparent().tag == q("rPr"):
                e.getparent().remove(e)
    for sp in list(root.iter(q("spacing"))):
        if sp.getparent().tag == q("rPr"):  # character spacing
            sp.getparent().remove(sp)
        elif sp.getparent().tag == q("pPr"):
            sp.attrib.clear()
            sp.set(q("line"), "480")
            sp.set(q("lineRule"), "auto")
            sp.set(q("before"), "0")
            sp.set(q("after"), "0")


def _child(parent, tag: str, first: bool = False):
    e = parent.find(f"w:{tag}", NS)
    if e is None:
        e = etree.Element(q(tag))
        if first:
            parent.insert(0, e)
        else:
            parent.append(e)
    return e


def _styles(styles, font: str) -> None:
    dd = _child(styles, "docDefaults", first=True)
    rpr = _child(_child(dd, "rPrDefault"), "rPr")
    _child(rpr, "rFonts")
    _child(rpr, "sz")
    ppr = _child(_child(dd, "pPrDefault"), "pPr")
    _child(ppr, "spacing")
    for st in styles.findall("w:style", NS):
        if st.get(q("type")) == "paragraph":
            _child(_child(st, "pPr"), "spacing")
    _format(styles, font)


def _page(sp) -> None:
    for tag in ("cols", "docGrid", "titlePg"):
        for e in sp.findall(f"w:{tag}", NS):
            sp.remove(e)
    sz = sp.find("w:pgSz", NS)
    if sz is None:
        sz = etree.SubElement(sp, q("pgSz"))
    sz.attrib.clear()
    sz.set(q("w"), "12240")
    sz.set(q("h"), "15840")
    mg = sp.find("w:pgMar", NS)
    if mg is None:
        mg = etree.SubElement(sp, q("pgMar"))
    mg.attrib.clear()
    for a in ("top", "bottom", "left", "right"):
        mg.set(q(a), "1440")
    for a in ("header", "footer"):
        mg.set(q(a), "720")
    mg.set(q("gutter"), "0")


def standard_copy(src: str | Path, dst: str | Path) -> dict:
    """Write the formatted, body-only copy; return the format the original was in."""
    font = layout_font()
    found: dict = {}
    with zipfile.ZipFile(src) as zin:
        styles_xml = zin.read("word/styles.xml") if "word/styles.xml" in zin.namelist() else None
        styles = etree.fromstring(styles_xml) if styles_xml else None
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for it in zin.infolist():
                data = zin.read(it.filename)
                if it.filename == "word/document.xml":
                    doc = etree.fromstring(data)
                    found = found_format(doc, styles)
                    _strip(doc)
                    _format(doc, font)
                    for sp in doc.iter(q("sectPr")):
                        _page(sp)
                    data = etree.tostring(doc, xml_declaration=True, encoding="UTF-8", standalone=True)
                elif it.filename == "word/styles.xml" and styles is not None:
                    _styles(styles, font)
                    data = etree.tostring(styles, xml_declaration=True, encoding="UTF-8", standalone=True)
                elif re.match(r"word/(?:header|footer)\d*\.xml$", it.filename):
                    pass  # left in the package, no longer referenced
                zout.writestr(it, data)
    found["font_used"] = font
    return found


def count_pdf(pdf: str | Path) -> tuple[int, float]:
    """(pages, exact pages): the last page counts as the share of the text area its text fills."""
    try:
        import pymupdf as mu
    except ImportError:  # older PyMuPDF
        import fitz as mu
    with mu.open(str(pdf)) as d:
        n = d.page_count
        if not n:
            return 0, 0.0
        last = d[n - 1]
        h = last.rect.height or 792
        top, bottom = 72, h - 72
        ys = [b[3] for b in last.get_text("blocks") if str(b[4]).strip() and b[1] >= top - 4 and b[3] <= bottom + 4]
        frac = min(1.0, max(0.0, (max(ys) - top) / (bottom - top))) if ys else 0.0
        return n, round(n - 1 + frac, 2)


def layout_pages(docx: str | Path, timeout: int = TIMEOUT, keep_pdf: str | Path | None = None) -> dict:
    """{'pages': exact pages, 'pdf_pages', 'found': original format, 'font_used'} or {'error': why}."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return {"error": "LibreOffice is not installed on this server"}
    with tempfile.TemporaryDirectory(prefix="ec_msp_") as td:
        copy = Path(td) / "chapter.docx"
        try:
            found = standard_copy(docx, copy)
        except (zipfile.BadZipFile, etree.XMLSyntaxError, KeyError, OSError) as exc:
            return {"error": f"could not prepare the copy: {exc}"}
        try:
            with _LOCK:
                subprocess.run(
                    [soffice, "--headless", "--nologo", "--norestore", f"-env:UserInstallation=file://{td}/profile",
                     "--convert-to", "pdf", "--outdir", td, str(copy)],
                    capture_output=True, timeout=timeout, env={**os.environ, "HOME": td},
                )
        except (subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("EC Tool layout MSP failed on %s: %s", docx, exc)
            return {"error": f"layout stopped: {exc.__class__.__name__}"}
        pdf = Path(td) / "chapter.pdf"
        if not pdf.exists() or not pdf.stat().st_size:
            return {"error": "LibreOffice did not lay out the file"}
        try:
            n, exact = count_pdf(pdf)
        except Exception as exc:  # a broken PDF: fall back to the estimate
            return {"error": f"could not count the pages: {exc}"}
        if keep_pdf:
            shutil.copyfile(pdf, keep_pdf)
        return {"pages": exact, "pdf_pages": n, "found": found, "font_used": found.get("font_used")}
