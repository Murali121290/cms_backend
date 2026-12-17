"""Caption ↔ citation cross-check, from the CMS legacy word analyzer
(``app/processing/legacy/word_analyzer.py``, class ``CitationAnalyzer``).

The legacy module imports Word COM (pythoncom / win32com) at module level, so it cannot be
imported on the Linux backend; the pure-Python matching logic is reused here unchanged in
behaviour: the same patterns, number normalisation (1-1 → 1.1) and caption-paragraph test.
"""

from __future__ import annotations

import re

TYPES = ("Figure", "Table", "Box")
CAPTION_STYLES = {"fig-leg", "fig-cred", "fgc", "t1", "tt", "figurelegend", "tablecaption",
                  "nbx-ttl", "nbx1-num", "nbx1-ttl", "nbx2-num", "nbx2-ttl"}

_SINGLE = re.compile(
    r"(?:\(|\b)(Figure|Fig\.?|Table|Tab\.?|Box)\.?\s*([0-9]+(?:[.\-][0-9]+)*)([A-Za-z]?)(?:\)|\b)", re.I)
_RANGE = re.compile(
    r"(?:\(|\b)(Figures?|Figs?\.?|Tables?|Tabs?\.?|Boxes?)\.?\s+([0-9]+(?:[.\-][0-9]+)+)([A-Za-z]?)\s*"
    r"(?:to|through|–|—|-)\s*([0-9]+(?:[.\-][0-9]+)*)([A-Za-z]?)(?:\)|\b)", re.I)
_AND = re.compile(
    r"(?:\(|\b)(Figures?|Figs?\.?|Tables?|Tabs?\.?|Boxes?)\.?\s+([0-9]+(?:[.\-][0-9]+)+)([A-Za-z]?)\s+"
    r"(?:and|&)\s*([0-9]+(?:[.\-][0-9]+)*)([A-Za-z]?)(?:\)|\b)", re.I)


def _type(label: str) -> str:
    low = label.lower()
    return "Table" if low.startswith("tab") else "Box" if low.startswith("box") else "Figure"


def _num(ref: str) -> str:
    ref = (ref or "").strip().replace("--", "-").replace("–", "-").replace("—", "-")
    m = re.search(r"([0-9]+(?:[.\-][0-9]+)*)([A-Za-z]?)", ref)
    if not m:
        return ref
    return m.group(1).replace("-", ".").rstrip(".") + m.group(2)


def is_caption(text: str, style: str = "") -> bool:
    if style and style.strip().lower() in CAPTION_STYLES:
        return True
    t = text.strip().lower()
    return bool(t) and t.startswith(("figure", "fig.", "table", "tab.", "box"))


def analyze(paragraphs: list[tuple[str, bool]]) -> dict[str, dict[str, set[str]]]:
    """{type: {"caption": {numbers}, "citation": {numbers}}} for (text, is_caption) paragraphs."""
    out = {t: {"caption": set(), "citation": set()} for t in TYPES}

    def store(label: str, num: str, cap: bool) -> None:
        out[_type(label)]["caption" if cap else "citation"].add(num)

    for text, cap in paragraphs:
        txt = text.replace("–", "-").replace("—", "-").replace("\xa0", " ")
        for m in _RANGE.finditer(txt):
            a, b = _num(m.group(2)), _num(m.group(4))
            sp, ep = a.split("."), b.split(".")
            try:
                if int(sp[0]) == int(ep[0]) and len(sp) == len(ep) == 2:
                    for k in range(int(sp[1]), int(ep[1]) + 1):
                        store(m.group(1), f"{sp[0]}.{k}", cap)
                    continue
            except ValueError:
                pass
            store(m.group(1), a, cap)
            store(m.group(1), b, cap)
        for m in _AND.finditer(txt):
            store(m.group(1), _num(m.group(2)), cap)
            store(m.group(1), _num(m.group(4)), cap)
        for m in _SINGLE.finditer(txt):
            store(m.group(1), _num(m.group(2) + (m.group(3) or "")), cap)
    return out
