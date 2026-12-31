"""EC Tool: tagged chapter .docx files → WK Manuscript / Art / Permissions Log workbook."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.domains.auth.rbac_config import has_ec_tool_access
from app.domains.auth.security import get_current_user_from_cookie

from . import ai_credits, convert, prev_log
from .art_files import match
from .grouping import group, merge
from .msp import MSP_METHODS, ROUNDING, apply_msp
from .castoff import TRIM_ESTIMATES, castoff
from .compare import compare
from .extract import ART_TYPES, ITEM_TYPES, analyze_files
from .preview import header_grids
from .xlsx_patch import HEADER_CELLS, TemplateError, fill_template

logger = logging.getLogger("app.post_prod.ec_tool")

MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_FILES = 600  # Gomella: 247 topic files in one book
# the bundled WK template; *.xlsx is git-ignored, so a server built from git may not have it — EC_TOOL_TEMPLATE points
# to a copy kept on the server (e.g. a mounted folder)
TEMPLATE_PATH = Path(os.getenv("EC_TOOL_TEMPLATE") or (Path(__file__).parent / "templates" / "WK_MS_Art_Perm_Log.xlsx"))
NO_TEMPLATE = ("The WK template (WK_MS_Art_Perm_Log.xlsx) is not installed on this server. Upload the template in step 1 "
               "(or the project), or ask the administrator to set EC_TOOL_TEMPLATE to its path.")


def template_bytes() -> bytes:
    """The bundled template, or a clear 503 instead of a crash when this server does not have it."""
    try:
        return TEMPLATE_PATH.read_bytes()
    except FileNotFoundError:
        logger.error("EC Tool template missing: %s", TEMPLATE_PATH)
        raise HTTPException(status_code=503, detail=NO_TEMPLATE)

router = APIRouter(prefix="/ec-tool", tags=["EC Tool"])


def check_access(user=Depends(get_current_user_from_cookie)):
    # Admins, and Project / Account Managers with the EC Tool's client (WKH) in their client access (User details)
    if not has_ec_tool_access(user):
        raise HTTPException(status_code=403, detail="The EC Tool is for Project Managers mapped to the WKH client in User details (client access).")
    return user


async def _read(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    out, total = [], 0
    for f in files:
        data = await f.read()
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="Upload is larger than 200 MB.")
        out.append((f.filename or "upload", data))
    return out


def _json_obj(text: str) -> dict:
    try:
        v = json.loads(text) if text and text.strip() else {}
    except ValueError:
        raise HTTPException(status_code=400, detail="Bad JSON in the form.")
    return v if isinstance(v, dict) else {}


def _safe_rel(name: str) -> str:
    """The file's path inside the upload ('Section I/A/x.docx'): folders kept, nothing that climbs out."""
    parts = [p for p in re.split(r"[\\/]+", name or "") if p and p not in (".", "..")]
    return "/".join(parts) or "upload"


SKIP_DIR = re.compile(r"(?i)(^|/)(__MACOSX|zz_?dnu|dnu|do not use)(/|$)")


def _word_files(uploads: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], list[str], list[str]]:
    """Word files of the upload as (path inside the upload, bytes); .doc converted to .docx.

    Returns (docs, converted paths, conversion errors).
    """
    docx: list[tuple[str, bytes]] = []
    doc: list[tuple[str, bytes]] = []

    def add(rel: str, data: bytes):
        base = os.path.basename(rel)
        if base.startswith(("~$", ".")) or SKIP_DIR.search(rel):
            return
        low = base.lower()
        if low.endswith(".docx"):
            docx.append((rel, data))
        elif low.endswith((".doc", ".rtf")):  # .rtf: art manuscripts with the figure legends (Barnum)
            doc.append((rel, data))

    for name, data in uploads:
        rel = _safe_rel(name)
        if rel.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    for info in z.infolist():
                        if not info.is_dir():
                            add(_safe_rel(info.filename), z.read(info))
            except zipfile.BadZipFile:
                raise HTTPException(status_code=400, detail=f"'{name}' is not a valid ZIP file.")
        else:
            add(rel, data)
    if not docx and not doc:
        raise HTTPException(status_code=400, detail="No Word chapter files (.docx / .doc) were uploaded.")
    if len(docx) + len(doc) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"At most {MAX_FILES} chapter files per run.")
    converted, errors = convert.doc_to_docx(doc)
    return docx + converted, [rel for rel, _ in converted], errors


