"""Per-option replacements for CE checklist rules (CE_rules_tool_input.xlsx).

Keys "1"/"2"/"3" follow the workbook's Option 1/2/3. A value of None means
"leave as is"; "QUERY" means the option creates an author query. The active
stylesheet picks the option later (ce_rules.choose_replacement).
"""
from __future__ import annotations

import re

from manuscript_core.rules.te_point_replacements import get_te_replacement

QUERY = "QUERY"
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
# Start of a sentence or paragraph: nothing before, or end punctuation (with closing quotes /
# brackets) then space, or a line break; leading structure tags (<P>, <TXT>) are skipped.
_SENTENCE_START_RE = re.compile(r"(?:\A|[.!?][\"”’)\]]*\s+|\n)\s*(?:<[^>]+>\s*)*\Z")
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]


def _num_words(n: int) -> str | None:
    """English words for 0–99 ("forty-two"); None above."""
    if 0 <= n <= 9:
        return _ONES[n]
    if 10 <= n <= 19:
        return _TEENS[n - 10]
    if 20 <= n <= 99:
        return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")
    return None


def _at_sentence_start(m: re.Match) -> bool:
    return bool(_SENTENCE_START_RE.search(m.string[:m.start()]))
_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_SUP = str.maketrans("0123456789-+", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺")
_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
MOJIBAKE = {
    "â€™": "’", "â€˜": "‘", "â€œ": "“",
    "â€\u009d": "”", "â€“": "–", "â€”": "—",
    "â€¦": "…", "Ã©": "é", "Ã¨": "è", "Ã¼": "ü",
    "Ã¶": "ö", "Ã¤": "ä", "Â°": "°", "Â±": "±",
    "Âµ": "μ", "Ã—": "×",
}
GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "zeta": "ζ", "eta": "η",
         "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
         "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω"}
GREEK_NAMES = {v: k for k, v in GREEK.items()}
GREEK_NAMES.update({"ς": "sigma", "Α": "Alpha", "Β": "Beta", "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta",
                    "Λ": "Lambda", "Σ": "Sigma", "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega"})
_MONTH_NUM = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
              "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH_FULL = ["", "January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]
_ID_CONTEXT_RE = re.compile(
    r"(?:\b[A-Z]{2}\s|\b(?:No|no|Nos|ID|ISBN|ISSN|DOI|PMID|Box|Suite|Room|page|pages|p|pp|ext|Tel|tel)\.?\s*#?|#|[-/])$")
_UNIT_SYMBOL = {"mg": "mg", "kg": "kg", "ml": "mL", "mcg": "μg", "mm": "mm", "cm": "cm", "km": "km",
                "hour": "h", "min": "min", "sec": "s"}


def _opts(o1=None, o2=None, o3=None, o4=None, o5=None, o6=None, **kwargs) -> dict:
    d = {"1": o1, "2": o2, "3": o3}
    if o4 is not None:
        d["4"] = o4
    if o5 is not None:
        d["5"] = o5
    if o6 is not None:
        d["6"] = o6
    d.update(kwargs)
    return d


# Statistics that cannot exceed 1: p, r, R², α, β (APA drops their leading zero)
_BOUNDED_STAT_RE = re.compile(r"(?:\b[pPrR]|R2|R²|[αβ]|\balpha|\bbeta)\s*[=<>≤≥]\s*$")


def _unless_same(opts: dict, surface: str) -> dict:
    return {k: (v if v != surface else None) for k, v in opts.items()}


def _before(m: re.Match, n: int = 40) -> str:
    return m.string[max(0, m.start() - n):m.start()]


def _number_before(m: re.Match) -> str | None:
    hit = re.search(r"(\d+(?:\.\d+)?)\s*$", _before(m))
    return hit.group(1) if hit else None


def _words_to_int(word: str) -> int | None:
    w = word.lower().strip()
    teens = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
    tens = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
    if w in _ONES:
        return _ONES.index(w)
    if w in teens:
        return teens[w]
    parts = re.split(r"[-\s–]+", w)
    if parts[0] in tens and (len(parts) == 1 or parts[1] in _ONES):
        return tens[parts[0]] + (_ONES.index(parts[1]) if len(parts) == 2 else 0)
    return None


def _numbering_forms(num_part: str) -> tuple[str, str]:
    """(period numbering, hyphen numbering) of a figure/table number: 1.2 / 1-2.

    A hyphen between two dotted numbers is a range connector and becomes an en dash
    in both forms (Figures 2.1–2.4)."""
    if re.fullmatch(r"\d+-\d+", num_part):
        return num_part.replace("-", "."), num_part
    if re.fullmatch(r"\d+\.\d+", num_part):
        return num_part, num_part.replace(".", "-")
    ranged = re.sub(r"(?<=\d)-(?=\d+\.\d)", "–", num_part)
    return ranged, ranged


