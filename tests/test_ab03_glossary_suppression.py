"""Regression tests for the AB03 "definition after use" false positive
QA reported on Jensen chapter 21:

    <TFN>CT, computed tomography; MRI, magnetic resonance imaging.

When this table-footnote glossary paragraph appears earlier in
document order than the main-text ``Computed tomography (CT) scans
…`` definition, AB03 fired twice:

    * on the glossary ``CT`` as a "premature first use"
    * on the main-text ``Computed tomography (CT)`` as "the definition
      that should have been moved to the first use"

Both are wrong — the glossary line is reference material, not a prose
use of the abbreviation.

Root cause: ``build_document_state`` accumulated every abbreviation
occurrence from every paragraph, so a glossary entry whose paragraph
index happened to come before the main-text definition shifted
``first_abbr_position`` to the glossary line. AB03 then compared
first_abbr < first_def and fired.

Fix: ``_is_glossary_paragraph`` detects legend / abbreviation-key /
table-footnote paragraphs by their content shape (two or more
``ABBR, expansion`` entries separated by ``;``) or by a publisher
markup tag indicating reference content (``<TFN>`` / ``<TSN>`` /
``<GLOS>`` / ``<KEY>`` / ``<LEGEND>`` / ``<ABBR>`` / ``<NOTE>``). When
detected, ``build_document_state`` skips the paragraph entirely — no
occurrence, no expansion, no definition contributed to any
abbreviation's state. Spelling / grammar / other rules still run on
the paragraph via the main engine.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.processing.language_editing import abbreviations as ab
from app.processing.language_editing.abbreviations import (
    _is_glossary_paragraph,
    analyze_abbreviations,
    build_document_state,
)


# ---------------------------------------------------------------------------
# Unit: _is_glossary_paragraph classifies obvious shapes correctly.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # User's reported shape.
        "<TFN>CT, computed tomography; MRI, magnetic resonance imaging.",
        # Same shape without the publisher tag — two entries carries it.
        "CT, computed tomography; MRI, magnetic resonance imaging.",
        # Three entries, tag + content.
        "<TFN>CT, computed tomography; MRI, magnetic resonance imaging; EKG, electrocardiogram.",
        # Different tag family (table source note / legend / glossary).
        "<TSN>CT, computed tomography; MRI, magnetic resonance imaging.",
        "<LEGEND>CT, computed tomography; MRI, magnetic resonance imaging.",
        "<GLOS>HTN, hypertension; DM, diabetes mellitus.",
        "<KEY>ICU, intensive care unit; ER, emergency room.",
        "<ABBR>BP, blood pressure; HR, heart rate.",
        # Single entry with a glossary tag — tag + comma signal still hits.
        "<TFN>CT, computed tomography.",
        # Four entries, all comma-separated, no tag.
        "CT, computed tomography; MRI, magnetic resonance imaging; EKG, electrocardiogram; BMI, body mass index.",
        # Slash variant on the abbreviation (A/C, I/O, etc.).
        "I/O, intake and output; A/C, assist-control.",
    ],
)
def test_glossary_paragraph_is_detected(text: str) -> None:
    assert _is_glossary_paragraph(text) is True, (
        f"expected glossary shape to be detected: {text!r}"
    )


@pytest.mark.parametrize(
    "text",
    [
        # Ordinary prose that opens with a capitalised word + comma.
        "However, patients improved after the first week.",
        "Nevertheless, the risk of complications remained.",
        "Sometimes, the patient refused treatment.",
        # Sentence with a definition inside — not a glossary.
        "Computed tomography (CT) scans were used for diagnosis.",
        # Normal body text with an embedded abbreviation.
        "The CT scan showed bone fractures in the patient.",
        # Single bare entry WITHOUT a glossary tag — deliberately NOT
        # classified (too ambiguous with prose like "Due, patients…").
        "CT, computed tomography.",
        # Sentence with a comma-separated clause, not a glossary.
        "In the ICU, patients are monitored continuously.",
        # Empty / whitespace.
        "",
        "   ",
    ],
)
def test_non_glossary_text_is_not_detected(text: str) -> None:
    assert _is_glossary_paragraph(text) is False, (
        f"ordinary prose must not be mistaken for a glossary: {text!r}"
    )


# ---------------------------------------------------------------------------
# End-to-end: glossary paragraph doesn't pollute document state.
# ---------------------------------------------------------------------------


def test_glossary_before_main_def_does_not_trigger_ab03():
    """The user's exact FP: a TFN glossary appears earlier in document
    order than the main-text ``Computed tomography (CT)`` definition.
    After the fix, the glossary is skipped by build_document_state so
    the main-text definition remains the earliest tracked position
    and AB03 stays silent."""
    paragraphs = [
        (0, "<TFN>CT, computed tomography; MRI, magnetic resonance imaging."),
        (1, "Computed tomography (CT) and MRI scans revealed the fracture."),
        (2, "The CT scan was repeated the next day."),
    ]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    # Glossary paragraph (idx 0) must not appear in CT's abbr_occurrences.
    ct = state["CT"]
    assert all(p != 0 for p, _s, _e in ct.abbr_occurrences), (
        f"glossary paragraph 0 leaked into CT.abbr_occurrences: "
        f"{ct.abbr_occurrences}"
    )
    # Collect AB03 findings across all paragraphs.
    findings = []
    for pi, t in paragraphs:
        for f in analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB03":
                findings.append((pi, f))
    assert findings == [], (
        f"AB03 fired despite glossary suppression: {findings}"
    )


def test_glossary_after_main_def_also_stays_silent():
    """Flip-side guard: with the glossary AFTER the main-text
    definition, AB03 was already silent before this fix — but the fix
    must not introduce regressions. Glossary paragraph still gets
    filtered out of the state."""
    paragraphs = [
        (0, "Computed tomography (CT) scans revealed the fracture."),
        (1, "The CT scan was repeated."),
        (2, "<TFN>CT, computed tomography; MRI, magnetic resonance imaging."),
    ]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    ct = state["CT"]
    assert all(p != 2 for p, _s, _e in ct.abbr_occurrences), (
        f"glossary paragraph 2 leaked into CT.abbr_occurrences"
    )
    findings = []
    for pi, t in paragraphs:
        for f in analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB03":
                findings.append((pi, f))
    assert findings == [], findings


def test_genuine_ab03_still_fires_without_glossary():
    """Guard the primary purpose of AB03: an abbreviation used in prose
    before any definition still triggers the move-to-first-use flag."""
    paragraphs = [
        (0, "The CT scan was performed in the emergency room."),
        (1, "Computed tomography (CT) scans revealed the fracture."),
    ]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    findings = []
    for pi, t in paragraphs:
        for f in analyze_abbreviations(t, para_idx=pi, document_state=state):
            if f.rule_id == "AB03":
                findings.append((pi, f))
    # Should fire — abbr at Para 0 genuinely precedes def at Para 1.
    assert len(findings) >= 1, (
        f"AB03 must still fire when abbr genuinely precedes def: {findings}"
    )


def test_glossary_still_analysed_by_other_rules():
    """The glossary paragraph is skipped in document-state accumulation
    but analyze_abbreviations is still invoked on it. Paragraph-local
    rules (Do_Not_Use, AB09 apostrophe-plural, AB13 periods, AB14
    case) must still be able to run against its content. We don't
    strictly assert a positive finding here (the glossary has no
    violations) — the guard is that invocation doesn't crash."""
    text = "<TFN>CT, computed tomography; MRI, magnetic resonance imaging."
    # No state → paragraph-local rules only. Must not raise.
    findings = analyze_abbreviations(text, para_idx=0, document_state=None)
    # Just sanity: no exception, list return type.
    assert isinstance(findings, list)


