"""Mass tracking: a save that marks (nearly) the whole document as one author's insertion.

It happened in the Technical / Language review editors: Ctrl+Z undid the editor's own
document load, the editor tracked the restored text as new, and the next save wrote
the whole chapter as inserted by one person. The editor no longer does that
(TrackChanges.ts / undoHistory.ts); this module

  * measures how much of a DOCX each author's insertions cover (``insert_shares``);
  * lets the save guard refuse a save that suddenly makes one author's insertions
    cover most of the text (``check_mass_tracking``);
  * repairs files that were already hit (``unwrap_existing_insertions``): text
    in that author's insertions that already existed in an older version is
    taken out of the insertion again - plain text if it was plain there, or
    given back its original author's insertion if it was tracked there. Real
    insertions (text the older version did not have) stay tracked.
"""
from __future__ import annotations

import collections
import copy
import difflib
import re
import shutil
import zipfile
from dataclasses import dataclass, field

from lxml import etree

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def w(tag: str) -> str:
    return "{%s}%s" % (WNS, tag)


# The save check: a document of at least MIN_CHARS whose insertions by one author
# grow from under BEFORE_MAX to at least AFTER_MIN of its text.
MIN_CHARS = 2000
BEFORE_MAX = 0.5
AFTER_MIN = 0.8
# The repair script looks at files where one author's insertions cover this much
SUSPECT_SHARE = 0.6


def _read_body(docx_path: str):
    with zipfile.ZipFile(docx_path) as z:
        root = etree.fromstring(z.read("word/document.xml"))
    return root, root.find(w("body"))


def _ins_ancestor(t):
    for a in t.iterancestors():
        if a.tag in (w("ins"), w("moveTo")):
            return a
        if a.tag == w("p"):
            return None
    return None


def _deleted(t) -> bool:
    if t.tag == w("delText"):
        return True
    for a in t.iterancestors():
        if a.tag in (w("del"), w("moveFrom")):
            return True
        if a.tag == w("p"):
            return False
    return False


def insert_shares(docx_path: str) -> tuple[int, dict[str, float]]:
    """(characters of text with changes accepted, {author: share of them inside that author's insertions})."""
    _, body = _read_body(docx_path)
    total = 0
    per = collections.Counter()
    for t in body.iter(w("t")):
        if _deleted(t):
            continue
        n = len(t.text or "")
        total += n
        ins = _ins_ancestor(t)
        if ins is not None:
            per[ins.get(w("author")) or "Unknown"] += n
    return total, {a: (n / total if total else 0.0) for a, n in per.items()}


def _shares_or_none(docx_path):
    try:
        return insert_shares(docx_path)
    except Exception:  # unreadable: the guard cannot judge, it does not block
        return None


class MassTrackingWriteError(RuntimeError):
    """A save would have marked most of the document as one author's insertion."""

    def __init__(self, author: str, before: float, after: float):
        self.author, self.before, self.after = author, before, after
        super().__init__(f"save would mark {after:.0%} of the text as inserted by {author} (was {before:.0%})")


def mass_tracked_author(before, after):
    """The author whose insertions jumped to most of the text between two ``insert_shares`` results, else None."""
    if before is None or after is None:
        return None
    total_before, sb = before
    total_after, sa = after
    if total_before < MIN_CHARS or total_after < MIN_CHARS:
        return None
    for author, share in sorted(sa.items(), key=lambda kv: -kv[1]):
        if share >= AFTER_MIN and sb.get(author, 0.0) < BEFORE_MAX:
            return author
    return None


def check_mass_tracking(before, docx_path: str) -> None:
    """Raise MassTrackingWriteError if ``docx_path`` (after a save) is mass-tracked compared with ``before``."""
    after = _shares_or_none(docx_path)
    author = mass_tracked_author(before, after)
    if author:
        raise MassTrackingWriteError(author, before[1].get(author, 0.0), after[1][author])


# ── repair ───────────────────────────────────────────────────────────────────

def _paragraphs(body):
    return [p for p in body.iter(w("p"))]


