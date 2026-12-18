"""Regression tests for the Punctuation / Capitalization emit-time
false-positive gate (``pu_ca_validator``) and the generic no-op
prevention it enforces across the PU-* / CA-* families.

Field report that motivated this work:

    PU-017 | Para 45 | (

a correctly-used opening parenthesis surfaced as a finding with only
an Ignore action. The user asked for GENERIC validation — any PU/CA
finding that can't propose a concrete, actionable change must be
suppressed before it reaches the UI, without broadly disabling the
underlying detectors.

The gate's contract (one failure = one drop):

  * identity suggestion (``original == suggestion`` after NFC+strip),
  * empty suggestion,
  * zero-width span with non-empty ``original``,
  * span offsets don't match the text slice at those offsets.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import pu_ca_validator as gate
from app.processing.language_editing import basic_grammar as bg
from app.processing.language_editing.rules import Finding


def _mkf(rule_id="PU-017", *, original="(", suggestion="(", start=0, end=1,
         category="sentence", advisory=True, message="x") -> Finding:
    """Finding factory for structural tests. Keeps the test readable
    by letting each case override only the attrs it cares about."""
    return Finding(
        rule_id=rule_id,
        category=category,
        start=start, end=end,
        original=original, suggestion=suggestion,
        message=message,
        severity="warning",
        autofixable=False,
        advisory=advisory,
    )


# ─── Core gate behaviour ────────────────────────────────────────────

def test_identity_pu_finding_is_dropped():
    """The headline FP: PU-017 ``( → (`` — gate rejects it."""
    log: list = []
    out = gate.validate_pu_ca_findings(
        [_mkf(rule_id="PU-017", original="(", suggestion="(", start=5, end=6)],
        "abc ((def",
        reject_log=log,
    )
    assert out == []
    assert any(r.reason == gate.REASON_PU_CA_IDENTITY for r in log)


def test_identity_ca_finding_is_dropped():
    """CA-* identity findings are also no-op noise — same drop rule."""
    log: list = []
    out = gate.validate_pu_ca_findings(
        [_mkf(rule_id="CA-005", original="HIV", suggestion="HIV", start=0, end=3, advisory=False)],
        "HIV test",
        reject_log=log,
    )
    assert out == []
    assert log and log[0].reason == gate.REASON_PU_CA_IDENTITY


def test_identity_is_detected_after_nfc_and_strip():
    """NFC-equivalent surfaces + whitespace-only deltas count as
    identity and are dropped."""
    nfc_f = _mkf(rule_id="PU-017", original="  (  ", suggestion="(", start=0, end=5)
    out = gate.validate_pu_ca_findings([nfc_f], "(  ")
    assert out == []


def test_concrete_rewrite_is_preserved():
    """A PU finding with a genuine delta passes through untouched."""
    text = 'He said "yes".'
    f = _mkf(
        rule_id="PU-010",
        original='".',
        suggestion='."',
        start=text.index('".'), end=text.index('".') + 2,
        advisory=False,
    )
    out = gate.validate_pu_ca_findings([f], text)
    assert out == [f]


def test_empty_suggestion_is_dropped():
    """A PU/CA finding with an empty ``suggestion`` is unreachable from
    the UI (no Accept target). Drop it."""
    f = _mkf(rule_id="PU-017", original="(", suggestion="", start=0, end=1)
    log: list = []
    out = gate.validate_pu_ca_findings([f], "(abc", reject_log=log)
    assert out == []
    assert log and log[0].reason == gate.REASON_PU_CA_EMPTY_SUGGESTION


def test_zero_width_span_with_surface_is_dropped():
    """An impossible shape — the surface claims chars but the span
    width is zero. Drop defensively; downstream consumers would
    misrender it."""
    f = _mkf(rule_id="PU-017", original="(", suggestion="()", start=5, end=5)
    log: list = []
    out = gate.validate_pu_ca_findings([f], "abc(def", reject_log=log)
    assert out == []
    assert log and log[0].reason == gate.REASON_PU_CA_ZERO_WIDTH


def test_span_text_mismatch_is_dropped():
    """When ``text[start:end]`` disagrees with ``original`` the span
    is wrong and the UI would highlight unrelated characters. Drop."""
    f = _mkf(rule_id="PU-017", original="(", suggestion="()", start=0, end=1)
    log: list = []
    # text[0:1] = 'a', not '('
    out = gate.validate_pu_ca_findings([f], "abc(def", reject_log=log)
    assert out == []
    assert log and log[0].reason == gate.REASON_PU_CA_SPAN_TEXT_MISMATCH


def test_non_pu_ca_findings_pass_through_untouched():
    """The gate is namespace-scoped — only PU-* / CA-* findings get
    filtered. Everything else (GS-*, SV-*, AB-*, …) flows through
    unchanged, even identity ones."""
    gs_identity = _mkf(rule_id="GS-003", original="Escherichia coli",
                       suggestion="Escherichia coli", start=0, end=16)
    out = gate.validate_pu_ca_findings([gs_identity], "Escherichia coli test")
    assert out == [gs_identity]


# ─── Integration: PU-017 through analyze_basic_grammar ──────────────

def test_pu017_single_char_identity_field_bug_is_prevented():
    """The exact field-reported shape — a correctly-used ``(`` in a
    balanced paragraph produces ZERO PU-017 findings AND no identity
    findings sneak through under any other id. Guards against the
    reviewer ever seeing ``PU-017 | ( | Ignore`` again when the
    paragraph is in fact balanced."""
    text = "The dose (e.g. aspirin) is given."
    findings = bg.analyze_basic_grammar(text)
    pu_findings = [f for f in findings if f.rule_id.startswith("PU-")]
    # No PU-017 on the balanced paragraph.
    assert all(f.rule_id != "PU-017" for f in pu_findings)
    # No PU finding anywhere has ``original == suggestion``.
    for f in pu_findings:
        assert f.original != f.suggestion, (
            f"identity PU finding leaked: {f.rule_id} {f.original!r}"
        )


def test_pu017_real_imbalance_still_fires_with_actionable_rewrite():
    """Legitimate unmatched bracket — the detector must still surface
    it, now with a concrete rewrite the reviewer can Accept. This is
    the 'preserve legitimate findings' half of the user's requirement
    list."""
    text = "The dose (5 mg was prescribed."
    hits = [f for f in bg.analyze_basic_grammar(text) if f.rule_id == "PU-017"]
    assert hits
    f = hits[0]
    assert f.original != f.suggestion, "must be a concrete rewrite"
    # Accepting the suggestion must actually balance the span.
    assert f.suggestion.count("(") == f.suggestion.count(")")
    # The inserted ')' lands before the sentence terminator.
    assert f.suggestion.endswith(").")
    assert f.advisory is False


def test_pu017_stays_silent_when_no_sentence_boundary_is_derivable():
    """Requirement #9: 'do not generate a misleading finding when the
    system cannot confidently establish a genuine issue'. A fragment
    with an orphan bracket but no sentence terminator anywhere can't
    be given a confident placement — stay silent."""
    for fragment in ["(", ")", "(]", "abc(", "[("]:
        hits = [f for f in bg.analyze_basic_grammar(fragment) if f.rule_id == "PU-017"]
        assert hits == [], fragment


# ─── Capitalization regressions: concrete rewrites must survive ──

def test_ca005_fires_with_concrete_acronym_rewrite():
    """Real CA-005 case — ``Hiv`` → ``HIV``. Guards against the gate
    accidentally dropping legitimate case-only rewrites."""
    hits = [f for f in bg.analyze_basic_grammar("The Hiv test was negative.")
            if f.rule_id == "CA-005"]
    assert hits
    assert hits[0].original != hits[0].suggestion
    assert hits[0].suggestion == "HIV"


def test_ca003_month_name_concrete_rewrite_passes_gate():
    """``january`` → ``January`` — concrete, must survive the gate."""
    hits = [f for f in bg.analyze_basic_grammar("The trial began in january.")
            if f.rule_id == "CA-003"]
    assert hits
    assert hits[0].original.lower() == "january"
    assert hits[0].suggestion == "January"


# ─── Rule-id namespace scope ────────────────────────────────────────

@pytest.mark.parametrize("rid,expected", [
    ("PU-017", True),
    ("PU-010", True),
    ("CA-003", True),
    ("CA-005", True),
    ("GS-003", False),
    ("SV-001", False),
    ("AB-05", False),
    ("", False),
])
def test_is_pu_ca_only_matches_the_target_families(rid, expected):
    assert gate._is_pu_ca(rid) is expected
