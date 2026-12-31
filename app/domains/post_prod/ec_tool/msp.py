"""Manuscript pages (MSP) for the chapter sheet, cell B6.

Rule agreed with the EC team (Dec 2026), and still the default:
  * count the body words only — stop at the first References / Figure Legends / Tables / Boxes
    heading, so references and legends are left out; tags such as <H1> are not words;
  * 250 words per manuscript page (the expected Giusti log works out to a median of 252);
  * always round UP to a whole page (31.1 → 32).

12-book test (Dec 2026): the manual logs use other counts and quarter pages, so the method is a book
setting (``MSP_METHODS``) applied by ``msp_value`` to each sheet's raw counts (``count_msp`` → ``raw``).
"""

from __future__ import annotations

import math
import re

WORDS_PER_PAGE = 250
CHARS_PER_PAGE = 1500
STD_WORDS_PER_PAGE = 276  # 12-pt Times, double-spaced, 1-inch margins: about 23 lines × 12 words
MSP_METHODS = {
    "words": {"label": "Body words ÷ words per page", "per_page": WORDS_PER_PAGE},
    "chars": {"label": "Body characters ÷ characters per page", "per_page": CHARS_PER_PAGE},
    "word_pages": {"label": "Word's own page count × body share", "per_page": None},
    "std": {"label": "Standard manuscript page (12-pt double-spaced)", "per_page": STD_WORDS_PER_PAGE},
    # POC (31-Dec-2026): a copy set to Times New Roman 12 pt, double-spaced, 1-inch margins, laid out and its pages counted
    "layout": {"label": "Standard layout: set to Times New Roman 12 pt, double-spaced, 1-inch margins, then pages counted",
               "per_page": None},
}
ROUNDING = {1: "rounded up to a whole page", 2: "rounded up to the next half page", 4: "rounded up to the next quarter page",
            0: "not rounded (2 decimals)", -4: "rounded to the nearest quarter page"}
END_HEADING = re.compile(
    r"(?i)^\s*(?:<[^<>]*>\s*)*(references?|bibliography|figure legends?|figures?|tables?|boxes|box legends?|suggested readings?|selected references|further readings?)\s*:?\s*$"
)


UNTAB_OPEN = re.compile(r"(?i)^\s*<\s*(?:UN[-_ ]?TAB(?:LE)?|UNNUM(?:[-_ ]?TAB\w*)?)\s*\d*\s*>")
UNTAB_CLOSE = re.compile(r"(?i)^\s*<\s*/\s*(?:UN[-_ ]?TAB(?:LE)?|UNNUM(?:[-_ ]?TAB\w*)?)\s*\d*\s*>")


def end_index(texts: list[str], nesting: list[int] | None = None) -> int | None:
    """Index of the References / Legends heading that ends the body; not a 'Table' header inside <UNTAB>…</UNTAB> (Hall 20)."""
    inside = False
    for j, t in enumerate(texts):
        if UNTAB_OPEN.match(t or ""):
            inside = True
            continue
        if UNTAB_CLOSE.match(t or ""):
            inside = False
            continue
        if not inside and (not nesting or not nesting[j]) and END_HEADING.match(t or ""):
            return j
    return None


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)).strip()


def count_msp(texts: list[str], paras: list, word_pages: int | None = None) -> dict:
    stop = end_index(texts, [getattr(p, "table_nesting", 0) for p in paras])
    stop_at = len(texts) if stop is None else stop
    body = [_clean(t) for t in texts[:stop_at]]
    words = sum(len(t.split()) for t in body)
    chars = sum(len(t) for t in body if t) + max(0, sum(1 for t in body if t) - 1)
    total_words = sum(len(_clean(t).split()) for t in texts)
    found = stop_at < len(texts)
    raw = {"words": words, "chars": chars, "total_words": total_words, "word_pages": word_pages,
           "stop_p": stop_at if found else None, "stop_text": texts[stop_at] if found else None}
    value, rule = msp_value(raw)
    flags = []
    if value < 3:
        flags.append("Unusual MSP (under 3 pages) — check")
    if not found:
        flags.append("No References / Legends heading — the whole file was counted")
    return {"value": value, "words": words, "raw": raw, "flags": flags,
            "ev": {"p": raw["stop_p"], "text": raw["stop_text"], "rule": rule}}


