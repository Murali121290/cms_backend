"""Entry point for PO/RFQ extraction: detect template, dispatch to its parser.

Used by POST /projects/extract-po (app/routers/api_v2.py). Never raises for a
recognized-but-malformed or entirely unrecognized file — callers always get a well-formed
result with `fields` possibly empty and `warnings` explaining why, so the Create Project
page can fall back to plain manual entry.
"""
from __future__ import annotations

import openpyxl
import pdfplumber

from app.domains.projects.po_intake import detect
from app.domains.projects.po_intake.parsers import (
    artech_house,
    bep,
    human_kinetics,
    jbl,
    kendall_hunt,
    springer,
    wk_blf,
    wk_blf_pdf,
    wk_lww,
    wk_project_checklist,
)

_UNRECOGNIZED_WARNING = "Unrecognized PO template — please fill in the form manually."


def _empty_result(template: str, warnings: list[str] | None = None) -> dict:
    return {
        "fields": {},
        "extras": {},
        "template_detected": template,
        "warnings": warnings or [_UNRECOGNIZED_WARNING],
    }


def extract_po(file_path: str, filename: str) -> dict:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext == "pdf":
        try:
            with pdfplumber.open(file_path) as pdf:
                text = "\n".join((page.extract_text() or "") for page in pdf.pages)
        except Exception as exc:
            return _empty_result(detect.UNKNOWN, [f"Could not read PDF: {exc}"])

        template = detect.detect_pdf_template(text)
        parser = {
            detect.WK_LWW: wk_lww,
            detect.WK_PROJECT_CHECKLIST: wk_project_checklist,
            detect.KENDALL_HUNT: kendall_hunt,
            detect.WK_BLF: wk_blf_pdf,
            detect.HUMAN_KINETICS: human_kinetics,
        }.get(template)
        if not parser:
            return _empty_result(detect.UNKNOWN)

        try:
            parsed = parser.parse(file_path)
        except Exception as exc:
            return _empty_result(template, [f"Recognized as {detect.TEMPLATE_LABELS[template]} but failed to parse it: {exc}"])

        return {**parsed, "template_detected": template}

    if ext in ("xlsx", "xlsm"):
        try:
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            sheet_names = wb.sheetnames
            # Sample text from first 2 sheets / first 50 rows to detect vendor content
            sample_words: list[str] = []
            for sname in sheet_names[:2]:
                ws = wb[sname]
                for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if r_idx > 50:
                        break
                    for val in row:
                        if val is not None:
                            sample_words.append(str(val))
            sample_text = " ".join(sample_words)
        except Exception as exc:
            return _empty_result(detect.UNKNOWN, [f"Could not read spreadsheet: {exc}"])

        template = detect.detect_xlsx_template(filename, sheet_names, sample_text=sample_text)
        if template not in (detect.ARTECH_HOUSE, detect.BEP, detect.WK_BLF):
            return _empty_result(detect.UNKNOWN)

        try:
            if template == detect.WK_BLF:
                parser = wk_blf
            elif template == detect.ARTECH_HOUSE:
                parser = artech_house
            else:
                parser = bep
            parsed = parser.parse(file_path)
        except Exception as exc:
            return _empty_result(template, [f"Recognized as {detect.TEMPLATE_LABELS[template]} but failed to parse it: {exc}"])

        return {**parsed, "template_detected": template}

    if ext in ("docx", "doc"):
        try:
            import docx
            doc = docx.Document(file_path)
            full_text = "\n".join(p.text for p in doc.paragraphs)
            for table in doc.tables:
                for row in table.rows:
                    full_text += "\n" + " ".join(c.text for c in row.cells)
        except Exception as exc:
            return _empty_result(detect.UNKNOWN, [f"Could not read Word document: {exc}"])

        template = detect.detect_docx_template(full_text, filename)
        parser = {detect.SPRINGER: springer, detect.JBL: jbl}.get(template)
        if not parser:
            return _empty_result(detect.UNKNOWN)

        try:
            parsed = parser.parse(file_path)
        except Exception as exc:
            return _empty_result(template, [f"Recognized as {detect.TEMPLATE_LABELS[template]} but failed to parse it: {exc}"])

        return {**parsed, "template_detected": template}

    return _empty_result(detect.UNKNOWN, [f"Unsupported file type '.{ext}' — please upload a .pdf, .xlsx, or .docx PO file."])
