"""Quantity expressions: several checklist rules on one piece of text, as ONE finding.

"6-7%" is a number range (R14), a percentage (R6) and a unit repetition (R139);
"80 milliliters per kilogram" is unit words and per/slash (R133); "3 to 5" is a range
(R14) and a number style (R13). Separate detectors used to fight over these few
characters in ``resolve_finding_overlaps`` and only one rule survived (which one depended
on the text), so a fix for one rule could undo another.

Here the expression is parsed once into parts and every rule adds a step on its own
part, the same composite-edit mechanism ``units.py`` uses for "25kg" (``ce_steps``):

    range:  n1 u1 sep n2 u2      "6-7%"  "10 mg–20 mg"  "3 to 5 hours"  ".5-.7"
    per:    n u1 per u2          "60 per minute"  "80 mL per kg"  "60/min"

``ce_rules.choose_replacement`` applies each step with ITS rule's selected option, skips
a rule that is switched off, and a step value "@<part>" copies another part's final
form (R139 repeats the unit exactly as R6 / R5 left it). The single-purpose findings on
the same span (range_*, percent_*, num_*, per_word, …) are superseded by this finding
in ``analyzer.resolve_finding_overlaps``.
"""
from __future__ import annotations

import re
from typing import Iterable

from manuscript_core.extractor import Segment
from manuscript_core.rules.base import Finding, iter_unmasked_matches
from manuscript_core.rules.ce_rules import QUERY
from manuscript_core.rules.finding_builder import build_finding

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------
NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"

# unit word (singular) -> symbol
WORD_TO_SYMBOL = {
    "milliliter": "mL", "millilitre": "mL", "liter": "L", "litre": "L", "deciliter": "dL", "decilitre": "dL",
    "microliter": "μL", "microlitre": "μL", "kilogram": "kg", "gram": "g", "milligram": "mg", "microgram": "μg",
    "meter": "m", "metre": "m", "centimeter": "cm", "centimetre": "cm", "millimeter": "mm", "millimetre": "mm",
    "kilometer": "km", "kilometre": "km", "minute": "min", "hour": "h", "second": "s", "day": "d",
    "week": "wk", "month": "mo", "year": "y", "milliequivalent": "mEq", "millimole": "mmol",
}
# symbol -> unit word (singular, US spelling)
SYMBOL_TO_WORD = {
    "mL": "milliliter", "ml": "milliliter", "L": "liter", "l": "liter", "dL": "deciliter", "μL": "microliter",
    "kg": "kilogram", "g": "gram", "mg": "milligram", "μg": "microgram", "mcg": "microgram",
    "m": "meter", "cm": "centimeter", "mm": "millimeter", "km": "kilometer", "min": "minute",
    "h": "hour", "hr": "hour", "s": "second", "sec": "second", "d": "day", "wk": "week", "mo": "month",
    "y": "year", "yr": "year", "mEq": "milliequivalent", "mmol": "millimole",
}
# Time units in tables ("Specific preferences in Tables" of the LWW AMA style sheet):
# every spelling -> unit -> abbreviation. The uploaded sheet's own rows (profile
# unit_style.abbreviations) override this per unit (Springer: hour -> "hr", second -> "sec").
TIME_ABBR = {"year": "y", "month": "mo", "week": "wk", "day": "d", "hour": "h", "minute": "min", "second": "s"}
_TIME_FORMS = {
    "year": ("years", "year", "yrs", "yr", "y"),
    "month": ("months", "month", "mos", "mo"),
    "week": ("weeks", "week", "wks", "wk"),
    "day": ("days", "day", "d"),
    "hour": ("hours", "hour", "hrs", "hr", "h"),
    "minute": ("minutes", "minute", "mins", "min"),
    "second": ("seconds", "second", "secs", "sec", "s"),
}
_TIME_UNIT_OF = {form: unit for unit, forms in _TIME_FORMS.items() for form in forms}
# Standard forms that are left alone even when they differ from the house set ("45 s" is SI)
_TIME_KEEP = {"s"}
_TIME_ALT = "|".join(sorted(_TIME_UNIT_OF, key=len, reverse=True))
_TIME_RE = re.compile(rf"(?<![\w.,\-–—/])(?P<n>{NUM})(?P<u>\s?(?:{_TIME_ALT}))(?![\w/°%])", re.IGNORECASE)