def _para_chars(p):
    """Visible characters of a paragraph (changes accepted), each with its w:t and the w:ins around it."""
    out = []
    for t in p.iter(w("t")):
        if _deleted(t):
            continue
        # a nested paragraph (text box) is handled on its own
        owner = next((a for a in t.iterancestors() if a.tag == w("p")), None)
        if owner is not p:
            continue
        ins = _ins_ancestor(t)
        for i, ch in enumerate(t.text or ""):
            out.append((ch, t, i, ins))
    return out


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


@dataclass
class UnwrapResult:
    author: str = ""
    share_before: float = 0.0
    share_after: float = 0.0
    paragraphs_matched: int = 0
    chars_untracked: int = 0
    chars_reattributed: int = 0
    chars_still_tracked: int = 0
    paragraph_marks_untracked: int = 0
    written: bool = False
    notes: list = field(default_factory=list)


def unwrap_existing_insertions(target_docx: str, ref_docx: str, out_docx: str,
                               author: str | None = None) -> UnwrapResult:
    """Write ``out_docx``: ``target_docx`` with ``author``'s insertions of text that ``ref_docx`` already had undone.

    ``author``: the mass-tracked author; default the author with the largest insertion share."""
    res = UnwrapResult()
    total, shares = insert_shares(target_docx)
    if not shares:
        res.notes.append("no insertions")
        return res
    author = author or max(shares, key=shares.get)
    res.author = author
    res.share_before = shares.get(author, 0.0)

    root, body = _read_body(target_docx)
    _, rbody = _read_body(ref_docx)
    tps, rps = _paragraphs(body), _paragraphs(rbody)
    tchars = [_para_chars(p) for p in tps]
    rchars = [_para_chars(p) for p in rps]
    tkeys = [_key("".join(c[0] for c in cs)) for cs in tchars]
    rkeys = [_key("".join(c[0] for c in cs)) for cs in rchars]

    # pair paragraphs: equal runs of the paragraph sequence, then similar ones inside replaced runs
    pairs = []
    sm = difflib.SequenceMatcher(None, tkeys, rkeys, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            pairs += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        elif op == "replace":
            j = j1
            for i in range(i1, i2):
                best, best_j = 0.0, None
                for jj in range(j, j2):
                    if not tkeys[i] or not rkeys[jj]:
                        continue
                    r = difflib.SequenceMatcher(None, tkeys[i], rkeys[jj], autojunk=False).ratio()
                    if r > best:
                        best, best_j = r, jj
                if best_j is not None and best >= 0.5:
                    pairs.append((i, best_j))
                    j = best_j + 1
    res.paragraphs_matched = len(pairs)

    # per target char of the author's insertions: None = keep as it is, "plain", or (author, date) of the ref insertion
    decide: dict[int, dict] = collections.defaultdict(dict)  # id(w:t) -> {index: decision}
    t_by_id = {}
    for ti, ri in pairs:
        tc, rc = tchars[ti], rchars[ri]
        if not any(c[3] is not None and (c[3].get(w("author")) or "Unknown") == author for c in tc):
            continue
        cm = difflib.SequenceMatcher(None, [c[0] for c in tc], [c[0] for c in rc], autojunk=False)
        for op, a1, a2, b1, b2 in cm.get_opcodes():
            if op != "equal":
                continue
            for k in range(a2 - a1):
                ch, t, idx, ins = tc[a1 + k]
                if ins is None or (ins.get(w("author")) or "Unknown") != author:
                    continue
                rins = rc[b1 + k][3]
                t_by_id[id(t)] = t
                if rins is None:
                    decide[id(t)][idx] = "plain"
                elif (rins.get(w("author")) or "Unknown") == author:
                    pass  # it was this author's insertion before too: keep
                else:
                    decide[id(t)][idx] = (rins.get(w("author")), rins.get(w("date")))
        # the paragraph mark: inserted now, existing before
        tp, rp = tps[ti], rps[ri]
        mark = tp.find(f"{w('pPr')}/{w('rPr')}/{w('ins')}")
        rmark = rp.find(f"{w('pPr')}/{w('rPr')}/{w('ins')}")
        if mark is not None and (mark.get(w("author")) or "Unknown") == author and rmark is None:
            mark.getparent().remove(mark)
            res.paragraph_marks_untracked += 1

    next_id = [max([int(e.get(w("id"))) for e in root.iter() if isinstance(e.tag, str)
                    and e.get(w("id"), "").lstrip("-").isdigit()] + [0]) + 1]

    def new_ins(template, who):
        el = etree.Element(template.tag, nsmap=template.nsmap)
        for k, v in template.attrib.items():
            el.set(k, v)
        el.set(w("id"), str(next_id[0]))
        next_id[0] += 1
        if who is not None:
            if who[0]:
                el.set(w("author"), who[0])
            if who[1]:
                el.set(w("date"), who[1])
            elif w("date") in el.attrib:
                del el.attrib[w("date")]
        return el

    # rebuild every affected insertion of the author
    touched_ins = []
    seen = set()
    for t in t_by_id.values():
        ins = _ins_ancestor(t)
        if ins is not None and id(ins) not in seen:
            seen.add(id(ins))
            touched_ins.append(ins)

    for ins in touched_ins:
        # segments: (decision, run element) in order; decision None = stays in this insertion
        pieces = []
        for run in list(ins):
            ts = [c for c in run if c.tag == w("t")] if run.tag == w("r") else []
            others = [c for c in run if c.tag not in (w("rPr"), w("t"))] if run.tag == w("r") else [run]
            if run.tag == w("r") and len(ts) == 1 and not others:
                t = ts[0]
                d = decide.get(id(t), {})
                text = t.text or ""
                groups = []
                for i, ch in enumerate(text):
                    k = d.get(i)
                    if groups and groups[-1][0] == k:
                        groups[-1][1].append(ch)
                    else:
                        groups.append((k, [ch]))
                if len(groups) <= 1:
                    pieces.append((groups[0][0] if groups else None, run))
                    continue
                for k, chars in groups:
                    r2 = copy.deepcopy(run)
                    t2 = r2.find(w("t"))
                    t2.text = "".join(chars)
                    if t2.text != t2.text.strip():
                        t2.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                    pieces.append((k, r2))
            else:
                # tabs, breaks, pictures, fields...: follow the run's text if all of it agrees, else keep tracked
                ks = set()
                for t in ts:
                    d = decide.get(id(t), {})
                    ks |= {d.get(i) for i in range(len(t.text or ""))}
                k = ks.pop() if len(ks) == 1 else None
                if not ts:
                    k = "follow"
                pieces.append((k, run))
        # runs without text take the decision of the text before them (or after, at the start)
        known = [k for k, _ in pieces if k != "follow"]
        prev = known[0] if known else None
        fixed = []
        for k, r in pieces:
            if k == "follow":
                k = prev
            prev = k
            fixed.append((k, r))
        # group into: plain runs, this insertion (None) or other authors' insertions
        parent = ins.getparent()
        pos = parent.index(ins)
        out, out_keys = [], []
        for k, r in fixed:
            n = len("".join(x.text or "" for x in r.iter(w("t"))))
            if k == "plain":
                res.chars_untracked += n
                out.append(r)
                out_keys.append("plain")
                continue
            if k is None:
                res.chars_still_tracked += n
            else:
                res.chars_reattributed += n
            if out and out_keys[-1] == k:
                out[-1].append(r)
            else:
                box = new_ins(ins, k)
                box.append(r)
                out.append(box)
                out_keys.append(k)
        parent.remove(ins)
        for i, el in enumerate(out):
            parent.insert(pos + i, el)

    with zipfile.ZipFile(target_docx) as zin, zipfile.ZipFile(out_docx + ".tmp", "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            zout.writestr(item, data)
    shutil.move(out_docx + ".tmp", out_docx)
    res.written = True
    res.share_after = insert_shares(out_docx)[1].get(author, 0.0)
    return res
