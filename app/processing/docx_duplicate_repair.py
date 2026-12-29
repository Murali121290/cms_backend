"""Repair a DOCX that the old delta save filled with duplicated text, using the editor HTML.

The old delta save could misplace its cursor (editor list placeholders, stale
data-para-idx, paragraphs with tracked changes compared on the wrong text view)
and then wrote blocks over other paragraphs and inserted them again elsewhere:
the same text two or three times in the DOCX, stale copies next to edited ones.

Every save also writes the HTML it saved from to ``xhtml/<name>.html``. That HTML
is the document the user saw, so it decides what the DOCX must hold:

* every top-level paragraph/table of the DOCX is put back in the order of the
  HTML blocks; where the DOCX holds several copies of a block, the copy that
  matches the HTML in both views (changes accepted AND rejected, i.e. it carries
  the edits) and carries its comments is kept, the stale copies are dropped;
* kept elements are moved as they are - runs, tracked changes, comments and
  formatting stay byte-identical;
* comments split between copies are completed on the kept copy, repeated
  revision/bookmark ids are renumbered, unpaired halves removed.

Nothing is written when any HTML block has no DOCX match, when a dropped element
holds text found in no kept one, or when a comment would be lost: such files are
reported for a manual restore from the version history.
"""
from __future__ import annotations

import collections
import copy
import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree
from lxml import html as lxml_html

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def w(tag: str) -> str:
    return "{%s}%s" % (WNS, tag)


def norm(s: str | None) -> str:
    return re.sub(r"[^0-9a-z]", "", (s or "").lower())


# ── DOCX side ────────────────────────────────────────────────────────────────

def d_text(el, view: str) -> str:
    """'final': tracked changes accepted; 'orig': rejected."""
    out = []
    for t in el.iter(w("t"), w("delText")):
        anc = [a.tag for a in t.iterancestors()]
        in_del = t.tag == w("delText") or w("del") in anc or w("moveFrom") in anc
        in_ins = w("ins") in anc or w("moveTo") in anc
        if view == "final" and in_del:
            continue
        if view == "orig" and in_ins:
            continue
        out.append(t.text or "")
    return norm("".join(out))


def d_comments(el) -> list[str]:
    return sorted({e.get(w("id")) for e in el.iter(w("commentRangeStart"), w("commentReference"))})


# ── HTML side ────────────────────────────────────────────────────────────────

def _cls(e) -> str:
    return " %s " % (e.get("class") or "")


def is_del(e) -> bool:
    return e.tag == "del" or " tc-delete " in _cls(e)


def is_ins(e) -> bool:
    return e.tag == "ins" or " tc-insert " in _cls(e)


def h_text(el, view: str) -> str:
    e2 = copy.deepcopy(el)
    drop = [d for d in e2.iter() if isinstance(d.tag, str) and (is_del(d) if view == "final" else is_ins(d))]
    for d in drop:
        if d.getparent() is not None:
            d.drop_tree()
    return norm(e2.text_content())


_BLOCK = ("p", "h1", "h2", "h3", "h4", "h5", "h6")


def _is_page_break_block(el) -> bool:
    return el.tag in ("div", "hr") and "page-break" in (el.get("class") or "")


