"""Run-anchored, structural-bookmarked DOCX → XHTML export for the WYSIWYG editor.

Ensures every paragraph, run, table, table cell, footnote, and endnote is mapped
using unique standard Word bookmarks to support precise, lossless, and in-place updates.
"""

import base64
import html
import logging
import uuid
import os
import re

import docx
from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from lxml import etree

from app.processing import word_notes  # registers footnotes/endnotes as live XML parts
from app.processing.omml_to_mathml import convert_omml_element
from app.processing.omml_to_latex import convert_omml_to_latex
from app.processing.omml_wrapper_format import detect_wrapper_formatting
from app.processing.word_image_utils import (
    drawing_element_to_html,
    paragraph_has_surrounding_text,
)

logger = logging.getLogger("app.processing.docx_to_xhtml_runs")

# Namespace URI for Office Math (OMML)
_M_NS_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _safe_escape(s, quote: bool = True) -> str:
    """Safe html.escape that handles None, int, or other non-string types gracefully."""
    if s is None:
        return ""
    return html.escape(str(s), quote=quote)


def _omml_element_to_math_span(omml_el, display: str = "inline") -> str:
    """Render an <m:oMath> or <m:oMathPara> as a TipTap math-node span.

    Emits: <span class="math-node" data-mathml="..." data-omml="<b64 xml>"
    data-display="inline|block">MathML</span>

    - data-mathml: inline MathML string, used by the editor to display the eq
      and by the delta engine as a fallback conversion source.
    - data-omml: base64 of the raw OMML XML — used by the delta engine for
      byte-perfect round-trip when the equation was not edited.
    """
    try:
        raw_xml = etree.tostring(omml_el, encoding="utf-8")
        omml_b64 = base64.b64encode(raw_xml).decode("ascii")
    except Exception as e:
        logger.warning(f"Failed to serialize OMML for preservation: {e}")
        omml_b64 = ""

    try:
        mathml_str = convert_omml_element(omml_el)
    except Exception as e:
        logger.warning(f"OMML→MathML conversion failed: {e}")
        text_fallback = html.escape("".join(omml_el.itertext()).strip() or "[equation]")
        mathml_str = (
            '<math xmlns="http://www.w3.org/1998/Math/MathML">'
            f'<mtext>{text_fallback}</mtext></math>'
        )

    # LaTeX is what actually feeds Mathlive's editor — its math-ml import is
    # flaky for some shapes we produce. Even an imperfect LaTeX is enough
    # because the raw OMML is preserved separately for lossless round-trip
    # and only replaces the OMML on an actual user edit.
    try:
        latex_str = convert_omml_to_latex(omml_el)
    except Exception as e:
        logger.warning(f"OMML→LaTeX conversion failed: {e}")
        latex_str = ""

    mathml_attr = html.escape(mathml_str, quote=True)
    omml_attr = html.escape(omml_b64, quote=True)
    latex_attr = html.escape(latex_str, quote=True)

    # Detect wrapper formatting so that when the user opens an existing
    # formatted equation, the outer toolbar's Bold/Italic/Color/etc. reflect
    # the current state and re-saving doesn't strip it.
    wrapper_attrs_html = ""
    try:
        wf = detect_wrapper_formatting(omml_el)
        if wf["bold"]:
            wrapper_attrs_html += ' data-wrapper-bold="true"'
        if wf["italic"]:
            wrapper_attrs_html += ' data-wrapper-italic="true"'
        if wf["color"]:
            wrapper_attrs_html += f' data-wrapper-color="#{html.escape(wf["color"], quote=True)}"'
        if wf["bg_color"]:
            wrapper_attrs_html += f' data-wrapper-bg="#{html.escape(wf["bg_color"], quote=True)}"'
        if wf["size_pt"]:
            wrapper_attrs_html += f' data-wrapper-size="{html.escape(wf["size_pt"], quote=True)}"'
        if wf["font_family"]:
            wrapper_attrs_html += f' data-wrapper-font="{html.escape(wf["font_family"], quote=True)}"'
    except Exception as e:
        logger.warning(f"Wrapper formatting detection failed: {e}")

    return (
        f'<span class="math-node" '
        f'data-latex="{latex_attr}" '
        f'data-mathml="{mathml_attr}" '
        f'data-omml="{omml_attr}" '
        f'data-display="{display}"'
        f'{wrapper_attrs_html}>'
        f"{mathml_str}"
        f"</span>"
    )

# Import canonical character styles to build an ID-to-Name map
try:
    from app.processing.reference_char_style_applicator import REFERENCE_CHAR_STYLES
except ImportError:
    REFERENCE_CHAR_STYLES = []

_STYLE_ID_MAP = {}
for _name in REFERENCE_CHAR_STYLES:
    _clean_id = _name.replace("_", "").replace("-", "").lower()
    _STYLE_ID_MAP[_clean_id] = _name


# ─── Track Changes Helpers ────────────────────────────────────────────────────

def _get_run_track_change_info(run):
    """
    Check if a run is inside a <w:ins> or <w:del> element.
    Returns: dict with 'type', 'author', 'date' or None if no track change.
    """
    if run._element is None:
        return None
    parent = run._element.getparent()
    if parent is not None:
        parent_tag = parent.tag
        if parent_tag == qn('w:ins'):
            return {
                'type': 'insertion',
                'author': parent.get(qn('w:author'), ''),
                'date': parent.get(qn('w:date'), ''),
            }
        elif parent_tag == qn('w:del'):
            return {
                'type': 'deletion',
                'author': parent.get(qn('w:author'), ''),
                'date': parent.get(qn('w:date'), ''),
            }
        # Also check grandparent (ins/del might wrap paragraph, not individual runs)
        grandparent = parent.getparent() if parent is not None else None
        if grandparent is not None:
            grandparent_tag = grandparent.tag
            if grandparent_tag == qn('w:ins'):
                return {
                    'type': 'insertion',
                    'author': grandparent.get(qn('w:author'), ''),
                    'date': grandparent.get(qn('w:date'), ''),
                }
            elif grandparent_tag == qn('w:del'):
                return {
                    'type': 'deletion',
                    'author': grandparent.get(qn('w:author'), ''),
                    'date': grandparent.get(qn('w:date'), ''),
                }
    return None


def _tc_attrs(tc_elem) -> str:
    """data-author / data-date / data-change-id of a w:ins / w:del / w:moveFrom / w:moveTo."""
    out = ""
    author = tc_elem.get(qn("w:author"))
    date = tc_elem.get(qn("w:date"))
    wid = tc_elem.get(qn("w:id"))
    if author:
        out += f' data-author="{html.escape(author, quote=True)}"'
    if date:
        out += f' data-date="{html.escape(date, quote=True)}"'
    if wid is not None:
        out += f' data-change-id="w{html.escape(wid, quote=True)}"'
    return out


# Thresholds for the bulk-ins signature detector. A legitimate human save
# never emits dozens of w:ins elements under one timestamp-second and never
# covers almost the entire paragraph body. Field case: a chapter saved by
# one reviewer wrapped 1524 pre-existing runs in w:ins at the SAME second
# so the whole document rendered as a single green insertion even though
# only one language-editing finding existed.
_BULK_INS_MIN_COUNT = 50
_BULK_INS_MIN_COVERAGE = 0.9


def _detect_bulk_insert_signatures(doc) -> set[tuple[str, str]]:
    """Return (author, date) pairs whose w:ins look like a bulk-wrap artifact.

    A save that mechanically wraps every run of a paragraph in w:ins shares
    one signature across hundreds of elements (same author, same
    timestamp-second) and ends up covering nearly all of the body text.
    No human workflow produces that shape — Word stamps a distinct second
    per keystroke session, and a reviewer who actually added that much
    text would still leave the original author's unchanged runs outside
    any w:ins. On import we treat those w:ins as 'already accepted': the
    runs render as normal text, formatting and content are preserved, and
    any w:del inside — or w:ins carrying a different (author, date) —
    stays as a genuine tracked change.

    The detector is strictly shape-based (counts + coverage, no filename
    or author allowlist) so it cleans up any file carrying the signature
    and leaves every other file untouched.
    """
    body = getattr(doc.element, "body", None)
    if body is None:
        return set()

    from collections import defaultdict
    group_count: dict[tuple[str, str], int] = defaultdict(int)
    group_chars: dict[tuple[str, str], int] = defaultdict(int)
    total_chars = 0

    W_P = qn("w:p")
    W_INS = qn("w:ins")
    for p in body.iter(W_P):
        total_chars += len("".join(p.itertext()))

    for ins in body.iter(W_INS):
        author = ins.get(qn("w:author")) or ""
        date = ins.get(qn("w:date")) or ""
        if not author and not date:
            continue
        key = (author, date)
        group_count[key] += 1
        group_chars[key] += len("".join(ins.itertext()))

    if total_chars <= 0:
        return set()

    bulk: set[tuple[str, str]] = set()
    for key, count in group_count.items():
        if count < _BULK_INS_MIN_COUNT:
            continue
        if group_chars[key] / total_chars < _BULK_INS_MIN_COVERAGE:
            continue
        bulk.add(key)
    return bulk


