"""Parser for Jones & Bartlett Learning launch/handoff documents (.docx).

Two layouts are in use, with the same "Label: value" wording:
  * "Content/Project Launch Document"  (e.g. 9781284311846_FAT3r_LMxx_DRAFT 06.09.25.docx)
  * "Content/Production Handoff"       (e.g. 9781284315943_HMxx_FrenchAMLS4e_Final_rev1.docx)

Most answers are Word content controls (dropdowns, date pickers, checkboxes), which python-docx's
paragraph.text leaves out — so the document XML is read directly: content-control text is kept, an
unfilled control's placeholder ("Click or tap to enter a date.", "Choose an item.") is dropped, and
checkbox pairs ("Yes ☐ No ☒") resolve to the ticked answer.
"""
from __future__ import annotations

import re
import zipfile

from lxml import etree

from app.domains.projects.po_intake import normalize as n

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS = {"w": _W}
_PLACEHOLDER = re.compile(r"(Click or tap (?:here )?to enter (?:a date|text)\.?|Choose an item\.?)", re.IGNORECASE)


def _q(tag: str) -> str:
    return f"{{{_W}}}{tag}"


def _is_placeholder_sdt(sdt) -> bool:
    pr = sdt.find("w:sdtPr", _NS)
    return pr is not None and pr.find("w:showingPlcHdr", _NS) is not None


def _text(el) -> str:
    """Text of a paragraph/cell, content controls included, unfilled placeholders excluded."""
    out: list[str] = []

    def walk(node):
        tag = etree.QName(node).localname
        if tag == "sdt" and _is_placeholder_sdt(node):
            return
        if tag == "t":
            out.append(node.text or "")
        elif tag == "tab":
            out.append("\t")
        elif tag in ("br", "cr"):
            out.append("\n")
        for child in node:
            walk(child)

    walk(el)
    return _PLACEHOLDER.sub("", "".join(out)).replace("\xa0", " ")


def _inside_table(p) -> bool:
    anc = p.getparent()
    while anc is not None:
        if etree.QName(anc).localname == "tc":
            return True
        anc = anc.getparent()
    return False


class _Doc:
    def __init__(self, path: str):
        with zipfile.ZipFile(path) as z:
            root = etree.fromstring(z.read("word/document.xml"))
        body = root.find("w:body", _NS)
        self.paragraphs = [t for p in body.iter(_q("p")) if not _inside_table(p) and (t := _text(p).strip())]
        self.tables: list[list[list[str]]] = []
        for tbl in body.iter(_q("tbl")):
            rows = []
            for tr in tbl.findall("w:tr", _NS):
                cells = []
                for tc in tr.findall("w:tc", _NS):
                    cells.append(" ".join(_text(p).strip() for p in tc.iter(_q("p"))).strip())
                rows.append(cells)
            self.tables.append(rows)
        # Every "Label: value" holder: body paragraphs + each table cell
        self.segments = self.paragraphs + [c for t in self.tables for r in t for c in r if c]
        self.full_text = "\n".join(self.segments)

    def answer(self, label: str) -> str | None:
        """Value after 'label' — up to the next 'Other label:' / 'Question?' on the same line (pairs are separated
        by tabs, sometimes by runs of spaces). Checkbox glyphs never start a label ('Yes ☐   No  ☒ Expectations:')."""
        nxt = r"(?=\t+\s*[^\t:?☐☒]{1,70}[:?]|\s{2,}[A-Z][^\t:?☐☒]{1,70}[:?]|$)"
        pat = re.compile(r"(?<![A-Za-z])" + label + r"\s*(.*?)" + nxt, re.IGNORECASE)
        for seg in self.segments:
            m = pat.search(seg)
            if m:
                return n.clean(m.group(1).replace("\t", " "))
        return None

    def table_with(self, needle: str) -> list[list[str]] | None:
        for t in self.tables:
            if any(needle.casefold() in c.casefold() for r in t for c in r):
                return t
        return None


def _yes_no(value: str | None) -> str | None:
    """'Yes ☐   No  ☒' -> 'No'; plain answers pass through."""
    if not value:
        return None
    ticked = re.findall(r"([A-Za-z/][A-Za-z /-]*?)\s*☒", value)
    if ticked:
        return ticked[0].strip()
    if "☐" in value:
        return None
    return value


