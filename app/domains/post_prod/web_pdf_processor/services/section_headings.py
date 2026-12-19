"""
Single source of truth for the heading text that identifies book sections
(TOC, endnotes, references, index, glossary), plus automatic detection of the
page ranges each section occupies.

All page numbers returned by `detect_sections` are 1-based (same as the UI).
"""
import re
from typing import Optional

import fitz

# Heading words per section (matched case-insensitively, whole line).
SECTION_HEADINGS: dict[str, list[str]] = {
    "toc": [
        r"table\s+of\s+contents", r"brief\s+contents", r"detailed\s+contents",
        r"contents\s+in\s+brief", r"contents",
    ],
    "endnotes": [
        r"notes\s+and\s+references", r"chapter\s+notes", r"endnotes?", r"notes",
    ],
    "references": [
        r"references?", r"bibliography", r"works\s+cited", r"literature\s+cited",
        r"sources", r"further\s+reading", r"suggested\s+readings?",
    ],
    "index": [
        r"subject\s+index", r"author\s+index", r"name\s+index", r"general\s+index", r"index",
    ],
    "glossary": [
        r"glossary\s+of\s+terms", r"glossary", r"key\s+terms", r"definitions",
    ],
}


# ── user-added heading names (saved from the UI, shared across projects) ──────

CUSTOM_SECTION_KEYS = ("toc", "endnotes", "references", "index", "glossary")
_custom_cache: dict = {"mtime": None, "data": {}}


def custom_headings_path() -> str:
    import os
    from app.core.config import get_settings
    base = os.path.join(get_settings().UPLOAD_FOLDER, "post_prod", "web_pdf")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "custom_section_headings.json")


def _clean_names(names) -> list[str]:
    out, seen = [], set()
    for n in names or []:
        n = re.sub(r"\s+", " ", str(n)).strip().strip(":").strip()
        if n and len(n) <= 60 and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


def load_custom_headings() -> dict[str, list[str]]:
    """{section: [names]} added by users; re-read only when the file changes."""
    import json, os
    try:
        path = custom_headings_path()
        mtime = os.path.getmtime(path) if os.path.exists(path) else None
    except Exception:
        return {k: [] for k in CUSTOM_SECTION_KEYS}
    if mtime != _custom_cache["mtime"]:
        data = {}
        if mtime is not None:
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = {k: _clean_names(raw.get(k)) for k in CUSTOM_SECTION_KEYS}
            except Exception:
                data = {}
        _custom_cache.update(mtime=mtime, data=data)
        _compiled.clear()
    return {k: list(_custom_cache["data"].get(k, [])) for k in CUSTOM_SECTION_KEYS}


def save_custom_headings(data: dict) -> dict[str, list[str]]:
    import json
    cleaned = {k: _clean_names((data or {}).get(k)) for k in CUSTOM_SECTION_KEYS}
    with open(custom_headings_path(), "w", encoding="utf-8") as f:
        json.dump(cleaned, f, indent=2)
    load_custom_headings()
    return cleaned


# ── structure words: which TOC label words mean which level ────────────────────
# group   = top divider that holds chapters (like Part / Unit)       -> level 1, chapters nest under it
# chapter = a chapter (like Chapter)                                  -> chapter level
# sub     = a division inside a chapter (like Lesson)                 -> one level below its chapter
STRUCTURE_RANKS = ("group", "chapter", "sub")
BUILTIN_STRUCTURE_WORDS = {"group": ["Part", "Section", "Unit", "Module"], "chapter": ["Chapter"], "sub": []}
_struct_cache: dict = {"mtime": None, "data": {}}


def custom_structure_path() -> str:
    import os
    return os.path.join(os.path.dirname(custom_headings_path()), "custom_structure_words.json")