def _is_bulk_ins(tc_elem, doc) -> bool:
    """True when ``tc_elem`` is a w:ins matching the bulk-wrap signature.

    Bulk-wrap w:ins elements are unwrapped on import (see
    :func:`_detect_bulk_insert_signatures`). Any other w:ins — including
    those with a different author / timestamp inside the same paragraph —
    keeps its revision mark and renders green underlined as usual.
    """
    if tc_elem is None or tc_elem.tag != qn("w:ins"):
        return False
    bulk = getattr(doc, "_bulk_ins_signatures", None)
    if not bulk:
        return False
    author = tc_elem.get(qn("w:author")) or ""
    date = tc_elem.get(qn("w:date")) or ""
    return (author, date) in bulk


def unwrap_bulk_insertions_in_doc(doc) -> int:
    """Rewrite ``doc`` in place: replace each bulk-signature ``w:ins`` with
    its children. w:del inside and w:ins carrying other signatures survive.

    Call sites:
      * Delta save (``xhtml_to_docx_delta.XhtmlToDocxDeltaEngine.convert``)
        — the delta engine's paragraph matcher leaves some paragraphs
        untouched when their text duplicates across the body (chapter
        outlines, running heads). Those untouched paragraphs keep their
        original w:ins even when the editor HTML no longer carries any
        ``<ins>``. Running this pass after the patches cleans up the
        leftovers so a save/reopen cycle doesn't reintroduce the green-
        underlined display the import unwrap already fixed.

    Returns the number of w:ins elements unwrapped.
    """
    body = getattr(doc.element, "body", None)
    if body is None:
        return 0
    signatures = _detect_bulk_insert_signatures(doc)
    if not signatures:
        return 0
    W_INS = qn("w:ins")
    W_AUTHOR = qn("w:author")
    W_DATE = qn("w:date")
    removed = 0
    # Snapshot the ins elements first — we mutate the tree inside the loop.
    ins_elements = list(body.iter(W_INS))
    for ins in ins_elements:
        key = (ins.get(W_AUTHOR) or "", ins.get(W_DATE) or "")
        if key not in signatures:
            continue
        parent = ins.getparent()
        if parent is None:
            continue
        idx = list(parent).index(ins)
        # Lift every child (w:r, w:del, bookmarks, etc.) up to the w:ins'
        # parent in document order; the lxml ``addnext`` chain is the only
        # safe way to preserve namespaces and the tail text.
        for child in list(ins):
            parent.insert(idx, child)
            idx += 1
        if ins.tail:
            # Keep any trailing text between the former w:ins and the next
            # sibling by appending it to the last lifted child.
            if len(parent) > idx:
                sib = parent[idx - 1] if idx > 0 else None
                if sib is not None:
                    sib.tail = (sib.tail or "") + ins.tail
        parent.remove(ins)
        removed += 1
    return removed


def _get_all_paragraph_runs(para):
    """
    Get all runs from a paragraph, including those inside w:ins, w:del, and w:sdt elements.
    Returns a list of (run, track_change_parent, sdt_alias, sdt_tag) tuples.
    sdt_alias/sdt_tag are set when the run comes from inside an inline w:sdt, else None.
    """
    from docx.text.run import Run

    all_runs = []
    p_elem = para._p

    def _collect_sdt_runs(sdt_elem, outer_alias, outer_tag):
        """Collect all leaf runs from an inline w:sdt, tagged with the outermost alias/tag."""
        sdt_content = sdt_elem.find(qn('w:sdtContent'))
        if sdt_content is None:
            return
        for sdt_child in sdt_content:
            if sdt_child.tag == qn('w:r'):
                all_runs.append((Run(sdt_child, para), None, outer_alias, outer_tag))
            elif sdt_child.tag == qn('w:ins'):
                for r_elem in sdt_child.findall(qn('w:r')):
                    all_runs.append((Run(r_elem, para), sdt_child, outer_alias, outer_tag))
            elif sdt_child.tag == qn('w:del'):
                for r_elem in sdt_child.findall(qn('w:r')):
                    all_runs.append((Run(r_elem, para), sdt_child, outer_alias, outer_tag))
            elif sdt_child.tag == qn('w:sdt'):
                # Nested inline SDT — flatten runs under the outermost alias/tag
                _collect_sdt_runs(sdt_child, outer_alias, outer_tag)

    for child in p_elem:
        child_tag = child.tag

        if child_tag == qn('w:r'):
            all_runs.append((Run(child, para), None, None, None))

        elif child_tag == qn('w:ins'):
            for r_elem in child.findall(qn('w:r')):
                all_runs.append((Run(r_elem, para), child, None, None))

        elif child_tag == qn('w:del'):
            for r_elem in child.findall(qn('w:r')):
                all_runs.append((Run(r_elem, para), child, None, None))

        elif child_tag == qn('w:sdt'):
            alias, tag = _sdt_props(child)
            _collect_sdt_runs(child, alias, tag)

        elif child_tag == qn('w:hyperlink'):
            # Keep the link text (e.g. "Medline: 39044186" in a reference). Leaving it out
            # hid it from the editor, and the next save then deleted it from the DOCX.
            for h_child in child:
                if h_child.tag == qn('w:r'):
                    all_runs.append((Run(h_child, para), None, None, None))
                elif h_child.tag in (qn('w:ins'), qn('w:del')):
                    for r_elem in h_child.findall(qn('w:r')):
                        all_runs.append((Run(r_elem, para), h_child, None, None))

    return all_runs


def _sdt_props(sdt_elem) -> tuple:
    """Extract (alias, tag) strings from a w:sdt element's w:sdtPr. Both default to ''."""
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    W_ = "{%s}" % W_NS
    sdtPr = sdt_elem.find(W_ + "sdtPr")
    if sdtPr is None:
        return "", ""
    alias_el = sdtPr.find(W_ + "alias")
    tag_el = sdtPr.find(W_ + "tag")
    alias = alias_el.get(W_ + "val", "") if alias_el is not None else ""
    tag = tag_el.get(W_ + "val", "") if tag_el is not None else ""
    return alias, tag


def _render_runs_with_sdt(items, para, doc, findings_by_para=None, para_idx=0) -> str:
    """
    Render a list of (run, tc_elem, sdt_alias, sdt_tag) items to HTML.
    Consecutive runs sharing the same (sdt_alias, sdt_tag) are wrapped in one
    <span class="sdt-inline"> element. Runs with sdt_alias=None render directly.
    """
    para_findings = findings_by_para.get(para_idx, []) if findings_by_para else []
    drawing_counter = [0]
    parts = []
    i = 0
    while i < len(items):
        run, tc_elem, sdt_alias, sdt_tag = items[i]
        if sdt_alias is None:
            parts.append(
                _run_to_html(
                    run,
                    para,
                    doc,
                    track_change_element=tc_elem,
                    para_findings=para_findings,
                    drawing_counter=drawing_counter,
                )
            )
            i += 1
        else:
            # Collect consecutive runs with the same (alias, tag)
            group = []
            while i < len(items) and (items[i][2], items[i][3]) == (sdt_alias, sdt_tag):
                r, tc, _, _ = items[i]
                group.append(
                    _run_to_html(
                        r,
                        para,
                        doc,
                        track_change_element=tc,
                        para_findings=para_findings,
                        drawing_counter=drawing_counter,
                    )
                )
                i += 1
            esc_alias = html.escape(sdt_alias, quote=True)
            esc_tag = html.escape(sdt_tag, quote=True)
            parts.append(
                f'<span class="sdt-inline" data-alias="{esc_alias}" data-tag="{esc_tag}">'
                f'{"".join(group)}</span>'
            )
    return "".join(parts)


# ─── Bookmark Generation Helpers ──────────────────────────────────────────────

def _get_unique_bookmark_id(doc) -> int:
    """Finds a unique bookmark integer ID in the document."""
    if not hasattr(doc, "_next_bookmark_id"):
        used_ids = set()
        for bm_start in doc.element.body.findall(f".//{qn('w:bookmarkStart')}"):
            bm_id = bm_start.get(qn("w:id"))
            if bm_id is not None:
                try:
                    used_ids.add(int(bm_id))
                except ValueError:
                    pass
        
        # Also scan footnote/endnote parts for bookmark IDs
        for rel_id, part in doc.part.related_parts.items():
            if "footnotes" in part.partname or "endnotes" in part.partname:
                try:
                    for bm_start in part._element.findall(f".//{qn('w:bookmarkStart')}"):
                        bm_id = bm_start.get(qn("w:id"))
                        if bm_id is not None:
                            try:
                                used_ids.add(int(bm_id))
                            except ValueError:
                                pass
                except Exception:
                    pass
        doc._next_bookmark_id = max(used_ids) + 1 if used_ids else 1

    next_id = doc._next_bookmark_id
    doc._next_bookmark_id += 1
    return next_id


def _get_or_create_para_bookmark(para, doc, prefix="p_bm_") -> str:
    """Finds existing bookmark or returns an in-memory synthetic identifier for a paragraph without mutating XML."""
    for elem in para._p:
        if elem.tag == qn("w:bookmarkStart"):
            name = elem.get(qn("w:name"), "")
            if name.startswith(prefix):
                return name

    unique_id = uuid.uuid4().hex[:8]
    return f"{prefix}{unique_id}"


