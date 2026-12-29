"""
Rule engine for Ninja Inkflow Language Editing.
Applies rules to text and returns findings for human review.
The engine NEVER mutates the source text during analysis.
"""
import logging
import re
from functools import lru_cache
from typing import Any, Optional
from .rules import Finding, Rule
from .sentence_checks import FUNCTIONS
from . import hyphen_dash
from . import abbreviations
from . import medical_terms
from . import uk_us_spelling
from . import lww_ne
from . import basic_grammar
from . import genus_species
from . import project_specific
from . import pu_ca_validator

logger = logging.getLogger(__name__)


def _match_case(src: str, canon: str) -> str:
    """Preserves capitalization pattern of src onto canonical string."""
    if src.isupper():
        return canon.upper()
    if src[:1].isupper():
        return canon[:1].upper() + canon[1:]
    return canon


def run_regex_rule(rule: Rule, text: str) -> list[Finding]:
    if not rule.rx:
        return []
    out = []
    for m in rule.rx.finditer(text):
        # Guard GP005 against legitimate double words: "that that" and "had had"
        if rule.id == "GP005" and m.group(0).lower() in ("that that", "had had"):
            continue
        sug = m.expand(rule.replacement) if rule.replacement is not None else m.group(0)
        if sug == m.group(0):
            continue
        out.append(Finding(
            rule_id=rule.id,
            category=rule.category,
            start=m.start(),
            end=m.end(),
            original=m.group(0),
            suggestion=sug,
            message=rule.message,
            severity=rule.severity
        ))
    return out


def run_dictionary_rule(rule: Rule, text: str, dictionary: dict[str, str]) -> list[Finding]:
    if not dictionary:
        return []
    out = []
    for m in re.finditer(r"[A-Za-z][A-Za-z\-']*", text):
        w = m.group(0)
        key = w.lower()
        if key in dictionary:
            sug = _match_case(w, dictionary[key])
            if sug != w:
                out.append(Finding(
                    rule_id=rule.id,
                    category="spelling",
                    start=m.start(),
                    end=m.end(),
                    original=w,
                    suggestion=sug,
                    message=f"House style: '{w}' -> '{sug}'.",
                    severity=rule.severity or "suggestion"
                ))
    return out


def run_function_rule(
    rule: Rule,
    sents: list[tuple[int, int, str]],
    text: str = "",
    para_role: Optional[dict] = None,
) -> list[Finding]:
    """Dispatch a ``type=function`` rule against the sentences of a
    paragraph. ``text`` is the FULL paragraph text — passed through the
    ``params`` dict under the reserved ``_paragraph_text`` key so a
    sentence-level check can look at the paragraph it lives in
    (``terminal_punctuation`` uses it to skip list-item paragraphs
    whose continuation sentences deliberately don't end with a period).
    ``para_role`` is the ``classify_paragraphs`` dict for this paragraph
    (role / level / in_* flags / is_list_item); passed under the
    ``_paragraph_role`` key so SL002 / SL003 can skip paragraphs whose
    style says "list item" even when the text has no inline bullet
    character. Backwards compatible: callers that omit either argument
    get the pre-fix behaviour.
    """
    if not rule.function or rule.function not in FUNCTIONS:
        return []
    fn = FUNCTIONS[rule.function]
    params = rule.params
    extras: dict[str, Any] = {}
    if text:
        extras["_paragraph_text"] = text
    if para_role:
        extras["_paragraph_role"] = para_role
    if extras:
        params = {**(params or {}), **extras}
    out = []
    for s, e, sent in sents:
        out.extend(fn(sent, s, rule, params))
    return out


def resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    """Keep highest-severity non-overlapping set of findings (deterministic)."""
    severity_order = {"error": 0, "warning": 1, "suggestion": 2}
    kept: list[Finding] = []
    last_end = -1

    # Sort by start offset ascending, then highest severity, then shortest span
    sorted_findings = sorted(
        findings,
        key=lambda f: (f.start, severity_order.get(f.severity, 3), f.end)
    )

    for f in sorted_findings:
        if f.start >= last_end:
            kept.append(f)
            last_end = f.end

    return kept


MARKUP_TAG_RE = re.compile(
    r"</?[A-Za-z0-9_\-\.]+(\s+[^>]*|\s*)>|\[/?[A-Za-z0-9_\-\.]+(\s+[^\]]*|\s*)\]",
    re.IGNORECASE
)


def filter_markup_tag_findings(text: str, findings: list[Finding]) -> list[Finding]:
    if not findings or not text:
        return findings

    tag_spans = [(m.start(), m.end()) for m in MARKUP_TAG_RE.finditer(text)]
    if not tag_spans:
        return findings

    clean_findings = []
    for f in findings:
        overlap = False
        for ts, te in tag_spans:
            if f.start < te and f.end > ts:
                overlap = True
                break
        if not overlap:
            clean_findings.append(f)

    return clean_findings


@lru_cache(maxsize=None)
def _ci_word_rx(pat_str: str) -> "re.Pattern[str]":
    """``\\b<pat_str>\\b`` compiled case-insensitively, once per process.
    Called per paragraph for ~190 bias/compound patterns; compiling inline
    kept evicting ``re``'s small internal cache."""
    return re.compile(r"\b" + pat_str + r"\b", re.IGNORECASE)


