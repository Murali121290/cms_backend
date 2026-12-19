"""EC Tool: read tagged chapter .docx files and work out every value that goes into the WK
Manuscript / Art / Permissions Log template.

The recovered WordToExcelExtractor engine (``engine/``) does the base work (tags, references,
tables, legends). The rules below were agreed with the EC team on the Giusti sample (Dec 2026);
see ``docs/ec_tool_reference``. Every value carries ``ev`` (evidence: Word paragraph, source
text, rule) so the page can show where it came from, and ``flags`` are the human-intervention
points of the WKUS POC sheet.
"""

from __future__ import annotations

import copy
import logging
import re
from pathlib import Path

from .engine.chapter_detector import infer_chapter_from_filename, normalize_chapter_number
from .engine.docx_package_reader import DocxPackageReader
from .engine.helpers import AppConfig
from .engine.legend_extractor import split_caption_and_credit
from .engine.paragraph_extractor import ParagraphExtractor
from .engine.processor import DocumentProcessor, options_from_config
from .engine.reference_extractor import extract_references
from .msp import count_msp
from .refs import section_refs

logger = logging.getLogger("app.post_prod.ec_tool")

CONFIG_PATH = Path(__file__).parent / "engine" / "default_config.json"

TAG = re.compile(r"^\s*<([A-Za-z0-9][A-Za-z0-9-]*)>\s*(.*)$")
LEAD_TAGS = re.compile(r"^\s*(?:<[^<>]*>\s*)+")
# a caption / legend line: FIGURE 1-1 …, Figure 4.1.1 …, TABLE 5.1 TITLE, BOX<tab>5.2<tab>Title, Table 1.1. Title
CAPTION = re.compile(
    r"^\s*(?:<[^<>]*>\s*)*(figure|fig\.?|table|box)[\s  ]*"
    r"(\d+(?:\s*[.\-–]+\s*\d+)+[A-Za-z]?)\.?(?=[\s  :.)]|$)[\s  :.]*(.*)$",
    re.I,
)
# 'Table 8.7 compares …' is a callout in the running text, not a caption
CALLOUT_VERB = re.compile(
    r"(?i)^(?:shows?|illustrates?|demonstrates?|depicts?|compares?|describes?|reviews?|summari[sz]es|lists?|defines?|"
    r"presents?|provides?|outlines?|gives?|contains?|highlights?|includes?|details?|explains?|identifies|offers?|is|are|"
    r"and|or|in|for|to|on|at|as|also|above|below)\b"
)
GENERIC_STYLES = {"NORMAL", "DEFAULT", "TABLE", "PARAGRAPH", "BODY", "TITLE", "CAPTION", "HEADING"}
REF_ENTRY_STYLE = re.compile(r"^REF(?:-?(?:N|U|NUM|UN|TXT|TEXT|ENTRY|BIB|LIST)\d?)?$", re.I)
REF_HEADING = re.compile(
    r"(?i)^(?:references?|bibliography|suggested readings?|selected references|further readings?|readings|literature cited)\s*:?$"
)
CAP = re.compile(r"^\s*(?:<[^>]+>)?\s*(Table|Box)\s+(\d+(?:[.\-–]\d+)+[A-Za-z]?)\b", re.I)
# caption separator after the number: '.', ':', end of line, or a typographic space / tab
# (Barnum: 'TABLE 11.1<en space>Factors …', 'Figure 1-1.<em space>Projected …')
CAP_SEP = r"(?:\s*[.:](?!\d)|\s*$|[\u2002\u2003\u2009]|\t)"
CAP_STRICT = re.compile(r"^\s*(?:<[^>]+>)?\s*(Table|Box)\s+\d+(?:[.\-–]\d+)+[A-Za-z]?" + CAP_SEP, re.I)
TABLE_CAP = re.compile(r"^\s*(?:<[^>]+>)?\s*Table\s+(\d+(?:[.\-–]\d+)+[A-Za-z]?)" + CAP_SEP, re.I)
CREDIT_START = re.compile(
    r"^\(?\s*(?:(?:from|adapted|modified|redrawn|source|sources|data from|compiled|taken from|reprinted|reproduced|courtesy|used with permission)\b|"
    r"(?:created|made|drawn|generated|designed|produced|rendered)\s+(?:with|using|in|on)\s+\S)",
    re.I,
)
ITEM_STOP = re.compile(r"^\s*(?:<[^>]+>)?\s*(?:table|box|figure|fig\.)\s+\d", re.I)
PHOTO_TAG = re.compile(r"^\s*<([^<>]*\bphoto\b[^<>]*)>\s*$", re.I)
DEGREE = re.compile(r"^(?:[A-Z]|[A-Z]{2,7}|(?:[A-Z]\.){2,}|F\.?A\.?A\.?O\.?|Ph\.?D\.?|M\.?D\.?|D\.?O\.?|MSc|MPH|MBA|DPT|EdD|PsyD|MEd|MHA|MSEd)$")
TRAILING_DEGREE = re.compile(r"\s+(?:DO|MD|PhD|D\.O\.|M\.D\.)$")

# ---- phase 2 (52-file test, Dec 2026)
# a credit written as the legend's last sentence(s): "… arrow). Image courtesy of X." / "Reprinted with permission by Y."
CREDIT_LEAD = re.compile(
    r"(?i)^(?:(?:the\s+)?(?:images?|photos?|photographs?|figures?|illustrations?|drawings?)\s+)?"
    r"(?:courtesy\s+of|reprinted|reproduced|(?:adapted|modified|redrawn)\s+(?:with\s+permission\s+)?(?:from|by|after)\b|"
    r"(?:used\s+)?with\s+(?:kind\s+)?permission|used\s+by\s+permission|sources?\s*:|from\s*:|available(?:\s+(?:at|from))?\s*:|"
    r"data\s+from|©|copyright\b|(?:created|made|drawn|generated|designed|produced|rendered)\s+(?:with|using|in|on)\s+\S)"
)
# an author's note about permission inside a legend (not a credit line): flag it, never log it
LEGEND_NOTE = re.compile(
    r"(?i)\b(?:my\s+(?:own\s+)?(?:textbook|book|image|photo|figure|drawing|illustration)|from\s+(?:the\s+)?previous\s+edition|"
    r"(?:we|you)\s+could\s+use|would\s+(?:either\s+)?be\s+redrawn|redrawn\s+by\s+the\s+publisher|"
    r"needs?\s+(?:to\s+(?:get|obtain)\s+)?permission|permission\s+(?:note|needed|required|is\s+required|pending)|"
    r"[‘'\"“]used\s+with\s+permission[’'\"”])"
)
CHAPTER_LINE = re.compile(r"(?i)^\s*chapter\s+(\d+)\s*[.:]?\s*$")
# reference-entry paragraph styles of any house: REF-N, REF-U, ref, Reference, Bib, BIB-ENTRY …
REF_STYLE_ANY = re.compile(r"(?i)^(?:refs?|references?|bib|biblio|bibliography)(?:[-_ ]?(?:n|u|num|un|txt|text|entry|ent|list|bib|item)\d?)?$")
PICKUP_TAG = re.compile(r"(?i)<\s*p\s*/\s*u\s+(fig(?:ure)?s?\.?|table|box|case\s+study|photo)\s*(\d+(?:[.\-–]\d+)*[A-Za-z]?)\s*([^<>]*)>")
ITEM_REF = re.compile(r"(?i)\b(fig(?:ure)?s?\.?|table|box|case\s+study|photo)\s*(\d+(?:[.\-–]\d+)+[A-Za-z]?)")
STOCK_ID = re.compile(r"(?i)\b(shutterstock|getty(?:\s*images)?|istock(?:photo)?|adobe\s*stock|alamy|dreamstime)\b\D{0,24}?(\d{5,})")
PICKUP_WORD = re.compile(r"(?i)\bp\s*/\s*u\b|\bpick\s*-?\s*up\b")

ITEM_TYPES = ["Figure", "Table", "Box", "Quote of 50 or more words", "Other feature", "No perms needed", "Photo"]
ART_TYPES = ["1/c", "2/c", "4/c", "BW", "CP"]


def norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def classify_credit(credit: str) -> tuple[str, str]:
    """Credit class (POC sheet keyword list) and 'likely needs permission' (Yes / No / Check)."""
    low = (credit or "").lower()
    if not low.strip():
        return "No credit", "—"
    if re.search(r"shutterstock|istock|getty|adobe stock|asset id|dreamstime|alamy|123rf|biorender", low):
        return "Stock / URL", "Yes"
    if re.fullmatch(r"\(?\s*(?:from|source:?|image:?)?\s*(?:https?://|www\.)\S+\s*\)?\.?", low.strip()):
        return "Stock / URL", "Yes"  # the credit is only a web address
    if re.search(r"wolters|lippincott|\blww\b", low) and "courtesy" not in low:
        return "WK / LWW owned", "No"
    if "courtesy" in low:
        return "Courtesy of", "Yes"
    if re.search(r"adapted|modified|redrawn|based on", low):
        return "Adapted / Modified / Redrawn", "Yes"
    if re.search(r"©|copyright", low):
        return "Copyright ©", "Yes"
    if re.search(r"reprinted|reproduced", low):
        return "Reprinted / Reproduced", "Yes"
    if re.search(r"\bfrom\b|source|data from", low):
        return "From / Source", "Yes"
    if re.search(r"https?://|www\.", low) or WEB_DOMAIN.search(low):
        return "Stock / URL", "Yes"
    return "Other credit", "Check"


