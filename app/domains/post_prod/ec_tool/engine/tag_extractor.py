# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Extract chapter metadata tags and figure or photo tags from paragraph text.

Real manuscript files often use an opening tag without a closing tag, for
example ``<CN>Chapter 4``. The same functions also accept the closed form
``<CN>Chapter 4</CN>``. Tags split across Word runs are handled by the parser
before this module sees the text.
"""

from __future__ import annotations

import re

from .models import ParagraphInfo
from ._log import get_logger


LOGGER = get_logger("tag_extractor")
_TAG_RE = re.compile(r"<([^<>]*)>")


def extract_chapter_fields(
    paragraphs: list[ParagraphInfo],
    *,
    number_tag: str = "CN",
    title_tag: str = "CT",
    author_tag: str = "CAU",
) -> tuple[str | None, str | None, str | None, list[str]]:
    # (line 28: docstring, not recoverable)
    warnings: list[str] = []
    number, number_warnings = _first_field(paragraphs, number_tag, "Chapter number")
    title, title_warnings = _first_field(paragraphs, title_tag, "Chapter title")
    author, author_warnings = _first_field(paragraphs, author_tag, "Chapter author")
    warnings.extend(number_warnings)
    warnings.extend(title_warnings)
    warnings.extend(author_warnings)
    if number is None:
        warnings.append(f"Chapter number tag <{number_tag}> was not found.")
    if title is None:
        warnings.append(f"Chapter title tag <{title_tag}> was not found.")
    if author is None:
        warnings.append(f"Chapter author tag <{author_tag}> was not found.")
    LOGGER.info(
        "Chapter metadata extracted: number=%s title=%s author=%s",
        number or "",
        title or "",
        author or "",
    )
    return number, title, author, warnings


def extract_figure_tags(
    paragraphs: list[ParagraphInfo],
    *,
    keywords: list[str] | None = None,
    remove_duplicates: bool = True,
) -> list[str]:
    # (lines 57-64: docstring, not recoverable)
    keywords = keywords or ["FIG", "Photo"]
    needles = [keyword.casefold() for keyword in keywords if keyword]
    found: list[str] = []
    for paragraph in paragraphs:
        for match in _TAG_RE.finditer(paragraph.text or ""):
            inner = match.group(1)
            if any(needle in inner.casefold() for needle in needles):
                found.append(_figure_label(inner))
    if remove_duplicates:
        found = _deduplicate(found)
    LOGGER.info("Figure tags extracted: %s", len(found))
    return found


def _first_field(
    paragraphs: list[ParagraphInfo], tag: str, label: str
) -> tuple[str | None, list[str]]:
    warnings: list[str] = []
    values: list[str] = []
    for paragraph in paragraphs:
        values.extend(_field_values(paragraph.text or "", tag))
    cleaned = [value for value in values if value]
    if not cleaned:
        return None, warnings
    if len(cleaned) > 1:
        warnings.append(
            f"{label} tag <{tag}> appeared {len(cleaned)} times. The first value was used."
        )
    return cleaned[0], warnings


def _field_values(text: str, tag: str) -> list[str]:
    # (line 93: docstring, not recoverable)
    closed_pattern = re.compile(
        f"<{re.escape(tag)}\\s*>(.*?)</{re.escape(tag)}\\s*>",
        re.IGNORECASE | re.DOTALL,
    )
    closed = [_normalize_whitespace(match.group(1)) for match in closed_pattern.finditer(text)]
    if closed:
        return closed
    opening_pattern = re.compile(
        f"^\\s*<{re.escape(tag)}\\s*>(.*)$",
        re.IGNORECASE | re.DOTALL,
    )
    opening = opening_pattern.match(text.strip())
    if opening:
        return [_normalize_whitespace(opening.group(1))]
    return []


def _figure_label(inner: str) -> str:
    # (line 106: docstring, not recoverable)
    return _normalize_whitespace(inner)


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _deduplicate(values: list[str]) -> list[str]:
    seen = set()
    unique = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        unique.append(value)
    return unique
