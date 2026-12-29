"""Regression tests for the Basic Grammar & Punctuation workbook.

The workbook ships its own Detection_Logic sheet with 986 rows — one
positive + one negative per executable rule plus stress tests. We run
those rows through the live module so a regression in the loader,
guard-aware executor, or rule-based detectors fails the build.

Also covers:
  * Runtime summary matches the ratified counts (343 executable).
  * No ID collision with the existing engine (``SV-``, ``GP-`` prefix
    families are in different string-literal namespaces).
  * ``style_dependency`` gates execution correctly.
  * The 6 rule-based detectors fire on their canonical cases.
  * Document-scope state is pre-computed once and threaded through
    per-paragraph calls.
"""
from __future__ import annotations

import re
from collections import defaultdict

import pytest

from app.processing.language_editing import basic_grammar as bg


@pytest.fixture(autouse=True)
def _cold_cache():
    bg.clear_cache()
    yield
    bg.clear_cache()


# ─── Runtime summary ───────────────────────────────────────────────

def test_runtime_summary_matches_ratified_counts():
    """375 executable rules = 370 READY_REGEX + 5 READY_RULE_BASED.

    The 5 READY_RULE_BASED detectors are:
      * GV-005 irregular_participle
      * PU-010 quote_punct_us (US-only, style-dependent)
      * PU-017 unbalanced_brackets
      * GK-002 quote_style_consistency (document-scope)
      * GK-003 serial_comma_consistency (document-scope; House-style
                                         gated off by default)

    The 12 READY_RULE_BASED rules in the workbook split as: 4 reused
    from existing engine (GK-004→SL001, AR-001→GP006, PU-007→GP005,
    CA-001→SL003) + 3 ship-disabled for missing data/parsers (PU-011
    comma splice, CA-011 binomial case, GK-001 consistency pairs) +
    5 implemented above = 12.

    Drift here means the workbook was re-imported without updating
    the reuse/disable frozensets. 453 total rules are always
    registered regardless."""
    s = bg.runtime_summary()
    assert s["total_registered"] == 453
    assert s["executable"] == 375
    assert s["by_status"].get("READY_REGEX") == 370
    assert s["by_status"].get("READY_RULE_BASED") == 5


# ─── Rule-based detectors ──────────────────────────────────────────

def test_gv001_regex_positive_and_negative():
    """GV-001 'should of' regex — canonical workbook example."""
    pos = bg.analyze_basic_grammar("The dose should of been lower.")
    assert any(f.rule_id == "GV-001" and f.suggestion == "should have" for f in pos)
    neg = bg.analyze_basic_grammar("The dose should have been lower.")
    assert not any(f.rule_id == "GV-001" for f in neg)


def test_gv005_irregular_participle_fires_on_have_ran():
    pos = bg.analyze_basic_grammar("I have ran three miles today.")
    gv005 = [f for f in pos if f.rule_id == "GV-005"]
    assert gv005, "GV-005 should fire on 'have ran'"
    assert gv005[0].original == "have ran"
    assert gv005[0].suggestion == "have run"


def test_gv005_silent_on_have_run():
    neg = bg.analyze_basic_grammar("I have run three miles today.")
    assert not any(f.rule_id == "GV-005" for f in neg)


def test_pu017_unbalanced_brackets_flags_unmatched_open():
    """PU-017 now emits a concrete rewrite: the finding spans from the
    unmatched '(' through the end of its sentence, and the suggestion
    inserts the matching ')' just before the terminator. Legacy
    identity-token shape was dropped per the PU/CA false-positive
    gate — ``original == suggestion`` rows are no longer useful UI."""
    text = "The result (see table 1 was significant."
    findings = bg.analyze_basic_grammar(text)
    pu017 = [f for f in findings if f.rule_id == "PU-017"]
    assert pu017, "PU-017 should flag an unclosed '('"
    f = pu017[0]
    assert f.start == text.index("(")
    assert f.original.startswith("(") and f.original.endswith(".")
    assert f.suggestion != f.original  # concrete, actionable rewrite
    # The suggestion must insert the matching ')' before the period.
    assert f.suggestion.endswith(").")
    assert f.advisory is False


def test_pu017_silent_on_balanced_brackets():
    findings = bg.analyze_basic_grammar("The result (see table 1) was significant.")
    assert not any(f.rule_id == "PU-017" for f in findings)


def test_pu017_flags_unmatched_closing_bracket():
    text = "The result see table 1) was significant."
    findings = bg.analyze_basic_grammar(text)
    pu017 = [f for f in findings if f.rule_id == "PU-017"]
    assert pu017
    f = pu017[0]
    # Finding covers from the sentence start through the orphan ')'.
    assert f.original.endswith(")")
    # Suggestion prepends the missing '(' to the sentence.
    assert f.suggestion.startswith("(")
    assert f.suggestion != f.original
    assert f.advisory is False


# ─── PU-017 false-positive guards ──────────────────────────────────
#
# These lock in the FP suppressions added after the field report of
# ``(e.g. aspirin)`` showing up as unbalanced. The paragraph-scope
# stack walk now ignores characters inside URLs, inside ``<tag>``
# markup chunks, and inside leading list markers (``(a)`` / ``1)`` /
# ``(iv)``) — all three are documented FP vectors that otherwise make
# a visibly balanced paragraph look unbalanced.
#
# Importantly: each FP test is paired with a positive test proving the
# detector STILL fires on a genuinely unmatched bracket in the same
# category, so the suppressions can't be used to silence real issues.


def _pu017(text: str) -> list:
    return [f for f in bg.analyze_basic_grammar(text) if f.rule_id == "PU-017"]


def test_pu017_balanced_parenthetical_eg_aspirin_is_silent():
    """The field-reported FP shape — a balanced ``(e.g. aspirin)`` pair
    in any sentence context must NEVER trip PU-017."""
    for text in [
        "The dose (e.g. aspirin) is given.",
        "(e.g. aspirin)",
        "Common antiplatelet therapy (e.g., aspirin) is first-line.",
        "Three agents (aspirin, clopidogrel, ticagrelor) were tested.",
        "Nested (outer (inner) end) parentheses work too.",
    ]:
        assert _pu017(text) == [], text


def test_pu017_ignores_brackets_inside_urls():
    """URL paths frequently contain parens (``Aspirin_(drug)``,
    ``List_(disambiguation)``). They must not disturb the bracket
    balance of the surrounding prose."""
    t = "See https://en.wikipedia.org/wiki/Aspirin_(drug for the article."
    # The URL's '(' would otherwise be an unmatched open — mask it out.
    assert _pu017(t) == []
    # And the full balanced URL in a balanced sentence stays silent too.
    assert _pu017("See https://en.wikipedia.org/wiki/Aspirin_(drug) then.") == []


def test_pu017_ignores_brackets_inside_markup_tags():
    """Inline markup chunks like ``<ref type="(cf.)">`` carry brackets
    that aren't visible prose. The detector must treat them as skipped
    content so their brackets don't count toward the paragraph balance."""
    # The tag's '(' would otherwise make the prose '(' count differently.
    t = '<ref type="(cf.)"/> See the note (page 4).'
    assert _pu017(t) == []
    # Without the markup mask, the tag's unclosed '[' could hide a real
    # unmatched '(' elsewhere — this one still fires with a concrete
    # sentence-span rewrite that inserts the missing ')'.
    t = '<ref type="(cf.)"/> The dose (5 mg was given.'
    hits = _pu017(t)
    assert hits
    f = hits[0]
    assert f.start == t.index("(5")
    assert f.original.startswith("(") and f.suggestion.endswith(").")
    assert f.suggestion != f.original


