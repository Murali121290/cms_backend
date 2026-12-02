"""Read answer-key files.

Primary format (one Word file per chapter, e.g. ``ch01_answerkey_final.docx``)::

    Chapter 1: The Television Production Industry        (Heading 1)
    Textbook: Know and Understand                         (Heading 2)
      1. B. Franklin D. Roosevelt                         (auto-numbered list item)
      2. False
      8. Matching:
      9. Daniel Tiger's Neighborhood (PBS), A. Educational
      ...
    Textbook: Apply and Analyze
      1. <free-text answer>
    Workbook: Vocabulary Review                           (ignored)

Also accepted: .pdf / .rtf / .txt keys with lines like ``1. B`` (several per
line allowed), grouped under section headings or numbered continuously.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Optional

CHAPTER_RE = re.compile(r"\b(?:chapter|ch\.?)\s*0*(\d+)\b", re.I)
FILE_CHAPTER_RE = re.compile(r"(?:^|[^a-z])ch(?:ap(?:ter)?)?[\s_\-.]*0*(\d+)", re.I)
# "False", "True.", "False (No matter how minor the injury may appear, report it …)"
TF_RE = re.compile(r"^\s*(true|false)\.?\s*(?:\(.*\)\s*\.?)?\s*$", re.I | re.S)
MC_RE = re.compile(r"^\s*([A-Z])[.)]\s*(.*?)\s*$", re.S)
LETTER_ONLY_RE = re.compile(r"^\s*([A-Z])\s*\.?\s*$")
# "Item text, A. Option" — the comma may sit inside a closing quote: “Title,” F. Option
MATCH_ITEM_RE = re.compile(r"^(.*\S)\s*,[”’\"']?\s*([A-Z])[.)]\s*(.+?)\s*$", re.S)
MATCH_LABEL_RE = re.compile(r"^\s*match(ing)?\s*:?\s*$", re.I)
NUMBERED_RE = re.compile(r"^\s*(\d+)[.)]\s+(.*\S)\s*$", re.S)
INLINE_ENTRY_RE = re.compile(r"(\d+)[.)]\s*(True|False|[A-Z])\b(?:[.)]\s*)?")


@dataclass
class KeyEntry:
    position: int          # 1-based position in the section (as numbered in the key)
    # MC | TF | MATCH | ORDER | LABEL | TEXT | GROUPS (sub-answers "1) B, C, F" / "2) A, D, E")
    kind: str
    letter: str = ""       # MC / MATCH: A–H
    value: str = ""        # TF: "True"/"False"; MC/MATCH: option text; TEXT: answer
    item: str = ""         # MATCH: the item text ("Daniel Tiger's Neighborhood (PBS)")
    raw: str = ""
    parts: list[str] = field(default_factory=list)  # GROUPS: the sub-answers as written


@dataclass
class KeySection:
    name: str
    is_workbook: bool
    entries: list[KeyEntry] = field(default_factory=list)
    note: str = ""  # un-numbered text under the heading, e.g. "Student answers will vary…"

    @property
    def answerable(self) -> int:
        return sum(1 for e in self.entries if e.kind in ("MC", "TF", "MATCH", "ORDER", "GROUPS"))

    @property
    def text_answers(self) -> int:
        """Free-text (short-answer) answers."""
        return sum(1 for e in self.entries if e.kind == "TEXT")

    @property
    def has_answers(self) -> bool:
        return bool(self.answerable or self.text_answers or self.note)


@dataclass
class AnswerKey:
    filename: str
    chapter: Optional[int]
    sections: list[KeySection]
    unreadable: list[str] = field(default_factory=list)
    chapter_title: str = ""   # e.g. "Chapter 1: Learning About Children" (used for the page header)

    @property
    def textbook_sections(self) -> list[KeySection]:
        return [s for s in self.sections if not s.is_workbook]


def chapter_from_name(name: str) -> Optional[int]:
    m = FILE_CHAPTER_RE.search(name)
    return int(m.group(1)) if m else None


ORDER_SEQ_RE = re.compile(r"^\s*([A-H])(?:\s*[,;\-–]\s*[A-H]){2,}\s*\.?\s*$")


def classify(text: str, position: int) -> KeyEntry:
    t = text.strip()
    if MATCH_LABEL_RE.match(t):
        return KeyEntry(position, "LABEL", raw=t)
    if ORDER_SEQ_RE.match(t):
        # ordering question: "D, E, B, F, A, C" → value "DEBFAC"
        return KeyEntry(position, "ORDER", value="".join(re.findall(r"[A-H]", t)), raw=t)
    m = TF_RE.match(t)
    if m:
        return KeyEntry(position, "TF", value=m.group(1).capitalize(), raw=t)
    m = LETTER_ONLY_RE.match(t)
    if m:
        return KeyEntry(position, "MC", letter=m.group(1).upper(), raw=t)
    m = MC_RE.match(t)
    if m and len(t) >= 2 and t[1] in ".)":
        # "B. Franklin D. Roosevelt" — letter + option text
        return KeyEntry(position, "MC", letter=m.group(1).upper(), value=m.group(2), raw=t)
    m = MATCH_ITEM_RE.match(t)
    if m:
        return KeyEntry(position, "MATCH", letter=m.group(2).upper(), value=m.group(3), item=m.group(1), raw=t)
    return KeyEntry(position, "TEXT", value=t, raw=t)


def _is_workbook(name: str) -> bool:
    return name.strip().lower().startswith("workbook")


STYLE_LEVEL_RE = re.compile(r"(\d+)\s*$")


def _list_level(style: str, pPr) -> int:
    """1 = top-level list item; 2+ = nested ("list_n2", "List Number 2", or a deeper indent level)."""
    ilvl = 0
    if pPr is not None and pPr.numPr is not None and pPr.numPr.ilvl is not None and pPr.numPr.ilvl.val is not None:
        ilvl = int(pPr.numPr.ilvl.val)
    m = STYLE_LEVEL_RE.search(style) if style.startswith("list") else None
    return ilvl + (int(m.group(1)) if m else 1)


def _add_sub_answer(cur: KeySection, text: str, placeholder: bool) -> None:
    """A nested list item belongs to the item above it. An empty parent ("2." with
    "1) B, C, F" / "2) A, D, E" under it) becomes one GROUPS entry; under a text
    answer the line is added to the text; under MC / TF it is an explanation."""
    last = cur.entries[-1] if cur.entries else None
    if placeholder or last is None:
        cur.entries.append(KeyEntry(len(cur.entries) + 1, "GROUPS", parts=[text]))
    elif last.kind == "GROUPS":
        last.parts.append(text)
    elif last.kind == "TEXT":
        last.value = last.raw = f"{last.value} {text}"
    if cur.entries and cur.entries[-1].kind == "GROUPS":
        g = cur.entries[-1]
        g.value = g.raw = "; ".join(f"{i}) {t}" for i, t in enumerate(g.parts, 1))


def _expand_single_sub_answers(sections: list[KeySection]) -> None:
    """Sub-answers that are each one answer ("1) B", "2) D", … under an empty "2.")
    belong to the items of one matching set: keep them as separate entries.
    Only sub-answers with several letters ("1) B, C, F") stay one GROUPS entry."""
    for s in sections:
        if not any(e.kind == "GROUPS" for e in s.entries):
            continue
        out: list[KeyEntry] = []
        for e in s.entries:
            subs = [classify(t, 0) for t in e.parts] if e.kind == "GROUPS" else []
            if subs and all(x.kind in ("MC", "TF") for x in subs):
                out.extend(subs)
            else:
                out.append(e)
        for i, e in enumerate(out, 1):
            e.position = i
        s.entries = out


def _read_docx_key(data: bytes, filename: str) -> AnswerKey:
    import docx

    d = docx.Document(io.BytesIO(data))
    chapter = chapter_from_name(filename)
    chapter_title = ""
    sections: list[KeySection] = []
    cur: Optional[KeySection] = None
    unreadable: list[str] = []
    base_level = 0          # list level of the section's answers
    empty_item = False      # an empty top-level list item ("2.") waiting for sub-answers
    for p in d.paragraphs:
        text = p.text.strip()
        style = (p.style.name or "").lower() if p.style is not None else ""
        pPr = p._p.pPr
        is_list = (pPr is not None and pPr.numPr is not None) or style.startswith("list")
        if is_list and cur is not None:
            level = _list_level(style, pPr)
            if not text:
                if level <= (base_level or level):
                    empty_item = True
                continue
            if base_level and level > base_level:
                _add_sub_answer(cur, text, empty_item)
                empty_item = False
                continue
            base_level = base_level or level
            empty_item = False
        if not text:
            continue
        if style.startswith("heading 1") or (not is_list and CHAPTER_RE.match(text) and cur is None):
            m = CHAPTER_RE.search(text)
            if m and chapter is None:
                chapter = int(m.group(1))
            if not chapter_title and CHAPTER_RE.match(text):
                chapter_title = text
            continue
        if style.startswith("heading") and not is_list:
            cur = KeySection(text, _is_workbook(text))
            sections.append(cur)
            base_level, empty_item = 0, False
            continue
        if is_list:
            if cur is None:
                cur = KeySection("", False)
                sections.append(cur)
            nm = NUMBERED_RE.match(text)  # typed number (not auto-numbering)
            body = nm.group(2) if nm else text
            cur.entries.append(classify(body, len(cur.entries) + 1))
            continue
        nm = NUMBERED_RE.match(text)
        if nm and cur is not None:
            cur.entries.append(classify(nm.group(2), int(nm.group(1))))
            continue
        # Un-numbered text under a heading, e.g. "Student answers will vary. Evaluate
        # each answer individually." — the shared answer for every item of the section.
        if cur is not None and not cur.note:
            cur.note = text
    _expand_single_sub_answers(sections)
    return AnswerKey(filename, chapter, sections, unreadable, chapter_title)


def _read_text_key(text: str, filename: str) -> AnswerKey:
    chapter = chapter_from_name(filename)
    sections: list[KeySection] = []
    cur: Optional[KeySection] = None
    unreadable: list[str] = []
    for line in text.splitlines():
        t = line.strip()
        if not t:
            continue
        cm = CHAPTER_RE.match(t)
        if cm and not INLINE_ENTRY_RE.search(t):
            if chapter is None:
                chapter = int(cm.group(1))
            continue
        hits = list(INLINE_ENTRY_RE.finditer(t))
        nm = NUMBERED_RE.match(t)
        if len(hits) >= 2 or (hits and hits[0].end() >= len(t.rstrip(". "))):
            if cur is None:
                cur = KeySection("", False)
                sections.append(cur)
            for h in hits:
                cur.entries.append(classify(h.group(2), int(h.group(1))))
            continue
        if nm:
            if cur is None:
                cur = KeySection("", False)
                sections.append(cur)
            cur.entries.append(classify(nm.group(2), int(nm.group(1))))
            continue
        if len(t) <= 80 and not t.endswith((".", ",")):
            cur = KeySection(t, _is_workbook(t))
            sections.append(cur)
            continue
        unreadable.append(t)
    return AnswerKey(filename, chapter, sections, unreadable)


def read_answer_key(data: bytes, filename: str) -> AnswerKey:
    low = filename.lower()
    if low.endswith(".docx"):
        return _read_docx_key(data, filename)
    if low.endswith(".pdf"):
        import fitz  # PyMuPDF

        with fitz.open(stream=data, filetype="pdf") as doc:
            text = "\n".join(page.get_text() for page in doc)
        return _read_text_key(text, filename)
    if low.endswith(".rtf"):
        from .rtf_reader import read_rtf

        text = "\n".join(p.text for p in read_rtf(data))
        return _read_text_key(text, filename)
    return _read_text_key(data.decode("utf-8", errors="replace"), filename)
