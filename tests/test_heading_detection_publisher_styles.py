"""Regression tests for heading detection — QA findings rows #11 and #12.

``Ninja Inkflow_LE module_1.xlsx``:
  #11: tool suggested adding a period to heading levels.
  #12: tool suggested inserting a period after "Structure" in the heading
       "Structure and Function".

Root cause verified in investigation: ``is_heading_style`` only recognised a
narrow set of Word-default heading style names (``Heading 1``, ``H1``, ``Title``,
``Chapter Title``, etc.). It missed publisher-specific conventions used by
LWW / Elsevier / Wolters Kluwer manuscripts — ``A-Head``, ``B-Head``,
``Sub-Head``, ``Section Title``, ``LWW Head 1``, ``SH1``, ``A2``, and so on.

When a heading used one of those styles, ``read_paragraphs`` did NOT skip it,
the paragraph reached the engine as body text, and the ``terminal_punctuation``
function rule in ``sentence_checks.py`` suggested appending ``.`` — producing
exactly the behaviour QA reported.

These tests lock in the broader recognition so a future contributor can't
regress back to the narrow list.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from app.processing.language_editing.docx_io import (
    is_heading_style,
    read_paragraphs,
)


# ---------------------------------------------------------------------------
# Unit: publisher-style heading names are recognised.
# ---------------------------------------------------------------------------


_HEADINGS = [
    # LWW / Elsevier A/B/C/D-Head family (hyphen, space, and bare):
    "A-Head", "A Head", "Ahead",
    "B-Head", "B Head", "Bhead",
    "C-Head", "C Head",
    "D-Head",
    # Sub-head variants:
    "Sub-Head", "SubHead", "Subhead", "Subheading", "Sub-Heading",
    "Sub-section Heading", "Subsection Head", "SubsectionHead", "SubsectionHeading",
    # Section titles / heads:
    "Section Title", "Section Head", "Section Heading", "SectionTitle",
    "Section Subtitle",
    # Explicit LWW numbered styles:
    "LWW Head 1", "LWW Head 2", "LWW Head 3", "LWWHead1",
    "LWW_Head_2",
    # Short-form sub-head codes:
    "SH1", "SH-1", "SH 1", "SH2", "SH",
    "A1", "A2", "B1", "C3",
    # Original styles — must still be recognised.
    "Heading 1", "Heading 2", "Heading 6",
    "H1", "H2", "H6",
    "Head1", "Head 2", "Head-B",
    "Title", "Chapter Title", "Chapter Number", "Part Title",
    "PT", "CN", "CT", "OBJ", "OBJ1",
]


@pytest.mark.parametrize("style", _HEADINGS)
def test_heading_styles_are_recognised(style: str):
    assert is_heading_style(style, "Structure and Function") is True, (
        f"{style!r} should be classified as a heading"
    )


# ---------------------------------------------------------------------------
# Unit: body / caption / table styles must NOT be mistaken for headings.
# ---------------------------------------------------------------------------


_NON_HEADINGS = [
    "Normal",
    "Body Text",
    "Body",
    "Paragraph",
    "Caption",
    "Table Text",
    "Table Caption",
    "Reference",
    "REF-U",
    "Bibliography",
    "List Paragraph",
    "Footnote Text",
    # Ambiguous short codes that AREN'T headings — the pattern must not
    # over-match. ``A0`` and ``A9`` shouldn't be accepted because real
    # heading styles only go A1–A4ish, but more importantly plain ``A``
    # (one letter, no digit) MUST stay body.
    "A",
    "Z1",
    "Z9",
    # ``Abstract`` is handled separately (role classification).
    "Abstract",
]


@pytest.mark.parametrize("style", _NON_HEADINGS)
def test_non_heading_styles_are_not_misclassified(style: str):
    assert is_heading_style(style, "This is body paragraph text.") is False, (
        f"{style!r} should NOT be classified as a heading"
    )


# ---------------------------------------------------------------------------
# End-to-end: heading paragraphs are excluded from the engine's input list.
# ---------------------------------------------------------------------------


def _make_docx(tmp_path: Path, paragraphs: list[tuple[str, str]]) -> Path:
    """paragraphs = [(style_name, text), ...]. Returns the written .docx path.

    Styles that don't already exist in the default template are added via
    python-docx; falls back to assigning the Normal style if a custom style
    can't be created (some template versions complain) — in that case the
    test still exercises the text + style_name pathway because
    ``is_heading_style`` inspects the name string, which python-docx
    preserves on the paragraph.style.name read-back.
    """
    doc = Document()
    for style_name, text in paragraphs:
        p = doc.add_paragraph(text)
        try:
            p.style = doc.styles[style_name]
        except KeyError:
            # Register the style if possible; otherwise leave Normal and
            # manually override the .name on the Style object.
            try:
                from docx.enum.style import WD_STYLE_TYPE
                st = doc.styles.add_style(style_name, WD_STYLE_TYPE.PARAGRAPH)
                p.style = st
            except Exception:
                pass
    out = tmp_path / "doc.docx"
    doc.save(out)
    return out


def test_a_head_paragraph_is_skipped_by_read_paragraphs(tmp_path: Path):
    """End-to-end: a paragraph styled ``A-Head`` with the exact QA text
    ``Structure and Function`` must not appear in the engine's paragraph
    list — therefore ``terminal_punctuation`` can't fire on it."""
    docx_path = _make_docx(tmp_path, [
        ("A-Head", "Structure and Function"),
        ("Normal", "This body paragraph has content and runs onto a second line."),
    ])
    _doc, paras = read_paragraphs(str(docx_path))
    texts = [t for _, t in paras]
    assert "Structure and Function" not in texts, (
        f"A-Head heading leaked into engine input: {texts}"
    )
    # Body paragraph still present.
    assert any("body paragraph" in t for t in texts)


