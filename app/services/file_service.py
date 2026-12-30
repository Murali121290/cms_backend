from app.utils.timezone import now_ist_naive
from sqlalchemy.orm import Session
from sqlalchemy import func
from fastapi import UploadFile
from app import models
from app.domains.projects.models import Project
import re
import shutil
import os
from datetime import datetime

from app.core.paths import UPLOADS_DIR
from app.domains.files import checksums
from app.services import checkout_service, version_service

UPLOAD_DIR = str(UPLOADS_DIR)
try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except Exception:
    pass


def extract_chapter_number_from_filename(name: str) -> str | None:
    """Parse a zero-padded chapter number out of a filename or folder name.

    Matches "chapter"/"chap"/"ch" followed by digits (e.g. "Chapter_05.docx"),
    "figure"/"fig" followed by chapter.figure (e.g. "Figure_2.1 BDC.eps" -> "02"),
    else falls back to a 1 to 3 digit run in the stem (ignoring large job numbers like 190442).
    """
    name_lower = name.lower()

    # 1. Standard chapter prefix (e.g. ch01, chapter_02, chap 3)
    m = re.search(r'(?:chapter|chap|ch)[_\s-]*(\d{1,3})\b', name_lower)
    if m:
        return f"{int(m.group(1)):02d}"

    # 2. Figure naming convention (e.g. Figure_2.1, Fig 02.1, Figure 2-1)
    m = re.search(r'(?:figure|fig)[_\s-]*(\d{1,3})[._-]\d+', name_lower)
    if m:
        return f"{int(m.group(1)):02d}"

    base = os.path.splitext(os.path.basename(name))[0]

    # 3. Leading digits (1 to 3 digits only, so job codes like 190442 are not treated as chapter numbers)
    m = re.match(r'^(\d{1,3})(?:[^\d]|$)', base)
    if m:
        return f"{int(m.group(1)):02d}"

    # 4. Trailing digits (1 to 3 digits only)
    m = re.search(r'(?:[^\d]|^)(\d{1,3})$', base)
    if m:
        return f"{int(m.group(1)):02d}"

    return None


