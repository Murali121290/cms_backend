"""Regression tests for the article (a/an) rule — ``run_article_rules``.

Backs the QA findings in ``Ninja Inkflow_LE module_1.xlsx`` rows #5, #8, #9,
#10 which reported the tool flagging "a lack", "a condom", "a preference",
and "a little" as needing to become "an". Investigation showed the current
rule in ``bias_and_articles.py`` uses a tight whitelist (``A_WRONG`` /
``AN_WRONG``) and already does NOT fire on any of the four phrases.

These tests exist to lock the correct behaviour so a future contributor can't
regress it by, say, replacing the whitelist with a naive first-letter check.
"""
from __future__ import annotations

import pytest

from manuscript_core.extractor import Segment
from manuscript_core.rules.bias_and_articles import run_article_rules


def _findings(text: str) -> list:
    seg = Segment(
        chapter_index=1,
        chapter_name="ch",
        source="body",
        para_index=0,
        page=1,
        text=text,
        mask=[False] * len(text),
    )
    return list(run_article_rules(seg))


# ---------------------------------------------------------------------------
# QA report (rows 5, 8, 9, 10) — must NOT flag these consonant-sound words.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This is a lack of resources that must be addressed.",
        "She requires a condom for the procedure.",
        "They have a preference for the second option.",
        "He slept a little before the meeting.",
    ],
)
def test_qa_consonant_sound_words_are_not_flagged(text: str):
    """QA rows #5/#8/#9/#10: `a lack`, `a condom`, `a preference`, `a little`
    all start with a consonant sound → 'a' is correct → rule must not fire."""
    assert _findings(text) == []


# ---------------------------------------------------------------------------
# Known-bad cases the rule SHOULD still catch.
# ---------------------------------------------------------------------------


def test_an_before_consonant_sound_is_flagged():
    findings = _findings("She is an university student.")
    assert len(findings) == 1
    assert findings[0].surface.lower() == "an university"
    assert findings[0].replacement == "a university"


def test_a_before_silent_h_is_flagged():
    findings = _findings("It was a hour long session.")
    assert len(findings) == 1
    assert findings[0].surface.lower() == "a hour"
    assert findings[0].replacement == "an hour"


def test_a_before_acronym_read_as_letters_is_flagged():
    # "MRI" is read as "em-ar-eye" → vowel sound → needs 'an'.
    findings = _findings("The doctor ordered a mri this morning.")
    assert len(findings) == 1
    assert findings[0].replacement.lower() == "an mri"


# ---------------------------------------------------------------------------
# Known-good cases that must NOT fire.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "She is a university student.",         # yoo-u = consonant sound
        "It was an hour long session.",         # silent h = vowel sound
        "He received an honor from the panel.", # silent h = vowel sound
        "She saw a one-time offer.",            # 'wun' = consonant sound
        "He is a user of the app.",             # yoo = consonant sound
        "She drives a European car.",           # yoo = consonant sound
        "The patient had an MRI scan.",         # em-ar-eye = vowel sound
        "Only an MBA could tell you.",          # em-be-ay = vowel sound
        "She has a historic opportunity.",      # 'h' pronounced (US usage)
    ],
)
def test_sanity_controls_not_flagged(text: str):
    assert _findings(text) == []


# ---------------------------------------------------------------------------
# Whitelist integrity — if someone drops or renames a word in the data,
# the sanity controls above will break noisily. These extra assertions make
# the failure message more direct.
# ---------------------------------------------------------------------------


def test_a_wrong_still_contains_classic_vowel_sound_entries():
    from manuscript_core.rules.bias_and_articles import A_WRONG

    for word in ("hour", "honor", "honest", "mri", "mra", "mrsa", "nicu", "icu"):
        assert word in A_WRONG, f"{word!r} should remain in A_WRONG"


def test_an_wrong_still_contains_classic_consonant_sound_entries():
    from manuscript_core.rules.bias_and_articles import AN_WRONG

    for word in ("university", "user", "unit", "european", "unique", "historic"):
        assert word in AN_WRONG, f"{word!r} should remain in AN_WRONG"
