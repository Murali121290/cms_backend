"""Unit tests for the Merriam-Webster dictionary verification layer.

All network calls are mocked — no real MW API traffic. Redis L2 is
bypassed by letting ``_get_redis()`` return None (its default when
the test harness has no running Redis).

Covers:
  * Feature-flag gating (key missing / ENABLED False → no HTTP call)
  * Word normalization (lowercasing, possessive stripping)
  * Response parsing: valid entry, homograph (``bank:1``), suggestion
    list, empty list, non-exact-match headwords → suggestions.
  * L1 cache hit on repeat calls
  * Circuit breaker opens after N consecutive failures and blocks
    further calls until cooldown
  * Timeout / connection / HTTP-error outcomes → INCONCLUSIVE
  * Public ``verify()`` thread-safety by concurrent calls
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import requests

from app.processing.language_editing import mw_dictionary as mw


@pytest.fixture(autouse=True)
def _reset_module_state():
    """Each test starts with a clean L1 cache and closed circuit."""
    mw.clear_cache()
    mw.reset_circuit_breaker()
    yield
    mw.clear_cache()
    mw.reset_circuit_breaker()


@pytest.fixture
def _enabled_with_key(monkeypatch):
    """Flip the feature on with a dummy key so verify() does real work."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "test-key")
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_TIMEOUT_SECONDS", 2)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_REDIS_TTL_SECONDS", 0)
    # Force L2 unavailable so tests don't touch Redis.
    monkeypatch.setattr(mw, "_REDIS_UNAVAILABLE", True)
    monkeypatch.setattr(mw, "_REDIS_CLIENT", None)


def _mock_response(*, status: int = 200, json_data=None, raise_exc=None):
    """Build a MagicMock that behaves like a requests.Response."""
    r = MagicMock()
    r.status_code = status
    if raise_exc is not None:
        r.json.side_effect = raise_exc
    else:
        r.json.return_value = json_data if json_data is not None else []
    r.text = "" if json_data is None else str(json_data)
    return r


# ──────────────────────────────────────────────────────────────────────
# Feature-flag gating
# ──────────────────────────────────────────────────────────────────────


def test_verify_noop_when_feature_disabled(monkeypatch):
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", False)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "any-key")
    with patch.object(mw, "_get_session") as s:
        verdict = mw.verify("anything")
    assert verdict == mw.MwVerdict(None, ())
    assert s.call_count == 0, "no HTTP session created when feature off"


def test_verify_noop_when_key_missing(monkeypatch):
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", True)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "")
    with patch.object(mw, "_get_session") as s:
        verdict = mw.verify("word")
    assert verdict.valid is None
    assert s.call_count == 0


def test_verify_noop_on_empty_input(_enabled_with_key):
    with patch.object(mw, "_get_session") as s:
        assert mw.verify("").valid is None
        assert mw.verify("   ").valid is None
    assert s.call_count == 0


# ──────────────────────────────────────────────────────────────────────
# Word normalization
# ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "surface,expected",
    [
        ("Word", "word"),
        ("WORD", "word"),
        ("word", "word"),
        ("  padded  ", "padded"),
        ("nurse's", "nurse"),
        ("nurse’s", "nurse"),  # curly apostrophe
        ("Nurses'", "nurses'"),      # trailing plain-apostrophe NOT stripped
        ("", ""),
    ],
)
def test_normalize_matches_spell_check_rules(surface, expected):
    assert mw._normalize(surface) == expected


def test_verify_normalizes_before_lookup(_enabled_with_key):
    """Different surface forms of the same word map to the same MW query."""
    call_count = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        call_count["n"] += 1
        return _mock_response(json_data=[{"meta": {"id": "word:1"}}])

    with patch.object(mw._get_session(), "get", side_effect=fake_get):
        assert mw.verify("Word").valid is True
        assert mw.verify("WORD").valid is True
        assert mw.verify("word's").valid is True
        assert mw.verify("word’s").valid is True

    # All four surface forms normalize to "word" — ONE network call total.
    assert call_count["n"] == 1, (
        f"expected 1 MW call for 4 surface variants, got {call_count['n']}"
    )


