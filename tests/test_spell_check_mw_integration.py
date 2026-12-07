"""End-to-end integration tests for the Merriam-Webster hook inside
``spell_check_paragraph``.

The tests mock ``mw_dictionary.verify`` (NOT the lower-level HTTP
helpers) so we exercise the exact wiring inside
``spell_check_paragraph`` without hitting the network. Real
pyspellchecker is used so the typo-candidate detection path is
realistic — we just control what MW "says" about each candidate.

Contract under test:

  * MW says VALID  → typo finding suppressed (MW overrides pyspellchecker).
  * MW says INVALID + has suggestions → finding keeps pyspellchecker's
    primary suggestion if present AND MW suggestions appear in
    ``alt_suggestions``, de-duplicated against pyspellchecker alts.
  * MW says INVALID + no suggestions → finding unchanged
    (pyspellchecker's suggestion wins).
  * MW inconclusive (None) → finding unchanged
    (pre-MW behaviour preserved exactly).
  * Feature disabled → finding unchanged.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.processing.language_editing import mw_dictionary as mw
from app.processing.language_editing import spell_check


@pytest.fixture(autouse=True)
def _reset_mw_state():
    mw.clear_cache()
    mw.reset_circuit_breaker()
    yield
    mw.clear_cache()
    mw.reset_circuit_breaker()


@pytest.fixture(scope="module")
def _spell_checker():
    """Real pyspellchecker instance so the typo-candidate detector is
    the live code, not a stub. Shared across the module for speed —
    construction is >1s."""
    return spell_check.get_spell_checker()


# ──────────────────────────────────────────────────────────────────────
# Baseline — the typo detector catches pyspellchecker-unknown words
# when MW is disabled or inconclusive. Guards against the MW hook
# accidentally swallowing all findings.
# ──────────────────────────────────────────────────────────────────────


def test_feature_disabled_produces_same_findings_as_before(_spell_checker, monkeypatch):
    """Zero config = zero behavioural change. ``verify`` returns the
    None sentinel and the typo pipeline runs exactly as it did before."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", False)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "")

    text = "The reciept was signed."  # 'reciept' is an obvious typo
    findings = spell_check.spell_check_paragraph(text, _spell_checker)
    typos = [f for f in findings if f.rule_id.startswith("typo:")]
    assert any("reciept" in f.original.lower() for f in typos), (
        "pyspellchecker must still flag reciept when MW is off"
    )


def test_mw_inconclusive_keeps_pyspellchecker_finding(_spell_checker, monkeypatch):
    """Network / HTTP failure path — MW returns None → caller keeps
    pyspellchecker's verdict verbatim."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    with patch.object(spell_check._mw, "verify", return_value=mw.MwVerdict(None, ())):
        findings = spell_check.spell_check_paragraph(
            "The reciept was signed.", _spell_checker,
        )
    assert any("reciept" in f.original.lower() for f in findings), (
        "MW inconclusive must not silently drop pyspellchecker findings"
    )


# ──────────────────────────────────────────────────────────────────────
# Suppression — MW says the word IS valid, pyspellchecker's miss is the FP
# ──────────────────────────────────────────────────────────────────────


def test_mw_confirms_word_suppresses_typo_finding(_spell_checker, monkeypatch):
    """pyspellchecker's base dict is small and misses many legit modern
    words. If MW confirms the word exists, the typo finding is a FP —
    drop it. Use a real uncommon-but-valid English word."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    # 'thaumaturgy' — a real English word pyspellchecker's base dict
    # typically does NOT carry. We verify two paths at once:
    # (a) pyspellchecker proposed a typo
    # (b) MW's True verdict suppresses it
    text = "The thaumaturgy of the ancient priest was legendary."

    # First confirm pyspellchecker DOES flag it (baseline).
    with patch.object(spell_check._mw, "verify", return_value=mw.MwVerdict(None, ())):
        baseline = spell_check.spell_check_paragraph(text, _spell_checker)
    baseline_hits = [f for f in baseline if "thaumaturgy" in f.original.lower()]

    # Now with MW on + MW saying "yes this is a word" → no finding.
    with patch.object(spell_check._mw, "verify", return_value=mw.MwVerdict(True, ())):
        suppressed = spell_check.spell_check_paragraph(text, _spell_checker)
    suppressed_hits = [f for f in suppressed if "thaumaturgy" in f.original.lower()]

    if not baseline_hits:
        pytest.skip(
            "pyspellchecker's base dict includes 'thaumaturgy' — can't exercise "
            "the MW suppression path on this corpus. Test is still valid as a "
            "contract guard; skip when environment already handles it."
        )
    assert suppressed_hits == [], (
        f"MW valid=True must suppress the typo finding; got {suppressed_hits}"
    )


