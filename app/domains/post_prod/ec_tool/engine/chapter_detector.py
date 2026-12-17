# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Map a chapter number tag to an Excel worksheet name."""

from __future__ import annotations

import re

from ._log import get_logger


LOGGER = get_logger("chapter_detector")

_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_ROMAN_RE = re.compile(r"^[IVXLCDM]+$", re.IGNORECASE)


def normalize_chapter_number(text: str | None) -> int | None:
    # RECON? line 17 not in bytecode: probably a one-line docstring (text not recoverable).
    if not text:
        return None
    digits = re.search(r"\d+", text)
    if digits:
        return int(digits.group())
    for token in re.findall(r"[A-Za-z]+", text):
        if not _ROMAN_RE.match(token):
            continue
        value = _roman_to_int(token.upper())
        if not value:
            continue
        return value
    return None


def worksheet_name_for(chapter_number: int) -> str:
    # RECON? line 32 not in bytecode: probably a one-line docstring.
    return f"Ch {chapter_number}"


def match_worksheet(expected: str, sheet_names: list[str]) -> str | None:
    # RECON? lines 37-40 not in bytecode: probably a multi-line docstring.
    if expected in sheet_names:
        return expected
    folded = {name.casefold(): name for name in sheet_names}
    if expected.casefold() in folded:
        return folded[expected.casefold()]
    compact = _compact(expected)
    for name in sheet_names:
        if _compact(name) == compact:
            return name
    return None


def infer_chapter_from_filename(file_name: str) -> int | None:
    # RECON? line 54 not in bytecode: probably a one-line docstring.
    match = re.search(r"(?:chapter|ch\.?|chap\.?)\s*(\d+)", file_name, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


def _roman_to_int(token: str) -> int | None:
    total = 0
    previous = 0
    for character in reversed(token):
        value = _ROMAN_VALUES.get(character)
        if value is None:
            return None
        if value < previous:
            total -= value
        else:
            total += value
            previous = value
    return total or None
