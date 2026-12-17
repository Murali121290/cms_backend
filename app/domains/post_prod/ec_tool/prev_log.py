"""Previous edition's Manuscript & Art Log → pickup suggestions for column H (12-book test, Dec 2026).

The manual logs write H as "Pick up from Hall 9781496329936 ch 01 -Figure 1.1 (A-D)": author, the
previous edition's ISBN, its chapter and its art-log label. The tool reads the previous log (ISBN and
author from the Permissions Log header, art rows from each chapter sheet, captions from the Permissions
Log) and suggests that text for each figure:

* same chapter and figure number (the legend/caption, when both are known, must not disagree);
* else a figure of the same chapter whose legend reads the same (a renumbered figure).

Suggestions are never written by themselves: the coordinator accepts them in step 2.
"""

from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from pathlib import Path

from .xlsx_patch import PERM_SHEET, Workbook, q, split_ref

DEFAULT_PATTERN = "Pick up from {author} {isbn} ch {ch:02} -{label}"
SHARE_ROOTS_ENV = "EC_TOOL_SHARE_ROOTS"  # folders the server may read a previous log from, e.g. "/mnt/production"
MAX_BYTES = 60 * 1024 * 1024


class PrevLogError(ValueError):
    pass


def share_roots() -> list[Path]:
    return [Path(p).resolve() for p in re.split(r"[;,]", os.environ.get(SHARE_ROOTS_ENV, "")) if p.strip()]


def read_path(path: str) -> bytes:
    """Bytes of a previous log given as a path — only inside the configured shared folders."""
    roots = share_roots()
    if not roots:
        raise PrevLogError("Reading a path is not set up on this server — choose the file instead.")
    p = Path(path.strip().strip('"')).expanduser()
    try:
        rp = p.resolve(strict=True)
    except (OSError, RuntimeError):
        raise PrevLogError("That path cannot be found on the server. A path on your own PC (C:\\…) cannot be read — choose the file instead.")
    if not any(rp == r or r in rp.parents for r in roots):
        raise PrevLogError("That path is outside the shared folders the server may read — choose the file instead.")
    if rp.suffix.lower() not in (".xlsx", ".xlsm") or not rp.is_file():
        raise PrevLogError("Give the path of an .xlsx / .xlsm log.")
    if rp.stat().st_size > MAX_BYTES:
        raise PrevLogError("That file is larger than 60 MB.")
    return rp.read_bytes()


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _fig_key(label: str) -> str:
    m = re.search(r"\d+(?:\s*[.\-–]\s*\d+)+", label or "")
    return re.sub(r"\s+", "", m.group(0)).replace("-", ".").replace("–", ".") if m else ""


def _surname(author: str) -> str:
    a = re.split(r",|;|\band\b|&", _norm(author))[0].strip()
    a = re.sub(r"(?i)\b(?:md|phd|do|rn|dr\.?|prof\.?)\b\.?", "", a).strip(" ,.")
    return a.split()[-1] if a.split() else ""


def _values(wb: Workbook, sheet: str, cols: str | None = None, max_row: int | None = None) -> dict[str, str]:
    """{'A26': 'Figure 1.1', …} for one sheet in a single pass (cell-by-cell lookups take minutes on 250 sheets)."""
    out: dict[str, str] = {}
    sd = wb.tree(sheet).find(q("sheetData"))
    for row in sd.iter(q("row")):
        if max_row and int(row.get("r")) > max_row:
            break
        for c in row.iter(q("c")):
            ref = c.get("r")
            col, _ = split_ref(ref)
            if cols and col not in cols or c.find(q("f")) is not None:
                continue
            v = c.find(q("v"))
            if c.get("t") == "s" and v is not None:
                val = wb.sst[int(v.text)]
            elif c.get("t") == "inlineStr":
                val = "".join(c.find(q("is")).itertext())
            else:
                val = v.text if v is not None else None
            if val not in (None, ""):
                out[ref] = _norm(val)
    return out


ISBN = re.compile(r"\b97[89][\d\- ]{10,16}\b")