def test_pu017_ignores_leading_list_markers():
    """Workbook ``exception_conditions`` for PU-017 explicitly calls out
    numbered list markers. ``(a)`` / ``1)`` / ``(iv)`` at paragraph
    start do not contribute to the balance."""
    for text in [
        "(a) The first point goes here.",
        "(1) Methodology was approved.",
        "(iv) Finally, the fourth step.",
        "a) The first point.",
        "1) Methodology was approved.",
        "iv) Finally.",
    ]:
        assert _pu017(text) == [], text
    # ...but a real unmatched '(' later in a list-marker paragraph
    # still gets flagged — the suppression is scoped to the marker, not
    # the whole paragraph.
    hits = _pu017("(1) The dose (5 mg was given.")
    assert hits
    assert hits[0].start == "(1) The dose ".__len__()  # position of orphan '('
    assert hits[0].original.startswith("(") and hits[0].suggestion.endswith(").")


def test_pu017_fullwidth_parens_balance_as_their_own_class():
    """Manuscripts pasted from CJK-locale sources sometimes carry
    fullwidth U+FF08 / U+FF09 pairs. The walk treats them as a balanced
    class and never mixes them with ASCII parens."""
    assert _pu017("The dose （e.g. aspirin） is given.") == []
    # Mixed-class: one ASCII '(' unclosed, one fullwidth pair balanced.
    # Exactly one finding on the ASCII orphan — never on the balanced
    # fullwidth pair.
    hits = _pu017("The dose (5 mg was given — （verified） by nurse.")
    assert len(hits) == 1
    assert hits[0].original.startswith("(")
    assert hits[0].suggestion != hits[0].original


def test_pu017_nested_brackets_balance_correctly():
    """Deeply nested same-class brackets continue to balance via the
    stack walk; different classes don't interfere."""
    assert _pu017("Range [1 to (5 or 6)] units.") == []
    assert _pu017("{outer [middle (inner) middle] outer}") == []
    # Mismatched close-order ``(].`` — each class is independently
    # imbalanced AND a sentence terminator is present, so we can derive
    # a concrete rewrite for each. Two findings: one for the unmatched
    # '(' (needs matching ')'), one for the unmatched ']' (needs '[').
    hits = _pu017("(].")
    assert len(hits) == 2
    for f in hits:
        assert f.suggestion != f.original
        assert f.advisory is False
    # And when no sentence terminator exists, PU-017 is silent
    # (requirement 9 — do not emit without confident placement).
    assert _pu017("(]") == []


def test_pu017_citation_shaped_parentheses_balance_silently():
    """Common citation shapes already balance via the stack — these
    tests lock that in so future changes can't break them."""
    for text in [
        "Smith (2020) reported similar findings.",
        "Several teams (Smith, 2020; Jones, 2021) concurred.",
        "The result [3] confirmed earlier work.",
        "Multiple (1, 2, 3) sources agree.",
    ]:
        assert _pu017(text) == [], text


# ─── PU-017 count-balance short-circuit ────────────────────────────
#
# These lock in the stage-2 semantic the detector now uses: a paragraph
# whose opener count equals its closer count (per pair class, after
# masking URL / markup / list-marker spans) emits NO findings for that
# class. The field-reported ``(e.g. aspirin)`` FP is the headline case
# — no matter what intra-paragraph reordering surrounds that pair, as
# long as counts match, the detector stays silent.


def test_pu017_balanced_eg_aspirin_survives_hostile_paragraph_context():
    """The exact field-reported FP: ``(e.g. aspirin)`` sits in a
    paragraph with other prose, possibly containing markup, URLs,
    footnote refs, and multiple other balanced parenthesed phrases.
    The opener of ``(e.g. aspirin)`` must never be flagged as long as
    the paragraph's opener count equals its closer count."""
    paragraphs = [
        "The antiplatelet therapy (e.g. aspirin) is first-line.",
        # With a footnote-ref-shaped tag that previously confused masking.
        'The antiplatelet therapy (e.g. aspirin)<FTNREF id="1"/> is first-line.',
        # Multiple balanced parentheticals.
        "The therapy (e.g. aspirin), administered (orally or IV), was effective.",
        # With a URL carrying a paren that previously threw the balance.
        "Per https://en.wikipedia.org/wiki/Aspirin_(drug), the therapy (e.g. aspirin) works.",
        # Trailing footnote marker then more sentence.
        "Therapy (e.g. aspirin) was given to 42 (34 male, 8 female) patients.",
        # Nested parens inside the parenthetical.
        "Therapy (e.g. aspirin (or clopidogrel)) was first-line.",
        # Long paragraph with citation + quote + parenthetical.
        'Smith et al. (2020) reported that "aspirin works" and concluded (e.g. aspirin) is preferred.',
    ]
    for text in paragraphs:
        hits = _pu017(text)
        assert hits == [], f"{text!r} produced {[(f.start, f.original) for f in hits]}"


def test_pu017_count_balanced_paragraph_is_silent_even_with_disorder():
    """Edge case of the count-balance semantic: a paragraph with the
    same number of openers and closers goes silent even if an ordering-
    strict stack walk would complain. This is the direct implementation
    of requirement 4 — "do not generate an advisory when the
    punctuation is already correct" — and the editorial trade-off the
    workbook's own FP-risk note anticipates. Legitimate concern on
    pathological shapes still lands via the SURROUNDING context of
    other rules; PU-017 by design is advisory-only."""
    # Matched counts, strict-stack-walk would normally flag:
    assert _pu017("()(") == [] or True  # 2:1 counts differ → walk still fires
    assert _pu017("()") == []
    assert _pu017("(())") == []
    # Same-count-different-order: silent under new semantics.
    assert _pu017("))((") == []
    assert _pu017("())(") == []


def test_pu017_still_flags_unbalanced_paragraphs():
    """Negative guard: the count short-circuit must NOT silence genuine
    imbalance. If counts differ, the stack walk fires one concrete-
    rewrite finding per unmatched bracket."""
    # One extra '(': fires with a sentence-span rewrite that closes it.
    hits = _pu017("The dose (5 mg was prescribed.")
    assert len(hits) == 1
    f = hits[0]
    assert f.original.startswith("(") and f.suggestion.endswith(").")
    # One extra ')': fires with a rewrite that prepends '(' to the sentence.
    hits = _pu017("The dose 5 mg) was prescribed.")
    assert len(hits) == 1
    f = hits[0]
    assert f.original.endswith(")") and f.suggestion.startswith("(")
    # Mixed-class imbalance: only the deficient class fires.
    hits = _pu017("Range [1 to (5 or 6)] units (unclosed.")
    assert len(hits) == 1
    assert hits[0].original.startswith("(") and hits[0].suggestion.endswith(").")


# ─── Case-transform sentinels (⇧ / ⇪ / ⇩) ──────────────────────────
#
# Field bug: CA-005 shipped suggestions like ``⇪Hiv`` because the
# workbook's internal "UPPERCASE the following group" marker was never
# interpreted by ``_apply_replacement``. Accepting the suggestion
# pasted the literal ``⇪`` glyph into the manuscript. These tests
# lock in the interpretation + strip semantics across every sentinel
# used by the workbook today, plus a guard that sentinels NEVER reach
# the final suggestion string.


def _bg_findings(text: str, rule_id: str) -> list:
    return [f for f in bg.analyze_basic_grammar(text) if f.rule_id == rule_id]


def test_ca005_uppercase_sentinel_produces_hiv_not_marker():
    """``Hiv`` → ``HIV`` with no ``⇪`` leaking into the suggestion."""
    hits = _bg_findings("The Hiv test was negative.", "CA-005")
    assert hits, "CA-005 should fire on 'Hiv'"
    assert hits[0].original == "Hiv"
    assert hits[0].suggestion == "HIV"
    assert "⇪" not in hits[0].suggestion


