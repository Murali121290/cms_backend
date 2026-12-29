"""Run-anchored, structural-bookmarked XHTML → DOCX delta patch.

Uses paragraph, run, table, cell, and footnote bookmarks to map editor HTML elements
1-to-1 back to their source DOCX XML elements. Edits are applied strictly in-place,
guaranteeing 100% formatting preservation.
"""

import base64
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import lxml.html
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Emu, Inches
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree

from app.processing import word_notes  # registers footnotes/endnotes as live XML parts
from app.processing.docx_to_xhtml_runs import _is_page_break_only
from app.processing.word_image_utils import (
    append_image_to_xml_parent,
    decode_image_data_uri as _decode_image_data_uri,
    insert_unanchored_new_images,
    renumber_drawing_ids,
    snapshot_document_drawings,
    snapshot_paragraph_drawings,
)
from app.utils.utils.structuring_lib.annotator import normalize_structural_tag_case

logger = logging.getLogger("app.processing.xhtml_to_docx_delta")


# Colours the review editor uses only to DISPLAY tracked changes and findings (TrackChanges /
# TinyMCE styles): green insertion text and fill, red deletion text and fill. They are never
# written to the DOCX as font or shading colours.
_REVIEW_DISPLAY_COLORS = {"15803D", "16A34A", "DCFCE7", "B91C1C", "DC2626", "FEE2E2"}


def _css_color_to_hex(val: str) -> str | None:
    """Normalize a CSS color (#hex, rgb(...), rgba(...)) to a 6-char uppercase hex string.

    Returns None for unrecognized values (e.g. 'inherit', 'transparent', named colors).
    Browsers serialize editor-applied colors as rgb()/rgba(); the color picker emits hex.
    """
    if not val:
        return None
    val = val.strip()
    if val.startswith("#"):
        h = val.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            return h.upper()
        return None
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", val)
    if m:
        r, g, b = (max(0, min(255, int(m.group(i)))) for i in (1, 2, 3))
        return f"{r:02X}{g:02X}{b:02X}"
    return None

def _ensure_paragraph_style(doc, style_name: str) -> None:
    """Ensure a paragraph style exists in doc.styles so Word recognizes it in styles.xml."""
    if not style_name or style_name in ("Normal", "MsoNormal"):
        return
    try:
        _ = doc.styles[style_name]
        return
    except KeyError:
        pass

    for s in doc.styles:
        if s.name == style_name or s.style_id == style_name:
            return

    try:
        from docx.enum.style import WD_STYLE_TYPE
        from docx.shared import Pt
        new_style = doc.styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH)
        try:
            new_style.base_style = doc.styles['Normal']
        except Exception:
            pass
        new_style.font.name = 'Times New Roman'
        new_style.font.size = Pt(12)
    except Exception as e:
        logger.warning(f"Could not create paragraph style '{style_name}': {e}")


# ─── Lookup Helpers ───────────────────────────────────────────────────────────

def _shared_id_counter(doc) -> list:
    """One ``[next_id]`` list for the whole save, shared by every paragraph patch.

    Bookmarks, w:ins/w:del, rPrChange and move ranges all take their w:id from
    it. It starts above every w:id already in the body and notes (bookmarks AND
    revisions). Each paragraph used to get a fresh ``[n]`` one above the last
    *handed out* id while consuming many more locally, so the next paragraph
    reused them: duplicate bookmark / revision ids, which Word reports as
    "problems with the contents".
    """
    counter = getattr(doc, "_shared_next_id", None)
    if counter is None:
        used = 0

        def scan(root):
            nonlocal used
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                v = el.get(qn("w:id"))
                if v is not None and v.isdigit():
                    used = max(used, int(v))

        scan(doc.element.body)
        for part in doc.part.related_parts.values():
            if "footnotes" in part.partname or "endnotes" in part.partname:
                try:
                    scan(part._element)
                except Exception:
                    pass
        counter = [used + 1]
        doc._shared_next_id = counter
    return counter


def _get_unique_bookmark_id(doc) -> int:
    """Finds a unique bookmark integer ID in the document."""
    counter = _shared_id_counter(doc)
    next_id = counter[0]
    counter[0] += 1
    return next_id


# ─── Word comments (word/comments.xml) plumbing ─────────────────────────────
# Delta save/convert emits `<w:commentRangeStart/End>` + `<w:commentReference>`
# inside `<w:p>` for every editor `<span data-comment-id>` it encounters, then
# calls `_flush_comments_part` to add matching `<w:comment>` bodies into
# `word/comments.xml` (creating the part on demand if the source DOCX had no
# comments). Modelled on the pattern in legacy/ReferencesStructing.py.

_W_COMMENTS_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_COMMENTS_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_W14_COMMENTS_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
_COMMENTS_NSMAP = {
    "w": _W_COMMENTS_NS,
    "mc": _MC_COMMENTS_NS,
    "w14": _W14_COMMENTS_NS,
}
_COMMENTS_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
)
_COMMENTS_CT = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)


def _fresh_comments_tree():
    """Return an empty `<w:comments>` root with the correct w: prefix."""
    from lxml import etree as _et
    root = _et.Element(f"{{{_W_COMMENTS_NS}}}comments", nsmap=_COMMENTS_NSMAP)
    # Only prefixes declared on the root: Word refuses a part whose mc:Ignorable
    # names an undeclared prefix ("problems with the contents").
    root.set(f"{{{_MC_COMMENTS_NS}}}Ignorable", "w14")
    return root


def _next_docx_comment_id(doc) -> int:
    """
    Highest existing w:id inside word/comments.xml + 1 (0 if none).

    Reads via the document's relationships so it works both when the part
    has been loaded by python-docx and when it was written by a previous
    delta save (which round-trips through the zip helper below).
    """
    from lxml import etree as _et
    doc_part = doc.part
    for rel in doc_part.rels.values():
        if rel.reltype == _COMMENTS_REL:
            try:
                blob = rel.target_part.blob  # XmlPart computes fresh from tree
            except Exception:
                blob = getattr(rel.target_part, "_blob", b"")
            try:
                tree = _et.fromstring(blob)
                used = [
                    int(c.get(f"{{{_W_COMMENTS_NS}}}id"))
                    for c in tree.findall(f"{{{_W_COMMENTS_NS}}}comment")
                    if c.get(f"{{{_W_COMMENTS_NS}}}id") is not None
                ]
                return (max(used) + 1) if used else 0
            except Exception:
                return 0
    return 0


def _flush_comments_into_docx_zip(
    docx_path: str,
    comment_state: dict,
    author: str = "WYSIWYG Editor",
) -> None:
    """
    Post-save writeback: open the just-saved DOCX zip and (a) add or update
    `word/comments.xml` with a `<w:comment>` body for every uuid the
    traversal allocated a `w:id` to, (b) ensure the relationship exists in
    `word/_rels/document.xml.rels`, (c) ensure the content-type override
    exists in `[Content_Types].xml`.

    Rewrites the zip in place. Doing this after python-docx's own save
    sidesteps its XmlPart caching (which would drop any in-memory blob
    edits) and works for both first-time comment insertion and appending
    to a DOCX that already carries comments.
    """
    import zipfile
    import shutil
    from lxml import etree as _et

    assigned = comment_state.get("assigned") or {}
    texts = comment_state.get("texts") or {}
    if not assigned:
        return

    initials = "".join(w[0] for w in (author or "").split() if w)[:4] or "AQ"

    # Read the existing zip fully into memory (small enough for this use)
    # so we can rewrite in place without losing anything.
    with zipfile.ZipFile(docx_path, "r") as src:
        parts_data = {name: src.read(name) for name in src.namelist()}

    # Every re-save fully rebuilds a paragraph's runs and range markers
    # (see _patch_paragraph_runs), so the only <w:commentRangeStart> /
    # <w:commentReference> ids present in document.xml at this point are
    # the ones emitted this round. Collect them so we can prune stale
    # comment bodies orphaned by earlier saves.
    referenced_ids: set[str] = set()
    try:
        doc_xml_tree = _et.fromstring(parts_data.get("word/document.xml", b"<x/>"))
        for tag in ("commentRangeStart", "commentReference"):
            for el in doc_xml_tree.iter(f"{{{_W_COMMENTS_NS}}}{tag}"):
                cid = el.get(f"{{{_W_COMMENTS_NS}}}id")
                if cid is not None:
                    referenced_ids.add(cid)
    except Exception:
        pass

    # --- word/comments.xml ---------------------------------------------
    if "word/comments.xml" in parts_data:
        try:
            tree = _et.fromstring(parts_data["word/comments.xml"])
        except Exception:
            tree = _fresh_comments_tree()
    else:
        tree = _fresh_comments_tree()

    # Prune orphans first — any <w:comment> whose id is no longer
    # referenced in document.xml (and isn't about to be added by this
    # round) has to go, or comments.xml grows unbounded across saves.
    keep_ids = set(referenced_ids)
    for wid in (str(w) for w in (assigned or {}).values()):
        keep_ids.add(wid)
    for c in list(tree.findall(f"{{{_W_COMMENTS_NS}}}comment")):
        cid = c.get(f"{{{_W_COMMENTS_NS}}}id")
        if cid is not None and cid not in keep_ids:
            tree.remove(c)

    existing_ids = {
        c.get(f"{{{_W_COMMENTS_NS}}}id")
        for c in tree.findall(f"{{{_W_COMMENTS_NS}}}comment")
        if c.get(f"{{{_W_COMMENTS_NS}}}id") is not None
    }

    for uuid_key, wid in assigned.items():
        wid_str = str(wid)
        if wid_str in existing_ids:
            continue
        body = texts.get(uuid_key)
        if body is None:
            # No stored body — skip rather than emitting a blank comment
            # that Word will display as an empty balloon.
            continue
        c_el = _et.SubElement(tree, f"{{{_W_COMMENTS_NS}}}comment")
        c_el.set(f"{{{_W_COMMENTS_NS}}}id", wid_str)
        c_el.set(f"{{{_W_COMMENTS_NS}}}author", author or "AQ")
        c_el.set(f"{{{_W_COMMENTS_NS}}}initials", initials)
        p_el = _et.SubElement(c_el, f"{{{_W_COMMENTS_NS}}}p")
        r_el = _et.SubElement(p_el, f"{{{_W_COMMENTS_NS}}}r")
        t_el = _et.SubElement(r_el, f"{{{_W_COMMENTS_NS}}}t")
        t_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t_el.text = body
        existing_ids.add(wid_str)

    parts_data["word/comments.xml"] = _et.tostring(
        tree,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
    )

    # --- [Content_Types].xml override ----------------------------------
    ct_name = "[Content_Types].xml"
    if ct_name in parts_data:
        try:
            ct_tree = _et.fromstring(parts_data[ct_name])
            ct_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
            has_override = any(
                el.get("PartName") == "/word/comments.xml"
                for el in ct_tree.findall(f"{{{ct_ns}}}Override")
            )
            if not has_override:
                override = _et.SubElement(ct_tree, f"{{{ct_ns}}}Override")
                override.set("PartName", "/word/comments.xml")
                override.set("ContentType", _COMMENTS_CT)
                parts_data[ct_name] = _et.tostring(
                    ct_tree,
                    xml_declaration=True,
                    encoding="UTF-8",
                    standalone=True,
                )
        except Exception:
            pass

    # --- word/_rels/document.xml.rels ----------------------------------
    rels_name = "word/_rels/document.xml.rels"
    if rels_name in parts_data:
        try:
            rels_tree = _et.fromstring(parts_data[rels_name])
            rels_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
            has_rel = any(
                el.get("Target", "").endswith("comments.xml")
                and el.get("Type") == _COMMENTS_REL
                for el in rels_tree.findall(f"{{{rels_ns}}}Relationship")
            )
            if not has_rel:
                used_ids = [
                    el.get("Id", "") for el in rels_tree.findall(f"{{{rels_ns}}}Relationship")
                ]
                n = 1
                while f"rId{n}" in used_ids:
                    n += 1
                rel_el = _et.SubElement(rels_tree, f"{{{rels_ns}}}Relationship")
                rel_el.set("Id", f"rId{n}")
                rel_el.set("Type", _COMMENTS_REL)
                rel_el.set("Target", "comments.xml")
                parts_data[rels_name] = _et.tostring(
                    rels_tree,
                    xml_declaration=True,
                    encoding="UTF-8",
                    standalone=True,
                )
        except Exception:
            pass

    # --- rewrite the zip -----------------------------------------------
    tmp_zip = docx_path + ".cmts.tmp"
    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as dst:
        for name, data in parts_data.items():
            dst.writestr(name, data)
    shutil.move(tmp_zip, docx_path)


# ─── Run formatting: keep the original, apply only the editor's changes ─────────
# DOCX→XHTML puts every run's original <w:rPr> in data-rpr and shows a few of its
# properties (bold, italic, underline, sup/sub, size, font, colour, highlight,
# small caps, character style). A run rebuilt only from what the HTML shows lost
# everything else — colour "auto", character spacing, scaling, position,
# language, complex-script bold/italic, shading — and with it the direct
# formatting that overrides the publisher's styles (white/teal text, page-1 gap).

_PARA_MARK_ONLY = ("ins", "del", "moveFrom", "moveTo", "rPrChange")


def _decode_rpr(b64: str):
    import base64
    if not b64:
        return None
    try:
        el = etree.fromstring(base64.b64decode(b64))
    except Exception:
        return None
    return el if etree.QName(el).localname == "rPr" else None


def _clean_base_rpr(rpr, for_new_text: bool = False):
    """A copy usable as a run's rPr: no paragraph-mark-only / tracked-change children.
    For text typed in the editor (inheriting a neighbour) also no character style,
    highlight or shading, so typing after a citation does not create a citation."""
    from copy import deepcopy
    out = deepcopy(rpr) if rpr is not None else etree.Element(qn("w:rPr"))
    drop = set(_PARA_MARK_ONLY)
    if for_new_text:
        drop |= {"rStyle", "highlight", "shd"}
    for ch in list(out):
        if isinstance(ch.tag, str) and etree.QName(ch).localname in drop:
            out.remove(ch)
    return out


def _on(el) -> bool:
    return el is not None and el.get(qn("w:val")) not in ("false", "0", "off", "none")


