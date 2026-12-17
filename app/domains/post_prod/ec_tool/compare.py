"""Optional QA: compare the tool's values with an expected (hand-filled) workbook."""

from __future__ import annotations

import io
import re
import warnings

CELLS = [("H1", "n", "Chapter #"), ("H2", "title", "Title"), ("H3", "author", "Author"), ("B6", "msp", "MSP"),
         ("B7", "refs", "# refs"), ("B8", "tables", "# tables"), ("B9", "boxes", "# item 1")]


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def _same(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return _s(a).lower() == _s(b).lower()


def _num(s) -> str:
    return re.sub(r"^[^0-9]*", "", _s(s))


def _credit_same(a: str, b: str) -> bool:
    f = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    a, b = f(a), f(b)
    return a == b or bool(a and b and (a in b or b in a))


def compare(chapters: list[dict], expected: bytes) -> dict:
    import openpyxl

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(io.BytesIO(expected), data_only=False)
    cells, figs, perms = [], [], []
    stats = {"expected": 0, "found": 0, "credit_match": 0, "extra": 0}
    eperm: dict[int, list[dict]] = {}
    if "Permissions Log" in wb.sheetnames:
        pl = wb["Permissions Log"]
        for r in range(7, pl.max_row + 1):
            try:
                ch = int(pl.cell(r, 2).value)
            except (TypeError, ValueError):
                continue
            eperm.setdefault(ch, []).append({"type": _s(pl.cell(r, 3).value), "num": _s(pl.cell(r, 4).value),
                                             "credit": _s(pl.cell(r, 8).value)})
    for ch in chapters:
        n = ch.get("n")
        sheet = f"Ch {n}"
        if n is None or sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        for cell, key, label in CELLS:
            ours, exp = ch.get(key), ws[cell].value
            if key == "boxes":
                ok = (not ours and exp in (None, 0)) or _same(ours, exp)
            elif key == "author":
                ok = (not ours and not exp) or (bool(ours) and _s(exp).lower().startswith(_s(ours)[:25].lower()))
            else:
                ok = (_s(ours) == "" and _s(exp) == "") or _same(ours if ours is not None else "", exp if exp is not None else "")
            cells.append({"ch": n, "cell": cell, "field": label, "ours": _s(ours), "expected": _s(exp), "ok": ok})
        exp_figs = [re.sub(r"(?i)^fig(ure)?\.?\s*", "", _s(ws.cell(r, 1).value)).replace("_", "-")
                    for r in range(26, ws.max_row + 1) if re.match(r"(?i)fig", _s(ws.cell(r, 1).value))]
        ours_figs = [a["label"] for a in ch.get("art") or []]
        figs.append({"ch": n, "ours": ours_figs, "expected": exp_figs, "ok": ours_figs == exp_figs})
        mine = [p for p in ch.get("perms") or [] if p.get("include", True)]
        for e in eperm.get(n, []):
            stats["expected"] += 1
            hit = next((p for p in mine if p["type"].lower() == e["type"].lower() and _num(p["num"]) == _num(e["num"])), None)
            state = "miss" if not hit else ("ok" if _credit_same(hit["credit"], e["credit"]) else "credit")
            stats["found"] += bool(hit)
            stats["credit_match"] += state == "ok"
            perms.append({"ch": n, "type": e["type"], "num": e["num"], "ours": hit["credit"] if hit else "",
                          "expected": e["credit"], "state": state})
        for p in mine:
            if not any(p["type"].lower() == e["type"].lower() and _num(p["num"]) == _num(e["num"]) for e in eperm.get(n, [])):
                stats["extra"] += 1
                perms.append({"ch": n, "type": p["type"], "num": p["num"], "ours": p["credit"], "expected": "", "state": "extra"})
    return {"cells": cells, "figs": figs, "perms": perms, "perm_stats": stats}
