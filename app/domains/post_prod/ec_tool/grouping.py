"""Files → sheets (12-book test, Dec 2026).

The tool reads one Word file at a time; a book's log has one sheet per chapter. The manual logs showed
three layouts:

* **chapters** (most books): one sheet per chapter, "Ch 1" …;
* **sections** (Restrepo, Sweitzer): files numbered 1.1, 2.27, 8.7 … — one sheet per section, named as in
  the manual ("1.1 Mental status exam"), H1 = "1.1";
* **roll-up** (Gomella): many topic files in "Section I … VI" folders — one sheet per folder ("Sec I"),
  counts added up.

Besides the chapter manuscript a folder can hold companion files (a figures doc, a references or tables
file) and book-level files (front matter, glossary, appendix, author notes). ``group`` gives each file a
role and a sheet, ``merge`` joins a sheet's files into one chapter record for the workbook.

The template has sheets "Ch 1" … "Ch 250", linked from MS LOG by formula. A chapter keeps its number as
its slot (Ch 7 → slot 7). Sections and roll-up sheets take slots 1, 2, 3 … in order and the slot sheet is
renamed (xlsx_patch.rename_sheets), as the manual logs do.
"""

from __future__ import annotations

import copy
import re

from .msp import add_raw

SHEET_MAX = 31
SEC_ID = re.compile(r"^(?:ch(?:apter)?\.?\s*|sec(?:tion)?\.?\s*)?(\d{1,2}(?:\.\d{1,2}){1,2})(?=$|[\s_\-.(),])", re.I)
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
SEC_FOLDER = re.compile(r"(?i)^sec(?:tion)?\.?\s*([IVX]{1,4}|\d{1,2})(?![A-Za-z0-9])")  # "Section 1_coded", "Section II Final"
ROLE_RULES = [  # (role, file-name pattern) — first match wins
    ("front", re.compile(r"(?i)\bfront[\s_-]*matter\b|^fm\b|\bfm[\s_-]|\bpreface\b|\bcontributors?\b|\bdedication\b|\btitle[\s_-]*page\b|"
                         r"\btable[\s_-]*of[\s_-]*contents\b|^toc\b|\bforeword\b|\backnowledg")),
    ("glossary", re.compile(r"(?i)\bglossary\b")),
    ("appendix", re.compile(r"(?i)\bappendi(?:x|ces)\b")),
    ("index", re.compile(r"(?i)^index\b|\bbook[\s_-]*index\b")),
    ("notes", re.compile(r"(?i)\bauthor[\s_-]*(?:notes?|queries|query)\b|\bqueries\b|\bresponse\b|\bnotes?[\s_-]*to\b|\bcover[\s_-]*letter\b|"
                         r"\btransmittal\b|\bchecklist\b")),
    ("figures", re.compile(r"(?i)\bfig(?:ure)?s?\b|(?:^|[\s_-])art(?:work)?(?:$|[\s_-])|\blegends?\b|\bimages?\b|\bphotos?\b")),
    ("references", re.compile(r"(?i)\breferences?\b|\bbibliograph|(?:^|[\s_-])refs?(?:$|[\s_-])")),
    ("tables", re.compile(r"(?i)(?:^|[\s_-])tables?(?:$|[\s_-])")),
]
CH_NAME = re.compile(r"(?i)(?:^|[\s_\-])(?:ch(?:apter)?|chap)[\s_\-.]*0*(\d{1,3})(?![\d.])")
ROLE_LABEL = {"chapter": "Chapter", "topic": "Topic", "figures": "Figures doc", "references": "References", "tables": "Tables",
              "front": "Front matter", "glossary": "Glossary", "appendix": "Appendix", "index": "Index", "notes": "Notes", "skip": "Skip"}
LOGGED_ROLES = {"chapter", "topic", "figures", "references", "tables", "glossary", "appendix"}
OWN_SHEET = {"glossary", "appendix"}  # a sheet of their own, after the chapters


def _parts(rel: str) -> list[str]:
    return [x for x in re.split(r"[\\/]+", rel or "") if x]


def _stem(rel: str) -> str:
    name = _parts(rel)[-1] if _parts(rel) else ""
    return re.sub(r"\.(?:docx?|rtf)$", "", name, flags=re.I)


