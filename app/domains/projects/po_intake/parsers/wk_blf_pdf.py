"""Parser for the Wolters Kluwer / LWW Book Launch Form (BLF) printed to PDF — the "new format PO"
(e.g. DeMarco5e_9781975281441_PO_FINAL.pdf), same form as the BLF workbook (wk_blf.py).

The PDF is a print of a fixed spreadsheet layout, so values sit in fixed columns:

    B (labels) | C (values) | E (labels) | F (values) | G (labels) | H (values)

Words are read with their positions, grouped into lines, and each word is put in its column. A label in
B/E/G then reads its value from C/F/H on the same line. Reading by column (not by line text) keeps a
left-hand value from running into the right-hand label next to it ("Product group Nursing Ed Subtitle").
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pdfplumber

from app.domains.projects.po_intake import normalize as n
from app.domains.projects.po_intake.parsers.wk_blf import date_sanity_warnings, ebook_isbn_from_notes

_COLS = "BCEFGH"
# Column starts as a share of the page width (fallback when an anchor isn't found): BLF v9.x print.
_DEFAULT_X = {"C": 0.256, "E": 0.369, "F": 0.5076, "G": 0.6075, "H": 0.7096}
_FIGURE_ROWS = ("1c line", "2c line", "4c line", "BW photo", "Color photo", "Total")


@dataclass
class _Line:
    page: int
    top: float
    cells: dict[str, str] = field(default_factory=dict)

    def get(self, col: str) -> str:
        return self.cells.get(col, "")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def _anchors(page) -> dict[str, float]:
    """Column x-starts, from the BLF's own labels/values on page 1 (falls back to fixed ratios)."""
    w = page.width
    xs = {k: v * w for k, v in _DEFAULT_X.items()}
    words = page.extract_words(x_tolerance=2)
    by_text = {}
    for wd in words:
        by_text.setdefault(wd["text"], []).append(wd)
    # E: "Subtitle" label; C: the value after "Product group"; F: value right of "Edition"; G: "BM" (BM Elements)
    for wd in by_text.get("Subtitle", []):
        xs["E"] = wd["x0"]
    for wd in by_text.get("group", []):
        right = [o for o in words if abs(o["top"] - wd["top"]) < 3 and o["x0"] > wd["x1"] + 20]
        if right:
            xs["C"] = min(o["x0"] for o in right)
    for wd in by_text.get("Edition", []):
        if abs(wd["x0"] - xs["E"]) < 15:
            right = [o for o in words if abs(o["top"] - wd["top"]) < 3 and o["x0"] > wd["x1"] + 20]
            if right:
                xs["F"] = min(o["x0"] for o in right)
    for wd in by_text.get("BM", []):
        nxt = [o for o in words if abs(o["top"] - wd["top"]) < 3 and o["text"] == "Elements" and o["x0"] > wd["x0"]]
        if nxt:
            xs["G"] = wd["x0"]
    return xs


def _col_of(x0: float, xs: dict[str, float]) -> str:
    slack = 6
    col = "B"
    for c in ("C", "E", "F", "G", "H"):
        if x0 >= xs[c] - slack:
            col = c
    return col


def _lines(pdf) -> list[_Line]:
    xs = _anchors(pdf.pages[0])
    out: list[_Line] = []
    for pi, page in enumerate(pdf.pages):
        words = [w for w in page.extract_words(x_tolerance=2) if w.get("upright", True)]
        words.sort(key=lambda w: (w["top"], w["x0"]))
        rows: list[list[dict]] = []
        for w in words:
            if rows and abs(rows[-1][0]["top"] - w["top"]) <= 2.0:
                rows[-1].append(w)
            else:
                rows.append([w])
        for r in rows:
            line = _Line(page=pi, top=r[0]["top"])
            for w in sorted(r, key=lambda w: w["x0"]):
                c = _col_of(w["x0"], xs)
                line.cells[c] = f"{line.cells[c]} {w['text']}".strip() if c in line.cells else w["text"]
            out.append(line)
    return out