def resolve_chapter_art_folder(project_dir: str, chapter_dir: str, chapter_number: str) -> str | None:
    """Find the directory containing art files for a given chapter or complete book ('00').

    Searches:
    1. Direct chapter folders: <chapter_dir>/Art, <chapter_dir>/art, <chapter_dir>/Links, etc.
    2. Project-level chapter art folder names:
       - 'Ch {ch_num} - Art', 'Chapter {ch_num} - Art'
       - 'Book {ch_num} - Art', 'Book 00 - Art', 'Book - Art', 'Book Art'
       - 'Ch {ch_num}', 'Chapter {ch_num}', '{ch_num} - Art'
    3. Fallback for whole-book jobs ('00', '0', or 'book'): any project subfolder with 'book' and 'art'.
    """
    ch_num = (chapter_number or "").strip()
    ch_num_clean = ch_num.lstrip("0") if ch_num.lstrip("0") else "0"
    ch_num_padded = ch_num.zfill(2)

    img_exts = (".eps", ".tif", ".tiff", ".jpg", ".jpeg", ".png", ".pdf")

    # 1. Candidate folders inside chapter_dir
    if chapter_dir and os.path.exists(chapter_dir):
        for sub in ["Art", "art", "Links", "links", "ART"]:
            c = os.path.join(chapter_dir, sub)
            if os.path.exists(c) and os.path.isdir(c) and len(os.listdir(c)) > 0:
                return c

    if not project_dir or not os.path.exists(project_dir):
        return None

    # 2. Known project-level naming patterns
    possible_names = [
        f"Ch {ch_num} - Art", f"Ch {ch_num_clean} - Art", f"Ch {ch_num_padded} - Art",
        f"Ch_{ch_num}_Art", f"Ch_{ch_num_clean}_Art", f"Ch_{ch_num_padded}_Art",
        f"Chapter {ch_num} - Art", f"Chapter {ch_num_clean} - Art", f"Chapter {ch_num_padded} - Art",
        f"Book {ch_num} - Art", f"Book {ch_num_clean} - Art", f"Book {ch_num_padded} - Art",
        f"Book {ch_num}- Art", f"Book {ch_num_clean}- Art", f"Book {ch_num_padded}- Art",
        f"Book_{ch_num}_Art", f"Book_{ch_num_clean}_Art", f"Book_{ch_num_padded}_Art",
        f"Book {ch_num} Art", f"Book {ch_num_clean} Art", f"Book {ch_num_padded} Art",
        "Book 00 - Art", "Book 0 - Art", "Book - Art", "Book- Art", "Book_Art", "Book Art",
        f"Ch {ch_num}", f"Ch {ch_num_clean}", f"Ch {ch_num_padded}",
        f"Chapter {ch_num}", f"Chapter {ch_num_clean}", f"Chapter {ch_num_padded}",
        f"{ch_num} - Art", f"{ch_num_clean} - Art", f"{ch_num_padded} - Art",
        f"{ch_num}_Art", f"{ch_num_clean}_Art", f"{ch_num_padded}_Art",
        "Art", "art", "Links", "links",
    ]
    possible_names_lower = {n.lower() for n in possible_names}

    for entry in os.listdir(project_dir):
        entry_path = os.path.join(project_dir, entry)
        if os.path.isdir(entry_path):
            if entry.lower() in possible_names_lower:
                for sub in ["Art", "art", "Links", "links", "ART"]:
                    sub_path = os.path.join(entry_path, sub)
                    if os.path.exists(sub_path) and os.path.isdir(sub_path) and len(os.listdir(sub_path)) > 0:
                        return sub_path
                if any(f.lower().endswith(img_exts) for f in os.listdir(entry_path)):
                    return entry_path

    # 3. Fallback for book-level manuscripts (00 or 0 or 'book' in ch_num)
    if ch_num in ("00", "0") or "book" in ch_num.lower():
        for entry in os.listdir(project_dir):
            entry_path = os.path.join(project_dir, entry)
            if os.path.isdir(entry_path):
                el = entry.lower()
                if "book" in el and "art" in el:
                    for sub in ["Art", "art", "Links", "links", "ART"]:
                        sub_path = os.path.join(entry_path, sub)
                        if os.path.exists(sub_path) and os.path.isdir(sub_path) and len(os.listdir(sub_path)) > 0:
                            return sub_path
                    if any(f.lower().endswith(img_exts) for f in os.listdir(entry_path)):
                        return entry_path

    return None


def resolve_project_common_art_files(project_dir: str, db: Session = None, project_id: int = None) -> list[str]:
    """Find all common art files (.ai, .eps, .tif, .jpg, .png, etc.) for a project.

    Searches:
    1. Known project common art folders:
       - <project_dir>/Design/template/Common Art
       - <project_dir>/Design/template/Common_Art
       - <project_dir>/Design/Common Art
       - <project_dir>/Design/Common_Art
       - <project_dir>/template/Common Art
       - <project_dir>/template/Common_Art
    2. Any subfolder inside <project_dir>/Design or <project_dir>/Design/template whose name
       case-insensitively contains 'common' and 'art'.
    3. Database records (if db and project_id are provided) where category matches 'common art' or 'template/common art'.
    Returns a deduplicated list of verified physical file paths.
    """
    found_paths = []
    seen_names = set()

    def add_file(p: str):
        if not p or not os.path.exists(p) or not os.path.isfile(p):
            return
        abs_p = os.path.abspath(p)
        fname_lower = os.path.basename(abs_p).lower()
        if fname_lower not in seen_names:
            seen_names.add(fname_lower)
            found_paths.append(abs_p)

    if project_dir and os.path.exists(project_dir):
        candidate_subdirs = [
            os.path.join(project_dir, "Design", "template", "Common Art"),
            os.path.join(project_dir, "Design", "template", "Common_Art"),
            os.path.join(project_dir, "Design", "Common Art"),
            os.path.join(project_dir, "Design", "Common_Art"),
            os.path.join(project_dir, "template", "Common Art"),
            os.path.join(project_dir, "template", "Common_Art"),
        ]
        # Dynamic scan of Design folder
        design_dir = os.path.join(project_dir, "Design")
        if os.path.exists(design_dir):
            for root, dirs, _ in os.walk(design_dir):
                dirs[:] = [d for d in dirs if d.lower() != "archive"]
                for d in dirs:
                    d_clean = d.lower().replace("_", " ").strip()
                    if "common" in d_clean and "art" in d_clean:
                        candidate_subdirs.append(os.path.join(root, d))

        for folder in candidate_subdirs:
            if os.path.exists(folder) and os.path.isdir(folder):
                for root, dirs, files in os.walk(folder):
                    dirs[:] = [d for d in dirs if d.lower() != "archive"]
                    if "archive" in root.lower().replace("\\", "/").split("/"):
                        continue
                    for file in files:
                        if not file.startswith("."):
                            add_file(os.path.join(root, file))

    if db and project_id:
        try:
            from app.domains.processing.service import resolve_physical_file_path
            db_files = db.query(models.File).filter(
                models.File.project_id == project_id,
                func.lower(models.File.category).in_([
                    "common art", "common_art", "commonart",
                    "template/common art", "template/common_art", "template/commonart",
                    "template_common_art"
                ])
            ).all()
            for db_f in db_files:
                if db_f.path:
                    phys = resolve_physical_file_path(db_f.path, UPLOAD_DIR)
                    if phys and os.path.exists(phys):
                        add_file(phys)
        except Exception:
            pass

    return found_paths


