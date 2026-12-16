"""Genus-Species validation workbook runtime.

Loads ``Genus_species_database.xlsx`` (imported into the sidecar JSON
``config/profiles/genus_species.json`` by
``scripts/import_genus_species_workbook.py``) and plugs into
:func:`engine.analyze` as an additional workbook family producing
findings under the dedicated ``genus_species`` engine category.

Detection rules (every rule_id in the ``GS-*`` namespace maps to the
single sidebar subcategory ``Genus-Species``):

  * GS-001 — ``abbreviation_before_full``: an abbreviated form
    (``E. coli``) appears in the document before the full binomial has
    been introduced. If the initial maps unambiguously to a single
    known genus the suggestion is the full name; otherwise the
    finding is advisory (reviewer must decide which genus).
  * GS-002 — ``capitalization``: the species name (genus or epithet
    casing) is wrong — genus must be capitalised, epithet must be
    lowercase. Concrete rewrite is offered when the canonical form
    is unambiguous.
  * GS-003 — ``italic_violation``: real formatting check against the
    DOCX's italic run spans (fed in via ``document_state``). Fires on
    every occurrence whose text is NOT fully italicised. When the
    pre-pass could not supply italic span data the rule stays silent
    — per spec requirement #5, a GS-003 finding must correspond to a
    verifiable formatting violation, not a reminder on correctly-
    formatted text.
  * GS-004 — ``ambiguous_abbreviation``: a valid abbreviation whose
    initial is shared by multiple known genera. Flagged as advisory
    so the reviewer confirms the intended organism; no automatic
    rewrite.
  * GS-005 — ``salmonella_serovar``: a ``Salmonella <Capitalised
    word>`` pattern that does NOT match a known binomial — most
    commonly a serovar (e.g. *Salmonella* Typhi). Advisory per the
    workbook's note: serovar names follow a separate nomenclature
    convention and must be verified.

Safety invariants:

  * All findings are ``autofixable=False`` — the reviewer must
    explicitly Accept or Edit.
  * Rules that cannot be resolved into a single unambiguous rewrite
    stay ``advisory=True`` (sanitizer preserves them; UI renders as
    Case-2 highlight with Highlight + Ignore).
  * The organism list is loaded verbatim from the sidecar JSON. No
    sentence or organism is hardcoded in this module.
"""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Optional

from .rules import Finding

logger = logging.getLogger(__name__)

_CONFIG_PATH = (
    Path(__file__).parent / "config" / "profiles" / "genus_species.json"
)

# Single engine category for every GS-* finding. Mirrors the pattern
# used by the abbreviations / medical_terms workbooks — one category
# per workbook, one subcategory label for the card header.
_CATEGORY = "genus_species"
_SUBCATEGORY_LABEL = "Genus-Species"

# Rule IDs are deliberately short + stable so the ``subcategory_for``
# lookup is a cheap prefix match. Numbering mirrors the inline rule
# list in the module docstring.
_RULE_IDS = (
    "GS-001",  # abbreviation before full form
    "GS-002",  # capitalisation
    "GS-003",  # italic reminder (advisory)
    "GS-004",  # ambiguous abbreviation (advisory)
    "GS-005",  # Salmonella serovar / nomenclature review (advisory)
)


# ────────────────────────────────────────────────────────────────────
# Loading
# ────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    """Parse the sidecar JSON once per process. Returns the raw
    payload; the structured lookups below derive from it."""
    if not _CONFIG_PATH.exists():
        logger.warning(
            "genus_species: sidecar JSON missing at %s; detector will "
            "emit no findings. Run scripts/import_genus_species_workbook.py.",
            _CONFIG_PATH,
        )
        return {"organisms": [], "notes": []}
    with open(_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _organisms() -> list[dict[str, str]]:
    return list(_load().get("organisms", []))


@lru_cache(maxsize=1)
def _by_full() -> dict[str, dict[str, str]]:
    """``"escherichia coli"`` → organism row. Case-folded key so
    lookups work regardless of the manuscript's capitalisation."""
    out: dict[str, dict[str, str]] = {}
    for o in _organisms():
        key = o.get("full", "").casefold()
        if key:
            out[key] = o
    return out


@lru_cache(maxsize=1)
def _by_genus() -> dict[str, list[dict[str, str]]]:
    """``"Escherichia"`` (as-written genus) → organisms. Preserves
    casing of the canonical genus so rewrites restore it."""
    out: dict[str, list[dict[str, str]]] = {}
    for o in _organisms():
        g = o.get("genus", "")
        if g:
            out.setdefault(g, []).append(o)
    return out