class _Grid:
    def __init__(self, lines: list[_Line]):
        self.lines = lines

    def find(self, label: str, col: str, *, startswith: bool = False) -> int | None:
        target = _norm(label)
        for i, ln in enumerate(self.lines):
            cell = _norm(ln.get(col))
            if cell == target or (startswith and cell.startswith(target)):
                return i
        return None

    def value(self, label: str, col: str = "B", *, startswith: bool = False, span: bool = False) -> str | None:
        """Value right of a label: C for B labels, F for E labels, H for G labels.
        span=True: a long right-hand value (title, author list) that runs on into columns G/H."""
        i = self.find(label, col, startswith=startswith)
        if i is None:
            return None
        vcols = self._value_cols(col, span)
        return n.clean(" ".join(self.lines[i].get(c) for c in vcols))

    @staticmethod
    def _value_cols(col: str, span: bool) -> tuple[str, ...]:
        start = _COLS.index(col) + 1
        return tuple(_COLS[start:]) if span else (_COLS[start],)

    def block(self, label: str, col: str, *, max_gap: float = 45.0) -> str | None:
        """Multi-line value (description, guidance, proof routing): the value columns (to the page edge) from the
        label's line down to the next label in the same column, or a gap bigger than a blank line."""
        i = self.find(label, col, startswith=True)
        if i is None:
            return None
        vcols = self._value_cols(col, span=True)
        first = self.lines[i]
        parts = [" ".join(first.get(c) for c in vcols).strip()]
        last_page, last_top = first.page, first.top
        for ln in self.lines[i + 1:]:
            if ln.get(col):
                break
            text = " ".join(ln.get(c) for c in vcols).strip()
            if not text:
                continue
            if ln.page == last_page and ln.top - last_top > max_gap:
                break
            parts.append(text)
            last_page, last_top = ln.page, ln.top
        text = "\n".join(p for p in parts if p).strip()
        return text if n.clean(text) else None