def pack_chapter_art(
    zf,
    project_dir: str,
    chapter_dir: str,
    chapter_number: str,
    db: Session = None,
    project_id: int = None,
    prefix: str = "artfile",
    *,
    include_common_art: bool = True,
    written: set | None = None,
    fallback_dirs: list[str] | None = None,
    logger=None,
) -> int:
    """Write a chapter's art into an open ZipFile under ``prefix/``.

    The Art track is the single home for art: the chapter's ``Art`` folder or the
    project-level art folder (e.g. ``Book 00 - Art/Art``) as found by
    ``resolve_chapter_art_folder``, plus the project's common art files.
    ``fallback_dirs`` (e.g. an old ``InDesign/Links`` folder next to an INDD) are
    used only when no Art folder is found. ``written`` is a shared set of arc names
    already in the zip (entries are never written twice). Returns the number of
    files written.
    """
    if written is None:
        written = set()
    prefix = (prefix or "").strip("/\\")
    count = 0

    def _write(src: str, rel: str) -> None:
        nonlocal count
        arc = f"{prefix}/{rel}" if prefix else rel
        arc = arc.replace("\\", "/")
        if arc in written or not os.path.isfile(src):
            return
        zf.write(src, arc)
        written.add(arc)
        count += 1

    def _walk(folder: str) -> None:
        for root, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if d.lower() != "archive"]
            for f in files:
                if f.startswith("."):
                    continue
                full = os.path.join(root, f)
                _write(full, os.path.relpath(full, folder))

    art_folder = None
    try:
        art_folder = resolve_chapter_art_folder(
            project_dir=project_dir, chapter_dir=chapter_dir, chapter_number=chapter_number
        )
    except Exception as exc:  # pragma: no cover - defensive
        if logger:
            logger.warning(f"Could not resolve art folder for chapter {chapter_number}: {exc}")

    if art_folder and os.path.isdir(art_folder):
        if logger:
            logger.info(f"Packaging art files from folder: {art_folder} into {prefix or '.'}/")
        _walk(art_folder)
    else:
        used_fallback = False
        for fb in fallback_dirs or []:
            if fb and os.path.isdir(fb):
                _walk(fb)
                used_fallback = True
        if logger:
            if used_fallback:
                logger.info(f"No Art folder for chapter {chapter_number}; used legacy folders {fallback_dirs}")
            else:
                logger.warning(f"Could not locate art folder for chapter {chapter_number} (searched project dir {project_dir})")

    if include_common_art:
        try:
            for ca in resolve_project_common_art_files(project_dir=project_dir, db=db, project_id=project_id):
                _write(ca, os.path.basename(ca))
        except Exception as exc:  # pragma: no cover - defensive
            if logger:
                logger.warning(f"Could not package common art: {exc}")

    return count