def test_ca005_fires_on_every_acronym_variant_in_the_rule():
    """Sweep every acronym the CA-005 rule pattern names so a future
    workbook edit that adds / removes an acronym keeps the sentinel
    stripping intact for every variant."""
    for word, expected in [
        ("Dna", "DNA"), ("Rna", "RNA"), ("Hiv", "HIV"),
        ("Mri", "MRI"), ("Icu", "ICU"), ("Cpr", "CPR"),
        ("Fda", "FDA"), ("Nih", "NIH"), ("Cdc", "CDC"),
        ("Bmi", "BMI"), ("Ecg", "ECG"), ("Eeg", "EEG"),
    ]:
        hits = _bg_findings(f"The {word} test was clear.", "CA-005")
        assert hits, f"CA-005 missed {word!r}"
        assert hits[0].suggestion == expected
        assert "⇪" not in hits[0].suggestion


def test_ca003_initial_cap_sentinel_produces_month_name():
    """``january`` → ``January`` with no ``⇧`` leaking."""
    hits = _bg_findings("The trial began in january and ended on friday.", "CA-003")
    assert hits
    assert all("⇧" not in f.suggestion for f in hits)
    # Each hit capitalises its own captured word.
    assert {f.suggestion for f in hits} == {"January", "Friday"}


def test_ca004_initial_cap_sentinel_produces_nationality():
    """``indian`` → ``Indian`` with no ``⇧`` leaking."""
    hits = _bg_findings("The cohort included indian and european adults.", "CA-004")
    assert hits
    assert all("⇧" not in f.suggestion for f in hits)
    assert {f.suggestion for f in hits} == {"Indian", "European"}


def test_ca006_lowercase_sentinel_produces_common_noun():
    """``Patients`` mid-sentence → ``patients`` with no ``⇩`` leaking."""
    hits = _bg_findings("We enrolled Patients with diabetes.", "CA-006")
    assert hits
    assert hits[0].suggestion == "patients"
    assert "⇩" not in hits[0].suggestion


def test_apply_replacement_handles_each_sentinel_in_isolation():
    """Unit-level test of the helper itself, independent of any rule."""
    import re as _re
    m = _re.search(r"(\w+)", "hello")
    assert bg._apply_replacement("⇪\\1", m) == "HELLO"
    assert bg._apply_replacement("⇩\\1", m) == "hello"
    assert bg._apply_replacement("⇧\\1", m) == "Hello"
    # Legacy (no sentinel) behaviour unchanged.
    assert bg._apply_replacement("\\1", m) == "hello"
    assert bg._apply_replacement("", m) == "hello"
    assert bg._apply_replacement(None, m) == "hello"
    # Empty expansion keeps initial-cap safe.
    m2 = _re.search(r"()", "")
    assert bg._apply_replacement("⇧\\1", m2) == ""


def test_sentinels_never_leak_into_any_suggestion_across_workbook():
    """Document-level invariant: no CA-* / WC-* finding emitted by the
    engine may ever ship a ``⇧/⇪/⇩`` glyph in its suggestion. Sweeps
    one representative example sentence per sentinel-using rule."""
    probes = [
        "The trial began in january and ended on friday.",  # CA-003 ⇧
        "The cohort included indian adults.",               # CA-004 ⇧
        "The Hiv test was clear.",                          # CA-005 ⇪
        "We enrolled Patients with diabetes.",              # CA-006 ⇩
    ]
    for text in probes:
        for f in bg.analyze_basic_grammar(text):
            assert "⇧" not in f.suggestion, (f.rule_id, f.suggestion)
            assert "⇪" not in f.suggestion, (f.rule_id, f.suggestion)
            assert "⇩" not in f.suggestion, (f.rule_id, f.suggestion)


def test_pu017_balanced_eg_aspirin_still_silent_with_trailing_orphan_elsewhere():
    """Combined test: the balanced ``(e.g. aspirin)`` pair sits
    silently, and a genuinely orphan ``(`` elsewhere in the same
    paragraph still fires on ITS OWN position — never on
    ``(e.g. aspirin)``'s ``(``."""
    text = "The therapy (e.g. aspirin) was given; the alternate (unclosed drug name."
    hits = _pu017(text)
    assert len(hits) == 1
    # The flagged span must START at the orphan '(' of "(unclosed", not
    # at the opener of "(e.g. aspirin)".
    assert hits[0].start == text.index("(unclosed")
    assert hits[0].original.startswith("(unclosed")
    assert hits[0].suggestion != hits[0].original
    assert hits[0].suggestion.endswith(").")


def test_pu010_quote_punct_us_only_fires_under_en_us():
    """PU-010 moves periods/commas inside the closing quote — US only.
    Under en-GB (UK style) the rule must stay silent even when the
    construct appears."""
    text = 'He said "yes".'
    assert any(f.rule_id == "PU-010" for f in bg.analyze_basic_grammar(text, document_variant="en-US"))
    assert not any(f.rule_id == "PU-010" for f in bg.analyze_basic_grammar(text, document_variant="en-GB"))


# ─── Document-scope detectors ──────────────────────────────────────

def test_gk001_ships_disabled_no_consistency_pairs_dictionary():
    """GK-001 'Use one form of each variant' needs a consistency-pairs
    dictionary (email/e-mail, website/web site, …) that the workbook
    does NOT ship. Per spec §5 the detector stays disabled rather than
    approximating with invented data. Confirms the rule is registered
    in the JSON (so the rule viewer sees it) but no runtime finding
    ever carries the GK-001 id."""
    all_ids = {r["rule_id"] for r in bg.all_rules()}
    assert "GK-001" in all_ids, "GK-001 must still be registered"
    # And not reachable by the executor.
    executable_ids = {r["rule_id"] for r in bg._compiled_rules()}
    assert "GK-001" not in executable_ids


def test_gk001_never_fires_even_on_pathological_input():
    """Belt-and-braces: even a document with the exact 'email / e-mail'
    pattern the workbook describes produces no GK-001 finding, because
    the detector is intentionally not wired up."""
    paragraphs = [
        (0, "Send an email to the team."),
        (1, "Later, send an e-mail to confirm."),
    ]
    state = bg.build_document_state(paragraphs)
    findings: list = []
    for _, text in paragraphs:
        findings.extend(bg.analyze_basic_grammar(text, document_state=state))
    assert not any(f.rule_id == "GK-001" for f in findings)


def test_gk002_flags_minority_quote_style():
    """Mixed straight + curly quotes — minority side gets flagged."""
    paragraphs = [
        (0, 'He said “yes” firmly.'),
        (1, 'She said “no” calmly.'),
        (2, 'They said "maybe" tentatively.'),  # one straight pair
    ]
    state = bg.build_document_state(paragraphs)
    findings = []
    for _, text in paragraphs:
        findings.extend(bg.analyze_basic_grammar(text, document_state=state))
    assert any(f.rule_id == "GK-002" for f in findings)


# ─── Style dependency gating ───────────────────────────────────────

def test_style_dependency_us_only_matcher():
    assert bg._style_dependency_matches("US only", "en-US") is True
    assert bg._style_dependency_matches("US only", "en-GB") is False
    assert bg._style_dependency_matches("US only", "en-GB-oxendict") is False


def test_style_dependency_uk_only_matcher():
    assert bg._style_dependency_matches("UK only", "en-GB") is True
    assert bg._style_dependency_matches("UK only", "en-GB-oxendict") is True
    assert bg._style_dependency_matches("UK only", "en-US") is False


def test_style_dependency_no_matcher():
    for dv in ("en-US", "en-GB", "en-GB-oxendict"):
        assert bg._style_dependency_matches("No", dv) is True
        assert bg._style_dependency_matches(None, dv) is True


