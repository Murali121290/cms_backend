"""Shared value-cleanup helpers for PO/RFQ field extraction.

Every parser produces raw strings straight off a customer form. These forms are full of
placeholder tokens ("N/A", "0", "Select", blank cells) instead of real data, and dates/ISBNs/
editions show up in a handful of inconsistent shapes. Centralizing the cleanup here keeps the
per-template parsers focused on *where* a value lives, not how to sanitize it.
"""
from __future__ import annotations

import re
from datetime import date, datetime

_PLACEHOLDER_TOKENS = {"", "0", "n/a", "na", "select", "none", "-", "--", "tbd", "to come"}


def decode(value) -> str | None:
    """Coerce a pdfplumber annotation value (bytes / PSLiteral / str) to plain text."""
    if value is None:
        return None
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("latin-1", errors="replace")
    text = str(value)
    if text.startswith("/"):
        text = text[1:]
    return text


def clean(value) -> str | None:
    """Decode + strip a raw cell/field value; collapse known placeholder tokens to None."""
    text = decode(value)
    if text is None:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text.casefold() in _PLACEHOLDER_TOKENS:
        return None
    # Unfilled name/address fields on these forms default to repeated "0" tokens
    # (e.g. a blank "First Last" pair renders as "0 0") — treat that as blank too.
    if re.fullmatch(r"0(\s+0)*", text):
        return None
    return text


def normalize_isbn(raw) -> tuple[str | None, str | None]:
    """Returns (isbn, warning). Only returns a value that passes the 10/13-char CMS regex."""
    text = clean(raw)
    if text is None:
        return None, None
    candidate = re.sub(r"[\s-]", "", text)
    if re.fullmatch(r"[0-9]{9}[0-9Xx]", candidate) or re.fullmatch(r"[0-9]{13}", candidate):
        return candidate.upper(), None
    return None, f"Found ISBN-like value '{text}' but it isn't a valid 10/13-character ISBN — please enter it manually."


_ORDINAL_SUFFIX = {1: "st", 2: "nd", 3: "rd"}


_ORDINAL_WORDS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
    "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14, "fifteenth": 15,
}


def ordinal(n: int) -> str:
    suffix = _ORDINAL_SUFFIX.get(n % 10, "th")
    if 11 <= n % 100 <= 13:
        suffix = "th"
    return f"{n}{suffix}"


def normalize_edition(raw) -> str | None:
    """'5' / 'Fifth' / 'Fourth Edition' / '6E' / '5th ed.' -> '5th Edition'; 'Revised Third Edition' -> 'Revised 3rd Edition'."""
    text = clean(raw)
    if text is None:
        return None
    if re.fullmatch(r"\d+", text):
        return f"{ordinal(int(text))} Edition"
    m = re.fullmatch(r"(\d+)\s*e(?:d(?:n|ition)?\.?)?", text, re.IGNORECASE)          # 6E, 5ed, 5 edn
    if m:
        return f"{ordinal(int(m.group(1)))} Edition"
    # The prefix group is lazy-optional (??) so "Fourth Edition" reads as ordinal "Fourth", not prefix "Fourth".
    m = re.fullmatch(r"(?:(.*?)\s+)??(\d+)(?:st|nd|rd|th)(?:\s+ed(?:ition|\.)?)?", text, re.IGNORECASE)  # 5th, Revised 3rd ed.
    if m:
        return " ".join(p for p in (m.group(1), f"{ordinal(int(m.group(2)))} Edition") if p)
    m = re.fullmatch(r"(?:(.*?)\s+)??([A-Za-z]+)(?:\s+ed(?:ition|\.)?)?", text, re.IGNORECASE)        # Fifth, Revised Third Edition
    if m and m.group(2).casefold() in _ORDINAL_WORDS:
        return " ".join(p for p in (m.group(1), f"{ordinal(_ORDINAL_WORDS[m.group(2).casefold()])} Edition") if p)
    return text


def split_title_edition(raw) -> tuple[str | None, str | None]:
    """'French AMLS, Fourth Edition' -> ('French AMLS', '4th Edition'); 'Management ..., 6E' -> (..., '6th Edition')."""
    text = clean(raw)
    if text is None:
        return None, None
    m = re.fullmatch(r"(.+?),\s*((?:[A-Za-z]+\s+)?(?:\d+(?:st|nd|rd|th)?|[A-Za-z]+)\s*(?:E|Ed\.?|Edition))", text, re.IGNORECASE)
    if m:
        edition = normalize_edition(m.group(2))
        if edition and "Edition" in edition and edition != m.group(2):
            return m.group(1).strip(), edition
        if re.search(r"edition", m.group(2), re.IGNORECASE):
            return m.group(1).strip(), edition
    return text, None


def to_int(raw) -> int | None:
    text = clean(raw)
    if text is None:
        return None
    match = re.search(r"-?\d+", text.replace(",", ""))
    return int(match.group()) if match else None


_DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y")


def parse_date_loose(raw) -> tuple[str | None, str | None]:
    """Returns (iso_date, warning). Refuses to guess a year that isn't in the source text."""
    if isinstance(raw, datetime):
        return raw.date().isoformat(), None
    if isinstance(raw, date):
        return raw.isoformat(), None

    text = clean(raw)
    if text is None:
        return None, None

    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        # Excel serial date (1900 date system)
        try:
            from datetime import timedelta
            d = date(1899, 12, 30) + timedelta(days=float(raw))
            return d.isoformat(), None
        except (ValueError, OverflowError):
            return None, f"Could not parse Excel date serial '{raw}'."

    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat(), None
        except ValueError:
            continue

    if re.fullmatch(r"\d{1,2}/\d{4}", text):
        month, year = text.split("/")
        return date(int(year), int(month), 1).isoformat(), None

    if re.fullmatch(r"\d{4}", text):
        return date(int(text), 1, 1).isoformat(), None

    m = re.search(r"\b(\d{1,2}/\d{1,2}/\d{2}(?:\d{2})?)\b", text)  # '~10/13/2026', '9/22/26 (target)'
    if m and m.group(1) != text:
        return parse_date_loose(m.group(1))

    if re.fullmatch(r"\d{1,2}/\d{1,2}", text):
        return None, f"Date '{text}' has no year on the source form — set it manually."

    return None, f"Could not parse date value '{text}' — set it manually."
