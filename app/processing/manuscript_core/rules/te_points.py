"""TE (technical editing) style-point detectors.
Each detector returns Findings for every hit. We don't try to pick the
"correct" form — we surface all forms so the editor can see which dominates
and enforce consistency.
"""
from __future__ import annotations
from manuscript_core.rules.base import Finding, iter_unmasked_matches
import re
from typing import Iterable
from manuscript_core.extractor import Segment
from manuscript_core.rules.finding_builder import build_finding
# Shortcut: build a Finding from a segment + match with common fields.
# The builder uses a surface-specific search pattern rather than the shared regex,
# so "one" matches only "one" when several number rules apply, and attaches the
# CE checklist metadata and per-option replacements.
def _f(seg: Segment, m: re.Match, category: str, rule_id: str,
       rule_label: str, canonical: str, severity: str = "info",
       pat: re.Pattern | None = None) -> Finding:
    return build_finding(seg, m.start(), m.end(), rule_id, rule_label, canonical,
                         m=m, category=category, severity=severity)
# ---------------------------------------------------------------------------
# Rule 1: percent style — %, percent, per cent
# ---------------------------------------------------------------------------
PERCENT_PATTERNS = [
    (re.compile(r"\b\d+(?:\.\d+)?\s*%"), "percent_symbol"),
    (re.compile(r"(?:\b\d+(?:\.\d+)?\s*)?\bpercent\b", re.IGNORECASE), "percent_word"),
    (re.compile(r"(?:\b\d+(?:\.\d+)?\s*)?\bper\s+cent\b", re.IGNORECASE), "per_cent_word"),
    # "percentage" alone ("a smaller percentage") is plain English: only "25 percentage" is checked
    (re.compile(r"\b\d+(?:\.\d+)?\s*percentage\b(?!\s+points?\b)", re.IGNORECASE), "percent_percentage"),
]
def detect_percent(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in PERCENT_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "% vs percent vs per cent", "percent_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 2: ellipsis form
# ---------------------------------------------------------------------------
ELLIPSIS_PATTERNS = [
    (re.compile(r"\u2026"), "ellipsis_symbol"),
    (re.compile(r"\.\.\."), "ellipsis_3dots"),
    (re.compile(r"\.\s\.\s\."), "ellipsis_spaced"),
]
def detect_ellipsis(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in ELLIPSIS_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Ellipsis style", "ellipsis_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 3: AM/PM style — split by AM vs PM and dot variant
# ---------------------------------------------------------------------------
AMPM_PATTERNS = [
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*A\.M\."), "ampm_am_upper_dots"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*P\.M\."), "ampm_pm_upper_dots"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*a\.m\."), "ampm_am_lower_dots"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*p\.m\."), "ampm_pm_lower_dots"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*A\.M(?!\.)\b"), "ampm_am_upper_nodot"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*P\.M(?!\.)\b"), "ampm_pm_upper_nodot"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*a\.m(?!\.)\b"), "ampm_am_lower_nodot"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*p\.m(?!\.)\b"), "ampm_pm_lower_nodot"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*AM\b"), "ampm_am_upper"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*PM\b"), "ampm_pm_upper"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*am\b"), "ampm_am_lower"),
    (re.compile(r"\b\d{1,2}(?::\d{2})?\s*pm\b"), "ampm_pm_lower"),
]
def detect_ampm(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in AMPM_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "AM/PM style", "ampm_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 4: era markers — AD/BC with and without dots, split by marker
# ---------------------------------------------------------------------------
ERA_PATTERNS = [
    (re.compile(r"\bA\.D\."), "era_ad_dots"),
    (re.compile(r"\bB\.C\."), "era_bc_dots"),
    (re.compile(r"\bA\.D\b"), "era_ad_nodot"),
    (re.compile(r"\bB\.C\b"), "era_bc_nodot"),
    (re.compile(r"\bAD\b"), "era_ad"),
    (re.compile(r"\bBC\b"), "era_bc"),
]
def detect_era(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in ERA_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "AD/BC style", "era_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 6: leading zero — .5 vs 0.5
# ---------------------------------------------------------------------------
LEADING_ZERO_PATTERNS = [
    (re.compile(r"(?<![\w.])\.\d+"), "leading_zero_missing"),
    (re.compile(r"\b0\.\d+"), "leading_zero_present"),
]
def detect_leading_zero(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in LEADING_ZERO_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Leading zero on decimals", "leading_zero_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 7: multiplication sign — × vs x
# ---------------------------------------------------------------------------
TIMES_SIGN_PATTERNS = [
    (re.compile(r"\b\d+\s*\u00d7\s*\d+\b"), "times_symbol"),
    (re.compile(r"\b\d+\s*[xX]\s*\d+\b"), "times_letter"),
]
_SCI_TAIL_RE = re.compile(r"^(?:\^|[-−]\d)")
def detect_times(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in TIMES_SIGN_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            if m.group(0).endswith("10") and _SCI_TAIL_RE.match(seg.text[m.end():]):
                continue  # 3.2 x 10^5 is scientific notation (detect_sci_notation)
            yield _f(seg, m, "te_point", rule_id, "Multiplication sign (× vs x)", "times_sign_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 8: versus abbreviation
# ---------------------------------------------------------------------------
VERSUS_PATTERNS = [
    (re.compile(r"\bversus\b", re.IGNORECASE), "versus_full"),
    (re.compile(r"\bvs\."), "versus_vs_dot"),
    (re.compile(r"\bvs\b(?!\.)"), "versus_vs"),
    (re.compile(r"\bv\.(?=\s)"), "versus_v_dot"),
]
def detect_versus(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in VERSUS_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "versus / vs. / vs", "versus_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 9: Latin abbreviations
# ---------------------------------------------------------------------------
LATIN_PATTERNS = [
    (re.compile(r"\be\.g\.,?"), "latin_eg_dots"),
    (re.compile(r"\beg\b(?!\.)", re.IGNORECASE), "latin_eg_nodots"),
    (re.compile(r"\bi\.e\.,?"), "latin_ie_dots"),
    (re.compile(r"\bie\b(?!\.)", re.IGNORECASE), "latin_ie_nodots"),
    (re.compile(r"\betc\."), "latin_etc_dot"),
    (re.compile(r"\betc\b(?!\.)"), "latin_etc_nodot"),
    (re.compile(r"\bet al\b(?!\.)"), "latin_etal_nodot"),
]
def detect_latin_abbr(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in LATIN_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Latin abbreviation style", "latin_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 10: century style
# ---------------------------------------------------------------------------
CENTURY_PATTERNS = [
    (re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\s+century\b", re.IGNORECASE), "century_num_sg"),
    (re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\s+centuries\b", re.IGNORECASE), "century_num_pl"),
    (re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|twenty-first|twenty-second|twenty-third|twenty-fourth|twenty-fifth|twenty-sixth|twenty-seventh|twenty-eighth|twenty-ninth|thirtieth)\s+century\b", re.IGNORECASE), "century_spelled_sg"),
    (re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|twenty-first|twenty-second|twenty-third|twenty-fourth|twenty-fifth|twenty-sixth|twenty-seventh|twenty-eighth|twenty-ninth|thirtieth)\s+centuries\b", re.IGNORECASE), "century_spelled_pl"),
    (re.compile(r"\b\d{1,2}st\s+century\b", re.IGNORECASE), "century_st_sg"),
    (re.compile(r"\b\d{1,2}nd\s+century\b", re.IGNORECASE), "century_nd_sg"),
    (re.compile(r"\b\d{1,2}rd\s+century\b", re.IGNORECASE), "century_rd_sg"),
    (re.compile(r"\b\d{1,2}th\s+century\b", re.IGNORECASE), "century_th_sg"),
    (re.compile(r"\b\d{1,2}st\s+centuries\b", re.IGNORECASE), "century_st_pl"),
    (re.compile(r"\b\d{1,2}nd\s+centuries\b", re.IGNORECASE), "century_nd_pl"),
    (re.compile(r"\b\d{1,2}rd\s+centuries\b", re.IGNORECASE), "century_rd_pl"),
    (re.compile(r"\b\d{1,2}th\s+centuries\b", re.IGNORECASE), "century_th_pl"),
]
def detect_century(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in CENTURY_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Century style (numeric vs spelled)", "century_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 11: thousands separator
# ---------------------------------------------------------------------------
THOUSANDS_PATTERNS = [
    (re.compile(r"\b\d{1,3}(?:,\d{3})+\b"), "thousands_comma"),
    (re.compile(r"\b\d{1,3}(?:\u00a0\d{3})+\b"), "thousands_nbsp"),
    (re.compile(r"(?<!\d)\d{4,}(?!\d)"), "thousands_nosep"),
]
_YEAR_RE = re.compile(r"^(?:1\d{3}|20\d{2})$")
def _looks_like_year(text: str, start: int, end: int) -> bool:
    surface = text[start:end]
    if _YEAR_RE.match(surface):
        return True
    if end < len(text) and text[end] == "s" and _YEAR_RE.match(surface):
        return True
    if _YEAR_RE.match(surface):
        left = text[max(0, start - 8):start]
        right = text[end:end + 8]
        if re.search(r"\b(?:1\d{3}|20\d{2})\s*[\u2013\-]\s*$", left):
            return True
        if re.search(r"\b(?:1\d{3}|20\d{2})\s+to\s+$", left):
            return True
        if re.match(r"\s*[\u2013\-]\s*(?:1\d{3}|20\d{2})\b", right):
            return True
        if re.match(r"\s+to\s+(?:1\d{3}|20\d{2})\b", right):
            return True
    return False
def detect_thousands(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in THOUSANDS_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            if _looks_like_year(seg.text, m.start(), m.end()):
                continue
            yield _f(seg, m, "te_point", rule_id, "Thousands separator style", "thousands_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 12: Figure / Table / Box / Chapter references (numbered)
#
# Pattern hierarchy (most specific first to avoid double-counting):
#   Figures/Tables/Boxes (plural) with range connectors
#   Figure/Table/Box (singular) with dotted or dashed number
#   Figure/Table/Box (singular) plain
#   Fig/Figs, Tab/Tabs abbreviations (same hierarchy)
#   Lowercase variants
#   Chapter / Chapters
# ---------------------------------------------------------------------------
_N = r"\d+"          # integer
_NN = r"\d+\.\d+"    # dotted  e.g. 1.1
_SEP = r"(?:\.\d+)?" # optional dot part
# Connector alternation (order: longest/most specific first)
_CONN_DOTTED = (
    r"(?P<range>"
    r"(?:{nn})\s+through\s+(?:{nn})"
    r"|(?:{nn})\s+to\s+(?:{nn})"
    r"|(?:{nn})\s+and\s+(?:{nn})"
    r"|(?:{nn})\s*&\s*(?:{nn})"
    r"|(?:{nn})\u2013(?:{nn})"
    r"|(?:{nn})-(?:{nn})"
    r")"
).format(nn=_NN)
def _ref_patterns(singular: str, plural: str, abbr_s: str, abbr_p: str) -> list[tuple[re.Pattern, str, str]]:
    """Return (pattern, rule_id, label) triples for one reference type."""
    # Prefix for rule ids  e.g. "figure" -> "ref_figure_*"
    pfx = singular.lower()
    rows: list[tuple[re.Pattern, str, str]] = []
    # ---- Plural abbreviated (Figs/Tabs/Boxes) with connectors ----
    for rid, conn in [
        (f"ref_{abbr_p.lower()}_through",  r"\s+through\s+"),
        (f"ref_{abbr_p.lower()}_to",       r"\s+to\s+"),
        (f"ref_{abbr_p.lower()}_and",      r"\s+and\s+"),
        (f"ref_{abbr_p.lower()}_amp",      r"\s*&\s*"),
        (f"ref_{abbr_p.lower()}_endash",   r"\u2013"),
        (f"ref_{abbr_p.lower()}_dash",     r"-"),
    ]:
        pat = re.compile(
            rf"\b{re.escape(abbr_p)}\.?\s+{_NN}{conn}{_NN}\b",
            re.IGNORECASE,
        )
        rows.append((pat, rid, f"{abbr_p} range"))
    # ---- Plural full (Figures/Tables/Boxes) with connectors ----
    for rid, conn in [
        (f"ref_{plural.lower()}_through", r"\s+through\s+"),
        (f"ref_{plural.lower()}_to",      r"\s+to\s+"),
        (f"ref_{plural.lower()}_and",     r"\s+and\s+"),
        (f"ref_{plural.lower()}_amp",     r"\s*&\s*"),
        (f"ref_{plural.lower()}_endash",  r"\u2013"),
        (f"ref_{plural.lower()}_dash",    r"-"),
    ]:
        pat = re.compile(
            rf"\b{re.escape(plural)}\s+{_NN}{conn}{_NN}\b",
            re.IGNORECASE,
        )
        rows.append((pat, rid, f"{plural} range"))
    # ---- Abbreviated singular dotted / dashed / plain (Fig 1.1, Fig 1-1, Fig 1) ----
    rows.append((re.compile(rf"\b{re.escape(abbr_s)}\.?\s+{_NN}\b", re.IGNORECASE),
                 f"ref_{abbr_s.lower()}_dotted", f"{abbr_s} dotted"))
    rows.append((re.compile(rf"\b{re.escape(abbr_s)}\.?\s+{_N}-{_N}\b", re.IGNORECASE),
                 f"ref_{abbr_s.lower()}_dash", f"{abbr_s} dash"))
    rows.append((re.compile(rf"\b{re.escape(abbr_s)}\.?\s+{_N}\b(?![\.\-\d])", re.IGNORECASE),
                 f"ref_{abbr_s.lower()}_single", f"{abbr_s} single"))
    # ---- Abbreviated PLURAL dotted / single (Figs 1.1, Tabs 3.2, Tabs 3) ----
    rows.append((re.compile(rf"\b{re.escape(abbr_p)}\.?\s+{_NN}\b", re.IGNORECASE),
                 f"ref_{abbr_p.lower()}_dotted", f"{abbr_p} dotted"))
    rows.append((re.compile(rf"\b{re.escape(abbr_p)}\.?\s+{_N}\b(?![\.\-\d])", re.IGNORECASE),
                 f"ref_{abbr_p.lower()}_single_num", f"{abbr_p} single"))
    # ---- Full singular lowercase dotted ----
    rows.append((re.compile(rf"\b{singular.lower()}\s+{_NN}\b"),
                 f"ref_{pfx}_lc_dotted", f"{singular.lower()} dotted (lc)"))
    # ---- Abbreviated singular lowercase dotted ----
    rows.append((re.compile(rf"\b{abbr_s.lower()}\s+{_NN}\b"),
                 f"ref_{abbr_s.lower()}_lc_dotted", f"{abbr_s.lower()} dotted (lc)"))
    # ---- Full singular dotted / dashed / plain (Figure 1.1, Figure 1-1, Figure 1) ----
    rows.append((re.compile(rf"\b{re.escape(singular)}\s+{_NN}\b", re.IGNORECASE),
                 f"ref_{pfx}_dotted", f"{singular} dotted"))
    rows.append((re.compile(rf"\b{re.escape(singular)}\s+{_N}-{_N}\b", re.IGNORECASE),
                 f"ref_{pfx}_dash", f"{singular} dash"))
    rows.append((re.compile(rf"\b{re.escape(singular)}\s+{_N}\b(?![\.\-\d])", re.IGNORECASE),
                 f"ref_{pfx}_single", f"{singular} single"))
    # ---- Lowercase variants ----
    # The generic lowercase variant should only capture plain numbers if more specific dotted/dashed patterns are added.
    # rows.append((re.compile(rf"\b{singular.lower()}s?\s+{_N}(?:[\.\-]{_N})?\b"),
    #              f"ref_{pfx}_lc", f"{singular.lower()} lowercase"))
    return rows
_FIGURE_PATTERNS = _ref_patterns("Figure", "Figures", "Fig", "Figs")
_TABLE_PATTERNS  = _ref_patterns("Table",  "Tables",  "Tab", "Tabs")
_BOX_PATTERNS    = _ref_patterns("Box",    "Boxes",   "Box", "Boxes")
# Chapter references (simpler — no abbreviation, no dotted numbers)
_CHAPTER_PATTERNS = [
    (re.compile(r"\bChapters?\s+\d+\s+through\s+\d+\b", re.IGNORECASE), "ref_chapters_through"),
    (re.compile(r"\bChapters?\s+\d+\s+to\s+\d+\b",      re.IGNORECASE), "ref_chapters_to"),
    (re.compile(r"\bChapters?\s+\d+\s+and\s+\d+\b",     re.IGNORECASE), "ref_chapters_and"),
    (re.compile(r"\bChapters?\s+\d+\u2013\d+\b",         re.IGNORECASE), "ref_chapters_endash"),
    (re.compile(r"\bChapters?\s+\d+-\d+\b",              re.IGNORECASE), "ref_chapters_dash"),
    (re.compile(r"\bChapter\s+\d+\b",                    re.IGNORECASE), "ref_chapter_single"),
    # Abbreviated chapter references: "see Ch 9", "Ch. 9", "Chap. 9" -> "Chapter 9"
    (re.compile(r"\bCh(?:ap)?\.?\s?\d+\b(?![.\-–]\d)"),                  "ref_chapter_abbr"),
    (re.compile(r"\bchapters?\s+\d+\b"),                                  "ref_chapter_lc"),
]
# Caption label run into its text: "Figure 14.2Parental beliefs", "Table 3.1Rates of …"
_CAPTION_NOSPACE_RE = re.compile(
    r"^\s*(?:<[^>]+>\s*)*((Figure|Fig\.?|Table|Tab\.?|Box)\s+\d+(?:[.\-]\d+)*)(?=[A-Z][a-z]|\()")
_CAPTION_KIND = {"figure": "figure", "fig": "fig", "table": "table", "tab": "tab", "box": "box"}


def detect_caption_label_spacing(seg: Segment) -> Iterable[Finding]:
    """CE R75 / R76 / R126: a space must separate the caption label and the caption text."""
    m = _CAPTION_NOSPACE_RE.match(seg.text)
    if not m:
        return
    kind = _CAPTION_KIND[m.group(2).rstrip(".").lower()]
    label = m.group(1)
    fixed = f"{label} "
    yield build_finding(seg, m.start(1), m.end(1), f"cap_{kind}_nospace",
                        "Caption label and text run together", "reference_style",
                        option_replacements={str(i): fixed for i in range(1, 7)})


def detect_caption_labels(seg: Segment) -> Iterable[Finding]:
    """Extract figure/table/box labels from segments identified as captions."""
    if seg.exclude_reason != "caption":
        return
    yield from detect_caption_label_spacing(seg)
    for group, label in [
        (_FIGURE_PATTERNS,  "Figure reference style"),
        (_TABLE_PATTERNS,   "Table reference style"),
        (_BOX_PATTERNS,     "Box reference style"),
    ]:
        for pat, rule_id, _lbl in group:
            # We only want to capture the label itself, which usually appears 
            # at the beginning of the caption paragraph.
            m = pat.match(seg.text.lstrip())
            if m:
                # Adjust match start/end if we lstripped
                offset = len(seg.text) - len(seg.text.lstrip())
                # Re-match against the original text to get correct indices
                m_orig = pat.search(seg.text, pos=offset)
                if m_orig and m_orig.start() == offset:
                    cap_rule_id = rule_id.replace('ref_', 'cap_')
                    yield _f(seg, m_orig, "te_point", cap_rule_id, label, "reference_style", pat=pat)
                break # Only capture the leading label to avoid internal references
def detect_references(seg: Segment) -> Iterable[Finding]:
    for group, label in [
        (_FIGURE_PATTERNS,  "Figure reference style"),
        (_TABLE_PATTERNS,   "Table reference style"),
        (_BOX_PATTERNS,     "Box reference style"),
    ]:
        for pat, rule_id, _lbl in group:
            for m in iter_unmasked_matches(pat, seg.text, seg.mask):
                yield _f(seg, m, "te_point", rule_id, label, "reference_style", pat=pat)
    for pat, rule_id in _CHAPTER_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Chapter reference style", "reference_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 5: number ranges — "1 to 6", "1–6", "1-6"
# ---------------------------------------------------------------------------
RANGE_PATTERNS = [
    (re.compile(r"\b\d+\s+to\s+\d+\b"), "range_to"),
    (re.compile(r"\b\d+\u2013\d+\b"), "range_endash"),
    (re.compile(r"\b\d+-\d+\b"), "range_hyphen"),
]
def detect_number_ranges(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in RANGE_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            prefix = seg.text[max(0, m.start() - 30) : m.start()]
            if _CITATION_LABEL_PREFIX.search(prefix):
                continue
            if re.match(r"[-–]\d", seg.text[m.end():m.end() + 2]) or re.search(r"\d[-–]$", prefix):
                continue  # part of an ISBN, phone number or other code (978-1-4729-...)
            yield _f(seg, m, "te_point", rule_id, "Number range style", "range_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 13: number style (0–9 numeral vs spelled out and 0–99 numeral vs spelled out)
# ---------------------------------------------------------------------------
DIGIT_SPELL_PATTERNS = [
    (re.compile(r"(?<!\d)\b[0-9]\b(?!\d)"), "num_single_numeral"),
    (re.compile(r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine)\b", re.IGNORECASE), "num_single_spelled"),
    (re.compile(r"(?<!\d)\b(?:[1-9]?[0-9])\b(?!\d)"), "num_double_numeral"),
    (re.compile(r"\b(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[- \u2013](?:one|two|three|four|five|six|seven|eight|nine))?)\b", re.IGNORECASE), "num_double_spelled"),
    (re.compile(r"(?<!\d)\b0\b(?!\.)"), "num_zero_numeral"),
    (re.compile(r"\bzero\b", re.IGNORECASE), "num_zero_spelled"),
]
_CITATION_LABEL_PREFIX = re.compile(
    r'(?:'
    r'\b(?:Fig(?:ure)?s?|Figs?|Tables?|Tab(?:le)?s?|Box(?:es)?|'
    r'Chapters?|CHAPTER|Ch(?:ap)?|Sections?|Eq(?:uation)?s?|'
    r'App(?:endix)?(?:endices)?|Ref(?:erence)?s?|p\.?|pp\.?|para\.?)\s*\.?\s*|'
    r'\d+\.\s*'  # matches "3." in "Fig. 3.[1]"
    r')$',
    re.IGNORECASE,
)
# The rest of a number series after one of its numbers: ", 4, and 6" / " and 10" / " to 12"
_NUMBER_SERIES_RE = re.compile(r"(?:\s*(?:,|and|or|to|–|-)\s*(?:and\s+|or\s+)?\d+(?:\.\d+)?)+")
_UNIT_OR_COMPOUND_SUFFIX_RE = re.compile(
    r'^(?:\s*|-)(?:'
    r'kg|g|mg|mcg|\u03bcg|m|cm|mm|km|l|ml|lb|lbs|oz|yd|ft|in|mi|'
    r'feet|foot|inch(?:es)?|miles?|yards?|pounds?|ounces?|metres?|meters?|kilograms?|grams?|'
    r'mph|kph|rpm|hz|khz|mhz|ghz|v|w|kw|'
    r'sec|secs|seconds?|min|mins|minutes?|hr|hrs|hours?|days?|wk|wks|weeks?|mo|mos|months?|yr|yrs|years?|'
    r'fold|way|step|point|part|stage|degree|\u00b0|\u00ba|%|per\s+cent|percent|'
    r'/wk|/day|/hr|/sec|/min|/yr|/kg|/g|/m|/l|/ml'
    r')\b',
    re.IGNORECASE
)
# Whole, upper-case statistics abbreviations only: case-insensitive "se" / "ci" / "sd" matched
# inside ordinary words ("see", "since", "social") and silenced the number style near them.
_STATISTICAL_CONTEXT_RE = re.compile(
    r'(?:\b[pPnN]\s*[=<>]|\u00b1|\b(?:CI|SD|SE|SEM|IQR|OR|HR|RR)\b|(?i:\bratio)\s*\d|\b\d+:\d+\b)'
)
def is_number_exception(text: str, start: int, end: int, rule_id: str) -> bool:
    """Returns True if a number match at [start, end] is a standard publishing exception."""
    # 1. Decimal or Currency check: preceded/followed by dot, comma in numbers, or currency sign ($ € £ ¥)
    if start > 0 and text[start - 1] in ('$', '€', '£', '¥', '.', ','):
        return True
    if end < len(text) and text[end] in ('.', ','):
        if end + 1 < len(text) and text[end + 1].isdigit():
            return True
        if text[end] in ('°', 'º', '%'):
            return True

    # 2. Units / Compound Suffix check (e.g., "9 kg", "20 lb", "75 mph", "10-fold", "7 %")
    suffix = text[end : min(len(text), end + 25)]
    if _UNIT_OR_COMPOUND_SUFFIX_RE.match(suffix):
        return True
    # ...including a number inside a measured series or range: "2, 4, and 6 weeks", "6 and 10 months"
    series = _NUMBER_SERIES_RE.match(text[end : min(len(text), end + 60)])
    if series and _UNIT_OR_COMPOUND_SUFFIX_RE.match(text[end + series.end():end + series.end() + 25]):
        return True

    # 3. Citation / Reference Prefix check (e.g., "Figure 1", "Table 3", "Box 2.4", "p. 9")
    prefix = text[max(0, start - 35) : start]
    if _CITATION_LABEL_PREFIX.search(prefix):
        return True

    # 4. Dates / Times check (e.g., 4-digit years like 1998, 2024, or times like "5 p.m.", "9:00 a.m.")
    matched_text = text[start:end]
    if len(matched_text) == 4 and matched_text.isdigit() and 1800 <= int(matched_text) <= 2099:
        return True
    if re.search(r'\b(?:a\.m\.|p\.m\.|am|pm)\b', suffix, re.IGNORECASE):
        return True

    # 5. Statistical context check (e.g. p < .05, N = 9, ratio 3:1)
    surrounding = text[max(0, start - 15) : min(len(text), end + 15)]
    if _STATISTICAL_CONTEXT_RE.search(surrounding):
        return True

    # 6. Technical / Alphanumeric identifier check
    if start > 0 and text[start - 1].isalpha():
        return True
    if end < len(text) and text[end].isalpha():
        return True

    # 7. Hyphenated identifiers and suspended hyphens ("Bayley-4", "3- to 4 years")
    if (start > 0 and text[start - 1] == "-") or (end < len(text) and text[end] == "-"):
        return True

    # 8. List numbering at the start of a paragraph ("1.<tab>", "2) ", "3<tab>"). A plain
    # number that opens a sentence ("4 patients were …") is NOT list numbering.
    if _LIST_NUMBER_RE.match(text[:start]) and (
            re.match(r"(?:[.)](?:\s|$)|\t)", text[end:end + 2]) or not text[end:].strip()):
        return True

    # 8b. Run-in list markers "1) …", "(1) …": R117 checks these, never the number style
    if end < len(text) and text[end] == ")" and (start == 0 or not text[start - 1].isalnum()):
        return True

    # 9. After a comparison sign ("< 1", "> 65")
    if re.search(r"[<>≤≥]\s*$", text[max(0, start - 3):start]):
        return True

    return False
_LIST_NUMBER_RE = re.compile(r"^\s*(?:<[^>]+>\s*)*$")
def detect_digit_spell(seg: Segment) -> Iterable[Finding]:
    # Tables hold data: numerals stay numerals there (CE rule 13 applies to running text).
    if seg.source == "table":
        return
    # First, collect all range matches so we can exclude individual numbers within ranges
    range_matches = set()
    for pat, _ in RANGE_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            range_matches.add((m.start(), m.end()))
    # Track which (position, rule_id) pairs we've already yielded to avoid duplicates
    seen = set()
    for pat, rule_id in DIGIT_SPELL_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            # Skip if this number is part of a range (e.g., the "0" or "5" in "0-5")
            is_in_range = False
            for range_start, range_end in range_matches:
                if range_start <= m.start() < range_end:
                    is_in_range = True
                    break
            if is_in_range:
                continue

            # Apply comprehensive publishing exception filter
            if is_number_exception(seg.text, m.start(), m.end(), rule_id):
                continue

            pos_key = (m.start(), m.end())
            if pos_key in seen:
                continue
            seen.add(pos_key)
            yield _f(seg, m, "te_point", rule_id, "Single-digit number style", "digit_spell_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 14: trademark / registered / copyright symbols
# ---------------------------------------------------------------------------
TRADEMARK_PATTERNS = [
    (re.compile(r"\u2122"), "sym_trademark_char"),
    (re.compile(r"\(TM\)", re.IGNORECASE), "sym_trademark_text"),
    (re.compile(r"\u00ae"), "sym_registered_char"),
    (re.compile(r"\(R\)", re.IGNORECASE), "sym_registered_text"),
    (re.compile(r"\u00a9"), "sym_copyright_char"),
    # "(c)" is usually a list marker: only a copyright sign when a year follows
    (re.compile(r"\(C\)(?=\s*(?:19|20)\d{2}\b)", re.IGNORECASE), "sym_copyright_text"),
]
def detect_trademark(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in TRADEMARK_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Trademark/Register/Copyright symbol", "trademark_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 15: quotation mark style
# ---------------------------------------------------------------------------
QUOTE_PATTERNS = [
    (re.compile(r"\u201c[^\u201d]+\u201d"), "quote_double_curly"),
    (re.compile(r"\u2018[^\u2019]+\u2019"), "quote_single_curly"),
    (re.compile(r'"[^"]+"'), "quote_double_straight"),
    (re.compile(r"'[^']{2,}'"), "quote_single_straight"),
]
def detect_quote_style(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in QUOTE_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Quotation mark style", "quote_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 16: fold usage (Xfold, X-fold, X fold)
# ---------------------------------------------------------------------------
_NUMERAL = r"\d+"
_SPELLED = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|hundred)"
FOLD_PATTERNS = [
    (re.compile(rf"\b{_NUMERAL}-fold\b", re.IGNORECASE), "fold_numeral_hyphen"),
    (re.compile(rf"\b{_NUMERAL}\s+fold\b", re.IGNORECASE), "fold_numeral_open"),
    (re.compile(rf"\b{_NUMERAL}fold\b", re.IGNORECASE), "fold_numeral_closed"),
    (re.compile(rf"\b{_SPELLED}-fold\b", re.IGNORECASE), "fold_word_hyphen"),
    (re.compile(rf"\b{_SPELLED}\s+fold\b", re.IGNORECASE), "fold_word_open"),
    (re.compile(rf"\b{_SPELLED}fold\b", re.IGNORECASE), "fold_word_closed"),
]
def detect_fold_style(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in FOLD_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "fold usage", "fold_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 17: times (numeral/word "X times")
# ---------------------------------------------------------------------------
_SPELLED_NUM = r"(?:once|twice|one|two|three|four|five|six|seven|eight|nine|ten)"
TIMES_WORD_PATTERNS = [
    (re.compile(r"\b\d+-times\b", re.IGNORECASE), "times_numeral_hyphen"),
    (re.compile(r"\b\d+\s+times\b", re.IGNORECASE), "times_numeral"),
    (re.compile(rf"\b{_SPELLED_NUM}\s+times\b", re.IGNORECASE), "times_word"),
    (re.compile(r"\btwice\b", re.IGNORECASE), "times_twice"),
]
def detect_times_style(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in TIMES_WORD_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Times (numeral/word)", "times_word_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 18: date formats — UK and US long-form + numeric
# ---------------------------------------------------------------------------
_MON_ABBR = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*"
_MON_FULL = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DATE_PATTERNS = [
    # UK long form: 1 January 2020 / 1 Jan 2020
    (re.compile(rf"\b\d{{1,2}}\s+{_MON_ABBR}\s+\d{{4}}\b"), "date_uk_long"),
    # US long form: January 1, 2020
    (re.compile(rf"\b{_MON_FULL}\s+\d{{1,2}},\s+\d{{4}}\b"), "date_us_long"),
    # US abbreviated: Oct 10, 2026 / Oct. 10, 2026
    (re.compile(r"\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},\s+\d{4}\b"), "date_us_abbr"),
    # ISO: 2026-10-10
    (re.compile(r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b"), "date_iso"),
    # Numeric slash D/M/YY or M/D/YY or D/M/YYYY
    (re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"), "date_numeric_slash"),
    # Numeric dot D.M.YY
    (re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b"), "date_numeric_dot"),
    # Numeric dash D-M-YY
    (re.compile(r"\b\d{1,2}-\d{1,2}-\d{2,4}\b"), "date_numeric_dash"),
]
def detect_date_format(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in DATE_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Date format", "date_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 19: inline list marker style
# ---------------------------------------------------------------------------
LIST_MARKER_PATTERNS = [
    (re.compile(r"(?<![^\s:;,])\([A-HJ-Z]\)(?=\s|\w)"), "list_paren_alpha_uc"),
    (re.compile(r"(?<![^\s:;,])\([a-hj-z]\)(?=\s|\w)"), "list_paren_alpha_lc"),
    (re.compile(r"(?<![^\s:;,])\([IVX]{1,4}\)(?=\s|\w)"), "list_paren_roman_uc"),
    (re.compile(r"(?<![^\s:;,])\([ivx]{1,4}\)(?=\s|\w)"), "list_paren_roman_lc"),
    (re.compile(r"(?<![^\s:;,])\([1-9]\d?\)(?=\s|\w)"), "list_paren_num"),
    # Closing-parenthesis markers also after a dash, slash or quote ("play—a) solitary").
    # A year or locator in parentheses ("(2016, p. 12)") is masked by the extractor.
    (re.compile(r"(?<![\w.)(])[A-Z]\)(?=\s|\w)"), "list_alpha_close_uc"),
    (re.compile(r"(?<![\w.)(])[a-z]\)(?=\s|\w)"), "list_alpha_close_lc"),
    (re.compile(r"(?<![^\s:;,])[IVX]{1,4}\)(?=\s|\w)"), "list_roman_close_uc"),
    (re.compile(r"(?<![^\s:;,])[ivx]{1,4}\)(?=\s|\w)"), "list_roman_close_lc"),
    (re.compile(r"(?<![\w.)(/\-–])[1-9]\d?\)(?=\s+[A-Za-z])"), "list_num_close"),
]
# A year, page or locator inside the parentheses that end at a marker: "(2016, 2)" is a citation
_CITATION_PARENS_RE = re.compile(r"\((?:[^()]*\b(?:1[89]|20)\d{2}\b[^()]*|\s*pp?\.\s*\d+[^()]*)$")
_SPACED_OPEN_PAREN_RE = re.compile(r"\(\s+$")
def detect_list_marker(seg: Segment) -> Iterable[Finding]:
    if seg.region in ("references", "front") or seg.source == "references":
        return
    seen: set[int] = set()
    for pat, rule_id in LIST_MARKER_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            before = seg.text[:m.start()]
            if _CITATION_PARENS_RE.search(before[-80:]):
                continue  # "Jones (2009, 2)": a locator, not a list marker
            start = m.start()
            # "( a)" with a space after the opening parenthesis: replace the whole marker,
            # so the fix gives "(a)" and never "( (a)".
            sp = _SPACED_OPEN_PAREN_RE.search(before)
            if sp and not m.group(0).startswith("("):
                start = sp.start()
            if start in seen:
                continue
            seen.add(start)
            yield build_finding(seg, start, m.end(), rule_id, "Inline list marker style", "list_marker_style",
                                m=m, category="te_point")
# ---------------------------------------------------------------------------
# Rule 20: positional cross-references
# ---------------------------------------------------------------------------
CROSS_REF_PATTERNS = [
    (re.compile(r"\bsee\s+above\b", re.IGNORECASE), "pos_see_above"),
    (re.compile(r"\bsee\s+below\b", re.IGNORECASE), "pos_see_below"),
    (re.compile(r"\bdiscussed\s+above\b", re.IGNORECASE), "pos_discussed_above"),
    (re.compile(r"\bdiscussed\s+below\b", re.IGNORECASE), "pos_discussed_below"),
    (re.compile(r"\binfra\b", re.IGNORECASE), "pos_infra"),
    (re.compile(r"\bsupra\b", re.IGNORECASE), "pos_supra"),
]
def detect_cross_ref(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in CROSS_REF_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Positional reference style", "cross_ref_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 21: ordinal number style
# ---------------------------------------------------------------------------
ORDINAL_PATTERNS = [
    (re.compile(r"\b\d+st\b"), "ordinal_st"),
    (re.compile(r"\b\d+nd\b"), "ordinal_nd"),
    (re.compile(r"\b\d+rd\b"), "ordinal_rd"),
    (re.compile(r"\b\d+th\b"), "ordinal_th"),
    (re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
                r"eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|"
                r"eighteenth|nineteenth|twentieth|twenty-first|twenty-second|"
                r"thirtieth|fortieth|fiftieth|sixtieth|seventieth|eightieth|ninetieth|"
                r"hundredth|thousandth)\b", re.IGNORECASE), "ordinal_spelled"),
]
def detect_ordinal(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in ORDINAL_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Ordinal number style", "ordinal_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 22: fraction style
# ---------------------------------------------------------------------------
FRACTION_PATTERNS = [
    # Unicode fraction symbols: ¼ ½ ¾ ⅓ ⅔
    (re.compile(r"[\u00bc\u00bd\u00be\u2153\u2154]"), "fraction_symbol"),
    # Numeric slash fraction
    (re.compile(r"\b\d+/\d+\b"), "fraction_slash"),
    # Spelled fractions
    (re.compile(r"\b(?:one|two|three)[- ](?:half|third|quarter|fourth|fifth|sixth|"
                r"seventh|eighth|ninth|tenth)s?\b", re.IGNORECASE), "fraction_spelled"),
]
def detect_fraction(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in FRACTION_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Fraction style", "fraction_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 23: temperature / degree style
# ---------------------------------------------------------------------------
TEMP_PATTERNS = [
    # °C and °F (most specific first)
    (re.compile(r"(?:\b\d+(?:\.\d+)?\s?)?\u00b0\s?C\b"), "degree_celsius"),
    (re.compile(r"(?:\b\d+(?:\.\d+)?\s?)?\u00b0\s?F\b"), "degree_fahrenheit"),
    # degree spelled out with C/F
    (re.compile(r"\bdeg(?:rees?)?\s+C\b", re.IGNORECASE), "degree_deg_c"),
    (re.compile(r"\bdeg(?:rees?)?\s+F\b", re.IGNORECASE), "degree_deg_f"),
    # Spelled scales and degrees only with a number ("37 degrees Celsius", "45 degrees");
    # "the Celsius scale" or "the degree of" are not measurements.
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:deg(?:rees?)?\.?\s+)?Celsius\b", re.IGNORECASE), "degree_celsius_spelled"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:deg(?:rees?)?\.?\s+)?Fahrenheit\b", re.IGNORECASE), "degree_fahrenheit_spelled"),
    # bare degree symbol (not followed by C/F)
    (re.compile(r"\u00b0(?![CF])"), "degree_symbol_alone"),
    # degrees spelled without unit, after a number
    (re.compile(r"\b\d+(?:\.\d+)?\s*deg(?:rees?)\b(?!\s+[CF])", re.IGNORECASE), "degree_spelled"),
]
def detect_temp(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in TEMP_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Temperature/degree style", "temp_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 24: comparison operators
# ---------------------------------------------------------------------------
COMPARISON_PATTERNS = [
    (re.compile(r"\u2265|>="), "cmp_gte_sym"),
    (re.compile(r"\u2264|<="), "cmp_lte_sym"),
    # Comparison WORDS only with a number after them ("more than 5", "approximately 10 mg");
    # "more than their peers" / "in the degree of" are plain English and never flagged.
    (re.compile(r"\bgreater\s+than\s+or\s+equal(?:\s+to)?(?=\s+[\d.])", re.IGNORECASE), "cmp_gte_words"),
    (re.compile(r"\bless\s+than\s+or\s+equal(?:\s+to)?(?=\s+[\d.])", re.IGNORECASE), "cmp_lte_words"),
    (re.compile(r"\bgreater\s+than(?=\s+[\d.])", re.IGNORECASE), "cmp_gt_words"),
    (re.compile(r"\bless\s+than(?=\s+[\d.])", re.IGNORECASE), "cmp_lt_words"),
    (re.compile(r"\bmore\s+than(?=\s+[\d.])", re.IGNORECASE), "cmp_more_words"),
    (re.compile(r"\bapproximately(?=\s+[\d.])", re.IGNORECASE), "cmp_approx_words"),
    (re.compile(r"(?<![=<>!])>(?!=)"), "cmp_gt_sym"),
    (re.compile(r"(?<![=<>!])<(?!=)"), "cmp_lt_sym"),
    (re.compile(r"~"), "cmp_tilde"),
]
def detect_comparison(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in COMPARISON_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Comparison operator style", "comparison_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 25: virgule/per usage
# ---------------------------------------------------------------------------
VIRGULE_PATTERNS = [
    (re.compile(r"\bper\b"), "per_word"),
    (re.compile(r"(?<!\w)/(?!\w)"), "virgule_slash"),
]
def detect_virgule(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in VIRGULE_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Virgule/per usage", "virgule_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 26: gas abbreviations
# ---------------------------------------------------------------------------
GAS_PATTERNS = [
    (re.compile(r"\bPaCO2\b"), "gas_paco2_inline"),
    (re.compile(r"\bPaCO\u2082\b"), "gas_paco2_sub"),
    (re.compile(r"\bPCO2\b"), "gas_pco2_inline"),
    (re.compile(r"\bPCO\u2082\b"), "gas_pco2_sub"),
    (re.compile(r"\bPaO2\b"), "gas_pao2_inline"),
    (re.compile(r"\bPaO\u2082\b"), "gas_pao2_sub"),
    (re.compile(r"\bFIO2\b|\bFiO2\b"), "gas_fio2_inline"),
    (re.compile(r"\bFIO\u2082\b|\bFiO\u2082\b"), "gas_fio2_sub"),
    (re.compile(r"\bSaO2\b"), "gas_sao2_inline"),
    (re.compile(r"\bSaO\u2082\b"), "gas_sao2_sub"),
    (re.compile(r"\bSpO2\b"), "gas_spo2_inline"),
    (re.compile(r"\bSpO\u2082\b"), "gas_spo2_sub"),
]
def detect_gas_abbrev(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in GAS_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Gas abbreviations", "gas_abbrev_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 27: SI / common units (spelled vs abbreviated)
# ---------------------------------------------------------------------------
SI_PATTERNS = [
    (re.compile(r"\bmg\b"), "unit_mg_abbr"),
    (re.compile(r"\bmilligrams?\b", re.IGNORECASE), "unit_mg_spelled"),
    (re.compile(r"\bkg\b"), "unit_kg_abbr"),
    (re.compile(r"\bkilograms?\b", re.IGNORECASE), "unit_kg_spelled"),
    (re.compile(r"\bmL\b|\bml\b"), "unit_ml_abbr"),
    (re.compile(r"\bmillilit(?:er|re)s?\b", re.IGNORECASE), "unit_ml_spelled"),
    (re.compile(r"\b\u03bcg\b|\bmcg\b"), "unit_mcg_abbr"),
    (re.compile(r"\bmicrograms?\b", re.IGNORECASE), "unit_mcg_spelled"),
    (re.compile(r"\bmm\b"), "unit_mm_abbr"),
    (re.compile(r"\bmillimet(?:er|re)s?\b", re.IGNORECASE), "unit_mm_spelled"),
    (re.compile(r"\bcm\b"), "unit_cm_abbr"),
    (re.compile(r"\bcentimet(?:er|re)s?\b", re.IGNORECASE), "unit_cm_spelled"),
    (re.compile(r"\bkm\b"), "unit_km_abbr"),
    (re.compile(r"\bkilomet(?:er|re)s?\b", re.IGNORECASE), "unit_km_spelled"),
    (re.compile(r"\bh\b(?=\s)"), "unit_hour_h"),
    (re.compile(r"\bhr\b"), "unit_hour_hr"),
    (re.compile(r"\bhours?\b", re.IGNORECASE), "unit_hour_spelled"),
    (re.compile(r"\bmin\b"), "unit_min_abbr"),
    (re.compile(r"\bminutes?\b", re.IGNORECASE), "unit_min_spelled"),
    (re.compile(r"(?<!['’\u2019`´])\bs\b(?=\s)"), "unit_sec_s"),
    (re.compile(r"\bsec\b"), "unit_sec_abbr"),
    (re.compile(r"\bseconds?\b", re.IGNORECASE), "unit_sec_spelled"),
]
def detect_si_unit(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in SI_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "SI/unit style", "si_unit_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 28: numerical citations within square brackets in caption segments
# ---------------------------------------------------------------------------
CITATION_PATTERNS = [
    (re.compile(r"(?P<citation>\[\d+(?:[\u2013\-]\d+)?(?:,\s*\d+(?:[\u2013\-]\d+)?)*\])"), "citation_bracket_numeric"),
    # Add more patterns here for other citation styles if needed (e.g., author-year)
]
def detect_citations(seg: Segment) -> Iterable[Finding]:
    # Only run citation detection within segments identified as captions
    if seg.exclude_reason == "caption":
        for pat, rule_id in CITATION_PATTERNS:
            for m in pat.finditer(seg.text):
                yield _f(seg, m, "te_point", rule_id, "Citation style", "citation_style", pat=pat)
# ---------------------------------------------------------------------------
# Main dispatch
# ---------------------------------------------------------------------------
TE_DETECTORS: list = [
    detect_percent,
    detect_ellipsis,
    detect_ampm,
    detect_era,
    detect_number_ranges,
    detect_leading_zero,
    detect_times,
    detect_versus,
    detect_latin_abbr,
    detect_century,
    detect_thousands,
    detect_references,
    detect_digit_spell,
    detect_trademark,
    detect_quote_style,
    detect_fold_style,
    detect_times_style,
    detect_date_format,
    detect_list_marker,
    detect_cross_ref,
    detect_ordinal,
    detect_fraction,
    detect_temp,
    detect_comparison,
    detect_virgule,
    detect_gas_abbrev,
    detect_si_unit,
    detect_citations,
]
def run_te_rules(seg: Segment) -> list[Finding]:
    # Skip TE rules for front matter and references sections
    if seg.region in ("front", "references"):
        return []
    out: list[Finding] = []
    for fn in TE_DETECTORS:
        out.extend(fn(seg))
    return out
# ---------------------------------------------------------------------------
# Rule 29: Caps/Lowercase after colon
# ---------------------------------------------------------------------------
COLON_PATTERNS = [
    (re.compile(r":\s+[A-Z]"), "caps_after_colon"),
    (re.compile(r":\s+[a-z]"), "lowercase_after_colon"),
]
def detect_colon_case(seg):
    for pat, rule_id in COLON_PATTERNS:
        label = "Caps after colon (:)" if "caps" in rule_id else "Lowercase after colon (:)"
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, label, "colon_case_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 30: Spaced hyphens
# ---------------------------------------------------------------------------
SPACED_HYPHEN_PATTERNS = [
    (re.compile(r"\s+-\s+"), "spaced_hyphens"),
]
def detect_spaced_hyphens(seg):
    for pat, rule_id in SPACED_HYPHEN_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Spaced hyphens", "spaced_hyphen_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 31: Currency
# ---------------------------------------------------------------------------
CURRENCY_PATTERNS = [
    (re.compile(r"[$£€¥]"), "currency_symbols"),
    (re.compile(r"\b(?:dollars?|pounds?|euros?|yen)\b", re.IGNORECASE), "currency_spelled"),
]
def detect_currency(seg):
    for pat, rule_id in CURRENCY_PATTERNS:
        label = "Currency symbols" if "symbols" in rule_id else "Currency spelled out"
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, label, "currency_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 32: (-al) endings - Medical/Scientific terms only
# ---------------------------------------------------------------------------
_AL_STEMS = [
    "biolog", "chronolog", "cytolog", "dermatolog",
    "ecolog", "embryolog", "epidemiolog", "etiolog",
    "gynecolog", "hematolog", "histolog", "immunolog",
    "morpholog", "oncolog", "ophthalmolog", "patholog",
    "pharmacolog", "radiolog", "rheumatolog", "sociolog",
    "symptomatolog", "toxicolog", "traumatolog", "urolog",
    "anatom", "physiolog", "neurolog"
]
AL_ENDING_WORDS = {s + "ic" for s in _AL_STEMS} | {s + "ical" for s in _AL_STEMS}
AL_ENDING_PATTERNS = [
    (re.compile(r"\b(" + "|".join(AL_ENDING_WORDS) + r")\b", re.IGNORECASE), "al_endings"),
]
def detect_al_endings(seg):
    for pat, rule_id in AL_ENDING_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "(-al) endings", "al_ending_style")
# ---------------------------------------------------------------------------
# Rule 33: Chart / Diagram / Image / Illustration reference detection
# ---------------------------------------------------------------------------
_CHART_PATTERNS = _ref_patterns("Chart", "Charts", "Chart", "Charts")
_LOWERCASE_MEDIA_PATTERNS = [
    (re.compile(r"\bdiagram\s+\d+\b"),   "ref_diagram_lc"),
    (re.compile(r"\bdiagrams\s+\d+\b"),  "ref_diagrams_lc"),
    (re.compile(r"\bimage\s+\d+\b"),     "ref_image_lc"),
    (re.compile(r"\bimages\s+\d+\b"),    "ref_images_lc"),
    (re.compile(r"\billustration\s+\d+\b"),  "ref_illustration_lc"),
    (re.compile(r"\billustrations\s+\d+\b"), "ref_illustrations_lc"),
]
def detect_chart_refs(seg: Segment) -> Iterable[Finding]:
    for group, label in [(_CHART_PATTERNS, "Chart reference style")]:
        for pat, rule_id, _lbl in group:
            for m in iter_unmasked_matches(pat, seg.text, seg.mask):
                yield _f(seg, m, "te_point", rule_id, label, "reference_style", pat=pat)
def detect_chart_caption_labels(seg: Segment) -> Iterable[Finding]:
    if seg.exclude_reason != "caption":
        return
    for group, label in [(_CHART_PATTERNS, "Chart reference style")]:
        for pat, rule_id, _lbl in group:
            m = pat.match(seg.text.lstrip())
            if m:
                offset = len(seg.text) - len(seg.text.lstrip())
                m_orig = pat.search(seg.text, pos=offset)
                if m_orig and m_orig.start() == offset:
                    cap_rule_id = rule_id.replace("ref_", "cap_")
                    yield _f(seg, m_orig, "te_point", cap_rule_id, label, "reference_style", pat=pat)
                break
def detect_lowercase_media_refs(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in _LOWERCASE_MEDIA_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            label = rule_id.split("_")[1].capitalize() + " reference (lowercase)"
            yield _f(seg, m, "te_point", rule_id, label, "reference_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 34: Section reference detection (full pattern set via _ref_patterns)
# ---------------------------------------------------------------------------
_SECTION_PATTERNS = _ref_patterns("Section", "Sections", "Section", "Sections")
def detect_section_refs(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id, _lbl in _SECTION_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Section reference style", "reference_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 35: Currency expansion (full symbol + spelled-out list)
# ---------------------------------------------------------------------------
CURRENCY_PATTERNS = [
    (re.compile(
        r'[$£€¥₹₽₩₦₴₫฿₪₨₱₭₮₸₺₾₿¢]'
        r'|(?<!\w)(?:A\$|NZ\$|HK\$|CAD?\$|SGD?\$|Mex\$|R\$|RD\$|Col\$|Ch\$|Bd?\$|NT\$)'
        r'|(?<!\w)(?:CHF|kr|Rs|SR|ft|ZK|MK|JD|LBP)(?!\w)'
    ), "currency_symbols"),
    (re.compile(
        r'\b(?:dollar|euro|pound|yuan|rupee|ruble|rubric|won|peso|boliviano|franc|'
        r'dinar|rial|riyal|sheqel|kwacha|naira|zloty|rand|krona|krone|baht|lira|'
        r'shilling|hryvnia|sterling|dong|forint|koruna|birr|cedi|soles?|'
        r'renminbi|rouble)s?\b', re.IGNORECASE
    ), "currency_spelled"),
]
def detect_currency(seg: Segment) -> Iterable[Finding]:  # type: ignore[no-redef]
    for pat, rule_id in CURRENCY_PATTERNS:
        label = "Currency symbols" if rule_id == "currency_symbols" else "Currency spelled out"
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, label, "currency_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 36: Abbreviations (2+ consecutive uppercase letters)
# ---------------------------------------------------------------------------
_ABBREV_PAT = re.compile(r'\b[A-Z]{2,}\b')
_HEADING_TAG_PREFIX_RE = re.compile(r'^\s*</?(?:H[1-6]|Title|ChapterTitle|PartTitle|CN|CT)\b', re.IGNORECASE)

_COMMON_UPPER_STOP_WORDS = {
    'A', 'AN', 'THE', 'AND', 'OR', 'BUT', 'NOR', 'FOR', 'YET', 'SO',
    'IN', 'ON', 'AT', 'TO', 'BY', 'WITH', 'FROM', 'OF', 'AS', 'INTO',
    'LIKE', 'THROUGH', 'AFTER', 'OVER', 'BETWEEN', 'OUT', 'AGAINST',
    'DURING', 'WITHOUT', 'BEFORE', 'UNDER', 'AROUND', 'AMONG',
    'IS', 'AM', 'ARE', 'WAS', 'WERE', 'BE', 'BEEN', 'BEING',
    'HAVE', 'HAS', 'HAD', 'DO', 'DOES', 'DID', 'WILL', 'WOULD',
    'SHALL', 'SHOULD', 'CAN', 'COULD', 'MAY', 'MIGHT', 'MUST',
    'NOT', 'NO', 'WHY', 'WHAT', 'HOW', 'WHEN', 'WHERE', 'WHO', 'WHICH',
    'THAT', 'THIS', 'THESE', 'THOSE', 'IT', 'ITS', 'HE', 'SHE', 'THEY',
    'WE', 'YOU', 'I', 'ME', 'HIM', 'HER', 'US', 'THEM',
}

_ADDITIONAL_KNOWN_ACRONYMS = {
    'DNA', 'RNA', 'COVID', 'COVID-19', 'AIDS', 'USEPA', 'TBD', 'N/A', 'FAQ', 'IQ',
    'STEM', 'EPA', 'EBP', 'EHR', 'EMR', 'QI', 'DNP', 'AACN', 'CDC', 'IRB', 'HRSA',
    'SUNY', 'AMEE', 'BMJ', 'MMWR', 'CFIR', 'CIPP', 'PDSA', 'PRISM', 'ROI', 'NNE', 'AIM', 'WHO'
}

def is_heading_segment(seg: Segment) -> bool:
    style_lower = (seg.style or "").lower().replace(" ", "").replace("_", "").replace("-", "")
    if any(k in style_lower for k in ("head", "title", "chaptertitle", "chapternumber", "parttitle")):
        return True
    if _HEADING_TAG_PREFIX_RE.match(seg.text):
        return True
    return False

def _is_all_caps_segment(text: str) -> bool:
    stripped = re.sub(r'</?[A-Za-z][\w.-]*>', '', text).strip()
    letters = [c for c in stripped if c.isalpha()]
    return len(letters) >= 4 and sum(1 for c in letters if c.isupper()) / len(letters) >= 0.75

def detect_abbreviations(seg: Segment) -> Iterable[Finding]:
    is_head = is_heading_segment(seg)
    if is_head:
        rule_id, label = "abbrev_heading", "Abbreviations in heading"
    elif seg.source == "table":
        rule_id, label = "abbrev_table", "Abbreviations in CT/TC"
    elif seg.exclude_reason == "caption":
        rule_id, label = "abbrev_caption", "Abbreviations in FC/TC"
    else:
        rule_id, label = "abbrev_body", "Abbreviations"

    is_all_caps = _is_all_caps_segment(seg.text)

    try:
        from app.processing.language_editing.abbreviations import _abbr_entries_by_abbr
        dict_abbrs = _abbr_entries_by_abbr()
    except Exception:
        dict_abbrs = {}

    for m in iter_unmasked_matches(_ABBREV_PAT, seg.text, seg.mask):
        word = m.group(0)

        if is_head or is_all_caps:
            if word in _COMMON_UPPER_STOP_WORDS and word not in dict_abbrs:
                continue
            if word not in dict_abbrs and word not in _ADDITIONAL_KNOWN_ACRONYMS:
                start, end = m.start(), m.end()
                is_parenthetical = (
                    (start > 0 and seg.text[start-1] in '([') and
                    (end < len(seg.text) and seg.text[end] in ')]')
                )
                if not is_parenthetical:
                    continue
        else:
            if word in _COMMON_UPPER_STOP_WORDS and word not in dict_abbrs:
                continue

        yield _f(seg, m, "te_point", rule_id, label, "abbreviation_style", pat=_ABBREV_PAT)
# ---------------------------------------------------------------------------
# Rule 37: Latin terms (editorial flag — italics check is manual)
# ---------------------------------------------------------------------------
_LATIN_TERMS = [
    "a priori", "a posteriori", "ad hoc", "ad lib", "alma mater",
    "bona fide", "carpe diem", "caveat", "de facto", "ex officio",
    "ex post", "ibid", "in situ", "in vitro", "in vivo",
    "inter alia", "ipso facto", "magnum opus", "per capita",
    "per diem", "per se", "postmortem", "prima facie", "status quo",
    "sui generis", "vice versa", "viz", r"vis-à-vis",
    "post hoc", "infra", "supra", "veto",
]
_LATIN_TERM_PATTERNS = [
    (re.compile(rf'\b{re.escape(t)}\b', re.IGNORECASE), "latin_term")
    for t in _LATIN_TERMS
]
def detect_latin_terms(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in _LATIN_TERM_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Latin terms (check italics)", "latin_term_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 38: Paras ending without full stop
# ---------------------------------------------------------------------------
_HEADING_TAG_RE = re.compile(r'^</?[A-Za-z][A-Za-z0-9._-]*>', re.IGNORECASE)
_PARA_SKIP_STYLE_KEYWORDS = (
    "table", "cell", "tbl",
    "kt", "keyterm", "key-term", "term",
    "head", "title", "subhead", "h1", "h2", "h3", "h4", "h5", "h6",
    "chapter", "ch_", "pout", "outline",
    "list", "bullet", "ul", "ol", "nl", "bl", "obj", "item",
    "legend", "caption", "credit", "source", "author", "affil",
    "ref", "bib", "index", "toc", "box", "bx", "sidebar", "pmi", "fmi",
)
_VALID_PARA_END_RE = re.compile(r"""[\.\!\?\u2026:;—–\-]['"”’\)\]\}]*$""")
_URL_END_RE = re.compile(r'https?://\S+$|www\.\S+$|\b[a-z0-9.-]+\.(?:com|org|edu|gov|io|ly)/\S*$', re.IGNORECASE)
_HEADING_TEXT_PREFIX_RE = re.compile(
    r'^(?:Chapter|Section|Table|Figure|Box|Case|Part|Unit|Objective|\d+[\.:\)]|[A-Z][\.:\)])\b',
    re.IGNORECASE
)

def detect_para_ending(seg: Segment) -> Iterable[Finding]:
    # Skip non-body / auxiliary regions
    if seg.source in ("table", "footnote", "endnote") or seg.region in ("table", "header", "footer", "caption"):
        return
    if seg.exclude_reason in ("caption", "table", "heading", "footnote"):
        return

    style = (seg.style or "").lower()
    if any(k in style for k in _PARA_SKIP_STYLE_KEYWORDS):
        return

    text = seg.text.rstrip()
    if not text:
        return
    if _HEADING_TAG_RE.match(text):
        return
    if _HEADING_TEXT_PREFIX_RE.match(text):
        return
    if _URL_END_RE.search(text):
        return

    # Narrative paragraphs consist of multiple words; short fragments (< 8 words)
    # are headings, labels, list items, or terms rather than complete paragraphs.
    words = text.split()
    if len(words) < 8:
        return

    # Punctuation check: sentence endings (.!?…) or clause/intro terminators (:;—–-,)
    if _VALID_PARA_END_RE.search(text) or text.endswith(','):
        return

    # Check if ends with closing bracket/paren containing valid punctuation inside
    if re.search(r'[\.\!\?\u2026][\)\]\}]+$', text):
        return

    # Fake a match at the last character so we have position info
    m = re.search(r'.{1}$', text)
    if m:
        yield _f(seg, m, "te_point", "para_no_full_stop",
                 "Para ending without full stop", "para_ending_style")

# ---------------------------------------------------------------------------
# Rule 39: Genus species patterns
# ---------------------------------------------------------------------------
_COMMON_GENERA = [
    "Acinetobacter", "Actinomyces", "Adenovirus", "Aspergillus", "Bacillus",
    "Bacteroides", "Bifidobacterium", "Bordetella", "Borrelia", "Brucella",
    "Campylobacter", "Candida", "Chlamydia", "Chlamydophila", "Clostridium",
    "Corynebacterium", "Cryptococcus", "Cytomegalovirus", "Enterobacter",
    "Enterococcus", "Escherichia", "Fusobacterium", "Haemophilus",
    "Helicobacter", "Hepatitis", "Herpes", "Histoplasma", "Klebsiella",
    "Lactobacillus", "Legionella", "Leishmania", "Leptospira", "Listeria",
    "Mycobacterium", "Mycoplasma", "Neisseria", "Nocardia", "Papillomavirus",
    "Pasteurella", "Plasmodium", "Pneumocystis", "Proteus", "Pseudomonas",
    "Rickettsia", "Rotavirus", "Rubella", "Salmonella", "Schistosoma",
    "Shigella", "Staphylococcus", "Streptococcus", "Toxoplasma", "Treponema",
    "Trichomonas", "Trypanosoma", "Vibrio", "Yersinia"
]
_GENERA_PAT = "|".join(_COMMON_GENERA)
# Abbreviated binomials need a Latin-looking epithet, so "A patient" or "U. S. data" are not species.
_EPITHET = (r"(?:coli|aureus|pneumoniae|pyogenes|epidermidis|aeruginosa|difficile|tuberculosis|albicans|faecalis|"
            r"faecium|influenzae|meningitidis|gonorrhoeae|typhi|typhimurium|pylori|monocytogenes|jejuni|sapiens|"
            r"trachomatis|cholerae|fumigatus|neoformans|falciparum|vivax|gondii|pallidum|vaginalis|pertussis|"
            r"burgdorferi|botulinum|tetani|perfringens|diphtheriae|mutans|pneumophila|mirabilis|marcescens|baumannii|"
            r"cloacae|agalactiae|anthracis|cereus|subtilis|acidophilus|lactis|enterica|sonnei|flexneri|glabrata|"
            r"[a-z]{3,}(?:ensis|iae|ii|osa|ella|ans|icus|ica|idis|um|us|is|ae))")
_GENUS_SPECIES_PATTERNS = [
    (re.compile(rf'\b(?:{_GENERA_PAT})\s+[a-z]{{3,}}\b'), "genus_species_full"),   # Escherichia coli
    (re.compile(rf'\b[A-Z]\.\s+{_EPITHET}\b'),          "genus_species_abbr"),  # E. coli
    (re.compile(rf'\b[A-Z]\s+{_EPITHET}\b'),             "genus_species_nodot"), # E coli
]
def detect_genus_species(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in _GENUS_SPECIES_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Genus species (check italic)", "genus_species_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 40: Greek letters
# ---------------------------------------------------------------------------
_GREEK_PATTERNS = [
    (re.compile(r"[α-ω]"), "greek_lowercase"),
    (re.compile(r"[Α-Ω]"), "greek_uppercase"),
]
def detect_greek_letters(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in _GREEK_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            label = "Greek letters (lowercase)" if "lower" in rule_id else "Greek letters (uppercase)"
            yield _f(seg, m, "te_point", rule_id, label, "greek_letter_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 41: AUX verbs in headings and captions
# ---------------------------------------------------------------------------
_AUX_VERB_WORDS = ["be", "am", "is", "do", "are", "was", "has", "had", "did", "may", "can", "will"]
_AUX_VERB_PATTERNS = [
    (re.compile(rf'\b{w}\b', re.IGNORECASE), f"aux_verb_{w}")
    for w in _AUX_VERB_WORDS
]
def detect_aux_verbs(seg: Segment) -> Iterable[Finding]:
    style_lower = (seg.style or "").lower()
    is_heading = style_lower.startswith("heading") or "title" in style_lower
    is_caption = seg.source == "table" or seg.exclude_reason == "caption"
    if not (is_heading or is_caption):
        return
    for pat, rule_id in _AUX_VERB_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, f"AUX verb in heading/caption", "aux_verb_style", pat=pat)
# ---------------------------------------------------------------------------
# Rule 42: WK / publisher-specific flagged terms
# ---------------------------------------------------------------------------
_WK_TERM_PATTERNS = [
    (re.compile(r'\btranssexual\b', re.IGNORECASE),          "wk_transsexual"),
    (re.compile(r'\bConcepts\s+in\s+Action\b', re.IGNORECASE), "wk_concepts_action"),
    (re.compile(r'\bWatch\s*&\s*Learn\b', re.IGNORECASE),    "wk_watch_learn"),
    (re.compile(r'\bPractice\s*&\s*Learn\b', re.IGNORECASE), "wk_practice_learn"),
    (re.compile(r'\bInteractive\s+Tutorial\b', re.IGNORECASE), "wk_interactive_tutorial"),
    (re.compile(r'\bMongolian\s+spots?\b', re.IGNORECASE),   "wk_mongolian_spot"),
]
def detect_wk_terms(seg: Segment) -> Iterable[Finding]:
    for pat, rule_id in _WK_TERM_PATTERNS:
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "WK term (query/validate)", "wk_term_style", pat=pat)
# ---------------------------------------------------------------------------
# CE checklist rules (CE_rules_tool_input.xlsx) not covered by the detectors above.
# Each comment names the checklist rule number. Units (R1, R2, R3, R9, R10, R28)
# are handled by manuscript_core.rules.units.detect_units.
# ---------------------------------------------------------------------------
_GREEK_SPELLED_PAT = re.compile(
    r"(?<=-)(?:alpha|beta|gamma|delta|kappa)\b"
    r"|\b(?:alpha|beta|gamma|delta|kappa|epsilon|theta|lambda|sigma|omega)(?=-(?:\d|[a-z]{3,}))", re.IGNORECASE)
def detect_greek_spelled(seg: Segment) -> Iterable[Finding]:  # R8
    for m in iter_unmasked_matches(_GREEK_SPELLED_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "greek_spelled", "Greek letter spelled out", "greek_letter_style")

_NEGATIVE_PAT = re.compile(r"(?<![\w)\]–\-/.])-\d+(?:\.\d+)?")
def detect_negative_hyphen(seg: Segment) -> Iterable[Finding]:  # R15
    for m in iter_unmasked_matches(_NEGATIVE_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "negative_hyphen", "Hyphen used as minus sign", "negative_number_style")

_DEGREE_LOOKALIKE_PAT = re.compile(r"(?<=\d)\s?º|(?<=\d)o(?=\s?[CF]\b)")
def detect_degree_lookalike(seg: Segment) -> Iterable[Finding]:  # R30
    for m in iter_unmasked_matches(_DEGREE_LOOKALIKE_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "degree_lookalike", "Degree sign look-alike", "temp_style")

_TIMEZONE_PAT = re.compile(
    r"(?:(?<=\d)|(?<=\d\s)|(?<=[ap]\.m\.\s)|(?<=[AP]M\s))(?:UTC|GMT|EST|EDT|CST|CDT|MST|MDT|PST|PDT|IST|CET|CEST|BST|AEST|JST)\b"
    r"|\b(?:UTC|GMT)\s?[+−\-]\s?\d{1,2}(?::\d{2})?")
def detect_timezone(seg: Segment) -> Iterable[Finding]:  # R20
    for m in iter_unmasked_matches(_TIMEZONE_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "timezone_abbr", "Time zone", "timezone_style")

_EQUATION_REF_PAT = re.compile(r"\b(?:Eqs?\.|Eqn\.?|eqn\.?|equation)\s*\(?\d+(?:\.\d+)?\)?")
def detect_equation_refs(seg: Segment) -> Iterable[Finding]:  # R22
    for m in iter_unmasked_matches(_EQUATION_REF_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "equation_ref", "Equation reference style", "equation_style")

_CHEM_FORMULAS = ["H2O2", "H2SO4", "HNO3", "C6H12O6", "C2H5OH", "CaCO3", "CaCl2", "MgSO4", "NaHCO3",
                  "Na2CO3", "HCO3", "NH3", "NH4", "CH4", "SO2", "NO2", "N2O", "H2O", "CO2", "O3", "NACL"]
_CHEM_PAT = re.compile(r"\b(?:" + "|".join(_CHEM_FORMULAS) + r")\b")
def detect_chem_formulas(seg: Segment) -> Iterable[Finding]:  # R23
    for m in iter_unmasked_matches(_CHEM_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "chem_formula_plain", "Chemical formula without subscripts", "chem_formula_style")

_SCI_E_PAT = re.compile(r"\b\d+(?:\.\d+)?[eE][-+]?\d+\b")
_SCI_X_PAT = re.compile(r"\b\d+(?:\.\d+)?\s*[xX×]\s*10(?:\^[-+−]?\d+|[-−]\d+)")
def detect_sci_notation(seg: Segment) -> Iterable[Finding]:  # R24
    for pat, rule_id in ((_SCI_X_PAT, "sci_notation_x"), (_SCI_E_PAT, "sci_notation_e")):
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            yield _f(seg, m, "te_point", rule_id, "Scientific notation", "sci_notation_style")

_STAT_P_PAT = re.compile(r"\b[pP]\s*[<=>≤≥]\s*(?:0?\.\d+|1(?:\.0+)?)\b")
_STAT_SYM_PAT = re.compile(r"\b[nNtF]\s*=\s*\d+(?:\.\d+)?\b")
_STAT_WELL_FORMED = re.compile(r"^[A-Za-z] [<=>≤≥] \S+$")
def detect_stat_notation(seg: Segment) -> Iterable[Finding]:  # R25
    for pat, rule_id in ((_STAT_P_PAT, "stat_p_value"), (_STAT_SYM_PAT, "stat_symbol")):
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            if rule_id == "stat_symbol" and _STAT_WELL_FORMED.match(m.group(0)):
                continue  # n = 30: spacing is right; italics are checked by the editor
            # p-values are always reported: the selected option decides p/P and the leading zero
            yield _f(seg, m, "te_point", rule_id, "Statistical notation", "stat_style")

_PLUSMINUS_PAT = re.compile(r"\d+(?:\.\d+)?(?:±\s*|\s*±|\s{2,}±\s*)\d+(?:\.\d+)?")
_PLUSMINUS_TEXT_PAT = re.compile(r"(?<=\d)\s*(?:\+/-|\+-)\s*(?=\d)")
def detect_plusminus(seg: Segment) -> Iterable[Finding]:  # R29
    for m in iter_unmasked_matches(_PLUSMINUS_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "plusminus_spacing", "Spacing around ±", "tolerance_style")
    for m in iter_unmasked_matches(_PLUSMINUS_TEXT_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "plusminus_text", "+/- written for ±", "tolerance_style")

def _special_char_pattern() -> re.Pattern:
    from manuscript_core.rules.te_options import MOJIBAKE
    keys = sorted(MOJIBAKE, key=len, reverse=True)
    return re.compile("|".join(re.escape(k) for k in keys) + "|�")
_SPECIAL_CHAR_PAT = _special_char_pattern()
def detect_special_chars(seg: Segment) -> Iterable[Finding]:  # R45
    for m in iter_unmasked_matches(_SPECIAL_CHAR_PAT, seg.text, seg.mask):
        yield _f(seg, m, "te_point", "special_char_corrupt", "Corrupted or replacement character", "special_char_style")

_PLACEHOLDER_PAT = re.compile(
    r"\b(?:TBD|TBC|TK|XXX+)\b|\[(?:insert|add|ref(?:erence)? needed|citation needed|TBD)[^\]]*\]|\?{2,}",
    re.IGNORECASE)
def detect_placeholders(seg: Segment) -> Iterable[Finding]:  # R89
    for m in iter_unmasked_matches(_PLACEHOLDER_PAT, seg.text, seg.mask):
        if m.group(0).lower() in ("tk", "tbd", "tbc") and not m.group(0).isupper():
            continue
        yield _f(seg, m, "te_point", "placeholder_text", "Placeholder text", "placeholder_style")

def detect_units_ce(seg: Segment) -> Iterable[Finding]:  # R1, R2, R3, R9, R10, R28
    from manuscript_core.rules.units import detect_units
    return detect_units(seg)
# ---------------------------------------------------------------------------
# Wire all late-defined detectors into TE_DETECTORS
# ---------------------------------------------------------------------------
TE_DETECTORS.extend([
    detect_colon_case,
    detect_spaced_hyphens,
    detect_currency,
    detect_al_endings,
    detect_chart_refs,
    detect_chart_caption_labels,
    detect_lowercase_media_refs,
    detect_section_refs,
    detect_abbreviations,
    detect_latin_terms,
    detect_para_ending,
    detect_genus_species,
    detect_greek_letters,
    detect_aux_verbs,
    detect_wk_terms,
    detect_greek_spelled,
    detect_negative_hyphen,
    detect_degree_lookalike,
    detect_timezone,
    detect_equation_refs,
    detect_chem_formulas,
    detect_sci_notation,
    detect_stat_notation,
    detect_plusminus,
    detect_special_chars,
    detect_placeholders,
    detect_units_ce,
])

# House-style detectors: missing variant forms and checklist rules 92+ (house_style.py)
from manuscript_core.rules.house_style import HOUSE_STYLE_DETECTORS  # noqa: E402

TE_DETECTORS.extend(HOUSE_STYLE_DETECTORS)

# Quantity expressions (ranges, %, units, per): one combined finding per expression (quantity.py)
from manuscript_core.rules.quantity import detect_quantities  # noqa: E402

TE_DETECTORS.append(detect_quantities)