def html_blocks(root) -> list[dict]:
    out = []
    for el in root.iter("table", "div", "hr", *_BLOCK):
        if el.tag in ("div", "hr") and not _is_page_break_block(el):
            continue
        anc = list(el.iterancestors())
        if any(a.tag == "table" for a in anc):
            continue
        if el.tag in _BLOCK and any(a.tag in _BLOCK for a in anc):
            continue
        # footnote / endnote text lives in footnotes.xml, not the body
        if el.get("data-note-para") is not None or (el.get("data-bookmark") or "").startswith(("fnpara_bm_", "enpara_bm_")):
            continue
        if any(set((a.get("class") or "").split()) & {"notes", "NotesContainer", "FootnoteContent", "EndnoteContent"}
               for a in anc if isinstance(a.tag, str)):
            continue
        # editor-made empty list item (no bookmark, no index, no text) - not in the DOCX
        if (el.tag == "p" and not el.get("data-bookmark") and el.get("data-para-idx") is None
                and el.getparent() is not None and el.getparent().tag == "li"
                and not norm(el.text_content())):
            continue
        out.append({
            "kind": "tbl" if el.tag == "table" else ("brk" if _is_page_break_block(el) else "p"),
            "final": "" if _is_page_break_block(el) else h_text(el, "final"),
            "orig": "" if _is_page_break_block(el) else h_text(el, "orig"),
            "ncom": len({c.get("data-comment-id") for c in el.iter()
                         if isinstance(c.tag, str) and c.get("data-comment-id")}),
            "label": " ".join(el.text_content().split())[:70],
        })
    return out


def load_html(path: str):
    raw = open(path, "rb").read()
    raw = re.sub(rb"^\s*<\?xml[^>]*\?>", b"", raw)
    return lxml_html.fromstring(raw)


# Top-level range markers (no text of their own): they travel with the block that follows them
_MARKERS = {w(t) for t in (
    "bookmarkStart", "bookmarkEnd", "permStart", "permEnd", "proofErr",
    "commentRangeStart", "commentRangeEnd",
    "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd",
    "customXmlInsRangeStart", "customXmlInsRangeEnd", "customXmlDelRangeStart", "customXmlDelRangeEnd",
)}
_END_MARKERS = {w(t) for t in (
    "bookmarkEnd", "permEnd", "commentRangeEnd", "moveFromRangeEnd", "moveToRangeEnd",
    "customXmlInsRangeEnd", "customXmlDelRangeEnd",
)}


def _sdt_blocks(sdt):
    """Paragraphs / tables of a block content control (nested controls flattened), in order.

    The editor shows them as ordinary blocks inside <div class="sdt-block">."""
    content = sdt.find(w("sdtContent"))
    if content is None:
        return
    for c in content:
        if c.tag in (w("p"), w("tbl")):
            yield c
        elif c.tag == w("sdt"):
            yield from _sdt_blocks(c)


def _flat_blocks(body):
    """Top-level paragraphs / tables, with those inside block content controls in place."""
    for e in body:
        if e.tag in (w("p"), w("tbl")):
            yield e
        elif e.tag == w("sdt"):
            yield from _sdt_blocks(e)


def _is_page_break_para(p) -> bool:
    if p.tag != w("p"):
        return False
    brs = [b for b in p.iter(w("br")) if b.get(w("type")) == "page"]
    return bool(brs) and not d_text(p, "final") and not d_text(p, "orig")


# ── duplicate detection ──────────────────────────────────────────────────────

def duplicate_count(docx_path: str, html_path: str | None = None, min_len: int = 30) -> dict:
    """Paragraph texts (changes accepted) repeated more often in the DOCX than in the HTML.

    Without HTML: texts repeated at all (some repeats are legitimate: box titles...)."""
    body = etree.fromstring(zipfile.ZipFile(docx_path).read("word/document.xml")).find(w("body"))
    dc = collections.Counter(t for t in (d_text(p, "final") for p in body.iter(w("p"))) if len(t) >= min_len)
    if html_path:
        root = load_html(html_path)
        for bad in root.xpath("//del | //*[contains(concat(' ', @class, ' '), ' tc-delete ')] | //style | //script"):
            bad.drop_tree()
        texts = [norm(e.text_content()) for e in root.xpath("//p | //h1 | //h2 | //h3 | //h4 | //h5 | //h6 | //li[not(.//p)]")]
        hc = collections.Counter(t for t in texts if len(t) >= min_len)
        extra = {t: (n, hc.get(t, 0)) for t, n in dc.items() if n > hc.get(t, 0) and n > 1}
        html_dups = sum(1 for t, n in hc.items() if n > 1)
    else:
        extra = {t: (n, None) for t, n in dc.items() if n > 1}
        html_dups = None
    return {"extra": extra, "html_repeats": html_dups}


