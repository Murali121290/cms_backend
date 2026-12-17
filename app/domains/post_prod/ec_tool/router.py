"""EC Tool: tagged chapter .docx files → WK Manuscript / Art / Permissions Log workbook."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.domains.auth.rbac_config import has_permission
from app.domains.auth.security import get_current_user_from_cookie

from . import ai_credits
from .art_files import match
from .castoff import TRIM_ESTIMATES, castoff
from .compare import compare
from .extract import ART_TYPES, ITEM_TYPES, analyze_files
from .preview import header_grids
from .xlsx_patch import HEADER_CELLS, TemplateError, fill_template

logger = logging.getLogger("app.post_prod.ec_tool")

MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_FILES = 300
TEMPLATE_PATH = Path(__file__).parent / "templates" / "WK_MS_Art_Perm_Log.xlsx"

router = APIRouter(prefix="/ec-tool", tags=["EC Tool"])


def check_access(user=Depends(get_current_user_from_cookie)):
    if not user or not (has_permission(user, "access_books_production") or has_permission(user, "access_journal_production")):
        raise HTTPException(status_code=403, detail="Access denied to the EC Tool.")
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


def _docx_only(uploads: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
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
                        if base.lower().endswith(".docx"):
                            out.append((base, z.read(info)))
            except zipfile.BadZipFile:
                raise HTTPException(status_code=400, detail=f"'{name}' is not a valid ZIP file.")
        elif low.endswith(".docx") and not os.path.basename(name).startswith("~$"):
            out.append((os.path.basename(name), data))
    if not out:
        raise HTTPException(status_code=400, detail="No .docx chapter files were uploaded.")
    if len(out) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"At most {MAX_FILES} chapter files per run.")
    return out


def _analyze(docs: list[tuple[str, bytes]], ai: bool = False) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="ec_tool_") as tmp:
        paths = []
        seen: set[str] = set()
        for name, data in docs:
            stem, n = name, 1
            while stem.lower() in seen:
                n += 1
                stem = f"{Path(name).stem} ({n}){Path(name).suffix}"
            seen.add(stem.lower())
            p = Path(tmp) / stem
            p.write_bytes(data)
            paths.append(p)
        chapters = analyze_files(paths, ai=ai)
    # duplicate chapter numbers: the later file is not written
    counts: dict[int, int] = {}
    for c in chapters:
        if c.get("n") is not None:
            counts[c["n"]] = counts.get(c["n"], 0) + 1
    for c in chapters:
        if c.get("n") is not None and counts[c["n"]] > 1:
            c["flags"].append({"area": "Chapter list", "msg": f"Chapter {c['n']} appears in {counts[c['n']]} files — only one should be written.", "done": False})
    return chapters


@router.get("/options")
def options(user=Depends(check_access)):
    return {"item_types": ITEM_TYPES, "art_types": ART_TYPES, "template": TEMPLATE_PATH.name,
            "ai_available": ai_credits.available(), "ai_model": ai_credits.model_name(),
            "trim_estimates": TRIM_ESTIMATES}


_HEADER_CACHE: dict = {}


@router.get("/header-preview")
async def header_preview(user=Depends(check_access)):
    """Header blocks of the bundled template (MS LOG rows 1–11, Permissions Log rows 1–6) with their cell layout."""
    if "grids" not in _HEADER_CACHE:
        _HEADER_CACHE["grids"] = await run_in_threadpool(header_grids, TEMPLATE_PATH.read_bytes())
    return {"sheets": _HEADER_CACHE["grids"], "cells": HEADER_CELLS}


@router.post("/extract")
async def extract(files: list[UploadFile] = File(...), ai: bool = Form(False), user=Depends(check_access)):
    docs = _docx_only(await _read(files))
    if ai and not ai_credits.available():
        raise HTTPException(status_code=400, detail="The AI credit check is not set up on this server (no Gemini API key).")
    try:
        chapters = await run_in_threadpool(_analyze, docs, ai)
    except Exception as exc:  # pragma: no cover - surfaced to the UI
        logger.exception("EC Tool extract failed")
        raise HTTPException(status_code=500, detail=f"Extraction failed: {exc}")
    return {"chapters": chapters, "item_types": ITEM_TYPES, "art_types": ART_TYPES}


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
    tpl = await template.read() if template is not None and template.filename else TEMPLATE_PATH.read_bytes()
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
