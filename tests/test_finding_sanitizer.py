"""Unit tests for the shared Language-Editing false-positive sanitizer.

These lock in the *structural* FP guarantees that must hold uniformly
across every finding source (engine workbook rules, spell_check,
term_matcher, LWW-NE, basic_grammar). Each reason code is exercised
individually AND a mixed-input integration test proves the sanitizer
drops exactly the right subset without altering the rest.

Rule-semantic correctness (nested quotes, grammatical fit, etc.) lives
per-rule by design and is covered by each rule family's own tests; the
sanitizer intentionally does NOT re-check those.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing.finding_sanitizer import (
    REASON_CONTROL_CHARS,
    REASON_EMPTY_SUGGESTION,
    REASON_IDENTITY,
    REASON_INTERNAL_MARKER_STRIPPED,
    REASON_INVERTED_SPAN,
    REASON_ZERO_WIDTH_WITH_SURFACE,
    RejectedFinding,
    is_identity_after_normalisation,
    sanitize_findings,
    strip_internal_markers,
)
from app.processing.language_editing.rules import Finding


def _mk(
    *,
    rule_id: str = "RX-01",
    category: str = "grammar",
    start: int = 0,
    end: int = 5,
    original: str = "hello",
    suggestion: str = "world",
    advisory: bool = False,
) -> Finding:
    return Finding(
        rule_id=rule_id, category=category,
        start=start, end=end,
        original=original, suggestion=suggestion,
        message="", severity="warning", autofixable=True,
        advisory=advisory,
    )


# ─── identity ─────────────────────────────────────────────────────────


class TestIdentity:
    def test_exact_identity_dropped(self):
        f = _mk(original="colour", suggestion="colour")
        log: list[RejectedFinding] = []
        assert sanitize_findings([f], reject_log=log) == []
        assert log and log[0].reason == REASON_IDENTITY

    def test_whitespace_only_difference_dropped(self):
        f = _mk(original="colour", suggestion="  colour  ")
        assert sanitize_findings([f]) == []

    def test_nfc_equivalent_forms_dropped(self):
        # "café" precomposed vs decomposed look identical when rendered;
        # the sanitizer must not ship them as a reviewable diff.
        precomposed = "café"
        decomposed = "café"
        assert precomposed != decomposed  # sanity: strings differ byte-wise
        f = _mk(original=precomposed, suggestion=decomposed)
        assert sanitize_findings([f]) == []

    def test_case_only_difference_kept(self):
        # "icu" → "ICU" is a legitimate casing correction, must survive.
        f = _mk(original="icu", suggestion="ICU")
        assert len(sanitize_findings([f])) == 1

    def test_advisory_identity_preserved(self):
        f = _mk(original="A long sentence.", suggestion="A long sentence.", advisory=True)
        assert sanitize_findings([f]) == [f]

    def test_advisory_via_callback_preserved(self):
        # Simulates the engine's ``is_advisory_finding`` hook that marks
        # certain rule_ids / categories as advisory without a per-row flag.
        f = _mk(rule_id="SL001", original="A long sentence.", suggestion="A long sentence.")
        kept = sanitize_findings([f], is_advisory=lambda x: x.rule_id == "SL001")
        assert kept == [f]


# ─── span shape ───────────────────────────────────────────────────────


class TestSpanShape:
    def test_inverted_span_dropped(self):
        f = _mk(start=20, end=10, original="bad", suggestion="good")
        log: list[RejectedFinding] = []
        assert sanitize_findings([f], reject_log=log) == []
        assert log[0].reason == REASON_INVERTED_SPAN

    def test_inverted_span_advisory_still_dropped(self):
        # Inverted span is always wrong, even for advisory findings —
        # the UI can't render a highlight with negative width.
        f = _mk(start=20, end=10, advisory=True, original="x", suggestion="x")
        assert sanitize_findings([f]) == []

    def test_zero_width_with_empty_original_kept_for_advisory(self):
        # Empty-paragraph highlight: zero-width span, empty surface,
        # intentionally advisory.
        f = _mk(start=5, end=5, original="", suggestion="", advisory=True)
        assert sanitize_findings([f]) == [f]

    def test_zero_width_with_surface_dropped(self):
        # Surface has 5 chars but start==end → position bug.
        f = _mk(start=5, end=5, original="hello", suggestion="world")
        log: list[RejectedFinding] = []
        assert sanitize_findings([f], reject_log=log) == []
        assert log[0].reason == REASON_ZERO_WIDTH_WITH_SURFACE

    def test_normal_span_passes(self):
        f = _mk(start=10, end=15, original="hello", suggestion="world")
        assert sanitize_findings([f]) == [f]


# ─── empty suggestion ─────────────────────────────────────────────────


class TestEmptySuggestion:
    def test_empty_suggestion_on_actionable_dropped(self):
        f = _mk(original="redundant", suggestion="")
        log: list[RejectedFinding] = []
        assert sanitize_findings([f], reject_log=log) == []
        assert log[0].reason == REASON_EMPTY_SUGGESTION

    def test_empty_suggestion_on_advisory_kept(self):
        f = _mk(original="A sentence.", suggestion="", advisory=True)
        assert sanitize_findings([f]) == [f]


# ─── control chars ────────────────────────────────────────────────────


class TestControlChars:
    @pytest.mark.parametrize("ch", ["\x00", "\x01", "\x07", "\x1f"])
    def test_control_char_in_original_dropped(self, ch: str):
        f = _mk(original=f"he{ch}llo", suggestion="hello")
        log: list[RejectedFinding] = []
        assert sanitize_findings([f], reject_log=log) == []
        assert log[0].reason == REASON_CONTROL_CHARS

    def test_control_char_in_suggestion_dropped(self):
        f = _mk(original="hello", suggestion="he\x00llo")
        assert sanitize_findings([f]) == []

    def test_tab_and_newline_are_legitimate(self):
        f = _mk(original="line1\nline2", suggestion="line1\tline2")
        assert sanitize_findings([f]) == [f]


# ─── mixed input ──────────────────────────────────────────────────────


def test_mixed_batch_keeps_valid_drops_invalid():
    """Integration sanity check: the sanitizer must not disturb the
    order of surviving findings and must not drop anything beyond the
    rejectable ones."""
    valid_a = _mk(rule_id="A", original="colour", suggestion="color", start=0, end=6)
    identity = _mk(rule_id="B", original="x", suggestion="x", start=10, end=11)
    valid_b = _mk(rule_id="C", original="organise", suggestion="organize", start=20, end=28)
    inverted = _mk(rule_id="D", start=40, end=30, original="z", suggestion="y")
    empty_sug = _mk(rule_id="E", original="hmm", suggestion="", start=50, end=53)
    valid_c = _mk(rule_id="F", original="centre", suggestion="center", start=60, end=66)

    log: list[RejectedFinding] = []
    out = sanitize_findings(
        [valid_a, identity, valid_b, inverted, empty_sug, valid_c],
        reject_log=log,
    )
    assert [f.rule_id for f in out] == ["A", "C", "F"]
    assert [r.reason for r in log] == [
        REASON_IDENTITY, REASON_INVERTED_SPAN, REASON_EMPTY_SUGGESTION,
    ]
    assert [r.rule_id for r in log] == ["B", "D", "E"]


def test_duck_typed_findings_are_accepted():
    """The sanitizer works on any object that quacks like Finding
    (``getattr`` lookups with defaults). Spell-check + term-matcher
    both produce Finding instances today, but LanguageEditFinding and
    ad-hoc tuples should still pass through cleanly."""
    class Fake:
        rule_id = "RX"
        category = "typo"
        start = 0
        end = 5
        original = "colour"
        suggestion = "color"
        advisory = False

    assert len(sanitize_findings([Fake()])) == 1


def test_is_identity_after_normalisation_public_helper():
    assert is_identity_after_normalisation("abc", "abc")
    assert is_identity_after_normalisation(" abc ", "abc")
    assert is_identity_after_normalisation("café", "café")
    assert not is_identity_after_normalisation("abc", "abd")
    assert not is_identity_after_normalisation("icu", "ICU")


# ─── engine integration ──────────────────────────────────────────────


def test_engine_drop_identity_findings_delegates_to_sanitizer():
    """The legacy ``_drop_identity_findings`` shim must continue to
    behave the same from the caller's perspective — identity drop,
    advisory preserve — now powered by the shared sanitizer."""
    from app.processing.language_editing import engine as _engine
    dropped = _engine._drop_identity_findings([
        _mk(rule_id="X", original="same", suggestion="same"),
        _mk(rule_id="Y", original="diff", suggestion="other"),
        _mk(rule_id="SL001", original="same", suggestion="same"),  # advisory via callback
    ])
    assert [f.rule_id for f in dropped] == ["Y", "SL001"]


# ─── row-level advisory classification (serializer invariant) ─────────


class TestIsAdvisoryFindingRow:
    """``is_advisory_finding_row`` closes the gap between emit-time
    ``Finding.advisory=True`` flags (which are NOT persisted in the
    LanguageEditFinding table) and the serializer's `advisory` field
    returned to the UI.

    Invariant: every stored row with ``original == suggestion`` is
    advisory, because the sanitizer drops every non-advisory identity
    finding before persistence. Without this, PU-017 unbalanced-bracket
    rows (and similar basic_grammar RULE_BASED detectors) showed up in
    the UI as ``( → (`` diff cards instead of message-only highlights.
    """

    def test_static_rule_id_still_advisory(self):
        from app.processing.language_editing import engine
        assert engine.is_advisory_finding_row("SL001", "sentence", "x", "x")
        assert engine.is_advisory_finding_row("passive_voice", "sentence", "x", "y")

    def test_static_category_still_advisory(self):
        from app.processing.language_editing import engine
        assert engine.is_advisory_finding_row("term:1:2", "term", "diabetes", "diabetes")

    def test_identity_row_classified_as_advisory(self):
        """PU-017 and other basic_grammar RULE_BASED advisory emits."""
        from app.processing.language_editing import engine
        assert engine.is_advisory_finding_row("PU-017", "sentence", "(", "(")
        assert engine.is_advisory_finding_row("GK-001", "sentence", '"', '"')
        assert engine.is_advisory_finding_row("GK-003", "sentence", ", and ", ", and ")

    def test_identity_row_handles_whitespace_trim(self):
        from app.processing.language_editing import engine
        assert engine.is_advisory_finding_row("PU-017", "sentence", " ( ", "(")

    def test_non_identity_non_known_rule_not_advisory(self):
        """Regular actionable findings must stay non-advisory so the UI
        still renders the diff + Accept/Edit actions."""
        from app.processing.language_editing import engine
        assert not engine.is_advisory_finding_row("GP001", "grammar", "a  b", "a b")
        assert not engine.is_advisory_finding_row("SV-00001", "spelling", "colour", "color")
        assert not engine.is_advisory_finding_row("AB01", "abbreviations", "FDA", "US Food and Drug Administration (FDA)")

    def test_empty_strings_both_sides_classified_as_advisory(self):
        """Empty-paragraph highlight style. Both sides empty → identity
        is trivially true → advisory."""
        from app.processing.language_editing import engine
        assert engine.is_advisory_finding_row("EP-001", "sentence", "", "")


# ─── internal marker safety net (``⇧ / ⇪ / ⇩`` leakage) ────────────


class TestInternalMarkerStripping:
    """Field bug: CA-005 shipped ``⇪Hiv`` because the workbook's
    UPPERCASE sentinel wasn't interpreted. The primary fix lives in
    ``basic_grammar._apply_replacement``; these tests guard the
    DEFENSE-IN-DEPTH scrub in the sanitizer so a future rule author in
    ANY workbook that forgets to interpret the sentinel still can't
    paste ``⇪`` into the document."""

    def test_strip_internal_markers_removes_each_sentinel(self):
        assert strip_internal_markers("⇪Hiv") == "Hiv"
        assert strip_internal_markers("⇧January") == "January"
        assert strip_internal_markers("⇩patients") == "patients"
        # Mid-string, multiple, mixed.
        assert strip_internal_markers("a⇧b⇪c⇩d") == "abcd"
        # No-op fast path.
        assert strip_internal_markers("plain text") == "plain text"
        assert strip_internal_markers("") == ""

    def test_sanitize_scrubs_marker_from_suggestion_and_keeps_finding(self):
        f = _mk(original="Hiv", suggestion="⇪Hiv")
        log: list[RejectedFinding] = []
        out = sanitize_findings([f], reject_log=log)
        # Scrubbing changed the suggestion to "Hiv"; identity check now
        # drops the finding because original == suggestion post-scrub.
        assert out == []
        reasons = [r.reason for r in log]
        assert REASON_INTERNAL_MARKER_STRIPPED in reasons
        assert REASON_IDENTITY in reasons

    def test_sanitize_scrubbed_actionable_finding_survives(self):
        """When a sentinel-carrying suggestion scrubs to a value that
        still differs from the original, the finding passes through
        with the clean suggestion. Models a workbook that fails to
        interpret ``⇪`` for a Hiv→HIV conversion AND the suggestion
        would be something distinct from original after scrub."""
        f = _mk(original="Hiv", suggestion="⇪HIV")  # marker on already-upper text
        log: list[RejectedFinding] = []
        out = sanitize_findings([f], reject_log=log)
        assert len(out) == 1
        assert out[0].suggestion == "HIV"
        assert "⇪" not in out[0].suggestion
        # The scrub event IS logged even though the finding survived.
        assert any(r.reason == REASON_INTERNAL_MARKER_STRIPPED for r in log)

    def test_sanitize_never_lets_marker_reach_output(self):
        """End-to-end invariant: for any mix of valid / sentinel-tainted
        findings, every surviving suggestion is marker-free."""
        batch = [
            _mk(rule_id="A", original="colour", suggestion="color"),
            _mk(rule_id="B", original="Hiv",    suggestion="⇪HIV"),
            _mk(rule_id="C", original="january", suggestion="⇧January"),
            _mk(rule_id="D", original="Patients", suggestion="⇩patients"),
            _mk(rule_id="E", original="x",       suggestion="⇪x"),  # scrubs to identity
        ]
        out = sanitize_findings(batch)
        assert [f.rule_id for f in out] == ["A", "B", "C", "D"]
        for f in out:
            assert "⇧" not in f.suggestion and "⇪" not in f.suggestion and "⇩" not in f.suggestion