def _numbers(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d+", text.replace(",", ""))]


def _file_breakdown(g: _Grid) -> dict:
    out = {}
    for key, label in (("chapters", "# chapters"), ("fm_files", "# fm files"), ("bm_files", "# bm files")):
        i = g.find(label, "B", startswith=True)
        if i is None or i + 1 >= len(g.lines):
            continue
        nums = _numbers(" ".join(g.lines[i + 1].cells.values()))
        if len(nums) == 6:
            out[key] = {
                "at_launch": {"count": nums[0], "pages": nums[1]},
                "to_come": {"count": nums[2], "pages": nums[3]},
                "total": {"count": nums[4], "pages": nums[5]},
            }
    return out


def _figure_counts(g: _Grid) -> dict:
    out = {}
    for ln in g.lines:
        label = ln.get("E")
        if label in _FIGURE_ROWS:
            nums = _numbers(" ".join(ln.get(c) for c in ("F", "G", "H")))
            if len(nums) == 3:
                out[label] = {"at_launch": nums[0], "to_come": nums[1], "total": nums[2]}
    return out


def _batch_schedule(g: _Grid) -> list[dict]:
    i = g.find("Batch Delivery Schedule", "B")
    if i is None:
        return []
    rows = []
    for ln in g.lines[i + 1: i + 20]:
        if ln.get("B"):
            break
        m = re.match(r"(Batch\s*#?\s*\d+)\s*(.*)", ln.get("C"), re.IGNORECASE)
        if not m:
            continue
        due, _ = n.parse_date_loose(ln.get("F"))
        rows.append({"batch": m.group(1), "items": n.clean(m.group(2)), "delivery_date": due or n.clean(ln.get("F"))})
    return rows


def _authors(g: _Grid) -> list[dict]:
    i = g.find("Author/Editor Title", "E")
    if i is None:
        return []
    out = []
    for ln in g.lines[i + 1: i + 12]:
        if ln.get("E").casefold().startswith("other author") or _norm(ln.get("B")).startswith("# of contributors"):
            break
        name = n.clean(ln.get("F"))
        if not name:
            continue
        email = n.clean(" ".join(ln.get(c) for c in ("G", "H")))
        out.append({"title": n.clean(ln.get("E")), "name": name, "email": email})
    return out


def _notes(g: _Grid) -> str | None:
    """'Additional notes or special considerations' on the last page: everything printed after the label."""
    i = g.find("Additional notes or special considerations", "B", startswith=True)
    if i is None:
        return None
    text = "\n".join(" ".join(ln.cells[c] for c in _COLS if c in ln.cells) for ln in g.lines[i + 1:])
    return text.strip() or None


def parse(pdf_path: str) -> dict:
    with pdfplumber.open(pdf_path) as pdf:
        g = _Grid(_lines(pdf))
    warnings: list[str] = []

    title = g.value("Book title", "E", span=True)
    subtitle = g.value("Subtitle", "E", span=True)
    project_title = f"{title}: {subtitle}" if title and subtitle else (title or subtitle)

    isbn_no, isbn_warning = n.normalize_isbn(g.value("ISBN 13 (no hyphens)", "B", startswith=True) or g.value("ISBN", "B", startswith=True))
    if isbn_warning:
        warnings.append(isbn_warning)
    edition = n.normalize_edition(g.value("Edition", "E"))
    product_group = g.value("Product group")

    launch_date, _ = n.parse_date_loose(g.value("Launch date"))
    ftp_raw = g.value("Scheduled FTP date (PPM)", startswith=True) or g.value("Scheduled FTP date", startswith=True)
    ftp_date, ftp_warning = n.parse_date_loose(ftp_raw)
    if ftp_warning and ftp_raw:
        warnings.append(f"Scheduled FTP date: {ftp_warning}")
    pub_date, _ = n.parse_date_loose(g.value("Budgeted pub date"))

    top_authors = g.value("Authors/Editors", "E", span=True)
    author_details = _authors(g)
    first_author = n.clean(re.split(r"[,;]", top_authors)[0]) if top_authors else None
    author_names = [first_author] if first_author else [a["name"] for a in author_details[:1]]

    team = {
        "acquisitions_editor": g.value("Acquisitions Editor"),
        "development_editor": g.value("Development Editor"),
        "editorial_coordinator": g.value("Editorial Coordinator"),
        "marketing_manager": g.value("Marketing Manager"),
        "manufacturing_coordinator": g.value("Manufacturing Coordinator"),
        "design_coordinator": g.value("Design Coordinator"),
        "prepress_vendor": g.value("Prepress Vendor (PPM)"),
        "production_product_manager": g.value("Production Product Manager (PPM)"),
    }

    breakdown = _file_breakdown(g)
    ch = breakdown.get("chapters") or {}
    chapter_count = (ch.get("total") or {}).get("count") or (ch.get("at_launch") or {}).get("count")

    ce_level_raw = g.value("Level")
    copyediting_level = "Level 1"
    if ce_level_raw:
        low = ce_level_raw.casefold()
        if "level 2" in low or "offshore" in low:
            copyediting_level = "Level 2"
        elif "level 3" in low or "onshore" in low:
            copyediting_level = "Level 3"

    notes = _notes(g)
    ebook_isbn = n.normalize_isbn(g.value("If VitalSource access, VST eISBN", "E", startswith=True))[0] or ebook_isbn_from_notes(notes)

    fields = {
        "project_title": project_title,
        "isbn_no": isbn_no,
        "edition": edition,
        "copyright_year": n.to_int(g.value("Copyright year")),
        "due_date": ftp_date,
        "chapter_count": chapter_count,
        "manuscript_pages": n.to_int(g.value("Total manuscript pages")),
        "estimated_pages": n.to_int(g.value("Budgeted Page Count (16-p signatures)", startswith=True))
        or n.to_int(g.value("Estimated Page Count (16-p signatures)", startswith=True)),
        "color": g.value("Colors"),
        "trim_size": g.value("Trim size"),
        "client_project_manager": team["production_product_manager"],
        "copyediting_level": copyediting_level,
        "sample_chapter": g.value("Sample chapter(s) for CE and Design", "E"),
        "billing_type": "full",
        "billing_location": "S4Carlisle Publishing Services-Singapore",
        "accessibility": "yes",
        "sales_person": "550",
    }

    extras = {
        "publisher": "Wolters Kluwer",
        "product_group": product_group,
        "author_names": author_names,
        "author_details": author_details,
        "ebook_isbn": ebook_isbn,
        "international_edition_isbn": n.normalize_isbn(g.value("International edition ISBN", "E"))[0],
        "previous_edition_isbn": n.normalize_isbn(g.value("Previous/other edition ISBN for reference", startswith=True))[0],
        "description": g.block("Book description", "E"),
        "copyright_holder": g.value("Copyright holder"),
        "team": team,
        "key_dates": {"launch_date": launch_date, "scheduled_ftp_date": ftp_date, "budgeted_pub_date": pub_date},
        "manuscript_info": {"file_and_page_breakdown": breakdown, "number_of_tables": n.to_int(g.value("Number of tables"))},
        "art_info": {
            "art_prepared_by": g.value("Art prepared by WK or PPV", startswith=True),
            "other_recommendations_or_concerns": g.value("Other recommendations or concerns", startswith=True),
            "figure_counts": _figure_counts(g),
        },
        "production_info": {
            "copyediting": {
                "level": ce_level_raw,
                "primary_style": g.value("Primary style", "E"),
                "secondary_style": g.value("Secondary style", "E"),
                "reference_style": g.value("Reference style", "E"),
                "guidance_notes": g.block("Copyediting guidance notes/exceptions", "E"),
            },
            "page_proofs": {
                "corrections_to_come_from": g.value("Corrections to come from", "E"),
                "proof_routing_instructions": g.block("Proof routing details/Special instructions", "E"),
                "ok_to_send_via_pagemajik": g.value("OK to send via PageMajik"),
            },
        },
        "design_info": {
            "trim_size": g.value("Trim size"),
            "number_of_columns": n.to_int(g.value("Number of columns")),
            "colors": g.value("Colors"),
            "interior_complexity": g.value("Interior design complexity"),
            "binding": g.value("Binding"),
        },
        "additional_notes": notes,
        "batch_schedule": _batch_schedule(g),
    }

    warnings.extend(date_sanity_warnings(ftp_date, launch_date, notes))
    return {"fields": fields, "extras": extras, "warnings": warnings}
