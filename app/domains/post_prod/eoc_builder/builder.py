"""Build an EOC chapter Word file from extracted questions + an answer key.

Output layout (validated by the EOC Question Validator)::

    1.<TAB>Stem
    A.<TAB>Option          (*B.<TAB>… for the key's answer)
    Shuffle: True          (only when the shuffle rules allow)
    Title: <first ~50–60 chars, whole words, '...' (no space before)>
    Learning Outcome: 1.1-1
    Reference: <prefix><CC>_<QQQ>
"""

from __future__ import annotations

import io
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Optional

import docx

from app.domains.post_prod.eoc_validator.fixer import make_title
from app.domains.post_prod.eoc_validator.parser import Option as VOption
from app.domains.post_prod.eoc_validator.parser import Question as VQuestion
from app.domains.post_prod.eoc_validator.rules import shuffle_decision

from .answer_key import AnswerKey, KeyEntry, KeySection
from .extract import Extracted, SrcQuestion
from .rtf_reader import Run

TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "eoc_template.docx")
QUESTION_STYLE = "e_list_n1_restart"
TAG_STYLE = "Normal"


@dataclass
class BuildOptions:
    """The EOC style. The defaults are the house style used by the endpoint;
    the other values are kept for tests and scripts only."""
    # "combined": one question; each item line ends with [[choice, *correct, …]].
    # "per_item": each matching item is its own multiple-choice question (shared options).
    matching: str = "combined"
    solution_prefix: bool = True    # short answers written as "Solution: …"
    # "auto": short-answer sections are left out when the chapter has objective
    # questions (MC / TF / matching / completion); "always": always built.
    short_answers: str = "auto"


@dataclass
class Answer:
    kind: str                 # MC | TF | ORDER | SA | COMP
    letter: str = ""          # MC / MATCH
    tf: str = ""              # "True" / "False"
    order: str = ""           # ORDER: "DEBFAC"
    text: str = ""            # SA: the model answer from the key; COMP: the blank's answer


@dataclass
class BuildLog:
    source: str
    key: Optional[str]
    output: str
    chapter: Optional[int]
    built: bool = False
    answers_included: bool = False  # False = built without * marks (count error / no key)
    source_count: int = 0          # assessment questions found in the source
    key_count: int = 0             # answers found in the key (Textbook sections)
    count_rows: list[dict] = field(default_factory=list)   # per-section comparison
    heading_errors: list[str] = field(default_factory=list)  # headings with no match in the key
    mapped_headings: list[str] = field(default_factory=list) # pairs made through the heading mapping
    error_report: Optional[str] = None                     # name of the error file in the ZIP
    questions: int = 0
    kinds: dict = field(default_factory=dict)
    skipped_open: int = 0
    skipped_sections: list[str] = field(default_factory=list)
    answered: int = 0
    missing_answers: list[int] = field(default_factory=list)      # question numbers with no '*'
    problems: list[str] = field(default_factory=list)             # key/source disagreements
    missing_lo: list[int] = field(default_factory=list)
    section_pairs: list[str] = field(default_factory=list)
    stray_lines: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ── text helpers ────────────────────────────────────────────────────────────

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = (s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
         .replace("–", "-").replace("—", "-").replace(" ", " "))
    s = re.sub(r"\s+", " ", s).strip().strip(".").strip()
    return s.lower()


