"""Excel-style preview of the filled workbook for step 3 ("Fill template").

Read straight from the patched sheet XML (openpyxl takes ~18 s to open the 250-sheet template):
cell values and cached formula results, bold / solid fill / alignment from styles.xml, column
widths and merged ranges. Only the rows that matter are sent: each written chapter sheet's
header + art log + totals, the MS LOG header and chapter rows, the Permissions Log header and rows.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from lxml import etree

from .xlsx_patch import PERM_SHEET, Workbook, _figure_rows, col2n, q, split_ref

DATE_FMT_IDS = set(range(14, 23)) | {45, 46, 47}


def _letters(n: int) -> str:
    s = ""
    while n:
        n, m = divmod(n - 1, 26)
        s = chr(65 + m) + s
    return s


class _Styles:
    def __init__(self, wb: Workbook):
        self.xf: list[dict] = []
        raw = wb.files.get("xl/styles.xml")
        if not raw:
            return
        root = etree.fromstring(raw)
        fmts = {int(n.get("numFmtId")): n.get("formatCode") or "" for n in root.iter(q("numFmt"))}
        fonts_el, fills_el, xfs_el = root.find(q("fonts")), root.find(q("fills")), root.find(q("cellXfs"))
        bold = [f.find(q("b")) is not None and f.find(q("b")).get("val") not in ("0", "false") for f in (fonts_el if fonts_el is not None else [])]
        fills: list[str | None] = []
        for f in fills_el if fills_el is not None else []:
            p = f.find(q("patternFill"))
            fg = p.find(q("fgColor")) if p is not None else None
            rgb = fg.get("rgb") if fg is not None else None
            fills.append("#" + rgb[-6:] if p is not None and p.get("patternType") == "solid" and rgb and rgb[-6:] not in ("000000", "FFFFFF") else None)
        for x in xfs_el if xfs_el is not None else []:
            fid = int(x.get("numFmtId", "0"))
            code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", fmts.get(fid, "")).lower()
            al = x.find(q("alignment"))
            fo, fi = int(x.get("fontId", "0")), int(x.get("fillId", "0"))
            self.xf.append({
                "b": bold[fo] if fo < len(bold) else False,
                "bg": fills[fi] if fi < len(fills) else None,
                "al": al.get("horizontal") if al is not None else None,
                "date": fid in DATE_FMT_IDS or ("y" in code and "d" in code),
            })

    def get(self, s: str | None) -> dict:
        i = int(s or 0)
        return self.xf[i] if i < len(self.xf) else {}


def _shown(wb: Workbook, c, style: dict) -> str:
    v = c.find(q("v"))
    t = c.get("t")
    if t == "s" and v is not None:
        return wb.sst[int(v.text)]
    if t == "inlineStr":
        return "".join(c.find(q("is")).itertext())
    if v is None or v.text is None:
        return ""
    if t in ("e", "str"):
        return v.text
    if t == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    try:
        num = float(v.text)
    except ValueError:
        return v.text
    if style.get("date") and 1 <= num < 2958466:
        d = date(1899, 12, 30) + timedelta(days=int(num))
        return f"{d.month}/{d.day}/{d.year}"
    if num.is_integer():
        return str(int(num))
    return f"{num:.4f}".rstrip("0").rstrip(".")


def _grid(wb: Workbook, styles: _Styles, sheet: str, rows: list[int | None], maxcol: int, written: set[str]) -> dict:
    root = wb.tree(sheet)
    want = {r for r in rows if r}
    shared: dict[str, tuple[str, str]] = {}  # si → (master formula, master cell)
    for f in root.iter(q("f")):
        if f.get("t") == "shared" and f.text and f.get("si") is not None:
            shared[f.get("si")] = ("=" + f.text, f.getparent().get("r"))
    cells: dict[str, dict] = {}
    for row in root.find(q("sheetData")).iter(q("row")):
        if int(row.get("r")) not in want:
            continue
        for c in row.iter(q("c")):
            ref = c.get("r")
            col, _ = split_ref(ref)
            if col2n(col) > maxcol:
                continue
            st = styles.get(c.get("s"))
            d: dict = {}
            f = c.find(q("f"))
            if f is not None:
                if f.text:
                    d["f"] = "=" + f.text
                elif f.get("si") in shared:
                    try:
                        from openpyxl.formula.translate import Translator

                        text, origin = shared[f.get("si")]
                        d["f"] = Translator(text, origin=origin).translate_formula(ref)
                    except Exception:
                        d["f"] = "=(shared formula)"
                else:
                    d["f"] = "=(formula)"
            shown = _shown(wb, c, st)
            if shown != "" or "f" in d:
                d["v"] = shown
            if st.get("b"):
                d["b"] = 1
            if st.get("bg"):
                d["bg"] = st["bg"]
            if st.get("al") in ("center", "right"):
                d["al"] = st["al"]
            if ref in written:
                d["w"] = 1
            if "v" in d or "bg" in d:
                cells[ref] = d
    default_w = 9.0
    fmt = root.find(q("sheetFormatPr"))
    if fmt is not None and fmt.get("defaultColWidth"):
        default_w = float(fmt.get("defaultColWidth"))
    widths = [default_w] * maxcol
    cols = root.find(q("cols"))
    for cdef in cols if cols is not None else []:
        lo, hi = int(cdef.get("min")), int(cdef.get("max"))
        for i in range(lo, min(hi, maxcol) + 1):
            if cdef.get("hidden") in ("1", "true"):
                widths[i - 1] = 0.6
            elif cdef.get("width"):
                widths[i - 1] = float(cdef.get("width"))
    merged = []
    mc = root.find(q("mergeCells"))
    for m in mc if mc is not None else []:
        a = m.get("ref", "")
        if ":" not in a:
            continue
        (c1, r1), (c2, r2) = (split_ref(x) for x in a.split(":"))
        if r1 in want and col2n(c1) <= maxcol:
            merged.append(f"{c1}{r1}:{_letters(min(col2n(c2), maxcol))}{r2}")
    return {"name": sheet, "rows": rows, "cols": maxcol, "widths": [round(w * 7.2) for w in widths], "cells": cells,
            "merged": merged, "writes": len(written)}


def header_grids(template: bytes) -> dict:
    """The template's hand-filled header blocks, for the step 1 Book details live preview."""
    wb = Workbook(template)
    styles = _Styles(wb)
    out = {}
    for name, rows, cols in (("MS LOG", 11, 14), (PERM_SHEET, 6, 26)):
        if wb.has(name):
            out[name] = _grid(wb, styles, name, list(range(1, rows + 1)), cols, set())
    return out