def _get_or_create_run_bookmark(run, para, doc) -> str:
    """Finds existing run bookmark or returns an in-memory synthetic identifier for a run without mutating XML."""
    r_elem = run._element
    p_children = list(para._p)
    
    target_elem = r_elem
    parent = r_elem.getparent() if r_elem is not None else None
    if parent is not None and parent.tag in (qn("w:ins"), qn("w:del")):
        target_elem = parent

    try:
        r_idx = p_children.index(target_elem)
        for idx in range(r_idx - 1, -1, -1):
            elem = p_children[idx]
            if elem.tag == qn("w:bookmarkStart"):
                name = elem.get(qn("w:name"), "")
                if name.startswith("r_bm_"):
                    return name
            elif elem.tag in (qn("w:r"), qn("w:ins"), qn("w:del")):
                break
    except ValueError:
        pass

    unique_id = uuid.uuid4().hex[:8]
    return f"r_bm_{unique_id}"


def _get_or_create_table_bookmark(table, doc) -> str:
    """Finds existing table bookmark or returns an in-memory synthetic identifier without mutating XML."""
    tbl_elem = table._element
    parent = tbl_elem.getparent()
    parent_children = list(parent) if parent is not None else []
    try:
        t_idx = parent_children.index(tbl_elem)
        for idx in range(t_idx - 1, -1, -1):
            elem = parent_children[idx]
            if elem.tag == qn("w:bookmarkStart"):
                name = elem.get(qn("w:name"), "")
                if name.startswith("tbl_bm_"):
                    return name
            elif elem.tag in (qn("w:tbl"), qn("w:p")):
                break
    except ValueError:
        pass

    unique_id = uuid.uuid4().hex[:8]
    return f"tbl_bm_{unique_id}"


# ─── Formatting Helpers ───────────────────────────────────────────────────────

def _rpr_b64(run) -> str:
    """Base64-encode a run's <w:rPr> element XML."""
    rpr = run._element.find(qn("w:rPr"))
    if rpr is None:
        return ""
    try:
        raw = etree.tostring(rpr)
        return base64.b64encode(raw).decode("ascii")
    except Exception:
        return ""


def _run_inline_style(fmt: dict) -> str:
    """Build a CSS style string for visible run formatting."""
    parts = []
    if fmt["size_pt"] is not None:
        parts.append(f"font-size:{fmt['size_pt']:g}pt")
    if fmt["font_name"]:
        parts.append(f"font-family:'{fmt['font_name']}'")
    if fmt["color_rgb"]:
        parts.append(f"color:#{fmt['color_rgb']}")
    if fmt["highlight"]:
        parts.append("background-color:yellow")
    return ";".join(parts)


def _get_run_formatting(run) -> dict:
    """
    Directly parse formatting from <w:rPr> XML element to bypass slow python-docx property descriptors.
    Returns a dict with: superscript, subscript, underline, italic, bold, size_pt, font_name, color_rgb, highlight
    """
    rpr = run._element.find(qn("w:rPr")) if run._element is not None else None
    res = {
        "superscript": False,
        "subscript": False,
        "underline": False,
        "italic": False,
        "bold": False,
        "size_pt": None,
        "font_name": None,
        "color_rgb": None,
        "highlight": None,
        "small_caps": False,
    }
    if rpr is None:
        return res

    for child in rpr:
        tag = child.tag
        if tag == qn("w:smallCaps"):
            res["small_caps"] = child.get(qn("w:val")) not in ("false", "0", "off")
        if tag == qn("w:vertAlign"):
            val = child.get(qn("w:val"))
            if val == "superscript":
                res["superscript"] = True
            elif val == "subscript":
                res["subscript"] = True
        elif tag == qn("w:u"):
            val = child.get(qn("w:val"))
            if val != "none":
                res["underline"] = True
        elif tag == qn("w:i"):
            val = child.get(qn("w:val"))
            if val not in ("false", "0"):
                res["italic"] = True
        elif tag == qn("w:b"):
            val = child.get(qn("w:val"))
            if val not in ("false", "0"):
                res["bold"] = True
        elif tag == qn("w:sz"):
            val = child.get(qn("w:val"))
            if val:
                try:
                    res["size_pt"] = float(val) / 2.0
                except ValueError:
                    pass
        elif tag == qn("w:rFonts"):
            ascii_font = child.get(qn("w:ascii"))
            if ascii_font:
                res["font_name"] = ascii_font
        elif tag == qn("w:color"):
            val = child.get(qn("w:val"))
            if val and val != "auto":
                res["color_rgb"] = val
        elif tag == qn("w:highlight"):
            val = child.get(qn("w:val"))
            if val and val != "none":
                res["highlight"] = val

    return res


def _note_ref_to_html(run, doc) -> str:
    """``<sup class="note-ref" …>label</sup>`` for a run holding a footnote/endnote reference."""
    from app.processing.word_notes import cached_labels, custom_mark_of
    ref = run._element.find(qn("w:footnoteReference"))
    kind = "footnote"
    if ref is None:
        ref = run._element.find(qn("w:endnoteReference"))
        kind = "endnote"
    if ref is None:
        return ""
    nid = ref.get(qn("w:id")) or ""
    mark = custom_mark_of(ref)
    label = mark or cached_labels(doc).get((kind, nid)) or nid
    attrs = (f' class="note-ref" data-note="{kind}" data-note-id="{_safe_escape(nid)}"'
             f' data-label="{_safe_escape(label)}"')
    if mark:
        attrs += f' data-custom-mark="{_safe_escape(mark)}"'
    # No data-rpr: the save reuses the reference run from the .docx (style and all).
    return f"<sup{attrs}>{html.escape(label)}</sup>"