def pack_indd_links_into_zip(
    zf,
    project_dir: str,
    chapter_dir: str,
    chapter_number: str,
    indd_dirs: dict,
    written: set,
    db: Session = None,
    project_id: int = None,
    logger=None,
) -> int:
    """Add a ``Links/`` folder beside each InDesign folder of a chapter in a bulk zip.

    ``indd_dirs`` maps the zip folder holding a chapter's ``.indd`` (e.g.
    ``01/InDesign`` or ``01/InDesign/Typeset``; ``""`` for the zip root) to the
    physical folder of that ``.indd`` (used only for legacy ``Links``/``artfile``
    fallbacks). Content is the same as the single-file "Download with links":
    the chapter's Art folder + project common art, built on the fly. ``written``
    is the set of arc names already in the zip; it is updated. Returns the number
    of files written.
    """
    total = 0
    for arc_dir, phys_dir in indd_dirs.items():
        arc_dir = (arc_dir or "").replace("\\", "/").strip("/")
        prefix = f"{arc_dir}/Links" if arc_dir else "Links"
        fallbacks = (
            [os.path.join(phys_dir, "Links"), os.path.join(phys_dir, "artfile")] if phys_dir else []
        )
        try:
            total += pack_chapter_art(
                zf, project_dir, chapter_dir, chapter_number, db, project_id,
                prefix=prefix, written=written, fallback_dirs=fallbacks, logger=logger,
            )
        except Exception as exc:  # pragma: no cover - never break the download
            if logger:
                logger.warning(f"Could not add Links for {prefix}: {exc}")
    return total


def save_upload_file(upload_file: UploadFile, destination: str):
    try:
        with open(destination, "wb") as buffer:
            shutil.copyfileobj(upload_file.file, buffer)
    finally:
        upload_file.file.close()

def create_file_record(db: Session, project_id: int, file: UploadFile, actor_user_id: int | None = None):
    # Determine local path (mocking S3 for now)
    # Using timestamp to avoid collisions
    timestamp = now_ist_naive().strftime("%Y%m%d%H%M%S")
    filename = f"{project_id}_{timestamp}_{file.filename}"
    path = os.path.join(UPLOAD_DIR, filename)
    
    save_upload_file(file, path)
    
    db_file = models.File(
        project_id=project_id,
        path=path,
        file_type=file.content_type,
        version=1, # Logic for version bumping can be added here
        uploaded_by_id=actor_user_id,
    )
    db.add(db_file)
    db.commit()
    db.refresh(db_file)
    return db_file


def get_project_and_chapter(db: Session, *, project_id: int, chapter_id: int):
    project = db.query(Project).filter(Project.id == project_id).first()
    chapter = db.query(models.ChapterInfo).filter(models.ChapterInfo.id == chapter_id).first()
    return project, chapter


# An art chapter's Input folder: the art as received (from MA's Project Input or uploaded by the PM). Read-only for
# the art team (app/services/art_input.py); the Art folder stays their working folder.
ART_INPUT = "Art Input"

CATEGORY_TO_LABEL = {
    ART_INPUT: "Input",
    "Misc": "Final Delivery",
    "Manuscript": "Manuscript",
    "XML": "XML",
    "InDesign": "InDesign",
    "Proof": "Proof",
    "Art": "Art",
}


def normalize_category(category: str) -> str:
    cat_lower = (category or "").strip().lower()
    if cat_lower in ("misc", "final delivery", "final_delivery", "miscellaneous"):
        return "Misc"
    elif cat_lower in ("xml",):
        return "XML"
    elif cat_lower in ("proof",):
        return "Proof"
    elif cat_lower in ("indesign", "design"):
        return "InDesign"
    elif cat_lower in ("manuscript",):
        return "Manuscript"
    elif cat_lower in ("art",):
        return "Art"
    elif cat_lower in ("art input", "art_input", "artinput"):
        return ART_INPUT
    return category


