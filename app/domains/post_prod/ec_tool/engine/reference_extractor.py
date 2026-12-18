# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Count bibliographic entries between an H1 References heading and the next H1.

Reference headings are matched from reconstructed paragraph text. Both
``<H1>References</H1>`` and the unclosed manuscript form ``<H1>REFERENCES``
are recognized. Entries are not assumed to be one paragraph each: numbering,
enumerator prefixes, author-year patterns, blank lines, and continuation
lines decide the boundaries.
"""

from __future__ import annotations

import re

from .models import ParagraphInfo, ReferenceEntry, ReferenceResult
from .helpers import AppConfig
from ._log import get_logger


LOGGER = get_logger("reference_extractor")

_STRATEGY = (
    "Counted bibliographic entries after the References heading until the next H1 heading. "
    "Numbered paragraphs and enumerator prefixes start a new entry. "
    "Unnumbered author-year paragraphs start a new entry. "
    "Blank lines separate entries. "
    "URLs and wrapped lines continue the current entry. "
    "Figure legends, tables, and other later sections are excluded when no closing H1 is present."
)

_ENUMERATOR_RE = re.compile(r"^\s*(?:\[\d{1,3}\]|\(\d{1,3}\)|\d{1,3}[.)])\s+\S")
_CITATION_RE = re.compile(
    r"^(?:[A-Z][A-Za-z'’\-]+(?:\s+[A-Z][A-Za-z'’\-]*){0,6},\s+|[A-Z][A-Za-z'’\-]+(?:\s+[A-Z]{1,4}\.)+\s+)"
)
_YEAR_RE = re.compile(r"(?:\((?:19|20)\d{2}[a-z]?\)|(?:19|20)\d{2})")
_CONTINUATION_PREFIXES = (
    "http://",
    "https://",
    "doi:",
    "doi.org",
    "www.",
    "available",
    "retrieved",
    "accessed",
    "pp.",
    "vol.",
)
_CAPTION_RE = re.compile(r"^(?:figure|fig\.?|table|tab\.?|photo|box)\s+\d", re.IGNORECASE)


def extract_references(paragraphs: list[ParagraphInfo], config: AppConfig) -> ReferenceResult:
    headings = [str(item) for item in config.get("statistics", "reference_headings", default=["References"])]
    tag = str(config.get("statistics", "stop_heading_level", default="H1") or "H1")
    count_all = bool(config.get("statistics", "count_all_reference_sections", default=True))
    sections = _find_sections(paragraphs, headings, tag)

    if not sections:
        warning = "References heading was not found. Reference count is N/A."
        LOGGER.warning(warning)
        return ReferenceResult(section_found=False, total_count=None, warnings=[warning], strategy=_STRATEGY)

    selected = sections if count_all else sections[:1]
    entries: list[ReferenceEntry] = []
    warnings: list[str] = []
    section_counts: list[int] = []
    first_start = None
    last_end = None

    for start, end, heading_index in selected:
        if first_start is None:
            first_start = start
        last_end = end
        section_entries, section_warnings, stopped_at = _entries_in_range(paragraphs, start, end, config)
        entries.extend(section_entries)
        warnings.extend(section_warnings)
        section_counts.append(len(section_entries))
        if stopped_at is not None:
            last_end = stopped_at

    if len(sections) > 1:
        rendered = ", ".join(str(count) for count in _counts_for_all(paragraphs, sections, config))
        if count_all:
            warnings.append(
                f"{len(sections)} References sections were found. All sections were counted and summed ({rendered})."
            )
        else:
            warnings.append(
                f"{len(sections)} References sections were found. Only the first section was counted."
            )

    result = ReferenceResult(
        section_found=True,
        start_paragraph_index=first_start,
        end_paragraph_index=last_end,
        total_count=len(entries),
        entries=entries,
        warnings=warnings,
        multiple_sections=len(sections) > 1,
        section_count=len(sections),
        strategy=_STRATEGY,
    )
    LOGGER.info("Reference count calculated: %s", result.total_count)
    return result


def _counts_for_all(paragraphs, sections, config) -> list[int]:
    counts = []
    for start, end, _heading in sections:
        found, _warnings, _stopped = _entries_in_range(paragraphs, start, end, config)
        counts.append(len(found))
    return counts


def _find_sections(paragraphs: list[ParagraphInfo], headings: list[str], tag: str) -> list[tuple[int, int, int]]:
    sections = []
    index = 0
    while index < len(paragraphs):
        if _is_references_heading(paragraphs[index].text, headings, tag):
            start = index + 1
            end = len(paragraphs) - 1
            cursor = start
            while cursor < len(paragraphs):
                if _is_heading(paragraphs[cursor].text, tag):
                    end = cursor - 1
                    break
                cursor += 1
            sections.append((start, end, index))
            index = cursor if cursor < len(paragraphs) else len(paragraphs)
            continue
        index += 1
    return sections


def _entries_in_range(
    paragraphs: list[ParagraphInfo],
    start: int,
    end: int,
    config: AppConfig,
) -> tuple[list[ReferenceEntry], list[str], int | None]:
    if start > end or start >= len(paragraphs):
        return [], ["References heading was found but no reference entries were identified."], None

    blank_separates = bool(config.get("statistics", "blank_line_separates_references", default=True))
    merge_continuations = bool(config.get("statistics", "merge_continuations", default=True))
    entry_styles = {str(item).casefold() for item in config.get("statistics", "reference_entry_styles", default=[])}
    continuation_styles = {
        str(item).casefold() for item in config.get("statistics", "reference_continuation_styles", default=[])
    }
    stop_markers = {
        str(item).casefold()
        for item in config.get("statistics", "reference_stop_markers", default=[])
    }

    entries: list[ReferenceEntry] = []
    warnings: list[str] = []
    current: ReferenceEntry | None = None
    separated = True
    unnumbered = 0
    skipped = 0
    stopped_at: int | None = None

    for paragraph in paragraphs:
        if paragraph.index < start or paragraph.index > end:
            continue
        text = (paragraph.text or "").strip()
        if not text:
            if blank_separates and current is not None:
                separated = True
            continue

        if _is_hard_stop(text, stop_markers) and (current is not None or entries):
            preview = text[:80]
            warnings.append(
                "Reference counting stopped at paragraph "
                f"{paragraph.index} ('{preview}') because later content is outside the bibliographic list "
                "and no further H1 heading was found."
            )
            stopped_at = (
                current.end_index
                if current is not None
                else entries[-1].end_index
                if entries
                else paragraph.index - 1
            )
            break

        kind = _classify(
            paragraph,
            text,
            current=current,
            separated=separated,
            merge_continuations=merge_continuations,
            entry_styles=entry_styles,
            continuation_styles=continuation_styles,
        )
        if kind == "skip":
            skipped += 1
            separated = True
            continue
        if kind == "continuation" and current is not None:
            current.end_index = paragraph.index
            current.text = f"{current.text} {text}".strip()
            separated = False
            continue

        if current is not None:
            entries.append(current)
        entry_kind = "numbered" if paragraph.numbered or _ENUMERATOR_RE.match(text) else "unnumbered"
        if entry_kind == "unnumbered":
            unnumbered += 1
        if paragraph.parent_container == "table":
            warnings.append(f"Ambiguous reference boundary at table paragraph {paragraph.index}.")
        current = ReferenceEntry(
            start_index=paragraph.index,
            end_index=paragraph.index,
            text=text,
            kind=entry_kind,
        )
        separated = False

    if current is not None:
        entries.append(current)
    numbered = sum(1 for entry in entries if entry.kind == "numbered")
    if unnumbered and numbered:
        warnings.append(f"{unnumbered} unnumbered reference entries were identified after numbered entries.")
    if skipped:
        warnings.append(
            f"Skipped {skipped} non-empty paragraphs in the reference section that were not reference entries."
        )
    if not entries:
        warnings.append("References heading was found but no reference entries were identified.")
    return entries, warnings, stopped_at


def _classify(
    paragraph: ParagraphInfo,
    text: str,
    *,
    current: ReferenceEntry | None,
    separated: bool,
    merge_continuations: bool,
    entry_styles: set[str],
    continuation_styles: set[str],
) -> str:
    style_keys = {(paragraph.style_id or "").casefold(), (paragraph.style_name or "").casefold()}
    if style_keys & continuation_styles:
        return "continuation" if current is not None else "new"
    if style_keys & entry_styles:
        return "new"
    if paragraph.numbered or _ENUMERATOR_RE.match(text):
        return "new"
    continuation = _looks_like_continuation(text)
    citation = _looks_like_citation(text)
    if continuation and current is not None:
        return "continuation"
    if current is None or separated:
        if citation or len(text) >= 40:
            return "new"
        return "skip"
    if citation:
        return "new"
    if merge_continuations:
        return "continuation"
    return "new"


def _looks_like_citation(text: str) -> bool:
    return bool(_CITATION_RE.match(text) and _YEAR_RE.search(text))


def _looks_like_continuation(text: str) -> bool:
    stripped = text.lstrip()
    if not stripped or _looks_like_citation(stripped) or _ENUMERATOR_RE.match(stripped):
        return False
    if stripped[0].islower():
        return True
    lowered = stripped.casefold()
    return lowered.startswith(_CONTINUATION_PREFIXES)


def _is_hard_stop(text: str, stop_markers: set[str]) -> bool:
    normalized = re.sub(r"\s+", " ", text).strip(" :.").casefold()
    if normalized in stop_markers:
        return True
    return bool(_CAPTION_RE.match(text))


def _is_references_heading(text: str, headings: list[str], tag: str) -> bool:
    normalized_targets = {_normalize_heading(item) for item in headings}
    return any(_normalize_heading(value) in normalized_targets for value in _heading_texts(text, tag))


def _is_heading(text: str, tag: str) -> bool:
    return bool(_heading_texts(text, tag))


def _heading_texts(text: str, tag: str) -> list[str]:
    closed_pattern = re.compile(
        f"<{re.escape(tag)}\\s*>(.*?)</{re.escape(tag)}\\s*>",
        re.IGNORECASE | re.DOTALL,
    )
    closed = [_normalize_heading(match.group(1)) for match in closed_pattern.finditer(text or "")]
    if closed:
        return closed
    opening_pattern = re.compile(f"^\\s*<{re.escape(tag)}\\s*>(.*)$", re.IGNORECASE | re.DOTALL)
    opening = opening_pattern.match((text or "").strip())
    if opening:
        return [_normalize_heading(opening.group(1))]
    return []


def _normalize_heading(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" \t:.-").casefold()