def read_log(data: bytes, filename: str = "") -> dict:
    """{title, isbn, author, chapters: {'7': [{label, key, legend}]}, n_art, n_perm}."""
    try:
        wb = Workbook(data)
    except Exception as exc:
        raise PrevLogError(f"Not a readable Excel log: {exc}")
    perm = _values(wb, PERM_SHEET) if wb.has(PERM_SHEET) else {}
    ms = _values(wb, "MS LOG", max_row=12) if wb.has("MS LOG") else {}
    get = lambda s, c: (perm if s == PERM_SHEET else ms).get(c, "")  # noqa: E731
    head = " ".join(v for k, v in perm.items() if split_ref(k)[1] <= 5) + " " + " ".join(ms.values()) + " " + filename
    isbn = re.sub(r"[^0-9Xx]", "", get(PERM_SHEET, "L3")) or re.sub(r"[^0-9]", "", (ISBN.search(head) or [""])[0])
    author = get(PERM_SHEET, "F3") or get("MS LOG", "B5")
    title = get("MS LOG", "B3") or get(PERM_SHEET, "F4")
    # captions by (chapter, number) from the Permissions Log: the legend text for renumbered figures
    caps: dict[tuple[str, str], str] = {}
    n_perm = 0
    rows_ = sorted({split_ref(k)[1] for k in perm if split_ref(k)[1] >= 7})
    for r in rows_:
        ch, num, cap = get(PERM_SHEET, f"B{r}"), get(PERM_SHEET, f"D{r}"), get(PERM_SHEET, f"G{r}")
        if ch and num:
            n_perm += 1
            caps.setdefault((re.sub(r"\.0$", "", ch), _fig_key(num)), cap)
    chapters: dict[str, list[dict]] = {}
    n_art = 0
    for sheet in wb.sheet_path:
        if sheet in ("MS LOG", "Instructions", "Look Up", PERM_SHEET, "Ranges"):
            continue
        vals = _values(wb, sheet, cols="AH")
        cid = re.sub(r"\.0$", "", vals.get("H1", ""))
        if not cid:
            continue
        a_rows = sorted((split_ref(k)[1], v) for k, v in vals.items() if split_ref(k)[0] == "A")
        header = next((r for r, v in a_rows if re.sub(r"\s", "", v.lower()) == "figure#"), 25)
        rows = []
        for r, label in a_rows:
            if r <= header:
                continue
            if label.lower().startswith("totals"):
                break
            key = _fig_key(label)
            if key:
                rows.append({"label": label, "key": key, "legend": caps.get((cid, key), "")})
        if rows:
            chapters[cid] = rows
            n_art += len(rows)
    if not chapters:
        raise PrevLogError("No chapter sheets with art-log rows were found in that file — is it a Manuscript & Art Log?")
    return {"title": title, "isbn": isbn, "author": author, "surname": _surname(author), "chapters": chapters,
            "n_art": n_art, "n_perm": n_perm, "n_chapters": len(chapters)}


def _sim(a: str, b: str) -> float:
    a, b = re.sub(r"[^a-z0-9 ]", "", (a or "").lower()), re.sub(r"[^a-z0-9 ]", "", (b or "").lower())
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a[:300], b[:300]).ratio()


def pickup_text(pattern: str, prev: dict, ch: str, label: str) -> str:
    try:
        chn = int(float(ch))
    except ValueError:
        chn = None
    out = (pattern or DEFAULT_PATTERN)
    out = re.sub(r"\{ch:02\}", f"{chn:02d}" if chn is not None else str(ch), out)
    return (out.replace("{ch}", str(chn if chn is not None else ch)).replace("{author}", prev.get("surname") or prev.get("author") or "")
            .replace("{isbn}", prev.get("isbn") or "").replace("{label}", label).replace("{title}", prev.get("title") or "")).strip()


def suggest(chapters: list[dict], prev: dict, pattern: str = DEFAULT_PATTERN, strong: float = 0.8) -> dict:
    """{suggestions: [{slot, label, text, from, score, why, strong}], unmatched_prev: {ch: [labels]}}."""
    out, used = [], set()
    for c in chapters:
        cid = str(c.get("id", c.get("n")))
        old = prev["chapters"].get(cid) or prev["chapters"].get(re.sub(r"^Ch\s*", "", str(c.get("sheet_name") or "")))
        if not old:
            continue
        by_key = {o["key"]: o for o in old}
        for a in c.get("art") or []:
            key = _fig_key(a.get("label", ""))
            legend = a.get("legend") or ""
            same = by_key.get(key)
            best = max(old, key=lambda o: _sim(legend, o["legend"])) if legend and any(o["legend"] for o in old) else None
            best_s = _sim(legend, best["legend"]) if best else 0.0
            pick, score, why = None, 0.0, ""
            if same is not None:
                s = _sim(legend, same["legend"]) if legend and same["legend"] else None
                if best is not None and best is not same and best_s >= 0.85 and (s is None or best_s - s > 0.2):
                    pick, score, why = best, best_s, f"renumbered: old {best['label']}, legend {best_s:.0%} alike"
                elif s is None:
                    pick, score, why = same, 0.8, "same chapter and figure number (no legend to compare)"
                elif s >= 0.5:
                    pick, score, why = same, max(0.8, s), f"same number, legend {s:.0%} alike"
                else:
                    pick, score, why = same, s, f"same number but the legend differs ({s:.0%} alike) — check"
            elif best is not None and best_s >= 0.85:
                pick, score, why = best, best_s, f"renumbered: old {best['label']}, legend {best_s:.0%} alike"
            if pick is None:
                continue
            used.add((cid, pick["key"]))
            out.append({"slot": c.get("slot") or c.get("n"), "sheet": c.get("sheet_name") or c.get("sheet"), "label": a.get("label"), "prev_ch": cid,
                        "text": pickup_text(pattern, prev, cid, pick["label"]), "from": pick["label"], "score": round(score, 2),
                        "why": why, "strong": score >= strong})
    unmatched = {cid: [o["label"] for o in rows if (cid, o["key"]) not in used]
                 for cid, rows in prev["chapters"].items()
                 if any(str(c.get("id", c.get("n"))) == cid for c in chapters)}
    return {"suggestions": out, "unmatched_prev": {k: v for k, v in unmatched.items() if v}}
