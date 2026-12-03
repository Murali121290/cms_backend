"""
Sentence-level checks registered as callable function rules for Ninja Inkflow.
"""
import re
from typing import Callable, Any
from .rules import Finding, Rule

FUNCTIONS: dict[str, Callable[[str, int, Rule, dict[str, Any]], list[Finding]]] = {}


def register(name: str):
    """Decorator to register function rules by name."""
    def deco(fn: Callable[[str, int, Rule, dict[str, Any]], list[Finding]]):
        FUNCTIONS[name] = fn
        return fn
    return deco


@register("max_sentence_length")
def max_sentence_length(sent: str, off: int, rule: Rule, params: dict[str, Any]) -> list[Finding]:
    limit = params.get("limit", 40)
    word_tokens = re.findall(r"\w+", sent)
    n = len(word_tokens)
    if n > limit:
        t = sent.strip()
        return [Finding(
            rule_id=rule.id,
            category="sentence",
            start=off,
            end=off + len(sent),
            original=t,
            suggestion=t,
            message=f"Long sentence ({n} words > {limit}). Consider splitting.",
            severity=rule.severity or "suggestion",
            autofixable=False,
            advisory=True,
        )]
    return []


# Characters that legitimately close a sentence. Beyond the ASCII
# ``.!?:;"')]`` the publisher-authored manuscripts routinely end dialogue
# with the curly close-quote ``”`` or the horizontal ellipsis ``…``,
# and bibliography / caption prose with a closing bracket. Treat all of
# these as "already terminated" so the rule never asks the reviewer to
# add ``.`` after an existing valid closer.
_TERMINAL_PUNCT_CHARS = frozenset(
    '.!?:;'      # ASCII sentence terminators / separators
    '"\')]}'     # ASCII close quote / bracket / paren / brace
    '…'          # U+2026 horizontal ellipsis (end of trailed-off speech)
    '”’'       # U+201D/U+2019 right double / single curly quote
)

# Bullet / dingbat glyphs that mark a list-item fragment. A paragraph
# starting with any of these — followed by whitespace — is intentionally
# a fragment ("• Weakness", "■ No bleeding, crepitus, or edema") and
# must not be flagged as missing a sentence terminator.
_BULLET_CHARS = frozenset('•■☐☒○●▪▫□◆◇►▶⁃‣⦁')

# Leading markup tag (``<CJC-TTL>``, ``<H1>``, ``<T1>``, ``<FIG-LEG>``,
# ``<Icon Here>``). Common in publisher templates — strip before the
# sentence-worthiness heuristics look at the visible text.
_LEADING_MARKUP_TAG_RE = re.compile(r"^\s*<[^>]+>")

# Enumerated list prefix: ``A.`` / ``B.`` / ``1.`` / ``10.`` / ``I.``
# followed by whitespace (space OR tab). Catches multiple-choice answer
# options, numbered step lists, and Roman-numeral list items. We DON'T
# match a single bare letter or digit — the ``.`` before whitespace is
# the signal that this is a list item, not the start of a sentence.
_ENUM_LIST_PREFIX_RE = re.compile(
    r"^\s*(?:[A-Za-z]|\d{1,3}|[IVXLCDM]+)\.(?=[\s\t]|$)"
)

# URL / email / DOI / filename token recognisers for the sentence end.
# Editorial convention: a sentence that trails off into a URL
# (``Visit https://example.com``) or email address
# (``Contact admin@example.com``) does NOT get a period appended —
# a trailing ``.`` fuses into the URL and breaks link detection.
# Match the LAST non-whitespace token of the sentence against these
# patterns.
_URL_LIKE_TOKEN_RE = re.compile(
    r"(?:"
    r"https?://|ftp://|www\.|doi\.org/|doi:"      # URL scheme / prefix
    r"|\b\S+@\S+\.[A-Za-z]{2,}"                     # email
    r"|\b10\.\d{4,9}/\S+"                            # DOI bare
    r"|\b\S+\.(?:com|org|net|edu|gov|io|co|uk|de|fr|jp|cn|ru|au|ca|us|edu)\b"
    r")",
    re.IGNORECASE,
)

