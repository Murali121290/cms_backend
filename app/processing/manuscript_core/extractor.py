"""
Extract structured text from a .docx file.

Returns a list of "segments" â€” each segment is a contiguous block of text with
metadata about its location (chapter, paragraph index, approximate page, source
kind like body/footnote/endnote) and an `excluded` flag marking it as a zone we
should NOT match rules against (quoted text, extracts, reference lists,
captions).

Design:
- Uses python-docx for paragraphs, tables, and styles.
- Uses lxml to reach into w:footnotes.xml and w:endnotes.xml, which python-docx
  doesn't expose directly.
- Approximates page numbers using `w:lastRenderedPageBreak` markers written by
  Word on save; falls back to a words-per-page estimate.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

WORDS_PER_PAGE_FALLBACK = 300

# Paragraph style names (lowercased) we treat as "extract" zones.
EXTRACT_STYLE_KEYWORDS = (
    "quote",
    "intense quote",
    "extract",
    "blockquote",
    "epigraph",
    "epigraph text",
    "epi",
    "epi-text",
    "ext-mid",
    "ext-only",
    "py",
    "ref-n",
    "ref-u",
    "verse",
    "poetry",
    "block quote",
    "long quote",
    "displayed quote",
    "pull quote",
)
CAPTION_STYLE_KEYWORDS = (
    "caption",
    "fig-leg",
    "t1",
    "tt",
    "fgc",
    "figurelegend",
    "tablecaption",
)
REFERENCE_STYLE_KEYWORDS = ("bibliography", "references", "workcited", "literaturecited", "ref-list")
# Tagged reference styles: REF, REF-U (unnumbered), REF-N (numbered), REF_1, "Ref Text" …
_REFERENCE_STYLE_RE = re.compile(r"^ref(?:[-_ ]|\d|$)")
# Invisible characters that split words for regexes (soft hyphen, zero-width space/joiner,
# word joiner, BOM). They are removed from the analysed text so "b­one" stays "bone".
_INVISIBLE_RE = re.compile("[­​‌‍⁠﻿]")
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = "{%s}" % _W_NS


def _on(rpr, name: str) -> bool:
    el = rpr.find(_W + name) if rpr is not None else None
    if el is None:
        return False
    val = el.get(_W + "val")
    return val not in ("0", "false", "off", "none")


def _style_flags(style) -> str:
    """Italic / bold flags a character style or paragraph style gives (followed up the base chain)."""
    flags = ""
    seen = 0
    while style is not None and seen < 8:
        font = getattr(style, "font", None)
        if font is not None:
            if font.italic and "i" not in flags:
                flags += "i"
            if font.bold and "b" not in flags:
                flags += "b"
        style = getattr(style, "base_style", None)
        seen += 1
    return flags


def paragraph_text_fmt(p) -> tuple[str, list[str]]:
    """Visible text of a paragraph, as Word shows it with tracked changes, plus per-char formatting.

    python-docx's ``Paragraph.text`` only reads runs that sit directly under the
    paragraph or a hyperlink, so text inside tracked insertions (w:ins), smart tags,
    content controls (w:sdt) and simple fields is dropped ("b" inserted before "one"
    gives "one density"). Deleted text (w:del, w:moveFrom) and text boxes are skipped.
    Formatting flags per char: "i" italic, "b" bold, "^" superscript, "_" subscript.
    """
    chars: list[str] = []
    fmts: list[str] = []
    skip_tags = {_W + "del", _W + "moveFrom", _W + "txbxContent"}
    try:
        para_flags = _style_flags(p.style) if p.style is not None else ""
    except Exception:
        para_flags = ""
    styles_part = None
    try:
        styles_part = p.part.document.styles
    except Exception:
        pass

    def run_flags(r) -> str:
        rpr = r.find(_W + "rPr")
        flags = para_flags
        if rpr is not None:
            rstyle = rpr.find(_W + "rStyle")
            if rstyle is not None and styles_part is not None:
                try:
                    from docx.styles.style import StyleFactory
                    el = styles_part.element.get_by_id(rstyle.get(_W + "val"))
                    if el is not None:
                        flags += _style_flags(StyleFactory(el))
                except Exception:
                    pass
            for tag, flag in (("i", "i"), ("b", "b")):
                el = rpr.find(_W + tag)
                if el is not None:
                    flags = flags.replace(flag, "")
                    if _on(rpr, tag):
                        flags += flag
            va = rpr.find(_W + "vertAlign")
            if va is not None:
                v = va.get(_W + "val")
                flags += "^" if v == "superscript" else "_" if v == "subscript" else ""
        return "".join(sorted(set(flags)))

    def add(text: str, flags: str) -> None:
        chars.append(text)
        fmts.extend([flags] * len(text))

    def walk(el, flags: str) -> None:
        for child in el:
            tag = child.tag
            if not isinstance(tag, str) or tag in skip_tags:
                continue
            if tag == _W + "r":
                walk(child, run_flags(child))
            elif tag == _W + "t":
                add(child.text or "", flags)
            elif tag == _W + "tab":
                add("\t", flags)
            elif tag in (_W + "br", _W + "cr"):
                add("\n", flags)
            elif tag == _W + "noBreakHyphen":
                add("-", flags)
            elif tag in (_W + "p", _W + "rPr", _W + "pPr"):
                continue  # nested paragraph (text box) / properties: not text
            else:
                walk(child, flags)

    try:
        walk(p._p, para_flags)
    except Exception:
        t = p.text or ""
        return t, []
    text = "".join(chars)
    if _INVISIBLE_RE.search(text):
        keep = [k for k, ch in enumerate(text) if not _INVISIBLE_RE.match(ch)]
        text = "".join(text[k] for k in keep)
        fmts = [fmts[k] for k in keep]
    return text, fmts


def paragraph_text(p) -> str:
    return paragraph_text_fmt(p)[0]
HEADING_STYLE_PREFIX = "heading"

# Headings that mark the start of a reference list (case-insensitive contains).
REFERENCE_HEADING_PATTERNS = [
    re.compile(r"^\s*references?\s*$", re.IGNORECASE),
    re.compile(r"^\s*bibliography\s*$", re.IGNORECASE),
    re.compile(r"^\s*works\s+cited\s*$", re.IGNORECASE),
    re.compile(r"^\s*literature\s+cited\s*$", re.IGNORECASE),
    re.compile(r"^\s*cited\s+works\s*$", re.IGNORECASE),
    re.compile(r"^\s*sources?\s+cited\s*$", re.IGNORECASE),
    re.compile(r"^\s*notes?\s+and\s+references?\s*$", re.IGNORECASE),
    re.compile(r"^\s*further\s+reading\s*$", re.IGNORECASE),
    re.compile(r"^\s*selected\s+references?\s*$", re.IGNORECASE),
    re.compile(r"^\s*references?\s+cited\s*$", re.IGNORECASE),
    re.compile(r"^\s*endnotes?\s*$", re.IGNORECASE),
    re.compile(r"^\s*(?:suggested|recommended|further)\s+readings?\s*$", re.IGNORECASE),
    re.compile(r"^\s*sources?\s*:?\s*$", re.IGNORECASE),
]
# Leading structuring tags such as "<REF>" or "<BXAPP_H1>" in pre-tagged manuscripts.
_LEADING_TAGS_RE = re.compile(r"^(?:\s*</?[A-Za-z][\w.-]*>)+")
# A closing box tag or a new heading ends a reference list that sits inside a box.
_REFERENCE_BLOCK_END_RE = re.compile(r"^\s*(?:</[A-Za-z][\w.-]*>|<H\d)", re.IGNORECASE)

# Straight + smart quote pairs. We mask text *between* them.
QUOTE_PAIRS = [
    ('"', '"'),
    ("\u201c", "\u201d"),  # â€œ â€
    ("\u2018", "\u2019"),  # â€˜ â€™  (apostrophe risk â€” handled below)
    ("'", "'"),
]


@dataclass
class Segment:
    """A contiguous span of text with origin metadata."""

    chapter_index: int
    chapter_name: str
    source: str  # "body", "footnote", "endnote", "table"
    para_index: int  # stable index within the chapter (body paragraphs)
    text: str
    style: str = ""
    page: int = 1
    excluded: bool = False
    exclude_reason: str = ""
    # Per-character mask into `text`: True where that char is inside a
    # quote/extract/caption/ref zone and must NOT be matched.
    mask: list[bool] = field(default_factory=list)
    region: str = "body"
    # Per-character run formatting into `text`: "i" italic, "b" bold, "^" superscript,
    # "_" subscript (a string of those flags per char). Empty when unknown (footnotes, tests).
    fmt: list[str] = field(default_factory=list)

    def is_italic(self, start: int, end: int) -> bool | None:
        """True / False when every char in [start, end) is / is not italic; None when unknown or mixed."""
        if not self.fmt or end > len(self.fmt):
            return None
        flags = {"i" in self.fmt[k] for k in range(start, end)}
        return flags.pop() if len(flags) == 1 else None

    def is_bold(self, start: int, end: int) -> bool | None:
        if not self.fmt or end > len(self.fmt):
            return None
        flags = {"b" in self.fmt[k] for k in range(start, end)}
        return flags.pop() if len(flags) == 1 else None

    def to_dict(self) -> dict:
        return {
            "chapter_index": self.chapter_index,
            "chapter_name": self.chapter_name,
            "source": self.source,
            "para_index": self.para_index,
            "text": self.text,
            "style": self.style,
            "page": self.page,
            "excluded": self.excluded,
            "exclude_reason": self.exclude_reason,
            "region": self.region,
        }


# ---------------------------------------------------------------------------
# Footnote / endnote extraction
# ---------------------------------------------------------------------------

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _read_notes(docx_path: Path, part_name: str) -> dict[str, str]:
    """Return {note_id: concatenated_text} for footnotes or endnotes.

    part_name is 'footnotes' or 'endnotes'.
    """
    notes: dict[str, str] = {}
    try:
        with zipfile.ZipFile(docx_path, "r") as z:
            target = f"word/{part_name}.xml"
            if target not in z.namelist():
                return notes
            xml_bytes = z.read(target)
    except (zipfile.BadZipFile, KeyError):
        return notes

    try:
        root = etree.fromstring(xml_bytes)
    except etree.XMLSyntaxError:
        return notes

    ns = {"w": W_NS}
    tag = "footnote" if part_name == "footnotes" else "endnote"
    for note in root.findall(f"w:{tag}", ns):
        note_id = note.get(f"{{{W_NS}}}id")
        if note_id is None:
            continue
        # Skip separator/continuation auto-notes (type="separator" etc.).
        note_type = note.get(f"{{{W_NS}}}type")
        if note_type and note_type != "normal":
            continue
        combined = note_segment_text(note).strip()
        if combined:
            notes[note_id] = combined
    return notes


def note_paragraph_texts(note) -> list[str]:
    """Text of each paragraph of a footnote / endnote (all w:t, as the fixer reads it)."""
    return ["".join(t.text or "" for t in p.iter(f"{{{W_NS}}}t")) for p in note.iter(f"{{{W_NS}}}p")]


def note_segment_text(note) -> str:
    """A note's paragraphs joined by a line break (never glued: "two.Second" is no finding).
    The fixer maps a finding's offset back to its paragraph with the same joining."""
    return "\n".join(note_paragraph_texts(note))


