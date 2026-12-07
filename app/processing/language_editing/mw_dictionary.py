"""Merriam-Webster Collegiate Dictionary API verification layer.

Thin, feature-flagged wrapper around MW's REST endpoint that answers
one question per word: "is this a correctly-spelled English word, and
if not, what does MW suggest?"

**Design**

``verify(word)`` returns ``MwVerdict(valid, suggestions)`` with
three valid states:

    valid == True   — MW returned at least one dictionary entry whose
                      ``meta.id`` headword equals the queried word
                      (minus trailing colon-sense segment).
    valid == False  — MW returned a list of near-match strings (no
                      exact entry); ``suggestions`` is that list.
    valid is None   — inconclusive: feature off, missing key, network
                      failure, 4xx/5xx, timeout, circuit broken, or
                      MW returned an empty payload. The caller must
                      preserve its own verdict in this case.

The module is **explicitly safe to import with no key configured** —
``verify()`` short-circuits to ``MwVerdict(None, [])`` so every
downstream caller can unconditionally call it without a guard.

**Caching** (two tiers)

    L1  functools.lru_cache(maxsize=4096)  — per-process
    L2  Redis with 30-day TTL              — per-cluster
         key: ``mw:v1:{word_lowercased_stem}``
         value: JSON ``{"v": true|false|null, "s": [...]}``

L2 is best-effort: a Redis failure degrades silently to L1 only. The
cache stores NEGATIVE verdicts too (same word asked repeatedly even if
MW doesn't know it).

**Rate-limit protection**

A simple consecutive-failure circuit breaker: after ``N`` back-to-back
failures within a window, stop calling MW entirely for ``cooldown``
seconds. Prevents a flood during an MW outage from stalling analyze.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.core.config import get_settings

settings = get_settings()

logger = logging.getLogger(__name__)


# ─── Public dataclass ──────────────────────────────────────────────────

@dataclass(frozen=True)
class MwVerdict:
    """Three-state verdict from a Merriam-Webster lookup.

    ``valid``:
      * ``True``   — MW has an exact dictionary entry for this word.
      * ``False``  — MW does not recognise this word.
      * ``None``   — inconclusive (feature off, failure, timeout, etc.).
                     Caller must keep its own verdict.

    ``suggestions`` — list of near-match strings returned by MW when
    the word is not recognised. Empty list when ``valid`` is True or
    when MW had nothing to suggest.
    """
    valid: Optional[bool]
    suggestions: tuple[str, ...] = field(default_factory=tuple)


# Convenience sentinels so callers don't need to construct empty verdicts.
_INCONCLUSIVE = MwVerdict(None, ())


# ─── Circuit breaker state ────────────────────────────────────────────

@dataclass
class _CircuitState:
    """Thread-safe counters tracking consecutive MW failures."""
    consecutive_failures: int = 0
    opened_at: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)


_CIRCUIT = _CircuitState()
_CIRCUIT_TRIP_THRESHOLD = 10   # consecutive failures before tripping
_CIRCUIT_COOLDOWN_SECONDS = 300  # 5-minute cooldown once open


def _circuit_is_open() -> bool:
    with _CIRCUIT.lock:
        if _CIRCUIT.opened_at == 0.0:
            return False
        if time.monotonic() - _CIRCUIT.opened_at > _CIRCUIT_COOLDOWN_SECONDS:
            # Cooldown elapsed — close the circuit and allow a probe.
            _CIRCUIT.opened_at = 0.0
            _CIRCUIT.consecutive_failures = 0
            return False
        return True


def _record_failure() -> None:
    with _CIRCUIT.lock:
        _CIRCUIT.consecutive_failures += 1
        if _CIRCUIT.consecutive_failures >= _CIRCUIT_TRIP_THRESHOLD:
            _CIRCUIT.opened_at = time.monotonic()
            logger.warning(
                "mw_dictionary: circuit breaker opened after %d consecutive failures — "
                "stopping MW calls for %d seconds",
                _CIRCUIT.consecutive_failures, _CIRCUIT_COOLDOWN_SECONDS,
            )


def _record_success() -> None:
    with _CIRCUIT.lock:
        _CIRCUIT.consecutive_failures = 0
        _CIRCUIT.opened_at = 0.0


def reset_circuit_breaker() -> None:
    """Public (test-only): drop the circuit state back to closed."""
    with _CIRCUIT.lock:
        _CIRCUIT.consecutive_failures = 0
        _CIRCUIT.opened_at = 0.0


# ─── HTTP session (connection pooling + retry) ────────────────────────

_SESSION_LOCK = threading.Lock()
_SESSION: Optional[requests.Session] = None


def _get_session() -> requests.Session:
    """Lazy-init a Session with urllib3 Retry. Mirrors the pattern in
    ``app/domains/post_prod/epub_validator/validators/links.py``."""
    global _SESSION
    if _SESSION is not None:
        return _SESSION
    with _SESSION_LOCK:
        if _SESSION is not None:
            return _SESSION
        retry = Retry(
            total=2,
            connect=2,
            read=2,
            status=2,
            backoff_factor=0.5,
            status_forcelist=(500, 502, 503, 504),
            allowed_methods=("GET",),
            raise_on_status=False,
        )
        s = requests.Session()
        adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        _SESSION = s
        return _SESSION


# ─── Redis L2 cache (best-effort) ─────────────────────────────────────

_REDIS_CLIENT = None
_REDIS_LOCK = threading.Lock()
_REDIS_UNAVAILABLE = False


def _get_redis():
    """Lazy Redis client. Any failure (import, connect, auth) flips
    ``_REDIS_UNAVAILABLE`` so we don't keep paying the connect cost on
    every verify. L1 cache still applies in that case."""
    global _REDIS_CLIENT, _REDIS_UNAVAILABLE
    if _REDIS_UNAVAILABLE:
        return None
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    with _REDIS_LOCK:
        if _REDIS_UNAVAILABLE:
            return None
        if _REDIS_CLIENT is not None:
            return _REDIS_CLIENT
        try:
            import redis  # type: ignore
            client = redis.from_url(settings.REDIS_URL, socket_timeout=1)
            client.ping()
            _REDIS_CLIENT = client
            return client
        except Exception as exc:
            logger.info(
                "mw_dictionary: Redis unavailable (%s) — L1 cache only",
                exc,
            )
            _REDIS_UNAVAILABLE = True
            return None


def _redis_key(word: str) -> str:
    return f"mw:v1:{word}"


def _cache_get_l2(word: str) -> Optional[MwVerdict]:
    client = _get_redis()
    if client is None:
        return None
    try:
        raw = client.get(_redis_key(word))
    except Exception as exc:
        logger.debug("mw_dictionary: Redis GET failed: %s", exc)
        return None
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        return MwVerdict(
            valid=data.get("v"),
            suggestions=tuple(data.get("s") or ()),
        )
    except Exception:
        return None


def _cache_set_l2(word: str, verdict: MwVerdict) -> None:
    # Never cache inconclusive verdicts — the next call might get a
    # real answer once MW is reachable again.
    if verdict.valid is None:
        return
    client = _get_redis()
    if client is None:
        return
    ttl = max(0, int(getattr(settings, "MERRIAM_WEBSTER_REDIS_TTL_SECONDS", 0)))
    if ttl == 0:
        return
    payload = json.dumps({"v": verdict.valid, "s": list(verdict.suggestions)})
    try:
        client.setex(_redis_key(word), ttl, payload)
    except Exception as exc:
        logger.debug("mw_dictionary: Redis SETEX failed: %s", exc)


# ─── Word normalization ────────────────────────────────────────────────

def _normalize(word: str) -> str:
    """Canonical cache key — lowercased, possessive-stripped. Mirrors
    the normalization ``spell_check_paragraph`` performs before its
    whitelist check, so the same surface produces the same MW query
    regardless of case / possessive form."""
    if not word:
        return ""
    w = word.lower().strip()
    # Strip ASCII and curly single-quote possessive suffix.
    if w.endswith("'s") or w.endswith("’s"):
        w = w[:-2]
    return w


# ─── Response parsing ──────────────────────────────────────────────────

def _parse_mw_response(word: str, payload: object) -> MwVerdict:
    """Parse MW's JSON payload into an MwVerdict.

    MW returns one of:

    1. Dictionary entries → list of objects, each with ``meta.id``.
       A match is "exact" when the headword (``meta.id`` with any
       trailing ``:N`` sense marker stripped) equals the queried word
       after lowercasing. This handles homographs cleanly — ``bank:1``
       (financial) and ``bank:2`` (river) both count as valid ``bank``.

    2. Suggestions → list of strings (no dictionary match; MW offers
       near-matches).

    3. Empty list → MW knows nothing and offers nothing.

    4. Anything else → inconclusive (defensive against schema drift).
    """
    if not isinstance(payload, list):
        # Schema drift (e.g. error dict) — don't claim the word is
        # invalid. Inconclusive so the caller keeps its verdict.
        return _INCONCLUSIVE
    if not payload:
        # MW responded cleanly but has nothing — treat as "not a word".
        return MwVerdict(False, ())
    first = payload[0]
    if isinstance(first, str):
        # Suggestion list.
        suggestions = tuple(s for s in payload if isinstance(s, str))
        return MwVerdict(False, suggestions)
    if isinstance(first, dict):
        # Dictionary entries. Check whether any entry's headword matches.
        target = word.lower()
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            meta = entry.get("meta") or {}
            head = str(meta.get("id") or "").lower()
            if ":" in head:
                head = head.split(":", 1)[0]
            if head == target:
                return MwVerdict(True, ())
        # Entries exist but none match the target headword exactly
        # (MW matched a related form). Treat as "not an exact match"
        # and surface the headwords it DID return as suggestions.
        suggestions = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            meta = entry.get("meta") or {}
            head = str(meta.get("id") or "")
            if ":" in head:
                head = head.split(":", 1)[0]
            if head and head.lower() != target:
                suggestions.append(head)
        return MwVerdict(False, tuple(suggestions))
    return MwVerdict(None, ())


# ─── HTTP call ─────────────────────────────────────────────────────────

def _call_mw(word: str) -> MwVerdict:
    """Single HTTP GET against the MW endpoint. Never raises.
    Translates every outcome into an ``MwVerdict``."""
    if not getattr(settings, "MERRIAM_WEBSTER_ENABLED", False):
        return _INCONCLUSIVE
    api_key = getattr(settings, "MERRIAM_WEBSTER_API_KEY", "")
    if not api_key:
        return _INCONCLUSIVE
    if _circuit_is_open():
        return _INCONCLUSIVE

    base = getattr(
        settings, "MERRIAM_WEBSTER_BASE_URL",
        "https://www.dictionaryapi.com/api/v3/references/collegiate/json/",
    ).rstrip("/") + "/"
    timeout = int(getattr(settings, "MERRIAM_WEBSTER_TIMEOUT_SECONDS", 8))

    # URL-encode the word so punctuation / non-ASCII characters don't
    # produce a malformed request. ``requests`` handles this via params,
    # but MW puts the word in the path — we rely on requests' internal
    # URL quoting by letting urllib3 encode at prepare time.
    from urllib.parse import quote
    url = base + quote(word, safe="")

    session = _get_session()
    try:
        resp = session.get(url, params={"key": api_key}, timeout=timeout)
    except requests.RequestException as exc:
        logger.info("mw_dictionary: request failed for %r: %s", word, exc)
        _record_failure()
        return _INCONCLUSIVE

    if resp.status_code != 200:
        logger.info(
            "mw_dictionary: non-200 for %r: status=%s body=%.200r",
            word, resp.status_code, resp.text,
        )
        _record_failure()
        return _INCONCLUSIVE
    try:
        payload = resp.json()
    except ValueError:
        logger.info("mw_dictionary: non-JSON response for %r", word)
        _record_failure()
        return _INCONCLUSIVE

    _record_success()
    return _parse_mw_response(word, payload)


# ─── L1 cache wrapper (per-process) ────────────────────────────────────

@lru_cache(maxsize=4096)
def _call_mw_cached(normalized: str) -> MwVerdict:
    """L1 cache. Feeds L2 on each new verdict so a separate process /
    worker sees the result immediately."""
    cached = _cache_get_l2(normalized)
    if cached is not None:
        return cached
    verdict = _call_mw(normalized)
    _cache_set_l2(normalized, verdict)
    return verdict


# ─── Public entry point ────────────────────────────────────────────────

def verify(word: str) -> MwVerdict:
    """Return the MW verdict for ``word``. Safe to call unconditionally
    — returns the ``None`` sentinel when the feature is disabled or MW
    is unreachable, so the caller can keep its own answer in that case.

    Thread-safe. Idempotent. Short-circuits before any network I/O
    when the feature is off or the normalized word is empty."""
    if not getattr(settings, "MERRIAM_WEBSTER_ENABLED", False):
        return _INCONCLUSIVE
    if not getattr(settings, "MERRIAM_WEBSTER_API_KEY", ""):
        return _INCONCLUSIVE
    normalized = _normalize(word)
    if not normalized:
        return _INCONCLUSIVE
    return _call_mw_cached(normalized)


# ─── Test / admin helpers ──────────────────────────────────────────────

def clear_cache() -> None:
    """Drop the process-local L1 cache (does NOT touch Redis). Useful
    for tests and for forcing a re-lookup after a config change."""
    _call_mw_cached.cache_clear()


def cache_info():
    """L1 cache statistics (for monitoring / tests)."""
    return _call_mw_cached.cache_info()
