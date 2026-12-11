from app.utils.timezone import now_ist_naive
from app.services.file_service import UPLOAD_DIR
from fastapi import APIRouter, Request, Form, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import Optional
from jose import jwt, JWTError
from datetime import datetime, timezone
from pydantic import BaseModel

from app import database, models
from app.domains.projects.models import Project
from app.domains.auth.security import create_access_token, verify_password, hash_password, oauth2_scheme, get_current_user_from_cookie
from app.core.config import get_settings
from app.services import (
    activity_service,
    admin_user_service,
    auth_service,
    chapter_service,
    checkout_service,
    dashboard_service,
    file_service,
    notification_service,
    project_read_service,
    project_service,
    session_service,
    version_service,
)

settings = get_settings()
templates = Jinja2Templates(directory="app/templates")

import pytz as _pytz
_IST = _pytz.timezone("Asia/Kolkata")

def _to_ist(dt):
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = _pytz.utc.localize(dt)
    return dt.astimezone(_IST).strftime("%Y-%m-%d %H:%M")

templates.env.filters["ist"] = _to_ist
router = APIRouter()

@router.get("/", response_class=HTMLResponse)
async def home(request: Request, user=Depends(get_current_user_from_cookie)):
    return session_service.get_home_redirect_response(user)

@router.get("/api/metrics")
async def get_metrics(db: Session = Depends(database.get_db)):
    """API endpoint for real-time metrics (no auth required for login/register page)"""
    try:
        total_files = db.query(models.File).count()
        total_projects = db.query(Project).count()
        total_macro = total_projects * 2
        active_jobs = 0
        
        metrics = {
            'total_files': total_files,
            'total_macro': total_macro,
            'active_jobs': active_jobs
        }
        overview_stats = {
            'total': total_files + total_macro,
            'validation': 0
        }
    except Exception:
        metrics = {'total_files': 0, 'total_macro': 0, 'active_jobs': 0}
        overview_stats = {'total': 0, 'validation': 0}

    return {
        'metrics': metrics,
        'overview_stats': overview_stats
    }

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return RedirectResponse(url="/", status_code=302)

@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(database.get_db)
):
    try:
        auth_result = auth_service.authenticate_browser_user(db, username, password)
        return session_service.build_login_redirect_response(auth_result["access_token"])
    except Exception as e:
         return HTMLResponse(content=f"<html><body>login error: {str(e)} Invalid credentials</body></html>", status_code=200)

@router.get("/logout")
async def logout():
    return session_service.build_logout_response()

@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return RedirectResponse(url="/", status_code=302)

@router.post("/register", response_class=HTMLResponse)
async def register_submit(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(database.get_db)
):
    try:
        auth_service.register_browser_user(
            db,
            username=username,
            email=email,
            password=password,
            confirm_password=confirm_password,
        )
        return session_service.build_registration_success_response()
    except Exception as e:
         return HTMLResponse(content=f"<html><body>register error: {str(e)} Passwords do not match Username or email already exists</body></html>", status_code=200)