def load_structure_words() -> dict[str, list[str]]:
    import json, os
    try:
        path = custom_structure_path()
        mtime = os.path.getmtime(path) if os.path.exists(path) else None
    except Exception:
        return {k: [] for k in STRUCTURE_RANKS}
    if mtime != _struct_cache["mtime"]:
        data = {}
        if mtime is not None:
            try:
                with open(path, encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = {k: _clean_names(raw.get(k)) for k in STRUCTURE_RANKS}
            except Exception:
                data = {}
        _struct_cache.update(mtime=mtime, data=data)
    return {k: list(_struct_cache["data"].get(k, [])) for k in STRUCTURE_RANKS}


def save_structure_words(data: dict) -> dict[str, list[str]]:
    import json
    cleaned = {k: _clean_names((data or {}).get(k)) for k in STRUCTURE_RANKS}
    # A word belongs to one rank only: the latest rank given wins.
    seen = set()
    for k in reversed(STRUCTURE_RANKS):
        cleaned[k] = [w for w in cleaned[k] if w.lower() not in seen]
        seen |= {w.lower() for w in cleaned[k]}
    with open(custom_structure_path(), "w", encoding="utf-8") as f:
        json.dump(cleaned, f, indent=2)
    load_structure_words()
    return cleaned


def structure_word_regex(rank: str) -> Optional[str]:
    """User-added words of a rank followed by a number/roman/letter, e.g. r'(?:Block|Theme)\\s+(?:\\d+...)'.
    None when no words were added."""
    words = load_structure_words().get(rank, [])
    if not words:
        return None
    alt = "|".join(r"\s+".join(re.escape(w) for w in n.split()) for n in words)
    return r"(?:" + alt + r")\s+(?:\d{1,3}(?:[\.\-]\d+)*|[IVXLCDM]+|[A-Z])\b"


def structure_rank(title: str) -> Optional[str]:
    """'group' / 'chapter' / 'sub' when the title starts with a user-added structure word."""
    t = (title or "").strip()
    for rank in STRUCTURE_RANKS:
        rx = structure_word_regex(rank)
        if rx and re.match(r"^" + rx, t, re.IGNORECASE):
            return rank
    return None


def builtin_heading_names() -> dict[str, list[str]]:
    """Built-in heading patterns as readable text (e.g. r'table\\s+of\\s+contents' -> 'Table Of Contents')."""
    def pretty(p: str) -> str:
        t = re.sub(r"\\s[+*]", " ", p)
        t = re.sub(r"(\w)\?", r"\1", t)  # 'references?' -> 'references'
        return t.replace("\\", "").title()
    return {k: [pretty(p) for p in v] for k, v in SECTION_HEADINGS.items()}


def _custom_patterns(section: str) -> list[str]:
    # Plain text from users: escape it, let any whitespace match.
    return [r"\s+".join(re.escape(w) for w in n.split()) for n in load_custom_headings().get(section, [])]


def heading_alternation(*sections: str) -> str:
    """Regex alternation (no anchors) of the heading words of the given sections."""
    parts: list[str] = []
    for s in sections:
        parts.extend(_custom_patterns(s))
        parts.extend(SECTION_HEADINGS[s])
    return "(?:" + "|".join(parts) + ")"


# No trailing "." allowed: a body line like "notes." is a sentence end, not a heading.
def numbered_notes_alternation() -> str:
    """Headings that hold numbered note/reference lists (excludes unnumbered reading lists)."""
    keep = [p for p in SECTION_HEADINGS["references"]
            if not re.search(r"sources|further|suggested", p)]
    custom = _custom_patterns("endnotes") + _custom_patterns("references")
    return "(?:" + "|".join(custom + SECTION_HEADINGS["endnotes"] + keep) + ")"


def endnote_heading_alternation() -> str:
    """Notes / Endnotes / References plus any user-added notes or references names."""
    custom = _custom_patterns("endnotes") + _custom_patterns("references")
    return "(?:" + "|".join(custom + [r"Notes?", r"Endnotes?", r"References?"]) + ")"


_compiled: dict = {}


def _patterns(bookmark: bool) -> dict:
    load_custom_headings()  # clears the cache when the saved names change
    key = "bm" if bookmark else "exact"
    if key not in _compiled:
        if bookmark:
            # Bookmark titles may carry a number/prefix ("12 References", "Index of Names" is NOT matched)
            _compiled[key] = {
                s: re.compile(r"^\s*(?:[\divxlcdm]+[\.\s]+)?" + heading_alternation(s) + r"\s*[:.]?\s*$", re.IGNORECASE)
                for s in SECTION_HEADINGS
            }
        else:
            _compiled[key] = {s: re.compile(r"^\s*" + heading_alternation(s) + r"\s*:?\s*$", re.IGNORECASE)
                              for s in SECTION_HEADINGS}
    return _compiled[key]


_ORDER = ("toc", "glossary", "index", "endnotes", "references")


def match_section_heading(text: str, bookmark: bool = False) -> Optional[str]:
    """Return the section key whose heading equals `text` (whole line), else None."""
    t = (text or "").replace("\xa0", " ").strip()
    if not t or len(t) > 60:
        return None
    pats = _patterns(bookmark)
    for s in _ORDER:
        if pats[s].match(t):
            return s
    return None


# ── detection ──────────────────────────────────────────────────────────────

_PAGE_NUM_RE = re.compile(r"^(?:\d{1,4}|[ivxlcdm]{1,7})$", re.IGNORECASE)
_TOC_LINE_RE = re.compile(r"(?:\.{2,}|\s)\s*(?:\d{1,4}|[ivxlcdm]{1,7})\s*$", re.IGNORECASE)
_NUMBERED_ENTRY_RE = re.compile(r"^\s*\[?\d{1,4}[\.\)\]]\s+\S")


def _page_lines(page: fitz.Page) -> list[str]:
    lines = []
    for ln in page.get_text("text").splitlines():
        ln = re.sub(r"\s+", " ", ln.replace("\xad", "")).strip()
        if ln:
            lines.append(ln)
    return lines


def _top_heading(lines: list[str]) -> tuple[Optional[str], str]:
    """Section heading among the first few lines (skips page numbers/running heads)."""
    for ln in lines[:6]:
        if _PAGE_NUM_RE.match(ln) or not ln[:1].isupper():
            continue
        s = match_section_heading(ln)
        if s:
            return s, ln
    return None, ""


def _range(a: int, b: int) -> str:
    return f"{a}" if a == b else f"{a}-{b}"


def page_labels(doc) -> list[str]:
    """Printed page label for every page (e.g. 'ix', '23'); falls back to the PDF page number."""
    out = []
    for i in range(len(doc)):
        try:
            lbl = (doc[i].get_label() or "").strip()
        except Exception:
            lbl = ""
        out.append(lbl or str(i + 1))
    return out


def range_to_labels(range_str: str, labels: list[str]) -> str:
    """'33-36' (1-based PDF pages) -> printed labels, e.g. '23-26' or 'ix-xi'."""
    m = re.match(r"^\s*(\d+)(?:\s*[-–]\s*(\d+))?\s*$", range_str or "")
    if not m or not labels:
        return range_str
    n = len(labels)
    a = max(1, min(n, int(m.group(1))))
    b = max(1, min(n, int(m.group(2) or a)))
    la, lb = labels[a - 1], labels[b - 1]
    return la if a == b else f"{la}-{lb}"


def labels_to_range(range_str: str, labels: list[str]) -> str:
    """Inverse of range_to_labels: 'ix-xi' / '23-26' (printed labels) -> 1-based PDF pages.
    A value that is not a printed label is taken as a PDF page number."""
    s = (range_str or "").strip()
    if not s:
        return s
    parts = [p.strip() for p in re.split(r"\s*[–-]\s*", s, maxsplit=1)]
    lowered = [l.lower() for l in labels]

    def resolve(tok: str, start_from: int = 0) -> int | None:
        t = tok.lower()
        for i in range(start_from, len(lowered)):
            if lowered[i] == t:
                return i + 1
        if t in lowered:
            return lowered.index(t) + 1
        return int(tok) if tok.isdigit() else None

    a = resolve(parts[0])
    if a is None:
        return s
    if len(parts) == 1 or not parts[1]:
        return str(a)
    b = resolve(parts[1], a - 1)
    if b is None:
        return s
    return f"{a}-{b}" if b >= a else f"{b}-{a}"


def _labelize_sections(result: dict, labels: list[str]) -> dict:
    """Show printed page labels instead of PDF page numbers in detected ranges."""
    for items in result.get("sections", {}).values():
        for it in items:
            for k in ("field_range", "target_range"):
                if k in it:
                    it[k] = range_to_labels(it[k], labels)
            it["label"] = re.sub(
                r"— p\.(\d+)$",
                lambda m: f"— p.{labels[int(m.group(1)) - 1]}" if 0 < int(m.group(1)) <= len(labels) else m.group(0),
                it.get("label", ""),
            )
    return result


def detect_sections(pdf_path: str) -> dict:
    """Detected section ranges, expressed in printed page labels (as shown in the viewer)."""
    res = _detect_sections_pdf_pages(pdf_path)
    with fitz.open(pdf_path) as doc:
        labels = page_labels(doc)
    return _labelize_sections(res, labels)


def _detect_sections_pdf_pages(pdf_path: str) -> dict:
    """
    Find TOC, endnotes/references, index and glossary pages.

    Returns {"total_pages": N, "sections": {key: [ {label, heading, field_range,
    target_range, source} ... ]}} with 1-based page ranges.
    """
    doc = fitz.open(pdf_path)
    try:
        n = len(doc)
        lines_by_page = [_page_lines(doc[i]) for i in range(n)]
        bookmarks = doc.get_toc(simple=True)  # [lvl, title, page(1-based)]
    finally:
        doc.close()

    # 1) Section starts: bookmarks first, then page-top headings.
    starts: dict[int, tuple[str, str, str]] = {}  # page_idx -> (section, heading, source)
    for lvl, title, pg in bookmarks:
        s = match_section_heading(title, bookmark=True)
        if s and 1 <= pg <= n and (pg - 1) not in starts:
            starts[pg - 1] = (s, title.strip(), "bookmark")
    continued: dict[int, str] = {}  # page_idx -> section it continues (running heads)
    for i, lines in enumerate(lines_by_page):
        if i in starts:
            continue
        s, h = _top_heading(lines)
        if s:
            # "Contents" heading must look like a TOC (lines ending in page numbers)
            if s == "toc" and sum(1 for l in lines if _TOC_LINE_RE.search(l)) < 3:
                continue
            # Running head repeating the open section ("INDEX" on every index page)
            if continued.get(i - 1) == s or (i - 1 in starts and starts[i - 1][0] == s):
                continued[i] = s
                continue
            starts[i] = (s, h, "heading")

    # Mid-page per-chapter reference/notes headings (e.g. "REFERENCES" after body text)
    mid: dict[int, tuple[str, str]] = {}
    for i, lines in enumerate(lines_by_page):
        if i in starts:
            continue
        for ln in lines[6:]:
            if not ln[:1].isupper():  # headings are Title/UPPER case; skip body words
                continue
            s = match_section_heading(ln)
            if s in ("endnotes", "references"):
                mid[i] = (s, ln)
                break

    # Chapter boundaries (bookmark pages), used for per-chapter scopes
    chapter_pages = sorted({pg - 1 for lvl, title, pg in bookmarks
                            if 1 <= pg <= n and not match_section_heading(title, bookmark=True)})

    # Merge repeated running heads of one section (e.g. "Contents" on every other
    # TOC page): same kind as the previous start, nothing else started in between,
    # no chapter bookmark in between, and close by.
    prev_i = None
    for i in sorted(starts):
        s, h, src = starts[i]
        if prev_i is not None and src == "heading" and starts[prev_i][0] == s and \
                i - prev_i <= 30 and not any(prev_i < p <= i for p in chapter_pages):
            del starts[i]
            continue
        prev_i = i

    # A notes/references start that still has chapters after it is a per-chapter
    # list (not a back-matter section): treat it like a mid-page heading.
    for i in list(starts):
        s, h, src = starts[i]
        if s in ("endnotes", "references") and any(p > i for p in chapter_pages):
            del starts[i]
            mid[i] = (s, h)

    def section_end(start: int, kind: str) -> int:
        """Last page of a section that starts at `start` (0-based, inclusive)."""
        end = start
        for j in range(start + 1, n):
            if j in starts or j in mid:
                break
            if j in chapter_pages and kind != "toc":
                break
            lines = lines_by_page[j]
            if kind == "toc":
                if sum(1 for l in lines if _TOC_LINE_RE.search(l)) < 3:
                    break
            elif kind in ("endnotes", "references"):
                if sum(1 for l in lines if _NUMBERED_ENTRY_RE.match(l)) < 2 and \
                        not any(re.search(r"\(\d{4}\)|\b(?:19|20)\d{2}\b", l) for l in lines[:10]):
                    break
            end = j
        return end

    sections: dict[str, list[dict]] = {k: [] for k in ("toc", "endnotes", "index", "glossary")}

    first_body = None
    toc_end = -1
    for i in sorted(starts):
        s, h, src = starts[i]
        if s == "toc":
            e = section_end(i, "toc")
            toc_end = max(toc_end, e)
            sections["toc"].append({"label": h, "heading": h, "source": src,
                                    "_field": (i, e)})
    # body = first chapter bookmark after the TOC, else page after the TOC
    after_toc = [p for p in chapter_pages if p > toc_end]
    first_body = after_toc[0] if after_toc else toc_end + 1
    back_starts = sorted(i for i, (s, _, _) in starts.items() if s in ("index", "glossary") and i > first_body)
    book_ref_starts = sorted(i for i, (s, _, _) in starts.items() if s in ("endnotes", "references") and i > first_body)
    body_end = min(back_starts + book_ref_starts + [n]) - 1

    for item in sections["toc"]:
        a, b = item.pop("_field")
        item["field_range"] = _range(a + 1, b + 1)
        item["target_range"] = _range(first_body + 1, n)

    # 2) Endnotes / References
    prev_end = first_body - 1
    ref_blocks = sorted([(i, starts[i][0], starts[i][1], starts[i][2]) for i in book_ref_starts] +
                        [(i, s, h, "heading") for i, (s, h) in mid.items() if i >= first_body])
    for idx, (i, s, h, src) in enumerate(ref_blocks):
        e = section_end(i, s)
        if i in starts:  # whole-book (back matter) notes section
            # field: body before it, unless per-chapter blocks already consumed it
            f_a = prev_end + 1 if prev_end + 1 < i else first_body
            field = (f_a, i - 1 if i - 1 >= f_a else i)
        else:  # per-chapter: page after the previous list (chapter start) .. heading page
            field = (min(prev_end + 1, i), i)
        prev_end = e
        sections["endnotes"].append({
            "label": f"{h} — p.{i + 1}",
            "heading": h, "source": src,
            "field_range": _range(field[0] + 1, field[1] + 1),
            "target_range": _range(i + 1, e + 1),
        })

    # 3) Index / Glossary
    for i in back_starts:
        s, h, src = starts[i]
        e = section_end(i, s)
        if s == "index":
            sections["index"].append({"label": f"{h} — p.{i + 1}", "heading": h, "source": src,
                                      "field_range": _range(i + 1, e + 1),
                                      "target_range": _range(first_body + 1, max(first_body, i - 1) + 1)})
        else:
            sections["glossary"].append({"label": f"{h} — p.{i + 1}", "heading": h, "source": src,
                                         "field_range": _range(first_body + 1, max(first_body, i - 1) + 1),
                                         "target_range": _range(i + 1, e + 1)})

    sections["crossref"] = [{"label": "Body", "heading": "", "source": "computed",
                             "field_range": _range(first_body + 1, body_end + 1),
                             "target_range": _range(first_body + 1, body_end + 1)}]
    return {"total_pages": n, "sections": sections}