# Labeled-note paragraph (``ANALYSIS: Impaired GI function`` /
# ``PALPATION: Tenderness noted …``). A publisher-authored clinical
# note or structured key: value block where the opening token is an
# ALL-CAPS label followed by a colon and whitespace. The content is
# conventionally fragmentary — the author may not terminate the final
# line, and forcing one would wrongly editorialise a structured note.
# Accepts optional leading markup tag so Jensen's ``<CJC-TXT>`` /
# ``<CJC-NN-TXT>`` wrappers don't block detection.
_LABELED_NOTE_RE = re.compile(
    r"^\s*(?:<[^>]+>\s*)*"
    r"[A-Z][A-Z0-9][A-Z0-9 /\-]*:[ \t]"
)


def _strip_structural_prefix(text: str) -> str:
    """Peel leading markup tags, bullet glyphs, and enumerated list
    prefixes so the remaining shape can be inspected for sentence-vs-
    label semantics. Applied iteratively so ``<CJC-TTL><UNFIG 21-1>``
    (two consecutive tags) both get stripped."""
    t = text
    while True:
        m = _LEADING_MARKUP_TAG_RE.match(t)
        if not m:
            break
        t = t[m.end():].lstrip()
    if t and t[0] in _BULLET_CHARS:
        t = t[1:].lstrip()
    m = _ENUM_LIST_PREFIX_RE.match(t)
    if m:
        t = t[m.end():].lstrip()
    return t


def _looks_like_label_fragment(text: str) -> bool:
    """True when ``text`` is a label / heading / list-item fragment
    rather than a prose sentence. Two independent signals:
      * After stripping leading markup tags, bullets, and enumerated
        list prefixes, the remainder carries no lowercase letter —
        matches the publisher all-caps heading convention
        (``CLINICAL JUDGMENT CASE``, ``SAFETY ALERT``,
        ``LEARNING OBJECTIVES``). Even one lowercase letter means
        it's prose and the predicate returns False.
      * The ORIGINAL text started with a bullet / enum-list prefix —
        a list-item fragment regardless of its content case
        (``• Weakness``, ``A.<TAB>Lachman test``). The user
        intentionally omitted the period on short list items; adding
        one would be editorially wrong.
    Returns False for empty strings so a caller that passes a trimmed
    sentence doesn't accidentally hide genuine prose issues."""
    if not text:
        return False
    original_leader = text.lstrip()
    # Strip any leading markup tag before checking the leader — the
    # leader may itself be the markup wrapper (e.g. ``<BX2-H1>``).
    leader_check = original_leader
    while True:
        m = _LEADING_MARKUP_TAG_RE.match(leader_check)
        if not m:
            break
        leader_check = leader_check[m.end():].lstrip()
    if leader_check and leader_check[0] in _BULLET_CHARS:
        return True
    if _ENUM_LIST_PREFIX_RE.match(leader_check):
        return True
    stripped = _strip_structural_prefix(text).strip()
    if not stripped:
        return True
    if not any(ch.islower() for ch in stripped):
        return True
    return False


