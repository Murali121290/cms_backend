"""Project-Specific Term validation.

Every project may opt into a small per-project list of terms that the
copyeditor wants held consistent across the whole book. Variants are
kept distinct — ``A&O`` / ``A & O`` / ``A and O`` are three separate
rows that the CE toggles individually. When a preferred form is
declared, a non-preferred variant produces an actionable finding with
the preferred form as the suggestion; without a preferred form, every
matched variant stays silent for that paragraph OR surfaces as an
advisory depending on whether the configuration asks for it.

Design choices (vs. the existing ``term_matcher`` module):

  * Separate category (``project_specific``) so the UI chip and sidebar
    count stay independent of the workbook / term-list highlights.
  * No implicit synonymy. The ``term_matcher`` dedupes by span so two
    overlapping terms collapse into one highlight; here each configured
    variant stands on its own and must be independently matched. A CE
    who deselects ``A and O`` but keeps ``A&O`` only sees ``A&O``
    matches.
  * Case-sensitive match by default because punctuation / capitalisation
    IS the inconsistency we're looking for. ``A&O`` vs ``a&o`` is a
    finding. The configuration can opt a specific entry into
    case-insensitive matching via ``case_insensitive: true`` for the
    cases where capitalisation is not the concern.
  * Per-paragraph detector only. Cross-chapter aggregation is done by
    the router's new aggregation endpoint that collates persisted
    project_specific findings across every file in the project — the
    detector itself is scope-free so its output is a function of
    paragraph text + project configuration only.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Optional

from .rules import Finding

logger = logging.getLogger(__name__)


_CATEGORY = "project_specific"
_SUBCATEGORY_LABEL = "Project-Specific"
# One rule id per configured term. ``PS-001`` style so a future
# serializer that keys off ``rule_id.startswith`` can recognise the
# family without needing the module-level list.
_RULE_ID_PREFIX = "PS-"


def subcategory_for(rule_id: str) -> Optional[str]:
    """Return the sidebar/card label for a PS-* finding. Plugged into
    the language_edit router serializer alongside the other workbook
    subcategory helpers."""
    if isinstance(rule_id, str) and rule_id.startswith(_RULE_ID_PREFIX):
        return _SUBCATEGORY_LABEL
    return None


# ────────────────────────────────────────────────────────────────────
# Configuration shape (persisted in Project.file_details):
#
#   {
#     "project_specific": {
#       "enabled": true,
#       "label": "Jensen",            # display hint
#       "terms": [
#         {
#           "id": "ps-01",            # stable id for the row
#           "term": "A&O",            # surface the CE configured
#           "selected": true,         # CE toggles the row on/off
#           "case_insensitive": false,
#           "preferred": false        # true on the variant the CE
#                                     # wants everyone to converge to
#         },
#         ...
#       ]
#     }
#   }
#
# ``preferred: true`` is at MOST one row within a conceptual group;
# because the configuration doesn't carry a group concept, the
# preferred flag affects every non-preferred SELECTED term: those
# emit an actionable suggestion toward the preferred form.
# ────────────────────────────────────────────────────────────────────


def _escape_term(text: str) -> str:
    """Build a regex fragment that matches the configured term as an
    isolated token. ``\\b`` is inadequate for terms that begin or end
    with punctuation (``A&O``, ``&`` is non-word) — we use look-around
    on alphanumerics instead, same pattern ``term_matcher`` uses.
    """
    escaped = re.escape(text)
    left = r"(?<![A-Za-z0-9])" if text[:1].isalnum() else r"(?<![A-Za-z0-9])"
    right = r"(?![A-Za-z0-9])" if text[-1:].isalnum() else r"(?![A-Za-z0-9])"
    # Use the alphanumeric look-around pattern uniformly; ``\b`` is
    # fine for pure-word terms but inconsistent with the mixed-punct
    # terms so we standardise.
    return f"{left}(?:{escaped}){right}"


def compile_terms(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Build the per-term matcher table from the project config. Each
    entry carries a compiled regex (or ``None`` when the term fails to
    compile) plus the fields the detector needs at emit time.

    Returned list is in config order so findings surface deterministically
    and tests can rely on ordering."""
    out: list[dict[str, Any]] = []
    terms = (config or {}).get("terms") or []
    if not isinstance(terms, list):
        return out
    for idx, row in enumerate(terms):
        if not isinstance(row, dict):
            continue
        if row.get("selected") is False:
            continue
        surface = (row.get("term") or "").strip()
        if not surface:
            continue
        case_insensitive = bool(row.get("case_insensitive"))
        try:
            pattern = re.compile(
                _escape_term(surface),
                re.IGNORECASE if case_insensitive else 0,
            )
        except re.error as exc:
            logger.warning(
                "project_specific: term %r failed to compile: %s", surface, exc,
            )
            continue
        out.append({
            "id": row.get("id") or f"ps-{idx + 1:02d}",
            "rule_id": f"{_RULE_ID_PREFIX}{idx + 1:03d}",
            "term": surface,
            "group": (row.get("group") or "").strip() or None,
            "preferred": bool(row.get("preferred")),
            "case_insensitive": case_insensitive,
            "pattern": pattern,
        })
    return out


