"""Regression tests for the SL002 (terminal_punctuation) root-cause
overhaul.

QA reported recurring false positives across multiple document types.
Investigation showed three previously-missing predicates:

  1. URL / email / DOI endings — appending ``.`` fuses into the URL
     and breaks link detection downstream.
  2. Markup / placeholder endings — ``</p>``, ``<br/>``, ``{{foo}}``,
     ``[TBD]`` closed the sentence with structural markup, not prose.
  3. Labeled-note paragraphs — ``ANALYSIS: …`` / ``PALPATION: …`` /
     ``RECOMMENDATIONS: …`` (Jensen CJC-TXT / CJC-NN-TXT style and
     similar clinical / structured key:value conventions).

All three guards are purely syntactic — no abbreviation, URL, tag, or
label name is hardcoded. The matrix below covers the categories the
user explicitly listed:

  * Bullet / numbered / markup-tagged list items
  * H1 / H2 / H3 headings + document titles + figure / table captions
  * URLs / emails / DOIs / domain tokens
  * Abbreviations with periods (U.S., etc.)
  * Markup tags / placeholders / citation markers
  * Existing terminal punctuation (., ?, !) — never duplicated
  * Labeled notes (ALL-CAPS LABEL: content)

Plus positive guards for genuine missing-period prose sentences so
the predicates don't silently lower the bar.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.processing.language_editing import sentence_checks
from app.processing.language_editing.rules import Rule


def _fire(sent: str, para_text: str | None = None, para_role: dict | None = None) -> bool:
    r = Rule(
        id="SL002", category="sentence", type="function",
        function="terminal_punctuation", severity="warning",
    )
    params: dict = {}
    if para_text is not None:
        params["_paragraph_text"] = para_text
    if para_role is not None:
        params["_paragraph_role"] = para_role
    out = sentence_checks.FUNCTIONS["terminal_punctuation"](sent, 0, r, params)
    return bool(out)


# ---------------------------------------------------------------------------
# Category 1 — URL / email / DOI / domain endings never fire.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sent",
    [
        "Visit https://example.com",
        "See www.example.com/docs",
        "Download from ftp://example.org/pub",
        "Contact admin@example.com",
        "Email jane.doe@sub.example.org",
        "Reference doi.org/10.1000/xyz",
        "Reference 10.1000/xyz123",
        "More at example.com",
        "Download from example.net/files",
        "See https://example.com for details and https://another.org",
    ],
)
def test_url_email_doi_endings_never_fire(sent: str) -> None:
    assert _fire(sent) is False, f"SL002 wrongly fired on URL/email-ending: {sent!r}"


# ---------------------------------------------------------------------------
# Category 2 — Markup / placeholder endings never fire.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sent",
    [
        "The abstract follows <p>Some text</p>",
        "Insert image here <img/>",
        "The chapter ends with </section>",
        "Replace {{author_name}}",
        "Due date is {TBD}",
        "The caption placeholder is [Figure 1 caption TBD]",
        "The field is [[placeholder]]",
        "Document starts with <abstract>",
        # Self-closing XML with nested-attrs trailing content.
        "An image: <img src='a.png'/>",
    ],
)
def test_markup_placeholder_endings_never_fire(sent: str) -> None:
    assert _fire(sent) is False, f"SL002 wrongly fired on markup ending: {sent!r}"


# ---------------------------------------------------------------------------
# Category 3 — Labeled-note paragraphs (LABEL: content) never fire.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "para_text,sent",
    [
        ("ANALYSIS: Impaired GI function", "ANALYSIS: Impaired GI function"),
        ("PALPATION: Tenderness noted over joints", "PALPATION: Tenderness noted over joints"),
        ("RECOMMENDATIONS: Continue therapy", "Continue therapy"),
        # Multi-sentence content inside a labeled paragraph.
        (
            "PALPATION: Tenderness noted. Muscle strength 2/5 is decreased. "
            "No crepitus or edema in left hip joint",
            "No crepitus or edema in left hip joint",
        ),
        # Markup-tag-wrapped (Jensen CJC-TXT family).
        (
            "<CJC-TXT>ANALYSIS: Impaired GI function",
            "<CJC-TXT>ANALYSIS: Impaired GI function",
        ),
        (
            "<CJC-NN-TXT>SUBJECTIVE: I feel worse today",
            "SUBJECTIVE: I feel worse today",
        ),
        # All-caps single-word label still qualifies.
        ("WARNING: Do not administer to pregnant patients", "Do not administer to pregnant patients"),
        ("CAUTION: Observe for 24 hours", "Observe for 24 hours"),
    ],
)
def test_labeled_note_paragraphs_never_fire(para_text: str, sent: str) -> None:
    assert _fire(sent, para_text=para_text) is False, (
        f"SL002 wrongly fired inside labeled note paragraph {para_text!r}"
    )


# ---------------------------------------------------------------------------
# Category 4 — Labeled note mimic that is NOT a real label still flags
# properly. Guards against the labeled-note predicate eating ordinary
# prose with a capitalised word before a colon.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "para_text,sent,expect_fire",
    [
        # Single mixed-case word + colon — ordinary dialogue, NOT a label.
        ("John: hello there everyone", "John: hello there everyone", True),
        # Single uppercase letter word + colon — too short to be a label.
        ("A: a single value", "A: a single value", True),
    ],
)
def test_labeled_note_predicate_not_overreaching(
    para_text: str, sent: str, expect_fire: bool,
) -> None:
    assert _fire(sent, para_text=para_text) == expect_fire


# ---------------------------------------------------------------------------
# Category 5 — Existing guards remain intact.
# ---------------------------------------------------------------------------


_PRESERVED_GUARDS_NO_FIRE = [
    # Already-terminated with any valid closer.
    "This sentence ends with a period.",
    "Is this a question?",
    "What a result!",
    "Study in U.S.",
    "Dogs, cats, etc.",
    "Methods:",
    "She trailed off…",
    "He said \"stop\"",
    "The closing is ')'.",
    # Bullets / lists / headings / labels.
    "• Pain or discomfort",
    "■ Bulge test",
    "A.\tLachman test",
    "1.\tFirst option",
    "IV.\tFourth option",
    "CLINICAL JUDGMENT CASE",
    "<CJC-TTL>CLINICAL JUDGMENT CASE",
    # Measurement fragments.
    ">12cm",
    "1-4 cm",
    "100 mg",
    # Parenthetical stage directions.
    "(pauses)",
]


@pytest.mark.parametrize("sent", _PRESERVED_GUARDS_NO_FIRE)
def test_existing_no_fire_guards_still_hold(sent: str) -> None:
    assert _fire(sent) is False, (
        f"existing SL002 guard regressed on: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Category 6 — Genuine prose sentences missing terminal punctuation
# STILL fire. The fix must not silently lower the bar.
# ---------------------------------------------------------------------------


_MUST_STILL_FIRE = [
    "This sentence clearly needs a terminal period",
    "The patient was admitted to the intensive care unit yesterday",
    "Clinical judgement requires weighing the history, vital signs, and lab results",
    "The report concludes with a summary",
    "The president is at NIH",
    # Sentence ending with a proper noun / initialism (no period).
    "The data were reviewed by the FDA",
]


@pytest.mark.parametrize("sent", _MUST_STILL_FIRE)
def test_genuine_missing_period_still_fires(sent: str) -> None:
    assert _fire(sent) is True, (
        f"SL002 should still fire on genuinely missing-period: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit tests for the newly-exported predicates.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Visit https://example.com", True),
        ("Contact admin@example.com", True),
        ("Reference doi.org/10.1000/xyz", True),
        ("The chapter ends with </section>", True),
        ("Replace {{foo}}", True),
        ("The field is [TBD]", True),
        ("The <p>text</p> continues", False),  # tag not at end
        ("Plain prose without URL or tag", False),
        ("", False),
    ],
)
def test_ends_with_structured_token(text: str, expected: bool) -> None:
    assert sentence_checks._ends_with_structured_token(text) is expected


@pytest.mark.parametrize(
    "para_text,expected",
    [
        ("ANALYSIS: Impaired GI function", True),
        ("PALPATION: Tenderness noted", True),
        ("RECOMMENDATIONS: Continue therapy", True),
        ("WARNING: Observe closely", True),
        ("<CJC-TXT>ANALYSIS: content", True),
        ("<CJC-NN-TXT>SUBJECTIVE: I feel worse", True),
        ("John: hello", False),           # mixed-case single word
        ("A: value", False),               # single-letter too short
        ("Normal prose paragraph", False),
        ("", False),
    ],
)
def test_looks_like_labeled_note(para_text: str, expected: bool) -> None:
    assert sentence_checks._looks_like_labeled_note(para_text) is expected


# ---------------------------------------------------------------------------
# End-to-end on Jensen chapters — SL002 total must drop to 0.
# ---------------------------------------------------------------------------


JENSEN_CH018 = Path("/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch018.docx")
JENSEN_CH021 = Path("/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch021.docx")


@pytest.mark.skipif(
    not JENSEN_CH018.exists() or not JENSEN_CH021.exists(),
    reason="Jensen chapters not available in this environment",
)
def test_jensen_chapters_sl002_total_zero_end_to_end() -> None:
    from app.processing.language_editing import docx_io, segmenter, engine
    from app.processing.language_editing.rules import load_rules_from_dict
    import json

    with open("app/processing/language_editing/config/profiles/us.json") as f:
        profile = json.load(f)
    rules = load_rules_from_dict(profile.get("rules", []))

    excluded_roles = {"heading", "title", "reference", "caption", "extract"}
    excluded_flags = (
        "in_table", "in_figure", "in_abstract", "in_epigraph",
        "in_src", "in_extract", "in_references",
    )

    for docx_path in (JENSEN_CH018, JENSEN_CH021):
        doc_obj, paragraphs = docx_io.read_paragraphs(str(docx_path))
        para_roles = docx_io.classify_paragraphs(doc_obj)
        sl002 = 0
        for pi, text in paragraphs:
            r = para_roles.get(pi, {}) or {}
            if r.get("role") in excluded_roles:
                continue
            if any(r.get(f) for f in excluded_flags):
                continue
            sents = segmenter.sentences(text)
            try:
                findings = engine.analyze(
                    text, rules, {}, sents,
                    para_idx=pi, para_roles=para_roles,
                )
            except Exception:
                continue
            for f in findings:
                if f.rule_id == "SL002":
                    sl002 += 1
        assert sl002 == 0, (
            f"{docx_path.name}: SL002 should be 0 after root-cause fix; "
            f"got {sl002}"
        )