def upload_chapter_files(
    db: Session,
    *,
    project_id: int,
    chapter_id: int,
    category: str,
    files: list[UploadFile],
    actor_user_id: int,
    upload_dir: str,
    folder_id: int | None = None,
):
    project, chapter = get_project_and_chapter(db, project_id=project_id, chapter_id=chapter_id)
    if not project or not chapter:
        return {"project": project, "chapter": chapter, "uploaded": [], "skipped": []}

    uploaded_results = []
    skipped_results = []

    normalized_category = normalize_category(category)

    # Optional sub-folder (chapter_folders): only applied to files that land in the folder's category
    # (e.g. an .xml dropped into Manuscript is routed to XML and stays at the XML top level).
    target_folder_category = None
    if folder_id is not None:
        _folder = db.get(models.ChapterFolder, folder_id)
        target_folder_category = _folder.category if _folder is not None else None

    def _folder_for(file_cat: str):
        if target_folder_category is not None and (file_cat or "").lower() == normalize_category(target_folder_category).lower():
            return folder_id
        return None

    def _place(file_row, file_cat: str):
        fid = _folder_for(file_cat)
        if fid is not None:
            file_row.folder_id = fid
        elif getattr(file_row, "folder_id", None) is not None:
            # A replacement whose category changed: a folder of the old category no longer applies.
            old = db.get(models.ChapterFolder, file_row.folder_id)
            if old is None or normalize_category(old.category).lower() != (file_cat or "").lower():
                file_row.folder_id = None

    for upload in files:
        if not upload.filename:
            continue

        is_delivery_xml = any(upload.filename.lower().endswith(s) for s in ["epub.xml", "_epub.xml", "_final.xml", "_final.log", "_layout.html"])

        if normalized_category in ("Misc", "Proof", "InDesign", "Manuscript", "Art"):
            if is_delivery_xml and normalized_category == "Misc":
                file_category = "Misc"
            elif upload.filename.lower().endswith((".xml", ".log")) and normalized_category not in ("Misc", "Proof", "InDesign"):
                file_category = "XML"
            else:
                file_category = normalized_category
        elif is_delivery_xml:
            file_category = "Misc"
        elif upload.filename.lower().endswith((".xml", ".log")):
            file_category = "XML"
        else:
            file_category = normalized_category

        if upload.filename.lower().endswith(".zip") and any(c in (category or "") for c in ["Design", "Art", "InDesign", "template"]):
            import zipfile
            import io
            try:
                zip_data = upload.file.read()
                upload.file.seek(0)
                with zipfile.ZipFile(io.BytesIO(zip_data)) as z:
                    for member in z.namelist():
                        fname = os.path.basename(member)
                        if not fname or member.endswith("/") or "__MACOSX" in member or fname.startswith("."):
                            continue

                        is_member_delivery = any(fname.lower().endswith(s) for s in ["epub.xml", "_epub.xml", "_final.xml", "_final.log", "_layout.html"])
                        if normalized_category in ("Misc", "Proof", "InDesign"):
                            if is_member_delivery and normalized_category == "Misc":
                                member_category = "Misc"
                            elif fname.lower().endswith((".xml", ".log")) and normalized_category not in ("Misc", "Proof", "InDesign"):
                                member_category = "XML"
                            else:
                                member_category = normalized_category
                        elif is_member_delivery:
                            member_category = "Misc"
                        elif fname.lower().endswith((".xml", ".log")):
                            member_category = "XML"
                        else:
                            member_category = normalized_category

                        member_literal_base = f"{upload_dir}/{project.client_name or 'unknown'}/{project.code}/{chapter.number}/{member_category}"
                        member_safe_cat = member_category.replace(" ", "_")
                        member_safe_base = f"{upload_dir}/{project.client_name or 'unknown'}/{project.code}/{chapter.number}/{member_safe_cat}"
                        if os.path.exists(member_literal_base):
                            member_base_path = member_literal_base
                        elif os.path.exists(member_safe_base):
                            member_base_path = member_safe_base
                        elif os.path.exists(os.path.dirname(member_literal_base)):
                            member_base_path = member_literal_base
                        else:
                            member_base_path = member_safe_base
                        os.makedirs(member_base_path, exist_ok=True)

                        existing_file = db.query(models.File).filter(
                            models.File.project_id == project_id,
                            models.File.chapter_id == chapter_id,
                            func.lower(models.File.category) == member_category.lower(),
                            func.lower(models.File.filename) == fname.lower(),
                        ).first()

                        if existing_file:
                            if checkout_service.is_locked_by_other(existing_file, actor_user_id):
                                skipped_results.append(
                                    {
                                        "filename": f"{upload.filename} -> {fname}",
                                        "code": "LOCKED_BY_OTHER",
                                        "message": "File is locked by another user.",
                                    }
                                )
                                continue

                            member_bytes = z.read(member)
                            if checksums.bytes_match_file(member_bytes, checksums.resolve_file_path(existing_file), existing_file.filename or fname):
                                skipped_results.append(
                                    {
                                        "filename": f"{upload.filename} -> {fname}",
                                        "code": "NO_CHANGES",
                                        "message": f'No changes detected — "{existing_file.filename}" is identical to the current version (v{existing_file.version or 1}).',
                                    }
                                )
                                continue

                            version_entry = version_service.archive_existing_file(
                                db,
                                existing_file=existing_file,
                                base_path=member_base_path,
                                uploaded_by_id=actor_user_id,
                            )

                            existing_file.category = member_category
                            _place(existing_file, member_category)
                            file_path = existing_file.path
                            if not file_path or not os.path.isabs(file_path):
                                file_path = f"{member_base_path}/{fname}"
                                existing_file.path = file_path
                            os.makedirs(os.path.dirname(file_path), exist_ok=True)

                            with open(file_path, "wb") as dst:
                                dst.write(member_bytes)

                            existing_file.version = (existing_file.version or 1) + 1
                            existing_file.uploaded_at = now_ist_naive()
                            existing_file.uploaded_by_id = actor_user_id
                            checkout_service.reset_checkout_after_overwrite(
                                existing_file, db=db, user=db.get(models.User, actor_user_id))
                            uploaded_results.append(
                                {
                                    "file": existing_file,
                                    "operation": "replaced",
                                    "archive_entry": version_entry,
                                }
                            )
                        else:
                            file_path = f"{member_base_path}/{fname}"
                            with z.open(member) as src, open(file_path, "wb") as dst:
                                shutil.copyfileobj(src, dst)

                            ext = fname.split(".")[-1].lower() if "." in fname else ""
                            db_file = models.File(
                                project_id=project_id,
                                chapter_id=chapter_id,
                                filename=fname,
                                file_type=ext,
                                category=member_category,
                                path=file_path,
                                version=1,
                                uploaded_by_id=actor_user_id,
                                folder_id=_folder_for(member_category),
                            )
                            db.add(db_file)
                            uploaded_results.append(
                                {
                                    "file": db_file,
                                    "operation": "created",
                                    "archive_entry": None,
                                }
                            )
            except Exception as zip_err:
                skipped_results.append(
                    {
                        "filename": upload.filename,
                        "code": "INVALID_ZIP",
                        "message": f"Failed to extract ZIP: {str(zip_err)}",
                    }
                )
        else:
            file_literal_base = f"{upload_dir}/{project.client_name or 'unknown'}/{project.code}/{chapter.number}/{file_category}"
            file_safe_cat = file_category.replace(" ", "_")
            file_safe_base = f"{upload_dir}/{project.client_name or 'unknown'}/{project.code}/{chapter.number}/{file_safe_cat}"
            if os.path.exists(file_literal_base):
                file_base_path = file_literal_base
            elif os.path.exists(file_safe_base):
                file_base_path = file_safe_base
            elif os.path.exists(os.path.dirname(file_literal_base)):
                file_base_path = file_literal_base
            else:
                file_base_path = file_safe_base
            os.makedirs(file_base_path, exist_ok=True)

            existing_file = db.query(models.File).filter(
                models.File.project_id == project_id,
                models.File.chapter_id == chapter_id,
                func.lower(models.File.category) == file_category.lower(),
                func.lower(models.File.filename) == upload.filename.lower(),
            ).first()

            if existing_file:
                if checkout_service.is_locked_by_other(existing_file, actor_user_id):
                    skipped_results.append(
                        {
                            "filename": upload.filename,
                            "code": "LOCKED_BY_OTHER",
                            "message": "File is locked by another user.",
                        }
                    )
                    continue

                raw_bytes = upload.file.read()
                upload.file.seek(0)
                if checksums.bytes_match_file(raw_bytes, checksums.resolve_file_path(existing_file), existing_file.filename or upload.filename):
                    skipped_results.append(
                        {
                            "filename": upload.filename,
                            "code": "NO_CHANGES",
                            "message": f'No changes detected — "{existing_file.filename}" is identical to the current version (v{existing_file.version or 1}).',
                        }
                    )
                    continue

                version_entry = version_service.archive_existing_file(
                    db,
                    existing_file=existing_file,
                    base_path=file_base_path,
                    uploaded_by_id=actor_user_id,
                )

                existing_file.category = file_category
                _place(existing_file, file_category)
                file_path = existing_file.path
                if not file_path or not os.path.isabs(file_path):
                    file_path = f"{file_base_path}/{upload.filename}"
                    existing_file.path = file_path
                os.makedirs(os.path.dirname(file_path), exist_ok=True)

                with open(file_path, "wb") as buffer:
                    buffer.write(raw_bytes)

                existing_file.version = (existing_file.version or 1) + 1
                existing_file.uploaded_at = now_ist_naive()
                existing_file.uploaded_by_id = actor_user_id
                checkout_service.reset_checkout_after_overwrite(
                    existing_file, db=db, user=db.get(models.User, actor_user_id))
                uploaded_results.append(
                    {
                        "file": existing_file,
                        "operation": "replaced",
                        "archive_entry": version_entry,
                    }
                )
            else:
                file_path = f"{file_base_path}/{upload.filename}"
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(upload.file, buffer)

                ext = upload.filename.split(".")[-1].lower() if "." in upload.filename else ""
                db_file = models.File(
                    project_id=project_id,
                    chapter_id=chapter_id,
                    filename=upload.filename,
                    file_type=ext,
                    category=file_category,
                    path=file_path,
                    version=1,
                    uploaded_by_id=actor_user_id,
                    folder_id=_folder_for(file_category),
                )
                db.add(db_file)
                uploaded_results.append(
                    {
                        "file": db_file,
                        "operation": "created",
                        "archive_entry": None,
                    }
                )

    db.commit()
    return {
        "project": project,
        "chapter": chapter,
        "uploaded": uploaded_results,
        "skipped": skipped_results,
    }


