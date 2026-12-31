"""Fill the WK Manuscript / Art / Permissions Log template by patching the sheet XML.

openpyxl is not used to save: it drops the template's x14 data validations (the Status and
Item type dropdowns), external links and custom XML. Here only the cells we write change; each
cell keeps its style, formula cells are never touched, calcChain.xml is removed and the
workbook is set to recalculate fully when it is opened.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

from lxml import etree

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
ART_COLUMNS = {"1/c": "B", "2/c": "C", "4/c": "D", "BW": "E", "CP": "F"}
PERM_SHEET = "Permissions Log"
LOOKUP_SHEET = "Look Up"
ITEM_TYPE_RANGE_OLD = "'Look Up'!$A$5:$A$10"
ITEM_TYPE_RANGE_NEW = "'Look Up'!$A$5:$A$11"

# Book details typed in step 1 → the template's hand-filled header cells (WK layout, as in the final logs)
HEADER_CELLS: dict[str, dict[str, str]] = {
    "MS LOG": {
        "updated": "D1", "title": "B3", "editor": "B5", "trim": "B7",
        "msp_pp": "E4", "refs_pp": "E5", "tables_pp": "E6", "figs_pp": "E7", "item1_pp": "E8", "item2_pp": "E9",
        "chapters": "I4", "fm": "I7", "budget": "I10",
    },
    "Permissions Log": {
        "division": "H1", "perm_updated": "L1", "restrict": "G2", "perm_author": "F3", "perm_title": "F4",
        "isbn": "L3", "pm": "L4", "block": "H5",
    },
}
DATE_KEYS = {"updated", "perm_updated"}
NUMBER_KEYS = {"msp_pp", "refs_pp", "tables_pp", "figs_pp", "item1_pp", "item2_pp", "chapters", "fm", "budget"}


def q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


def col2n(col: str) -> int:
    v = 0
    for ch in col:
        v = v * 26 + ord(ch) - 64
    return v


def split_ref(ref: str) -> tuple[str, int]:
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    return m.group(1), int(m.group(2))


class TemplateError(ValueError):
    pass


class Workbook:
    def __init__(self, data: bytes):
        try:
            self.zin = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise TemplateError("The template is not a valid .xlsx file.")
        self.files = {n: self.zin.read(n) for n in self.zin.namelist()}
        if "xl/workbook.xml" not in self.files:
            raise TemplateError("The template is not a valid .xlsx file (no workbook part).")
        self.wb = etree.fromstring(self.files["xl/workbook.xml"])
        self.rels = etree.fromstring(self.files["xl/_rels/workbook.xml.rels"])
        rid2t = {r.get("Id"): r.get("Target") for r in self.rels}
        self.sheet_path: dict[str, str] = {}
        for s in self.wb.iter(q("sheet")):
            t = rid2t.get(s.get(f"{{{RNS}}}id"), "")
            self.sheet_path[s.get("name")] = t.lstrip("/") if t.startswith("/") else "xl/" + t.replace("xl/", "", 1)
        sst = self.files.get("xl/sharedStrings.xml")
        self.sst = ["".join(si.itertext()) for si in etree.fromstring(sst).iter(q("si"))] if sst else []
        self.trees: dict[str, etree._Element] = {}
        self.writes: list[dict] = []
        self.renames: dict[str, str] = {}  # 'Ch 1' → '1.1 Mental status exam' (applied in save)

    def rename(self, old: str, new: str) -> str:
        """Rename sheet old to new (made unique); formulas pointing to it follow in save(). Returns the name used."""
        taken = (set(self.sheet_path) - {old}) | set(self.renames.values())
        name, k = new, 2
        while name in taken:
            suffix = f" ({k})"
            name, k = new[: 31 - len(suffix)] + suffix, k + 1
        if name != old:
            self.renames[old] = name
        return name

    def _apply_renames(self, files: dict[str, bytes]) -> None:
        if not self.renames:
            return
        for s in self.wb.iter(q("sheet")):
            if s.get("name") in self.renames:
                s.set("name", self.renames[s.get("name")])

        def fix(text: str, raw: bool = False) -> str:  # raw: XML file text, so the new name is escaped
            for old, new in self.renames.items():
                new = escape(new) if raw else new
                text = text.replace(f"'{old}'!", f"'{new}'!").replace(f"&apos;{old}&apos;!", f"&apos;{new}&apos;!")
            return text

        for dn in self.wb.iter(q("definedName")):
            if dn.text:
                dn.text = fix(dn.text)
        for name in list(files):
            if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                raw = files[name].decode("utf-8")
                fixed = fix(raw, raw=True)
                if fixed != raw:
                    files[name] = fixed.encode("utf-8")
        app = files.get("docProps/app.xml")
        if app:
            text = app.decode("utf-8")
            for old, new in self.renames.items():
                text = text.replace(f"<vt:lpstr>{old}</vt:lpstr>", f"<vt:lpstr>{escape(new)}</vt:lpstr>")
            files["docProps/app.xml"] = text.encode("utf-8")

    # ---- reading
    def has(self, sheet: str) -> bool:
        return sheet in self.sheet_path

    def tree(self, sheet: str):
        if sheet not in self.trees:
            self.trees[sheet] = etree.fromstring(self.files[self.sheet_path[sheet]])
        return self.trees[sheet]

    def _cell(self, sheet: str, ref: str):
        return self.tree(sheet).find(q("sheetData")).find(f"{q('row')}/{q('c')}[@r='{ref}']")

    def formula(self, sheet: str, ref: str) -> str | None:
        c = self._cell(sheet, ref)
        f = c.find(q("f")) if c is not None else None
        return f.text or "" if f is not None else None

    def value(self, sheet: str, ref: str):
        c = self._cell(sheet, ref)
        if c is None or c.find(q("f")) is not None:
            return None
        v = c.find(q("v"))
        if c.get("t") == "s" and v is not None:
            return self.sst[int(v.text)]
        if c.get("t") == "inlineStr":
            return "".join(c.find(q("is")).itertext())
        return v.text if v is not None else None

    def rows(self, sheet: str):
        for row in self.tree(sheet).find(q("sheetData")).iter(q("row")):
            yield int(row.get("r"))

    # ---- writing
    def put(self, sheet: str, ref: str, val) -> bool:
        if val is None or val == "":
            return False
        sd = self.tree(sheet).find(q("sheetData"))
        col, rn = split_ref(ref)
        row = sd.find(f"{q('row')}[@r='{rn}']")
        if row is None:
            row = etree.Element(q("row"), r=str(rn))
            before = [r for r in sd.findall(q("row")) if int(r.get("r")) < rn]
            sd.insert(sd.index(before[-1]) + 1 if before else 0, row)
        c = row.find(f"{q('c')}[@r='{ref}']")
        if c is None:
            c = etree.Element(q("c"), r=ref)
            before = [x for x in row.findall(q("c")) if col2n(split_ref(x.get("r"))[0]) < col2n(col)]
            row.insert(row.index(before[-1]) + 1 if before else 0, c)
        if c.find(q("f")) is not None:
            self.writes.append({"sheet": sheet, "cell": ref, "value": val, "skipped": "formula cell"})
            return False
        for ch in list(c):
            c.remove(ch)
        if isinstance(val, bool):
            val = int(val)
        if isinstance(val, (int, float)):
            c.attrib.pop("t", None)
            etree.SubElement(c, q("v")).text = repr(val) if isinstance(val, float) else str(val)
        else:
            c.set("t", "inlineStr")
            t = etree.SubElement(etree.SubElement(c, q("is")), q("t"))
            t.text = str(val)
            t.set(XML_SPACE, "preserve")
        self.writes.append({"sheet": sheet, "cell": ref, "value": val})
        return True

    def replace_text(self, sheet: str, old: str, new: str) -> bool:
        xml = etree.tostring(self.tree(sheet)).decode("utf-8")
        if old not in xml:
            return False
        self.trees[sheet] = etree.fromstring(xml.replace(old, new).encode("utf-8"))
        return True

    def save(self) -> bytes:
        files = dict(self.files)
        for name, root in self.trees.items():
            files[self.sheet_path[name]] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        self._apply_renames(files)
        if "xl/calcChain.xml" in files:
            del files["xl/calcChain.xml"]
            ct = files["[Content_Types].xml"].decode("utf-8")
            files["[Content_Types].xml"] = re.sub(r'<Override[^>]*PartName="/xl/calcChain\.xml"[^>]*/>', "", ct).encode("utf-8")
            for r in list(self.rels):
                if r.get("Target", "").endswith("calcChain.xml"):
                    self.rels.remove(r)
            files["xl/_rels/workbook.xml.rels"] = etree.tostring(self.rels, xml_declaration=True, encoding="UTF-8", standalone=True)
        calc = self.wb.find(q("calcPr"))
        if calc is None:
            calc = etree.SubElement(self.wb, q("calcPr"))
        calc.set("fullCalcOnLoad", "1")
        files["xl/workbook.xml"] = etree.tostring(self.wb, xml_declaration=True, encoding="UTF-8", standalone=True)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for info in self.zin.infolist():
                if info.filename in files:
                    z.writestr(info, files[info.filename])
        return out.getvalue()


def _text(v) -> str:
    return str(v or "").strip().lower()


def _figure_rows(wb: Workbook, sheet: str) -> tuple[int, int]:
    """(first art row, last usable art row) — rows under the 'Figure #' header, above 'totals'."""
    header = 25
    for r in wb.rows(sheet):
        if r > 80:
            break
        if re.sub(r"\s", "", _text(wb.value(sheet, f"A{r}"))) == "figure#":
            header = r
            break
    last = header + 400
    for r in wb.rows(sheet):
        if r > header and _text(wb.value(sheet, f"A{r}")).startswith("totals"):
            last = r - 1
            break
    return header + 1, last


def _ms_log_row(wb: Workbook, n: int) -> int | None:
    if not wb.has("MS LOG"):
        return None
    guess = 14 + n
    if f"'Ch {n}'!" in (wb.formula("MS LOG", f"A{guess}") or ""):
        return guess
    for r in wb.rows("MS LOG"):
        f = wb.formula("MS LOG", f"A{r}") or ""
        if re.search(rf"'Ch {n}'!H1\b", f):
            return r
    return None


def _perm_layout(wb: Workbook) -> tuple[int, str | None]:
    header = 6
    for r in range(1, 16):
        if "chap" in _text(wb.value(PERM_SHEET, f"B{r}")):
            header = r
            break
    comments = None
    for c in wb.tree(PERM_SHEET).find(q("sheetData")).iter(q("c")):
        col, rn = split_ref(c.get("r"))
        if rn == header and _text(wb.value(PERM_SHEET, c.get("r"))).startswith("comment"):
            comments = col
            break
    return header, comments


def _excel_date(text: str) -> int | None:
    """'2025-05-07' → Excel serial day number (the header date cells carry a date number format)."""
    from datetime import date

    m = re.match(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$", str(text))
    if not m:
        return None
    try:
        return (date(int(m[1]), int(m[2]), int(m[3])) - date(1899, 12, 30)).days
    except ValueError:
        return None


def _number(text) -> int | float | None:
    try:
        v = float(str(text).replace(",", "").strip())
    except ValueError:
        return None
    return int(v) if v.is_integer() else v


def write_header(wb: Workbook, book: dict | None, warnings: list[str]) -> None:
    """Write the step 1 book details into MS LOG and the Permissions Log header. Empty values keep the template's."""
    if not book:
        return
    for sheet, cells in HEADER_CELLS.items():
        if not wb.has(sheet):
            if any(str(book.get(k) or "").strip() for k in cells):
                warnings.append(f"The template has no '{sheet}' sheet — its book details were not written.")
            continue
        for key, ref in cells.items():
            raw = book.get(key)
            if raw is None or str(raw).strip() == "":
                continue
            val: object = str(raw).strip()
            if key in DATE_KEYS:
                val = _excel_date(val)
                if val is None:
                    warnings.append(f"{sheet}!{ref}: '{raw}' is not a date — not written.")
                    continue
            elif key in NUMBER_KEYS:
                val = _number(val)
                if val is None:
                    warnings.append(f"{sheet}!{ref}: '{raw}' is not a number — not written.")
                    continue
            wb.put(sheet, ref, val)