@lru_cache(maxsize=1)
def _by_initial() -> dict[str, list[str]]:
    """``"E"`` → sorted unique list of known genera starting with E.
    A single-entry list means the initial is unambiguous."""
    out: dict[str, set[str]] = {}
    for o in _organisms():
        g = o.get("genus", "")
        if g:
            out.setdefault(g[:1].upper(), set()).add(g)
    return {letter: sorted(gs) for letter, gs in out.items()}


@lru_cache(maxsize=1)
def _known_binomials_lower() -> frozenset[str]:
    """Case-folded "genus species" surfaces we treat as canonical.
    Used by GS-005 to distinguish a Salmonella serovar
    ("*Salmonella* Typhi") from a known Salmonella species
    ("*Salmonella enterica*")."""
    return frozenset(
        f"{o.get('genus','')} {o.get('species','')}".casefold()
        for o in _organisms()
        if o.get('genus') and o.get('species')
    )


def clear_cache() -> None:
    """Drop every per-process cache. Called from test fixtures when a
    test monkey-patches the sidecar JSON path."""
    _load.cache_clear()
    _organisms.cache_clear()
    _by_full.cache_clear()
    _by_genus.cache_clear()
    _by_initial.cache_clear()
    _known_binomials_lower.cache_clear()


def subcategory_for(rule_id: str) -> Optional[str]:
    """Return the sidebar/card label for a GS-* finding. The
    language_edit router serializer calls this alongside
    ``basic_grammar.subcategory_for`` so a new workbook plugs in
    without touching the Finding dataclass."""
    if isinstance(rule_id, str) and rule_id.startswith("GS-"):
        return _SUBCATEGORY_LABEL
    return None


# ────────────────────────────────────────────────────────────────────
# Document-scope state (first-use tracking)
# ────────────────────────────────────────────────────────────────────
#
# A genus is "introduced" the first time its full binomial appears
# anywhere in the document. Subsequent occurrences may legitimately be
# abbreviated (``E. coli``) once the full name has been seen. The pre-
# pass walks every body paragraph in document order and records the
# earliest paragraph index where each genus's full form was seen —
# the per-paragraph analyser later uses that map to decide whether an
# abbreviation is premature.

# Shape of the state dict:
#   {
#     "first_full_use": {
#       <genus_casefolded>: {
#         "para_idx": int,
#         "start": int,          # offset within that paragraph
#         "genus": str,          # canonical genus (from the workbook)
#       },
#       ...
#     }
#   }


def _iter_full_binomials(text: str) -> Iterable[tuple[int, int, dict[str, str]]]:
    """Yield ``(start, end, organism)`` for every full-binomial match
    in ``text``. Matches are case-insensitive so a mis-cased
    ``escherichia coli`` still registers as "the genus was
    introduced" — the capitalisation rule GS-002 reports the casing
    issue separately."""
    by_full = _by_full()
    if not by_full:
        return
    # Build one regex per unique full-name once per call. Inputs are
    # trusted (workbook-authored), so re.escape handles the rare
    # special char.
    for full_key, org in by_full.items():
        # Match "Genus species" tolerating one or more spaces. Word
        # boundaries prevent partial matches inside longer words.
        pattern = r"\b" + re.escape(org["genus"]) + r"\s+" + re.escape(org["species"]) + r"\b"
        for m in re.finditer(pattern, text, re.IGNORECASE):
            yield m.start(), m.end(), org


def build_document_state(
    paragraphs: Iterable[tuple[int, str]],
    italic_spans_by_para: Optional[dict[int, list[tuple[int, int]]]] = None,
) -> dict[str, Any]:
    """Pre-compute the first paragraph + offset where each known
    full binomial appears. Called ONCE per analyze job by the router,
    then threaded per-paragraph to :func:`analyze_genus_species`.

    ``paragraphs`` matches the shape used by the rest of the pipeline
    (``[(para_idx, text), ...]``). Non-body paragraphs (headings,
    captions, tables, references, etc.) are already filtered by the
    router before this is called.

    ``italic_spans_by_para`` maps paragraph index → list of italic
    ``(start, end)`` character ranges, produced by
    :func:`docx_io.build_italic_spans_by_para`. When None the italic
    check is disabled — GS-003 will stay silent (no reminder on
    correctly-formatted text) rather than guess. This is the key
    requirement: a GS-003 finding must correspond to a real formatting
    violation, not a reminder.
    """
    first_full_use: dict[str, dict[str, Any]] = {}
    for pi, text in paragraphs:
        if not text:
            continue
        for start, _end, org in _iter_full_binomials(text):
            key = org["genus"].casefold()
            prior = first_full_use.get(key)
            if prior is None or (pi, start) < (prior["para_idx"], prior["start"]):
                first_full_use[key] = {
                    "para_idx": pi,
                    "start": start,
                    "genus": org["genus"],
                }
    return {
        "first_full_use": first_full_use,
        "italic_spans_by_para": italic_spans_by_para or {},
    }