def time_unit(u: str) -> str | None:
    """'hrs' / ' Hours' -> 'hour'; None when ``u`` is not a time unit."""
    return _TIME_UNIT_OF.get(u.strip().lower())


def time_gap(u: str) -> str:
    """The space before the unit as written (a no-break space stays one); a closed unit gets a space."""
    gap = u[: len(u) - len(u.lstrip())]
    return gap or " "


def _time_step(part: str, u: str) -> dict | None:
    """R4 step: a time unit after a number in a table becomes the house abbreviation."""
    unit = time_unit(u)
    if not unit:
        return None
    want = time_gap(u) + TIME_ABBR[unit]
    if u.strip() in _TIME_KEEP or u == want:
        target = None
    else:
        target = want
    return {"sno": 4, "part": part, "unit": unit, "to": {"1": target, "2": None, "3": QUERY}}


_SYMBOLS = sorted({*SYMBOL_TO_WORD, "mm Hg", "mmHg", "mol", "IU", "kDa", "Hz", "kHz"}, key=len, reverse=True)
_WORDS = sorted(WORD_TO_SYMBOL, key=len, reverse=True)
_SYM_ALT = "|".join(re.escape(u) for u in _SYMBOLS)
_WORD_ALT = "|".join(re.escape(w) + "s?" for w in _WORDS)
_PERCENT = r"%|percent|per\s+cent"
_DEGREE = r"°\s?[CF]|°"

# A unit after a number: "%", " %", "°C", " °C", "mg", " mg", " milligrams", " hours"
_UNIT = rf"(?:\s?(?:{_PERCENT}|{_DEGREE})|\s?(?:{_SYM_ALT})(?![\w°])|\s+(?:{_WORD_ALT}|hours?|days?|weeks?|months?|years?|hrs|wks|yrs|mins|secs|mos)\b)"
_SEP = r"\s?[-–—]\s?|\s+to\s+|\s+through\s+"

_RANGE_RE = re.compile(rf"(?<![\w.,\-–—/])(?P<n1>{NUM})(?P<u1>{_UNIT})?(?P<sep>{_SEP})(?P<n2>{NUM})(?P<u2>{_UNIT})?(?![\w%°])",
                       re.IGNORECASE)
_PER_RE = re.compile(
    rf"(?<![\w.,/])(?P<n>{NUM})(?P<u1>\s?(?:{_SYM_ALT})(?![\w°])|\s+(?:{_WORD_ALT})\b)?"
    rf"(?P<per>\s+per\s+|\s?/\s?)(?P<u2>(?:{_SYM_ALT})(?![\w°/])|(?:{_WORD_ALT})\b)",
)

# A citation label, ISBN or code before or after the range: not a quantity
_LABEL_BEFORE = re.compile(
    r"\b(?:Fig(?:ure)?s?|Tables?|Tab|Box(?:es)?|Chapters?|Ch(?:ap)?|Sections?|Eq(?:uation)?s?|App(?:endix)?|"
    r"pp?|para|Vol|No|ISBN)\.?\s*$", re.IGNORECASE)


def _in_parentheses(text: str, pos: int) -> bool:
    depth = 0
    for ch in reversed(text[:pos]):
        if ch in ")]":
            depth -= 1
        elif ch in "([":
            depth += 1
            if depth > 0:
                return True
    return depth > 0


