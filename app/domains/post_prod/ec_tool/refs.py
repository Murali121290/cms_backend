"""Reference-section counter (12-book test, Dec 2026).

The engine reads entries under an ``<H1>References`` heading and joins continuation lines. The
12 manual logs showed three layouts it gets wrong:

* only the first entry is tagged (``<REFH1>References`` → ``<REF>1. …`` → plain Normal paragraphs);
* annotated lists: each ``REF-U`` entry is followed by a ``REF-U2`` summary line (counted twice);
* lists under 'Suggested Readings' in ``List Paragraph`` / ``Bibliography`` style.

``section_refs`` walks every reference heading and counts one entry per paragraph until the next
heading, caption or end-matter title; annotation styles and continuation lines (Accessed …,
doi …, a URL, a lower-case start) are not entries.
"""

from __future__ import annotations

import re

LEAD_TAGS = re.compile(r"^\s*(?:<[^<>]*>\s*)+")
TAG = re.compile(r"^\s*<([A-Za-z0-9][A-Za-z0-9-]*)>")
REF_HEAD = re.compile(
    r"(?i)^(?:\d+\.?\s*)?(?:references?(?:\s+and\s+(?:suggested|further)\s+readings?)?|bibliography|suggested\s+readings?|"
    r"selected\s+(?:references|readings?|bibliography)|further\s+readings?|recommended\s+readings?|readings|literature\s+cited|"
    r"works\s+cited|key\s+references|additional\s+(?:references|readings?|resources))\s*:?$"
)
# where a reference list ends
END_TITLE = re.compile(
    r"(?i)^(?:figure\s+legends?|legends?|figures?|tables?|boxes|box(?:es)?\s+legends?|appendi(?:x|ces)\b.*|glossary|abbreviations?|"
    r"acknowledge?ments?|key\s+points?|review\s+questions?|questions|answers?|case\s+stud(?:y|ies)\b.*|summary|conclusions?|"
    r"funding|disclosures?|conflicts?\s+of\s+interest|author\s+contributions?|notes?|endnotes?)\s*:?$"
)
ITEM_LINE = re.compile(r"(?i)^(?:<[^<>]*>\s*)*(?:figure|fig\.|table|box|algorithm|va|visual\s+abstract)\s*\d+\b")
HEAD_TAG = re.compile(r"(?i)^(?:H\d|CT|CN|CST|CAU|TTL|TITLE|HEAD\w*|FIG\w*|LEG\w*|T\d?|TN|TT|TCH|TB|TFN\d?|TSN|BX\w*|NBX\w*|UNBX\w*|CS\w*|APP\w*|GL\w*)$")
HEAD_STYLE = re.compile(r"(?i)^(?:heading\s*\d|title|subtitle|caption|toc\s*\d*)$|legend|caption|^fig")
CONT = re.compile(r"(?i)^(?:accessed|available|retrieved|doi\b|doi:|https?://|www\.|published|updated|epub|pmid|pmcid|\[|\(accessed)")
ANNOT_STYLE = re.compile(r"(?i)annot|comment|summary|abstract|(?<![a-z])note")  # not "EndNote Bibliography"
# the start of an entry: "12. …", "[3] …", "Smith AB, …", "Smith, A. B., …", "van der Berg J …"
ENTRY_START = re.compile(r"^(?:\[?\d{1,4}[.)\]]\s|(?:(?:van|von|der|den|de|da|del|di|du|le|la|dos|das)\s+)*[A-Z][\w'\-]+(?:[\s\-][A-Z][\w'\-]+)?,?\s+[A-Z]{1,3}(?:\.\s?[A-Z]\.?)*[,.\s;])")


def _plain(t: str) -> str:
    return LEAD_TAGS.sub("", t or "").strip()


def _style(p) -> str:
    return (getattr(p, "style_name", None) or getattr(p, "style_id", None) or "").strip()


def _tag(t: str) -> str:
    m = TAG.match(t or "")
    return m.group(1) if m else ""


def is_ref_heading(text: str) -> bool:
    return bool(REF_HEAD.match(_plain(text).rstrip(". ")))


def section_refs(paras: list, texts: list[str]) -> dict:
    """{count, sections: [{head, start, end, entries, annot, cont}], first, last, styles} (count 0 = no heading)."""
    sections = []
    heads = [j for j, t in enumerate(texts) if t and is_ref_heading(t) and getattr(paras[j], "table_nesting", 0) == 0]
    for h in heads:
        entries: list[int] = []
        annot = cont = 0
        styles: dict[str, int] = {}
        end = len(texts)
        base_styles: set[str] = set()
        for j in range(h + 1, len(texts)):
            t = texts[j]
            pt = _plain(t)
            if not pt:
                continue
            if getattr(paras[j], "table_nesting", 0):
                end = j
                break
            tag = _tag(t)
            sty = tag or _style(paras[j])
            if j in heads or END_TITLE.match(pt.rstrip(". ")) or ITEM_LINE.match(t) or HEAD_STYLE.match(_style(paras[j])) \
                    or (tag and HEAD_TAG.match(tag) and not re.match(r"(?i)^REF", tag)):
                end = j
                break
            if re.match(r"(?i)^REF-?H\d", sty):  # a sub-heading inside the list (REFH2 "Suggested readings")
                continue
            # REF-U2 after REF-U, 'Annotation' styles: a summary of the entry above, not an entry
            stem = re.sub(r"\d+$", "", sty)
            if (ANNOT_STYLE.search(sty) and not ENTRY_START.match(pt)) or (sty != stem and re.search(r"[2-9]$", sty) and stem + "1" != sty
                                           and (stem in base_styles or stem.rstrip("-_") in base_styles)):
                annot += 1
                continue
            if entries and (CONT.match(pt) or (pt[0].islower() and not ENTRY_START.match(pt))):  # hard-wrapped lines: rules tried, net loss
                cont += 1
                continue
            entries.append(j)
            base_styles.add(sty)
            styles[sty] = styles.get(sty, 0) + 1
        sections.append({"head": h, "start": entries[0] if entries else None, "end": end, "entries": entries,
                         "annot": annot, "cont": cont, "styles": styles})
    allent = [j for s in sections for j in s["entries"]]
    return {
        "count": len(allent),
        "sections": sections,
        "first": _plain(texts[allent[0]])[:160] if allent else "",
        "last": _plain(texts[allent[-1]])[:160] if allent else "",
        "annot": sum(s["annot"] for s in sections),
    }