def get_file_for_download(db: Session, *, file_id: int):
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record or not file_record.path:
        return None

    # Check if path is already an existing absolute path
    if os.path.isabs(file_record.path) and os.path.exists(file_record.path):
        file_record.physical_path = file_record.path
        return file_record

    # Resolve relative path using UPLOAD_DIR
    from app.domains.processing.service import resolve_physical_file_path
    physical_path = resolve_physical_file_path(file_record.path, UPLOAD_DIR)
    if os.path.exists(physical_path):
        file_record.physical_path = physical_path
        return file_record

    # Additional fallback using project and chapter hierarchy
    project = db.query(models.Project).filter(models.Project.id == file_record.project_id).first() if file_record.project_id else None
    chapter = db.query(models.ChapterInfo).filter(models.ChapterInfo.id == file_record.chapter_id).first() if file_record.chapter_id else None
    if project and chapter:
        for cat in [file_record.category, (file_record.category or '').replace(" ", "_"), (file_record.category or '').capitalize()]:
            candidate = os.path.join(UPLOAD_DIR, project.client_name or 'unknown', project.code, chapter.number or chapter.chapters, cat, file_record.filename)
            if os.path.exists(candidate):
                file_record.physical_path = candidate
                return file_record

    return None


_BAD_NAME_CHARS = set('\\/:*?"<>|')