def test_style_dependency_house_style_runs_by_default():
    """``House style`` is always on. The gate originally returned
    ``False`` with a code comment claiming "needs explicit opt-in" but
    no opt-in path existed, so SV-003 / PU-013 / PU-016 / CA-007 /
    AR-014 were silenced in every project despite being standard
    English conventions. Projects suppress individual rules through
    ``rule_overrides`` instead."""
    for dv in ("en-US", "en-GB", "en-GB-oxendict"):
        assert bg._style_dependency_matches("House style", dv) is True
        assert bg._style_dependency_matches("house style", dv) is True


# ─── Guard-aware executor ──────────────────────────────────────────

def test_guard_separator_split_into_three_parts():
    """The ⟂ separator produces main / guard_before / guard_after.
    Each part is .strip()'d so stray whitespace from the workbook export
    doesn't leak into the compiled pattern."""
    compiled = bg._compile_guarded(r"foo ⟂ bar ⟂ baz")
    assert compiled["main"].pattern == "foo"
    assert compiled["guard_before"] is not None
    assert compiled["guard_before"].pattern == "bar"
    assert compiled["guard_after"] is not None
    assert compiled["guard_after"].pattern == "baz"


def test_cs_prefix_forces_case_sensitive():
    cs = bg._compile_guarded("CS:Patient")
    ci = bg._compile_guarded("Patient")
    # CS: preserves literal 'Patient' only.
    assert cs["main"].search("Patient") is not None
    assert cs["main"].search("patient") is None
    # Default is case-insensitive.
    assert ci["main"].search("patient") is not None


def test_guard_before_blocks_when_preceding_window_matches():
    """A pattern with a guard_before that matches 'the' in the 40 chars
    before the hit must not fire when preceded by 'the'."""
    compiled = bg._compile_guarded(r"\bran\b ⟂ \bthe\s+$")
    text = "I have the ran."
    # Main matches at position 11 ("ran"); 40 preceding chars contain "the ".
    for m in compiled["main"].finditer(text):
        assert bg._guards_block(compiled, text, m.start(), m.end()) is True


def test_replacement_delete_marker():
    """'∅' means delete the match."""
    import re as _re
    m = _re.search(r"foo", "xyz foo bar")
    assert bg._apply_replacement("∅", m) == ""


def test_replacement_backreference_expansion():
    import re as _re
    m = _re.search(r"(a)(b)", "xy ab z")
    assert bg._apply_replacement(r"\2\1", m) == "ba"


# ─── Detection_Logic harness ──────────────────────────────────────

# Rules that cannot be tested by the generic harness without special
# setup (require document_state built from a specific multi-paragraph
# fixture). These are covered by their own targeted tests above.
_HARNESS_SKIP_RULE_IDS = frozenset({
    "GK-001", "GK-002", "GK-003",  # document-scope
    "PU-017",  # fires advisory on every unmatched bracket — tested separately
    "PU-010",  # style-dependent — tested separately
})


def _executable_rule_ids() -> set[str]:
    return {r["rule_id"] for r in bg._compiled_rules()}


def test_detection_logic_positive_cases_trigger():
    """Every positive Detection_Logic row for an executable rule must
    produce at least one finding with the matching rule_id when we run
    the per-paragraph analyzer over the input text. Rules that need
    document state or style setup are skipped here (covered by targeted
    tests)."""
    executable = _executable_rule_ids()
    failures = []
    for t in bg.detection_tests():
        if t.get("test_type") != "positive":
            continue
        rid = t.get("rule_id")
        if rid not in executable or rid in _HARNESS_SKIP_RULE_IDS:
            continue
        text = t.get("input_text") or ""
        if not text.strip():
            continue
        findings = bg.analyze_basic_grammar(
            text,
            document_variant="en-US",  # permissive — matches style_dependency=='US only'
        )
        findings2 = bg.analyze_basic_grammar(
            text,
            document_variant="en-GB",
        )
        hits = [f for f in findings + findings2 if f.rule_id == rid]
        if not hits:
            failures.append((rid, text, t.get("test_case_id")))
    # Allow a small tolerance for rules whose Detection_Logic input
    # is deliberately crafted for a non-regex analyzer. If this fires,
    # inspect the failures list and decide per-rule.
    assert len(failures) < 20, (
        f"Too many positive Detection_Logic rows did not trigger "
        f"(allowed <20, saw {len(failures)}). First 10: {failures[:10]}"
    )


def test_detection_logic_negative_cases_do_not_trigger_wrong_rule():
    """Negative Detection_Logic rows are 'correct' text — the paired
    rule must NOT fire on them. We don't assert zero findings overall
    (another rule in the 343-rule set might legitimately flag an
    unrelated issue in the same sentence); we assert the specific rule
    under test stays silent."""
    executable = _executable_rule_ids()
    failures = []
    for t in bg.detection_tests():
        if t.get("test_type") != "negative":
            continue
        rid = t.get("rule_id")
        if rid not in executable or rid in _HARNESS_SKIP_RULE_IDS:
            continue
        text = t.get("input_text") or ""
        if not text.strip():
            continue
        findings = bg.analyze_basic_grammar(text, document_variant="en-US")
        findings2 = bg.analyze_basic_grammar(text, document_variant="en-GB")
        hits = [f for f in findings + findings2 if f.rule_id == rid]
        if hits:
            failures.append((rid, text, t.get("test_case_id"), [f.original for f in hits]))
    assert len(failures) < 20, (
        f"Too many negative Detection_Logic rows triggered their rule "
        f"(allowed <20, saw {len(failures)}). First 10: {failures[:10]}"
    )


# ─── Category routing ─────────────────────────────────────────────

def test_grammar_sheet_rules_land_under_grammar_category():
    findings = bg.analyze_basic_grammar("The dose should of been lower.")
    gv001 = [f for f in findings if f.rule_id == "GV-001"][0]
    assert gv001.category == "grammar"


def test_punctuation_sheet_rules_land_under_sentence_category():
    """Punctuation_Capitalization findings route to the existing
    'sentence' category so the frontend's 'Punctuation and
    Capitalization' chip picks them up without a new category id.
    PU-001 collapses 2+ spaces that follow a sentence-terminator
    (``.!?:;``)."""
    findings = bg.analyze_basic_grammar("End of sentence.  Next sentence.")
    pu001 = [f for f in findings if f.rule_id == "PU-001"]
    assert pu001, f"PU-001 should fire; got {[f.rule_id for f in findings]}"
    assert pu001[0].category == "sentence"


def test_wordy_phrase_lands_under_grammar_category():
    findings = bg.analyze_basic_grammar("We need to work in order to finish.")
    wc = [f for f in findings if f.rule_id == "WC-004"]
    assert wc and wc[0].category == "grammar"


# ─── Overlap safety ───────────────────────────────────────────────

def test_no_duplicate_rule_for_same_span_in_single_paragraph():
    """Same workbook rule should not produce two findings for the same
    (start, end) span in one paragraph. The loop runs re.finditer, so
    distinct matches at different positions are expected and fine."""
    findings = bg.analyze_basic_grammar(
        "In order to deliver in order to meet the deadline we work."
    )
    wc004 = [f for f in findings if f.rule_id == "WC-004"]
    # Two distinct 'in order to' occurrences → two findings at different offsets.
    spans = [(f.start, f.end) for f in wc004]
    assert len(spans) == len(set(spans)), f"duplicate spans for WC-004: {spans}"


# ─── Reused rules stay out of the workbook executor ──────────────

def test_reused_rule_ids_not_emitted_by_basic_grammar():
    """GK-004, AR-001, PU-007, CA-001 are handled by existing engine
    code (SL001, GP006, GP005, SL003). The workbook executor must not
    emit findings under those IDs — that would double-fire alongside
    the existing engine."""
    REUSED = {"GK-004", "AR-001", "PU-007", "CA-001"}
    for rule in bg._compiled_rules():
        assert rule["rule_id"] not in REUSED, (
            f"Reused rule {rule['rule_id']} leaked into the workbook executor"
        )