def _unit_kind(u: str) -> str | None:
    t = re.sub(r"\s+", "", u.lower())
    if not t:
        return None
    if t in ("%", "percent", "percent"):
        return "percent"
    if t.startswith("°"):
        return "degree"
    return "unit"


def _singular(word: str) -> str:
    w = word.strip()
    return w[:-1] if w.lower().endswith("s") and w.lower()[:-1] in WORD_TO_SYMBOL else w


def _symbol_of(u: str) -> str:
    """Symbol for a unit word or symbol ("milliliters" -> "mL", "mL" -> "mL")."""
    t = u.strip()
    return WORD_TO_SYMBOL.get(_singular(t).lower(), t)


def _word_of(u: str) -> str:
    """Unit word for a symbol or word ("min" -> "minute", "minutes" -> "minute")."""
    t = u.strip()
    if _singular(t).lower() in WORD_TO_SYMBOL:
        return _singular(t).lower()
    return SYMBOL_TO_WORD.get(t, t)


# ---------------------------------------------------------------------------
# Steps per rule
# ---------------------------------------------------------------------------
_PERCENT_FORMS = {"1": "%", "2": " %", "3": " percent", "4": " per cent", "5": " percentage points"}
_DEGREE_FORMS = {"1": " °{s}", "2": "°{s}", "3": " deg {s}", "4": " degrees {w}"}


def _diff(opts: dict, current: str) -> dict:
    return {k: (None if v == current else v) for k, v in opts.items()}


def _unit_form_step(part: str, u: str) -> dict | None:
    kind = _unit_kind(u)
    if kind == "percent":
        return {"sno": 6, "part": part, "to": _diff(dict(_PERCENT_FORMS), u)}
    if kind == "degree":
        scale = u.strip()[-1:].upper()
        if scale not in ("C", "F"):
            return None
        word = "Celsius" if scale == "C" else "Fahrenheit"
        forms = {k: v.format(s=scale, w=word) for k, v in _DEGREE_FORMS.items()}
        return {"sno": 5, "part": part, "to": _diff(forms, u)}
    return None


def _number_steps(parts: dict, keys: tuple[str, ...], has_unit: bool, sentence_start: bool) -> list[dict]:
    from manuscript_core.rules.te_options import _num_words  # noqa: PLC0415
    steps = []
    for k in keys:
        n = parts[k]
        if n.startswith("."):
            steps.append({"sno": 138, "part": k, "to": {"1": "0" + n, "2": None, "3": QUERY}})
            continue
        if has_unit or not n.isdigit():
            continue  # numerals with units (AMA, APA, CMOS): no number-style step
        v = int(n)
        word = _num_words(v)
        first = k == keys[0] and sentence_start
        if first and word:
            cap = word[0].upper() + word[1:]
            steps.append({"sno": 13, "part": k, "to": {"1": cap, "2": None, "3": cap}})
        elif 1 <= v <= 9 and word:
            steps.append({"sno": 13, "part": k, "to": {"1": word, "2": None, "3": None}})
    return steps