def _genus_options(rule_id: str, s: str) -> dict:
    parts = s.split()
    if len(parts) < 2:
        return _opts()
    genus, rest = parts[0], " ".join(parts[1:])
    if rule_id == "genus_species_full":
        return _opts(s, s, QUERY, s)  # first use is correct; later uses are set by house_style.document_pass
    if rule_id == "genus_species_abbr":
        return _opts(None, None, QUERY, f"{genus.rstrip('.')} {rest}")
    if rule_id == "genus_species_nodot":
        return _opts(None, f"{genus}. {rest}", QUERY, None)
    return _opts()


def get_te_replacements_by_option(rule_id: str, m: re.Match) -> dict:
    """Literal replacement for each workbook option of the checklist rule behind `rule_id`."""
    s = m.group(0)
    nums = _NUM_RE.findall(s)

    # R6 percentage: 25% / 25 % / 25 percent / 25 per cent / 25 percentage points / percentage
    sentence_start = _at_sentence_start(m)
    if rule_id in ("percent_symbol", "percent_word", "per_cent_word", "percent_number_word"):
        w_us = "Percent" if sentence_start else "percent"
        w_uk = "Per cent" if sentence_start else "per cent"
        if not nums:
            # Without a number the word stays a word: "percentage" for the symbol styles.
            p_word = "Percentage" if sentence_start else "percentage"
            return _unless_same(_opts(p_word, p_word, w_us, w_uk, p_word), s)
        n = nums[0]
        return _unless_same(_opts(
            f"{n}%",
            f"{n} %",
            f"{n} {w_us}",
            f"{n} {w_uk}",
            f"{n} percentage points",
        ), s)
    if rule_id == "percent_percentage":
        return _opts(None, None, None, None, None)  # the word itself is always acceptable

    # R92 ellipsis
    if rule_id.startswith("ellipsis_"):
        return _unless_same(_opts("…", ". . .", "..."), s)

    # R97 positional references, R117 run-in list markers, R103 colon case (flag and suggest)
    if rule_id.startswith("pos_"):
        return _opts(QUERY, None, QUERY)
    if rule_id.startswith("list_") and rule_id != "list_punct":
        letter = re.search(r"[A-Za-z]+|\d+", s)
        tok = letter.group(0) if letter else ""
        if tok.isdigit():
            n = int(tok)
            alpha = chr(ord("a") + n - 1) if 1 <= n <= 26 else None
        elif len(tok) == 1:
            alpha, n = tok.lower(), ord(tok.lower()) - ord("a") + 1
        else:
            return _opts()
        return _unless_same(_opts(f"({alpha})" if alpha else None, f"({n})", f"{alpha})" if alpha else None), s)
    if rule_id in ("caps_after_colon", "lowercase_after_colon"):
        rest = m.string[m.end() - 1:]
        sentence = re.match(r"[^.!?]*", rest).group(0)
        complete = len(sentence.split()) >= 5 and bool(
            re.search(r"\b(?:is|are|was|were|has|have|had|will|can|may|must|should|does|do|did)\b", sentence))
        letter = s[-1]
        # Suggest a capital for a complete sentence; never lowercase a capital (stubs, names).
        want = letter.upper() if complete else letter
        return _unless_same(_opts(s[:-1] + want, s[:-1] + letter.upper(), s[:-1] + letter.lower()), s)

    # R14 number ranges: 10–15 / 10 to 15 / from 10 to 15 / 10 – 15 / 10-15
    if rule_id in ("range_to", "range_endash", "range_hyphen") and len(nums) >= 2:
        a, b = nums[0], nums[1]
        has_from = bool(re.search(r"\bfrom\s+$", _before(m), re.IGNORECASE))
        has_between = bool(re.search(r"\bbetween\s+$", _before(m), re.IGNORECASE))
        from_or_to = f"between {a} and {b}" if has_between else (f"{a} to {b}" if has_from else f"from {a} to {b}")
        return _unless_same(_opts(
            f"{a}–{b}",
            f"{a} to {b}",
            from_or_to,
            f"{a} – {b}",
            f"{a}-{b}",
        ), s)

    # R13 number style: one to nine spelled out, numerals for 10 and above,
    # Option 3 spells out a number that begins a sentence.
    sentence_start = _at_sentence_start(m)
    if rule_id in ("num_single_numeral", "num_double_numeral") and s.isdigit():
        n = int(s)
        if sentence_start and re.match(r"\s+[A-Za-z]", m.string[m.end():]):
            # A number never opens a sentence: spelled out and capitalised ("Four patients").
            # (A number standing alone, "8", is a list or page number: left as is.)
            word = _num_words(n)
            cap = word[0].upper() + word[1:] if word else None
            return _opts(cap, None, cap)
        if 1 <= n <= 9:
            return _opts(_ONES[n], None, None)
        return _opts()
    if rule_id in ("num_single_spelled", "num_double_spelled"):
        n = _words_to_int(s)
        if n is None:
            return _opts()
        if sentence_start:
            # Spelled at a sentence start is right for every option; only the capital is checked.
            cap = s[0].upper() + s[1:]
            return _opts(cap, cap, cap)  # equal to the surface = compliant
        return _opts(str(n) if n >= 10 else None, str(n), None)
    if rule_id in ("num_zero_numeral", "num_zero_spelled"):
        return _opts()

    # R5 temperature: 25 °C / 25°C / 25 degrees Celsius / 25 deg C / dual conversion
    if rule_id in ("degree_celsius", "degree_fahrenheit"):
        scale, word = ("C", "Celsius") if rule_id == "degree_celsius" else ("F", "Fahrenheit")
        alt_scale = "F" if scale == "C" else "C"
        if nums:
            n = nums[0]
            try:
                deg_val = float(n)
                converted = round(deg_val * 9/5 + 32) if scale == "C" else round((deg_val - 32) * 5/9)
                dual = f"{n} °{scale} ({converted} °{alt_scale})"
            except ValueError:
                dual = f"{n} °{scale}"
            return _unless_same(_opts(
                f"{n} °{scale}",
                f"{n}°{scale}",
                f"{n} deg {scale}",
                f"{n} degrees {word}",
                dual,
            ), s)
        return _opts()
    if rule_id in ("degree_deg_c", "degree_deg_f"):
        scale, word = ("C", "Celsius") if rule_id == "degree_deg_c" else ("F", "Fahrenheit")
        if not _number_before(m):
            return _opts()
        return _unless_same(_opts(f"°{scale}", f"°{scale}", f"deg {scale}", f"degrees {word}"), s)

    # R30 degree symbol look-alikes (º or superscript o)
    if rule_id == "degree_lookalike":
        return _opts("°", " degrees", "°")

    # R7 mathematical symbols
    if rule_id == "cmp_gte_sym" and s == ">=":
        return _opts("≥", None, QUERY)
    if rule_id == "cmp_lte_sym" and s == "<=":
        return _opts("≤", None, QUERY)
    if rule_id == "times_letter" and len(nums) >= 2:
        return _opts(f"{nums[0]} × {nums[1]}", None, QUERY)

    # R8 Greek letters spelled out in scientific names (TNF-alpha, alpha-1)
    if rule_id == "greek_spelled":
        g = GREEK.get(s.lower())
        if g and s[0].isupper():
            g = g.upper()
        return _opts(g, None, QUERY) if g else _opts()
    if rule_id in ("greek_lowercase", "greek_uppercase"):
        if s in ("μ", "µ"):
            return _opts()  # micro prefix: R9
        name = GREEK_NAMES.get(s)
        return _opts(None, name, QUERY) if name else _opts()

    # R10 gas formulae with plain digits
    if rule_id.startswith("gas_") and rule_id.endswith("_inline"):
        sub = re.sub(r"\d", lambda d: d.group(0).translate(_SUB), s)
        return _opts(sub, sub, QUERY)

    # R11 thousands separators: 1,000 / 1 000 (thin space) / 1000 for four digits
    if rule_id.startswith("thousands_"):
        raw = re.sub(r"[,\s  ]", "", s)
        if not raw.isdigit():
            return _opts()
        if rule_id == "thousands_nosep" and _ID_CONTEXT_RE.search(_before(m, 20)):
            return _opts()  # ZIP code, page, ISBN or other identifier, not a quantity
        n = int(raw)
        comma = f"{n:,}"
        thin = comma.replace(",", " ")
        closed = raw if len(raw) == 4 else comma
        return _unless_same(_opts(comma, thin, closed), s)

    # R15 negative numbers: true minus / en dash / hyphen / spelled
    if rule_id == "negative_hyphen":
        num_part = s[1:]
        return _opts("−" + num_part, "–" + num_part, "-" + num_part, f"negative {num_part}")

    # R17 date format: 10 October 2026 (UK) / October 10, 2026 (US) / 2026-10-10 (ISO) / ordinal / abbreviated
    if rule_id in ("date_uk_long", "date_us_long", "date_us_abbr", "date_iso"):
        mon = re.search(r"[A-Za-z]+", s)
        day = re.search(r"\b(\d{1,2})\b", s)
        year = re.search(r"\b(\d{4})\b", s)
        iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
        if iso and 1 <= int(iso.group(2)) <= 12:
            mi, d, y = int(iso.group(2)), int(iso.group(3)), iso.group(1)
            full_m = _MONTH_FULL[mi]
            return _unless_same(_opts(f"{d} {full_m} {y}", f"{full_m} {d}, {y}", s, f"{d}th {full_m} {y}",
                                      f"{full_m[:3]}. {d}, {y}"), s)
        if mon and day and year and mon.group(0)[:3].lower() in _MONTH_NUM:
            mi = _MONTH_NUM[mon.group(0)[:3].lower()]
            d, y = int(day.group(1)), year.group(1)
            full_m = _MONTH_FULL[mi]
            return _unless_same(_opts(
                f"{d} {full_m} {y}",
                f"{full_m} {d}, {y}",
                f"{y}-{mi:02d}-{d:02d}",
                f"{d}th {full_m} {y}",
                f"{full_m[:3]}. {d}, {y}",
            ), s)
        return _opts()
    if rule_id.startswith("date_"):
        return _opts()  # numeric dates are ambiguous (D/M vs M/D): flag only

    # R19 time format: 3:30 p.m. / 15:30 / 3:30 pm / 3:30 PM
    if rule_id.startswith("ampm_"):
        t = re.match(r"(\d{1,2})(?::(\d{2}))?", s)
        if not t:
            return _opts()
        h, mm = int(t.group(1)), t.group(2) or "00"
        pm = "_pm_" in rule_id
        suffix_dots = "p.m." if pm else "a.m."
        suffix_nodots = "pm" if pm else "am"
        suffix_caps = "PM" if pm else "AM"
        twelve_dots = f"{h}:{mm} {suffix_dots}" if t.group(2) else f"{h} {suffix_dots}"
        twelve_nodots = f"{h}:{mm} {suffix_nodots}" if t.group(2) else f"{h} {suffix_nodots}"
        twelve_caps = f"{h}:{mm} {suffix_caps}" if t.group(2) else f"{h} {suffix_caps}"
        h24 = (h % 12) + (12 if pm else 0)
        return _unless_same(_opts(twelve_dots, f"{h24:02d}:{mm}", twelve_nodots, twelve_caps), s)

    # R24 scientific notation: 3.2 × 10⁵
    if rule_id in ("sci_notation_e", "sci_notation_x"):
        sm = re.match(r"(\d+(?:\.\d+)?)\s*(?:[eE]|[xX×]\s*10\^?)\s*([-+−]?\d+)", s)
        if not sm:
            return _opts()
        nice = f"{sm.group(1)} × 10{sm.group(2).replace(chr(0x2212), '-').translate(_SUP)}"
        return _opts(nice, None if rule_id == "sci_notation_e" else nice, nice)

    # R25 statistical notation: p < 0.05 / P < .05
    if rule_id in ("stat_p_value", "stat_symbol"):
        sm = re.match(r"([A-Za-z])\s*([<=>≤≥])\s*(\S+)", s)
        if not sm:
            return _opts()
        sym, op, val = sm.groups()
        if rule_id == "stat_p_value":
            short = val[1:] if val.startswith("0.") else val
            full = "0" + val if val.startswith(".") else val
            return _unless_same(_opts(f"{sym.lower()} {op} {short}", f"{sym.upper()} {op} {short}", QUERY,
                                      f"{sym.lower()} {op} {full}"), s)
        return _opts(f"{sym} {op} {val}", f"{sym} {op} {val}", QUERY)

    # R29 tolerance: 5 ± 0.2
    if rule_id == "plusminus_spacing":
        a, b = re.split(r"\s*±\s*", s, maxsplit=1)
        return _unless_same(_opts(f"{a} ± {b}", None, None), s)
    if rule_id == "plusminus_text":
        return _opts(" ± ", " ± ", None)

    # R43 trademark: remove / keep at first mention / keep
    if rule_id in ("sym_trademark_char", "sym_registered_char"):
        return _opts("", None, None)
    if rule_id == "sym_trademark_text":
        return _opts("", "™", None)
    if rule_id == "sym_registered_text":
        return _opts("", "®", None)
    # R44 copyright
    if rule_id == "sym_copyright_text":
        return _opts("©", "Copyright", QUERY)
    if rule_id == "sym_copyright_char":
        return _opts(None, "Copyright", None)

    # R45 corrupted characters
    if rule_id == "special_char_corrupt":
        fix = MOJIBAKE.get(s)
        return _opts(fix, None, QUERY) if fix else _opts(None, None, QUERY)

    # R35 Latin abbreviations: roman with comma / roman without comma / English / UK forms
    # Option 6 (AMA): English in running text; "eg," / "ie," / "vs" in parentheses (house_style.contextualize)
    if rule_id in ("latin_eg_nodots", "latin_eg_dots"):
        return _unless_same(_opts("e.g.,", "e.g.", "for example,", "eg.", "eg", "for example,"), s)
    if rule_id in ("latin_ie_nodots", "latin_ie_dots"):
        return _unless_same(_opts("i.e.,", "i.e.", "that is,", "ie.", "ie", "that is,"), s)
    if rule_id == "latin_etc_nodot":
        return _opts("etc.", None, "and so forth")
    if rule_id == "latin_etc_dot":
        return _opts(None, None, "and so forth")
    if rule_id == "latin_etal_nodot":
        return _opts("et al.", "et al.", "et al.")
    if rule_id.startswith("versus_"):
        return _unless_same(_opts("vs.", "vs", "versus", "v.", "vs", "versus"), s)

    # R31 First-Use Abbreviation Definition / R34 Heading / R81 Table
    if rule_id in ("abbrev_body", "abbrev_heading", "abbrev_table", "abbrev_caption"):
        abbr = s.strip()
        expansion = None
        try:
            from app.processing.language_editing.abbreviations import (
                get_abbreviation_expansion,
                _dnu_data,
            )
            # 1. Check Do Not Use notations (e.g. 10 U, QD, etc.)
            dnu_rules = _dnu_data().get("rules", [])
            for dnu in dnu_rules:
                pat = dnu.get("pattern")
                if pat and re.search(pat, m.string):
                    sugg = dnu.get("suggestion_1") or dnu.get("intended_meaning")
                    if sugg:
                        return _opts(sugg, None, QUERY)

            # 2. Get abbreviation expansion from language editing module
            expansion = get_abbreviation_expansion(abbr, m.string, m.start())
        except Exception:
            expansion = None

        if expansion:
            clean_exp = re.sub(r'^(?:The|the|A|a|An|an)\s+', '', expansion).strip()
            if rule_id == "abbrev_heading":
                return _opts(abbr, clean_exp, QUERY)
            elif rule_id == "abbrev_table":
                return _opts(f"{abbr}: {clean_exp}", clean_exp, QUERY)
            else:
                return _opts(f"{clean_exp} ({abbr})", None, clean_exp)
        else:
            if rule_id == "abbrev_heading":
                return _opts(abbr, None, QUERY)
            elif rule_id == "abbrev_table":
                return _opts(abbr, None, QUERY)
            else:
                return _opts(None, None, None)

    # R4 unit abbreviation consistency: symbol after a number. Option 2 (the form the
    # manuscript uses most) is filled in document-wide by the analyzer.
    if rule_id.startswith("unit_") and rule_id.endswith("_spelled"):
        sym = _UNIT_SYMBOL.get(rule_id[len("unit_"):-len("_spelled")])
        if sym and _number_before(m):
            return _opts(sym, None, QUERY)
        return _opts()
    if rule_id.startswith("unit_"):
        return _opts()

    # R89 placeholders: query / delete / keep
    if rule_id == "placeholder_text":
        return _opts(QUERY, "", None)

    # R23 chemical formulae: subscripts / element case / query
    if rule_id == "chem_formula_plain":
        cased = "NaCl" if s.upper() == "NACL" else s
        return _unless_same(_opts(re.sub(r"\d", lambda d: d.group(0).translate(_SUB), cased), cased, QUERY), s)

    # R22 equation references: Equation (1)
    if rule_id == "equation_ref" and nums:
        return _unless_same(_opts(f"Equation ({nums[0]})", None, QUERY), s)

    # R72 Figure Numbering & Citations:
    # Option 1: Full spelled out: Figure 4.1 / Figures 4.1–4.4 (or to)
    # Option 2: Abbreviated dotted: Fig. 4.1 / Figs. 4.1–4.4 (or to)
    # Option 3: Abbreviated undotted: Fig 4.1 / Figs 4.1–4.4 (or to)
    # Option 4: Lowercase: figure 4.1 / figures 4.1–4.4
    if rule_id.startswith("ref_fig") or rule_id.startswith("ref_figure"):
        is_plural = any(k in rule_id for k in ("_figs_", "_figures_"))
        label_full = "Figures" if is_plural else "Figure"
        label_dot = "Figs." if is_plural else "Fig."
        label_nodot = "Figs" if is_plural else "Fig"
        label_lc = "figures" if is_plural else "figure"
        num_m = re.search(r"^(?:Figures?|Figs?\.?|figures?|figs?\.?)\s*(.*)$", s, re.IGNORECASE)
        num_part = num_m.group(1).strip() if num_m else ""
        dot_n, hyph_n = _numbering_forms(num_part)
        return _unless_same(_opts(
            f"{label_full} {num_part}".strip(),
            f"{label_dot} {num_part}".strip(),
            f"{label_nodot} {num_part}".strip(),
            f"{label_lc} {num_part}".strip(),
            f"{label_full} {dot_n}".strip(),
            f"{label_full} {hyph_n}".strip(),
        ), s)

    # R76 Figure Caption Consistency:
    # Option 1: Figure 4.1
    # Option 2: Fig. 4.1
    # Option 3: Fig 4.1
    if rule_id.startswith("cap_fig") or rule_id.startswith("cap_figure"):
        is_plural = any(k in rule_id for k in ("_figs_", "_figures_"))
        label_full = "Figures" if is_plural else "Figure"
        label_dot = "Figs." if is_plural else "Fig."
        label_nodot = "Figs" if is_plural else "Fig"
        num_m = re.search(r"^(?:Figures?|Figs?\.?|figures?|figs?\.?)\s*(.*)$", s, re.IGNORECASE)
        num_part = num_m.group(1).strip() if num_m else ""
        dot_n, hyph_n = _numbering_forms(num_part)
        return _unless_same(_opts(
            f"{label_full} {num_part}".strip(),
            f"{label_dot} {num_part}".strip(),
            f"{label_nodot} {num_part}".strip(),
            f"{label_full} {dot_n}".strip(),
            f"{label_full} {hyph_n}".strip(),
        ), s)

    # R71 Table Numbering & Citations:
    # Option 1: Full spelled out: Table 4.1 / Tables 4.1–4.4
    # Option 2: Abbreviated dotted: Tab. 4.1 / Tabs. 4.1–4.4
    # Option 3: Abbreviated undotted: Tab 4.1 / Tabs 4.1–4.4
    if rule_id.startswith("ref_tab") or rule_id.startswith("ref_table"):
        is_plural = any(k in rule_id for k in ("_tabs_", "_tables_"))
        label_full = "Tables" if is_plural else "Table"
        label_dot = "Tabs." if is_plural else "Tab."
        label_nodot = "Tabs" if is_plural else "Tab"
        label_lc = "tables" if is_plural else "table"
        num_m = re.search(r"^(?:Tables?|Tabs?\.?|tables?|tabs?\.?)\s*(.*)$", s, re.IGNORECASE)
        num_part = num_m.group(1).strip() if num_m else ""
        dot_n, hyph_n = _numbering_forms(num_part)
        return _unless_same(_opts(
            f"{label_full} {num_part}".strip(),
            f"{label_dot} {num_part}".strip(),
            f"{label_nodot} {num_part}".strip(),
            f"{label_lc} {num_part}".strip(),
            f"{label_full} {dot_n}".strip(),
            f"{label_full} {hyph_n}".strip(),
        ), s)

    # R75 Table Caption Consistency:
    if rule_id.startswith("cap_tab") or rule_id.startswith("cap_table"):
        is_plural = any(k in rule_id for k in ("_tabs_", "_tables_"))
        label_full = "Tables" if is_plural else "Table"
        label_dot = "Tabs." if is_plural else "Tab."
        label_nodot = "Tabs" if is_plural else "Tab"
        num_m = re.search(r"^(?:Tables?|Tabs?\.?|tables?|tabs?\.?)\s*(.*)$", s, re.IGNORECASE)
        num_part = num_m.group(1).strip() if num_m else ""
        dot_n, hyph_n = _numbering_forms(num_part)
        return _unless_same(_opts(
            f"{label_full} {num_part}".strip(),
            f"{label_dot} {num_part}".strip(),
            f"{label_nodot} {num_part}".strip(),
            f"{label_full} {dot_n}".strip(),
            f"{label_full} {hyph_n}".strip(),
        ), s)

    # R40 Medical Terminology (-al endings: pathologic vs pathological):
    # Option 1: -ic ending (e.g. pathologic)
    # Option 2: -al ending (e.g. pathological)
    # Option 3: Query author
    if rule_id.startswith("genus_species_"):
        return _genus_options(rule_id, s)

    if rule_id == "al_endings":
        w = s.strip()
        wl = w.lower()
        if wl.startswith(("biolog", "econom", "empiric", "histor", "periodic")):
            return _opts(QUERY, QUERY, QUERY)  # -ic and -ical differ in meaning: never change silently
        if wl.endswith("ical"):
            stem = w[:-4]
            ic_form = stem + "ic"
            al_form = w
        elif wl.endswith("ic"):
            ic_form = w
            al_form = w + "al"
        else:
            return _opts()
        return _unless_same(_opts(ic_form, al_form, QUERY), s)

    # R16 Fractions:
    # Option 1: Symbol / Slash: 1/2 or ½
    # Option 2: Spelled out: one-half
    # Option 3: Query author
    _fract_map = {
        "½": ("1/2", "one-half"), "1/2": ("1/2", "one-half"),
        "¼": ("1/4", "one-quarter"), "1/4": ("1/4", "one-quarter"),
        "¾": ("3/4", "three-quarters"), "3/4": ("3/4", "three-quarters"),
        "⅓": ("1/3", "one-third"), "1/3": ("1/3", "one-third"),
        "⅔": ("2/3", "two-thirds"), "2/3": ("2/3", "two-thirds"),
    }
    if rule_id.startswith("fract"):
        key = s.strip()
        fm = _fract_map.get(key)
        if not fm:
            spelled_key = re.sub(r"\s+", "-", key.lower())
            fm = next((v for v in _fract_map.values() if v[1] == spelled_key), None)
        if fm:
            slash, spelled = fm
            return _unless_same(_opts(slash, spelled, QUERY), s)

    # R138 Leading zero: 0.5 vs .5. Option 2 (APA) drops the zero only for values that
    # cannot exceed 1 (correlations, alpha, proportions written as r = / α = ...).
    if rule_id in ("leading_zero_missing", "leading_zero_present"):
        dm = re.search(r"0?(\.\d+)", s)
        if dm:
            dec = dm.group(1)
            bounded = bool(_BOUNDED_STAT_RE.search(_before(m, 16)))
            return _unless_same(_opts(f"0{dec}", dec if bounded else f"0{dec}", QUERY), s)

    # R13 Ordinals spelled out: first-ninth are correct when one to nine are spelled out
    if rule_id == "ordinal_spelled":
        words = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]
        low = s.lower()
        if low in words:
            n = words.index(low) + 1
            num = f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}"
            return _opts(s, num, s)
        return _opts(s, None, s)
    # R13 Ordinals:
    if rule_id.startswith("ordinal_") and nums:
        n = int(nums[0])
        suff = "st" if n % 10 == 1 and n % 100 != 11 else "nd" if n % 10 == 2 and n % 100 != 12 else "rd" if n % 10 == 3 and n % 100 != 13 else "th"
        spelled_ord = {1:"first",2:"second",3:"third",4:"fourth",5:"fifth",6:"sixth",7:"seventh",8:"eighth",9:"ninth",10:"tenth"}.get(n, f"{n}{suff}")
        return _unless_same(_opts(spelled_ord if n < 10 else f"{n}{suff}", f"{n}{suff}", spelled_ord), s)

    # Era markers: AD / BC
    if rule_id.startswith("era_"):
        is_bc = "bc" in rule_id
        label_nodot = "BC" if is_bc else "AD"
        label_dot = "B.C." if is_bc else "A.D."
        return _unless_same(_opts(label_nodot, label_dot, QUERY), s)

    # Quotation marks: curly vs straight (R131)
    if rule_id.startswith("quote_"):
        inside = s.strip('\"\'\u201c\u201d\u2018\u2019')
        return _unless_same(_opts(f"“{inside}”", f'\"{inside}\"', f"‘{inside}’"), s)

    # R126: "Ch 9" / "Ch. 9" / "Chap. 9" -> "Chapter 9" (option 1) / "chapter 9" (option 2)
    if rule_id == "ref_chapter_abbr" and nums:
        return _opts(f"Chapter {nums[0]}", f"chapter {nums[0]}", QUERY)

    # R126 Other Element References
    if any(rule_id.startswith(p) for p in ("ref_box_", "cap_box_", "ref_chart", "cap_chart", "ref_section", "ref_chapter", "ref_diagram", "ref_image", "ref_illustration")):
        parts = s.split()
        if len(parts) >= 2:
            cap = f"{parts[0].capitalize()} {' '.join(parts[1:])}"
            low = f"{parts[0].lower()} {' '.join(parts[1:])}"
            return _unless_same(_opts(cap, low, QUERY), s)
        return _unless_same(_opts(s.capitalize(), s.lower(), QUERY), s)

    # R127 Auxiliary Verbs in Headings and Captions
    if rule_id.startswith("aux_verb_"):
        return _opts(QUERY, None, QUERY)

    # R128 Century Style
    if rule_id.startswith("century_"):
        plural = "centuries" if "centuries" in s.lower() else "century"
        _ORD_WORDS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth",
                      7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth", 11: "eleventh", 12: "twelfth",
                      13: "thirteenth", 14: "fourteenth", 15: "fifteenth", 16: "sixteenth",
                      17: "seventeenth", 18: "eighteenth", 19: "nineteenth", 20: "twentieth",
                      21: "twenty-first", 22: "twenty-second"}
        if nums:
            n = int(nums[0])
            suff = "st" if n % 10 == 1 and n % 100 != 11 else "nd" if n % 10 == 2 and n % 100 != 12 else "rd" if n % 10 == 3 and n % 100 != 13 else "th"
            num_form = f"{n}{suff} {plural}"
            spelled_form = f"{_ORD_WORDS.get(n, f'{n}{suff}')} {plural}"
            return _unless_same(_opts(num_form, spelled_form, QUERY), s)
        for num_val, word_val in _ORD_WORDS.items():
            if word_val in s.lower():
                suff = "st" if num_val % 10 == 1 and num_val % 100 != 11 else "nd" if num_val % 10 == 2 and num_val % 100 != 12 else "rd" if num_val % 10 == 3 and num_val % 100 != 13 else "th"
                return _unless_same(_opts(f"{num_val}{suff} {plural}", f"{word_val} {plural}", QUERY), s)
        return _opts(s, s, QUERY)

    # R129 "-fold" Style
    if rule_id.startswith("fold_"):
        _FOLD_WORDS = {1: "onefold", 2: "twofold", 3: "threefold", 4: "fourfold", 5: "fivefold",
                       6: "sixfold", 7: "sevenfold", 8: "eightfold", 9: "ninefold", 10: "tenfold"}
        if nums:
            n = int(nums[0])
            o1 = _FOLD_WORDS.get(n, f"{n}-fold") if n < 10 else f"{n}-fold"
            o2 = f"{n}-fold"
            return _unless_same(_opts(o1, o2, QUERY), s)
        return _opts(s, s, QUERY)

    # R130 "times" Style
    if rule_id.startswith("times_"):
        if nums:
            n = int(nums[0])
            word = _ONES[n] if n < 10 else str(n)
            return _unless_same(_opts(f"{n} times", f"{word} times", QUERY), s)
        if "twice" in s.lower():
            return _unless_same(_opts("2 times", "two times", QUERY), s)
        return _opts(s, s, QUERY)

    # R132 Paragraph End Punctuation
    if rule_id == "para_no_full_stop":
        return _opts(QUERY, None, QUERY)

    # R133 "per" and Slash
    if rule_id in ("per_word", "virgule_slash"):
        if rule_id == "per_word":
            return _unless_same(_opts(None, "/", QUERY), s)
        return _unless_same(_opts(None, "/", QUERY), s)

    # R134 Spaced Hyphens
    if rule_id == "spaced_hyphens":
        return _unless_same(_opts("—", " – ", QUERY), s)

    # R135 Spelling Variety
    if rule_id in ("spelling_uk", "spelling_us"):
        return _opts(get_te_replacement(rule_id, m), None, QUERY)

    # R136 Wrong Usage and Typos
    if rule_id == "wrong_usage":
        return _opts(get_te_replacement(rule_id, m), None, QUERY)

    # R137 Clinical Jargon and Euphemisms
    if rule_id in ("clinical_jargon", "death_euphemism", "subject_terms"):
        return _opts(get_te_replacement(rule_id, m), None, QUERY)

    # R70 Heading Capitalisation:
    # Option 1: Sentence case
    # Option 2: Title case
    # Option 3: Keep
    if rule_id.startswith("heading_case"):
        sentence_cased = s.capitalize()
        words = s.split()
        minor = {"a", "an", "the", "and", "but", "or", "for", "nor", "on", "at", "to", "from", "by", "with", "in", "of"}
        title_cased = " ".join((w.capitalize() if i == 0 or w.lower() not in minor else w.lower()) for i, w in enumerate(words))
        return _unless_same(_opts(sentence_cased, title_cased, s), s)

    # Flag-only rules
    if rule_id in ("timezone_abbr", "equation_ref", "duplicate_paragraph"):
        return _opts()

    # Anything else linked to the checklist: Option 1 is the engine's existing fix.
    return _opts(get_te_replacement(rule_id, m), None, None)