def section_id(rel: str, sid: str | None = None) -> str | None:
    """'1.1' / '8.7' / '9.1.3' from the file name, its folders, or the <SUB-CT> line (sid)."""
    parts = _parts(rel)
    for s in [_stem(rel)] + parts[-2::-1]:
        m = SEC_ID.match(s.strip())
        if m:
            return m.group(1)
    return sid


def _id_key(x: str) -> tuple:
    return tuple(int(v) for v in re.findall(r"\d+", x)) or (9999,)


def sec_folder(rel: str) -> tuple[str, int] | None:
    """('Sec II', 2) for a file under a 'Section II …' folder."""
    for p in _parts(rel)[:-1]:
        m = SEC_FOLDER.match(p)
        if m:
            v = m.group(1).upper()
            num = ROMAN.get(v) or (int(v) if v.isdigit() else 99)
            roman = next((k for k, n in ROMAN.items() if n == num), v)
            return f"Sec {roman}", num
    return None


def role_of(rel: str) -> tuple[str, str]:
    stem = _stem(rel)
    for role, pat in ROLE_RULES:
        if pat.search(stem):
            return role, f"“{pat.search(stem).group(0).strip(' _-')}” in the file name"
    return "chapter", "chapter manuscript"


def detect_structure(files: list[dict]) -> tuple[str, str]:
    """('ch' | 'sec' | 'roll', why) from the upload's file and folder names."""
    rels = [f.get("rel") or f.get("file") or "" for f in files]
    if not rels:
        return "ch", "no files"
    in_sec = [r for r in rels if sec_folder(r)]
    folders = {sec_folder(r)[0] for r in in_sec}
    if len(in_sec) >= 0.6 * len(rels) and len(folders) >= 2 and len(in_sec) >= 2 * len(folders):
        return "roll", f"{len(in_sec)} files in {len(folders)} “Section …” folders: rolled up, one sheet per folder"
    chap = [f for f, r in zip(files, rels) if role_of(r)[0] == "chapter"]
    with_id = [f for f in chap if section_id(f.get("rel") or f.get("file") or "", f.get("sid"))]
    if chap and len(with_id) >= max(2, 0.6 * len(chap)):
        return "sec", f"{len(with_id)} of {len(chap)} chapter files are numbered as sections (1.1, 8.7 …): one sheet per section"
    return "ch", "chapter numbers: one sheet per chapter"