# ---------------------------------------------------------------------------
# Exclusion masking
# ---------------------------------------------------------------------------


def mask_quotes(text: str) -> list[bool]:
    """Return a per-char boolean list; True where char is inside quotes.

    Handles ASCII double quotes and curly double quotes as paired delimiters.
    Single quotes / apostrophes are skipped (too many false positives from
    contractions and possessives).
    """
    mask = [False] * len(text)
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        # Straight double quote
        if c == '"':
            j = text.find('"', i + 1)
            if j == -1:
                break
            for k in range(i, j + 1):
                mask[k] = True
            i = j + 1
            continue
        # Left curly double quote â€” find matching right curly
        if c == "\u201c":
            j = text.find("\u201d", i + 1)
            if j == -1:
                # No closing â€” bail, leave unmasked
                i += 1
                continue
            for k in range(i, j + 1):
                mask[k] = True
            i = j + 1
            continue
        i += 1
    return mask


# Citation patterns to mask inside body paragraphs.
# We cover the four most common academic citation styles:
#   1. Numeric  [1]  [1,2]  [1-3]  [1â€“3]
#   2. Author-year  (Smith, 2020)  (Smith et al., 2020)  (Smith & Jones 2020)
#   3. Superscript anchors written as plain text  ^1  ^[1]
#   4. Footnote/endnote markers written as (1)  (a)  (i) etc. (short bracketed tokens)
_CITATION_PATTERNS = [
    # [1], [1,2], [1-3], [1â€“3]
    re.compile(r"\[\d[\d,\s\-\u2013]*\]"),
    # (Author, Year) â€” 1 to 3 authors, optional et al., optional p./pp.
    re.compile(
        r"\("
        r"[A-Z][\w\-']+"
        r"(?:\s+et\s+al\.?)?"
        r"(?:\s*[,;&]\s*[A-Z][\w\-']+(?:\s+et\s+al\.?)?)?"
        r"[,\s]+"
        r"(?:pp?\.\s*)?\d{4}[a-z]?"
        r"(?:\s*,\s*pp?\.\s*\d+(?:[\-\u2013]\d+)?)?"
        r"\)",
        re.IGNORECASE,
    ),
    # Year in parentheses after an author outside them: "The CDC (2020)", "AAP (2016, p. 12)".
    # (Run-in list markers "(1)" "(2)" are NOT masked: rule R117 checks them.)
    re.compile(r"\(\s?(?:1[89]|20)\d{2}[a-z]?(?:\s*[,;][^()]{0,40})?\)"),
]


