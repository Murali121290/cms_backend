"""Find the assessment questions in a previous-edition chapter.

Recognised layout (Word / RTF end-of-chapter review):

    Review Your Knowledge                 <- section heading
    \\t1.\\tStem text ... (1.1-1)            <- question, Learning Outcome in brackets
    A.\\tOption                             <- options A–H
    ...
    Apply Your Knowledge
    \\t1.\\tScenario ... (1.2-1, 1.2-2)
    ...
    Expand Your Learning                  <- open-ended items (no options) are skipped

Question kinds built: MC (options A–H), TF ("True or False?" stems), MATCH
(a run of numbered items with no options followed by one shared option list).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .rtf_reader import Para, Run

Q_RE = re.compile(r"^\s*(\d+)[.)]\s+(.*\S)\s*$", re.S)
OPT_RE = re.compile(r"^\s*\*?\s*([A-Z])[.)]\s+(.*\S)\s*$", re.S)
# Learning Outcome in trailing brackets: "(1.1-1)", "(1.2-1, 1.2-2)". The loose form
# also catches typos such as "(3.1-.3)" so they are kept as written and flagged.
LO_RE = re.compile(r"\s*\((\d+(?:\.\d+)+(?:-\d+)?(?:\s*[,;]\s*\d+(?:\.\d+)+(?:-\d+)?)*)\)\s*$")
LO_LOOSE_RE = re.compile(r"\s*\((\d+\.[\d.\-,;\s]*\d)\)\s*$")
TF_PREFIX_RE = re.compile(r"^\s*True\s*(?:or|/)\s*False\s*[?.:]?\s*", re.I)
MATCH_INSTR_RE = re.compile(r"^\s*(match|matching)\b", re.I)
# An option that only lists statement numbers: "1, 2, 4", "1 and 4", "2 & 3", "All of them" excluded.
COMBO_OPTION_RE = re.compile(r"^\s*\d+(?:\s*(?:,|and|&|or)\s*\d+)+\s*\.?\s*$", re.I)
# Lines of an already-converted EOC draft (Title/LO/Reference/Shuffle tags, True/False lines).
META_RE = re.compile(r"^\s*(Title|Learning\s*Outcome|Reference|Shuffle)\s*:\s*(.*?)\s*$", re.I)
TF_LINE_RE = re.compile(r"^\s*\*?\s*(True|False)\s*$", re.I)
# A fill-in blank in a stem: "_____" (three or more underscores).
BLANK_RE = re.compile(r"_{3,}")


@dataclass
class SrcOption:
    letter: str
    runs: list[Run]

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs).strip()


@dataclass
class SrcQuestion:
    section: str
    section_index: int
    orig_number: int           # number as printed in the source section
    runs: list[Run]            # stem runs (number, Learning Outcome removed)
    lo: str = ""               # "1.1-1" or "1.2-1, 1.2-2"
    kind: str = "MC"           # MC | TF | MATCH | OPEN
    options: list[SrcOption] = field(default_factory=list)
    number: int = 0            # final 1…N numbering (assessment questions only)
    match_group: int = -1      # >= 0 when introduced by a "Match …" instruction
    extra_lines: list[str] = field(default_factory=list)  # unrecognised lines in the block
    seq: int = 0               # position among all numbered items in the document
    lo_malformed: bool = False # Learning Outcome kept as written but not in N.N-N form
    sub_items: list[list[Run]] = field(default_factory=list)   # "1. item" lines inside the question
    instruction_runs: list[Run] = field(default_factory=list)  # parent stem shown above a matching set
    set_id: int = -1           # MATCH: items of one matching set share this id
    set_instruction: list[Run] = field(default_factory=list)   # MATCH: the set's "Match …" text
    table_choice: Optional[list[Run]] = None  # "14.<TAB>item<TAB>choice" row of a two-column matching table

    @property
    def stem(self) -> str:
        return "".join(r.text for r in self.runs).strip()

    @property
    def blanks(self) -> int:
        return len(BLANK_RE.findall(self.stem))


@dataclass
class Extracted:
    questions: list[SrcQuestion]      # assessment questions, numbered 1…N
    skipped: list[SrcQuestion]        # open-ended items left out
    sections: list[str]               # section names in order (all)
    unmatched_lines: list[str]        # stray lines inside question blocks


def _strip_prefix(runs: list[Run], n_chars: int) -> list[Run]:
    out, skip = [], n_chars
    for r in runs:
        if skip >= len(r.text):
            skip -= len(r.text)
            continue
        out.append(Run(r.text[skip:], r.bold, r.italic, r.underline, r.superscript, r.subscript))
        skip = 0
    return out


def _strip_suffix(runs: list[Run], n_chars: int) -> list[Run]:
    out = [Run(r.text, r.bold, r.italic, r.underline, r.superscript, r.subscript) for r in runs]
    cut = n_chars
    while out and cut > 0:
        last = out[-1]
        if len(last.text) <= cut:
            cut -= len(last.text)
            out.pop()
        else:
            last.text = last.text[: len(last.text) - cut]
            cut = 0
    return out


def _trim(runs: list[Run]) -> list[Run]:
    """Strip leading/trailing whitespace across runs."""
    text = "".join(r.text for r in runs)
    lead = len(text) - len(text.lstrip())
    trail = len(text) - len(text.rstrip())
    return _strip_suffix(_strip_prefix(runs, lead), trail)


def _normalize_spaces(runs: list[Run]) -> list[Run]:
    """En/em spaces (e.g. after a bold label: 'Writing\\u2002Conduct …') become
    normal spaces, and runs of spaces collapse to one, across run boundaries."""
    out: list[Run] = []
    prev_space = False
    for r in runs:
        t = re.sub(r"[   ]+", " ", r.text.replace(" ", " ").replace(" ", " "))
        if prev_space and t.startswith(" "):
            t = t[1:]
        if not t:
            continue
        prev_space = t.endswith(" ")
        out.append(Run(t, r.bold, r.italic, r.underline, r.superscript, r.subscript))
    return out


def _label_colon(runs: list[Run]) -> list[Run]:
    """A bold run-in label followed by an en/em space ('Visual Design\\u2002Using …')
    becomes 'Visual Design: Using …' with the colon bold, as in the EOC files."""
    text = "".join(r.text for r in runs)
    m = re.match(r"^(\s*)([^  ]{1,40}?)\s*[  ]\s*(?=\S)", text)
    if not m or m.group(2).rstrip().endswith((":", ".", "?")):
        return runs
    lab_start, lab_end = m.start(2), m.start(2) + len(m.group(2).rstrip())
    pos = 0
    for r in runs:  # every visible character of the label must be bold
        a, b = max(pos, lab_start), min(pos + len(r.text), lab_end)
        if a < b and r.text[a - pos:b - pos].strip() and not r.bold:
            return runs
        pos += len(r.text)
    label = _strip_suffix(_strip_prefix(runs, lab_start), len(text) - lab_end)
    rest = _strip_prefix(runs, m.end())
    return label + [Run(":", bold=True), Run(" ")] + rest


def _body_runs(para: Para, match: re.Match, group: int, label: bool = False) -> list[Run]:
    """Runs for the text of ``group`` (drops the leading number/letter)."""
    runs = _strip_suffix(_strip_prefix(para.runs, match.start(group)), len(para.text) - match.end(group))
    if label:
        runs = _label_colon(runs)
    return _trim(_normalize_spaces(_trim(runs)))


def _split_lo(runs: list[Run]) -> tuple[list[Run], str, bool]:
    """Remove a trailing '(1.2-1)' Learning Outcome: (runs, lo, malformed)."""
    text = "".join(r.text for r in runs)
    lm = LO_RE.search(text) or LO_LOOSE_RE.search(text)
    if not lm:
        return runs, "", False
    malformed = not LO_RE.search(text)
    lo = lm.group(1).strip() if malformed else ", ".join(x.strip() for x in re.split(r"[,;]", lm.group(1)))
    return _trim(_strip_suffix(runs, len(text) - lm.start())), lo, malformed


def _split_tab(runs: list[Run]) -> Optional[tuple[list[Run], list[Run]]]:
    """'item<TAB>choice' (a two-column matching row) → (item runs, choice runs)."""
    text = "".join(r.text for r in runs)
    i = text.rfind("\t")
    if i <= 0 or not text[:i].strip() or not text[i + 1:].strip():
        return None
    left = _trim(_strip_suffix(runs, len(text) - i))
    right = _trim(_strip_prefix(runs, i + 1))
    return left, right


BLANK = "_____"
_BLANK_WS = " \t     "
_WS_SPLIT_RE = re.compile(f"([{_BLANK_WS}]+)")
_ITEM_PREFIX_RE = re.compile(r"^\s*(?:\d+|[A-Z])[.)]")


def _underline_blanks(para: Para) -> Para:
    """A fill-in blank typed as underlined spaces/tabs becomes '_____'.

    * An underlined run made only of whitespace, or an underlined stretch of two
      or more whitespace characters (or a tab), is the blank. Single spaces
      between underlined words are kept: an underlined phrase stays as it is.
    * A blank right after the item number ('1.{ul TAB TAB} is sexual abuse…')
      keeps a tab after the number, so the line is still read as question 1.
    * Neighbouring underlined pieces of one blank give one '_____'.
    """
    if not any(r.underline for r in para.runs):
        return para
    text = para.text
    pm = _ITEM_PREFIX_RE.match(text)
    prefix_end = pm.end() if pm else -1
    out = Para()
    pos = 0
    last_blank = False  # the last visible thing emitted is a blank

    def emit_text(t: str, r: Run) -> None:
        nonlocal last_blank
        if last_blank and t[:1].isalnum():
            out.add(Run(" "))
        out.add(Run(t, r.bold, r.italic, r.underline, r.superscript, r.subscript))
        if t.strip(_BLANK_WS):
            last_blank = False

    for r in para.runs:
        if not r.underline:
            emit_text(r.text, r)
            pos += len(r.text)
            continue
        whole_ws = not r.text.strip(_BLANK_WS)
        for seg in _WS_SPLIT_RE.split(r.text):
            if not seg:
                continue
            is_ws = not seg.strip(_BLANK_WS)
            if is_ws and (whole_ws or len(seg) >= 2 or "\t" in seg):
                if not last_blank:
                    before = out.text
                    if pos == prefix_end:
                        out.add(Run("\t"))
                    elif before and before[-1].isalnum():
                        out.add(Run(" "))
                    out.add(Run(BLANK))
                    last_blank = True
            else:
                emit_text(seg, r)
            pos += len(seg)
    return out


def _is_heading(text: str) -> bool:
    t = text.strip()
    return bool(t) and len(t) <= 80 and not Q_RE.match(t) and not OPT_RE.match(t) \
        and not t.endswith((".", "?", ":", ";")) and not t.startswith(("•", "-", "–"))


def extract(paras: list[Para]) -> Extracted:
    raw: list[SrcQuestion] = []
    sections: list[str] = []
    section, sec_idx = "", -1
    current: Optional[SrcQuestion] = None
    match_group, next_group = -1, 0   # active "Match …" instruction group
    instructions: dict[int, tuple[list[Run], str]] = {}  # group -> (instruction runs, LO)
    table_groups: set[int] = set()    # groups written as a two-column table

    for para in paras:
        para = _underline_blanks(para)
        text = para.text
        if not text.strip():
            continue
        meta = META_RE.match(text)
        if meta:
            # Draft EOC lines: never headings. An LO line fills a missing LO.
            if current is not None and meta.group(1).lower().startswith("learning") and not current.lo:
                current.lo = meta.group(2).strip()
            continue
        if TF_LINE_RE.match(text) and current is not None and not current.options:
            current.kind = "TF"
            continue
        qm = Q_RE.match(text)
        om = OPT_RE.match(text)
        if qm and match_group in table_groups and not (current is not None and om):
            # A numbered line without a second column ends a two-column matching table.
            if _split_tab(_body_runs(para, qm, 2)) is None:
                match_group = -1
        # Numbering that restarts inside a question that has no options yet
        # ("2. At birth … 1. item 2. item … A. option") = items of one matching question.
        if qm and current is not None and not current.options and current.kind != "TF":
            n = int(qm.group(1))
            if (not current.sub_items and n == 1 and n <= current.orig_number) or \
                    (current.sub_items and n == len(current.sub_items) + 1):
                current.sub_items.append(_body_runs(para, qm, 2))
                continue
        if qm and not (current is not None and om):
            stem_runs, lo, malformed = _split_lo(_body_runs(para, qm, 2, label=True))
            kind = "MC"
            tfm = TF_PREFIX_RE.match("".join(r.text for r in stem_runs))
            if tfm:
                stem_runs = _trim(_strip_prefix(stem_runs, tfm.end()))
                kind = "TF"
            table_choice = None
            if match_group >= 0 and kind == "MC":
                cols = _split_tab(stem_runs)
                if cols is not None:
                    stem_runs, table_choice = cols
                    table_groups.add(match_group)
            current = SrcQuestion(section, sec_idx, int(qm.group(1)), stem_runs, lo, kind,
                                  match_group=match_group, seq=len(raw), lo_malformed=malformed,
                                  table_choice=table_choice)
            raw.append(current)
            continue
        if om and current is not None:
            opt = SrcOption(om.group(1), _body_runs(para, om, 2))
            current.options.append(opt)
            if current.match_group >= 0:
                match_group = -1  # the shared option list closes the matching set
            continue
        if MATCH_INSTR_RE.match(text):
            match_group, next_group = next_group, next_group + 1
            i_runs, i_lo, _ = _split_lo(_trim(_normalize_spaces(_trim(list(para.runs)))))
            instructions[match_group] = (i_runs, i_lo)
            current = None
            continue
        if _is_heading(text):
            section = text.strip()
            sec_idx += 1
            sections.append(section)
            current = None
            match_group = -1
            continue
        if current is not None:
            current.extra_lines.append(text.strip())

    # A question with numbered items and one option list becomes one matching
    # question per item (shared options); its own stem is kept as the instruction.
    expanded: list[SrcQuestion] = []
    next_set = 0
    for q in raw:
        combo = len(q.options) >= 2 and all(COMBO_OPTION_RE.match(o.text) for o in q.options)
        if q.sub_items and combo:
            # "Which of these…? 1. … 2. … 3. …  A. 1, 2, 4  B. 2, 3, 4" — one question;
            # the numbered statements stay in the stem, each on its own line.
            for k, item_runs in enumerate(q.sub_items, 1):
                q.runs = q.runs + [Run(f"\n{k}. ")] + item_runs
            q.sub_items = []
            expanded.append(q)
        elif len(q.sub_items) >= 2 and len(q.options) >= 2:
            for k, item_runs in enumerate(q.sub_items):
                expanded.append(SrcQuestion(
                    q.section, q.section_index, q.orig_number, item_runs, q.lo, "MATCH",
                    options=[SrcOption(o.letter, list(o.runs)) for o in q.options],
                    match_group=-2, lo_malformed=q.lo_malformed,
                    instruction_runs=list(q.runs) if k == 0 else [],
                    set_id=next_set, set_instruction=list(q.runs),
                ))
            next_set += 1
        else:
            expanded.append(q)
    raw = expanded
    for i, q in enumerate(raw):
        q.seq = i

    # Classify: TF stays TF; MC needs ≥2 options; a run of option-less items
    # followed by an item carrying the shared option list = matching set.
    for i, q in enumerate(raw):
        if q.kind == "MATCH":
            continue
        if q.kind == "TF":
            continue
        if len(q.options) >= 2:
            continue
        q.kind = "OPEN"

    # Matching: the items after a "Match …" instruction share one option list,
    # which in the source follows the last item. Every item gets that list.
    groups: dict[int, list[SrcQuestion]] = {}
    for q in raw:
        if q.match_group >= 0:
            groups.setdefault(q.match_group, []).append(q)
    for g, items in groups.items():
        i_runs, i_lo = instructions.get(g, ([], ""))
        if g in table_groups:
            # Two-column table: the right-hand column, in order, is the choice list.
            rows = [q for q in items if q.table_choice is not None]
            if len(rows) >= 2:
                shared = [SrcOption(chr(ord("A") + k), list(q.table_choice)) for k, q in enumerate(rows)]
                for q in rows:
                    q.kind = "MATCH"
                    q.options = [SrcOption(o.letter, list(o.runs)) for o in shared]
                    q.set_id, q.set_instruction = next_set, list(i_runs)
                    q.lo = q.lo or i_lo
                next_set += 1
            continue
        shared = next((q.options for q in reversed(items) if len(q.options) >= 2), None)
        if shared and len(items) >= 2:
            for q in items:
                q.kind = "MATCH"
                q.options = [SrcOption(o.letter, list(o.runs)) for o in shared]
                q.set_id, q.set_instruction = next_set, list(i_runs)
                q.lo = q.lo or i_lo
            next_set += 1

    questions = [q for q in raw if q.kind in ("MC", "TF", "MATCH")]
    for n, q in enumerate(questions, 1):
        q.number = n
    skipped = [q for q in raw if q.kind == "OPEN"]
    unmatched = [f"Q{q.number}: {line}" for q in questions for line in q.extra_lines]
    return Extracted(questions, skipped, sections, unmatched)
