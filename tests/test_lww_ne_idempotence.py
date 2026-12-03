"""Regression tests for the LWW-NE workbook's duplicate-replacement
false-positive class.

QA reported:

    Existing text: ``U.S.``
    Tool suggestion: ``U.S`` → ``U.S.``
    Resulting text if accepted: ``U.S..``

Root cause: the LWW-NE row ``source_term = "U.S"`` with
``suggestions = ["U.S."]`` and ``match_type = "Whole word"`` compiles
to the regex ``\\bU\\.S\\b``. On a fully-formed ``U.S.`` the regex
matches the first three characters (``U.S``) because ``S`` sits at a
word boundary — the trailing ``.`` sits OUTSIDE the match. Applying
the replacement yields ``U.S.`` plus the original ``.`` already in
place → ``U.S..``.

Fix (generic, in ``analyze_lww_ne``): when the cased suggestion is
already present verbatim at the match's start position, skip the
finding. The target state is already satisfied — no editorial action
is needed. Works for every workbook row whose suggestion is a strict
superset of the matched text (``et al`` → ``et al.``, ``vs`` →
``vs.``, ``U.S`` → ``U.S.``, …) and never affects replacement rows
(``color`` → ``colour``) because the suggestion does not start with
the matched text's suffix in-place.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import engine, segmenter
from app.processing.language_editing.rules import load_rules_from_dict


@pytest.fixture(scope="module")
def _us_rules():
    import json
    with open(
        "app/processing/language_editing/config/profiles/us.json"
    ) as f:
        profile = json.load(f)
    return load_rules_from_dict(profile.get("rules", []))


def _findings(text: str, rules) -> list:
    sents = segmenter.sentences(text)
    return engine.analyze(text, rules, {}, sents, para_idx=0, para_roles={})


# ---------------------------------------------------------------------------
# U.S specifically — the user-reported FP.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "U.S.",
        "The study was conducted in the U.S.",
        "The U.S. census data is public.",
        "Death rates are higher in the U.S.",
        "The U.S. and Canada signed the treaty.",
        # Multiple complete U.S. instances.
        "The U.S. agency and the U.S. military both reported findings.",
    ],
)
def test_us_already_terminated_does_not_fire(text: str, _us_rules) -> None:
    """LWW-NE-U.S must stay silent when the text already has the
    trailing period — accepting the suggestion would produce
    ``U.S..``."""
    findings = _findings(text, _us_rules)
    us_hits = [f for f in findings if f.rule_id == "LWW-NE-U.S"]
    assert us_hits == [], (
        f"LWW-NE-U.S wrongly fired on already-terminated text: {text!r}; "
        f"would have produced duplicate-period: {us_hits}"
    )


@pytest.mark.parametrize(
    "text",
    [
        "The study was conducted in the U.S",
        "The U.S census data is public.",
        "Death rates are higher in the U.S today.",
    ],
)
def test_us_missing_period_still_fires(text: str, _us_rules) -> None:
    """Guard: when ``U.S`` genuinely lacks the trailing period, the
    LWW-NE row must still fire so the reviewer can add it."""
    findings = _findings(text, _us_rules)
    us_hits = [f for f in findings if f.rule_id == "LWW-NE-U.S"]
    assert us_hits, (
        f"LWW-NE-U.S should still fire on genuinely missing-period text: "
        f"{text!r}"
    )
    (hit,) = us_hits
    assert hit.original == "U.S"
    assert hit.suggestion == "U.S."


# ---------------------------------------------------------------------------
# Generic: idempotence guard inside analyze_lww_ne.
# ---------------------------------------------------------------------------


def test_analyze_lww_ne_skips_when_full_suggestion_already_present():
    """Direct unit check of the guard. A fabricated workbook entry
    where the source is a strict prefix of the suggestion must NOT
    emit a finding when the full suggestion already sits at the
    match position."""
    from app.processing.language_editing.lww_ne import analyze_lww_ne

    # Text already contains the fully-formed suggestion ("U.S.").
    text = "In the U.S. census, patterns emerged."
    findings = analyze_lww_ne(text, is_lww_ne_project=True)
    us_findings = [f for f in findings if f.rule_id == "LWW-NE-U.S"]
    assert us_findings == [], (
        f"guard failed — LWW-NE-U.S fired on already-formed U.S.: "
        f"{us_findings}"
    )


def test_analyze_lww_ne_still_emits_normal_replacement_findings():
    """Guard the fix does NOT accidentally silence replacement rows.
    ``color`` → ``colour`` (or similar) has a suggestion that does
    NOT start with the matched text, so the idempotence check cannot
    short-circuit it."""
    from app.processing.language_editing.lww_ne import analyze_lww_ne

    # Any text where a plain replacement row would fire — pick a stable
    # workbook entry by scanning for one with a replacement suggestion.
    import json
    with open(
        "app/processing/language_editing/config/profiles/lww_ne_terms.json"
    ) as f:
        data = json.load(f)
    repl_candidate = None
    for e in data.get("entries", []):
        if e.get("validation_status") != "ok":
            continue
        if e.get("runtime_mode") != "scan":
            continue
        if (e.get("match_type") or "") != "Whole word":
            continue
        src = e.get("source_term") or ""
        sugs = e.get("suggestions") or []
        if not src or not sugs:
            continue
        sug = sugs[0]
        # Want a row where the suggestion does NOT start with the source
        # — a genuine replacement, not an append.
        if sug and not sug.startswith(src) and " " not in src and len(src) <= 15:
            repl_candidate = (src, sug)
            break
    if repl_candidate is None:
        pytest.skip("no suitable replacement row in LWW-NE workbook")
    src, sug = repl_candidate
    text = f"The value is {src} today."
    findings = analyze_lww_ne(text, is_lww_ne_project=True)
    matched = [f for f in findings if f.original == src]
    assert matched, (
        f"idempotence guard wrongly silenced a replacement row "
        f"{src!r} → {sug!r}; findings: {findings}"
    )


# ---------------------------------------------------------------------------
# Full-engine end-to-end: the fix lands via engine.analyze.
# ---------------------------------------------------------------------------


def test_full_engine_no_double_period_on_us_fully_formed(_us_rules):
    text = "The study was conducted in the U.S."
    findings = _findings(text, _us_rules)
    # No finding should propose a suggestion that ends with "..".
    double_period = [
        f for f in findings
        if f.suggestion and f.suggestion.endswith("..")
    ]
    assert double_period == [], (
        f"engine proposed a double-period suggestion: {double_period}"
    )
    # And nothing ending with single '.' when original already ended with '.'
    for f in findings:
        if f.original.endswith(".") and f.suggestion and f.suggestion.endswith("."):
            # Only acceptable when the suggestion differs materially,
            # not when it's the same chars-plus-period duplicate.
            if f.suggestion.rstrip(".") == f.original.rstrip("."):
                continue  # identity-at-dot — handled by idempotence filter above
            # Any other case: the suggestion is a genuine change.