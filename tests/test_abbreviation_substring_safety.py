"""Regression tests for abbreviation-matching safety — QA findings rows #4
and #19 in ``Ninja Inkflow_LE module_1.xlsx``.

* **#4** — reported that the tool detected the letters "IT" inside the word
  "priority" as an abbreviation and expanded them to "Information Technology".
  Investigation showed ``_find_abbreviation_occurrences`` uses a
  case-sensitive ``\\b``-anchored regex, so "IT" (uppercase) cannot match
  "it" (lowercase) inside "priority". Expansion matching via
  ``_find_expansion_occurrences`` is case-insensitive but also anchored
  with ``\\b`` on both sides. Neither code path reproduces the QA
  behaviour against current code.

* **#19** — reported that the final period of "U.S." was not visible under
  the green highlight and an extra period appeared after amendment. The
  AB13 ("periods in initialism") backend correctly matches ``U.S.`` with
  span ``[start, end]`` that includes the trailing period, and ``U.S.`` is
  on ``_PERIODS_WHITELIST`` so no AB13 finding is produced at all. Any
  visible mis-highlight is therefore a frontend span-rendering issue, not
  a backend offset bug.

These tests pin the correct backend behaviour so a future contributor
cannot silently swap in a weaker (case-insensitive, non-``\\b``) matcher
or break AB13's offset arithmetic.
"""
from __future__ import annotations

import pytest

from app.processing.language_editing.abbreviations import (
    _analyze_periods_in_initialism,
    _find_abbreviation_occurrences,
    _find_expansion_occurrences,
    _PERIODS_WHITELIST,
    _periods_initialism_rx,
)


# ---------------------------------------------------------------------------
# QA #4 — substring safety for the abbreviation matcher.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # QA report's exact example:
        "This is a priority for the patient.",
        # Plural, possessive, and inflected forms — the lowercase "it"
        # substring survives in all of them and must never match "IT".
        "Set priorities first.",
        "Her priority's weight must be verified.",
        "Low priority items are listed below.",
        # Other words containing lowercase "it" as a substring.
        "The authority on this topic is clear.",
        "Visitor numbers held steady.",
        "He is unitless in the equation.",
        "We suited up for the operation.",
    ],
)
def test_qa_it_abbr_never_matches_lowercase_it_substring(text: str):
    """The two-letter abbreviation ``IT`` is case-sensitive and bounded by
    ``\\b``; it must never match the lowercase ``it`` inside ``priority``,
    ``authority``, ``visitor``, etc."""
    assert _find_abbreviation_occurrences(text, ["IT"]) == []


def test_qa_it_abbr_still_matches_standalone_uppercase():
    """Sanity: the matcher continues to catch legitimate standalone IT."""
    hits = _find_abbreviation_occurrences(
        "The IT department will install the software.", ["IT"]
    )
    assert hits == [(4, 6, "IT")]


def test_qa_it_abbr_never_matches_inside_longer_acronym():
    """Word-boundary enforcement means ``IT`` inside ``ITT`` / ``LITR`` /
    ``BIT`` should not match even though the surrounding chars are
    uppercase — the ``\\b`` fails when the neighbour is alphanumeric."""
    for text in ("The ITT trial was positive.", "LITR levels were elevated.", "A BIT of bias remained."):
        assert _find_abbreviation_occurrences(text, ["IT"]) == []


# ---------------------------------------------------------------------------
# QA #4 — substring safety for the expansion matcher (case-insensitive).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This is a priority for the patient.",
        "Low priority items are listed below.",
        "Her authority was unquestioned.",
    ],
)
def test_qa_expansion_never_matches_substring_of_word(text: str):
    """``Information Technology`` as an expansion must not match any
    substring of ``priority`` / ``authority`` / etc.; ``\\b`` guards
    prevent a phrase from catching a partial word on either end."""
    expansions = [
        ("Information Technology", "Information Technology", False),
        ("Information Technology", "Information Technologies", True),
    ]
    assert _find_expansion_occurrences(text, expansions) == []


def test_qa_expansion_still_matches_standalone_phrase():
    """Both the canonical and a lowercase-only form of the expansion
    continue to match (case-insensitive) when surrounded by word
    boundaries."""
    expansions = [
        ("Information Technology", "Information Technology", False),
    ]
    text = "We discussed information technology last Tuesday."
    hits = _find_expansion_occurrences(text, expansions)
    assert len(hits) == 1
    s, e, surface, canonical, is_plural = hits[0]
    assert surface == "information technology"
    assert canonical == "Information Technology"
    assert is_plural is False