def _run_to_html(run, para, doc, track_change_element=None, para_findings=None, inside_track_change=False, drawing_counter=None) -> str:
    """Render a run as a run-anchored span with direct formatting and its run bookmark.

    Args:
        run: The Run object to convert
        para: The parent Paragraph
        doc: The Document
        track_change_element: The w:ins or w:del XML element if this run is inside one, else None
        para_findings: Optional list of scan findings in this paragraph
        inside_track_change: True if this run is already inside an enclosing ins or del tag
        drawing_counter: Optional single-element list tracking ordinal drawing index per paragraph
    """
    if drawing_counter is None:
        drawing_counter = [0]
    text = run.text or ""

    # For deleted runs, python-docx returns empty text. Check for w:delText element directly
    if not text and run._element is not None:
        delText = run._element.find(qn("w:delText"))
        if delText is not None and delText.text:
            text = delText.text
    
    # Footnote / endnote reference: a note-ref atom carrying the Word id and the label Word
    # shows (number format, start, custom mark). The note's own mark run (w:footnoteRef at
    # the start of the note) is not shown; the save puts it back.
    if run._element is not None:
        if run._element.find(qn("w:footnoteRef")) is not None or run._element.find(qn("w:endnoteRef")) is not None:
            return ""
        note_html = _note_ref_to_html(run, doc)
        if note_html:
            if inside_track_change or track_change_element is None:
                return note_html
            if _is_bulk_ins(track_change_element, doc):
                return note_html
            tc_cls = "tc-insert" if track_change_element.tag == qn("w:ins") else "tc-delete"
            tc_tag = "ins" if tc_cls == "tc-insert" else "del"
            return f'<{tc_tag} class="{tc_cls}"{_tc_attrs(track_change_element)}>{note_html}</{tc_tag}>'

    # Check for embedded drawing / VML pict / OLE object in run
    drawing_html = ""
    if run._element is not None:
        drawing_tags = {qn("w:drawing"), qn("w:pict"), qn("w:object")}
        run_drawings = [el for el in run._element.iter() if el.tag in drawing_tags]
        if run_drawings:
            img_display = "inline" if paragraph_has_surrounding_text(para._p) else "block"
            d_parts = []
            for d_el in run_drawings:
                drw_id = f"p_drw_{drawing_counter[0]}"
                drawing_counter[0] += 1
                try:
                    rendered = drawing_element_to_html(
                        d_el, para, drawing_id=drw_id, display=img_display
                    )
                    if rendered:
                        d_parts.append(rendered)
                except Exception as e:
                    logger.warning(f"Failed to convert drawing/pict/object to HTML: {e}")
            drawing_html = "".join(d_parts)

    if text == "" and drawing_html:
        if inside_track_change or track_change_element is None:
            return drawing_html
        tc_tag = track_change_element.tag
        if tc_tag == qn('w:ins'):
            if _is_bulk_ins(track_change_element, doc):
                return drawing_html
            author_attr = _tc_attrs(track_change_element)
            date_attr = ""
            return f'<ins class="tc-insert"{author_attr}{date_attr}>{drawing_html}</ins>'
        elif tc_tag == qn('w:del'):
            author_attr = _tc_attrs(track_change_element)
            date_attr = ""
            return f'<del class="tc-delete"{author_attr}{date_attr}>{drawing_html}</del>'
        return drawing_html

    if text == "":
        return ""

    inner = html.escape(text).replace("\n", "<br>")


    # Parse formatting directly from XML elements
    fmt = _get_run_formatting(run)

    if fmt["superscript"]:
        inner = f"<sup>{inner}</sup>"
    if fmt["subscript"]:
        inner = f"<sub>{inner}</sub>"
    if fmt["underline"]:
        inner = f"<u>{inner}</u>"
    if fmt["italic"]:
        inner = f"<em>{inner}</em>"
    if fmt["bold"]:
        inner = f"<strong>{inner}</strong>"
    if fmt.get("small_caps"):
        inner = f'<span style="font-variant: small-caps">{inner}</span>'
    if fmt["highlight"]:
        hl_color = fmt["highlight"]
        inner = f'<mark class="tc-highlight" data-color="{html.escape(hl_color, quote=True)}">{inner}</mark>'

    style = _run_inline_style(fmt)
    rpr = _rpr_b64(run)
    bm_name = _get_or_create_run_bookmark(run, para, doc)
    
    # Highlight metadata mapping
    is_yellow_highlighted = (fmt["highlight"] == "yellow")

    finding_replacement = None
    finding_rule_id = None
    finding_category = None
    if is_yellow_highlighted and para_findings:
        for f in para_findings:
            if f.get("surface", "").lower() == text.lower() and f.get("category") in ("bias", "article", "compound", "spelling"):
                finding_replacement = f.get("replacement")
                finding_rule_id = f.get("rule_id")
                finding_category = f.get("category")
                break

    attrs = f' data-run="1" data-bookmark="{bm_name}"'
    if rpr:
        attrs += f' data-rpr="{rpr}"'
    if style:
        attrs += f' style="{_safe_escape(style, quote=True)}"'
    if finding_replacement is not None:
        attrs += f' data-replacement="{_safe_escape(finding_replacement, quote=True)}"'
    if finding_rule_id:
        attrs += f' data-rule-id="{_safe_escape(finding_rule_id, quote=True)}"'
    if finding_category:
        attrs += f' data-rule-category="{_safe_escape(finding_category, quote=True)}"'
    
    # Export character style name as class if present, plus highlight classes if applicable
    char_style = ""
    rpr_elem = run._element.find(qn("w:rPr")) if run._element is not None else None
    if rpr_elem is not None:
        rstyle = rpr_elem.find(qn("w:rStyle"))
        if rstyle is not None:
            val = rstyle.get(qn("w:val"), "")
            if val:
                val_lower = val.lower()
                if val_lower in _STYLE_ID_MAP:
                    char_style = _STYLE_ID_MAP[val_lower]
                else:
                    try:
                        char_style = doc.styles[val].name
                    except Exception:
                        char_style = val
    if not char_style and run.style and run.style.name != "Default Paragraph Font":
        char_style = run.style.name

    classes = []
    if char_style:
        classes.append(char_style)
    if finding_category:
        classes.append("occurrence-highlight")
        classes.append(f"occurrence-{finding_category}")
    if classes:
        attrs += f' class="{" ".join(html.escape(c, quote=True) for c in classes)}"'

    span_html = f"{drawing_html}<span{attrs}>{inner}</span>" if drawing_html else f"<span{attrs}>{inner}</span>"

    # Tracked formatting change (w:rPrChange): keep it as a tc-format span holding the
    # old formatting, so Word still shows "Formatted: …" after the round-trip.
    rpr_chg = rpr_elem.find(qn("w:rPrChange")) if rpr_elem is not None else None
    if rpr_chg is not None:
        old_rpr = rpr_chg.find(qn("w:rPr"))
        old_b64 = ""
        if old_rpr is not None:
            old_b64 = base64.b64encode(etree.tostring(old_rpr)).decode("ascii")
        span_html = (f'<span class="tc-format"{_tc_attrs(rpr_chg)} data-old-rpr="{old_b64}">'
                     f'{span_html}</span>')

    # If the run is already inside an enclosing <ins> or <del> block, don't duplicate tags
    if inside_track_change:
        return span_html

    # Check for track changes and wrap accordingly
    # First try the passed track_change_element (runs inside w:ins/w:del are passed explicitly)
    if track_change_element is not None:
        tc_tag = track_change_element.tag
        if tc_tag == qn('w:ins'):
            # Bulk-wrap w:ins elements are unwrapped on import; render the
            # run as plain content so the file stops looking like one giant
            # green insertion. See ``_detect_bulk_insert_signatures``.
            if _is_bulk_ins(track_change_element, doc):
                return span_html
            author_attr = _tc_attrs(track_change_element)
            date_attr = ""
            return f'<ins class="tc-insert"{author_attr}{date_attr}>{span_html}</ins>'
        elif tc_tag == qn('w:del'):
            author_attr = _tc_attrs(track_change_element)
            date_attr = ""
            return f'<del class="tc-delete"{author_attr}{date_attr}>{span_html}</del>'

    # Fall back to checking the run's parent hierarchy
    tc_info = _get_run_track_change_info(run)
    if tc_info:
        if tc_info['type'] == 'insertion':
            bulk = getattr(doc, "_bulk_ins_signatures", None) or set()
            if (tc_info.get("author", ""), tc_info.get("date", "")) in bulk:
                return span_html
            author_attr = f' data-author="{html.escape(tc_info["author"])}"' if tc_info["author"] else ""
            date_attr = f' data-date="{html.escape(tc_info["date"])}"' if tc_info["date"] else ""
            return f'<ins class="tc-insert"{author_attr}{date_attr}>{span_html}</ins>'
        elif tc_info['type'] == 'deletion':
            author_attr = f' data-author="{html.escape(tc_info["author"])}"' if tc_info["author"] else ""
            date_attr = f' data-date="{html.escape(tc_info["date"])}"' if tc_info["date"] else ""
            return f'<del class="tc-delete"{author_attr}{date_attr}>{span_html}</del>'

    return span_html



def _block_sdt_to_html(sdt_elem, doc, body_p_map=None, findings_by_para=None, numbering_map=None) -> str:
    """Render a block-level w:sdt as <div class="sdt-block" data-alias="..." data-tag="...">."""
    alias, tag = _sdt_props(sdt_elem)
    esc_alias = html.escape(alias, quote=True)
    esc_tag = html.escape(tag, quote=True)
    open_tag = f'<div class="sdt-block" data-alias="{esc_alias}" data-tag="{esc_tag}">'

    sdt_content = sdt_elem.find(qn("w:sdtContent"))
    if sdt_content is None:
        return f'{open_tag}<p><br></p></div>'

    inner_blocks = []
    current_list = []

    for child in sdt_content:
        child_localname = etree.QName(child.tag).localname

        if child_localname == "p":
            para = docx.text.paragraph.Paragraph(child, doc)
            para_idx = body_p_map.get(child, 0) if body_p_map else 0
            is_list, list_type, ilvl, html_type = _get_list_info(para, numbering_map=numbering_map)
            if is_list:
                current_list.append((para, para_idx, list_type, ilvl, html_type))
            else:
                if current_list:
                    inner_blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                    current_list = []
                inner_blocks.append(_paragraph_to_html(para, para_idx, doc, findings_by_para=findings_by_para))

        elif child_localname == "tbl":
            if current_list:
                inner_blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                current_list = []
            table = docx.table.Table(child, doc)
            inner_blocks.append(_table_to_html(table, doc, body_p_map=body_p_map, findings_by_para=findings_by_para))

        elif child_localname == "sdt":
            if current_list:
                inner_blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                current_list = []
            inner_blocks.append(_block_sdt_to_html(child, doc, body_p_map=body_p_map, findings_by_para=findings_by_para))

    if current_list:
        inner_blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))

    if not inner_blocks:
        inner_blocks.append("<p><br></p>")

    return f'{open_tag}{"".join(inner_blocks)}</div>'


def _is_user_visible_bookmark_name(name: str) -> bool:
    """Filter Word bookmark names to those meaningful to a human editor.

    Our own structural round-trip bookmarks (p_bm_*, r_bm_*, t_bm_*, c_bm_*,
    fn_bm_*, en_bm_*) live in the same namespace but aren't user-created —
    hiding them keeps the editor sidebar readable. Word's own `_GoBack` is
    also noise. Everything else (bib_*, ref_*, Bookmark1, custom names)
    is surfaced.
    """
    if not name:
        return False
    if name == "_GoBack":
        return False
    for prefix in ("p_bm_", "r_bm_", "tbl_bm_", "cell_bm_", "fnpara_bm_", "enpara_bm_"):
        if name.startswith(prefix):
            return False
    return True