def figure_parts(caption: str) -> str:
    """' A-D' when the legend labels its parts A. B. C. D. / (A)…(D) / a| b|, else ''."""
    found = re.findall(r"(?:^|[\s.;:])\(?([A-Ha-h])(?:\)|\.(?=\s)|\s*\|)", " " + (caption or ""))
    seq: list[str] = []
    for x in found:
        x = x.upper()
        if (not seq and x == "A") or (seq and ord(x) == ord(seq[-1]) + 1):
            seq.append(x)
    return f" {seq[0]}-{seq[-1]}" if len(seq) >= 2 else ""


def join_authors(values: list[str]) -> str:
    names: list[str] = []
    for val in values:
        val = re.sub(r"\s+and\s+", ", ", val)
        for tok in (TRAILING_DEGREE.sub("", x.strip()) for x in val.split(",")):
            if tok and not DEGREE.match(tok) and tok not in names:
                names.append(tok)
    if len(names) > 1:
        return ", ".join(names[:-1]) + " and " + names[-1]
    return names[0] if names else ""


def plain(text: str) -> str:
    """Text without leading <TAG>s."""
    return LEAD_TAGS.sub("", text or "").strip()


def style_tag(p) -> str | None:
    """The Word paragraph style, when it is a WK tag code (CN, CT, H1, REF-U, FIG-LEG …)."""
    name = (getattr(p, "style_name", None) or getattr(p, "style_id", None) or "").strip()
    if re.fullmatch(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*", name) and name not in GENERIC_STYLES:
        return name
    return None


def captions(texts: list[str]) -> list[dict]:
    """Every caption / legend line: {i, kind, num, rest}; running-text callouts are left out."""
    out = []
    for i, t in enumerate(texts):
        mm = CAPTION.match(t)
        if not mm:
            continue
        rest = mm.group(3).strip()
        # 'Table 11.2 reviews the …' is running text; '<TN>TABLE 11.2 Review of Systems' (Barnum) is a caption:
        # a callout verb counts only in lower case on an untagged line
        if CALLOUT_VERB.match(rest) and rest[:1].islower() and not re.match(r"^\s*<[^<>]+>", t):
            continue
        kind = {"fig": "Figure", "fig.": "Figure"}.get(mm.group(1).lower(), mm.group(1).capitalize())
        num = re.sub(r"\s+", "", mm.group(2)).replace("–", "-")
        out.append({"i": i, "kind": kind, "num": num, "rest": rest})
    return out


def trailing_credit(text: str) -> tuple[str, str]:
    """(legend, credit) when the legend ends with a credit sentence ('… Image courtesy of X.'), else (text, '')."""
    t = norm(text)
    for mm in re.finditer(r"[.!?)\]]\s+", t):
        rest = t[mm.end():].strip()
        rest = re.sub(r"^[^.:;()]{1,40}:\s*(?=\S)", lambda x: "" if CREDIT_LEAD.match(rest[x.end():]) else x.group(0), rest)
        if len(rest) >= 8 and CREDIT_LEAD.match(rest):  # 'If using the original: Used with permission from …' keeps the credit only
            return t[: mm.end()].strip(), rest
    return t, ""


# ---- 12-book test (Dec 2026): bracketed legend text that is not a credit — "(arrows)", "(VMS)",
#      "(Hematoxylin and Eosin stain, 20x)", "Modified Radical Neck Dissection", "From 3 beats up to 30 s"
CREDIT_WORD = re.compile(
    r"(?i)\b(?:from|adapted|modified|redrawn|reprinted|reproduced|courtesy|source[sd]?|data|used\s+with|with\s+permission|"
    r"permission|based\s+on|published\s+in|after|copyright|credit|photo(?:graph)?\s+by|image\s+by|illustration\s+by|"
    r"(?:created|made|drawn|generated|designed|produced|rendered)\s+(?:with|using|in|by|on))\b|©"
)
# 'Created with BioRender.com', 'radiopaedia.org': a bare web domain is a source, like http:// or www.
WEB_DOMAIN = re.compile(r"(?i)\b[a-z0-9][a-z0-9\-]*\.(?:com|org|net|edu|gov|io|co|ai|info|int|ac\.[a-z]{2}|co\.[a-z]{2})\b")
CITE_SHAPE = re.compile(
    r"(?:\b(?:19|20)\d{2}\b|\bet\s+al\b|\beds?\.|\bedition\b|\bpress\b|\bpublish|\bjournal\b|\bj\s+[a-z]|\binc\b|\bllc\b|\bltd\b|"
    r"\buniversity\b|\bmuseum\b|\bhospital\b|\bclinic\b|\blibrary\b|\barchives?\b|\bcollection\b|\bassociation\b|\bsociety\b|\bcollege\b|\binstitute\b|\bfoundation\b|\bdepartment\b|\bcenters?\b|https?://|www\.|"
    r"\bwolters\b|\blippincott\b|\belsevier\b|\bspringer\b|\bwiley\b|\bshutterstock\b|\bgetty\b|\bistock\b|\bwikimedia\b|\bdr\.|\bmd\b|\bphd\b)",
    re.I,
)
PREV_EDITION = re.compile(r"(?i)\b(?:modified|adapted|redrawn|updated|revised)\s+from\s+(?:the\s+)?(?:figure|fig\.?|table|box)\s+[\d.\-]+\s+"
                          r"(?:in|of)\s+the\s+(?:first|second|third|fourth|fifth|sixth|previous|prior|last|\d+(?:st|nd|rd|th))\s+edition")
REF_POINTER = re.compile(
    r"(?i)^\(?\s*(adapted|modified|reprinted|reproduced|redrawn|derived|data|as\s+per)?\s*(with\s+permission\s+)?(?:from\s+)?"
    r"(?:ref(?:erence)?s?\.?\s*)?\[?(\d{1,3})\]?\s*\)?\.?$"
)
LEAD_NEXT = re.compile(r"(?i)\b(modified|adapted|redrawn|from|based\s+on|data|source)\s*:?\s+(\S+)")


def _caps(text: str) -> int:
    """Capitalised words that do not start a sentence: names, titles, organisations."""
    words = re.findall(r"(?:^|(?<=[^.!?]\s))([A-Z][a-zA-Z'’\-]+)", text)
    return len(words)


def credit_ok(credit: str) -> bool:
    """True when the text reads as a credit line (a lead word and a source, or a bare citation)."""
    c = norm(credit).strip("()[] .;:")
    if len(c) < 8 or PREV_EDITION.search(c):
        return False
    if re.search(r"https?://|www\.", c) or WEB_DOMAIN.search(c) or re.search(r"\b(?:19|20)\d{2}\s*;\s*\d+", c) \
            or re.search(r"(?i)\b(?:adapted|modified|reprinted|reproduced|redrawn|derived|data)\s+(?:with\s+permission\s+)?from\s+(?:ref(?:erence)?\.?\s*)?\[?\d{1,3}\]?$", c) \
            or re.search(r"(?i)^(?:as\s+per|see)\s+ref(?:erence)?s?\.?\s*\[?\d{1,3}\]?$", c):
        return True  # a web address, a journal citation (2015;517…), 'adapted from 5' (reference 5)
    cite = bool(CITE_SHAPE.search(c))
    caps = _caps(c)
    lead = CREDIT_WORD.search(c)
    if not lead:
        return cite and caps >= 2
    m = LEAD_NEXT.search(c)
    if m and not cite:
        word, nxt = m.group(1).lower(), m.group(2)
        if word in ("modified", "adapted", "redrawn") and nxt.lower() not in ("from", "with", "by", "after", "and", "or"):
            return False  # 'Modified Radical Neck Dissection', 'Modified Brocks'
        if word in ("from", "based on", "data", "source") and (nxt[:1].islower() or nxt[:1].isdigit()) and caps < 2:
            return False  # 'From 3 beats up to 30 s', 'based on anatomical sites', 'From the first movement …'
    return cite or caps >= 1 or "©" in c


def open_bracket_credit(text: str) -> tuple[str, str]:
    """(legend, credit) when the legend ends in a credit bracket that is never closed — Barnum Figure 5-2:
    '… Health Model. (From Materials developed by the CDC … Workplace health model.' — else (text, '')."""
    t = norm(text)
    for mm in reversed(list(re.finditer(r"\(", t))):
        rest = t[mm.start():]
        if ")" in rest:
            break  # a closed bracket after it: not an open credit
        credit = rest[1:].strip(" .;")
        if (CREDIT_START.match(credit) or CREDIT_LEAD.match(credit)) and credit_ok(credit):
            return t[:mm.start()].strip(), credit
    return t, ""


PARA_END = re.compile(  # where a legend has run on into the next block: 'Box Legends', '<BXT>', the next 'Figure 5-3.'
    r"\s(?:figure|table|box|photo)\s+legends\b|<[A-Za-z][\w/-]*>|\s(?:figure|fig\.|table|box)\s+\d+[\-–.]\d+[A-Za-z]?[.:\u2002\u2003]", re.I)


def _one_para(text) -> str:
    """Text from the legacy inline scanner cut back to its own legend (it can run on past an unclosed bracket)."""
    t = norm(text)
    mm = PARA_END.search(t, 1)
    return (t[:mm.start()] if mm else t).strip()[:600]


def _illustration_sheets(texts: list[str], n, paras: list | None = None) -> list[dict]:
    """Figures of an art-program illustration-sheet file: [{num, parts, cap, credit, note}].

    Each sheet starts with 'ILLUSTRATION SHEET'. Its number: the '<Fig05-03>' placement tag, else
    'Renumber as Fig. 5.2', else the image file in 'Location' ('…-ch005-image003.eps'; 'unimage' = unnumbered, skipped).
    """
    starts = [j for j, t in enumerate(texts) if re.fullmatch(r"\s*illustration\s+sheet\s*", t or "", re.I)]
    if len(starts) < 2:
        return []
    found: dict[str, dict] = {}
    unplaced: list[str] = []
    for a, b in zip(starts, starts[1:] + [len(texts)]):
        seg = [norm(t) for t in texts[a + 1:b] if t and norm(t)]
        # the legend is a body paragraph of the sheet; the form fields (author, title, asset id) are table cells
        body = [norm(texts[k]) for k in range(a + 1, b) if texts[k] and norm(texts[k])
                and not (paras is not None and k < len(paras) and getattr(paras[k], "table_nesting", 0))]
        blob = " ".join(seg)
        num, parts = None, ""
        if mm := re.search(r"<\s*fig\.?\s*0*(\d+)\s*[-.–]\s*0*(\d+)([a-z]?)\s*>", blob, re.I):
            num, parts = f"{int(mm.group(1))}.{int(mm.group(2))}", mm.group(3).upper()
        elif mm := re.search(r"(?i)renumber\s+as\s+fig(?:ure)?\.?\s*(\d+)\s*[-.–]\s*(\d+)", blob):
            num = f"{int(mm.group(1))}.{int(mm.group(2))}"
        elif mm := re.search(r"(?i)\bch0*(\d+)-image0*(\d+)([a-z]?)\.", blob):
            # the image file name alone is not a figure number: in Barnum such sheets are art dropped from the edition
            unplaced.append(f"{int(mm.group(1))}.{int(mm.group(2))}{mm.group(3).upper()}")
            continue
        if num is None or (n is not None and num.split(".")[0] != str(n) and n):
            continue
        cap = next((t for t in body if not re.match(r"(?i)^(requested modifications|revision information|title/edition|author|"
                                                    r"new fig|chapter:|convert|credit:|<fig|renumber|location|asset|proj|restrictions|"
                                                    r"pick\s*-?up from|new art|title:|anderson/|foundations of)", t)
                    and len(t) > 3 and ":" not in t[:18] and not re.search(r"\d{9,}|/", t)), "")
        credit = next((re.sub(r"(?i)^credit:\s*", "", t).strip().strip("()").strip() for t in seg if re.match(r"(?i)^credit:\s*\S", t)), "")
        note = next((t for t in seg if re.match(r"(?i)^<\s*fig", t)), "")
        x = found.setdefault(num, {"num": num, "parts": set(), "cap": cap, "credit": credit, "note": note})
        if parts:
            x["parts"].add(parts)
        x["cap"] = x["cap"] or cap
        x["credit"] = x["credit"] or credit
    out = []
    for x in found.values():
        p = sorted(x["parts"])
        x["parts"] = f" {p[0]}-{p[-1]}" if len(p) > 1 else ""
        x["note"] = re.sub(r"^<[^<>]+>\s*", "", x["note"])[:200]
        out.append(x)
    out.sort(key=lambda x: [int(v) for v in x["num"].split(".")])
    if unplaced:  # reported by the caller, not logged
        out.append({"num": None, "unplaced": sorted(set(unplaced), key=_num_key)})
    return out


BARE_CITE = re.compile(  # 'Soriano RP, Szilagyi PG, …', 'Conroy VM, Murray B, …', 'Smith, A. B., …'
    r"^(?:(?:van|von|der|den|de|da|del|di|du|le|la)\s+)*[A-Z][\w'’\-]+,?\s+(?:[A-Z]{1,3}|[A-Z]\.(?:\s?[A-Z]\.)*)[,;.]\s")


def _bare_cite(text: str) -> bool:
    """A citation with no lead word: author list + a source shape (ed., year, publisher, journal)."""
    t = norm(text)
    return bool(BARE_CITE.match(t)) and bool(CITE_SHAPE.search(t)) and credit_ok(t) and len(t) >= 30


def legend_note(text: str) -> str:
    """The sentence of a legend that is an author's permission note ('… from my textbook … used with permission'), or ''."""
    for sent in re.split(r"(?<=[.!?])\s+", norm(text)):
        if LEGEND_NOTE.search(sent):
            return sent
    return ""


BOX_BLOCK_TAG = re.compile(r"(?i)^(?:N|UN)?BX[\w-]*$|^BOX[\w-]*$|^SB[\w-]*$|^SIDEBAR[\w-]*$")
BOX_STYLE = re.compile(r"(?i)^(?:N|UN)?BX(\d*)(?:[-_][\w-]+)?$")
FEATURE_NAMED = re.compile(
    r"(?i)^\s*(?:<[^<>]*>\s*)*(?:test yourself|fact(?: check)?|mind jogger|pause to self[- ]reflect|think about it|did you know|"
    r"reinforcing client and family teaching|clinical (?:alert|tip|pearl)s?|nursing (?:alert|tip)s?|key points?|concept mastery)\b"
)


def box_blocks(paras: list, texts: list[str]) -> list[dict]:
    """Box blocks: '<BXT>' … '</BXT>' tag pairs, else runs of box-styled paragraphs (BX1-TXT, BX3-TTL …).

    [{start, end, numbered, how}] — numbered when a 'Box N.x' caption is inside.
    """
    out: list[dict] = []
    inside = set()
    for j, t in enumerate(texts):
        mm = re.match(r"^\s*<([A-Za-z][\w-]*)>\s*$", t) or re.match(r"^\s*<([A-Za-z][\w-]*)>", t)
        if not mm or not BOX_BLOCK_TAG.match(mm.group(1)):
            continue
        close = f"</{mm.group(1)}>".lower()
        end = next((k for k in range(j + 1, min(j + 400, len(texts))) if close in texts[k].lower()), None)
        if end is None or j in inside:
            continue
        out.append({"start": j, "end": end, "how": f"<{mm.group(1)}> … </{mm.group(1)}>"})
        inside.update(range(j, end + 1))
    run_kind, run_start, last = None, None, None
    for j, (p, t) in enumerate(zip(paras, texts)):
        if not t or j in inside:
            continue
        tag = (re.match(r"^\s*<([A-Za-z][\w-]*)>", t) or [None, ""])[1]
        sty = (getattr(p, "style_name", None) or "").strip()
        mm = BOX_STYLE.match(sty) or (BOX_STYLE.match(tag) if tag else None)
        kind = ("BX" + mm.group(1)) if mm else None
        title = bool(re.search(r"(?i)(?:TTL|TITLE|HEAD|-T$)", sty or tag or ""))
        if kind and run_kind == kind and not (title and last is not None and j - last > 0 and _box_has_body(paras, texts, run_start, last)):
            last = j
            continue
        if run_kind:
            out.append({"start": run_start, "end": last, "how": f"{run_kind} styled paragraphs"})
        run_kind, run_start, last = (kind, j, j) if kind else (None, None, None)
    if run_kind:
        out.append({"start": run_start, "end": last, "how": f"{run_kind} styled paragraphs"})
    out.sort(key=lambda b: b["start"])
    kept: list[dict] = []
    for b in out:
        body = [texts[k] for k in range(b["start"], b["end"] + 1) if texts[k]]
        if body and all(re.match(r"(?i)^\s*<connect>", t) for t in body):  # Barnum: 'A table … is available online' pointer
            continue
        if kept and body and re.match(r"(?i)^\s*<CTA>", body[0]) and b["start"] - kept[-1]["end"] <= 3:
            kept[-1]["end"] = b["end"]  # critical-thinking answer: part of the scenario box above
            continue
        kept.append(b)
    for b in kept:
        b["numbered"] = any(re.match(r"(?i)^\s*(?:<[^<>]*>\s*)*box\s*\d+(?:[.\-]\d+)+", texts[k]) for k in range(b["start"], b["end"] + 1))
    return kept


def _box_has_body(paras, texts, a, b) -> bool:
    return any(not re.search(r"(?i)TTL|TITLE|HEAD", (getattr(paras[k], "style_name", None) or "")) for k in range(a, b + 1) if texts[k])


def looks_like_names(t: str) -> bool:
    """An untagged author line: 'Savanah D. Gisriel and Mina L. Xu', 'Kim S. Schairer, M. Patric Feeney'."""
    t = norm(t)
    if not t or len(t) > 160 or t.endswith((".", ":", "?")) and not re.search(r"\b[A-Z]\.$", t):
        return False
    if re.search(r"\d{2,}|https?://", t) or len(t.split()) < 2:
        return False
    words = [w for w in re.split(r"[\s,&]+", t) if w and w.lower() not in ("and", "with")]
    caps = sum(1 for w in words if w[0].isupper())
    return caps >= 0.8 * len(words) and (bool(re.search(r",|\band\b|&", t)) or 2 <= len(words) <= 4)


def item_key(kind: str, num: str) -> tuple[str, str]:
    """('Figure', '12.1') for 'Fig', '12-1' …: the same item however it is written."""
    k = kind.lower().rstrip(".s")
    kind = {"fig": "Figure", "figure": "Figure", "table": "Table", "box": "Box", "photo": "Photo"}.get(k, "Case Study" if k.startswith("case") else kind.title())
    return kind, re.sub(r"[\-–]", ".", re.sub(r"\s+", "", num))


def _flag(flags: list[dict], area: str, msg: str) -> None:
    flags.append({"area": area, "msg": msg, "done": False})


def _num_key(x: str):
    out = []
    for v in re.split(r"[.\-]", x):
        m = re.match(r"(\d*)(.*)", v)
        out.append((int(m.group(1)) if m.group(1) else -1, m.group(2)))
    return out


def analyze_files(paths: list[Path], ai: bool = False, rels: dict[str, str] | None = None) -> list[dict]:
    """Analyse chapter files; one dict per file, sorted by chapter number.

    ai=True also runs the optional Gemini credit check (ai_credits.py) on every chapter.
    rels: {file path: path inside the upload ('Section I/A/Acid phosphatase.docx')} for grouping.
    """
    cfg = AppConfig.load(CONFIG_PATH)
    opts = options_from_config(cfg)
    opts.calculate_page_count = False  # Word COM is not available; MSP comes from msp.count_msp
    batch = DocumentProcessor(cfg).process_files(list(paths), opts, template_path=None)
    out = [_chapter(m, cfg) for m in batch.documents]
    for c, m in zip(out, batch.documents):
        c["rel"] = (rels or {}).get(str(m.file_path)) or c["file"]
    if ai:
        from concurrent.futures import ThreadPoolExecutor

        by_name = {Path(p).name: Path(p) for p in paths}
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda c: _ai_check(c, by_name.get(c["file"])), out))
    out.sort(key=lambda c: (c["n"] is None, c["n"] or 0, c["file"]))
    return out


