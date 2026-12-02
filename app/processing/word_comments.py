"""Word comments round-trip: read them from a .docx and write them back faithfully.

Read  (``read_word_comments``): word/comments.xml (id, author, initials, date, text) plus
       word/commentsExtended.xml (replies via w15:paraIdParent, resolved via w15:done).
Write (``write_comment_parts``): after the delta engine saved document.xml, rebuild
       word/comments.xml, commentsExtended.xml, commentsIds.xml and people.xml from
       the CMS comment records, together with their content types and relationships.

Rules for the write:
  * a comment whose range markers are in the document is kept;
  * a CMS record (DB row) decides author, date, text, reply parent and resolved state;
    an untouched original comment keeps its original <w:comment> element byte for byte
    (rich text, styles), only its done flag can change;
  * a comment referenced in the document but unknown to the CMS (added by another
    process) is kept exactly as it was;
  * a deleted record has its markers removed (``remove_comment_markers``) and its body
    dropped from every part.

Marker helpers run on the python-docx document before it is saved:
  * ``remove_comment_markers(doc, wids)`` drops range start/end + reference for those ids;
  * ``normalize_comment_markers(doc)`` keeps one range per id (first start, last end,
    last reference): a comment mark split over several runs in the editor emits a
    start/end pair per piece, and Word needs exactly one.
"""
from __future__ import annotations

import copy
import random
import shutil
import zipfile
from dataclasses import dataclass, field
from typing import Iterable

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
W16CID = "http://schemas.microsoft.com/office/word/2016/wordml/cid"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_NS = "http://www.w3.org/XML/1998/namespace"

PARTS = {
    # part name: (relationship type, content type, root tag, nsmap)
    "comments": (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
    ),
    "commentsExtended": (
        "http://schemas.microsoft.com/office/2011/relationships/commentsExtended",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml",
    ),
    "commentsIds": (
        "http://schemas.microsoft.com/office/2016/09/relationships/commentsIds",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml",
    ),
    "people": (
        "http://schemas.microsoft.com/office/2011/relationships/people",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml",
    ),
}


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


@dataclass
class WordComment:
    wid: str
    author: str
    initials: str
    date: str
    text: str
    para_id: str | None = None
    parent_wid: str | None = None
    done: bool = False


@dataclass
class CommentRecord:
    """A CMS comment as the save needs it (built from the DB row)."""
    uuid: str
    text: str
    author: str
    initials: str = ""
    date: str = ""
    parent_uuid: str | None = None
    resolved: bool = False
    deleted: bool = False
    wid: int | None = None
    replies: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def comment_text(comment_el) -> str:
    """Plain text of a <w:comment>: paragraphs joined by newlines."""
    paras = []
    for p in comment_el.findall(_w("p")):
        paras.append("".join(t.text or "" for t in p.iter(_w("t"))))
    return "\n".join(paras).strip()


def _last_para_id(comment_el) -> str | None:
    ps = comment_el.findall(_w("p"))
    return ps[-1].get(f"{{{W14}}}paraId") if ps else None


def _read_zip(docx_path: str) -> dict[str, bytes]:
    with zipfile.ZipFile(docx_path, "r") as z:
        return {n: z.read(n) for n in z.namelist()}


def _part_name(parts: dict[str, bytes], kind: str) -> str | None:
    """word/<target> of the relationship of ``kind`` in document.xml.rels."""
    rels = parts.get("word/_rels/document.xml.rels")
    if rels:
        try:
            for r in etree.fromstring(rels).findall(f"{{{REL_NS}}}Relationship"):
                if r.get("Type") == PARTS[kind][0]:
                    tgt = (r.get("Target") or "").lstrip("/")
                    return tgt if tgt.startswith("word/") else f"word/{tgt}"
        except etree.XMLSyntaxError:
            pass
    default = f"word/{kind}.xml"
    return default if default in parts else None


def read_word_comments(docx_path: str) -> list[WordComment]:
    """Every comment in the file with its reply parent and resolved state."""
    try:
        parts = _read_zip(docx_path)
    except (OSError, zipfile.BadZipFile):
        return []
    name = _part_name(parts, "comments")
    if not name or name not in parts:
        return []
    try:
        root = etree.fromstring(parts[name])
    except etree.XMLSyntaxError:
        return []
    out: list[WordComment] = []
    by_para: dict[str, WordComment] = {}
    for c in root.findall(_w("comment")):
        wid = c.get(_w("id"))
        if wid is None:
            continue
        wc = WordComment(wid=wid, author=c.get(_w("author")) or "Unknown", initials=c.get(_w("initials")) or "",
                         date=c.get(_w("date")) or "", text=comment_text(c), para_id=_last_para_id(c))
        out.append(wc)
        if wc.para_id:
            by_para[wc.para_id] = wc
    ext_name = _part_name(parts, "commentsExtended")
    if ext_name and ext_name in parts:
        try:
            ext = etree.fromstring(parts[ext_name])
            for cx in ext.iter(f"{{{W15}}}commentEx"):
                wc = by_para.get(cx.get(f"{{{W15}}}paraId") or "")
                if wc is None:
                    continue
                wc.done = cx.get(f"{{{W15}}}done") in ("1", "true")
                parent = by_para.get(cx.get(f"{{{W15}}}paraIdParent") or "")
                if parent is not None:
                    wc.parent_wid = parent.wid
        except etree.XMLSyntaxError:
            pass
    return out


