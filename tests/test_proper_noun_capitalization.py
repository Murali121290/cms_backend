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


# ---------------------------------------------------------------------------
# Broader generic coverage — unrelated organisation / institution types.
# Added when QA #3 was re-raised: the user wanted explicit assurance that
# the fix is not CDC / NCI-specific. Each case uses a proper-noun phrase
# where at least one internal word happens to match a workbook expansion
# whose canonical form is lowercase (``cancer``, ``health``, ``disease``,
# ``treatment``, ``patient``). Every one must round-trip untouched.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,inside_word",
    [
        # US federal + major health agencies
        ("The National Cancer Institute published guidelines.", "Cancer"),
        ("The National Heart, Lung, and Blood Institute funds research.", "Heart"),
        ("The Centers for Disease Control and Prevention issued advice.", "Disease"),
        # International bodies (non-US)
        ("The World Health Organization confirmed the outbreak.", "Health"),
        ("The European Centre for Disease Prevention and Control monitors trends.", "Disease"),
        # Universities & medical schools
        ("Johns Hopkins University School of Medicine enrolled the cohort.", "Medicine"),
        ("The Harvard Medical School researchers analysed outcomes.", "Medical"),
        ("The University of California Cancer Center expanded its clinic.", "Cancer"),
        # Teaching hospitals / clinical centres
        ("Memorial Sloan Kettering Cancer Center reported remission rates.", "Cancer"),
        ("The Mayo Clinic Cancer Center is nationally ranked.", "Cancer"),
        # Professional societies
        ("The American Cancer Society board approved funding.", "Cancer"),
        ("The American Heart Association updated its guidelines.", "Heart"),
        ("The American Psychological Association released the manual.", "Psychological"),
        # Journals / publishers
        ("The New England Journal of Medicine featured the review.", "Journal"),
        # Pharmaceutical / for-profit
        ("Johnson and Johnson Consumer Health recalled the lot.", "Health"),
        # Long name with multiple connectors
        ("The National Institute of Allergy and Infectious Diseases funded the trial.", "Infectious"),
    ],
)
def test_ab14_generic_proper_noun_phrases_are_protected(text: str, inside_word: str):
    """AB14 must not lowercase an internal Title-cased word when the whole
    phrase forms a proper organisation / institution / publication name."""
    findings = _analyze_case_of_expansion(text, rule_overrides=None)
    offenders = [
        f for f in findings
        if f.original == inside_word and f.suggestion == inside_word.lower()
    ]
    assert not offenders, (
        f"AB14 wrongly lowercased {inside_word!r} inside {text!r}: {offenders}"
    )


def test_ab14_end_to_end_across_all_rule_families():
    """The guarantee the user actually sees: the full LE engine chain —
    not just AB14 in isolation — must produce zero case-change
    suggestions on these proper-noun phrases.

    This covers the case where a future contributor adds a NEW rule in
    some other module that unintentionally lowercases proper nouns. If
    any rule family (manuscript_core, UK/US spelling, basic_grammar,
    abbreviations) proposes a lowercase swap of a proper-noun word,
    this test fails loudly.
    """
    from app.processing.language_editing import basic_grammar, uk_us_spelling
    from app.processing.language_editing.engine import run_manuscript_core_rules

    phrases = [
        "The National Cancer Institute published guidelines on screening.",
        "The Centers for Disease Control and Prevention issued a safety advisory.",
        "The World Health Organization confirmed the outbreak.",
        "The Johns Hopkins Hospital admitted the patient to its cardiac unit.",
        "The American Heart Association released updated CPR guidelines.",
        "The New England Journal of Medicine featured the cohort review.",
    ]
    offenders: list[tuple[str, str, str, str, str]] = []
    for text in phrases:
        findings: list = []
        findings += run_manuscript_core_rules(text)
        findings += uk_us_spelling.analyze_uk_us_spelling(
            text, document_variant="en-US", rule_overrides=None,
        )
        state = basic_grammar.build_document_state([(0, text)])
        findings += basic_grammar.analyze_basic_grammar(
            text, document_state=state, document_variant="en-US", rule_overrides=None,
        )
        findings += _analyze_case_of_expansion(text, rule_overrides=None)

        for f in findings:
            orig = (f.original or "")
            sug = (f.suggestion or "")
            # Flag only genuine case-only changes on a Title-cased word.
            if (
                orig and sug and orig != sug
                and orig.lower() == sug.lower()
                and orig[:1].isupper()
            ):
                offenders.append((text, f.rule_id, f.category or "", orig, sug))

    assert not offenders, (
        "A rule produced a case-only lowercase suggestion on a proper noun:\n  "
        + "\n  ".join(
            f"{rid} ({cat}) {orig!r}→{sug!r} in {text!r}"
            for text, rid, cat, orig, sug in offenders
        )
    )


def test_ab14_preserves_connector_words_inside_longer_names():
    """``Centers for Disease Control`` — ``Disease`` is flanked by
    lowercase connector ``for`` on the left and Title-cased ``Control``
    on the right. The ``_flanked_by_titlecased_words`` walker must
    skip past connectors (``for``, ``of``, ``and``, ``the``, …) and
    find the next real word. If the walker ever stops at the first
    connector this test fails."""
    assert _flanked_by_titlecased_words(
        "Centers for Disease Control", 12, 19  # 'Disease'
    ) is True
    assert _flanked_by_titlecased_words(
        "The World Health Organization confirmed the outbreak.",
        10, 16,  # 'Health'
    ) is True