def test_subhead_paragraph_is_skipped(tmp_path: Path):
    docx_path = _make_docx(tmp_path, [
        ("Subhead", "Learning Objectives"),
        ("Normal", "A regular sentence that should be analysed."),
    ])
    _doc, paras = read_paragraphs(str(docx_path))
    texts = [t for _, t in paras]
    assert "Learning Objectives" not in texts
    assert any("regular sentence" in t for t in texts)


def test_short_code_heading_is_skipped(tmp_path: Path):
    """Paragraphs styled ``SH1`` / ``A2`` / ``B-Head`` (the single-letter +
    digit shortcut styles used by some LWW macros) must also be excluded."""
    docx_path = _make_docx(tmp_path, [
        ("SH1", "Chapter Overview"),
        ("A2", "Anatomy of the Thalamus"),
        ("B-Head", "Structure and Function"),
        ("Normal", "The thalamus is a paired structure in the diencephalon."),
    ])
    _doc, paras = read_paragraphs(str(docx_path))
    texts = [t for _, t in paras]
    for leaked in (
        "Chapter Overview",
        "Anatomy of the Thalamus",
        "Structure and Function",
    ):
        assert leaked not in texts, f"{leaked!r} leaked into engine input"
    assert any("thalamus is a paired" in t for t in texts)


# ---------------------------------------------------------------------------
# End-to-end: terminal_punctuation never fires on the recognised heading.
# ---------------------------------------------------------------------------


def test_terminal_punctuation_never_fires_on_recognised_heading(tmp_path: Path):
    """Directly asserts the QA failure mode cannot recur: the function rule
    that appends ``.`` to un-terminated 'sentences' must not see heading
    text once ``read_paragraphs`` has filtered it out."""
    from app.processing.language_editing.sentence_checks import FUNCTIONS
    from app.processing.language_editing.rules import Rule

    docx_path = _make_docx(tmp_path, [
        ("A-Head", "Structure and Function"),
        ("B-Head", "Learning Objectives"),
        ("Normal", "The report concludes with a summary"),  # unterminated → expected hit
    ])
    _doc, paras = read_paragraphs(str(docx_path))
    rule = Rule(id="terminal_punctuation", category="sentence", type="function",
                function="terminal_punctuation", severity="warning")
    fn = FUNCTIONS["terminal_punctuation"]

    offenders: list[str] = []
    for _, text in paras:
        findings = fn(text, 0, rule, {})
        for f in findings:
            # The suggestion is the last-char + "." — if the paragraph
            # entering the rule is the heading, the suggestion contains the
            # heading's last letter. We assert no heading text ever reached
            # the rule.
            for banned in ("Structure and Function", "Learning Objectives"):
                if banned.endswith(f.original) and banned in text:
                    offenders.append(f"{banned!r} → {f.suggestion!r}")

    assert not offenders, (
        "terminal_punctuation fired on a heading paragraph that should have "
        "been filtered out:\n  " + "\n  ".join(offenders)
    )

    # Sanity: the un-terminated body sentence IS still picked up.
    body_text = "The report concludes with a summary"
    body_findings = fn(body_text, 0, rule, {})
    assert body_findings, (
        "terminal_punctuation should still fire on un-terminated body text"
    )