PARTS_STYLES = {"dash": "13.1 A-D", "paren": "13.1 (A-D)", "rows": "one row per part (13.1A, 13.1B …)"}


def art_rows(art: list[dict], style: str = "dash") -> list[dict]:
    """Art-log rows with their column A text, in the book's part-label style (feedback 31-Dec-2026).

    'Figure 13.1 A-D' / 'Figure 13.1 (A-D)' / one row per part ('Figure 13.1A' … 'Figure 13.1D'); other kinds keep their
    name: 'Algorithm 2.1', 'Video 19.1', 'Chapter 1 Summary Illustration (UnFig 1.1)'.
    """
    out: list[dict] = []
    for a in art:
        kind = a.get("kind") or "Figure"
        parts = a.get("parts")
        if parts is None:  # rows saved before 31-Dec-2026: the parts are inside the label ('13.1 A-D')
            mm = re.match(r"^(\S+)\s+\(?([A-H])-([A-H])\)?$", a.get("label") or "")
            num, parts = (mm.group(1), f"{mm.group(2)}-{mm.group(3)}") if mm else (a.get("label") or "", "")
        else:
            num = a.get("num") or (a.get("label") or "").split(" ")[0]
        if kind == "UnFig" and re.match(r"(?i)^chapter\s+\S+\s+summary", a.get("note") or ""):
            out.append({**a, "_text": re.sub(r"(?i)summary illustration", "Summary Illustration", a["note"]) + f" (UnFig {num})"})
            continue
        if kind != "Figure" or not parts:
            out.append({**a, "_text": f"{kind} {a.get('label') if kind == 'Figure' else num}"})
        elif style == "rows":
            a0, a1 = parts.split("-")
            for c in range(ord(a0), ord(a1) + 1):
                out.append({**a, "_text": f"Figure {num}{chr(c)}"})
        elif style == "paren":
            out.append({**a, "_text": f"Figure {num} ({parts})"})
        else:
            out.append({**a, "_text": f"Figure {num} {parts}"})
    return out


