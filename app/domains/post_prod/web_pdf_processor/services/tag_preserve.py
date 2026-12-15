"""
Keep accessibility tags (the structure tree) through merge, crop and linking.

PyMuPDF's insert_pdf() copies page content (with its /MCID marks) but drops the
structure tree, page /StructParents and annotation /StructParent.  This module:

  * copy_struct_trees(out, sources)  - merge: copy each source's tag tree into the
                                       merged PDF, pointing at the merged pages
  * copy_doc_settings(out, src)      - Lang, MarkInfo, XMP, ViewerPreferences ...
  * fix_tags(doc)                    - tag new links (/Link + OBJR), drop tags of
                                       deleted links, rebuild the ParentTree
  * tag_count(doc)                   - number of structure elements (for checks)

Objects are read/written as PDF text with xref_object()/update_object(); a small
parser turns that text into Python values so references can be remapped.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

import fitz


# ----------------------------------------------------------------------------
# Tiny PDF object parser / serializer
# ----------------------------------------------------------------------------
class Ref:
    __slots__ = ("n",)

    def __init__(self, n: int):
        self.n = n

    def __repr__(self):
        return f"{self.n} 0 R"


class Name(str):
    pass


class Raw(str):
    """Token kept verbatim (strings, booleans, null)."""


_DELIM = set("()<>[]{}/%")
_WS = set(" \t\r\n\f\x00")


def _parse(text: str):
    pos = 0
    n = len(text)

    def skip():
        nonlocal pos
        while pos < n:
            c = text[pos]
            if c in _WS:
                pos += 1
            elif c == "%":
                while pos < n and text[pos] not in "\r\n":
                    pos += 1
            else:
                break

    def value():
        nonlocal pos
        skip()
        c = text[pos]
        if text.startswith("<<", pos):
            pos += 2
            d = {}
            while True:
                skip()
                if text.startswith(">>", pos):
                    pos += 2
                    return d
                k = value()
                d[str(k)] = value()
        if c == "[":
            pos += 1
            arr = []
            while True:
                skip()
                if text[pos] == "]":
                    pos += 1
                    return arr
                arr.append(value())
        if c == "/":
            s = pos
            pos += 1
            while pos < n and text[pos] not in _WS and text[pos] not in _DELIM:
                pos += 1
            return Name(text[s + 1:pos])
        if c == "(":
            s = pos
            depth = 0
            while pos < n:
                ch = text[pos]
                if ch == "\\":
                    pos += 2
                    continue
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        pos += 1
                        break
                pos += 1
            return Raw(text[s:pos])
        if c == "<":
            e = text.index(">", pos)
            r = Raw(text[pos:e + 1])
            pos = e + 1
            return r
        # number, ref, keyword
        s = pos
        while pos < n and text[pos] not in _WS and text[pos] not in _DELIM:
            pos += 1
        tok = text[s:pos]
        if re.fullmatch(r"[+-]?\d+", tok):
            save = pos
            m = re.compile(r"\s+(\d+)\s+R(?![^\s/\[\]<>()])").match(text, pos)
            if m:
                pos = m.end()
                return Ref(int(tok))
            pos = save
            return int(tok)
        if re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", tok):
            return float(tok)
        return Raw(tok)

    return value()


def _ser(v) -> str:
    if isinstance(v, Ref):
        return f"{v.n} 0 R"
    if isinstance(v, Name):
        return "/" + v
    if isinstance(v, Raw):
        return str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return f"{v:.4f}".rstrip("0").rstrip(".")
    if isinstance(v, dict):
        return "<<" + "".join(f"/{k} {_ser(x)}" for k, x in v.items()) + ">>"
    if isinstance(v, list):
        return "[" + " ".join(_ser(x) for x in v) + "]"
    if v is None:
        return "null"
    return str(v)


def _obj(doc, x: int):
    try:
        return _parse(doc.xref_object(x, compressed=True))
    except Exception:
        return None


def _put(doc, x: int, v):
    doc.update_object(x, _ser(v))


def _struct_root(doc) -> Optional[int]:
    t, v = doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")
    if t == "xref":
        return int(v.split()[0])
    return None


def _as_list(k):
    if k is None:
        return []
    return k if isinstance(k, list) else [k]


def _rect(v) -> Optional[fitz.Rect]:
    try:
        a = [float(x) for x in v]
        return fitz.Rect(min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3]))
    except Exception:
        return None


def _iou(a: fitz.Rect, b: fitz.Rect) -> float:
    i = fitz.Rect(a) & b
    if i.is_empty:
        return 0.0
    ia = i.width * i.height
    u = a.width * a.height + b.width * b.height - ia
    return ia / u if u > 0 else 0.0


def _page_annots(doc, page_xref: int) -> List[int]:
    t, v = doc.xref_get_key(page_xref, "Annots")
    if t == "array":
        return [r.n for r in _parse(v) if isinstance(r, Ref)]
    if t == "xref":
        a = _obj(doc, int(v.split()[0]))
        return [r.n for r in a if isinstance(r, Ref)] if isinstance(a, list) else []
    return []


def _annot_rect(doc, ax: int) -> Optional[fitz.Rect]:
    t, v = doc.xref_get_key(ax, "Rect")
    return _rect(_parse(v)) if t == "array" else None


# ----------------------------------------------------------------------------
# Copy objects from one PDF to another
# ----------------------------------------------------------------------------
class _Copier:
    def __init__(self, src, out, fixed: Dict[int, Optional[int]]):
        self.src, self.out = src, out
        self.map: Dict[int, Optional[int]] = dict(fixed)  # src xref -> out xref (None = drop)
        self.todo: List[int] = []
        self.key_shift: Dict[int, int] = {}  # ParentTree node xref -> key offset

    def ref(self, x: int) -> Optional[int]:
        if x in self.map:
            return self.map[x]
        typ = self.src.xref_get_key(x, "Type")[1]
        if typ in ("/Page", "/Pages", "/Catalog", "/StructTreeRoot") or (
            self.src.xref_get_key(x, "Subtype")[0] != "null" and self.src.xref_get_key(x, "Rect")[0] != "null"
        ):
            self.map[x] = None  # pages / annotations not in the map: never duplicate them
            return None
        nx = self.out.get_new_xref()
        self.map[x] = nx
        self.todo.append(x)
        return nx

    def conv(self, v):
        if isinstance(v, Ref):
            r = self.ref(v.n)
            return Ref(r) if r else Raw("null")
        if isinstance(v, dict):
            return {k: self.conv(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self.conv(x) for x in v]
        return v

    def run(self):
        while self.todo:
            x = self.todo.pop()
            nx = self.map[x]
            v = _obj(self.src, x)
            if self.src.xref_is_stream(x):
                if isinstance(v, dict):
                    for k in ("Filter", "DecodeParms", "Length"):
                        v.pop(k, None)
                self.out.update_object(nx, _ser(self.conv(v)) if v is not None else "<<>>")
                self.out.update_stream(nx, self.src.xref_stream(x) or b"")
            else:
                if x in self.key_shift and isinstance(v, dict):
                    off = self.key_shift[x]
                    nums = v.get("Nums")
                    if isinstance(nums, list):
                        v["Nums"] = [(n + off if i % 2 == 0 and isinstance(n, int) else n) for i, n in enumerate(nums)]
                    lim = v.get("Limits")
                    if isinstance(lim, list):
                        v["Limits"] = [(n + off if isinstance(n, int) else n) for n in lim]
                _put(self.out, nx, self.conv(v))


# ----------------------------------------------------------------------------
# Merge: copy tag trees
# ----------------------------------------------------------------------------
def copy_doc_settings(out, src) -> None:
    """Catalog settings that make a PDF 'tagged' and accessible."""
    oc, sc = out.pdf_catalog(), src.pdf_catalog()
    for key in ("Lang", "MarkInfo", "ViewerPreferences"):
        t, v = src.xref_get_key(sc, key)
        if t in ("string", "dict", "name", "bool") and out.xref_get_key(oc, key)[0] == "null":
            out.xref_set_key(oc, key, f"({v})" if t == "string" else v)
    try:
        xmp = src.get_xml_metadata()
        if xmp and not out.get_xml_metadata():
            out.set_xml_metadata(xmp)
    except Exception:
        pass


def copy_struct_trees(out, sources: List[Tuple["fitz.Document", int]]) -> int:
    """sources: [(src_doc, page_offset_in_out)].  Returns structure elements copied."""
    tagged = [(s, off) for s, off in sources if _struct_root(s)]
    if not tagged:
        return 0
    if _struct_root(out):
        return 0  # already tagged (single-file path keeps the original tree)

    oc = out.pdf_catalog()
    root_x = out.get_new_xref()
    docel_x = out.get_new_xref()
    kids: List = []
    pt_roots: List = []
    key_off = 0
    rolemap: dict = {}
    classmap: dict = {}

    for src, off in tagged:
        sroot = _struct_root(src)
        sr = _obj(src, sroot) or {}
        fixed: Dict[int, Optional[int]] = {sroot: docel_x}
        # pages
        for i in range(len(src)):
            if off + i < len(out):
                fixed[src[i].xref] = out[off + i].xref
        # annotations: match by subtype + rect
        for i in range(len(src)):
            if off + i >= len(out):
                continue
            o_ann = [(a, _annot_rect(out, a), out.xref_get_key(a, "Subtype")[1]) for a in _page_annots(out, out[off + i].xref)]
            for a in _page_annots(src, src[i].xref):
                r = _annot_rect(src, a)
                st = src.xref_get_key(a, "Subtype")[1]
                best, score = None, 0.5
                for oa, orr, ost in o_ann:
                    if ost == st and r is not None and orr is not None:
                        s = _iou(r, orr)
                        if s > score:
                            best, score = oa, s
                fixed[a] = best
        # top-level kids; unwrap a single /Document so the merged book has one Document
        top = []
        for k in _as_list(sr.get("K")):
            if isinstance(k, Ref) and src.xref_get_key(k.n, "S")[1] == "/Document":
                fixed[k.n] = docel_x
                top.extend(_as_list((_obj(src, k.n) or {}).get("K")))
            else:
                top.append(k)
        cp = _Copier(src, out, fixed)
        # ParentTree: copy it with every key shifted by key_off, so keys of
        # different files never clash; pages/annots get the same shift.
        t, v = src.xref_get_key(sroot, "ParentTree")
        if t == "xref":
            spt = int(v.split()[0])
            nk = src.xref_get_key(sroot, "ParentTreeNextKey")
            src_next = int(nk[1]) if nk[0] == "int" else _max_parent_key(src, sroot) + 1
            stack = [spt]
            while stack:
                nx = stack.pop()
                cp.key_shift[nx] = key_off
                stack += [k.n for k in _as_list((_obj(src, nx) or {}).get("Kids")) if isinstance(k, Ref)]
            new_pt = cp.ref(spt)
            for i in range(len(src)):
                ts, vs = src.xref_get_key(src[i].xref, "StructParents")
                if ts == "int" and off + i < len(out):
                    out.xref_set_key(out[off + i].xref, "StructParents", str(int(vs) + key_off))
            for a, oa in list(fixed.items()):
                if oa and src.xref_get_key(a, "Subtype")[0] != "null":
                    ts, vs = src.xref_get_key(a, "StructParent")
                    if ts == "int":
                        out.xref_set_key(oa, "StructParent", str(int(vs) + key_off))
            pt_roots.append((new_pt, key_off, key_off + max(src_next, 1) - 1))
            key_off += max(src_next, 1)
        kids.extend(x for x in (cp.conv(k) for k in top) if not (isinstance(x, Raw) and x == "null"))
        for key, store in (("RoleMap", rolemap), ("ClassMap", classmap)):
            m = sr.get(key)
            if isinstance(m, Ref):
                m = _obj(src, m.n)
            if isinstance(m, dict):
                for k, v in m.items():
                    store.setdefault(k, cp.conv(v))
        cp.run()
        copy_doc_settings(out, src)

    _put(out, docel_x, {"Type": Name("StructElem"), "S": Name("Document"), "P": Ref(root_x), "K": kids})
    root = {"Type": Name("StructTreeRoot"), "K": [Ref(docel_x)]}
    if rolemap:
        root["RoleMap"] = rolemap
    if classmap:
        root["ClassMap"] = classmap
    if pt_roots:
        for x, lo, hi in pt_roots:
            out.xref_set_key(x, "Limits", f"[{lo} {hi}]")
        pt = out.get_new_xref()
        _put(out, pt, {"Kids": [Ref(x) for x, _, _ in pt_roots]})
        root["ParentTree"] = Ref(pt)
        root["ParentTreeNextKey"] = key_off
    _put(out, root_x, root)
    out.xref_set_key(oc, "StructTreeRoot", f"{root_x} 0 R")
    out.xref_set_key(oc, "MarkInfo", "<</Marked true>>")
    fix_tags(out)
    return len(kids)


# ----------------------------------------------------------------------------
# Walk the tree, tag links, rebuild ParentTree
# ----------------------------------------------------------------------------
def _walk(doc, root_x: int, cache: Optional[dict] = None):
    """Yield (elem_xref, elem_obj, parent_xref) for every indirect struct element."""
    stack = [(k.n, root_x) for k in reversed(_as_list((_obj(doc, root_x) or {}).get("K"))) if isinstance(k, Ref)]
    seen = set()
    while stack:
        x, parent = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        o = _obj(doc, x)
        if cache is not None:
            cache[x] = o
        if not isinstance(o, dict):
            continue
        typ = o.get("Type")
        if typ in ("MCR", "OBJR") or ("S" not in o and typ != "StructElem"):
            continue
        yield x, o, parent
        for k in reversed(_as_list(o.get("K"))):
            if isinstance(k, Ref):
                stack.append((k.n, x))


def _max_parent_key(doc, root_x: int) -> int:
    t, v = doc.xref_get_key(root_x, "ParentTree")
    if t != "xref":
        return -1
    best, stack = -1, [int(v.split()[0])]
    while stack:
        o = _obj(doc, stack.pop())
        if not isinstance(o, dict):
            continue
        nums = o.get("Nums") or []
        for i in range(0, len(nums), 2):
            if isinstance(nums[i], int):
                best = max(best, nums[i])
        stack += [k.n for k in _as_list(o.get("Kids")) if isinstance(k, Ref)]
    return best


def _append_parent_tree(doc, root_x: int, new_nums: List, next_key: int) -> None:
    leaf = doc.get_new_xref()
    _put(doc, leaf, {"Limits": [new_nums[0], new_nums[-2]], "Nums": new_nums})
    t, v = doc.xref_get_key(root_x, "ParentTree")
    kids = [Ref(leaf)]
    if t == "xref":
        old = int(v.split()[0])
        if next_key > len(new_nums) // 2:
            doc.xref_set_key(old, "Limits", f"[0 {new_nums[0] - 1}]")
        kids.insert(0, Ref(old))
    new_root = doc.get_new_xref()
    _put(doc, new_root, {"Kids": kids})
    doc.xref_set_key(root_x, "ParentTree", f"{new_root} 0 R")
    doc.xref_set_key(root_x, "ParentTreeNextKey", str(next_key))


def tag_count(doc) -> int:
    r = _struct_root(doc)
    return sum(1 for _ in _walk(doc, r)) if r else 0


def fix_tags(doc, force: bool = False) -> dict:
    """Tag untagged links, drop OBJRs of deleted links, rebuild ParentTree.
    Safe no-op for untagged PDFs.  Caller saves the document."""
    root_x = _struct_root(doc)
    if not root_x:
        return {"tagged": False}

    page_of = {doc[i].xref: i for i in range(len(doc))}
    live: Dict[int, int] = {}  # annot xref -> page xref
    for i in range(len(doc)):
        for a in _page_annots(doc, doc[i].xref):
            live[a] = doc[i].xref
    if not force and all(doc.xref_get_key(a, "StructParent")[0] != "null" for a in live
                         if doc.xref_get_key(a, "Subtype")[1] == "/Link"):
        return {"tagged": True, "links_tagged": 0, "skipped": True}

    objs: dict = {}
    elems = list(_walk(doc, root_x, objs))
    mcids: Dict[int, Dict[int, int]] = {}  # page xref -> {mcid: elem}
    objr_of: Dict[int, int] = {}            # annot xref -> elem
    dead: List[Tuple[int, int, int, fitz.Rect]] = []  # (elem, k_index, page xref, rect)
    last_on_page: Dict[int, Tuple[int, int]] = {}      # page xref -> (elem, parent)
    changed: Dict[int, dict] = {}

    for ex, o, parent in elems:
        pg = o.get("Pg").n if isinstance(o.get("Pg"), Ref) else None
        for idx, k in enumerate(_as_list(o.get("K"))):
            kd, kp = k, pg
            if isinstance(k, Ref):
                kd = objs.get(k.n)
                if not isinstance(kd, dict) or kd.get("Type") not in ("MCR", "OBJR"):
                    continue
            if isinstance(kd, int) and kp:
                mcids.setdefault(kp, {})[kd] = ex
                last_on_page[kp] = (ex, parent)
            elif isinstance(kd, dict):
                kp = kd["Pg"].n if isinstance(kd.get("Pg"), Ref) else kp
                if kd.get("Type") == "MCR" and isinstance(kd.get("MCID"), int) and kp and "Stm" not in kd:
                    mcids.setdefault(kp, {})[kd["MCID"]] = ex
                    last_on_page[kp] = (ex, parent)
                elif kd.get("Type") == "OBJR":
                    a = kd["Obj"].n if isinstance(kd.get("Obj"), Ref) else None
                    if a in live:
                        objr_of[a] = ex
                    else:
                        r = _annot_rect(doc, a) if a else None
                        dead.append((ex, idx, kp or (live.get(a) if a else None), r))

    # Re-use the tag of a deleted link for the new link at the same place
    untagged = [a for a, pgx in live.items()
                if a not in objr_of and doc.xref_get_key(a, "Subtype")[1] == "/Link"]
    reused, removed = 0, 0
    fresh: set = set()
    drop: Dict[int, set] = {}
    for ex, idx, pgx, r in dead:
        best = None
        if r is not None:
            cands = [a for a in untagged if live[a] == pgx or pgx is None]
            best_s = 0.5
            for a in cands:
                ar = _annot_rect(doc, a)
                if ar is not None and _iou(r, ar) > best_s:
                    best, best_s = a, _iou(r, ar)
        if best:
            o = changed.get(ex) or _obj(doc, ex)
            kl = _as_list(o.get("K"))
            item = kl[idx]
            if isinstance(item, Ref):
                d = _obj(doc, item.n)
                d["Obj"] = Ref(best)
                d["Pg"] = Ref(live[best])
                _put(doc, item.n, d)
            else:
                item["Obj"] = Ref(best)
                item["Pg"] = Ref(live[best])
                o["K"] = kl
                changed[ex] = o
            objr_of[best] = ex
            fresh.add(best)
            untagged.remove(best)
            reused += 1
        else:
            drop.setdefault(ex, set()).add(idx)
    for ex, idxs in drop.items():
        o = changed.get(ex) or _obj(doc, ex)
        o["K"] = [k for i, k in enumerate(_as_list(o.get("K"))) if i not in idxs]
        changed[ex] = o
        removed += len(idxs)

    # New /Link elements for links that have no tag
    added = 0
    for a in untagged:
        pgx = live[a]
        if pgx in last_on_page:
            anchor, parent = last_on_page[pgx]
        else:
            anchor, parent = None, None
            # nearest earlier page with content
            for j in range(page_of[pgx] - 1, -1, -1):
                if doc[j].xref in last_on_page:
                    anchor, parent = last_on_page[doc[j].xref]
                    break
            if parent is None:
                parent = elems[0][0] if elems else root_x
        lx = doc.get_new_xref()
        alt = ""
        t, v = doc.xref_get_key(a, "A/URI")
        if t == "string":
            alt = v
        el = {"Type": Name("StructElem"), "S": Name("Link"), "P": Ref(parent), "Pg": Ref(pgx),
              "K": [{"Type": Name("OBJR"), "Obj": Ref(a), "Pg": Ref(pgx)}]}
        el["Alt"] = Raw("(" + (alt or "Link").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")")
        _put(doc, lx, el)
        po = changed.get(parent) or _obj(doc, parent)
        kl = _as_list(po.get("K"))
        pos = len(kl)
        if anchor is not None:
            for i, k in enumerate(kl):
                if isinstance(k, Ref) and k.n == anchor:
                    pos = i + 1
                    break
        kl.insert(pos, Ref(lx))
        po["K"] = kl
        changed[parent] = po
        last_on_page[pgx] = (lx, parent)
        objr_of[a] = lx
        fresh.add(a)
        added += 1

    for ex, o in changed.items():
        _put(doc, ex, o)

    # Add ParentTree entries for (re)tagged links only; the existing tree for the
    # page content is kept untouched (MCIDs can be huge, rebuilding is wasteful).
    next_key = int(doc.xref_get_key(root_x, "ParentTreeNextKey")[1] or 0) if \
        doc.xref_get_key(root_x, "ParentTreeNextKey")[0] == "int" else _max_parent_key(doc, root_x) + 1
    new_nums: List = []
    for a, ex in objr_of.items():
        if a in fresh or doc.xref_get_key(a, "StructParent")[0] == "null":
            new_nums += [next_key, Ref(ex)]
            doc.xref_set_key(a, "StructParent", str(next_key))
            next_key += 1
    if new_nums:
        _append_parent_tree(doc, root_x, new_nums, next_key)
    for px in set(live.values()):
        doc.xref_set_key(px, "Tabs", "/S")
    oc = doc.pdf_catalog()
    if doc.xref_get_key(oc, "MarkInfo")[1] != "<</Marked true>>":
        doc.xref_set_key(oc, "MarkInfo", "<</Marked true>>")
    return {"tagged": True, "links_tagged": added, "links_retagged": reused, "dead_removed": removed,
            "elements": len(elems) + added}
