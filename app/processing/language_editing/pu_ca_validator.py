"""Shared false-positive gate for the Punctuation (PU-*) and
Capitalization (CA-*) finding families.

The generic ``finding_sanitizer`` drops non-advisory identity findings
but intentionally preserves ADVISORY identity findings because other
categories (term highlights, max-sentence-length, passive voice) rely
on that behaviour for informational UX. PU/CA however has no useful
"here's a highlight, decide for yourself" semantics: an advisory
identity on a single punctuation character surfaces as
``PU-017 | ( | Ignore`` in the UI — nothing for the reviewer to
Accept or Edit. That's the exact field-reported failure mode this
gate is written to prevent.

What the gate rejects (any ONE of these is a drop):

  * ``original`` and ``suggestion`` are identical after Unicode NFC
    normalisation + whitespace trim. A rule that can't propose a
    concrete change produces no reviewable output; the correct answer
    is for the detector to stay silent rather than emit a no-op.
  * ``suggestion`` is empty — identical in effect to the above and
    covered separately because callers sometimes fail to fill in
    ``suggestion`` for advisory rows.
  * The paragraph slice at the declared span doesn't match
    ``original`` — the position translator in the emitter mis-mapped
    offsets, so the finding will highlight the wrong characters even
    if the rule logic was right.
  * Zero-width span with non-empty ``original`` — impossible shape,
    caught structurally.

What the gate PRESERVES (so legitimate rules keep working per the
user's "do not broadly disable existing rules" guardrail):

  * Any finding with a genuine concrete rewrite (original != suggestion).
    PU-010 quote-punct-US, CA-005 case-only fixes, workbook-sourced
    comma-splice replacements, every capitalisation correction — all
    carry a real delta and flow through untouched.
  * Advisory flags themselves are not inspected directly. The gate
    applies to every PU/CA finding regardless of ``advisory=True`` —
    if the row has a real rewrite it passes, and if it doesn't it
    never had anything the UI could show anyway.

The gate is category-scoped on ``rule_id`` prefix (``PU-`` or ``CA-``)
so it never touches another workbook's findings. Callers from
``engine.analyze`` and ``language_edit`` router re-use the same
function so the behaviour is uniform across analyze paths.
"""
from __future__ import annotations

import logging
from typing import Any, Iterable, Optional

from .finding_sanitizer import (
    RejectedFinding,
    is_identity_after_normalisation,
)

logger = logging.getLogger(__name__)


# Reason codes — stable strings so dashboards and tests can grep for a
# specific suppression class.
REASON_PU_CA_IDENTITY = "pu_ca_identity_suggestion"
REASON_PU_CA_EMPTY_SUGGESTION = "pu_ca_empty_suggestion"
REASON_PU_CA_SPAN_TEXT_MISMATCH = "pu_ca_span_text_mismatch"
REASON_PU_CA_ZERO_WIDTH = "pu_ca_zero_width_with_original"


def _is_pu_ca(rule_id: str) -> bool:
    """True when the rule_id belongs to the Punctuation or
    Capitalization families this gate governs."""
    return rule_id.startswith("PU-") or rule_id.startswith("CA-")


def validate_pu_ca_findings(
    findings: Iterable[Any],
    text: str,
    *,
    reject_log: Optional[list[RejectedFinding]] = None,
) -> list[Any]:
    """Return the subset of ``findings`` that pass the PU/CA emit-time
    gate. Non-PU/CA findings pass through untouched so the gate can be
    invoked once over the full engine output.

    ``text`` is the paragraph buffer the detectors ran against. Used
    to verify that each PU/CA finding's declared span actually matches
    the claimed ``original`` surface — a divergence means the emitter
    produced an off-by-N span and the finding would highlight wrong
    characters in the UI.
    """
    out: list[Any] = []
    for f in findings:
        rule_id = (getattr(f, "rule_id", "") or "")
        if not _is_pu_ca(rule_id):
            out.append(f)
            continue

        original = getattr(f, "original", "") or ""
        suggestion = getattr(f, "suggestion", "") or ""
        start = int(getattr(f, "start", 0) or 0)
        end = int(getattr(f, "end", 0) or 0)
        category = getattr(f, "category", "") or ""

        def _drop(reason: str) -> None:
            logger.debug(
                "pu_ca_validator drop rule_id=%s category=%s "
                "span=(%d,%d) original=%r suggestion=%r reason=%s",
                rule_id, category, start, end, original, suggestion, reason,
            )
            if reject_log is not None:
                reject_log.append(RejectedFinding(
                    rule_id=rule_id, category=category,
                    original=original, suggestion=suggestion,
                    reason=reason, start=start, end=end,
                ))

        # Structural — a span with text but zero width is impossible
        # and would highlight nothing in the UI.
        if start == end and original:
            _drop(REASON_PU_CA_ZERO_WIDTH)
            continue

        # Position correctness — if the detector declares the finding
        # covers text[start:end] = original but the paragraph buffer
        # at those offsets reads something else, the span is wrong and
        # the UI would highlight unrelated characters.
        if 0 <= start < end <= len(text):
            if text[start:end] != original:
                _drop(REASON_PU_CA_SPAN_TEXT_MISMATCH)
                continue

        # Identity — the whole point of the gate. PU/CA findings with
        # ``original == suggestion`` carry no reviewable action; the
        # detector should have stayed silent.
        if is_identity_after_normalisation(original, suggestion):
            _drop(REASON_PU_CA_IDENTITY)
            continue

        if not suggestion:
            _drop(REASON_PU_CA_EMPTY_SUGGESTION)
            continue

        out.append(f)
    return out