@register("terminal_punctuation")
def terminal_punctuation(sent: str, off: int, rule: Rule, params: dict[str, Any]) -> list[Finding]:
    t = sent.rstrip()
    if not t:
        return []
    last = t[-1]
    # Already-closed punctuation (period, question mark, exclamation,
    # close quote, ellipsis, closing bracket / brace / paren) — no
    # terminal is missing.
    if last in _TERMINAL_PUNCT_CHARS:
        return []
    # A trailing comma indicates a bulleted / numbered fragment that
    # continues on the next line. Adding ``.`` would produce ``,.``
    # which is never correct; skip.
    if last == ',':
        return []
    # Label / heading / list-fragment shape — not a sentence. Covers
    # the publisher all-caps heading pattern, bulleted list items, and
    # multiple-choice option fragments.
    if _looks_like_label_fragment(sent):
        return []
    # Measurement / unit fragment — paragraphs like ``>12cm`` or
    # ``1-4 cm`` are data cells, not prose. Adding ``.`` after the unit
    # symbol would produce ``cm.`` / ``mm.`` which is editorially wrong.
    if _is_measurement_fragment(sent):
        return []
    # Parenthetical stage direction (``(pauses)``) emitted as its own
    # sentence by the segmenter after a preceding ``?`` or ``.``. Not
    # a prose sentence.
    if _is_parenthetical_sentence(sent):
        return []
    # Paragraph-shape guard: if the WHOLE paragraph this sentence lives
    # in is a list item (starts with a bullet or enumerated-list prefix
    # like ``8.<TAB>``), its continuation sentences deliberately trail
    # off into the next paragraph (``…you ask the patient to`` followed
    # by answer options A/B/C/D). Flagging those would ask the reviewer
    # to force-terminate a listing that the author wrote as an open
    # stem on purpose. The paragraph text is threaded through
    # ``run_function_rule`` under ``_paragraph_text``; when absent (older
    # callers), behaviour falls back to the sentence-only shape check
    # above.
    para_text = (params or {}).get("_paragraph_text") or ""
    if para_text and _looks_like_list_paragraph(para_text):
        return []
    # Paragraph-role guard: ``classify_paragraphs`` flags Word's built-in
    # ``List Paragraph`` / ``List Bullet`` / ``List Number`` styles and
    # publisher ``BL-*`` / ``NL-*`` / ``RQ-NL-*`` conventions with
    # ``is_list_item=True``. Those paragraphs carry the bullet / numeral
    # via Word's list engine so the text has no inline marker character
    # the shape-only guards can see. Honouring the role flag suppresses
    # SL002 on ``Inadequate fluid volume`` / ``Lumbar region`` / etc.
    para_role = (params or {}).get("_paragraph_role") or {}
    if para_role.get("is_list_item"):
        return []
    # URL / email / DOI ending — the sentence trails off into a
    # structured token where a trailing ``.`` would fuse into the
    # URL (``Visit https://example.com.`` breaks the link). Editorial
    # convention is to leave these un-terminated.
    if _ends_with_url_like_token(t):
        return []
    # Labeled note / clinical-note shape — paragraph opens with
    # ``LABEL:`` (``ANALYSIS:``, ``PALPATION:``, ``RECOMMENDATIONS:``).
    # These are structured key: value notes, not prose sentences. Skip
    # every sentence inside such a paragraph.
    if para_text and _looks_like_labeled_note(para_text):
        return []
    return [Finding(
        rule_id=rule.id,
        category="sentence",
        start=off + len(t) - 1,
        end=off + len(t),
        original=last,
        suggestion=last + ".",
        message="Sentence may be missing terminal punctuation.",
        severity=rule.severity or "warning",
        autofixable=False
    )]


def _ends_with_structured_token(text: str) -> bool:
    """True when the last non-whitespace token of ``text`` is a
    structured (non-prose) token where appending ``.`` would corrupt
    the content:

      * URL / email / DOI / domain (``https://…``, ``admin@foo.com``,
        ``doi.org/10.1000/xyz``) — a trailing ``.`` fuses into the URL
        and breaks downstream link detection.
      * Markup tag (``</p>``, ``<br/>``, ``<CJC-TTL>``) — the author
        closed the sentence with structural markup, not prose. The
        enclosing document already separates blocks; no ``.`` is
        needed.
      * Placeholder shapes commonly found in publisher templates
        (``{{foo}}``, ``[[bar]]``, ``[TBD]``, ``<<Insert Figure>>``).

    Extracted as its own predicate so the rule can be re-used from any
    future period-adding check (basic_grammar, LWW-NE, etc.). Purely
    syntactic — matches any URL / markup shape, not a specific domain
    or tag name."""
    t = text.rstrip()
    if not t:
        return False
    # Last whitespace-delimited token.
    last_sp = t.rfind(" ")
    last_tab = t.rfind("\t")
    cut = max(last_sp, last_tab)
    tail = t[cut + 1:] if cut >= 0 else t
    if not tail:
        return False
    if _URL_LIKE_TOKEN_RE.search(tail):
        return True
    # Markup / placeholder: last token starts with an opener (``<`` /
    # ``{`` / ``[``) and ends with the matching closer. Covers
    # bare-tag endings like ``Replace {{foo}}``, ``The field is [TBD]``.
    opener_closer = {"<": ">", "{": "}", "[": "]"}
    first_ch = tail[0]
    last_ch = tail[-1]
    expected = opener_closer.get(first_ch)
    if expected and last_ch == expected:
        return True
    # Markup tag flush against prose (``<p>Some text</p>`` — the last
    # whitespace-token is ``text</p>`` which doesn't start with ``<``).
    # Recognise the tag ending by scanning backward from the end: if
    # the last non-whitespace char is ``>`` and the matching ``<``
    # appears without another ``>`` between them, the sentence ends
    # inside a tag.
    if last_ch == ">":
        close_open = t.rfind("<")
        close_close_prev = t.rfind(">", 0, len(t) - 1)
        if close_open > close_close_prev:
            return True
    return False