def mask_citations(text: str) -> list[bool]:
    """Return a per-char boolean list; True where char is inside a citation span."""
    mask = [False] * len(text)
    for pat in _CITATION_PATTERNS:
        for m in pat.finditer(text):
            for k in range(m.start(), m.end()):
                mask[k] = True
    return mask


_MARKUP_TAG_RE = re.compile(r'</?[A-Za-z][A-Za-z0-9._-]*>', re.IGNORECASE)


def mask_markup_tags(text: str) -> list[bool]:
    """Return a per-char boolean list; True where char is inside a structural markup tag.

    Covers simple tags (<front>, <PT>, <CN>), closing tags (</BXOBJ>),
    and compound tags with digits/dots (<FIG3.1>, <TAB3.1>).
    """
    mask = [False] * len(text)
    for m in _MARKUP_TAG_RE.finditer(text):
        for k in range(m.start(), m.end()):
            mask[k] = True
    return mask


def build_segment_mask(text: str) -> list[bool]:
    """Combine quote, citation, and markup-tag masking into one per-char boolean list."""
    q_mask = mask_quotes(text)
    c_mask = mask_citations(text)
    t_mask = mask_markup_tags(text)
    return [q or c or t for q, c, t in zip(q_mask, c_mask, t_mask)]


def is_caption_paragraph(text: str, style_name: str = "") -> bool:
    if style_name:
        s_low = style_name.strip().lower()
        if s_low in ['fig-leg', 'fgc', 't1', 'tt', 'figurelegend', 'tablecaption', 'cs-ttl','nbx1-num','nbx1-ttl','nbx2-num','nbx2-ttl', 'exhibitcaption']:
            return True

    t_norm_orig = text.strip()
    has_title_tag = bool(re.search(r'<(TITLE|CAPTION|BX_TTL|BX-TTL|CS-TTL)>', t_norm_orig, re.IGNORECASE))
    has_type_tag  = bool(re.search(r'^<(FIG|TAB|BX|CS|EX|APP)>', t_norm_orig.strip(), re.IGNORECASE))

    t_norm = re.sub(r'^(?:<[^>]*>\s*)+', '', t_norm_orig)
    if not t_norm:
        return False
    if len(t_norm.splitlines()) > 7:
        return False

    # The optional part letter ("Figure 3a") must not take the first letter of a caption run
    # into the number ("Figure 14.2Parental beliefs": label and text merged, still a caption).
    match = re.match(r'(?i)^(figure|fig\.|table|tab\.|box|exhibit|appendix|case\s+study)\s+([0-9]+(?:[.\-][0-9]+)*(?:[a-zA-Z](?![a-z]))?)(.*)', t_norm)
    if match:
        if has_title_tag or has_type_tag:
            return True
        remainder = match.group(3).strip()
        if not re.search(r'[A-Za-z0-9]', remainder):
            return False
        # If the remainder starts with a separator (. : - â€” â€“), the
        # lowercase check is skipped: "Table 4.2. pH dependenceâ€¦" is a
        # valid caption even though "pH" starts with a lowercase letter.
        has_separator = bool(re.match(r'^[.\:\-\u2013\u2014]\s', remainder))
        if not has_separator:
            first_word_char = re.sub(r'^[\W_]+', '', remainder)
            if first_word_char and first_word_char[0].islower():
                return False
        return True

    return False