def test_mw_confirms_arbitrary_word_suppresses(_spell_checker, monkeypatch):
    """Lower-level contract — regardless of what word pyspellchecker
    picks as a typo candidate, a MW True verdict for THAT word drops
    the finding. Covers arbitrary workflow."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    # Explicit vocab: empty known set → every alpha token is unknown
    # → every candidate reaches MW → MW says True for everything →
    # every candidate suppressed. BUT we must NOT let compound-of-known
    # rescue any token, so known MUST return empty (sc.known([left])
    # and sc.known([right]) will both be falsy → no compound detected).
    class _StubSC:
        def unknown(self, words):
            return {w.lower() for w in words if w.isalpha()}
        def known(self, words):
            # Empty known set — nothing is known, nothing can form a
            # compound-of-known either. Every alpha token proceeds to
            # the candidate + MW step.
            return set()
        def candidates(self, w):
            return {"alt1", "alt2"}
        word_frequency = {"alt1": 100, "alt2": 50}

    sc = _StubSC()
    text = "madeupword midterm scenario"

    # MW says valid=True for everything → zero findings.
    with patch.object(
        spell_check._mw, "verify",
        return_value=mw.MwVerdict(True, ()),
    ):
        findings = spell_check.spell_check_paragraph(text, sc)
    assert findings == [], (
        f"MW valid=True on every candidate must produce zero typo findings; got {findings}"
    )


# ──────────────────────────────────────────────────────────────────────
# Enhancement — MW says INVALID, suggestions get merged into alts
# ──────────────────────────────────────────────────────────────────────


def test_mw_suggestions_merged_into_alt_suggestions(_spell_checker, monkeypatch):
    """When MW agrees the word isn't a dictionary entry AND offers
    near-matches, those suggestions appear in the finding's
    ``alt_suggestions`` without duplicating whatever pyspellchecker
    already proposed."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    # Explicit small vocab so the compound-of-known detector doesn't
    # accidentally rescue ``reciept`` by splitting it into two "known"
    # halves (any-string-is-known would always compound-match).
    class _StubSC:
        _vocab = {"the", "was", "signed"}
        def unknown(self, words):
            return {w.lower() for w in words if w.lower() not in self._vocab}
        def known(self, words):
            return {w.lower() for w in words if w.lower() in self._vocab}
        def candidates(self, w):
            return {"recipe", "receive"}
        word_frequency = {"recipe": 1000, "receive": 500}

    text = "The reciept was signed."
    with patch.object(
        spell_check._mw, "verify",
        return_value=mw.MwVerdict(False, ("receipt", "recipe", "receive")),
    ):
        findings = spell_check.spell_check_paragraph(text, _StubSC())

    assert len(findings) == 1
    f = findings[0]
    assert f.original.lower() == "reciept"
    # alt_suggestions must contain the MW-only 'receipt' (not already
    # proposed by pyspellchecker). 'recipe' and 'receive' should NOT
    # duplicate — pyspellchecker already had them.
    alts_lower = [a.lower() for a in f.alt_suggestions]
    assert "receipt" in alts_lower, (
        f"MW's 'receipt' must appear in alt_suggestions; got {f.alt_suggestions}"
    )
    # Dedup: no entry should appear twice.
    assert len(alts_lower) == len(set(alts_lower)), (
        f"alt_suggestions must deduplicate: {f.alt_suggestions}"
    )


def test_mw_suggestions_used_when_pyspellchecker_has_none(monkeypatch):
    """Edge case — pyspellchecker proposes nothing (short token stripped
    by the edit-distance-1 guard) but MW returns suggestions. The
    finding should fire with MW's top suggestion as the primary."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    # Explicit small vocab (see sibling test's note).
    class _StubSC:
        _vocab = {"the", "fired"}
        def unknown(self, words):
            return {w.lower() for w in words if w.lower() not in self._vocab}
        def known(self, words):
            return {w.lower() for w in words if w.lower() in self._vocab}
        def candidates(self, w):
            return set()
        word_frequency = {}

    text = "The xyzzz fired."
    with patch.object(
        spell_check._mw, "verify",
        return_value=mw.MwVerdict(False, ("xyzzy", "fizzy")),
    ):
        findings = spell_check.spell_check_paragraph(text, _StubSC())

    # Pyspellchecker-only path would produce zero findings (no candidates).
    # MW gives us one to show the reviewer.
    assert len(findings) == 1
    assert findings[0].suggestion.lower() == "xyzzy"


def test_mw_no_suggestions_and_pyspellchecker_none_drops_finding(monkeypatch):
    """Both sources silent → no finding (matches today's rule: never
    suggest without an actionable correction)."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    class _StubSC:
        _vocab = {"the", "fired"}
        def unknown(self, words):
            return {w.lower() for w in words if w.lower() not in self._vocab}
        def known(self, words):
            return {w.lower() for w in words if w.lower() in self._vocab}
        def candidates(self, w):
            return set()
        word_frequency = {}

    with patch.object(
        spell_check._mw, "verify",
        return_value=mw.MwVerdict(False, ()),
    ):
        findings = spell_check.spell_check_paragraph("The xyzzz fired.", _StubSC())
    assert findings == []


