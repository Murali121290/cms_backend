"""Local copy of PPH's Step 4 — Reference Colour Tagging Only.

The four modules and two JSON word lists are copied from the PPH project
(ReferenceConversion.py, ReferencesStructing.py, gemini_ref_converter.py,
ref_value_add.py). Only imports, the metadata cache path and one Word
compatibility fix differ, so a newer PPH version can be copied over again.

Only colour tagging is exposed here: conversion (Step 3) stays on PPH.
"""
import tempfile
from pathlib import Path

COLOR_LOG_MARKER = "colour only (Step 4)"


def _document_text(docx_path) -> list:
    """All text per paragraph, tracked insertions and deletions included."""
    from docx import Document
    from docx.oxml.ns import qn

    tags = (qn("w:t"), qn("w:delText"))
    return ["".join(t.text or "" for t in p.iter(*tags))
            for p in Document(str(docx_path)).element.body.iter(qn("w:p"))]


def tag_reference_colors(input_docx: str, output_docx: str) -> str:
    """Colour-tag every reference of input_docx into output_docx; returns the log text.

    The two paths may be the same. Raises if the document text would change."""
    import shutil
    from .ReferenceConversion import process_conversion

    with tempfile.TemporaryDirectory() as tmp:
        result = process_conversion(Path(input_docx), Path(tmp), color_only=True)
        if _document_text(input_docx) != _document_text(result["output_docx"]):
            raise RuntimeError("Colour tagging would have changed the document text; the file was not updated.")
        log_text = Path(result["log_file"]).read_text(encoding="utf-8")
        shutil.copyfile(result["output_docx"], output_docx)
    return log_text
