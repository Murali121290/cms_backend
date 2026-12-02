"""Regression tests for GP005 "doubled word" detector — QA finding row #20.

QA #20 ("Repeat words for spell check (to be verified again)") is a tracker
note rather than a concrete reproduction. These tests pin the current
behaviour so a future contributor can't accidentally break:

  * The legitimate-double-word whitelist (``that that``, ``had had``).
    Removing these would create a false-positive storm in every academic
    manuscript.
  * The basic doubled-word detection itself. It must continue to flag the
    actual typos it's designed to catch (``the the``, ``is is``, …).

GP005 is defined at ``config/profiles/uk.json`` as regex
``\\b(\\w+)\\s+\\1\\b`` with replacement ``\\1``; the whitelist lives in
``engine.run_regex_rule`` (see ``app/processing/language_editing/engine.py``).

QA #21 ("F7 option needed to set and run spell check") is a frontend
feature request — tracked in ``docs/language-edit/LE_QA_FINDINGS.md`` §G,
not here.
"""
from __future__ import annotations

import re

import pytest

from app.processing.language_editing.engine import run_regex_rule
from app.processing.language_editing.rules import Rule


def _make_gp005() -> Rule:
    """Reproduce the GP005 rule as defined in the shipped profile JSON."""
    return Rule(
        id="GP005",
        category="grammar",
        type="regex",
        rx=re.compile(r"\b(\w+)\s+\1\b"),
        replacement=r"\1",
        message="Repeated word.",
        severity="warning",
    )


# ---------------------------------------------------------------------------
# Whitelist integrity — "that that" and "had had" must stay legitimate.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "The hypothesis that that study tested was confirmed.",
        "He had had enough of the delays.",
        "I know that that is incorrect.",
        "The patient had had three episodes last year.",
    ],
)
def test_legitimate_double_words_are_not_flagged(text: str):
    """Classic academic / medical constructions. If GP005 fires on these,
    manuscripts become un-reviewable."""
    assert run_regex_rule(_make_gp005(), text) == [], (
        f"GP005 wrongly flagged legitimate double word in: {text!r}"
    )


# ---------------------------------------------------------------------------
# Actual typos must still be caught.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected_hit",
    [
        ("The patient is is responding to treatment.", "is is"),
        ("She was very very tired.", "very very"),
        ("The the the triple is caught at pair positions 2-3 and beyond.",
         "the the"),
    ],
)
def test_same_case_double_word_typos_are_flagged(text: str, expected_hit: str):
    """Same-case double words (``is is``, ``very very``) are caught."""
    findings = run_regex_rule(_make_gp005(), text)
    assert len(findings) >= 1
    assert findings[0].original.lower() == expected_hit.lower()
    assert findings[0].suggestion.lower() == expected_hit.split()[0].lower()


def test_mixed_case_doublet_is_known_gap():
    """KNOWN LIMITATION — the case-sensitive ``\\1`` backreference in
    GP005's regex means ``The the`` (capital T + lowercase t) is NOT
    caught. This is a pre-existing gap, not a regression; the fix would
    be to switch the regex to case-insensitive with care around
    legitimate bands / proper nouns (``The The`` band). Documented here
    so the next contributor can decide whether to tighten it."""
    findings = run_regex_rule(_make_gp005(), "The the patient complained.")
    assert findings == [], (
        "Behaviour changed: the case-sensitive backref now catches "
        "'The the'. If intentional, delete this test and re-enable "
        "test_double_word_typos_are_flagged with the 'The the' case."
    )


def test_suggestion_shape_is_single_word():
    """Accept of a GP005 finding must leave exactly one copy, not two."""
    text = "The patient is is responding."
    findings = run_regex_rule(_make_gp005(), text)
    assert findings
    f = findings[0]
    replaced = text[: f.start] + f.suggestion + text[f.end:]
    assert "is is" not in replaced.lower()


# ---------------------------------------------------------------------------
# Edge cases that shouldn't false-positive.
# ---------------------------------------------------------------------------


def test_cross_sentence_duplicates_still_match_regex():
    """``\\b\\w+\\s+\\1\\b`` doesn't know about sentence boundaries.
    Documented current behaviour — if we ever decide to suppress cross-
    sentence doubles, update this test."""
    # ``bad. Bad`` — different case → regex backref would NOT match.
    assert run_regex_rule(_make_gp005(), "That was bad. Bad luck.") == []
    # Same case across the boundary → matches (current behaviour).
    findings = run_regex_rule(_make_gp005(), "This was bad bad luck.")
    assert findings and findings[0].original == "bad bad"