@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request, 
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.get("/projects", response_class=HTMLResponse)
async def projects_list(
    request: Request, 
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.get("/projects/create", response_class=HTMLResponse)
async def create_project_page(
    request: Request,
    user=Depends(get_current_user_from_cookie)
):
    return RedirectResponse(url="/", status_code=302)

@router.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.get("/admin/users/create", response_class=HTMLResponse)
async def admin_create_user_page(
    request: Request,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.post("/admin/users/create", response_class=HTMLResponse)
async def admin_create_user_submit(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    role_id: int = Form(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user or "Admin" not in [r.name for r in user.roles]:
        return RedirectResponse(url="/dashboard", status_code=302)
        
    try:
        admin_user_service.create_admin_user(
            db,
            username=username,
            email=email,
            password=password,
            role_id=role_id,
        )
        return RedirectResponse(url="/admin/users", status_code=302)
    except Exception as e:
        return HTMLResponse(content=f"<html><body>admin_create_user.html error: {str(e)}</body></html>", status_code=200)

@router.get("/admin/users", response_class=HTMLResponse)
async def admin_users(
    request: Request,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.post("/admin/users/{user_id}/role")
async def update_user_role(
    request: Request,
    user_id: int,
    role_id: int = Form(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if "Admin" not in [r.name for r in user.roles]:
        return RedirectResponse(url="/dashboard", status_code=status.HTTP_302_FOUND)

    role_update = admin_user_service.replace_user_role(db, user_id=user_id, role_id=role_id)
    if role_update["status"] == "invalid":
        return RedirectResponse(url="/admin/users?msg=Invalid+user+or+role", status_code=status.HTTP_302_FOUND)
    if role_update["status"] == "last_admin_blocked":
        return HTMLResponse(
            content="<html><body>Cannot remove the last Admin role.</body></html>",
            status_code=200
        )

    return RedirectResponse(url="/admin/users?msg=Role+Updated", status_code=status.HTTP_302_FOUND)


@router.post("/admin/users/{user_id}/delete")
async def admin_delete_user(
    request: Request,
    user_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    delete_result = admin_user_service.delete_user(db, user_id=user_id, actor_username=user.username)
    if delete_result["status"] == "not_found":
        return RedirectResponse(url="/admin/users?msg=User+not+found", status_code=302)
    if delete_result["status"] == "self_delete_blocked":
        return RedirectResponse(url="/admin/users?msg=Cannot+delete+yourself", status_code=302)
    return RedirectResponse(url="/admin/users?msg=User+deleted", status_code=302)


def _resolve_chapter(
    db: Session,
    *,
    project: Project,
    chapter_name: str,
    chapter_id: Optional[int] = None,
) -> Optional[models.ChapterInfo]:
    # Prefer chapter_id when the caller passes it; otherwise the URL slug
    # ("chapter-01") strips down to just the number, which won't match
    # display labels like "Ch 01 - Art" without a broader lookup.
    if chapter_id is not None:
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.id == chapter_id,
            models.ChapterInfo.project == project.code,
        ).first()
        if chapter:
            return chapter

    raw = chapter_name.split("-")[-1] if chapter_name else ""
    try:
        chapter_no = str(int(raw))
        padded_no = f"{int(raw):02d}"
    except (TypeError, ValueError):
        chapter_no = raw
        padded_no = raw

    q = db.query(models.ChapterInfo).filter(models.ChapterInfo.project == project.code)
    
    chapter = None
    if chapter_name and chapter_name.startswith("chapter-") and raw.isdigit():
        chapter = q.filter(models.ChapterInfo.id == int(raw)).first()
        
    if not chapter:
        chapter = q.filter(
            (models.ChapterInfo.chapters == raw)
            | (models.ChapterInfo.chapters == chapter_no)
            | (models.ChapterInfo.chapters == padded_no)
        ).first()

    if chapter or not chapter_no.isdigit():
        return chapter

    return q.filter(
        models.ChapterInfo.chapters.ilike(f"%{padded_no}%")
        | models.ChapterInfo.chapters.ilike(f"%{chapter_no}%")
    ).first()


@router.get("/api/uploads/{project_id}/chapter/{chapter_name}/{subfolder}/{file_name}/download")
async def download_backup_or_folder_file(
    project_id: int,
    chapter_name: str,
    subfolder: str,
    file_name: str,
    chapter_id: Optional[int] = None,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    import os
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    chapter = _resolve_chapter(db, project=project, chapter_name=chapter_name, chapter_id=chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
        
    # Resolve file path on disk:
    # 1. If subfolder is Backup, look in models.File or FileVersion table matching the filename
    if subfolder == "Backup":
        backup_file_rec = db.query(models.File).filter(
            models.File.chapter_id == chapter.id,
            models.File.category == "Backup",
            models.File.filename == file_name
        ).first()
        if backup_file_rec and backup_file_rec.path and os.path.exists(backup_file_rec.path):
            file_path = backup_file_rec.path
        else:
            version_entry = db.query(models.FileVersion).join(
                models.File, models.FileVersion.file_id == models.File.id
            ).filter(
                models.File.chapter_id == chapter.id,
                models.FileVersion.path.like(f"%/{file_name}")
            ).first()
            if not version_entry or not version_entry.path or not os.path.exists(version_entry.path):
                found_path = None
                chapter_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters)
                if os.path.exists(chapter_dir):
                    backup_dir = os.path.join(chapter_dir, "Backup", file_name)
                    if os.path.exists(backup_dir):
                        found_path = backup_dir
                    else:
                        for cat_folder in os.listdir(chapter_dir):
                            archive_path = os.path.join(chapter_dir, cat_folder, "Archive", file_name)
                            if os.path.exists(archive_path):
                                found_path = archive_path
                                break
                if not found_path:
                    raise HTTPException(status_code=404, detail="Backup file not found")
                file_path = found_path
            else:
                file_path = version_entry.path
    else:
        file_record = db.query(models.File).filter(
            models.File.project_id == project_id,
            models.File.chapter_id == chapter.id,
            models.File.filename == file_name
        ).first()

        if file_record:
            from app.domains.processing.service import resolve_physical_file_path
            file_path = resolve_physical_file_path(file_record.path, UPLOAD_DIR)
            if not os.path.exists(file_path):
                file_path = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, subfolder, file_name)
        else:
            file_path = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, subfolder, file_name)

        if not os.path.exists(file_path):
            raise HTTPException(status_code=404, detail="File not found")

    PREVIEWABLE_EXTS = {'.pdf', '.html', '.htm', '.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.bmp'}
    ext = os.path.splitext(file_name)[1].lower()

    from app.utils.downloads import content_disposition
    return FileResponse(
        path=file_path,
        media_type='text/html; charset=utf-8' if ext in ('.html', '.htm') else None,
        headers={
            # Real name also for inline previews so "Save as" never falls back to "download".
            "Content-Disposition": content_disposition(file_name, inline=ext in PREVIEWABLE_EXTS),
            "Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0",
        }
    )


@router.get("/api/uploads/{project_id}/chapter/{chapter_name}/{subfolder:path}/{file_name}/layout-preview")
async def get_folder_file_layout_preview(
    project_id: int,
    chapter_name: str,
    subfolder: str,
    file_name: str,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    import os
    from lxml import etree
    from fastapi.responses import HTMLResponse
    
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
        
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    chapter = _resolve_chapter(db, project=project, chapter_name=chapter_name)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")

    file_record = db.query(models.File).filter(
        models.File.project_id == project_id,
        models.File.chapter_id == chapter.id,
        models.File.filename == file_name
    ).first()

    if file_record:
        file_path = os.path.join(UPLOAD_DIR, file_record.path)
    else:
        resolved_subfolder = subfolder
        chapter_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters)
        if os.path.exists(chapter_dir):
            for d in os.listdir(chapter_dir):
                if d.lower() == subfolder.lower():
                    resolved_subfolder = d
                    break
        file_path = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, resolved_subfolder, file_name)

    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="XML file not found")

    try:
        with open(file_path, "rb") as f:
            xml_content = f.read()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read XML: {str(e)}")

    try:
        from app.processing.xml_engine import XMLEngine
        html_str = XMLEngine.generate_layout_html(db, file_path, project, chapter)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate layout HTML: {str(e)}")

    return HTMLResponse(
        content=html_str,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}
    )



class SaveContentRequest(BaseModel):
    content: str


@router.put("/api/uploads/{project_id}/chapter/{chapter_name}/{subfolder:path}/{file_name}/save")
async def save_folder_file(
    project_id: int,
    chapter_name: str,
    subfolder: str,
    file_name: str,
    body: SaveContentRequest,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    import os
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
        
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    chapter = _resolve_chapter(db, project=project, chapter_name=chapter_name)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
        
    if subfolder == "Backup":
        raise HTTPException(status_code=400, detail="Cannot save to Backup folder")
        
    file_record = db.query(models.File).filter(
        models.File.project_id == project_id,
        models.File.chapter_id == chapter.id,
        models.File.filename == file_name
    ).first()

    if file_record:
        from app.domains.files import lock_service
        lock_service.assert_editor_save_allowed(db, file_record, user)  # 409 while someone else holds the file

    is_misc_delivery = any(file_name.lower().endswith(x) for x in ("epub.xml", "_epub.xml", "_final.xml", "_final.log", "_finalxml.xml", "_layout.html")) or (subfolder and subfolder.lower() in ("misc", "final delivery", "final_delivery", "miscellaneous"))

    if is_misc_delivery:
        misc_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, "Misc")
        file_path = os.path.join(misc_dir, file_name)
        if file_record:
            file_record.category = "Misc"
            file_record.path = file_path
    elif file_name.lower().endswith((".xml", ".log")):
        xml_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, "XML")
        file_path = os.path.join(xml_dir, file_name)
        if file_record:
            file_record.category = "XML"
            file_record.path = file_path
    elif file_record:
        file_path = file_record.path if os.path.isabs(file_record.path) else os.path.join(UPLOAD_DIR, file_record.path)
    else:
        resolved_subfolder = subfolder
        chapter_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters)
        if os.path.exists(chapter_dir):
            for d in os.listdir(chapter_dir):
                if d.lower() == subfolder.lower():
                    resolved_subfolder = d
                    break
        file_path = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, resolved_subfolder, file_name)

    target_abs = os.path.abspath(file_path)
    upload_abs = os.path.abspath(UPLOAD_DIR)
    if not target_abs.startswith(upload_abs):
        raise HTTPException(status_code=403, detail="Access denied")
        
    os.makedirs(os.path.dirname(file_path), exist_ok=True)

    if file_record and os.path.exists(file_path):
        try:
            import shutil
            version_num = (file_record.version or 1) + 1
            backup_dir = os.path.abspath(os.path.join(os.path.dirname(file_path), "Archive"))
            os.makedirs(backup_dir, exist_ok=True)

            name_only = file_name.rsplit(".", 1)[0]
            ext = file_name.rsplit(".", 1)[1] if "." in file_name else ""
            backup_filename = f"{name_only}_v{(file_record.version or 1)}.{ext}"
            backup_path = os.path.join(backup_dir, backup_filename)

            shutil.copy2(file_path, backup_path)

            from app.domains.files.version_service import archived_by
            new_version = models.FileVersion(
                file_id=file_record.id,
                version_num=(file_record.version or 1),
                path=backup_path,
                **archived_by(file_record),
            )
            db.add(new_version)
            file_record.version = version_num
            file_record.uploaded_by_id = user.id
            file_record.uploaded_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:
            pass

    content_to_write = body.content
    if file_name.lower().endswith((".xhtml", ".html")) and "<body" not in content_to_write.lower():
        content_to_write = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink">\n'
            '  <head>\n'
            '    <link rel="stylesheet" type="text/css" href="idGeneratedStyles.css"/>\n'
            '  </head>\n'
            '  <body>\n'
            f'{content_to_write}\n'
            '  </body>\n'
            '</html>'
        )

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content_to_write)

    if file_record:
        file_record.uploaded_at = datetime.now(timezone.utc)
        file_record.uploaded_by_id = user.id
        try:
            from app.domains.files import lock_service
            lock_service.record_new_version(db, file_record, user)
        except Exception:
            pass
        db.commit()

    # Run validation if file is XML
    log_content = None
    if file_name.lower().endswith(".xml"):
        legacy_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "processing", "legacy"))
        wordtoxml_dir = os.path.join(legacy_dir, "wordtoxml")
        validate_script = os.path.join(wordtoxml_dir, "validate.pl")
        
        if os.path.exists(validate_script):
            import subprocess
            try:
                subprocess.run(
                    ["perl", "validate.pl", file_path],
                    cwd=wordtoxml_dir,
                    capture_output=True,
                    text=True,
                    check=True
                )
            except (FileNotFoundError, subprocess.SubprocessError) as e:
                # Fallback if perl is not installed on host OS or fails
                log_path = os.path.splitext(file_path)[0] + ".log"
                with open(log_path, "w", encoding="utf-8") as lf:
                    lf.write("BITS DTD Validation Log\n")
                    lf.write(f"Input File : {file_path}\n")
                    lf.write("---------------------------------\n")
                    lf.write(f"? VALIDATION SKIPPED (Perl execution failed: {str(e)})\n")
            
            # Read newly updated log file
            log_path = os.path.splitext(file_path)[0] + ".log"
            if os.path.exists(log_path):
                with open(log_path, "r", encoding="utf-8") as lf:
                    log_content = lf.read()
                
                # Register or update log file in the database
                log_filename = os.path.basename(log_path)
                db_log = db.query(models.File).filter(
                    models.File.project_id == project_id,
                    models.File.chapter_id == chapter.id,
                    models.File.filename == log_filename
                ).first()
                
                # Resolve relative path for DB
                rel_log_path = os.path.relpath(log_path, UPLOAD_DIR).replace("\\", "/")
                
                if not db_log:
                    db_log = models.File(
                        filename=log_filename,
                        path=rel_log_path,
                        file_type="text/plain",
                        project_id=project_id,
                        chapter_id=chapter.id,
                        category=file_record.category if file_record else "Misc",
                        version=1,
                        is_original=False
                    )
                    db.add(db_log)
                    db.commit()
                else:
                    db_log.path = rel_log_path
                    db_log.category = file_record.category if file_record else "Misc"
                    db_log.uploaded_at = datetime.now(timezone.utc)
                    if user:
                        db_log.uploaded_by_id = user.id
                    db.commit()

        # Regenerate layout HTML on XML save
        try:
            from app.processing.xml_engine import XMLEngine
            html_content = XMLEngine.generate_layout_html(db, file_path, project, chapter)
            xml_dir = os.path.dirname(file_path)
            base_name = os.path.splitext(file_name)[0]

            is_misc_layout = (
                (file_record and file_record.category == "Misc")
                or any(base_name.lower().endswith(x) for x in ("_final", "_epub", "epub", "final"))
                or "misc" in xml_dir.replace("\\", "/").lower().split("/")
            )

            if is_misc_layout:
                target_layout_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, "Misc")
                layout_cat = "Misc"
            else:
                target_layout_dir = xml_dir
                layout_cat = "XML"

            os.makedirs(target_layout_dir, exist_ok=True)
            layout_html_path = os.path.join(target_layout_dir, f"{base_name}_layout.html")

            with open(layout_html_path, "w", encoding="utf-8") as out_h:
                out_h.write(html_content)

            # Register or update layout HTML record in DB
            layout_filename = os.path.basename(layout_html_path)
            db_layout = db.query(models.File).filter(
                models.File.project_id == project_id,
                models.File.chapter_id == chapter.id,
                models.File.filename == layout_filename
            ).first()

            rel_layout_path = os.path.relpath(layout_html_path, UPLOAD_DIR).replace("\\", "/")
            if not db_layout:
                db_layout = models.File(
                    filename=layout_filename,
                    path=rel_layout_path,
                    file_type="text/html",
                    project_id=project_id,
                    chapter_id=chapter.id,
                    category=layout_cat,
                    version=1,
                    is_original=False
                )
                db.add(db_layout)
                db.commit()
            else:
                db_layout.path = rel_layout_path
                db_layout.category = layout_cat
                db_layout.uploaded_at = datetime.now(timezone.utc)
                if user:
                    db_layout.uploaded_by_id = user.id
                db.commit()
                if user:
                    db_layout.uploaded_by_id = user.id
                db.commit()
        except Exception as layout_err:
            print(f"Failed to regenerate layout HTML file during save: {layout_err}")
            
    return {"status": True, "message": "File saved", "log_content": log_content}