def run_manuscript_core_rules(
    text: str,
    *,
    enable_uk_us: bool = True,
    enable_bias: bool = True,
    enable_compounds: bool = True,
) -> list[Finding]:
    """Run the three built-in manuscript_core rule families.

    Each family is gated by a meta-toggle (MC_UK_US / MC_BIAS / MC_COMPOUNDS in
    the profile JSON). Defaults are True so profiles that don't declare the
    meta-toggles behave as before.
    """
    out: list[Finding] = []

    # 1. UK/US Spelling Pairs — LEGACY HARDCODED PATH, DISABLED.
    #
    # Replaced by the workbook-driven ``uk_us_spelling`` module which
    # provides direction awareness (document_variant), status-based
    # autocorrect safety (dictionary_checked / needs_review / disputed),
    # a 552-word Common_Spellings exclusion (advertise / advise /
    # comprise never fire), and 28 Protected_Terms (WHO / ISO / NIH /
    # … never flagged inside protected phrases).
    #
    # The MC_UK_US meta-toggle remains the kill switch — flipping it off
    # in a profile silences BOTH the legacy path (gated below for one
    # release) and the new workbook path (gated at the engine.analyze
    # call site). The ``UK_US_PAIRS`` data file is kept in-tree for one
    # release so any downstream importer isn't broken; it's unreferenced
    # at runtime and will be deleted in a follow-up PR after dependency
    # confirmation. See uk_us_spelling.analyze_uk_us_spelling for the
    # new path (invoked at the end of engine.analyze below).
    pass  # legacy path intentionally no-op

    # 2. Inclusive Language & Bias Terms
    if enable_bias:
        try:
            from app.processing.manuscript_core.rules.bias_and_articles import BIAS_TERMS
            for pat_str, label, suggestion in BIAS_TERMS:
                pat = _ci_word_rx(pat_str)
                for m in pat.finditer(text):
                    out.append(Finding(
                        rule_id=f"bias_{label}",
                        category="bias",
                        start=m.start(),
                        end=m.end(),
                        original=m.group(0),
                        suggestion=suggestion,
                        message=f"Inclusive Language: preferred term for '{m.group(0)}' is '{suggestion}'.",
                        severity="warning"
                    ))
        except Exception:
            logger.exception("manuscript_core bias-terms rule family failed for this paragraph")

    # 3. Compound Variants
    if enable_compounds:
        try:
            from app.processing.manuscript_core.rules.compounds import COMPOUND_BASES
            # The hyphen/dash workbook covers many compound bases directly;
            # suppressing those here avoids duplicate findings per the Phase-2
            # "no duplicates" rule. Non-overlapping bases keep firing so the
            # 65 compounds unique to MC_COMPOUNDS still get checked.
            try:
                covered = hyphen_dash.workbook_covered_compound_bases()
            except Exception:
                logger.warning("hyphen_dash.workbook_covered_compound_bases() failed; assuming empty set", exc_info=True)
                covered = frozenset()
            for base in COMPOUND_BASES:
                parts = base.split()
                if len(parts) == 2:
                    spaced = f"{parts[0]} {parts[1]}"
                    hyphenated = f"{parts[0]}-{parts[1]}"
                    base_lc = base.lower()
                    if base_lc in covered or hyphenated.lower() in covered:
                        continue
                    pat_hyp = _ci_word_rx(re.escape(hyphenated))
                    for m in pat_hyp.finditer(text):
                        out.append(Finding(
                            # rule_id prefix (``compound_``) still identifies the
                            # LWW curated list in the UI's source badge; category
                            # is unified to ``hyphenation`` so Compounds and
                            # Hyphenation live in one filter tab per the
                            # single-category UX decision.
                            rule_id=f"compound_{parts[0]}_{parts[1]}",
                            category="hyphenation",
                            start=m.start(),
                            end=m.end(),
                            original=m.group(0),
                            suggestion=spaced,
                            message=f"Compound term variant: '{m.group(0)}' (canonical: '{spaced}').",
                            severity="suggestion"
                        ))
        except Exception:
            logger.exception("manuscript_core compound-variants rule family failed for this paragraph")

    return out


# Meta-toggles for the three manuscript_core rule families. When these rule
# ids appear in a profile's rules list with `enabled: false`, the matching
# family is skipped. When absent, the family runs (backwards compatible).
_META_RULE_IDS = {
    "MC_UK_US": "enable_uk_us",
    "MC_BIAS": "enable_bias",
    "MC_COMPOUNDS": "enable_compounds",
}


def _resolve_manuscript_core_toggles(rules: list[Rule]) -> dict[str, bool]:
    toggles = {kw: True for kw in _META_RULE_IDS.values()}
    for r in rules:
        kw = _META_RULE_IDS.get(r.id)
        if kw is not None:
            toggles[kw] = bool(r.enabled)
    return toggles


def _filter_protected(findings: list[Finding],
                      protected_spans: list[tuple[int, int]]) -> list[Finding]:
    """Drop findings whose span overlaps any protected span.

    Protected spans come from the hyphen/dash workbook's regex-pattern
    layer (URL, DOI, ISBN, gene symbol, etc.), plus quoted-text spans
    injected by :func:`build_quoted_text_spans`. Any finding — hyphen,
    spelling, compound, bias — that intersects one is dropped: the user
    marked the shape as off-limits.
    """
    if not protected_spans:
        return findings
    kept: list[Finding] = []
    for f in findings:
        hit = False
        for s, e in protected_spans:
            if f.start < e and f.end > s:
                hit = True
                break
        if not hit:
            kept.append(f)
    return kept