def _first_int(value: str | None) -> int | None:
    m = re.search(r"\d[\d,]*", value or "")
    return int(m.group().replace(",", "")) if m else None


def _team(doc: _Doc) -> dict[str, str]:
    team: dict[str, str] = {}
    t = doc.table_with("Director") or []
    for row in t:
        for cell in row:
            m = re.match(r"\s*([^:]{3,90}):\s*(.*)$", cell)
            if m and n.clean(m.group(2)):
                team[m.group(1).strip()] = n.clean(m.group(2).strip(" /"))
    return team


def _vendors(doc: _Doc) -> list[dict]:
    t = doc.table_with("Vendor Type") or []
    out = []
    for row in t[1:]:
        vals = [n.clean(c) for c in row]
        if not row or not vals[0]:
            continue
        out.append({"type": re.sub(r"\s*Note:.*", "", vals[0]), "details": [v for v in vals[1:] if v and v.upper() != "N/A"]})
    return out


def _chapters(doc: _Doc) -> tuple[list[dict], dict]:
    """Chapter Breakdown table: numbered chapter rows + the totals rows."""
    t = doc.table_with("Front Matter") or []
    chapters, totals = [], {}
    for row in t:
        if len(row) < 2:
            continue
        first = row[0].strip()
        m = re.fullmatch(r"(?:Chapter\s+)?(\d+)", first, re.IGNORECASE)
        if m:
            pages = _first_int(row[-1]) if len(row) > 2 else None
            chapters.append({"number": int(m.group(1)), "title": n.clean(row[1]), "pages": pages})
        elif re.search(r"total", row[1], re.IGNORECASE) or re.search(r"total", first, re.IGNORECASE):
            label = n.clean(row[1]) or n.clean(first)
            totals[label] = [n.clean(c) for c in row[2:] if n.clean(c)]
    return chapters, totals


def _deliverables(doc: _Doc) -> list[dict]:
    t = doc.table_with("Person Responsible") or []
    out = []
    for row in t[1:]:
        if len(row) < 3 or not n.clean(row[0]):
            continue
        m = re.match(r"(Batch\s*\d+)\s*(.*)", row[0], re.IGNORECASE)
        due, _ = n.parse_date_loose(row[2])
        out.append({
            "batch": m.group(1) if m else n.clean(row[0]),
            "items": n.clean(m.group(2)) if m else None,
            "person": n.clean(row[1]),
            "delivery_date": due or n.clean(row[2]),
        })
    return out


def _copyediting_level(doc: _Doc) -> tuple[str | None, str | None]:
    raw = doc.answer(r"Copyediting:")
    if raw and re.search(r"for e2e projects only", raw, re.IGNORECASE):
        raw = re.sub(r"for e2e projects only:?", "", raw, flags=re.IGNORECASE).strip() or None
    low = (raw or "").casefold()
    if "onshore" in low:
        return "Level 3", raw
    if "offshore" in low:
        return "Level 2", raw
    return None, raw


