"""Regression tests for the term-matcher dotted-initialism word-boundary.

QA report:

    Document:    ``The study was conducted in the U.S.``
    Tool finding: term:1:254 — ``U.S → U.S`` (view-only highlight,
                  original == suggestion, no actionable suggestion)

The term list had a single entry ``U.S`` (no trailing period). Prior
anchor rule compiled it as ``\\bU\\.S\\b``. In the text ``U.S.``:

  * ``\\b`` at position 0 (BOS) satisfies a word boundary.
  * ``U\\.S`` matches positions 0-3.
  * ``\\b`` at position 3 sits between ``S`` (word char) and ``.``
    (non-word char) → word boundary → match.

The 3-char prefix of the user's 4-char token was accepted. The
serializer emitted a view-only term highlight whose
``original_text`` and ``suggestion`` are both ``U.S`` — exactly what
QA flagged as "the tool generates a suggestion to modify it even
though the text already complies with the style".

Fix: when a term contains an interior ``.``, treat it as an
initialism — reject matches extended by a trailing ``.`` on the
right (so ``U.S.`` / ``U.S.A.`` don't produce a ``U.S`` match) AND
reject matches preceded by a leading ``.`` on the left (so
``.U.S`` doesn't match the tail of a longer dotted token). Terms
without an interior ``.`` keep the original ``\\b`` semantics so
ordinary words at sentence end (``color.``, ``patient.``) still
match correctly.

Purely data-driven — every workbook or project-list term with an
interior ``.`` benefits automatically. Terms ending in ``.``
(``et al.``, ``e.g.``, ``Ph.D.``) still match their exact form
even in ``et al..`` typo territory because the term's own trailing
``.`` already consumed the first dot.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing.term_matcher import (
    compile_term_list,
    find_term_matches,
)


def _match(text: str, terms):
    """Convenience: return list of ``(term_id, matched_text)``."""
    cl = compile_term_list(1, "t", terms)
    return [(m["term_id"], m["matched_text"]) for m in find_term_matches(text, [cl])]


# ---------------------------------------------------------------------------
# User-reported case: ``U.S`` term must NOT match inside ``U.S.``.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "The study was conducted in the U.S.",
        "Death rates are higher in the U.S.",
        "The U.S. census data is public.",
        "She moved to the U.S. last year.",
        "The U.S. and Canada signed the treaty.",
        "More than 40,000 people in the U.S. die by suicide every year.",
    ],
)
def test_dotted_prefix_does_not_match_fully_punctuated_token(sentence: str):
    """QA case — the ``U.S`` term entry must NOT fire inside ``U.S.``.
    Covers the exact FP the user reported."""
    assert _match(sentence, [(254, "U.S")]) == [], (
        f"term 'U.S' wrongly matched inside fully-punctuated 'U.S.' in {sentence!r}"
    )


# ---------------------------------------------------------------------------
# Genuine standalone matches must still fire — the fix cannot silently
# lower the bar on actual term-list membership signals.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "They moved to the U.S today.",      # user forgot the period — term matches
        "U.S government policy changed.",    # sentence-initial, no period
        "the U.S-based policy",              # hyphen-compound right-side
        "writing U.S in shorthand",          # mid-sentence
    ],
)
def test_dotted_prefix_matches_when_not_extended_by_dot(text: str):
    """When the user's text is NOT a fully-punctuated token, the term
    still matches — the fix must not over-reject."""
    matches = _match(text, [(254, "U.S")])
    assert len(matches) >= 1, (
        f"term 'U.S' should match standalone usage in {text!r}; got {matches}"
    )
    assert matches[0][0] == 254


# ---------------------------------------------------------------------------
# Generic matrix across other dotted initialisms / titles.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "term,full_form,should_match",
    [
        # (term, surrounding text containing fully-punctuated token, expected)
        ("i.e",  "i.e., the first case",  False),  # strict prefix of i.e.
        ("e.g",  "See e.g. Smith 2024",   False),  # strict prefix of e.g.
        ("Ph.D", "Ph.D. program",          False),  # strict prefix of Ph.D.
        ("D.C",  "Washington D.C. is cold", False),  # strict prefix of D.C.
        ("U.S",  "U.S.A. is big",         False),  # strict prefix of U.S.A.
    ],
)
def test_other_dotted_initialisms_also_safe(term, full_form, should_match):
    """The fix is generic — every dotted term in every workbook / project
    list benefits automatically, not just ``U.S``."""
    matches = _match(full_form, [(999, term)])
    actual = len(matches) > 0
    assert actual == should_match, (
        f"term {term!r} in {full_form!r}: expected match={should_match}, got {matches}"
    )


# ---------------------------------------------------------------------------
# Negative guards — ordinary words and ``.``-ending terms must still work.
# The fix is scoped to interior-dot terms; everything else behaves as before.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,term,expected_hits",
    [
        # Ordinary word at sentence end — still matches.
        ("The color.", "color", 1),
        # Ordinary word mid-sentence — still matches.
        ("The color is red.", "color", 1),
        # Term ending in ``.`` matches even next to another ``.`` (double-
        # period typo context) — the term's own ``.`` already consumed one.
        ("See Smith et al. 2024",  "et al.", 1),
        ("See Smith et al..",      "et al.", 1),
        ("For example e.g., red.", "e.g.",   1),
        # Multi-word phrase without dots — regular whole-word.
        ("The ad hoc committee met.", "ad hoc", 1),
    ],
)
def test_non_dotted_and_dot_ending_terms_unaffected(text, term, expected_hits):
    matches = _match(text, [(1, term)])
    assert len(matches) == expected_hits, (
        f"term {term!r} in {text!r}: expected {expected_hits} match(es), got {matches}"
    )


# ---------------------------------------------------------------------------
# Left-edge guard — a dotted term must not match the TAIL of a longer
# dotted token either.
# ---------------------------------------------------------------------------


def test_left_edge_rejects_dotted_tail():
    """``U.S`` as a term must not match the tail inside something like
    ``A.U.S alone`` or ``X.U.S``. A longer dotted token on the left
    should keep the shorter term from firing."""
    assert _match(".U.S alone", [(254, "U.S")]) == []
    assert _match("A.U.S word",  [(254, "U.S")]) == []


# ---------------------------------------------------------------------------
# More-specific entry wins over a dotted prefix in the same list.
# If the list has BOTH ``U.S`` and ``U.S.``, the text ``U.S.`` must
# match the full-form entry (so the view-only highlight points at
# the right row), not the shorter prefix.
# ---------------------------------------------------------------------------


def test_fully_punctuated_term_wins_over_prefix():
    matches = _match("The U.S. census data is public.", [
        (101, "U.S"),
        (102, "U.S."),
    ])
    # The fully-punctuated term must win and be the sole match for
    # ``U.S.``. The ``U.S`` entry must not also fire.
    assert matches == [(102, "U.S.")], (
        f"fully-punctuated 'U.S.' entry must win; got {matches}"
    )


# ---------------------------------------------------------------------------
# Hyphen-compound expansion still works — the fix didn't touch that
# code path, but verify the integration.
# ---------------------------------------------------------------------------


def test_hyphen_compound_expansion_still_works():
    matches = _match("The self-aware patient was calm.", [(108, "self")])
    # ``self`` inside ``self-aware`` should expand to the full compound.
    assert len(matches) == 1
    assert matches[0][1] == "self-aware"