def add_raw(a: dict | None, b: dict | None) -> dict:
    """Raw counts of two files of one sheet added together (roll-up / merged chapters)."""
    a, b = a or {}, b or {}
    out = {k: (a.get(k) or 0) + (b.get(k) or 0) for k in ("words", "chars", "total_words")}
    if a.get("layout_pages") is not None or b.get("layout_pages") is not None:
        out["layout_pages"] = round((a.get("layout_pages") or 0) + (b.get("layout_pages") or 0), 2)
        out["layout"] = a.get("layout") or b.get("layout")
    pa, pb = _body_pages(a), _body_pages(b)
    out["body_pages"] = (pa or 0) + (pb or 0) if (pa is not None or pb is not None) else None
    return out


def _body_pages(raw: dict) -> float | None:
    if raw.get("body_pages") is not None:
        return raw["body_pages"]
    if not raw.get("word_pages"):
        return None
    share = (raw.get("words") or 0) / raw["total_words"] if raw.get("total_words") else 1
    return raw["word_pages"] * min(1.0, share)


def msp_value(raw: dict, method: str = "words", per_page: float | None = None, round_to: int = 1) -> tuple[float, str]:
    """(B6 value, rule text) for one sheet's raw counts under the book's MSP setting."""
    method = method if method in MSP_METHODS else "words"
    pp = float(per_page or MSP_METHODS[method]["per_page"] or 0) or None
    words, chars = raw.get("words") or 0, raw.get("chars") or 0
    if method == "chars":
        x, how = chars / pp, f"{chars:,} body characters ÷ {pp:g}"
    elif method == "word_pages":
        bp = _body_pages(raw)
        if bp is None:  # no page count saved in the file: fall back to words
            x, how = words / WORDS_PER_PAGE, f"no Word page count in the file → {words:,} body words ÷ {WORDS_PER_PAGE}"
        else:
            x, how = bp, f"Word page count × body share = {bp:.2f}"
    elif method == "layout":
        lp, info = raw.get("layout_pages"), raw.get("layout") or {}
        if lp is None:  # not laid out (LibreOffice missing / failed / older read): the standard estimate
            why = info.get("error") or "the chapter was read before this method was chosen — read it again"
            x, how = words / STD_WORDS_PER_PAGE, f"layout count not available ({why}) → {words:,} body words ÷ {STD_WORDS_PER_PAGE} estimate"
        else:
            f = info.get("found") or {}
            was = ", ".join(x for x in (f.get("font"), f"{f['size']:g} pt" if f.get("size") else "",
                                        f"line spacing {f['spacing']:g}" if f.get("spacing") else "",
                                        f"{f['margins']:g}-inch margins" if f.get("margins") else "") if x)
            state = "already standard" if f.get("standard") else f"reformatted for counting (file: {was})" if was else "reformatted for counting"
            x, how = lp, f"laid out in Times New Roman 12 pt, double-spaced, 1-inch margins ({state}) = {lp:g} pages"
    else:
        x, how = words / pp, f"{words:,} body words ÷ {pp:g}"
    if round_to == -4:
        value = round(x * 4) / 4 if (words or chars or x) else 0
        value = int(value) if float(value).is_integer() else value
    elif round_to in (1, 2, 4):
        value = math.ceil(x * round_to - 1e-9) / round_to if (words or chars) else 0
        value = int(value) if float(value).is_integer() else value
    else:
        value = round(x, 2)
    stop = (" (References / Legends, tables and pictures left out; tags removed)" if method == "layout"
            else " (counting stops at the References / Legends heading; tags removed)" if method != "word_pages" else "")
    return value, f"{how} = {x:.2f} → {ROUNDING.get(round_to, ROUNDING[1])} = {value}{stop}"


def apply_msp(chapters: list[dict], settings: dict | None) -> None:
    """Set msp (B6) and its evidence rule on each chapter from its raw counts and the book's MSP setting."""
    s = settings or {}
    method = s.get("method") or "words"
    try:
        round_to = int(s.get("round", 1))
    except (TypeError, ValueError):
        round_to = 1
    per_page = s.get("per_page")
    try:
        per_page = float(per_page) if per_page not in (None, "") else None
    except (TypeError, ValueError):
        per_page = None
    for c in chapters:
        raw = c.get("msp_raw")
        if not raw:
            continue
        value, rule = msp_value(raw, method, per_page, round_to)
        c["msp"] = value
        ev = c.setdefault("ev", {}).setdefault("B6", {})
        ev["rule"] = rule