# ── save guard ───────────────────────────────────────────────────────────────

class DuplicateWriteError(RuntimeError):
    """A save would have written paragraphs into the DOCX more often than the editor holds them."""

    def __init__(self, texts):
        self.texts = texts
        super().__init__(f"save would duplicate {len(texts)} paragraph(s)")


def _extra_texts(docx_path: str, html_path: str):
    try:
        return set(duplicate_count(docx_path, html_path)["extra"])
    except Exception:  # unreadable: the guard cannot judge, it does not block
        return None


def guarded_convert(convert, docx_path: str, html_path: str) -> None:
    """Run ``convert()`` (which patches ``docx_path`` in place from ``html_path``) and check it.

    If the patched DOCX holds a paragraph more often than the editor HTML and the DOCX
    before the save did not, the previous DOCX is put back and DuplicateWriteError is
    raised: a save may never add duplicated text. Duplicates a file already had (damage
    from older saves) do not block saving; fix_duplicate_docx repairs those.
    """
    import os
    import shutil

    from app.processing.mass_tracking import _shares_or_none, check_mass_tracking

    before = _extra_texts(docx_path, html_path)
    shares_before = _shares_or_none(docx_path)
    backup = docx_path + ".presave"
    shutil.copy2(docx_path, backup)
    try:
        convert()
        after = _extra_texts(docx_path, html_path)
        added = sorted(after - before) if before is not None and after is not None else []
        if added:
            os.replace(backup, docx_path)
            raise DuplicateWriteError(added)
        # nor may a save suddenly mark most of the document as one person's insertion
        check_mass_tracking(shares_before, docx_path)  # raises MassTrackingWriteError
    except Exception:
        if os.path.exists(backup):
            os.replace(backup, docx_path)  # any failure: the DOCX stays as it was
        raise
    else:
        os.remove(backup)


# ── repair ───────────────────────────────────────────────────────────────────

@dataclass
class RepairResult:
    ok: bool = False
    written: bool = False
    reason: str = ""
    docx_elements: int = 0
    html_blocks: int = 0
    kept: int = 0
    dropped_empty: int = 0
    dropped_stale: int = 0
    lost: list = field(default_factory=list)
    unmatched_html: list = field(default_factory=list)
    lost_comments: list = field(default_factory=list)
    comments_completed: list = field(default_factory=list)
    renumbered_revisions: int = 0
    renumbered_bookmarks: int = 0
    orphans_removed: int = 0
    cleared_merged_cells: int = 0
    checks: list = field(default_factory=list)  # (name, ok, detail)