def _ai_check(ch: dict, path: Path | None) -> None:
    """Merge the Gemini credit list into the chapter: confirm, report differences, add what the rules missed."""
    from . import ai_credits
    from .perm_extractor import extract_text_from_docx

    flags = ch["flags"]
    ch["ai"] = {"model": ai_credits.model_name(), "items": 0, "confirmed": 0, "different": 0, "added": 0, "unverified": 0}
    if path is None or ch.get("errors"):
        return
    try:
        doc_text = "\n".join(str(t) for t in extract_text_from_docx(str(path))[0])  # (paragraphs, table indices …)
        items = ai_credits.ask(doc_text)
    except Exception as exc:
        logger.warning("EC Tool AI credit check failed on %s: %s", path.name, exc)
        _flag(flags, "AI check", f"AI credit check could not run: {str(exc)[:160]}")
        ch["ai"]["error"] = str(exc)[:300]
        return
    squashed = ai_credits.squash(doc_text)
    have = {(p["type"], re.sub(r"^[^0-9]*", "", p["num"])): p for p in ch["perms"]}
    stats = ch["ai"]
    stats["items"] = len(items)
    for it in items:
        num = re.sub(r"^[^0-9]*", "", it["num"])
        if not num:
            if any(ai_credits.same(it["credit"], p["credit"]) for p in ch["perms"]):
                continue  # already logged (e.g. a Photo the AI did not number)
            _flag(flags, "AI check", f"AI found an unnumbered {it['type'].lower()} with a credit: {it['credit'][:120]}")
            continue
        cur = have.get((it["type"], num))
        if cur is not None:
            if ai_credits.same(it["credit"], cur["credit"]):
                cur["ai"] = "confirmed"
                stats["confirmed"] += 1
            else:
                cur["ai"] = "different"
                cur["ai_credit"] = it["credit"]
                stats["different"] += 1
                _flag(flags, "AI check", f"{it['type']} {num}: AI reads the credit as “{it['credit'][:140]}”")
            continue
        verified = ai_credits.in_text(it["credit"], squashed)
        cls, likely = classify_credit(it["credit"])
        perm = {"type": it["type"], "num": num, "cap": norm(it["cap"]), "credit": it["credit"], "cls": cls, "likely": likely,
                "src": "AI (Gemini)" if verified else "AI (Gemini) — not found in the Word text", "include": verified,
                "ai": "added" if verified else "unverified"}
        ch["perms"].append(perm)
        have[(it["type"], num)] = perm
        if verified:
            stats["added"] += 1
        else:
            stats["unverified"] += 1
            _flag(flags, "AI check", f"{it['type']} {num}: AI credit is not printed in the Word file — added switched off, confirm")
    if stats["added"]:
        _flag(flags, "AI check", f"AI found {stats['added']} credit line(s) the rules missed — check them in Permissions")
    order = {"Figure": 0, "Photo": 1, "Table": 2, "Box": 3}
    ch["perms"].sort(key=lambda p: (order.get(p["type"], 9), _num_key(re.sub(r"^[^0-9]*", "", p["num"]) or "0")))
    if stats["added"]:
        logged = {p["num"] for p in ch["perms"] if p["type"] == "Figure"}
        for f in ch["flags"]:
            if f["area"] == "Permissions" and "have no credit line" in f["msg"]:
                missing = [x for x in ch["figs"] if x not in logged]
                f["msg"] = (f"{len(missing)} figure(s) have no credit line and are not logged: " + ", ".join(missing[:10])) if missing else "All figures now have a credit line"
                f["done"] = not missing