def _any_overlap(
    spans: list[tuple[int, int]],
    start: int,
    end: int,
) -> bool:
    """True when any range in ``spans`` overlaps ``[start, end)``.
    Used by GS-003 to decide whether the binomial span contains at
    least one character that is explicitly formatted non-italic — the
    one condition under which the detector fires."""
    if not spans:
        return False
    for s, e in spans:
        if s < end and e > start:
            return True
    return False


# ────────────────────────────────────────────────────────────────────
# Per-paragraph detectors
# ────────────────────────────────────────────────────────────────────

# Initial-plus-period abbreviation of a genus: ``E. coli``,
# ``S. aureus``, ``C. albicans``. The species epithet is captured in
# group 3 so we can validate it against the workbook. Case of the
# epithet is lower in canonical form; a title-case or ALL-CAPS epithet
# is treated as a casing issue (handled by GS-002, not here).
_ABBREV_RE = re.compile(
    r"\b([A-Z])(\.)\s*([a-z][a-z-]{2,})\b"
)

# Word-level scanner for the capitalisation check. ``re.finditer`` with
# a two-word regex consumes the first token and misses overlapping
# pairs (``and Candida Albicans`` → only ``and Candida`` matches and
# ``Candida Albicans`` is never seen). Instead we collect every
# single-token span and slide a 2-token window across them — every
# consecutive pair is checked exactly once.
_WORD_RE = re.compile(r"\b[A-Za-z][A-Za-z]{2,}\b")

# Salmonella + Capitalised-second-word that is NOT one of the known
# binomials (``Salmonella enterica`` / ``Salmonella bongori`` /
# ``Salmonella typhi``). A capital on the second word is the shape of
# a serovar name (``Salmonella Typhi`` / ``Salmonella Typhimurium``).
_SALMONELLA_RE = re.compile(r"\bSalmonella\s+([A-Z][a-z]{2,})\b")


def _finding(
    rule_id: str,
    *,
    start: int,
    end: int,
    original: str,
    suggestion: str,
    message: str,
    severity: str = "warning",
    advisory: bool = False,
) -> Finding:
    return Finding(
        rule_id=rule_id,
        category=_CATEGORY,
        start=start,
        end=end,
        original=original,
        suggestion=suggestion,
        message=message,
        severity=severity,
        autofixable=False,  # Never auto-apply (requirement #7 of the spec).
        advisory=advisory,
    )


def _emit_capitalization(text: str) -> list[Finding]:
    """GS-002: find (genus, species) pairs that match a known binomial
    but mis-case the genus (``escherichia coli``), the epithet
    (``Escherichia Coli``), or both (``ESCHERICHIA COLI``). Suggest
    the canonical ``Escherichia coli``.

    Uses a token-window scanner so overlapping candidates are not
    lost (a naive two-word regex would consume ``and Candida`` and
    never see ``Candida Albicans``)."""
    out: list[Finding] = []
    by_full = _by_full()
    words = [(m.group(0), m.start(), m.end()) for m in _WORD_RE.finditer(text)]
    seen: set[tuple[int, int]] = set()
    for i in range(len(words) - 1):
        w1, s1, e1 = words[i]
        w2, s2, e2 = words[i + 1]
        # Only accept pairs with pure whitespace between them — a
        # comma or other punctuation means the two tokens are not a
        # candidate binomial.
        if text[e1:s2].strip() != "":
            continue
        surface = f"{w1} {w2}"
        canonical = by_full.get(surface.casefold())
        if canonical is None:
            continue
        correct = f"{canonical['genus']} {canonical['species']}"
        if surface == correct:
            continue  # Already correctly cased — nothing to flag.
        span = (s1, e2)
        if span in seen:
            continue
        seen.add(span)
        out.append(_finding(
            "GS-002",
            start=s1, end=e2,
            original=surface,
            suggestion=correct,
            message=(
                "Genus and species capitalisation: the genus must start "
                "with a capital letter and the specific epithet must be "
                "lowercase."
            ),
            severity="warning",
        ))
    return out