def repair_docx_from_html(docx_path: str, html_path: str, out_path: str) -> RepairResult:
    res = RepairResult()
    with zipfile.ZipFile(docx_path) as z:
        tree = etree.fromstring(z.read("word/document.xml"))
    body = tree.find(w("body"))
    kids = list(body)
    sect = [k for k in kids if k.tag == w("sectPr")]
    other = [k for k in kids if k.tag not in (w("p"), w("tbl"), w("sdt"), w("sectPr")) and k.tag not in _MARKERS]
    if other:
        res.reason = "unsupported top-level elements: " + ", ".join(sorted({etree.QName(k).localname for k in other}))
        return res

    def kind(e):
        if e.tag == w("tbl"):
            return "tbl"
        return "brk" if _is_page_break_para(e) else "p"

    def entry(e, sdt):
        return {"el": e, "kind": kind(e), "final": d_text(e, "final"), "orig": d_text(e, "orig"),
                "com": d_comments(e), "sdt": sdt, "markers": [], "after": []}

    # D: every block the editor shows (top-level, and inside block content controls);
    # S: the block content controls, moved / kept as one unit with their own blocks.
    # Top-level markers travel with a block: a range END closes over the block before it,
    # anything else (a start, proofErr) opens the block after it.
    D, S, pending = [], [], []
    last_unit = None
    for k in kids:
        if k.tag in _MARKERS:
            if k.tag in _END_MARKERS and last_unit is not None and not pending:
                last_unit["after"].append(k)
            else:
                pending.append(k)
            continue
        if k.tag in (w("p"), w("tbl")):
            D.append(entry(k, None))
            last_unit = D[-1]
        elif k.tag == w("sdt") and next(_sdt_blocks(k), None) is None:
            # a content control with no paragraph of its own: kept whole, where it is
            D.append({"el": k, "kind": "opaque", "final": "", "orig": "", "com": d_comments(k),
                      "sdt": None, "markers": [], "after": []})
            last_unit = D[-1]
        elif k.tag == w("sdt"):
            S.append({"el": k, "markers": [], "after": [], "inner": []})
            for inner in _sdt_blocks(k):
                S[-1]["inner"].append(len(D))
                D.append(entry(inner, len(S) - 1))
            last_unit = S[-1]
        else:
            continue
        last_unit["markers"], pending = pending, []
    tail_markers = pending
    B = html_blocks(load_html(html_path))
    res.docx_elements, res.html_blocks = len(D), len(B)

    by_final = collections.defaultdict(list)
    for i, d in enumerate(D):
        by_final[(d["kind"], d["final"])].append(i)

    claimed, order = set(), []
    prev = -1
    for b in B:
        cands = [i for i in by_final.get((b["kind"], b["final"]), []) if i not in claimed]
        if b["kind"] == "brk":
            # a page-break block: the break paragraph close after the last placed one;
            # the HTML from before page-break blocks has none, so a missing one is fine
            cands = [i for i in cands if prev < i <= prev + 3]
            if not cands:
                continue
        elif not cands and b["final"]:
            # edited text that does not compare exactly: same start
            cands = [i for i, d in enumerate(D) if i not in claimed and d["kind"] == b["kind"]
                     and d["final"][:40] and (d["final"][:40] in b["final"] or b["final"][:40] in d["final"])]
        if b["kind"] != "brk" and not b["final"] and b["orig"]:
            # wholly deleted text: the paragraph holding that deletion, not any empty one
            cands = [i for i in cands if D[i]["orig"] == b["orig"]]
            near = [i for i in cands if i > prev]
            cands = near[:1] or cands[:1]
        elif b["kind"] != "brk" and not b["final"]:
            # empty block: only an empty paragraph close after the last placed one
            cands = [i for i in cands if prev < i <= prev + 3] or \
                [i for i in cands if D[i]["orig"] == b["orig"] and i > prev][:1]
        if not cands:
            if b["kind"] == "p" and not b["final"] and not b["orig"]:
                continue  # an empty editor line with no DOCX paragraph: holds nothing to keep
            res.unmatched_html.append(f'{b["kind"]}: {b["label"]}')
            continue

        def score(i, b=b, prev=prev):
            d = D[i]
            return (
                d["orig"] == b["orig"],  # carries the same tracked edits
                len(d["com"]) > 0 if b["ncom"] else len(d["com"]) == 0,
                -abs(i - (prev + 1)) if i > prev else -10_000 - abs(i - prev),  # stay in order
            )
        best = max(cands, key=score)
        claimed.add(best)
        order.append(best)
        prev = best

    def keep_in_place(i):
        pos = next((k for k, j in enumerate(order) if j > i), len(order))
        order.insert(pos, i)
        claimed.add(i)

    # break paragraphs the HTML did not show (HTML from before page-break blocks): keep in place
    for i, d in enumerate(D):
        if d["kind"] in ("brk", "opaque") and i not in claimed:
            keep_in_place(i)
    # a content control none of whose blocks the HTML placed (empty, or not shown): keep whole, in place
    for s in S:
        if s["inner"] and not any(i in claimed for i in s["inner"]):
            for i in s["inner"]:
                keep_in_place(i)

    dropped = [i for i in range(len(D)) if i not in claimed]

    def counterpart(i):
        d = D[i]
        best = None
        for k in claimed:
            if D[k]["kind"] != d["kind"]:
                continue
            for a in (d["final"], d["orig"]):
                if a and (a in D[k]["final"] or a in D[k]["orig"]):
                    return k
            if d["final"][:40] and (d["final"][:40] in D[k]["final"] or D[k]["final"][:40] in d["final"]):
                best = k
        return best

    lost = [i for i in dropped if D[i]["final"] and counterpart(i) is None]
    kept_com = set().union(*[set(D[i]["com"]) for i in claimed]) if claimed else set()

    def pieces(el, cid):
        return {etree.QName(x).localname
                for x in el.iter(w("commentRangeStart"), w("commentRangeEnd"), w("commentReference"))
                if x.get(w("id")) == cid}

    all_ids = sorted({c for d in D for c in d["com"]}, key=lambda s: int(s) if s.isdigit() else 0)
    for cid in all_ids:
        holders = [k for k in order if pieces(D[k]["el"], cid)]
        have = set().union(*[pieces(D[k]["el"], cid) for k in holders]) if holders else set()
        if have >= {"commentRangeStart", "commentRangeEnd", "commentReference"}:
            continue
        stale = [i for i in dropped if pieces(D[i]["el"], cid)]
        k = holders[0] if holders else next((counterpart(i) for i in stale if counterpart(i) is not None), None)
        if k is None:
            continue
        dst = D[k]["el"]
        if "commentRangeStart" not in have:
            ppr = dst.find(w("pPr"))
            st = etree.Element(w("commentRangeStart"))
            st.set(w("id"), cid)
            dst.insert(list(dst).index(ppr) + 1 if ppr is not None else 0, st)
        if "commentRangeEnd" not in have or "commentReference" not in have:
            for x in list(dst.iter(w("commentRangeEnd"))):
                if x.get(w("id")) == cid:
                    x.getparent().remove(x)
            for r in list(dst.iter(w("r"))):
                if any(c.get(w("id")) == cid for c in r.iter(w("commentReference"))):
                    r.getparent().remove(r)
            en = etree.SubElement(dst, w("commentRangeEnd"))
            en.set(w("id"), cid)
            src_run = next((r for i in stale for r in D[i]["el"].iter(w("r"))
                            if any(c.get(w("id")) == cid for c in r.iter(w("commentReference")))), None)
            if src_run is None:
                src_run = etree.Element(w("r"))
                etree.SubElement(src_run, w("commentReference")).set(w("id"), cid)
            dst.append(copy.deepcopy(src_run))
        D[k]["com"] = d_comments(dst)
        kept_com.add(cid)
        res.comments_completed.append(cid)

    res.lost_comments = sorted(set().union(*[set(D[i]["com"]) for i in dropped]) - kept_com) if dropped else []
    res.kept = len(order)
    res.dropped_empty = sum(1 for i in dropped if not D[i]["final"])
    res.dropped_stale = len(dropped) - res.dropped_empty - len(lost)
    res.lost = [D[i]["final"][:80] for i in lost]

    if res.unmatched_html or res.lost or res.lost_comments:
        res.reason = "not safe to repair automatically (see unmatched / lost)"
        return res
    if not dropped:
        res.ok = True
        res.reason = "nothing to drop: no duplicates against the editor HTML"
        return res

    # markers of a dropped block go with the copy that was kept (or the next kept block)
    order_set = set(order)
    for i in dropped:
        if D[i]["sdt"] is not None or not (D[i]["markers"] or D[i]["after"]):
            continue
        k = counterpart(i)
        if k is None:
            k = next((j for j in sorted(order_set) if j > i), None)
        if k is None:
            tail_markers[:0] = D[i]["markers"] + D[i]["after"]
            continue
        host = S[D[k]["sdt"]] if D[k]["sdt"] is not None else D[k]
        host["markers"].extend(D[i]["markers"])
        host["after"][:0] = D[i]["after"]
    # dropped blocks inside a kept content control leave it; the control keeps its own order
    for i in dropped:
        if D[i]["sdt"] is not None:
            parent = D[i]["el"].getparent()
            if parent is not None:
                parent.remove(D[i]["el"])

    for k in kids:
        body.remove(k)
    placed_sdt = set()
    for i in order:
        s = D[i]["sdt"]
        if s is None:
            unit = D[i]
        elif s not in placed_sdt:
            placed_sdt.add(s)
            unit = S[s]
        else:
            continue
        for m in unit["markers"]:
            body.append(m)
        body.append(unit["el"])
        for m in unit["after"]:
            body.append(m)
    for m in tail_markers:
        body.append(m)
    for s in sect:
        body.append(s)

    # merged-cell continuations (vMerge without "restart") are not shown by the editor;
    # the old save could write a stale copy of a block into one: clear it when that text
    # is a block kept elsewhere (a cell must keep one, empty, paragraph)
    kept_texts = {t for i in order for t in (D[i]["final"], D[i]["orig"]) if t and D[i]["kind"] == "p"}
    for i in order:
        if D[i]["kind"] != "tbl":
            continue
        for tc in D[i]["el"].iter(w("tc")):
            vm = tc.find(w("tcPr") + "/" + w("vMerge"))
            if vm is None or vm.get(w("val")) == "restart":
                continue
            paras = tc.findall(w("p"))
            texts = [d_text(p, "final") or d_text(p, "orig") for p in paras]
            if not any(texts) or not all((not t) or t in kept_texts for t in texts) or d_comments(tc):
                continue
            keep = etree.Element(w("p"))
            ppr = paras[0].find(w("pPr")) if paras else None
            if ppr is not None:
                keep.append(copy.deepcopy(ppr))
            for c in list(tc):
                if c.tag != w("tcPr"):
                    tc.remove(c)
            tc.append(keep)
            res.cleared_merged_cells += 1

    # ids the broken save copied along with the paragraphs: give repeats a fresh id
    used = {int(v) for x in tree.iter() if isinstance(x.tag, str)
            for v in [x.get(w("id"))] if v and v.lstrip("-").isdigit()}
    nxt = [max(used) + 1 if used else 1]

    def fresh():
        nxt[0] += 1
        return str(nxt[0] - 1)

    seen = set()
    for x in body.iter(w("ins"), w("del"), w("rPrChange"), w("pPrChange"), w("sectPrChange"),
                       w("tblPrChange"), w("trPrChange"), w("tcPrChange"), w("numberingChange"),
                       w("moveFrom"), w("moveTo")):
        i = x.get(w("id"))
        if i in seen:
            x.set(w("id"), fresh())
            res.renumbered_revisions += 1
        else:
            seen.add(i)
    starts, ends = collections.defaultdict(list), collections.defaultdict(list)
    for x in body.iter(w("bookmarkStart"), w("bookmarkEnd")):
        (starts if x.tag == w("bookmarkStart") else ends)[x.get(w("id"))].append(x)
    for i, ss in starts.items():
        for s, e in list(zip(ss, ends.get(i, [])))[1:]:  # k-th start pairs with k-th end
            n = fresh()
            s.set(w("id"), n)
            e.set(w("id"), n)
            res.renumbered_bookmarks += 1

    for start_tag, end_tag in (("bookmarkStart", "bookmarkEnd"), ("commentRangeStart", "commentRangeEnd")):
        s_ids = {e.get(w("id")) for e in body.iter(w(start_tag))}
        e_ids = {e.get(w("id")) for e in body.iter(w(end_tag))}
        for e in list(body.iter(w(start_tag))):
            if e.get(w("id")) not in e_ids:
                e.getparent().remove(e)
                res.orphans_removed += 1
        for e in list(body.iter(w(end_tag))):
            if e.get(w("id")) not in s_ids:
                e.getparent().remove(e)
                res.orphans_removed += 1

    with zipfile.ZipFile(docx_path) as zin, zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data = etree.tostring(tree, xml_declaration=True, encoding="UTF-8", standalone=True)
            zout.writestr(item, data)

    from app.processing.ooxml_order import normalize_docx_file
    normalize_docx_file(out_path)

    res.checks = verify_against_html(out_path, html_path)
    res.ok = all(ok for _, ok, _ in res.checks)
    res.written = True
    if not res.ok:
        res.reason = "repaired file failed verification"
    return res


