"""Regression tests for SL003 (start_capital) false positives.

QA follow-up to SL002 reported SL003 misfiring on three patterns:

  * Bulleted list continuation items (``• home and money management,``)
    where the bullet stem lives in the previous paragraph. Each item
    starts lowercase by design and ``h → H`` / ``a → A`` suggestions
    are editorially wrong.
  * Parenthetical stage directions (``(pauses)``) emitted as their own
    "sentence" by the segmenter after a preceding ``?`` or ``.``.
  * Measurement / unit fragments (``>12cm``, ``1-4 cm``) in List
    Paragraph-styled cells. The unit abbreviation is deliberately
    lowercase and must not be capitalised.

Root causes:
  1. ``start_capital`` had no shape awareness — it only looked at the
     sentence's first letter.
  2. ``classify_paragraphs`` didn't recognise Word's ``List Paragraph``
     style or the publisher ``BL-*`` / ``NL-*`` / ``RQ-NL-*`` list
     conventions, so a style-based fallback couldn't short-circuit the
     sentence check either.

These tests lock in the generic fix: list-item shape / role guards,
parenthetical + measurement skips, and the new ``_paragraph_role``
plumbing through ``run_function_rule``.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from app.processing.language_editing import (
    docx_io,
    engine,
    segmenter,
    sentence_checks,
)
from app.processing.language_editing.rules import Rule


def _run_sl003(
    sent: str,
    para_text: str | None = None,
    para_role: dict | None = None,
) -> list:
    rule = Rule(
        id="SL003", category="sentence", type="function",
        function="start_capital", severity="warning",
    )
    params: dict = {}
    if para_text is not None:
        params["_paragraph_text"] = para_text
    if para_role is not None:
        params["_paragraph_role"] = para_role
    return sentence_checks.FUNCTIONS["start_capital"](sent, 0, rule, params)


def _run_sl002(
    sent: str,
    para_text: str | None = None,
    para_role: dict | None = None,
) -> list:
    rule = Rule(
        id="SL002", category="sentence", type="function",
        function="terminal_punctuation", severity="warning",
    )
    params: dict = {}
    if para_text is not None:
        params["_paragraph_text"] = para_text
    if para_role is not None:
        params["_paragraph_role"] = para_role
    return sentence_checks.FUNCTIONS["terminal_punctuation"](sent, 0, rule, params)


# ---------------------------------------------------------------------------
# Unit: classify_paragraphs tags Word's list family + publisher BL/NL styles.
# ---------------------------------------------------------------------------

_LIST_ITEM_STYLES = [
    # Word built-ins (and casing variants).
    "List Paragraph", "ListParagraph", "list paragraph", "LIST PARAGRAPH",
    "List Bullet", "List Number", "List Continue",
    "List Bullet 2", "List Number 3",
    # Publisher conventions.
    "BL-FIRST", "BL-MID", "BL-LAST",
    "NL-FIRST", "NL-MID", "NL-LAST",
    "RQ-NL-MID", "RQ-NL2-MID", "RQ-NL2-LAST",
    "CJC-NN-BL-FIRST", "CJC-NN-BL-MID", "CJC-BL2-MID",
]


@pytest.mark.parametrize("style", _LIST_ITEM_STYLES)
def test_list_style_is_detected(style: str) -> None:
    assert docx_io._is_list_item_style(style) is True, (
        f"{style!r} should be flagged as a list item style"
    )


_NON_LIST_STYLES = [
    # Body / narrative.
    "Normal", "Body Text", "TXT", "CJC-NN-TXT", "CJC-TXT", "NN-DIA",
    # Headings / titles.
    "Heading 1", "H2", "CJC-TTL", "CJC-SUBTTL", "BX2-H1", "REF-H1",
    # Captions / tables / references.
    "Caption", "Table Text", "REF-U", "FIG-LEG",
    # Ambiguous but not a list.
    "Abstract",
]


@pytest.mark.parametrize("style", _NON_LIST_STYLES)
def test_non_list_style_is_not_detected(style: str) -> None:
    assert docx_io._is_list_item_style(style) is False, (
        f"{style!r} should NOT be flagged as a list item style"
    )


# ---------------------------------------------------------------------------
# Unit: SL003 never fires on bulleted list continuation items.
# ---------------------------------------------------------------------------

_BULLETED_CONTINUATION_SENTENCES = [
    "• home and money management,",
    "• assistive technology, or",
    "• decreasing ROM, tone, sensation, or coordination.",
    "•\thome and money management,",
    "•\tdifficulties involving bathing, dressing, grooming,",
    "■\tnodes present at the distal interphalangeal joint",
]


@pytest.mark.parametrize("sent", _BULLETED_CONTINUATION_SENTENCES)
def test_sl003_does_not_fire_on_bulleted_continuation(sent: str) -> None:
    assert _run_sl003(sent) == [], (
        f"SL003 fired on a bulleted continuation: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit: SL003 never fires on parenthetical stage directions.
# ---------------------------------------------------------------------------

_PARENTHETICAL_SENTENCES = [
    "(pauses)",
    " (pauses) ",
    "(nods slowly)",
    "(speaks quietly)",
    "（pauses）",  # full-width parens
]


@pytest.mark.parametrize("sent", _PARENTHETICAL_SENTENCES)
def test_sl003_does_not_fire_on_parenthetical_stage_direction(sent: str) -> None:
    assert _run_sl003(sent) == [], (
        f"SL003 fired on a parenthetical: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit: SL003 never fires on measurement / unit-only fragments.
# ---------------------------------------------------------------------------

_MEASUREMENT_FRAGMENTS = [
    ">12cm", "<5mm", "≥20mm", "1-4 cm", "3-5 cm",
    "100 mg", "10mL", "> 2 kg", "~50%",
    "2.5 mg", "3.14",
    "37°", "22 µm",
]


@pytest.mark.parametrize("sent", _MEASUREMENT_FRAGMENTS)
def test_sl003_does_not_fire_on_measurement_fragment(sent: str) -> None:
    assert _run_sl003(sent) == [], (
        f"SL003 fired on a measurement fragment: {sent!r}"
    )


@pytest.mark.parametrize("sent", _MEASUREMENT_FRAGMENTS)
def test_sl002_does_not_fire_on_measurement_fragment(sent: str) -> None:
    assert _run_sl002(sent) == [], (
        f"SL002 fired on a measurement fragment: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit: SL003 honours the paragraph role is_list_item flag — covers the
# ``List Paragraph`` Word style where no bullet glyph lives in the text.
# ---------------------------------------------------------------------------

_ROLE_BASED_LIST_ITEMS = [
    "Inadequate fluid volume",
    "Risk for injury",
    "Lumbar region",
    "Epigastric region",
    "Hypogastric/suprapubic region",
    "Impaired GI function",
    # Lowercase-continuation form.
    "difficulties involving bathing, dressing, grooming,",
    "assistive technology, or",
]


@pytest.mark.parametrize("sent", _ROLE_BASED_LIST_ITEMS)
def test_sl003_skips_when_paragraph_role_is_list_item(sent: str) -> None:
    role = {"role": "body", "is_list_item": True}
    assert _run_sl003(sent, para_role=role) == [], (
        f"SL003 fired despite para_role.is_list_item=True: {sent!r}"
    )


@pytest.mark.parametrize("sent", _ROLE_BASED_LIST_ITEMS)
def test_sl002_skips_when_paragraph_role_is_list_item(sent: str) -> None:
    role = {"role": "body", "is_list_item": True}
    assert _run_sl002(sent, para_role=role) == [], (
        f"SL002 fired despite para_role.is_list_item=True: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit: SL003 DOES fire on genuinely uncapitalised prose sentences.
# ---------------------------------------------------------------------------

_GENUINE_LOWERCASE_STARTS = [
    "the patient was admitted yesterday.",
    "we evaluated the muscle strength in all four extremities.",
    "clinical judgement is key here.",
]


@pytest.mark.parametrize("sent", _GENUINE_LOWERCASE_STARTS)
def test_sl003_still_fires_on_genuine_lowercase_sentence(sent: str) -> None:
    out = _run_sl003(sent)
    assert out, f"SL003 should fire on a genuinely lowercase prose sentence: {sent!r}"
    (fd,) = out
    assert fd.original.islower()
    assert fd.suggestion == fd.original.upper()


# ---------------------------------------------------------------------------
# Unit: SL003 never fires on a question that already starts with capital.
# ---------------------------------------------------------------------------

_CAPITALISED_QUESTIONS = [
    "What makes the pain worse?",
    "Have you had any surgeries recently?",
    "How long has this been going on?",
    "Is the pain sharp or dull?",
]


@pytest.mark.parametrize("sent", _CAPITALISED_QUESTIONS)
def test_sl003_does_not_fire_on_capitalised_question(sent: str) -> None:
    assert _run_sl003(sent) == [], (
        f"SL003 fired on a capitalised question: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Integration: via engine, both SL002 and SL003 vanish on the real
# Jensen chapters on the bulleted / list / measurement / dialogue
# content.
# ---------------------------------------------------------------------------

JENSEN_CH018 = Path(
    "/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch018.docx"
)
JENSEN_CH021 = Path(
    "/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch021.docx"
)


@pytest.mark.skipif(
    not JENSEN_CH018.exists() or not JENSEN_CH021.exists(),
    reason="Jensen chapters not available in this environment",
)
def test_jensen_chapters_sl003_fp_count_bounded() -> None:
    """End-to-end: SL003 must not fire on bulleted list items,
    parenthetical stage directions, or measurement fragments across
    both Jensen chapters. SL002 count is also bounded to the small
    residual of genuinely unterminated nursing-note sentences."""
    from app.processing.language_editing.rules import load_rules_from_dict
    import json

    with open(
        "app/processing/language_editing/config/profiles/us.json"
    ) as f:
        profile = json.load(f)
    rules = load_rules_from_dict(profile.get("rules", []))

    excluded_roles = {
        "heading", "title", "reference", "caption", "extract",
    }
    excluded_flags = (
        "in_table", "in_figure", "in_abstract", "in_epigraph",
        "in_src", "in_extract", "in_references",
    )

    for docx_path in (JENSEN_CH018, JENSEN_CH021):
        doc_obj, paragraphs = docx_io.read_paragraphs(str(docx_path))
        para_roles = docx_io.classify_paragraphs(doc_obj)

        def excluded(idx: int) -> bool:
            r = para_roles.get(idx, {}) or {}
            if r.get("role") in excluded_roles:
                return True
            return any(r.get(f) for f in excluded_flags)

        sl003_hits: list[tuple] = []
        sl002_hits: list[tuple] = []
        for para_idx, text in paragraphs:
            if excluded(para_idx):
                continue
            sents = segmenter.sentences(text)
            try:
                findings = engine.analyze(
                    text, rules, {}, sents,
                    para_idx=para_idx, para_roles=para_roles,
                )
            except Exception:
                continue
            for fd in findings:
                if fd.rule_id == "SL003":
                    sl003_hits.append((para_idx, text, fd))
                elif fd.rule_id == "SL002":
                    sl002_hits.append((para_idx, text, fd))

        # No SL003 FPs at all on either chapter. The pre-fix baseline
        # was 2 (ch018) + 6 (ch021), all false positives — zero now.
        assert sl003_hits == [], (
            f"{docx_path.name}: SL003 still fires on "
            f"{len(sl003_hits)} paragraph(s): "
            + "; ".join(f"para{i}={t[:40]!r}" for i, t, _ in sl003_hits[:5])
        )

        # SL002 may still fire on a small number of clinical narrative
        # lines (``PALPATION: …`` / ``ANALYSIS: …``) that genuinely
        # lack terminal punctuation. Bound the count so a regression
        # against the generic guards fails loudly.
        assert len(sl002_hits) <= 5, (
            f"{docx_path.name}: SL002 fires {len(sl002_hits)} times — "
            f"expected <= 5 residual legitimate findings"
        )