def _range_finding(seg: Segment, m: re.Match) -> Finding | None:
    from manuscript_core.rules.house_style import is_table_or_caption  # noqa: PLC0415
    from manuscript_core.rules.te_options import _SENTENCE_START_RE  # noqa: PLC0415
    text = seg.text
    n1, n2, sep = m.group("n1"), m.group("n2"), m.group("sep")
    u1, u2 = m.group("u1") or "", m.group("u2") or ""
    before = text[:m.start()]
    if _LABEL_BEFORE.search(before[-12:]):
        return None  # Figure 2-3, pp. 101-108, ISBN
    if re.match(r"[-–]\d", text[m.end():m.end() + 2]) or re.search(r"\d[-–]$", before):
        return None  # part of a longer code (978-1-4729-…)
    if not u1 and not u2 and len(n1) == 4 and len(n2) == 4 and n1.isdigit() and n2.isdigit():
        return None  # year span 2010-2012: era / date style, not a quantity
    if u1 and u2 and _unit_kind(u1) != _unit_kind(u2):
        return None
    if re.search(r"\bbetween\s+$", before, re.IGNORECASE) and "to" in sep:
        pass  # "between 3 to 5": still a range; R14 option 3 rewrites it

    parts = {"n1": n1, "u1": u1, "sep": sep, "n2": n2, "u2": u2}
    order = ["n1", "u1", "sep", "n2", "u2"]
    steps: list[dict] = []

    # R14 separator (contextual: "to" in running text, en dash in parentheses / tables)
    symbol_zone = is_table_or_caption(seg) or _in_parentheses(text, m.start())
    to_form = "–" if symbol_zone else " to "
    steps.append({"sno": 14, "part": "sep", "to": _diff(
        {"1": "–", "2": to_form, "3": to_form, "4": " – ", "5": "-"}, sep)})

    # R6 / R5 unit form on the closing unit (and the opening one when present)
    unit = u2 or u1
    kind = _unit_kind(unit) if unit else None
    if u2:
        st = _unit_form_step("u2", u2)
        if st:
            steps.append(st)
    if u1:
        st = _unit_form_step("u1", u1)
        if st:
            steps.append(st)
    # R143 mm Hg / mmHg
    for part, u in (("u2", u2), ("u1", u1)):
        if u and re.fullmatch(r"\s?mm\s?Hg", u):
            steps.append({"sno": 143, "part": part, "to": _diff({"1": " mm Hg", "2": " mmHg", "3": QUERY}, u)})

    # R139 unit repetition: %, ° repeated with each number; other units given once
    if kind in ("percent", "degree") and u2:
        steps.append({"sno": 139, "part": "u1", "to": {"1": "@u2", "2": "@u2", "3": QUERY}})
    elif kind == "unit" and u2:
        steps.append({"sno": 139, "part": "u1", "to": _diff({"1": "", "2": "@u2", "3": QUERY}, u1)})

    # R4 unit abbreviation: unit words are written out in running text, abbreviated in tables
    if kind == "unit" and is_table_or_caption(seg):
        for part, u in (("u2", u2), ("u1", u1)):
            if u and time_unit(u):
                st = _time_step(part, u)
                if part == "u1" and st:
                    continue  # the opening unit is handled by R139 (given once / repeated)
                if st:
                    steps.append(st)
            elif u and _singular(u).lower() in WORD_TO_SYMBOL:
                steps.append({"sno": 4, "part": part, "to": _diff({"1": " " + _symbol_of(u), "2": None, "3": QUERY}, u)})

    # R13 number style / R138 leading zero
    sentence_start = bool(_SENTENCE_START_RE.search(before))
    steps.extend(_number_steps(parts, ("n1", "n2"), bool(unit), sentence_start))

    # Rules this finding CHECKED even when they need no change here (numerals with units are
    # right in AMA/APA/CMOS; a decimal is checked for its leading zero; units for their form)
    covered = [13]
    if "." in n1 + n2:
        covered.append(138)
    if kind == "unit":
        covered += [2, 4]
    return _build(seg, m, "quantity_range", "Number range (range, %, unit, number style)", parts, order, steps,
                  covered)


