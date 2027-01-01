"""EC Tool projects: merging a new batch of chapter files into a project's chapters.

Pure functions (no DB, no disk): the API module (projects_api.py) stores what these return.

State of a project = {"files": [per-file results of every active file], "chapters": [merged sheets, with the user's
edits], "grouping": …, "overrides": {rel: {role, sheet}}}. A batch adds files: chapters it doesn't touch are kept as
they are (edits included); a sheet that gets a file again is a conflict the user decides (replace / keep old).
"""

from __future__ import annotations

import copy
import os
import re

from .grouping import _stem, group, merge
from .msp import apply_msp

STRUCTURES = ("ch", "sec", "roll")


def _norm_label(label: str) -> str:
    first = (label or "").split()[0] if (label or "").split() else ""
    return re.sub(r"[\-–]", ".", first).lower()


def _norm_num(num) -> str:
    return re.sub(r"[\-–\s]", ".", str(num or "")).lower()


def _norm_stem(rel: str) -> str:
    s = _stem(rel).lower()
    s = re.sub(r"\(batch \d+\)", "", s)
    s = re.sub(r"[\s_\-]*\b(?:rev(?:ised)?|v\d+|final|clean|edits?|updated|new|\(\d+\))\b", "", s)
    return re.sub(r"[\s_\-.]+", " ", s).strip()


def unique_rels(old_files: list[dict], new_files: list[dict], n: int) -> None:
    """A new file with the same path as an earlier one ('Chapter 5.docx' sent again) gets ' (batch n)' in its name."""
    have = {(f.get("rel") or f.get("file")) for f in old_files}
    for f in new_files:
        rel = f.get("rel") or f.get("file")
        if rel in have:
            base, ext = os.path.splitext(rel)
            rel = f"{base} (batch {n}){ext}"
            f["rel"] = rel
        have.add(rel)


def _same_place(structure: str, old_row: dict, new_row: dict) -> bool:
    """Does the new file take the place of the old one on the same sheet?"""
    if structure == "roll" or old_row["role"] == "topic" or new_row["role"] == "topic":
        return _norm_stem(old_row["rel"]) == _norm_stem(new_row["rel"])
    return old_row["role"] == new_row["role"]


def _brief(f: dict) -> dict:
    return {"rel": f.get("rel"), "file": f.get("file"), "batch": f.get("batch"), "words": f.get("words") or 0,
            "figs": len(f.get("art") or []), "refs": f.get("refs"), "tables": f.get("tables"), "title": f.get("title") or ""}


def plan_batch(state: dict, new_files: list[dict], structure: str | None = None) -> dict:
    """Which new files land on sheets the project already has, in the same role (the user decides those)."""
    old_files = state.get("files") or []
    g = group(old_files + new_files, structure or None, state.get("overrides") or {})
    rows = {r["rel"]: r for r in g["rows"]}
    by_rel = {(f.get("rel") or f.get("file")): f for f in old_files + new_files}
    old_rels = [(f.get("rel") or f.get("file")) for f in old_files]
    old_by_key: dict[str, list[dict]] = {}
    for rel in old_rels:
        r = rows[rel]
        if r["logged"]:
            old_by_key.setdefault(r["key"], []).append(r)
    old_chapter_keys = {c.get("pkey") for c in state.get("chapters") or []}
    conflicts: dict[str, dict] = {}
    new_sheets, updated = set(), set()
    for f in new_files:
        r = rows[f.get("rel") or f.get("file")]
        if not r["logged"]:
            continue
        olds = [o for o in old_by_key.get(r["key"], []) if _same_place(g["structure"], o, r)]
        if olds:
            c = conflicts.setdefault(r["key"], {"key": r["key"], "sheet": r["sheet"], "new": [], "old": []})
            c["new"].append(_brief(f))
            for o in olds:
                if o["rel"] not in [x["rel"] for x in c["old"]]:
                    c["old"].append(_brief(by_rel[o["rel"]]))
        elif r["key"] in old_by_key or r["key"] in old_chapter_keys:
            updated.add(r["key"])  # a figures / references file added to a sheet the project has
        else:
            new_sheets.add(r["key"])
    updated -= set(conflicts)
    return {"structure": g["structure"], "conflicts": list(conflicts.values()), "new_keys": sorted(new_sheets),
            "updated_keys": sorted(updated), "grouping": g}