def fill_template(template: bytes, chapters: list[dict], book: dict | None = None, preview: bool = False) -> dict:
    """Write the book details and chapters into the template. Returns {xlsx, writes, warnings, sanity[, grids]}."""
    wb = Workbook(template)
    warnings: list[str] = []
    if not wb.has(PERM_SHEET):
        raise TemplateError(f"The template has no '{PERM_SHEET}' sheet.")
    write_header(wb, book, warnings)

    # Look Up: "Photo" as an item type, and widen the Item type dropdown to include it
    if wb.has(LOOKUP_SHEET):
        a11 = wb.value(LOOKUP_SHEET, "A11")
        if a11 in (None, ""):
            wb.put(LOOKUP_SHEET, "A11", "Photo")
            wb.replace_text(PERM_SHEET, ITEM_TYPE_RANGE_OLD, ITEM_TYPE_RANGE_NEW)
        elif str(a11).strip().lower() != "photo":
            warnings.append("Look Up!A11 is already used — 'Photo' was not added to the Item type list.")

    header, comments_col = _perm_layout(wb)
    prow = header + 1
    while any(wb.value(PERM_SHEET, f"{c}{prow}") not in (None, "") for c in "BCDGH"):
        prow += 1

    for ch in chapters:
        n = ch.get("slot") or ch.get("n")  # the template sheet 'Ch k' this chapter is written to
        cid = ch.get("id", ch.get("n"))  # H1 / Permissions Log chapter: 7, '1.1', 'Sec II'
        sheet = f"Ch {n}" if n is not None else None
        if sheet is None:
            warnings.append(f"{ch.get('file')}: no chapter number — not written.")
            continue
        if not wb.has(sheet):
            warnings.append(f"{ch.get('file')}: the template has no sheet '{sheet}' — not written.")
            continue
        want = ch.get("sheet_name")
        if want and want != sheet:
            used = wb.rename(sheet, want)
            if used != want:
                warnings.append(f"Sheet name '{want}' is already used — '{used}' used instead.")
            ch["sheet_written"] = used
        wb.put(sheet, "H1", cid)
        wb.put(sheet, "H2", ch.get("title"))
        wb.put(sheet, "H3", ch.get("author"))
        wb.put(sheet, "B6", ch.get("msp"))
        wb.put(sheet, "B7", ch.get("refs"))
        wb.put(sheet, "B8", ch.get("tables"))
        if ch.get("boxes"):
            wb.put(sheet, "B9", ch["boxes"])
        wb.put(sheet, "C9", ch.get("item1_label"))
        if ch.get("item2"):  # unnumbered tables (31-Dec-2026): Item 2, B8 stays numbered tables only
            wb.put(sheet, "B10", ch["item2"])
            wb.put(sheet, "C10", ch.get("item2_label"))
        first, last = _figure_rows(wb, sheet)
        art = art_rows(ch.get("art") or [], (book or {}).get("parts_style") or "dash")
        if len(art) > last - first + 1:
            warnings.append(f"{sheet}: {len(art)} figures but only {last - first + 1} art-log rows — the rest were not written.")
        for i, a in enumerate(art[: max(0, last - first + 1)]):
            r = first + i
            wb.put(sheet, f"A{r}", a["_text"])
            col = ART_COLUMNS.get(a.get("type") or "")
            if col:
                wb.put(sheet, f"{col}{r}", 1)
            # G: the note, then the art file's size / DPI / colour mode (art_files.size_text) when files were matched
            wb.put(sheet, f"G{r}", "; ".join(x for x in (a.get("note"), a.get("size")) if x) or None)
            if a.get("pickup"):  # 'Pickup info/Source': the template then counts the figure as p/u, not new
                wb.put(sheet, f"H{r}", a["pickup"])
        msr = _ms_log_row(wb, n)
        if msr:
            wb.put("MS LOG", f"D{msr}", 1)
        else:
            warnings.append(f"{sheet}: no MS LOG row links to this sheet — 'Chapter logged' not set.")
        for p in ch.get("perms") or []:
            if not p.get("include", True):
                continue
            wb.put(PERM_SHEET, f"B{prow}", cid)
            wb.put(PERM_SHEET, f"C{prow}", p.get("type"))
            wb.put(PERM_SHEET, f"D{prow}", str(p.get("num") or ""))
            wb.put(PERM_SHEET, f"G{prow}", p.get("cap"))
            wb.put(PERM_SHEET, f"H{prow}", p.get("credit"))
            if comments_col:
                wb.put(PERM_SHEET, f"{comments_col}{prow}", f"{p.get('cls')} · likely permission: {p.get('likely')}"
                       + (f" · pickup: {p['pickup']}" if p.get("pickup") else ""))
            p["row"] = prow
            prow += 1

    grids = None
    if preview:
        from .preview import build_grids

        grids = build_grids(wb, chapters, last_perm_row=prow - 1, perm_header=header)
    data = wb.save()
    return {"xlsx": data, "writes": wb.writes, "warnings": warnings, "sanity": check_output(data, wb.sheet_path),
            "comments_col": comments_col, "grids": grids}


def check_output(data: bytes, sheet_path: dict[str, str]) -> dict:
    z = zipfile.ZipFile(io.BytesIO(data))
    names = z.namelist()
    perm_xml = z.read(sheet_path[PERM_SHEET]).decode("utf-8", "replace") if PERM_SHEET in sheet_path else ""
    result = {
        "dropdowns_kept": "dataValidation" in perm_xml,
        "external_links": sum(1 for n in names if n.startswith("xl/externalLinks/") and n.endswith(".xml")),
        "custom_xml": sum(1 for n in names if n.startswith("customXml/")),
        "recalc_on_open": "xl/calcChain.xml" not in names,
    }
    try:
        import openpyxl

        openpyxl.load_workbook(io.BytesIO(data), read_only=True).close()
        result["opens"] = True
    except Exception as exc:
        result["opens"] = False
        result["open_error"] = str(exc)[:200]
    return result
