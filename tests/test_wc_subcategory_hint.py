"""Tests for the Word/Phrase Choice workbook metadata helpers.

The GET /findings serializer surfaces two new fields for every Basic
Grammar workbook finding:

  * ``rule_subcategory`` — the workbook's ``rule_subcategory`` column
    (``wordiness`` / ``informal expression`` / ``intensifier or filler``
    / ``vague word`` / ``redundancy`` / ``collocation`` /
    ``inclusive wording`` / ``jargon`` / ``nominalization``).
  * ``editorial_hint`` — the workbook's ``explanation`` column, used
    as a short reviewer-facing hint on cards whose rule has no
    concrete replacement.

Both fields power the "Does this need to be revised?" UX on WC-*
findings where the workbook deliberately leaves the replacement
empty (reviewer judgement required). The helpers are purely
data-driven so every subcategory value comes from the imported
workbook — no hardcoded list.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import basic_grammar


# ---------------------------------------------------------------------------
# rule_subcategory_for — deletion-only rows must still surface a subcategory.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rule_id,expected",
    [
        ("WC-079", "intensifier or filler"),
        ("WC-080", "intensifier or filler"),
        ("WC-081", "intensifier or filler"),
        ("WC-082", "vague word"),
        ("WC-083", "vague word"),
        ("WC-071", "informal expression"),
        ("WC-072", "informal expression"),
        ("WC-059", "redundancy"),
        ("WC-028", "wordiness"),
        ("WC-093", "collocation"),
        # Baseline: a non-deletion WC rule still exposes its subcategory.
        ("WC-001", "wordiness"),
        ("WC-004", "wordiness"),
    ],
)
def test_rule_subcategory_for_workbook_rows(rule_id: str, expected: str) -> None:
    assert basic_grammar.rule_subcategory_for(rule_id) == expected


def test_rule_subcategory_for_non_workbook_rule_returns_none() -> None:
    assert basic_grammar.rule_subcategory_for("AB01") is None
    assert basic_grammar.rule_subcategory_for("SL002") is None
    assert basic_grammar.rule_subcategory_for("") is None
    assert basic_grammar.rule_subcategory_for(None) is None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# rule_editorial_hint_for — must be non-empty for every Word/Phrase Choice
# rule so the UI always has something to show the reviewer.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rule_id,expected_substring",
    [
        ("WC-079", "intensifier"),
        ("WC-080", "filler"),
        ("WC-082", "vague"),
        ("WC-071", "informal"),
    ],
)
def test_rule_editorial_hint_for_wc(rule_id: str, expected_substring: str) -> None:
    hint = basic_grammar.rule_editorial_hint_for(rule_id)
    assert hint, f"expected a non-empty hint for {rule_id}"
    assert expected_substring.lower() in hint.lower(), (
        f"hint for {rule_id} should mention {expected_substring!r}; got {hint!r}"
    )


def test_rule_editorial_hint_for_non_workbook_rule_returns_none() -> None:
    assert basic_grammar.rule_editorial_hint_for("AB01") is None
    assert basic_grammar.rule_editorial_hint_for("") is None


# ---------------------------------------------------------------------------
# Every WC-* workbook row carries both pieces of metadata — guards against
# future workbook imports silently dropping these columns.
# ---------------------------------------------------------------------------


def test_every_wc_rule_has_subcategory_and_hint() -> None:
    metadata = basic_grammar._rule_metadata_by_id()
    missing_subcat: list[str] = []
    missing_hint: list[str] = []
    for rid, meta in metadata.items():
        if not rid.startswith("WC-"):
            continue
        if not meta.get("rule_subcategory"):
            missing_subcat.append(rid)
        if not (meta.get("explanation") or meta.get("rule_name")):
            missing_hint.append(rid)
    assert missing_subcat == [], (
        f"WC rows missing rule_subcategory: {missing_subcat[:10]}"
    )
    assert missing_hint == [], (
        f"WC rows missing both explanation and rule_name: {missing_hint[:10]}"
    )


# ---------------------------------------------------------------------------
# Subcategory values come from the imported workbook — no hardcoded list.
# ---------------------------------------------------------------------------


def test_subcategory_set_matches_workbook_universe() -> None:
    """The set of subcategory values exposed by rule_subcategory_for()
    across WC-* rules must match the set of values in the imported
    workbook — i.e., the helper is NOT filtering to a hardcoded
    allowlist. If the workbook grows a new subcategory the helper
    surfaces it automatically."""
    metadata = basic_grammar._rule_metadata_by_id()
    subcats_from_workbook = {
        (meta.get("rule_subcategory") or "").strip()
        for rid, meta in metadata.items()
        if rid.startswith("WC-")
    }
    subcats_from_workbook.discard("")
    subcats_from_helper = {
        basic_grammar.rule_subcategory_for(rid)
        for rid, meta in metadata.items()
        if rid.startswith("WC-") and meta.get("rule_subcategory")
    }
    subcats_from_helper.discard(None)
    assert subcats_from_workbook == subcats_from_helper