class RenameError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code, self.code, self.message = status_code, code, message


def can_rename_file(db: Session, user, file_record) -> bool:
    """Rename is for Admin, the project's PM / Hybrid PM, and the owner of the chapter's current stage
    (named owner in Stage Management, or the stage's owner/lead). Project-level files: Admin and PM only."""
    from app.domains.workflow import access
    from app.domains.workflow.models import ChapterInfo
    if not user or not file_record:
        return False
    if access.is_admin(user) or access._is_admin_role(user):
        return True
    project = db.get(Project, file_record.project_id) if file_record.project_id else None
    if project and access.is_user_project_pm(db, user, project.project_code):
        return True
    chapter = db.get(ChapterInfo, file_record.chapter_id) if file_record.chapter_id else None
    if not chapter or not chapter.stage_name:
        return False
    stage = access.get_stage(db, chapter.stage_name)
    return (access.is_named_stage_owner(db, stage, user, chapter.project, getattr(chapter, "client", None))
            or access.leads_stage(db, user, chapter.stage_name, chapter.project))


def rename_file(db: Session, *, file_record, new_name: str, actor) -> models.File:
    """Rename a file in place and keep its history: the current file is archived as vN under its old name and
    the renamed file becomes vN+1 on the same row. Only the base name changes; the extension stays."""
    old_name = file_record.filename or ""
    stem, ext = os.path.splitext(old_name)
    base = (new_name or "").strip()
    # The user edits the base name only; drop an extension they typed if it is the file's own.
    if ext and base.lower().endswith(ext.lower()):
        base = base[: -len(ext)].rstrip()
    if not base or base in (".", "..") or any(c in _BAD_NAME_CHARS for c in base):
        raise RenameError(400, "INVALID_NAME", 'Enter a valid file name (no \\ / : * ? " < > |).')
    final = f"{base}{ext}"
    if final == old_name:
        raise RenameError(400, "NAME_UNCHANGED", "That is already the file's name.")

    clash = db.query(models.File).filter(
        models.File.id != file_record.id,
        models.File.project_id == file_record.project_id,
        models.File.chapter_id == file_record.chapter_id,
        models.File.category == file_record.category,
        func.lower(models.File.filename) == final.lower(),
    ).first()
    if clash:
        raise RenameError(409, "NAME_TAKEN", f"A file named {final} already exists here.")

    physical = file_record.path
    if physical and (not os.path.isabs(physical) or not os.path.exists(physical)):
        from app.domains.processing.service import resolve_physical_file_path
        physical = resolve_physical_file_path(physical, UPLOAD_DIR)
    if not physical or not os.path.exists(physical):
        raise RenameError(404, "FILE_MISSING", "The file is missing on disk, so it can't be renamed.")
    folder = os.path.dirname(physical)
    target = os.path.join(folder, final)
    # A different file (case-only renames excepted) already sits at that path on disk.
    if os.path.exists(target) and os.path.normcase(os.path.abspath(target)) != os.path.normcase(os.path.abspath(physical)):
        raise RenameError(409, "NAME_TAKEN", f"A file named {final} already exists in this folder.")

    # Archive vN under the old name (keeps vN's own uploader/time), then move the file.
    version_service.archive_existing_file(
        db, existing_file=file_record, base_path=folder, uploaded_by_id=actor.id,
        source_path=physical, reason=f"Renamed to {final}",
    )
    try:
        os.replace(physical, target)
    except OSError as exc:
        db.rollback()
        raise RenameError(500, "RENAME_FAILED", f"Could not rename the file on disk: {exc}")

    stored = file_record.path or ""
    file_record.path = target if os.path.isabs(stored) or not stored else os.path.join(os.path.dirname(stored), final)
    file_record.filename = final
    file_record.version = (file_record.version or 1) + 1
    file_record.uploaded_by_id = actor.id
    file_record.uploaded_at = now_ist_naive()
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            os.replace(target, physical)   # put the file back so disk and DB agree
        except OSError:
            pass
        raise
    db.refresh(file_record)
    return file_record


