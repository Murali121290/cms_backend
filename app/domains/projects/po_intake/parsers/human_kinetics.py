"""Parser for Human Kinetics "Publication Services Request for Quote" PDFs
(e.g. "Dolbow (E9656) Publication Services Request for Quote.pdf").

A flattened PDF with "LABEL value" / "Label: value" text in a fixed order, so extraction is
label-anchored regex over the page text (same approach as wk_lww.py).
"""
from __future__ import annotations

import re

import pdfplumber

from app.domains.projects.po_intake import normalize as n


def _search(pattern: str, text: str, flags: int = 0) -> str | None:
    m = re.search(pattern, text, flags)
    return n.clean(m.group(1)) if m else None


def _block(text: str, start: str, end: str) -> str:
    m = re.search(start + r"(.*?)(?=" + end + r")", text, re.DOTALL)
    return m.group(1) if m else ""


def _title_and_job(text: str) -> tuple[str | None, str | None]:
    """'PROJECT Evidence-Based Practice for Rehabilitation Job # E9656\\nProviders\\nSUBMITTED BY' — the
    title can wrap onto the next line(s) before SUBMITTED BY."""
    m = re.search(r"PROJECT\s+(.+?)\s+Job\s*#\s*(\S+)\s*\n(.*?)SUBMITTED BY", text, re.DOTALL)
    if not m:
        return _search(r"PROJECT\s+(.+?)(?:\s+Job\s*#|\n)", text), _search(r"Job\s*#\s*(\S+)", text)
    tail = " ".join(x.strip() for x in m.group(3).splitlines() if x.strip())
    return n.clean(f"{m.group(1)} {tail}"), n.clean(m.group(2))


def _authors(text: str) -> list[dict]:
    out = []
    for m in re.finditer(r"^Author:\s*(.+?)\s+Email:\s*(\S+)", text, re.MULTILINE):
        full = m.group(1).strip()
        name = full.split(",")[0].strip()          # 'David Dolbow, PT, DPT, PhD' -> 'David Dolbow'
        out.append({"name": name, "credentials": n.clean(full[len(name):].strip(" ,")), "email": m.group(2)})
    return out


def _matter(text: str, heading: str) -> list[dict]:
    """FRONT/BACK MATTER tables: 'Item  who provides it' lines (a wrapped item joins the next line)."""
    block = _block(text, heading + r"\s*\(composition order\)\s*ITEM PROVIDE\s*", r"BACK MATTER|\*Ad \(HK\)|PROPOSED SCHEDULE|PRELIMINARY")
    rows: list[dict] = []
    pending = ""
    for line in block.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"(.*?)\s*\b(HK to provide.*|Vendor|Author(?:s)? to provide.*)$", line)
        if m and (m.group(1) or pending):
            rows.append({"item": n.clean(f"{pending} {m.group(1)}"), "provided_by": m.group(2)})
            pending = ""
        elif rows and rows[-1]["item"] and rows[-1]["item"].count("(") > rows[-1]["item"].count(")"):
            # the wrapped end of the previous item: 'References (move to end of book at' + 'comp. chapter)'
            rows[-1]["item"] = n.clean(f"{rows[-1]['item']} {line}")
        else:
            pending = f"{pending} {line}".strip()
    if pending and rows:
        rows[-1]["item"] = n.clean(f"{rows[-1]['item']} {pending}")
    return rows


def _colors(raw: str | None) -> str | None:
    if not raw:
        return None
    return f"{raw}c" if re.fullmatch(r"\d", raw) else raw


# HK "Copyedit level" letter -> CMS copyediting level. Only letters the team has confirmed; others stay blank.
_HK_CE_LEVELS = {"A": "Level 1", "B": "Level 2", "C": "Level 2"}


def _copyedit_level(raw: str | None) -> str | None:
    m = re.match(r"\s*([A-Za-z])\b", raw or "")
    return _HK_CE_LEVELS.get(m.group(1).upper()) if m else None


def _target_pages(raw: str | None) -> int | None:
    """'232' -> 232; a range '396-408' -> 408 (the upper end, so the estimate isn't short)."""
    nums = [int(x) for x in re.findall(r"\d+", (raw or "").replace(",", ""))]
    return max(nums) if nums else None