def _paragraph_content_to_html(p_elem, para, doc, findings_by_para=None, para_idx=0, inside_track_change=False, drawing_counter=None) -> str:
    """
    Recursively renders the children of a paragraph element to HTML.
    Supports nested w:sdt, w:ins, w:del, w:hyperlink, and w:r elements, preserving hierarchy.

    Pre-existing DOCX bookmarks (w:bookmarkStart/End) whose names pass
    `_is_user_visible_bookmark_name` are emitted as
    `<a data-bookmark="NAME" data-bookmark-role="existing">…</a>` so the
    editor's Bookmark mark picks them up and renders the same blue anchor
    style as manually-added bookmarks. Range bookmarks wrap the runs between
    start and end; point bookmarks (start immediately followed by end) get a
    zero-width space so the Tiptap mark has content to attach to.
    """
    from docx.text.run import Run

    if drawing_counter is None:
        drawing_counter = [0]

    para_findings = findings_by_para.get(para_idx, []) if findings_by_para else []
    parts = []

    # Track open user-visible bookmarks: bm_id -> (name, index_in_parts of the opening tag)
    open_bms: dict = {}

    def _close_bookmark(bm_id: str) -> None:
        entry = open_bms.pop(bm_id, None)
        if entry is None:
            return
        name, start_idx = entry
        # Detect a point bookmark (nothing between the open tag and here).
        has_content = any(str(p).strip() for p in parts[start_idx + 1:])
        if has_content:
            parts.append("</a>")
        else:
            # Point bookmark: give the Tiptap mark a zero-width space to hold onto.
            parts.append("​</a>")

    for child in p_elem:
        qname = etree.QName(child.tag)
        tag_local = qname.localname
        ns_uri = qname.namespace

        # Pre-existing Word bookmarks (bib_*, ref_*, user-authored) — round-trip
        # through the editor as Bookmark marks with role="existing".
        if tag_local == "bookmarkStart":
            name = child.get(qn("w:name")) or ""
            bm_id = child.get(qn("w:id")) or ""
            if _is_user_visible_bookmark_name(name) and bm_id:
                parts.append(
                    f'<a data-bookmark="{html.escape(name, quote=True)}"'
                    f' data-bookmark-role="existing">'
                )
                open_bms[bm_id] = (name, len(parts) - 1)
            continue
        if tag_local == "bookmarkEnd":
            bm_id = child.get(qn("w:id")) or ""
            if bm_id in open_bms:
                _close_bookmark(bm_id)
            continue

        # Word comment ranges: empty markers carrying the Word id. The review service
        # (import_word_comments_into_xhtml) turns them into comment spans around the
        # exact runs in between, across paragraphs, then removes the markers.
        if tag_local in ("commentRangeStart", "commentRangeEnd"):
            cid = child.get(qn("w:id"))
            if cid is not None:
                kind = "start" if tag_local == "commentRangeStart" else "end"
                parts.append(f'<span data-word-comment-{kind}="{html.escape(cid, quote=True)}"></span>')
            continue

        # Office Math (OMML): m:oMath (inline) or m:oMathPara (block).
        # Serialize raw OMML for lossless round-trip; render MathML for display.
        if ns_uri == _M_NS_URI and tag_local in ("oMath", "oMathPara"):
            display = "block" if tag_local == "oMathPara" else "inline"
            parts.append(_omml_element_to_math_span(child, display=display))
            continue

        if tag_local in ("drawing", "pict", "object"):
            drw_id = f"p_drw_{drawing_counter[0]}"
            drawing_counter[0] += 1
            img_display = "inline" if paragraph_has_surrounding_text(para._p) else "block"
            try:
                rendered = drawing_element_to_html(
                    child, para, drawing_id=drw_id, display=img_display
                )
                if rendered:
                    parts.append(rendered)
            except Exception as e:
                logger.warning(f"Failed to convert direct {tag_local} to image: {e}")
            continue

        if tag_local == 'r':
            run = Run(child, para)
            parts.append(
                _run_to_html(
                    run,
                    para,
                    doc,
                    track_change_element=None,
                    para_findings=para_findings,
                    inside_track_change=inside_track_change,
                    drawing_counter=drawing_counter,
                )
            )

        elif tag_local in ('ins', 'del', 'moveTo', 'moveFrom'):
            # Tracked insertion / deletion, and moves (moveFrom = the text's old place,
            # shown struck; moveTo = its new place, shown inserted). The Word revision
            # id travels as data-change-id ("w<id>") so the review panels can accept /
            # reject each original change; moves are written back as moves on save.
            if tag_local == 'ins' and _is_bulk_ins(child, doc):
                # Bulk-wrap artifact: a prior save mechanically re-wrapped
                # pre-existing runs in w:ins. Drop the <ins> wrapper but
                # still recurse so any nested w:del / other-signature
                # revisions inside render as genuine changes. Pass
                # ``inside_track_change=False`` so runs emit their normal
                # <span> output instead of staying in insertion mode.
                parts.append(_paragraph_content_to_html(
                    child, para, doc, findings_by_para, para_idx,
                    inside_track_change=inside_track_change,
                    drawing_counter=drawing_counter,
                ))
                continue
            attrs = _tc_attrs(child)
            if tag_local in ('moveTo', 'moveFrom'):
                attrs += f' data-move="{"to" if tag_local == "moveTo" else "from"}"'
            inner_html = _paragraph_content_to_html(child, para, doc, findings_by_para, para_idx, inside_track_change=True, drawing_counter=drawing_counter)
            if tag_local in ('ins', 'moveTo'):
                parts.append(f'<ins class="tc-insert"{attrs}>{inner_html}</ins>')
            else:
                parts.append(f'<del class="tc-delete"{attrs}>{inner_html}</del>')

        elif tag_local in ('moveFromRangeStart', 'moveFromRangeEnd', 'moveToRangeStart', 'moveToRangeEnd'):
            continue  # recreated around the move on save

            
        elif tag_local == 'sdt':
            alias, tag_val = _sdt_props(child)
            esc_alias = html.escape(alias, quote=True)
            esc_tag = html.escape(tag_val, quote=True)
            sdt_content = child.find(qn('w:sdtContent'))
            if sdt_content is not None:
                inner_html = _paragraph_content_to_html(sdt_content, para, doc, findings_by_para, para_idx, drawing_counter=drawing_counter)
                parts.append(
                    f'<span class="sdt-inline" data-alias="{esc_alias}" data-tag="{esc_tag}">'
                    f'{inner_html}</span>'
                )
            else:
                parts.append(f'<span class="sdt-inline" data-alias="{esc_alias}" data-tag="{esc_tag}"></span>')
                
        elif tag_local == 'hyperlink':
            inner_html = _paragraph_content_to_html(child, para, doc, findings_by_para, para_idx, drawing_counter=drawing_counter)
            rId = child.get(qn('r:id'))
            if rId and rId in para.part.rels:
                url = para.part.rels[rId].target_ref
                parts.append(f'<a href="{html.escape(url, quote=True)}">{inner_html}</a>')
            else:
                parts.append(inner_html)

    # Close any bookmark whose end tag lives outside this paragraph — treat as
    # a point marker so the HTML stays well-formed and Tiptap still records it.
    for bm_id in list(open_bms):
        _close_bookmark(bm_id)

    return "".join(parts)


def _get_paragraph_alignment(para) -> str:
    """Extract alignment from paragraph XML (w:jc)."""
    pPr = para._p.find(qn("w:pPr"))
    if pPr is not None:
        jc = pPr.find(qn("w:jc"))
        if jc is not None:
            val = (jc.get(qn("w:val")) or "").lower()
            if val in ("center", "right", "left"):
                return val
            elif val in ("both", "justify"):
                return "justify"
    try:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        if para.alignment == WD_ALIGN_PARAGRAPH.CENTER:
            return "center"
        elif para.alignment == WD_ALIGN_PARAGRAPH.RIGHT:
            return "right"
        elif para.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY:
            return "justify"
        elif para.alignment == WD_ALIGN_PARAGRAPH.LEFT:
            return "left"
    except Exception:
        pass
    return ""


def _get_cell_vertical_align(tc) -> str:
    """Extract cell vertical alignment (w:vAlign) mapped to CSS vertical-align."""
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is not None:
        vAlign = tcPr.find(qn("w:vAlign"))
        if vAlign is not None:
            val = (vAlign.get(qn("w:val")) or "").lower()
            if val in ("center", "middle"):
                return "middle"
            elif val in ("top", "bottom"):
                return val
    return ""


def _get_cell_shading(tc) -> str:
    """Extract cell background color (w:shd)."""
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is not None:
        shd = tcPr.find(qn("w:shd"))
        if shd is not None:
            fill = (shd.get(qn("w:fill")) or "").strip().lower()
            if fill and fill not in ("auto", "none", "ffffff", "fff"):
                if re.match(r"^[0-9a-f]{6}$", fill):
                    return f"#{fill}"
    return ""


def _get_cell_width(tc) -> str:
    """Extract cell width (w:tcW) as percentage or pt."""
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is not None:
        tcW = tcPr.find(qn("w:tcW"))
        if tcW is not None:
            w_type = tcW.get(qn("w:type"), "")
            w_val = tcW.get(qn("w:val"), "")
            if w_type == "pct" and w_val:
                try:
                    pct = float(w_val) / 50.0
                    return f"{pct:.1f}%"
                except Exception:
                    pass
            elif w_type == "dxa" and w_val:
                try:
                    pt = float(w_val) / 20.0
                    return f"{pt:.1f}pt"
                except Exception:
                    pass
    return ""


def _paragraph_to_html(para, para_idx: int, doc, findings_by_para=None) -> str:
    """Render a standard body paragraph to HTML preserving alignment."""
    style_name = (para.style.name if (para.style and para.style.name) else "") or "Normal"
    tag = "p"
    if str(style_name).lower().startswith("heading "):
        level = str(style_name).lower().replace("heading ", "").strip()
        if level in {"1", "2", "3", "4", "5", "6"}:
            tag = f"h{level}"

    runs_html = _paragraph_content_to_html(para._p, para, doc, findings_by_para, para_idx)
    if not runs_html:
        runs_html = "<br/>"

    label = _safe_escape(style_name, quote=True)
    bm_name = _get_or_create_para_bookmark(para, doc)

    # Preserve paragraph alignment
    p_styles = []
    align = _get_paragraph_alignment(para)
    if align:
        p_styles.append(f"text-align: {align};")
    style_attr = f' style="{" ".join(p_styles)}"' if p_styles else ""

    return (
        f'<{tag} class="{label}" data-style-label="{label}" data-para-idx="{para_idx}" data-bookmark="{bm_name}"{style_attr}>'
        f"{runs_html}</{tag}>"
    )