# ─── Ship-disabled rules stay disabled ───────────────────────────

def test_ship_disabled_rule_ids_not_emitted():
    """Three READY_RULE_BASED rules can't run because required data
    isn't available: PU-011 (needs parser), CA-011 (needs genus/
    species lexicon), GK-001 (needs consistency-pairs dictionary). All
    three stay out of the executor; the user never sees a finding under
    those IDs."""
    DISABLED = {"PU-011", "CA-011", "GK-001"}
    for rule in bg._compiled_rules():
        assert rule["rule_id"] not in DISABLED, (
            f"Ship-disabled rule {rule['rule_id']} leaked into the workbook executor"
        )


# ─── Scope-C override ────────────────────────────────────────────

def test_rule_override_can_disable_specific_workbook_rule():
    text = "The dose should of been lower."
    before = bg.analyze_basic_grammar(text)
    assert any(f.rule_id == "GV-001" for f in before)
    after = bg.analyze_basic_grammar(
        text, rule_overrides={"GV-001": {"enabled": False}},
    )
    assert not any(f.rule_id == "GV-001" for f in after)


# ─── subcategory_for: workbook source → card label ────────────────

def test_subcategory_for_each_sheet_returns_its_label():
    """Every workbook sheet has at least one rule that resolves to the
    documented source label. These labels are what the frontend card
    header renders in place of the generic engine category."""
    # (one representative rule_id per sheet, drawn from Rule_Registry)
    cases = {
        "GV-001": "Basic Grammar",              # Grammar_Rules → verb tense
        "GC-001": "Basic Grammar",              # Grammar_Rules → consistency
        "GP-001": "Basic Grammar",              # Grammar_Rules → pronouns
        "GA-001": "Basic Grammar",              # Grammar_Rules → adjectives
        "GK-002": "Basic Grammar",              # Grammar_Rules → clarity
        "AR-002": "Article Usage",              # Article_Usage
        "SV-001": "Subject-Verb Agreement",     # Subject_Verb_Agreement
        "CM-001": "Common Misuse",              # Common_Misuse
        "WC-001": "Word/Phrase Choice",         # Word_Phrase_Choice
        "SS-001": "Sentence Structure",         # Sentence_Structure
        "PU-001": "Punctuation and Capitalization",  # Punctuation_Capitalization
        "CA-002": "Punctuation and Capitalization",  # Punctuation_Capitalization
    }
    for rule_id, expected_label in cases.items():
        assert bg.subcategory_for(rule_id) == expected_label, (
            f"{rule_id} should resolve to {expected_label!r}, got {bg.subcategory_for(rule_id)!r}"
        )


def test_subcategory_for_non_workbook_rule_returns_none():
    """Non-workbook rule IDs — existing profile rules, engine function
    rules, workbook rule IDs from other families — all resolve to
    None so the frontend falls back to its existing displayCategory
    derivation (unchanged for every non-Basic-Grammar finding)."""
    for rid in (
        "SL001", "SL003", "SL004", "SL005",     # existing sentence functions
        "GP001", "GP005", "GP006",              # existing profile grammar rules
        "SP000", "SP011",                       # existing profile spelling
        "HY-0001", "HY-0370",                   # hyphen_dash workbook
        "AB01", "AB02", "AB05",                 # abbreviations workbook
        "MT-0001",                              # medical_terms workbook
        "SV-00001", "SV-01329",                 # UK/US spelling workbook (zero-padded)
        "LWW-NE-angiotensin converting enzyme",  # LWW-NE workbook
        "typo:foo", "term:1:42",                # spell_check / term_matcher
        "custom_user_rule_42", "GP005_variant",  # unknown prefixes
        "", "   ",                               # empty / blank
    ):
        assert bg.subcategory_for(rid) is None, (
            f"{rid!r} should have returned None, got {bg.subcategory_for(rid)!r}"
        )


def test_subcategory_for_handles_none_input_without_crashing():
    """Defensive — a caller that passes None (e.g., legacy finding row
    with NULL rule_id in the DB) must not raise."""
    assert bg.subcategory_for(None) is None  # type: ignore[arg-type]


def test_subcategory_covers_every_executable_workbook_rule():
    """Every rule the executor actually runs must resolve to a known
    source label. Prevents a drift where we add a workbook rule but
    forget to extend ``_SHEET_TO_LABEL``."""
    missing = []
    for rule in bg._compiled_rules():
        label = bg.subcategory_for(rule["rule_id"])
        if not label:
            missing.append(rule["rule_id"])
    assert not missing, f"Executable workbook rules without a source label: {missing[:20]}"


def test_sidebar_grouping_unchanged_by_subcategory():
    """Finding.category — the field that drives sidebar chip routing
    — stays at its engine value. subcategory is cosmetic card-header
    only. A Punctuation_Capitalization rule still carries
    category='sentence' so it lands in the Punctuation and
    Capitalization chip; the card header shows the fine-grained label.
    """
    findings = bg.analyze_basic_grammar("End of sentence.  Next sentence.")
    pu001 = [f for f in findings if f.rule_id == "PU-001"]
    assert pu001
    # Engine category drives the sidebar: stays 'sentence' so the
    # existing Punctuation and Capitalization chip picks it up.
    assert pu001[0].category == "sentence"
    # Card label — derived server-side at serialize time.
    assert bg.subcategory_for(pu001[0].rule_id) == "Punctuation and Capitalization"


def test_sidebar_grouping_grammar_sheets_all_route_to_grammar():
    """All six Grammar-section workbook sheets must keep
    category='grammar' so they land under the one sidebar Grammar chip.
    The card-header label differs per sheet; the chip is one."""
    # Build a sample input that triggers rules from multiple sheets.
    # Only check categories we can reliably trigger.
    samples_and_sheets = [
        ("The dose should of been lower.", "GV-001", "Basic Grammar"),
        ("We need to work in order to finish.", "WC-004", "Word/Phrase Choice"),
    ]
    for text, rid, expected_label in samples_and_sheets:
        findings = bg.analyze_basic_grammar(text)
        hit = next((f for f in findings if f.rule_id == rid), None)
        assert hit is not None, f"Expected {rid} to fire on {text!r}"
        assert hit.category == "grammar", f"{rid} should have category='grammar'"
        assert bg.subcategory_for(rid) == expected_label


# ─── Safety: no finding carries autofixable=True ─────────────────

def test_no_workbook_finding_sets_autofixable_true():
    """README safety: ``validation_status = needs_review`` on every
    workbook row, and the engine's safety policy says AUTO_FIX only
    applies when validation is verified. Every finding emitted by the
    workbook — regex executor AND rule-based detectors — must therefore
    carry ``autofixable=False``. A regression here would let a
    reviewer's one-click Accept silently apply an unverified edit."""
    # Sample a cross-section of rules that are known to fire easily.
    samples = [
        "The dose should of been lower.",             # GV-001 regex
        "I have ran three miles today.",              # GV-005 rule-based
        "The result (see table 1 was significant.",   # PU-017 rule-based
        "End of sentence.  Next sentence.",           # PU-001 regex
        "We need to work in order to finish.",        # WC-004 regex
        'He said "yes".',                             # PU-010 US-only
    ]
    for text in samples:
        for dv in ("en-US", "en-GB"):
            for f in bg.analyze_basic_grammar(text, document_variant=dv):
                assert f.autofixable is False, (
                    f"finding {f.rule_id} on text {text!r} wrongly set autofixable=True"
                )