def test_prose_with_commas_and_abbreviation_is_not_glossary():
    """Narrow protection: ``However, patients improved …`` shares the
    ``Word, lowercase`` surface shape with a single-entry glossary.
    Without a ``<TFN>``-style tag or a multi-entry separator the
    detector must leave prose alone — AB03 / AB04 / AB01 still run
    normally on the paragraph."""
    paragraphs = [
        (0, "However, patients improved significantly after a CT scan was performed."),
        (1, "Computed tomography (CT) scans revealed the recovery."),
    ]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    ct = state["CT"]
    # Paragraph 0 IS a normal prose paragraph using CT — must appear
    # in the occurrences list (so AB03 is free to fire on this real
    # premature use).
    assert any(p == 0 for p, _s, _e in ct.abbr_occurrences), (
        f"ordinary prose with 'However, patients …' wrongly filtered: "
        f"{ct.abbr_occurrences}"
    )


# ---------------------------------------------------------------------------
# Jensen chapter 21 integration — the user's actual TFN paragraph.
# ---------------------------------------------------------------------------


JENSEN_CH021 = Path(
    "/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch021.docx"
)


@pytest.mark.skipif(
    not JENSEN_CH021.exists(),
    reason="Jensen chapter 21 DOCX not available in this environment",
)
def test_jensen_ch021_tfn_glossary_is_detected_and_suppressed():
    from docx import Document as _Document  # type: ignore
    from app.processing.language_editing import docx_io

    doc_obj, paragraphs = docx_io.read_paragraphs(str(JENSEN_CH021))

    tfn_paragraphs = [
        (pi, text) for pi, text in paragraphs
        if _is_glossary_paragraph(text)
    ]
    assert tfn_paragraphs, (
        "Jensen ch021 expected to contain at least one glossary paragraph"
    )

    state = build_document_state(
        paragraphs, audience="general", min_uses=2,
    )
    ct = state.get("CT")
    assert ct is not None, "CT must exist in Jensen ch021's state"

    # None of the glossary paragraph indices should appear in CT's
    # abbr_occurrences — the glossary is skipped entirely.
    glossary_paras = {pi for pi, _t in tfn_paragraphs}
    leaked = [p for p, _s, _e in ct.abbr_occurrences if p in glossary_paras]
    assert leaked == [], (
        f"Jensen glossary paragraphs leaked into CT.abbr_occurrences: {leaked}"
    )
