"""Word footnotes and endnotes: parts, numbering settings and display labels.

python-docx 1.2 loads ``word/footnotes.xml`` / ``word/endnotes.xml`` as opaque binary
parts, so edits to them were never saved. Importing this module registers both content
types as story parts (like headers and footers): the XML tree stays live, ``doc.save``
writes it, and paragraphs inside a note resolve styles, hyperlinks and images against
the notes part's own relationships.

Notes travel through the review pages as::

    <sup class="note-ref" data-note="footnote" data-note-id="3" data-label="1">1</sup>
    <section class="notes" data-note="footnote" data-num-fmt="decimal" ...>
      <div class="note" data-note="footnote" data-note-id="3" data-label="1">
        <p data-note-para="0">…</p>
      </div>
    </section>
"""
from __future__ import annotations

import logging
import re
from copy import deepcopy
from typing import Dict, Iterable, Optional, Tuple

from docx.opc.part import PartFactory
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.parts.story import StoryPart

logger = logging.getLogger("app.word_notes")

FOOTNOTES_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
ENDNOTES_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"
FOOTNOTES_RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
ENDNOTES_RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes"

KINDS = ("footnote", "endnote")


class NotesPart(StoryPart):
    """footnotes.xml / endnotes.xml as a live XML story part."""


def register_note_parts() -> None:
    for ct in (FOOTNOTES_CT, ENDNOTES_CT):
        PartFactory.part_type_for.setdefault(ct, NotesPart)


register_note_parts()


# ─── Kind helpers ────────────────────────────────────────────────────────────

def _info(kind: str) -> dict:
    if kind == "endnote":
        return {
            "rt": ENDNOTES_RT, "note": qn("w:endnote"), "ref": qn("w:endnoteReference"),
            "mark": qn("w:endnoteRef"), "pr": qn("w:endnotePr"),
            "ref_style": "EndnoteReference", "text_style": "EndnoteText",
        }
    return {
        "rt": FOOTNOTES_RT, "note": qn("w:footnote"), "ref": qn("w:footnoteReference"),
        "mark": qn("w:footnoteRef"), "pr": qn("w:footnotePr"),
        "ref_style": "FootnoteReference", "text_style": "FootnoteText",
    }


def kind_of_ref(el) -> Optional[str]:
    if el.tag == qn("w:footnoteReference"):
        return "footnote"
    if el.tag == qn("w:endnoteReference"):
        return "endnote"
    return None


def notes_part(doc, kind: str):
    """The footnotes / endnotes part of ``doc`` (a live XML part), or None."""
    rt = _info(kind)["rt"]
    for rel in doc.part.rels.values():
        if rel.reltype == rt and not rel.is_external:
            part = rel.target_part
            return part if hasattr(part, "_element") else None
    return None


def is_normal_note(note_el) -> bool:
    t = note_el.get(qn("w:type"))
    if t and t != "normal":
        return False  # separator, continuationSeparator, continuationNotice
    return note_el.get(qn("w:id")) not in (None, "-1")


def iter_notes(doc, kind: str):
    part = notes_part(doc, kind)
    if part is None:
        return
    for note in part._element.findall(_info(kind)["note"]):
        if is_normal_note(note):
            yield note


def find_note(doc, kind: str, note_id) -> Optional[object]:
    part = notes_part(doc, kind)
    if part is None:
        return None
    for note in part._element.findall(_info(kind)["note"]):
        if note.get(qn("w:id")) == str(note_id):
            return note
    return None


def note_paragraph(p_elem, part):
    """python-docx Paragraph whose .part is the notes part (styles, links, images)."""
    from docx.text.paragraph import Paragraph
    return Paragraph(p_elem, part)


# Paragraph index of a note paragraph for the review pages (Language Review findings,
# the editor's data-para-idx). Far above any body index, so the two never collide:
# footnote 3, paragraph 2 → 10_003_002; endnote 1, paragraph 0 → 20_001_000.
NOTE_PARA_BASE = {"footnote": 10_000_000, "endnote": 20_000_000}
_NOTE_ID_SPAN = 1000