# Opening / closing double-quote characters tracked by the quoted-text
# excluder. ASCII straight quote is self-closing (opener == closer). Curly
# quotes come from Word's smart-quotes AutoFormat and from pasted text.
_QUOTE_PAIRS: tuple[tuple[str, str], ...] = (
    ('"', '"'),      # straight ASCII pair
    ('“', '”'),  # U+201C LEFT DOUBLE / U+201D RIGHT DOUBLE
    ('‟', '”'),  # U+201F DOUBLE HIGH-REVERSED-9 → right double
    ('«', '»'),  # U+00AB «, U+00BB »  (guillemets)
)


def build_quoted_text_spans(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` spans covering every ``"..."`` /
    ``"..."`` / ``«...»`` pair in ``text``, inclusive of the quote
    marks themselves. Used by the router to drop any Language Editing
    finding whose span overlaps a quoted passage — the user's spec
    "exclude text inside double quotation marks".

    Unclosed openers are treated as the open-until-end-of-paragraph
    case (common when a long quotation wraps to the next paragraph in
    the source document; per-paragraph analysis makes that the only
    conservative choice). The returned list is sorted and merged so
    the caller can intersect once without worrying about overlaps.
    """
    if not text:
        return []
    raw: list[tuple[int, int]] = []

    # Straight ASCII quote: toggle open/close on each occurrence.
    straight = [i for i, ch in enumerate(text) if ch == '"']
    i = 0
    while i < len(straight) - 1:
        raw.append((straight[i], straight[i + 1] + 1))
        i += 2
    # Trailing unclosed straight quote → cover to end of paragraph.
    if len(straight) % 2 == 1:
        raw.append((straight[-1], len(text)))

    # Directional pairs (curly, high-reversed-9, guillemets): scan in a
    # single pass so an unclosed opener is still counted.
    for opener, closer in _QUOTE_PAIRS[1:]:
        start = None
        for i, ch in enumerate(text):
            if ch == opener and start is None:
                start = i
            elif ch == closer and start is not None:
                raw.append((start, i + 1))
                start = None
        if start is not None:
            raw.append((start, len(text)))

    if not raw:
        return []
    raw.sort()
    merged: list[tuple[int, int]] = []
    for s, e in raw:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def analyze(
    text: str,
    rules: list[Rule],
    dictionary: dict[str, str],
    sents: list[tuple[int, int, str]],
    *,
    dash_profile: str = "all",
    protected_spans: Optional[list[tuple[int, int]]] = None,
    rule_overrides: Optional[dict[str, dict[str, Any]]] = None,
    # Phase B: optional document-scope hooks for the abbreviations module.
    # When ``abbr_state`` is None the per-paragraph analyser only fires
    # paragraph-local rules (Do_Not_Use + AB09 + AB13). The router pre-
    # computes ``abbr_state`` via ``abbreviations.build_document_state`` and
    # threads these kwargs per paragraph so first-use / AB01 / AB02 / AB04 /
    # AB05 / AB10 can fire with full cross-paragraph awareness.
    para_idx: int = 0,
    abbr_state: Optional[dict[str, Any]] = None,
    audience: str = "general",
    min_uses: int = 2,
    para_roles: Optional[dict[int, dict]] = None,
    medical_style_profile: str = "All",
    document_variant: str = "en-GB",
    # LWW-NE workbook (Phase 2): project context used by the workbook's
    # per-row filter. ``project_profile_keys`` carries the project's
    # existing style profiles (uk/us/ama/apa/chicago/canadian). An
    # ``is_lww_ne_project`` flag is derived by the router from the
    # project's term_list assignments (True when LWW_NE term list is
    # assigned). Both default to safe-no-op values so legacy callers
    # continue to work unchanged.
    project_profile_keys: Optional[list[str]] = None,
    is_lww_ne_project: bool = False,
    # Basic Grammar workbook (420 rules). ``basic_grammar_state`` is the
    # pre-computed document-scope counter dict from
    # ``basic_grammar.build_document_state``; required by GK-001 / GK-002
    # / GK-003 and ignored by every other rule. When None the document-
    # scope detectors silently emit no findings — regex + para-scope
    # rule-based rules still run normally.
    basic_grammar_state: Optional[dict[str, Any]] = None,
    # Genus-Species validation workbook. ``genus_species_state`` is the
    # pre-computed first-full-use map from
    # ``genus_species.build_document_state`` — required by GS-001 /
    # GS-003 (first-use detection + italic reminder). When None the
    # detector treats every paragraph as if the species is first-use,
    # which produces conservative extra reminders but never a wrong
    # rewrite; the router always pre-computes this, so the None branch
    # only matters for legacy callers.
    genus_species_state: Optional[dict[str, Any]] = None,
    # Project-Specific Terms — per-project configuration passed in by
    # the router (built once per analyze from ``Project.file_details``).
    # When None, enabled=False, or no terms are selected, the detector
    # silently emits nothing, so projects without a configuration pay
    # zero runtime cost.
    project_specific_state: Optional[dict[str, Any]] = None,
) -> list[Finding]:
    """Runs all enabled rules over paragraph text and returns de-conflicted findings.

    ``dash_profile`` / ``protected_spans`` / ``rule_overrides`` are optional
    kwargs with backward-compatible defaults so pre-Scope-C callers keep
    working untouched. When ``rule_overrides`` is provided, it applies on
    top of both profile rules (``Rule.enabled`` → skipped if override says
    False) AND workbook rules (threaded to ``hyphen_dash.analyze_hyphen_dash``).
    """
    if not text or not text.strip():
        return []

    if protected_spans is None:
        try:
            protected_spans = hyphen_dash.build_protected_spans(
                text, dash_profile=dash_profile,
            )
        except Exception:
            logger.exception("hyphen_dash.build_protected_spans failed; proceeding with empty span list")
            protected_spans = []

    overrides = rule_overrides or {}

    def _rule_enabled(r: Rule) -> bool:
        """Project override wins over the rule file's enabled flag."""
        o = overrides.get(r.id)
        if o and "enabled" in o:
            return bool(o["enabled"])
        return r.enabled

    findings: list[Finding] = []
    for r in rules:
        if not _rule_enabled(r):
            continue
        if r.id in _META_RULE_IDS:
            # Meta-toggles are gating flags, not analysable rules.
            continue
        if r.type == "regex":
            findings.extend(run_regex_rule(r, text))
        elif r.type == "dictionary":
            findings.extend(run_dictionary_rule(r, text, dictionary))
        elif r.type == "function":
            findings.extend(run_function_rule(
                r, sents, text=text,
                para_role=(para_roles or {}).get(para_idx),
            ))

    mc_toggles = _resolve_manuscript_core_toggles(rules)
    findings.extend(run_manuscript_core_rules(text, **mc_toggles))

    # Workbook-driven hyphen & en-dash detection.
    try:
        findings.extend(hyphen_dash.analyze_hyphen_dash(
            text, dash_profile=dash_profile, protected_spans=protected_spans,
            rule_overrides=overrides,
        ))
    except Exception:
        # Never let a workbook glitch break the whole analyze pass; existing
        # rule families still produce findings so the user isn't blocked.
        logger.exception("hyphen_dash.analyze_hyphen_dash failed; skipping this workbook for this paragraph")

    # Abbreviations workbook — Phase A fires Do_Not_Use regex rules
    # per-paragraph; Phase B adds AB01/AB02/AB04/AB05/AB09/AB10/AB13
    # on top when the caller provides pre-computed ``abbr_state``.
    try:
        findings.extend(abbreviations.analyze_abbreviations(
            text,
            para_idx=para_idx,
            audience=audience,
            min_uses=min_uses,
            document_state=abbr_state,
            rule_overrides=overrides,
            para_roles=para_roles,
            project_profile_keys=project_profile_keys,
        ))
    except Exception:
        logger.exception("abbreviations.analyze_abbreviations failed; skipping this workbook for this paragraph")

    # Medical Terminology workbook — Detect_List phrase/word lookup +
    # Spelling_Patterns regex + Confusable_Terms paragraph-scoped context
    # scan. Shares the Scope-C override map so projects can disable any
    # individual medical rule by id. ``medical_style_profile`` gates the
    # three editorial subprofiles (US spelling, Possessive, Nonpossessive);
    # default 'All' keeps those subprofiles silent until the project opts in.
    try:
        findings.extend(medical_terms.analyze_medical_terms(
            text,
            para_idx=para_idx,
            style_profile=medical_style_profile,
            rule_overrides=overrides,
        ))
    except Exception:
        logger.exception("medical_terms.analyze_medical_terms failed; skipping this workbook for this paragraph")

    # UK/US Spelling workbook — direction-aware regional spelling check.
    # Flags words that use the wrong-regional spelling for the project's
    # ``document_variant`` (en-US / en-GB / en-GB-oxendict). Replaces the
    # legacy hardcoded UK_US_PAIRS iteration above. Honours the same
    # MC_UK_US meta-toggle so profiles that disabled UK/US stay silent.
    # Scope-C overrides apply per entry_id (SV-00001 … SV-01329).
    if mc_toggles.get("enable_uk_us", True):
        try:
            findings.extend(uk_us_spelling.analyze_uk_us_spelling(
                text,
                document_variant=document_variant,
                rule_overrides=overrides,
            ))
        except Exception:
            logger.exception("uk_us_spelling.analyze_uk_us_spelling failed; skipping this workbook for this paragraph")

    # LWW-NE workbook (Phase 2) — per-row filter driven by
    # ``project_profile_keys`` (APA/AMA via profile_keys) +
    # ``is_lww_ne_project`` (derived by router from term_list
    # assignment). Generic-tagged rows fire in every project regardless
    # of the filter (Decision 8). Scope-C overrides apply per
    # ``LWW-NE-{source_term}`` rule id. Four safety layers inside the
    # analyser already enforce Q4-Q7 (quarantined / annotation-
    # unclarified / editor_hint / Unknown-confidence) exclusions.
    try:
        findings.extend(lww_ne.analyze_lww_ne(
            text,
            project_profile_keys=project_profile_keys,
            is_lww_ne_project=is_lww_ne_project,
            rule_overrides=overrides,
        ))
    except Exception:
        logger.exception("lww_ne.analyze_lww_ne failed; skipping this workbook for this paragraph")

    # Basic Grammar workbook — 343 executable rules (337 regex +
    # 6 rule-based) producing findings under the Grammar and
    # Punctuation and Capitalization chips. Style-dependent rules
    # gate on ``document_variant`` inside the analyser. Scope-C
    # overrides apply per workbook rule_id.
    try:
        findings.extend(basic_grammar.analyze_basic_grammar(
            text,
            document_state=basic_grammar_state,
            document_variant=document_variant,
            rule_overrides=overrides,
        ))
    except Exception:
        logger.exception("basic_grammar.analyze_basic_grammar failed; skipping this workbook for this paragraph")

    # Genus-Species validation workbook. Produces findings under the
    # dedicated ``genus_species`` engine category (new sidebar chip in
    # the Language Editor). Rule IDs GS-001…GS-005 cover first-use
    # expansion, capitalisation, italic reminders, ambiguous abbrev,
    # and Salmonella serovar / nomenclature review.
    try:
        findings.extend(genus_species.analyze_genus_species(
            text,
            document_state=genus_species_state,
            para_idx=para_idx,
            rule_overrides=overrides,
        ))
    except Exception:
        logger.exception("genus_species.analyze_genus_species failed; skipping this workbook for this paragraph")

    # Project-Specific Terms — per-project consistency checks. Empty
    # state silently emits no findings so projects without a
    # configuration pay nothing. Independent category so the sidebar
    # chip count stays separate from every workbook family.
    try:
        findings.extend(project_specific.analyze_project_specific(
            text,
            document_state=project_specific_state,
            para_idx=para_idx,
            rule_overrides=overrides,
        ))
    except Exception:
        logger.exception("project_specific.analyze_project_specific failed; skipping this detector for this paragraph")

    # Filter against protected spans BEFORE overlap resolution so a
    # protected span never wins a tie-break and causes a legitimate
    # finding on an adjacent token to drop.
    findings = _filter_protected(findings, protected_spans)

    # Shared Punctuation / Capitalization false-positive gate. Runs
    # BEFORE overlap resolution so a dropped PU/CA row can't win the
    # overlap tie-break and silence a legitimate finding on the same
    # span. Drops identity suggestions, empty suggestions, and spans
    # whose text doesn't match ``original`` — the structural classes
    # that produce ``PU-017 | ( | Ignore``-style noise in the UI.
    # Non-PU/CA findings pass through untouched.
    findings = pu_ca_validator.validate_pu_ca_findings(findings, text)

    # Carve out ``genus_species`` findings from the overlap pass. They
    # legitimately coexist with ``medical_terms`` (and other) findings
    # on the same span — the medical_terms workbook already matches
    # ``Escherichia coli`` as a term, but the genus_species workbook
    # tells a different story (first-use, capitalisation, italics) that
    # a Term chip cannot express. Running them through resolve_overlaps
    # drops the GS finding because the MT one wins the tie-break; the
    # user then never sees the Genus-Species card. Side-step by
    # resolving overlaps only among non-GS findings, then appending
    # GS findings back in.
    #
    # Same carve-out for ``advisory`` findings. A sentence-level
    # advisory (SS-001 subordinate-clause fragment, SL001 long sentence,
    # SL005 passive voice, …) spans an entire clause and would otherwise
    # win ``resolve_overlaps``'s start-position tie-break against the
    # concrete word-level finding inside it — e.g. SS-001 on ``Which of
    # the findings is abnormal?`` was swallowing SV-004 ``findings is →
    # findings are`` because SS-001 starts earlier in the paragraph. An
    # advisory is a reviewer *hint* with no rewrite to apply; it must
    # never suppress an actionable finding on the same span. Advisories
    # still dedupe among themselves so two SS-* advisories on the same
    # clause collapse to one.
    gs_findings = [f for f in findings if f.category == "genus_species"]
    non_gs = [f for f in findings if f.category != "genus_species"]
    advisory_findings = [f for f in non_gs if f.advisory]
    concrete_findings = [f for f in non_gs if not f.advisory]
    resolved = (
        resolve_overlaps(concrete_findings)
        + resolve_overlaps(advisory_findings)
        + gs_findings
    )
    resolved = filter_markup_tag_findings(text, resolved)
    return _drop_identity_findings(resolved)


# Analysis-cache version. Bump this constant whenever a semantic change
# to the engine, any workbook JSON, or any rule module invalidates
# previously-cached findings. Included verbatim in the ``rules_hash``
# computation at the router layer so a bump instantly invalidates every
# existing ``language_edit_jobs`` cache row — the next analyze on each
# file re-runs the engine and backfills the cache with fresh results.
#
# Developer discipline: bump this when editing any file under
# ``app/processing/language_editing/`` in a way that changes finding
# output. Not bumping means stale results linger until the file bytes
# or user-visible configuration happens to change.
CACHE_VERSION: str = "v33"  # bumped for House-style gate unlock + document_variant resolver: ``basic_grammar._style_dependency_matches`` previously returned False for every rule tagged ``House style`` with a code comment claiming "needs explicit opt-in" — but no opt-in path ever existed, so SV-003 (``data is/was/has``), PU-013 (comma after ``e.g.``/``i.e.``), PU-016 (colon interrupting a clause), CA-007 (ALL-CAPS runs) and AR-014 (US agency after preposition) were silenced in every project despite being standard language conventions. Now treated same as ``No`` (always run); projects suppress individual rules through ``rule_overrides`` which already exists. Also replaced the two ``project_rules_cfg.get("document_variant") or "en-GB"`` fallbacks in ``language_edit.py`` with ``_resolve_document_variant`` — explicit project setting wins; absent that, ``profile_keys`` containing ``uk``/``canadian`` resolves to ``en-GB`` and everything else to ``en-US``. The old en-GB-for-everyone default silenced SV-019 collective-noun agreement, PU-010 US quote-punct convention and PU-020 US date format on every US project that hadn't explicitly set a variant, including the LWW / Wolters Kluwer titles that drove this fix. Previously v32: bumped for advisory-vs-concrete overlap carve-out: ``engine.analyze`` now resolves overlaps separately among advisory findings (SS-* subordinate-clause fragments, SL001 long sentence, SL005 passive voice, and every Basic Grammar rule with a null ``replacement`` column) and concrete findings. Previously ``resolve_overlaps`` sorted by ``(start, severity, end)`` and silently dropped SV-004 ``findings is → findings are``, PU-* punctuation fixes, AR-* article corrections, and CA-* capitalisation findings whenever an earlier-starting sentence advisory enclosed them. Field report (Jensen ch005 para 538 "Which of the findings is abnormal?") saw only the generic SS-001 subordinate-clause hint and never the actionable SVA rewrite. The carve-out mirrors the existing genus_species pattern; advisories still dedupe among themselves so two SS-* hints on the same clause collapse to one. Previously v31: bumped for Project-Specific Terms validation: new ``project_specific`` detector + engine category. Loads per-project configuration from ``Project.file_details['project_specific']`` (built once per analyze by the router) and emits one finding per selected-term match in each paragraph. Advisory-only when no preferred form is declared; actionable (suggestion = preferred form) when the CE marks exactly one row as preferred. Zero runtime cost on projects without a configuration — ``build_document_state`` returns ``enabled: False`` and the detector short-circuits. Default seed for the Jensen title ships 10 variants (A&O / A & O / A and O / Next Generation NCLEX style questions / Next-Generation NCLEX style questions / COMPREHENSIVE PHYSICAL EXAMINATION / For each potential nursing intervention / Collecting / Nurse Notes / Nurses’ Notes) — none activated by default; the CE selects which to validate. Previously v30: bumped for Punctuation / Capitalization false-positive gate: new ``pu_ca_validator`` module runs over every PU-* / CA-* finding immediately after per-paragraph analysis and drops identity suggestions (``original == suggestion`` after NFC+strip), empty suggestions, zero-width spans with surface text, and spans whose declared text doesn't match the paragraph slice. Direct fix for the field report "PU-017 | Para 45 | ( — only Ignore action": the lone-char advisory identity shape is now rejected at emit time. PU-017 itself has been rewritten to synthesise concrete sentence-span rewrites (insert the matching bracket at the sentence boundary) so legitimate unmatched-bracket findings still surface — with an Accept path — rather than being silenced alongside the no-op noise. Falls silent when no safe sentence boundary can be derived, honouring requirement #9 ("do not generate a misleading finding when the system cannot confidently establish a genuine issue"). Non-PU/CA findings pass through the gate untouched so no other workbook family is affected. Previously v29: bumped for Genus-Species GS-003 strict italic rule: the detector now fires ONLY when the binomial span contains at least one character in an explicitly-non-italic run (run.italic is False). Inherited italic (run.italic is None — common when a species style sets italic at the style level) is treated as possibly italic and does NOT fire, satisfying "if the scientific name is already correct, do not generate a finding". ``docx_io.build_italic_spans_by_para`` now returns ``{para_idx: {"italic": [...], "not_italic": [...]}}`` so the detector can read explicit non-italic coverage separately from explicit italic coverage.  Previously v28: bumped for Genus-Species GS-003 real-italic Track Changes: the finding now ships ``suggestion == original`` + ``advisory=False`` and the Track Changes export path routes GS-003 through the new ``docx_io.apply_italic_tracked_change`` (w:del wrapping the original span + w:ins whose rPr carries ``w:i`` and ``w:iCs``). No character content changes — the Accept flow applies real Word italic formatting as a tracked revision, no literal asterisks / markdown markers in the DOCX. The finding_sanitizer + is_advisory_finding_row both have an explicit GS-003 exemption so the identity-text finding reaches the UI as Case-1 (Accept / Edit / Highlight / Ignore).  Previously v27: bumped for Genus-Species GS-003 Track Changes fix: the italic-violation finding now ships ``suggestion == original`` + ``advisory=True`` (previously shipped ``suggestion = '*' + canonical + '*'`` which the Track Changes DOCX exporter wrote verbatim — reviewer reported ``~~Helicobacter pylori~~ *Helicobacter pylori*`` pasting literal asterisks). The required change is formatting, not text; reviewer applies italic in the editor and Highlight / Ignore track resolution.  Previously v26: bumped for Genus-Species GS-003 italic check: GS-003 now fires only when the organism's text is NOT fully italicised in the source DOCX, using per-paragraph italic character ranges computed by ``docx_io.build_italic_spans_by_para`` and threaded through the Genus-Species document state. A correctly-italicised binomial produces no finding (previously an advisory reminder fired on every first-use regardless of formatting, which the user correctly flagged as noise on correct text). Previously v25: bumped for Genus-Species validation workbook: new engine category ``genus_species`` producing GS-001…GS-005 findings (first-use expansion, capitalisation fix, italic reminder, ambiguous-abbreviation advisory, Salmonella serovar nomenclature review). Dataset loaded verbatim from ``config/profiles/genus_species.json`` (generated from ``Genus_species_database.xlsx``). Dedicated sidebar chip "Genus-Species" in the Language Editor.  Previously v24: bumped for Subject-Verb Agreement concrete suggestions: findings from SV-001…SV-019 now ship a one-word verb-form swap (``criteria was`` → ``criteria were``, ``patient were`` → ``patient was``, ``Does the results`` → ``Do the results``, ``I is`` → ``I am``, …) instead of an advisory identity highlight. The swap is driven by a per-rule direction table (sing_to_plural / plural_to_sing / special_I_am) + a shared verb-form map, so adding a future SV rule is a one-line change and no sentence is hardcoded. Advisory stays True only for rules without a declared direction (future-proof fallback).  Previously v23: bumped for Basic Grammar regex emit path: a workbook rule whose ``replacement`` column is empty / null (every Subject-Verb Agreement rule, "data as plural", several Common Misuse rows — their ``suggested_correction`` reads "Edit as in the corrected example; the editor decides") now emits findings with ``advisory=True``. Previously every such finding shipped ``original == suggestion`` and the shared ``finding_sanitizer`` dropped it as an identity finding, so reviewers never saw the Grammar → Subject-Verb Agreement subsection populated despite 19 READY_REGEX rules matching. The fix is generic (replacement-is-null detection, no rule-id or sentence allowlist) and matches the invariant already encoded in ``engine.is_advisory_finding_row``.  Previously v22: bumped for CA-005 / CA-003 / CA-004 / CA-006 / WC-012 / WC-013 internal case-transform sentinel fix: ``⇧`` / ``⇪`` / ``⇩`` are now interpreted as capitalise-initial / UPPERCASE / lowercase directives on the expanded body instead of leaking into the suggestion verbatim (field: ``CA-005 Hiv → ⇪Hiv`` pasted literal glyph on Accept). Shared ``finding_sanitizer.strip_internal_markers`` adds a defense-in-depth scrub for any future workbook that forgets the interpretation.  Previously v21: PU-017 count-balance: a paragraph whose opener count equals its closer count (per pair class, after masking URL / markup / list-marker spans) now emits NO PU-017 findings for that class. Directly implements the user requirement "do not generate an advisory when the punctuation is already correct" and ends the recurring ``(e.g. aspirin)`` field FP regardless of other content in the paragraph.  Previously v20: context-aware FP vectors masking: paragraph balance walk now skips characters inside URLs, inside <tag> markup chunks, and inside leading list markers (``(a)`` / ``1)`` / ``(iv)``); also recognises fullwidth （）as their own balanced class.  Previously v19: shared finding_sanitizer rollout: structural FP filter (NFC-identity, inverted span, zero-width-with-surface, empty suggestion, control chars) now runs across engine + spell_check + term_matcher through one audited surface.  Previously v18: AB05 first-use shape fix: lone bare abbreviations now suggest ``expansion (ABBR)`` instead of bare expansion, and AB01/AB03/AB05 apply the active style profile's country-initialism formatting (APA → U.S./U.K./U.N./E.U.). Every Detect_List regex (phrase AND whole_word types) now compiles with lookaround guards ``(?<![A-Za-z0-9_])<escaped>(?![A-Za-z0-9_])`` so a phrase-type term like ``e coli`` cannot match mid-word by stitching the trailing ``e`` of ``ulcerative`` and the leading ``coli`` of ``colitis``. QA reported this as a generic class affecting every one of the 420 phrase-type workbook rows. The lookaround form (rather than ``\b``) correctly handles source terms that start or end with non-word characters. Fully generic — no per-term code. Also bumped for AB01 plural-abbreviation definition recognition (v16): ``_find_abbreviation_occurrences`` and the definition-attribution loop now accept the workbook's ``plural_abbreviation`` surfaces and map them to the canonical abbr, so ``red blood cells (RBCs)`` / ``intensive care units (ICUs)`` are recognised as valid definitions. (Previous v15: AB05 Single-use fix; v14: WC rule_subcategory + editorial_hint; v13: SL002 URL / markup / labeled-note guards; v12: definition-detector Pattern-1 widening + LWW-NE idempotence; v11: AB14 expansion gate + AB03 glossary suppression; v10: SL003 shape guards + List-Paragraph role flag; v9: SL002 publisher heading suffixes + segmenter list-prefix guard + AB03 related_occurrence.)
# History (this line used to re-assign CACHE_VERSION and silently undo the
# v13–v17 bumps above): v12: footnote/endnote paragraphs are checked. v11 bumped for AB-rule semantic fixes: (1) AB14 ``case_of_expansion`` now gates on the corresponding abbreviation actually appearing in the document state — common nouns (Identification, History, Diagnosis, Hemoglobin, …) are no longer flagged when the author never uses the short form; (2) ``_is_sentence_initial`` widened to recognise bullet / enumerated / markup-tag scaffolding so AB14 skips sentence-start tokens in list items; (3) AB03 glossary suppression — ``_is_glossary_paragraph`` detects ``<TFN>CT, computed tomography; MRI, magnetic resonance imaging.`` legend / abbreviation-key paragraphs and skips them in ``build_document_state`` so a TFN appearing earlier in document order no longer makes AB03 flag the real main-text definition. (Previous v10: SL003 shape guards + List-Paragraph role flag; v9: SL002 publisher heading suffixes + segmenter list-prefix guard + AB03 related_occurrence.)


# Rule IDs that emit findings with ``original == suggestion`` on
# purpose. They highlight a passage for reviewer attention rather than
# proposing a rewrite, so the identity filter preserves them and the
# serializer surfaces an ``advisory`` flag to the client. The frontend
# uses this flag to drop the diff view + Accept/Edit actions (no
# suggestion to apply) while keeping Highlight / Ignore.
#
# Two kinds of IDs sit here:
#   * The raw function names (``max_sentence_length`` / ``passive_voice``)
#     — safe default if a profile authored a rule without an explicit id.
#   * Profile-assigned IDs. Every shipped style profile (uk / us / apa
#     / ama / chicago / canadian / medical_pharmaceutical) uses
#     ``SL001`` for ``max_sentence_length`` and ``SL005`` for
#     ``passive_voice``. These are the IDs that land in ``rule_id`` on
#     every persisted Finding row, so the GET /findings serializer
#     must recognise them to derive ``advisory=True``.
#
# If a new profile ever binds a different id to one of the advisory
# functions, add that id here too — otherwise findings from that
# profile will render in the frontend as Case 1 (diff + Accept) even
# though they ship original == suggestion by design.
ADVISORY_RULE_IDS: frozenset[str] = frozenset({
    "max_sentence_length", "passive_voice",
    "SL001", "SL005",
})

# Entire finding categories that are advisory. Term-matcher highlights
# ("Term from list: …") have no replacement by design — the finding IS
# the list membership, not a rewrite — so they're treated the same as
# the rule-level advisories above.
ADVISORY_CATEGORIES: frozenset[str] = frozenset({"term"})


def is_advisory_finding(rule_id: str, category: str) -> bool:
    """True when the finding is informational — ``original`` equals
    ``suggestion`` on purpose, with nothing for the reviewer to accept.
    Covers two groups:
      * rule-level — max_sentence_length, passive_voice
      * category-level — term (term_matcher view-only highlights)

    Called by the engine identity filter (preserve advisory findings),
    the router term/typo aggregation loops (skip the identity check
    for category=='term'), and the GET /findings serializer (surface
    the ``advisory`` flag so the frontend hides Accept/Edit and the
    diff view).
    """
    return rule_id in ADVISORY_RULE_IDS or category in ADVISORY_CATEGORIES


def is_advisory_finding_row(
    rule_id: str, category: str, original: str, suggestion: str,
) -> bool:
    """Row-level advisory classification for the GET /findings serializer.

    Extends :func:`is_advisory_finding` with the sanitizer invariant:
    any persisted row whose ``original`` equals ``suggestion`` (after
    whitespace trim) MUST be advisory, because the shared
    ``finding_sanitizer`` drops every non-advisory identity finding at
    emit time. This catches every rule-based advisory detector (PU-017
    unbalanced brackets, GK-001 / GK-002 / GK-003 doc-scope consistency,
    any future ``advisory=True`` emit) without requiring the rule id
    to be hardcoded into ``ADVISORY_RULE_IDS``.

    Without this check, the frontend's ``isAdvisoryIdentity`` returned
    False for PU-017 rows (and friends), so the UI fell into Case-1
    diff layout and rendered ``( → (`` instead of the Case-2 message-
    only highlight. See LanguageReviewPage ``isAdvisoryIdentity`` for
    the UI contract.
    """
    if is_advisory_finding(rule_id, category):
        return True
    # GS-003 is a formatting-only finding: ``original == suggestion``
    # by design (text is unchanged, only w:rPr/w:i is added on export).
    # The generic "any identity row ⇒ advisory" fallback would push
    # it into the UI's Case-2 Highlight+Ignore layout, hiding the
    # Accept button the reviewer needs to approve the italic tracked
    # change. Explicit exemption keeps it in Case-1 (Accept/Edit).
    if rule_id == "GS-003":
        return False
    return (original or "").strip() == (suggestion or "").strip()


# Backwards-compatible alias — callers that only know the rule_id can
# still use this. Prefer ``is_advisory_finding(rule_id, category)`` in
# new code.
def is_advisory_rule(rule_id: str) -> bool:
    return rule_id in ADVISORY_RULE_IDS


def is_identity_suggestion(original: str, suggestion: str) -> bool:
    """Whitespace-normalised identity check used by the engine filter
    and by the router pipeline for non-engine finding sources
    (``spell_check``, ``term_matcher``).

    Case-sensitive — case-only differences (``icu`` → ``ICU``,
    ``Covid`` → ``COVID``) are legitimate corrections and must pass
    through. Comparison uses ``str.strip()`` so a bare leading/trailing
    whitespace delta is treated as a no-op; meaningful internal
    whitespace changes still differ.
    """
    return original.strip() == suggestion.strip()


def _drop_identity_findings(findings: list[Finding]) -> list[Finding]:
    """Thin shim retained for backward compatibility. Delegates to the
    shared :func:`finding_sanitizer.sanitize_findings` which applies
    the identity check PLUS every other structural false-positive
    guard (inverted spans, zero-width spans with surface text, empty
    suggestion on actionable findings, control-character surfaces).

    Advisory findings (``max_sentence_length`` / ``passive_voice`` /
    ``category=='term'``) deliberately ship ``original == suggestion``
    and are preserved — the sanitizer skips the identity + empty-
    suggestion checks for anything ``is_advisory_finding`` flags.
    """
    from app.processing.language_editing import finding_sanitizer as _fs
    return _fs.sanitize_findings(
        findings,
        is_advisory=lambda f: is_advisory_finding(f.rule_id, f.category),
    )
