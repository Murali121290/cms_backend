"""Manuscript pages (MSP) for the chapter sheet, cell B6.

Rule agreed with the EC team (Dec 2026):
  * count the body words only — stop at the first References / Figure Legends / Tables / Boxes
    heading, so references and legends are left out; tags such as <H1> are not words;
  * 250 words per manuscript page (the expected Giusti log works out to a median of 252);
  * always round UP to a whole page (31.1 → 32).
"""

from __future__ import annotations

import math
import re

WORDS_PER_PAGE = 250
END_HEADING = re.compile(
    r"(?i)^\s*(?:<[^<>]*>\s*)*(references?|bibliography|figure legends?|figures?|tables?|boxes|box legends?|suggested readings?|selected references|further readings?)\s*:?\s*$"
)


def count_msp(texts: list[str], paras: list) -> dict:
    stop_at = next(
        (j for j, t in enumerate(texts) if END_HEADING.match(t) and getattr(paras[j], "table_nesting", 0) == 0),
        len(texts),
    )
    words = sum(len(re.sub(r"<[^>]+>", " ", t).split()) for t in texts[:stop_at])
    raw = words / WORDS_PER_PAGE
    value = math.ceil(raw - 1e-9) if words else 0
    found = stop_at < len(texts)
    flags = []
    if value < 3:
        flags.append("Unusual MSP (under 3 pages) — check")
    if not found:
        flags.append("No References / Legends heading — the whole file was counted")
    return {
        "value": value,
        "words": words,
        "flags": flags,
        "ev": {
            "p": stop_at if found else None,
            "text": texts[stop_at] if found else None,
            "rule": f"{words:,} body words (counting stops at the heading above; tags removed) ÷ {WORDS_PER_PAGE} "
                    f"= {raw:.2f} → rounded up = {value}",
        },
    }