def _analyze(docs: list[tuple[str, bytes]], ai: bool = False, converted: list[str] | None = None, layout: bool = False) -> list[dict]:
    """One result per file (not grouped), each with its path inside the upload ('rel')."""
    with tempfile.TemporaryDirectory(prefix="ec_tool_") as tmp:
        paths, rels = [], {}
        seen: set[str] = set()
        for rel, data in docs:
            name = os.path.basename(rel)
            stem, n = name, 1
            while stem.lower() in seen:
                n += 1
                stem = f"{Path(name).stem} ({n}){Path(name).suffix}"
            seen.add(stem.lower())
            p = Path(tmp) / stem
            p.write_bytes(data)
            paths.append(p)
            rels[str(p)] = rel
        files = analyze_files(paths, ai=ai, rels=rels, layout=layout)
    conv = set(converted or [])
    for f in files:
        f["converted"] = f.get("rel") in conv
        if f["converted"]:
            f["flags"].append({"area": "Chapter list", "msg": "Converted from .doc / .rtf to .docx before reading — check the counts", "done": False})
    return files


def _grouped(files: list[dict], structure: str | None = None, overrides: dict | None = None, naming: str = "id_title",
             msp: dict | None = None) -> dict:
    g = group(files, structure, overrides)
    chapters = merge(files, g, naming)
    apply_msp(chapters, msp)  # the book's MS-page method and rounding, on each sheet's raw counts
    counts: dict = {}
    for c in chapters:
        counts[c.get("sheet")] = counts.get(c.get("sheet"), 0) + 1
    for c in chapters:
        if counts.get(c.get("sheet"), 0) > 1:
            c["flags"].append({"area": "Chapter list", "msg": f"Sheet '{c['sheet']}' is used by {counts[c['sheet']]} chapters — only one is written.", "done": False})
    return {"grouping": g, "chapters": chapters}


@router.get("/options")
def options(user=Depends(check_access)):
    return {"item_types": ITEM_TYPES, "art_types": ART_TYPES, "template": TEMPLATE_PATH.name,
            "ai_available": ai_credits.available(), "ai_model": ai_credits.model_name(),
            "trim_estimates": TRIM_ESTIMATES, "msp_methods": MSP_METHODS, "msp_rounding": ROUNDING,
            "doc_conversion": convert.available()}


_HEADER_CACHE: dict = {}


@router.get("/header-preview")
async def header_preview(user=Depends(check_access)):
    """Header blocks of the bundled template (MS LOG rows 1–11, Permissions Log rows 1–6) with their cell layout."""
    if "grids" not in _HEADER_CACHE:
        _HEADER_CACHE["grids"] = await run_in_threadpool(header_grids, template_bytes())
    return {"sheets": _HEADER_CACHE["grids"], "cells": HEADER_CELLS}


@router.post("/extract")
async def extract(files: list[UploadFile] = File(...), ai: bool = Form(False), structure: str = Form(""), naming: str = Form("id_title"), msp: str = Form(""),
                  user=Depends(check_access)):
    uploads = await _read(files)
    if ai and not ai_credits.available():
        raise HTTPException(status_code=400, detail="The AI credit check is not set up on this server (no Gemini API key).")
    docs, converted, conv_errors = await run_in_threadpool(_word_files, uploads)
    if not docs:
        raise HTTPException(status_code=400, detail="No readable Word files: " + "; ".join(conv_errors[:5]))
    try:
        layout = (_json_obj(msp) or {}).get("method") == "layout"  # lay out a standard-format copy only when the book counts that way
        per_file = await run_in_threadpool(_analyze, docs, ai, converted, layout)
        grouped = _grouped(per_file, structure or None, None, naming, _json_obj(msp))
    except Exception as exc:  # pragma: no cover - surfaced to the UI
        logger.exception("EC Tool extract failed")
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}")
    return {"chapters": grouped["chapters"], "files": per_file, "grouping": grouped["grouping"],
            "conversion": {"converted": len(converted), "errors": conv_errors},
            "item_types": ITEM_TYPES, "art_types": ART_TYPES}


class RegroupIn(BaseModel):
    files: list[dict] = []  # the per-file results /extract returned
    structure: str = ""  # ch | sec | roll ('' = detect)
    overrides: dict = {}  # {path in upload: {"role": …, "sheet": …}}
    msp: dict = {}  # {"method": words|chars|word_pages|std, "per_page": 250, "round": 1|2|4|0}
    naming: str = "id_title"  # section sheets: "id_title" (1.1 Mental status exam) or "id" (4.3)


