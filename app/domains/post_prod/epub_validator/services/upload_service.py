import os
import zipfile
from pathlib import Path
import shutil
from typing import Optional
import re

from fastapi import UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

# ---------------------------------------------------------------------------
# Upload root — can be overridden via env var for production deployments.
# Default matches the runtime path specified in docker-compose / .env.
# ---------------------------------------------------------------------------
UPLOAD_DIR: str = os.environ.get(
    "EPUB_VALIDATOR_UPLOAD_DIR",
    "/opt/cms_runtime/data/uploads/post_prod/epub_validator",
)
EXTRACT_DIR = "extract"

try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
except Exception:
    pass


async def process_upload(
    file: UploadFile,
    db: Optional[Session] = None,
    user_id: Optional[int] = None,
    client: Optional[str] = None,
    client_code: Optional[str] = None,
    project_name: Optional[str] = None,
) -> dict:
    """Upload and extract a ZIP that contains <stem>.epub + <stem>.pdf.

    Returns a plain dict (never JSONResponse) so the caller (router) can
    wrap it however it likes.  The router is responsible for DB writes via
    ev_projects_db.create_project().
    """
    if not file.filename.endswith(".zip"):
        return {"status": False, "message": "Only ZIP files are allowed"}

    folder_name = project_name.strip() if project_name and project_name.strip() else Path(file.filename).stem
    filename = Path(file.filename).stem  # e.g. "mybook" (for expected inner epub/pdf filenames if matching stem)

    upload_folder = os.path.join(UPLOAD_DIR, folder_name)
    zip_path = os.path.join(upload_folder, file.filename)

    os.makedirs(upload_folder, exist_ok=True)

    # Save ZIP to disk
    with open(zip_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    extract_folder = os.path.join(upload_folder, EXTRACT_DIR)

    # If re-uploading an existing or soft-deleted project folder, clear old extracted files
    if os.path.exists(extract_folder):
        shutil.rmtree(extract_folder, ignore_errors=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            file_list = zip_ref.namelist()

            epub_names = [n for n in file_list if n.lower().endswith(".epub") and not os.path.basename(n).startswith("._")]
            pdf_names = [n for n in file_list if n.lower().endswith(".pdf") and not os.path.basename(n).startswith("._")]

            if not epub_names or not pdf_names:
                return {
                    "status": False,
                    "message": "ZIP must contain at least one .epub and one .pdf file",
                }

            epub_entry = epub_names[0]
            pdf_entry = pdf_names[0]

            from app.domains.post_prod.epub_validator.engine.loader import load_customer_config
            customer_key = client_code if client_code else client
            client_config = load_customer_config(customer_key)
            filename_format = client_config.get("upload", {}).get("filename_format")

            if filename_format:
                # Convert '{isbn}' / '{eisbn}' placeholder to a regex matching 10-13 digits
                pattern = (
                    re.escape(filename_format)
                    .replace(r'\{isbn\}', r'\d{10,13}')
                    .replace(r'\{eisbn\}', r'\d{10,13}')
                )
                regex = f"^{pattern}$"
                
                if not re.match(regex, os.path.basename(epub_entry), re.IGNORECASE):
                    zip_ref.close()
                    shutil.rmtree(upload_folder, ignore_errors=True)
                    return {
                        "status": False,
                        "message": f"EPUB filename in ZIP must strictly follow the format '{filename_format}' (where isbn/eisbn is 10-13 digits).",
                    }

            os.makedirs(extract_folder)
            for member in zip_ref.infolist():
                if member.is_dir():
                    continue
                filename = os.path.basename(member.filename)
                if not filename or filename.startswith(".") or member.filename.startswith("__MACOSX"):
                    continue
                source = zip_ref.open(member)
                target_path = os.path.join(extract_folder, filename)
                with open(target_path, "wb") as target:
                    shutil.copyfileobj(source, target)
                source.close()

        actual_epub_file = os.path.basename(epub_entry)
        actual_pdf_file = os.path.basename(pdf_entry)

        epub_path = os.path.join(extract_folder, actual_epub_file)
        pdf_path = os.path.join(extract_folder, actual_pdf_file)

        # Validate EPUB file size if max_epub_size_mb is configured in customer.json
        from ..engine.loader import load_customer_config
        cust_cfg = load_customer_config(client_code) if client_code else {}
        max_epub_mb = cust_cfg.get("max_epub_size_mb")
        if max_epub_mb:
            max_epub_bytes = float(max_epub_mb) * 1024 * 1024
            epub_size = os.path.getsize(epub_path)
            if epub_size > max_epub_bytes:
                size_mb = round(epub_size / (1024 * 1024), 2)
                return {
                    "status": False,
                    "message": f"EPUB file '{actual_epub_file}' size ({size_mb} MB) exceeds the maximum allowed limit of {max_epub_mb} MB."
                }

        epub_extract_path = os.path.join(extract_folder, "epub")
        os.makedirs(epub_extract_path, exist_ok=True)

        with zipfile.ZipFile(epub_path, "r") as epub_ref:
            epub_ref.extractall(epub_extract_path)

        total_files = sum(len(files) for _, _, files in os.walk(epub_extract_path))

        eisbn_extracted = None
        m = re.search(r'(\d{10,13})', actual_epub_file)
        if m:
            eisbn_extracted = m.group(1)

        # Detect language from OPF (e.g. content.opf)
        detected_language = None
        try:
            import glob
            import xml.etree.ElementTree as ET
            opf_matches = glob.glob(os.path.join(epub_extract_path, "**", "*.opf"), recursive=True)
            if opf_matches:
                opf_file = opf_matches[0]
                tree = ET.parse(opf_file)
                root = tree.getroot()
                # Find dc:language element regardless of XML namespace
                for elem in root.iter():
                    if elem.tag.endswith("language") and elem.text and elem.text.strip():
                        detected_language = elem.text.strip()
                        break
        except Exception:
            pass

        return {
            "status": True,
            "message": "Upload successful",
            "folder_name": folder_name,
            "extract_folder": extract_folder,
            "epub_extract_path": epub_extract_path,
            "epub_file": epub_path,
            "pdf_file": pdf_path,
            "total_files": total_files,
            "eisbn_extracted": eisbn_extracted,
            "language": detected_language,
        }

    except zipfile.BadZipFile:
        return {"status": False, "message": "Invalid ZIP file"}

    except Exception as e:
        return {"status": False, "message": str(e)}


def get_extract_files(folder_name: str) -> dict:
    extract_folder = os.path.join(UPLOAD_DIR, folder_name, EXTRACT_DIR, "epub")

    if not os.path.exists(extract_folder):
        return {"status": False, "message": "Folder not found"}

    files_data = []
    for root, _dirs, files in os.walk(extract_folder):
        for file in files:
            full_path = os.path.join(root, file)
            relative_path = os.path.relpath(full_path, extract_folder)
            files_data.append({"file_name": file, "path": relative_path})

    files_data.sort(key=lambda f: f["path"])

    return {
        "status": True,
        "folder": folder_name,
        "total_files": len(files_data),
        "files": files_data,
    }


def find_epub_file_path(folder_name: str) -> Path:
    """Locate the .epub file for a project dynamically.

    Repacks extracted workspace files (`extract/epub/`) if present so validators
    always inspect the latest edited XHTML files and outputs copy is updated.
    """
    upload_root = Path(UPLOAD_DIR)
    folder_path = upload_root / folder_name
    extract_path = folder_path / EXTRACT_DIR
    unzipped_epub_dir = extract_path / "epub"

    if unzipped_epub_dir.is_dir():
        from .repack_service import repack_epub
        return repack_epub(folder_name)

    # 1. Exact match
    exact = extract_path / f"{folder_name}.epub"
    if exact.is_file():
        return exact

    # 2. Any .epub file in extract directory
    if extract_path.is_dir():
        for p in extract_path.glob("*.epub"):
            if not p.name.startswith("._"):
                return p

    # 3. Any .epub file under folder directory recursively
    if folder_path.is_dir():
        for p in folder_path.rglob("*.epub"):
            if not p.name.startswith("._"):
                return p

    return exact


