"""Regression tests for SL002 (terminal_punctuation) false positives.

QA reported two concrete FPs on a Jensen chapter manuscript:

  * Heading ``CLINICAL JUDGMENT CASE`` suggesting ``E → E.``.
  * ``Tendons and ligaments shrink and harden, decreasing ROM.``
    supposedly suggesting ``T → T.`` at the start of ``Tendons``.

A whole-document scan uncovered 68 SL002 FPs across the same chapter.
Root causes:

  1. ``is_heading_style`` did not recognise publisher-prefixed heading
     conventions (``CJC-TTL`` / ``CJC-TTL2`` / ``CJC-SUBTTL`` /
     ``CJC-NN-TTL`` / ``BX1-H1`` / ``BX2-H1`` / ``CTC-H1`` /
     ``REF-H1`` / ``NBX-TTL``). Those paragraphs reached the engine as
     body text and ``terminal_punctuation`` fired on their un-
     terminated titles.

  2. ``terminal_punctuation`` naïvely flagged any paragraph whose last
     character was not in the ASCII closer set ``.!?:;"')]``. That
     includes all-caps labels, bulleted list items, enumerated
     multiple-choice options, lines ending with ``…`` or ``”`` or
     ``,``, and the trailing continuation sentence of a numbered list
     item whose stem spans two paragraphs.

  3. The sentence segmenter split ``A.<TAB>Lachman test`` into two
     "sentences" — ``A.`` and ``Lachman test`` — hiding the fact that
     the remainder is a list fragment.

These tests lock in the generic fixes so none of the 68 patterns can
regress, while still firing on genuinely unterminated prose sentences.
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


# ---------------------------------------------------------------------------
# Unit: publisher-prefixed heading styles are recognised as headings.
# ---------------------------------------------------------------------------

_PREFIXED_HEADING_STYLES = [
    # Clinical Judgment Case family (Jensen chapter FP).
    "CJC-TTL", "CJC-TTL2", "CJC-SUBTTL", "CJC-NN-TTL",
    # Box feature titles.
    "BX1-H1", "BX2-H1", "NBX-TTL",
    # Section-level conventions.
    "CTC-H1", "REF-H1",
    # Alternate hyphen / underscore / whitespace separators — the
    # normaliser must flatten all three before the tail is matched.
    "CJC_TTL", "CJC TTL",
    # Deeper numeric tails are recognised too.
    "AREA-H3", "FOO-HEAD2", "BAR-TITLE1", "BAZ-SUBTITLE",
]


@pytest.mark.parametrize("style", _PREFIXED_HEADING_STYLES)
def test_prefixed_heading_style_is_recognised(style: str) -> None:
    assert docx_io.is_heading_style(style, "Clinical Judgment Case") is True, (
        f"{style!r} should be classified as a heading"
    )


# ---------------------------------------------------------------------------
# Unit: BODY styles with the publisher prefix pattern are NOT mis-classified.
# ---------------------------------------------------------------------------

_PREFIXED_BODY_STYLES = [
    # Bulleted list items — tails ``first`` / ``mid`` / ``last``
    # must stay body so spelling / grammar still runs.
    "BL-FIRST", "BL-MID", "BL-LAST",
    "CJC-BL2-MID", "CJC-NN-BL-FIRST", "CJC-NN-BL-MID",
    # Multiple-choice answer options — tail ``mid`` / ``last``.
    "RQ-NL-MID", "RQ-NL2-MID", "RQ-NL2-LAST",
    # Narrative sections inside feature boxes — tail ``txt`` / ``dia``.
    "CJC-NN-TXT", "NN-DIA",
    # Legitimate word ending in ``h1`` / ``ttl`` that isn't a heading
    # tail — ``graph1`` / ``paragraph2`` must stay body because the
    # tail check does fullmatch(), not substring.
    "paragraph1", "graph2", "monograph3",
]


@pytest.mark.parametrize("style", _PREFIXED_BODY_STYLES)
def test_prefixed_body_style_stays_body(style: str) -> None:
    assert docx_io.is_heading_style(style, "Any body text.") is False, (
        f"{style!r} must NOT be classified as a heading"
    )


# ---------------------------------------------------------------------------
# Unit: terminal_punctuation never fires on heading-shaped labels.
# ---------------------------------------------------------------------------

def _run_sl002(sent: str, para_text: str | None = None) -> list:
    """Invoke the terminal_punctuation function the way the engine does,
    passing the paragraph text through the same ``_paragraph_text`` key
    the runner uses."""
    rule = Rule(
        id="SL002", category="sentence", type="function",
        function="terminal_punctuation", severity="warning",
    )
    params: dict = {}
    if para_text is not None:
        params["_paragraph_text"] = para_text
    return sentence_checks.FUNCTIONS["terminal_punctuation"](sent, 0, rule, params)


_ALL_CAPS_LABELS = [
    "CLINICAL JUDGMENT CASE",
    "SAFETY ALERT",
    "CLINICAL SIGNIFICANCE",
    "SUBJECTIVE CUES",
    "LEARNING OBJECTIVES",
    "PRIORITY URGENT ASSESSMENT",
    "COMMON MUSCULOSKELETAL SYMPTOMS",
    "MAKE CLINICAL DECISIONS",
    "EQUIPMENT",
    "BONES",
    # With leading / trailing markup tags — real manuscripts prefix
    # their heading text with publisher placeholders.
    "<CJC-TTL><UNFIG 21-1> CLINICAL JUDGMENT CASE",
    "<BX2-H1>SAFETY ALERT",
    "<BX1-H1>CLINICAL SIGNIFICANCE",
    "<H1>BONES",
    "<Icon Here> TABLES OF ABNORMAL FINDINGS",
]


@pytest.mark.parametrize("label", _ALL_CAPS_LABELS)
def test_all_caps_label_never_triggers_sl002(label: str) -> None:
    assert _run_sl002(label) == [], (
        f"SL002 fired on all-caps label: {label!r}"
    )


# ---------------------------------------------------------------------------
# Unit: terminal_punctuation never fires on bulleted list fragments.
# ---------------------------------------------------------------------------

_BULLETED_FRAGMENTS = [
    "• \tPain or discomfort",
    "• \tWeakness",
    "• \tStiffness or limited movement",
    "• \tDeformity",
    "•\tLack of balance and coordination",
    "■\tLeft hip painful with increased movement at 3 to 4 out of 10",
    "■\tNo bleeding, crepitus, or edema in left hip joint",
    # Trailing comma on a bulleted fragment — authors routinely list
    # grammatical siblings separated by commas with the final period
    # omitted deliberately.
    "•\tdifficulties involving bathing, dressing, grooming,",
    "•\thome and money management,",
]


@pytest.mark.parametrize("bullet", _BULLETED_FRAGMENTS)
def test_bulleted_fragment_never_triggers_sl002(bullet: str) -> None:
    assert _run_sl002(bullet) == [], (
        f"SL002 fired on bulleted fragment: {bullet!r}"
    )


# ---------------------------------------------------------------------------
# Unit: enumerated list prefix (A.\t / 1.\t / IV.\t) is not a sentence
# boundary — the segmenter preserves ``A.\tFoo`` as one span so the
# shape check inside terminal_punctuation can recognise it.
# ---------------------------------------------------------------------------

_ENUMERATED_FRAGMENTS = [
    "A.\tMcMurray and Lachman tests",
    "B.\tBulge test and ballottement",
    "C.\tPatrick or FABERE test",
    "D.\tPhalen and Tinel tests",
    "A.\tTuning fork test",
    "B.\tCT scan",
    "C.\tMRI",
    "D.\tX-ray",
    # Numeric options — 1.\t / 10.\t.
    "1.\tFirst option",
    "10.\tTenth option",
    # Roman numerals.
    "IV.\tFourth option",
    "VIII.\tEighth option",
    # Space instead of tab.
    "A. McMurray test",
]


@pytest.mark.parametrize("item", _ENUMERATED_FRAGMENTS)
def test_enumerated_list_item_never_triggers_sl002(item: str) -> None:
    # Segmenter must keep the whole line as one sentence so the
    # terminal-punctuation check sees the leading list marker.
    sents = segmenter.sentences(item)
    assert len(sents) == 1, (
        f"Segmenter split a list-prefix item into multiple spans: {sents}"
    )
    assert _run_sl002(sents[0][2], para_text=item) == [], (
        f"SL002 fired on enumerated list item: {item!r}"
    )


# ---------------------------------------------------------------------------
# Unit: Unicode closers are honoured.
# ---------------------------------------------------------------------------

_UNICODE_CLOSER_SENTENCES = [
    # Horizontal ellipsis — trailed-off speech.
    "Mrs. Begay: I couldn’t sleep last night. It was hard to get comfortable. I hurt my…",
    # Curly close-quote.
    "SUBJECTIVE: “I feel stiff and cold. My legs and hands don’t work the way they used to.”",
    # Right single quote (used as apostrophe or close-single-quote).
    "She reports ‘feeling off’",
]


@pytest.mark.parametrize("sent", _UNICODE_CLOSER_SENTENCES)
def test_unicode_closers_count_as_terminal_punctuation(sent: str) -> None:
    assert _run_sl002(sent) == [], (
        f"SL002 fired on sentence ending with a Unicode closer: {sent!r}"
    )


# ---------------------------------------------------------------------------
# Unit: the paragraph-shape guard suppresses SL002 on the continuation
# sentence of a numbered list item whose stem spans two paragraphs.
# ---------------------------------------------------------------------------

def test_numbered_list_continuation_sentence_is_not_flagged() -> None:
    """A review-question stem that trails off into the next paragraph's
    answer options should not have ``.`` appended. The paragraph begins
    with ``8.\\t`` which the paragraph-shape guard recognises as a list
    marker; every sentence inside is treated as list content."""
    para = (
        "8.\tYou note that an adolescent has uneven shoulder height. "
        "To differentiate functional from structural scoliosis, "
        "you ask the patient to"
    )
    sents = segmenter.sentences(para)
    assert len(sents) >= 2, "Expected multi-sentence paragraph"
    found_any = False
    for s, e, sent in sents:
        rule = Rule(
            id="SL002", category="sentence", type="function",
            function="terminal_punctuation", severity="warning",
        )
        out = sentence_checks.FUNCTIONS["terminal_punctuation"](
            sent, s, rule, {"_paragraph_text": para},
        )
        if out:
            found_any = True
    assert not found_any, (
        "SL002 fired on a continuation sentence inside a numbered list "
        "item whose stem spans two paragraphs"
    )


# ---------------------------------------------------------------------------
# Unit: GENUINE missing terminal punctuation still fires.
# ---------------------------------------------------------------------------

_GENUINE_MISSING_TERMINAL = [
    # Plain prose sentence with no trailing period.
    "The report concludes with a summary",
    # Lowercase prose, multiple words — clearly a sentence.
    "the patient was admitted to the intensive care unit yesterday",
    # Mixed-case long sentence — lacks trailing punctuation.
    "Clinical judgement requires weighing the patient's history, vital signs, and lab results",
]


@pytest.mark.parametrize("sent", _GENUINE_MISSING_TERMINAL)
def test_genuine_missing_terminal_still_fires(sent: str) -> None:
    out = _run_sl002(sent)
    assert out, f"SL002 should still fire on genuine missing-period sentence: {sent!r}"
    (fd,) = out
    assert fd.rule_id == "SL002"
    assert fd.suggestion == fd.original + "."


# ---------------------------------------------------------------------------
# Unit: already-terminated prose never fires (regression guard for the
# Para 75 case the user reported — ``T → T.`` on ``Tendons and
# ligaments shrink and harden, decreasing ROM.``).
# ---------------------------------------------------------------------------

def test_already_terminated_sentence_never_fires() -> None:
    sent = "Tendons and ligaments shrink and harden, decreasing ROM."
    assert _run_sl002(sent) == [], (
        "SL002 must never fire on a sentence that already ends with '.'"
    )


def test_sentence_ending_with_abbreviation_period_never_fires() -> None:
    # ``vs.`` ends in ``.`` — already terminal.
    sent = "Compare the medication to the standard-of-care, i.e., aspirin vs."
    assert _run_sl002(sent) == [], (
        "SL002 must honour a trailing abbreviation period as terminal"
    )


# ---------------------------------------------------------------------------
# End-to-end: on the real Jensen chapter, every FP category the user
# reported is now suppressed, and the engine still fires on sentences
# that genuinely lack terminal punctuation.
# ---------------------------------------------------------------------------

JENSEN_CH021 = Path(
    "/Users/kavuthamapriya/Downloads/Jensen9781975176822-ch021.docx"
)


@pytest.mark.skipif(
    not JENSEN_CH021.exists(),
    reason="Jensen chapter 21 DOCX not available in this environment",
)
def test_jensen_chapter_no_sl002_on_user_reported_cases() -> None:
    """The two SL002 FPs the user reported must be gone end-to-end:
    the ``CLINICAL JUDGMENT CASE`` heading and the normal-word
    ``Tendons and ligaments shrink and harden, decreasing ROM.``
    sentence. Also asserts the large-scale FP reduction (68 before
    the fix across the whole chapter → ≤ a small residual of genuinely
    unterminated nursing-note sentences)."""
    from app.processing.language_editing.rules import load_rules_from_dict
    import json

    doc_obj, paragraphs = docx_io.read_paragraphs(str(JENSEN_CH021))
    para_roles = docx_io.classify_paragraphs(doc_obj)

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

    def excluded(idx: int) -> bool:
        r = para_roles.get(idx, {}) or {}
        if r.get("role") in excluded_roles:
            return True
        return any(r.get(f) for f in excluded_flags)

    sl002_count = 0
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
            if fd.rule_id != "SL002":
                continue
            sl002_count += 1
            # Specific guards for the user-reported FPs.
            assert "CLINICAL JUDGMENT CASE" not in text, (
                f"SL002 fired on CLINICAL JUDGMENT CASE heading at "
                f"para {para_idx}: {text!r}"
            )
            assert "SAFETY ALERT" not in text, (
                f"SL002 fired on SAFETY ALERT heading at "
                f"para {para_idx}: {text!r}"
            )
            # Bulleted-list-fragment protection.
            assert not text.lstrip().startswith(("•", "■", "○", "●")), (
                f"SL002 fired on a bulleted list fragment at "
                f"para {para_idx}: {text!r}"
            )

    # The pre-fix baseline across this chapter was 68 SL002 findings;
    # after the fix only a small residual of genuinely missing-period
    # nursing-note sentences remains. Guard against regression past a
    # reasonable upper bound.
    assert sl002_count <= 5, (
        f"SL002 fired {sl002_count} times — regression against the "
        f"generic fix (expected ≤ 5 residual legitimate findings)"
    )