@router.post("/regroup")
def regroup(body: RegroupIn, user=Depends(check_access)):
    """Files → sheets again after the user changed the structure, a file's role or its sheet (no re-reading)."""
    return _grouped(body.files, body.structure or None, body.overrides, body.naming, body.msp)


class CastoffIn(BaseModel):
    chapters: list[dict] = []
    book: dict = {}


@router.post("/castoff")
def castoff_preview(body: CastoffIn, user=Depends(check_access)):
    """The MS LOG cast-off (I5–I11, column R) for edited spec values, without building the workbook again."""
    return castoff(body.chapters, body.book)


class ArtMatchIn(BaseModel):
    chapters: list[dict] = []
    files: list[dict] = []  # [{name, h, assign_ch?, assign?, part?, skip?}] — header numbers only, never the files


@router.post("/art-match")
def art_match(body: ArtMatchIn, user=Depends(check_access)):
    """Match art files (read in the browser) to the art-log figures: suggested type, size, checks."""
    if len(body.files) > 5000:
        raise HTTPException(status_code=400, detail="Too many art files in one run (limit 5000).")
    return match(body.chapters, body.files)


@router.post("/pickups")
async def pickups(
    chapters: str = Form(...),
    pattern: str = Form(""),
    path: str = Form(""),
    file: UploadFile | None = File(None),
    author: str = Form(""),  # typed by the user when the old log has none (Hall's log: no ISBN in the header)
    isbn: str = Form(""),
    user=Depends(check_access),
):
    """Pickup suggestions (art log column H) from the previous edition's log, given as a file or a shared-folder path."""
    try:
        data = json.loads(chapters)
        if not isinstance(data, list):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="'chapters' must be the JSON list from /extract.")
    try:
        if file is not None and file.filename:
            raw = await file.read()
            if len(raw) > prev_log.MAX_BYTES:
                raise prev_log.PrevLogError("That file is larger than 60 MB.")
            source = file.filename
        elif path.strip():
            raw = await run_in_threadpool(prev_log.read_path, path)
            source = path.strip()
        else:
            raise prev_log.PrevLogError("Give the previous edition's log: a path or a file.")
        prev = await run_in_threadpool(prev_log.read_log, raw, os.path.basename(source))
    except prev_log.PrevLogError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if author.strip():
        prev["author"] = prev["surname"] = author.strip()
    if isbn.strip():
        prev["isbn"] = re.sub(r"[\s\-]", "", isbn.strip())
    res = prev_log.suggest(data, prev, pattern or prev_log.DEFAULT_PATTERN)
    summary = {k: prev[k] for k in ("title", "isbn", "author", "surname", "n_art", "n_perm", "n_chapters")}
    return {"source": source, "prev": summary, "pattern": pattern or prev_log.DEFAULT_PATTERN, **res}


@router.post("/build")
async def build(
    chapters: str = Form(...),
    book: str = Form(""),
    template: UploadFile | None = File(None),
    expected: UploadFile | None = File(None),
    user=Depends(check_access),
):
    try:
        data = json.loads(chapters)
        if isinstance(data, dict):
            data = data.get("chapters", [])
        if not isinstance(data, list):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="'chapters' must be the JSON list returned by /extract.")
    try:
        details = json.loads(book) if book.strip() else {}
        if not isinstance(details, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="'book' must be a JSON object of book details.")
    tpl = await template.read() if template is not None and template.filename else template_bytes()
    exp = await expected.read() if expected is not None and expected.filename else None
    try:
        result = await run_in_threadpool(fill_template, tpl, data, details, True)
    except TemplateError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    comparison = None
    if exp:
        try:
            comparison = await run_in_threadpool(compare, data, exp)
        except Exception as exc:
            comparison = {"error": f"Could not read the expected workbook: {exc}"}
    name = f"EC_Log_{datetime.now():%d-%b-%y}.xlsx"
    return {
        "filename": name,
        "xlsx_base64": base64.b64encode(result["xlsx"]).decode("ascii"),
        "writes": result["writes"],
        "warnings": result["warnings"],
        "sanity": result["sanity"],
        "grids": result["grids"],
        "castoff": castoff(data, details),
        "comparison": comparison,
        "chapters": data,
    }