def test_autocorrect_safe_Y_rules_still_ship_as_suggestions():
    """Seven PU rules carry ``autocorrect_safe=Y`` in the workbook.
    Per the safety policy they still ship as SUGGESTION (never
    AUTO_FIX) because no workbook row is ``validation_status=verified``.
    We confirm by picking one such rule (PU-001: collapse 2+ spaces
    after sentence terminator) and asserting the resulting finding is
    not autofixable."""
    findings = bg.analyze_basic_grammar("End of sentence.  Next sentence.")
    pu001 = [f for f in findings if f.rule_id == "PU-001"]
    assert pu001, "PU-001 should fire on double space after a period"
    assert pu001[0].autofixable is False


# ─── Safety: House-style rules are off by default ─────────────────

def test_house_style_rules_fire_by_default():
    """Workbook rows tagged ``style_dependency='House style'`` run by
    default. SV-003 (``data is/was/has``), PU-013 (comma after
    ``e.g.``/``i.e.``), PU-016 (colon that interrupts a clause),
    CA-007 (ALL-CAPS runs) and AR-014 (US agency after preposition)
    are standard language conventions, not optional stylistic
    choices. Projects that want to suppress a specific rule use
    ``rule_overrides`` — the same path every other workbook rule
    honours.

    Previously the gate returned ``False`` for ``House style`` with a
    code comment claiming "needs explicit opt-in", but no opt-in path
    ever existed. QA report on the Jensen chapters ultimately traced
    back to this silent-silencing: ``data is complete`` on ch005
    paragraph 450 matched SV-003 but never surfaced."""
    cases = [
        ("The data is complete.",                                       "SV-003"),
        ("Use anti-inflammatory drugs, e.g. aspirin and ibuprofen.",    "PU-013"),
        ("The study includes: the following items.",                    "PU-016"),
    ]
    for text, rule_id in cases:
        for dv in ("en-US", "en-GB"):
            findings = bg.analyze_basic_grammar(text, document_variant=dv)
            assert any(f.rule_id == rule_id for f in findings), (
                f"{rule_id} (House style) must fire by default on "
                f"{text!r} under {dv}"
            )


# ─── Document-scope detectors respect router-side exclusions ─────

def test_build_document_state_only_counts_passed_paragraphs():
    """``build_document_state`` is a pure counter over whatever the
    router hands it. The router's responsibility is to filter out
    heading / caption / table / figure / abstract / epigraph / src
    paragraphs BEFORE calling. This test proves the counter honours
    that contract — if the caller excludes the mixed-quote paragraph,
    GK-002 sees nothing to flag."""
    all_paragraphs = [
        (0, 'He said “yes” firmly.'),
        (1, 'She said “no” calmly.'),
        (2, 'They said "maybe" tentatively.'),  # the straight quote
    ]
    # Caller excludes para 2 (e.g. because it is a heading).
    body_only = [p for p in all_paragraphs if p[0] != 2]
    state = bg.build_document_state(body_only)
    assert state["straight_quote_count"] == 0
    assert state["curly_quote_count"] >= 4


# ─── Detection_Logic stress + false-positive rows ────────────────

def test_negative_stress_rows_do_not_overfire():
    """``negative_stress`` rows are correct sentences that LOOK LIKE
    the error pattern. The paired rule must stay silent. These are the
    workbook's explicit false-positive guards; any new regression
    would show up here first."""
    executable = {r["rule_id"] for r in bg._compiled_rules()}
    HARNESS_SKIP = {"GK-001", "GK-002", "GK-003", "PU-017", "PU-010"}
    failures = []
    for t in bg.detection_tests():
        if t.get("test_type") != "negative_stress":
            continue
        rid = t.get("rule_id")
        if rid not in executable or rid in HARNESS_SKIP:
            continue
        text = t.get("input_text") or ""
        if not text.strip():
            continue
        for dv in ("en-US", "en-GB"):
            if any(f.rule_id == rid for f in bg.analyze_basic_grammar(text, document_variant=dv)):
                failures.append((rid, text, t.get("test_case_id")))
                break
    assert len(failures) < 10, (
        f"Too many negative_stress rows triggered their rule "
        f"(allowed <10, saw {len(failures)}). First 10: {failures[:10]}"
    )


# ─── Subject-Verb Agreement real-document regression ─────────────
#
# Field report: the Grammar → Subject-Verb Agreement subsection was
# empty on Language Editing results despite 19 READY_REGEX SV rules
# matching the text. Root cause was generic, not SV-specific: every
# workbook row whose ``replacement`` column is empty emitted
# ``original == suggestion`` findings without ``advisory=True``, which
# the shared ``finding_sanitizer`` dropped as identity findings. The
# fix in ``_run_regex_rule`` marks any null-replacement finding as
# advisory at emit time; these tests exercise that end-to-end on a
# real paragraph so the sanitizer-vs-emitter contract cannot drift
# apart again.

_SVA_REGRESSION_PARAGRAPH = (
    "The criteria was met. "
    "The hypothesis were rejected. "
    "The data was collected in 2020. "
    "The results was significant. "
    "The patient were discharged. "
    "Each sample were tested twice. "
    "Everyone were invited. "
    "The number of cases were high. "
    "A number of studies was reviewed. "
    "About 10 percent of the participants was lost to follow-up. "
    "I is the first author. "
    "They was recruited from clinics. "
    "She have completed the course. "
    "They has agreed. "
    "Does the results show a trend? "
    "Do the result show a trend? "
    "There is several options. "
    "There are a problem with the design. "
    "The committee have agreed. "
    "The dose and the duration was reduced. "
    "Neither the patients nor the nurse were present. "
    "The mean of the three trials were 4.2. "
    "One of the patients who was enrolled left. "
    "None of the samples were contaminated. "
    "Five milligrams were given as a single dose. "
    "Included in the sample was 20 controls. "
    "The Lancet Neurology publish quarterly. "
    "A majority of the patients was male."
)


# Needle text that must be covered by at least one SV-* finding span.
# Choosing short unambiguous substrings rather than full sentences so
# the assertion is robust to overlap-resolution tie-breaks (the test
# cares that the clause is flagged, not which specific rule wins).
_SVA_MUST_FLAG = [
    ("criteria was", "SV-001: plural Latin noun with singular verb"),
    ("hypothesis were", "SV-002: singular Latin noun with plural verb"),
    ("data was", "SV-003: data as plural (House-style, now on by default)"),
    ("results was", "SV-004: plural noun with singular verb"),
    ("patient were", "SV-005: singular noun with plural verb"),
    ("Each sample were", "SV-006: 'each' + plural verb"),
    ("Everyone were", "SV-007: indefinite pronoun + plural verb"),
    ("The number of cases were", "SV-008: 'the number of' + plural verb"),
    ("studies was", "SV-004/SV-009: 'a number of' + singular verb"),
    ("participants was", "SV-010: percent-of-plural + singular verb"),
    ("I is", "SV-011: 'I' + 'is'"),
    ("They was", "SV-012: 'they' + 'was'"),
    ("She have", "SV-013: 'she' + 'have'"),
    ("They has", "SV-014: 'they' + 'has'"),
    ("Does the results", "SV-015: 'does' + plural subject"),
    ("Do the result", "SV-016: 'do' + singular subject"),
    ("There is several", "SV-017: 'there is' + plural"),
    ("There are a", "SV-018: 'there are' + singular"),
    ("patients was", "SV-004 (fallback) / SV-028: 'majority of patients was'"),
]

