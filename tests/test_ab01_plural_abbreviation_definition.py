"""Regression tests for the AB01 plural-abbreviation false-positive.

QA reported:

    Document sentence:
      ``Laboratory tests for red blood cells (RBCs), Hgb, and Hct
      reflect the blood's oxygen-carrying capacity.``

    Tool finding (incorrect):
      AB01: ``red blood cells → red blood cells (RBCs)``

The expansion AND the abbreviation were both already present — AB01
must stay silent. Two independent bugs collapsed onto this single
symptom, and both are fixed generically against the workbook's
``plural_abbreviation`` field so every abbreviation benefits:

  1. ``_find_abbreviation_occurrences`` compiled ``\\bRBC\\b`` —
     the ``\\b`` after ``C`` rejects ``RBCs`` entirely, so the
     surface-level scanner never saw the plural form. Pattern 1 in
     ``_detect_definitions`` iterates these hits, so no definition
     paren was recognised; ``s.definitions`` stayed empty; AB01
     fired because ``defined == False``.

  2. The definition-attribution loop in ``build_document_state`` also
     required ``\\b{abbr}\\b`` inside the detected surface to attach
     the definition to its canonical workbook abbreviation. Even if
     Pattern 1 did detect ``red blood cells (RBCs)`` (we fixed that
     too), the attribution would silently drop it because ``\\bRBC\\b``
     doesn't match ``RBCs``. The definition then stayed un-attached
     and AB01 fired anyway.

The fix feeds the workbook's ``plural_abbreviation`` entries into
BOTH stages via a shared ``variant_to_canonical`` map. Content-generic:
every workbook row that declares ``plural_abbreviation`` (e.g. RBC/RBCs,
ICU/ICUs, ABG/ABGs, PRBC/PRBCs, …) benefits automatically. Rows
that opt out (workbook field is empty or ``-``) are untouched.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import abbreviations as ab


# ---------------------------------------------------------------------------
# User-reported canonical case + close variants.
# ---------------------------------------------------------------------------


_USER_SENTENCE = (
    "Laboratory tests for red blood cells (RBCs), Hgb, and Hct "
    "reflect the blood's oxygen-carrying capacity."
)


def _ab01_findings_for(paragraphs):
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    out = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB01":
                out.append((pi, f))
    return out, state


def test_user_report_red_blood_cells_rbcs_no_ab01():
    """The exact sentence QA reported must NOT fire AB01 on
    ``red blood cells``."""
    paragraphs = [(0, _USER_SENTENCE), (1, "Follow-up labs track RBCs trend.")]
    ab01, state = _ab01_findings_for(paragraphs)
    rbc_ab01 = [f for _, f in ab01 if "red blood cell" in (f.original or "").lower()
                or "RBC" in (f.original or "")]
    assert rbc_ab01 == [], (
        f"AB01 wrongly fired on an already-defined RBC pair: {rbc_ab01}"
    )


def test_red_blood_cells_rbcs_records_definition_for_rbc():
    """Beyond "AB01 silent", ``s.definitions`` for RBC must now carry
    the ``red blood cells (RBCs)`` span so AB04 (repeated definition),
    AB02 (repeated expansion), and the first-occurrence reference row
    all see the pair. Without this, downstream rules would treat the
    first-use as if the document had no definition at all."""
    paragraphs = [(0, _USER_SENTENCE), (1, "Follow-up labs track RBCs trend.")]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    s = state.get("RBC")
    assert s is not None, "workbook RBC entry must still be registered"
    assert s.definitions, (
        "detector failed to record the RBC definition after plural fix"
    )
    pi, s_, e_, surface, kind = s.definitions[0]
    assert pi == 0
    assert surface == "red blood cells (RBCs)"
    assert kind == "exp_paren_abbr"


# ---------------------------------------------------------------------------
# Generic matrix — every workbook row with a plural abbreviation works.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence,expected_abbr",
    [
        # Each row below uses the plural form of BOTH the expansion and
        # the abbreviation — the exact shape the user hit. These rows
        # cover abbreviations whose default ``expansion + 's'`` plural
        # happens to be correct (``intensive care units``,
        # ``electrocardiograms`` …). Rows with irregular English plurals
        # (``computed tomographies``, ``arterial blood gases``) depend
        # on the workbook's ``plural_expansion_override`` column —
        # separate concern, not in scope for the AB01 abbr-match fix.
        ("The intensive care units (ICUs) were full.", "ICU"),
        ("The electrocardiograms (ECGs) were normal.", "ECG"),
        ("The blood pressures (BPs) stayed low.", "BP"),
        ("The emergency departments (EDs) were busy.", "ED"),
    ],
)
def test_plural_abbreviation_definition_recognised_generically(
    sentence: str, expected_abbr: str,
) -> None:
    """Cross-workbook check — the fix is NOT RBC-specific. Any workbook
    row that declares a ``plural_abbreviation`` must survive the
    ``expansion (ABBR-plural)`` form without emitting AB01 on the
    expansion."""
    paragraphs = [(0, sentence), (1, f"Follow-up checked the {expected_abbr}s.")]
    ab01, state = _ab01_findings_for(paragraphs)
    s = state.get(expected_abbr)
    # Some abbreviations the detector might not know (e.g. CT / ED /
    # MRI can be ambiguous) — skip quietly to keep the generic matrix
    # flexible against workbook churn.
    if s is None:
        pytest.skip(f"{expected_abbr} not registered in current workbook")
    assert s.definitions, (
        f"{expected_abbr}: detector failed to recognise plural-form "
        f"definition in {sentence!r}"
    )
    assert ab01 == [] or all(
        expected_abbr not in (f.original or "")
        and (s.chosen_entry.expansion or "").lower() not in (f.original or "").lower()
        for _, f in ab01
    ), (
        f"{expected_abbr}: AB01 wrongly fired on an already-defined pair "
        f"in {sentence!r}: {ab01}"
    )


# ---------------------------------------------------------------------------
# Negative guards — AB01 must still fire on genuinely undefined uses so
# the fix does not silently lower the bar.
# ---------------------------------------------------------------------------


def test_bare_abbreviation_without_definition_still_fires_ab01():
    """Genuine undefined case — RBC used three times with no expansion
    anywhere in the document. AB01 must still flag it."""
    paragraphs = [
        (0, "The RBC count is low."),
        (1, "RBC levels normalize quickly."),
        (2, "RBC reference ranges are published."),
    ]
    ab01, _ = _ab01_findings_for(paragraphs)
    rbc_ab01 = [f for _, f in ab01 if "RBC" in (f.original or "")]
    assert rbc_ab01, "AB01 must still fire on undefined bare-abbr usage"


def test_bare_plural_abbreviation_without_definition_still_fires_ab01():
    """Plural-only bare abbr — ``RBCs`` used three times with no
    definition. The new variant mapping makes ``RBCs`` count as the
    canonical abbr, so AB01 fires at the first use — just targeting the
    plural surface."""
    paragraphs = [
        (0, "RBCs are counted at admission."),
        (1, "RBCs vary in size across species."),
        (2, "RBCs transport oxygen."),
    ]
    ab01, state = _ab01_findings_for(paragraphs)
    s = state.get("RBC")
    assert s is not None
    assert s.abbr_occurrences, (
        "bare-plural RBCs must be recorded as RBC occurrences after fix"
    )
    assert any("RBCs" in (f.original or "") for _, f in ab01), (
        "AB01 must still fire on undefined bare-plural usage"
    )


def test_singular_definition_still_recognised():
    """Guard: the singular form (``red blood cell (RBC)``) was always
    recognised. Variant mapping must NOT regress it."""
    paragraphs = [
        (0, "The red blood cell (RBC) count is low."),
        (1, "Follow-up RBC is unchanged."),
    ]
    ab01, state = _ab01_findings_for(paragraphs)
    s = state["RBC"]
    assert s.definitions, "singular-form definition must still be detected"
    assert ab01 == [], f"AB01 wrongly fired on singular definition: {ab01}"


# ---------------------------------------------------------------------------
# Low-level unit — _find_abbreviation_occurrences variant mapping.
# ---------------------------------------------------------------------------


def test_find_abbreviation_occurrences_maps_variant_to_canonical():
    """Unit check on the new ``variant_to_canonical`` arg. ``RBCs``
    must register as ``RBC`` (canonical) so downstream code counts it
    as the same abbreviation."""
    text = "The RBCs transport oxygen."
    hits = ab._find_abbreviation_occurrences(
        text, ["RBC"], variant_to_canonical={"RBCs": "RBC"},
    )
    assert hits == [(4, 8, "RBC")], (
        f"plural surface must map to canonical abbr; got {hits!r}"
    )


def test_find_abbreviation_occurrences_singular_still_wins_when_both_present():
    """When both singular and plural appear, each occurrence maps to
    the canonical abbr — the hit list carries both positions."""
    text = "One RBC, then many RBCs."
    hits = ab._find_abbreviation_occurrences(
        text, ["RBC"], variant_to_canonical={"RBCs": "RBC"},
    )
    canonical_only = [h[2] for h in hits]
    assert canonical_only == ["RBC", "RBC"], (
        f"both surfaces must report canonical; got {hits!r}"
    )


def test_find_abbreviation_occurrences_backwards_compatible_without_variants():
    """Omitting ``variant_to_canonical`` keeps the pre-fix behaviour:
    only exact-word matches of the given abbrs fire. Safe for any
    legacy caller."""
    text = "The RBCs transport oxygen."
    hits = ab._find_abbreviation_occurrences(text, ["RBC"])
    assert hits == [], (
        "plural-only text must NOT match when no variant mapping is given"
    )


def test_find_abbreviation_occurrences_variant_does_not_leak_cross_abbr():
    """Guard: a variant mapping entry for one abbr must not cause the
    surface to be reported under a different abbr's key."""
    text = "The ICUs opened. The ICUs closed."
    hits = ab._find_abbreviation_occurrences(
        text,
        ["ICU", "ECG"],
        variant_to_canonical={"ICUs": "ICU", "ECGs": "ECG"},
    )
    assert all(h[2] == "ICU" for h in hits)
    assert len(hits) == 2
