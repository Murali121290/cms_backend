"""Backlist Hub: EOC Builder — previous-edition RTF/DOCX + answer keys → EOC Word files."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import zipfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from app.domains.auth.rbac_config import has_post_prod_access
from app.domains.auth.security import get_current_user_from_cookie

from .answer_key import AnswerKey, chapter_from_name, read_answer_key
from .builder import (
    BuildLog, BuildOptions, build_docx, count_check, count_error_docx, match_answers, output_name, plan_sections,
)
from .extract import extract
from .rtf_reader import read_source

logger = logging.getLogger("app.post_prod.eoc_builder")

MAX_TOTAL_BYTES = 150 * 1024 * 1024
MAX_FILES = 300
PREFIX_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
SOURCE_EXT = (".rtf", ".docx")
KEY_EXT = (".docx", ".pdf", ".rtf", ".txt")

router = APIRouter(prefix="/eoc-builder", tags=["EOC Builder"])


def check_post_prod_access(user=Depends(get_current_user_from_cookie)):
    if not user or not has_post_prod_access(user):
        raise HTTPException(status_code=403, detail="Access denied to Post Production / Backlist.")
    return user


def _expand(uploads: list[tuple[str, bytes]], allowed: tuple[str, ...], what: str) -> list[tuple[str, bytes]]:
    out: list[tuple[str, bytes]] = []
    for name, data in uploads:
        low = name.lower()
        if low.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for info in z.infolist():
                        base = os.path.basename(info.filename)
                        if info.is_dir() or "__MACOSX" in info.filename or base.startswith(("~$", ".")):
                            continue
                        if base.lower().endswith(allowed):
                            out.append((base, z.read(info)))
            except zipfile.BadZipFile:
                raise HTTPException(status_code=400, detail=f"'{name}' is not a valid ZIP file.")
        elif low.endswith(allowed):
            if not os.path.basename(name).startswith("~$"):
                out.append((os.path.basename(name), data))
        else:
            raise HTTPException(status_code=400, detail=f"'{name}' is not a supported {what} file ({', '.join(allowed)} or .zip).")
    return out


MAX_MAP_PAIRS = 50
MAX_HEADING_LEN = 120


def _parse_heading_map(raw: str) -> list[dict]:
    """Validate the optional heading mapping (JSON list of {source, key})."""
    if not raw or not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Heading mapping must be a JSON list of {source, key} pairs.")
    if not isinstance(data, list):
        raise HTTPException(status_code=400, detail="Heading mapping must be a JSON list of {source, key} pairs.")
    pairs = []
    for item in data:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="Each heading-mapping entry needs 'source' and 'key'.")
        src, dst = str(item.get("source") or "").strip(), str(item.get("key") or "").strip()
        if not src and not dst:
            continue  # empty row on the page
        if not src or not dst:
            raise HTTPException(status_code=400, detail="Each heading-mapping pair needs both headings.")
        if len(src) > MAX_HEADING_LEN or len(dst) > MAX_HEADING_LEN:
            raise HTTPException(status_code=400, detail=f"Headings in the mapping are limited to {MAX_HEADING_LEN} characters.")
        pairs.append({"source": src, "key": dst})
    if len(pairs) > MAX_MAP_PAIRS:
        raise HTTPException(status_code=400, detail=f"At most {MAX_MAP_PAIRS} heading pairs.")
    return pairs


async def _read_all(files: list[UploadFile], budget: list[int]) -> list[tuple[str, bytes]]:
    out = []
    for f in files or []:
        data = await f.read()
        budget[0] += len(data)
        if budget[0] > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="Upload exceeds the 150 MB limit.")
        out.append((f.filename or "upload", data))
    return out


@router.post("/build")
async def build(
    source_files: list[UploadFile] = File(...),
    answer_keys: list[UploadFile] = File(default=[]),
    reference_prefix: str = Form(...),
    heading_map: str = Form(""),
    user=Depends(check_post_prod_access),
):
    """Build one EOC Word file per previous-edition chapter, pairing each with its
    answer key by chapter number. Question-file headings must match the key's
    headings (same words), optionally through ``heading_map`` — a JSON list of
    {"source": "<heading in question file>", "key": "<heading in answer key>"}.
    Returns a per-chapter log, the validator report for the built files, and a
    ZIP (Word files + error reports + Excel build report)."""
    from app.domains.post_prod.eoc_validator.parser import parse_docx
    from app.domains.post_prod.eoc_validator.report import build_report, to_xlsx
    from app.domains.post_prod.eoc_validator.rules import check_run

    prefix = reference_prefix.strip()
    if not prefix or not PREFIX_RE.match(prefix):
        raise HTTPException(status_code=400, detail="Reference prefix is required (letters, digits, '_' or '-' only), e.g. cdev2028_eoc.")
    hmap = _parse_heading_map(heading_map)
    opts = BuildOptions()  # fixed EOC style

    budget = [0]
    sources = _expand(await _read_all(source_files, budget), SOURCE_EXT, "previous-edition")
    key_files = _expand(await _read_all(answer_keys, budget), KEY_EXT, "answer-key")
    if not sources:
        raise HTTPException(status_code=400, detail="No .rtf or .docx previous-edition files found in the upload.")
    if len(sources) + len(key_files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Too many files; the limit is {MAX_FILES}.")

    # Read keys and index them by chapter
    keys: dict[int, AnswerKey] = {}
    key_list: list[dict] = []
    for name, data in key_files:
        try:
            k = read_answer_key(data, name)
        except Exception as exc:
            logger.warning("EOC builder could not read key %s: %s", name, exc)
            key_list.append({"file": name, "chapter": None, "error": f"Could not read: {exc}"})
            continue
        key_list.append({
            "file": name, "chapter": k.chapter, "title": k.chapter_title,
            "sections": [{"name": s.name, "workbook": s.is_workbook, "answers": s.answerable} for s in k.sections],
            "unreadable": k.unreadable[:10],
        })
        if k.chapter is not None:
            if k.chapter in keys:
                key_list[-1]["error"] = f"Duplicate key for chapter {k.chapter} — {keys[k.chapter].filename} is used"
            else:
                keys[k.chapter] = k

    logs: list[dict] = []
    built: list[tuple[str, bytes]] = []
    error_files: list[tuple[str, bytes]] = []
    used_keys: set[int] = set()
    used_names: set[str] = set()
    for i, (name, data) in enumerate(sorted(sources, key=lambda s: (chapter_from_name(s[0]) or 10**6, s[0])), 1):
        chapter = chapter_from_name(name)
        key = keys.get(chapter) if chapter is not None else None
        out_name = output_name(prefix, chapter, i)
        if out_name in used_names:
            out_name = out_name.replace(".docx", f"_{i}.docx")
        used_names.add(out_name)
        log = BuildLog(name, key.filename if key else None, out_name, chapter)
        try:
            ex = extract(read_source(data, name))
            if key is not None:
                used_keys.add(chapter)
            # Answers only when the headings match the key and the counts are equal.
            ok, log.source_count, log.key_count, log.count_rows = count_check(ex, key, hmap, opts)
            if key is not None:
                plan = plan_sections(ex, key, hmap, opts)
                log.heading_errors = list(plan.heading_errors)
                log.mapped_headings = list(plan.mapped)
            log.questions = len(ex.questions)
            log.skipped_open = len(ex.skipped)
            log.skipped_sections = sorted({q.section for q in ex.skipped if q.section})
            if not ok:
                # Heading or count error (or no key): build the Word file WITHOUT any
                # * answer marks, plus a Word error report.
                if key is None:
                    log.problems.append("No answer key found for this chapter (matched by chapter number) — built without * answers")
                elif not ex.questions:
                    log.problems.append("No multiple-choice / True-False / matching questions found in this file")
                elif log.heading_errors:
                    log.problems.append("Headings do not match the answer key — built without * answers")
                    log.problems.extend(f"  {he}" for he in log.heading_errors)
                else:
                    log.problems.append(
                        f"{log.source_count} question(s) in the source but {log.key_count} answer(s) in the key "
                        "— built without * answers"
                    )
                    for r in log.count_rows:
                        if r["difference"]:
                            log.problems.append(
                                f"  {r['source_section']} ({r['source_questions']}) vs {r['key_section']} ({r['key_answers']})"
                            )
                if ex.questions:
                    docx_bytes = build_docx(ex, {}, prefix, chapter, log,
                                            header_text=key.chapter_title if key else "", options=opts)
                    built.append((out_name, docx_bytes))
                    log.built = True
                log.answers_included = False
                err_name = out_name.replace(".docx", "_COUNT_ERROR.docx")
                error_files.append((err_name, count_error_docx(ex, key, log)))
                log.error_report = err_name
            else:
                answers = match_answers(ex, key, log, hmap, opts)
                docx_bytes = build_docx(ex, answers, prefix, chapter, log, header_text=key.chapter_title, options=opts)
                built.append((out_name, docx_bytes))
                log.built = True
                log.answers_included = True
        except Exception as exc:
            logger.warning("EOC builder failed on %s: %s", name, exc, exc_info=True)
            log.problems.append(f"Could not build this file: {exc}")
        logs.append(log.to_dict())

    unused_keys = [k.filename for ch, k in sorted(keys.items()) if ch not in used_keys]

    # Validate what was built
    parsed = [parse_docx(b, n) for n, b in built]
    issues = check_run(parsed, prefix)
    report = build_report(parsed, issues, prefix)
    for row in report["files"]:
        lg = next((l for l in logs if l["output"] == row["file"]), None)
        if lg:
            row["source"], row["key"] = lg["source"], lg["key"]

    xlsx = _build_xlsx(report, logs, key_list, unused_keys, to_xlsx)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in built:
            z.writestr(n, b)
        for n, b in error_files:
            z.writestr(f"errors/{n}", b)
        z.writestr("EOC_Build_Report.xlsx", xlsx)

    stem = re.sub(r"_(eoc|eol)$", "", prefix, flags=re.I) or "eoc"
    return JSONResponse({
        "builds": logs,
        "keys": key_list,
        "unused_keys": unused_keys,
        "report": report,
        "artifacts": {
            "zip_base64": base64.b64encode(zbuf.getvalue()).decode("ascii"),
            "zip_name": f"{stem}_eoc_built.zip",
            "xlsx_base64": base64.b64encode(xlsx).decode("ascii"),
        },
    })


def _build_xlsx(report: dict, logs: list[dict], keys: list[dict], unused_keys: list[str], to_xlsx) -> bytes:
    """Validator Excel report + a 'Build log' sheet."""
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = load_workbook(io.BytesIO(to_xlsx(report)))
    ws = wb.create_sheet("Build log", 0)
    head = ["Source file", "Answer key", "Status", "Output file", "Questions in source", "Answers in key",
            "Answered", "Answers missing (Q#)", "Learning Outcome missing (Q#)", "Open-ended skipped",
            "Section pairing", "Problems"]
    ws.append(head)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E2E8F0")
    red, green = PatternFill("solid", fgColor="FDE2E1"), PatternFill("solid", fgColor="DCFCE7")
    for lg in logs:
        if lg["built"] and lg["answers_included"]:
            status = "BUILT"
        elif lg["built"]:
            status = "BUILT — NO ANSWERS"
        else:
            status = "NOT BUILT"
        files_out = lg["output"] if lg["built"] else "—"
        if lg["error_report"]:
            files_out += f"\nerrors/{lg['error_report']}"
        ws.append([
            lg["source"], lg["key"] or "— none —", status, files_out,
            lg["source_count"], lg["key_count"], lg["answered"],
            ", ".join(map(str, lg["missing_answers"])) if lg["answers_included"] else "all (no answers)",
            ", ".join(map(str, lg["missing_lo"])),
            lg["skipped_open"], "; ".join(lg["section_pairs"]), "\n".join(lg["problems"]),
        ])
        ws.cell(ws.max_row, 3).fill = green if status == "BUILT" else red
    for name in unused_keys:
        ws.append(["— no source —", name, "NOT BUILT", "—", "", "", "", "", "", "", "", "Answer key has no matching source file"])
        ws.cell(ws.max_row, 3).fill = red
    for i, w in enumerate([22, 28, 12, 34, 12, 12, 10, 18, 18, 12, 45, 70], 1):
        ws.column_dimensions[chr(64 + i)].width = w
    for row in ws.iter_rows(min_row=2):
        row[11].alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