def _chapter(m, cfg) -> dict:
    path = Path(m.file_path)
    flags: list[dict] = []
    ev: dict[str, dict] = {}
    base = {"file": path.name, "flags": flags, "ev": ev, "errors": list(m.errors)}
    if m.errors and not m.legend_state == "extracted":
        for e in m.errors:
            _flag(flags, "Chapter list", e)
        return {**base, "n": m.normalized_chapter, "sheet": None, "title": "", "author": "", "msp": None, "words": 0,
                "refs": None, "tables": None, "boxes": 0, "item1_label": "", "figs": [], "art": [], "perms": [], "notes": []}

    with DocxPackageReader(path) as pkg:
        parsed = ParagraphExtractor(pkg, include_inserted=True, include_deleted=False).extract()
    paras = parsed.body_paragraphs
    texts = [norm(p.text) for p in paras]
    from .docx_extras import DocxExtras

    try:
        with DocxExtras(path) as dx:
            n_ins, n_del = dx.revisions()
            word_table_list = dx.tables()
            word_comments = dx.comments()
            endnotes = dx.endnotes()
            word_pages = dx.pages()
    except Exception as exc:  # extras only; never fail the chapter on them
        logger.warning("EC Tool docx extras failed on %s: %s", path.name, exc)
        n_ins = n_del = 0
        word_table_list, word_comments, endnotes, word_pages = None, [], [], None
    if n_ins or n_del:
        _flag(flags, "Chapter list", f"{n_ins} tracked insertion(s) / {n_del} deletion(s) in this file — counts use the text with "
              "the changes accepted; accept or reject the changes before the final count")
    elif parsed.track_revisions:
        _flag(flags, "Chapter list", "Track Changes is on in this file — inserted text counted, deleted text ignored")

    # paragraphs with no inline tag carry their Word style as the tag (WK styles are the tag codes)
    tagged = [t if (not t or TAG.match(t) or not style_tag(p)) else f"<{style_tag(p)}>{t}" for p, t in zip(paras, texts)]

    def tagline(tag: str, need_text: bool = False):
        for i, t in enumerate(tagged):
            mm = TAG.match(t)
            if mm and mm.group(1).upper() == tag and (mm.group(2) or not need_text):
                return i, t
        return None, None

    # untagged opening: 'Chapter 8' / title / author lines in plain paragraphs (no <CN>, no <CT>)
    opening: dict = {}
    if tagline("CN")[0] is None and tagline("CT", need_text=True)[0] is None:
        lines = [(j, plain(t)) for j, t in enumerate(texts[:60]) if plain(t)][:10]
        for k, (j, t) in enumerate(lines):
            mm = CHAPTER_LINE.match(t)
            if not mm:
                continue
            opening["n"] = (j, t, int(mm.group(1)))
            if k + 1 < len(lines) and not CAPTION.match(lines[k + 1][1]) and len(lines[k + 1][1]) <= 200:
                opening["title"] = lines[k + 1]
                if k + 2 < len(lines) and looks_like_names(lines[k + 2][1]):
                    opening["author"] = lines[k + 2]
            break

    # ---- chapter number (H1)
    n = m.normalized_chapter
    i, t = tagline("CN")
    ev["H1"] = {"p": i, "text": t, "rule": "<CN> tag → chapter number"}
    if n is None and t is not None and TAG.match(t).group(2):
        n = normalize_chapter_number(TAG.match(t).group(2))
        if n is not None:
            ev["H1"]["rule"] = "CN paragraph style → chapter number"
    if n is None and "n" in opening:
        j, t, n = opening["n"]
        ev["H1"] = {"p": j, "text": t, "rule": "untagged 'Chapter N' line at the top of the file"}
        _flag(flags, "Chapter list", f"Chapter number {n} read from an untagged 'Chapter {n}' line (no <CN> tag) — confirm")
    if n is None:
        n = infer_chapter_from_filename(path.name)
        if n is not None:
            ev["H1"] = {"p": None, "text": path.name, "rule": "no chapter number in the file → taken from the file name"}
            _flag(flags, "Chapter list", f"No chapter number in the file — {n} taken from the file name, confirm")
    if n is None:
        _flag(flags, "Chapter list", "No chapter number found (no <CN> tag, none in the file name) — enter it by hand")
    for e in m.errors:
        _flag(flags, "Chapter list", e)

    # ---- title (H2)
    title = m.chapter_title
    i, t = tagline("CT", need_text=True)
    if not title and t is not None:
        title = TAG.match(t).group(2)
        ev["H2"] = {"p": i, "text": t, "rule": "CT paragraph style"}
    elif title:
        ev["H2"] = {"p": i, "text": t, "rule": "<CT> tag"}
    elif (sub := tagline("SUB-CT", need_text=True))[0] is not None or (sub := tagline("CST", need_text=True))[0] is not None:
        # section books (Sweitzer): '<SUB-CT>8.7 Von Willebrand disease' — the section id is kept apart
        i, t = sub
        title = re.sub(r"^\s*\d{1,2}(?:\.\d{1,2}){1,2}\.?\s+", "", TAG.match(t).group(2)).strip()
        ev["H2"] = {"p": i, "text": t, "rule": f"<{TAG.match(t).group(1)}> section title (section number removed)"}
    elif (j := next((j for j, p in enumerate(paras[:40]) if texts[j] and re.fullmatch(
            r"(?i)ct|chapter\s*title|chaptertitle", (getattr(p, "style_name", None) or "").strip())), None)) is not None:
        title = plain(texts[j])
        ev["H2"] = {"p": j, "text": texts[j], "rule": f"'{paras[j].style_name}' paragraph style (chapter title)"}
    elif "title" in opening:
        j, title = opening["title"]
        ev["H2"] = {"p": j, "text": texts[j], "rule": "untagged line after 'Chapter N' (no <CT> tag)"}
        _flag(flags, "Chapter list", f"Title read from an untagged line (no <CT> tag): “{title[:80]}” — confirm")
    else:
        ev["H2"] = {"p": None, "text": None, "rule": "no <CT> / <TITLE> found"}
        for j, tt in enumerate(texts[:6]):
            mm = TAG.match(tt)
            if mm and mm.group(1).upper() == "TITLE" and mm.group(2):
                title = mm.group(2)
                ev["H2"] = {"p": j, "text": tt, "rule": "<CT> missing → first <TITLE> used"}
                break
        if not title:  # untagged section files (Restrepo): 'NEUROPSYCHIATRIC TESTING' as the first all-caps line
            for j, (p, tt) in [(j, x) for j, x in enumerate(zip(paras, texts)) if plain(x[1])][:12]:
                pt = plain(tt)
                if not pt or re.search(r"(?i)side|bar|header|footer", getattr(p, "style_name", None) or "") or CAPTION.match(tt):
                    continue
                letters = re.sub(r"[^A-Za-z]", "", pt)
                if len(letters) >= 3 and letters.isupper() and len(pt.split()) <= 12 and not pt.endswith("."):
                    title = pt
                    ev["H2"] = {"p": j, "text": tt, "rule": "no title tag → first all-caps line at the top"}
                    break
        _flag(flags, "Chapter list", "<CT> title tag missing" + (" — title read from the text, confirm" if title else ""))
    if title:
        t2 = re.sub(r"\s*\((?:aka|a\.k\.a\.)[^)]*\)\s*$", "", title, flags=re.I).strip()
        if t2 != title:
            ev["H2"]["rule"] += "; '(aka …)' removed"
            title = t2

    # ---- author (H3)
    cau = [(j, TAG.match(tt).group(2)) for j, tt in enumerate(tagged)
           if TAG.match(tt) and TAG.match(tt).group(1).upper() in ("CAU", "AU") and TAG.match(tt).group(2)]
    author = join_authors([v for _, v in cau])
    ev["H3"] = {
        "p": cau[0][0] if cau else None,
        "text": " | ".join(texts[j] for j, _ in cau) or None,
        "rule": "<CAU> tag(s); degrees (DO, PhD, FAAO …) removed" + ("; several <CAU> lines joined" if len(cau) > 1 else ""),
    }
    if not cau and "author" in opening:
        j, line = opening["author"]
        author = join_authors([line])
        ev["H3"] = {"p": j, "text": texts[j], "rule": "untagged name line under the title (no <CAU> tag); degrees removed"}
        _flag(flags, "Chapter list", f"Author read from an untagged line (no <CAU> tag): “{author[:80]}” — confirm")
    elif not cau:
        _flag(flags, "Chapter list", "<CAU> author tag missing")
    elif len(cau) > 1:
        _flag(flags, "Chapter list", f"{len(cau)} <CAU> lines — joined, confirm")

    # ---- MSP (B6)
    msp = count_msp(texts, paras, word_pages)
    ev["B6"] = msp["ev"]
    for f in msp["flags"]:
        _flag(flags, "MSP", f)

    # ---- references (B7): engine; else reference-entry paragraph style (REF-N, REF-U …);
    #      else any References / Suggested Readings heading, however it is tagged
    refs, rr, ref_ev = m.total_references, m.reference_result, None
    if refs is None:
        entry = [j for j, tt in enumerate(tagged) if (mm := TAG.match(tt)) and REF_ENTRY_STYLE.match(mm.group(1)) and mm.group(2)
                 and not REF_HEADING.match(plain(tt).rstrip(". "))]
        if entry:
            refs = len(entry)
            styles = sorted({TAG.match(tagged[j]).group(1) for j in entry})
            ref_ev = {"p": entry[0], "text": texts[entry[0]], "first": plain(texts[entry[0]])[:160], "last": plain(texts[entry[-1]])[:160],
                      "rule": f"{refs} paragraphs in the reference-entry style ({', '.join(styles)})"}
        else:
            for j, tt in enumerate(tagged):
                if tt and REF_HEADING.match(plain(tt).rstrip(". ")):
                    fake = [copy.copy(p) for p in paras]
                    fake[j].text = "<H1>References"
                    rr = extract_references(fake, cfg)
                    refs = rr.total_count
                    _flag(flags, "References", f"'{plain(tt)}' heading is not tagged <H1>References (paragraph {j}) — counted anyway, confirm")
                    break
    if ref_ev:
        ev["B7"] = ref_ev
    elif refs is None:
        refs = 0
        _flag(flags, "References", "No References section found — 0 written, confirm")
        ev["B7"] = {"p": None, "text": None, "rule": "no References heading → 0"}
    else:
        start = rr.start_paragraph_index
        ev["B7"] = {
            "p": start, "text": texts[start] if start is not None and start < len(texts) else None,
            "first": rr.entries[0].text[:160] if rr.entries else "", "last": rr.entries[-1].text[:160] if rr.entries else "",
            "rule": "entries under the References heading (numbering, author + year, continuation lines joined)",
        }
        if any("mixed" in w.lower() for w in rr.warnings):
            _flag(flags, "References", "Numbered and unnumbered entries are mixed — confirm the count")

    # any house's reference-entry paragraph style (ref, Reference, REF-N, Bib …): one paragraph = one entry
    def _style(p) -> str:
        return (getattr(p, "style_name", None) or getattr(p, "style_id", None) or "").strip()

    style_entries = [j for j, (p, tt) in enumerate(zip(paras, texts))
                     if plain(tt) and REF_STYLE_ANY.match(_style(p)) and not REF_HEADING.match(plain(tt).rstrip(". "))
                     and not CAPTION.match(tt) and not re.match(r"(?i)^\s*<\s*(?:H\d|HEAD\w*|TITLE)\s*>", tt)]
    if len(style_entries) >= 3 and (not refs or abs(len(style_entries) - refs) > 0.1 * refs):
        old = refs
        refs = len(style_entries)
        styles = sorted({_style(paras[j]) for j in style_entries})
        ev["B7"] = {"p": style_entries[0], "text": texts[style_entries[0]], "first": plain(texts[style_entries[0]])[:160],
                    "last": plain(texts[style_entries[-1]])[:160],
                    "rule": f"{refs} paragraphs in the reference-entry style ({', '.join(styles)})"}
        flags[:] = [f for f in flags if not (f["area"] == "References" and f["msg"].startswith("No References section"))]
        if old:
            _flag(flags, "References", f"Reference-entry style count ({refs}) differs from the entries read under the heading "
                  f"({old}) by more than 10% — {refs} used, confirm")

    # 12-book test: one entry per paragraph under every reference heading, whatever its style; summary lines
    # (REF-U2 after REF-U) and continuation lines are not entries. Matches the manual logs best (300/351 vs 257/351).
    sr = section_refs(paras, texts)
    if sr["count"] >= 3 and sr["count"] != refs:
        old = refs
        refs = sr["count"]
        first = next(s["start"] for s in sr["sections"] if s["entries"])
        ev["B7"] = {"p": first, "text": texts[first], "first": sr["first"], "last": sr["last"],
                    "rule": f"{refs} entries under the reference heading(s), one per paragraph"
                            + (f"; {sr['annot']} summary line(s) after entries left out" if sr["annot"] else "")}
        flags[:] = [f for f in flags if not (f["area"] == "References" and f["msg"].startswith(("No References section", "Reference-entry style")))]
        if old and abs(refs - old) > 0.1 * old:
            _flag(flags, "References", f"Entries under the reference heading ({refs}) differ from the numbered/joined entry "
                  f"count ({old}) by more than 10% — {refs} used, confirm")
    if not refs and len(endnotes) >= 3:
        refs = len(endnotes)
        ev["B7"] = {"p": None, "text": None, "first": endnotes[0][:160], "last": endnotes[-1][:160],
                    "rule": f"no entries in the body → {refs} Word endnotes (the reference list is kept as endnotes)"}
        flags[:] = [f for f in flags if not (f["area"] == "References" and f["msg"].startswith("No References section"))]
        _flag(flags, "References", f"References are Word endnotes — {refs} counted, confirm")

    # ---- tables (B8)
    caps = captions(texts)
    capnums = sorted({mm.group(1) for tt in texts if (mm := TABLE_CAP.match(tt))}
                     | {c["num"] for c in caps if c["kind"] == "Table"}
                     # Koyner: the caption line is just 'TABLE 44.3' (title on the next line)
                     | {mm.group(1) for p, tt in zip(paras, texts) if getattr(p, "table_nesting", 0) == 0
                        and (mm := re.match(r"(?i)^\s*(?:<[^<>]*>\s*)*table\s+(\d+(?:[.\-]\d+)+[A-Za-z]?)\s*$", tt))}, key=_num_key)
    word_tables = m.total_tables or 0
    feature_tables = 0
    if word_table_list is not None:  # 1-column / 'Test Yourself' / <CSN> tables are feature boxes, not tables
        feature_tables = sum(1 for x in word_table_list if x["feature"])
        word_tables = len(word_table_list) - feature_tables
    if not capnums:  # 'Table 1. Definitions …' — captions numbered without the chapter (Koyner)
        capnums = sorted({mm.group(1) for p, tt in zip(paras, texts) if getattr(p, "table_nesting", 0) == 0
                          and (mm := re.match(r"(?i)^\s*(?:<[^<>]*>\s*)*table\s+(\d{1,3})\s*[.:]\s+\S", tt))}, key=int)
    if capnums:
        tables = len(capnums)
        rule = f"{tables} distinct table captions (Word tables in the file: {word_tables})"
    else:  # 12-book test + Giusti Ch 8: the manual logs count captioned tables only (layout tables are not 'tables')
        tables = 0
        rule = f"no table captions → 0 (Word tables in the file: {word_tables}, none captioned)"
        if word_tables:
            _flag(flags, "Tables", f"{word_tables} Word table(s) with no 'Table N.x' caption — not counted (0 written); "
                  "enter the number if they are numbered tables")
    if feature_tables:
        rule += f"; {feature_tables} Word table(s) that are feature boxes left out"
        _flag(flags, "Tables", f"{feature_tables} Word table(s) look like feature boxes (1 column, box tag or feature title "
              "such as 'Test Yourself') — not counted as tables, confirm")
    ev["B8"] = {"rule": rule, "items": capnums}
    if word_tables != len(capnums):
        _flag(flags, "Tables", f"Word tables ({word_tables}) ≠ table captions ({len(capnums)}) — {tables} used, confirm")
    odd = [x for x in capnums if ".." in x or "--" in x]
    if odd:
        _flag(flags, "Tables", "Malformed table number(s): " + ", ".join(odd))

    # ---- boxes / Item 1 (B9, C9)
    boxes = [lg for lg in m.legends if lg.kind == "Box"]
    box_nums = list(dict.fromkeys(b.number for b in boxes))  # Kincheloe: a box legend can appear twice
    box_nums += sorted({c["num"] for c in caps if c["kind"] == "Box"} - set(box_nums), key=_num_key)
    ev["B9"] = {"rule": "Box legends / <BX> blocks / 'BOX N.x' titles", "items": box_nums}
    # 12-book test: the manual logs count in Item 1 the unnumbered boxes too (Hall, Holzman, Barnum, Schocken), the
    # named feature boxes (Kincheloe: Test Yourself, Mind Jogger …) and visual abstracts (Koyner)
    blocks = box_blocks(paras, texts)
    feature_named = [x for x in (word_table_list or []) if FEATURE_NAMED.match(x.get("first") or "")]

    def _is_feature(b: dict) -> bool:  # Kincheloe: '<BX>' wraps the 'Mind Jogger' table — counted once, as a feature box
        rng = range(b["start"], b["end"] + 1)
        if not feature_named:
            return False
        own = [texts[k] for k in range(b["start"] + 1, b["end"]) if texts[k] and not getattr(paras[k], "table_nesting", 0)
               and not re.fullmatch(r"\s*</?[A-Za-z][\w-]*>\s*", texts[k])]
        # '<BX>' + a Word table + '</BX>': only a wrapper — the table is a feature box (counted) or a case study (not Item 1)
        return not own or any(FEATURE_NAMED.match(texts[k] or "") for k in rng)
    # Holzman: the '<BX-KP>' Key Points box that opens each chapter is not an Item 1 box in the manual log
    opener = [b for b in blocks if re.search(r"(?i)[-_](?:KP|OBJ|LO)\b|key\s*points|objectives", b["how"] + " " + texts[b["start"]])]
    unnumbered = [b for b in blocks if not b["numbered"] and not _is_feature(b) and b not in opener]
    if opener:
        ev["B9"]["left_out"] = [f"{b['how']} (key points / objectives box)" for b in opener[:10]]
    vas = sorted({mm.group(1) for tt in texts if (mm := re.match(r"(?i)^\s*(?:<[^<>]*>\s*)*(?:visual\s+abstract|VA)\s*(\d+(?:\.\d+)+)\s*$", tt))},
                 key=_num_key)
    split = {"numbered boxes": len(box_nums), "unnumbered boxes": len(unnumbered), "feature boxes": len(feature_named),
             "visual abstracts": len(vas)}
    item1 = sum(split.values())
    ev["B9"]["split"] = split
    ev["B9"]["rule"] = "Item 1 = " + " + ".join(f"{v} {k}" for k, v in split.items() if v) if item1 else "no boxes found"
    if unnumbered:
        ev["B9"]["unnumbered"] = [{"p": b["start"], "text": texts[b["start"]][:120], "how": b["how"]} for b in unnumbered[:40]]
    if feature_named:
        ev["B9"]["features"] = [x["first"][:60] for x in feature_named[:40]]
    if vas:
        ev["B9"]["visual_abstracts"] = vas
    item1_label = ", ".join(("Boxes" if k == "numbered boxes" else k[:1].upper() + k[1:]) for k, v in split.items() if v)
    if item1 and len([v for v in split.values() if v]) > 1:
        _flag(flags, "Item 1/2", f"Item 1 = {item1} ({item1_label.lower()}) — untick what this book does not count as Item 1")
    if not item1:
        _flag(flags, "Item 1/2", "No boxes — Item 1 left blank")

    # ---- figures (art log) + permission items
    perms: list[dict] = []
    figs: list[str] = []
    art: list[dict] = []
    notes: list[dict] = []

    def _legend_note(kind: str, num: str, legend: str) -> None:
        note = legend_note(legend)  # flagged even beside a credit: 'my textbook … either redraw or cite'
        if note:
            _flag(flags, "Permissions", f"Permission note in the legend of {kind} {num} — check: «{note[:160]}»")
            notes.append({"type": kind, "num": num, "text": note, "src": "Legend note"})

    def _gate(kind: str, num: str, credit: str) -> str:
        """The credit when it reads as one; else "" (a previous-edition remark becomes a note)."""
        if not credit or credit_ok(credit):
            return credit
        if PREV_EDITION.search(credit):
            notes.append({"type": kind, "num": num, "text": f"Previous edition: {norm(credit)[:200]}", "src": "Legend"})
        return ""

    cap_fig = {c["num"] for c in caps if c["kind"] == "Figure"}
    for lg in m.legends:
        if lg.kind == "Figure" and re.fullmatch(r"\d+", lg.number or "") and any(re.match(rf"{lg.number}[.\-–—]\d", x) for x in cap_fig):
            continue  # Barnum 'Figure 18–1.': the engine stops at the en dash; the caption scan has the full number
        cap, credit, src = norm(lg.caption), _gate(lg.kind, lg.number, norm(lg.credit)), "Legend section"
        if not credit:
            cap, credit = trailing_credit(cap)
            src = "Legend section (last sentence)"
        if not credit:
            cap, credit = open_bracket_credit(cap)
            src = "Legend section (bracket not closed)"
        if lg.kind == "Figure":
            figs.append(lg.number)
            art.append({"label": lg.number + figure_parts(lg.caption), "type": "", "note": "", "legend": norm(lg.caption)[:300]})
        _legend_note(lg.kind, lg.number, cap)
        if credit:
            cls, likely = classify_credit(credit)
            perms.append({"type": lg.kind, "num": lg.number, "cap": cap, "credit": credit,
                          "cls": cls, "likely": likely, "src": src, "include": True})
    extra: dict[str, dict] = {}
    for c in caps:
        if c["kind"] != "Figure" or c["num"] in figs:
            continue
        cap_text, credit = split_caption_and_credit(norm(c["rest"]))
        credit = _gate("Figure", c["num"], credit)
        if not credit:  # '… arrow). Image courtesy of X.' / 'Reprinted with permission by Y.'
            cap_text, credit = trailing_credit(cap_text)
        if not credit:  # '… (From Materials developed by …' — the bracket is never closed
            cap_text, credit = open_bracket_credit(cap_text)
        if not credit:  # credit printed as its own paragraph under the legend (FIG-CRED, '(From …)')
            j = c["i"] + 1
            while j < len(texts) and not texts[j]:
                j += 1
            if j < len(texts) and not CAPTION.match(texts[j]) and CREDIT_START.match(plain(texts[j])):
                credit = plain(texts[j])
        cur = extra.get(c["num"])
        if cur is None:
            extra[c["num"]] = {"cap": cap_text, "credit": credit, "p": c["i"]}
        elif credit and not cur["credit"]:
            cur["credit"] = credit
    for num, x in extra.items():
        figs.append(num)
        art.append({"label": num + figure_parts(x["cap"]), "type": "", "note": "", "legend": norm(x["cap"])[:300]})
        _legend_note("Figure", num, x["cap"])
        if x["credit"]:
            cls, likely = classify_credit(x["credit"])
            perms.append({"type": "Figure", "num": num, "cap": x["cap"], "credit": x["credit"],
                          "cls": cls, "likely": likely, "src": "Figure legend", "include": True})
    # art-program illustration sheets (Barnum 'ch_5_art_ms_1.rtf'): one form per figure, no 'Figure N.x' caption
    sheets = _illustration_sheets(texts, n, paras)
    if sheets and sheets[-1]["num"] is None:
        _flag(flags, "Art", "Illustration sheets with no figure number (no <Fig> tag or 'Renumber as' note), not logged: image "
              + ", ".join(sheets.pop()["unplaced"][:15]) + " — add them if they are used in this edition")
    for x in sheets:
        if x["num"] in figs:
            continue
        figs.append(x["num"])
        extra[x["num"]] = x
        art.append({"label": x["num"] + x["parts"], "type": "", "note": x["note"], "legend": x["cap"][:300]})
        if x["credit"] and credit_ok(x["credit"]):
            cls, likely = classify_credit(x["credit"])
            online = bool(re.search(r"(?i)lippincott\s+connect|\bon\s+LC\b|online\s+only", x["note"]))
            perms.append({"type": "Figure", "num": x["num"], "cap": x["cap"], "credit": x["credit"],
                          "cls": cls, "likely": likely, "include": not online,
                          "src": "Illustration sheet" + (" (online only: " + x["note"][:80] + " — switched off)" if online else "")})
    if sheets:
        _flag(flags, "Art", f"{len(sheets)} figure(s) read from illustration sheets (number from the <Fig> tag, the "
              "'Renumber as' note or the image file name) — check the numbering")
    if extra and len(extra) != len(figs):
        order_ = sorted(range(len(figs)), key=lambda k: _num_key(figs[k]))
        figs[:] = [figs[k] for k in order_]
        art[:] = [art[k] for k in order_]
    if n is not None:
        other = sorted({f.split(".")[0].split("-")[0] for f in figs} - {str(n)})
        heads = {re.split(r"[.\-–]", f)[0] for f in figs}
        if len(figs) >= 3 and len(heads) == 1 and other and all(re.match(r"\d+[.\-–]\d", f) for f in figs):
            # Schocken Ch 19: every figure numbered 16.x (copied from another chapter) — the manual log renumbers them
            old = other[0]
            ren = lambda s: re.sub(rf"^{old}(?=[.\-–])", str(n), s)
            figs[:] = [ren(f) for f in figs]
            for a in art:
                a["label"] = ren(a["label"])
            for p in perms:
                if p["type"] == "Figure":
                    p["num"] = ren(p["num"])
            _flag(flags, "Art", f"All figures are numbered {old}.x in chapter {n} — logged as {n}.x; fix the numbering in the file")
            other = []
        if other:
            _flag(flags, "Art", f"Figure numbers start with {', '.join(other)} but this is chapter {n} — check the numbering")
    have = {(p["type"], p["num"]) for p in perms}

    # photos: <Name Photo> tags, numbered N.1, N.2 … in order; credit = the '(From …)' line after it
    k = 0
    for j, tt in enumerate(texts):
        mm = PHOTO_TAG.match(tt)
        if not mm:
            continue
        k += 1
        num = f"{n}.{k}" if n is not None else str(k)
        label = re.sub(r"(?i)\s*photo\s*", " ", mm.group(1)).strip()
        credit = next((texts[x] for x in range(j + 1, min(j + 3, len(texts)))
                       if texts[x].startswith("(") and re.search(r"(?i)from|courtesy|source|©|http", texts[x])), "")
        if credit:
            cls, likely = classify_credit(credit)
            perms.append({"type": "Photo", "num": num, "cap": f"{label} photo", "credit": credit, "cls": cls,
                          "likely": likely, "src": "Photo tag", "include": True})
            have.add(("Photo", num))
        else:
            _flag(flags, "Permissions", f"Photo {num} ({label}) has no credit line")

    # table / box credit: first credit line after the caption (and after its Word table)
    leg_cap = {(lg.kind, lg.number): lg.caption for lg in m.legends}
    cap_items: dict[int, tuple[str, str]] = {}
    for j, tt in enumerate(texts):
        mm = CAP.match(tt)
        if mm and CAP_STRICT.match(tt):
            cap_items[j] = (mm.group(1).capitalize(), mm.group(2))
    for c in caps:
        if c["kind"] in ("Table", "Box") and c["i"] not in cap_items:
            cap_items[c["i"]] = (c["kind"], c["num"])
    for j in sorted(cap_items):
        tt = texts[j]
        kind, num = cap_items[j]
        if (kind, num) in have:
            continue
        outside = 0
        for x in range(j + 1, len(texts)):
            nt = texts[x]
            if getattr(paras[x], "table_nesting", 0) == 0:
                outside += 1
                if outside > 8 or ITEM_STOP.match(nt) or (TAG.match(nt) and TAG.match(nt).group(1).upper() == "H1"):
                    break
            lead = CREDIT_START.match(plain(nt)) and credit_ok(plain(nt))
            if not lead and _bare_cite(plain(nt)):
                # Barnum Table 11.1 / 11.5: 'Soriano RP, … eds. Bates' Guide …' with no 'From' — accepted only as the
                # table's last cell or a table footnote / source-note line, where a source line sits
                sty = (getattr(paras[x], "style_name", None) or "") + " " + ((TAG.match(nt).group(1)) if TAG.match(nt) else "")
                nxt = next((k for k in range(x + 1, len(texts)) if texts[k]), None)
                last_cell = getattr(paras[x], "table_nesting", 0) and (nxt is None or not getattr(paras[nxt], "table_nesting", 0))
                lead = bool(last_cell or re.search(r"(?i)TFN|TSN|SN\b|source|foot", sty))
            if lead:
                nt = plain(nt)
                cls, likely = classify_credit(nt)
                cm = CAPTION.match(tt)
                cap = leg_cap.get((kind, num)) or (cm.group(3) if cm else re.sub(r"^\s*(?:<[^>]+>)?\s*(?:Table|Box)\s+\S+\s*[.:]?\s*", "", tt))
                perms.append({"type": kind, "num": num, "cap": norm(cap), "credit": nt, "cls": cls, "likely": likely,
                              "src": "Below table / box", "include": True})
                have.add((kind, num))
                break

    # WK source-note styles (TSN table source note, NBX-SN / BX-SN box source note, TFN table footnote):
    # the credit of the nearest Table / Box caption above it, however long the table in between
    last, last_j = None, None
    for j, tt in enumerate(tagged):
        if j in cap_items:
            last, last_j = cap_items[j], j
            continue
        mm = TAG.match(tt)
        if not mm or last is None or last in have:
            continue
        style = mm.group(1).upper()
        note = plain(tt)
        source_note = re.fullmatch(r"(?:[A-Z0-9]+-)*(?:T|BX\d?|NBX\d?)?-?SN\d?|TSN\d?", style)
        footnote = style in ("TFN", "TFN1") and re.search(
            r"(?i)\b(?:reprinted|reproduced|adapted|modified|source|data from|obtained from|courtesy|from)\b|©", note)
        if note and (source_note or (footnote and credit_ok(note))):
            kind, num = last
            cls, likely = classify_credit(note)
            cm = CAPTION.match(texts[last_j])
            perms.append({"type": kind, "num": num, "cap": norm(leg_cap.get((kind, num)) or (cm.group(3) if cm else "")),
                          "credit": note, "cls": cls, "likely": likely, "src": f"{style} source note", "include": True})
            have.add(last)

    # Restrepo (pocket book): tables have no 'Table N.x' caption; the source is in brackets in the title cell,
    # 'Graus et al. criteria (The lancet neurology. 15(4):391-404)' → 'Unnum table 2.6.3' (3rd table of section 2.6)
    if not capnums and word_table_list:
        k = 0
        for x in word_table_list:
            if x["feature"]:
                continue
            k += 1
            cell = norm(x.get("cell1") or x.get("first") or "")
            mm = re.search(r"\(((?:[^()]|\([^()]*\))+)\)", cell)
            credit = norm(mm.group(1)) if mm else ""
            if credit and (credit_ok(credit) or re.search(r"\d+\s*\(\d+\)\s*:\s*\d+", credit)) and not re.match(r"(?i)^(?:continued|cont\.?)$", credit):
                cls, likely = classify_credit(credit)
                perms.append({"type": "Table", "num": f"Unnum table {k}", "unnum": k, "cap": norm(cell.replace(mm.group(0), ""))[:200],
                              "credit": credit, "cls": cls, "likely": likely, "src": "Unnumbered table (title cell)", "include": True})

    # credits written inline in the running text (CMS legacy permissions extractor)
    try:
        from .perm_extractor import extract_from_file

        for x in extract_from_file(str(path)):
            key = (x.get("item_type") or "Figure", str(x.get("item_no")))
            if x.get("credit") and key not in have and not key[1].lower().startswith("unnum") and _gate(key[0], key[1], norm(x["credit"])):
                cap_x, cred_x = _one_para(x.get("caption")), _one_para(x["credit"])
                cls, likely = classify_credit(cred_x)
                perms.append({"type": key[0], "num": key[1], "cap": cap_x, "credit": cred_x,
                              "cls": cls, "likely": likely, "src": "Inline text", "include": True})
                have.add(key)
    except Exception as exc:  # the legacy extractor is a bonus source; never fail the chapter on it
        logger.warning("EC Tool inline credit scan failed on %s: %s", path.name, exc)
        _flag(flags, "Permissions", "Inline credit scan could not run — legend credits only")

    # cross-check (CMS legacy word analyzer): items cited in the text but with no caption, and the reverse
    try:
        from .citations import analyze, is_caption

        found = analyze([(plain(t), is_caption(plain(t), style_tag(p) or "")) for p, t in zip(paras, texts) if t])
        for kind in ("Figure", "Table", "Box"):
            # compare base numbers: 'Figure 5.4A' cites captioned 'Figure 5.4'; a bare 'Figure 5' is not an item number
            base_nums = lambda ids: {re.sub(r"[A-Za-z]+$", "", x) for x in ids if "." in x}
            cap_ids, cit_ids = base_nums(found[kind]["caption"]), base_nums(found[kind]["citation"])
            uncaptioned = sorted(cit_ids - cap_ids, key=_num_key)
            uncited = sorted(cap_ids - cit_ids, key=_num_key)
            if uncaptioned:
                _flag(flags, "Citations", f"{kind}(s) cited in the text but with no caption/legend: " + ", ".join(uncaptioned[:12]))
            if uncited and cit_ids:
                _flag(flags, "Citations", f"{kind}(s) with a caption but never cited in the text: " + ", ".join(uncited[:12]))
    except Exception as exc:  # a cross-check only; never fail the chapter on it
        logger.warning("EC Tool citation cross-check failed on %s: %s", path.name, exc)

    # ---- pickup tags and Word comments (art / permission sources the author wrote outside the legend)
    cap_at = sorted({(c["i"], c["kind"], re.sub(r"[\-–]", ".", c["num"])) for c in caps}
                    | {(j, k, re.sub(r"[\-–]", ".", v)) for j, (k, v) in cap_items.items()})
    cap_line = {(k, v): texts[j] for j, k, v in cap_at}

    def _art_for(num: str) -> dict | None:
        return next((a for a in art if re.sub(r"[\-–]", ".", a["label"].split()[0]) == num), None)

    def _perm_for(kind: str, num: str) -> dict | None:
        return next((p for p in perms if p["type"] == kind and re.sub(r"[\-–]", ".", p["num"]) == num), None)

    def _pickup(kind: str, num: str, source: str, src: str) -> None:
        source = norm(source).strip(" .,;:-") or "pickup"
        a = _art_for(num) if kind == "Figure" else None
        if a is not None:
            a["pickup"] = source
        p = _perm_for(kind, num)
        if p is not None:
            p["pickup"] = source
        notes.append({"type": kind, "num": num, "text": f"Pickup: {source}", "src": src})

    pickups = 0
    for j, tt in enumerate(texts):
        for mm in PICKUP_TAG.finditer(tt):
            kind, num = item_key(mm.group(1), mm.group(2))
            _pickup(kind, num, mm.group(3), "Pickup tag")
            pickups += 1
    if pickups:
        _flag(flags, "Art", f"{pickups} pickup tag(s) (<p/u …>) — those items are marked Pickup with the source from the tag, confirm")

    first_at: dict[str, int] = {}
    for j, tt in enumerate(texts):
        if tt:
            first_at.setdefault(tt, j)

    def _locate(anchor: str) -> int | None:
        a = norm(anchor)
        if not a:
            return None
        if a in first_at:
            return first_at[a]
        head = a[:40]
        return next((j for j, tt in enumerate(texts) if head and head in tt), None)

    stock_rows = 0
    for cm_ in word_comments:
        text = cm_["text"]
        mm = ITEM_REF.search(text) or ITEM_REF.search(cm_["anchor"] or "")
        if mm:
            kind, num = item_key(mm.group(1), mm.group(2))
        else:
            j = _locate(cm_["anchor"])
            near = min(((abs(ci - j), k, v) for ci, k, v in cap_at), default=None) if j is not None else None
            if not near or near[0] > 8:
                continue  # an editorial query, not about a numbered item
            _, kind, num = near
        art_like = bool(STOCK_ID.search(text) or PICKUP_WORD.search(text)
                        or re.search(r"(?i)\b(?:new\s+(?:figure|art|image|photo)|redraw\w*|replace\w*|re-?use|permission|source|stock)\b", text))
        if not art_like:
            continue
        if PICKUP_WORD.search(text):
            src_txt = ITEM_REF.sub("", PICKUP_WORD.sub("", text, count=1), count=1)
            _pickup(kind, num, src_txt, "Word comment")
        else:
            notes.append({"type": kind, "num": num, "text": text, "src": "Word comment"})
            if kind == "Figure" and (a := _art_for(num)) is not None:
                a["note"] = (a["note"] + "; " if a["note"] else "") + text[:250]
        sm = STOCK_ID.search(text)
        if sm:
            low = sm.group(1).lower()
            agency = next((v for k, v in (("getty", "Getty Images"), ("istock", "iStock"), ("adobe", "Adobe Stock"),
                                          ("shutter", "Shutterstock"), ("alamy", "Alamy"), ("dream", "Dreamstime")) if low.startswith(k)),
                          sm.group(1).title())
            credit = f"{agency} ID {sm.group(2)}"
            if not any(p["credit"] == credit for p in perms):
                cm2 = CAPTION.match(cap_line.get((kind, num), ""))
                perms.append({"type": kind if kind in ITEM_TYPES else "Other feature", "num": num, "cap": norm(cm2.group(3) if cm2 else ""),
                              "credit": credit, "cls": "Stock / URL", "likely": "Yes", "src": "Word comment (suggested)", "include": False})
                stock_rows += 1
    if stock_rows:
        _flag(flags, "Permissions", f"{stock_rows} stock image id(s) found in Word comments — added as suggested rows, switched off; "
              "turn them on if they belong in the log")
    # '(Adapted from 2)' / 'from ref. 5' / 'as per ref [35]': the credit is reference N — write that entry (12-book test)
    ref_text: dict[int, str] = {}
    for k, j in enumerate(j for s in sr["sections"] for j in s["entries"]):
        mm = re.match(r"^\[?(\d{1,4})[.)\]]\s*", plain(texts[j]))
        ref_text.setdefault(int(mm.group(1)) if mm else k + 1, re.sub(r"^\[?\d{1,4}[.)\]]\s*", "", plain(texts[j])))
    for p in perms:
        mm = REF_POINTER.match(norm(p["credit"]))
        if mm and (mm.group(1) or re.search(r"(?i)\bfrom\b|\bref", p["credit"])) and ref_text.get(int(mm.group(3))):
            lead = (mm.group(1) or "From").strip().capitalize()
            lead = lead if lead.lower() in ("from", "as per") else f"{lead} from"
            p["credit_as_written"] = p["credit"]
            p["credit"] = f"{'From' if lead.lower() == 'as per' else lead} {ref_text[int(mm.group(3))]}"
            p["cls"], p["likely"] = classify_credit(p["credit"])
            p["src"] += f" → reference {mm.group(3)}"
    order = {"Figure": 0, "Photo": 1, "Table": 2, "Box": 3}
    perms.sort(key=lambda p: (order.get(p["type"], 9), _num_key(re.sub(r"^[^0-9]*", "", p["num"]) or "0")))
    nocred = [f for f in figs if ("Figure", f) not in have]
    if nocred:
        _flag(flags, "Permissions", f"{len(nocred)} figure(s) have no credit line and are not logged: " + ", ".join(nocred[:10]))
    if art:
        _flag(flags, "Art", f"Art type for {len(art)} figure(s) to confirm")

    sid = None
    for tg in ("SUB-CT", "CST", "CN"):
        i, t = tagline(tg, need_text=True)
        if t is not None and (mm := re.match(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,2})(?=[\s.]|$)", TAG.match(t).group(2))):
            sid = mm.group(1)
            break
    for p in perms:  # 'Unnum table 3' → 'Unnum table 2.6.3' (grouping sets the sheet's own id again)
        if p.get("unnum") and (sid or n is not None):
            p["num"] = f"Unnum table {sid or n}.{p['unnum']}"

    return {
        **base,
        "n": n,
        "sid": sid,
        "sheet": f"Ch {n}" if n is not None else None,
        "title": title or "",
        "author": author,
        "msp": msp["value"],
        "words": msp["words"],
        "msp_raw": msp["raw"],
        "refs": refs,
        "tables": tables,
        "boxes": item1,
        "item1_split": split,
        "item1_label": item1_label,
        "figs": figs,
        "art": art,
        "perms": perms,
        "notes": notes,
    }