def _visible_fmt(rpr) -> dict:
    """What DOCX→XHTML shows of an rPr (mirror of docx_to_xhtml_runs._get_run_formatting)."""
    f = {"bold": False, "italic": False, "underline": False, "superscript": False,
         "subscript": False, "size_pt": None, "font_name": None, "color": None,
         "highlight": False, "small_caps": False, "strike": False}
    if rpr is None:
        return f
    f["bold"] = _on(rpr.find(qn("w:b")))
    f["italic"] = _on(rpr.find(qn("w:i")))
    u = rpr.find(qn("w:u"))
    f["underline"] = u is not None and u.get(qn("w:val")) != "none"
    va = rpr.find(qn("w:vertAlign"))
    if va is not None:
        f["superscript"] = va.get(qn("w:val")) == "superscript"
        f["subscript"] = va.get(qn("w:val")) == "subscript"
    sz = rpr.find(qn("w:sz"))
    if sz is not None and sz.get(qn("w:val")):
        try:
            f["size_pt"] = float(sz.get(qn("w:val"))) / 2.0
        except ValueError:
            pass
    rf = rpr.find(qn("w:rFonts"))
    if rf is not None:
        f["font_name"] = rf.get(qn("w:ascii"))
    c = rpr.find(qn("w:color"))
    if c is not None and c.get(qn("w:val")) not in (None, "auto"):
        f["color"] = c.get(qn("w:val")).upper()
    hl = rpr.find(qn("w:highlight"))
    f["highlight"] = (hl is not None and hl.get(qn("w:val")) not in (None, "none")) \
        or rpr.find(qn("w:shd")) is not None
    f["small_caps"] = _on(rpr.find(qn("w:smallCaps")))
    f["strike"] = _on(rpr.find(qn("w:strike")))
    return f


def _set_toggle(rpr, name: str, value: bool) -> None:
    """Direct on/off: <w:b/> or <w:b w:val="0"/> (off must be explicit: a style may set it)."""
    for old in rpr.findall(qn(f"w:{name}")):
        rpr.remove(old)
    el = etree.SubElement(rpr, qn(f"w:{name}"))
    if not value:
        el.set(qn("w:val"), "0")


def _merge_run_rpr(base, *, bold, italic, underline, strike, color, bg_color, font_size,
                   font_name, superscript, subscript, small_caps, char_style_id,
                   structured_ref: bool):
    """Original rPr + only the differences the HTML shows. Properties the HTML
    cannot show are kept as they were; a property the HTML shows is changed only
    when it differs from what the original would have shown."""
    from app.processing.ooxml_order import _order_rpr
    rpr = base
    vis = _visible_fmt(rpr)
    if bool(bold) != vis["bold"]:
        _set_toggle(rpr, "b", bool(bold))
    if bool(italic) != vis["italic"]:
        _set_toggle(rpr, "i", bool(italic))
    if not structured_ref and bool(underline) != vis["underline"]:
        for old in rpr.findall(qn("w:u")):
            rpr.remove(old)
        etree.SubElement(rpr, qn("w:u")).set(qn("w:val"), "single" if underline else "none")
    if strike and not vis["strike"]:
        _set_toggle(rpr, "strike", True)
    if (bool(superscript), bool(subscript)) != (vis["superscript"], vis["subscript"]):
        for old in rpr.findall(qn("w:vertAlign")):
            rpr.remove(old)
        if superscript or subscript:
            etree.SubElement(rpr, qn("w:vertAlign")).set(
                qn("w:val"), "superscript" if superscript else "subscript")
        elif vis["superscript"] or vis["subscript"]:
            etree.SubElement(rpr, qn("w:vertAlign")).set(qn("w:val"), "baseline")
    if font_size:
        try:
            want = float(font_size)
        except (TypeError, ValueError):
            want = None
        if want and (vis["size_pt"] is None or abs(vis["size_pt"] - want) > 0.01):
            for tag in ("sz", "szCs"):
                for old in rpr.findall(qn(f"w:{tag}")):
                    rpr.remove(old)
                etree.SubElement(rpr, qn(f"w:{tag}")).set(qn("w:val"), str(int(round(want * 2))))
    if font_name and font_name != vis["font_name"]:
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = etree.SubElement(rpr, qn("w:rFonts"))
        for a in ("ascii", "hAnsi", "cs"):
            rf.set(qn(f"w:{a}"), font_name)
        for a in ("asciiTheme", "hAnsiTheme", "cstheme"):
            rf.attrib.pop(qn(f"w:{a}"), None)
    if color and not structured_ref and color.upper() != (vis["color"] or ""):
        for old in rpr.findall(qn("w:color")):
            rpr.remove(old)
        etree.SubElement(rpr, qn("w:color")).set(qn("w:val"), color.upper())
    if bg_color and not vis["highlight"]:
        shd = etree.SubElement(rpr, qn("w:shd"))
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), bg_color.upper())
    if small_caps and not vis["small_caps"]:
        _set_toggle(rpr, "smallCaps", True)
    if char_style_id:
        rs = rpr.find(qn("w:rStyle"))
        if rs is None:
            rs = etree.SubElement(rpr, qn("w:rStyle"))
        rs.set(qn("w:val"), char_style_id)
    _order_rpr(rpr)
    return rpr


def _copy_template_ppr(p_el, style_name: str, doc_body_paras, cursor_idx: int, doc) -> None:
    """Give a new paragraph the paragraph formatting the document uses for its style.

    Template: the nearest paragraph of the same style (looking back from the
    cursor first, then forward), else the paragraph the new one follows. Section
    breaks, tracked paragraph changes and (for a different-style fallback) list
    numbering are not copied.
    """
    from copy import deepcopy
    sid = style_name
    try:
        sid = doc.styles[style_name].style_id
    except Exception:
        pass

    def style_of(p):
        ppr = p.find(qn("w:pPr"))
        ps = ppr.find(qn("w:pStyle")) if ppr is not None else None
        return ps.get(qn("w:val")) if ps is not None else "Normal"

    tpl, same_style = None, False
    n = len(doc_body_paras)
    order = list(range(min(cursor_idx, n - 1), -1, -1)) + list(range(max(cursor_idx + 1, 0), n))
    for i in order:
        cand = doc_body_paras[i]._p
        if cand is not p_el and style_of(cand) == sid:
            tpl, same_style = cand, True
            break
    if tpl is None:
        prev = p_el.getprevious()
        while prev is not None and prev.tag != qn("w:p"):
            prev = prev.getprevious()
        tpl = prev
    if tpl is None or tpl.find(qn("w:pPr")) is None:
        return
    ppr = deepcopy(tpl.find(qn("w:pPr")))
    for tag in ("sectPr", "pPrChange"):
        for el in ppr.findall(qn(f"w:{tag}")):
            ppr.remove(el)
    if not same_style:
        for tag in ("pStyle", "numPr"):
            for el in ppr.findall(qn(f"w:{tag}")):
                ppr.remove(el)
    mark = ppr.find(qn("w:rPr"))
    if mark is not None:
        for ch in list(mark):
            if isinstance(ch.tag, str) and etree.QName(ch).localname in _PARA_MARK_ONLY:
                mark.remove(ch)
    for old in p_el.findall(qn("w:pPr")):
        p_el.remove(old)
    p_el.insert(0, ppr)


def _move_name(author: str, date: str) -> str:
    """Word pairs a moveFrom with its moveTo by range name; same author + date = same move."""
    import zlib
    return f"move{zlib.crc32(f'{author}|{date}'.encode('utf-8')) % 100000000}"


def _apply_rpr_change(new_nodes, span_el, username: str, timestamp: str, next_id) -> None:
    """Add w:rPrChange (old formatting from data-old-rpr) to every run in ``new_nodes``."""
    import base64
    from copy import deepcopy
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import qn

    raw = span_el.get("data-old-rpr") or ""
    old_rpr = None
    if raw:
        try:
            old_rpr = parse_xml(base64.b64decode(raw))
        except Exception:
            old_rpr = None
    author = span_el.get("data-author") or username
    date = span_el.get("data-date") or timestamp
    runs = []
    for node in new_nodes:
        if node.tag == qn("w:r"):
            runs.append(node)
        else:
            runs.extend(node.iter(qn("w:r")))
    for r in runs:
        if r.find(qn("w:commentReference")) is not None:
            continue
        rpr = r.find(qn("w:rPr"))
        if rpr is None:
            rpr = OxmlElement("w:rPr")
            r.insert(0, rpr)
        for old in rpr.findall(qn("w:rPrChange")):
            rpr.remove(old)
        chg = OxmlElement("w:rPrChange")
        chg.set(qn("w:id"), str(next_id[0]))
        next_id[0] += 1
        chg.set(qn("w:author"), author)
        chg.set(qn("w:date"), date)
        inner = OxmlElement("w:rPr")
        if old_rpr is not None:
            for child in old_rpr:
                if child.tag != qn("w:rPrChange"):
                    inner.append(deepcopy(child))
        chg.append(inner)
        rpr.append(chg)  # w:rPrChange is the last child of w:rPr


def _find_para_by_bookmark(doc, bookmark_name: str):
    """Finds a body paragraph or table cell paragraph containing the specified bookmark."""
    # 1. Search in body paragraphs
    for para in doc.paragraphs:
        for child in para._p:
            if child.tag == qn("w:bookmarkStart") and child.get(qn("w:name")) == bookmark_name:
                return para

    # 2. Search in table cell paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    for child in para._p:
                        if child.tag == qn("w:bookmarkStart") and child.get(qn("w:name")) == bookmark_name:
                            return para
    return None


def _find_note_para_by_bookmark(doc, bookmark_name: str):
    """Finds a footnote or endnote definition paragraph containing the specified bookmark."""
    for rel_id, part in doc.part.related_parts.items():
        if "footnotes" in part.partname or "endnotes" in part.partname:
            try:
                for p_elem in part._element.findall(f".//{qn('w:p')}"):
                    for child in p_elem:
                        if child.tag == qn("w:bookmarkStart") and child.get(qn("w:name")) == bookmark_name:
                            import docx
                            return docx.text.paragraph.Paragraph(p_elem, doc)
            except Exception:
                pass
    return None


def _find_run_by_bookmark(para, bookmark_name: str):
    """Finds the run element wrapped or preceded by the specified run bookmark."""
    p_children = list(para._p)
    for idx, child in enumerate(p_children):
        if child.tag == qn("w:bookmarkStart") and child.get(qn("w:name")) == bookmark_name:
            bm_id = child.get(qn("w:id"))
            # The mapped run is immediately following the bookmark start
            for next_idx in range(idx + 1, len(p_children)):
                next_child = p_children[next_idx]
                if next_child.tag == qn("w:r"):
                    return Run(next_child, para)
                elif next_child.tag == qn("w:bookmarkEnd") and next_child.get(qn("w:id")) == bm_id:
                    break
    return None


def strip_synthetic_bookmarks(doc) -> int:
    """Strip all synthetic bookmarks (p_bm_, r_bm_, tbl_bm_, cell_bm_, fnpara_bm_, enpara_bm_).
    Preserves human/reference bookmarks like bib_*, ref_*, etc.
    """
    count = 0
    synthetic_ids = set()
    prefixes = ("p_bm_", "r_bm_", "tbl_bm_", "cell_bm_", "fnpara_bm_", "enpara_bm_")

    # 1. First pass: find bookmarkStart elements matching synthetic prefixes and collect their IDs
    for p_elem in doc.element.body.iter(qn("w:p")):
        for child in list(p_elem):
            if child.tag == qn("w:bookmarkStart"):
                name = child.get(qn("w:name"), "")
                bm_id = child.get(qn("w:id"))
                if any(name.startswith(pfx) for pfx in prefixes):
                    synthetic_ids.add(bm_id)
                    p_elem.remove(child)
                    count += 1
            elif child.tag == qn("w:bookmarkEnd"):
                bm_id = child.get(qn("w:id"))
                if bm_id in synthetic_ids:
                    p_elem.remove(child)
                    count += 1

    # 2. Second pass: check direct body container elements (tbl_bm_)
    for elem in list(doc.element.body):
        if elem.tag == qn("w:bookmarkStart"):
            name = elem.get(qn("w:name"), "")
            bm_id = elem.get(qn("w:id"))
            if any(name.startswith(pfx) for pfx in prefixes):
                synthetic_ids.add(bm_id)
                doc.element.body.remove(elem)
                count += 1
        elif elem.tag == qn("w:bookmarkEnd"):
            bm_id = elem.get(qn("w:id"))
            if bm_id in synthetic_ids:
                doc.element.body.remove(elem)
                count += 1

    # 3. Third pass: check related parts (footnotes, endnotes, headers, footers)
    for rel_id, part in doc.part.related_parts.items():
        if hasattr(part, "_element") and part._element is not None:
            for p_elem in part._element.findall(f".//{qn('w:p')}"):
                for child in list(p_elem):
                    if child.tag == qn("w:bookmarkStart"):
                        name = child.get(qn("w:name"), "")
                        bm_id = child.get(qn("w:id"))
                        if any(name.startswith(pfx) for pfx in prefixes):
                            synthetic_ids.add(bm_id)
                            p_elem.remove(child)
                            count += 1
                    elif child.tag == qn("w:bookmarkEnd"):
                        bm_id = child.get(qn("w:id"))
                        if bm_id in synthetic_ids:
                            p_elem.remove(child)
                            count += 1

    return count


def _build_bookmark_para_index(doc) -> dict:
    """Builds an O(1) lookup index from bookmark names to their containing paragraphs,
    searching all paragraphs including those inside w:sdt/w:sdtContent elements."""
    import docx.text.paragraph
    index = {}
    for p_elem in doc.element.body.iter(qn("w:p")):
        for child in p_elem:
            if child.tag == qn("w:bookmarkStart"):
                name = child.get(qn("w:name"), "")
                if name:
                    index[name] = docx.text.paragraph.Paragraph(p_elem, doc)
    return index


def _normalize_match_text(t: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "", t or "").lower()


_W_DEL_TAGS = (qn("w:del"), qn("w:moveFrom"))
_W_INS_TAGS = (qn("w:ins"), qn("w:moveTo"))


def _docx_para_views(p_el):
    """(final, original) text of a DOCX paragraph: changes accepted / rejected.

    python-docx's Paragraph.text skips every run inside w:ins and w:del, so a
    paragraph with tracked changes never matched its own HTML block."""
    final, orig = [], []
    for t in p_el.iter(qn("w:t"), qn("w:delText")):
        anc = [a.tag for a in t.iterancestors()]
        in_del = t.tag == qn("w:delText") or any(a in _W_DEL_TAGS for a in anc)
        in_ins = any(a in _W_INS_TAGS for a in anc)
        if not in_del:
            final.append(t.text or "")
        if not in_ins:
            orig.append(t.text or "")
    return "".join(final), "".join(orig)