def parse(pdf_path: str) -> dict:
    with pdfplumber.open(pdf_path) as pdf:
        text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    warnings: list[str] = []

    raw_title, job_number = _title_and_job(text)
    title, edition = n.split_title_edition(raw_title)
    authors = _authors(text)

    submitted_by = _search(r"SUBMITTED BY\s+(.+?)\s+SUBMITTED TO", text)
    production_editor = _search(r"Production Editor:\s*(.+?)\s+Email:", text)
    # The day-to-day HK contact: the Production Editor when named, else whoever sent the RFQ.
    client_pm = production_editor or (submitted_by.split(",")[0].strip() if submitted_by else None)

    sample = _search(r"Sample chapter:\s*(?:Yes\s*)?(.+)", text)
    if sample and sample.casefold() in ("no", "yes"):
        sample = None

    release, _ = n.parse_date_loose(_search(r"Final acceptable release date:\s*(\S+)", text))
    comp_start, _ = n.parse_date_loose(_search(r"Composition start date:\s*(\S+)", text))

    fields = {
        "project_title": title,
        "edition": edition,
        "manuscript_pages": n.to_int(_search(r"Approx\.\s*mspp count:\s*([\d,]+)", text)),
        "estimated_pages": _target_pages(_search(r"Target printed page count:\s*([\d,\-–\s]+?)(?:\s+#|\n)", text)),
        "color": _colors(_search(r"# of interior colors:\s*(\d+|\S+)", text)),
        "trim_size": _search(r"Trim size:\s*(.+?)\s+# of columns", text),
        "client_project_manager": client_pm,
        "sample_chapter": sample,
        "copyediting_level": _copyedit_level(_search(r"Copyedit level:\s*(.+)", text)),
    }

    illus = _block(text, r"ILLUSTRATIONS\s*Approx\. #:", r"Total:")
    extras = {
        "publisher": "Human Kinetics",
        "job_number": job_number,
        "author_names": [a["name"] for a in authors] or ([_search(r"AUTHOR\s+(\S+)", text)] if _search(r"AUTHOR\s+(\S+)", text) else []),
        "author_details": authors,
        "submitted_by": submitted_by,
        "submitted_by_email": _search(r"EMAIL\s+(\S+@\S+)", text),
        "production_editor": production_editor,
        "key_dates": {
            "date_submitted": n.parse_date_loose(_search(r"DATE SUBMITTED\s+(\S+)", text))[0],
            "est_start_date": n.parse_date_loose(_search(r"EST\. START DATE\s+(\S+)", text))[0],
            "composition_start_date": comp_start,
            "final_acceptable_release_date": release,
        },
        "schedule_rules": [ln.strip("• ").strip() for ln in _block(text, r"following parameters to project relevant dates\.", r"Vendor updates to HK").splitlines() if ln.strip().startswith("•")],
        "vendor_updates": _search(r"Vendor updates to HK:\s*(.+)", text),
        "preliminary_specs": {
            "words": n.to_int(_search(r"Words:\s*([\d,]+)", text)),
            "illustrations": n.to_int(_search(r"# of illustrations:\s*(\d+)", text)),
            "photos": n.to_int(_search(r"# of photos:\s*(\d+)", text)),
            "tables": n.to_int(_search(r"# of tables:\s*(\d+)", text)),
            "typesets": n.to_int(_search(r"# of typesets:\s*(\d+)", text)),
            "columns": n.to_int(_search(r"# of columns:\s*(\d+)", text)),
            "target_printed_pages_raw": _search(r"Target printed page count:\s*([\d,\-–\s]+?)(?:\s+#|\n)", text),
        },
        "front_matter": _matter(text, "FRONT MATTER"),
        "back_matter": _matter(text, "BACK MATTER"),
        "copyedit": {
            "level": _search(r"Copyedit level:\s*(.+)", text),
            "hk_style": _search(r"Human Kinetics style:\s*(.+)", text),
            "endnote": _search(r"EndNote:\s*(.+)", text),
            "reference_style": _search(r"Reference style:\s*([^.\n]+)", text),
            "units_of_measure": _search(r"Units of measure:\s*(.+)", text),
            "pronouns": _search(r"Pronouns:\s*(.+)", text),
            "cross_ref_format": _search(r"Format for cross-refs:\s*(.+)", text),
            "items_to_cross_check": _search(r"Items to cross-check:\s*(.+)", text),
            "author_style": _search(r"Author style:\s*(.+)", text),
            "sensitivity_read": _search(r"Sensitivity read:\s*(.+)", text),
            "complex_equations": _search(r"Complex equations:\s*(.+)", text),
        },
        "composition": {
            "table_of_contents": _search(r"(?:Expanded )?Table of contents:\s*(.+)", text, re.IGNORECASE),
            "index": _search(r"(?:^Index:|General index/es:)\s*(.+)", text, re.MULTILINE),
        },
        "illustrations": {
            "breakdown": [n.clean(x) for x in illus.splitlines() if n.clean(x)],
            "total": n.to_int(_search(r"ILLUSTRATIONS.*?Total:\s*(\d+)", text, re.DOTALL)),
        },
        "author_photos": n.to_int(_search(r"AUTHOR-PROVIDED PHOTOS\s*Approx\. #:\s*(\d+)", text)),
        "search_photos": n.to_int(_search(r"SEARCH PHOTOS\s*Approx\. #:\s*(\d+)", text)),
        "epub": _search(r"EPUB\s*\n(.+)", text),
        "cover_design": _search(r"COVER DESIGN\s*\n(.+)", text),
    }

    if not release:
        warnings.append("No final release date found on the RFQ — set the Due date manually.")
    return {"fields": fields, "extras": extras, "warnings": warnings}
