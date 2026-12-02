"""Regression tests for the article (a/an) rule — ``run_article_rules``.

Backs the QA findings in ``Ninja Inkflow_LE module_1.xlsx`` rows #5, #8, #9,
#10 which reported the tool flagging "a lack", "a condom", "a preference",
and "a little" as needing to become "an". Investigation showed the current
rule in ``bias_and_articles.py`` uses a tight whitelist (``A_WRONG`` /
``AN_WRONG``) and already does NOT fire on any of the four phrases.

These tests exist to lock the correct behaviour so a future contributor can't
regress it by, say, replacing the whitelist with a naive first-letter check.
"""
from __future__ import annotations

import pytest

from manuscript_core.extractor import Segment
from manuscript_core.rules.bias_and_articles import run_article_rules


def _findings(text: str) -> list:
    seg = Segment(
        chapter_index=1,
        chapter_name="ch",
        source="body",
        para_index=0,
        page=1,
        text=text,
        mask=[False] * len(text),
    )
    return list(run_article_rules(seg))


# ---------------------------------------------------------------------------
# QA report (rows 5, 8, 9, 10) — must NOT flag these consonant-sound words.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "This is a lack of resources that must be addressed.",
        "She requires a condom for the procedure.",
        "They have a preference for the second option.",
        "He slept a little before the meeting.",
        # QA #10 — additional natural idiomatic uses of 'a little'.
        "There was a little rain today.",
        "He had a little trouble with the task.",
        "A little kindness goes a long way.",
        "A little later she returned.",
        "Give it a little time.",
    ],
)
def test_qa_consonant_sound_words_are_not_flagged(text: str):
    """QA rows #5/#8/#9/#10: `a lack`, `a condom`, `a preference`, `a little`
    all start with a consonant sound → 'a' is correct → rule must not fire."""
    assert _findings(text) == []


# ---------------------------------------------------------------------------
# Known-bad cases the rule SHOULD still catch.
# ---------------------------------------------------------------------------


def test_an_before_consonant_sound_is_flagged():
    findings = _findings("She is an university student.")
    assert len(findings) == 1
    assert findings[0].surface.lower() == "an university"
    assert findings[0].replacement == "a university"


def test_a_before_silent_h_is_flagged():
    findings = _findings("It was a hour long session.")
    assert len(findings) == 1
    assert findings[0].surface.lower() == "a hour"
    assert findings[0].replacement == "an hour"


def test_a_before_acronym_read_as_letters_is_flagged():
    # "MRI" is read as "em-ar-eye" → vowel sound → needs 'an'.
    findings = _findings("The doctor ordered a mri this morning.")
    assert len(findings) == 1
    assert findings[0].replacement.lower() == "an mri"


# ---------------------------------------------------------------------------
# Known-good cases that must NOT fire.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "She is a university student.",         # yoo-u = consonant sound
        "It was an hour long session.",         # silent h = vowel sound
        "He received an honor from the panel.", # silent h = vowel sound
        "She saw a one-time offer.",            # 'wun' = consonant sound
        "He is a user of the app.",             # yoo = consonant sound
        "She drives a European car.",           # yoo = consonant sound
        "The patient had an MRI scan.",         # em-ar-eye = vowel sound
        "Only an MBA could tell you.",          # em-be-ay = vowel sound
        "She has a historic opportunity.",      # 'h' pronounced (US usage)
    ],
)
def test_sanity_controls_not_flagged(text: str):
    assert _findings(text) == []


# ---------------------------------------------------------------------------
# Whitelist integrity — if someone drops or renames a word in the data,
# the sanity controls above will break noisily. These extra assertions make
# the failure message more direct.
# ---------------------------------------------------------------------------


def test_a_wrong_still_contains_classic_vowel_sound_entries():
    from manuscript_core.rules.bias_and_articles import A_WRONG

    for word in ("hour", "honor", "honest", "mri", "mra", "mrsa", "nicu", "icu"):
        assert word in A_WRONG, f"{word!r} should remain in A_WRONG"


