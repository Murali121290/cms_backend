"""EC Tool cast-off: the MS LOG page estimate (R15:R264, I5, I6, I8, I11, C9, C10) worked out here with the
template's own formulas, so step 3 shows numbers before Excel recalculates the file on open.

    R{14+n} = MSP/E4 + Refs/E5 + Tables/E6 + Item 1/E8 + Item 2/E9 + Total art/E7
    I5 = R265 (sum of R)    I6 = I5 + (I5/D265)×(I4−D265)    I8 = I6 + I7    I11 = I8 − I10
    C9 = G265 (tables)      C10 = E265 (MSP)

A division by an empty / zero spec cell gives "#DIV/0!", exactly where Excel would show it. Total art counts only
figures with an art type (the template's art columns); untyped images add nothing — a second estimate that
counts every image is returned as information. No template I/O here.
"""

from __future__ import annotations

import math
import re

# Instructions tab, "first edition and no design yet": the low end of each range is applied (decision 16-Dec-2026)
TRIM_ESTIMATES = {
    "8 3/8 X 10 7/8": {"msp_pp": 3, "refs_pp": 50, "tables_pp": 2, "figs_pp": 2,
                       "text": "3–3.75 MSP · 50–60 refs · 2–3 tables · 2–6 images per printed page"},
    "7 X 10": {"msp_pp": 2, "refs_pp": 35, "tables_pp": 2, "figs_pp": 2,
               "text": "2 MSP · 35 refs · 2 tables · 2–3 images per printed page"},
    "6 X 9": {"msp_pp": 2, "refs_pp": 25, "tables_pp": 2, "figs_pp": 2, "text": "2 MSP · 25 refs · 2 tables · 2 images per printed page"},
    "5 X 8": {"msp_pp": 1.5, "refs_pp": 25, "tables_pp": 1, "figs_pp": 1,
              "text": "1.5–2 MSP · 25 refs · 1–2 tables · 1–2 images per printed page"},
    "4.25 X 7.125": {"msp_pp": 1, "refs_pp": 20, "tables_pp": 1, "figs_pp": 1,
                     "text": "1–1.5 MSP · 20 refs · 1 table · 1 image per printed page"},
}
SPEC_KEYS = ["msp_pp", "refs_pp", "tables_pp", "figs_pp", "item1_pp", "item2_pp", "chapters", "fm", "budget"]
UNDER_SHARE = 0.10  # "significantly under budget" = more than 10% under (decision 16-Dec-2026)
DIV0 = "#DIV/0!"


def images(label: str) -> int:
    """Images in one art-log figure: multipart figures count each panel ('8.1 A-D' = 4)."""
    m = re.search(r"\b([A-Z])\s*[-–]\s*([A-Z])\b", label or "")
    return ord(m[2]) - ord(m[1]) + 1 if m and m[2] >= m[1] else 1


def _num(v) -> float | None:
    try:
        x = float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _div(a: float, b: float | None) -> float:
    """Excel division: an empty cell is 0; a zero divisor is #DIV/0! (NaN here) unless the numerator is also blank-0
    — Excel still raises #DIV/0! then, so NaN either way."""
    return a / b if b else math.nan


def fmt(x: float) -> str | float:
    return round(x, 2) if math.isfinite(x) else DIV0


def chapter_rows(chapters: list[dict]) -> list[dict]:
    rows = []
    for c in chapters:
        if c.get("n") is None:
            continue
        art = c.get("art") or []
        rows.append({
            "n": c["n"], "title": c.get("title") or "",
            "msp": _num(c.get("msp")) or 0, "refs": _num(c.get("refs")) or 0, "tables": _num(c.get("tables")) or 0,
            "item1": _num(c.get("boxes")) or 0, "item2": _num(c.get("item2")) or 0,
            "figs": len(art),
            "images": sum(images(a.get("label", "")) for a in art),
            "typed": sum(images(a.get("label", "")) for a in art if a.get("type")),
        })
    rows.sort(key=lambda r: r["n"])
    return rows


def castoff(chapters: list[dict], book: dict | None = None) -> dict:
    """The cast-off block for step 3: per-chapter R, the I5–I11 summary, status and the calc cells for the preview."""
    book = book or {}
    s = {k: _num(book.get(k)) for k in SPEC_KEYS}
    e4, e5, e6, e7, e8, e9 = (s[k] for k in ("msp_pp", "refs_pp", "tables_pp", "figs_pp", "item1_pp", "item2_pp"))
    rows = chapter_rows(chapters)

    def base(r):
        return _div(r["msp"], e4) + _div(r["refs"], e5) + _div(r["tables"], e6) + _div(r["item1"], e8) + _div(r["item2"], e9)

    for r in rows:
        r["R"] = base(r) + _div(r["typed"], e7)
        r["R_all"] = base(r) + _div(r["images"], e7)

    logged = len(rows)
    i4, i7, i10 = s["chapters"] or 0, s["fm"] or 0, s["budget"] or 0

    def pages(key):
        i5 = sum(r[key] for r in rows)
        i6 = i5 + _div(i5, logged) * (i4 - logged)
        i8 = i6 + i7
        return {"I5": i5, "I6": i6, "I8": i8, "I11": i8 - i10}

    x, a = pages("R"), pages("R_all")
    if not math.isfinite(x["I11"]):
        status = "error"
    elif x["I11"] > 0:
        status = "over"
    elif i10 and x["I11"] < -UNDER_SHARE * i10:
        status = "under"
    else:
        status = "within"

    totals = {k: sum(r[k] for r in rows) for k in ("msp", "refs", "tables", "item1", "item2", "figs", "images", "typed")}
    calc = {}
    for r in rows:
        calc[f"Q{14 + r['n']}"] = r["typed"]
        calc[f"R{14 + r['n']}"] = fmt(r["R"])
    calc.update({"I5": fmt(x["I5"]), "I6": fmt(x["I6"]), "I8": fmt(x["I8"]), "I11": fmt(x["I11"]),
                 "C9": totals["tables"], "C10": totals["msp"]})
    trim = (book.get("trim") or "").strip()
    return {
        "spec": {k: s[k] for k in SPEC_KEYS} | {"trim": trim},
        "logged": logged,
        "rows": [r | {"R": fmt(r["R"]), "R_all": fmt(r["R_all"])} for r in rows],
        "totals": totals,
        "pages": {k: fmt(v) for k, v in x.items()},
        "pages_all_images": {k: fmt(v) for k, v in a.items()},
        "untyped": totals["images"] - totals["typed"],
        "status": status,
        "under_share": UNDER_SHARE,
        "estimate": TRIM_ESTIMATES.get(trim),
        "calc": {"MS LOG": calc},
    }