def _classify_paragraph(style_name: str, text: str) -> tuple[bool, str]:
    """Decide if an individual paragraph should be fully masked (excluded).

    Returns (excluded, reason). Heading detection and reference-list
    detection is handled at a higher level â€” this only catches styles.
    """
    style_lower = (style_name or "").lower()
    if any(k in style_lower for k in EXTRACT_STYLE_KEYWORDS):
        return True, "extract"
    if any(k in style_lower for k in REFERENCE_STYLE_KEYWORDS) or _REFERENCE_STYLE_RE.match(style_lower):
        return True, "reference"
        
    if is_caption_paragraph(text, style_name) or any(k in style_lower for k in CAPTION_STYLE_KEYWORDS):
        return True, "caption"

    # Content-pattern epigraph: short block starting with an open quote and
    # ending with an attribution line (â€” Name or â€“ Name).
    lines = [l for l in text.splitlines() if l.strip()]
    if 1 <= len(lines) <= 4:
        first = lines[0].lstrip()
        last = lines[-1].strip()
        starts_with_quote = first.startswith(("â€œ", "â€˜", '"', "'"))
        has_attribution = bool(re.match(r'^[â€”â€“\-]\s*\S', last))
        if starts_with_quote and has_attribution:
            return True, "extract"

    return False, ""