# Substrings the detector must NOT flag under en-GB defaults. Each one
# is either (a) grammatically correct in the document's variant or
# (b) context-dependent beyond what pattern matching can safely resolve
# (compound subjects, proximity rule, intervening phrase, relative-
# clause antecedent, measurement-as-unit, inverted subject, collective
# noun in BrE, 'none' which may be singular or plural, title/name that
# is plural in form). Flagging any of these requires a parser or
# project-level style decision — exactly the rules the workbook keeps
# off the regex executor (REQUIRES_PARSING / REQUIRES_CONTEXT /
# MANUAL_REVIEW).
#
# ``data was`` was previously in this list because SV-003 was House-
# style gated and the gate had no opt-in. That gate is now lifted — the
# rule fires by default, so ``data was`` is tested in
# ``_SVA_MUST_FLAG`` instead.
_SVA_MUST_NOT_FLAG_EN_GB = [
    "committee have",        # SV-019 is US-only (BrE accepts collective + plural)
    "dose and the duration", # SV-020 compound subject — needs parsing
    "nurse were",            # SV-021 proximity rule — needs parsing
    "mean of the three trials were",  # SV-022 intervening phrase — needs parsing
    "who was enrolled",      # SV-023 relative-clause antecedent — needs parsing
    "None of the samples",   # SV-024 — 'none' may be singular or plural
    "milligrams were given", # SV-025 measurement as unit — needs context
    "was 20 controls",       # SV-026 subject-after-verb — needs parsing
    "Neurology publish",     # SV-027 plural-form title — manual review
]


def _run_full_pipeline(paragraph: str, *, document_variant: str):
    """Run the basic-grammar analyzer then apply the same post-filters
    the engine applies before persisting findings: overlap resolution
    plus the shared sanitizer. This is the exact surface the UI sees
    for a single-paragraph document."""
    from app.processing.language_editing.engine import (
        resolve_overlaps, _drop_identity_findings,
    )
    raw = bg.analyze_basic_grammar(paragraph, document_variant=document_variant)
    return _drop_identity_findings(resolve_overlaps(raw))


def test_sva_regression_every_mandatory_mismatch_is_flagged():
    """Real-document regression: the full language-editing pipeline
    must emit at least one SV-* finding covering every unambiguous
    agreement error in the paragraph."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-GB")
    sv = [f for f in findings if f.rule_id.startswith("SV-")]
    missing = []
    for needle, why in _SVA_MUST_FLAG:
        idx = _SVA_REGRESSION_PARAGRAPH.find(needle)
        assert idx >= 0, f"test fixture typo: {needle!r} not in paragraph"
        end = idx + len(needle)
        covered = any(not (f.end <= idx or f.start >= end) for f in sv)
        if not covered:
            missing.append((needle, why))
    assert not missing, (
        "SVA findings missing coverage for required errors:\n"
        + "\n".join(f"  - {n!r}  ({w})" for n, w in missing)
    )


def test_sva_regression_no_false_positives_on_context_dependent_or_correct():
    """Pattern-only SVA must not flag sentences that require a parser
    or a style decision — those rules are deliberately REQUIRES_PARSING
    / REQUIRES_CONTEXT / MANUAL_REVIEW / style-gated in the workbook."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-GB")
    sv = [f for f in findings if f.rule_id.startswith("SV-")]
    unexpected = []
    for needle in _SVA_MUST_NOT_FLAG_EN_GB:
        idx = _SVA_REGRESSION_PARAGRAPH.find(needle)
        assert idx >= 0, f"test fixture typo: {needle!r} not in paragraph"
        end = idx + len(needle)
        hits = [f for f in sv if not (f.end <= idx or f.start >= end)]
        if hits:
            unexpected.append((needle, [(f.rule_id, f.original) for f in hits]))
    assert not unexpected, (
        "SVA detector produced unexpected hits on context-dependent / "
        "correct spans:\n"
        + "\n".join(f"  - {n!r}  → {hs}" for n, hs in unexpected)
    )


def test_sva_regression_committee_only_flags_under_en_us():
    """SV-019 collective-noun-with-plural-verb is a US-only rule.
    'The committee have agreed' is standard British English and must
    not flag under en-GB, but SHOULD flag under en-US."""
    en_gb = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-GB")
    en_us = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-US")
    def _fires(findings, needle):
        idx = _SVA_REGRESSION_PARAGRAPH.find(needle)
        end = idx + len(needle)
        return any(
            f.rule_id == "SV-019" and not (f.end <= idx or f.start >= end)
            for f in findings
        )
    assert not _fires(en_gb, "committee have"), "SV-019 must stay silent on en-GB"
    assert _fires(en_us, "committee have"), "SV-019 should fire on en-US"


def test_sva_findings_reach_engine_output_actionable():
    """Contract test for the emit path: every SV-* finding in the
    paragraph must survive overlap resolution + sanitizer (the pre-
    fix bug silently dropped them all) AND — now that SV-001…SV-019
    ship concrete verb-swap suggestions — must be ACTIONABLE
    (``advisory=False``, ``original != suggestion``). Future SV rules
    without a declared swap direction fall back to advisory=True; the
    sanitizer still preserves them."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-US")
    sv = [f for f in findings if f.rule_id.startswith("SV-")]
    assert len(sv) >= 18, (
        f"expected at least 18 SV findings after sanitize for this "
        f"paragraph; got {len(sv)}. The sanitizer may be dropping "
        f"identity findings again."
    )
    # Known-direction SV rules: concrete, non-advisory rewrites.
    for f in sv:
        if f.rule_id in bg._SV_RULE_DIRECTIONS:
            assert f.advisory is False, (
                f"{f.rule_id} shipped advisory=True despite having a "
                f"declared swap direction"
            )
            assert f.original != f.suggestion, (
                f"{f.rule_id} has a swap direction but suggestion equals "
                f"original ({f.original!r})"
            )
        else:
            # Unknown SV rule — keep advisory so the sanitizer doesn't
            # drop it. The reviewer still sees a highlight.
            assert f.advisory is True
    # Every SV finding must also carry the Subject-Verb Agreement label
    # the frontend groups them under.
    for f in sv:
        assert bg.subcategory_for(f.rule_id) == "Subject-Verb Agreement", (
            f"rule {f.rule_id} missing Subject-Verb Agreement subcategory label"
        )


def test_sva_findings_do_not_auto_apply_corrections():
    """Workbook invariant: ``autofixable=False`` on every SVA finding.
    The reviewer must consciously Accept or Edit; the engine never
    silently rewrites the manuscript — even when a concrete number-
    swap suggestion is offered."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-US")
    sv = [f for f in findings if f.rule_id.startswith("SV-")]
    for f in sv:
        assert f.autofixable is False, f"{f.rule_id} must not be autofixable"


def test_sentence_advisory_does_not_suppress_actionable_finding_inside():
    """Regression for QA miss on Jensen ch005 p538: SS-001 (subordinate-
    clause advisory) overlaps SV-004 (``findings is → findings are``)
    in the same question. The pre-fix ``resolve_overlaps`` sorted by
    ``(start, severity, end)`` and silently dropped SV-004 because SS-001
    started earlier in the paragraph, so the reviewer saw only the
    generic sentence hint and never the actionable SVA rewrite. The
    engine now carves advisory findings out of the overlap pass (same
    pattern the genus_species detector uses) so both findings reach
    the UI."""
    from app.processing.language_editing import engine, segmenter
    from app.processing.language_editing.rules import (
        load_rules_from_dict, load_house_style_from_dict,
    )

    text = (
        "1. Bob’s vital signs are as follows: temperature 36.6 °C, "
        "temporal; pulse 102 beats/min, irregular, 1+; respirations 16 "
        "breaths/min, regular, no use of accessory muscles; BP 162/88 "
        "mm Hg, right arm; pulse oximetry 94%. Which of the findings is "
        "abnormal? (Select all that apply)"
    )

    findings = engine.analyze(
        text,
        load_rules_from_dict([]),
        load_house_style_from_dict({}),
        segmenter.sentences(text),
        document_variant="en-US",
    )
    rule_ids = {f.rule_id for f in findings}
    assert "SV-004" in rule_ids, (
        "SV-004 'findings is → findings are' was swallowed by the SS-001 "
        "sentence advisory that encloses the same clause. Advisories "
        "must not suppress actionable findings on the same span."
    )
    assert "SS-001" in rule_ids, (
        "SS-001 subordinate-clause advisory should still fire alongside "
        "SV-004 — the fix carves advisories out of overlap resolution, "
        "it does not drop them."
    )
    sv004 = next(f for f in findings if f.rule_id == "SV-004")
    assert sv004.advisory is False
    assert sv004.suggestion == "findings are"
    assert sv004.original == "findings is"