def delete_file_and_capture_context(db: Session, *, file_id: int):
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return None

    context = {
        "project_id": file_record.project_id,
        "chapter_id": file_record.chapter_id,
        "category": file_record.category,
    }

    physical_path = file_record.path
    if physical_path and (not os.path.isabs(physical_path) or not os.path.exists(physical_path)):
        from app.domains.processing.service import resolve_physical_file_path
        physical_path = resolve_physical_file_path(physical_path, UPLOAD_DIR)

    if physical_path and os.path.exists(physical_path):
        try:
            # Also clean up the corresponding XHTML file if it exists
            dir_name = os.path.dirname(physical_path)
            base_name = os.path.splitext(os.path.basename(physical_path))[0]
            xhtml_path = os.path.join(dir_name, "xhtml", f"{base_name}.html")
            if os.path.exists(xhtml_path):
                try:
                    os.remove(xhtml_path)
                except Exception as e:
                    print(f"Error deleting associated XHTML file on disk: {e}")

            os.remove(physical_path)
        except Exception as e:
            print(f"Error deleting file on disk: {e}")

    db.delete(file_record)
    db.commit()
    return context


def get_processed_docx_path(db: Session, file_id: int, logger=None):
    from app.domains.review.service import resolve_processed_target
    from fastapi import HTTPException
    try:
        resolved = resolve_processed_target(db, file_id=file_id)
        return resolved["processed_path"]
    except HTTPException:
        return None
    except Exception as e:
        if logger:
            logger.warning(f"Could not resolve processed path for file {file_id}: {e}")
        return None
