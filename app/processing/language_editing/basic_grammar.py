"""Basic Grammar & Punctuation workbook runtime.

Loads the 420-rule ``Basic_Grammar_Rules_CE_Tool.xlsx`` sidecar
(``config/profiles/basic_grammar_rules.json``) and plugs into
:func:`engine.analyze` as the seventh workbook family (after
hyphen_dash, abbreviations, medical_terms, uk_us_spelling, lww_ne,
and the existing profile rules).

Shape mirrors ``lww_ne.py``:
  * ``clear_cache()`` for test fixtures to reset per-process LRU caches.
  * ``_load()`` returns the parsed JSON with ``@lru_cache(maxsize=1)``.
  * ``build_document_state(paragraphs)`` runs ONCE per analyze job and
    returns the counters the document-scope detectors need
    (GK-001/002/003). Analogous to ``abbreviations.build_document_state``.
  * ``analyze_basic_grammar(text, …)`` runs per paragraph and returns
    :class:`Finding` objects.

Rule execution mapping (ratified in the inspection report):

| Workbook status | Count | Handling |
|---|---|---|
| READY_REGEX | 337 | Guard-aware executor (⟂ split, ``CS:`` prefix). |
| READY_RULE_BASED (reused) | 4 | GK-004→SL001, AR-001→GP006, PU-007→GP005, CA-001→SL003 — skipped here; existing engine code handles them. |
| READY_RULE_BASED (new) | 6 | GV-005 irregular_participle, PU-010 quote_punct_us, PU-017 unbalanced_brackets, GK-001/002/003 doc-scope consistency. |
| READY_RULE_BASED (ship disabled) | 2 | PU-011 comma_splice, CA-011 binomial_case — kept inert pending parser / lexicon. |
| REQUIRES_POS_TAGGING / PARSING / CONTEXT | 59 | Not executed; registered in JSON for the rule viewer only. |
| MANUAL_REVIEW | 12 | Not executed; registered for the rule viewer only. |

Safety invariants preserved verbatim from the README:
  * Nothing in the workbook has ``validation_status=verified`` — so
    every suggestion is a SUGGESTION (never auto-applied) regardless of
    ``recommended_action=AUTO_FIX``.
  * ``style_dependency ∈ {'US only', 'UK only', 'House style'}`` gates
    execution on the project's ``document_variant`` / house-style flag.
  * Scope-C overrides apply per workbook rule_id (``rule_overrides``).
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

_CONFIG_PATH = Path(__file__).parent / "config" / "profiles" / "basic_grammar_rules.json"

# Primary-category → engine Finding.category. Each workbook sheet feeds
# exactly one engine category (so the frontend's existing chip renderer
# picks the finding up without knowing about the workbook's internal
# sheet structure).
_SHEET_TO_CATEGORY: dict[str, str] = {
    "Grammar_Rules": "grammar",
    "Article_Usage": "grammar",
    "Subject_Verb_Agreement": "grammar",
    "Common_Misuse": "grammar",
    "Word_Phrase_Choice": "grammar",
    "Sentence_Structure": "grammar",
    "Punctuation_Capitalization": "sentence",  # routed to the existing "Punctuation and Capitalization" chip
}

# Workbook sheet → human-readable label for the finding card header.
# The engine category keeps grammar / sentence findings grouped under
# the existing sidebar chips (per spec §4); this label replaces the
# generic 'Grammar' / 'Sentence' text on the card itself so a reviewer
# can see at a glance which workbook section a finding came from.
_SHEET_TO_LABEL: dict[str, str] = {
    "Grammar_Rules": "Basic Grammar",
    "Article_Usage": "Article Usage",
    "Subject_Verb_Agreement": "Subject-Verb Agreement",
    "Common_Misuse": "Common Misuse",
    "Word_Phrase_Choice": "Word/Phrase Choice",
    "Sentence_Structure": "Sentence Structure",
    "Punctuation_Capitalization": "Punctuation and Capitalization",
}

# Workbook rules whose behaviour is already covered by an existing
# engine rule. Executing them again would double-fire on the same span.
# ``resolve_overlaps`` would then arbitrarily pick one, hiding the
# other from the user — not a visible bug but wasted work.
_REUSED_RULE_IDS: frozenset[str] = frozenset({"GK-004", "AR-001", "PU-007", "CA-001"})

# READY_RULE_BASED rules that don't have an engine detector yet. Kept
# in the JSON for discoverability; the executor skips them. Each ID
# listed here needs a resource the workbook does not ship:
#   * PU-011 — a clause-boundary parser (comma splice)
#   * CA-011 — a genus/species lexicon (binomial case)
#   * GK-001 — a consistency-pairs dictionary (email/e-mail, website/
#     web site, …). The workbook's example gives the shape of the
#     rule but ships no pair list; approximating with a hardcoded
#     dictionary would "invent a dictionary" per the user spec and
#     overlap the UK/US spelling workbook's -ise/-ize territory.
_SHIP_DISABLED_RULE_IDS: frozenset[str] = frozenset({"PU-011", "CA-011", "GK-001"})

# Guard separator defined in the workbook's Data_Dictionary. Patterns
# look like ``main ⟂ guard_before ⟂ guard_after`` (max 3 parts). Guards
# are regex fragments that must NOT match or the main match is skipped:
#   * ``guard_before`` tests the 40 chars immediately before the match.
#   * ``guard_after`` tests the text immediately after the match.
_GUARD_SEP = "⟂"
_GUARD_WINDOW = 40  # chars before/after fed to each guard


# ────────────────────────────────────────────────────────────────────
# Loading + caching
# ────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    """Parse the sidecar JSON once per process."""
    with open(_CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _compiled_rules() -> list[dict[str, Any]]:
    """Return the subset of rules the executor actually runs, with
    their patterns pre-compiled. Rules that are reused, ship-disabled,
    or need tagging/parsing/context are filtered out."""
    out: list[dict[str, Any]] = []
    for raw in _load().get("rules", []):
        rid = raw.get("rule_id") or ""
        status = raw.get("implementation_status") or ""
        sheet = raw.get("worksheet") or ""
        if rid in _REUSED_RULE_IDS or rid in _SHIP_DISABLED_RULE_IDS:
            continue
        if status not in ("READY_REGEX", "READY_RULE_BASED"):
            continue
        category = _SHEET_TO_CATEGORY.get(sheet, "grammar")
        detector_id = raw.get("detector_id") or ""
        pattern = raw.get("detection_pattern") or ""
        compiled: dict[str, Any] = {
            **raw,
            "_category": category,
            "_detector_id": detector_id,
        }
        if status == "READY_REGEX" and pattern:
            try:
                compiled["_compiled"] = _compile_guarded(pattern)
            except re.error as exc:
                # Don't let one bad pattern silence the whole workbook.
                logger.warning(
                    "basic_grammar: skipping %s — pattern compile error: %s",
                    rid, exc,
                )
                continue
        out.append(compiled)
    return out


@lru_cache(maxsize=1)
def _rule_id_to_worksheet() -> dict[str, str]:
    """Rule ID → source worksheet name. Covers all 420 rules (not just
    the executable subset) so the GET /findings serializer can surface
    the right source label even for persisted findings whose rule has
    since been reused or disabled."""
    return {
        r["rule_id"]: r.get("worksheet") or ""
        for r in _load().get("rules", [])
        if r.get("rule_id")
    }


def subcategory_for(rule_id: str) -> Optional[str]:
    """Return the human-readable source label for a finding's rule_id,
    or None when the rule_id is not a Basic Grammar workbook rule.

    Used by the GET /findings serializer so a workbook finding's card
    header shows ``Article Usage`` / ``Subject-Verb Agreement`` /
    ``Punctuation and Capitalization`` / etc. instead of the generic
    engine category. Non-workbook findings (profile rules, hyphen_dash,
    abbreviations, medical_terms, uk_us_spelling, lww_ne, spell_check,
    term_matcher) return None → the frontend falls back to its existing
    ``displayCategory`` derivation.

    Lookup is a pure rule-ID → sheet-label mapping. Case-sensitive,
    exact match. Returns None for rule IDs that don't appear in the
    workbook (including legacy rule IDs from previous CACHE_VERSION
    jobs and future rules not yet imported)."""
    if not rule_id:
        return None
    sheet = _rule_id_to_worksheet().get(rule_id)
    if not sheet:
        return None
    return _SHEET_TO_LABEL.get(sheet)


@lru_cache(maxsize=1)
def _rule_metadata_by_id() -> dict[str, dict[str, str]]:
    """Rule ID → metadata dict from the workbook. Each entry carries
    the workbook's ``rule_subcategory`` and ``explanation`` columns so
    the GET /findings serializer can surface them as the editorial
    hint the reviewer sees under the suggestion.

    Keys populated when present: ``rule_subcategory``, ``explanation``,
    ``rule_name``, ``corrected_example``.
    """
    out: dict[str, dict[str, str]] = {}
    for r in _load().get("rules", []):
        rid = r.get("rule_id")
        if not rid:
            continue
        entry: dict[str, str] = {}
        for key in ("rule_subcategory", "explanation", "rule_name",
                    "corrected_example", "incorrect_example"):
            v = r.get(key)
            if v:
                entry[key] = str(v)
        if entry:
            out[rid] = entry
    return out


def rule_subcategory_for(rule_id: str) -> Optional[str]:
    """Return the workbook ``rule_subcategory`` column value for a
    finding's rule_id (e.g. ``wordiness`` / ``informal expression`` /
    ``intensifier or filler`` / ``vague word`` / ``redundancy`` /
    ``collocation`` / ``inclusive wording`` / ``jargon`` /
    ``nominalization``). None when the rule_id isn't a workbook rule
    or the sheet row leaves the column blank.

    Used alongside :func:`rule_editorial_hint_for` so the Word/Phrase
    Choice cards can show a fine-grained subcategory chip on findings
    where the workbook has no concrete replacement (``very``,
    ``totally``, ``gonna``, …). Purely data-driven — every
    subcategory value comes from the imported workbook column; no
    hardcoded list."""
    if not rule_id:
        return None
    meta = _rule_metadata_by_id().get(rule_id) or {}
    v = meta.get("rule_subcategory")
    return v.strip() if isinstance(v, str) and v.strip() else None


def rule_editorial_hint_for(rule_id: str) -> Optional[str]:
    """Return a short editorial hint built from the workbook's
    ``explanation`` column (falling back to ``rule_name``). Shown under
    a Word/Phrase Choice finding card so the reviewer understands the
    intent of a rule that doesn't carry a direct replacement.

    The workbook's explanation column is already written in a
    reviewer-friendly voice (``An intensifier adds little; a precise
    word or a number is better.``), so we pass it through unchanged —
    no hardcoded rewrite."""
    if not rule_id:
        return None
    meta = _rule_metadata_by_id().get(rule_id) or {}
    hint = meta.get("explanation") or meta.get("rule_name") or ""
    hint = hint.strip() if isinstance(hint, str) else ""
    return hint or None


def clear_cache() -> None:
    """Drop the per-process caches. Called from test fixtures so a test
    that monkey-patches the sidecar JSON path sees the new content on
    the next call."""
    _load.cache_clear()
    _compiled_rules.cache_clear()
    _rule_id_to_worksheet.cache_clear()
    _rule_metadata_by_id.cache_clear()


# ────────────────────────────────────────────────────────────────────
# Guard-aware pattern compilation
# ────────────────────────────────────────────────────────────────────

def _compile_guarded(pattern: str) -> dict[str, Any]:
    """Split a workbook pattern on ``⟂`` into main/guard_before/
    guard_after and compile each part. Honour the ``CS:`` case-
    sensitive prefix on the main pattern.

    Returned dict:
      ``main``          — compiled re.Pattern
      ``guard_before``  — compiled re.Pattern or None
      ``guard_after``   — compiled re.Pattern or None
    """
    parts = pattern.split(_GUARD_SEP)
    # Normalise to exactly 3 parts (fill with empty strings).
    main_pat = parts[0].strip() if parts else ""
    guard_before = parts[1].strip() if len(parts) > 1 else ""
    guard_after = parts[2].strip() if len(parts) > 2 else ""

    cs = False
    if main_pat.startswith("CS:"):
        cs = True
        main_pat = main_pat[3:]

    flags = 0 if cs else re.IGNORECASE
    return {
        "main": re.compile(main_pat, flags),
        "guard_before": re.compile(guard_before, flags) if guard_before else None,
        "guard_after": re.compile(guard_after, flags) if guard_after else None,
    }


def _guards_block(compiled: dict[str, Any], text: str, start: int, end: int) -> bool:
    """True when either guard matches, which means the caller must
    skip this hit."""
    gb = compiled.get("guard_before")
    ga = compiled.get("guard_after")
    if gb is not None:
        window_start = max(0, start - _GUARD_WINDOW)
        if gb.search(text[window_start:start]):
            return True
    if ga is not None:
        if ga.match(text[end:]):
            return True
    return False


# ────────────────────────────────────────────────────────────────────
# Rule-level helpers
# ────────────────────────────────────────────────────────────────────

def _rule_disabled_by_override(rule_id: str, rule_overrides: Optional[dict]) -> bool:
    if not rule_overrides:
        return False
    entry = rule_overrides.get(rule_id)
    if isinstance(entry, dict) and entry.get("enabled") is False:
        return True
    return False


def _style_dependency_matches(dep: Any, document_variant: str) -> bool:
    """Gate style-dependent rules on the project's document_variant.

    Workbook values seen:
      * 'No' / 'None'       — always runs
      * 'US only'           — runs when document_variant starts with 'en-US'
      * 'UK only'           — runs when document_variant starts with 'en-GB'
      * 'House style'       — runs by default; projects suppress individual
                              rules through ``rule_overrides[rule_id]``

    ``House style`` originally returned ``False`` with a comment claiming
    "needs explicit opt-in" — but no opt-in path ever existed, so the
    workbook's SV-003 (``data is``), PU-013 (comma after ``e.g.``),
    PU-016 (colon interrupting a clause), CA-007 (ALL-CAPS runs) and
    AR-014 (US agency after preposition) were silenced in every project.
    They are standard language conventions, not optional stylistic
    choices; shipping them off by default was a bug, not a policy.
    """
    if not dep:
        return True
    d = str(dep).strip().lower()
    if d in ("", "no", "none", "house style"):
        return True
    if d.startswith("us only"):
        return document_variant.startswith("en-US")
    if d.startswith("uk only"):
        return document_variant.startswith("en-GB")
    # Unknown value → run. Logged once for visibility.
    logger.debug("basic_grammar: unrecognised style_dependency %r — defaulting to on", dep)
    return True


def _severity(raw: Any) -> str:
    v = str(raw or "").strip().lower()
    if v in ("high", "error"):
        return "error"
    if v in ("medium", "warning"):
        return "warning"
    if v in ("low", "suggestion"):
        return "suggestion"
    return "warning"


def _editor_message(rule: dict[str, Any]) -> str:
    msg = rule.get("editor_message") or rule.get("rule_name") or rule.get("rule_description") or ""
    return str(msg).strip() or "Basic grammar / punctuation finding."


"""Leading case-transform sentinels used in the Basic Grammar workbook.