def preferred_by_group(compiled: list[dict[str, Any]]) -> dict[str, str]:
    """Return ``{group_key: preferred_surface}`` for every group in
    which the CE marked exactly one row preferred. Groups without a
    declared preferred form (or with multiple preferreds) stay out of
    the map, so matches in those groups remain advisory rather than
    producing a rewrite the CE didn't ask for. Terms whose ``group``
    is None stand alone and are never part of a preferred-form
    suggestion — the CE has to explicitly group variants that are
    meant to converge."""
    counts: dict[str, int] = {}
    chosen: dict[str, str] = {}
    for row in compiled:
        group = row.get("group")
        if not group or not row.get("preferred"):
            continue
        counts[group] = counts.get(group, 0) + 1
        chosen[group] = row["term"]
    return {g: s for g, s in chosen.items() if counts.get(g) == 1}


def build_document_state(config: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Pre-compute the per-project matcher once per analyze job. The
    router calls this when it builds the other document-scope states
    (``basic_grammar_state`` / ``genus_species_state`` / …) so the
    per-paragraph call doesn't recompile the regex 270 times."""
    if not config or not config.get("enabled"):
        return {"enabled": False, "compiled": [], "preferred": None}
    compiled = compile_terms(config)
    return {
        "enabled": True,
        "label": config.get("label") or "Project-Specific",
        "compiled": compiled,
        "preferred_by_group": preferred_by_group(compiled),
    }


def analyze_project_specific(
    text: str,
    *,
    document_state: Optional[dict[str, Any]] = None,
    para_idx: int = 0,
    rule_overrides: Optional[dict[str, dict[str, Any]]] = None,
    **_ignored: Any,
) -> list[Finding]:
    """Per-paragraph entry point. Returns one Finding per match of a
    selected term. When a preferred form is declared, non-preferred
    variants ship an actionable rewrite; other matches stay advisory
    (view-and-verify shape — the UI renders Case-2 with Highlight +
    Ignore). When no preferred form is declared, every match is
    advisory (the CE confirms consistency by eye).

    ``document_state`` is the dict from :func:`build_document_state`.
    When None or ``enabled=False``, the detector returns no findings
    so projects without a configuration pay nothing at runtime.

    ``rule_overrides`` honours the Scope-C per-rule disable flag.
    """
    if not text or not text.strip():
        return []
    state = document_state or {}
    if not state.get("enabled"):
        return []
    compiled = state.get("compiled") or []
    if not compiled:
        return []
    preferred_by_group_map: dict[str, str] = state.get("preferred_by_group") or {}

    def _enabled(rule_id: str) -> bool:
        if not rule_overrides:
            return True
        entry = rule_overrides.get(rule_id)
        if isinstance(entry, dict) and entry.get("enabled") is False:
            return False
        return True

    out: list[Finding] = []
    for row in compiled:
        rule_id = row["rule_id"]
        if not _enabled(rule_id):
            continue
        term_surface = row["term"]
        group = row.get("group")
        is_preferred_row = row.get("preferred")
        preferred_for_group = preferred_by_group_map.get(group) if group else None
        for m in row["pattern"].finditer(text):
            matched = m.group(0)
            if preferred_for_group and not is_preferred_row and matched != preferred_for_group:
                # Non-preferred variant in a group with a declared
                # preferred form → actionable suggestion to converge.
                suggestion = preferred_for_group
                message = (
                    f"Project-specific term — the configured preferred form "
                    f"for this group is {preferred_for_group!r}; replace "
                    f"{matched!r} for consistency."
                )
                advisory = False
                severity = "warning"
            elif preferred_for_group and is_preferred_row and matched == preferred_for_group:
                # The CE wrote the preferred form — exactly what we
                # want. Stay silent (do not flag valid occurrences).
                continue
            else:
                # Advisory: no preferred form declared for this
                # group, OR the term stands alone (no group). Flag
                # for CE review without proposing a specific rewrite.
                suggestion = matched
                message = (
                    f"Project-specific term {term_surface!r} — verify "
                    f"consistency of use across chapters."
                )
                advisory = True
                severity = "suggestion"
            out.append(Finding(
                rule_id=rule_id,
                category=_CATEGORY,
                start=m.start(),
                end=m.end(),
                original=matched,
                suggestion=suggestion,
                message=message,
                severity=severity,
                autofixable=False,
                advisory=advisory,
            ))
    return out


# ────────────────────────────────────────────────────────────────────
# Jensen default seed — the 10 terms from the business requirement.
# Kept as a module-level constant so the seed endpoint (router) and
# any migration / fixture agree on the canonical starting set.
# None of these are activated by default when a project opts in;
# the CE selects which variants to validate.
# ────────────────────────────────────────────────────────────────────
# ``group`` connects variants that are meant to converge once the CE
# marks one of them preferred. Groups left as None treat the term as
# standalone — matches stay advisory and the CE handles consistency
# manually. The three conceptual groups below come straight from the
# business brief ("A&O" family, NCLEX style, Nurse Notes family);
# standalone entries (COMPREHENSIVE PHYSICAL EXAMINATION, For each
# potential nursing intervention, Collecting) keep ``group: None``
# because the brief did NOT list sibling variants for them.
JENSEN_DEFAULT_TERMS: list[dict[str, Any]] = [
    {"id": "ps-01", "term": "A&O", "selected": True, "preferred": False, "case_insensitive": False, "group": "ao"},
    {"id": "ps-02", "term": "A & O", "selected": True, "preferred": False, "case_insensitive": False, "group": "ao"},
    {"id": "ps-03", "term": "A and O", "selected": True, "preferred": False, "case_insensitive": False, "group": "ao"},
    {"id": "ps-04", "term": "Next Generation NCLEX style questions", "selected": True, "preferred": False, "case_insensitive": False, "group": "nclex"},
    {"id": "ps-05", "term": "Next-Generation NCLEX style questions", "selected": True, "preferred": False, "case_insensitive": False, "group": "nclex"},
    {"id": "ps-06", "term": "COMPREHENSIVE PHYSICAL EXAMINATION", "selected": True, "preferred": False, "case_insensitive": False, "group": None},
    {"id": "ps-07", "term": "For each potential nursing intervention", "selected": True, "preferred": False, "case_insensitive": False, "group": None},
    {"id": "ps-08", "term": "Collecting", "selected": True, "preferred": False, "case_insensitive": False, "group": None},
    {"id": "ps-09", "term": "Nurse Notes", "selected": True, "preferred": False, "case_insensitive": False, "group": "nurse_notes"},
    {"id": "ps-10", "term": "Nurses’ Notes", "selected": True, "preferred": False, "case_insensitive": False, "group": "nurse_notes"},
]


def jensen_default_config(label: str = "Jensen") -> dict[str, Any]:
    """Return the canonical starting configuration used by the seed
    endpoint when the CE opts a Jensen project into the feature."""
    # Copy each term so callers can mutate freely without corrupting the
    # module-level constant.
    return {
        "enabled": True,
        "label": label,
        "terms": [dict(row) for row in JENSEN_DEFAULT_TERMS],
    }