def note_para_index(kind: str, note_id, k: int) -> int:
    return NOTE_PARA_BASE[kind] + int(note_id) * _NOTE_ID_SPAN + int(k)


def parse_note_para_index(idx) -> Optional[Tuple[str, str, int]]:
    """(kind, note id, paragraph number) for a note paragraph index, else None."""
    try:
        idx = int(idx)
    except (TypeError, ValueError):
        return None
    for kind, base in NOTE_PARA_BASE.items():
        if base <= idx < base + 10_000_000:
            note_id, k = divmod(idx - base, _NOTE_ID_SPAN)
            return kind, str(note_id), k
    return None


def iter_note_paragraphs(doc):
    """(index, Paragraph, kind, note id) for every paragraph of every normal note."""
    for kind in KINDS:
        part = notes_part(doc, kind)
        if part is None:
            continue
        for note in iter_notes(doc, kind):
            nid = note.get(qn("w:id"))
            try:
                int(nid)
            except (TypeError, ValueError):
                continue
            for k, p in enumerate(note.findall(qn("w:p"))):
                yield note_para_index(kind, nid, k), note_paragraph(p, part), kind, nid


def paragraph_at(doc, idx):
    """Body paragraph ``doc.paragraphs[idx]`` or the note paragraph the index names."""
    parsed = parse_note_para_index(idx)
    if parsed is None:
        paras = doc.paragraphs
        return paras[idx] if 0 <= idx < len(paras) else None
    kind, nid, k = parsed
    note = find_note(doc, kind, nid)
    if note is None:
        return None
    ps = note.findall(qn("w:p"))
    return note_paragraph(ps[k], notes_part(doc, kind)) if 0 <= k < len(ps) else None


def note_paragraph_style(para, default: str) -> str:
    """Style name of a note paragraph. A pStyle missing from styles.xml (python-docx would
    report "Normal") keeps its own id, so FootnoteText stays FootnoteText."""
    ppr = para._p.find(qn("w:pPr"))
    ps = ppr.find(qn("w:pStyle")) if ppr is not None else None
    sid = ps.get(qn("w:val")) if ps is not None else None
    if not sid:
        return default
    try:
        st = para.part.get_style(sid, 1)  # WD_STYLE_TYPE.PARAGRAPH
        if st is not None and st.style_id == sid:
            return st.name
    except Exception:
        pass
    return sid


# ─── Settings ────────────────────────────────────────────────────────────────

DEFAULTS = {
    "footnote": {"pos": "pageBottom", "num_fmt": "decimal", "num_start": 1, "num_restart": "continuous"},
    "endnote": {"pos": "docEnd", "num_fmt": "lowerRoman", "num_start": 1, "num_restart": "continuous"},
}
_FIELDS = (("pos", "w:pos"), ("num_fmt", "w:numFmt"), ("num_start", "w:numStart"), ("num_restart", "w:numRestart"))
NUM_FORMATS = ("decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman", "chicago")


def _read_pr(pr, into: dict) -> None:
    if pr is None:
        return
    for key, tag in _FIELDS:
        el = pr.find(qn(tag))
        if el is None:
            continue
        val = el.get(qn("w:val"))
        if val is None:
            continue
        if key == "num_start":
            try:
                into[key] = int(val)
            except ValueError:
                pass
        else:
            into[key] = val


def _settings_element(doc):
    try:
        return doc.settings.element
    except Exception:
        return None


def _body_sectprs(doc) -> list:
    return list(doc.element.body.iter(qn("w:sectPr")))


def read_note_settings(doc) -> Dict[str, dict]:
    """Numbering and position for footnotes and endnotes (Word's defaults when unset).

    Document-wide values come from settings.xml; the first section's own values win,
    as they do in Word's Footnote & Endnote dialog.
    """
    out = {k: dict(v) for k, v in DEFAULTS.items()}
    settings = _settings_element(doc)
    sects = _body_sectprs(doc)
    for kind in KINDS:
        pr_tag = _info(kind)["pr"]
        if settings is not None:
            _read_pr(settings.find(pr_tag), out[kind])
        if sects:
            _read_pr(sects[0].find(pr_tag), out[kind])
    return out