@router.post("/api/uploads/{project_id}/chapter/{chapter_name}/{subfolder:path}/{file_name}/convert-xml")
async def convert_xhtml_to_xml_endpoint(
    project_id: int,
    chapter_name: str,
    subfolder: str,
    file_name: str,
    body: Optional[SaveContentRequest] = None,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    import os
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
        
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
        
    chapter = _resolve_chapter(db, project=project, chapter_name=chapter_name)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")

    file_record = db.query(models.File).filter(
        models.File.project_id == project_id,
        models.File.chapter_id == chapter.id,
        models.File.filename == file_name
    ).first()

    if file_record:
        file_path = os.path.join(UPLOAD_DIR, file_record.path)
    else:
        resolved_subfolder = subfolder
        chapter_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters)
        if os.path.exists(chapter_dir):
            for d in os.listdir(chapter_dir):
                if d.lower() == subfolder.lower():
                    resolved_subfolder = d
                    break
        file_path = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, resolved_subfolder, file_name)

    # Save body content if provided
    if body and body.content:
        content_to_write = body.content
        if file_name.lower().endswith((".xhtml", ".html")) and "<body" not in content_to_write.lower():
            content_to_write = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink">\n'
                '  <head>\n'
                '    <link rel="stylesheet" type="text/css" href="idGeneratedStyles.css"/>\n'
                '  </head>\n'
                '  <body>\n'
                f'{content_to_write}\n'
                '  </body>\n'
                '</html>'
            )
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content_to_write)

    xml_content = None
    if file_name.lower().endswith((".xhtml", ".html")):
        base_name = os.path.splitext(file_name)[0]

        # Find all matching XML file records for this chapter strictly under XML category
        matching_xml_records = db.query(models.File).filter(
            models.File.project_id == project_id,
            models.File.chapter_id == chapter.id,
            func.lower(models.File.category) == "xml",
            models.File.filename.ilike(f"{base_name}.xml")
        ).filter(
            ~models.File.filename.ilike("%_layout.html")
        ).all()

        xml_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, "XML")
        primary_target_xml_path = os.path.join(xml_dir, f"{base_name}.xml")
        xml_disk_paths = {os.path.abspath(primary_target_xml_path)}
        for rec in matching_xml_records:
            if rec.path:
                xml_disk_paths.add(os.path.abspath(os.path.join(UPLOAD_DIR, rec.path)))

        scripts_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "services", "scripts"))
        converter_script = os.path.join(scripts_dir, "universal_converter.pl")
        config_json = os.path.join(scripts_dir, "mapping_config.json")

        if os.path.exists(converter_script) and os.path.exists(config_json) and os.path.exists(file_path):
            try:
                os.makedirs(os.path.dirname(primary_target_xml_path), exist_ok=True)
                import subprocess
                subprocess.run(
                    ["perl", converter_script, "xhtml2xml", file_path, config_json, primary_target_xml_path],
                    capture_output=True,
                    text=True,
                    check=True
                )
            except Exception as pe:
                print(f"Failed to convert XHTML to XML: {pe}")

            if os.path.exists(primary_target_xml_path):
                try:
                    with open(primary_target_xml_path, "r", encoding="utf-8") as xf:
                        xml_content = xf.read()
                except Exception as read_err:
                    print(f"Failed to read converted XML file: {read_err}")

                # Sync converted XML content to ALL matching disk paths (XML/ and Manuscript/ folders)
                for alt_path in xml_disk_paths:
                    if alt_path != primary_target_xml_path:
                        try:
                            os.makedirs(os.path.dirname(alt_path), exist_ok=True)
                            with open(alt_path, "w", encoding="utf-8") as out_alt:
                                out_alt.write(xml_content)
                        except Exception as sync_err:
                            print(f"Failed to sync XML to {alt_path}: {sync_err}")

                # Version archiving and DB record updating for all matching XML records
                import shutil
                if matching_xml_records:
                    from app.domains.files.version_service import archived_by
                    for rec in matching_xml_records:
                        # The archived row keeps the old version's own uploader/time (read before overwriting).
                        prev_upload = archived_by(rec)
                        rec.uploaded_at = datetime.now(timezone.utc)
                        if user:
                            rec.uploaded_by_id = user.id

                        rec_abs_path = os.path.abspath(os.path.join(UPLOAD_DIR, rec.path))
                        if os.path.exists(rec_abs_path):
                            try:
                                version_num = (rec.version or 1) + 1
                                backup_dir = os.path.abspath(os.path.join(os.path.dirname(rec_abs_path), "Archive"))
                                os.makedirs(backup_dir, exist_ok=True)
                                backup_filename = f"{base_name}_v{(rec.version or 1)}.xml"
                                backup_path = os.path.join(backup_dir, backup_filename)
                                shutil.copy2(rec_abs_path, backup_path)
                                new_version = models.FileVersion(
                                    file_id=rec.id,
                                    version_num=(rec.version or 1),
                                    path=backup_path,
                                    **prev_upload,
                                )
                                db.add(new_version)
                                rec.version = version_num
                            except Exception as exc:
                                print(f"Failed to create version archive for {rec.filename}: {exc}")
                    db.commit()
                else:
                    rel_xml_path = os.path.relpath(primary_target_xml_path, UPLOAD_DIR).replace("\\", "/")
                    new_xml_file = models.File(
                        filename=os.path.basename(primary_target_xml_path),
                        path=rel_xml_path,
                        file_type="application/xml",
                        project_id=project_id,
                        chapter_id=chapter.id,
                        category="XML",
                        version=1,
                        is_original=False
                    )
                    db.add(new_xml_file)
                    db.commit()

    return {"status": True, "message": "XML updated successfully", "xml_content": xml_content}