def _per_finding(seg: Segment, m: re.Match) -> Finding | None:
    text = seg.text
    if _LABEL_BEFORE.search(text[:m.start()][-12:]):
        return None
    n, u1, per, u2 = m.group("n"), m.group("u1") or "", m.group("per"), m.group("u2")
    if "/" not in per and not u1 and _unit_kind(u2) != "unit":
        return None
    if "/" in per and u2.strip().lower() in _WORDS:
        return None  # "mg/kilogram": unusual, leave
    parts = {"n": n, "u1": u1, "per": per, "u2": u2}
    order = ["n", "u1", "per", "u2"]
    s1 = (" " + _symbol_of(u1)) if u1 else ""
    s2 = _symbol_of(u2)
    w2 = _word_of(u2)
    # R133 options: 1 per in text / slash with units, 2 slash throughout, 3 query, 4 per throughout
    if u1:
        opt1 = {"u1": s1, "per": "/", "u2": s2}
    else:
        opt1 = {"u1": "", "per": " per ", "u2": w2}
    opt2 = {"u1": s1, "per": "/", "u2": s2}
    opt4 = {"u1": u1, "per": " per ", "u2": (s2 if u1 and not u1.strip().lower().startswith(tuple(_WORDS)) else w2)}
    steps = []
    for part in ("u1", "per", "u2"):
        to = {"1": opt1[part], "2": opt2[part], "3": QUERY, "4": opt4[part]}
        steps.append({"sno": 133, "part": part, "to": _diff(to, parts[part])})
    return _build(seg, m, "quantity_per", "Per / slash with units", parts, order, steps, [13, 2, 4])


def _time_finding(seg: Segment, m: re.Match) -> Finding | None:
    """"12 hrs" / "6 months" / "1 yr" in a table cell -> "12 h" / "6 mo" / "1 y" (R4)."""
    from manuscript_core.rules.house_style import is_table_or_caption  # noqa: PLC0415
    if not is_table_or_caption(seg) or _LABEL_BEFORE.search(seg.text[:m.start()][-12:]):
        return None
    parts = {"n": m.group("n"), "u": m.group("u")}
    st = _time_step("u", parts["u"])
    if st is None:
        return None
    return _build(seg, m, "quantity_time", "Time unit in table", parts, ["n", "u"], [st], [4, 1])


def _build(seg: Segment, m: re.Match, rule_id: str, label: str, parts: dict, order: list[str],
           steps: list[dict], covered: list[int] | None = None) -> Finding | None:
    steps = [s for s in steps if any(v is not None for v in s["to"].values())]
    if not steps:
        return None
    nos: list[int] = []
    for s in steps:
        if s["sno"] not in nos:
            nos.append(s["sno"])
    for n in covered or ():
        if n not in nos:
            nos.append(n)
    surface = m.group(0)
    ce_steps = {"parts": parts, "order": order, "steps": steps}
    # Per-option preview (same option number on every step) for the option chips
    default: dict = {}
    for opt in ("1", "2", "3", "4", "5"):
        p = dict(parts)
        for s in steps:
            v = s["to"].get(opt)
            if v is None or v == QUERY:
                continue
            p[s["part"]] = p[v[1:]] if v.startswith("@") else v
        joined = "".join(p[k] for k in order)
        default[opt] = joined if joined != surface else None
    return build_finding(seg, m.start(), m.end(), rule_id, label, "quantity_style",
                         option_replacements=default, ce_steps=ce_steps, extra_rule_nos=nos)


def detect_quantities(seg: Segment) -> Iterable[Finding]:
    if seg.region in ("front", "references"):
        return
    taken: list[tuple[int, int]] = []
    for pat, fn in ((_RANGE_RE, _range_finding), (_PER_RE, _per_finding), (_TIME_RE, _time_finding)):
        for m in iter_unmasked_matches(pat, seg.text, seg.mask):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            f = fn(seg, m)
            if f is not None:
                taken.append((m.start(), m.end()))
                yield f


# Single-purpose findings that a quantity finding replaces on its span
SUPERSEDED_PREFIXES = (
    "range_", "percent_", "per_cent_word", "num_", "per_word", "virgule_slash", "unitrep_",
    "degree_celsius", "degree_fahrenheit", "leading_zero_",
    "unit_mg_", "unit_kg_", "unit_ml_", "unit_mcg_", "unit_mm_", "unit_cm_", "unit_km_",
    "unit_hour_", "unit_min_", "unit_sec_", "pressure_unit",
    "si_nonsi_rename",  # "45 sec" -> "45 s" (R1): a table time unit follows the house set instead
)