def _clean_sheet(name: str) -> str:
    name = re.sub(r"[\[\]:*?/\\']", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name[:SHEET_MAX].rstrip()


def group(files: list[dict], structure: str | None = None, overrides: dict | None = None) -> dict:
    """{structure, why, rows}: one row per file — {rel, file, role, role_label, why, key, sheet, logged}.

    overrides: {rel: {"role": …, "sheet": …}} from the step 1 table.
    """
    auto, why = detect_structure(files)
    structure = structure if structure in ("ch", "sec", "roll") else auto
    if structure != auto:
        why = {"ch": "chapters (chosen)", "sec": "sections, one sheet each (chosen)", "roll": "topic files rolled up by folder (chosen)"}[structure]
    overrides = overrides or {}
    rows = []
    for f in files:
        rel = f.get("rel") or f.get("file") or ""
        role, rwhy = role_of(rel)
        if structure == "roll" and role in ("chapter", "figures", "references", "tables", "index"):
            role, rwhy = "topic", "topic file in a section folder"
        key, sheet = None, None
        if structure == "roll":
            sf = sec_folder(rel)
            if sf:
                key, sheet = f"roll:{sf[1]:03d}", sf[0]
                rwhy += f"; folder → {sf[0]}"
            else:
                top = _parts(rel)[0] if len(_parts(rel)) > 1 else _stem(rel)
                key, sheet = f"roll:{top.lower()}", _clean_sheet(top)
        elif structure == "sec":
            sid = section_id(rel, f.get("sid"))
            if sid:
                key = f"sec:{sid}"
                sheet = sid
                rwhy += f"; section {sid}"
        else:
            n = f.get("n")
            if n is None and role != "chapter":
                # Barnum 'Chapter 10/ch_10_art_ms_1 revised.rtf': no chapter number inside — take it from the name / folder
                for part in reversed(_parts(rel)):
                    mm = CH_NAME.search(part)
                    if mm:
                        n = int(mm.group(1))
                        rwhy += f"; chapter {n} from “{part}”"
                        break
            if n is not None:
                key, sheet = f"ch:{int(n):04d}", f"Ch {n}"
        if role in OWN_SHEET:
            key, sheet = f"own:{_stem(rel).lower()}", _clean_sheet(_stem(rel).title() if _stem(rel).islower() else _stem(rel))
        o = overrides.get(rel) or {}
        if o.get("role") in ROLE_LABEL:
            role, rwhy = o["role"], "changed by you"
        if o.get("sheet"):
            sheet, rwhy = _clean_sheet(str(o["sheet"])), "changed by you"
            m = re.match(r"(?i)^ch\s*(\d{1,3})$", sheet)
            key = f"ch:{int(m.group(1)):04d}" if m else f"user:{sheet.lower()}"
        logged = role in LOGGED_ROLES and key is not None
        if role in LOGGED_ROLES and key is None:
            rwhy += "; no chapter / section number — choose the sheet"
        rows.append({"rel": rel, "file": f.get("file"), "role": role, "role_label": ROLE_LABEL[role], "why": rwhy, "key": key,
                     "sheet": sheet, "logged": logged, "words": f.get("words") or 0, "converted": bool(f.get("converted"))})
    return {"structure": structure, "auto": auto, "why": why, "rows": rows}


def _num_key(x: str):
    return [(int(a) if a.isdigit() else -1, b) for a, b in re.findall(r"(\d*)([^\d.\-]*)", x or "") if a or b]


def sheet_title(title: str) -> str:
    """'NEUROPSYCHIATRIC TESTING' → 'Neuropsychiatric testing' for a sheet name (as the manual logs write them)."""
    t = re.sub(r"\s+", " ", title or "").strip()
    letters = re.sub(r"[^A-Za-z]", "", t)
    if letters and letters.isupper():
        t = t[:1] + t[1:].lower()
        t = re.sub(r"\b(Adhd|Ptsd|Ocd|Eeg|Ecg|Ekg|Mri|Ct|Pet|Hiv|Aids|Copd|Icu|Dsm|Ect|Tms|Ssri|Snri|Maoi)\b", lambda m: m.group(1).upper(), t, flags=re.I)
    return t


def _renumber_figures(c: dict, n: int) -> None:
    """Schocken Ch 19: every figure numbered 16.x (copied from another chapter) — the manual log uses 19.x."""
    labels = [a.get("label") or "" for a in c.get("art") or []]
    heads = {re.split(r"[.\-–]", x)[0] for x in labels}
    if len(labels) < 3 or len(heads) != 1 or heads == {str(n)} or not all(re.match(r"\d+[.\-–]\d", x) for x in labels):
        return
    old = heads.pop()
    ren = lambda s: re.sub(rf"^{old}(?=[.\-–])", str(n), str(s or ""))
    for a in c["art"]:
        a["label"] = ren(a["label"])
    c["figs"] = [ren(x) for x in c.get("figs") or []]
    for p in c.get("perms") or []:
        if p.get("type") == "Figure":
            p["num"] = ren(p["num"])
    c.setdefault("flags", []).append({"area": "Art", "msg": f"All figures are numbered {old}.x in chapter {n} — logged as {n}.x; "
                                      "fix the numbering in the file", "done": False})


def section_numbers(c: dict, sid: str) -> None:
    """Section books (Sweitzer 8.7, Restrepo 1.2): numbers with three levels.

    - Every figure (or every table) numbered from one other section of the same chapter ('Figure 8.4-1' in section 8.7,
      'Table 7.4-1' in 7.5) — the manual log renumbers it to the section: 8.7-1.
    - Unnumbered figures get the section in front: 'UnFig 1.1' (chapter 1, first) → 'UnFig 1.2.1' (section 1.2, first).
    """
    major = sid.split(".")[0]
    pre = lambda s: (re.match(r"^(\d+\.\d+)[.\-–]\d", str(s or "")) or [None, None])[1]
    flags = c.setdefault("flags", [])
    figs = [a for a in c.get("art") or [] if (a.get("kind") or "Figure") == "Figure"]
    heads = {pre(a.get("label")) for a in figs}
    if figs and len(heads) == 1 and None not in heads and heads != {sid} and next(iter(heads)).split(".")[0] == major:
        old = heads.pop()
        ren = lambda s: re.sub(rf"^{re.escape(old)}(?=[.\-–])", sid, str(s or ""))
        for a in figs:
            a["label"], a["num"] = ren(a.get("label")), ren(a.get("num"))
        c["figs"] = [ren(x) for x in c.get("figs") or []]
        for p in c.get("perms") or []:
            if p.get("type") == "Figure":
                p["num"] = ren(p["num"])
        flags.append({"area": "Art", "msg": f"Figures are numbered {old}-x in section {sid} — logged as {sid}-x; fix the numbering in the file",
                      "done": False})
    tabs = [p for p in c.get("perms") or [] if p.get("type") == "Table" and pre(p.get("num"))]
    items = ((c.get("ev") or {}).get("B8") or {}).get("items") or []
    theads = {pre(x) for x in items if pre(x)} | {pre(p["num"]) for p in tabs}
    if len(theads) == 1 and theads != {sid} and next(iter(theads)).split(".")[0] == major:
        old = theads.pop()
        ren = lambda s: re.sub(rf"^{re.escape(old)}(?=[.\-–])", sid, str(s or ""))
        for p in tabs:
            p["num"] = ren(p["num"])
        if items:
            c["ev"]["B8"]["items"] = [ren(x) for x in items]
        flags.append({"area": "Tables", "msg": f"Tables are numbered {old}-x in section {sid} — logged as {sid}-x; fix the numbering in the file",
                      "done": False})
    chap = str(c.get("n")) if c.get("n") is not None else "0"
    unf = lambda s: re.sub(rf"^(?:{re.escape(chap)}|0)\.(\d+)$", rf"{sid}.\1", str(s or ""))
    for a in c.get("art") or []:
        if a.get("kind") == "UnFig" and not str(a.get("num") or "").startswith(sid + "."):
            a["num"] = a["label"] = unf(a.get("num"))
    for p in c.get("perms") or []:
        mm = re.match(r"^(UnFig)\s+(\S+)$", str(p.get("num") or ""))
        if mm and not mm.group(2).startswith(sid + "."):
            p["num"] = f"UnFig {unf(mm.group(2))}"


def merge(files: list[dict], grouping: dict, naming: str = "id_title") -> list[dict]:
    """One chapter record per sheet, in sheet order, with slot (template 'Ch k'), id (H1) and sheet_name.

    naming (section books): 'id_title' → '1.1 Mental status exam' (Restrepo log), 'id' → '4.3' (Sweitzer log).
    """
    by_rel = {(f.get("rel") or f.get("file")): f for f in files}
    groups: dict[str, list[tuple[dict, dict]]] = {}
    for row in grouping["rows"]:
        if row["logged"]:
            groups.setdefault(row["key"], []).append((row, by_rel[row["rel"]]))
    structure = grouping["structure"]
    out = []
    for key, members in groups.items():
        mains = [f for r, f in members if r["role"] in ("chapter", "topic")]
        prim = max(mains or [f for _, f in members], key=lambda f: f.get("words") or 0)
        ch = copy.deepcopy(prim)
        ch["files"] = [r["rel"] for r, _ in members]
        ch["flags"] = list(ch.get("flags") or [])
        others = [(r, f) for r, f in members if f is not prim]
        if structure == "roll" or len(mains) > 1 and structure != "ch":
            # topic files of one section: everything adds up
            for _, f in others:
                for k in ("msp", "words", "refs", "tables", "boxes"):
                    ch[k] = (ch.get(k) or 0) + (f.get(k) or 0)
                ch["msp_raw"] = add_raw(ch.get("msp_raw"), f.get("msp_raw"))
                ch["art"] = (ch.get("art") or []) + copy.deepcopy(f.get("art") or [])
                ch["figs"] = (ch.get("figs") or []) + list(f.get("figs") or [])
                ch["perms"] = (ch.get("perms") or []) + copy.deepcopy(f.get("perms") or [])
                ch["notes"] = (ch.get("notes") or []) + copy.deepcopy(f.get("notes") or [])
                ch["flags"] += [{**x, "msg": f"[{f.get('file')}] {x['msg']}"} for x in f.get("flags") or []]
            if others:
                ch["flags"].append({"area": "Chapter list", "msg": f"{len(members)} files added together into this sheet", "done": True})
        else:
            dup = [f for r, f in others if r["role"] == "chapter"]
            for f in dup:
                ch["flags"].append({"area": "Chapter list", "msg": f"Another chapter file for this sheet ({f.get('file')}) was not used — "
                                    "the longer file is used; change its role if that is wrong", "done": False})
            for r, f in others:
                if r["role"] == "references":
                    ch["refs"] = (ch.get("refs") or 0) + (f.get("refs") or 0)
                elif r["role"] == "tables":
                    ch["tables"] = (ch.get("tables") or 0) + (f.get("tables") or 0)
                if r["role"] in ("figures", "references", "tables"):
                    have_art = {re.sub(r"[\s\-–]", ".", (a.get("label") or "").split()[0]) for a in ch.get("art") or [] if a.get("label")}
                    for a in f.get("art") or []:
                        if a.get("label") and re.sub(r"[\s\-–]", ".", a["label"].split()[0]) not in have_art:
                            ch.setdefault("art", []).append(copy.deepcopy(a))
                            ch.setdefault("figs", []).append(a["label"].split()[0])
                    have_p = {(p["type"], re.sub(r"[\-–]", ".", str(p["num"]))) for p in ch.get("perms") or []}
                    for p in f.get("perms") or []:
                        if (p["type"], re.sub(r"[\-–]", ".", str(p["num"]))) not in have_p:
                            ch.setdefault("perms", []).append({**copy.deepcopy(p), "src": f"{p.get('src')} ({f.get('file')})"})
                    ch["notes"] = (ch.get("notes") or []) + copy.deepcopy(f.get("notes") or [])
                    ch["flags"].append({"area": "Chapter list", "msg": f"{ROLE_LABEL[r['role']]} file {f.get('file')} merged into this sheet", "done": True})
        if structure == "sec" and not ch.get("title"):  # '1.2 NEUROPSYCHIATRIC TESTING_Merideth srb.docx'
            t = re.sub(r"^(?:ch(?:apter)?\.?\s*)?\d{1,2}(?:\.\d{1,2}){1,2}\s*[-–_.]*\s*", "", _stem(prim.get("rel") or ""), flags=re.I)
            t = re.split(r"_", t)[0]
            t = re.sub(r"(?i)\b(?:final|done|edits?|clean|revised|reviewed|draft|copy|v\d+|\d+)\b", " ", t)
            t = re.sub(r"\s+", " ", t).strip(" -–_.,")
            if len(re.sub(r"[^A-Za-z]", "", t)) >= 3:
                ch["title"] = t
                ch["flags"].append({"area": "Chapter list", "msg": f"Title taken from the file name: “{t}” — confirm", "done": False})
        ch["_key"] = key
        ch["_sheet"] = members[0][0]["sheet"]
        out.append(ch)

    # slots and names
    def order(c):
        k = c["_key"]
        kind, _, v = k.partition(":")
        rank = {"ch": 0, "sec": 0, "roll": 0, "user": 1, "own": 2}.get(kind, 3)
        return (rank, _id_key(v) if kind in ("ch", "sec", "roll") else (), v)

    out.sort(key=order)
    used = {int(c["_key"][3:]) for c in out if c["_key"].startswith("ch:")}
    nxt = max(used) + 1 if used else 1  # glossary / appendix sheets come after the last chapter
    for c in out:
        kind, _, v = c["_key"].partition(":")
        if kind == "ch":
            c["slot"] = int(v)
            c["id"] = int(v)
            c["n"] = int(v)
            c["sheet_name"] = f"Ch {int(v)}"
            _renumber_figures(c, int(v))
        else:
            while nxt in used:
                nxt += 1
            c["slot"] = nxt
            used.add(nxt)
            nxt += 1
            if kind == "sec":
                c["id"] = v
                section_numbers(c, v)
                for p in c.get("perms") or []:
                    if p.get("unnum"):
                        p["num"] = f"Unnum table {v}.{p['unnum']}"
                c["sheet_name"] = _clean_sheet(f"{v} {sheet_title(c['title'])}") if c.get("title") and naming != "id" else v
            else:
                c["id"] = c["_sheet"]
                c["sheet_name"] = c["_sheet"]
            c["n"] = c["slot"]
        c["sheet"] = c["sheet_name"]
        c.pop("_key", None)
        c.pop("_sheet", None)
    return out