def _html_block_views(el):
    """(final, original) text of an HTML block: tracked changes accepted / rejected."""
    final, orig = [], []

    def walk(node, in_ins, in_del):
        if not isinstance(node.tag, str):
            return
        cls = " %s " % (node.get("class") or "")
        d = in_del or node.tag == "del" or " tc-delete " in cls
        i = in_ins or node.tag == "ins" or " tc-insert " in cls
        if node.text:
            if not d:
                final.append(node.text)
            if not i:
                orig.append(node.text)
        for ch in node:
            walk(ch, i, d)
            if ch.tail:
                if not in_del:
                    final.append(ch.tail)
                if not in_ins:
                    orig.append(ch.tail)

    walk(el, False, False)
    return "".join(final), "".join(orig)


def _views_match(a, b) -> bool:
    """Two (final, original) text pairs belong to the same paragraph."""
    af, ao = (_normalize_match_text(x) for x in a)
    bf, bo = (_normalize_match_text(x) for x in b)
    if not (af or ao or bf or bo):
        return True
    if af and bf and _is_paragraph_text_match(af, bf):
        return True
    if ao and bo and _is_paragraph_text_match(ao, bo):
        return True
    return False


def _is_paragraph_text_match(t1: str, t2: str) -> bool:
    n1 = _normalize_match_text(t1)
    n2 = _normalize_match_text(t2)
    if not n1 and not n2:
        return True
    if not n1 or not n2:
        return False
    if n1 == n2:
        return True
    if len(n1) >= 6 and len(n2) >= 6:
        if n1[:30] in n2 or n2[:30] in n1:
            return True
    return False


# ─── Footnotes / endnotes ────────────────────────────────────────────────────

_NOTE_CONTAINER_CLASSES = {"notes", "note", "NotesContainer", "FootnoteContent", "EndnoteContent"}
_BLOCK_TAGS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li")


def _classes(el) -> set:
    return set((el.get("class") or "").split()) if isinstance(el.tag, str) else set()


def _is_note_content(el) -> bool:
    """True for an HTML block that belongs to a footnote/endnote, not to the body."""
    if el.get("data-note-para") is not None:
        return True
    bm = el.get("data-bookmark") or ""
    if bm.startswith(("fnpara_bm_", "enpara_bm_")):
        return True
    for anc in el.iterancestors():
        if anc.tag in ("section", "div") and _classes(anc) & _NOTE_CONTAINER_CLASSES:
            return True
    return False


def _is_trailing_blank_after_notes(el) -> bool:
    """The empty paragraph the editor keeps after the last block (here: the notes
    sections) is not a new body paragraph."""
    if el.tag != "p" or (el.text_content() or "").strip() or len(el.xpath(".//img|.//*[@data-omml]")):
        return False
    return any(sib.tag == "section" and "notes" in _classes(sib) for sib in el.itersiblings(preceding=True))


def _is_editor_list_placeholder(el) -> bool:
    """An empty list item the editor made up, never a paragraph of the DOCX.

    DOCX→XHTML writes a list that starts at level 2 as <ol><ol><li>…: ProseMirror
    cannot hold a list inside a list without an item, so it ends the outer list
    with an empty <li><p></p></li>. That <p> has no bookmark, no data-para-idx
    and no content; written back it would add one blank paragraph per list on
    every save.
    """
    if el.tag != "p" or el.get("data-bookmark") or el.get("data-para-idx") is not None:
        return False
    parent = el.getparent()
    if parent is None or parent.tag != "li":
        return False
    if _normalize_match_text(el.text_content()):
        return False
    # Anything that is content without text (picture, equation, note, comment, change).
    return not el.xpath(".//img | .//math | .//ins | .//del"
                        " | .//*[@data-omml or @data-note-ref or @data-comment-id or @data-math]")


def _note_ref_key(el):
    """(kind, id) for a note reference element (new note-ref or the old FootnoteRef span)."""
    cls = _classes(el)
    if "note-ref" in cls:
        kind, nid = el.get("data-note"), el.get("data-note-id")
    elif "FootnoteRef" in cls or "EndnoteRef" in cls:
        kind, nid = ("footnote" if "FootnoteRef" in cls else "endnote"), el.get("data-id")
    else:
        return None
    if kind not in word_notes.KINDS or not nid:
        return None
    return kind, nid


def _refs_in_tracked_deletions(doc) -> dict:
    """Note ids whose reference sits inside a tracked deletion (w:del) in the body."""
    out = {k: set() for k in word_notes.KINDS}
    body = doc.element.body
    for d in body.iter(qn("w:del")):
        for el in d.iter(qn("w:footnoteReference"), qn("w:endnoteReference")):
            kind = word_notes.kind_of_ref(el)
            if kind:
                out[kind].add(el.get(qn("w:id")))
    return out


