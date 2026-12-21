"""EPUB Validator FastAPI router.

Provides two groups of endpoints:

  1. Project CRUD  — /projects  (new, mirrors Word Conversion pattern)
  2. Validator workspace — /validate, /file-data, /ace, /pdf, /export
     (unchanged; keyed by folder_name which links project → disk)
"""
import asyncio
import io
import logging
import os
import shutil
import zipfile
from fastapi import APIRouter, Depends, Form, Query, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, Response
from pathlib import Path
from typing import Optional
from datetime import datetime
from pydantic import BaseModel
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

from app.database import get_db
from app.domains.auth.security import get_current_user_from_cookie, get_user_full_name
from app.domains.auth.rbac_config import has_post_prod_access

from .services.upload_service import process_upload, get_extract_files, UPLOAD_DIR, EXTRACT_DIR
from .services.validate_service import validate_epub as _validate_epub_legacy
from .engine.runner import validate_epub as _validate_epub_v2
from .services import ev_projects_db
from .services.export_config import get_export_filename
from .services.pdf_service import find_pdf_page, render_pdf_page, get_chapter_pdf
from .services.ace_service import (
    run_ace,
    get_cached_report as get_cached_ace_report,
    html_report_dir as ace_html_report_dir,
    get_ace_report_zip_path,
)

from .services.epubcheck_service import (
    run_epubcheck_report,
    get_cached_epubcheck_report,
    generate_epubcheck_txt_report,
)
from .services.summary_service import extract_epub_summary


def _select_validate_epub():
    """Return v2 (default) or legacy engine based on EPUB_VALIDATOR_ENGINE env var."""
    return (
        _validate_epub_legacy
        if os.getenv("EPUB_VALIDATOR_ENGINE") == "legacy"
        else _validate_epub_v2
    )


def check_post_prod_access(user=Depends(get_current_user_from_cookie)):
    if not user or not has_post_prod_access(user):
        raise HTTPException(
            status_code=403, detail="Access denied to Post Production / Backlist."
        )
    return user


router = APIRouter(
    prefix="/post-prod/epub-validator",
    tags=["EPUB Validator"],
)


# ── Pydantic bodies ──────────────────────────────────────────────────────────

class ExportRequest(BaseModel):
    failed: int = 0
    warnings: int = 0
    pending: int = 0
    force: bool = False


class SaveFileRequest(BaseModel):
    content: str


class RenameFileRequest(BaseModel):
    new_name: str


# ════════════════════════════════════════════════════════════════════════════
# 1.  Project CRUD
# ════════════════════════════════════════════════════════════════════════════

@router.get("/health")
def health_check():
    return {"status": "healthy"}


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    """List all non-deleted EV projects (newest first)."""
    return ev_projects_db.list_projects(db)


