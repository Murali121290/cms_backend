"""
Sentence and token segmentation with precise paragraph-relative character offsets.
Guards against abbreviations (e.g., 'Fig.', 'et al.') and decimal numbers.
"""
import re

_ABBREV = {
    "dr", "mr", "mrs", "ms", "prof", "fig", "eq", "no", "vol", "pp", "al", "eg",
    "ie", "etc", "vs", "st", "jr", "sr", "approx", "dept", "inc", "ltd", "co"
}

_SENT_END = re.compile(r'([.!?]["\')\]]?)(\s+)(?=[A-Z0-9"\'(\[])')

# Enumerated list prefix tokens that LOOK LIKE a sentence terminator
# but are actually a list marker: single letter (``A``), 1–3 digit
# number (``1`` / ``10``), or Roman numeral (``I`` / ``IV`` / ``VIII``).
# Combined with a start-of-paragraph / post-whitespace position check in
# the splitter so they only bypass sentence-boundary detection when
# they appear as a line-leading list marker, not when they appear
# inside prose (``on page 3. Then…`` still splits normally).
_LIST_PREFIX_ROMAN_RE = re.compile(r"^[ivxlcdm]+$", re.IGNORECASE)


def _is_list_prefix_token(prev: str, leader_start: int, text: str) -> bool:
    if not prev:
        return False
    if leader_start > 0 and not text[leader_start - 1].isspace():
        return False
    if len(prev) == 1 and prev.isalpha():
        return True
    if prev.isdigit() and 1 <= len(prev) <= 3:
        return True
    if 1 <= len(prev) <= 6 and _LIST_PREFIX_ROMAN_RE.match(prev):
        return True
    return False


def sentences(text: str) -> list[tuple[int, int, str]]:
    """
    Yield list of (start_char_offset, end_char_offset, sentence_text),
    guarding abbreviations and decimals.
    """
    if not text:
        return []

    spans = []
    start = 0

    for m in _SENT_END.finditer(text):
        end = m.end(1)
        # Extract word right before terminal period/punctuation
        prev_slice = text[max(0, end - 8):end - 1]
        prev_parts = re.split(r'[\s(]', prev_slice)
        prev = prev_parts[-1].lower().strip('."\'') if prev_parts else ""

        if prev in _ABBREV:
            # e.g. "Fig. 7" or "et al. 2020" — not a sentence boundary
            continue

        if end >= 2 and text[end - 2].isdigit() and end < len(text) and text[end].isdigit():
            # decimal number like 3.14
            continue

        # List-item prefix guard: ``A.\tFoo`` / ``1.\tBar`` / ``IV.\tBaz``
        # at the start of a paragraph is a list marker, NOT a sentence
        # terminator. Splitting here would turn the single-sentence
        # option into two spans — ``A.`` and ``Foo`` — hiding the fact
        # that the remainder is a list fragment. Only triggers when
        # ``prev`` sits at start-of-paragraph or right after whitespace.
        leader_start = end - 1 - len(prev)
        if _is_list_prefix_token(prev, leader_start, text):
            continue

        spans.append((start, end))
        start = m.end(2)

    if start < len(text):
        spans.append((start, len(text)))

    return [(s, e, text[s:e]) for s, e in spans]


def words(text: str) -> list[tuple[int, int, str]]:
    """Yield list of (start_char_offset, end_char_offset, word) for word-like tokens."""
    return [
        (m.start(), m.end(), m.group(0))
        for m in re.finditer(r"[A-Za-z][A-Za-z\-']*", text)
    ]
