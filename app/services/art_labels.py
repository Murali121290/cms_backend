"""Art-track chapter names, shared by the MA art plan, Planning Step A, MA Create Chapters and
"new chapters by path".

    part   no/letter   label            title
    CH     01          Ch 01 - Art      Chapter 01 Art
    Book   —           Book 00 - Art    Book 00 Art      (CH 00 is the same thing)
    FM     —           FM - Art         Front matter Art
    BM     —           BM - Art         Back matter Art
    App    A           App A - Art      Appendix A Art
    PT     1           PT 01 - Art      Part 01 Art
"""
from __future__ import annotations

import re

ART_PARTS = ("CH", "Book", "FM", "BM", "App", "PT")

_PART_ALIASES = {
    "": "CH", "ch": "CH", "chapter": "CH",
    "book": "Book", "complete book": "Book", "00": "Book",
    "fm": "FM", "front matter": "FM",
    "bm": "BM", "back matter": "BM", "index": "BM", "reference": "BM", "toc": "BM",
    "app": "App", "appendix": "App",
    "pt": "PT", "part": "PT",
}


class ArtLabelError(ValueError):
    """A row that can't be turned into an art chapter name (message is shown to the user)."""


def normalize_part(part: str | None) -> str:
    key = (part or "").strip().lower()
    if key in _PART_ALIASES:
        return _PART_ALIASES[key]
    raise ArtLabelError(f"Unknown art part {part!r}. Use Chapter, Complete book, FM, BM, Appendix or Part.")


def art_label(part: str | None, no: str | None = None) -> tuple[str, str]:
    """(chapter label, chapter title) for an art row. Raises ArtLabelError when the number/letter is missing or bad."""
    p = normalize_part(part)
    n = (no or "").strip()
    if p == "CH":
        if not n.isdigit():
            raise ArtLabelError(f"Art chapter number {no!r} must be a number, e.g. 03 (00 = complete book).")
        nn = n.zfill(2)
        if int(nn) == 0:
            return "Book 00 - Art", "Book 00 Art"
        return f"Ch {nn} - Art", f"Chapter {nn} Art"
    if p == "Book":
        return "Book 00 - Art", "Book 00 Art"
    if p == "FM":
        return "FM - Art", "Front matter Art"
    if p == "BM":
        return "BM - Art", "Back matter Art"
    if p == "App":
        letter = n.upper()
        if not re.fullmatch(r"[A-Z]", letter):
            raise ArtLabelError(f"Appendix art needs one letter A–Z (got {no!r}).")
        return f"App {letter} - Art", f"Appendix {letter} Art"
    # PT
    if not n.isdigit() or int(n) == 0:
        raise ArtLabelError(f"Part art needs a part number, e.g. 1 (got {no!r}).")
    nn = n.zfill(2)
    return f"PT {nn} - Art", f"Part {nn} Art"


_LABEL_RE = [
    (re.compile(r"^book\s+0*0\s+-\s+art$", re.I), lambda m: ("Book", "")),
    (re.compile(r"^ch\s+(\d+)\s+-\s+art$", re.I), lambda m: ("CH", m.group(1).zfill(2))),
    (re.compile(r"^fm\s+-\s+art$", re.I), lambda m: ("FM", "")),
    (re.compile(r"^bm\s+-\s+art$", re.I), lambda m: ("BM", "")),
    (re.compile(r"^app\s+([a-z])\s+-\s+art$", re.I), lambda m: ("App", m.group(1).upper())),
    (re.compile(r"^pt\s+(\d+)\s+-\s+art$", re.I), lambda m: ("PT", m.group(1).zfill(2))),
]


def parse_art_label(label: str | None) -> tuple[str, str] | None:
    """(part, no) for an art chapter label made by art_label; None for anything else."""
    s = (label or "").strip()
    for rx, fn in _LABEL_RE:
        m = rx.match(s)
        if m:
            return fn(m)
    return None


def mail_chapter_name(label: str | None) -> str:
    """Chapter name shown in the MA Completed mail: "00" -> "Complete Book", "Book 00 - Art" -> "Book Art".

    Display only; the stored chapter names stay "00" / "Book 00 - Art"."""
    raw = (label or "").strip()
    if raw.isdigit() and int(raw) == 0:
        return "Complete Book"
    return "Book Art" if raw == "Book 00 - Art" else raw


def art_plan_summary(rows) -> str:
    """One line for the MA Completed email, e.g. "Art plan: 4 art chapters, 312 art (Book Art – 120)." ("" = no plan)."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    if not rows:
        return ""
    total = sum(int(r.get("art") or 0) for r in rows)
    book = next((r for r in rows if (r.get("label") or "") == "Book 00 - Art" or r.get("part") == "Book"), None)
    n = len(rows)
    line = f"Art plan: {n} art chapter{'s' if n != 1 else ''}, {total} art"
    if book is not None:
        line += f" (Book Art – {int(book.get('art') or 0)})"
    return line + "."


def art_batch_summary(rows) -> str:
    """One line for a later batch, e.g. "Art in this batch: Ch 61 - Art (18), Ch 70 - Art (15)." ("" = no art)."""
    rows = [r for r in (rows or []) if isinstance(r, dict) and r.get("label")]
    if not rows:
        return ""
    parts = [
        mail_chapter_name(r["label"]) + (f" ({int(r['art'])})" if r.get("art") is not None else "") for r in rows
    ]
    return "Art in this batch: " + ", ".join(parts) + "."


def art_summary_key(label: str | None) -> str | None:
    """Key used by the Book Map art summary: chapter numbers stay "NN" (Book 00 → "00"); FM/BM/App/PT use the label."""
    parsed = parse_art_label(label)
    if not parsed:
        return None
    part, no = parsed
    if part == "CH":
        return no
    if part == "Book":
        return "00"
    return art_label(part, no)[0]
