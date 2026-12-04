"""Regression tests for the Medical Terms word-boundary false-positive
class.

QA reported:

    Document: ``The patient has ulcerative colitis and other issues.``
    Incorrect finding: ``e coli`` → ``E. coli`` (MT-0648 at [25:31])

Root cause: ``_detect_regex`` compiled ``match_type: "phrase"`` rows
as a bare escaped substring — no word-boundary guards. Every one of
the 420 phrase-type Detect_List rows was vulnerable to mid-word
substring stitching whenever the term's characters happened to appear
across a word break (``ulcerativ_e_ _coli_ tis`` →  ``e coli``).

Fix: compile EVERY detect regex (whole-word AND phrase) with
lookaround guards

    (?<![A-Za-z0-9_]) <escaped> (?![A-Za-z0-9_])

so the match always begins and ends at a true word-boundary
transition. Fully generic — every workbook row benefits, no per-term
code path. Lookaround is used rather than ``\\b`` because
``\\b<escaped>\\b`` is ambiguous when the source term starts or ends
with a non-word character (``.coli``, ``-ectomy``); the lookaround
phrases the rule as "the OUTSIDE char can't be a word char", which
handles both word- and punctuation-edged source terms correctly.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import medical_terms as mt


def _findings(text: str, *, rule_id: str | None = None):
    results = mt.analyze_medical_terms(text, para_idx=0)
    if rule_id is not None:
        results = [f for f in results if f.rule_id == rule_id]
    return results


# ---------------------------------------------------------------------------
# User's canonical FP: ulcerative colitis must not match "e coli".
# ---------------------------------------------------------------------------


def test_ulcerative_colitis_does_not_fire_e_coli_fp():
    text = "The patient has ulcerative colitis and other issues."
    findings = _findings(text, rule_id="MT-0648")
    assert findings == [], (
        f"MT-0648 ('e coli' → 'E. coli') wrongly fired inside "
        f"'ulcerative colitis': {findings}"
    )


# ---------------------------------------------------------------------------
# Broader word-boundary matrix — every one of these must stay silent
# because the phrase is actually spanning two adjacent words.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,reason",
    [
        ("Patients with ulcerative colitis improved.",
         "e-coli-stitched-from-ulcerative-colitis (the original QA report)"),
        ("He has broccoli for lunch and colitis under control.",
         "broccoli / colitis both have 'coli' substring"),
        ("Bronchoscopy revealed no obstruction.",
         "'cho' / 'oscopy' substrings must not match any workbook term"),
        ("The patient's colitis required surgery.",
         "colitis alone — 'e coli' cannot span across apostrophe-s"),
        ("A severe case of poliomyelitis.",
         "poliomyelitis contains 'coli' substring"),
        ("The bacterium Escherichia caused the outbreak.",
         "Escherichia alone — no species"),
    ],
)
def test_no_e_coli_substring_match_mid_word(text: str, reason: str) -> None:
    findings = _findings(text, rule_id="MT-0648")
    assert findings == [], (
        f"MT-0648 wrongly fired on {text!r}: {reason!r} — {findings}"
    )


# ---------------------------------------------------------------------------
# Legitimate matches MUST still fire — the fix must not silently lower
# the bar on actual misspellings / organism-name formatting issues.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected_original",
    [
        # Word-boundary surrounded by spaces (the common case).
        ("The sample contained e coli bacteria.", "e coli"),
        # At sentence start.
        ("e coli is a common gut bacterium.", "e coli"),
        # Next to commas and other punctuation.
        ("The organism, e coli, was isolated.", "e coli"),
        ("Found: e coli; stool culture positive.", "e coli"),
        ("Organisms (e coli, salmonella) were cultured.", "e coli"),
        # At the end of a sentence.
        ("Culture grew e coli.", "e coli"),
        # Within a parenthetical.
        ("Pathogens (including e coli) were targeted.", "e coli"),
    ],
)
def test_legit_e_coli_phrase_still_matches(text: str, expected_original: str) -> None:
    findings = _findings(text, rule_id="MT-0648")
    assert len(findings) == 1, (
        f"MT-0648 should fire once on legit 'e coli' in {text!r}; got {findings}"
    )
    assert findings[0].original == expected_original
    assert findings[0].suggestion == "E. coli"


# ---------------------------------------------------------------------------
# Generic — the fix is NOT 'e coli'-specific. Cross-term check: any
# phrase-type term must respect word boundaries.
# ---------------------------------------------------------------------------


def test_every_phrase_rule_has_boundary_guards():
    """Source-level audit: every compiled phrase-type rule must have
    word-boundary lookaround in its regex pattern."""
    for rule in mt._compiled_detect_rules():
        rx = rule["_rx"]
        pat = rx.pattern
        assert "(?<![A-Za-z0-9_])" in pat, (
            f"rule {rule.get('id')} missing left lookaround guard: {pat!r}"
        )
        assert "(?![A-Za-z0-9_])" in pat, (
            f"rule {rule.get('id')} missing right lookaround guard: {pat!r}"
        )


def test_phrase_rule_does_not_match_mid_word_substring():
    """Lower-level check: pick any phrase-type rule from the compiled
    list and verify its regex rejects a pathological 'substring stitched
    across two adjacent words' construction."""
    phrase_rules = [
        r for r in mt._compiled_detect_rules()
        if r.get("match_type") == "phrase"
    ]
    assert phrase_rules, "workbook must contain phrase-type rules to validate"

    # For a sample of up to 20 phrase rules, construct a text that has
    # the SOURCE-TERM substring split by inserting word characters on
    # both sides without breaking the characters. The regex MUST NOT
    # match this synthetic text — if it does, the word-boundary guard
    # has regressed.
    for rule in phrase_rules[:20]:
        src = rule["source_term"]
        if not src or any(c.isspace() for c in src[:1] + src[-1:]):
            # Source starts/ends with whitespace — skip (not a word-
            # boundary candidate anyway).
            continue
        if not (src[0].isalnum() and src[-1].isalnum()):
            # Source starts or ends with punctuation — the guard still
            # protects mid-word matches, but a synthetic "stitch" test
            # doesn't apply cleanly. Skip.
            continue
        stitched = f"word{src}word"
        rx = rule["_rx"]
        m = rx.search(stitched)
        assert m is None, (
            f"rule {rule.get('id')} ({src!r}) matched inside a stitched "
            f"word construction {stitched!r} — word-boundary regressed"
        )


