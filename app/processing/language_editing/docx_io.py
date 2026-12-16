"""
DOCX reader and Word Tracked Changes exporter for Ninja Inkflow Language Editing.
Writes accepted edits back as Word revision marks (w:ins / w:del) with author="S4c_LE"
(the Language Review stage name, see app/core/review_stages.py).
"""
import copy
import datetime
import itertools
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
try:  # registers footnotes/endnotes as live XML parts before any Document() is opened
    from app.processing import word_notes as _word_notes  # noqa: F401
except Exception:  # standalone use
    _word_notes = None

import re

_ids = itertools.count(1)


MARKUP_TAG_RE = re.compile(
    r"</?[A-Za-z0-9_\-\.]+(\s+[^>]*|\s*)>|\[/?[A-Za-z0-9_\-\.]+(\s+[^\]]*|\s*)\]",
    re.IGNORECASE
)


def is_markup_tag_paragraph(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    cleaned = MARKUP_TAG_RE.sub("", t).strip()
    return len(cleaned) == 0


_PUBLISHER_HEADING_STYLES: frozenset[str] = frozenset({
    # LWW / Elsevier / Wolters Kluwer manuscript convention:
    # "A-Head" (level 1 sub-head), "B-Head" (level 2), "C-Head", "D-Head".
    # After ``s_norm`` collapses whitespace / hyphen / underscore, these
    # become "ahead", "bhead", "chead", "dhead".
    "ahead", "bhead", "chead", "dhead", "ehead",
    # Section head/title conventions.
    "subhead", "subheading", "subsectionhead", "subsectionheading",
    "sectionhead", "sectionheading", "sectiontitle", "sectionsubtitle",
    # LWW's numbered head styles ("LWW Head 1" → "lwwhead1").
    "lwwhead", "lwwhead1", "lwwhead2", "lwwhead3", "lwwhead4", "lwwhead5", "lwwhead6",
    # Other common "head{letter|digit}" conventions.
    "heada", "headb", "headc", "headd",
})

# Short-form section/sub-head codes. SH, SH1, SH-1, SH 1, A1, A2, B1 …
# After ``s_norm`` strips whitespace/hyphens/underscores, patterns like
# ``SH-1``/``SH 1`` collapse to ``sh1``. We accept SH followed by an optional
# digit, and single-letter + digit combos used by LWW/Elsevier sub-heads.
_PUBLISHER_HEADING_PATTERN = re.compile(r"^(?:sh\d*|[a-d][1-9])$")

# Publisher list-style suffixes. Paragraphs numbered or bulleted by
# Word's list engine are rendered without inline bullet / numeral text,
# so the sentence-shape heuristics can't tell they're list items from
# the character content alone. Detect via style name: the ``List …``
# built-ins (Word's default list family) plus the LWW / Elsevier
# convention of ``…-FIRST`` / ``…-MID`` / ``…-LAST`` on ``BL`` / ``NL``
# / ``RQNL`` list bodies. Returning True keeps ``role=body`` (so
# spelling / grammar still runs) but flags the paragraph for the
# sentence-level rules to skip terminal-period and start-capital
# suggestions.
# Publisher list-prefix tokens used by the "bulleted body" / "numbered
# review-question" conventions. A style whose parts include any of
# these tokens is treated as a list item. Kept intentionally narrow —
# ``txt`` / ``dia`` / ``ttl`` / ``head`` / ``h\d+`` are NOT in the set
# so publisher body / title / heading styles don't get mis-classified.
_PUBLISHER_LIST_PREFIX_RE = re.compile(r"^(?:bl|nl|rql|rqnl)\d*$")


def _is_list_item_style(style_name: str) -> bool:
    """True when the Word paragraph style indicates a list item whose
    text was rendered by Word's list engine (no inline bullet / numeral
    in the text) rather than typed inline. Used by classify_paragraphs
    to flag the paragraph so SL002 / SL003 skip it even when the
    sentence content has no leading ``•`` / ``A.`` character."""
    s = (style_name or "").strip().lower()
    if not s:
        return False
    s_norm = re.sub(r"[\s\-_]+", "", s)
    # Word built-ins: ``List Paragraph`` / ``List Bullet`` / ``List
    # Number`` / ``List Continue`` / ``List Bullet 2`` / … all start
    # with ``list`` once normalised.
    if s_norm.startswith("list"):
        return True
    # Publisher conventions: split on separators and look for a list
    # prefix + first/mid/last/cont tail pair, OR a bare publisher list
    # prefix (``BL`` / ``NL`` / ``RQNL`` without a tail).
    parts = [p for p in re.split(r"[\s\-_]+", s) if p]
    if not parts:
        return False
    # Any component that's a bare publisher-list prefix (BL / NL / RQNL
    # / CJCNNBL / …) is a strong signal.
    for p in parts:
        if _PUBLISHER_LIST_PREFIX_RE.match(p):
            # If this prefix is paired with a first/mid/last tail
            # OR stands alone, treat as a list item. Standalone ``BL`` /
            # ``NL`` matches the plain publisher body-list style.
            return True
    return False


# Publisher heading-style TAIL conventions. Many manuscripts namespace
# their heading style with a prefix identifying the feature ("CJC" =
# clinical judgement case box, "BX1" / "BX2" = Box level 1/2, "CTC" =
# critical thinking challenge, "REF" = references, "NBX" = numbered
# box) joined to a tail that names the heading level: ``-TTL`` /
# ``-TTL2`` / ``-SUBTTL`` for titles and ``-H1`` / ``-H2`` for heads.
# A hard-coded list of prefixes would need an edit for every new feature
# box the production team ships — instead we split the style name on
# word-boundary separators (hyphen / underscore / whitespace) and match
# the LAST component against the common tail conventions. Styles whose
# tail doesn't match any pattern (``BL-FIRST``, ``RQ-NL2-MID``,
# ``CJC-NN-TXT``) remain body so their spelling / grammar / punctuation
# still gets reviewed.
_PUBLISHER_HEADING_TAIL_RE = re.compile(
    r"(?:ttl\d*|subttl\d*|title\d*|subtitle\d*|head\d*|heading\d*|h\d+)"
)


def is_heading_style(style_name: str, text: str) -> bool:
    s = (style_name or "").strip().lower()
    # Normalize space/hyphen/underscore variants so "ChapterNumber", "chapter_number",
    # "Chapter-Number" and "Chapter Number" all collapse to the same key.
    s_norm = re.sub(r"[\s\-_]+", "", s)
    t = (text or "").strip()

    # Check style name
    if s.startswith(("heading", "head", "h1", "h2", "h3", "h4", "h5", "h6")) or s_norm in {
        "pt", "cn", "ct", "obj", "obj1",
        "parttitle", "chapternumber", "chaptertitle", "chapterauthor", "title",
    }:
        return True

    # Publisher-specific heading styles (LWW A-Head/B-Head/..., Subhead,
    # Section Title, LWW Head 1, SH1, A2, …). Backs
    # ``Ninja Inkflow_LE module_1.xlsx`` rows #11/#12 where ``terminal_punctuation``
    # fired on headings whose style name didn't match the prefix list above.
    if s_norm in _PUBLISHER_HEADING_STYLES:
        return True
    if s_norm and _PUBLISHER_HEADING_PATTERN.fullmatch(s_norm):
        return True

    # Suffix-based recognition for prefixed heading styles
    # (``CJC-TTL`` / ``CJC-TTL2`` / ``CJC-SUBTTL`` / ``CJC-NN-TTL`` /
    # ``BX1-H1`` / ``BX2-H1`` / ``CTC-H1`` / ``REF-H1`` / ``NBX-TTL``).
    # Split on the SAME word-boundary separators the normaliser strips
    # and inspect the final component — body styles like ``BL-FIRST`` /
    # ``RQ-NL2-MID`` / ``CJC-NN-TXT`` keep body classification because
    # their tails (``first``, ``mid``, ``txt``) don't match the pattern.
    parts = [p for p in re.split(r"[\s\-_]+", s) if p]
    if parts and _PUBLISHER_HEADING_TAIL_RE.fullmatch(parts[-1]):
        return True

    # Check text tag prefix patterns e.g. <H1-INTRO>, <H2-SUB>, <PT>, <CN>, <CT>, <OBJ1>, <FM-TITLE>
    if re.match(r"^<(H[1-6](-[A-Z0-9]+)?|PT|CN|CT|OBJ[0-9]*|TITLE|PART|CHAPTER|FM-[A-Z0-9]+)[^>]*>", t, re.IGNORECASE):
        return True

    return False


def is_reference_style(style_name: str, text: str) -> bool:
    s = (style_name or "").strip().upper()
    t = (text or "").strip()
    if s in {"REF-U", "REF-N", "REF", "REFERENCE", "REFERENCES", "REFERENCE-NUMBERED", "REFERENCE-ALPHABETICAL"} or s.startswith("BIB"):
        return True
    if t.upper().startswith(("<REF-U>", "<REF-N>", "<REF>", "<BIB>")):
        return True
    return False


def _style_name_resolver():
    """Return ``f(p) -> p.style.name if p.style else ""`` memoised per
    paragraph style id.

    python-docx resolves ``p.style`` by searching the styles part, and an
    unstyled paragraph falls back to the *default* style, found by
    scanning every style in the document. On real manuscripts this cost
    seconds per read. The resolved name depends only on the paragraph's
    ``w:pStyle`` id, so one lookup per distinct id gives the same result.
    """
    cache: dict = {}

    def resolve(p):
        try:
            sid = p._p.style
        except AttributeError:
            return p.style.name if p.style else ""
        if sid not in cache:
            style = p.style
            cache[sid] = style.name if style else ""
        return cache[sid]

    return resolve


def read_paragraphs(path: str) -> tuple[Document, list[tuple[int, str]]]:
    """Return python-docx Document object and filtered list of (paragraph_index, paragraph_text)."""
    doc = Document(path)
    paras = []
    style_name_of = _style_name_resolver()

    in_front_matter = False
    in_ref_block = False
    
    for i, p in enumerate(doc.paragraphs):
        raw_text = p.text or ""
        text = raw_text.strip()
        if not text:
            continue
            
        t_lower = text.lower()
        
        # Check boundary tags
        if "<front>" in t_lower:
            in_front_matter = True
        if "<body>" in t_lower:
            in_front_matter = False
            if t_lower == "<body>":
                continue
                
        if "<ref-open>" in t_lower:
            in_ref_block = True
        if "<ref-close>" in t_lower:
            in_ref_block = False
            if t_lower == "<ref-close>":
                continue
                
        # Skip if currently inside front matter or reference block, or standalone boundary tag
        if in_front_matter or in_ref_block or t_lower in ("<front>", "<ref-open>"):
            continue
            
        # Skip paragraphs that consist purely of markup tags e.g. <FIG3.4>, <TAB3.2>, <BXM>, </BXM>, <EXT>, </EXT>
        if is_markup_tag_paragraph(text):
            continue
            
        style_name = style_name_of(p)

        # Skip headings
        if is_heading_style(style_name, text):
            continue
            
        # Skip reference styles (REF-U, REF-N, etc.)
        if is_reference_style(style_name, text):
            continue
            
        paras.append((i, raw_text))

    # Footnote / endnote paragraphs are checked like body text. Their indexes
    # (word_notes.note_para_index) sit far above any body index.
    try:
        from app.processing import word_notes
        for idx, p, _kind, _nid in word_notes.iter_note_paragraphs(doc):
            raw_text = p.text or ""
            text = raw_text.strip()
            if not text or is_markup_tag_paragraph(text):
                continue
            paras.append((idx, raw_text))
    except Exception:
        pass

    return doc, paras


def build_italic_spans_by_para(doc: Document) -> dict[int, dict[str, list[tuple[int, int]]]]:
    """Return per-paragraph italic character ranges.

    Walks every ``w:p`` run and classifies each character range into
    one of two sets based on ``run.italic``:

    * ``"italic"`` — ``run.italic is True`` (direct formatting).
    * ``"not_italic"`` — ``run.italic is False`` (direct formatting
      that explicitly disables italic).

    Runs with ``run.italic is None`` — meaning "inherit from paragraph
    or character style" — are treated as UNKNOWN and recorded in
    NEITHER set. This matters for the Genus-Species GS-003 italic
    check: a run whose italic comes from a style (very common in
    scientific publishing — journals set a species style that applies
    italic) looks like ``italic=None`` on the run even though the
    rendered text is italic. Firing GS-003 on inherited italic would
    generate a false positive on a correctly-formatted name, exactly
    the behaviour the user flagged ("do not generate a finding on a
    correct name"). GS-003 therefore reads ``not_italic`` only: it
    fires only when the span contains at least one character whose
    italic state is explicitly False.

    Return shape: ``{para_index: {"italic": [...], "not_italic": [...]}}``.
    Paragraphs with no relevant runs are omitted; callers treat a
    missing entry as "no explicit formatting to evaluate".

    Includes footnote and endnote paragraphs so the GS detector sees
    the same universe of text the engine analyses."""
    out: dict[int, dict[str, list[tuple[int, int]]]] = {}

    def _collect(para_index: int, paragraph) -> None:
        italic: list[tuple[int, int]] = []
        not_italic: list[tuple[int, int]] = []
        cursor = 0
        for run in paragraph.runs:
            text = run.text or ""
            n = len(text)
            if n == 0:
                continue
            start, end = cursor, cursor + n
            cursor = end
            state = run.italic  # True / False / None
            if state is True:
                _append_or_merge(italic, start, end)
            elif state is False:
                _append_or_merge(not_italic, start, end)
            # state is None → inherited; do not record in either set.
        if italic or not_italic:
            out[para_index] = {"italic": italic, "not_italic": not_italic}

    for i, p in enumerate(doc.paragraphs):
        _collect(i, p)

    try:
        from app.processing import word_notes
        for idx, p, _kind, _nid in word_notes.iter_note_paragraphs(doc):
            _collect(idx, p)
    except Exception:
        pass

    return out


def _append_or_merge(spans: list[tuple[int, int]], start: int, end: int) -> None:
    """Append ``(start, end)`` or merge with the previous span when
    they are adjacent — keeps logically-contiguous formatting in a
    single range so the detector can answer coverage questions with
    one pass instead of walking fragmented runs."""
    if spans and spans[-1][1] == start:
        spans[-1] = (spans[-1][0], end)
    else:
        spans.append((start, end))


def paragraph_at(doc: Document, para_index: int):
    """The paragraph a finding's ``para_index`` names: body or footnote / endnote."""
    from app.processing import word_notes
    return word_notes.paragraph_at(doc, para_index)


# Phase D: per-paragraph role classifier for the abbreviations module.
# Walks ``doc.paragraphs`` once and returns a role dict per index covering
# the metadata AB11/AB12/AB14/AB15/AB16 need to differentiate manuscript
# regions (heading, title, caption, abstract, table, figure, body).

_HEADING_STYLE_LEVEL_RE = re.compile(r"heading\s*(\d+)", re.IGNORECASE)
_HEADING_TAG_RE = re.compile(r"^<\s*h(\d+)\b", re.IGNORECASE)
_CAPTION_TEXT_RE = re.compile(r"^(table|figure|fig\.)\s+\d", re.IGNORECASE)
_TITLE_TAG_RE = re.compile(r"^<\s*(title|ct|pt)\b", re.IGNORECASE)

# Heading text that opens a References/Bibliography region per the
# journal production user manual: "Only REF-N / REF-U paragraphs between
# <ref-open> and <ref-close> (or under the References heading) count as
# references." The region starts at the heading and continues until the
# next chapter-boundary heading (or EOF) so entries typeset in Normal
# paragraph style without any per-paragraph REF-* tag are still excluded
# from Language Editing analysis.
_REFERENCE_HEADING_TEXT_RE = re.compile(
    r"^\s*(?:"
    r"references?"
    r"|bibliography"
    r"|(?:selected\s+)?bibliography"
    r"|works?\s+cited"
    r"|literature\s+cited"
    r"|further\s+reading"
    r"|suggested\s+reading"
    r"|references?\s+(?:and|&)\s+(?:further\s+reading|notes?|bibliography)"
    r"|notes?\s+(?:and|&)\s+references?"
    r")"
    r"[\s\.\:\—\-–]*$",
    re.IGNORECASE,
)


def _is_reference_heading_text(text: str) -> bool:
    """True when a heading's visible text names a References /
    Bibliography section. Strips any leading inline tag (``<h1>`` style
    markup authors sometimes bake into the paragraph text) before
    matching so ``<H1>References`` is recognised the same as a plain
    ``References`` heading."""
    cleaned = re.sub(r"<[^>]+>", "", text or "").strip()
    if not cleaned:
        return False
    return bool(_REFERENCE_HEADING_TEXT_RE.match(cleaned))

# Characters that terminate a sentence. A paragraph whose last non-
# whitespace character is one of these is sentence-terminated; one that
# isn't may be an informal title (see ``_is_informal_title`` below).
_TERMINAL_PUNCTUATION_CHARS = frozenset('.!?:;"\')]')


def _is_informal_title(p) -> bool:
    """Detect section titles that the DOCX author formatted as bolded
    runs inside a plain ``Normal`` paragraph instead of applying a
    Heading / Title style. Classic pattern in copy-edited manuscripts:
    ``THE STUDY`` or ``Impact of ... quality of life`` sit as 100%-
    bold ``Normal`` paragraphs with no terminal punctuation, directly
    above the running prose.

    Signal: every non-empty run in the paragraph is bold AND the
    paragraph has no sentence-terminating punctuation. The combination
    is distinctive — a body paragraph with emphasis-bolding has
    mixed-bold runs, and a legitimate sentence ends in a terminator.

    Returns False on empty paragraphs so the caller can fall through
    to its existing body-vs-caption logic.
    """
    text = (p.text or "").strip()
    if not text:
        return False
    if text[-1] in _TERMINAL_PUNCTUATION_CHARS:
        return False
    # Inspect all runs that carry visible text. If every one is bold
    # (``run.bold is True`` — explicitly set, not inherited-as-None),
    # treat the paragraph as an informal title. A single non-bold run
    # anywhere drops it back to body.
    has_run = False
    for r in p.runs:
        if not (r.text or "").strip():
            continue
        has_run = True
        if r.bold is not True:
            return False
    return has_run


def classify_paragraphs(doc) -> dict[int, dict]:
    """Return per-paragraph role metadata keyed by python-docx index.

    Each value is a dict with:
      * ``style``             — raw ``p.style.name`` or ''
      * ``role``              — ``body`` | ``heading`` | ``title`` |
                                ``caption`` | ``reference``
      * ``level``             — heading level 1–9 (None if not a heading)
      * ``chapter_boundary``  — True on top-level headings / Title paragraphs
      * ``in_abstract``       — True inside ``<abstract>…</abstract>`` /
                                ``<ABS>`` / Abstract style
      * ``in_table``          — True inside ``<table>…</table>`` or Table-
                                styled runs
      * ``in_table_note``     — True when ``in_table`` AND role=="caption";
                                marks the table's notes/caption line
                                where it IS legitimate for authors to
                                define an abbreviation (Phase 4).
      * ``in_figure``         — True inside ``<figure>`` / ``<fig>`` …
      * ``in_figure_legend``  — True when ``in_figure`` AND role=="caption";
                                the figure's legend text where
                                abbreviation definitions are expected
                                (Phase 4).
      * ``in_epigraph``       — True inside ``<epigraph>…</epigraph>`` or
                                Epigraph-styled paragraphs
      * ``in_src``            — True inside ``<src>…</src>`` (code /
                                source blocks) or Code/Source-styled
                                paragraphs
      * ``in_extract``        — True inside ``<extract>…</extract>`` or
                                Extract/BlockQuote-styled paragraphs
                                (long quoted passages; ref/epi/src/
                                extract are the four boundary-tag
                                regions required for Language Editing
                                exclusion).
      * ``in_references``     — True inside ``<references>…</references>``
                                or ``<REF>…</REF>`` boundary tags.
                                Reference entries typeset in Normal
                                paragraph style (common bibliography
                                pattern) cannot be detected without
                                such a boundary tag — they'd pass as
                                body text otherwise. See Issue 2.

    The role / in_* flags carry through adjacent paragraphs until the
    closing tag is seen. The paragraphs between those tags all share the
    same flag — a reviewer reading the manuscript needs that continuity.
    """
    out: dict[int, dict] = {}
    in_abstract = False
    in_table = False
    in_figure = False
    in_epigraph = False
    in_src = False
    in_extract = False
    in_references = False
    # Tracks whether the current in_references region was opened by a
    # ``References`` heading (as opposed to a ``<references>`` /
    # ``<ref-open>`` boundary tag or a Reference paragraph style). A
    # heading-opened region has no closing tag — it ends at the next
    # chapter-boundary heading (or EOF). Boundary-tag regions are closed
    # explicitly by their matching close tag and MUST NOT be affected by
    # a subsequent chapter-boundary heading inside the section.
    in_references_opened_by_heading = False
    style_name_of = _style_name_resolver()
    for i, p in enumerate(doc.paragraphs):
        text = (p.text or "").strip()
        style = style_name_of(p) or ""
        tl = text.lower()
        style_lc_boundary = style.strip().lower()

        # Boundary tags (open BEFORE classifying this paragraph; close
        # AFTER so a tag paragraph itself is still inside its region).
        if "<abstract>" in tl or style_lc_boundary == "abstract":
            in_abstract = True
        if "<table>" in tl:
            in_table = True
        if "<figure>" in tl or "<fig>" in tl:
            in_figure = True
        # Epigraph: author quote block at chapter start. Boundary tag OR
        # the Word paragraph style literally named "Epigraph".
        if "<epigraph>" in tl or style_lc_boundary == "epigraph":
            in_epigraph = True
        # Source / code block. Boundary tag OR Code / Source / SourceCode /
        # CodeBlock paragraph styles (common conventions across templates).
        if "<src>" in tl or style_lc_boundary in {"code", "source", "sourcecode", "codeblock", "src"}:
            in_src = True
        # Extract: long quoted passage set off from body. Boundary tag
        # OR Extract / BlockQuote / BlockQuotation / Quotation paragraph
        # styles (common conventions).
        if "<extract>" in tl or style_lc_boundary in {
            "extract", "blockquote", "blockquotation", "quotation", "quote",
        }:
            in_extract = True
        # References section. Many templates typeset references in
        # Normal paragraphs with no distinguishing style — only a
        # boundary tag can mark them reliably. ``<references>``,
        # ``<REF>``, and the long-form ``<ref-open>`` all open the
        # region; ``is_reference_style`` still catches explicit
        # Reference / Bibliography / BibEntry styles at the per-paragraph
        # level below. The ``<ref-open>`` / ``<ref-close>`` form is the
        # convention documented in the journal production user manual
        # (``Only REF-N / REF-U paragraphs between <ref-open> and
        # <ref-close> … count as references``) and used across the
        # existing reference-review and journal-styling tests. It must
        # be recognised here too so entries typeset in Normal paragraph
        # style between the boundary tags are tagged in_references and
        # skipped by the Language Editing router gate — the
        # ``read_paragraphs`` extraction filter is NOT a guarantee
        # (some code paths classify without re-running extraction).
        if "<references>" in tl or "<ref>" in tl or "<ref-open>" in tl or style_lc_boundary in {
            "references", "bibliography", "bibliographyentry", "bibentry",
            "referenceslist", "reflist",
        }:
            in_references = True
            in_references_opened_by_heading = False

        role = "body"
        level: int | None = None
        chapter_boundary = False
        style_lc = style.strip().lower()

        if is_heading_style(style, text):
            role = "heading"
            m = _HEADING_STYLE_LEVEL_RE.search(style)
            if m:
                level = int(m.group(1))
            else:
                mt = _HEADING_TAG_RE.search(text)
                if mt:
                    level = int(mt.group(1))
            if level == 1 or style_lc.startswith("title") or style_lc in {
                "chapternumber", "chaptertitle", "parttitle",
            }:
                chapter_boundary = True
                role = "title" if (
                    style_lc.startswith("title") or _TITLE_TAG_RE.match(text)
                    or style_lc in {"chaptertitle", "chapternumber", "parttitle"}
                ) else role
        elif _TITLE_TAG_RE.match(text) or style_lc.startswith("title"):
            role = "title"
            chapter_boundary = True
        elif is_reference_style(style, text):
            role = "reference"
        elif style_lc.startswith("caption") or _CAPTION_TEXT_RE.match(text):
            role = "caption"
        elif _is_informal_title(p):
            # Fallback — paragraph is styled ``Normal`` but every run is
            # bold and there's no terminal punctuation. Treat as a
            # heading so the router's paragraph-exclusion gate skips it
            # for every rule category (no spurious terminal_punctuation
            # or passive_voice findings on titles).
            role = "heading"

        # Heading-driven in_references opener / closer. A ``References``
        # or ``Bibliography`` heading (any level) opens the region; it
        # continues until the next chapter-boundary heading or EOF —
        # the convention used by non-templated manuscripts that don't
        # wrap entries with ``<ref-open>`` / ``<ref-close>`` or carry
        # per-paragraph REF-U / REF-N style. Ordering matters:
        #   * A chapter-level ``References`` heading is itself a
        #     chapter_boundary; we must open the region at it rather
        #     than closing a hypothetical previous one on the same
        #     paragraph.
        #   * Subsequent chapter-boundary headings that are NOT also
        #     reference-section titles close the region.
        # Boundary-tag regions (``<references>`` / ``<ref-open>`` /
        # Bibliography style) are NOT closed here — their close tag
        # does that job explicitly below. Tracked via
        # ``in_references_opened_by_heading`` so a chapter heading
        # inside a boundary-tagged references block doesn't
        # prematurely clear the flag.
        if role in ("heading", "title") and _is_reference_heading_text(text):
            in_references = True
            in_references_opened_by_heading = True
        elif role in ("heading", "title") and chapter_boundary and in_references_opened_by_heading:
            in_references = False
            in_references_opened_by_heading = False

        # Positive subroles for Phase-4 abbreviations rules.
        # ``in_table_note`` and ``in_figure_legend`` combine the region
        # flag with the paragraph's caption role so Abbreviations can
        # treat a definition inside a table's notes line or a figure's
        # legend as a legitimate local definition (AB15 should NOT flag
        # the abbreviation as undefined when its expansion appears in
        # the caption line attached to the same table / figure).
        in_table_note = bool(in_table and role == "caption")
        in_figure_legend = bool(in_figure and role == "caption")

        # List-item detection. Paragraphs styled as a list item carry
        # intentionally fragmentary content: no terminal period, and the
        # first letter may be lowercase when the item continues a stem
        # defined in the previous paragraph. We keep ``role=body`` so
        # spelling / grammar / term-matcher still run, but the
        # sentence-level checks (SL002 terminal_punctuation / SL003
        # start_capital) consult this flag and skip. Covered conventions:
        #   * Word's built-in ``List Paragraph`` / ``List Bullet`` /
        #     ``List Number`` / ``List Continue`` family — authors apply
        #     these when Word's bullet is injected by paragraph numbering
        #     rather than by typing a ``•`` into the text run.
        #   * LWW / Elsevier publisher list conventions whose style name
        #     tail is ``first`` / ``mid`` / ``last`` combined with a
        #     ``bl`` / ``nl`` / ``rqnl`` prefix (``BL-FIRST``,
        #     ``CJC-NN-BL-MID``, ``RQ-NL2-LAST``, …).
        is_list_item = _is_list_item_style(style)

        out[i] = {
            "style": style,
            "role": role,
            "level": level,
            "chapter_boundary": chapter_boundary,
            "in_abstract": in_abstract,
            "in_table": in_table,
            "in_table_note": in_table_note,
            "in_figure": in_figure,
            "in_figure_legend": in_figure_legend,
            "in_epigraph": in_epigraph,
            "in_src": in_src,
            "in_extract": in_extract,
            "in_references": in_references,
            "is_list_item": is_list_item,
            "text": p.text or "",
        }

        # Closing tags take effect AFTER this paragraph's classification.
        if "</abstract>" in tl:
            in_abstract = False
        if "</table>" in tl:
            in_table = False
        if "</figure>" in tl or "</fig>" in tl:
            in_figure = False
        if "</epigraph>" in tl:
            in_epigraph = False
        if "</src>" in tl:
            in_src = False
        if "</extract>" in tl:
            in_extract = False
        if "</references>" in tl or "</ref>" in tl or "<ref-close>" in tl:
            in_references = False
            in_references_opened_by_heading = False
    return out


def _run_at(runs: list, offset: int) -> tuple[int, int]:
    """Return (run_index, offset_within_run) for a char offset in paragraph text."""
    pos = 0
    for i, r in enumerate(runs):
        n = len(r.text)
        if offset <= pos + n:
            return i, offset - pos
        pos += n
    if runs:
        return len(runs) - 1, len(runs[-1].text)
    return 0, 0


def _mk_run(rPr, text: str, deltext: bool = False):
    r = OxmlElement("w:r")
    if rPr is not None:
        r.append(copy.deepcopy(rPr))
    t = OxmlElement("w:delText" if deltext else "w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    r.append(t)
    return r


def _wrap(tag: str, author: str, date: str, child):
    el = OxmlElement(tag)                     # w:ins or w:del
    el.set(qn("w:id"), str(next(_ids)))
    el.set(qn("w:author"), author)
    el.set(qn("w:date"), date)
    el.append(child)
    return el


def _rPr_with_italic(src_rPr):
    """Clone ``src_rPr`` (may be None) and ensure it declares ``w:i``
    and ``w:iCs`` (complex-script italic). Preserves every other
    property (bold, font, color, size, …). Used by
    :func:`apply_italic_tracked_change` to build the inserted run's
    formatting without mutating the original rPr in place."""
    rPr = copy.deepcopy(src_rPr) if src_rPr is not None else OxmlElement("w:rPr")
    # Strip any pre-existing w:i / w:iCs so we don't end up with
    # duplicated elements after the clone — Word tolerates duplicates
    # but a clean rPr is easier to inspect in regression tests.
    for tag in ("w:i", "w:iCs"):
        for existing in rPr.findall(qn(tag)):
            rPr.remove(existing)
    i_el = OxmlElement("w:i")
    iCs_el = OxmlElement("w:iCs")
    rPr.append(i_el)
    rPr.append(iCs_el)
    return rPr


def apply_italic_tracked_change(
    paragraph,
    start: int,
    end: int,
    author: str = "S4c_LE",
    date: str | None = None,
):
    """Apply italic formatting to ``paragraph.text[start:end]`` as a
    Word tracked change WITHOUT modifying the text itself.

    Writes a ``w:del`` wrapping the original span (so Word users see
    the strikethrough of the un-italicised version) and a ``w:ins``
    wrapping the same text with ``w:i`` + ``w:iCs`` applied on the
    inserted run's ``w:rPr``. Preserves every other formatting
    property via :func:`_rPr_with_italic`.

    Single-run and multi-run paths mirror :func:`apply_tracked_change`
    so span offsets that straddle runs are handled correctly. Returns
    the modified paragraph element for chaining.

    No decorative markers appear in the output — the asterisks /
    markdown italic the reviewer previously saw in the DOCX were a
    side-effect of writing ``*text*`` as a text replacement. This
    helper preserves the exact character content and only changes the
    run's ``w:rPr`` metadata.
    """
    date = date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = paragraph.runs
    if not runs or start >= end:
        return paragraph

    si, so = _run_at(runs, start)
    ei, eo = _run_at(runs, end)

    if si == ei:
        run = runs[si]
        rPr = run._r.find(qn("w:rPr"))
        text = run.text
        pre, body, post = text[:so], text[so:eo], text[eo:]
        if not body:
            return paragraph
        run.text = pre
        anchor = run._r
        seq = [
            _wrap("w:del", author, date, _mk_run(rPr, body, deltext=True)),
            _wrap("w:ins", author, date, _mk_run(_rPr_with_italic(rPr), body)),
        ]
        if post:
            seq.append(_mk_run(rPr, post))
        for el in reversed(seq):
            anchor.addnext(el)
        return paragraph

    # Multi-run span. Each contributing run keeps its own rPr in the
    # delete fragments; the matching insert fragments add w:i to each
    # run's rPr so the italic surface is per-run (Word collapses them
    # into a single italic span on render).
    first_run = runs[si]
    last_run = runs[ei]
    first_rPr = first_run._r.find(qn("w:rPr"))
    last_rPr = last_run._r.find(qn("w:rPr"))

    first_text = first_run.text
    last_text = last_run.text
    pre_first = first_text[:so]
    body_first = first_text[so:]
    body_last = last_text[:eo]
    post_last = last_text[eo:]

    middle = [runs[i] for i in range(si + 1, ei)]
    middle_fragments = [
        (r._r.find(qn("w:rPr")), r.text) for r in middle
    ]

    first_run.text = pre_first
    for r in middle:
        r._r.getparent().remove(r._r)
    last_run.text = post_last

    anchor = first_run._r

    del_el = _wrap("w:del", author, date, _mk_run(first_rPr, body_first, deltext=True))
    ins_el = _wrap("w:ins", author, date, _mk_run(_rPr_with_italic(first_rPr), body_first))
    for rPr, text in middle_fragments:
        if text:
            del_el.append(_mk_run(rPr, text, deltext=True))
            ins_el.append(_mk_run(_rPr_with_italic(rPr), text))
    if body_last:
        del_el.append(_mk_run(last_rPr, body_last, deltext=True))
        ins_el.append(_mk_run(_rPr_with_italic(last_rPr), body_last))

    anchor.addnext(ins_el)
    anchor.addnext(del_el)
    return paragraph


def apply_tracked_change(
    paragraph,
    start: int,
    end: int,
    new_text: str,
    author: str = "S4c_LE",
    date: str | None = None
):
    """Replace paragraph text[start:end] with ``new_text`` as a Word tracked change.

    Writes a ``w:del`` wrapping the removed content (keeping per-run ``w:rPr``
    for every fragment so bold/italic/font formatting survives) and a ``w:ins``
    for the new text. Supports spans that cross multiple runs — critical for
    hyphen-boundary fixes where Word often splits a compound across runs.

    Single-run fast path (``si == ei``) is preserved verbatim; multi-run only
    kicks in when a replacement actually straddles runs.
    """
    date = date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = paragraph.runs
    if not runs:
        return paragraph

    si, so = _run_at(runs, start)
    ei, eo = _run_at(runs, end)

    if si == ei:
        # ── Single-run (fast path, byte-for-byte identical to the pre-Phase-4
        #    behaviour so unchanged callers see no diff). ──────────────────
        run = runs[si]
        rPr = run._r.find(qn("w:rPr"))
        text = run.text
        pre, old, post = text[:so], text[so:eo], text[eo:]

        run.text = pre
        anchor = run._r
        seq = []
        if old:
            seq.append(_wrap("w:del", author, date, _mk_run(rPr, old, deltext=True)))
        if new_text:
            seq.append(_wrap("w:ins", author, date, _mk_run(rPr, new_text)))
        if post:
            seq.append(_mk_run(rPr, post))
        for el in reversed(seq):
            anchor.addnext(el)
        return paragraph

    # ── Multi-run span. Each contributing run keeps its own rPr in the
    #    delete fragments so struck-through text in Word retains the
    #    original formatting (bold/italic/subscript/font family/colour). ──
    first_run = runs[si]
    last_run = runs[ei]
    first_rPr = first_run._r.find(qn("w:rPr"))
    last_rPr = last_run._r.find(qn("w:rPr"))

    first_text = first_run.text
    last_text = last_run.text

    pre_first = first_text[:so]
    del_first = first_text[so:]       # tail of first run → w:del
    del_last = last_text[:eo]         # head of last run  → w:del
    post_last = last_text[eo:]

    middle = [runs[i] for i in range(si + 1, ei)]
    # Capture rPr + text BEFORE we mutate anything downstream so that
    # python-docx's lazy XPath queries don't fire against half-removed
    # elements.
    middle_fragments = [
        (r._r.find(qn("w:rPr")), r.text) for r in middle
    ]

    # Build the single w:del container holding per-run fragments. One
    # w:del element with multiple w:r children is the canonical Word
    # shape for a cross-formatting tracked deletion.
    del_el = OxmlElement("w:del")
    del_el.set(qn("w:id"), str(next(_ids)))
    del_el.set(qn("w:author"), author)
    del_el.set(qn("w:date"), date)
    if del_first:
        del_el.append(_mk_run(first_rPr, del_first, deltext=True))
    for rPr, text in middle_fragments:
        if text:
            del_el.append(_mk_run(rPr, text, deltext=True))
    if del_last:
        del_el.append(_mk_run(last_rPr, del_last, deltext=True))

    # Single w:ins (empty replacements fall through — the deletion still
    # fires, matching Word's behaviour for a pure-delete tracked change).
    ins_el = None
    if new_text:
        ins_el = _wrap("w:ins", author, date, _mk_run(first_rPr, new_text))

    # Mutate paragraph structure LAST so a mid-flight exception leaves the
    # paragraph coherent for the caller to retry.
    first_run.text = pre_first
    last_run.text = post_last
    for r in middle:
        r._r.getparent().remove(r._r)

    # Document order: first_run → w:del → w:ins → last_run.
    anchor = first_run._r
    # addnext puts the new element RIGHT AFTER the anchor; call in reverse
    # order of desired document position so ins ends up between del and
    # last_run.
    if ins_el is not None:
        anchor.addnext(ins_el)
    anchor.addnext(del_el)

    return paragraph


def apply_highlight_change(
    paragraph,
    start: int,
    end: int,
    color: str = "yellow"
):
    """
    Applies background highlight color (e.g. 'yellow', 'cyan', 'magenta') to paragraph text[start:end] in Word XML.
    Does NOT delete or replace any text.
    """
    runs = paragraph.runs
    if not runs:
        return paragraph

    si, so = _run_at(runs, start)
    ei, eo = _run_at(runs, end)

    if si != ei:
        eo = len(runs[si].text)

    run = runs[si]
    rPr = run._r.find(qn("w:rPr"))

    text = run.text
    pre, target, post = text[:so], text[so:eo], text[eo:]

    run.text = pre
    anchor = run._r
    seq = []

    if target:
        hl_rPr = copy.deepcopy(rPr) if rPr is not None else OxmlElement("w:rPr")
        hl_el = OxmlElement("w:highlight")
        hl_el.set(qn("w:val"), color)
        hl_rPr.append(hl_el)
        seq.append(_mk_run(hl_rPr, target))

    if post:
        seq.append(_mk_run(rPr, post))

    for el in reversed(seq):
        anchor.addnext(el)

    return paragraph