def parse(docx_path: str) -> dict:
    doc = _Doc(docx_path)
    warnings: list[str] = []

    title, edition = n.split_title_edition(doc.answer(r"Product Title[^:\n]*:"))

    isbn_no, w = n.normalize_isbn(doc.answer(r"Book alone ISBN:"))
    if w:
        warnings.append(w)
    ebook_isbn = n.normalize_isbn(doc.answer(r"EBC(?: ISBN)?:"))[0]

    ftp_raw = doc.answer(r"FTP:")
    due_date, ftp_warning = n.parse_date_loose(ftp_raw)
    eftp, _ = n.parse_date_loose(doc.answer(r"eFTP:"))
    if ftp_warning and ftp_raw:
        warnings.append(f"FTP date: {ftp_warning}")
    elif not due_date and eftp:
        warnings.append(f"No FTP date on the form (eFTP is {eftp}) — set the Due date manually.")

    chapters, chapter_totals = _chapters(doc)
    numbers = sorted({c["number"] for c in chapters})
    chapter_count = numbers[-1] if numbers else None
    if numbers and len(numbers) != numbers[-1]:
        missing = sorted(set(range(1, numbers[-1] + 1)) - set(numbers))
        warnings.append(
            f"Chapter Breakdown runs to chapter {numbers[-1]} but lists {len(numbers)} distinct chapters"
            + (f" (missing {', '.join(map(str, missing[:5]))})" if missing else "") + " — check the chapter count."
        )

    team = _team(doc)
    client_pm = next(
        (v for k, v in team.items() if re.search(r"project manager|content production manager \(print\)", k, re.IGNORECASE)),
        None,
    )
    copyediting_level, ce_raw = _copyediting_level(doc)
    author = doc.answer(r"Author:")

    fields = {
        "project_title": title,
        "edition": edition,
        "isbn_no": isbn_no,
        "copyright_year": _first_int(doc.answer(r"Copyright year:")),
        "due_date": due_date,
        "chapter_count": chapter_count,
        "manuscript_pages": _first_int(doc.answer(r"Manuscript page count:"))
        or _first_int(doc.answer(r"Total estimated final MS page count:")),
        "estimated_pages": _first_int(doc.answer(r"Estimated final pages:")),
        "trim_size": doc.answer(r"Trim size:"),
        "color": doc.answer(r"Text colors:"),
        "client_project_manager": client_pm,
        "copyediting_level": copyediting_level,
    }

    extras = {
        "publisher": "Jones & Bartlett Learning",
        "document_type": doc.paragraphs[0] if doc.paragraphs else None,
        "author_names": [author] if author else [],
        "ebook_isbn": ebook_isbn,
        "copyright_owner": doc.answer(r"Copyright owner[^:]*:"),
        "workflow": doc.answer(r"Project Management Workflow:") or doc.answer(r"Production workflow:"),
        "discipline": doc.answer(r"Discipline(?: \(code\))?:"),
        "key_dates": {
            "print_ipd": n.parse_date_loose(doc.answer(r"Print IPD:"))[0],
            "digital_ipd": n.parse_date_loose(doc.answer(r"Digital IPD:"))[0],
            "eftp": eftp,
            "ftp": due_date,
            "bbd": n.parse_date_loose(doc.answer(r"BBD:"))[0],
            "go_live": n.parse_date_loose(doc.answer(r"GoLive:"))[0],
            "build_complete": n.parse_date_loose(doc.answer(r"Build Complete:"))[0],
            "gtm": n.parse_date_loose(doc.answer(r"GTM:"))[0],
        },
        "team": team,
        "vendors": _vendors(doc),
        "partial_launch": _yes_no(doc.answer(r"Partial (?:launch|handoff)\?")),
        "batch_schedule": _deliverables(doc),
        "chapter_breakdown": chapters,
        "chapter_totals": chapter_totals,
        "design": {
            "binding": doc.answer(r"Binding:"),
            "text_columns": doc.answer(r"Number of text columns:"),
            "design_type": doc.answer(r"Design type:") or ("Pickup design" if "Pickup design ☒" in doc.full_text else None),
            "pickup_from": doc.answer(r"If pickup, from what product\?"),
            "chapter_elements": doc.answer(r"Chapter elements:"),
        },
        "copyediting": {
            "level_raw": ce_raw,
            "light_or_heavy": doc.answer(r"Does the manuscript need a light or heavy copyedit\?"),
            "reference_style": doc.answer(r"What reference style should be used[^:]*:"),
            "who_reviews_copyedits": doc.answer(r"Who will review copyedits\?"),
            "who_reviews_page_proofs": doc.answer(r"Who will review page proofs\?"),
            "manuscript_format": doc.answer(r"Manuscript format:") or ("Word (.docx)" if "☒ Word (.docx)" in doc.full_text else None),
        },
        "alt_text_needed": _yes_no(doc.answer(r"Will alt text be needed\?")),
        "index_by": doc.answer(r"Who will create the index\?") or doc.answer(r"The index will be created by the comp vendor:"),
        "glossary": doc.answer(r"Glossary:(?=\s*Tier)"),
    }

    return {"fields": fields, "extras": extras, "warnings": warnings}