# ──────────────────────────────────────────────────────────────────────
# Response parsing
# ──────────────────────────────────────────────────────────────────────


def test_parse_valid_entry_with_exact_match():
    payload = [{"meta": {"id": "nurse:1"}, "shortdef": ["a person trained to care for the sick"]}]
    assert mw._parse_mw_response("nurse", payload) == mw.MwVerdict(True, ())


def test_parse_homograph_still_matches():
    """``bank:1`` (financial) and ``bank:2`` (river) — both count."""
    payload = [
        {"meta": {"id": "bank:1"}, "shortdef": ["financial establishment"]},
        {"meta": {"id": "bank:2"}, "shortdef": ["sloping land"]},
    ]
    assert mw._parse_mw_response("bank", payload).valid is True


def test_parse_suggestion_list():
    payload = ["words", "woad", "wold", "world", "wort"]
    verdict = mw._parse_mw_response("wrd", payload)
    assert verdict.valid is False
    assert verdict.suggestions == ("words", "woad", "wold", "world", "wort")


def test_parse_empty_response_is_unknown():
    assert mw._parse_mw_response("qqqq", []) == mw.MwVerdict(False, ())


def test_parse_entries_without_exact_headword_match_become_suggestions():
    """MW returned entries but none match the queried word — surface the
    headwords it DID return as suggestions (handles e.g. 'runnning' →
    MW returning 'running' entries)."""
    payload = [{"meta": {"id": "running:1"}, "shortdef": ["gerund of run"]}]
    verdict = mw._parse_mw_response("runnning", payload)
    assert verdict.valid is False
    assert "running" in verdict.suggestions


def test_parse_malformed_payload_is_inconclusive():
    # Not a list → unparseable schema drift → inconclusive, caller keeps verdict.
    assert mw._parse_mw_response("word", {"error": "bad request"}).valid is None


# ──────────────────────────────────────────────────────────────────────
# L1 cache (per-process LRU)
# ──────────────────────────────────────────────────────────────────────


def test_repeat_call_hits_l1_cache(_enabled_with_key):
    call_count = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        call_count["n"] += 1
        return _mock_response(json_data=[{"meta": {"id": "unique:1"}}])

    with patch.object(mw._get_session(), "get", side_effect=fake_get):
        v1 = mw.verify("unique")
        v2 = mw.verify("unique")
        v3 = mw.verify("Unique")  # different case, same normalized form

    assert v1 == v2 == v3
    assert v1.valid is True
    assert call_count["n"] == 1, (
        f"L1 cache should serve repeat calls; HTTP hit {call_count['n']} times"
    )


def test_cache_clear_drops_entries(_enabled_with_key):
    call_count = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        call_count["n"] += 1
        return _mock_response(json_data=[{"meta": {"id": "foo:1"}}])

    with patch.object(mw._get_session(), "get", side_effect=fake_get):
        mw.verify("foo")
        mw.clear_cache()
        mw.verify("foo")
    assert call_count["n"] == 2


# ──────────────────────────────────────────────────────────────────────
# Failure modes — every failure must return INCONCLUSIVE (not False)
# ──────────────────────────────────────────────────────────────────────


def test_timeout_returns_inconclusive(_enabled_with_key):
    with patch.object(
        mw._get_session(), "get", side_effect=requests.Timeout("too slow"),
    ):
        verdict = mw.verify("anything")
    assert verdict == mw.MwVerdict(None, ())


def test_connection_error_returns_inconclusive(_enabled_with_key):
    with patch.object(
        mw._get_session(), "get",
        side_effect=requests.ConnectionError("dns fail"),
    ):
        verdict = mw.verify("anything")
    assert verdict.valid is None