def _table_to_html(table, doc, body_p_map=None, findings_by_para=None) -> str:
    """Render a table and its cells to HTML with grid-aware colspan, rowspan, and cell formatting."""
    tbl_bm = _get_or_create_table_bookmark(table, doc)
    style_name = (table.style.name if (table.style and table.style.name) else "") or "TableGrid"
    tbl_class = _safe_escape(style_name, quote=True)

    tblPr = table._tbl.find(qn("w:tblPr"))
    tbl_styles = []
    if tblPr is not None:
        jc = tblPr.find(qn("w:jc"))
        if jc is not None:
            val = (jc.get(qn("w:val")) or "").lower()
            if val == "center":
                tbl_styles.append("margin-left: auto; margin-right: auto;")
            elif val == "right":
                tbl_styles.append("margin-left: auto; margin-right: 0;")
    tbl_style_attr = f' style="{" ".join(tbl_styles)}"' if tbl_styles else ""

    tr_elements = table._tbl.findall(qn("w:tr"))
    if not tr_elements:
        return f'<table class="{tbl_class}" data-bookmark="{tbl_bm}"><tbody></tbody></table>'

    # Pass 1: Build 2D grid matrix tracking horizontal and vertical merges
    active_vmerges = {}
    row_entries = []

    for r_idx, tr in enumerate(tr_elements):
        tcs = tr.findall(qn("w:tc"))
        col_ptr = 0
        row_cells = []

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

            # Check if this cell is continuing a vertical merge from above
            if vmerge_val == "continue" and col_ptr in active_vmerges:
                parent_cell = active_vmerges[col_ptr]
                parent_cell["rowspan"] += 1
                cell_info = {
                    "tc": tc,
                    "r": r_idx,
                    "c": col_ptr,
                    "colspan": grid_span,
                    "rowspan": 1,
                    "is_continue": True,
                    "parent": parent_cell,
                }
            elif vmerge_val == "restart":
                cell_info = {
                    "tc": tc,
                    "r": r_idx,
                    "c": col_ptr,
                    "colspan": grid_span,
                    "rowspan": 1,
                    "is_continue": False,
                    "parent": None,
                }
                for c in range(col_ptr, col_ptr + grid_span):
                    active_vmerges[c] = cell_info
            else:
                cell_info = {
                    "tc": tc,
                    "r": r_idx,
                    "c": col_ptr,
                    "colspan": grid_span,
                    "rowspan": 1,
                    "is_continue": False,
                    "parent": None,
                }
                for c in range(col_ptr, col_ptr + grid_span):
                    active_vmerges.pop(c, None)

            row_cells.append(cell_info)
            col_ptr += grid_span

        row_entries.append(row_cells)

    # Pass 2: Render rows and cells to HTML
    rows_html = []
    for r_idx, (tr, r_cells) in enumerate(zip(tr_elements, row_entries)):
        trPr = tr.find(qn("w:trPr"))
        is_header = trPr is not None and trPr.find(qn("w:tblHeader")) is not None
        cell_tag = "th" if is_header else "td"

        cells_html = []
        for c_info in r_cells:
            if c_info["is_continue"]:
                continue

            tc = c_info["tc"]
            col_span = c_info["colspan"]
            row_span = c_info["rowspan"]

            p_elements = tc.findall(qn("w:p"))
            cell_paras = [docx.text.paragraph.Paragraph(p_el, doc) for p_el in p_elements]

            cell_bm = ""
            if cell_paras:
                cell_bm = _get_or_create_para_bookmark(cell_paras[0], doc, prefix="cell_bm_")

            cell_inner = ""
            for p in cell_paras:
                p_style = (p.style.name if (p.style and p.style.name) else "") or "Normal"
                p_label = _safe_escape(p_style, quote=True)
                para_idx = body_p_map.get(p._element, 0) if body_p_map else 0
                runs = _paragraph_content_to_html(p._p, p, doc, findings_by_para, para_idx)
                if not runs:
                    runs = "<br/>"
                p_bm = _get_or_create_para_bookmark(p, doc)

                p_styles = []
                p_align = _get_paragraph_alignment(p)
                if p_align:
                    p_styles.append(f"text-align: {p_align};")
                p_style_attr = f' style="{" ".join(p_styles)}"' if p_styles else ""

                cell_inner += f'<p class="{p_label}" data-style-label="{p_label}" data-para-idx="{para_idx}" data-bookmark="{p_bm}"{p_style_attr}>{runs}</p>'

            if not cell_inner:
                cell_inner = "<p><br/></p>"

            cell_attrs = []
            if col_span > 1:
                cell_attrs.append(f'colspan="{col_span}"')
            if row_span > 1:
                cell_attrs.append(f'rowspan="{row_span}"')
            if cell_bm:
                cell_attrs.append(f'data-bookmark="{cell_bm}"')

            c_styles = []
            valign = _get_cell_vertical_align(tc)
            if valign:
                c_styles.append(f"vertical-align: {valign};")
            shd = _get_cell_shading(tc)
            if shd:
                c_styles.append(f"background-color: {shd};")
            width = _get_cell_width(tc)
            if width:
                c_styles.append(f"width: {width};")
            if c_styles:
                cell_attrs.append(f'style="{" ".join(c_styles)}"')

            attr_str = f" {' '.join(cell_attrs)}" if cell_attrs else ""
            cells_html.append(f"<{cell_tag}{attr_str}>{cell_inner}</{cell_tag}>")

        rows_html.append(f"<tr>{''.join(cells_html)}</tr>")

    return f'<table class="{tbl_class}" data-bookmark="{tbl_bm}"{tbl_style_attr}><tbody>{"".join(rows_html)}</tbody></table>'


def _footnote_endnote_to_html(doc, findings_by_para=None) -> str:
    """Footnote and endnote bodies as ``section.notes > div.note > p[data-note-para]``.

    Notes are listed in reference order with the label Word shows. The section carries the
    note settings (number format, start, restart, position) so the editor can renumber and
    lay notes out like Word. Each paragraph is built with the notes part as its parent, so
    styles, hyperlinks and images in notes resolve against the notes part.
    """
    from app.processing.word_notes import (
        cached_labels, iter_notes, notes_part, note_paragraph, note_paragraph_style, read_note_settings,
    )
    try:
        settings = read_note_settings(doc)
    except Exception as e:
        logger.warning(f"Could not read note settings: {e}")
        from app.processing.word_notes import DEFAULTS
        settings = {k: dict(v) for k, v in DEFAULTS.items()}
    labels = cached_labels(doc)
    order = {key: i for i, key in enumerate(labels)}
    sections = []
    for kind, base in (("footnote", 10000), ("endnote", 20000)):
        part = notes_part(doc, kind)
        if part is None:
            continue
        default_style = "FootnoteText" if kind == "footnote" else "EndnoteText"
        notes = []
        try:
            for note in iter_notes(doc, kind):
                nid = note.get(qn("w:id"))
                paras = []
                for i, p_elem in enumerate(note.findall(qn("w:p"))):
                    para = note_paragraph(p_elem, part)
                    p_style = note_paragraph_style(para, default_style)
                    try:
                        para_idx = base + int(nid)
                    except (TypeError, ValueError):
                        para_idx = base
                    runs = _paragraph_content_to_html(p_elem, para, doc, findings_by_para, para_idx)
                    if not runs or not runs.strip():
                        runs = "<br>"
                    esc = _safe_escape(p_style)
                    try:
                        idx_attr = f' data-para-idx="{word_notes.note_para_index(kind, nid, i)}"'
                    except (TypeError, ValueError):
                        idx_attr = ""
                    paras.append(
                        f'<p class="{esc}" data-style-label="{esc}"{idx_attr} data-note-para="{i}">{runs}</p>'
                    )
                if not paras:
                    paras.append(f'<p class="{default_style}" data-style-label="{default_style}" data-note-para="0"><br></p>')
                label = labels.get((kind, nid)) or ""
                attrs = (f'class="note" data-note="{kind}" data-note-id="{_safe_escape(nid)}"'
                         f' data-label="{_safe_escape(label)}"')
                notes.append((order.get((kind, nid), 10 ** 6 + len(notes)), f'<div {attrs}>{"".join(paras)}</div>'))
        except Exception as e:
            logger.warning(f"Failed to read {kind}s: {e}", exc_info=True)
            continue
        if not notes:
            continue
        notes.sort(key=lambda x: x[0])
        s = settings[kind]
        sections.append(
            f'<section class="notes" data-note="{kind}" data-num-fmt="{s["num_fmt"]}"'
            f' data-num-start="{s["num_start"]}" data-num-restart="{s["num_restart"]}"'
            f' data-pos="{s["pos"]}">{"".join(h for _, h in notes)}</section>'
        )
    return "\n".join(sections)


