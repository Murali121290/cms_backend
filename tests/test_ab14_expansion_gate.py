"""Regression tests for the AB14 "case of expansion" false positive
QA reported on the Jensen ch021 Key Points bullet:

    • Identification of musculoskeletal risk factors is important for
      focused patient teaching …

AB14 flagged ``Identification`` → ``identification`` because the
workbook pairs ``ID`` with the lowercase expansion ``identification``.
The paragraph starts with ``•<TAB>`` so ``Identification`` sat at
offset 3, not at offset 0 — the old ``_is_sentence_initial`` check
considered it mid-sentence and fired AB14 even though the author never
uses the ``ID`` abbreviation anywhere in the document, and even though
the bullet leader is logically a sentence boundary.

The fix has two independent layers; both are regression-tested here:

  1. ``_is_sentence_initial`` now recognises leading markup tags
     (``<CJC-TTL>``, ``<BXP-H1>``, …), bullet glyphs (``•``, ``■``, …),
     and enumerated list markers (``A.<TAB>`` / ``1.<TAB>`` /
     ``IV.<TAB>``) as paragraph scaffolding — anything whose only
     predecessor content is scaffolding is sentence-initial.

  2. ``_analyze_case_of_expansion`` now accepts the document state
     dict and gates the flag on at least one abbreviation that
     produces the Title-cased expansion actually appearing somewhere
     in the document. Common English nouns that happen to be workbook
     expansions (``identification``, ``history``, ``diagnosis``,
     ``hemoglobin``, …) stay unflagged unless the author is genuinely
     using the short form.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.processing.language_editing import abbreviations as ab
from app.processing.language_editing.abbreviations import (
    _analyze_case_of_expansion,
    _expansion_to_abbreviations,
    _is_sentence_initial,
    _title_case_expansion_map,
    analyze_abbreviations,
    build_document_state,
)


# ---------------------------------------------------------------------------
# Unit: _is_sentence_initial recognises bullet / list / tag scaffolding.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,target",
    [
        ("• Identification of risk", "Identification"),
        ("•\tIdentification of risk", "Identification"),
        ("•  \tIdentification of risk", "Identification"),
        ("■\tIdentification of risk", "Identification"),
        ("<H1>Identification of risk", "Identification"),
        ("<CJC-TTL>Identification of risk", "Identification"),
        ("<BXP-H1>Identification of risk", "Identification"),
        ("<BX2-H1><UNFIG 21-1> Identification of risk", "Identification"),
        ("A.\tIdentification of risk", "Identification"),
        ("1.\tIdentification of risk", "Identification"),
        ("10.\tIdentification of risk", "Identification"),
        ("IV.\tIdentification of risk", "Identification"),
    ],
)
def test_is_sentence_initial_true_for_scaffolding_prefix(text: str, target: str):
    pos = text.index(target)
    assert _is_sentence_initial(text, pos) is True, (
        f"expected {target!r} to be sentence-initial in {text!r}"
    )


@pytest.mark.parametrize(
    "text,target",
    [
        # Mid-prose after a comma — not sentence-initial.
        ("Lots of things, Identification being one.", "Identification"),
        # After lowercase connector — not sentence-initial.
        ("the Identification of risk", "Identification"),
        # Mid-paragraph after a word — not sentence-initial.
        ("prior clause then Identification follows.", "Identification"),
    ],
)
def test_is_sentence_initial_false_mid_prose(text: str, target: str):
    pos = text.index(target)
    assert _is_sentence_initial(text, pos) is False, (
        f"expected {target!r} to be MID-sentence in {text!r}"
    )


def test_is_sentence_initial_still_true_after_period():
    """Guard the pre-existing behaviour: text following ``. `` / ``? ``
    / ``! `` still registers as sentence-initial."""
    text = "Prior sentence. Identification of risk."
    pos = text.index("Identification")
    assert _is_sentence_initial(text, pos) is True


# ---------------------------------------------------------------------------
# Unit: expansion_to_abbreviations reverse lookup is built correctly.
# ---------------------------------------------------------------------------


def test_expansion_to_abbreviations_covers_known_pairs():
    lookup = _expansion_to_abbreviations()
    # ID → identification, IM → intramuscular, IV → intravenous.
    assert "ID" in lookup.get("identification", frozenset())
    assert "IM" in lookup.get("intramuscular", frozenset())
    assert "IV" in lookup.get("intravenous", frozenset())


def test_title_case_map_contains_user_reported_word():
    """``Identification`` must still be tracked by the Title-case map so
    the gate (and not the lookup absence) is doing the FP suppression."""
    assert "Identification" in _title_case_expansion_map()


# ---------------------------------------------------------------------------
# Unit: _analyze_case_of_expansion with the new gating.
# ---------------------------------------------------------------------------


def test_fp_user_reported_bullet_item_is_not_flagged():
    """The exact shape the user reported — Key Points bullet that
    leads with ``Identification`` — must not fire AB14 regardless of
    whether document state is threaded, because the bullet prefix now
    marks the word as sentence-initial."""
    text = (
        "• \tIdentification of musculoskeletal risk factors is important for "
        "focused patient teaching aimed toward decreasing deformity or injury."
    )
    assert _analyze_case_of_expansion(text, rule_overrides=None) == []


def test_fp_markup_tag_prefix_is_not_flagged():
    """Publisher markup tags (``<BXP-H1>``, ``<CJC-TTL>``, …) ahead of
    the first word must put the word at the sentence start."""
    text = "<BXP-H1>Identification of musculoskeletal risk factors is important."
    assert _analyze_case_of_expansion(text, rule_overrides=None) == []


def test_gate_suppresses_mid_sentence_hit_when_abbr_not_in_doc():
    """``Identification`` mid-sentence must NOT fire when no ``ID``
    appears anywhere in the document — the user is using an ordinary
    English noun, not an abbreviation expansion."""
    text = (
        "The patient had multiple issues, and later the Identification of "
        "risk factors was difficult."
    )
    paragraphs = [(0, text)]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    assert _analyze_case_of_expansion(
        text, rule_overrides=None, document_state=state,
    ) == []


def test_gate_still_fires_when_abbr_is_in_doc():
    """Flip-side guard: when the author actually uses the abbreviation
    elsewhere, a mid-sentence Title-cased expansion remains flagged."""
    paragraphs = [
        (0, "The patient's ID badge was lost."),
        (1, "Later the Identification of all staff was re-run."),
    ]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    findings = _analyze_case_of_expansion(
        paragraphs[1][1], rule_overrides=None, document_state=state,
    )
    assert any(
        f.rule_id == "AB14" and f.original == "Identification"
        for f in findings
    ), findings


def test_no_state_keeps_pre_gate_behaviour():
    """Isolated unit-test callers that omit document_state must still
    see the pre-gate behaviour — otherwise 100+ legacy tests that
    exercise AB14 shape via ``_analyze_case_of_expansion`` would
    silently lose coverage. Verified using ``Hemoglobin`` (Hgb)."""
    text = "In this case, Hemoglobin levels were elevated."
    findings = _analyze_case_of_expansion(text, rule_overrides=None)
    assert any(
        f.rule_id == "AB14" and f.original == "Hemoglobin"
        for f in findings
    )


# ---------------------------------------------------------------------------
# Unit: multiple common-noun expansions all pass the gate when unused.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "common_word,abbr",
    [
        ("Identification", "ID"),
        ("History", "Hx"),
        ("Diagnosis", "Dx"),
        ("Hemoglobin", "Hgb"),
        ("Hypertension", "HTN"),
        ("Pneumonia", "PNA"),
        ("Prescription", "Rx"),
        ("Cancer", "CA"),
        ("Intravenous", "IV"),
        ("Intramuscular", "IM"),
    ],
)
def test_common_expansion_not_flagged_when_abbr_missing(
    common_word: str, abbr: str,
):
    """Each of these words is an ordinary English noun that happens to
    be a workbook expansion. In prose where the abbreviation is never
    used, Title-casing the word is a style choice the reviewer makes
    (headings, bullet items, sentence starts, mid-sentence emphasis),
    not a mis-cased expansion. AB14 must stay silent."""
    text = (
        f"The author chose different metrics, with {common_word} being the "
        f"primary one in the dataset."
    )
    paragraphs = [(0, text)]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    # Sanity: the abbr form must NOT appear in the document state.
    assert not (state.get(abbr) and state[abbr].abbr_occurrences), (
        f"test precondition failed — {abbr} unexpectedly tracked"
    )
    findings = _analyze_case_of_expansion(
        text, rule_overrides=None, document_state=state,
    )
    offenders = [f for f in findings if f.original == common_word]
    assert offenders == [], (
        f"AB14 wrongly flagged {common_word!r} with no {abbr!r} in the "
        f"document: {offenders}"
    )


# ---------------------------------------------------------------------------
# End-to-end: via ``analyze_abbreviations`` the gate takes effect.
# ---------------------------------------------------------------------------


def test_analyze_abbreviations_passes_state_into_ab14():
    """``analyze_abbreviations`` now threads ``document_state`` into
    ``_analyze_case_of_expansion`` so projects that run the full
    pipeline get the gate, not just callers of the private helper."""
    text = (
        "A later sentence introduces the Identification of risk factors "
        "as a priority."
    )
    paragraphs = [(0, text)]
    state = build_document_state(paragraphs, audience="general", min_uses=2)
    findings = analyze_abbreviations(text, para_idx=0, document_state=state)
    assert not any(
        f.rule_id == "AB14" and f.original == "Identification"
        for f in findings
    ), findings


# ---------------------------------------------------------------------------
# Jensen chapter 21 integration — the actual paragraph the user reported
# must round-trip AB14-clean through the full engine path.
# ---------------------------------------------------------------------------


JENSEN_CH021 = Path(
    "/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch021.docx"
)


@pytest.mark.skipif(
    not JENSEN_CH021.exists(),
    reason="Jensen chapter 21 DOCX not available in this environment",
)
def test_jensen_kp_bullet_identification_is_not_flagged():
    from docx import Document as _Document  # type: ignore
    from app.processing.language_editing import docx_io, segmenter, engine
    from app.processing.language_editing.rules import load_rules_from_dict
    import json

    doc_obj, paragraphs = docx_io.read_paragraphs(str(JENSEN_CH021))
    para_roles = docx_io.classify_paragraphs(doc_obj)
    with open(
        "app/processing/language_editing/config/profiles/us.json"
    ) as f:
        profile = json.load(f)
    rules = load_rules_from_dict(profile.get("rules", []))

    abbr_state_by_para: dict[int, dict] = {}
    # ``build_document_state`` operates on the body-paragraph list the
    # router passes to ``engine.analyze``; we mirror that here.
    full_state = ab.build_document_state(
        paragraphs, audience="general", min_uses=2, para_roles=para_roles,
    )
    for pi, _t in paragraphs:
        abbr_state_by_para[pi] = full_state

    for para_idx, text in paragraphs:
        if "Identification of musculoskeletal" not in text:
            continue
        sents = segmenter.sentences(text)
        findings = engine.analyze(
            text, rules, {}, sents,
            para_idx=para_idx, para_roles=para_roles,
            abbr_state=abbr_state_by_para.get(para_idx),
        )
        offenders = [
            f for f in findings
            if f.rule_id == "AB14" and f.original == "Identification"
        ]
        assert offenders == [], (
            f"AB14 wrongly flagged 'Identification' on Jensen ch021 "
            f"para {para_idx}: {offenders}"
        )
        return

    pytest.skip("No 'Identification of musculoskeletal' paragraph found")
