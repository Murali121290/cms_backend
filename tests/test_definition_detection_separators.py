"""Regression tests for the definition detector's in-paren separator
handling. QA reported AB01 firing on

    inflammatory bowel disease (IBD; either ulcerative colitis or Crohn disease)

because the detector's Pattern 1 ``after-abbr`` check only accepted a
single character immediately after the abbreviation (closer, ``,`` or
``;``) and rejected any whitespace between the abbr and the
separator, any extended separator (``:``, em-dash, en-dash, hyphen),
and any ``(ABBR )`` trailing-space form.

Fix: after the abbr, skip optional whitespace, then accept EITHER the
matching closer or any member of the extended separator set
(``, ; : — – -``). When a separator is seen, walk forward for the
matching closer. The APA citation guard
(``_CITATION_SUFFIX_AFTER_ABBR_RE``) still runs against the full
suffix so ``(CDC, 2024a)`` / ``(CDC , 2024a)`` / ``(CDC; 2024a)`` are
still correctly rejected as citations, not definitions.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing import abbreviations as ab


# ---------------------------------------------------------------------------
# Separator variants — each must register a definition and NOT fire AB01.
# ---------------------------------------------------------------------------


_VALID_DEFINITION_VARIANTS = [
    # No space before separator — already worked, guards against regression.
    "Inflammatory bowel disease (IBD; either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD, either ulcerative colitis or Crohn disease).",
    # Space between abbr and separator.
    "Inflammatory bowel disease (IBD ; either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD , either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD  ; either ulcerative colitis or Crohn disease).",
    # Extended separators.
    "Inflammatory bowel disease (IBD — either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD – either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD - either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD: either ulcerative colitis or Crohn disease).",
    "Inflammatory bowel disease (IBD—either ulcerative colitis or Crohn disease).",
    # Trailing whitespace before closer.
    "Inflammatory bowel disease (IBD ).",
    "Inflammatory bowel disease (IBD  ).",
    # Square brackets everywhere above should also work.
    "Inflammatory bowel disease [IBD; either ulcerative colitis or Crohn disease].",
    "Inflammatory bowel disease [IBD ; either ulcerative colitis or Crohn disease].",
    "Inflammatory bowel disease [IBD — either ulcerative colitis or Crohn disease].",
    # Mid-sentence (not sentence-initial) variants.
    "Patients with inflammatory bowel disease (IBD; either ulcerative colitis or Crohn disease) present with pain.",
    "Patients with inflammatory bowel disease (IBD — either ulcerative colitis or Crohn disease) present with pain.",
]


@pytest.mark.parametrize("text", _VALID_DEFINITION_VARIANTS)
def test_valid_definition_variant_recognised(text: str) -> None:
    paragraphs = [(0, text), (1, "Later, IBD treatment requires biologics.")]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    ibd = state.get("IBD")
    assert ibd is not None, "IBD must exist in the state"
    assert ibd.definitions, (
        f"detector failed to recognise definition in: {text!r}"
    )
    # And AB01 must stay silent.
    ab01_findings = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB01":
                ab01_findings.append((pi, f))
    assert ab01_findings == [], (
        f"AB01 wrongly fired on a valid definition {text!r}: {ab01_findings}"
    )


# ---------------------------------------------------------------------------
# APA citation guard still fires — these are NOT definitions.
# ---------------------------------------------------------------------------


_APA_CITATION_VARIANTS = [
    "According to the Centers for Disease Control and Prevention (CDC, 2024a), cases rose.",
    "According to the Centers for Disease Control and Prevention (CDC , 2024a), cases rose.",
    "According to the Centers for Disease Control and Prevention (CDC; 2024a), cases rose.",
    "According to the Centers for Disease Control and Prevention (CDC, 2024a; WHO, 2023), cases rose.",
    "See (CDC, n.d.) for guidance.",
    "See (CDC , n.d.) for guidance.",
    "See (World Health Organization [WHO], 2022), which confirms the data.",
]


@pytest.mark.parametrize("text", _APA_CITATION_VARIANTS)
def test_apa_citation_not_recorded_as_definition(text: str) -> None:
    paragraphs = [(0, text)]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    # The APA parenthetical must NOT create a workbook definition whose
    # surface contains ``CDC`` / ``WHO``.
    for abbr, s in state.items():
        for _p, _s, _e, surface, _kind in s.definitions:
            # Surfaces like ``Centers for Disease Control and Prevention
            # (CDC, 2024a)`` would be a FP — the APA ref was wrongly
            # recorded as a definition.
            if any(tok in surface for tok in ("2024", "2023", "n.d.")):
                pytest.fail(
                    f"APA citation leaked into definitions for {abbr}: "
                    f"{surface!r} on text {text!r}"
                )


# ---------------------------------------------------------------------------
# Genuine missing-definition still fires AB01.
# ---------------------------------------------------------------------------


def test_missing_definition_still_fires_ab01():
    """If the abbreviation is used repeatedly and no definition pattern
    (any form) appears, AB01 must still fire — the fix must not silently
    lower the bar for what counts as a definition."""
    paragraphs = [
        (0, "The patient has IBD."),
        (1, "IBD requires treatment."),
        (2, "IBD complications include arthritis."),
    ]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    findings = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB01":
                findings.append((pi, f))
    assert findings, "AB01 should fire on undefined, repeatedly-used abbr"


# ---------------------------------------------------------------------------
# Content-generic coverage: the fix works for any abbreviation + any
# expansion the workbook knows about, not just IBD.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exp,abbr",
    [
        ("intensive care unit", "ICU"),
        ("computed tomography", "CT"),
        ("magnetic resonance imaging", "MRI"),
        ("electrocardiogram", "ECG"),
        ("World Health Organization", "WHO"),
    ],
)
def test_separator_works_for_any_workbook_abbreviation(exp: str, abbr: str):
    """The fix is in the syntactic detector and must apply to every
    workbook abbreviation, not only IBD. Tests the user-requested
    semicolon form across a sample of real workbook entries."""
    text = f"Patients with {exp} ({abbr}; a brief clarification clause) were enrolled."
    paragraphs = [(0, text), (1, f"The {abbr} cohort was analysed.")]
    state = ab.build_document_state(paragraphs, audience="general", min_uses=2)
    s = state.get(abbr)
    assert s is not None
    assert s.definitions, (
        f"detector failed to recognise {abbr!r} definition in {text!r}"
    )
    findings = []
    for pi, t in paragraphs:
        for f in ab.analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB01":
                findings.append((pi, f))
    assert findings == [], (
        f"AB01 wrongly fired on valid {abbr!r} definition {text!r}: {findings}"
    )
