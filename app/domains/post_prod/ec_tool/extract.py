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
CAP = re.compile(r"^\s*(?:<[^>]+>)?\s*(Table|Box)\s+(\d+(?:[.\-]\d+)+[A-Za-z]?)\b", re.I)
CAP_STRICT = re.compile(r"^\s*(?:<[^>]+>)?\s*(Table|Box)\s+\d+(?:[.\-]\d+)+[A-Za-z]?\s*(?:[.:](?!\d)|$)", re.I)
TABLE_CAP = re.compile(r"^\s*(?:<[^>]+>)?\s*Table\s+(\d+(?:[.\-]\d+)+[A-Za-z]?)\s*[.:](?!\d)", re.I)
CREDIT_START = re.compile(
    r"^\(?\s*(?:from|adapted|modified|redrawn|source|sources|data from|compiled|taken from|reprinted|reproduced|courtesy|used with permission)\b",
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
    r"data\s+from|©|copyright\b)"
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
    if re.search(r"shutterstock|istock|getty|adobe stock|asset id|dreamstime|alamy|123rf", low):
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
    if re.search(r"https?://|www\.", low):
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
        if CALLOUT_VERB.match(rest):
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


def legend_note(text: str) -> str:
    """The sentence of a legend that is an author's permission note ('… from my textbook … used with permission'), or ''."""
    for sent in re.split(r"(?<=[.!?])\s+", norm(text)):
        if LEGEND_NOTE.search(sent):
            return sent
    return ""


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


def analyze_files(paths: list[Path], ai: bool = False) -> list[dict]:
    """Analyse chapter files; one dict per file, sorted by chapter number.

    ai=True also runs the optional Gemini credit check (ai_credits.py) on every chapter.
    """
    cfg = AppConfig.load(CONFIG_PATH)
    opts = options_from_config(cfg)
    opts.calculate_page_count = False  # Word COM is not available; MSP comes from msp.count_msp
    batch = DocumentProcessor(cfg).process_files(list(paths), opts, template_path=None)
    out = [_chapter(m, cfg) for m in batch.documents]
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
    except Exception as exc:  # extras only; never fail the chapter on them
        logger.warning("EC Tool docx extras failed on %s: %s", path.name, exc)
        n_ins = n_del = 0
        word_table_list, word_comments = None, []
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
        _flag(flags, "Chapter list", "<CT> title tag missing" + (" — <TITLE> used, confirm" if title else ""))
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
    msp = count_msp(texts, paras)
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

    # ---- tables (B8)
    caps = captions(texts)
    capnums = sorted({mm.group(1) for tt in texts if (mm := TABLE_CAP.match(tt))}
                     | {c["num"] for c in caps if c["kind"] == "Table"}, key=_num_key)
    word_tables = m.total_tables or 0
    feature_tables = 0
    if word_table_list is not None:  # 1-column / 'Test Yourself' / <CSN> tables are feature boxes, not tables
        feature_tables = sum(1 for x in word_table_list if x["feature"])
        word_tables = len(word_table_list) - feature_tables
    if capnums:
        tables = len(capnums)
        rule = f"{tables} distinct table captions (Word tables in the file: {word_tables})"
    else:
        tables = word_tables
        rule = f"no table captions → Word tables in the file = {word_tables}"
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
    box_nums = [b.number for b in boxes]
    box_nums += sorted({c["num"] for c in caps if c["kind"] == "Box"} - set(box_nums), key=_num_key)
    ev["B9"] = {"rule": "Box legends / <BX> blocks / 'BOX N.x' titles", "items": box_nums}
    unnumbered = [j for j, tt in enumerate(tagged)
                  if (mm := TAG.match(tt)) and re.fullmatch(r"(?i)N?BX\d?-(?:TTL|TITLE)", mm.group(1)) and not CAPTION.match(texts[j]) and mm.group(2)]
    if unnumbered:
        _flag(flags, "Item 1/2", f"{len(unnumbered)} unnumbered box title(s) (box title style, no 'BOX N.x') — not counted, confirm")
    if not box_nums:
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

    for lg in m.legends:
        cap, credit, src = norm(lg.caption), norm(lg.credit), "Legend section"
        if not credit:
            cap, credit = trailing_credit(cap)
            src = "Legend section (last sentence)"
        if lg.kind == "Figure":
            figs.append(lg.number)
            art.append({"label": lg.number + figure_parts(lg.caption), "type": "", "note": ""})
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
        if not credit:  # '… arrow). Image courtesy of X.' / 'Reprinted with permission by Y.'
            cap_text, credit = trailing_credit(cap_text)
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
        art.append({"label": num + figure_parts(x["cap"]), "type": "", "note": ""})
        _legend_note("Figure", num, x["cap"])
        if x["credit"]:
            cls, likely = classify_credit(x["credit"])
            perms.append({"type": "Figure", "num": num, "cap": x["cap"], "credit": x["credit"],
                          "cls": cls, "likely": likely, "src": "Figure legend", "include": True})
    if extra and len(extra) != len(figs):
        order_ = sorted(range(len(figs)), key=lambda k: _num_key(figs[k]))
        figs[:] = [figs[k] for k in order_]
        art[:] = [art[k] for k in order_]
    if n is not None:
        other = sorted({f.split(".")[0].split("-")[0] for f in figs} - {str(n)})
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
            if CREDIT_START.match(plain(nt)):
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
        if note and (source_note or footnote):
            kind, num = last
            cls, likely = classify_credit(note)
            cm = CAPTION.match(texts[last_j])
            perms.append({"type": kind, "num": num, "cap": norm(leg_cap.get((kind, num)) or (cm.group(3) if cm else "")),
                          "credit": note, "cls": cls, "likely": likely, "src": f"{style} source note", "include": True})
            have.add(last)

    # credits written inline in the running text (CMS legacy permissions extractor)
    try:
        from .perm_extractor import extract_from_file

        for x in extract_from_file(str(path)):
            key = (x.get("item_type") or "Figure", str(x.get("item_no")))
            if x.get("credit") and key not in have and not key[1].lower().startswith("unnum"):
                cls, likely = classify_credit(x["credit"])
                perms.append({"type": key[0], "num": key[1], "cap": norm(x.get("caption")), "credit": norm(x["credit"]),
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
    order = {"Figure": 0, "Photo": 1, "Table": 2, "Box": 3}
    perms.sort(key=lambda p: (order.get(p["type"], 9), _num_key(re.sub(r"^[^0-9]*", "", p["num"]) or "0")))
    nocred = [f for f in figs if ("Figure", f) not in have]
    if nocred:
        _flag(flags, "Permissions", f"{len(nocred)} figure(s) have no credit line and are not logged: " + ", ".join(nocred[:10]))
    if art:
        _flag(flags, "Art", f"Art type for {len(art)} figure(s) to confirm")

    return {
        **base,
        "n": n,
        "sheet": f"Ch {n}" if n is not None else None,
        "title": title or "",
        "author": author,
        "msp": msp["value"],
        "words": msp["words"],
        "refs": refs,
        "tables": tables,
        "boxes": len(box_nums),
        "item1_label": "Boxes" if box_nums else "",
        "figs": figs,
        "art": art,
        "perms": perms,
        "notes": notes,
    }
