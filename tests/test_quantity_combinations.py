"""Several rules on one quantity: every combination gives ONE finding with the house form.

Numbers × separators × units × position, under AMA / APA / Springer-like settings. For each:
  1. exactly one finding covers the expression;
  2. its fix equals the expected form, built independently from the settings;
  3. applying the fix and re-checking gives no further change (stable);
  4. switching a rule off leaves its part unchanged.
Also runs the overlap audit: no finding of a DIFFERENT rule may be silently dropped.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app" / "processing")]

from manuscript_core.analyzer import _run_all_rules  # noqa: E402
from manuscript_core.extractor import Segment, build_segment_mask  # noqa: E402
from manuscript_core.rules import ce_rules  # noqa: E402

SEPS = ["-", "–", " - ", " to "]
UNITS = [("%", "percent"), (" %", "percent"), (" percent", "percent"), (" mg", "unit"), (" mL", "unit"),
         (" °C", "degree"), ("", None)]
NUMS = [("6", "7"), ("25", "30"), ("10", "20")]
SETTINGS = {
    "AMA": {14: 2, 6: 1, 139: 1, 5: 1, 13: 1},
    "APA": {14: 1, 6: 1, 139: 1, 5: 1, 13: 1},
    "CMOS": {14: 2, 6: 3, 139: 1, 5: 2, 13: 1},
}
PERCENT = {1: "%", 2: " %", 3: " percent", 4: " per cent"}
DEGREE = {1: " °C", 2: "°C"}


def _expected(a: str, b: str, unit: str, kind: str | None, cfg: dict, paren: bool) -> str:
    sep = {1: "–", 2: "–" if paren else " to ", 3: "–" if paren else " to ", 4: " – ", 5: "-"}[cfg[14]]
    if kind == "percent":
        u = PERCENT[cfg[6]]
        return f"{a}{u}{sep}{b}{u}"  # R139 option 1 repeats %
    if kind == "degree":
        u = DEGREE[cfg[5]]
        return f"{a}{u}{sep}{b}{u}"
    if kind == "unit":
        return f"{a}{sep}{b}{unit}"  # other units given once
    words = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    wa = words[int(a)] if int(a) <= 9 and cfg[13] == 1 else a
    wb = words[int(b)] if int(b) <= 9 and cfg[13] == 1 else b
    return f"{wa}{sep}{wb}"


def _quantity(text: str, cfg: dict) -> list[tuple[str, str, str | None]]:
    seg = Segment(chapter_index=1, chapter_name="t", source="body", para_index=0, text=text,
                  mask=build_segment_mask(text), region="body")
    resolved = ce_rules.resolve_ce_config([], {str(k): {"option": o, "enabled": True} for k, o in cfg.items()})
    out = []
    for f in _run_all_rules(seg):
        d = f.to_dict()
        if not d["rule_id"].startswith(("quantity_", "range_", "percent_", "unitrep_", "num_")):
            continue
        c = ce_rules.choose_replacement(d["surface"], d["ce_rule_no"], d["option_replacements"],
                                        resolved=resolved, ce_steps=d.get("ce_steps"))
        out.append((d["rule_id"], d["surface"], c["suggestion"] if c["status"] == "error" else None))
    return out


CASES = list(itertools.product(NUMS, SEPS, UNITS, (False, True), SETTINGS))


@pytest.mark.parametrize("nums,sep,unit,paren,style", CASES,
                         ids=[f"{n[0]}{s.strip() or 'sp'}{n[1]}{u[0].strip() or 'none'}-{'par' if p else 'txt'}-{st}"
                              for n, s, u, p, st in CASES])
def test_every_combination_is_one_stable_finding(nums, sep, unit, paren, style):
    a, b = nums
    u, kind = unit
    if kind in ("percent", "degree") and sep == " - ":
        pytest.skip("spaced hyphen between numbers is the spaced-hyphen rule's case")
    first = f"{a}{u if kind in ('percent', 'degree') else ''}"
    expr = f"{first}{sep}{b}{u}"
    text = f"The values were ({expr}) here." if paren else f"The values were {expr} here."
    cfg = SETTINGS[style]
    rows = _quantity(text, cfg)
    covering = [r for r in rows if r[0].startswith("quantity_")]
    assert len(covering) == 1, rows
    assert not [r for r in rows if not r[0].startswith("quantity_")], rows  # nothing else on this span
    want = _expected(a, b, u, kind, cfg, paren)
    got = covering[0][2] or covering[0][1]
    assert got == want, (expr, style, got, want)
    # stable: the fixed text needs no further change
    fixed = text.replace(expr, got)
    again = [r for r in _quantity(fixed, cfg) if r[2]]
    assert not again, (fixed, again)


def test_rule_switched_off_leaves_its_part():
    text = "approximately 6-7% used it"
    rows = _quantity(text, {6: 3, 139: 1, 14: 2})
    assert rows[0][2] == "6 percent to 7 percent"
    off14 = ce_rules.resolve_ce_config([], {"14": {"enabled": False}, "6": {"option": 3, "enabled": True},
                                            "139": {"option": 1, "enabled": True}})
    seg = Segment(chapter_index=1, chapter_name="t", source="body", para_index=0, text=text,
                  mask=build_segment_mask(text), region="body")
    f = next(x.to_dict() for x in _run_all_rules(seg) if x.rule_id == "quantity_range")
    c = ce_rules.choose_replacement(f["surface"], f["ce_rule_no"], f["option_replacements"], resolved=off14,
                                    ce_steps=f["ce_steps"])
    assert c["suggestion"] == "6 percent-7 percent"  # R14 off: the hyphen stays; R6 / R139 still apply


def test_overlap_audit_drops_nothing():
    sys.path.insert(0, str(ROOT / "scripts"))
    import te_overlap_audit
    _, dropped = te_overlap_audit.audit([ROOT / "tests" / "fixtures" / "lww_ama_style_sheet.docx",
                                         ROOT / "tests" / "fixtures" / "springer_style_sheet_july2026.docx"])
    assert dropped == [], dropped[:5]