# ---------------------------------------------------------------------------
# Unit test of _detect_regex directly — the lookaround guard must
# reject stitched substrings AND accept boundary-aligned matches.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source,text,should_match",
    [
        # Mid-word rejection.
        ("e coli", "ulcerative colitis", False),
        ("coli", "broccoli", False),
        # Boundary-aligned acceptance.
        ("e coli", "e coli", True),
        ("e coli", "an e coli strain", True),
        ("e coli", "an e coli, culture-positive", True),
        # Punctuation-adjacent still counts as boundary.
        ("e coli", "(e coli)", True),
        ("e coli", "test:e coli test", True),
    ],
)
def test_detect_regex_boundary_behaviour(
    source: str, text: str, should_match: bool,
) -> None:
    rx = mt._detect_regex(source, "phrase", match_case=False)
    m = rx.search(text)
    if should_match:
        assert m is not None, (
            f"_detect_regex({source!r}) should match in {text!r}; got None"
        )
    else:
        assert m is None, (
            f"_detect_regex({source!r}) should NOT match in {text!r}; "
            f"got {m.group(0)!r} at [{m.start()}:{m.end()}]"
        )


def test_detect_regex_whole_word_still_respects_boundary():
    """Whole-word rules were already boundary-anchored; the new
    lookaround is more robust but must preserve the old behaviour."""
    rx = mt._detect_regex("scoliosus", "whole_word", match_case=False)
    assert rx.search("The patient has scoliosus.") is not None
    # Mid-word must still fail.
    assert rx.search("The patient has scoliosusness.") is None
    assert rx.search("prescoliosus") is None


# ---------------------------------------------------------------------------
# End-to-end — serialised finding's `original` must be the actual
# matched surface, not a stitched artefact.
# ---------------------------------------------------------------------------


def test_finding_original_corresponds_to_matched_surface():
    """The `original` and `(start, end)` on the emitted Finding must
    describe the exact run of characters the regex matched. Guards
    against a regression where the substring stitch produced a finding
    whose offsets pointed at bytes that spelled 'e coli' but belonged
    to two different words."""
    text = "The sample contained e coli bacteria."
    findings = _findings(text, rule_id="MT-0648")
    assert len(findings) == 1
    f = findings[0]
    assert text[f.start:f.end] == f.original == "e coli"
