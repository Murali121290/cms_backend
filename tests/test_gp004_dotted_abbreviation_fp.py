"""Regression tests for GP004 ("Add a space after sentence punctuation")
false-positive on dotted initialisms and 2-char title-case abbreviations.

QA report (Jensen ch021, para 95):

    Text:         ``Healthy People 2030 (U.S. Department of Health...``
    Tool finding: GP004 — ``.S → . S`` (would split ``U.S. Department``
                  into ``U. S. Department`` AND leave a stray ``U.``)

Root cause: GP004 is defined in ``uk.json`` with pattern
``([.!?])([A-Z])`` — any sentence-end punctuation immediately
followed by an uppercase letter. Inside ``U.S.`` the ``.S`` substring
matches (the dot after ``U``, followed by uppercase ``S``). The
project's rule config fell back to the UK default (sidecar file
unreadable from the backend's mount path), so GP004 was enabled and
emitted the FP.

Fix: add two negative lookbehinds to the pattern that suppress the
dotted-initialism class globally:

    (?<![A-Z])        # lone cap before dot (U., S., A., B., C., ...)
                       # — catches every chain position of U.S.,
                       # A.B.C., U.S.A.X
    (?<![A-Z][a-z])   # 2-char TC token typical of abbreviations
                       # (Dr., Mr., Ms., St., Mt., Ph.D)

Normal English sentences ending with a title-case word (``What.Yes``,
``This.Next``, ``He left.She stayed.``) still match because their 2
chars before the dot are lowercase-only. Tradeoff: genuinely missing
space after a 2-char TC abbreviation typed without the space
(``Dr.Smith`` typo) is no longer flagged by GP004 — accepted because
systemic initialism FPs are far more common than that specific typo.

Purely data-driven — no per-abbreviation code. Every dotted
initialism in every document benefits automatically.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def gp004_pattern() -> re.Pattern:
    """Compile GP004's regex directly from the on-disk profile so the
    test pins the exact live-engine behaviour — not a copy that could
    drift from the deployed rule."""
    uk_json = Path("app/processing/language_editing/config/profiles/uk.json")
    data = json.loads(uk_json.read_text())
    for rule in data.get("rules") or []:
        if rule.get("id") == "GP004":
            return re.compile(rule["pattern"])
    pytest.fail("GP004 rule not found in uk.json")


# ---------------------------------------------------------------------------
# Dotted-initialism FPs — all must stay silent.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # User-reported Jensen ch021 case + variants.
        "(U.S. Department of Health and Human Services, 2023)",
        "The U.S. census is public.",
        "U.S. policy on this topic has changed.",
        "Death rates are higher in the U.S. recently.",
        "The study was conducted in the U.S. during 2020.",
        # Longer initialisms.
        "A.B.C. Corp released a statement.",
        "The U.S.A. is a federal republic.",
        "The U.K. voted on Brexit.",
        "The U.N. held a session.",
        "N.A.T.O. member states.",
        # Academic / honorific dotted titles.
        "Ph.D. program accepting applications.",
        "M.D. and D.O. degrees.",
        "B.S. Hons degree.",
    ],
)
def test_dotted_initialism_fp_suppressed(gp004_pattern: re.Pattern, text: str):
    """QA class — GP004 must stay silent on any dotted initialism where
    the ``.X`` sub-sequence is part of a multi-letter abbreviation."""
    matches = list(gp004_pattern.finditer(text))
    assert matches == [], (
        f"GP004 wrongly fired on dotted initialism in {text!r}: "
        f"{[(m.start(), m.end(), m.group(0)) for m in matches]}"
    )


# ---------------------------------------------------------------------------
# Short title-case abbreviations — also suppressed (tradeoff accepted).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # 2-char TC abbreviations written without a space before the next
        # word. Previously flagged by GP004; now suppressed to keep the
        # rule focused on prose-sentence-end cases.
        "Dr.Smith admitted the patient.",
        "Mr.Jones arrived at noon.",
        "Ms.Lee reviewed the chart.",
        "St.Louis skyline.",
        "Mt.Everest expedition.",
    ],
)
def test_2char_tc_abbreviation_suppressed(gp004_pattern: re.Pattern, text: str):
    matches = list(gp004_pattern.finditer(text))
    assert matches == [], (
        f"GP004 wrongly fired on 2-char TC abbreviation in {text!r}: {matches}"
    )


# ---------------------------------------------------------------------------
# Legit missing-space cases — must STILL fire so the fix doesn't
# silently lower the bar on real sentence-boundary typos.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected_match",
    [
        # Classic end-of-sentence followed immediately by capital.
        ("This is sentence one.This is sentence two.", ".T"),
        ("He left.She stayed.", ".S"),
        ("short prose.Next sentence", ".N"),
        # Exclamation / question followed by capital.
        ("Call now!Go fast.", "!G"),
        ("What?Yes.", "?Y"),
        # Title-case first word of previous sentence — still fires
        # because 2-char preceding the dot are lowercase.
        ("What.Yes", ".Y"),
        ("This.Next sentence.", ".N"),
        # 3-char TC prefix — legit missing space (Mrs. without space to Smith)
        ("Mrs.Smith", ".S"),
    ],
)
def test_legit_missing_space_still_fires(
    gp004_pattern: re.Pattern, text: str, expected_match: str,
) -> None:
    matches = list(gp004_pattern.finditer(text))
    assert matches, (
        f"GP004 should have fired on genuine missing space in {text!r}; got no matches"
    )
    # At least one match covers the expected substring.
    assert any(m.group(0) == expected_match for m in matches), (
        f"GP004 fired but did not capture expected span {expected_match!r} in "
        f"{text!r}; matches={[m.group(0) for m in matches]}"
    )


# ---------------------------------------------------------------------------
# End-to-end — the GP004 rule, loaded via the live engine, must NOT
# emit a finding on the Jensen ch021 para-95 text.
# ---------------------------------------------------------------------------


def test_live_engine_no_gp004_on_user_reported_text():
    """The exact text pattern from the user's report, run through the
    actual engine with the actual rule-loader path (not a hand-crafted
    regex compile) — this is the end-to-end guard."""
    from app.processing.language_editing import engine, segmenter
    from app.processing.language_editing.rules import load_rules_from_dict

    uk_json = Path("app/processing/language_editing/config/profiles/uk.json")
    rules = load_rules_from_dict(json.loads(uk_json.read_text()).get("rules") or [])

    text = (
        "The following Healthy People 2030 (U.S. Department of Health and "
        "Human Services, 2021) goals relate to the musculoskeletal system."
    )
    findings = engine.analyze(
        text, rules, {}, segmenter.sentences(text),
        para_idx=0, para_roles={},
    )
    gp004 = [f for f in findings if f.rule_id == "GP004"]
    assert gp004 == [], (
        f"GP004 wrongly fired on user-reported text: {[(f.start, f.end, f.original) for f in gp004]}"
    )


def test_live_engine_fires_on_genuine_missing_space():
    """Negative guard — a genuine sentence-end missing-space typo must
    still trigger the GP004 finding via the live engine, proving the
    rule is not silently disabled."""
    from app.processing.language_editing import engine, segmenter
    from app.processing.language_editing.rules import load_rules_from_dict

    uk_json = Path("app/processing/language_editing/config/profiles/uk.json")
    rules = load_rules_from_dict(json.loads(uk_json.read_text()).get("rules") or [])

    text = "He finished the report.She reviewed it quickly."
    findings = engine.analyze(
        text, rules, {}, segmenter.sentences(text),
        para_idx=0, para_roles={},
    )
    gp004 = [f for f in findings if f.rule_id == "GP004"]
    assert gp004, "GP004 should still fire on genuine missing-space between sentences"