def test_an_wrong_still_contains_classic_consonant_sound_entries():
    from manuscript_core.rules.bias_and_articles import AN_WRONG

    for word in ("university", "user", "unit", "european", "unique", "historic"):
        assert word in AN_WRONG, f"{word!r} should remain in AN_WRONG"


# ---------------------------------------------------------------------------
# Broader generic coverage (added when QA #5 was re-raised). Every word
# below starts with a consonant sound despite its first LETTER — many
# tools get these wrong by checking only the letter. The purpose of this
# matrix is to prove the rule's whitelist discipline, not a letter-only
# heuristic.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # QA report originals (consonant-sound 'l' words):
        "There was a lack of resources.",
        "He slept a little before the meeting.",
        # More l-/m-/n-/c-/d-/f-/g-/h-/j-/k-/p-/q-/r-/s-/t-/v-/w-/z- consonants:
        "She wore a condom for protection.",
        "He has a preference for tea.",
        "He gave a lecture on the topic.",
        "She noticed a link between the events.",
        "He bought a loaf of bread.",
        "There is a limit to my patience.",
        "She received a letter in the mail.",
        "He reported a mild headache.",
        "She noticed a modest improvement.",
        "He had a notion of what to do.",
        "She provided a rationale for the change.",
        "He described a situation in the clinic.",
        "He offered a tentative plan.",
        "She took a vacation last July.",
        "The author gave a warning in the preface.",
        "She drew a zig-zag on the whiteboard.",
        # Silent-letter cases that still take 'a' (non-vowel-sound start):
        "The patient had a knee injury.",           # silent k
        "He suffered a wound to the shoulder.",     # consonant 'w' sound
        "She had a one-time exemption.",            # 'one' = 'wun' sound
        "He had a European passport.",              # 'European' = 'yoo' sound
        "He is a user of the system.",              # 'user' = 'yoo' sound
    ],
)
def test_qa_many_consonant_sound_words_never_flagged(text: str):
    """Across 23 consonant-sound-after-'a' phrases, the rule must stay
    silent. Guards against a future contributor replacing the whitelist
    with a letter-only heuristic."""
    assert _findings(text) == []


# ---------------------------------------------------------------------------
# Full-chain sanity: no other rule family produces an article swap suggestion
# on these consonant-sound 'a' phrases. (The article rule itself only runs
# via manuscript_core/analyzer.py, but if any new rule in a different module
# ever proposes 'a lack' → 'an lack', this test fails.)
# ---------------------------------------------------------------------------


def test_full_engine_chain_never_proposes_article_swap_on_consonant_sound_words():
    from app.processing.language_editing import basic_grammar, uk_us_spelling
    from app.processing.language_editing.engine import run_manuscript_core_rules

    phrases = [
        "There was a lack of resources.",
        "He has a preference for tea.",
        "She slept a little before the meeting.",
        "She wore a condom for protection.",
        "He bought a loaf of bread.",
        "She received a letter in the mail.",
        "He had a one-time exemption.",
        "He is a user of the system.",
    ]
    offenders: list[tuple[str, str, str, str]] = []
    for text in phrases:
        hits: list = []
        hits += run_manuscript_core_rules(text)
        try:
            hits += uk_us_spelling.analyze_uk_us_spelling(
                text, document_variant="en-US", rule_overrides=None,
            )
        except Exception:
            pass
        try:
            state = basic_grammar.build_document_state([(0, text)])
            hits += basic_grammar.analyze_basic_grammar(
                text, document_state=state, document_variant="en-US",
                rule_overrides=None,
            )
        except Exception:
            pass
        for f in hits:
            orig = (f.original or "").lower().strip()
            sug = (f.suggestion or "").lower().strip()
            # Any ``a X`` → ``an X`` swap is a failure here.
            if orig.startswith("a ") and sug.startswith("an "):
                offenders.append((text, f.rule_id or "", orig, sug))
    assert not offenders, (
        "A rule family proposed a bogus 'a X' → 'an X' swap on a "
        "consonant-sound word:\n  " + "\n  ".join(
            f"{rid}: {o!r} → {s!r} in {t!r}" for t, rid, o, s in offenders
        )
    )
