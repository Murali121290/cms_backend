"""Regression tests for AB14 proper-noun protection — QA finding row #3
in ``Ninja Inkflow_LE module_1.xlsx``.

QA reported that the tool lowercased ``Cancer`` inside the proper-noun
phrase ``National Cancer Institute`` when the phrase appeared in body text
(no surrounding parentheses).

Investigation: AB14 ("Title-cased common-term expansion mid-sentence →
lowercase") previously only skipped hits that fell inside a parenthetical
proper-name span (``(…)``). Body-text proper-noun phrases like ``National
Cancer Institute`` had no protection, so ``Cancer`` was wrongly flagged.

Fix: ``_flanked_by_titlecased_words`` — if the hit is flanked on BOTH
sides by Title-cased words, treat it as part of a proper-noun phrase and
skip the finding. The strictness (both sides, not one) preserves legitimate
flags for mis-capitalisations like ``He said Cancer kills``.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing.abbreviations import (
    _analyze_case_of_expansion,
    _flanked_by_titlecased_words,
)


# ---------------------------------------------------------------------------
# Helper unit tests.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,target",
    [
        ("The National Cancer Institute published guidelines.", "Cancer"),
        ("According to the National Cancer Institute data.", "Cancer"),
        ("The World Health Organization confirmed the data.", "Health"),
        ("Centers for Disease Control and Prevention issued a warning.", "Disease"),
        ("John Cancer Smith attended the meeting.", "Cancer"),
    ],
)
def test_flanked_detects_body_text_proper_noun_phrase(text: str, target: str):
    start = text.index(target)
    end = start + len(target)
    assert _flanked_by_titlecased_words(text, start, end) is True


@pytest.mark.parametrize(
    "text,target",
    [
        # Left neighbour lowercase:
        ("He said Cancer kills many patients.", "Cancer"),
        # Right neighbour lowercase:
        ("The National Cancer research continued.", "Cancer"),
        # Both neighbours lowercase:
        ("The patient has Cancer since last year.", "Cancer"),
        # No neighbour at all (end of sentence):
        ("He died of Cancer.", "Cancer"),
        # Sentence-initial has no left neighbour:
        ("Cancer Institute was founded in 1937.", "Cancer"),
    ],
)
def test_flanked_rejects_non_proper_noun_contexts(text: str, target: str):
    start = text.index(target)
    end = start + len(target)
    assert _flanked_by_titlecased_words(text, start, end) is False


# ---------------------------------------------------------------------------
# End-to-end AB14 behaviour.
# ---------------------------------------------------------------------------


def test_ab14_does_not_lowercase_cancer_in_body_text_proper_noun():
    """QA #3 primary scenario."""
    text = "The National Cancer Institute published guidelines."
    findings = _analyze_case_of_expansion(text, rule_overrides=None)
    assert findings == [], (
        f"AB14 should not lowercase 'Cancer' inside body-text "
        f"'National Cancer Institute'; got: {findings}"
    )


@pytest.mark.parametrize(
    "text",
    [
        "The National Cancer Institute published guidelines.",
        "According to the National Cancer Institute data.",
        "The World Health Organization confirmed the data.",
        "She joined the American Cancer Society board.",
    ],
)
def test_ab14_preserves_body_text_proper_noun_phrases(text: str):
    assert _analyze_case_of_expansion(text, rule_overrides=None) == []


def test_ab14_still_flags_real_midsentence_miscaps():
    """Protect against the fix over-triggering. Lone Title-cased words
    surrounded by lowercase must still be flagged as mis-caps."""
    cases = [
        "He said Cancer kills many patients.",
        "The patient has Cancer since last year.",
    ]
    for text in cases:
        findings = _analyze_case_of_expansion(text, rule_overrides=None)
        assert len(findings) == 1, f"expected one flag on {text!r}, got {findings}"
        assert findings[0].original == "Cancer"
        assert findings[0].suggestion == "cancer"


def test_ab14_sentence_initial_still_exempt():
    """Title Case at sentence start remains allowed (independent of the
    proper-noun protection added in this fix)."""
    assert _analyze_case_of_expansion(
        "Cancer is a serious disease.", rule_overrides=None
    ) == []


def test_ab14_citation_parenthetical_still_exempt():
    """The pre-existing APA-citation protection must continue to work."""
    assert _analyze_case_of_expansion(
        "See (National Cancer Institute, 2023) for details.",
        rule_overrides=None,
    ) == []


def test_ab14_single_titlecased_neighbour_still_flagged():
    """A single Title-cased neighbour on one side is ambiguous — we
    intentionally keep flagging those. Guards against relaxing the
    protection to ``either side`` later."""
    # "National Cancer research" — left is Title ("National"), right is
    # lower ("research"). Must still be flagged as a possible mis-cap.
    text = "The National Cancer research continued."
    findings = _analyze_case_of_expansion(text, rule_overrides=None)
    assert len(findings) == 1
    assert findings[0].original == "Cancer"