# Backwards-compatible alias — earlier calls used the URL-specific name.
_ends_with_url_like_token = _ends_with_structured_token


def _looks_like_labeled_note(para_text: str) -> bool:
    """True when the paragraph is a clinical / structured note that
    opens with an ALL-CAPS label and a colon (``ANALYSIS: Impaired GI
    function`` / ``PALPATION: Tenderness noted …`` /
    ``RECOMMENDATIONS: Continue therapy``). Covers the Jensen CJC-TXT
    / CJC-NN-TXT style (Clinical Judgment Case narrative) and any
    publisher convention that uses ``LABEL:`` as a structural prefix.

    Accepts an optional leading markup tag (``<CJC-TXT>``) so Jensen's
    tag-wrapped paragraphs register. The label must be ALL-CAPS and
    at least two characters so ordinary ``Name: value`` prose
    (``John: hello``) doesn't accidentally match."""
    if not para_text:
        return False
    return bool(_LABELED_NOTE_RE.match(para_text))


def _looks_like_list_paragraph(para_text: str) -> bool:
    """True when the paragraph's leading non-whitespace content is a
    bullet glyph or an enumerated list prefix (``A.\\t`` / ``1.\\t`` /
    ``IV.\\t``). Used to suppress terminal-punctuation findings on the
    continuation sentences of a numbered list item whose stem spans
    the next paragraph's answer options."""
    t = para_text.lstrip()
    while True:
        m = _LEADING_MARKUP_TAG_RE.match(t)
        if not m:
            break
        t = t[m.end():].lstrip()
    if not t:
        return False
    if t[0] in _BULLET_CHARS:
        return True
    if _ENUM_LIST_PREFIX_RE.match(t):
        return True
    return False