These Unicode arrow glyphs are INTERNAL FORMATTING MARKERS authored into
the ``replacement`` column — NOT literal characters that should ever
reach a reviewer's suggestion field or the document. Convention:

  ``⇧\\1``  — apply sentence-initial capitalisation to the expanded body
              (CA-003 month names, CA-004 nationalities, WC-012/013
              sentence-start fixes after wordiness deletion).
  ``⇪\\1``  — apply UPPERCASE to the expanded body (CA-005 well-known
              acronyms: ``Hiv`` → ``HIV``).
  ``⇩\\1``  — apply lowercase to the expanded body (CA-006 common nouns
              mis-capitalised mid-sentence).

Field bug that motivated this: the sentinel was never interpreted by
``_apply_replacement``, so CA-005 shipped ``⇪Hiv`` as the suggestion
and Accept pasted the literal ``⇪`` glyph into the document.
"""
_CASE_TRANSFORM_SENTINELS: dict[str, Any] = {
    "⇧": lambda s: s[:1].upper() + s[1:] if s else s,
    "⇪": str.upper,
    "⇩": str.lower,
}


def _apply_replacement(replacement: Any, match: re.Match) -> str:
    """Workbook replacement semantics:
      * empty / None    — no textual suggestion (use original)
      * '∅'             — delete the match (replacement = '')
      * leading ⇧/⇪/⇩  — strip the sentinel, expand the remaining
                          template, then apply the corresponding case
                          transform to the whole expanded result. See
                          ``_CASE_TRANSFORM_SENTINELS`` for the full
                          sentinel inventory.
      * any other       — re.Match.expand() template with \\1, \\2 refs
    """
    if replacement is None:
        return match.group(0)
    s = str(replacement)
    if not s:
        return match.group(0)
    if s.strip() == "∅":
        return ""
    transform = None
    if s[0] in _CASE_TRANSFORM_SENTINELS:
        transform = _CASE_TRANSFORM_SENTINELS[s[0]]
        s = s[1:]
    try:
        expanded = match.expand(s)
    except (re.error, IndexError):
        return match.group(0)
    return transform(expanded) if transform is not None else expanded


# ────────────────────────────────────────────────────────────────────
# Rule-based (non-regex) detectors
# ────────────────────────────────────────────────────────────────────

# Irregular past-participle pairs the engine checks after have/has/had.
# Author can safely say "I have run" (past participle) but not "I have
# ran" (past simple). Tight list — no slang / dialect forms.
_IRREGULAR_PAST_TO_PARTICIPLE: dict[str, str] = {
    "ran": "run", "began": "begun", "came": "come", "did": "done",
    "drank": "drunk", "drove": "driven", "ate": "eaten", "fell": "fallen",
    "flew": "flown", "froze": "frozen", "gave": "given", "grew": "grown",
    "knew": "known", "rose": "risen", "sang": "sung", "sank": "sunk",
    "spoke": "spoken", "stole": "stolen", "swam": "swum", "threw": "thrown",
    "took": "taken", "wore": "worn", "wrote": "written", "saw": "seen",
    "chose": "chosen", "forgot": "forgotten", "hid": "hidden",
    "shook": "shaken", "wore": "worn", "lay": "lain", "rode": "ridden",
}

_HAVE_PAST_RE = re.compile(
    r"\b(have|has|had)\s+(" + "|".join(sorted(_IRREGULAR_PAST_TO_PARTICIPLE, key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def _detect_irregular_participle(rule: dict[str, Any], text: str, state: dict[str, Any], document_variant: str) -> list[Finding]:
    """GV-005: ``have/has/had + past-simple`` → suggest past-participle.

    Skipped when ``have`` / ``has`` / ``had`` is acting as a plain
    transitive verb (``had the chance``, ``has the data``) — the
    requirement here is that the next token is from the past-simple
    list. False-positive risk for rare idioms (``have ran their
    course``) is listed on the workbook row; see rule_id GV-005.
    """
    out: list[Finding] = []
    for m in _HAVE_PAST_RE.finditer(text):
        aux = m.group(1)
        past = m.group(2).lower()
        participle = _IRREGULAR_PAST_TO_PARTICIPLE.get(past)
        if not participle:
            continue
        suggestion = f"{aux} {participle}"
        out.append(Finding(
            rule_id=rule["rule_id"],
            category=rule["_category"],
            start=m.start(), end=m.end(),
            original=m.group(0),
            suggestion=suggestion,
            message=_editor_message(rule),
            severity=_severity(rule.get("severity")),
            autofixable=False,
        ))
    return out


_UNBALANCED_PAIRS = (
    ("(", ")"),
    ("[", "]"),
    ("{", "}"),
    # Fullwidth variants — occasionally land in manuscripts pasted from
    # CJK-locale sources or produced by typographic auto-correction.
    # Treat as their own balanced class so a visible ``（...）`` pair is
    # recognised, and the walk never mixes them with ASCII ``(...)``.
    ("（", "）"),
)


# Spans whose bracket characters MUST NOT be counted by the balance walk —
# they're documented false-positive vectors that otherwise make a visibly
# balanced paragraph look unbalanced (``(e.g. aspirin)`` → single ``(``
# highlighted because an unrelated marker elsewhere in the paragraph
# shifts the stack).

# URLs may contain parens as part of the path — ``...Aspirin_(drug)`` /
# ``...List_(disambiguation)`` — and are often cropped at a boundary that
# leaves one side unclosed from the balance walk's perspective.
_PU017_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

# Tag-like markup carried in the paragraph text (``<TFN>`` legend
# wrappers, ``<em>`` inline markers, ``<ref type="(cf.)">`` attributes).
# The angle-delimited chunk is not visible prose — its brackets must not
# affect the balance of the paragraph's real punctuation.
_PU017_MARKUP_TAG_RE = re.compile(r"<[^<>\n]{0,200}>")

# Leading list markers at paragraph start: ``(a)``, ``(1)``, ``(iv)``,
# ``a)``, ``1)``, ``iv)`` optionally preceded by whitespace. Per the
# workbook's ``exception_conditions`` for PU-017:
#     "Numbered list markers (a) and sentences that span a paragraph."
_PU017_LEADING_LIST_MARKER_RE = re.compile(
    r"""
    \A\s*                           # paragraph start (after any whitespace)
    (?:
        \( [A-Za-z0-9ivxlcdmIVXLCDM]{1,4} \)   # (a) / (1) / (iv)
      |      [A-Za-z0-9ivxlcdmIVXLCDM]{1,4} \) # a) / 1) / iv)
    )
    (?=\s|$)                        # followed by whitespace or end
    """,
    re.VERBOSE,
)


def _pu017_excluded_positions(text: str) -> set[int]:
    """Collect character indices that must NOT participate in the bracket
    balance walk. Covers URLs, markup tags, and leading list markers —
    every other character stays in scope so a genuine unmatched bracket
    elsewhere in the paragraph is still flagged."""
    skip: set[int] = set()
    for m in _PU017_URL_RE.finditer(text):
        skip.update(range(m.start(), m.end()))
    for m in _PU017_MARKUP_TAG_RE.finditer(text):
        skip.update(range(m.start(), m.end()))
    m = _PU017_LEADING_LIST_MARKER_RE.match(text)
    if m:
        skip.update(range(m.start(), m.end()))
    return skip


# Characters that end a sentence for the purposes of PU-017 rewrite
# synthesis. Sentence-end punctuation is where a trailing closer is
# most plausibly inserted; sentence-start is where a leading opener
# goes. Whitespace also counts as a terminator at paragraph boundaries.
_PU017_SENTENCE_TERMINATORS = ".!?"


def _find_sentence_end(text: str, pos: int, skip: set[int]) -> Optional[int]:
    """Return the index of the sentence-terminator that closes the
    sentence containing ``pos``. Scans forward, skipping any index in
    ``skip`` (URL / markup / list-marker content) so a period inside a
    URL doesn't count. Returns None when no terminator is found
    before end-of-paragraph — the detector then stays silent (requirement
    9: don't synthesize a finding without confident placement)."""
    for j in range(pos + 1, len(text)):
        if j in skip:
            continue
        if text[j] in _PU017_SENTENCE_TERMINATORS:
            return j
    return None


def _find_sentence_start(text: str, pos: int, skip: set[int]) -> Optional[int]:
    """Return the index just AFTER the sentence-terminator that
    precedes ``pos``. Scans backward, skipping masked spans. Returns
    None when no prior terminator is found UNLESS the paragraph has
    at least one sentence terminator somewhere (evidence it's
    structured prose). In the fragment case (paragraph has no ``.``
    / ``?`` / ``!`` at all) we stay silent — the system cannot
    confidently place the missing opener, and a bogus rewrite is
    worse than no finding (requirement #9)."""
    for j in range(pos - 1, -1, -1):
        if j in skip:
            continue
        if text[j] in _PU017_SENTENCE_TERMINATORS:
            # Insert the opener just AFTER the terminator + any
            # whitespace that follows, so the opener attaches to the
            # new sentence's first non-space character.
            k = j + 1
            while k < len(text) and text[k].isspace():
                k += 1
            return k
    # No prior terminator. Only fall back to the paragraph start when
    # we have evidence the paragraph is structured prose (contains a
    # terminator somewhere — the orphan simply lives in the first
    # sentence). In a pure fragment ("(]"), stay silent.
    if any(
        text[i] in _PU017_SENTENCE_TERMINATORS and i not in skip
        for i in range(len(text))
    ):
        return 0
    return None


def _detect_unbalanced_brackets(rule: dict[str, Any], text: str, state: dict[str, Any], document_variant: str) -> list[Finding]:
    """PU-017: flag unclosed / unopened brackets in the paragraph.

    Per-paragraph scope — a bracket opened in one paragraph and closed
    in the next would legitimately look unbalanced here. That's the
    workbook's trade-off (documented on PU-017 as a false-positive
    risk: 'brackets spanning paragraphs').

    Detection runs in three stages:

      1. **Mask** — characters inside URLs, inside ``<tag>`` markup
         chunks, and inside leading list markers (``(a)`` / ``1)`` /
         ``(iv)``) are excluded from counting. These are the three
         documented FP vectors that make visibly-balanced prose look
         unbalanced to a naive stack walk.

      2. **Count-balance short-circuit** — for each pair class, if the
         number of openers equals the number of closers in the
         remaining text, that class is balanced from a reviewer's
         perspective and we emit NO findings for it. The field-
         reported ``(e.g. aspirin)`` FP sits here: the paragraph's
         ``(`` count equals its ``)`` count, so the detector walks
         away quietly even if some intra-paragraph reorderings would
         make a strict stack walk unhappy.

         Editorial trade-off: a pathological shape like ``())(`` has
         matching counts but nested-order mismatch, and the detector
         goes silent on it. The workbook flags PU-017 as advisory and
         documents false-positive risk; silencing a count-balanced
         paragraph is the direct implementation of requirement 4
         ("do not generate an advisory when the punctuation is
         already correct") and prevents the recurring ``(e.g.
         aspirin)`` complaint.

      3. **Stack walk (per-class) with concrete-rewrite synthesis** —
         only runs for a class whose counts DO differ. For each
         excess opener left on the stack at end-of-paragraph, find
         the end of the sentence containing the opener and synthesise
         a suggestion that inserts the matching closer just before
         that sentence terminator. For each excess closer hit with an
         empty stack, synthesise a suggestion that inserts the
         matching opener at the start of the sentence containing the
         closer. If no sentence boundary can be located confidently,
         emit NO finding for that occurrence — the shared
         ``pu_ca_validator`` would drop an identity row anyway, and a
         silent rule is preferable to a no-op advisory the reviewer
         cannot act on (requirement 9).
    """
    skip = _pu017_excluded_positions(text)

    def _in_scope(ch: str, want: str, i: int) -> bool:
        return ch == want and i not in skip

    out: list[Finding] = []
    for opener, closer in _UNBALANCED_PAIRS:
        # Stage 2: count-balance short-circuit per pair class.
        open_count = sum(1 for i, ch in enumerate(text) if _in_scope(ch, opener, i))
        close_count = sum(1 for i, ch in enumerate(text) if _in_scope(ch, closer, i))
        if open_count == close_count:
            continue

        # Stage 3: stack walk for genuinely-unbalanced classes.
        stack: list[int] = []
        for i, ch in enumerate(text):
            if i in skip:
                continue
            if ch == opener:
                stack.append(i)
            elif ch == closer:
                if stack:
                    stack.pop()
                else:
                    # Unmatched closer — propose inserting the matching
                    # opener at the start of this sentence.
                    sent_start = _find_sentence_start(text, i, skip)
                    if sent_start is None or sent_start >= i:
                        continue  # No safe insertion → stay silent.
                    original_span = text[sent_start:i + 1]
                    suggestion = opener + text[sent_start:i + 1]
                    if original_span == suggestion:
                        continue  # Degenerate — shouldn't happen but guard.
                    out.append(Finding(
                        rule_id=rule["rule_id"],
                        category=rule["_category"],
                        start=sent_start, end=i + 1,
                        original=original_span,
                        suggestion=suggestion,
                        message=(
                            f"{_editor_message(rule)} "
                            f"Unmatched '{closer}' — add a matching "
                            f"'{opener}' at the start of this sentence."
                        ),
                        severity=_severity(rule.get("severity")),
                        autofixable=False,
                    ))
        for pos in stack:
            # Unmatched opener — propose inserting the matching closer
            # just before the end of the enclosing sentence.
            sent_end = _find_sentence_end(text, pos, skip)
            if sent_end is None or sent_end <= pos:
                continue  # No safe insertion → stay silent.
            original_span = text[pos:sent_end + 1]
            suggestion = text[pos:sent_end] + closer + text[sent_end]
            if original_span == suggestion:
                continue
            out.append(Finding(
                rule_id=rule["rule_id"],
                category=rule["_category"],
                start=pos, end=sent_end + 1,
                original=original_span,
                suggestion=suggestion,
                message=(
                    f"{_editor_message(rule)} "
                    f"Unmatched '{opener}' — add a matching '{closer}' "
                    f"before the end of this sentence."
                ),
                severity=_severity(rule.get("severity")),
                autofixable=False,
            ))
    return out


_QUOTE_PUNCT_US_RE = re.compile(r'(["”])([,.])')


def _detect_quote_punct_us(rule: dict[str, Any], text: str, state: dict[str, Any], document_variant: str) -> list[Finding]:
    """PU-010: US convention — periods and commas go INSIDE the closing
    quote, not outside. Flags ``said".`` → ``said."`` and ``said",``
    → ``said,"``. Style-dependent; the executor only calls this
    detector when ``style_dependency`` approves for en-US.
    """
    if not document_variant.startswith("en-US"):
        return []
    out: list[Finding] = []
    for m in _QUOTE_PUNCT_US_RE.finditer(text):
        quote = m.group(1)
        punct = m.group(2)
        out.append(Finding(
            rule_id=rule["rule_id"],
            category=rule["_category"],
            start=m.start(), end=m.end(),
            original=m.group(0),
            suggestion=f"{punct}{quote}",
            message=_editor_message(rule),
            severity=_severity(rule.get("severity")),
            autofixable=False,
        ))
    return out


# ────────────────────────────────────────────────────────────────────
# Document-scope detectors (GK-001 / GK-002 / GK-003)
# ────────────────────────────────────────────────────────────────────

_STRAIGHT_QUOTE_RE = re.compile(r'"')
_CURLY_QUOTE_RE = re.compile(r"[“”]")


def build_document_state(paragraphs: Iterable[tuple[int, str]]) -> dict[str, Any]:
    """Pre-compute the counters the document-scope detectors need.

    Called ONCE per analyze job (from the router), from BODY
    paragraphs only — the router filters headings / captions / tables
    / figures / abstracts / epigraphs / src blocks before calling, so
    the counts reflect only text that the analyze loop also examines.

    Current output is used by GK-002 only. GK-001 would also use this
    pre-pass once the workbook ships its consistency-pairs dictionary;
    until then the rule is disabled (see ``_SHIP_DISABLED_RULE_IDS``).
    GK-003 serial-comma logic looks at a single paragraph at a time
    and doesn't need pre-pass counters.
    """
    straight = curly = 0
    for _, text in paragraphs:
        if not text:
            continue
        straight += len(_STRAIGHT_QUOTE_RE.findall(text))
        curly += len(_CURLY_QUOTE_RE.findall(text))
    return {
        "straight_quote_count": straight,
        "curly_quote_count": curly,
    }


def _detect_quote_style_consistency(rule: dict[str, Any], text: str, state: dict[str, Any], document_variant: str) -> list[Finding]:
    """GK-002: flag the minority of straight vs curly quotes when both
    appear in the document."""
    straight = state.get("straight_quote_count", 0)
    curly = state.get("curly_quote_count", 0)
    if straight == 0 or curly == 0 or straight == curly:
        return []
    minority_re = _STRAIGHT_QUOTE_RE if straight < curly else _CURLY_QUOTE_RE
    label = "straight" if straight < curly else "curly"
    out: list[Finding] = []
    for m in minority_re.finditer(text):
        out.append(Finding(
            rule_id=rule["rule_id"],
            category=rule["_category"],
            start=m.start(), end=m.end(),
            original=m.group(0),
            suggestion=m.group(0),
            message=f"{_editor_message(rule)} Minority {label} quote in a mixed-quote document.",
            severity=_severity(rule.get("severity")),
            autofixable=False,
            advisory=True,
        ))
    return out


def _detect_serial_comma_consistency(rule: dict[str, Any], text: str, state: dict[str, Any], document_variant: str) -> list[Finding]:
    """GK-003: lightweight serial-comma consistency.

    Full implementation requires clause chunking (see the workbook's
    false-positive risk notes). This conservative version only flags a
    paragraph as inconsistent when it shows BOTH ``X, Y, and Z`` AND
    ``X, Y and Z`` style in the same paragraph. Cross-paragraph
    comparison is deferred to avoid over-flagging.
    """
    serial_with = bool(re.search(r",\s*(?:[^,.]+?)\s*,\s+(?:and|or)\s+", text))
    serial_without = bool(re.search(r"\b\w+,\s+\w+\s+(?:and|or)\s+\w+\b", text))
    if not (serial_with and serial_without):
        return []
    # Flag the first occurrence of each style in the paragraph.
    out: list[Finding] = []
    for m in re.finditer(r",\s+(and|or)\s+", text):
        out.append(Finding(
            rule_id=rule["rule_id"],
            category=rule["_category"],
            start=m.start(), end=m.end(),
            original=m.group(0),
            suggestion=m.group(0),
            message=_editor_message(rule),
            severity=_severity(rule.get("severity")),
            autofixable=False,
            advisory=True,
        ))
        break
    return out


_DETECTOR_FUNCTIONS = {
    "irregular_participle": _detect_irregular_participle,  # GV-005
    "quote_punct_us": _detect_quote_punct_us,              # PU-010 (US only)
    "unbalanced_brackets": _detect_unbalanced_brackets,    # PU-017
    # NOTE: ``consistency_pairs`` (GK-001) is intentionally not listed —
    # GK-001 ships disabled because the workbook does not supply the
    # consistency-pairs dictionary it describes (email/e-mail,
    # website/web site, …). Approximating it with a hardcoded pair
    # list would invent data the workbook does not define and would
    # overlap the UK/US spelling workbook's territory. See
    # ``_SHIP_DISABLED_RULE_IDS``.
    "quote_style_consistency": _detect_quote_style_consistency,  # GK-002
    "serial_comma_consistency": _detect_serial_comma_consistency,  # GK-003 (House style; off by default)
}


# ────────────────────────────────────────────────────────────────────
# Main entry point
# ────────────────────────────────────────────────────────────────────

def analyze_basic_grammar(
    text: str,
    *,
    document_state: Optional[dict[str, Any]] = None,
    document_variant: str = "en-GB",
    rule_overrides: Optional[dict[str, dict[str, Any]]] = None,
) -> list[Finding]:
    """Per-paragraph entry point. Returns Finding objects produced by
    both the regex executor and the rule-based detectors.

    ``document_state`` is the dict returned by :func:`build_document_state`.
    When None (router didn't pre-compute) the document-scope detectors
    silently do nothing. All other rules run normally.
    """
    if not text or not text.strip():
        return []

    state = document_state or {}
    out: list[Finding] = []
    for rule in _compiled_rules():
        rid = rule.get("rule_id") or ""
        if _rule_disabled_by_override(rid, rule_overrides):
            continue
        if not _style_dependency_matches(rule.get("style_dependency"), document_variant):
            continue
        status = rule.get("implementation_status")
        if status == "READY_REGEX":
            out.extend(_run_regex_rule(rule, text))
        elif status == "READY_RULE_BASED":
            detector_id = rule.get("_detector_id") or ""
            fn = _DETECTOR_FUNCTIONS.get(detector_id)
            if fn is None:
                # Should not happen — _compiled_rules filters unreachable
                # detectors out — but log once if it does.
                logger.debug("basic_grammar: no detector function for %s (%s)", rid, detector_id)
                continue
            out.extend(fn(rule, text, state, document_variant))
    return out


def _run_regex_rule(rule: dict[str, Any], text: str) -> list[Finding]:
    compiled = rule.get("_compiled")
    if not compiled:
        return []
    out: list[Finding] = []
    main_re: re.Pattern = compiled["main"]
    replacement = rule.get("replacement")
    rid = rule["rule_id"]
    category = rule["_category"]
    message = _editor_message(rule)
    severity = _severity(rule.get("severity"))
    # A workbook row with no ``replacement`` column (e.g. every
    # Subject-Verb Agreement rule, whose ``suggested_correction`` reads
    # "Edit as in the corrected example; the editor decides") emits the
    # matched span as its own suggestion — ``original == suggestion`` by
    # design. The shared finding_sanitizer drops any non-advisory
    # identity finding (see ``is_identity_after_normalisation``), so
    # without this flag the sanitizer silently discards every finding
    # from those rules and the reviewer never sees the highlight. Mark
    # the finding advisory at emit-time; the sanitizer then preserves
    # it and the GET /findings serializer surfaces the advisory flag so
    # the UI renders a message-only highlight (no diff, no Accept).
    null_replacement = replacement is None or (isinstance(replacement, str) and not replacement.strip())
    for m in main_re.finditer(text):
        start, end = m.start(), m.end()
        if start == end:
            # Pattern matched zero width — skip, would spam findings.
            continue
        if _guards_block(compiled, text, start, end):
            continue
        suggestion = _apply_replacement(replacement, m)
        advisory = null_replacement
        # Subject-Verb Agreement: derive a concrete rewrite by swapping
        # the aux verb's number per the rule's declared swap direction.
        # This flips an advisory highlight into an actionable Accept-
        # able finding without hardcoding any individual sentence —
        # the swap is driven by a single verb-form table + a per-rule
        # direction (sing_to_plural / plural_to_sing / special).
        if null_replacement:
            sv_sugg = _sv_concrete_suggestion(rid, m.group(0))
            if sv_sugg is not None and sv_sugg != m.group(0):
                suggestion = sv_sugg
                advisory = False
        out.append(Finding(
            rule_id=rid,
            category=category,
            start=start, end=end,
            original=m.group(0),
            suggestion=suggestion,
            message=message,
            severity=severity,
            autofixable=False,  # README safety: nothing verified → no auto-fix
            advisory=advisory,
        ))
    return out


# ────────────────────────────────────────────────────────────────────
# Subject-Verb Agreement — generic verb-form swap
# ────────────────────────────────────────────────────────────────────
#
# The Subject-Verb Agreement workbook rules match a (subject, aux-verb)
# pair but ship ``replacement = null`` because the correct rewrite is a
# single-word number swap — not something the workbook's literal
# replacement template can express. The direction of the swap is
# determined by the rule itself (e.g. SV-001 flags plural noun + sing
# verb → swap to plural verb), so we encode that direction once per
# rule and share one verb-form table.
#
# Adding a new SV-* rule is a one-line change here: give it a direction
# and the executor produces concrete suggestions for free. No other
# code touches a specific sentence.

# Per-rule swap direction. See the workbook's ``rule_name`` /
# ``incorrect_example`` for the English-side rationale; the direction
# captures which way the aux verb must flip.
_SV_RULE_DIRECTIONS: dict[str, str] = {
    # Rules that detected a singular aux verb next to a plural subject —
    # the aux must become plural (was → were, is → are, has → have, …).
    "SV-001": "sing_to_plural",   # plural Latin/Greek noun + sing verb
    "SV-003": "sing_to_plural",   # "data" treated as plural (House style)
    "SV-004": "sing_to_plural",   # plural common noun + sing verb
    "SV-009": "sing_to_plural",   # "a number of X" is plural → plural verb
    "SV-010": "sing_to_plural",   # "N% of plural" takes plural verb
    "SV-012": "sing_to_plural",   # we/you/they + was → were
    "SV-014": "sing_to_plural",   # we/they + has → have
    "SV-015": "sing_to_plural",   # "does + plural subject" → do
    "SV-017": "sing_to_plural",   # "there is + plural" → are
    # Rules that detected a plural aux verb next to a singular subject —
    # the aux must become singular (were → was, are → is, have → has, …).
    "SV-002": "plural_to_sing",   # singular Latin/Greek noun + plural verb
    "SV-005": "plural_to_sing",   # singular common noun + plural verb
    "SV-006": "plural_to_sing",   # each/every/one + plural verb
    "SV-007": "plural_to_sing",   # anyone/everyone/… + plural verb
    "SV-008": "plural_to_sing",   # "the number of X" takes singular verb
    "SV-013": "plural_to_sing",   # he/she/it + have/don't/are → has/doesn't/is
    "SV-016": "plural_to_sing",   # "do + singular subject" → does
    "SV-018": "plural_to_sing",   # "there are + singular" → is
    "SV-019": "plural_to_sing",   # US collective noun + plural verb → sing
    # First-person singular 'I' with a mis-conjugated be-verb. Treated
    # as its own direction because the target verb ('am' / 'was') does
    # not sit in the standard swap table.
    "SV-011": "special_I_am",
}

# Core verb-form table. Lookup is ``(lowercased_source_verb, direction)
# → lowercased_target_verb``; the caller re-cases the result to match
# the original surface form.
_SV_VERB_SWAP: dict[tuple[str, str], str] = {
    ("is",     "sing_to_plural"): "are",
    ("was",    "sing_to_plural"): "were",
    ("has",    "sing_to_plural"): "have",
    ("does",   "sing_to_plural"): "do",
    ("doesn't", "sing_to_plural"): "don't",
    ("are",    "plural_to_sing"): "is",
    ("were",   "plural_to_sing"): "was",
    ("have",   "plural_to_sing"): "has",
    ("do",     "plural_to_sing"): "does",
    ("don't",  "plural_to_sing"): "doesn't",
}

# Aux verbs the swap table handles. Written with word boundaries so
# ``doesn't`` matches even when the surrounding text uses a smart
# apostrophe; the lookup normalises that character below.
_SV_AUX_RE = re.compile(
    r"\b(?:is|are|was|were|has|have|does|do|don['’]t|doesn['’]t)\b",
    re.IGNORECASE,
)


def _match_case(source: str, target: str) -> str:
    """Re-case ``target`` so it mirrors ``source`` (ALL CAPS, Capitalised,
    or lower). Falls through to ``target`` unchanged for mixed-case
    surfaces (``iS`` — unlikely in a workbook hit)."""
    if not source:
        return target
    if source.isupper():
        return target.upper()
    if source[0].isupper():
        return target[0].upper() + target[1:]
    return target


def _sv_concrete_suggestion(rule_id: str, original: str) -> Optional[str]:
    """Return a concrete rewrite of ``original`` for a Subject-Verb
    Agreement rule, or ``None`` when no deterministic swap applies.

    Finds the first aux-verb token in the matched span and flips its
    number per the rule's direction. Preserves the original case of the
    swapped token. Returns ``None`` when the rule has no declared
    direction, when no aux verb is present, or when the swap table does
    not cover the source verb in the given direction (both are design-
    time invariants; a ``None`` here is a signal to keep the finding
    advisory rather than ship a wrong rewrite)."""
    direction = _SV_RULE_DIRECTIONS.get(rule_id)
    if direction is None:
        return None
    if direction == "special_I_am":
        # 'I is' / 'I are' → 'I am'. Case of 'I' is preserved by the
        # pattern anchor; 'am' is lowercase because it's an aux form,
        # not a sentence start — the workbook example never capitalises.
        swapped = re.sub(
            r"\bI\s+(is|are|was|were)\b", "I am", original,
            flags=re.IGNORECASE,
        )
        return swapped if swapped != original else None
    m = _SV_AUX_RE.search(original)
    if m is None:
        return None
    verb = m.group(0)
    # Normalise smart apostrophe so ``doesn’t`` and ``doesn't`` hit the
    # same table entry.
    low = verb.lower().replace("’", "'")
    target = _SV_VERB_SWAP.get((low, direction))
    if target is None:
        return None
    cased = _match_case(verb, target)
    return original[:m.start()] + cased + original[m.end():]


# ────────────────────────────────────────────────────────────────────
# Diagnostics — used by tests + the rule viewer.
# ────────────────────────────────────────────────────────────────────

def all_rules() -> list[dict[str, Any]]:
    """All 420 rules (including disabled / reused / needs-linguistic),
    read-only snapshot for the rule viewer."""
    return list(_load().get("rules", []))


def detection_tests() -> list[dict[str, Any]]:
    """Return the Detection_Logic rows persisted alongside the rules."""
    return list(_load().get("detection_tests", []))


def runtime_summary() -> dict[str, int]:
    """One-line summary of how many rules the executor will actually
    fire. Used by the test harness + an admin endpoint."""
    rules = _compiled_rules()
    by_status: dict[str, int] = {}
    for r in rules:
        by_status[r.get("implementation_status", "?")] = by_status.get(r.get("implementation_status", "?"), 0) + 1
    return {
        "total_registered": len(_load().get("rules", [])),
        "executable": len(rules),
        "by_status": by_status,  # type: ignore[dict-item]
    }