# ---------------------------------------------------------------------------
# Marker helpers (python-docx document, before save)
# ---------------------------------------------------------------------------
def _marker_elements(root) -> dict[str, dict[str, list]]:
    found: dict[str, dict[str, list]] = {}
    for el in root.iter(_w("commentRangeStart"), _w("commentRangeEnd"), _w("commentReference")):
        cid = el.get(_w("id"))
        if cid is None:
            continue
        kind = etree.QName(el.tag).localname
        found.setdefault(cid, {"commentRangeStart": [], "commentRangeEnd": [], "commentReference": []})[kind].append(el)
    return found


def _drop(el) -> None:
    """Remove a marker; a reference takes its run along when the run holds nothing else."""
    parent = el.getparent()
    if parent is None:
        return
    if etree.QName(el.tag).localname == "commentReference" and etree.QName(parent.tag).localname == "r":
        others = [c for c in parent if etree.QName(c.tag).localname not in ("rPr", "commentReference")]
        if not others and parent.getparent() is not None:
            parent.getparent().remove(parent)
            return
    parent.remove(el)


def _roots(doc) -> list:
    roots = [doc.element.body]
    for rel in doc.part.rels.values():
        if rel.reltype.endswith(("/footnotes", "/endnotes")):
            try:
                roots.append(rel.target_part.element)
            except Exception:
                pass
    return roots


def remove_comment_markers(doc, wids: Iterable) -> int:
    wanted = {str(w) for w in wids if w is not None}
    n = 0
    if not wanted:
        return 0
    for root in _roots(doc):
        for cid, kinds in _marker_elements(root).items():
            if cid in wanted:
                for els in kinds.values():
                    for el in els:
                        _drop(el)
                        n += 1
    return n


def normalize_comment_markers(doc) -> None:
    for root in _roots(doc):
        for _cid, kinds in _marker_elements(root).items():
            for kind, keep in (("commentRangeStart", 0), ("commentRangeEnd", -1), ("commentReference", -1)):
                els = kinds[kind]
                if len(els) > 1:
                    keep_el = els[keep]
                    for el in els:
                        if el is not keep_el:
                            _drop(el)


def referenced_comment_ids(doc) -> set[str]:
    ids: set[str] = set()
    for root in _roots(doc):
        ids.update(_marker_elements(root).keys())
    return ids


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _new_para_id(taken: set[str]) -> str:
    while True:
        v = f"{random.randint(1, 0x7FFFFFFE):08X}"
        if v not in taken:
            taken.add(v)
            return v


def _build_comment(wid: str, rec: CommentRecord, para_ids: set[str]):
    c = etree.Element(_w("comment"), nsmap={"w": W, "w14": W14})
    c.set(_w("id"), wid)
    c.set(_w("author"), rec.author or "S4c")
    if rec.date:
        c.set(_w("date"), rec.date)
    c.set(_w("initials"), rec.initials or "")
    lines = (rec.text or "").split("\n") or [""]
    for i, line in enumerate(lines):
        p = etree.SubElement(c, _w("p"))
        p.set(f"{{{W14}}}paraId", _new_para_id(para_ids))
        p.set(f"{{{W14}}}textId", "77777777")
        if i == 0:
            r0 = etree.SubElement(p, _w("r"))
            etree.SubElement(r0, _w("annotationRef"))
        r = etree.SubElement(p, _w("r"))
        t = etree.SubElement(r, _w("t"))
        t.set(f"{{{XML_NS}}}space", "preserve")
        t.text = line
    return c


def _ensure_para_id(comment_el, para_ids: set[str]) -> str:
    ps = comment_el.findall(_w("p"))
    if not ps:
        p = etree.SubElement(comment_el, _w("p"))
        ps = [p]
    pid = ps[-1].get(f"{{{W14}}}paraId")
    if not pid:
        pid = _new_para_id(para_ids)
        ps[-1].set(f"{{{W14}}}paraId", pid)
    return pid


