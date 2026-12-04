"""Accept or reject Word tracked changes in a .docx, selected by revision id, author or stage.

Handles w:ins / w:del, moves (w:moveFrom / w:moveTo and their range markers) and
formatting changes (w:rPrChange) in the body, footnotes and endnotes.

    accept ins / moveTo   -> keep the text (unwrap)        reject -> remove it
    accept del / moveFrom -> remove the text               reject -> keep it (delText -> t)
    accept rPrChange      -> keep the new formatting       reject -> restore the old rPr
"""
from __future__ import annotations

from copy import deepcopy
from typing import Iterable

from docx.oxml.ns import qn
from lxml import etree

_KEEP_ON_ACCEPT = {"ins", "moveTo"}
_DROP_ON_ACCEPT = {"del", "moveFrom"}
_RANGE_MARKERS = {"moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd"}


def _local(el) -> str:
    return etree.QName(el.tag).localname


def _unwrap(el) -> None:
    parent = el.getparent()
    if parent is None:
        return
    idx = parent.index(el)
    for child in list(el):
        parent.insert(idx, child)
        idx += 1
    parent.remove(el)


def _undelete(el) -> None:
    for t in el.iter(qn("w:delText")):
        t.tag = qn("w:t")
    for t in el.iter(qn("w:delInstrText")):
        t.tag = qn("w:instrText")


def _selected(el, ids: set[str], authors: set[str], everything: bool) -> bool:
    if everything:
        return True
    wid = el.get(qn("w:id"))
    if wid is not None and (f"w{wid}" in ids or wid in ids):
        return True
    return (el.get(qn("w:author")) or "").lower() in authors


def resolve_in_root(root, action: str, *, change_ids: Iterable[str] = (), authors: Iterable[str] = (),
                    everything: bool = False) -> int:
    ids = {str(i) for i in change_ids or ()}
    auth = {a.lower() for a in authors or ()}
    n = 0
    tc_tags = [qn(f"w:{t}") for t in ("ins", "del", "moveFrom", "moveTo")]
    for el in list(root.iter(*tc_tags)):
        if el.getparent() is None or not _selected(el, ids, auth, everything):
            continue
        kind = _local(el)
        # w:ins / w:del inside w:rPr (paragraph-mark revision) or w:trPr: just drop the marker
        if el.getparent().tag in (qn("w:rPr"), qn("w:trPr")):
            el.getparent().remove(el)
            n += 1
            continue
        keep = (kind in _KEEP_ON_ACCEPT) if action == "accept" else (kind in _DROP_ON_ACCEPT)
        if keep:
            _undelete(el)
            _unwrap(el)
        else:
            el.getparent().remove(el)
        n += 1
    for el in list(root.iter(*[qn(f"w:{t}") for t in _RANGE_MARKERS])):
        if el.getparent() is not None and (everything or _selected(el, ids, auth, False) or
                                           el.get(qn("w:author")) is None):
            el.getparent().remove(el)
    for chg in list(root.iter(qn("w:rPrChange"), qn("w:pPrChange"))):
        if chg.getparent() is None or not _selected(chg, ids, auth, everything):
            continue
        owner = chg.getparent()  # w:rPr / w:pPr
        if action == "reject":
            old = chg.find(qn("w:rPr")) if _local(chg) == "rPrChange" else chg.find(qn("w:pPr"))
            keep = [c for c in owner if c is not chg and _local(c) in ("rPrChange", "pPrChange", "sectPr")]
            for c in list(owner):
                owner.remove(c)
            if old is not None:
                for c in old:
                    owner.append(deepcopy(c))
            for c in keep:
                if c is not chg:
                    owner.append(c)
        else:
            owner.remove(chg)
        n += 1
    return n


def resolve_tracked_changes_in_doc(doc, action: str, *, change_ids: Iterable[str] = (),
                                   authors: Iterable[str] = (), everything: bool = False) -> int:
    """Resolve in the body, footnotes and endnotes. A footnote/endnote whose reference goes
    (deleted reference accepted, inserted reference rejected) is removed with it, as Word does."""
    from app.processing import word_notes  # notes parts load as live XML (saved by doc.save)
    roots = [doc.element.body]
    for rel in doc.part.rels.values():
        if rel.reltype.endswith(("/footnotes", "/endnotes")):
            try:
                roots.append(rel.target_part.element)
            except Exception:
                pass
    before = word_notes.reference_ids_in_body(doc)
    n = sum(resolve_in_root(r, action, change_ids=change_ids, authors=authors, everything=everything)
            for r in roots)
    after = word_notes.reference_ids_in_body(doc)
    for kind in word_notes.KINDS:
        for nid in before[kind] - after[kind]:
            word_notes.remove_note(doc, kind, nid)
    return n