def carry_edits(old: dict, new: dict) -> tuple[dict, list[str]]:
    """Put the user's step 2 edits of a sheet back on its new reading. Returns (chapter, edits that found no place)."""
    ch = copy.deepcopy(new)
    lost: list[str] = []
    akey = lambda a: (a.get("kind") or "Figure", _norm_label(a.get("label")))  # 'Algorithm 2.1' is not 'Figure 2.1'
    olds = {akey(a): a for a in old.get("art") or []}
    for a in ch.get("art") or []:
        o = olds.pop(akey(a), None)
        if not o:
            continue
        for k in ("type", "pickup", "size", "files", "sug", "sug_why", "checks"):
            if o.get(k):
                a[k] = o[k]
    for o in olds.values():
        if o.get("type") or o.get("pickup"):
            lost.append(f"Figure {o.get('label')} ({', '.join(x for x in (o.get('type'), o.get('pickup')) if x)}) is not in the new file")
    oper = {(p.get("type"), _norm_num(p.get("num"))): p for p in old.get("perms") or []}
    for p in ch.get("perms") or []:
        o = oper.pop((p.get("type"), _norm_num(p.get("num"))), None)
        if o:
            p["include"] = o.get("include", p.get("include"))
            if o.get("pickup"):
                p["pickup"] = o["pickup"]
            if o.get("edited"):  # caption / credit split by hand in chapter review
                p["cap"], p["credit"], p["edited"] = o["edited"].get("cap", p.get("cap")), o["edited"].get("credit", p.get("credit")), o["edited"]
    for o in oper.values():
        if o.get("include"):
            lost.append(f"Permission row {o.get('type')} {o.get('num')} is not in the new file")
    done = {f.get("msg") for f in old.get("flags") or [] if f.get("done")}
    for f in ch.get("flags") or []:
        if f.get("msg") in done:
            f["done"] = True
    for k in ("title", "author"):
        if not ch.get(k) and old.get(k):
            ch[k] = old[k]
    # chapter review (31-Dec-2026): values set and rows added in the review panel always come back
    for k, v in (old.get("review_fields") or {}).items():
        ch[k] = v
    if old.get("review_fields"):
        ch["review_fields"] = dict(old["review_fields"])
    if old.get("reviewed"):
        ch["reviewed"] = old["reviewed"]
    ch["rrev"] = int(old.get("rrev") or 0) + 1  # new content: an older copy in an open page cannot overwrite it
    # art rows taken out in review stay out after a re-read (and can still be brought back)
    gone = {akey(a): a for a in old.get("art_removed") or []}
    if gone:
        ch["art_removed"] = [{**a, "removed": gone[akey(a)].get("removed")} for a in ch.get("art") or [] if akey(a) in gone]
        ch["art"] = [a for a in ch.get("art") or [] if akey(a) not in gone]
    have_art = {akey(a) for a in ch.get("art") or []}
    for a in old.get("art") or []:
        if a.get("review") and akey(a) not in have_art:
            ch.setdefault("art", []).append(copy.deepcopy(a))
    have_perm = {(p.get("type"), _norm_num(p.get("num"))) for p in ch.get("perms") or []}
    for p in old.get("perms") or []:
        if p.get("review") and (p.get("type"), _norm_num(p.get("num"))) not in have_perm:
            ch.setdefault("perms", []).append(copy.deepcopy(p))
    kept = [f"Figure {a.get('label')} " for a in old.get("art") or [] if a.get("review")]
    kept += [f"Permission row {p.get('type')} {p.get('num')} " for p in old.get("perms") or [] if p.get("review")]
    lost[:] = [x for x in lost if not any(x.startswith(k) for k in kept)]
    if lost:
        ch.setdefault("flags", []).append({"area": "Chapter list", "msg": "Edits from the earlier file that found no place: " + "; ".join(lost), "done": False})
    return ch, lost