def _emit_abbreviation_findings(
    text: str,
    *,
    para_idx: int,
    document_state: dict[str, Any],
) -> list[Finding]:
    """GS-001 (abbreviation before full) and GS-004 (ambiguous
    abbreviation). Walks every ``X. species`` surface and decides
    which (if any) rule fires.

    Precedence:
      * If the matched epithet is NOT a known species — do not flag
        (it's probably a mid-sentence initial like "J. Smith" or
        "N. America", not a genus abbreviation).
      * If the initial is unambiguous (one known genus starts with
        that letter AND has this epithet as a species) AND the full
        form has NOT been introduced earlier in the document →
        GS-001 with a concrete expansion suggestion.
      * If the initial is unambiguous and the full form HAS been
        introduced earlier → no finding (valid subsequent abbrev).
      * If multiple known genera start with the initial → GS-004
        advisory (ambiguous).
    """
    out: list[Finding] = []
    first_use = (document_state or {}).get("first_full_use") or {}
    by_initial = _by_initial()
    by_genus = _by_genus()
    for m in _ABBREV_RE.finditer(text):
        initial = m.group(1).upper()
        epithet = m.group(3).lower()
        candidates = by_initial.get(initial) or []
        # Keep only candidate genera that actually have this species
        # in the workbook. "A. pizza" would have initial A but no
        # matching species → skip.
        matching_genera = [
            g for g in candidates
            if any(o["species"].casefold() == epithet for o in by_genus.get(g, []))
        ]
        if not matching_genera:
            continue  # Not a known organism; stay silent.
        if len(matching_genera) == 1:
            genus = matching_genera[0]
            canonical_full = (
                f"{genus} "
                + next(
                    o["species"] for o in by_genus[genus]
                    if o["species"].casefold() == epithet
                )
            )
            prior = first_use.get(genus.casefold())
            introduced_before = (
                prior is not None
                and (prior["para_idx"], prior["start"]) < (para_idx, m.start())
            )
            if introduced_before:
                continue  # Valid subsequent abbreviation.
            out.append(_finding(
                "GS-001",
                start=m.start(), end=m.end(),
                original=m.group(0),
                suggestion=canonical_full,
                message=(
                    f"Spell out the genus on first mention: "
                    f"{canonical_full!r}. The abbreviation may be used "
                    f"after the full name has been introduced."
                ),
                severity="warning",
            ))
        else:
            # Ambiguous: multiple known genera share this initial.
            # Do NOT propose a rewrite; the reviewer must pick.
            out.append(_finding(
                "GS-004",
                start=m.start(), end=m.end(),
                original=m.group(0),
                suggestion=m.group(0),
                message=(
                    "Ambiguous genus abbreviation — multiple known "
                    f"genera start with {initial!r}: "
                    + ", ".join(matching_genera)
                    + ". Retain the full genus name or follow the "
                    "journal's preferred abbreviation."
                ),
                severity="suggestion",
                advisory=True,
            ))
    return out


def _emit_italic_violations(
    text: str,
    *,
    para_idx: int,
    document_state: dict[str, Any],
) -> list[Finding]:
    """GS-003: fire ONLY when a known binomial's text is KNOWN to be
    non-italic — i.e. at least one character in the span is covered
    by an explicitly-non-italic run (``run.italic is False``).

    Strict rule from the user: "if the scientific name is already
    correct, do not generate a finding". Inherited italic
    (``run.italic is None``, which is the default for runs whose
    italic state comes from the paragraph or character style — very
    common in scientific publishing where journals apply a species
    style) is treated as POSSIBLY italic and DOES NOT fire the
    detector. A finding here would be a false positive on text the
    reviewer formatted correctly via styles.

    The finding ships ``suggestion == original`` — character content
    doesn't change, only formatting. The router's
    ``export_redlined_docx`` detects (rule_id='GS-003' AND
    suggestion==original) and routes through
    ``docx_io.apply_italic_tracked_change`` which wraps the span in
    a w:del + w:ins pair whose inserted run's rPr carries ``w:i`` +
    ``w:iCs`` — real Word italic formatting with no character
    changes, so the published DOCX never contains stray asterisks or
    markdown markers.

    ``advisory=False`` so the UI renders Case-1 (Accept, Edit,
    Highlight, Ignore). Accept triggers the italic-tracked-change on
    export; Reject leaves the paragraph untouched."""
    italic_map = (document_state or {}).get("italic_spans_by_para") or {}
    if not italic_map:
        return []  # No formatting information → no formatting findings.
    para_entry = italic_map.get(para_idx) or {}
    not_italic = para_entry.get("not_italic") or []
    if not not_italic:
        return []  # No character is explicitly non-italic → nothing to flag.
    out: list[Finding] = []
    for start, end, _org in _iter_full_binomials(text):
        # Fire only when some character of the binomial span is
        # EXPLICITLY formatted non-italic. Inherited / unset italic
        # (run.italic is None) does not count — we cannot distinguish
        # "style sets italic" from "truly non-italic" without
        # walking the style chain, and the user requires we
        # suppress rather than guess.
        if not _any_overlap(not_italic, start, end):
            continue
        surface = text[start:end]
        out.append(_finding(
            "GS-003",
            start=start, end=end,
            original=surface,
            suggestion=surface,
            message=(
                "The genus and species are not italicised. Accept to "
                "apply italic formatting to this span — both parts of "
                "a binomial name take italics."
            ),
            severity="warning",
            advisory=False,
        ))
    return out