_SECTPR_BEFORE_PR = ("headerReference", "footerReference")
_SETTINGS_AFTER_PR = (
    "compat", "docVars", "rsids", "mathPr", "attachedSchema", "themeFontLang", "clrSchemeMapping",
    "doNotIncludeSubdocsInStats", "doNotAutoCompressPictures", "forceUpgrade", "captions",
    "readModeInkLockDown", "smartTagType", "schemaLibrary", "shapeDefaults", "doNotEmbedSmartTags",
    "decimalSymbol", "listSeparator",
)


def _local(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _get_or_add_pr(container, kind: str, in_settings: bool):
    pr_tag = _info(kind)["pr"]
    pr = container.find(pr_tag)
    if pr is not None:
        return pr
    pr = OxmlElement("w:footnotePr" if kind == "footnote" else "w:endnotePr")
    children = list(container)
    if in_settings:
        # footnotePr comes before endnotePr, both before compat / rsids / …
        if kind == "endnote":
            fpr = container.find(qn("w:footnotePr"))
            if fpr is not None:
                fpr.addnext(pr)
                return pr
        nxt = next((c for c in children if _local(c) in _SETTINGS_AFTER_PR
                    or (kind == "footnote" and _local(c) == "endnotePr")), None)
    else:
        # sectPr: header/footer references, then footnotePr, endnotePr, then the rest
        if kind == "endnote":
            fpr = container.find(qn("w:footnotePr"))
            if fpr is not None:
                fpr.addnext(pr)
                return pr
        nxt = next((c for c in children if _local(c) not in _SECTPR_BEFORE_PR), None)
    if nxt is not None:
        nxt.addprevious(pr)
    else:
        container.append(pr)
    return pr


def _write_pr(pr, values: dict) -> None:
    # CT_FtnProps / CT_FtnDocProps: pos, numFmt, numStart, numRestart, then footnote* ids
    for key, tag in _FIELDS:
        for old in pr.findall(qn(tag)):
            pr.remove(old)
    anchor = None
    for key, tag in _FIELDS:
        val = values.get(key)
        if val is None or val == "":
            continue
        el = OxmlElement(tag)
        el.set(qn("w:val"), str(val))
        if anchor is None:
            pr.insert(0, el)
        else:
            anchor.addnext(el)
        anchor = el


def set_note_properties(doc, kind: str, **values) -> bool:
    """Write position / number format / start / restart for one note kind.

    Accepts pos, num_fmt, num_start, num_restart. Written in settings.xml and in every
    section, so Word shows the same numbering everywhere. Returns True if anything changed.
    """
    current = read_note_settings(doc)[kind]
    new = dict(current)
    for k, v in values.items():
        if k in DEFAULTS[kind] and v is not None and v != "":
            new[k] = int(v) if k == "num_start" else v
    if new == current:
        return False
    if new.get("num_fmt") not in NUM_FORMATS:
        new["num_fmt"] = DEFAULTS[kind]["num_fmt"]
    settings = _settings_element(doc)
    if settings is not None:
        _write_pr(_get_or_add_pr(settings, kind, in_settings=True), new)
    for sect in _body_sectprs(doc):
        _write_pr(_get_or_add_pr(sect, kind, in_settings=False), new)
    return True


# ─── Labels ──────────────────────────────────────────────────────────────────

_ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"),
          (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))
_CHICAGO = ("*", "†", "‡", "§")