def _note_block_children(div) -> list:
    out = []
    for el in div.iter(*_BLOCK_TAGS):
        if el.tag == "li" and any(c.tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6") for c in el.iterdescendants()):
            continue
        out.append(el)
    return out


# ─── Core Delta Saving Engine ────────────────────────────────────────────────

class XhtmlToDocxDeltaEngine:
    """Apply HTML edits back to the DOCX in-place using unique tracking bookmarks."""

    def convert(
        self,
        html_path: str,
        out_docx_path: str,
        username: str = "WYSIWYG Editor",
        comments_by_uuid: dict | None = None,
        comment_records: list | None = None,
    ) -> str:
        """Patch the DOCX from the edited HTML.

        ``username`` is the Word author for NEW tracked changes (the review stage name,
        e.g. "S4c_TE"); changes already in the file keep their data-author.
        ``comment_records`` (word_comments.CommentRecord) are the CMS comments: they drive
        comments.xml / commentsExtended.xml / people.xml. ``comments_by_uuid`` is the
        older text-only form, kept for callers that have no records.
        After the call ``self.comment_assignments`` maps comment uuid -> w:id written.
        """
        if not os.path.exists(html_path):
            raise RuntimeError(f"Input HTML not found: {html_path}")
        if not os.path.exists(out_docx_path):
            raise RuntimeError(f"Target DOCX not found: {out_docx_path}")

        # ── SAVE PROFILE (delta engine) ─────────────────────────────
        # Phase timings logged for every save so we can tell whether
        # the bottleneck is HTML parsing, paragraph matching, the
        # doc.save ZIP write, ``write_comment_parts``, or the
        # ``enable_track_revisions`` extract+rezip. Grep key:
        # ``save.profile.delta phase=<name> ms=<int>``.
        import time as _time
        _d_t0 = _time.perf_counter()
        _d_phases: list[tuple[str, int]] = []

        def _d_phase(name: str, start: float) -> None:
            dt_ms = int((_time.perf_counter() - start) * 1000)
            _d_phases.append((name, dt_ms))
            logger.info("save.profile.delta phase=%s ms=%d", name, dt_ms)

        _t = _time.perf_counter()
        # Parse saved HTML content
        with open(html_path, "r", encoding="utf-8") as f:
            html_content = f.read()
        _d_phase("read_html_file", _t)

        _t = _time.perf_counter()
        # lxml does not accept XML encoding declaration in unicode strings
        html_cleaned = re.sub(r'^\s*<\?xml[^>]*\?>', '', html_content)
        root = lxml.html.fromstring(html_cleaned)
        _d_phase("lxml_parse_html", _t)

        _t = _time.perf_counter()
        doc = Document(out_docx_path)
        _d_phase("python_docx_open", _t)

        # Snapshot bulk-ins signatures from the ORIGINAL DOCX, before the
        # patches start rewriting paragraphs. The import path identifies the
        # same signatures and unwraps them, so the editor HTML has no <ins>
        # tags for them and patched paragraphs come out clean. Paragraphs
        # the matcher skips (duplicate-text chapter outlines, running heads)
        # would otherwise keep their original w:ins and quietly reintroduce
        # the whole-document-green display on reopen. The final sweep below
        # uses this snapshot to clear the leftovers; computing it here lets
        # the sweep rely on the ORIGINAL file's coverage ratio instead of
        # the heavily-patched tree's.
        try:
            from app.processing.docx_to_xhtml_runs import _detect_bulk_insert_signatures
            self._bulk_ins_signatures_pre_save = _detect_bulk_insert_signatures(doc)
        except Exception:
            logger.exception("bulk-ins signature snapshot failed; sweep will fall back to live detection")
            self._bulk_ins_signatures_pre_save = set()

        _t = _time.perf_counter()
        self._doc_drawings = snapshot_document_drawings(doc)
        _d_phase("snapshot_drawings", _t)
        patched = 0
        # Comment plumbing — shared state across all paragraph patches.
        # `_comment_state` tracks:
        #   - assigned:  uuid → docx w:id (int)  (each uuid gets exactly one id)
        #   - texts:     uuid → comment body text (from the DB)
        # Populated during traversal (each `<span data-comment-id>` allocates
        # a w:id) and drained into word/comments.xml after all paragraphs
        # are patched. Using a shared dict keeps the id space consistent
        # even when the same uuid appears in multiple places (rare but
        # possible if the mark got split across formatting boundaries).
        records = {r.uuid: r for r in (comment_records or [])}
        replies: dict[str, list[str]] = {}
        for r in records.values():
            if r.parent_uuid and not r.deleted:
                replies.setdefault(r.parent_uuid, []).append(r.uuid)
        known_wids = [r.wid for r in records.values() if r.wid is not None]
        self._comment_state = {
            # uuid -> w:id; records that already have a Word id keep it
            "assigned": {u: r.wid for u, r in records.items() if r.wid is not None},
            "texts": dict(comments_by_uuid or {}),
            "records": records,
            "replies": replies,
            "next_id": max([_next_docx_comment_id(doc), *[w + 1 for w in known_wids]]),
            # w:id -> paragraphs whose markers were cleared (to re-anchor a comment the
            # edited HTML lost, instead of silently dropping it)
            "cleared": {},
        }
        self.comment_assignments = self._comment_state["assigned"]

        # Footnotes / endnotes: note-refs and notes in the HTML; notes added in the
        # editor ("new-…") get their Word id before any paragraph is written.
        self.note_events = []
        self._notes = self._prepare_notes(root, doc)

        _t = _time.perf_counter()
        # Build bookmark paragraph index for O(1) lookups
        para_index = _build_bookmark_para_index(doc)
        _d_phase("bookmark_para_index", _t)

        # Collect all table cell w:p elements so non-table matching never targets a table cell
        claimed_target_paras = set()
        for tbl in doc.tables:
            for row in tbl.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        claimed_target_paras.add(p._p)

        _t = _time.perf_counter()
        # 1. Structural table patching: matches HTML tables to DOCX tables,
        # aligns cells via grid coordinates, and updates paragraphs directly inside each w:tc.
        tbl_patched, tbl_claimed_paras = self._patch_tables(root, doc, username)
        patched += tbl_patched
        claimed_target_paras.update(tbl_claimed_paras)
        _d_phase("patch_tables", _t)

        # Build positional paragraph list matching docx_to_xhtml_runs body_p_map (includes body, table cell, and SDT paragraphs)
        import docx.text.paragraph
        all_body_paras = [docx.text.paragraph.Paragraph(p, doc) for p in doc.element.body.iter(qn("w:p"))]

        # Collect non-table body paragraphs in document order for sequential alignment
        doc_body_paras = []
        for el in doc.element.body:
            tag = el.tag.split("}")[-1]
            if tag == "p":
                doc_body_paras.append(docx.text.paragraph.Paragraph(el, doc))
            elif tag == "sdt":
                for p in el.iter(qn("w:p")):
                    doc_body_paras.append(docx.text.paragraph.Paragraph(p, doc))

        # 2. Find all HTML paragraphs, headings, list items, and page breaks OUTSIDE tables
        all_elements = root.xpath("//p | //h1 | //h2 | //h3 | //h4 | //h5 | //h6 | //li | //div[contains(@class, 'page-break')] | //hr[contains(@class, 'page-break')]")
        
        # Filter out table elements and nested li elements to prevent parent-child double matching
        html_blocks = []
        for el in all_elements:
            if any(parent.tag == "table" for parent in el.iterancestors()):
                continue
            # Note text is written into footnotes.xml / endnotes.xml (_patch_notes), never
            # matched to or inserted into the body. Old pages: NotesContainer divs and
            # note paragraphs that lost their container (fnpara_bm_ / enpara_bm_).
            if _is_note_content(el) or _is_trailing_blank_after_notes(el):
                continue
            if el.tag == "li":
                has_nested_block = any(child.tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6") for child in el.iterdescendants())
                if has_nested_block:
                    continue
            if _is_editor_list_placeholder(el):
                continue
            html_blocks.append(el)

        doc_body_pos = {dp._p: i for i, dp in enumerate(doc_body_paras)}

        # Text matching compares like with like: (accepted, rejected) views on both
        # sides. A paragraph is claimed before it is patched, so a cached view of an
        # unclaimed paragraph stays valid.
        _pv_cache = {}

        def pviews(p):
            v = _pv_cache.get(p._p)
            if v is None:
                v = _pv_cache[p._p] = _docx_para_views(p._p)
            return v

        _bv_cache = {}

        def bviews(el):
            v = _bv_cache.get(el)
            if v is None:
                v = _bv_cache[el] = _html_block_views(el)
            return v

        last_target_para = None
        last_doc_body_idx = -1
        _t_patch = _time.perf_counter()
        _n_html_blocks = len(html_blocks)

        for idx, block_el in enumerate(html_blocks):
            is_page_break = block_el.tag in ("div", "hr") and "page-break" in (block_el.get("class") or "")
            if is_page_break:
                # The converter emits a page-break block for each break-only paragraph
                # (docx_to_xhtml_runs._is_page_break_only). Claim that paragraph again
                # (untouched), so a resave neither drops the break nor adds a second one.
                existing = None
                for d_idx in range(last_doc_body_idx + 1, min(len(doc_body_paras), last_doc_body_idx + 4)):
                    cand = doc_body_paras[d_idx]
                    if cand._p in claimed_target_paras:
                        continue
                    if _is_page_break_only(cand._p):
                        existing = (d_idx, cand)
                        break
                    if any(_normalize_match_text(x) for x in pviews(cand)):
                        break
                if existing is not None:
                    last_doc_body_idx, cand = existing
                    claimed_target_paras.add(cand._p)
                    last_target_para = cand
                    continue
                # A page break the user added in the editor: a new break paragraph after
                # the last placed one.
                if last_target_para is not None:
                    try:
                        from docx.enum.text import WD_BREAK
                        new_p_el = OxmlElement("w:p")
                        last_target_para._p.addnext(new_p_el)
                        new_p = Paragraph(new_p_el, doc)
                        new_p.add_run().add_break(WD_BREAK.PAGE)
                        last_target_para = new_p
                        claimed_target_paras.add(new_p_el)
                        patched += 1
                    except Exception as e:
                        logger.warning(f"Failed to insert page break in delta: {e}")
                    continue
                # Nothing placed yet: before the nearest upcoming bookmarked element.
                target_para = None
                for next_el in html_blocks[idx + 1:]:
                    next_bm = next_el.get("data-bookmark")
                    if next_bm:
                        target_para = para_index.get(next_bm) or _find_note_para_by_bookmark(doc, next_bm)
                        if target_para:
                            break
                if target_para:
                    try:
                        from docx.enum.text import WD_BREAK
                        p = target_para.insert_paragraph_before()
                        p.add_run().add_break(WD_BREAK.PAGE)
                        patched += 1
                        logger.info("Inserted DOCX page break in delta engine successfully.")
                    except Exception as e:
                        logger.warning(f"Failed to insert page break in delta: {e}")
                continue

            b_txt = block_el.text_content().strip()
            bm_name = block_el.get("data-bookmark")
            target_para = None
            # An empty block "matches" every empty paragraph in the document. Text
            # cannot place it, so it may only take a paragraph right next to the
            # last match: a far-away hit moves the cursor past real content, and
            # every block after it is then inserted or written in the wrong place
            # (Review Questions copied in between the end tables).
            b_empty = not _normalize_match_text(b_txt)
            b_views = bviews(block_el)

            def _near_cursor(p, slack=3):
                pos = doc_body_pos.get(p._p)
                if pos is None:
                    return False
                return last_doc_body_idx < pos <= last_doc_body_idx + slack

            # 1. Bookmark match
            if bm_name:
                cand = para_index.get(bm_name) or _find_note_para_by_bookmark(doc, bm_name)
                if cand and cand._p not in claimed_target_paras:
                    target_para = cand

            # 2. Position match with text verification
            if target_para is None:
                para_idx_str = block_el.get("data-para-idx")
                if para_idx_str is not None:
                    try:
                        p_i = int(para_idx_str)
                        if 0 <= p_i < len(all_body_paras):
                            cand = all_body_paras[p_i]
                            if (cand._p not in claimed_target_paras
                                    and _views_match(pviews(cand), b_views)
                                    and (not b_empty or _near_cursor(cand))):
                                target_para = cand
                    except ValueError:
                        pass

            # 3. Search in doc_body_paras around last_doc_body_idx with text match
            if target_para is None and b_empty:
                cand_idx = last_doc_body_idx + 1
                if cand_idx < len(doc_body_paras):
                    cand = doc_body_paras[cand_idx]
                    if cand._p not in claimed_target_paras and not any(
                            _normalize_match_text(x) for x in pviews(cand)):
                        target_para = cand
                        last_doc_body_idx = cand_idx
            elif target_para is None:
                best_cand = None
                best_dist = 999999
                best_idx = -1
                start_search = max(0, last_doc_body_idx + 1)
                for d_idx in range(start_search, len(doc_body_paras)):
                    cand = doc_body_paras[d_idx]
                    if cand._p in claimed_target_paras:
                        continue
                    if _views_match(pviews(cand), b_views):
                        dist = abs(d_idx - (last_doc_body_idx + 1))
                        if dist < best_dist:
                            best_dist = dist
                            best_cand = cand
                            best_idx = d_idx
                            if dist == 0:
                                break
                if best_cand is None and last_doc_body_idx > 0:
                    for d_idx in range(max(0, last_doc_body_idx - 5), last_doc_body_idx + 1):
                        cand = doc_body_paras[d_idx]
                        if cand._p in claimed_target_paras:
                            continue
                        if _views_match(pviews(cand), b_views):
                            best_cand = cand
                            best_idx = d_idx
                            break

                if best_cand is not None:
                    target_para = best_cand
                    last_doc_body_idx = best_idx

            # 4. In-place edit fallback: if text was modified in the editor,
            # verify if the next unclaimed doc_body_para was modified in-place.
            # Never for an empty block: it would blank out the next paragraph's text.
            if target_para is None and not b_empty:
                cand_idx = last_doc_body_idx + 1
                if cand_idx < len(doc_body_paras):
                    cand = doc_body_paras[cand_idx]
                    if cand._p not in claimed_target_paras:
                        future_match = False
                        for f_idx in range(idx + 1, min(len(html_blocks), idx + 8)):
                            if _views_match(pviews(cand), bviews(html_blocks[f_idx])):
                                future_match = True
                                break
                        if not future_match:
                            target_para = cand
                            last_doc_body_idx = cand_idx

            # 5. Truly newly added paragraph by the user in the editor
            is_new_para = False
            if target_para is None:
                if last_target_para is not None:
                    try:
                        new_p_el = OxmlElement("w:p")
                        last_target_para._p.addnext(new_p_el)
                        target_para = Paragraph(new_p_el, doc)
                        is_new_para = True
                        logger.info(f"Inserted new DOCX paragraph after last_target_para for: '{b_txt[:30]}'")
                    except Exception as ins_err:
                        logger.warning(f"Failed to insert new DOCX paragraph: {ins_err}")

            if not target_para:
                continue

            claimed_target_paras.add(target_para._p)
            last_target_para = target_para
            if target_para._p in doc_body_pos:
                last_doc_body_idx = doc_body_pos[target_para._p]

            # HTML from before page-break blocks shows a break-only paragraph as an
            # empty block: leave it as it is, or patching its runs deletes the break.
            if (b_empty and not is_new_para and _is_page_break_only(target_para._p)
                    and not block_el.xpath(".//img | .//*[local-name()='math']")):
                continue

            if block_el.tag == "li":
                new_style = _determine_list_style(block_el)
            else:
                # data-style-label holds one style name, which may contain spaces ("Heading 2",
                # "List Paragraph"); only the class attribute is a space-separated list.
                label = (block_el.get("data-style-label") or "").strip()
                classes = (block_el.get("class") or "").split()
                new_style = label or (classes[0] if classes else "Normal")
                if new_style in ("Normal", "MsoNormal", ""):
                    new_style = "Normal"
                new_style = normalize_structural_tag_case(new_style)

            # 1. Retrieve the exact paragraph node resolved via bookmark or positional data-para-idx
            para = target_para
            
            if not para:
                logger.info(f"Paragraph for block not found in DOCX (skip in-place)")
                continue

            # 1b. A new paragraph takes the paragraph formatting of the document's own
            # paragraphs (same style nearby, else the one it follows): with none it
            # shows the bare style - publisher colours, shading, page breaks.
            if is_new_para:
                try:
                    _copy_template_ppr(target_para._p, new_style, doc_body_paras,
                                       last_doc_body_idx, doc)
                except Exception as tpl_err:
                    logger.warning(f"Could not copy paragraph formatting for new paragraph: {tpl_err}")

            # 2. Update paragraph-level style if changed
            try:
                _ensure_paragraph_style(doc, new_style)
                if not para.style or para.style.name != new_style:
                    para.style = new_style
            except Exception as style_err:
                logger.warning(f"Could not apply style '{new_style}' via python-docx, forcing XML: {style_err}")
                try:
                    # Fallback to direct XML injection if style name is missing in document template
                    pPr = para._p.get_or_add_pPr()
                    for existing in pPr.findall(qn("w:pStyle")):
                        pPr.remove(existing)
                    pStyle = etree.SubElement(pPr, qn("w:pStyle"))
                    pStyle.set(qn("w:val"), new_style)
                    pPr.insert(0, pStyle)
                except Exception:
                    pass

            # 2b. Sync paragraph alignment (text-align) from HTML style → w:jc
            try:
                inline_style = (block_el.get("style") or "").lower()
                align_match = re.search(r"text-align\s*:\s*(left|center|right|justify)", inline_style)
                pPr = para._p.get_or_add_pPr()
                for existing in pPr.findall(qn("w:jc")):
                    # values the editor cannot show (start, end, distribute, …) are kept
                    if not align_match and (existing.get(qn("w:val")) or "") not in (
                            "left", "center", "right", "both", "justify"):
                        continue
                    pPr.remove(existing)
                if align_match:
                    val = align_match.group(1)
                    jc_val = "both" if val == "justify" else val
                    jc = OxmlElement("w:jc")
                    jc.set(qn("w:val"), jc_val)
                    pPr.append(jc)
            except Exception as align_err:
                logger.warning(f"Failed to sync alignment for bookmark {bm_name}: {align_err}")

            # 3. Patch paragraph runs strictly in-place
            try:
                self._patch_paragraph_runs(para, block_el, doc, username)
                patched += 1
            except Exception as exc:
                logger.warning(f"Failed to patch runs for paragraph bookmark {bm_name}: {exc}", exc_info=True)

        _d_phases.append(("match_and_patch_paragraphs", int((_time.perf_counter() - _t_patch) * 1000)))
        logger.info(
            "save.profile.delta phase=match_and_patch_paragraphs ms=%d html_blocks=%d",
            _d_phases[-1][1], _n_html_blocks,
        )

        _t = _time.perf_counter()
        try:
            patched += self._patch_notes(doc, username)
        except Exception as note_err:
            logger.warning(f"Footnote/endnote patch failed: {note_err}", exc_info=True)
        try:
            self._finalize_notes(doc)
        except Exception as note_err:
            logger.warning(f"Footnote/endnote clean-up failed: {note_err}", exc_info=True)
        _d_phase("patch_notes", _t)

        logger.info(f"Lossless Bookmark Delta patch: {patched} paragraph(s) updated in-place.")

        _t = _time.perf_counter()
        # Insert unanchored top-level images pasted into the editor (if any fell
        # outside bookmarked paragraphs). Images inside paragraphs/table cells are
        # restored or embedded in-place by _patch_paragraph_runs.
        try:
            insert_unanchored_new_images(
                root, doc, para_index, find_note_fn=_find_note_para_by_bookmark
            )
        except Exception as img_err:
            logger.warning(f"Failed to insert pasted images: {img_err}", exc_info=True)
        _d_phase("insert_unanchored_images", _t)

        _t = _time.perf_counter()
        # Renumber every drawing's non-visual property ID sequentially so no two
        # pictures collide (Word for Mac paints duplicates as blank rectangles).
        try:
            renumber_drawing_ids(doc)
        except Exception as id_err:
            logger.warning(f"Failed to renumber drawing IDs: {id_err}", exc_info=True)
        _d_phase("renumber_drawing_ids", _t)

        # Guarantee every citation/bibliography character style referenced by
        # the just-rebuilt runs has a highlight fill in styles.xml. Without
        # this, spans authored in the editor (e.g. class="cite_bib") emit a
        # <w:rStyle w:val="citebib"/> that resolves to a style with no shading
        # and Word renders the run plainly — losing the highlight the user saw.
        _t = _time.perf_counter()
        try:
            from app.processing.reference_char_style_applicator import (
                ensure_reference_char_style_highlights,
            )
            ensure_reference_char_style_highlights(doc)
        except Exception as ref_err:
            logger.warning(f"Failed to ensure reference char style highlights: {ref_err}")
        _d_phase("ensure_ref_char_styles", _t)

        # No apply_final_docx_formatting here: a save keeps the file's own look.
        # Forcing Times New Roman 12 into every style and double spacing onto every
        # paragraph changed how a manuscript looks on every save (publisher styles
        # with colours, shading and page breaks came through). A "final manuscript
        # format" is an export step of its own, not part of saving an edit.

        _t = _time.perf_counter()
        # Comment markers: drop deleted comments, re-anchor comments the edited HTML
        # lost (to the paragraph that held them), one range per comment.
        records = self._comment_state.get("records") or {}
        if records:
            try:
                self._finalize_comment_markers(doc)
            except Exception as cm_err:
                logger.warning(f"Comment marker cleanup failed: {cm_err}", exc_info=True)
        _d_phase("finalize_comment_markers", _t)

        # Final bulk-ins sweep. The import path already unwraps bulk-wrap
        # w:ins signatures, so the editor HTML does not carry <ins> tags
        # for them; patched paragraphs therefore come out clean on save.
        # Paragraphs the matcher could not claim (duplicate-text chapter
        # outlines, running heads) keep their original w:ins untouched,
        # which would quietly reintroduce the whole-document-green
        # display on reopen. Using the PRE-save signature snapshot avoids
        # the chicken-and-egg where post-patch coverage has dropped below
        # the detector's threshold. Non-bulk w:ins are untouched.
        _t = _time.perf_counter()
        signatures = getattr(self, "_bulk_ins_signatures_pre_save", set())
        if signatures:
            try:
                from docx.oxml.ns import qn as _qn
                body = doc.element.body
                W_AUTHOR = _qn("w:author")
                W_DATE = _qn("w:date")
                removed = 0
                for ins in list(body.iter(_qn("w:ins"))):
                    key = (ins.get(W_AUTHOR) or "", ins.get(W_DATE) or "")
                    if key not in signatures:
                        continue
                    parent = ins.getparent()
                    if parent is None:
                        continue
                    idx = list(parent).index(ins)
                    for child in list(ins):
                        parent.insert(idx, child)
                        idx += 1
                    if ins.tail and idx > 0:
                        sib = parent[idx - 1]
                        sib.tail = (sib.tail or "") + ins.tail
                    parent.remove(ins)
                    removed += 1
                if removed:
                    logger.info("bulk-ins sweep: removed %d leftover w:ins on save", removed)
            except Exception:
                logger.exception("bulk-ins sweep failed; save proceeds with the DOCX as-is")
        _d_phase("bulk_ins_sweep", _t)

        # Save atomically
        _t = _time.perf_counter()
        tmp_path = out_docx_path + ".delta.tmp"
        doc.save(tmp_path)
        _d_phase("doc_save_zip", _t)

        # Flush any Query-created AQ comments into word/comments.xml so the
        # <w:commentRangeStart/End> + <w:commentReference> markers emitted
        # during traversal have matching <w:comment> bodies. Without this
        # Word treats the range markers as orphans and silently drops the
        # comments on load. We rewrite the zip directly rather than going
        # through python-docx's XmlPart because the XmlPart computes its
        # blob from an internal element tree, so any change to `_blob`
        # after loading is lost on re-save.
        _t = _time.perf_counter()
        try:
            if records:
                from app.processing.word_comments import write_comment_parts
                write_comment_parts(tmp_path, list(records.values()), self._comment_state["assigned"])
            else:
                _flush_comments_into_docx_zip(tmp_path, self._comment_state, author=username)
        except Exception as cmt_err:
            logger.warning(f"Failed to flush comments part: {cmt_err}", exc_info=True)
        _d_phase("write_comment_parts", _t)

        # Ensure revision tracking is enabled
        _t = _time.perf_counter()
        try:
            from app.processing.manuscript_core.fixer import enable_track_revisions
            enable_track_revisions(Path(tmp_path))
        except Exception as exc:
            logger.warning(f"Could not enable track revisions: {exc}")
        _d_phase("enable_track_revisions", _t)

        _t = _time.perf_counter()
        os.replace(tmp_path, out_docx_path)
        _d_phase("os_replace_final", _t)

        _total_ms = int((_time.perf_counter() - _d_t0) * 1000)
        logger.info(
            "save.profile.delta phase=total ms=%d breakdown=%s",
            _total_ms, ",".join(f"{n}:{ms}" for n, ms in _d_phases),
        )

        logger.info(f"Lossless Delta-patched DOCX saved: {out_docx_path}")
        return out_docx_path

    # ── Footnotes / endnotes ────────────────────────────────────────────────

    def _prepare_notes(self, root, doc) -> dict:
        refs = [el for el in root.iter() if isinstance(el.tag, str) and _note_ref_key(el)]
        note_divs = [el for el in root.iter("div")
                     if "note" in _classes(el) and el.get("data-note") in word_notes.KINDS and el.get("data-note-id")]
        sections = [el for el in root.iter("section") if "notes" in _classes(el)]
        # "Aware" HTML comes from this importer: a reference missing from it was deleted in
        # the editor. Older pages showed references as plain digits, so there a missing
        # reference is put back instead.
        aware = bool(note_divs or sections or any("note-ref" in _classes(el) for el in refs))
        new_ids: dict = {}
        for el in [*refs, *note_divs]:
            key = _note_ref_key(el) if el.tag != "div" else (el.get("data-note"), el.get("data-note-id"))
            if not key or not key[1].startswith("new") or key in new_ids:
                continue
            real = word_notes.next_note_id(doc, key[0])
            word_notes.new_note(doc, key[0], real)
            new_ids[key] = str(real)

        def mapped(key):
            return (key[0], new_ids.get(key, key[1]))

        settings = {}
        for sec in sections:
            kind = sec.get("data-note")
            if kind in word_notes.KINDS:
                settings[kind] = {
                    "pos": sec.get("data-pos"), "num_fmt": sec.get("data-num-fmt"),
                    "num_start": sec.get("data-num-start"), "num_restart": sec.get("data-num-restart"),
                }
        return {
            "aware": aware,
            "new_ids": new_ids,
            "html_refs": {mapped(_note_ref_key(el)) for el in refs},
            "listed": {mapped((d.get("data-note"), d.get("data-note-id"))) for d in note_divs},
            "note_divs": note_divs,
            "settings": settings,
            "orig_refs": word_notes.reference_ids_in_body(doc),
            "orig_deleted_refs": _refs_in_tracked_deletions(doc),
            "orig_labels": word_notes.note_labels(doc),
            "orig_settings": word_notes.read_note_settings(doc),
            "emitted": set(),
            "created": {(k[0], v) for k, v in new_ids.items()},
        }

    def _patch_notes(self, doc, username: str) -> int:
        st = getattr(self, "_notes", None)
        if not st:
            return 0
        patched = 0
        for div in st["note_divs"]:
            kind = div.get("data-note")
            nid = st["new_ids"].get((kind, div.get("data-note-id")), div.get("data-note-id"))
            note = word_notes.find_note(doc, kind, nid)
            part = word_notes.notes_part(doc, kind)
            if note is None or part is None:
                logger.info(f"{kind} {nid} is not in the file; skipped")
                continue
            blocks = _note_block_children(div)
            if not blocks:
                continue  # an empty note in the HTML never wipes the note in the file
            info_style = "FootnoteText" if kind == "footnote" else "EndnoteText"
            docx_paras = note.findall(qn("w:p"))
            used: set = set()
            last = None
            for hp in blocks:
                target = None
                try:
                    i = int(hp.get("data-note-para"))
                    if 0 <= i < len(docx_paras) and i not in used:
                        target = docx_paras[i]
                        used.add(i)
                except (TypeError, ValueError):
                    pass
                if target is None:
                    target = OxmlElement("w:p")
                    ppr = OxmlElement("w:pPr")
                    ps = OxmlElement("w:pStyle")
                    ps.set(qn("w:val"), info_style)
                    ppr.append(ps)
                    target.append(ppr)
                    if last is not None:
                        last.addnext(target)
                    elif docx_paras:
                        docx_paras[0].addprevious(target)
                    else:
                        note.append(target)
                last = target
                para = word_notes.note_paragraph(target, part)
                label = (hp.get("data-style-label") or "").strip()
                if label and label != word_notes.note_paragraph_style(para, info_style):
                    try:
                        sid = doc.styles[label].style_id
                    except Exception:
                        sid = label.replace(" ", "")
                    ppr = target.find(qn("w:pPr"))
                    if ppr is None:
                        ppr = OxmlElement("w:pPr")
                        target.insert(0, ppr)
                    for old in ppr.findall(qn("w:pStyle")):
                        ppr.remove(old)
                    ps = OxmlElement("w:pStyle")
                    ps.set(qn("w:val"), sid)
                    ppr.insert(0, ps)
                try:
                    self._patch_paragraph_runs(para, hp, doc, username)
                    patched += 1
                except Exception as exc:
                    logger.warning(f"Failed to patch {kind} {nid}: {exc}", exc_info=True)
            # Paragraphs removed from the note in the editor
            for i, p in enumerate(docx_paras):
                if i not in used:
                    note.remove(p)
            # The note's own number (w:footnoteRef) starts its first paragraph
            if not any(word_notes.is_mark_run(r, kind) for r in note.iter(qn("w:r"))):
                first = note.find(qn("w:p"))
                if first is not None:
                    ppr = first.find(qn("w:pPr"))
                    mark = word_notes.make_mark_run(kind)
                    if ppr is not None:
                        ppr.addnext(mark)
                    else:
                        first.insert(0, mark)
        return patched

    def _finalize_notes(self, doc) -> None:
        st = getattr(self, "_notes", None)
        if not st:
            return
        body_refs = word_notes.reference_ids_in_body(doc)
        removed: list = []
        if st["aware"]:
            for kind in word_notes.KINDS:
                for note in list(word_notes.iter_notes(doc, kind)):
                    nid = note.get(qn("w:id"))
                    if nid in body_refs[kind]:
                        continue
                    was_referenced = nid in st["orig_refs"][kind]
                    # Deleted in the editor with Track Changes off: reference and note gone.
                    # A note added this round whose reference never arrived is dropped too.
                    if (was_referenced and (kind, nid) not in st["listed"]) or (kind, nid) in st["created"]:
                        note.getparent().remove(note)
                        logger.info(f"Removed {kind} {nid}: its reference was deleted")
                        if was_referenced:
                            removed.append((kind, nid))
            # Footnote & Endnote settings, written only when they changed
            for kind, values in (st.get("settings") or {}).items():
                try:
                    if word_notes.set_note_properties(doc, kind, **values):
                        logger.info(f"Updated {kind} numbering: {values}")
                except Exception as e:
                    logger.warning(f"Could not write {kind} settings: {e}")
        try:
            self.note_events = self._note_events(doc, st, body_refs, removed)
        except Exception as e:
            logger.warning(f"Could not summarise note changes: {e}")

    @staticmethod
    def _note_events(doc, st, body_refs, removed) -> list:
        """What this save did to notes, for the stage audit trail."""
        events: list = []
        labels = word_notes.note_labels(doc)
        title = {"footnote": "Footnote", "endnote": "Endnote"}
        for kind, nid in sorted(st["created"]):
            if nid in body_refs[kind]:
                events.append({"action": "add_note",
                               "detail": f"{title[kind]} {labels.get((kind, nid)) or nid} added"})
        tracked = _refs_in_tracked_deletions(doc)
        for kind in word_notes.KINDS:
            for nid in sorted(tracked[kind] - st["orig_deleted_refs"][kind]):
                lab = st["orig_labels"].get((kind, nid)) or nid
                events.append({"action": "delete_note", "detail": f"{title[kind]} {lab} deleted (tracked)"})
        for kind, nid in removed:
            lab = st["orig_labels"].get((kind, nid)) or nid
            events.append({"action": "delete_note", "detail": f"{title[kind]} {lab} deleted"})
        after = word_notes.read_note_settings(doc)
        for kind in word_notes.KINDS:
            old, new = st["orig_settings"].get(kind) or {}, after.get(kind) or {}
            if old == new:
                continue
            parts = []
            if old.get("num_fmt") != new.get("num_fmt") or old.get("num_start") != new.get("num_start"):
                start = int(new.get("num_start") or 1)
                parts.append(", ".join(word_notes.format_number(i, new.get("num_fmt") or "decimal")
                                       for i in range(start, start + 3)))
            if old.get("num_restart") != new.get("num_restart"):
                parts.append({"continuous": "continuous numbering", "eachSect": "restart each section",
                              "eachPage": "restart each page"}.get(new.get("num_restart"), str(new.get("num_restart"))))
            if old.get("pos") != new.get("pos"):
                parts.append({"pageBottom": "bottom of page", "beneathText": "below text",
                              "docEnd": "end of document", "sectEnd": "end of section"}.get(new.get("pos"), str(new.get("pos"))))
            events.append({"action": "note_format",
                           "detail": f"{title[kind]}s: " + "; ".join(parts or ["numbering changed"])})
        return events

    @staticmethod
    def _restore_reference(p_elem, ref_run, key) -> None:
        """Put an original reference run back (old pages showed it as a plain superscript id)."""
        kind, nid = key
        for r in p_elem.iter(qn("w:r")):
            text = "".join(t.text or "" for t in r.iter(qn("w:t"))).strip()
            va = r.find(f"{qn('w:rPr')}/{qn('w:vertAlign')}")
            if text == nid and va is not None and va.get(qn("w:val")) == "superscript":
                r.addprevious(ref_run)
                r.getparent().remove(r)
                return
        p_elem.append(ref_run)

    def _finalize_comment_markers(self, doc) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from app.processing.word_comments import (
            normalize_comment_markers, referenced_comment_ids, remove_comment_markers,
        )
        state = self._comment_state
        records = state["records"]
        by_wid = {str(w): records[u] for u, w in state["assigned"].items() if u in records}
        deleted = {w for w, r in by_wid.items() if r.deleted}
        # A deleted parent takes its replies along
        deleted_parents = {r.uuid for r in records.values() if r.deleted}
        for w, r in by_wid.items():
            if r.parent_uuid in deleted_parents:
                deleted.add(w)
        remove_comment_markers(doc, deleted)

        present = referenced_comment_ids(doc)
        for wid, paras in state["cleared"].items():
            if wid in present or wid in deleted:
                continue
            rec = by_wid.get(wid)
            if rec is not None and rec.deleted:
                continue
            first, last = paras[0], paras[-1]
            start = OxmlElement("w:commentRangeStart")
            start.set(qn("w:id"), wid)
            ppr = first.find(qn("w:pPr"))
            if ppr is not None:
                ppr.addnext(start)
            else:
                first.insert(0, start)
            end = OxmlElement("w:commentRangeEnd")
            end.set(qn("w:id"), wid)
            last.append(end)
            ref_r = OxmlElement("w:r")
            ref = OxmlElement("w:commentReference")
            ref.set(qn("w:id"), wid)
            ref_r.append(ref)
            last.append(ref_r)
        normalize_comment_markers(doc)

    def _patch_tables(self, root, doc, username: str) -> tuple[int, set]:
        """Dedicated structural table patching: matches HTML tables to DOCX tables,
        aligns cells via grid coordinates, and updates paragraphs directly inside each w:tc."""
        patched_count = 0
        claimed_para_elements = set()
        html_tables = root.xpath("//table")
        if not html_tables or not doc.tables:
            return 0, claimed_para_elements

        # Build table index by bookmark if present
        tbl_bm_index = {}
        for tbl in doc.tables:
            tbl_elem = tbl._element
            parent = tbl_elem.getparent()
            parent_children = list(parent) if parent is not None else []
            try:
                t_idx = parent_children.index(tbl_elem)
                for idx in range(t_idx - 1, -1, -1):
                    elem = parent_children[idx]
                    if elem.tag == qn("w:bookmarkStart"):
                        name = elem.get(qn("w:name"), "")
                        if name.startswith("tbl_bm_"):
                            tbl_bm_index[name] = tbl
                            break
                    elif elem.tag in (qn("w:tbl"), qn("w:p")):
                        break
            except (ValueError, TypeError):
                pass

        for t_idx, html_tbl in enumerate(html_tables):
            # Match docx table: by bookmark first, fallback to positional index
            docx_tbl = None
            tbl_bm = html_tbl.get("data-bookmark")
            if tbl_bm and tbl_bm in tbl_bm_index:
                docx_tbl = tbl_bm_index[tbl_bm]
            elif t_idx < len(doc.tables):
                docx_tbl = doc.tables[t_idx]

            if docx_tbl is None:
                continue

            docx_tr_elements = docx_tbl._tbl.findall(qn("w:tr"))
            html_rows = html_tbl.xpath(".//tr")

            # Grid mapping for docx table to locate non-continuation w:tc elements per row
            active_vmerges = {}
            row_non_continue_tcs = []

            for r_idx, tr in enumerate(docx_tr_elements):
                tcs = tr.findall(qn("w:tc"))
                col_ptr = 0
                non_cont = []

                for tc in tcs:
                    tcPr = tc.find(qn("w:tcPr"))
                    grid_span = 1
                    if tcPr is not None:
                        gs_elem = tcPr.find(qn("w:gridSpan"))
                        if gs_elem is not None:
                            try:
                                grid_span = int(gs_elem.get(qn("w:val"), 1))
                            except (ValueError, TypeError):
                                grid_span = 1

                    vmerge_val = None
                    if tcPr is not None:
                        vm_elem = tcPr.find(qn("w:vMerge"))
                        if vm_elem is not None:
                            vmerge_val = vm_elem.get(qn("w:val"), "continue")
                            if vmerge_val is None:
                                vmerge_val = "continue"

                    if vmerge_val == "continue" and col_ptr in active_vmerges:
                        # continuation of vertical merge
                        pass
                    elif vmerge_val == "restart":
                        for c in range(col_ptr, col_ptr + grid_span):
                            active_vmerges[c] = True
                        non_cont.append(tc)
                    else:
                        for c in range(col_ptr, col_ptr + grid_span):
                            active_vmerges.pop(c, None)
                        non_cont.append(tc)

                    col_ptr += grid_span

                row_non_continue_tcs.append(non_cont)

            # Handle user added rows in editor
            for new_r_idx in range(len(docx_tr_elements), len(html_rows)):
                tr_html = html_rows[new_r_idx]
                new_tr = OxmlElement("w:tr")
                docx_tbl._tbl.append(new_tr)
                new_non_cont = []
                for cell_html in tr_html.xpath("./td | ./th"):
                    new_tc = OxmlElement("w:tc")
                    new_tr.append(new_tc)
                    new_tcPr = OxmlElement("w:tcPr")
                    new_tc.append(new_tcPr)
                    cs = 1
                    try:
                        cs = int(cell_html.get("colspan", "1"))
                    except (ValueError, TypeError):
                        cs = 1
                    if cs > 1:
                        gs = OxmlElement("w:gridSpan")
                        gs.set(qn("w:val"), str(cs))
                        new_tcPr.append(gs)
                    new_p = OxmlElement("w:p")
                    new_tc.append(new_p)
                    new_non_cont.append(new_tc)
                row_non_continue_tcs.append(new_non_cont)
                docx_tr_elements.append(new_tr)

            # Handle user deleted rows in editor
            if len(html_rows) < len(docx_tr_elements):
                for excess_tr in docx_tr_elements[len(html_rows):]:
                    docx_tbl._tbl.remove(excess_tr)
                docx_tr_elements = docx_tr_elements[:len(html_rows)]
                row_non_continue_tcs = row_non_continue_tcs[:len(html_rows)]

            # Patch each cell
            import docx.text.paragraph
            for r_idx, tr_html in enumerate(html_rows):
                if r_idx >= len(row_non_continue_tcs):
                    break
                docx_tcs = row_non_continue_tcs[r_idx]
                html_cells = tr_html.xpath("./td | ./th")

                for c_idx, cell_html in enumerate(html_cells):
                    if c_idx >= len(docx_tcs):
                        new_tc = OxmlElement("w:tc")
                        docx_tr_elements[r_idx].append(new_tc)
                        new_tcPr = OxmlElement("w:tcPr")
                        new_tc.append(new_tcPr)
                        new_p = OxmlElement("w:p")
                        new_tc.append(new_p)
                        docx_tcs.append(new_tc)

                    tc = docx_tcs[c_idx]

                    # Extract block elements inside cell
                    cell_blocks = cell_html.xpath("./p | ./h1 | ./h2 | ./h3 | ./h4 | ./h5 | ./h6 | ./li")
                    if not cell_blocks:
                        cell_blocks = [cell_html]

                    tc_p_elements = tc.findall(qn("w:p"))
                    if not tc_p_elements:
                        new_p = OxmlElement("w:p")
                        tc.append(new_p)
                        tc_p_elements = [new_p]

                    tc_paras = [docx.text.paragraph.Paragraph(p, doc) for p in tc_p_elements]

                    for p_i, block_el in enumerate(cell_blocks):
                        if p_i < len(tc_paras):
                            target_para = tc_paras[p_i]
                        else:
                            new_p = OxmlElement("w:p")
                            tc_paras[-1]._p.addnext(new_p)
                            target_para = docx.text.paragraph.Paragraph(new_p, doc)
                            tc_paras.append(target_para)

                        claimed_para_elements.add(target_para._p)

                        # Sync style label
                        p_label = (block_el.get("data-style-label") or "").strip()
                        if not p_label:
                            classes = (block_el.get("class") or "").split()
                            p_label = classes[0] if classes else "Normal"
                        if p_label in ("Normal", "MsoNormal", ""):
                            p_label = "Normal"
                        p_label = normalize_structural_tag_case(p_label)

                        try:
                            pPr = target_para._p.get_or_add_pPr()
                            pStyle = OxmlElement("w:pStyle")
                            pStyle.set(qn("w:val"), p_label)
                            for existing in pPr.findall(qn("w:pStyle")):
                                pPr.remove(existing)
                            pPr.insert(0, pStyle)
                        except Exception:
                            pass

                        # Sync alignment
                        inline_style = (block_el.get("style") or "").lower()
                        align_match = re.search(r"text-align\s*:\s*(left|center|right|justify)", inline_style)
                        try:
                            pPr = target_para._p.get_or_add_pPr()
                            for existing in pPr.findall(qn("w:jc")):
                                pPr.remove(existing)
                            if align_match:
                                val = align_match.group(1)
                                jc_val = "both" if val == "justify" else val
                                jc = OxmlElement("w:jc")
                                jc.set(qn("w:val"), jc_val)
                                pPr.append(jc)
                        except Exception:
                            pass

                        # Patch runs in-place
                        try:
                            self._patch_paragraph_runs(target_para, block_el, doc, username)
                            patched_count += 1
                        except Exception as p_err:
                            logger.warning(f"Failed to patch runs in table cell paragraph: {p_err}")

                    # Remove excess paragraphs in tc if user deleted them
                    if len(cell_blocks) < len(tc_paras):
                        for excess_p in tc_paras[len(cell_blocks):]:
                            tc.remove(excess_p._p)

                    # Sync cell vertical-align if set
                    cell_style = (cell_html.get("style") or "").lower()
                    valign_match = re.search(r"vertical-align\s*:\s*(top|middle|bottom)", cell_style)
                    if valign_match:
                        v_val = valign_match.group(1)
                        v_docx = "center" if v_val == "middle" else v_val
                        tcPr = tc.get_or_add_tcPr()
                        for existing in tcPr.findall(qn("w:vAlign")):
                            tcPr.remove(existing)
                        vAlign_el = OxmlElement("w:vAlign")
                        vAlign_el.set(qn("w:val"), v_docx)
                        tcPr.append(vAlign_el)

        return patched_count, claimed_para_elements

    def _patch_paragraph_runs(self, para, html_el, doc, username: str) -> None:
        """Modifies and synchronizes runs inside `<w:p>` completely in-place by rebuilding them."""
        import re
        import uuid
        from datetime import datetime, timezone
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from lxml import etree
        from docx.opc.constants import RELATIONSHIP_TYPE

        p_elem = para._element
        # Snapshot existing Word drawings/pict/object elements BEFORE clearing runs
        # so unchanged or resized images restore their exact original OOXML & media.
        para_drawings = snapshot_paragraph_drawings(p_elem)

        # Footnote / endnote references and a note's own number (w:footnoteRef) are rebuilt
        # from the original runs, so their style, id and custom mark survive the rebuild.
        from copy import deepcopy as _deepcopy
        saved_refs: dict = {}
        mark_runs: list = []
        for r in p_elem.iter(qn("w:r")):
            for tag in (qn("w:footnoteReference"), qn("w:endnoteReference")):
                ref = r.find(tag)
                if ref is not None and ref.get(qn("w:id")) is not None:
                    saved_refs.setdefault((word_notes.kind_of_ref(ref), ref.get(qn("w:id"))), _deepcopy(r))
            if word_notes.is_mark_run(r) and r.getparent() is p_elem:
                mark_runs.append(r)
        emitted_refs: set = set()
        notes_state = getattr(self, "_notes", None)

        # 1. Clear existing runs, ins, del, hyperlinks, math, direct drawings, and run-level
        # bookmarks (r_bm_*). Also clear user-visible bookmarks (bib_*, ref_*,
        # user-named) because their positions are anchored to run indices that
        # we're about to rebuild — the DOCX→XHTML converter emitted them as
        # `<a data-bookmark data-bookmark-role="existing">` in HTML, so the
        # traversal below will re-emit them at the correct positions. We keep
        # our own paragraph-level structural bookmarks (p_bm_*, tbl_bm_*, etc.)
        # since those aren't inside the run stream. The math elements
        # (m:oMath / m:oMathPara) live in a different XML namespace and would
        # survive a plain localname-only match — we match on localname here
        # because both namespaces use these tag names uniquely.
        _run_stream_bm_prefixes = ("r_bm_",)
        for child in list(p_elem):
            tag_name = etree.QName(child.tag).localname
            if tag_name in ('r', 'ins', 'del', 'hyperlink', 'sdt', 'oMath', 'oMathPara', 'drawing', 'pict', 'object',
                            'moveFrom', 'moveTo', 'moveFromRangeStart', 'moveFromRangeEnd',
                            'moveToRangeStart', 'moveToRangeEnd'):
                # moves are re-emitted from the HTML (del/ins with data-move)
                p_elem.remove(child)
            elif tag_name in ('commentRangeStart', 'commentRangeEnd'):
                # commentReference lives inside <w:r> so it's dropped by the
                # w:r branch above; the paragraph-level range markers need
                # to be cleared separately so re-saves don't accumulate
                # stale start/end pairs from prior rounds. The traversal
                # re-emits them from the HTML's comment spans; remember the
                # paragraph so a comment the HTML lost can be re-anchored.
                cid = child.get(qn('w:id'))
                if cid is not None and getattr(self, "_comment_state", None) is not None:
                    self._comment_state["cleared"].setdefault(cid, []).append(p_elem)
                p_elem.remove(child)
            elif tag_name in ('bookmarkStart', 'bookmarkEnd'):
                name = child.get(qn('w:name'), '') or ''
                is_structural = any(
                    name.startswith(p) for p in
                    ("p_bm_", "tbl_bm_", "cell_bm_", "fnpara_bm_", "enpara_bm_")
                )
                is_ghost = name == "_GoBack"
                if is_structural or is_ghost:
                    continue
                # Everything else — r_bm_*, bib_*, ref_*, Bookmark1, user
                # names — gets stripped now and re-emitted by the traversal
                # from the HTML's data-bookmark markers.
                p_elem.remove(child)

        # ISO 8601 timestamp with UTC timezone
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        
        # Track unique revision/bookmark IDs
        next_id = _shared_id_counter(doc)  # shared across paragraphs: ids never repeat
        # Track user-authored bookmark names (data-bookmark-role set) already
        # emitted in this traversal — a Reference Review REF{n} mark can
        # render as multiple <a> chunks when the paragraph has mixed
        # formatting, and Word bookmark names must be unique per document.
        emitted_named_bookmarks: set = set()

        def parse_style(style_str):
            if not style_str:
                return {}
            styles = {}
            for pair in style_str.split(';'):
                if ':' in pair:
                    key, val = pair.split(':', 1)
                    styles[key.strip().lower()] = val.strip()
            return styles

        small_caps_depth = [0]  # > 0 while inside a small-caps element (see the traverse wrapper)

        # Original run formatting (data-rpr of the enclosing converter run span) and
        # what new text inherits: the previous original run, else the paragraph mark.
        base_rpr_stack: list = []
        last_base_rpr = [None]
        _ppr = p_elem.find(qn("w:pPr"))
        para_mark_rpr = _ppr.find(qn("w:rPr")) if _ppr is not None else None

        def add_rich_run(parent_element, text, bold=False, italic=False, underline=False, strike=False, color=None, bg_color=None, font_size=None, font_name=None, superscript=False, subscript=False, is_link=False, is_del=False, char_style=None):
            if not text:
                return
            r = OxmlElement('w:r')

            is_structured_ref_run = bool(
                char_style
                and (char_style.startswith("bib_") or char_style.startswith("cite_"))
            )
            actual_style_id = None
            if char_style and char_style != "Default Paragraph Font":
                actual_style_id = char_style
                if doc is not None and hasattr(doc, "styles") and doc.styles is not None:
                    try:
                        actual_style_id = doc.styles[char_style].style_id
                    except Exception:
                        pass
            if base_rpr_stack:
                base = _clean_base_rpr(base_rpr_stack[-1])
            else:
                base = _clean_base_rpr(last_base_rpr[0] if last_base_rpr[0] is not None else para_mark_rpr,
                                       for_new_text=True)
            rPr = _merge_run_rpr(
                base, bold=bold, italic=italic, underline=underline, strike=strike,
                color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                superscript=superscript, subscript=subscript,
                small_caps=small_caps_depth[0] > 0, char_style_id=actual_style_id,
                structured_ref=is_structured_ref_run,
            )
            if len(rPr):
                r.append(rPr)
            # A tab is <w:tab/>, as in the original run, not a tab character in w:t.
            for k, seg in enumerate(text.split('\t')):
                if k:
                    r.append(OxmlElement('w:tab'))
                if not seg:
                    continue
                t = OxmlElement('w:delText' if is_del else 'w:t')
                if seg.startswith(' ') or seg.endswith(' '):
                    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                t.text = seg
                r.append(t)
            parent_element.append(r)

        # Helper to wrap children in a bookmark Start/End
        def wrap_in_bookmark(parent_xml, bm_name, process_content_fn):
            bm_start = OxmlElement("w:bookmarkStart")
            bm_start.set(qn("w:id"), str(next_id[0]))
            bm_start.set(qn("w:name"), bm_name)

            bm_end = OxmlElement("w:bookmarkEnd")
            bm_end.set(qn("w:id"), str(next_id[0]))

            next_id[0] += 1

            parent_xml.append(bm_start)
            process_content_fn(parent_xml)
            parent_xml.append(bm_end)

        def traverse(el, parent_xml, bold=False, italic=False, underline=False, strike=False, color=None, bg_color=None, font_size=None, font_name=None, superscript=False, subscript=False, is_link=False, char_style=None, is_del=False):
            tag = el.tag.split('}')[-1].lower() if isinstance(el.tag, str) else ""

            style_str = el.get("style", "")
            styles = parse_style(style_str)

            has_bold_style = "font-weight" in styles and styles["font-weight"].strip().lower() in ("bold", "700")
            has_underline_style = "text-decoration" in styles and "underline" in styles["text-decoration"].strip().lower()
            has_italic_style = "font-style" in styles and styles["font-style"].strip().lower() == "italic"
            has_strike_style = "text-decoration" in styles and "line-through" in styles["text-decoration"].strip().lower()

            # Tracked-change and review marks are DISPLAY styling in the editor (green insertions,
            # red deletions, yellow finding highlights). Their colours must never become real
            # font colours in the DOCX: an inserted fix would stay green after it is accepted.
            el_class = (el.get("class") or "").lower()
            is_review_mark = tag in ("ins", "del") or any(
                c in el_class for c in ("tc-insert", "tc-delete", "occurrence", "finding-highlight", "search-match"))

            node_color = color
            if "color" in styles and not is_review_mark:
                parsed = _css_color_to_hex(styles["color"])
                if parsed and parsed.upper() not in _REVIEW_DISPLAY_COLORS:
                    node_color = parsed

            node_bg = bg_color
            if is_review_mark:
                pass
            elif "background-color" in styles:
                parsed = _css_color_to_hex(styles["background-color"])
                if parsed and parsed.upper() not in _REVIEW_DISPLAY_COLORS:
                    node_bg = parsed
            elif "background" in styles:
                parsed = _css_color_to_hex(styles["background"])
                if parsed and parsed.upper() not in _REVIEW_DISPLAY_COLORS:
                    node_bg = parsed

            # TipTap Highlight extension renders <mark data-color="#hex" style="background-color: rgb(...)">.
            # If the inline style fails (e.g. 'inherit'), fall back to the data-color attribute.
            if tag == "mark" and not node_bg:
                parsed = _css_color_to_hex(el.get("data-color") or "")
                if parsed:
                    node_bg = parsed

            node_font_size = font_size
            if "font-size" in styles:
                sz_val = styles["font-size"].strip()
                match = re.match(r"(\d+(\.\d+)?)\s*(pt|px)?", sz_val)
                if match:
                    val = float(match.group(1))
                    unit = match.group(3)
                    if unit == "px":
                        node_font_size = round(val * 0.75, 1)
                    else:
                        node_font_size = val

            # Parse character style from class — only on span elements
            _CAPTION_CHAR_STYLES = {"FigureCitation", "TableCitation", "FIG-NUM", "TN"}
            node_char_style = char_style
            if tag == "span":
                classes = (el.get("class") or "").split()
                style_match = next(
                    (c for c in classes
                     if c.startswith("bib_") or c.startswith("cite_")
                     or (c.isalpha() and c.islower())
                     or c in _CAPTION_CHAR_STYLES),
                    None,
                )
                if style_match:
                    node_char_style = style_match

            current_bold = bold or tag in ('strong', 'b') or has_bold_style
            current_italic = italic or tag in ('em', 'i') or has_italic_style
            current_underline = underline or tag == 'u' or has_underline_style
            current_strike = strike or tag in ('s', 'strike') or has_strike_style
            current_super = superscript or tag == 'sup' or styles.get("vertical-align") == "super"
            current_sub = subscript or tag == 'sub' or styles.get("vertical-align") == "sub"
            current_link = is_link or tag == 'a'

            current_xml_parent = parent_xml
            # is_del propagates from the parent (set by an enclosing <del>) so that
            # nested elements like <del><b>...</b></del> still emit w:delText.
            current_is_del = is_del

            replacement_text = el.get("data-replacement")
            if tag == 'span' and replacement_text is not None:
                author = el.get("data-author") or username
                date = el.get("data-date") or timestamp
                
                # 1. Deletion
                # Parse font-family
                node_font_name = font_name
                if "font-family" in styles:
                    raw_family = styles["font-family"].strip()
                    first_font = raw_family.split(',')[0].strip().replace("'", "").replace('"', '').strip()
                    node_font_name = first_font if first_font else None

                original_text = el.text or ""
                for child in el:
                    original_text += child.text or ""
                    if child.tail:
                        original_text += child.tail
                
                if original_text:
                    del_node = OxmlElement('w:del')
                    del_node.set(qn('w:id'), str(next_id[0]))
                    del_node.set(qn('w:author'), author)
                    del_node.set(qn('w:date'), date)
                    next_id[0] += 1
                    
                    add_rich_run(
                        del_node, original_text,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=None, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        is_del=True, char_style=node_char_style
                    )
                    current_xml_parent.append(del_node)
                
                # 2. Insertion
                if replacement_text:
                    ins_node = OxmlElement('w:ins')
                    ins_node.set(qn('w:id'), str(next_id[0]))
                    ins_node.set(qn('w:author'), author)
                    ins_node.set(qn('w:date'), date)
                    next_id[0] += 1
                    
                    add_rich_run(
                        ins_node, replacement_text,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=None, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        is_del=False, char_style=node_char_style
                    )
                    current_xml_parent.append(ins_node)
                
                # 3. Handle tail text of the span element (tail inherits parent's is_del scope)
                if el.tail:
                    add_rich_run(
                        parent_xml, el.tail,
                        bold=bold, italic=italic, underline=underline, strike=strike,
                        color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                        superscript=superscript, subscript=subscript, is_link=is_link,
                        is_del=is_del, char_style=char_style
                    )
                return

            if tag == 'span' and 'sdt-inline' in (el.get("class") or "").split():
                alias = el.get("data-alias") or ""
                tag_val = el.get("data-tag") or ""
                
                sdt = OxmlElement('w:sdt')
                sdtPr = OxmlElement('w:sdtPr')
                al = OxmlElement('w:alias')
                al.set(qn('w:val'), alias)
                sdtPr.append(al)
                tg = OxmlElement('w:tag')
                tg.set(qn('w:val'), tag_val)
                sdtPr.append(tg)
                sdt.append(sdtPr)
                
                sdtContent = OxmlElement('w:sdtContent')
                sdt.append(sdtContent)
                
                current_xml_parent.append(sdt)
                
                node_font_name = font_name
                if "font-family" in styles:
                    raw_family = styles["font-family"].strip()
                    first_font = raw_family.split(',')[0].strip().replace("'", "").replace('"', '').strip()
                    node_font_name = first_font if first_font else None

                if el.text:
                    add_rich_run(
                        sdtContent, el.text,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=node_bg, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        is_del=current_is_del, char_style=node_char_style
                    )
                for child in el:
                    traverse(
                        child, sdtContent,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=node_bg, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        char_style=node_char_style, is_del=current_is_del
                    )
                
                if el.tail:
                    add_rich_run(
                        parent_xml, el.tail,
                        bold=bold, italic=italic, underline=underline, strike=strike,
                        color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                        superscript=superscript, subscript=subscript, is_link=is_link,
                        is_del=is_del, char_style=char_style
                    )
                return

            if tag in ('ins', 'del'):
                # New changes are stamped with the review stage (username = "S4c_TE" …);
                # changes already in the file keep their author and date. Placeholder
                # names from older editor builds are replaced by the stage name.
                author = el.get("data-author") or ""
                if author.strip().lower() in ("", "unknown", "reviewer", "wysiwyg editor"):
                    author = username
                date = el.get("data-date") or timestamp
                move = (el.get("data-move") or "").lower()
                if move in ("from", "to"):
                    node_tag = 'w:moveFrom' if move == "from" else 'w:moveTo'
                    range_tag = 'w:moveFromRange' if move == "from" else 'w:moveToRange'
                    move_name = _move_name(author, date)
                    rs = OxmlElement(range_tag + 'Start')
                    rs.set(qn('w:id'), str(next_id[0]))
                    rs.set(qn('w:name'), move_name)
                    rs.set(qn('w:author'), author)
                    rs.set(qn('w:date'), date)
                    range_id = next_id[0]
                    next_id[0] += 1
                    parent_xml.append(rs)
                else:
                    node_tag = 'w:ins' if tag == 'ins' else 'w:del'
                    range_tag = None
                tc_node = OxmlElement(node_tag)
                tc_node.set(qn('w:id'), str(next_id[0]))
                tc_node.set(qn('w:author'), author)
                tc_node.set(qn('w:date'), date)
                next_id[0] += 1
                parent_xml.append(tc_node)
                if range_tag:
                    re_ = OxmlElement(range_tag + 'End')
                    re_.set(qn('w:id'), str(range_id))
                    parent_xml.append(re_)
                current_xml_parent = tc_node
                if tag == 'del' and move != "from":
                    current_is_del = True  # moved-from text keeps w:t, a deletion uses w:delText
            elif tag == 'a':
                href = el.get("href", "")
                if href:
                    try:
                        r_id = para.part.relate_to(href, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
                        link_node = OxmlElement('w:hyperlink')
                        link_node.set(qn('r:id'), r_id)
                        parent_xml.append(link_node)
                        current_xml_parent = link_node
                    except Exception as link_err:
                        logger.warning(f"Could not build hyperlink in python-docx: {link_err}")

            if tag == 'img':
                append_image_to_xml_parent(
                    current_xml_parent,
                    para,
                    el,
                    para_drawings=para_drawings,
                    doc_drawings=getattr(self, "_doc_drawings", None),
                )
                if el.tail:
                    add_rich_run(
                        parent_xml, el.tail,
                        bold=bold, italic=italic, underline=underline, strike=strike,
                        color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                        superscript=superscript, subscript=subscript, is_link=is_link,
                        is_del=is_del, char_style=char_style
                    )
                return

            if tag == 'math' or el.get("data-latex") or el.get("data-mathml") or el.get("data-omml"):
                omml_appended = False
                appended_omml_el = None  # so we can post-process wrapper formatting

                # Priority 1 — raw OMML round-trip. When the editor round-tripped
                # an unedited equation, data-omml carries the original DOCX bytes
                # (base64 of the <m:oMath> or <m:oMathPara>) and we inject them
                # back verbatim. This is byte-perfect for existing equations.
                raw_omml_b64 = el.get("data-omml") or ""
                if raw_omml_b64:
                    try:
                        import base64 as _b64
                        raw_xml = _b64.b64decode(raw_omml_b64)
                        omml_el = etree.fromstring(raw_xml)
                        current_xml_parent.append(omml_el)
                        appended_omml_el = omml_el
                        omml_appended = True
                    except Exception as raw_err:
                        logger.warning(f"Raw OMML round-trip failed, falling back to MathML: {raw_err}")

                # Priority 2 — MathML → OMML via mathml2omml.
                # Priority 3 — LaTeX → MathML → OMML.
                if not omml_appended:
                    import latex2mathml.converter
                    import mathml2omml

                    # Try each source in priority order; only give up (and
                    # emit the text run) if every conversion path fails.
                    mathml_attr = el.get("data-mathml") or ""
                    latex_attr = el.get("data-latex") or ""
                    sources = []
                    if mathml_attr:
                        sources.append(("data-mathml", mathml_attr))
                    if tag == 'math':
                        sources.append(("math element", etree.tostring(el, encoding="utf-8").decode("utf-8")))
                    if latex_attr:
                        try:
                            sources.append(("data-latex", latex2mathml.converter.convert(latex_attr)))
                        except Exception as lx_err:
                            logger.warning(f"latex→mathml failed for {latex_attr!r}: {lx_err}")

                    _M_NS_URI_LOCAL = "http://schemas.openxmlformats.org/officeDocument/2006/math"

                    for source_name, mathml_str in sources:
                        try:
                            # Some clients (Mathlive.getValue("math-ml")) return
                            # bare <mrow> without the <math> root. mathml2omml
                            # then emits <m:box> instead of <m:oMath>, which
                            # breaks etree parsing (undeclared m: prefix) and
                            # loses the equation. Force a <math> wrapper so the
                            # converter always produces a proper <m:oMath> root.
                            mm_str = mathml_str.strip()
                            if not mm_str.lstrip().startswith("<math"):
                                mm_str = (
                                    '<math xmlns="http://www.w3.org/1998/Math/MathML">'
                                    + mm_str + '</math>'
                                )

                            omml_str = mathml2omml.convert(mm_str)
                            # If the converter still didn't produce <m:oMath>,
                            # wrap it ourselves so the append below succeeds.
                            if "<m:oMath" not in omml_str:
                                omml_str = f'<m:oMath xmlns:m="{_M_NS_URI_LOCAL}">{omml_str}</m:oMath>'
                            elif "xmlns:m=" not in omml_str:
                                omml_str = omml_str.replace(
                                    "<m:oMath",
                                    f'<m:oMath xmlns:m="{_M_NS_URI_LOCAL}"',
                                    1,
                                )

                            omml_el = etree.fromstring(omml_str)
                            current_xml_parent.append(omml_el)
                            appended_omml_el = omml_el
                            omml_appended = True
                            break
                        except Exception as conv_err:
                            logger.warning(f"mathml→omml failed via {source_name}: {conv_err}")

                    if not omml_appended:
                        logger.warning(
                            f"All math conversions failed; falling back to plain text "
                            f"(latex={latex_attr!r}, mathml_len={len(mathml_attr)})"
                        )
                        text_fallback = latex_attr or el.text or ""
                        if text_fallback:
                            add_rich_run(
                                current_xml_parent, text_fallback,
                                bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                                color=node_color, bg_color=node_bg, font_size=node_font_size, font_name=node_font_name,
                                superscript=current_super, subscript=current_sub, is_link=current_link,
                                is_del=current_is_del, char_style=node_char_style
                            )

                # Post-process: apply wrapper formatting (Phase 2) to every
                # <m:r> inside the just-appended OMML. Injects a <m:rPr>
                # containing <w:rPr> with bold/italic/color/size/font — the
                # exact shape Word uses natively for styled math runs.
                if omml_appended and appended_omml_el is not None:
                    from app.processing.omml_wrapper_format import apply_wrapper_formatting
                    apply_wrapper_formatting(
                        appended_omml_el,
                        bold=el.get("data-wrapper-bold") == "true",
                        italic=el.get("data-wrapper-italic") == "true",
                        color=(el.get("data-wrapper-color") or "").lstrip("#"),
                        bg_color=(el.get("data-wrapper-bg") or "").lstrip("#"),
                        size_pt=el.get("data-wrapper-size") or "",
                        font_family=el.get("data-wrapper-font") or "",
                    )

                if el.tail:
                    add_rich_run(
                        parent_xml, el.tail,
                        bold=bold, italic=italic, underline=underline, strike=strike,
                        color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                        superscript=superscript, subscript=subscript, is_link=is_link,
                        is_del=is_del, char_style=char_style
                    )
                return

            bm_name = el.get("data-bookmark")

            # Parse font-family
            node_font_name = font_name
            if "font-family" in styles:
                raw_family = styles["font-family"].strip()
                first_font = raw_family.split(',')[0].strip().replace("'", "").replace('"', '').strip()
                node_font_name = first_font if first_font else None

            def process_text_and_children(xml_parent):
                if el.text:
                    add_rich_run(
                        xml_parent, el.text,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=node_bg, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        is_del=current_is_del, char_style=node_char_style
                    )
                for child in el:
                    traverse(
                        child, xml_parent,
                        bold=current_bold, italic=current_italic, underline=current_underline, strike=current_strike,
                        color=node_color, bg_color=node_bg, font_size=node_font_size, font_name=node_font_name,
                        superscript=current_super, subscript=current_sub, is_link=current_link,
                        char_style=node_char_style, is_del=current_is_del
                    )

            # Wrap in <w:bookmarkStart/w:bookmarkEnd> ONLY for explicit user/reference-review
            # bookmarks that carry a data-bookmark-role attribute (e.g. REF25 or bib_1/ref_5).
            # `missing` here is the marker stamped by stampBookmarks on an
            # in-text citation with no matching reference entry; once the
            # user resolves it via the Alt+R linking flow it stays as
            # `missing` + linked=true, so we must still emit a Word bookmark
            # for it — otherwise the citation ↔ reference relationship the
            # user just created would be dropped on export.
            # We emit the Word bookmark only on the first occurrence of a given name.
            bm_role = el.get("data-bookmark-role")
            is_named_user_bm = bool(bm_name) and bm_role in (
                "target", "source", "manual", "existing", "missing"
            ) and not bm_name.startswith("r_bm_")

            # AQ comment span — allocate a w:id for this uuid (once) and
            # bracket the produced runs with commentRangeStart/End + a
            # commentReference run. The <w:comment> body itself is written
            # into word/comments.xml after the whole doc is traversed
            # (see _flush_comments_part). Multiple traversals of the same
            # uuid reuse the same w:id so the bracket markers stay balanced.
            comment_uuid = el.get("data-comment-id") if tag == "span" else None
            comment_wid: int | None = None
            # The comment plus its replies (Word gives every reply its own range
            # over the same text). Duplicate start/end pairs from a mark split
            # over several runs are collapsed in normalize_comment_markers.
            comment_wids: list[int] = []
            if comment_uuid:
                state = self._comment_state
                recs = state["records"]
                rec = recs.get(comment_uuid)
                if recs and (rec is None or rec.deleted):
                    comment_uuid = None  # unknown to the CMS or deleted: no markers
            if comment_uuid:
                for u in [comment_uuid, *state["replies"].get(comment_uuid, [])]:
                    wid = state["assigned"].get(u)
                    if wid is None:
                        wid = state["next_id"]
                        state["next_id"] = wid + 1
                        state["assigned"][u] = wid
                    comment_wids.append(wid)
                comment_wid = comment_wids[0]
                for wid in comment_wids:
                    start = OxmlElement("w:commentRangeStart")
                    start.set(qn("w:id"), str(wid))
                    current_xml_parent.append(start)

            if is_named_user_bm and bm_name in emitted_named_bookmarks:
                process_text_and_children(current_xml_parent)
            elif is_named_user_bm:
                emitted_named_bookmarks.add(bm_name)
                wrap_in_bookmark(current_xml_parent, bm_name, process_text_and_children)
            else:
                process_text_and_children(current_xml_parent)

            if comment_wid is not None:
                for wid in comment_wids:
                    end = OxmlElement("w:commentRangeEnd")
                    end.set(qn("w:id"), str(wid))
                    current_xml_parent.append(end)
                for wid in comment_wids:
                    ref_r = OxmlElement("w:r")
                    ref = OxmlElement("w:commentReference")
                    ref.set(qn("w:id"), str(wid))
                    ref_r.append(ref)
                    current_xml_parent.append(ref_r)

            if el.tail:
                # Tail text sits outside the current element, so the inherited
                # is_del from the parent scope applies (not current_is_del).
                add_rich_run(
                    parent_xml, el.tail,
                    bold=bold, italic=italic, underline=underline, strike=strike,
                    color=color, bg_color=bg_color, font_size=font_size, font_name=font_name,
                    superscript=superscript, subscript=subscript, is_link=is_link,
                    is_del=is_del, char_style=char_style
                )

        # Small caps (font-variant: small-caps / the editor's smallCaps mark): applies to an
        # element's own text and children, never to its tail, so the depth counter is raised
        # around the element only and the tail is written in the parent's scope.
        _traverse_impl = traverse
        _run_keys = ("bold", "italic", "underline", "strike", "color", "bg_color", "font_size", "font_name",
                     "superscript", "subscript", "is_link", "is_del", "char_style")

        def traverse(el, parent_xml, **kw):  # noqa: F811 - wraps the traverse defined above
            st = parse_style(el.get("style", "") or "") if isinstance(el.tag, str) else {}
            small = ("small-caps" in (st.get("font-variant") or "").lower()
                     or "small-caps" in (el.get("class") or "").lower()) if isinstance(el.tag, str) else False
            if not small:
                return _traverse_impl(el, parent_xml, **kw)
            tail, el.tail = el.tail, None
            small_caps_depth[0] += 1
            try:
                _traverse_impl(el, parent_xml, **kw)
            finally:
                small_caps_depth[0] -= 1
                el.tail = tail
            if tail:
                add_rich_run(parent_xml, tail, **{k: kw[k] for k in _run_keys if k in kw})

        # Tracked formatting change (Word w:rPrChange), imported as
        # <span class="tc-format" data-author data-date data-old-rpr="base64 rPr">:
        # every run written for the span gets the w:rPrChange back, so Word still
        # shows "Formatted: …" by the original reviewer. The tail is outside it.
        _traverse_fmt_inner = traverse

        def traverse(el, parent_xml, **kw):  # noqa: F811 - wraps the traverse defined above
            if not (isinstance(el.tag, str) and "tc-format" in (el.get("class") or "").split()):
                return _traverse_fmt_inner(el, parent_xml, **kw)
            tail, el.tail = el.tail, None
            before = len(parent_xml)
            try:
                _traverse_fmt_inner(el, parent_xml, **kw)
            finally:
                el.tail = tail
            try:
                _apply_rpr_change(list(parent_xml)[before:], el, username, timestamp, next_id)
            except Exception as fmt_err:
                logger.warning(f"Could not restore tracked formatting change: {fmt_err}")
            if tail:
                add_rich_run(parent_xml, tail, **{k: kw[k] for k in _run_keys if k in kw})

        # Footnote / endnote reference (<sup class="note-ref"> or the old FootnoteRef span):
        # the original reference run, or a new one for a note added in the editor. Inside a
        # tracked deletion it stays a reference (Word removes the note on accept).
        _traverse_note_inner = traverse

        def traverse(el, parent_xml, **kw):  # noqa: F811 - wraps the traverse defined above
            key = _note_ref_key(el) if isinstance(el.tag, str) else None
            if key is None:
                return _traverse_note_inner(el, parent_xml, **kw)
            kind, nid = key
            if notes_state:
                nid = notes_state["new_ids"].get(key, nid)
            run = saved_refs.get((kind, nid))
            if run is not None:
                run = _deepcopy(run)
            else:
                run = word_notes.make_reference_run(kind, nid, custom_mark=el.get("data-custom-mark") or None)
            if kw.get("is_del"):
                for t in list(run.iter(qn("w:t"))):
                    t.tag = qn("w:delText")
            parent_xml.append(run)
            emitted_refs.add((kind, nid))
            if notes_state:
                notes_state["emitted"].add((kind, nid))
            if el.tail:
                add_rich_run(parent_xml, el.tail, **{k: kw[k] for k in _run_keys if k in kw})

        # A converter run span (<span data-run="1" data-rpr="…">): its text is written
        # on the original rPr (an empty one when the run had none). The tail belongs to
        # the parent, so it is written after the original is popped.
        _traverse_rpr_inner = traverse
        _rpr_cache: dict = {}

        def traverse(el, parent_xml, **kw):  # noqa: F811 - wraps the traverse defined above
            if not (isinstance(el.tag, str) and el.get("data-run") == "1"):
                return _traverse_rpr_inner(el, parent_xml, **kw)
            raw = el.get("data-rpr") or ""
            if raw not in _rpr_cache:
                _rpr_cache[raw] = _decode_rpr(raw) if raw else etree.Element(qn("w:rPr"))
            base = _rpr_cache[raw]
            if base is None:  # undecodable: behave as before (HTML formatting only)
                return _traverse_rpr_inner(el, parent_xml, **kw)
            tail, el.tail = el.tail, None
            base_rpr_stack.append(base)
            try:
                _traverse_rpr_inner(el, parent_xml, **kw)
            finally:
                base_rpr_stack.pop()
                el.tail = tail
            last_base_rpr[0] = base
            if tail:
                add_rich_run(parent_xml, tail, **{k: kw[k] for k in _run_keys if k in kw})

        # Parse root element's initial styles (if any)
        root_style = html_el.get("style", "")
        root_styles = parse_style(root_style)
        root_color = None
        if "color" in root_styles:
            root_color = _css_color_to_hex(root_styles["color"])
        root_bg = None
        if "background-color" in root_styles:
            root_bg = _css_color_to_hex(root_styles["background-color"])
        elif "background" in root_styles:
            root_bg = _css_color_to_hex(root_styles["background"])
        root_font_size = None
        if "font-size" in root_styles:
            sz_val = root_styles["font-size"].strip()
            match = re.match(r"(\d+(\.\d+)?)\s*(pt|px)?", sz_val)
            if match:
                val = float(match.group(1))
                unit = match.group(3)
                if unit == "px":
                    root_font_size = round(val * 0.75, 1)
                else:
                    root_font_size = val
        root_font_name = None
        if "font-family" in root_styles:
            raw_family = root_styles["font-family"].strip()
            first_font = raw_family.split(',')[0].strip().replace("'", "").replace('"', '').strip()
            root_font_name = first_font if first_font else None

        # Begin traversal
        if html_el.text:
            add_rich_run(p_elem, html_el.text, color=root_color, bg_color=root_bg, font_size=root_font_size, font_name=root_font_name)

        for child in html_el:
            traverse(child, p_elem, color=root_color, bg_color=root_bg, font_size=root_font_size, font_name=root_font_name)

        # The note's own number goes back at the start of the note paragraph
        if mark_runs:
            ppr = p_elem.find(qn("w:pPr"))
            anchor = ppr
            for r in mark_runs:
                if anchor is not None:
                    anchor.addnext(r)
                else:
                    p_elem.insert(0, r)
                anchor = r
        # References the HTML no longer carries. Pages from this importer: deleted in the
        # editor (or moved to another paragraph). Older pages showed a reference as a
        # plain superscript id, so it is put back where that id stands.
        if not (notes_state and notes_state["aware"]):
            for key, ref_run in saved_refs.items():
                if key not in emitted_refs:
                    self._restore_reference(p_elem, ref_run, key)


def _determine_list_style(li_el) -> str:
    # Walk up ancestors to count list containers
    parent = li_el.getparent()
    list_containers = []
    while parent is not None:
        if parent.tag in ("ul", "ol"):
            list_containers.append(parent.tag)
        parent = parent.getparent()
    
    if not list_containers:
        return "Normal"
    
    # The immediate list container is the first one in the list
    immediate_type = "bullet" if list_containers[0] == "ul" else "number"
    depth = len(list_containers)
    
    base_style = "List Bullet" if immediate_type == "bullet" else "List Number"
    if depth == 1:
        return base_style
    else:
        return f"{base_style} {depth}"


def apply_final_docx_formatting(doc):
    from docx.shared import Pt
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    # 1. Update Normal style so unstyled runs inherit Times New Roman 12pt double-spaced.
    try:
        normal_style = doc.styles['Normal']
        normal_style.font.name = 'Times New Roman'
        normal_style.font.size = Pt(12)
        normal_style.paragraph_format.line_spacing = 2.0
    except Exception as e:
        logger.warning(f"Could not set Normal style: {e}")

    # 2. Standardize all style definitions (and docDefaults) to Times New Roman 12pt.
    # This ensures every style name (H1, TN, T1, TXT, BIB, etc.) defined in styles.xml
    # inherits or specifies Times New Roman 12pt at the style definition level without
    # applying direct paragraph run overrides.
    try:
        styles_elm = doc.styles._element

        # Standardize docDefaults
        doc_defaults = styles_elm.find(qn('w:docDefaults'))
        if doc_defaults is not None:
            rpr_default = doc_defaults.find(qn('w:rPrDefault'))
            if rpr_default is not None:
                rpr = rpr_default.find(qn('w:rPr'))
                if rpr is None:
                    rpr = OxmlElement('w:rPr')
                    rpr_default.append(rpr)
                rfonts = rpr.find(qn('w:rFonts'))
                if rfonts is None:
                    rfonts = OxmlElement('w:rFonts')
                    rpr.append(rfonts)
                rfonts.set(qn('w:ascii'), 'Times New Roman')
                rfonts.set(qn('w:hAnsi'), 'Times New Roman')
                rfonts.set(qn('w:cs'), 'Times New Roman')
                rfonts.set(qn('w:eastAsia'), 'Times New Roman')
                for theme_attr in [qn('w:asciiTheme'), qn('w:hAnsiTheme'), qn('w:eastAsiaTheme'), qn('w:cstheme')]:
                    if theme_attr in rfonts.attrib:
                        del rfonts.attrib[theme_attr]
                sz = rpr.find(qn('w:sz'))
                if sz is None:
                    sz = OxmlElement('w:sz')
                    rpr.append(sz)
                sz.set(qn('w:val'), '24')
                sz_cs = rpr.find(qn('w:szCs'))
                if sz_cs is None:
                    sz_cs = OxmlElement('w:szCs')
                    rpr.append(sz_cs)
                sz_cs.set(qn('w:val'), '24')

        # Standardize every style defined in styles.xml
        for style_elm in styles_elm.findall(qn('w:style')):
            stype = style_elm.get(qn('w:type'))
            if stype in ('paragraph', 'character', 'table') or stype is None:
                rpr = style_elm.find(qn('w:rPr'))
                if rpr is None:
                    rpr = OxmlElement('w:rPr')
                    style_elm.append(rpr)
                rfonts = rpr.find(qn('w:rFonts'))
                if rfonts is None:
                    rfonts = OxmlElement('w:rFonts')
                    rpr.append(rfonts)
                rfonts.set(qn('w:ascii'), 'Times New Roman')
                rfonts.set(qn('w:hAnsi'), 'Times New Roman')
                rfonts.set(qn('w:cs'), 'Times New Roman')
                rfonts.set(qn('w:eastAsia'), 'Times New Roman')
                for theme_attr in [qn('w:asciiTheme'), qn('w:hAnsiTheme'), qn('w:eastAsiaTheme'), qn('w:cstheme')]:
                    if theme_attr in rfonts.attrib:
                        del rfonts.attrib[theme_attr]
                sz = rpr.find(qn('w:sz'))
                if sz is None:
                    sz = OxmlElement('w:sz')
                    rpr.append(sz)
                sz.set(qn('w:val'), '24')
                sz_cs = rpr.find(qn('w:szCs'))
                if sz_cs is None:
                    sz_cs = OxmlElement('w:szCs')
                    rpr.append(sz_cs)
                sz_cs.set(qn('w:val'), '24')
    except Exception as e:
        logger.warning(f"Could not standardize styles font/size: {e}")

    for para in doc.paragraphs:
        style_name = para.style.name if para.style else "Normal"
        is_list = "list" in style_name.lower() or "bullet" in style_name.lower() or "number" in style_name.lower()
        is_extract = any(x in style_name.lower() for x in ("extract", "quote", "ex"))
        if not is_list and not is_extract:
            para.paragraph_format.line_spacing = 2.0