def _build_numbering_map(doc) -> dict:
    """Build a mapping of (numId, ilvl) -> numFmt from the document's numbering part."""
    num_fmt_map = {}
    try:
        if not hasattr(doc, "part") or not hasattr(doc.part, "numbering_part"):
            return num_fmt_map
        num_part = doc.part.numbering_part
        if num_part is None:
            return num_fmt_map
        num_xml = num_part._element

        abstract_map = {}
        for abs_num in num_xml.findall(qn("w:abstractNum")):
            abs_id = abs_num.get(qn("w:abstractNumId"))
            levels = {}
            for lvl in abs_num.findall(qn("w:lvl")):
                ilvl_val = lvl.get(qn("w:ilvl"))
                num_fmt = lvl.find(qn("w:numFmt"))
                val = num_fmt.get(qn("w:val")) if num_fmt is not None else "decimal"
                if ilvl_val is not None:
                    levels[int(ilvl_val)] = val
            if abs_id is not None:
                abstract_map[abs_id] = levels

        num_id_to_abs = {}
        for num in num_xml.findall(qn("w:num")):
            nid = num.get(qn("w:numId"))
            abs_ref = num.find(qn("w:abstractNumId"))
            if nid is not None and abs_ref is not None:
                num_id_to_abs[nid] = abs_ref.get(qn("w:val"))

        for nid, abs_id in num_id_to_abs.items():
            if abs_id in abstract_map:
                for lvl, fmt in abstract_map[abs_id].items():
                    num_fmt_map[(nid, lvl)] = fmt
    except Exception as e:
        logger.warning(f"Could not build numbering map: {e}")
    return num_fmt_map


def _compute_list_numbers(doc) -> dict:
    """The number Word shows on each autonumbered paragraph (w:p element -> int).

    HTML restarts every <ol> at 1; Word continues a list across paragraphs between
    its items and honours level start values and overrides. Counters follow the
    abstract numbering (lists sharing it continue), a num with a startOverride
    restarts it on first use, and a level restarts after a higher level."""
    result = {}
    try:
        num_part = doc.part.numbering_part
    except Exception:
        return result
    if num_part is None:
        return result
    nx = num_part._element
    abs_start = {}
    for an in nx.findall(qn("w:abstractNum")):
        aid = an.get(qn("w:abstractNumId"))
        for lvl in an.findall(qn("w:lvl")):
            st = lvl.find(qn("w:start"))
            try:
                abs_start[(aid, int(lvl.get(qn("w:ilvl"))))] = int(st.get(qn("w:val"))) if st is not None else 1
            except (TypeError, ValueError):
                pass
    num_abs, overrides = {}, {}
    for num in nx.findall(qn("w:num")):
        nid = num.get(qn("w:numId"))
        ref = num.find(qn("w:abstractNumId"))
        if ref is not None:
            num_abs[nid] = ref.get(qn("w:val"))
        for ov in num.findall(qn("w:lvlOverride")):
            so = ov.find(qn("w:startOverride"))
            if so is not None:
                try:
                    overrides[(nid, int(ov.get(qn("w:ilvl"))))] = int(so.get(qn("w:val")))
                except (TypeError, ValueError):
                    pass
    counters, used = {}, set()
    for p in doc.element.body.iter(qn("w:p")):
        ppr = p.find(qn("w:pPr"))
        num_pr = ppr.find(qn("w:numPr")) if ppr is not None else None
        if num_pr is None:
            try:
                num_pr = _style_num_pr(docx.text.paragraph.Paragraph(p, doc).style)
            except Exception:
                num_pr = None
        if num_pr is None:
            continue
        nid_el, ilvl_el = num_pr.find(qn("w:numId")), num_pr.find(qn("w:ilvl"))
        nid = nid_el.get(qn("w:val")) if nid_el is not None else None
        if not nid or nid == "0" or nid not in num_abs:
            continue
        try:
            ilvl = int(ilvl_el.get(qn("w:val"))) if ilvl_el is not None else 0
        except ValueError:
            ilvl = 0
        aid = num_abs[nid]
        c = counters.setdefault(aid, [None] * 10)
        if nid not in used:
            used.add(nid)
            for (onid, olvl) in overrides:
                if onid == nid and 0 <= olvl < 10:
                    c[olvl] = None
        if not 0 <= ilvl < 10:
            continue
        if c[ilvl] is None:
            c[ilvl] = overrides.get((nid, ilvl), abs_start.get((aid, ilvl), 1))
        else:
            c[ilvl] += 1
        for deeper in range(ilvl + 1, 10):
            c[deeper] = None
        result[p] = c[ilvl]
    return result


def _style_num_pr(style):
    """numPr a paragraph style (or one it is based on) gives its paragraphs, if any."""
    seen = set()
    while style is not None and id(style) not in seen:
        seen.add(id(style))
        el = getattr(style, "element", None)
        ppr = el.find(qn("w:pPr")) if el is not None else None
        num = ppr.find(qn("w:numPr")) if ppr is not None else None
        if num is not None:
            return num
        try:
            style = style.base_style
        except Exception:
            return None
    return None


def _get_list_info(para, numbering_map=None) -> tuple[bool, str, int, str]:
    """
    Determine if a paragraph is a list item, its type (bullet/number), level (0-indexed), and html_type attribute ('A', '1', 'a', etc.).
    Returns (is_list, list_type, ilvl, html_type)
    """
    style_name = para.style.name if para.style else "Normal"
    style_lower = style_name.lower()
    pPr = para._p.pPr
    ilvl = 0
    numId = None
    
    # Reference entries ("Reference-Numbered", REF-N, ...) carry their number as text, so they
    # are never an HTML list - the "num" style-name heuristic below would render "1. 1. ...".
    if pPr is None or pPr.find(qn("w:numPr")) is None:
        if "reference" in style_lower or re.match(r"ref[-_ ]", style_lower):
            return False, "bullet", 0, "1"

    # Word autonumbering: numPr on the paragraph, else on its style (or a style it is
    # based on). Nothing else makes a list - a typed "1." or "•" stays text as it is.
    numPr = pPr.find(qn("w:numPr")) if pPr is not None else None
    style_ilvl = None
    if numPr is None:
        numPr = _style_num_pr(para.style)
        style_ilvl = 0
    if numPr is not None:
        ilvl_el = numPr.find(qn("w:ilvl"))
        numId_el = numPr.find(qn("w:numId"))
        if ilvl_el is not None:
            try:
                ilvl = int(ilvl_el.get(qn("w:val")))
            except ValueError:
                pass
        elif style_ilvl is not None:
            ilvl = style_ilvl
        if numId_el is not None:
            numId = numId_el.get(qn("w:val"))
            if numId == "0":  # numbering switched off for this paragraph
                numId = None

    is_list = False
    list_type = "bullet"
    html_type = "1"
    
    doc_fmt = None
    if numId is not None and numbering_map:
        doc_fmt = numbering_map.get((numId, ilvl))

    if numId is not None:
        is_list = True
        if doc_fmt == "bullet":
            list_type = "bullet"
        elif doc_fmt in ("upperLetter", "upperAlpha"):
            list_type = "number"
            html_type = "A"
        elif doc_fmt in ("lowerLetter", "lowerAlpha"):
            list_type = "number"
            html_type = "a"
        elif doc_fmt == "upperRoman":
            list_type = "number"
            html_type = "I"
        elif doc_fmt == "lowerRoman":
            list_type = "number"
            html_type = "i"
        elif doc_fmt == "decimal":
            list_type = "number"
            html_type = "1"
        else:
            if "bullet" in style_lower or style_lower.endswith("-bl") or style_lower.endswith("_bl"):
                list_type = "bullet"
            else:
                list_type = "number"
                if ilvl == 0:
                    html_type = "A" if ("ou" in style_lower or "ll" in style_lower) else "1"
                elif ilvl == 1:
                    html_type = "1" if ("ou" in style_lower or "ll" in style_lower) else "a"
                elif ilvl == 2:
                    html_type = "a"
                else:
                    html_type = "1"
    # No style-name guessing ("-BL", "NL", "LL2", "num"...): such paragraphs carry
    # their number or bullet as typed text, and an HTML list added a second one.

    if ilvl < 0:
        ilvl = 0
        
    return is_list, list_type, ilvl, html_type


def _nested_list_to_html(list_items, doc, findings_by_para=None) -> str:
    if not list_items:
        return ""
    
    html_parts = []
    stack = []
    first_item = True

    # Word's own numbers: a list that continues or starts elsewhere opens at that number.
    numbers = getattr(doc, "_cms_list_numbers", None)
    if numbers is None:
        numbers = _compute_list_numbers(doc)
        try:
            doc._cms_list_numbers = numbers
        except Exception:
            pass

    for para, para_idx, list_type, ilvl, html_type in list_items:
        target_tag = "ul" if list_type == "bullet" else "ol"
        start = numbers.get(para._p)
        start_attr = f' start="{start}"' if (list_type == "number" and start and start != 1) else ""
        tag_open = f'<ol type="{html_type}"{start_attr}>' if list_type == "number" else "<ul>"
        
        if not stack:
            html_parts.append(tag_open)
            stack.append((target_tag, 0, html_type))
            first_item = True
        
        current_level = len(stack) - 1
        
        if ilvl > current_level:
            while len(stack) - 1 < ilvl:
                html_parts.append(tag_open)
                stack.append((target_tag, len(stack), html_type))
            first_item = True
        elif ilvl < current_level:
            while len(stack) - 1 > ilvl:
                closed_tag, _, _ = stack.pop()
                html_parts.append(f"</li></{closed_tag}>")
            if stack and (stack[-1][0] != target_tag or stack[-1][2] != html_type):
                closed_tag, _, _ = stack.pop()
                html_parts.append(f"</li></{closed_tag}>")
                html_parts.append(tag_open)
                stack.append((target_tag, ilvl, html_type))
                first_item = True
            else:
                html_parts.append("</li>")
        else:
            if stack[-1][0] != target_tag or stack[-1][2] != html_type:
                closed_tag, _, _ = stack.pop()
                html_parts.append(f"</li></{closed_tag}>")
                html_parts.append(tag_open)
                stack.append((target_tag, ilvl, html_type))
                first_item = True
            else:
                if not first_item:
                    html_parts.append("</li>")
                
        style_name = (para.style.name if (para.style and para.style.name) else "") or "Normal"
        label = _safe_escape(style_name, quote=True)
        bm_name = _get_or_create_para_bookmark(para, doc)
        
        # Full renderer (same as body paragraphs): equations in list items were skipped by
        # the run-only renderer, so they vanished from the editor and the next save deleted them.
        runs_html = _paragraph_content_to_html(para._p, para, doc, findings_by_para, para_idx)
        if not runs_html:
            runs_html = "<br/>"

        p_styles = []
        align = _get_paragraph_alignment(para)
        if align:
            p_styles.append(f"text-align: {align};")
        style_attr = f' style="{" ".join(p_styles)}"' if p_styles else ""

        html_parts.append(
            f'<li>'
            f'<p class="{label}" data-style-label="{label}" data-para-idx="{para_idx}" data-bookmark="{bm_name}"{style_attr}>'
            f'{runs_html}'
            f'</p>'
        )
        first_item = False
        
    while stack:
        closed_tag, _, _ = stack.pop()
        html_parts.append(f"</li></{closed_tag}>")
        
    return "\n".join(html_parts)