def build_grids(wb: Workbook, chapters: list[dict], last_perm_row: int, perm_header: int) -> dict:
    written: dict[str, set[str]] = {}
    for w in wb.writes:
        if not w.get("skipped"):
            written.setdefault(w["sheet"], set()).add(w["cell"])
    styles = _Styles(wb)
    sheets = []
    ns = []
    for ch in chapters:
        n = ch.get("slot") or ch.get("n")
        name = f"Ch {n}" if n is not None else None
        if not name or not wb.has(name) or name in (s.get("template_name", s["name"]) for s in sheets):
            continue
        ns.append(n)
        first, last = _figure_rows(wb, name)
        end = min(first + max(len(ch.get("art") or []), 1) + 1, last)
        rows: list[int | None] = list(range(1, end + 1))
        if last + 1 > end + 1:
            rows.append(None)
        rows += [r for r in (last + 1, last + 2, last + 3) if r > end]  # "totals" label row + the 1/c, 2/c rows
        g = _grid(wb, styles, name, rows, 8, written.get(name, set()))
        if name in wb.renames:  # section / roll-up sheets: show the name the output file will have
            g["template_name"], g["name"] = name, wb.renames[name]
        sheets.append(g)
    if wb.has("MS LOG"):
        top = max(13, 14 + max(ns, default=0) + 2)
        # A–T: header block plus each chapter row through Total Art (Q), Estimated Page # (R), Desired (S), Comments (T)
        sheets.append(_grid(wb, styles, "MS LOG", list(range(1, top + 1)), 20, written.get("MS LOG", set())))
    sheets.append(_grid(wb, styles, PERM_SHEET, list(range(1, max(last_perm_row, perm_header) + 3)), 26,
                         written.get(PERM_SHEET, set())))
    other = [w for w in wb.writes if not w.get("skipped") and w["sheet"] not in {s.get("template_name", s["name"]) for s in sheets}]
    return {"sheets": sheets, "total": sum(len(v) for v in written.values()),
            "other": [{"sheet": w["sheet"], "cell": w["cell"], "value": w["value"]} for w in other]}