def _similar(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    if a == b or a.startswith(b) or b.startswith(a):
        return True
    import difflib
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.9


# ── alignment of key entries to questions ───────────────────────────────────

QUESTION_KINDS = ("MC", "TF", "MATCH", "SA", "COMP")
OBJECTIVE_KINDS = ("MC", "TF", "MATCH", "COMP")
COMP_MAX_ANSWER = 80   # a completion answer is a word or phrase, not a paragraph


@dataclass
class SectionGroup:
    index: int                       # source section index (-1 = before any heading)
    name: str
    items: list[SrcQuestion]         # every numbered item in the section, in order

    @property
    def questions(self) -> list[SrcQuestion]:
        return [q for q in self.items if q.kind in QUESTION_KINDS]


@dataclass
class Plan:
    pairs: list[tuple[SectionGroup, Optional[KeySection]]]
    unused_key_sections: list[KeySection]
    excluded: list[SectionGroup]     # source sections the key does not cover (left out)
    by_name: bool
    mappings: dict[int, dict[int, KeyEntry]] = field(default_factory=dict)  # group index -> orig_number -> entry
    heading_errors: list[str] = field(default_factory=list)  # headings with no match in the key
    mapped: list[str] = field(default_factory=list)          # pairs made through the heading mapping
    sa_left_out: list[tuple[SectionGroup, KeySection]] = field(default_factory=list)  # short-answer sections dropped


def _all_groups(ex: Extracted) -> list[SectionGroup]:
    items = sorted(ex.questions + ex.skipped, key=lambda q: q.seq)
    groups: dict[int, SectionGroup] = {}
    for q in items:
        g = groups.get(q.section_index)
        if g is None:
            g = groups[q.section_index] = SectionGroup(q.section_index, q.section, [])
        g.items.append(q)
    return [groups[k] for k in sorted(groups)]


def _entry_fits(q: SrcQuestion, e: KeyEntry) -> int:
    """+1 consistent, 0 unknown, -1 contradicting."""
    if e.kind == "TF":
        if q.kind == "TF":
            return 1
        return 0 if q.kind == "OPEN" and not q.options else -1  # option-less item: may be T/F
    if e.kind in ("MC", "MATCH"):
        if q.kind == "TF":
            return -1
        opt = next((o for o in q.options if o.letter == e.letter), None)
        if opt is None:
            return -1
        if e.value:
            return 1 if _similar(opt.text, e.value) else -1
        return 0
    if e.kind in ("ORDER", "GROUPS"):
        return 1 if q.options else -1
    return 0 if q.kind == "OPEN" else -1  # TEXT entry


def _align(items: list[SrcQuestion], entries: list[KeyEntry]) -> dict[int, KeyEntry]:
    """Map item seq -> key entry, trying three alignments and keeping the one
    that agrees best with the source:

    A. key position == printed question number;
    B. the same, but a 'Matching:' label line in the key does not take a number;
    C. key answers in order, one per item (needed when one printed question
       holds several items, e.g. "2. … 1. item 2. item … A. option").
    """
    answers = [e for e in entries if e.kind != "LABEL"]
    by_pos = {e.position: e for e in answers}
    by_count = {i + 1: e for i, e in enumerate(answers)}
    numbers = [q.orig_number for q in items]
    unique = len(set(numbers)) == len(numbers)
    candidates = []
    if unique:
        candidates.append({q.seq: by_pos[q.orig_number] for q in items if q.orig_number in by_pos})
        candidates.append({q.seq: by_count[q.orig_number] for q in items if q.orig_number in by_count})
    candidates.append({q.seq: e for q, e in zip(items, answers)})
    by_seq = {q.seq: q for q in items}

    def score(mapping: dict[int, KeyEntry]) -> int:
        return sum(_entry_fits(by_seq[k], e) for k, e in mapping.items())

    return max(candidates, key=score)


def heading_key(name: str) -> str:
    """'Same words' form of a heading: case, spaces, punctuation and a leading
    'Textbook:' / 'Text:' label are ignored."""
    n = re.sub(r"^\s*(textbook|workbook|text)\s*:\s*", "", name or "", flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", n.lower())


def _is_assessment(g: SectionGroup) -> bool:
    """At least half of the section's numbered items are questions with options
    or True/False (open-ended activity sections are not)."""
    return bool(g.items) and len(g.questions) * 2 >= len(g.items)


def plan_sections(ex: Extracted, key: Optional[AnswerKey], heading_map: Optional[list[dict]] = None,
                  options: Optional[BuildOptions] = None) -> Plan:
    """Pair each question-file section with the answer-key section that has the
    same heading (same words), after applying the run's heading mapping.

    * A heading-less block of questions, or an assessment section whose heading
      has no match in the key, is a heading error: its questions are kept but get
      no answers, and the chapter is reported.
    * Open-ended sections without a match (e.g. Expand Your Learning) are left out.
    * Key sections nobody pairs with (lesson reviews, caption questions) are not used.

    The key also settles what the source can't: option-less items the key answers
    True/False become T/F questions. Questions are renumbered 1..N afterwards.
    Runs once per Extracted (the result is cached on it)."""
    cached = getattr(ex, "_plan", None)
    if cached is not None:
        return cached
    groups = _all_groups(ex)
    key_secs = [s for s in key.textbook_sections if s.has_answers] if key else []
    by_key: dict[str, KeySection] = {}
    for s in key_secs:
        by_key.setdefault(heading_key(s.name), s)
    mapping_in: dict[str, tuple[str, str]] = {}
    for pair in heading_map or []:
        src, dst = (pair.get("source") or "").strip(), (pair.get("key") or "").strip()
        if src and dst:
            mapping_in[heading_key(src)] = (dst, heading_key(dst))
    key_names = ", ".join(s.name for s in key_secs) or "no answer sections"

    plan = Plan([], [], [], True)
    used: set[int] = set()
    for g in groups:
        if g.index < 0:  # questions before any heading
            if g.questions:
                nums = [q.orig_number for q in g.questions]
                plan.heading_errors.append(
                    f"Questions {min(nums)}–{max(nums)} have no section heading — add the heading used in the answer key"
                    if len(nums) > 1 else f"Question {nums[0]} has no section heading — add the heading used in the answer key")
                plan.pairs.append((g, None))
            continue
        hk = heading_key(g.name)
        via_map = mapping_in.get(hk)
        target = via_map[1] if via_map else hk
        ks = by_key.get(target)
        if ks is not None and id(ks) not in used:
            used.add(id(ks))
            plan.pairs.append((g, ks))
            if via_map:
                plan.mapped.append(f"{g.name} → {ks.name}")
            continue
        if not _is_assessment(g):
            if g.questions:
                plan.excluded.append(g)
            for q in g.items:
                if q.kind != "OPEN":
                    q.kind = "EXCLUDED"
            continue
        if via_map:
            plan.heading_errors.append(
                f"Mapping “{g.name} = {via_map[0]}”: the answer key has no heading “{via_map[0]}” (key has: {key_names})")
        elif ks is not None:
            plan.heading_errors.append(f"Heading “{g.name}” appears twice — the key section is already used")
        else:
            plan.heading_errors.append(
                f"Heading “{g.name}” has no matching heading in the answer key (key has: {key_names})")
        plan.pairs.append((g, None))
    plan.unused_key_sections = [s for s in key_secs if id(s) not in used]

    for g, ks in plan.pairs:
        if ks is None:
            continue
        mapping = _align(g.items, ks.entries)
        # A key section answered with text (or one shared note) is a short-answer
        # section: every option-less item in it is a question, answered or not, so a
        # missing answer shows up in the count instead of the item being dropped.
        sa_section = ks.text_answers > 0 or (not ks.entries and bool(ks.note))
        for q in g.items:
            if q.kind != "OPEN" or q.options:
                continue
            e = mapping.get(q.seq)
            if e is not None and e.kind == "TF":
                q.kind = "TF"            # the key says True/False → T/F question
            elif e is not None and e.kind == "TEXT" and q.blanks and len(e.value) <= COMP_MAX_ANSWER:
                q.kind = "COMP"          # blank in the stem + a short text answer → completion
            elif sa_section:
                q.kind = "SA"            # short-answer question
        plan.mappings[g.index] = mapping

    # Short-answer sections are left out of a chapter that has objective questions
    # (e.g. Apply and Analyze / Critical Thinking next to Know and Understand).
    opts = options or BuildOptions()
    has_objective = any(q.kind in OBJECTIVE_KINDS for g, _ in plan.pairs for q in g.items)
    if opts.short_answers == "auto" and has_objective:
        kept = []
        for g, ks in plan.pairs:
            qs = g.questions
            if ks is not None and qs and all(q.kind == "SA" for q in qs):
                for q in qs:
                    q.kind = "EXCLUDED"
                plan.sa_left_out.append((g, ks))
            else:
                kept.append((g, ks))
        plan.pairs = kept

    every = sorted(ex.questions + ex.skipped, key=lambda q: q.seq)
    ex.questions = [q for q in every if q.kind in QUESTION_KINDS]
    ex.skipped = [q for q in every if q.kind in ("OPEN", "EXCLUDED")]
    for n, q in enumerate(ex.questions, 1):
        q.number = n
    ex._plan = plan
    return plan


def match_answers(ex: Extracted, key: Optional[AnswerKey], log: BuildLog,
                  heading_map: Optional[list[dict]] = None,
                  options: Optional[BuildOptions] = None) -> dict[int, Answer]:
    """Final question number -> Answer, logging every problem."""
    answers: dict[int, Answer] = {}
    if key is None:
        return answers
    plan = plan_sections(ex, key, heading_map, options)
    for g in plan.excluded:
        log.problems.append(f"Section “{g.name or '(untitled)'}” is not in the answer key — left out ({len(g.items)} item(s))")
    for g, ks in plan.pairs:
        if ks is None:
            continue  # heading error, reported by the caller
        mapping = plan.mappings.get(g.index, {})
        log.section_pairs.append(f"{g.name or '(untitled)'} ↔ {ks.name or '(untitled)'}")
        for q in g.questions:
            e = mapping.get(q.seq)
            where = f"Q{q.number} ({g.name or 'untitled'} #{q.orig_number})"
            if q.kind == "SA":
                if e is not None and e.kind == "TEXT":
                    answers[q.number] = Answer("SA", text=e.value)
                elif not ks.entries and ks.note:
                    answers[q.number] = Answer("SA", text=ks.note)
                else:
                    log.problems.append(f"{where}: no answer text in the key")
                continue
            if q.kind == "COMP":
                if e is not None and e.kind == "TEXT":
                    answers[q.number] = Answer("COMP", text=e.value)
                else:
                    log.problems.append(f"{where}: no answer for the blank in the key")
                continue
            if e is None:
                log.problems.append(f"{where}: no answer in the key")
                continue
            if _entry_fits(q, e) < 0:
                log.problems.append(f"{where}: key answer “{e.raw}” does not fit this question — left without *")
                continue
            if e.kind == "GROUPS":
                # categorize question ("1) B, C, F; 2) A, D, E"): no single * answer
                log.problems.append(f"{where}: key gives grouped answers “{e.raw}” — left without *, add the answer by hand")
                continue
            if q.kind == "TF":
                answers[q.number] = Answer("TF", tf=e.value)
            elif e.kind == "ORDER":
                answers[q.number] = Answer("ORDER", order=e.value)
            else:
                answers[q.number] = Answer("MC", letter=e.letter)
    for q in ex.questions:
        if q.lo_malformed:
            log.problems.append(f"Q{q.number}: Learning Outcome “{q.lo}” looks malformed in the source — kept as written")
        elif BROKEN_LO_RE.search(q.stem):
            log.problems.append(f"Q{q.number}: Learning Outcome looks broken in the source "
                                f"(“…{q.stem[-25:]}”) — check the question and its Learning Outcome by hand")
    return answers


# -- count check (before building) --------------------------------------------

ANSWER_KINDS = ("MC", "TF", "MATCH", "ORDER", "GROUPS")
# What is left of a Learning Outcome when part of it was lost: "( , 25.2-2)", "(25.2-1, )",
# or an LO-like "(10.2" that was not read as the Learning Outcome.
BROKEN_LO_RE = re.compile(r"\(\s*[,;]|[,;]\s*\)\s*$|\(\s*\d+\.\d+[\d.\-,;\s]*\)?\s*$")


def count_check(ex: Extracted, key: Optional[AnswerKey],
                heading_map: Optional[list[dict]] = None,
                options: Optional[BuildOptions] = None) -> tuple[bool, int, int, list[dict]]:
    """Headings must match the key, and the number of questions must equal the
    number of answers in the matching key sections. Building with answers only
    happens when both hold. Returns (ok, source_count, key_count, per-section rows)."""
    if key is None:
        return False, len(ex.questions), 0, []
    plan = plan_sections(ex, key, heading_map, options)
    rows = []
    for g, k in plan.pairs:
        s_n = len(g.questions)
        if k is None:
            k_n = 0
        elif not k.entries and k.note:
            k_n = s_n  # one shared note answers every item of the section
        else:
            k_n = k.answerable + k.text_answers
        rows.append({
            "source_section": g.name or "(no heading)",
            "key_section": (k.name or "(untitled)") if k else "— no matching heading in key —",
            "source_questions": s_n,
            "key_answers": k_n,
            "difference": s_n - k_n,
        })
    for g in plan.excluded:
        rows.append({
            "source_section": g.name or "(untitled)", "key_section": "— not in key (left out) —",
            "source_questions": len(g.items), "key_answers": 0, "difference": 0, "unused": True,
        })
    for g, k in plan.sa_left_out:
        rows.append({
            "source_section": g.name or "(untitled)",
            "key_section": f"{k.name or '(untitled)'} — short answer, left out",
            "source_questions": len(g.items), "key_answers": k.answerable + k.text_answers,
            "difference": 0, "unused": True,
        })
    for k in plan.unused_key_sections:  # lesson reviews etc.: listed, not counted
        rows.append({
            "source_section": "— not in source (not used) —", "key_section": k.name or "(untitled)",
            "source_questions": 0, "key_answers": k.answerable + k.text_answers, "difference": 0, "unused": True,
        })
    src_count = len(ex.questions)
    key_count = sum(r["key_answers"] for r in rows if not r.get("unused"))
    ok = (src_count > 0 and not plan.heading_errors
          and all(r["difference"] == 0 for r in rows) and src_count == key_count)
    return ok, src_count, key_count, rows


def _shade(cell, hex_fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def _table(doc, header: list[str], rows: list[list], widths_cm: list[float], red_rows: set[int] = frozenset()):
    from docx.shared import Cm, Pt

    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(9)
        _shade(cell, "E2E8F0")
    for r_i, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run("" if v is None else str(v))
            run.font.size = Pt(9)
            if r_i in red_rows:
                _shade(cells[i], "FDE2E1")
    for row in t.rows:
        for i, w in enumerate(widths_cm):
            row.cells[i].width = Cm(w)
    return t


def count_error_docx(ex: Extracted, key: Optional[AnswerKey], log: BuildLog) -> bytes:
    """Word error report for a chapter whose question count does not match the
    answer key (or that has no key): what was found, section by section, and the
    source questions next to the key answers so the gap is easy to find."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = sec.page_height, sec.page_width
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Cm(1.5))
    doc.styles["Normal"].font.size = Pt(10)

    h = doc.add_paragraph()
    title = ("EOC Builder — headings do not match the answer key" if log.heading_errors
             else "EOC Builder — question count does not match the answer key")
    r = h.add_run(title)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(15), RGBColor(0xB9, 0x1C, 0x1C)
    doc.add_paragraph(
        "The Word file for this chapter was built WITHOUT answers (no * marks), because the question file "
        "and the answer key do not line up (see below). Fix the source or the key — or add a heading mapping "
        "on the EOC Builder page — and build again, or add the * answers by hand."
    )
    if log.heading_errors:
        p = doc.add_paragraph()
        p.add_run("Heading problems").bold = True
        for he in log.heading_errors:
            doc.add_paragraph(he, style="List Bullet")
        if key is not None:
            heads = [s.name for s in key.textbook_sections if s.answerable]
            doc.add_paragraph("Headings with answers in this key: " + ("; ".join(heads) if heads else "none"))

    _table(doc, ["Item", "Value"], [
        ["Source file", log.source],
        ["Answer key", log.key or "— no answer key found for this chapter (matched by chapter number) —"],
        ["Output file (no answers)", log.output],
        ["Questions in source", log.source_count],
        ["Answers in key", log.key_count],
        ["Difference", log.source_count - log.key_count],
    ], [6, 18])

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run("Count by section").bold = True
    rows, red = [], set()
    for r_ in log.count_rows:
        diff = "not used" if r_.get("unused") else r_["difference"]
        if r_["difference"]:
            red.add(len(rows))
        rows.append([r_["source_section"], r_["key_section"], r_["source_questions"], r_["key_answers"], diff])
    if not rows:
        rows = [["(all questions)", "— no key —", log.source_count, 0, log.source_count]]
        red.add(0)
    _table(doc, ["Source section", "Key section", "Source questions", "Key answers", "Difference"], rows, [7, 8, 3.2, 3, 2.8], red)

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run("Side by side (section by section — rows shaded red have no partner)").bold = True
    pairs = plan_sections(ex, key).pairs if key is not None else [(g, None) for g in _all_groups(ex) if g.questions]
    rows, red, n = [], set(), 0
    for g, ks in pairs:
        src_rows = [(g.name or "(untitled)", q.orig_number, " ".join(q.stem.split())) for q in g.questions]
        key_rows = [(ks.name or "(untitled)", e.position, e.raw) for e in ks.entries if e.kind in ANSWER_KINDS] if ks else []
        for i in range(max(len(src_rows), len(key_rows))):
            a = src_rows[i] if i < len(src_rows) else ("", "", "")
            b = key_rows[i] if i < len(key_rows) else ("", "", "")
            n += 1
            if not a[2] or not b[2]:
                red.add(len(rows))
            rows.append([n, a[0], a[1], a[2], b[0], b[1], b[2]])
    _table(doc, ["#", "Source section", "Q#", "Source question", "Key section", "Key #", "Key answer"],
           rows, [0.9, 3.6, 1.1, 10.5, 3.6, 1.2, 4.2], red)

    for prob in log.problems:
        if prob.startswith(("Q", "Section", "No answer-key")):
            doc.add_paragraph(prob, style="List Bullet")

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ── docx writing ────────────────────────────────────────────────────────────

def _add_run(p, run: Run):
    r = p.add_run(run.text)
    if run.bold:
        r.bold = True
    if run.italic:
        r.italic = True
    if run.underline:
        r.underline = True
    if run.superscript:
        r.font.superscript = True
    if run.subscript:
        r.font.subscript = True
    return r


def _para(doc, style: str, runs: list[Run]):
    try:
        p = doc.add_paragraph(style=style)
    except KeyError:
        p = doc.add_paragraph()
    for run in runs:
        if run.text:
            _add_run(p, run)
    return p


def _title_runs(stem_runs: list[Run], title: str) -> list[Run]:
    """Title runs keep the stem's italics/bold when the title is a prefix of it."""
    ending = "..." if title.endswith("...") else ""
    body = title[: len(title) - len(ending)] if ending else title
    stem = "".join(r.text for r in stem_runs)
    if not stem.startswith(body):
        return [Run("Title: " + title)]
    out, left = [Run("Title: ")], len(body)
    for r in stem_runs:
        if left <= 0:
            break
        piece = r.text[:left]
        out.append(Run(piece, r.bold, r.italic, r.underline, r.superscript, r.subscript))
        left -= len(piece)
    if ending:
        out.append(Run(ending))
    return out


_ALT_SPLIT_RE = re.compile(r"\s+or\s+|\s*/\s*", re.I)


def _alternatives(text: str) -> str:
    """'cutting-plane or cutting plane' → 'cutting-plane, cutting plane'."""
    t = " ".join(text.split()).rstrip(".")
    return ", ".join(p.strip() for p in _ALT_SPLIT_RE.split(t) if p.strip())


def completion_fills(answer: str, blanks: int) -> tuple[list[str], bool]:
    """Text for each blank ([[…]] contents) and whether the key fits the blanks.
    One blank: the whole answer (alternatives joined with ', '). Several blanks:
    the key's parts separated by ';' (or ',') in order."""
    if blanks <= 1:
        return [_alternatives(answer)], True
    for sep in (";", ","):
        parts = [p.strip() for p in answer.split(sep) if p.strip()]
        if len(parts) == blanks:
            return [_alternatives(p) for p in parts], True
    return [_alternatives(answer)], False


def _fill_blanks(runs: list[Run], fills: list[str]) -> list[Run]:
    """Replace the stem's blanks, in order, with [[fill]] (unfilled blanks stay)."""
    from .extract import BLANK_RE

    out, k = [], 0
    for r in runs:
        def sub(m):
            nonlocal k
            if k >= len(fills):
                return m.group(0)
            k += 1
            return f"[[{fills[k - 1]}]]"
        out.append(Run(BLANK_RE.sub(sub, r.text), r.bold, r.italic, r.underline, r.superscript, r.subscript))
    return out


def _plain(runs: list[Run]) -> str:
    return " ".join("".join(r.text for r in runs).split())


def output_name(prefix: str, chapter: Optional[int], fallback_index: int) -> str:
    stem = re.sub(r"_(eoc|eol)$", "", prefix.strip(), flags=re.I) or "eoc"
    ch = chapter if chapter is not None else fallback_index
    return f"{stem}_tx_ch{ch:02d}.docx"


def build_docx(
    ex: Extracted,
    answers: dict[int, Answer],
    prefix: str,
    chapter: Optional[int],
    log: BuildLog,
    header_text: str = "",
    options: Optional[BuildOptions] = None,
) -> bytes:
    opts = options or BuildOptions()
    doc = docx.Document(TEMPLATE)
    if header_text:
        try:
            hp = doc.sections[0].header.paragraphs
            (hp[0] if hp else doc.sections[0].header.add_paragraph()).add_run(header_text)
        except Exception:
            pass
    ch = chapter if chapter is not None else 0
    kinds: dict[str, int] = {}
    out_n = 0  # output question number (a combined matching set takes one number)

    def tags(stem_runs: list[Run], lo: str, write_shuffle: bool) -> None:
        if write_shuffle:
            _para(doc, TAG_STYLE, [Run("Shuffle: True")])
        title = make_title(" ".join("".join(r.text for r in stem_runs).split()))
        _para(doc, TAG_STYLE, _title_runs(stem_runs, title))
        if not lo:
            log.missing_lo.append(out_n)
        _para(doc, TAG_STYLE, [Run(f"Learning Outcome: {lo}")])
        _para(doc, TAG_STYLE, [Run(f"Reference: {prefix}{ch:02d}_{out_n:03d}")])

    questions = ex.questions
    i = 0
    while i < len(questions):
        q = questions[i]
        if opts.matching == "combined" and q.kind == "MATCH" and q.set_id >= 0:
            # One question for the whole set: "A.<TAB>item [[choice, *correct, …]]".
            items = [q]
            while i + len(items) < len(questions) and questions[i + len(items)].set_id == q.set_id \
                    and questions[i + len(items)].kind == "MATCH":
                items.append(questions[i + len(items)])
            i += len(items)
            out_n += 1
            kinds["MATCH"] = kinds.get("MATCH", 0) + 1
            stem = q.set_instruction or q.instruction_runs or [Run("Match each item with the correct choice.")]
            _para(doc, QUESTION_STYLE, [Run(f"{out_n}.\t")] + stem)
            choices = [_plain(o.runs) for o in q.options]
            for k, item in enumerate(items):
                ans = answers.get(item.number)
                if ans is None:
                    log.missing_answers.append(out_n)
                else:
                    log.answered += 1
                marked = [("*" if ans and ans.kind == "MC" and o.letter == ans.letter else "") + c
                          for o, c in zip(item.options, choices)]
                letter = chr(ord("A") + k)
                lead = [Run(f"{letter}.\t")] + item.runs + ([Run(" ")] if item.stem else [])
                _para(doc, QUESTION_STYLE, lead + [Run("[[" + ", ".join(marked) + "]]")])
            los = []
            for item in items:
                for v in [x.strip() for x in item.lo.split(",") if x.strip()]:
                    if v not in los:
                        los.append(v)
            tags(stem, ", ".join(los), False)
            continue
        i += 1
        out_n += 1
        kinds[q.kind] = kinds.get(q.kind, 0) + 1
        ans = answers.get(q.number)
        if q.instruction_runs:  # matching set: the original question text as the instruction line
            _para(doc, TAG_STYLE, q.instruction_runs)

        if q.kind == "COMP":
            # Completion: the blank(s) carry the answer — "… called [[conflict resolution]]."
            stem_out = q.runs
            if ans and ans.text:
                fills, fits = completion_fills(ans.text, q.blanks)
                if not fits:
                    log.problems.append(
                        f"Q{out_n}: {q.blanks} blanks but the key answer “{ans.text}” does not split into "
                        f"{q.blanks} parts — the whole answer is in the first blank; check by hand")
                stem_out = _fill_blanks(q.runs, fills)
            _para(doc, QUESTION_STYLE, [Run(f"{out_n}.\t")] + stem_out)
        else:
            _para(doc, QUESTION_STYLE, [Run(f"{out_n}.\t")] + q.runs)

        if q.kind == "COMP":
            write_shuffle = False
        elif q.kind == "SA":
            # Short answer: the key's model answer as a plain paragraph, no Shuffle.
            if ans and ans.text:
                lead = "Solution: " if opts.solution_prefix else ""
                _para(doc, TAG_STYLE, [Run(lead + " ".join(ans.text.split()))])
            write_shuffle = False
        elif q.kind == "TF":
            for val in ("True", "False"):
                star = "*" if ans and ans.tf == val else ""
                _para(doc, QUESTION_STYLE, [Run(f"{star}{val}")])
            write_shuffle = False
        elif ans and ans.kind == "ORDER":
            texts = {o.letter: o for o in q.options}
            for pos, letter in enumerate(ans.order, 1):
                opt = texts.get(letter)
                _para(doc, QUESTION_STYLE, [Run(f"{pos}.\t{letter}.\t")] + (opt.runs if opt else [Run("?")]))
            write_shuffle = False
        else:
            for o in q.options:
                star = "*" if ans and ans.kind == "MC" and ans.letter == o.letter else ""
                _para(doc, QUESTION_STYLE, [Run(f"{star}{o.letter}.\t")] + o.runs)
            vq = VQuestion(q.number, q.stem, q.stem, 0, kind="MC",
                           options=[VOption(o.letter, o.text, False, o.text, 0) for o in q.options])
            should, _reason, review = shuffle_decision(vq)
            # Shuffle unless an exception applies (All/None/Both…, ordinals, years in
            # order → should is False). Numbers listed by size (review) are left
            # unshuffled; numbers in mixed order (should is None) shuffle normally.
            if should is None:
                write_shuffle = True
            else:
                write_shuffle = bool(should) and not review

        if ans is None:
            log.missing_answers.append(out_n)
        else:
            log.answered += 1
        tags(q.runs, q.lo, write_shuffle)

    log.questions = out_n
    log.kinds = kinds
    log.skipped_open = len(ex.skipped)
    log.skipped_sections = sorted({q.section for q in ex.skipped if q.section})
    log.stray_lines = ex.unmatched_lines[:20]

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
