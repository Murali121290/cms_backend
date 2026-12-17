# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Read figure, table, and box legends from the end of a manuscript.

Figure legends, table titles, and boxes are collected only after a section
heading such as ``Figure Legends``, ``TABLES``, or ``BOXES``. A trailing
parenthetical is the credit line. Earlier parentheses, such as a birth year
inside the caption, stay in the caption.
"""

from __future__ import annotations

import re

from .models import LegendItem, ParagraphInfo
from ._log import get_logger


LOGGER = get_logger("legend_extractor")

_TAG_RE = re.compile(r"</?[^<>\n]*>")
_HEADINGS = {
    "figure legends": "figure",
    "figure legend": "figure",
    "tables": "table",
    "table legends": "table",
    "table legend": "table",
    "boxes": "box",
    "box legends": "box",
    "box legend": "box",
}
_ITEM_RE = re.compile(
    # RECON? lines 31-33: one constant in bytecode; the split into adjacent
    # literals below is a guess, the concatenated value is exact.
    r"^(?P<label>figure|fig\.|table|tab\.|box)\s+"
    r"(?P<number>\d+(?:[.\-]\d+)*[A-Za-z]?)\s*[:.–—-]?\s*"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)
_BX_RE = re.compile(r"<\s*BX\s*(?P<number>\d+(?:[.\-]\d+)*[A-Za-z]?)\s*>", re.IGNORECASE)
_BX_END_RE = re.compile(r"<\s*/\s*BX\s*>", re.IGNORECASE)
_TITLE_RE = re.compile(r"<\s*TITLE\s*>(?P<title>.*)$", re.IGNORECASE | re.DOTALL)
_KIND_NAMES = {"figure": "Figure", "table": "Table", "box": "Box"}

_SOURCE_LINE_RE = re.compile(
    # RECON? lines 43-44: literal split is a guess, value is exact.
    r"^(?:adapted from|reprinted from|modified(?:\s+with\s+permission)?\s+from|"
    r"courtesy of|used with permission|illustration(?:\s+by|:)|source:)\b",
    re.IGNORECASE,
)


class _Draft:
    """One legend being assembled from one or more paragraphs."""

    def __init__(self, kind: str, number: str, text: str, *, tag_box: bool = False) -> None:
        self.kind = kind
        self.number = number
        self.parts = [text] if text else []
        self.tag_box = tag_box
        self.credit = ""
        self.awaiting_title = False
        self.title_closed = False

    def append(self, text: str) -> None:
        if text:
            self.parts.append(text)

    def finish(self) -> LegendItem | None:
        if not self.number:
            return None
        caption, credit = split_caption_and_credit(_normalize_space(" ".join(self.parts)))
        caption = _strip_repeated_label(self.kind, self.number, caption)
        if self.credit and not credit:
            credit = self.credit
        return LegendItem(kind=self.kind, number=self.number, caption=caption, credit=credit)


def extract_legends(paragraphs: list[ParagraphInfo]) -> list[LegendItem]:
    # (line 76: docstring, not recoverable)
    region = None
    current = None
    items = []

    def flush() -> None:
        # (line 82: docstring, not recoverable)
        nonlocal current
        if current is None:
            return
        item = current.finish()
        if item is not None:
            items.append(item)
        current = None

    for paragraph in paragraphs:
        text = (paragraph.text or "").strip()
        if not text:
            continue
        heading = _heading_kind(text)
        if heading:
            flush()
            region = heading
            continue
        if region is None:
            continue
        if region == "box" and _BX_END_RE.search(text) and _plain(text) == "":
            flush()
            continue
        # (line 104: comment, not recoverable)
        box = _box_tag(text) if region == "box" else None
        if box is not None:
            flush()
            number, title, closed = box
            current = _Draft("Box", number, title, tag_box=True)
            if closed:
                flush()
            continue
        # (line 113: comment, not recoverable)
        if current is not None and current.kind == "Box":
            if _consume_box_body(current, text):
                continue
        # (line 117: comment, not recoverable)
        started = _prose_start(text)
        if started is not None:
            flush()
            region = started[0]
            current = _Draft(_KIND_NAMES[started[0]], started[1], started[2])
            continue
        if current is None:
            continue
        if current.kind in {"Table", "Box"}:
            joined = " ".join(current.parts)
            if not current.title_closed and _wrapped_continuation(joined, text):
                current.append(_plain(text) or text)
            else:
                current.title_closed = True
            continue
        current.append(_plain(text) or text)

    flush()
    LOGGER.info("Legend entries extracted: %s", len(items))
    return items


def split_caption_and_credit(text: str) -> tuple[str, str]:
    # (lines 142-146: docstring, not recoverable)
    value = _normalize_space(text)
    if not value:
        return "", ""
    end = len(value) - 1
    while end >= 0 and value[end] in " \t\"'”’":
        end -= 1
    if end > 0 and value[end] == "." and value[end - 1] == ")":
        end -= 1
    if end < 0 or value[end] != ")":
        return value, ""
    depth = 0
    for index in range(end, -1, -1):
        character = value[index]
        if character == ")":
            depth += 1
        elif character == "(":
            depth -= 1
            if depth == 0:
                credit = value[index + 1 : end].strip()
                if _is_citation_marker(credit):
                    return value, ""
                caption = value[:index].strip()
                return caption, credit
    return value, ""


def _heading_kind(text: str) -> str | None:
    key = re.sub(r"\s+", " ", _plain(text)).strip(" :.").casefold()
    return _HEADINGS.get(key)


def _plain(text: str) -> str:
    return _TAG_RE.sub("", text).strip()


def _prose_start(text: str) -> tuple[str, str, str] | None:
    match = _ITEM_RE.match(_plain(text))
    if not match:
        return None
    label = match.group("label").casefold().rstrip(".")
    if label in {"figure", "fig"}:
        kind = "figure"
    elif label in {"table", "tab"}:
        kind = "table"
    else:
        # (line 191: 'else:' line)
        kind = "box"
    return kind, match.group("number"), match.group("rest").strip()


def _box_tag(text: str) -> tuple[str, str, bool] | None:
    # (line 197: docstring, not recoverable)
    match = _BX_RE.search(text)
    if match is None:
        return None
    if _plain(text) and _title_text(text) is None:
        return None
    title = _title_text(text) or ""
    closed = _BX_END_RE.search(text) is not None
    return match.group("number"), title, closed


def _title_text(text: str) -> str | None:
    match = _TITLE_RE.search(text)
    if match is None:
        return None
    title = _BX_END_RE.sub("", match.group("title"))
    title = re.sub(r"<\s*/\s*TITLE\s*>", "", title, flags=re.IGNORECASE)
    return _normalize_space(title)


def _consume_box_body(current: _Draft, text: str) -> bool:
    # (line 218: docstring, not recoverable)
    if current.awaiting_title:
        title = _plain(text)
        if title:
            current.parts = [title]
        current.awaiting_title = False
        return True
    title = _title_text(text)
    if title is not None:
        if title and not _normalize_space(" ".join(current.parts)):
            current.parts = [title]
        elif not title:
            current.awaiting_title = True
        return True
    credit = _whole_parenthetical(text)
    if credit:
        current.credit = credit
        return True
    source = _plain(text)
    if _SOURCE_LINE_RE.match(source) and not current.credit:
        current.credit = source
        return True
    return False


def _whole_parenthetical(text: str) -> str:
    # (line 244: docstring, not recoverable)
    plain = _normalize_space(_plain(text))
    caption, credit = split_caption_and_credit(plain)
    if caption or not credit or _is_citation_marker(credit):
        return ""
    return credit


def _is_citation_marker(credit: str) -> bool:
    # (line 253: docstring, not recoverable)
    compact = credit.strip()
    if re.search(r"[A-Za-z]{3,}", compact):
        return False
    # NOTE: the en dash and em dash below are literal characters in the original.
    return re.fullmatch(r"[\d\s,;.\-–—/a-zA-Z]*", compact) is not None


def _strip_repeated_label(kind: str, number: str, caption: str) -> str:
    pattern = re.compile(
        f"^(?:{re.escape(kind)}|BX)\\s*{re.escape(number)}\\s*[:.\\u2013\\u2014-]?\\s*",
        re.IGNORECASE,
    )
    return pattern.sub("", caption, count=1).strip()


def _wrapped_continuation(current: str, nxt: str) -> bool:
    # (line 266: docstring, not recoverable)
    if _unclosed_parenthesis(current):
        return True
    plain = _plain(nxt)
    return bool(plain) and plain[0].islower()


def _unclosed_parenthesis(text: str) -> bool:
    return text.count("(") > text.count(")")


def _normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
