"""Read RTF (and DOCX) into a simple paragraph/run model.

A small, dependency-free RTF reader: enough for Word-generated RTF of textbook
chapters. It keeps text plus bold / italic / underline / superscript /
subscript and drops the non-text parts (font and colour tables, styles,
document info, pictures, list definitions, headers/footers, hidden ``\\*``
destinations).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

# Destinations whose content is never body text.
_SKIP_DESTINATIONS = {
    "fonttbl", "colortbl", "stylesheet", "info", "listtable", "listoverridetable",
    "rsidtbl", "generator", "xmlnstbl", "mmathPr", "themedata", "colorschememapping",
    "latentstyles", "datastore", "pgdsctbl", "revtbl", "filetbl", "pict", "shppict",
    "nonshppict", "object", "objdata", "header", "headerl", "headerr", "headerf",
    "footer", "footerl", "footerr", "footerf", "fldinst", "bkmkstart", "bkmkend",
    "pnseclvl", "pntext", "pntxta", "pntxtb", "footnote", "annotation", "atnid",
    "atnauthor", "wgrffmtfilter", "ftnsep", "ftnsepc", "aftnsep", "aftnsepc",
    "protusertbl", "docvar", "background", "shpinst", "sp", "sn", "sv", "template",
}

_SYMBOLS = {
    "emdash": "\u2014", "endash": "\u2013", "lquote": "\u2018", "rquote": "\u2019",
    "ldblquote": "\u201c", "rdblquote": "\u201d", "bullet": "\u2022", "tab": "\t",
    "line": "\n", "emspace": "\u2003", "enspace": "\u2002", "qmspace": "\u2005",
}

_TOKEN = re.compile(
    r"\\([a-zA-Z]+)(-?\d+)? ?"      # control word + optional numeric parameter
    r"|\\'([0-9a-fA-F]{2})"         # hex-escaped byte
    r"|\\(.)"                       # control symbol (\\, \{, \}, \~, \-, \*, …)
    r"|([{}])"                      # group
    r"|([^\\{}\r\n]+)"              # plain text
    r"|[\r\n]+",                    # raw newlines are not text in RTF
    re.S,
)


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    superscript: bool = False
    subscript: bool = False

    def same_format(self, other: "Run") -> bool:
        return (self.bold, self.italic, self.underline, self.superscript, self.subscript) == \
               (other.bold, other.italic, other.underline, other.superscript, other.subscript)


@dataclass
class Para:
    runs: list[Run] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    def add(self, run: Run) -> None:
        if not run.text:
            return
        if self.runs and self.runs[-1].same_format(run):
            self.runs[-1].text += run.text
        else:
            self.runs.append(run)


@dataclass
class _State:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    superscript: bool = False
    subscript: bool = False
    skip: bool = False
    uc: int = 1

    def copy(self) -> "_State":
        return _State(**self.__dict__)


_CS_START_RE = re.compile(r"\{\s*(?:\\\*\s*)?\\cs(\d+)")
_FLAG_RE = re.compile(r"\\(b|i|ul|uld|uldb|ulw|ulth)(-?\d+)?(?![a-zA-Z0-9])")


def _group_end(text: str, start: int) -> int:
    """Index just after the group that opens at text[start] == '{'."""
    depth, i = 0, start
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _char_styles(text: str) -> dict[int, tuple[bool, bool, bool]]:
    """Character styles from the stylesheet: N -> (bold, italic, underline).
    Text formatted only through a style such as '\\cs15' (e.g. an italic
    'Emphasis' style) would otherwise lose that formatting."""
    m = re.search(r"\{\\stylesheet", text)
    if not m:
        return {}
    sheet = text[m.start():_group_end(text, m.start())]
    styles: dict[int, tuple[bool, bool, bool]] = {}
    for sm in _CS_START_RE.finditer(sheet):
        body = sheet[sm.start():_group_end(sheet, sm.start())]
        flags = {"b": False, "i": False, "ul": False}
        for word, arg in _FLAG_RE.findall(body):
            on = arg in ("", None) or int(arg) != 0
            flags["ul" if word.startswith("ul") else word] = on
        styles[int(sm.group(1))] = (flags["b"], flags["i"], flags["ul"])
    return styles


def read_rtf(data: bytes) -> list[Para]:
    """Parse RTF bytes into paragraphs."""
    text = data.decode("latin-1")
    m = re.search(r"\\ansicpg(\d+)", text[:2000])
    codepage = f"cp{m.group(1)}" if m else "cp1252"
    char_styles = _char_styles(text)

    paras: list[Para] = []
    cur = Para()
    st = _State()
    stack: list[_State] = []
    pending_skip = 0          # characters to drop after a \uN (the ANSI fallback)
    first_in_group = False    # destination words only count as first word of a group
    star_group = False

    def emit(s: str) -> None:
        nonlocal pending_skip
        if st.skip or not s:
            return
        if pending_skip:
            drop = min(pending_skip, len(s))
            s = s[drop:]
            pending_skip -= drop
            if not s:
                return
        cur.add(Run(s, st.bold, st.italic, st.underline, st.superscript, st.subscript))

    def end_para() -> None:
        nonlocal cur
        if not st.skip:
            paras.append(cur)
            cur = Para()

    for tok in _TOKEN.finditer(text):
        word, arg, hexb, sym, brace, plain = tok.groups()
        if brace == "{":
            stack.append(st.copy())
            first_in_group = True
            star_group = False
            continue
        if brace == "}":
            st = stack.pop() if stack else _State()
            first_in_group = False
            pending_skip = 0  # a \uN fallback never crosses a group boundary
            continue
        was_first = first_in_group
        first_in_group = False

        if sym is not None:
            if sym == "*":
                star_group = True
                st.skip = True  # ignorable destination
            elif sym in "\\{}":
                emit(sym)
            elif sym == "~":
                emit("\u00a0")
            elif sym == "_":
                emit("\u2011")
            elif sym == "-":
                pass  # optional hyphen
            elif sym in "\r\n":
                end_para()
            continue

        if hexb is not None:
            if pending_skip:
                pending_skip -= 1
                continue
            emit(bytes([int(hexb, 16)]).decode(codepage, errors="replace"))
            continue

        if plain is not None:
            emit(plain)
            continue

        if word is None:
            continue  # bare newline

        n = int(arg) if arg is not None else None
        if word in _SKIP_DESTINATIONS and (was_first or star_group):
            st.skip = True
        elif word == "fldrslt":
            st.skip = False  # visible result of a field
        elif word in ("par", "sect", "page", "cell", "row"):
            end_para()
        elif word in _SYMBOLS:
            emit(_SYMBOLS[word])
        elif word == "u" and n is not None:
            emit(chr(n if n >= 0 else n + 65536))
            # The ANSI fallback after \uN is only dropped where text is visible;
            # inside a skipped destination it must not eat the next visible char.
            pending_skip = st.uc if not st.skip else 0
        elif word == "uc" and n is not None:
            st.uc = n
        elif word == "cs" and n is not None and not st.skip:
            # character style: its bold/italic/underline apply to the text;
            # direct \i0, \b0 … written after it still win.
            b, i, u = char_styles.get(n, (False, False, False))
            st.bold = st.bold or b
            st.italic = st.italic or i
            st.underline = st.underline or u
        elif word == "b":
            st.bold = n != 0
        elif word == "i":
            st.italic = n != 0
        elif word in ("ul", "uld", "uldb", "ulw", "ulth"):
            st.underline = n != 0
        elif word == "ulnone":
            st.underline = False
        elif word == "super":
            st.superscript, st.subscript = True, False
        elif word == "sub":
            st.subscript, st.superscript = True, False
        elif word == "nosupersub":
            st.superscript = st.subscript = False
        elif word == "up" and n:
            st.superscript = n > 0
        elif word == "dn" and n:
            st.subscript = n > 0
        elif word == "plain":
            st.bold = st.italic = st.underline = st.superscript = st.subscript = False
    if cur.runs:
        paras.append(cur)
    return paras


def _effective(run, attr: str) -> bool:
    """bold / italic / underline of a docx run: its own setting, else the one
    from its character style (and that style's base styles)."""
    v = getattr(run, attr)
    if v is not None:
        return bool(v)
    style = run.style if run.style is not None else None
    seen = 0
    while style is not None and seen < 10:
        v = getattr(style.font, attr)
        if v is not None:
            return bool(v)
        style = style.base_style
        seen += 1
    return False


def read_docx(data: bytes) -> list[Para]:
    """Read a .docx into the same model. Automatic list numbering (which is not
    part of the paragraph text) is turned into visible '1.\\t' / 'A.\\t' prefixes."""
    import docx
    from docx.oxml.ns import qn

    d = docx.Document(io.BytesIO(data))
    counters: dict[tuple[str, int], int] = {}
    paras: list[Para] = []
    for p in d.paragraphs:
        para = Para()
        pPr = p._p.pPr
        num = pPr.numPr if pPr is not None else None
        if num is not None and num.numId is not None and not re.match(r"^\s*(\d+|[A-H])[.)]", p.text):
            nid = str(num.numId.val)
            lvl = int(num.ilvl.val) if num.ilvl is not None else 0
            counters[(nid, lvl)] = counters.get((nid, lvl), 0) + 1
            for (k_nid, k_lvl) in list(counters):
                if k_nid == nid and k_lvl > lvl:
                    counters[(k_nid, k_lvl)] = 0
            n = counters[(nid, lvl)]
            para.add(Run(f"{n}.\t" if lvl == 0 else f"{chr(ord('A') + n - 1)}.\t"))
        for r in p.runs:
            rpr = r._r.rPr
            va = rpr.find(qn("w:vertAlign")) if rpr is not None else None
            val = va.get(qn("w:val")) if va is not None else None
            para.add(Run(r.text, _effective(r, "bold"), _effective(r, "italic"), _effective(r, "underline"),
                         val == "superscript", val == "subscript"))
        paras.append(para)
    return paras


def read_source(data: bytes, filename: str) -> list[Para]:
    if filename.lower().endswith(".docx"):
        return read_docx(data)
    return read_rtf(data)
