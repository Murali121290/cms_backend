"""
Shared false-positive-prevention filter for every Language-Editing
finding source (engine workbook rules, spell_check, term_matcher,
LWW-NE, basic_grammar).

What this layer CAN check — purely structural properties that no
reviewer can act on regardless of rule semantics:

    1. ``original == suggestion`` after Unicode NFC normalisation + whitespace
       trimming. Catches workbook data glitches, regex rules that matched
       without substituting, auto-generated replacements that happened to
       equal the input (e.g. a case-only rule applied to text already in
       the target case), and NFC-equivalent forms like
       ``e + U+0301`` vs the precomposed ``é`` that visually look
       identical but would otherwise ship as a diff.
    2. Inverted spans (``start > end``).
    3. Zero-width spans with a non-empty ``original`` (impossible shape —
       the surface text can't have length AND zero span width).
    4. Empty-string ``suggestion`` on a NON-advisory finding — every
       workbook rule that reaches the sanitizer produces a replacement
       string; an empty one is a bug the UI cannot render (there would
       be nothing to Accept).
    5. ``original`` or ``suggestion`` containing control characters
       (NULL, U+0000..U+001F excluding tab / newline / CR) that would
       confuse downstream DOCX writers and screen readers.

Each drop is logged at DEBUG with ``(rule_id, category, surface,
suggestion, reason)`` and, when a caller passes a ``reject_log`` list,
also pushed to that list as a :class:`RejectedFinding` so a job-level
diagnostics endpoint / test harness can see every suppression.

What this layer CANNOT check — anything that requires rule-family
semantic knowledge. Those live in the individual rule emitters:

  * Nested quotes / parens / abbreviations — the abbreviations module
    already guards ``_position_inside_parens`` and glossary paragraphs;
    the router already builds a shared ``protected_spans`` list from
    hyphen-dash + quoted-text detectors and threads it through every
    workbook.
  * Word / token boundary correctness — rules compile regex with
    ``\\b`` or the lookaround class guards documented in
    ``engine.CACHE_VERSION`` v17.
  * Grammatical / contextual suitability of the suggestion — this
    requires per-rule knowledge of what the rule is trying to say.
  * Style-profile conformance — the profile loader already filters
    which rules load per active profile, so any finding reaching the
    sanitizer is by definition profile-approved.

Keeping the shared layer strictly structural means it can run in
front of every source (engine, spell_check, term_matcher) without
risk of silencing a legitimate correction — every check here answers
the question "is there anything at all a reviewer could do with
this?", not "is this the right correction?".
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional
import logging
import re
import unicodedata

logger = logging.getLogger(__name__)


# Control characters that must never appear in a reviewable surface or
# replacement. Tab (0x09) / LF (0x0A) / CR (0x0D) are legitimate inside
# a paragraph text buffer (preformatted content, line breaks the editor
# will normalise later) so they stay out of the drop set.
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")


# Reason codes — stable strings so tests / logs / dashboards can grep
# for a specific class of drop.
REASON_IDENTITY = "identity_after_normalisation"
REASON_INVERTED_SPAN = "inverted_span"
REASON_ZERO_WIDTH_WITH_SURFACE = "zero_width_span_with_non_empty_original"
REASON_EMPTY_SUGGESTION = "empty_suggestion_on_actionable_finding"
REASON_CONTROL_CHARS = "control_characters_in_text"


@dataclass(frozen=True)
class RejectedFinding:
    """Debug record: one entry per dropped finding. Not persisted —
    intended for in-process diagnostics (test assertions, DEBUG log
    aggregation, future per-job rejection count in the analyze
    response)."""
    rule_id: str
    category: str
    original: str
    suggestion: str
    reason: str
    start: int
    end: int


def _nfc(s: str) -> str:
    """NFC-normalise so ``café`` (precomposed) and ``café`` (decomposed)
    compare equal. Cheap and idempotent; called on both sides of the
    identity check."""
    return unicodedata.normalize("NFC", s or "")


def is_identity_after_normalisation(original: str, suggestion: str) -> bool:
    """Strict identity test used by the sanitizer and exported for
    callers that want the same semantics without pulling the whole
    filter (``engine.is_identity_suggestion`` retains its existing
    looser whitespace-only comparison for backward compatibility)."""
    return _nfc(original).strip() == _nfc(suggestion).strip()


def _has_control_chars(s: str) -> bool:
    return bool(_CONTROL_CHAR_RE.search(s or ""))


def sanitize_findings(
    findings: Iterable[Any],
    *,
    is_advisory: Optional[Callable[[Any], bool]] = None,
    reject_log: Optional[list[RejectedFinding]] = None,
) -> list[Any]:
    """Drop structurally-invalid findings and return the rest.

    ``is_advisory`` receives each finding and returns True when the
    finding is intentionally a highlight (no replacement to apply —
    ``original == suggestion`` is expected). Advisory findings bypass
    the identity check AND the empty-suggestion check; every other
    check still applies because an inverted span or control char is
    always wrong.

    ``reject_log``, when supplied, receives one :class:`RejectedFinding`
    per drop so tests and QA dashboards can see every suppression.
    Independent of the DEBUG log line which always runs.
    """
    out: list[Any] = []
    for f in findings:
        rule_id = getattr(f, "rule_id", "") or ""
        category = getattr(f, "category", "") or ""
        original = getattr(f, "original", "") or ""
        suggestion = getattr(f, "suggestion", "") or ""
        start = int(getattr(f, "start", 0) or 0)
        end = int(getattr(f, "end", 0) or 0)
        advisory = bool(getattr(f, "advisory", False))
        if is_advisory is not None and not advisory:
            try:
                advisory = bool(is_advisory(f))
            except Exception:
                advisory = False

        def _drop(reason: str) -> None:
            logger.debug(
                "sanitize_findings drop rule_id=%s category=%s "
                "span=(%d,%d) original=%r suggestion=%r reason=%s",
                rule_id, category, start, end, original, suggestion, reason,
            )
            if reject_log is not None:
                reject_log.append(RejectedFinding(
                    rule_id=rule_id, category=category,
                    original=original, suggestion=suggestion,
                    reason=reason, start=start, end=end,
                ))

        # Structural checks that apply even to advisory findings —
        # a zero-width empty-paragraph highlight is legitimate, but an
        # inverted span is never valid and a control character in the
        # surface text is never valid.
        if start > end:
            _drop(REASON_INVERTED_SPAN)
            continue
        if _has_control_chars(original) or _has_control_chars(suggestion):
            _drop(REASON_CONTROL_CHARS)
            continue
        if start == end and original:
            # The surface has characters but the span declares it empty —
            # impossible shape, usually a position-translation bug.
            _drop(REASON_ZERO_WIDTH_WITH_SURFACE)
            continue

        # Advisory findings deliberately ship ``original == suggestion``
        # and sometimes an empty suggestion — skip the semantic checks.
        if advisory:
            out.append(f)
            continue

        if is_identity_after_normalisation(original, suggestion):
            _drop(REASON_IDENTITY)
            continue
        if not suggestion:
            _drop(REASON_EMPTY_SUGGESTION)
            continue

        out.append(f)
    return out