def _root(kind: str):
    if kind == "comments":
        r = etree.Element(_w("comments"), nsmap={"w": W, "w14": W14, "mc": MC})
        r.set(f"{{{MC}}}Ignorable", "w14")
        return r
    if kind == "commentsExtended":
        r = etree.Element(f"{{{W15}}}commentsEx", nsmap={"w15": W15, "mc": MC})
        r.set(f"{{{MC}}}Ignorable", "w15")
        return r
    if kind == "commentsIds":
        r = etree.Element(f"{{{W16CID}}}commentsIds", nsmap={"w16cid": W16CID, "mc": MC})
        r.set(f"{{{MC}}}Ignorable", "w16cid")
        return r
    r = etree.Element(f"{{{W15}}}people", nsmap={"w15": W15, "mc": MC})
    r.set(f"{{{MC}}}Ignorable", "w15")
    return r


def _ser(el) -> bytes:
    return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)


def _ensure_rel_and_ct(parts: dict[str, bytes], kind: str, part_name: str) -> None:
    rel_type, ctype = PARTS[kind]
    ct_name = "[Content_Types].xml"
    if ct_name in parts:
        ct = etree.fromstring(parts[ct_name])
        if not any(o.get("PartName") == "/" + part_name for o in ct.findall(f"{{{CT_NS}}}Override")):
            o = etree.SubElement(ct, f"{{{CT_NS}}}Override")
            o.set("PartName", "/" + part_name)
            o.set("ContentType", ctype)
            parts[ct_name] = _ser(ct)
    rels_name = "word/_rels/document.xml.rels"
    if rels_name in parts:
        rels = etree.fromstring(parts[rels_name])
        if not any(r.get("Type") == rel_type for r in rels.findall(f"{{{REL_NS}}}Relationship")):
            used = {r.get("Id") for r in rels.findall(f"{{{REL_NS}}}Relationship")}
            n = 1
            while f"rId{n}" in used:
                n += 1
            r = etree.SubElement(rels, f"{{{REL_NS}}}Relationship")
            r.set("Id", f"rId{n}")
            r.set("Type", rel_type)
            r.set("Target", part_name.split("/", 1)[1])
            parts[rels_name] = _ser(rels)


def _referenced_in_parts(parts: dict[str, bytes]) -> list[str]:
    ids: list[str] = []
    for name in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"):
        if name not in parts:
            continue
        try:
            root = etree.fromstring(parts[name])
        except etree.XMLSyntaxError:
            continue
        for el in root.iter(_w("commentRangeStart"), _w("commentReference")):
            cid = el.get(_w("id"))
            if cid is not None and cid not in ids:
                ids.append(cid)
    return ids


def _all_para_ids(parts: dict[str, bytes]) -> set[str]:
    taken: set[str] = set()
    for name, data in parts.items():
        if name.startswith("word/") and name.endswith(".xml") and b"paraId" in data:
            try:
                for el in etree.fromstring(data).iter():
                    for attr in (f"{{{W14}}}paraId", f"{{{W15}}}paraId"):
                        v = el.get(attr)
                        if v:
                            taken.add(v)
            except etree.XMLSyntaxError:
                continue
    return taken