# ──────────────────────────────────────────────────────────────────────
# Duplicate-word cache utilisation — MW verify called once per unique
# normalized word, regardless of how many times the word appears.
# ──────────────────────────────────────────────────────────────────────


def test_duplicate_words_hit_mw_cache(monkeypatch):
    """A word appearing N times in a paragraph must only cost ONE MW
    call thanks to the LRU in mw_dictionary (critical for rate-limit
    budget)."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    class _StubSC:
        _vocab = {"and"}
        def unknown(self, words):
            return {w.lower() for w in words if w.lower() not in self._vocab}
        def known(self, words):
            return {w.lower() for w in words if w.lower() in self._vocab}
        def candidates(self, w):
            return {"repaired"}
        word_frequency = {"repaired": 100}

    # Same unknown word repeated — 'xyzzz' appears 5 times.
    text = "xyzzz and xyzzz and xyzzz and xyzzz and xyzzz."
    call_count = {"n": 0}

    def tracking_verify(word):
        call_count["n"] += 1
        return mw.MwVerdict(False, ("repaired",))

    with patch.object(spell_check._mw, "verify", side_effect=tracking_verify):
        findings = spell_check.spell_check_paragraph(text, _StubSC())
    # All 5 occurrences are the SAME lowered word 'xyzzz' → mw.verify
    # should be called exactly once (dedup happens in the outer
    # per-lowered-word loop; cache would reduce further hits anyway).
    assert call_count["n"] == 1, (
        f"MW should be called once per unique word; called {call_count['n']} times"
    )
    # All 5 findings should be present.
    assert len(findings) == 5


# ──────────────────────────────────────────────────────────────────────
# FP preservation — words that get past pyspellchecker's existing
# guards never even reach MW.
# ──────────────────────────────────────────────────────────────────────


def test_whitelisted_words_never_reach_mw(_spell_checker, monkeypatch):
    """A word in the caller's whitelist must be skipped BEFORE MW is
    consulted — otherwise every project term list + medical workbook
    entry would burn API quota on every analyze."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    call_count = {"n": 0}

    def tracking_verify(word):
        call_count["n"] += 1
        return mw.MwVerdict(True, ())

    text = "The mytechterm is important."
    with patch.object(spell_check._mw, "verify", side_effect=tracking_verify):
        findings = spell_check.spell_check_paragraph(
            text, _spell_checker,
            whitelist={"mytechterm"},
        )
    assert call_count["n"] == 0, (
        f"whitelisted 'mytechterm' must bypass MW entirely; got {call_count['n']} calls"
    )
    # No typo finding on a whitelisted word.
    assert not any("mytechterm" in f.original.lower() for f in findings)


def test_hyphenated_compounds_never_reach_mw(_spell_checker, monkeypatch):
    """Existing guard: tokens containing '-' are skipped (pyspellchecker
    has unigrams only). The MW hook must inherit this — otherwise
    'post-intervention' et al. would burn quota."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    call_count = {"n": 0}

    def tracking(word):
        call_count["n"] += 1
        return mw.MwVerdict(True, ())

    text = "Standard post-intervention protocol covers co-morbidities."
    with patch.object(spell_check._mw, "verify", side_effect=tracking):
        spell_check.spell_check_paragraph(text, _spell_checker)
    assert call_count["n"] == 0, (
        f"hyphenated compounds must never reach MW; got {call_count['n']} calls"
    )


def test_all_caps_tokens_never_reach_mw(_spell_checker, monkeypatch):
    """All-caps tokens are treated as acronyms and skipped before MW."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    count = {"n": 0}
    with patch.object(
        spell_check._mw, "verify",
        side_effect=lambda w: (count.__setitem__("n", count["n"] + 1)
                               or mw.MwVerdict(True, ())),
    ):
        spell_check.spell_check_paragraph(
            "The CMS NASA FBI report was CLASSIFIED.", _spell_checker,
        )
    assert count["n"] == 0