def _is_reference_heading(text: str) -> bool:
    if text.lstrip().upper().startswith("<REF>"):
        return True
    bare = _LEADING_TAGS_RE.sub("", text).strip()
    for pat in REFERENCE_HEADING_PATTERNS:
        if pat.match(bare):
            return True
    return False


# ---------------------------------------------------------------------------
# Main extraction
# ---------------------------------------------------------------------------


def _iter_body_paragraphs(doc) -> Iterable:
    """Yield paragraphs in document order, including those inside tables and textboxes."""
    from docx.text.paragraph import Paragraph
    body = doc.element.body
    
    for p_element in body.iter(qn("w:p")):
        source = "body"
        # Determine source by checking ancestors
        ancestors = [a.tag for a in p_element.iterancestors()]
        if qn("w:tbl") in ancestors:
            source = "table"
        elif qn("w:txbxContent") in ancestors or any(a.endswith("}textbox") for a in ancestors):
            source = "textbox"
            
        p_obj = Paragraph(p_element, doc._body)
        yield (source, p_obj)


def _count_rendered_page_breaks(paragraph) -> int:
    """Count w:lastRenderedPageBreak elements within a paragraph."""
    return len(paragraph._element.findall(".//" + qn("w:lastRenderedPageBreak")))


def extract_segments(
    docx_path: str | Path,
    chapter_index: int,
    chapter_name: str,
) -> list[Segment]:
    """Return flat list of Segments from a single chapter .docx."""
    docx_path = Path(docx_path)
    doc = Document(str(docx_path))

    footnotes = _read_notes(docx_path, "footnotes")
    endnotes = _read_notes(docx_path, "endnotes")

    # If the manuscript uses no <body>/<front> region markers, the whole
    # document would otherwise stay classified as front-matter (the default),
    # which causes the analyzer to skip every rule. Detect the absence of
    # region markers up front and start in "body" so untagged manuscripts get
    # analyzed. Manuscripts that *do* use region tags keep the original
    # "front → body → references" flow driven by the tags themselves.
    body_paragraphs = list(_iter_body_paragraphs(doc))
    # A manuscript starts in "front" ONLY if an explicit <front> tag is present
    # at the start of the document (before any <body>, <cn>, <ct>, or <h1>).
    # Otherwise, chapter files start in "body" by default.
    starts_with_front = False
    for _, p in body_paragraphs[:15]:
        t_low = paragraph_text(p).lower()
        if "<front>" in t_low:
            starts_with_front = True
            break
        if "<body>" in t_low or "<cn>" in t_low or "<ct>" in t_low or "<h1" in t_low:
            break

    segments: list[Segment] = []
    current_page = 1
    running_word_count = 0
    in_reference_block = False
    explicit_ref_block = False  # opened by a <ref-open> tag: ends only at <ref-close>
    in_extract_tag_block = False
    current_region = "front" if starts_with_front else "body"
    explicit_front = False  # inside an explicit <front> tag block: ends only at <body> / </front>
    para_idx = 0

    for source, p in body_paragraphs:
        text, text_fmt = paragraph_text_fmt(p)
        text = text.rstrip()
        text_fmt = text_fmt[:len(text)] if len(text_fmt) >= len(text) else []
        text_lower = text.lower()
        style_name = p.style.name if p.style else ""

        # Update region state based on explicitly typed markup tags or chapter headers.
        # An explicit <front> … <body> block (chapter opener, contents list <COUT>) is front
        # matter up to <body> / </front>: the <CN>, <CT>, <H1> tags inside it do not end it,
        # so no Technical Edit rule runs on the contents list.
        if "<front>" in text_lower:
            current_region = "front"
            explicit_front = True
        elif "<body>" in text_lower or "</front>" in text_lower:
            explicit_front = False
            if not in_reference_block:
                current_region = "body"
        elif explicit_front:
            pass
        elif "<cn>" in text_lower or "<ct>" in text_lower or "<chapter-open>" in text_lower:
            if not in_reference_block:
                current_region = "body"
        elif "<ref-open>" in text_lower:
            in_reference_block = True
            explicit_ref_block = True
            current_region = "references"
        elif current_region == "front" and ("<h1" in text_lower or "<h2" in text_lower):
            if not in_reference_block:
                current_region = "body"
            
        # Track tagged extract/quote blocks
        if re.search(r'<(quote|extract|epigraph)>', text_lower):
            in_extract_tag_block = True
        if re.search(r'</(quote|extract|epigraph)>', text_lower):
            in_extract_tag_block = False

        # Page tracking: bump page for each lastRenderedPageBreak.
        breaks = _count_rendered_page_breaks(p)
        if breaks:
            current_page += breaks

        # Stop the reference block at <ref-close> (AFTER this paragraph: the last reference
        # often shares its line with the closing tag) or, for a block opened by a heading,
        # at a caption-like paragraph / closing box tag / new heading. A block opened with an
        # explicit <ref-open> tag only ends at <ref-close>.
        close_ref_after = False
        if in_reference_block:
            if "<ref-close>" in text.lower():
                close_ref_after = True
            elif explicit_ref_block:
                pass
            elif re.match(r"^\s*(?:figure|table|box)\b", text, re.IGNORECASE):
                in_reference_block = False
            elif _REFERENCE_BLOCK_END_RE.match(text):
                in_reference_block = False

        # Reference heading detection â€” everything after this is a reference zone.
        if _is_reference_heading(text) or "<ref-open>" in text.lower():
            in_reference_block = True

        if not text.strip():
            para_idx += 1
            if close_ref_after:
                in_reference_block = explicit_ref_block = False
                current_region = "body"
            continue

        excluded, reason = _classify_paragraph(style_name, text)
        if in_reference_block:
            excluded = True
            reason = "reference"
        elif in_extract_tag_block or re.search(r'</?(quote|extract|epigraph)>', text_lower):
            excluded = True
            reason = "extract"
        
        # Ignored Tags (metadata - skip entirely)
        if re.search(r'</?(cn|ct|fig(?:[0-9.-]*)?|tags)>', text_lower):
            excluded = True
            reason = "ignored_tag"

        # Heading paragraphs still get scanned (titles can have issues), but we
        # don't mark them excluded. Footnote markers inside body text stay too.
        # Table cells get their own region ("table") instead of inheriting document region
        # (a table inside a reference block stays a reference)
        seg_region = "table" if source == "table" and not in_reference_block else current_region
        if in_reference_block:
            seg_region = "references"

        seg = Segment(
            chapter_index=chapter_index,
            chapter_name=chapter_name,
            source=source,
            para_index=para_idx,
            text=text,
            style=style_name,
            page=current_page,
            excluded=excluded,
            exclude_reason=reason,
            region=seg_region,
            fmt=text_fmt,
        )

        # Quote + citation masking overlays the segment even if not fully excluded.
        if excluded:
            seg.mask = [True] * len(text)
        else:
            seg.mask = build_segment_mask(text)

        segments.append(seg)

        # Rough fallback page estimate if Word didn't leave break markers.
        running_word_count += len(text.split())
        if breaks == 0 and running_word_count >= WORDS_PER_PAGE_FALLBACK:
            current_page += running_word_count // WORDS_PER_PAGE_FALLBACK
            running_word_count %= WORDS_PER_PAGE_FALLBACK

        if close_ref_after:
            in_reference_block = explicit_ref_block = False
            current_region = "body"
        para_idx += 1

    # Footnotes and endnotes â€” these get their own segments, NOT excluded by
    # default, but the quote mask still applies.
    for note_id, note_text in footnotes.items():
        seg = Segment(
            chapter_index=chapter_index,
            chapter_name=chapter_name,
            source="footnote",
            para_index=10_000 + int(note_id),
            text=note_text,
            style="Footnote Text",
            page=current_page,  # best we can do â€” footnote page isn't easily derivable
            excluded=False,
            exclude_reason="",
        )
        seg.mask = build_segment_mask(note_text)
        segments.append(seg)

    for note_id, note_text in endnotes.items():
        seg = Segment(
            chapter_index=chapter_index,
            chapter_name=chapter_name,
            source="endnote",
            para_index=20_000 + int(note_id),
            text=note_text,
            style="Endnote Text",
            page=current_page,
            excluded=False,
            exclude_reason="",
        )
        seg.mask = build_segment_mask(note_text)
        segments.append(seg)

    return segments

