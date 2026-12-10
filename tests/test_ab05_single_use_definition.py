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
    must not silence it.

    Suggestion shape is the workbook's paired first-use form
    ``expansion (ABBR)`` (matches ``first_use_form`` in
    Abbreviation_List and mirrors AB01's output), not a bare
    expansion — a lone bare use is a missing introduction, so the
    reviewer needs to see both the expansion and the ABBR together.
    """
    findings = _collect([(0, sentence)])
    hits = [f for f in findings if f[2] == abbr]
    assert hits, (
        f"AB05 should still fire on lone bare {abbr!r}: findings = {findings}"
    )
    (_pi, _rid, orig, sug) = hits[0]
    assert orig == abbr
    assert sug.lower() == f"{expansion.lower()} ({abbr.lower()})"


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


# ---------------------------------------------------------------------------
# Style-profile country formatting on the AB05 first-use suggestion.
#
# The Abbreviation_List workbook stores country initialisms in their bare
# form (``US Food and Drug Administration``). When the project's active
# style profile stack includes APA, AB05 must present the suggestion in
# APA 7's dotted-adjective form (``U.S. Food and Drug Administration``).
# All other profiles keep the workbook spelling verbatim.
# ---------------------------------------------------------------------------


def _collect_with_profile(
    paragraphs: list[tuple[int, str]],
    *,
    project_profile_keys: list[str],
) -> list[tuple[int, str, str, str]]:
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    out = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(
            t, para_idx=pi, document_state=state,
            project_profile_keys=project_profile_keys,
        ):
            if f.rule_id == "AB05":
                out.append((pi, f.rule_id, f.original, f.suggestion))
    return out


def test_ab05_non_apa_profile_keeps_workbook_country_form() -> None:
    """Non-APA style profiles emit the workbook's bare ``US Food and
    Drug Administration (FDA)`` first-use form."""
    sentence = "The approval was granted by the FDA last year."
    for profile in (["uk"], ["us"], ["ama"], ["chicago"], ["canadian"], []):
        findings = _collect_with_profile([(0, sentence)], project_profile_keys=profile)
        fda = [f for f in findings if f[2] == "FDA"]
        assert fda, f"AB05 missing for profile {profile}: {findings}"
        assert fda[0][3] == "US Food and Drug Administration (FDA)", (
            f"profile {profile} produced {fda[0][3]!r}"
        )


def test_ab05_apa_profile_uses_dotted_country_form() -> None:
    """APA profile rewrites the leading ``US`` to ``U.S.``."""
    sentence = "The approval was granted by the FDA last year."
    findings = _collect_with_profile(
        [(0, sentence)], project_profile_keys=["apa"],
    )
    fda = [f for f in findings if f[2] == "FDA"]
    assert fda, f"AB05 missing under APA profile: {findings}"
    assert fda[0][3] == "U.S. Food and Drug Administration (FDA)", fda


def test_ab05_apa_profile_does_not_touch_usa_or_unrelated_tokens() -> None:
    """The APA country rewrite is scoped to bare US/UK/UN/EU — longer
    initialisms (USA, USSR) and lookalikes stay unchanged."""
    import re
    from app.processing.language_editing.abbreviations import _apply_apa_country_style
    cases = [
        ("US Food and Drug Administration", "U.S. Food and Drug Administration"),
        ("UK Medicines and Healthcare products Regulatory Agency",
         "U.K. Medicines and Healthcare products Regulatory Agency"),
        ("United Nations (UN)", "United Nations (U.N.)"),
        ("European Union (EU) member", "European Union (E.U.) member"),
        # Do not touch longer initialisms or already-dotted forms.
        ("USA Today", "USA Today"),
        ("USSR era", "USSR era"),
        ("U.S. Centers for Disease Control", "U.S. Centers for Disease Control"),
        # Only runs under APA — a no-op for other profiles proven below.
    ]
    for original, expected in cases:
        assert _apply_apa_country_style(original, ["apa"]) == expected, original
    for original, _expected in cases:
        assert _apply_apa_country_style(original, ["us"]) == original, original
        assert _apply_apa_country_style(original, None) == original, original
    # Case-sensitive: ``us`` the pronoun stays untouched.
    assert _apply_apa_country_style("Tell us about it.", ["apa"]) == "Tell us about it."
    # Profile key matching is case-insensitive.
    assert _apply_apa_country_style("US agency", ["APA"]) == "U.S. agency"


# ---------------------------------------------------------------------------
# AB05 does not conflict with AB01 / AB02 / AB04.
#
# When the abbreviation is used enough times to trigger AB01 (first-use
# introduction), AB05 must stay silent — otherwise both rules would land
# a finding on the same first abbreviation occurrence.
# ---------------------------------------------------------------------------


def test_ab05_silent_when_ab01_handles_first_use() -> None:
    """Two uses of FDA → AB01 owns the first-use finding, AB05 silent."""
    paragraphs = [(0, "The FDA approved it. Later the FDA revised the label.")]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    all_findings = []
    for pi, t in paragraphs:
        all_findings.extend(ab.analyze_abbreviations(t, para_idx=pi, document_state=state))
    rules = {f.rule_id for f in all_findings}
    assert "AB05" not in rules, [
        (f.rule_id, f.original, f.suggestion) for f in all_findings
    ]
    ab01 = [f for f in all_findings if f.rule_id == "AB01"]
    assert ab01, "AB01 should fire for a reused abbreviation"
    assert ab01[0].suggestion == "US Food and Drug Administration (FDA)"


def test_ab01_apa_profile_also_applies_country_formatting() -> None:
    """Consistency check: AB01's first-use pair gets the same APA
    country-style treatment as AB05."""
    paragraphs = [(0, "The FDA approved it. Later the FDA revised the label.")]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    findings: list = []
    for pi, t in paragraphs:
        findings.extend(ab.analyze_abbreviations(
            t, para_idx=pi, document_state=state,
            project_profile_keys=["apa"],
        ))
    ab01 = [f for f in findings if f.rule_id == "AB01"]
    assert ab01, findings
    assert ab01[0].suggestion == "U.S. Food and Drug Administration (FDA)"