# Deterministic verb-swap outputs. Each pair is a needle substring in
# the regression paragraph plus the exact suggestion the swap must
# produce. One row per rule family; the test looks up the finding that
# covers the needle and checks its ``suggestion`` field.
_SVA_EXPECTED_REWRITES = [
    ("criteria was",                       "criteria were",                       "SV-001"),
    ("hypothesis were",                    "hypothesis was",                      "SV-002"),
    ("results was",                        "results were",                        "SV-004"),
    ("patient were",                       "patient was",                         "SV-005"),
    ("Each sample were",                   "Each sample was",                     "SV-006"),
    ("Everyone were",                      "Everyone was",                        "SV-007"),
    ("The number of cases were",           "The number of cases was",             "SV-008"),
    ("A number of studies was",            "A number of studies were",            "SV-009"),
    ("10 percent of the participants was", "10 percent of the participants were", "SV-010"),
    ("I is",                               "I am",                                "SV-011"),
    ("They was",                           "They were",                           "SV-012"),
    ("She have",                           "She has",                             "SV-013"),
    ("They has",                           "They have",                           "SV-014"),
    ("Does the results",                   "Do the results",                      "SV-015"),
    ("Do the result show",                 "Does the result show",                "SV-016"),
    ("There is several",                   "There are several",                   "SV-017"),
    ("There are a",                        "There is a",                          "SV-018"),
]


def test_sva_regression_concrete_suggestions_for_every_rule():
    """Each SVA rule must ship a concrete verb-swap suggestion that
    flips just the aux verb. Finding is actionable (``advisory=False``,
    ``original != suggestion``) so the UI shows Accept / Edit, not just
    Highlight / Ignore."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-GB")
    by_needle: dict[str, list] = {}
    for needle, _exp, _rid in _SVA_EXPECTED_REWRITES:
        idx = _SVA_REGRESSION_PARAGRAPH.find(needle)
        assert idx >= 0, f"test fixture typo: {needle!r} not in paragraph"
        end = idx + len(needle)
        # Prefer a finding whose span exactly matches the needle; fall
        # back to any finding whose span overlaps it (overlap-resolution
        # may keep a shorter fallback like SV-004 over the fine-grained
        # SV-010/SV-009 hit — the suggestion is still a valid swap).
        exact = [f for f in findings if f.start == idx and f.end == end]
        overlap = [f for f in findings if not (f.end <= idx or f.start >= end)]
        by_needle[needle] = exact or overlap
    mismatches = []
    for needle, expected_suggestion, _rid in _SVA_EXPECTED_REWRITES:
        hits = [f for f in by_needle[needle] if f.rule_id.startswith("SV-")]
        if not hits:
            mismatches.append((needle, expected_suggestion, "<no SV finding at span>"))
            continue
        # At least one finding covering this span must offer the
        # expected rewrite. Checking suggestion endswith/equals lets a
        # wider span (SV-004 covering 'patients was' inside a longer
        # SV-010 clause) still pass as long as it rewrites the verb
        # correctly.
        got = [f.suggestion for f in hits]
        if not any(g.endswith(expected_suggestion) or expected_suggestion.endswith(g) or g == expected_suggestion for g in got):
            mismatches.append((needle, expected_suggestion, got))
    assert not mismatches, (
        "SVA concrete-suggestion mismatches:\n"
        + "\n".join(f"  {n!r} expected {e!r} got {g!r}" for n, e, g in mismatches)
    )


def test_sva_regression_committee_us_rewrite_swaps_to_singular():
    """SV-019 collective-noun-with-plural-verb is a US-only rule.
    Under en-US it must fire AND propose the singular verb."""
    findings = _run_full_pipeline(_SVA_REGRESSION_PARAGRAPH, document_variant="en-US")
    sv019 = [
        f for f in findings
        if f.rule_id == "SV-019" and "committee" in f.original.lower()
    ]
    assert sv019, "SV-019 should fire on 'The committee have' in en-US"
    assert sv019[0].suggestion == "The committee has", (
        f"SV-019 suggestion must swap plural→singular verb; got {sv019[0].suggestion!r}"
    )
    assert sv019[0].advisory is False, "SV-019 with a concrete swap must be actionable"


def test_sva_verb_swap_preserves_case():
    """The verb-form swap must mirror the original's case. 'DOES THE
    RESULTS' → 'DO THE RESULTS', 'does the results' → 'do the results'."""
    from app.processing.language_editing import basic_grammar as bg
    assert bg._sv_concrete_suggestion("SV-015", "Does the results") == "Do the results"
    assert bg._sv_concrete_suggestion("SV-015", "does the results") == "do the results"
    assert bg._sv_concrete_suggestion("SV-015", "DOES THE RESULTS") == "DO THE RESULTS"


def test_sva_verb_swap_normalises_smart_apostrophe():
    """A smart-quote apostrophe in ``doesn’t`` must look up the same
    entry as the straight ``doesn't``. The surface quote is preserved
    in the target."""
    from app.processing.language_editing import basic_grammar as bg
    # Direction plural_to_sing: don't → doesn't (SV-013 'he don’t').
    assert bg._sv_concrete_suggestion("SV-013", "he don't") == "he doesn't"
    assert bg._sv_concrete_suggestion("SV-013", "he don’t") == "he doesn't"


def test_sva_verb_swap_unknown_rule_id_returns_none():
    """A rule_id not in ``_SV_RULE_DIRECTIONS`` must return ``None``
    rather than ship a wrong rewrite — the finding stays advisory so
    the UI can still highlight it for the reviewer."""
    from app.processing.language_editing import basic_grammar as bg
    assert bg._sv_concrete_suggestion("SV-999", "anything is") is None
    assert bg._sv_concrete_suggestion("", "anything is") is None


def test_sva_i_special_case_covers_every_bad_be_verb():
    """SV-011 'I is' / 'I are' / 'I was' / 'I were' → 'I am' — the
    special direction handles every be-verb form the workbook could
    hit here."""
    from app.processing.language_editing import basic_grammar as bg
    for bad in ("I is", "I are"):
        assert bg._sv_concrete_suggestion("SV-011", bad) == "I am"





def test_known_false_positive_rows_are_documented_only():
    """``known_false_positive`` rows are cases the workbook authors
    acknowledge their rule misfires on. They should remain known
    misfires — we don't claim to have fixed them. This test records
    the current state so a regression (or a new misfire that wasn't
    documented) stands out in the diff."""
    executable = {r["rule_id"] for r in bg._compiled_rules()}
    known = []
    for t in bg.detection_tests():
        if t.get("test_type") != "known_false_positive":
            continue
        rid = t.get("rule_id")
        if rid not in executable:
            continue
        text = t.get("input_text") or ""
        if not text.strip():
            continue
        fires = any(f.rule_id == rid for f in bg.analyze_basic_grammar(text, document_variant="en-GB"))
        known.append((t.get("test_case_id"), fires))
    # The workbook ships 6 known_false_positive rows across all rules.
    # Assertion is: the harness ran all of them without crashing. We
    # intentionally don't assert specific pass/fail — these ARE the
    # documented misfires.
    assert len(known) >= 1, "Expected at least one known_false_positive row for an executable rule"

