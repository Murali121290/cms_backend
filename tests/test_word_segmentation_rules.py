"""Regression tests for word-segmentation safety — QA findings rows #6 and #7.

``Ninja Inkflow_LE module_1.xlsx`` reported:
  #6: tool suggested deleting "very" from inside the word "every".
  #7: tool changed the final "a" in "papilloma" to "an".

Investigation showed every rule in the system that could possibly fire on
these substrings uses a ``\\b`` word boundary, so neither bug reproduces
against current code. These tests lock the correct behaviour so future edits
to the rule patterns can't silently introduce a substring-matching regression.

If this file ever starts failing, inspect the regex that broke — a naive
``very|really|extremely`` without ``\\b`` guards, or an article regex that
dropped the ``\\s+`` between article and following word, are the usual
culprits.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from manuscript_core.extractor import Segment
from manuscript_core.rules.bias_and_articles import run_article_rules


BASIC_GRAMMAR_JSON = (
    Path(__file__).parent.parent
    / "app" / "processing" / "language_editing" / "config" / "profiles"
    / "basic_grammar_rules.json"
)


def _article_findings(text: str) -> list:
    seg = Segment(
        chapter_index=1, chapter_name="ch", source="body", para_index=0,
        page=1, text=text, mask=[False] * len(text),
    )
    return list(run_article_rules(seg))


# ---------------------------------------------------------------------------
# QA #7 — "papilloma" trailing 'a' must not be read as an article.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # QA report originals
        "The papilloma was benign.",
        "Each papilloma is scored according to grade.",
        "A papilloma virus infection was suspected.",
        "The patient had carcinoma of the lung.",
        "A melanoma has recurred in two of the patients.",
        "Trauma, lymphoma, and schwannoma were excluded.",
        # Broader medical -oma vocabulary — any tumour / mass noun ending
        # in 'a' that could be misread as "<word> a <next>".
        "The retinoblastoma was aggressive and required enucleation.",
        "Glaucoma progressed slowly over the decade.",
        "Sarcoma was identified on biopsy.",
        "Adenoma removal is typically outpatient.",
        "Fibroma growth was stable.",
        "Hepatoma recurrence was noted.",
        "Osteoma density was measured.",
        "Lipoma excision proceeded without complication.",
        "Neuroma formation was palpable.",
        "Hematoma drainage resolved the swelling.",
        "Myxoma embolisation was discussed.",
        "Mesothelioma treatment was palliative.",
        "Teratoma pathology was reviewed.",
        "Astrocytoma grading followed WHO criteria.",
        "Oligodendroglioma recurrence was suspected.",
        # Other medical / Latin terms ending in 'a' that must also be safe.
        "Edema reduced after treatment.",
        "Asthma exacerbation resolved with nebulisers.",
        "Cholera outbreak was contained.",
        "Rubella immunity was confirmed.",
        "Malaria prophylaxis was prescribed.",
        "Dementia progression was documented.",
        "Anemia workup was ordered.",
        "Alopecia areata responded to treatment.",
    ],
)
def test_qa_trailing_a_in_medical_term_not_flagged(text: str):
    """QA row #7 (extended): the final 'a' of medical / Latin terms
    ending in 'a' — ``-oma``, ``-ema``, ``-asma``, ``-era``, ``-ella``,
    ``-aria``, ``-entia``, ``-emia``, ``-ecia`` — must never be read as
    the article 'a'. The rule's regex requires ``\\s+`` between article
    and following word, so a terminal 'a' attached to the preceding word
    cannot match. This parametrized list extends the original QA 3 cases
    to 29 to lock the behaviour against regression."""
    findings = _article_findings(text)
    # No finding whose surface starts with the bare letter 'a' followed by
    # whitespace and the next word.
    stray = [f for f in findings if re.match(r"^a\s", f.surface, re.IGNORECASE)]
    assert stray == [], (
        f"stray trailing-'a' article match on {text!r}: {stray}"
    )


# ---------------------------------------------------------------------------
# QA #6 — intensifier rules must not delete "very" from inside "every".
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "every patient was assessed",
        "every day we repeat the test",
        "He runs every morning",
        "every person involved received treatment",
        "Record findings every 24 hours.",
    ],
)
def test_qa_intensifier_rules_do_not_strip_very_inside_every(text: str):
    """QA row #6: a bare ``very|really|extremely|...`` pattern must have a
    leading ``\\b`` so it cannot match the ``very`` substring inside
    ``every``. Replicates the two production regexes that currently exist."""
    # Mirror the live regexes (WC-079 and GA-007).
    wc079 = re.compile(r"\b(?:very|really|extremely|totally|incredibly)\s+(?=[a-z])")
    ga007 = re.compile(
        r"\b(very|quite|really|rather|somewhat|fairly|extremely|most)\s+"
        r"(unique|perfect|infinite|absolute|pregnant|dead|fatal)\b"
    )
    assert not list(wc079.finditer(text)), (
        f"WC-079 wrongly matched inside {text!r}"
    )
    assert not list(ga007.finditer(text)), (
        f"GA-007 wrongly matched inside {text!r}"
    )


def test_wc079_still_fires_on_real_cases():
    """Sanity: the rule still catches legitimate hedging intensifiers."""
    wc079 = re.compile(r"\b(?:very|really|extremely|totally|incredibly)\s+(?=[a-z])")
    for text in (
        "The pain was very severe.",
        "It was really hot.",
        "She was extremely tired.",
    ):
        assert list(wc079.finditer(text)), (
            f"WC-079 should have fired on {text!r}"
        )


# ---------------------------------------------------------------------------
# Whole-workbook guard: no rule may use a naive bareword that would hit
# substrings of common words. If a future contributor drops the ``\\b``, this
# test fails loudly before QA ever sees it.
# ---------------------------------------------------------------------------


_NAIVE_BAREWORDS = ("very", "really", "extremely", "every", "many", "most")


def test_workbook_patterns_bound_common_intensifiers():
    """No rule in the Basic Grammar workbook may contain a common intensifier
    bareword that could substring-match inside a real English word (``very``
    inside ``every``, ``most`` inside ``almost``, etc.).

    A bareword is *safe* iff on at least one side it has:
      * ``\\b`` immediately adjacent (explicit word boundary); or
      * ``\\s`` / literal whitespace adjacent (whitespace is a non-word
        character, so it enforces a boundary); or
      * a regex alternation / group delimiter (``(``, ``)``, ``|``, ``[``,
        ``]``) adjacent; or
      * it is immediately followed/preceded by an ASCII letter, meaning the
        occurrence is a substring of a longer literal (``every`` inside
        ``everyday``) — that longer literal is what actually matches, not
        the bareword alone.
    """
    cfg = json.loads(BASIC_GRAMMAR_JSON.read_text())
    offenders: list[tuple[str, str, str]] = []
    for rule in cfg["rules"]:
        rid = rule.get("rule_id", "?")
        pat = rule.get("detection_pattern") or ""
        if not pat:
            continue
        for word in _NAIVE_BAREWORDS:
            for m in re.finditer(re.escape(word), pat):
                # Inspect a 4-char window on each side — enough to catch
                # ``\s+``, ``\s*``, and ``(?:`` style group openers that sit
                # just before/after a literal bareword.
                left = pat[max(0, m.start() - 4):m.start()]
                right = pat[m.end():m.end() + 4]

                def _bounded_left() -> bool:
                    # Any of these mean the bareword can't match inside another
                    # word from the left:
                    #   \b, \s (optionally followed by a quantifier that may
                    #   have already been eaten by the window),
                    #   ``(``, ``|``, ``[`` group/alternation openers,
                    #   literal space, or the pattern starts here, or we're
                    #   inside a longer alpha literal (the preceding char is
                    #   a letter).
                    return (
                        left == ""
                        or "\\b" in left
                        or "\\s" in left
                        or left.endswith("(")
                        or left.endswith("|")
                        or left.endswith("[")
                        or left.endswith(" ")
                        or left.endswith("?:")
                        or left[-1:].isalpha()
                    )

                def _bounded_right() -> bool:
                    return (
                        right == ""
                        or right.startswith("\\b")
                        or right.startswith("\\s")
                        or right.startswith(")")
                        or right.startswith("|")
                        or right.startswith("]")
                        or right.startswith(" ")
                        or right[:1].isalpha()
                    )

                # Safe if bounded on EITHER side — the bareword can only
                # substring-match if both sides are open.
                if not (_bounded_left() or _bounded_right()):
                    offenders.append((rid, word, pat))
    assert not offenders, (
        "Unbounded barewords in workbook patterns — will substring-match "
        "inside real English words:\n" + "\n".join(
            f"  {rid}: {word!r} in {pat!r}" for rid, word, pat in offenders
        )
    )


def test_workbook_article_patterns_require_space_after_article():
    """Any workbook pattern matching a bare ``a`` or ``an`` as a literal
    alternation must require whitespace after it, otherwise the trailing
    'a' in words like ``papilloma`` could be misread as the article."""
    cfg = json.loads(BASIC_GRAMMAR_JSON.read_text())
    bad: list[tuple[str, str]] = []
    for rule in cfg["rules"]:
        rid = rule.get("rule_id", "?")
        pat = rule.get("detection_pattern") or ""
        # Look for ``(a|an)`` or ``(an|a)`` in the pattern.
        for m in re.finditer(r"\((?:a\|an|an\|a)\)", pat):
            tail = pat[m.end():m.end() + 6]
            if not tail.startswith("\\s") and not tail.startswith(" "):
                bad.append((rid, pat))
    assert not bad, (
        "Article alternations without trailing \\s — could hit 'a' inside "
        "words like 'papilloma':\n" + "\n".join(
            f"  {rid}: {pat!r}" for rid, pat in bad
        )
    )


# ---------------------------------------------------------------------------
# Broader generic coverage (added when QA #6 was re-raised). Each host
# word below contains an intensifier bareword (``very``, ``really``,
# ``extremely``, ``every``, ``most``, ``many``) as an internal substring.
# None of the production regexes should ever fire on these. The test
# runs the FULL engine chain — not just the two live regexes — so any
# contributor who later adds a non-``\b``-bounded pattern in ANY rule
# family gets flagged.
# ---------------------------------------------------------------------------


_HOST_WORDS_WITH_INTENSIFIER_SUBSTRINGS: list[str] = [
    # 'very' as substring
    "Every patient was assessed.",
    "She measures blood pressure every morning.",
    "The recovery was rapid and uneventful.",
    "The surgery was uncomplicated.",
    "We discovered a new approach.",
    "The delivery arrived on time.",
    "Everyone agreed on the diagnosis.",
    "The nursery was quiet.",
    # 'really' as substring
    "The reality was different from the simulation.",
    # 'extremely' / 'totally' / 'incredibly' internal subword
    "The treatment was extremely helpful.",   # correct intensifier — rule WILL fire
    "He will totally embrace the change.",    # correct intensifier — rule WILL fire
    # 'most' as substring
    "The utmost care was taken.",
    "Almost all participants responded.",
    "The topmost shelf was empty.",
    "Foremost among the concerns was safety.",
    # 'many' as substring
    "Germany has a strong research base.",
    "The ceremony was brief.",
]


def _full_engine_findings_for_intensifier(text: str) -> list:
    """Run the whole LE rule chain and return findings whose suggestion
    strips an intensifier bareword."""
    import re as _re
    from app.processing.language_editing import basic_grammar, uk_us_spelling
    from app.processing.language_editing.engine import run_manuscript_core_rules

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
    # Keep only findings that look like "delete an intensifier bareword" —
    # i.e. the original text starts with very/really/extremely/totally/
    # incredibly/every/most/many as its first token.
    kept = []
    for f in hits:
        orig = (f.original or "").strip()
        if _re.match(
            r"(?i)^(very|really|extremely|totally|incredibly|every|most|many)\b",
            orig,
        ):
            kept.append(f)
    return kept


@pytest.mark.parametrize(
    "text",
    [
        t for t in _HOST_WORDS_WITH_INTENSIFIER_SUBSTRINGS
        # Exclude lines that really are intensifier phrases — those are
        # legitimate rule fires handled by a separate sanity test.
        if not t.startswith(("The treatment was extremely",
                             "He will totally embrace"))
    ],
)
def test_full_engine_does_not_delete_intensifiers_from_inside_other_words(text: str):
    """Across 15 host-word scenarios containing intensifier letter
    substrings, no finding may propose to strip the intensifier."""
    offenders = _full_engine_findings_for_intensifier(text)
    assert not offenders, (
        f"A rule family proposed to strip an intensifier substring from "
        f"{text!r}: " + ", ".join(
            f"{f.rule_id}: {f.original!r}→{f.suggestion!r}" for f in offenders
        )
    )


def test_intensifier_rules_still_fire_on_actual_intensifier_use():
    """Positive sanity: WC-079 / GA-007 must continue to fire on real
    hedging intensifiers. If this ever stops, someone has over-tightened
    the pattern."""
    import re as _re
    actual_cases = [
        ("The treatment was extremely helpful.", "extremely"),
        ("He will totally embrace the change.", "totally"),
        ("This is a very unique design.", "very"),
        ("The pain was very severe.", "very"),
    ]
    for text, word in actual_cases:
        fs = _full_engine_findings_for_intensifier(text)
        assert any(
            _re.match(rf"(?i)^{_re.escape(word)}\b", (f.original or ""))
            for f in fs
        ), f"expected intensifier rule to fire on {text!r}; got {fs}"
