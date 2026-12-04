"""Regression tests for the AB05 "Single use" false-positive fix.

QA reported:

    genitourinary (GU): Frequency and description of urine …
    → AB05 suggests removing the (GU) → genitourinary

Root cause: the engine's AB05 rule had TWO branches:

  (a) ``lone_abbr`` — abbreviation typed ONCE without any definition
      anywhere in the document. Suggestion: spell it out. **Kept.**
  (b) ``lone_def``  — a correctly-formed ``expansion (ABBR)`` pair
      where the ABBR never appears again. Suggestion: drop the
      ``(ABBR)`` tail. **Removed.**

The ``lone_def`` branch was an engine-internal interpretation; the
Abbreviation_List workbook carries no ``drop_if_single_use`` field. It
fired on every correctly-introduced single-mention abbreviation
(GU, MRI, CT, ECG, EEG, EMG, BP, Hgb, …), telling reviewers to delete
editorially valid introductions. The removal applies uniformly to
every abbreviation / subject area — no hardcoded exemption list.

These tests pin down:
  * the FP shape stays silent for a representative cross-section of
    workbook entries from multiple subject areas,
  * genuine ``lone_abbr`` AB05 findings still fire,
  * defined-and-reused abbreviations stay silent (regression-guard
    for the pre-fix behaviour),
  * abbreviations with ``first_use_rule=no_expansion_needed`` still
    get the special-case skip.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import abbreviations as ab


def _collect(paragraphs: list[tuple[int, str]]) -> list[tuple[int, str, str, str]]:
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    out = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB05":
                out.append((pi, f.rule_id, f.original, f.suggestion))
    return out


# ---------------------------------------------------------------------------
# Correctly-introduced single-use abbreviations across subject areas
# must NOT trigger AB05.
# ---------------------------------------------------------------------------


_CORRECTLY_INTRODUCED_SINGLE_USE = [
    # (abbr, expansion, sentence).  Each abbreviation comes from a
    # different workbook subject area so the test exercises the fix
    # across the full breadth of the Abbreviation_List, not a single
    # specialty.
    ("GU",  "genitourinary",         "The patient had a genitourinary (GU) workup."),
    ("CT",  "computed tomography",   "He underwent computed tomography (CT) of the abdomen."),
    ("MRI", "magnetic resonance imaging", "An magnetic resonance imaging (MRI) study was ordered."),
    ("ECG", "electrocardiogram",     "An electrocardiogram (ECG) showed normal sinus rhythm."),
    ("EEG", "electroencephalogram",  "An electroencephalogram (EEG) recorded the activity."),
    ("EMG", "electromyography",      "She underwent electromyography (EMG) of the forearm."),
    ("BP",  "blood pressure",        "Her blood pressure (BP) was lower than normal."),
    ("Hgb", "hemoglobin",            "Her hemoglobin (Hgb) was slightly below the reference range."),
    ("HTN", "hypertension",          "The patient has hypertension (HTN) that is well controlled."),
    ("PNA", "pneumonia",             "The chest X-ray revealed pneumonia (PNA)."),
    ("IV",  "intravenous",           "An intravenous (IV) line was placed in the right forearm."),
    ("IM",  "intramuscular",         "A single intramuscular (IM) injection was given."),
]


@pytest.mark.parametrize("abbr,expansion,sentence", _CORRECTLY_INTRODUCED_SINGLE_USE)
def test_correctly_introduced_single_use_does_not_fire_ab05(
    abbr: str, expansion: str, sentence: str,
) -> None:
    """Every ``expansion (ABBR)`` form used exactly once must stay
    AB05-silent, regardless of the abbreviation or subject area."""
    findings = _collect([(0, sentence)])
    assert findings == [], (
        f"AB05 wrongly fired on correctly-introduced single-use "
        f"{abbr!r}: {findings}"
    )


# ---------------------------------------------------------------------------
# Genuine AB05: bare lone abbreviation with no definition → spell out.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "abbr,expansion,sentence",
    [
        ("CT",  "computed tomography",  "The patient had a CT scan yesterday."),
        ("GU",  "genitourinary",        "She saw the GU specialist."),
        ("MRI", "magnetic resonance imaging", "The MRI was unremarkable."),
        ("ECG", "electrocardiogram",    "The ECG was normal."),
    ],
)
def test_lone_bare_abbreviation_still_fires_ab05(
    abbr: str, expansion: str, sentence: str,
) -> None:
    """A bare abbreviation used once with no definition anywhere in
    the document is the exact case AB05 is designed for — the fix
    must not silence it."""
    findings = _collect([(0, sentence)])
    hits = [f for f in findings if f[2] == abbr]
    assert hits, (
        f"AB05 should still fire on lone bare {abbr!r}: findings = {findings}"
    )
    (_pi, _rid, orig, sug) = hits[0]
    assert orig == abbr
    assert sug.lower() == expansion.lower()


# ---------------------------------------------------------------------------
# Defined-and-reused abbreviations must stay silent (unchanged pre-fix
# behaviour — guard against regressing in the other direction).
# ---------------------------------------------------------------------------


def test_defined_and_reused_does_not_fire_ab05() -> None:
    paragraphs = [
        (0, "Computed tomography (CT) scans were done."),
        (1, "A second CT scan confirmed the diagnosis."),
    ]
    assert _collect(paragraphs) == []


def test_defined_then_only_expansion_reused_does_not_fire_ab05() -> None:
    paragraphs = [
        (0, "Blood pressure (BP) was recorded."),
        (1, "The blood pressure was lower than normal."),
    ]
    assert _collect(paragraphs) == []


# ---------------------------------------------------------------------------
# first_use_rule=no_expansion_needed entries stay AB05-silent
# regardless of how they're used.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "abbr,sentence",
    [
        # Each of these has first_use_rule=no_expansion_needed in the
        # workbook (verified via abbreviations_list.json). A bare lone
        # use must stay AB05-silent because the rule explicitly says
        # expansion is not needed.
        ("AIDS",     "The patient was diagnosed with AIDS in 2010."),
        ("CEO",      "The CEO signed the agreement."),
        ("COVID-19", "A COVID-19 test was performed on admission."),
        ("GPS",      "The ambulance used GPS to route around traffic."),
    ],
)
def test_no_expansion_needed_abbr_never_fires_ab05(
    abbr: str, sentence: str,
) -> None:
    """Abbreviations marked ``first_use_rule=no_expansion_needed`` in
    the workbook stay AB05-silent even as a bare single use — the
    workbook explicitly waives the spell-out requirement."""
    findings = _collect([(0, sentence)])
    hits = [f for f in findings if f[2] == abbr]
    assert hits == [], (
        f"AB05 wrongly fired on no_expansion_needed {abbr!r}: {hits}"
    )


# ---------------------------------------------------------------------------
# End-to-end guard: the removed branch never fires in any of the
# scenarios above. Equivalent to asserting no AB05 finding whose
# original contains '(' + ')'.
# ---------------------------------------------------------------------------


def test_no_ab05_finding_targets_a_parenthetical_definition_surface() -> None:
    """Document-wide invariant: AB05 should no longer propose
    collapsing an ``expansion (ABBR)`` surface. Sweep a batch of the
    representative sentences and assert every AB05 hit's ``original``
    is a plain abbreviation token, not an ``expansion (ABBR)`` form."""
    all_paragraphs: list[tuple[int, str]] = []
    for i, (_abbr, _exp, sent) in enumerate(_CORRECTLY_INTRODUCED_SINGLE_USE):
        all_paragraphs.append((i, sent))
    findings = _collect(all_paragraphs)
    bad = [f for f in findings if "(" in f[2] and ")" in f[2]]
    assert bad == [], (
        f"AB05 is still proposing to drop ``(ABBR)``: {bad}"
    )