URL_PAT = re.compile(r"https?://|www\.|doi\.org|10\.\d{4,9}/|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.I)
ABBREV_PAT = re.compile(r"^(?:e\.g\.|i\.e\.|vs\.|et al\.|vol\.|no\.|p\.|pp\.|ref\.|fig\.|eq\.|dr\.|prof\.|mr\.|mrs\.|ms\.|v\d|i\d|\d)", re.I)
INITIALS_PAT = re.compile(r"\b[A-Z]\.(?:[A-Z]\.)*|\b[A-Z]\.,")

# A standalone sentence consisting wholly of parenthetical content —
# e.g. a stage direction ``(pauses)`` emitted as its own "sentence" by
# the segmenter after a preceding ``?`` or ``.`` — is NOT a prose
# sentence and should not have its first interior letter capitalised.
# We also recognise the Unicode full-width parens for completeness.
_PARENTHETICAL_SENTENCE_RE = re.compile(r"^\s*[\(（][^)）]*[\)）]\s*$")

# Measurement / unit fragment: paragraphs that are essentially a
# numeric value with a trailing unit symbol (``>12cm`` / ``1-4 cm`` /
# ``≥ 20 mm``). Short, dominated by digits / operator characters, with
# at most a few letters that make up the unit abbreviation. Firing
# start_capital on these would ask the reviewer to capitalise the unit
# ("Cm" / "Mm") which is wrong.
_MEASUREMENT_FRAGMENT_RE = re.compile(
    r"^\s*[<>≤≥≈~±]?\s*\d+(?:[.,]\d+)?"
    r"(?:\s*[\-–—to]+\s*\d+(?:[.,]\d+)?)?"
    r"\s*[A-Za-zµμ°%]{0,4}\s*$"
)


def _is_parenthetical_sentence(sent: str) -> bool:
    return bool(_PARENTHETICAL_SENTENCE_RE.match(sent or ""))


def _is_measurement_fragment(text: str) -> bool:
    return bool(_MEASUREMENT_FRAGMENT_RE.match(text or ""))


@register("start_capital")
def start_capital(sent: str, off: int, rule: Rule, params: dict[str, Any]) -> list[Finding]:
    stripped = sent.lstrip()
    if not stripped:
        return []
    # Guard against display quotes, tags, numbers, URLs, initials,
    # abbreviations, and parenthetical stage directions at sentence
    # start. ``(`` is added to the leading-char skip so a standalone
    # ``(pauses)`` sentence — produced by the segmenter when a
    # preceding sentence ends with ``?`` and the stage direction
    # follows — never triggers capitalisation of the first interior
    # letter.
    if stripped[0] in ('"', "'", '“', '‘', '”', '’', '<', '(', '（') \
            or URL_PAT.search(stripped[:35]) \
            or ABBREV_PAT.search(stripped[:15]):
        return []
    # Label / heading / list-fragment shape — same predicate the SL002
    # check uses. A paragraph that is a bare label (``CLINICAL JUDGMENT
    # CASE``) or a bullet / enumerated list item (``• home and money
    # management,`` / ``A.\tLachman test``) is not a sentence and
    # shouldn't be capitalised for "sentence start".
    if _looks_like_label_fragment(sent):
        return []
    # Measurement-only fragment (``>12cm`` / ``1-4 cm``) — a unit
    # symbol is NOT a word to be capitalised.
    if _is_measurement_fragment(sent):
        return []
    # Parenthetical stage direction (``(pauses)``) emitted as its own
    # sentence — not a prose sentence.
    if _is_parenthetical_sentence(sent):
        return []
    # Paragraph-shape guard: list-item paragraph whose continuation
    # sentences start lowercase by design (e.g. ``• home and money
    # management,`` under a bulleted-list stem).
    para_text = (params or {}).get("_paragraph_text") or ""
    if para_text and _looks_like_list_paragraph(para_text):
        return []
    # Paragraph-role guard: Word's built-in ``List Paragraph`` and
    # publisher ``BL-*`` / ``NL-*`` / ``RQ-NL-*`` styles carry no
    # inline bullet / numeral in the text run; honour the
    # classify_paragraphs ``is_list_item`` flag so SL003 skips them
    # anyway.
    para_role = (params or {}).get("_paragraph_role") or {}
    if para_role.get("is_list_item"):
        return []
    m = re.search(r"[A-Za-z]", sent)
    if m and sent[m.start()].islower():
        ctx = sent[max(0, m.start() - 10):min(len(sent), m.start() + 25)]
        if URL_PAT.search(ctx) or "://" in ctx or "@" in ctx or "doi" in ctx.lower() or INITIALS_PAT.search(ctx):
            return []
        i = off + m.start()
        orig_char = sent[m.start()]
        return [Finding(
            rule_id=rule.id,
            category="sentence",
            start=i,
            end=i + 1,
            original=orig_char,
            suggestion=orig_char.upper(),
            message="Sentence should start with a capital letter.",
            severity=rule.severity or "warning",
            autofixable=True
        )]
    return []


WORDY_PHRASES = {
    r"\bin order to\b": "to",
    r"\bdue to the fact that\b": "because",
    r"\ba large number of\b": "many",
    r"\bin the event that\b": "if",
    r"\bat this point in time\b": "now",
    r"\bin spite of the fact that\b": "although"
}


@register("wordiness")
def wordiness(sent: str, off: int, rule: Rule, params: dict[str, Any]) -> list[Finding]:
    out = []
    phrase_map = params.get("wordy_phrases", WORDY_PHRASES)
    for pat, repl in phrase_map.items():
        for m in re.finditer(pat, sent, re.I):
            out.append(Finding(
                rule_id=rule.id,
                category="sentence",
                start=off + m.start(),
                end=off + m.end(),
                original=m.group(0),
                suggestion=repl,
                message=f"Wordy phrase; prefer '{repl}'.",
                severity=rule.severity or "suggestion",
                autofixable=True
            ))
    return out


@register("passive_voice")
def passive_voice(sent: str, off: int, rule: Rule, params: dict[str, Any]) -> list[Finding]:
    out = []
    pattern = r"\b(is|are|was|were|be|been|being)\s+(\w+ed|written|done|made|shown|given|taken|seen|held|found)\b"
    for m in re.finditer(pattern, sent, re.I):
        out.append(Finding(
            rule_id=rule.id,
            category="sentence",
            start=off + m.start(),
            end=off + m.end(),
            original=m.group(0),
            suggestion=m.group(0),
            message="Possible passive voice; consider an active construction.",
            severity=rule.severity or "suggestion",
            autofixable=False,
            advisory=True,
        ))
    return out
