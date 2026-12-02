"""Regression tests for citation-vs-definition disambiguation — QA #2 in
``Ninja Inkflow_LE module_1.xlsx``.

Bug: AB04 ("repeated definition — use the abbreviation") fired on a
reference citation like ``Centers for Disease Control and Prevention
(CDC, 2024a)`` and suggested compressing the whole citation to just
``CDC`` — stripping the author name and publication year.

Root cause (per ``docs/language-edit/LE_QA_FINDINGS.md`` §A#2):
``_detect_definitions`` recorded ``expansion (ABBR, YEAR)`` and
``expansion (ABBR, n.d.)`` as a second-time definition when it should
have treated them as citations. The ``_find_citation_parenthetical_spans``
helper knows about the APA pattern but only protected the ABBR hit from
being double-counted — the citation was still recorded as a DEFINITION,
and AB04 then collapsed it.

Fix: a purely syntactic ``_CITATION_SUFFIX_AFTER_ABBR_RE`` guard inside
``_detect_definitions`` Pattern 1. If the content immediately after the
in-paren abbreviation starts with ``, YEAR[a]`` / ``; YEAR`` / ``, n.d.``,
the parens are a citation, not a definition — we skip recording the
definition. No hard-coded acronyms, years or organisation names.

These tests use multiple unrelated acronyms (CDC, WHO, NIH, APA, …) and
multiple citation shapes (parenthetical, narrative, year-letter, n.d.,
multi-author) to lock the behaviour generically.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing.abbreviations import (
    build_document_state,
    _emit_doc_scope_findings,
)


def _run(paragraphs: list[tuple[int, str]]):
    state = build_document_state(
        paragraphs, audience="general", min_uses=2, rule_overrides=None,
    )
    findings: dict[int, list[tuple[str, str, str]]] = {}
    for pi, text in paragraphs:
        emitted = _emit_doc_scope_findings(
            text=text, para_idx=pi, state=state,
            min_uses=2, rule_overrides=None,
        )
        for f in emitted:
            findings.setdefault(pi, []).append((f.rule_id, f.original, f.suggestion))
    return state, findings


# ---------------------------------------------------------------------------
# QA #2 primary scenario — generic across acronyms and year shapes
# ---------------------------------------------------------------------------


def test_citation_year_letter_is_not_a_redefinition():
    """The reported QA case: first paragraph has a plain definition,
    later paragraph has a citation of the form ``expansion (ABBR, 2024a)``.
    AB04 must NOT fire on the citation."""
    paragraphs = [
        (0, "The Centers for Disease Control and Prevention (CDC) is a federal agency."),
        (1, "CDC has reported rising case counts in recent years."),
        (2, "Recent guidance from Centers for Disease Control and Prevention (CDC, 2024a) emphasises prevention."),
        (3, "CDC officials attended the summit."),
    ]
    _, findings = _run(paragraphs)
    for pi, hits in findings.items():
        for rid, original, _ in hits:
            assert rid != "AB04", (
                f"AB04 wrongly fired on citation in para {pi}: {original!r}"
            )


@pytest.mark.parametrize(
    "citation_text",
    [
        # Year
        "World Health Organization (WHO, 2024) released a report.",
        # Year with disambiguation letter
        "World Health Organization (WHO, 2024a) released a report.",
        "World Health Organization (WHO, 2024b) released a report.",
        # Semicolon-separated secondary
        "World Health Organization (WHO; 2024) released a report.",
        # n.d. with period variants
        "World Health Organization (WHO, n.d.) released a report.",
        "World Health Organization (WHO, n. d.) released a report.",
        # Bare nd
        "World Health Organization (WHO, nd) released a report.",
    ],
)
def test_citation_shape_variants_are_not_redefinitions(citation_text: str):
    """Across every common APA shape, the citation-paren must NOT be
    recorded as a redefinition when the same expansion was defined
    earlier in the document."""
    paragraphs = [
        (0, "The World Health Organization (WHO) coordinates global health policy."),
        (1, "WHO staff attended."),
        (2, citation_text),
    ]
    state, findings = _run(paragraphs)
    s = state.get("WHO")
    # Only the real para-0 definition should be recorded.
    assert len(s.definitions) == 1, (
        f"citation {citation_text!r} was wrongly recorded as a definition: "
        f"{s.definitions}"
    )
    assert s.definitions[0][0] == 0
    # No AB04 anywhere.
    for pi, hits in findings.items():
        for rid, *_ in hits:
            assert rid != "AB04", f"AB04 fired on {pi}: {hits}"


# ---------------------------------------------------------------------------
# Narrative citation shape ``ABBR (YEAR)``
# ---------------------------------------------------------------------------


def test_narrative_citation_does_not_trigger_findings():
    """Narrative form ``CDC (2024a) reported …`` should not generate
    AB04 (it's not a paren definition at all) and should still let the
    scanner count the standalone CDC uses correctly."""
    paragraphs = [
        (0, "The Centers for Disease Control and Prevention (CDC) issued a bulletin."),
        (1, "CDC (2024a) reported rising case counts."),
        (2, "CDC also updated the vaccination schedule."),
    ]
    state, findings = _run(paragraphs)
    s = state.get("CDC")
    # Para 1 CDC is a narrative-citation author — it still counts as an
    # abbr occurrence (it's a valid use of the abbreviation after
    # definition). Para 2 adds another.
    abbr_paras = {p for p, _, _ in s.abbr_occurrences}
    assert 1 in abbr_paras and 2 in abbr_paras
    # No spurious AB04.
    for pi, hits in findings.items():
        for rid, *_ in hits:
            assert rid != "AB04"


# ---------------------------------------------------------------------------
# Multiple citation variants in one paragraph
# ---------------------------------------------------------------------------


def test_multiple_citations_in_one_paragraph():
    """A paragraph packed with every citation shape at once must not
    produce AB04 for any of them."""
    paragraphs = [
        (0, "Centers for Disease Control and Prevention (CDC) issued the first bulletin."),
        (
            1,
            "Later updates: Centers for Disease Control and Prevention (CDC, 2024a), "
            "(CDC, 2024b), and (CDC, n.d.) build on this foundation.",
        ),
    ]
    state, findings = _run(paragraphs)
    s = state.get("CDC")
    # Only the plain-paren definition at para 0 is recorded.
    assert len(s.definitions) == 1
    assert s.definitions[0][0] == 0
    for pi, hits in findings.items():
        for rid, *_ in hits:
            assert rid != "AB04"


# ---------------------------------------------------------------------------
# The "other issues in the same paragraph must still fire" invariant
# ---------------------------------------------------------------------------


def test_citation_in_same_para_as_undefined_abbr_does_not_mute_ab01():
    """The fix must not swallow genuine abbreviation issues in the same
    paragraph. ICU is never defined — AB01 must still fire on it even
    though the paragraph also contains a CDC citation."""
    paragraphs = [
        (0, "Per Centers for Disease Control and Prevention (CDC, 2024a), ICU admissions rose this quarter."),
        (1, "ICU protocols were updated last year."),
        (2, "The ICU remains at capacity."),
    ]
    _, findings = _run(paragraphs)
    # AB01 should fire somewhere for ICU (it's used without definition).
    saw_icu_ab01 = any(
        rid == "AB01" and "ICU" in (original or "").upper()
        for hits in findings.values()
        for rid, original, _ in hits
    )
    assert saw_icu_ab01, (
        f"ICU AB01 was suppressed by the citation fix: {findings}"
    )


# ---------------------------------------------------------------------------
# Non-regression: genuine duplicate definitions still fire AB04
# ---------------------------------------------------------------------------


def test_genuine_duplicate_definition_still_fires_ab04():
    """The citation fix must be scoped to ``year``/``n.d.`` suffixes
    only. A plain ``expansion (ABBR)`` repeated WITHOUT a citation
    suffix must still trigger AB04 as before."""
    paragraphs = [
        (0, "The Centers for Disease Control and Prevention (CDC) is an agency."),
        (1, "Earlier this year, the Centers for Disease Control and Prevention (CDC) released data."),
    ]
    _, findings = _run(paragraphs)
    ab04_hits = [
        (pi, original, sug)
        for pi, hits in findings.items()
        for rid, original, sug in hits
        if rid == "AB04"
    ]
    assert len(ab04_hits) == 1, (
        f"expected exactly one AB04 on the genuine redefinition; got {ab04_hits}"
    )
    assert ab04_hits[0][0] == 1  # fires on the repeated para


def test_unrelated_organisation_acronyms_same_behaviour():
    """The citation guard is purely syntactic — it must work for any
    acronym, not just CDC. Use NIH, APA and others to prove it."""
    # Expansions are copied verbatim from the workbook so ``_detect_definitions``
    # matches them. The point of this test is syntactic coverage across
    # acronyms, not to prove the workbook has any particular entry.
    for expansion, abbr in (
        ("National Institutes of Health", "NIH"),
        ("American Psychological Association", "APA"),
        ("US Food and Drug Administration", "FDA"),
    ):
        paragraphs = [
            (0, f"The {expansion} ({abbr}) is a federal body."),
            (1, f"Later, the {expansion} ({abbr}, 2024a) issued guidance."),
            (2, f"{abbr} officials attended."),
        ]
        state, findings = _run(paragraphs)
        s = state.get(abbr)
        # Only one definition (the plain one in para 0).
        assert s is not None
        assert len(s.definitions) == 1, (
            f"{abbr}: citation wrongly recorded as definition — {s.definitions}"
        )
        for pi, hits in findings.items():
            for rid, *_ in hits:
                assert rid != "AB04", f"{abbr}: AB04 fired on para {pi}: {hits}"


# ---------------------------------------------------------------------------
# No definition at all — only citations present
# ---------------------------------------------------------------------------


def test_only_citations_no_plain_definition_leaves_abbr_undefined():
    """If every occurrence of ``expansion (ABBR, …)`` is a citation, the
    abbreviation ends up undefined. Downstream rules then handle it
    normally (AB01 on first standalone use, etc.) — the key property is
    that no citation is counted as THE definition."""
    paragraphs = [
        (0, "See Centers for Disease Control and Prevention (CDC, 2024a) for guidance."),
        (1, "Also see Centers for Disease Control and Prevention (CDC, 2024b)."),
        (2, "CDC guidance remains the standard reference."),
    ]
    state, _ = _run(paragraphs)
    s = state.get("CDC")
    # No citation should have been recorded as a definition.
    assert s.definitions == [], (
        f"citations were wrongly recorded as definitions: {s.definitions}"
    )


# ---------------------------------------------------------------------------
# Nested citation form: ``(Name [ACRONYM], YEAR)`` and ``(Name (ACRONYM), YEAR)``
# — the Jensen ch018 pattern. The inner ``[CDC]`` / ``(CDC)`` must NOT be
# recorded as a workbook definition, even though taken out of context it
# would look like one.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "citation",
    [
        # Square-bracket acronym, year with disambiguation letter (ch018 real):
        "(Centers for Disease Control and Prevention [CDC], 2024a)",
        "(Centers for Disease Control and Prevention [CDC], 2024b)",
        # Square-bracket acronym, plain year:
        "(World Health Organization [WHO], 2023)",
        # Square-bracket acronym, n.d.:
        "(American Psychological Association [APA], n.d.)",
        # Paren-nested acronym — some styles use parens instead of brackets:
        "(Centers for Disease Control and Prevention (CDC), 2024)",
        # Another real pattern — journal with acronym:
        "(New England Journal of Medicine [NEJM], 2024)",
    ],
)
def test_nested_citation_acronym_is_not_treated_as_definition(citation: str):
    """The inner ``[ACRONYM]`` / ``(ACRONYM)`` embedded in a larger
    citation paren must not be recorded as a definition. The citation
    span detector now recognises the whole outer paren (via the extended
    ``_CITATION_PAREN_RE``), and ``build_document_state`` filters out
    any definition that lies inside such a span."""
    sentence = f"Chronic disease is a leading cause of death in the United States {citation}."
    paragraphs = [(0, sentence)]
    state, _ = _run(paragraphs)
    # Pick whichever abbr key is in the citation (first all-caps word in brackets/parens).
    import re as _re
    m = _re.search(r"[\[\(]([A-Z][A-Z0-9\-]+)[\]\)]", citation)
    assert m, f"test fixture bug: could not locate acronym in {citation!r}"
    abbr = m.group(1)
    s = state.get(abbr)
    if s is None:
        # Acronym isn't in the workbook — nothing to assert.
        return
    assert s.definitions == [], (
        f"nested citation {citation!r} wrongly recorded as a definition: "
        f"{s.definitions}"
    )


def test_two_jensen_style_nested_citations_do_not_trigger_ab04():
    """End-to-end: the exact Jensen ch018 shape must produce no AB04
    finding even when the same ``(Name [ACRONYM], YEAR)`` citation
    repeats in two paragraphs."""
    paragraphs = [
        (
            0,
            "Chronic liver disease is the tenth leading cause of death in the United "
            "States (Centers for Disease Control and Prevention [CDC], 2024a).",
        ),
        (
            1,
            "Prevention guidelines were updated this year (Centers for Disease Control "
            "and Prevention [CDC], 2024b).",
        ),
    ]
    _, findings = _run(paragraphs)
    for pi, hits in findings.items():
        for rid, original, _ in hits:
            assert rid != "AB04", (
                f"AB04 fired on nested citation at para {pi}: {original!r}"
            )