# ── verification ─────────────────────────────────────────────────────────────

def verify_against_html(docx_path: str, html_path: str) -> list[tuple[str, bool, str]]:
    checks = []
    z = zipfile.ZipFile(docx_path)
    body = etree.fromstring(z.read("word/document.xml")).find(w("body"))
    # empty lines hold nothing: an editor-only empty line or a dropped empty paragraph is no difference
    seq = [("tbl" if e.tag == w("tbl") else "p", d_text(e, "final"), d_text(e, "orig"))
           for e in _flat_blocks(body) if not _is_page_break_para(e)]
    seq = [s for s in seq if s[0] == "tbl" or s[1] or s[2]]
    hseq = [(b["kind"], b["final"], b["orig"]) for b in html_blocks(load_html(html_path))
            if b["kind"] != "brk" and (b["kind"] == "tbl" or b["final"] or b["orig"])]

    checks.append(("same number of blocks as the HTML", len(seq) == len(hseq), f"{len(seq)} vs {len(hseq)}"))
    fd = [i for i, (a, b) in enumerate(zip(seq, hseq)) if a[0] != b[0] or a[1] != b[1]]
    checks.append(("text with changes accepted equals the HTML", not fd, f"differs at blocks {fd[:8]}"))
    od = [i for i, (a, b) in enumerate(zip(seq, hseq)) if a[2] != b[2]]
    checks.append(("text with changes rejected equals the HTML", not od, f"differs at blocks {od[:8]}"))
    c = collections.Counter(s[1] for s in seq if len(s[1]) > 20)
    ch = collections.Counter(s[1] for s in hseq if len(s[1]) > 20)
    dups = [t for t in c if c[t] > ch[t]]
    checks.append(("no paragraph more often than in the HTML", not dups, "; ".join(d[:40] for d in dups[:4])))

    def ids(tag):
        return [x.get(w("id")) for x in body.iter(w(tag))]
    cids = set()
    if "word/comments.xml" in z.namelist():
        cids = {x.get(w("id")) for x in etree.fromstring(z.read("word/comments.xml")).findall(w("comment"))}
    st, en, rf = ids("commentRangeStart"), ids("commentRangeEnd"), ids("commentReference")
    referenced = set(rf)
    checks.append(("each comment in the text has one start, end and reference",
                   all(st.count(i) <= 1 and en.count(i) <= 1 and rf.count(i) == 1 for i in referenced),
                   f"comments.xml={len(cids)} starts={len(st)} ends={len(en)} refs={len(rf)}"))
    bs, be = ids("bookmarkStart"), ids("bookmarkEnd")
    checks.append(("bookmarks paired", set(bs) == set(be) and len(bs) == len(set(bs)), f"{len(bs)}/{len(be)}"))
    rev = [x.get(w("id")) for x in body.iter(w("ins"), w("del"), w("rPrChange"), w("pPrChange"))]
    checks.append(("tracked-change ids unique", len(rev) == len(set(rev)), f"{len(rev)} ids"))
    try:
        from docx import Document
        Document(docx_path)
        checks.append(("opens with python-docx", True, ""))
    except Exception as e:  # pragma: no cover - reported, not raised
        checks.append(("opens with python-docx", False, str(e)[:120]))
    return checks