POSITION = ("slot", "n", "id", "sheet_name", "sheet", "pkey")


def apply_batch(state: dict, new_files: list[dict], decisions: dict, setup: dict, batch_n: int) -> tuple[dict, dict]:
    """Merge a batch's files into the project state. decisions: {sheet key: 'replace' | 'keep'} (default replace).

    Returns (new state, summary {new, replaced, updated, kept, lost, dropped_old, not_used}).
    """
    structure = setup.get("structure") or None
    p = plan_batch(state, new_files, structure)
    replace = {c["key"] for c in p["conflicts"] if (decisions or {}).get(c["key"], "replace") != "keep"}
    drop_old = {o["rel"] for c in p["conflicts"] if c["key"] in replace for o in c["old"]}
    drop_new = {x["rel"] for c in p["conflicts"] if c["key"] not in replace for x in c["new"]}
    for f in new_files:
        f["batch"] = batch_n
    files = [f for f in state.get("files") or [] if (f.get("rel") or f.get("file")) not in drop_old]
    files += [f for f in new_files if (f.get("rel") or f.get("file")) not in drop_new]

    overrides = state.get("overrides") or {}
    g = group(files, p["structure"], overrides)
    fresh = merge(files, g, setup.get("naming") or "id_title")
    apply_msp(fresh, setup.get("msp") or {})
    rows = {r["rel"]: r for r in g["rows"]}
    batch_of = {(f.get("rel") or f.get("file")): f.get("batch") for f in files}
    for c in fresh:
        c["pkey"] = rows[c["files"][0]]["key"]
    touched = {rows[(f.get("rel") or f.get("file"))]["key"] for f in new_files
               if (f.get("rel") or f.get("file")) not in drop_new and rows[(f.get("rel") or f.get("file"))]["logged"]}
    old_by = {c.get("pkey"): c for c in state.get("chapters") or []}

    out, summary = [], {"new": [], "replaced": [], "updated": [], "kept": [], "lost": [], "dropped_old": sorted(drop_old),
                        "not_used": sorted(drop_new)}
    for c in fresh:
        o = old_by.get(c["pkey"])
        if o is None:
            c["batch"] = batch_n
            c["origin"] = "new"
            summary["new"].append(c["sheet"])
            out.append(c)
        elif c["pkey"] in touched:
            ch, lost = carry_edits(o, c)
            kind = "replaced" if c["pkey"] in replace else "updated"
            ch["batch"] = batch_n if kind == "replaced" else o.get("batch")
            ch["origin"] = kind
            ch["batches"] = sorted({b for b in (batch_of.get(r) for r in ch.get("files") or []) if b})
            summary[kind].append(c["sheet"])
            summary["lost"] += [f"{c['sheet']}: {x}" for x in lost]
            out.append(ch)
        else:
            ch = copy.deepcopy(o)
            for k in POSITION:
                ch[k] = c.get(k)
            ch["origin"] = "kept"
            summary["kept"].append(c["sheet"])
            out.append(ch)
    for c in out:
        c.setdefault("batches", sorted({b for b in (batch_of.get(r) for r in c.get("files") or []) if b}))
    counts: dict = {}
    for c in out:
        counts[c.get("sheet")] = counts.get(c.get("sheet"), 0) + 1
    for c in out:
        if counts.get(c.get("sheet"), 0) > 1:
            c.setdefault("flags", []).append({"area": "Chapter list", "msg": f"Sheet '{c['sheet']}' is used by {counts[c['sheet']]} chapters — only one is written.", "done": False})
    new_state = {**state, "files": files, "chapters": out, "grouping": g, "overrides": overrides}
    return new_state, summary


def figures(chapters: list[dict]) -> dict:
    """Headline numbers of a chapter set (an output version), for 'what changed'."""
    return {
        "sheets": len(chapters),
        "msp": round(sum(float(c.get("msp") or 0) for c in chapters), 2),
        "figures": sum(len(c.get("art") or []) for c in chapters),
        "perms": sum(1 for c in chapters for p in c.get("perms") or [] if p.get("include")),
        "flags": sum(1 for c in chapters for f in c.get("flags") or [] if not f.get("done")),
    }