def _emit_salmonella_serovars(text: str) -> list[Finding]:
    """GS-005: surface any ``Salmonella <Capitalised word>`` span
    that does NOT match a known Salmonella binomial. Advisory per
    the workbook's Copyediting note on Salmonella serovar
    formatting — the reviewer confirms the serovar is typeset
    correctly for the active journal style."""
    out: list[Finding] = []
    known = _known_binomials_lower()
    for m in _SALMONELLA_RE.finditer(text):
        second = m.group(1)
        if f"Salmonella {second}".casefold() in known:
            continue  # It IS a known Salmonella species (e.g. 'bongori').
        out.append(_finding(
            "GS-005",
            start=m.start(), end=m.end(),
            original=m.group(0),
            suggestion=m.group(0),
            message=(
                "Salmonella serovar / nomenclature — verify the "
                "formatting (serovar names follow a separate "
                "convention and are not italicised like a species "
                "epithet). Confirm against the active journal style."
            ),
            severity="suggestion",
            advisory=True,
        ))
    return out


def analyze_genus_species(
    text: str,
    *,
    document_state: Optional[dict[str, Any]] = None,
    para_idx: int = 0,
    rule_overrides: Optional[dict[str, dict[str, Any]]] = None,
    **_ignored: Any,
) -> list[Finding]:
    """Per-paragraph entry point. Returns Finding objects for every
    GS rule that fires in ``text``. ``document_state`` is the dict
    from :func:`build_document_state`; when None the first-use
    detectors silently do nothing (all other rules still run).

    ``rule_overrides`` honours the Scope-C per-rule disable flag used
    by the router. Extra keyword arguments are swallowed so the engine
    can thread its canonical kwarg set without this module needing to
    know every one of them.
    """
    if not text or not text.strip():
        return []
    state = document_state or {"first_full_use": {}}

    def _enabled(rule_id: str) -> bool:
        if not rule_overrides:
            return True
        entry = rule_overrides.get(rule_id)
        if isinstance(entry, dict) and entry.get("enabled") is False:
            return False
        return True

    out: list[Finding] = []
    if _enabled("GS-002"):
        out.extend(_emit_capitalization(text))
    if _enabled("GS-001") or _enabled("GS-004"):
        # Both rules share the same scanner; the emitter self-gates
        # per rule_id inside.
        raw = _emit_abbreviation_findings(
            text, para_idx=para_idx, document_state=state,
        )
        out.extend(f for f in raw if _enabled(f.rule_id))
    if _enabled("GS-003"):
        out.extend(_emit_italic_violations(
            text, para_idx=para_idx, document_state=state,
        ))
    if _enabled("GS-005"):
        out.extend(_emit_salmonella_serovars(text))
    return out


def runtime_summary() -> dict[str, Any]:
    """Diagnostic snapshot for tests and the admin rule viewer."""
    organisms = _organisms()
    groups: dict[str, int] = {}
    for o in organisms:
        groups[o.get("group", "")] = groups.get(o.get("group", ""), 0) + 1
    return {
        "total_organisms": len(organisms),
        "groups": groups,
        "rule_ids": list(_RULE_IDS),
        "distinct_genera": len({o.get("genus", "") for o in organisms if o.get("genus")}),
    }