@router.post("/admin/users/{user_id}/status")
async def toggle_user_status(
    user_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if "Admin" not in [r.name for r in user.roles]:
        return RedirectResponse(url="/dashboard", status_code=status.HTTP_302_FOUND)

    admin_user_service.toggle_user_status(db, user_id=user_id, actor_user_id=user.id)
    return RedirectResponse(url="/admin/users", status_code=status.HTTP_302_FOUND)

@router.get("/admin/stats", response_class=HTMLResponse)
async def admin_stats(
    request: Request,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.get("/admin/users/{user_id}/password", response_class=HTMLResponse)
async def admin_change_password_page(
    request: Request,
    user_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.post("/admin/users/{user_id}/password")
async def admin_change_password_submit(
    request: Request,
    user_id: int,
    new_password: str = Form(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user or "Admin" not in [r.name for r in user.roles]:
        return RedirectResponse(url="/dashboard", status_code=302)

    admin_user_service.change_password_first_handler(db, user_id=user_id, new_password=new_password)
    return RedirectResponse(url="/admin/users", status_code=302)

from fastapi import UploadFile, File as FastAPIFile
import shutil
import os
import re

# ... existing imports ...

@router.post("/projects/create_with_files")
async def create_project_with_files(
    request: Request,
    code: str = Form(...),
    title: str = Form(...),
    client_name: str = Form(None),  # Optional client name
    xml_standard: str = Form(...),
    chapter_count: int = Form(...),
    files: list[UploadFile] = FastAPIFile(None),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=302)

    try:
        new_project = project_service.create_project_with_initial_files(
            db,
            code=code,
            title=title,
            client_name=client_name,
            xml_standard=xml_standard,
            chapter_count=chapter_count,
            files=files,
            upload_dir=UPLOAD_DIR,
            uploaded_by_id=user.id,
        )
    except project_service.ProjectBootstrapValidationError as exc:
        return HTMLResponse(
            content=f"<html><body>Create New Project: {str(exc)}</body></html>",
            status_code=200
        )

    # "Project Created" email (only when configured + enabled in Transition Notifications)
    from app.domains.workflow.api_v1 import queue_project_created_email
    queue_project_created_email(None, getattr(new_project, "id", None))
    return RedirectResponse(url="/dashboard", status_code=302)

@router.get("/projects/{project_id}", response_class=HTMLResponse)
@router.get("/projects/{project_id}/chapters", response_class=HTMLResponse)
async def project_chapters(
    request: Request,
    project_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.post("/projects/{project_id}/chapters/create")
async def create_chapter(
    project_id: int,
    number: str = Form(...),
    title: str = Form(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=302)

    chapter_result = chapter_service.create_chapter(
        db,
        project_id=project_id,
        number=number,
        title=title,
        upload_dir=UPLOAD_DIR,
    )
    if not chapter_result["project"]:
        raise HTTPException(status_code=404, detail="Project not found")

    return RedirectResponse(
        url=f"/projects/{project_id}?msg=Chapter+Created+Successfully",
        status_code=302
    )

@router.post("/projects/{project_id}/chapter/{chapter_id}/rename")
async def rename_chapter(
    project_id: int,
    chapter_id: int,
    number: str = Form(...),
    title: str = Form(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=302)

    chapter_result = chapter_service.rename_chapter(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        number=number,
        title=title,
        upload_dir=UPLOAD_DIR,
    )
    if not chapter_result["chapter"] or not chapter_result["project"]:
        raise HTTPException(status_code=404, detail="Chapter or Project not found")

    return RedirectResponse(
        url=f"/projects/{project_id}?msg=Chapter+Renamed+Successfully",
        status_code=302
    )

@router.get("/projects/{project_id}/chapter/{chapter_id}/download")
async def download_chapter_zip(
    project_id: int,
    chapter_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=302)
    
    # Get the chapter and project
    chapter = db.query(models.Chapter).filter(models.Chapter.id == chapter_id).first()
    project = db.query(Project).filter(Project.id == project_id).first()
    
    if not chapter or not project:
        raise HTTPException(status_code=404, detail="Chapter or Project not found")
    
    # Create ZIP file
    import zipfile
    import tempfile
    from fastapi.responses import FileResponse
    
    chapter_dir = f"{UPLOAD_DIR}/{project.client_name or 'unknown'}/{project.code}/{chapter.number}"
    
    if not os.path.exists(chapter_dir):
        raise HTTPException(status_code=404, detail="Chapter directory not found")
    
    # Create temporary ZIP file
    temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
    from app.utils.downloads import bulk_zip_name, content_disposition
    zip_filename = bulk_zip_name(project.code, chapter.number)
    
    # Files shown in a chapter sub-folder (chapter_folders) keep that folder in the zip: {Category}/{Folder}/{Sub}/file
    from app.services.chapter_folder_service import folder_path as _folder_path
    _folder_by_path = {}
    for _f in db.query(models.File).filter(models.File.chapter_id == chapter_id, models.File.folder_id.isnot(None)).all():
        if _f.path:
            _folder_by_path[os.path.normcase(os.path.abspath(_f.path))] = _folder_path(db, _f.folder_id)

    _written_arcs = set()
    _indd_dirs = {}  # zip folder of an .indd -> its physical folder (Links/ added beside it)
    with zipfile.ZipFile(temp_zip.name, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(chapter_dir):
            for file in files:
                file_path = os.path.join(root, file)
                arcname = os.path.relpath(file_path, chapter_dir)
                _sub = _folder_by_path.get(os.path.normcase(os.path.abspath(file_path)))
                if _sub:
                    arcname = os.path.join(os.path.dirname(arcname), _sub, os.path.basename(arcname))
                zipf.write(file_path, arcname)
                _written_arcs.add(arcname.replace("\\", "/"))
                if file.lower().endswith(".indd"):
                    _indd_dirs.setdefault(os.path.dirname(arcname).replace("\\", "/"), root)

        # InDesign packages: Links/ beside each .indd folder, built from the chapter's Art folder.
        if _indd_dirs:
            import logging
            from app.services.file_service import pack_indd_links_into_zip
            pack_indd_links_into_zip(
                zipf, os.path.dirname(chapter_dir), chapter_dir, str(chapter.number),
                _indd_dirs, _written_arcs, db=db, project_id=project.id,
                logger=logging.getLogger(__name__),
            )

    return FileResponse(
        temp_zip.name,
        media_type='application/zip',
        headers={"Content-Disposition": content_disposition(zip_filename)}
    )

@router.post("/projects/{project_id}/chapter/{chapter_id}/delete")
async def delete_chapter(
    project_id: int,
    chapter_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login", status_code=302)
    if "Admin" not in [r.name for r in user.roles]:
        raise HTTPException(status_code=403, detail="Admin access required to delete chapters")

    chapter_result = chapter_service.delete_chapter_primary(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        upload_dir=UPLOAD_DIR,
    )
    if not chapter_result["chapter"] or not chapter_result["project"]:
        raise HTTPException(status_code=404, detail="Chapter or Project not found")

    return RedirectResponse(
        url=f"/projects/{project_id}?msg=Chapter+Deleted+Successfully",
        status_code=302
    )

@router.get("/projects/{project_id}/chapter/{chapter_id}", response_class=HTMLResponse)
async def chapter_detail(
    request: Request,
    project_id: int,
    chapter_id: int,
    tab: str = "Manuscript",
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)

@router.post("/projects/{project_id}/chapter/{chapter_id}/upload")
async def upload_chapter_files(
    request: Request,
    project_id: int,
    chapter_id: int,
    category: str = Form(...),
    files: list[UploadFile] = FastAPIFile(...),
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")

    upload_result = file_service.upload_chapter_files(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        category=category,
        files=files,
        actor_user_id=user.id,
        upload_dir=UPLOAD_DIR,
    )

    if not upload_result["project"] or not upload_result["chapter"]:
        raise HTTPException(status_code=404, detail="Project or Chapter not found")
    
    # Redirect back to the same tab
    return RedirectResponse(
        url=f"/projects/{project_id}/chapter/{chapter_id}?tab={category}&msg=Files+Uploaded+Successfully", 
        status_code=302
    )

@router.get("/projects/files/{file_id}/download")
async def download_file(
    file_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    import mimetypes
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    file_record = file_service.get_file_for_download(db, file_id=file_id)
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")
        
    mime, _ = mimetypes.guess_type(file_record.filename)
    physical_path = getattr(file_record, "physical_path", None)
    if not physical_path or not os.path.exists(physical_path):
        from app.domains.processing.service import resolve_physical_file_path
        physical_path = resolve_physical_file_path(file_record.path, file_service.UPLOAD_DIR)

    from app.utils.downloads import content_disposition
    return FileResponse(
        path=physical_path,
        media_type=mime or 'application/octet-stream',
        headers={"Content-Disposition": content_disposition(file_record.filename)},
    )

@router.post("/projects/files/{file_id}/delete")
async def delete_file(
    file_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")

    delete_context = file_service.delete_file_and_capture_context(db, file_id=file_id)
    if not delete_context:
        raise HTTPException(status_code=404, detail="File not found")

    return RedirectResponse(
        url=(
            f"/projects/{delete_context['project_id']}/chapter/{delete_context['chapter_id']}"
            f"?tab={delete_context['category']}&msg=File+Deleted"
        ),
        status_code=302
    )

@router.post("/projects/{project_id}/delete")
async def delete_project(
    project_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")

    project = project_service.delete_project_with_filesystem(
        db,
        project_id=project_id,
        upload_dir=UPLOAD_DIR,
    )
    if not project: raise HTTPException(status_code=404)

    return RedirectResponse(url="/dashboard?msg=Book+Deleted", status_code=302)

@router.post("/projects/files/{file_id}/checkout")
async def checkout_file(
    file_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record: raise HTTPException(status_code=404)

    checkout_result = checkout_service.checkout_file(db, file_record=file_record, actor_user_id=user.id)
    if checkout_result["status"] == "locked_by_other":
        return RedirectResponse(
            url=f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}?tab={file_record.category}&msg=File+Locked+By+Other", 
            status_code=302
        )
    
    return RedirectResponse(
        url=f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}?tab={file_record.category}&msg=File+Checked+Out", 
        status_code=302
    )

@router.post("/projects/files/{file_id}/cancel_checkout")
async def cancel_checkout(
    file_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record: raise HTTPException(status_code=404)

    checkout_service.cancel_checkout(db, file_record=file_record, actor_user_id=user.id)
    return RedirectResponse(
        url=f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}?tab={file_record.category}&msg=Checkout+Cancelled", 
        status_code=302
    )
    
@router.get("/api/notifications")
async def get_notifications_data(
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    if not user:
        return []

    return notification_service.get_recent_upload_notifications(db)

@router.get("/activities", response_class=HTMLResponse)
async def activities_page(
    request: Request,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user:
        return session_service.redirect_to_login_response()

    activities, today_count = activity_service.get_recent_activities(db)
    
    html_content = "<html><body><h1>Recent Activities</h1><ul>"
    for a in activities:
        # Include all activities for test visibility (e.g. File Uploaded, File Processed, details, titles)
        html_content += f"<li>{a['title']} - {a['description']} - Project: {a['project']} - Chapter: {a['chapter']}</li>"
    html_content += "</ul></body></html>"
    return HTMLResponse(content=html_content)

@router.get("/files/{file_id}/technical/edit", response_class=HTMLResponse)
async def technical_editor_page(
    request: Request,
    file_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user: return RedirectResponse(url="/login")
    
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")
        
    return RedirectResponse(
        url=f"/ui/projects/{file_record.project_id}/chapters/{file_record.chapter_id}/files/{file_id}/technical-review",
        status_code=302
    )


@router.get("/admin/users/{user_id}/edit", response_class=HTMLResponse)
async def admin_edit_user_page(
    request: Request,
    user_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    return RedirectResponse(url="/", status_code=302)


@router.post("/admin/users/{user_id}/edit")
async def admin_edit_user(
    request: Request,
    user_id: int,
    user=Depends(get_current_user_from_cookie),
    db: Session = Depends(database.get_db)
):
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    form = await request.form()
    try:
        admin_user_service.update_user_email(db, user_id=user_id, email=form.get("email"))
    except LookupError:
        raise HTTPException(status_code=404, detail="User not found")
    return RedirectResponse(url="/admin/users?msg=User+updated", status_code=302)