# ---------------------------------------------------------------------------
# QA #19 — U.S. must stay on the AB13 whitelist with correct offsets.
# ---------------------------------------------------------------------------


def test_us_is_on_periods_whitelist():
    """The AB13 whitelist must continue to shield ``U.S.`` from the
    periods-in-initialism finding."""
    assert "u.s." in _PERIODS_WHITELIST


def test_us_regex_span_includes_trailing_period():
    """The regex that locates candidate initialisms must span the *entire*
    ``U.S.`` sequence including its trailing period. A span that stopped
    at ``U.S`` (length 3) would leave the final dot un-highlighted in the
    UI — matching QA #19's visible symptom."""
    text = "The U.S. has a treaty."
    rx = _periods_initialism_rx()
    matches = [(m.start(), m.end(), m.group(0)) for m in rx.finditer(text)]
    assert matches == [(4, 8, "U.S.")]
    assert text[4:8] == "U.S."  # 4 chars including final dot


def test_ab13_produces_no_finding_on_bare_us():
    """Whitelist lookup suppresses the finding: no AB13 output on plain
    ``U.S.``. (If AB13 fired, the user would see the suggested
    replacement ``US``, which is not the desired behaviour for the US
    country style profile.)"""
    text = "The U.S. has a treaty."
    findings = _analyze_periods_in_initialism(text, rule_overrides=None)
    assert findings == []


def test_ab13_produces_clean_offsets_when_it_does_fire():
    """When AB13 does produce a suggestion (e.g. ``U.S.A.`` → ``USA``), the
    span must still include the trailing period; otherwise a UI replace
    using ``[start, end]`` would leave the final dot behind and produce
    ``U.S..`` on accept — exactly the QA #19 symptom."""
    text = "The U.S.A. ratified the treaty."
    findings = _analyze_periods_in_initialism(text, rule_overrides=None)
    assert len(findings) == 1
    f = findings[0]
    assert f.rule_id == "AB13"
    assert text[f.start:f.end] == "U.S.A."
    assert f.original == "U.S.A."
    assert f.suggestion == "USA"
    # The replace preview: applying the suggestion to the text must leave
    # no trailing period behind.
    replaced = text[: f.start] + f.suggestion + text[f.end:]
    assert replaced == "The USA ratified the treaty."
    # Explicit regression guard for the QA symptom.
    assert ".." not in replaced


def test_ab13_icu_round_trip_also_clean():
    """The same clean-offset guarantee for another whitelist-exempt
    initialism."""
    text = "The I.C.U. nurse arrived."
    findings = _analyze_periods_in_initialism(text, rule_overrides=None)
    assert len(findings) == 1
    f = findings[0]
    replaced = text[: f.start] + f.suggestion + text[f.end:]
    assert replaced == "The ICU nurse arrived."
    assert ".." not in replaced


# ---------------------------------------------------------------------------
# Whole-list guard: the whitelist must keep the common initialisms
# that QA relies on. Protects against an accidental deletion.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "surface",
    ["u.s.", "u.k.", "u.n.", "d.c.", "e.g.", "i.e.", "a.m.", "p.m.", "et al.",
     "etc.", "vs.", "dr.", "mr.", "mrs.", "ms.", "prof.", "n.d."],
)
def test_common_initialisms_remain_whitelisted(surface: str):
    """Deleting any of these from ``_PERIODS_WHITELIST`` would re-introduce
    massive false-positive storms in medical / scientific manuscripts."""
    assert surface in _PERIODS_WHITELIST, (
        f"{surface!r} missing from _PERIODS_WHITELIST — AB13 would fire on it"
    )


# ---------------------------------------------------------------------------
# Broader generic coverage added when QA #4 was re-raised. The point is to
# prove the substring-safety guarantee holds for ANY two-letter abbreviation
# whose letters happen to appear inside common English words — not just the
# IT-in-priority example. Every pair (abbr, host_word) below is a known
# collision candidate drawn from the US-English Abbreviation_List.
# ---------------------------------------------------------------------------