def write_comment_parts(docx_path: str, records: list[CommentRecord], assigned: dict[str, int]) -> dict:
    """Rebuild the four comment parts of a saved .docx from the CMS records.

    ``assigned`` maps record uuid -> the w:id written into document.xml this save.
    Returns {"kept": n, "written": n, "dropped": n}.
    """
    parts = _read_zip(docx_path)
    referenced = _referenced_in_parts(parts)
    names = {k: _part_name(parts, k) for k in PARTS}
    if not referenced and not names["comments"]:
        return {"kept": 0, "written": 0, "dropped": 0}

    existing: dict[str, object] = {}
    old_root = None
    if names["comments"] and names["comments"] in parts:
        try:
            old_root = etree.fromstring(parts[names["comments"]])
            for c in old_root.findall(_w("comment")):
                if c.get(_w("id")) is not None:
                    existing[c.get(_w("id"))] = c
        except etree.XMLSyntaxError:
            old_root = None

    old_ext: dict[str, object] = {}
    if names["commentsExtended"] and names["commentsExtended"] in parts:
        try:
            for cx in etree.fromstring(parts[names["commentsExtended"]]).iter(f"{{{W15}}}commentEx"):
                old_ext[cx.get(f"{{{W15}}}paraId") or ""] = cx
        except etree.XMLSyntaxError:
            pass
    old_ids: dict[str, object] = {}
    if names["commentsIds"] and names["commentsIds"] in parts:
        try:
            for ci in etree.fromstring(parts[names["commentsIds"]]).iter(f"{{{W16CID}}}commentId"):
                old_ids[ci.get(f"{{{W16CID}}}paraId") or ""] = ci
        except etree.XMLSyntaxError:
            pass
    old_people: list = []
    if names["people"] and names["people"] in parts:
        try:
            old_people = list(etree.fromstring(parts[names["people"]]).iter(f"{{{W15}}}person"))
        except etree.XMLSyntaxError:
            pass

    by_uuid = {r.uuid: r for r in records}
    by_wid: dict[str, CommentRecord] = {}
    for u, wid in assigned.items():
        if u in by_uuid:
            by_wid[str(wid)] = by_uuid[u]

    para_ids = _all_para_ids(parts)
    new_root = _root("comments")
    if old_root is not None:
        for k, v in old_root.attrib.items():
            new_root.set(k, v)
    stats = {"kept": 0, "written": 0, "dropped": 0}
    final: list[tuple[str, object, CommentRecord | None]] = []
    for wid in sorted(referenced, key=lambda x: int(x) if x.lstrip("-").isdigit() else 0):
        rec = by_wid.get(wid)
        old = existing.get(wid)
        if rec is not None and rec.deleted:
            stats["dropped"] += 1
            continue
        if rec is None:
            if old is None:
                continue  # dangling marker: nothing to write
            el = copy.deepcopy(old)
            stats["kept"] += 1
        elif old is not None and comment_text(old) == (rec.text or "").strip() and (old.get(_w("author")) or "") == rec.author:
            el = copy.deepcopy(old)
            stats["kept"] += 1
        else:
            el = _build_comment(wid, rec, para_ids)
            stats["written"] += 1
        new_root.append(el)
        final.append((wid, el, rec))
    stats["dropped"] += len([w for w in existing if w not in {f[0] for f in final}])

    # commentsExtended / commentsIds / people
    para_of_uuid: dict[str, str] = {}
    para_of_wid: dict[str, str] = {}
    for wid, el, rec in final:
        pid = _ensure_para_id(el, para_ids)
        para_of_wid[wid] = pid
        if rec is not None:
            para_of_uuid[rec.uuid] = pid
    ext_root = _root("commentsExtended")
    ids_root = _root("commentsIds")
    authors: list[str] = []
    for wid, el, rec in final:
        pid = para_of_wid[wid]
        old_cx = old_ext.get(pid)
        cx = etree.SubElement(ext_root, f"{{{W15}}}commentEx")
        cx.set(f"{{{W15}}}paraId", pid)
        if rec is not None:
            parent_pid = para_of_uuid.get(rec.parent_uuid or "")
            if parent_pid:
                cx.set(f"{{{W15}}}paraIdParent", parent_pid)
            cx.set(f"{{{W15}}}done", "1" if rec.resolved else "0")
        else:
            if old_cx is not None and old_cx.get(f"{{{W15}}}paraIdParent"):
                cx.set(f"{{{W15}}}paraIdParent", old_cx.get(f"{{{W15}}}paraIdParent"))
            cx.set(f"{{{W15}}}done", (old_cx.get(f"{{{W15}}}done") if old_cx is not None else None) or "0")
        old_ci = old_ids.get(pid)
        ci = etree.SubElement(ids_root, f"{{{W16CID}}}commentId")
        ci.set(f"{{{W16CID}}}paraId", pid)
        durable = old_ci.get(f"{{{W16CID}}}durableId") if old_ci is not None else None
        ci.set(f"{{{W16CID}}}durableId", durable or _new_para_id(para_ids))
        a = el.get(_w("author")) or ""
        if a and a not in authors:
            authors.append(a)
    people_root = _root("people")
    seen: set[str] = set()
    for p in old_people:
        a = p.get(f"{{{W15}}}author") or ""
        if a and a not in seen:
            people_root.append(copy.deepcopy(p))
            seen.add(a)
    for a in authors:
        if a in seen:
            continue
        p = etree.SubElement(people_root, f"{{{W15}}}person")
        p.set(f"{{{W15}}}author", a)
        pi = etree.SubElement(p, f"{{{W15}}}presenceInfo")
        pi.set(f"{{{W15}}}providerId", "None")
        pi.set(f"{{{W15}}}userId", a)
        seen.add(a)

    out = {"comments": new_root, "commentsExtended": ext_root, "commentsIds": ids_root, "people": people_root}
    for kind, root in out.items():
        part = names[kind] or f"word/{kind}.xml"
        parts[part] = _ser(root)
        _ensure_rel_and_ct(parts, kind, part)

    tmp = docx_path + ".cmts.tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        # [Content_Types].xml first, as Word writes it
        order = sorted(parts, key=lambda n: (n != "[Content_Types].xml", n))
        for n in order:
            dst.writestr(n, parts[n])
    shutil.move(tmp, docx_path)
    return stats