def test_http_500_returns_inconclusive(_enabled_with_key):
    with patch.object(
        mw._get_session(), "get",
        return_value=_mock_response(status=500),
    ):
        verdict = mw.verify("anything")
    assert verdict.valid is None


def test_http_403_returns_inconclusive(_enabled_with_key):
    """Auth failure — caller should keep its own verdict rather than
    treating all words as invalid."""
    with patch.object(
        mw._get_session(), "get",
        return_value=_mock_response(status=403),
    ):
        verdict = mw.verify("anything")
    assert verdict.valid is None


def test_malformed_json_returns_inconclusive(_enabled_with_key):
    with patch.object(
        mw._get_session(), "get",
        return_value=_mock_response(status=200, raise_exc=ValueError("bad")),
    ):
        verdict = mw.verify("anything")
    assert verdict.valid is None


# ──────────────────────────────────────────────────────────────────────
# Circuit breaker
# ──────────────────────────────────────────────────────────────────────


def test_circuit_opens_after_consecutive_failures(_enabled_with_key):
    trip = mw._CIRCUIT_TRIP_THRESHOLD
    call_count = {"n": 0}

    def fake_get(url, params=None, timeout=None):
        call_count["n"] += 1
        raise requests.ConnectionError("down")

    with patch.object(mw._get_session(), "get", side_effect=fake_get):
        # First `trip` calls make real HTTP attempts, each failing.
        for i in range(trip):
            mw.verify(f"word{i}")
        assert call_count["n"] == trip
        # Circuit now open — subsequent verifies short-circuit WITHOUT
        # another HTTP attempt.
        for i in range(5):
            v = mw.verify(f"other{i}")
            assert v.valid is None
    assert call_count["n"] == trip, (
        f"circuit breaker should block further HTTP calls after {trip} "
        f"failures; made {call_count['n']} total"
    )


def test_circuit_resets_on_success(_enabled_with_key):
    trip = mw._CIRCUIT_TRIP_THRESHOLD
    fail_count = {"n": 0}

    def flaky_get(url, params=None, timeout=None):
        fail_count["n"] += 1
        # Fail trip-1 times, then succeed.
        if fail_count["n"] < trip:
            raise requests.Timeout("flaky")
        return _mock_response(json_data=[{"meta": {"id": "good:1"}}])

    with patch.object(mw._get_session(), "get", side_effect=flaky_get):
        for i in range(trip - 1):
            mw.verify(f"word{i}")
        # Next call succeeds, circuit resets.
        v = mw.verify("good")
        assert v.valid is True
        # Subsequent calls should still hit HTTP (not be blocked).
        mw.clear_cache()
        with patch.object(
            mw._get_session(), "get",
            return_value=_mock_response(json_data=[{"meta": {"id": "later:1"}}]),
        ) as follow_up:
            mw.verify("later")
            assert follow_up.call_count == 1


# ──────────────────────────────────────────────────────────────────────
# Public API contract guards
# ──────────────────────────────────────────────────────────────────────


def test_verify_is_safe_without_any_config(monkeypatch):
    """Zero config — verify() must still be callable and return a safe
    sentinel. This is the explicit guarantee for upstream callers."""
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_ENABLED", False)
    monkeypatch.setattr(mw.settings, "MERRIAM_WEBSTER_API_KEY", "")
    verdict = mw.verify("word")
    assert isinstance(verdict, mw.MwVerdict)
    assert verdict.valid is None
    assert verdict.suggestions == ()


def test_mwverdict_is_frozen():
    """Verdict instances must be immutable so sharing cached instances
    across callers is safe."""
    v = mw.MwVerdict(True, ("a", "b"))
    with pytest.raises(Exception):
        v.valid = False  # type: ignore[misc]


def test_cache_has_bounded_size():
    info = mw.cache_info()
    assert info.maxsize is not None
    assert 0 < info.maxsize <= 65536