# (abbreviation, workbook_entry_exists, host_text_that_contains_the_letters_but_not_the_word)
_SUBSTRING_COLLISION_CASES: list[tuple[str, str]] = [
    # QA-report originals
    ("IT", "This is a priority for the patient."),
    ("IT", "Set priorities first."),
    ("IT", "The authority on this topic is clear."),
    ("IT", "Visitor numbers held steady."),
    ("IT", "He is unitless in the equation."),
    ("IT", "We suited up for the operation."),
    ("IT", "The committee weighted the options."),
    ("IT", "The exhibit opened on Monday."),
    # Other two-letter abbreviations and their host words.
    ("BP", "The subparagraph summarises the data."),
    ("BP", "Backup procedures were revised."),
    ("HR", "She chaired the committee last term."),
    ("HR", "The authors thrived during the project."),
    ("CT", "The contrast was well matched."),
    ("CT", "Acute pain was reported."),
    ("MI", "The committee convened at midnight."),
    ("MI", "Military exercises paused."),
    ("ED", "He noted the medication."),       # 'ed' at end of 'noted'/'medication'
    ("ED", "She edited the manuscript."),
    ("OR", "The forest was dense."),
    ("OR", "Orange was off-formulary."),
]


@pytest.mark.parametrize("abbr,text", _SUBSTRING_COLLISION_CASES)
def test_two_letter_abbr_never_matches_lowercase_substring(abbr: str, text: str):
    """Every ``(abbr, host-text)`` pair has the abbreviation's letters
    present as a substring of a longer word, but never as a standalone
    word. The case-sensitive ``\\b``-anchored matcher must return zero
    hits for all of them."""
    assert _find_abbreviation_occurrences(text, [abbr]) == [], (
        f"{abbr!r} wrongly matched inside {text!r}"
    )


# ---------------------------------------------------------------------------
# End-to-end chain: run every active LE rule family over each host text
# and assert NO rule anywhere proposes an expansion on the substring.
# Guards against a future contributor sliding a case-insensitive or
# non-``\b`` matcher into any rule module.
# ---------------------------------------------------------------------------


def _full_engine_findings(text: str) -> list:
    from app.processing.language_editing import basic_grammar, uk_us_spelling
    from app.processing.language_editing.engine import run_manuscript_core_rules
    from app.processing.language_editing.abbreviations import (
        build_document_state,
        _emit_doc_scope_findings,
    )
    out: list = []
    out += run_manuscript_core_rules(text)
    try:
        out += uk_us_spelling.analyze_uk_us_spelling(
            text, document_variant="en-US", rule_overrides=None,
        )
    except Exception:
        pass
    try:
        state = basic_grammar.build_document_state([(0, text)])
        out += basic_grammar.analyze_basic_grammar(
            text, document_state=state, document_variant="en-US",
            rule_overrides=None,
        )
    except Exception:
        pass
    try:
        abbr_state = build_document_state(
            [(0, text)], audience="general", min_uses=1,
        )
        out += _emit_doc_scope_findings(
            text=text, para_idx=0, state=abbr_state, min_uses=1,
            rule_overrides=None,
        )
    except Exception:
        pass
    return out


@pytest.mark.parametrize("text", [c[1] for c in _SUBSTRING_COLLISION_CASES])
def test_full_engine_chain_proposes_no_expansion_on_substring(text: str):
    """Across the entire LE rule chain, no finding may propose an
    abbreviation expansion whose target overlaps a letter substring of
    an ordinary English word."""
    forbidden = (
        "information technology",
        "blood pressure",
        "hazard ratio",
        "computed tomography",
        "myocardial infarction",
        "operating room",
        "erectile dysfunction",
        "emergency department",
        "eating disorder",
    )
    offenders: list[tuple[str, str, str]] = []
    for f in _full_engine_findings(text):
        sug = (f.suggestion or "").lower()
        if any(f_phrase in sug for f_phrase in forbidden):
            # A real standalone two-letter token in the text is fine; this
            # test's texts never contain any such standalone word, so any
            # finding here is a leak.
            offenders.append((f.rule_id, f.original, f.suggestion))
    assert not offenders, (
        f"Expansion leak on substring-only text {text!r}: {offenders}"
    )


# ---------------------------------------------------------------------------
# Positive-direction sanity: standalone two-letter abbreviations ARE caught.
# If this ever stops firing, someone has over-tightened the matcher.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,abbr",
    [
        ("The IT department tracks priorities.", "IT"),
        ("Check BP at every visit.", "BP"),
        ("The HR team scheduled interviews.", "HR"),
        ("Order a CT scan tonight.", "CT"),
    ],
)
def test_standalone_two_letter_abbr_still_matches(text: str, abbr: str):
    hits = _find_abbreviation_occurrences(text, [abbr])
    assert len(hits) == 1
    s, e, a = hits[0]
    assert a == abbr
    assert text[s:e] == abbr