def _is_page_break_only(p_elem) -> bool:
    """True for a paragraph whose only content is one or more page breaks."""
    brs = [b for b in p_elem.iter(qn("w:br")) if b.get(qn("w:type")) == "page"]
    if not brs:
        return False
    if any((t.text or "").strip() for t in p_elem.iter(qn("w:t"), qn("w:delText"))):
        return False
    content = {qn("w:drawing"), qn("w:pict"), qn("w:object"), qn("w:fldChar"), qn("w:instrText"),
               qn("w:footnoteReference"), qn("w:endnoteReference"), qn("w:commentReference"), qn("w:sym"),
               "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"}
    return not any(el.tag in content for el in p_elem.iter())


def _extract_docx_styles_css(doc) -> str:
    """Extract font styling (bold, italic, size, color) from docx styles.xml as CSS rules."""
    from docx.enum.style import WD_STYLE_TYPE
    rules = []
    for s in doc.styles:
        if not hasattr(s, "type") or s.type not in (WD_STYLE_TYPE.CHARACTER, WD_STYLE_TYPE.PARAGRAPH):
            continue
        props = []
        try:
            font = getattr(s, "font", None)
            if font is not None:
                if font.bold:
                    props.append("font-weight: bold;")
                elif font.bold is False:
                    props.append("font-weight: normal;")
                if font.italic:
                    props.append("font-style: italic;")
                elif font.italic is False:
                    props.append("font-style: normal;")
                if font.underline:
                    props.append("text-decoration: underline;")
                if font.size:
                    pt_size = font.size.pt
                    if s.type == WD_STYLE_TYPE.PARAGRAPH:
                        pt_size = min(pt_size, 26.0)
                    props.append(f"font-size: {pt_size:.1f}pt;")
                if font.color and font.color.rgb and str(font.color.rgb).upper() not in ("FFFFFF", "FFF"):
                    props.append(f"color: #{font.color.rgb};")
        except Exception:
            continue

        if props:
            p_str = " ".join(props)
            name = s.name.strip()
            safe_name = name.replace(" ", "_").replace(".", "_")
            style_id = getattr(s, "style_id", None) or ""
            safe_id = style_id.strip().replace(" ", "_").replace(".", "_") if style_id else ""
            if s.type == WD_STYLE_TYPE.CHARACTER:
                char_selectors = [f".ProseMirror span.{name}", f".ProseMirror span.{safe_name}"]
                if safe_id and safe_id not in (name, safe_name):
                    char_selectors.append(f".ProseMirror span.{safe_id}")
                rules.append(f"{', '.join(char_selectors)} {{ {p_str} }}")
            elif s.type == WD_STYLE_TYPE.PARAGRAPH:
                p_selectors = [
                    f".ProseMirror p.{name}",
                    f".ProseMirror p.{safe_name}",
                    f'.ProseMirror p[data-style-label="{name}"]',
                    f'.ProseMirror [data-style-label="{name}"]',
                    f".ProseMirror h1.{name}",
                    f".ProseMirror h2.{name}",
                    f".ProseMirror h3.{name}",
                ]
                if safe_id and safe_id not in (name, safe_name):
                    p_selectors.extend([
                        f".ProseMirror p.{safe_id}",
                        f'.ProseMirror p[data-style-label="{safe_id}"]',
                        f'.ProseMirror [data-style-label="{safe_id}"]',
                    ])
                rules.append(f"{', '.join(p_selectors)} {{ {p_str} }}")

    return "\n".join(rules)


# ─── Core Converter Engine ───────────────────────────────────────────────────

class DocxToXhtmlRunsEngine:
    """Export a DOCX as run-anchored, dual-bookmarked XHTML for the WYSIWYG editor."""

    def convert(self, docx_path: str, file_id: int | None = None) -> str:
        doc = Document(docx_path)
        doc._dirty = False

        # Detect bulk-wrap w:ins signatures ONCE per document so the hot
        # paragraph/run paths read a precomputed set instead of rescanning.
        # See ``_detect_bulk_insert_signatures`` for the shape heuristic;
        # the attribute stays empty on normal files so there is no cost.
        try:
            doc._bulk_ins_signatures = _detect_bulk_insert_signatures(doc)
            if doc._bulk_ins_signatures:
                logger.info(
                    "bulk-ins signatures detected on %s: %s — unwrapping on import",
                    docx_path, sorted(doc._bulk_ins_signatures),
                )
        except Exception:
            logger.exception("bulk-ins signature detection failed; proceeding without it")
            doc._bulk_ins_signatures = set()

        # Load scan findings cache if file_id is provided
        findings_by_para = {}
        if file_id is not None:
            try:
                from app.domains.processing.technical_editor_service import RESULTS_DIR
                import json
                from pathlib import Path
                cache_path = RESULTS_DIR / f"{file_id}_scan.json"
                if cache_path.exists():
                    scan_data = json.loads(cache_path.read_text(encoding="utf-8"))
                    findings = scan_data.get("findings", [])
                    for f in findings:
                        p_idx = f.get("para_index")
                        if p_idx is not None:
                            if p_idx not in findings_by_para:
                                findings_by_para[p_idx] = []
                            findings_by_para[p_idx].append(f)
            except Exception as e:
                logger.warning(f"Could not load scan cache for file_id {file_id}: {e}")

        numbering_map = _build_numbering_map(doc)

        # Build map of body paragraph element -> sequential index (matching extractor.py)
        body_p_map = {}
        for idx, p_elem in enumerate(doc.element.body.iter(qn("w:p"))):
            body_p_map[p_elem] = idx

        blocks = []
        current_list = []

        # Export standard body body blocks
        for element in doc.element.body:
            tag = etree.QName(element.tag).localname
            if tag == "p" and _is_page_break_only(element):
                # A paragraph holding only a page break: the editor's page-break block.
                # (Run text drops <w:br w:type="page"/>, so it used to vanish on save.)
                if current_list:
                    blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                    current_list = []
                blocks.append('<div class="page-break" data-type="page-break"><span>Page Break</span></div>')
                continue
            if tag == "p":
                para = docx.text.paragraph.Paragraph(element, doc)
                para_idx = body_p_map.get(element, 0)

                is_list, list_type, ilvl, html_type = _get_list_info(para, numbering_map=numbering_map)
                if is_list:
                    current_list.append((para, para_idx, list_type, ilvl, html_type))
                else:
                    if current_list:
                        blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                        current_list = []
                    blocks.append(_paragraph_to_html(para, para_idx, doc, findings_by_para=findings_by_para))
            elif tag == "tbl":
                if current_list:
                    blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                    current_list = []
                table = docx.table.Table(element, doc)
                blocks.append(_table_to_html(table, doc, body_p_map=body_p_map, findings_by_para=findings_by_para))

            elif tag == "sdt":
                if current_list:
                    blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))
                    current_list = []
                blocks.append(_block_sdt_to_html(element, doc, body_p_map=body_p_map, findings_by_para=findings_by_para))

        # Flush any remaining lists
        if current_list:
            blocks.append(_nested_list_to_html(current_list, doc, findings_by_para=findings_by_para))

        # Append Footnote and Endnote definition contents
        notes_html = _footnote_endnote_to_html(doc, findings_by_para=findings_by_para)
        if notes_html:
            blocks.append(notes_html)

        # Read-only XHTML export complete. Zero mutations saved to source DOCX.
        logger.info(f"Read-only XHTML export completed for DOCX: {docx_path}")

        # Extract styles CSS from doc.styles
        styles_css = _extract_docx_styles_css(doc)
        style_block = f'<style class="docx-styles">\n{styles_css}\n</style>\n' if styles_css else ""

        body = "\n".join(blocks)
        return f"<!DOCTYPE html>\n<html><head>{style_block}</head><body>{style_block}{body}</body></html>"