@router.get("/projects/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db)):
    project = ev_projects_db.get_project_by_id(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.post("/projects")
async def create_project(
    client: str = Form(...),
    client_code: str = Form(""),
    project_name: str = Form(...),
    isbn: Optional[str] = Form(None),
    eisbn: Optional[str] = Form(None),
    copyright_year: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    # Check if an active (non-deleted) project with the same name already exists
    existing = ev_projects_db.get_project_by_folder(db, project_name.strip())
    if existing:
        raise HTTPException(
            status_code=400,
            detail=f"{project_name.strip()} already present"
        )

    result = await process_upload(
        file,
        db=db,
        user_id=user.id if user else None,
        client=client,
        client_code=client_code or None,
        project_name=project_name,
    )

    if not result.get("status"):
        raise HTTPException(status_code=400, detail=result.get("message", "Upload failed"))

    project = ev_projects_db.create_project(
        db,
        client=client,
        client_code=client_code or None,
        project_name=project_name,
        folder_name=result["folder_name"],
        epub_path=result["epub_extract_path"],
        total_files=result.get("total_files", 0),
        user_id=user.id if user else None,
        isbn=isbn,
        eisbn=result.get("eisbn_extracted") or eisbn,
        copyright_year=copyright_year,
        language=result.get("language"),
    )
    return {"message": "Project created successfully", "project": project}


class ProjectUpdateRequest(BaseModel):
    assignee: Optional[str] = None
    isbn: Optional[str] = None
    eisbn: Optional[str] = None
    copyright_year: Optional[str] = None
    language: Optional[str] = None


@router.put("/projects/{project_id}")
def update_project(
    project_id: int,
    body: ProjectUpdateRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    project = ev_projects_db.update_project(
        db,
        project_id,
        assignee=body.assignee,
        isbn=body.isbn,
        eisbn=body.eisbn,
        copyright_year=body.copyright_year,
        language=body.language,
        user_id=getattr(user, "id", None),
        username=get_user_full_name(user) or getattr(user, "username", None) or getattr(user, "user_name", None),
    )
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    # Find project to get folder_name for disk cleanup
    project = ev_projects_db.get_project_by_id(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    removed = ev_projects_db.hard_delete_project(
        db, project_id=project_id
    )
    if not removed:
        raise HTTPException(status_code=404, detail="Project not found")

    # Clean up disk synchronously
    folder_path = Path(UPLOAD_DIR) / project["folder_name"]
    if folder_path.exists():
        try:
            shutil.rmtree(str(folder_path))
        except Exception as e:
            print(f"Failed to delete directory {folder_path}: {e}")

    return {"status": True, "message": "Project deleted"}


@router.get("/categories")
def get_available_categories(customer: str = Query(None, description="Customer code to fetch rules for")):
    """Return a list of unique rule categories available for the given customer (plus general rules)."""
    from .engine import loader
    general_rules = loader.load_general()
    customer_rules = loader.load_customer(customer) if customer else []
    
    categories = set()
    for rule in general_rules + customer_rules:
        if rule.get("enabled", True):
            categories.add(rule.get("category", "General Check"))
            
    return {"status": True, "categories": sorted(list(categories))}


# ════════════════════════════════════════════════════════════════════════════
# 2.  Validator workspace  (keyed by folder_name — unchanged contract)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/file-data/{folder_name}")
def list_files(folder_name: str):
    return get_extract_files(folder_name)


@router.get("/validate/{folder_name}/summary")
def get_epub_summary(folder_name: str, refresh: bool = False):
    """Return structural summary (tables, figures, chapters)."""
    return extract_epub_summary(folder_name, refresh=refresh)


@router.get("/file-data/{folder_name}/{file_path:path}")
async def get_file_content(folder_name: str, file_path: str):
    base = (Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR / "epub").resolve()
    target = (base / file_path).resolve()
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target)


@router.put("/file-data/{folder_name}/{file_path:path}")
async def save_file_content(
    folder_name: str,
    file_path: str,
    body: SaveFileRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    base = (Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR / "epub").resolve()
    target = (base / file_path).resolve()
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    await asyncio.to_thread(target.write_text, body.content, encoding="utf-8")

    # Repack extracted files into .epub zip and save to output directory
    try:
        from .services.repack_service import repack_epub
        await asyncio.to_thread(repack_epub, folder_name)
    except Exception:
        pass

    # Clear the summary cache so it regenerates on next read
    cache_path = (Path(UPLOAD_DIR) / folder_name / "summary_cache.json").resolve()
    if cache_path.exists():
        try:
            cache_path.unlink()
        except Exception:
            pass

    return {"status": True, "message": "File saved"}


@router.post("/replace-file/{folder_name}/{file_path:path}")
async def replace_file_content(
    folder_name: str,
    file_path: str,
    file: UploadFile = File(...),
    reason: str = Form(...),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    from .models import EvProject, EvHistory
    
    project = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    base = (Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR / "epub").resolve()
    target = (base / file_path).resolve()
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Original file not found")

    # Validate that the replacement file has the exact same extension as the original file
    orig_ext = Path(file_path).suffix.lower()
    upload_ext = Path(file.filename or "").suffix.lower()

    if orig_ext != upload_ext:
        raise HTTPException(
            status_code=400,
            detail=f"Extension mismatch: cannot replace '{orig_ext}' file with '{upload_ext}' file. Only the same file extension is allowed."
        )

    content = await file.read()
    await asyncio.to_thread(target.write_bytes, content)
    
    # Record history
    history = EvHistory(
        project_id=project.id,
        changed_by_id=user.id,
        changed_by_username=user.username,
        result_type="file_replacement",
        reason=f"Replaced {file_path}: {reason}"
    )
    db.add(history)
    db.commit()
    
    # Repack extracted files into .epub zip and save to output directory
    try:
        from .services.repack_service import repack_epub
        await asyncio.to_thread(repack_epub, folder_name)
    except Exception:
        pass
        
    # Clear the summary cache so it regenerates on next read
    cache_path = (Path(UPLOAD_DIR) / folder_name / "summary_cache.json").resolve()
    if cache_path.exists():
        try:
            cache_path.unlink()
        except Exception:
            pass

    return {"status": True, "message": "File replaced"}
@router.post("/file-data/{folder_name}/{file_path:path}/rename")
async def rename_file_content(
    folder_name: str,
    file_path: str,
    body: RenameFileRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    base = (Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR / "epub").resolve()
    target = (base / file_path).resolve()
    
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
        
    new_target = (target.parent / body.new_name).resolve()
    
    if not str(new_target).startswith(str(target.parent)):
        raise HTTPException(status_code=403, detail="Invalid new name")
        
    if new_target.exists() and str(new_target) != str(target):
         raise HTTPException(status_code=409, detail="A file with the new name already exists")
         
    target.rename(new_target)

    # Update file_mappings in project DB so the renamed file retains its classification
    try:
        from .models import EvProject
        project = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
        if project and project.file_mappings:
            old_name = target.name
            new_name = body.new_name
            mappings = dict(project.file_mappings)
            if old_name in mappings:
                category = mappings.pop(old_name)
                mappings[new_name] = category
                project.file_mappings = mappings
                db.commit()
    except Exception:
        pass

    # Repack extracted files into .epub zip and save to output directory
    try:
        from .services.repack_service import repack_epub
        await asyncio.to_thread(repack_epub, folder_name)
    except Exception:
        pass

    return {"status": True, "message": "File renamed successfully"}



@router.get("/pdf/{folder_name}")
async def get_pdf(folder_name: str):
    project_dir = (Path(UPLOAD_DIR) / folder_name).resolve()
    base = (project_dir / EXTRACT_DIR).resolve()
    pdf_path = (base / f"{folder_name}.pdf").resolve()
    if not str(pdf_path).startswith(str(base)):
        raise HTTPException(status_code=403, detail="Access denied")
    if not pdf_path.is_file():
        candidates = sorted(base.glob("*.pdf")) or sorted(project_dir.glob("*.pdf"))
        if candidates:
            pdf_path = candidates[0].resolve()
        else:
            raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(pdf_path, media_type="application/pdf")


@router.get("/pdf/{folder_name}/page")
async def get_pdf_page(folder_name: str, file: str = Query(...)):
    return await asyncio.to_thread(find_pdf_page, folder_name, file)


def _find_epub_file(folder_name: str) -> Path:
    project_dir = (Path(UPLOAD_DIR) / folder_name).resolve()
    if not project_dir.is_dir():
        raise HTTPException(status_code=404, detail="Project folder not found")
    for search_dir in (project_dir / "output", project_dir / EXTRACT_DIR, project_dir):
        if not search_dir.is_dir():
            continue
        direct = (search_dir / f"{folder_name}.epub").resolve()
        if direct.is_file() and str(direct).startswith(str(project_dir)):
            return direct
        for candidate in sorted(search_dir.glob("*.epub")):
            if candidate.is_file():
                return candidate.resolve()
    raise HTTPException(status_code=404, detail="EPUB file not found")


@router.get("/epub/{folder_name}")
async def get_epub(folder_name: str):
    epub_path = _find_epub_file(folder_name)
    return FileResponse(epub_path, media_type="application/epub+zip", filename=epub_path.name)


@router.get("/cover/{folder_name}")
async def get_cover(folder_name: str):
    project_dir = (Path(UPLOAD_DIR) / folder_name).resolve()
    if not project_dir.is_dir():
        raise HTTPException(status_code=404, detail="Project folder not found")
    for pattern in ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp"):
        for match in project_dir.rglob(pattern):
            if match.is_file() and str(match.resolve()).startswith(str(project_dir)):
                return FileResponse(match.resolve())
    raise HTTPException(status_code=404, detail="Cover image not found")


def _compare_pdf_and_epub(folder_name: str) -> dict:
    import difflib
    import re
    import zipfile
    from bs4 import BeautifulSoup
    import pymupdf

    base_extract = (Path(UPLOAD_DIR) / folder_name / EXTRACT_DIR).resolve()
    pdf_path = (base_extract / f"{folder_name}.pdf").resolve()
    if not pdf_path.is_file():
        project_dir = (Path(UPLOAD_DIR) / folder_name).resolve()
        pdf_candidates = sorted(base_extract.glob("*.pdf")) or sorted(project_dir.glob("*.pdf"))
        if pdf_candidates:
            pdf_path = pdf_candidates[0].resolve()
        else:
            raise HTTPException(status_code=404, detail="PDF not found")

    epub_path = _find_epub_file(folder_name)

    def _norm(text: str) -> str:
        t = (text or "").replace("\xad", "")
        t = re.sub(r"-\s+", "", t)
        t = re.sub(r"\s+", " ", t).strip()
        return re.sub(r"\s+([.!?,;:])", r"\1", t)

    def _key(text: str) -> str:
        return re.sub(r"[^\w\s]", "", text.lower()).strip()

    # Extract PDF text with page numbers
    pdf_pages: list[str] = []
    pdf_page_entries: list[tuple[int, str]] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for idx, page in enumerate(doc, start=1):
            t = _norm(page.get_text("text"))
            # Strip standalone page number at start or end of page text
            t = re.sub(r"^\d{1,4}\s+", "", t)
            t = re.sub(r"\s+\d{1,4}$", "", t)
            if t:
                pdf_pages.append(t)
                pdf_page_entries.append((idx, t))
    pdf_full = "\n".join(pdf_pages)
    pdf_words = pdf_full.split()

    # Extract EPUB text with hrefs
    epub_chapters: list[str] = []
    epub_chapter_entries: list[tuple[str, str]] = []
    with zipfile.ZipFile(str(epub_path), "r") as zf:
        html_names = [
            n for n in sorted(zf.namelist())
            if n.lower().endswith((".xhtml", ".html", ".htm"))
            and "__MACOSX" not in n
            and os.path.basename(n).lower() not in ("nav.xhtml", "nav.html")
        ]
        for name in html_names:
            try:
                raw = zf.read(name).decode("utf-8", errors="ignore")
                soup = BeautifulSoup(raw, "html.parser")
                for tag in soup(["script", "style"]):
                    tag.decompose()
                t = _norm(soup.get_text(" "))
                if t:
                    epub_chapters.append(t)
                    epub_chapter_entries.append((name, t))
            except Exception:
                continue
    epub_full = "\n".join(epub_chapters)
    epub_words = epub_full.split()

    # Compute similarity on all word sequences
    sm = difflib.SequenceMatcher(None, pdf_words, epub_words)
    similarity = round(sm.ratio() * 100, 1)

    # Line/sentence-level diff with page / href location
    pdf_sent_items: list[dict] = []
    for page_num, page_text in pdf_page_entries:
        for s in re.split(r"(?<=[.!?])\s+", page_text):
            s = s.strip()
            if s:
                pdf_sent_items.append({"text": s, "page": page_num})

    epub_sent_items: list[dict] = []
    for href, ch_text in epub_chapter_entries:
        for s in re.split(r"(?<=[.!?])\s+", ch_text):
            s = s.strip()
            if s:
                epub_sent_items.append({"text": s, "href": href})

    pdf_full_key = _key(pdf_full)
    epub_full_key = _key(epub_full)

    def _is_present(text: str, target_full_key: str) -> bool:
        k = _key(text)
        if not k:
            return True
        if k in target_full_key:
            return True
        words = k.split()
        if len(words) < 3:
            return False
        bigrams = [" ".join(words[i:i + 2]) for i in range(len(words) - 1)]
        hits = sum(1 for bg in bigrams if bg in target_full_key)
        return (hits / len(bigrams)) >= 0.5

    missing_in_epub = [
        item for item in pdf_sent_items
        if not _is_present(item["text"], epub_full_key)
    ]
    extra_in_epub = [
        item for item in epub_sent_items
        if not _is_present(item["text"], pdf_full_key)
    ]

    return {
        "folder_name": folder_name,
        "similarity_percent": similarity,
        "pdf_page_count": len(pdf_pages),
        "epub_chapter_count": len(epub_chapters),
        "pdf_word_count": len(pdf_words),
        "epub_word_count": len(epub_words),
        "missing_in_epub": missing_in_epub,
        "extra_in_epub": extra_in_epub,
    }


@router.get("/compare/{folder_name}")
async def compare_pdf_epub(folder_name: str):
    return await asyncio.to_thread(_compare_pdf_and_epub, folder_name)


@router.get("/pdf/{folder_name}/chapter")
async def get_chapter_pdf_endpoint(folder_name: str, file: str = Query(...)):
    try:
        path = await asyncio.to_thread(get_chapter_pdf, folder_name, file)
        return FileResponse(path, media_type="application/pdf")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="PDF not found")


@router.get("/pdf/{folder_name}/render")
async def render_pdf_page_endpoint(folder_name: str, page: int = Query(1)):
    try:
        png_bytes = await asyncio.to_thread(render_pdf_page, folder_name, page)
        return Response(content=png_bytes, media_type="image/png")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="PDF not found")


class SaveMappingsRequest(BaseModel):
    mappings: dict

def _customer_file_category(file_name: str, customer_cfg: dict, heuristics: list) -> str | None:
    """
    Customer-specific file classification (BOD). Returns a category, or None to fall back to the general rules.
    - Front Matter: base name matches front_matter_pattern (e.g. "A_...").
    - Chapters: base name matches chapter_pattern (e.g. "01_...").
      If check_back_matter_for_numbered is set and the name contains a Back Matter keyword for the book's
      language, it is Back Matter instead.
    """
    import re
    cfg = (customer_cfg or {}).get("file_classification") or {}
    base_name = os.path.basename(file_name or "")
    if not cfg or not base_name:
        return None
    front = cfg.get("front_matter_pattern")
    chapter = cfg.get("chapter_pattern")
    if front and re.match(front, base_name):
        return "Front Matter"
    if chapter and re.match(chapter, base_name):
        if cfg.get("check_back_matter_for_numbered"):
            lowered = base_name.lower()
            for heuristic in heuristics:
                if heuristic.get("category") == "Back Matter" and any(p in lowered for p in heuristic.get("patterns", [])):
                    return "Back Matter"
        return "Chapters"
    return None


@router.get("/projects/{folder_name}/mappings")
def get_file_mappings(folder_name: str, db: Session = Depends(get_db)):
    project = ev_projects_db.get_project_by_folder(db, folder_name)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    if project.file_mappings:
        return {"status": True, "mappings": project.file_mappings}
        
    # If language was not detected during upload, try detecting from OPF now
    if not project.language:
        try:
            import glob
            import xml.etree.ElementTree as ET
            # Search in epub_path if it's a directory, or search the project folder / extract folder
            search_dirs = []
            if project.epub_path:
                if os.path.isdir(project.epub_path):
                    search_dirs.append(project.epub_path)
                else:
                    search_dirs.append(os.path.dirname(project.epub_path))
            proj_root = os.path.join(UPLOAD_DIR, folder_name)
            if os.path.exists(proj_root):
                search_dirs.append(proj_root)

            opf_matches = []
            for s_dir in search_dirs:
                opf_matches = glob.glob(os.path.join(s_dir, "**", "*.opf"), recursive=True)
                if opf_matches:
                    break

            if opf_matches:
                tree = ET.parse(opf_matches[0])
                for elem in tree.getroot().iter():
                    if elem.tag.endswith("language") and elem.text and elem.text.strip():
                        project.language = elem.text.strip()
                        db.commit()
                        break
        except Exception:
            pass

    import json
    current_dir = os.path.dirname(os.path.abspath(__file__))
    classification_path = os.path.join(current_dir, "rules", "general", "classification.json")
    try:
        with open(classification_path, "r", encoding="utf-8") as f:
            classification = json.load(f)
    except FileNotFoundError:
        classification = {}

    # Determine language key (e.g. 'de' from 'de-DE' or 'de_AT')
    lang_code = (project.language or "en").strip().lower()
    short_lang = lang_code.split("-")[0].split("_")[0]

    # Support structured "languages" format with fallback to "en" or legacy "heuristics"
    if "languages" in classification:
        lang_dict = classification["languages"]
        heuristics = lang_dict.get(short_lang) or lang_dict.get(lang_code) or lang_dict.get("en", [])
    else:
        heuristics = classification.get("heuristics", [])

    customer_code = project.client_code or project.client
    from .engine import loader as _loader
    customer_cfg = _loader.load_customer_config(customer_code) if customer_code else {}
    files = get_extract_files(folder_name)
    mappings = {}
    for f in files.get("files", []):
        name = f.get("file_name", "").lower()
        path = f.get("path", "").lower()
        if not (name.endswith('.xhtml') or name.endswith('.html') or name.endswith('.htm')):
            continue
        if name == 'nav.xhtml' or name == 'nav.html' or name == 'nav.htm' or name == 'nav' or path.endswith('/nav.xhtml'):
            continue

        bod_category = _customer_file_category(f.get("file_name", ""), customer_cfg, heuristics)
        if bod_category:
            mappings[f.get("file_name")] = bod_category
            continue
        matched_category = "Not found"
        for heuristic in heuristics:
            if any(pattern in name for pattern in heuristic.get("patterns", [])):
                matched_category = heuristic.get("category", "Not found")
                break
        mappings[f.get("file_name")] = matched_category
        
    return {"status": True, "mappings": mappings}


@router.post("/projects/{folder_name}/mappings")
def save_file_mappings(
    folder_name: str, 
    body: SaveMappingsRequest, 
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie)
):
    project = ev_projects_db.get_project_by_folder(db, folder_name)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    project.file_mappings = body.mappings
    db.commit()
    return {"status": True, "message": "Mappings saved successfully."}


@router.get("/ace/{folder_name}")
def get_ace_report(folder_name: str):
    report = get_cached_ace_report(folder_name)
    if report is None:
        return {"status": False, "message": "No accessibility report yet."}
    return {"status": True, "report": report}


@router.post("/ace/{folder_name}")
async def run_ace_report(
    folder_name: str,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    report = await asyncio.to_thread(run_ace, folder_name)
    validation_status = (
        "pass"
        if isinstance(report, dict) and report.get("status") == "pass"
        else "fail"
    )
    ev_projects_db.update_validation_status(
        db, folder_name=folder_name, validation_status=validation_status
    )
    return {"status": True, "report": report}


@router.get("/ace/{folder_name}/report/{path:path}")
def get_ace_html_report(folder_name: str, path: str = "report.html"):
    if not path:
        path = "report.html"
    base = ace_html_report_dir(folder_name).resolve()
    target = (base / path).resolve()
    if base not in target.parents and target != base:
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Report file not found.")
    return FileResponse(target)


@router.get("/ace/{folder_name}/download-zip")
def download_ace_report_zip(folder_name: str):
    zip_path = get_ace_report_zip_path(folder_name)
    return FileResponse(
        zip_path,
        filename=f"{folder_name}-ace-report.zip",
        media_type="application/zip",
    )



@router.get("/epubcheck/{folder_name}")
def get_epubcheck_report_route(folder_name: str):
    report = get_cached_epubcheck_report(folder_name)
    if report is None:
        return {"status": False, "message": "No EPUBCheck report yet."}
    return {"status": True, "report": report}


@router.get("/epubcheck/{folder_name}/download-log")
def download_epubcheck_log_route(folder_name: str, db: Session = Depends(get_db)):
    txt_content, download_filename, _ = generate_epubcheck_txt_report(folder_name, db)
    return Response(
        content=txt_content,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{download_filename}"'
        },
    )


@router.post("/epubcheck/{folder_name}")
async def run_epubcheck_report_route(
    folder_name: str,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    report = await asyncio.to_thread(run_epubcheck_report, folder_name)
    return {"status": True, "report": report}


@router.post("/validate/{filename}/start")
async def start_validation(
    filename: str,
    file: str = Query(None),
    customer: str = Query(None, description="Override customer / client_code"),
    category: str = Query(None, description="Category of rules to validate"),
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Dispatch EPUB validation as a Celery background task.

    Returns immediately with a task_id. Poll
    GET /validate/{filename}/task-status/{task_id} to track progress.
    """
    from app.core.worker import run_epub_validation_task

    epub_folder = os.path.join(UPLOAD_DIR, filename, "extract", "epub")

    # Resolve customer from DB if not provided
    resolved_customer = customer
    if not resolved_customer:
        proj = ev_projects_db.get_project_by_folder(db, filename)
        if proj:
            resolved_customer = proj.client_code or proj.client

    user_id = getattr(user, "id", None)
    username = getattr(user, "username", None) or getattr(user, "user_name", None)

    task = run_epub_validation_task.delay(
        folder_name=filename,
        epub_folder=epub_folder,
        target_file=file,
        customer=resolved_customer,
        category=category,
        user_id=user_id,
        username=username,
    )
    return {"task_id": task.id, "status": "pending"}


@router.get("/validate/{filename}/task-status/{task_id}")
async def get_validation_task_status(filename: str, task_id: str):
    """Poll the status of a background EPUB validation task.

    Response shape:
      { "status": "pending" }
      { "status": "running", "rule_id": "URL002", "rule_name": "...", "index": 5, "total": 22 }
      { "status": "completed", "result": { ... } }
      { "status": "failed", "error": "..." }
    """
    import json
    from app.core.celery_app import celery_app
    from app.core.config import get_settings

    # Use a cached Redis client to avoid connection pool exhaustion
    global _redis_client
    if 'redis_lib' not in globals():
        import redis as redis_lib
    if globals().get('_redis_client') is None:
        settings = get_settings()
        globals()['_redis_client'] = redis_lib.from_url(settings.REDIS_URL)
    
    r = globals()['_redis_client']

    # 1. Check Redis progress key first (fast path — written by the task)
    raw = r.get(f"epub_progress:{task_id}")
    if raw:
        progress = json.loads(raw)
        if progress.get("status") in ("running", "failed"):
            return progress
        if progress.get("status") == "completed":
            # Fetch actual result from Celery backend
            task_result = celery_app.AsyncResult(task_id)
            result = task_result.result if task_result.ready() else None
            if isinstance(result, dict):
                result = _flag_ignored_issues(filename, result)
            return {"status": "completed", "result": result}

    # 2. Fall back to Celery task state
    task_result = celery_app.AsyncResult(task_id)
    state = task_result.state  # PENDING | STARTED | SUCCESS | FAILURE

    if state == "SUCCESS":
        result = task_result.result
        if isinstance(result, dict):
            result = _flag_ignored_issues(filename, result)
        return {"status": "completed", "result": result}
    if state == "FAILURE":
        return {"status": "failed", "error": str(task_result.result)}
    # PENDING or STARTED
    return {"status": "pending"}


@router.get("/validate/{filename}/latest")
def get_latest_validation(
    filename: str,
    db: Session = Depends(get_db),
):
    """Retrieve the latest stored validation result payload for a project."""
    run = ev_projects_db.get_latest_validation_run(db, filename)
    if not run:
        return {"status": False, "message": "No validation run history found."}
    
    # Flag ignored issues in the stored result
    run = _flag_ignored_issues(filename, run)
    return run

def _ignored_issue_key(rule_id, file_name, snippet, line_number) -> tuple[str, str, str, str]:
    """Normalize an ignored-issue key so None/missing line numbers match empty strings consistently."""
    ln_str = "" if line_number is None or line_number == "" else str(line_number)
    return (
        str(rule_id or ""),
        str(file_name or ""),
        str(snippet or ""),
        ln_str,
    )


def _flag_ignored_issues(folder_name: str, validation_result: dict) -> dict:
    import json
    import os
    from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
    ignored_file = os.path.join(UPLOAD_DIR, folder_name, "ignored_issues.json")
    ignored_map = {}
    if os.path.exists(ignored_file):
        try:
            with open(ignored_file, 'r', encoding='utf-8') as f:
                ignored_list = json.load(f)
                for item in ignored_list:
                    key = _ignored_issue_key(
                        item.get('rule_id'),
                        item.get('file_name'),
                        item.get('snippet'),
                        item.get('line_number'),
                    )
                    ignored_map[key] = item.get('reason', '')
        except Exception:
            pass

    files = validation_result.get("files", [])
    for file_entry in files:
        rule_id = file_entry.get("rule_id")
        file_details = file_entry.get("file_details", {})
        file_name = file_details.get("relative_path") or file_details.get("file_name")
        
        issues = file_entry.get("result", {}).get("issues", [])
        for issue in issues:
            issue_snippet = issue.get('snippet') or issue.get('extract') or issue.get('message') or ''
            key = _ignored_issue_key(rule_id, file_name, issue_snippet, issue.get('line_number'))
            if key in ignored_map:
                issue["is_ignored"] = True
                issue["ignore_reason"] = ignored_map[key]
            else:
                issue["is_ignored"] = False
            
    return validation_result


@router.get("/validate/{filename}")
async def validate_file(
    filename: str,
    file: str = Query(None),
    customer: str = Query(None, description="Override customer / client_code (v2 engine only)"),
    user=Depends(get_current_user_from_cookie),
):
    from app.database import SessionLocal
    epub_folder = os.path.join(UPLOAD_DIR, filename, "extract", "epub")
    engine = _select_validate_epub()

    # Automatically resolve customer/client_code from DB if not provided
    resolved_customer = customer
    if not resolved_customer:
        with SessionLocal() as db:
            proj = ev_projects_db.get_project_by_folder(db, filename)
            if proj:
                resolved_customer = proj.client_code or proj.client

    kwargs = {"epub_folder": epub_folder, "folder_name": filename, "target_file": file}
    if engine is _validate_epub_v2:
        kwargs["customer"] = resolved_customer
    result = await asyncio.to_thread(engine, **kwargs)


    user_id = getattr(user, "id", None)
    username = get_user_full_name(user) or getattr(user, "username", None) or getattr(user, "user_name", None)

    # Save full validation run snapshot to history table
    if isinstance(result, dict):
        with SessionLocal() as db:
            ev_projects_db.save_validation_run(
                db,
                folder_name=filename,
                validation_result=result,
                user_id=user_id,
                username=username,
            )
            ev_projects_db.update_project_status(db, filename, "completed", error=None)

    # Flag ignored issues before returning
    if isinstance(result, dict):
        result = _flag_ignored_issues(filename, result)

    return {"status": True, "result": result}


class IgnoreIssueRequest(BaseModel):
    rule_id: str
    file_name: str
    snippet: str
    line_number: Optional[int] = None
    reason: Optional[str] = ""

@router.post("/projects/{folder_name}/ignore_issue")
def ignore_issue(folder_name: str, payload: IgnoreIssueRequest):
    import json
    import os
    from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
    ignored_file = os.path.join(UPLOAD_DIR, folder_name, "ignored_issues.json")
    
    ignored_list = []
    if os.path.exists(ignored_file):
        try:
            with open(ignored_file, 'r', encoding='utf-8') as f:
                ignored_list = json.load(f)
        except Exception:
            pass
            
    payload_key = _ignored_issue_key(payload.rule_id, payload.file_name, payload.snippet, payload.line_number)
    for item in ignored_list:
        item_key = _ignored_issue_key(
            item.get("rule_id"),
            item.get("file_name"),
            item.get("snippet"),
            item.get("line_number"),
        )
        if item_key == payload_key:
            # Update reason if already exists
            item["reason"] = payload.reason or ""
            with open(ignored_file, 'w', encoding='utf-8') as f:
                json.dump(ignored_list, f, indent=2)
            return {"status": True, "message": "Updated ignore reason"}
            
    ignored_list.append(payload.model_dump())
    
    os.makedirs(os.path.dirname(ignored_file), exist_ok=True)
    with open(ignored_file, 'w', encoding='utf-8') as f:
        json.dump(ignored_list, f, indent=2)
        
    return {"status": True, "message": "Issue ignored"}


@router.post("/projects/{folder_name}/unignore_issue")
def unignore_issue(folder_name: str, payload: IgnoreIssueRequest):
    import json
    import os
    from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR
    ignored_file = os.path.join(UPLOAD_DIR, folder_name, "ignored_issues.json")
    
    if not os.path.exists(ignored_file):
        return {"status": True, "message": "Nothing to unignore"}
        
    try:
        with open(ignored_file, 'r', encoding='utf-8') as f:
            ignored_list = json.load(f)
    except Exception:
        ignored_list = []
        
    print("UNIGNORE PAYLOAD:", payload.dict())
    print("CURRENT IGNORED LIST:", ignored_list)
        
    payload_key = _ignored_issue_key(payload.rule_id, payload.file_name, payload.snippet, payload.line_number)
    new_list = [
        item for item in ignored_list
        if _ignored_issue_key(
            item.get("rule_id"),
            item.get("file_name"),
            item.get("snippet"),
            item.get("line_number"),
        ) != payload_key
    ]
    
    with open(ignored_file, 'w', encoding='utf-8') as f:
        json.dump(new_list, f, indent=2)
        
    return {"status": True, "message": "Issue unignored"}

@router.post("/export/{folder_name}")
async def export_epub(
    folder_name: str,
    body: ExportRequest,
    db: Session = Depends(get_db),
):
    if (body.failed > 0 or body.warnings > 0 or body.pending > 0) and not body.force:
        parts: list[str] = []
        if body.failed > 0:
            parts.append(f"{body.failed} error{'s' if body.failed != 1 else ''}")
        if body.warnings > 0:
            parts.append(f"{body.warnings} warning{'s' if body.warnings != 1 else ''}")
        if body.pending > 0:
            parts.append(f"{body.pending} unvalidated file{'s' if body.pending != 1 else ''}")
        return {
            "status": "confirm",
            "message": (
                f"There {'are' if len(parts) > 1 or 'error' in parts[0] or 'warning' in parts[0] else 'is'} {' and '.join(parts)}."
                " Proceed with export anyway?"
            ),
        }

    epub_dir = (Path(UPLOAD_DIR) / folder_name / "extract" / "epub").resolve()
    if not epub_dir.is_dir():
        raise HTTPException(status_code=404, detail="EPUB source directory not found.")

    # Base name for filenames (ISBN for BOD; eISBN for other clients > project_name > folder_name)
    project = ev_projects_db.get_project_by_folder(db, folder_name)
    is_bod = bool(
        project
        and (
            (getattr(project, "client_code", None) or "").strip().upper() == "BOD"
            or (getattr(project, "client", None) or "").strip().lower() == "books on demand"
        )
    )
    proj_isbn = (getattr(project, "isbn", None) or "").strip() if project else ""
    proj_eisbn = (getattr(project, "eisbn", None) or "").strip() if project else ""
    proj_name = (getattr(project, "project_name", None) or "").strip() if project else ""

    if is_bod:
        base_name = proj_isbn or proj_name or folder_name
    elif proj_eisbn:
        base_name = proj_eisbn
    elif proj_name:
        base_name = proj_name
    else:
        base_name = folder_name

    epub_filename = get_export_filename(
        eisbn=proj_eisbn or None,
        project_name=proj_name or None,
        folder_name=folder_name,
        customer_code=getattr(project, "client_code", None) if project else None,
        isbn=proj_isbn or None,
    )

    def _build_epub_zip() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            mimetype_path = epub_dir / "mimetype"
            if mimetype_path.is_file():
                zf.write(mimetype_path, "mimetype", compress_type=zipfile.ZIP_STORED)
            else:
                info = zipfile.ZipInfo("mimetype")
                info.compress_type = zipfile.ZIP_STORED
                zf.writestr(info, "application/epub+zip")
            for fp in sorted(epub_dir.rglob("*")):
                if fp.is_file() and fp.name != "mimetype":
                    zf.write(
                        fp,
                        fp.relative_to(epub_dir).as_posix(),
                        compress_type=zipfile.ZIP_DEFLATED,
                    )
        return buf.getvalue()

    epub_bytes = await asyncio.to_thread(_build_epub_zip)

    # Check for ACE validation zip
    ace_bytes: Optional[bytes] = None
    ace_filename: Optional[str] = None
    try:
        ace_h_dir = ace_html_report_dir(folder_name)
        if ace_h_dir.is_dir():
            ace_zip_path = get_ace_report_zip_path(folder_name)
            if ace_zip_path.is_file():
                ace_bytes = ace_zip_path.read_bytes()
                ace_filename = f"{base_name}-ace-report.zip"
    except Exception:
        pass

    # Check for EPUBCheck .txt log file
    txt_bytes: Optional[bytes] = None
    txt_filename: Optional[str] = None
    try:
        cached_epubcheck = get_cached_epubcheck_report(folder_name)
        if cached_epubcheck and cached_epubcheck.get("status") != "fatal":
            txt_content, txt_fn, _ = generate_epubcheck_txt_report(folder_name, db)
            txt_bytes = txt_content.encode("utf-8")
            txt_filename = txt_fn
    except Exception:
        pass

    # If neither ACE nor EPUBCheck reports exist, return ONLY the final .epub file
    if not ace_bytes and not txt_bytes:
        return Response(
            content=epub_bytes,
            media_type="application/epub+zip",
            headers={"Content-Disposition": f'attachment; filename="{epub_filename}"'},
        )

    # If ACE or EPUBCheck reports exist, return a ZIP bundle containing EPUB + validation reports
    bundle_filename = f"{base_name}_EPUB_package.zip"

    def _build_bundle_zip() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # 1. Final EPUB file
            zf.writestr(epub_filename, epub_bytes)
            # 2. ACE validation ZIP (if present)
            if ace_bytes and ace_filename:
                zf.writestr(ace_filename, ace_bytes)
            # 3. EPUBCheck log .txt (if present)
            if txt_bytes and txt_filename:
                zf.writestr(txt_filename, txt_bytes)
        return buf.getvalue()

    bundle_zip_bytes = await asyncio.to_thread(_build_bundle_zip)
    return Response(
        content=bundle_zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{bundle_filename}"'},
    )


import tempfile
import re
from app.domains.post_prod.epub_validator.engine.excel_reporter import generate_gwp_report

def sanitize_for_excel(text: str) -> str:
    """Removes ANSI escape codes and unprintable control characters that break openpyxl."""
    if not text:
        return text
    text = re.sub(r'\x1b\[[0-9;]*m', '', text)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', text)
    return text

@router.get("/export/{folder_name}/qa-report")
def export_qa_report(
    folder_name: str,
    db: Session = Depends(get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Generates and downloads a custom Excel QA report for GWP000."""
    run = ev_projects_db.get_latest_validation_run(db, folder_name)
    if not run or not run.get("files"):
        raise HTTPException(status_code=404, detail="No validation results found for this project.")
        
    validation_result = run
    customer = validation_result.get("customer")
    
    if customer != "GWP000":
        # Fallback or allow other customers later, for now we only support GWP000 template
        raise HTTPException(status_code=400, detail="QA Report is only available for GWP000 projects.")
        
    current_dir = os.path.dirname(os.path.abspath(__file__))
    template_path = os.path.join(current_dir, f"rules/customers/{customer}/report_template.json")
    if not os.path.exists(template_path):
        raise HTTPException(status_code=404, detail=f"Report template not found for this customer. Path checked: {template_path}")
        
    # Make a temporary file for the Excel report
    import tempfile
    from app.domains.post_prod.epub_validator.engine.excel_reporter import generate_gwp_report
    
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".xlsx")
    os.close(tmp_fd)
    
    # Get project to retrieve assignee name and uploaded date
    project = ev_projects_db.get_project_by_folder(db, folder_name)
    assignee_name = project.assignee if project and project.assignee else ""
    uploaded_date = project.uploaded_at.strftime('%m/%d/%y') if project and project.uploaded_at else datetime.now().strftime('%m/%d/%y')
    
    # Evaluate EPUBCheck
    epubcheck_status = "Yet to check"
    epubcheck_notes = ""
    epubcheck_report = get_cached_epubcheck_report(folder_name)
    if epubcheck_report:
        if epubcheck_report.get("status") == "fatal":
            epubcheck_status = "Fail"
            epubcheck_notes = epubcheck_report.get("message", "EPUBCheck failed catastrophically.")
        else:
            messages = epubcheck_report.get("messages", [])
            errors = [m for m in messages if str(m.get("severity")).lower() in ["error", "fatal"]]
            if errors:
                epubcheck_status = "Fail"
                epubcheck_notes = "\n".join([f"[{m.get('severity')}] {m.get('message')}" for m in errors[:10]])
                if len(errors) > 10:
                    epubcheck_notes += f"\n...and {len(errors) - 10} more."
            else:
                epubcheck_status = "Pass"

    # Evaluate ACE
    ace_status = "Yet to check"
    ace_notes = ""
    ace_report = get_cached_ace_report(folder_name)
    if ace_report:
        if ace_report.get("status") == "fatal":
            ace_status = "Fail"
            ace_notes = ace_report.get("message", "ACE failed catastrophically.")
        else:
            violations = ace_report.get("violations", [])
            if violations:
                ace_status = "Fail"
                ace_notes = "\n".join([f"[{v.get('impact')}] {v.get('rule_title')}: {v.get('message')}" for v in violations[:10]])
                if len(violations) > 10:
                    ace_notes += f"\n...and {len(violations) - 10} more."
            else:
                ace_status = "Pass"
                
    epubcheck_notes = sanitize_for_excel(epubcheck_notes)
    ace_notes = sanitize_for_excel(ace_notes)
            
    try:
        generate_gwp_report(
            validation_result,
            template_path,
            tmp_path,
            assignee_name,
            uploaded_date,
            epubcheck_result={"status": epubcheck_status, "notes": epubcheck_notes},
            ace_result={"status": ace_status, "notes": ace_notes}
        )
        with open(tmp_path, "rb") as f:
            xlsx_bytes = f.read()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to generate QA report for %s", folder_name)
        raise HTTPException(status_code=500, detail=f"Failed to generate QA report: {exc}")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{folder_name}_QA_Report.xlsx"'},
    )


@router.get("/projects/{folder_name}/qc-status")
def get_qc_readiness_status(folder_name: str, db: Session = Depends(get_db)):
    """
    Evaluates QC readiness across stages:
    1. EPUBCheck: Latest txt log in epubcheck/ must contain 'No errors or warnings detected. EPUB is valid!'
    2. ACE: ace/report.json totals must have critical=0, serious=0, moderate=0, minor=0
    3. Customised check: Latest validation json in validations/ must have all issues_count == 0
    4. Output EPUB: output/*.epub must exist and be <= 100 MB
    5. CSS comparison: css/report.html must exist (run the CSS check if not)
    """
    import glob
    import json
    from .services.upload_service import UPLOAD_DIR
    from .models import EvProject

    project_dir = os.path.join(UPLOAD_DIR, folder_name)
    if not os.path.exists(project_dir):
        raise HTTPException(status_code=404, detail=f"Project directory '{folder_name}' not found")

    stages = {}

    # ── Stage 1: EPUBCheck ──────────────────────────────────────────────────
    epubcheck_dir = os.path.join(project_dir, "epubcheck")
    epubcheck_txt_files = []
    if os.path.isdir(epubcheck_dir):
        epubcheck_txt_files = sorted(
            glob.glob(os.path.join(epubcheck_dir, "*.txt")),
            key=lambda p: os.path.getmtime(p),
            reverse=True
        )

    if not epubcheck_txt_files:
        stages["epubcheck"] = {
            "status": "failed",
            "message": "EPUBCheck log not found. Please run EPUBCheck validation.",
            "details": "No .txt log generated in epubcheck directory.",
        }
    else:
        latest_txt = epubcheck_txt_files[0]
        try:
            with open(latest_txt, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            if "No errors or warnings detected. EPUB is valid!" in content:
                stages["epubcheck"] = {
                    "status": "passed",
                    "message": "EPUB is valid! No errors or warnings detected.",
                    "details": os.path.basename(latest_txt),
                }
            else:
                stages["epubcheck"] = {
                    "status": "failed",
                    "message": "EPUBCheck detected errors or warnings.",
                    "details": os.path.basename(latest_txt),
                }
        except Exception as e:
            stages["epubcheck"] = {
                "status": "failed",
                "message": f"Could not read EPUBCheck log: {str(e)}",
                "details": os.path.basename(latest_txt),
            }

    # ── Stage 2: ACE Validation ─────────────────────────────────────────────
    ace_report_path = os.path.join(project_dir, "ace", "report.json")
    if not os.path.isfile(ace_report_path):
        stages["ace"] = {
            "status": "failed",
            "message": "ACE report not found. Please run accessibility validation.",
            "details": "ace/report.json missing",
            "totals": None,
        }
    else:
        try:
            with open(ace_report_path, "r", encoding="utf-8", errors="replace") as f:
                ace_data = json.load(f)

            totals = (
                ace_data.get("data", {}).get("report", {}).get("totals")
                or ace_data.get("report", {}).get("totals")
                or ace_data.get("totals")
                or {}
            )
            critical = int(totals.get("critical", 0) or 0)
            serious = int(totals.get("serious", 0) or 0)
            moderate = int(totals.get("moderate", 0) or 0)
            minor = int(totals.get("minor", 0) or 0)

            total_violations = critical + serious + moderate + minor
            if total_violations == 0:
                stages["ace"] = {
                    "status": "passed",
                    "message": "All accessibility checks passed (0 violations).",
                    "totals": totals,
                }
            else:
                parts = []
                if critical: parts.append(f"{critical} critical")
                if serious: parts.append(f"{serious} serious")
                if moderate: parts.append(f"{moderate} moderate")
                if minor: parts.append(f"{minor} minor")
                stages["ace"] = {
                    "status": "failed",
                    "message": f"Accessibility issues detected: {', '.join(parts)}.",
                    "totals": totals,
                }
        except Exception as e:
            stages["ace"] = {
                "status": "failed",
                "message": f"Could not parse ACE report: {str(e)}",
                "totals": None,
            }

    # ── Stage 3: Customised Check ───────────────────────────────────────────
    val_dir = os.path.join(project_dir, "validations")
    latest_val_file = None

    proj = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
    if proj and proj.latest_validation_file:
        candidate = os.path.join(val_dir, proj.latest_validation_file)
        if os.path.isfile(candidate):
            latest_val_file = candidate

    if not latest_val_file and os.path.isdir(val_dir):
        # Fall back to newest non-chapter validation file (or any newest JSON)
        all_vals = sorted(
            glob.glob(os.path.join(val_dir, "*.json")),
            key=lambda p: os.path.getmtime(p),
            reverse=True
        )
        if all_vals:
            # Prefer comprehensive runs (like admin_*) if available
            admin_runs = [f for f in all_vals if os.path.basename(f).startswith("admin_") or "_" in os.path.basename(f)]
            latest_val_file = admin_runs[0] if admin_runs else all_vals[0]

    if not latest_val_file or not os.path.isfile(latest_val_file):
        stages["customised_check"] = {
            "status": "failed",
            "message": "Customised validation report not found. Run validation first.",
            "details": "No validation file available",
            "failed_count": 0,
        }
    else:
        try:
            with open(latest_val_file, "r", encoding="utf-8", errors="replace") as f:
                val_data = json.load(f)

            # Apply ignored issues filtering so that ignored errors/warnings do NOT count as failures
            val_data = _flag_ignored_issues(folder_name, val_data)

            files = val_data.get("files", [])
            failing_entries = []
            total_ignored_count = 0
            for item in files:
                issues = item.get("result", {}).get("issues", [])
                ignored_issues = [i for i in issues if i.get("is_ignored")]
                total_ignored_count += len(ignored_issues)
                # Only count active, unignored issues (errors and warnings)
                active_issues = [i for i in issues if not i.get("is_ignored")]
                count = len(active_issues)
                if count > 0:
                    r_id = item.get("rule_id", "Rule")
                    f_name = item.get("file_details", {}).get("file_name", "unknown")
                    failing_entries.append(f"{r_id} on {f_name} ({count} active issue{'s' if count > 1 else ''})")

            ignored_suffix = f" ({total_ignored_count} ignored)" if total_ignored_count > 0 else ""

            if len(failing_entries) == 0:
                stages["customised_check"] = {
                    "status": "passed",
                    "message": f"All customised validation rules passed (0 active issues){ignored_suffix}.",
                    "details": os.path.basename(latest_val_file),
                    "failed_count": 0,
                    "ignored_count": total_ignored_count,
                }
            else:
                stages["customised_check"] = {
                    "status": "failed",
                    "message": f"{len(failing_entries)} rule failure(s) found in {os.path.basename(latest_val_file)}{ignored_suffix}.",
                    "details": failing_entries[:5],
                    "failed_count": len(failing_entries),
                    "ignored_count": total_ignored_count,
                }
        except Exception as e:
            stages["customised_check"] = {
                "status": "failed",
                "message": f"Could not read validation run: {str(e)}",
                "details": str(e),
                "failed_count": 1,
            }

    # ── Stage 4: Output EPUB File Size Check ────────────────────────────────
    out_dir = os.path.join(project_dir, "output")
    epub_files = []
    if os.path.isdir(out_dir):
        epub_files = sorted(
            glob.glob(os.path.join(out_dir, "*.epub")),
            key=lambda p: os.path.getmtime(p),
            reverse=True
        )

    if not epub_files:
        stages["output_epub"] = {
            "status": "failed",
            "message": "Output EPUB file not found in output directory.",
            "file_size_mb": 0,
        }
    else:
        latest_epub = epub_files[0]
        try:
            size_bytes = os.path.getsize(latest_epub)
            size_mb = round(size_bytes / (1024 * 1024), 2)
            epub_name = os.path.basename(latest_epub)

            # Check threshold: <= 100 MB
            if size_mb <= 100:
                stages["output_epub"] = {
                    "status": "passed",
                    "message": f"{epub_name} is {size_mb} MB (<= 100 MB limit).",
                    "file_name": epub_name,
                    "file_size_mb": size_mb,
                }
            else:
                stages["output_epub"] = {
                    "status": "failed",
                    "message": f"{epub_name} size ({size_mb} MB) exceeds 100 MB limit.",
                    "file_name": epub_name,
                    "file_size_mb": size_mb,
                }
        except Exception as e:
            stages["output_epub"] = {
                "status": "failed",
                "message": f"Could not inspect output EPUB: {str(e)}",
                "file_size_mb": 0,
            }

    # ── Stage 5: CSS comparison report ─────────────────────────────────────
    css_report_path = os.path.join(project_dir, "css", "report.html")
    if os.path.isfile(css_report_path):
        stages["css_comparison"] = {
            "status": "passed",
            "message": "CSS comparison report found (css/report.html).",
            "file_name": "css/report.html",
        }
    else:
        stages["css_comparison"] = {
            "status": "failed",
            "message": "CSS comparison report not found (css/report.html). Please run the CSS check.",
            "file_name": "css/report.html",
        }

    # Overall readiness
    all_passed = (
        stages.get("epubcheck", {}).get("status") == "passed"
        and stages.get("ace", {}).get("status") == "passed"
        and stages.get("customised_check", {}).get("status") == "passed"
        and stages.get("output_epub", {}).get("status") == "passed"
        and stages.get("css_comparison", {}).get("status") == "passed"
    )

    return {
        "folder_name": folder_name,
        "all_passed": all_passed,
        "stages": stages,
    }