# ---------------------------------------------------------------------
# Document-wide dedupe cache (the "close flow slowness" optimisation)
# ---------------------------------------------------------------------
#
# A large manuscript can repeat the same misspelled surface across
# dozens of paragraphs. Before this optimisation the per-paragraph
# cache meant pyspellchecker's Levenshtein ``candidates()`` ran once
# per paragraph per unique unknown word; after, the caller can pass a
# ``doc_cache`` so each unknown word triggers ``candidates()`` and MW
# ``verify()`` at most once across the WHOLE pass. Semantics are
# unchanged — only the cost model differs.

def test_doc_cache_dedupes_candidates_across_paragraphs(_spell_checker):
    """candidates() must fire once per unique unknown word even if the
    same surface appears in many paragraphs. Verified via the cache's
    own counter — pyspellchecker's ``candidates`` attribute is
    slot-protected so we can't wrap it directly, but the counter is
    bumped on the exact code path that would call candidates()."""
    doc_cache = spell_check.new_document_cache()
    for _ in range(5):
        spell_check.spell_check_paragraph(
            "zoledronate is the drug.", _spell_checker, doc_cache=doc_cache,
        )
    # Five paragraphs × one unknown word, but only one candidates()
    # call total — doc cache absorbed the other four.
    assert doc_cache["stats"]["candidates_calls"] == 1


def test_doc_cache_dedupes_mw_verify_across_paragraphs(_spell_checker, monkeypatch):
    """MW ``verify`` must fire once per unique unknown word even if the
    same word recurs in every paragraph. ``patch.object`` replaces the
    module binding so the module-level LRU is bypassed — the doc cache
    is what keeps the call count at 1."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "key")

    verify_calls: list[str] = []
    with patch.object(
        spell_check._mw, "verify",
        side_effect=lambda w: (verify_calls.append(w)
                               or mw.MwVerdict(False, ())),
    ):
        doc_cache = spell_check.new_document_cache()
        for _ in range(5):
            spell_check.spell_check_paragraph(
                "zoledronate therapy", _spell_checker, doc_cache=doc_cache,
            )

    assert verify_calls.count("zoledronate") == 1
    assert doc_cache["stats"]["mw_verify_calls"] == 1


def test_doc_cache_preserves_per_paragraph_findings(_spell_checker):
    """The optimisation must NOT drop findings. A typo appearing in N
    paragraphs must emit N findings, one per paragraph, exactly as
    before."""
    doc_cache = spell_check.new_document_cache()
    totals = []
    for _ in range(4):
        findings = spell_check.spell_check_paragraph(
            "zoledronate therapy", _spell_checker, doc_cache=doc_cache,
        )
        totals.append(len(findings))
    # Same sentence, same unique typo → each paragraph still emits
    # exactly one finding.
    assert totals == [1, 1, 1, 1]


def test_doc_cache_is_optional_legacy_callers_unchanged(_spell_checker):
    """``doc_cache=None`` (the default) keeps the pre-optimisation
    behaviour — each call uses its own fresh paragraph-local caches so
    no cross-call dedupe happens. We verify this by passing TWO
    independent doc_caches: each should record its own candidates()
    call for the same word."""
    doc_cache_a = spell_check.new_document_cache()
    doc_cache_b = spell_check.new_document_cache()
    spell_check.spell_check_paragraph(
        "zoledronate once.", _spell_checker, doc_cache=doc_cache_a,
    )
    spell_check.spell_check_paragraph(
        "zoledronate twice.", _spell_checker, doc_cache=doc_cache_b,
    )
    # Two independent caches → two independent candidates() calls.
    # Confirms the dedupe only happens WITHIN a single doc_cache, not
    # accidentally across cache instances.
    assert doc_cache_a["stats"]["candidates_calls"] == 1
    assert doc_cache_b["stats"]["candidates_calls"] == 1


def test_doc_cache_stats_attribute_work_correctly(_spell_checker):
    """``stats.unique_unknown_words`` must accumulate ONLY the words
    that reached the candidates() / mw.verify() step — not every
    tokeniser hit."""
    doc_cache = spell_check.new_document_cache()
    # ``zoledronate`` and ``gabapentin`` are both unknown; ``aspirin``
    # is known. Only the unknowns should land in the stats set.
    spell_check.spell_check_paragraph(
        "zoledronate aspirin gabapentin aspirin", _spell_checker,
        doc_cache=doc_cache,
    )
    unique = doc_cache["stats"]["unique_unknown_words"]
    assert "zoledronate" in unique
    assert "gabapentin" in unique
    assert "aspirin" not in unique