def format_number(n: int, fmt: str) -> str:
    """Word's note number formats (1 2 3 · a b c · A B C · i ii iii · I II III · * † ‡ §)."""
    if n < 1:
        n = 1
    if fmt in ("lowerLetter", "upperLetter"):
        # Word repeats the letter: a … z, aa … zz, aaa …
        letter = chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1)
        return letter.upper() if fmt == "upperLetter" else letter
    if fmt in ("lowerRoman", "upperRoman"):
        out, rest = "", n
        for val, sym in _ROMAN:
            while rest >= val:
                out += sym
                rest -= val
        return out.upper() if fmt == "upperRoman" else out
    if fmt == "chicago":
        return _CHICAGO[(n - 1) % 4] * ((n - 1) // 4 + 1)
    return str(n)


# ─── Style sheet: "Footnote / endnote numbering" ─────────────────────────────
# style_profile["note_numbering"] = {"footnote": {"num_fmt", "num_restart"}, "endnote": {…}}

_RESTART_TEXT = {"continuous": "continuous", "eachSect": "restart each chapter", "eachPage": "restart each page"}


def describe_note_numbering(nn: Optional[dict]) -> str:
    """"Footnotes: 1, 2, 3 (continuous); Endnotes: i, ii, iii (continuous)" (only kinds that are set)."""
    parts = []
    for kind in KINDS:
        cfg = (nn or {}).get(kind) or {}
        if not cfg.get("num_fmt") and not cfg.get("num_restart"):
            continue
        fmt = cfg.get("num_fmt") or DEFAULTS[kind]["num_fmt"]
        sample = ", ".join(format_number(i, fmt) for i in (1, 2, 3))
        restart = _RESTART_TEXT.get(cfg.get("num_restart") or "continuous", "continuous")
        parts.append(f"{kind.capitalize()}s: {sample} ({restart})")
    return "; ".join(parts)


def _fmt_from_text(t: str) -> Optional[str]:
    tl = t.lower()
    if re.search(r"[*†‡§]", t) or "symbol" in tl:
        return "chicago"
    if re.search(r"\bI\s*,\s*II\b", t) or re.search(r"(upper[- ]?case|capital)\s+roman", tl):
        return "upperRoman"
    if re.search(r"\bi\s*,\s*ii\b", t) or "roman" in tl:
        return "lowerRoman"
    if re.search(r"\bA\s*,\s*B\b", t) or re.search(r"(upper[- ]?case|capital)\s+letter", tl):
        return "upperLetter"
    if re.search(r"\ba\s*,\s*b\b", t) or re.search(r"letter|alphabet", tl):
        return "lowerLetter"
    if re.search(r"\b1\s*,\s*2\b", t) or re.search(r"arabic|numer|number|digit", tl):
        return "decimal"
    return None


def _restart_from_text(t: str) -> Optional[str]:
    tl = t.lower()
    if re.search(r"(each|every|per|by)\s+page", tl):
        return "eachPage"
    if re.search(r"(each|every|per|by)\s+(chapter|section)|restart", tl):
        return "eachSect"
    if re.search(r"continu|throughout|consecutive", tl):
        return "continuous"
    return None


def parse_note_numbering(text: str, default_kind: Optional[str] = None) -> Optional[dict]:
    """Note numbering stated in a style sheet cell, or None when nothing is recognised.

    Reads the exported form ("Footnotes: a, b, c (restart each page); Endnotes: …") and
    customer wording ("Footnotes numbered with symbols, restarting each page").
    """
    text = (text or "").strip()
    if not text or text in ("—", "-"):
        return None
    out: dict = {}
    chunks = re.split(r"(?i)(?=\b(?:foot|end)\s*notes?\b)", text)
    for chunk in chunks:
        m = re.match(r"(?i)\s*(foot|end)\s*notes?\b", chunk)
        kind = (m.group(1).lower() + "note") if m else default_kind
        if kind not in KINDS:
            continue
        body = chunk[m.end():] if m else chunk
        fmt, restart = _fmt_from_text(body), _restart_from_text(body)
        if fmt or restart:
            cfg = out.setdefault(kind, {})
            if fmt:
                cfg["num_fmt"] = fmt
            if restart:
                cfg["num_restart"] = restart
    return out or None


def has_explicit_note_settings(doc) -> bool:
    """True when the file states its own note numbering (settings.xml or a section)."""
    holders = [h for h in [_settings_element(doc), *_body_sectprs(doc)] if h is not None]
    for h in holders:
        for kind in KINDS:
            pr = h.find(_info(kind)["pr"])
            if pr is not None and (pr.find(qn("w:numFmt")) is not None or pr.find(qn("w:numRestart")) is not None):
                return True
    return False


def apply_style_sheet_numbering(doc, nn: Optional[dict]) -> bool:
    """Give a file with notes the style sheet's numbering, unless the file already sets its own
    (Word's dialog or an earlier save). Returns True when the file changed."""
    if not nn or has_explicit_note_settings(doc):
        return False
    counts = {k: sum(1 for _ in iter_notes(doc, k)) for k in KINDS}
    changed = False
    for kind in KINDS:
        cfg = nn.get(kind) or {}
        if not counts[kind] or not cfg:
            continue
        values = {k: v for k, v in cfg.items() if k in ("num_fmt", "num_restart") and v}
        if values and set_note_properties(doc, kind, **values):
            changed = True
    return changed


def custom_mark_of(ref_el) -> Optional[str]:
    """The mark typed after a reference with w:customMarkFollows (e.g. "*"), else None."""
    if ref_el.get(qn("w:customMarkFollows")) not in ("1", "true", "on"):
        return None
    run = ref_el.getparent()
    text = "".join(t.text or "" for t in run.iter(qn("w:t"), qn("w:delText")))
    return text or None


def _iter_refs(doc) -> Iterable[Tuple[str, object, int]]:
    """(kind, reference element, section index) in document order."""
    section = 0
    body = doc.element.body
    for el in body.iter():
        tag = el.tag
        if tag == qn("w:sectPr") and el.getparent() is not body:
            # a paragraph-level sectPr closes a section; the body's own is the last one
            section += 1
            continue
        kind = kind_of_ref(el)
        if kind:
            yield kind, el, section


def note_labels(doc, settings: Optional[dict] = None) -> Dict[Tuple[str, str], str]:
    """{(kind, note id): label as Word shows it}, counted in reference order.

    Restart each section is applied here; restart each page depends on the layout and is
    done by the editor's page view (here it counts on like "continuous").
    """
    settings = settings or read_note_settings(doc)
    labels: Dict[Tuple[str, str], str] = {}
    counters = {k: settings[k]["num_start"] - 1 for k in KINDS}
    last_section = {k: 0 for k in KINDS}
    for kind, ref, section in _iter_refs(doc):
        nid = ref.get(qn("w:id"))
        if nid is None or (kind, nid) in labels:
            continue
        mark = custom_mark_of(ref)
        if mark:
            labels[(kind, nid)] = mark  # a custom mark does not use up a number
            continue
        if settings[kind]["num_restart"] == "eachSect" and section != last_section[kind]:
            counters[kind] = settings[kind]["num_start"] - 1
        last_section[kind] = section
        counters[kind] += 1
        labels[(kind, nid)] = format_number(counters[kind], settings[kind]["num_fmt"])
    return labels


def cached_labels(doc) -> Dict[Tuple[str, str], str]:
    labels = getattr(doc, "_s4c_note_labels", None)
    if labels is None:
        try:
            labels = note_labels(doc)
        except Exception as e:  # never block a conversion on numbering
            logger.warning(f"Note numbering failed: {e}")
            labels = {}
        try:
            doc._s4c_note_labels = labels
        except Exception:
            pass
    return labels


# ─── Writing references and notes ────────────────────────────────────────────

def make_reference_run(kind: str, note_id, rpr=None, custom_mark: Optional[str] = None):
    """``<w:r><w:rPr><w:rStyle FootnoteReference/></w:rPr><w:footnoteReference w:id/></w:r>``."""
    info = _info(kind)
    r = OxmlElement("w:r")
    if rpr is not None:
        r.append(deepcopy(rpr))
    else:
        rpr_el = OxmlElement("w:rPr")
        rs = OxmlElement("w:rStyle")
        rs.set(qn("w:val"), info["ref_style"])
        rpr_el.append(rs)
        r.append(rpr_el)
    ref = OxmlElement("w:footnoteReference" if kind == "footnote" else "w:endnoteReference")
    ref.set(qn("w:id"), str(note_id))
    if custom_mark:
        ref.set(qn("w:customMarkFollows"), "1")
    r.append(ref)
    if custom_mark:
        t = OxmlElement("w:t")
        t.text = custom_mark
        r.append(t)
    return r


def make_mark_run(kind: str):
    """The note's own number at the start of its first paragraph (w:footnoteRef)."""
    info = _info(kind)
    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rs = OxmlElement("w:rStyle")
    rs.set(qn("w:val"), info["ref_style"])
    rpr.append(rs)
    r.append(rpr)
    r.append(OxmlElement("w:footnoteRef" if kind == "footnote" else "w:endnoteRef"))
    return r


def is_mark_run(r, kind: Optional[str] = None) -> bool:
    if r.tag != qn("w:r"):
        return False
    tags = (qn("w:footnoteRef"), qn("w:endnoteRef")) if kind is None else (_info(kind)["mark"],)
    return any(r.find(t) is not None for t in tags)


def ensure_notes_part(doc, kind: str):
    """The notes part, created (with Word's separator notes) when the file has none."""
    part = notes_part(doc, kind)
    if part is not None:
        return part
    from docx.opc.packuri import PackURI
    from docx.oxml import parse_xml
    tag = "footnote" if kind == "footnote" else "endnote"
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (f'<w:{tag}s xmlns:w="{w}" '
           f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
           f'<w:{tag} w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
           f'<w:r><w:separator/></w:r></w:p></w:{tag}>'
           f'<w:{tag} w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
           f'<w:r><w:continuationSeparator/></w:r></w:p></w:{tag}>'
           f'</w:{tag}s>')
    ct = FOOTNOTES_CT if kind == "footnote" else ENDNOTES_CT
    part = NotesPart(PackURI(f"/word/{tag}s.xml"), ct, parse_xml(xml), doc.part.package)
    doc.part.relate_to(part, _info(kind)["rt"])
    return part


def next_note_id(doc, kind: str) -> int:
    part = notes_part(doc, kind)
    used = [0]
    if part is not None:
        for note in part._element.findall(_info(kind)["note"]):
            try:
                used.append(int(note.get(qn("w:id"))))
            except (TypeError, ValueError):
                pass
    return max(used) + 1


def new_note(doc, kind: str, note_id: int):
    """Append an empty normal note (one paragraph with the mark run) and return it."""
    part = ensure_notes_part(doc, kind)
    info = _info(kind)
    note = OxmlElement("w:footnote" if kind == "footnote" else "w:endnote")
    note.set(qn("w:id"), str(note_id))
    p = OxmlElement("w:p")
    ppr = OxmlElement("w:pPr")
    ps = OxmlElement("w:pStyle")
    ps.set(qn("w:val"), info["text_style"])
    ppr.append(ps)
    p.append(ppr)
    p.append(make_mark_run(kind))
    note.append(p)
    part._element.append(note)
    return note


def remove_note(doc, kind: str, note_id) -> bool:
    note = find_note(doc, kind, note_id)
    if note is None:
        return False
    note.getparent().remove(note)
    return True


def reference_ids_in_body(doc) -> Dict[str, set]:
    out = {k: set() for k in KINDS}
    for kind, ref, _ in _iter_refs(doc):
        nid = ref.get(qn("w:id"))
        if nid is not None:
            out[kind].add(nid)
    return out


def count_notes(doc) -> Dict[str, int]:
    """Normal notes per kind. Works also for a document opened before this module was
    imported (the notes part is then a binary part and is parsed from its bytes)."""
    from lxml import etree
    out = {}
    for kind in KINDS:
        info = _info(kind)
        root = None
        for rel in doc.part.rels.values():
            if rel.reltype == info["rt"] and not rel.is_external:
                part = rel.target_part
                root = getattr(part, "_element", None)
                if root is None:
                    try:
                        root = etree.fromstring(part.blob)
                    except Exception:
                        root = None
                break
        out[kind] = 0 if root is None else sum(1 for n in root.findall(info["note"]) if is_normal_note(n))
    return out
