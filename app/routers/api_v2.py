import json
import os
import shutil
import tempfile
import zipfile
import uuid
import re
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File as FastAPIFile, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pathlib import Path
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app import database, models, schemas_v2
from app.domains.projects.models import Project, ProjectStylesheet
from app.domains.workflow.models import StageMaster, WorkflowMaster
from app.domains.projects.po_intake import service as po_intake_service
from app.domains.auth.security import get_current_user_from_cookie, get_user_full_name
from app.domains.files import image_preview_service
from app.domains.files import page_count as _proof_page_count  # noqa: F401  (registers Proof PDF page_count listener)
from app.core.config import get_settings
from app.core.paths import UPLOADS_DIR
from app.services import (
    activity_service,
    admin_user_service,
    auth_service,
    chapter_service,
    checkout_service,
    dashboard_service,
    file_service,
    notification_service,
    project_service,
    project_read_service,
    processing_service,
    session_service,
    structuring_review_service,
    stylesheet_service,
    technical_editor_service,
    version_service,
)
from app.utils.timezone import now_ist_naive
from app.utils.inject_styles import inject_publisher_styles
from app.utils.downloads import bulk_zip_name, content_disposition
from app.processing.ppd_engine import PPDEngine
from app.processing.permissions_engine import PermissionsEngine
from app.processing.technical_engine import TechnicalEngine
from app.processing.legacy.highlighter.technical_editor import TechnicalEditor
from app.processing.references_engine import ReferencesEngine
from app.processing.structuring_engine import StructuringEngine
from app.processing.bias_engine import BiasEngine
from app.processing.ai_extractor_engine import AIExtractorEngine
from app.processing.xml_engine import XMLEngine
from app.processing.art_validation_engine import ArtValidationEngine
from app.utils.utils.structuring_lib.doc_utils import extract_document_structure, update_document_structure
from app.utils.utils.structuring_lib.rules_loader import get_rules_loader
from app.utils.utils.structuring_lib.tag_set_loader import list_available_tag_sets
from app.integrations.collabora.config import COLLABORA_PUBLIC_URL, WOPI_BASE_URL
from app.integrations.onlyoffice import (
    ONLYOFFICE_PUBLIC_URL,
    ONLYOFFICE_JWT_ENABLED,
    sign_config,
    verify_callback_token,
)
from app.integrations.onlyoffice.config import ONLYOFFICE_INTERNAL_URL
from app.integrations.wopi import service as wopi_service
from app.integrations.webdav.config import WEBDAV_BASE_URL, WEBDAV_TOKEN_EXPIRE_MINUTES
from app.domains.auth.security import create_access_token
from app.domains.files import image_preview_service, image_convert_service

settings = get_settings()
router = APIRouter()


def _maybe_complete_project(db: Session, project_id: int | None) -> None:
    """Mark an Active project as Completed once all of its chapters are complete."""
    if not project_id:
        return
    project = db.query(models.Project).filter(models.Project.id == project_id).first()
    if not project or (project.status or "").strip().lower() != "active":
        return
    statuses = [
        (s or "").strip().lower()
        for (s,) in db.query(models.Chapter.status).filter(models.Chapter.project == project.code).all()
    ]
    if statuses and all(s in ("complete", "completed") for s in statuses):
        project.status = "Completed"
logger = logging.getLogger("app.processing")
logger.setLevel(logging.INFO)

_STANDARD_FILE_ACTIONS = ["download", "delete", "edit", "technical_edit"]

# Valid production workflow ids (mirrors frontend workflowDefinitions.ts WF-01 … WF-08).
_WORKFLOW_TYPE_IDS = {f"WF-{n:02d}" for n in range(1, 9)}


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    field_errors: dict[str, str] | None = None,
    details: dict[str, str | int | float | bool | None] | None = None,
):
    payload = schemas_v2.ErrorResponse(
        code=code,
        message=message,
        field_errors=field_errors,
        details=details,
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


def _strip_bearer_prefix(token_value: str | None):
    if not token_value:
        return None
    normalized = token_value.strip().strip('"')
    scheme, _, param = normalized.partition(" ")
    if scheme.lower() == "bearer" and param:
        return param
    return normalized


def _decode_token_payload(token: str | None):
    if not token:
        return None
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None


def _resolve_session(request: Request, db: Session):
    cookie_payload = _decode_token_payload(
        _strip_bearer_prefix(request.cookies.get(session_service.ACCESS_TOKEN_COOKIE_NAME))
    )
    if cookie_payload:
        username = cookie_payload.get("sub")
        user = db.query(models.User).filter(models.User.username == username).first()
        if user:
            return user, "cookie", cookie_payload.get("exp")

    authorization = request.headers.get("Authorization")
    scheme, _, param = authorization.partition(" ") if authorization else ("", "", "")
    if authorization and scheme.lower() == "bearer" and param:
        bearer_payload = _decode_token_payload(param)
        if bearer_payload:
            username = bearer_payload.get("sub")
            user = db.query(models.User).filter(models.User.username == username).first()
            if user:
                return user, "bearer", bearer_payload.get("exp")

    return None, None, None


def _require_cookie_user(user):
    if user:
        return user
    return None


def _has_admin_role(user: models.User):
    if not user:
        return False
    if getattr(user, "access_level", None) == "Admin":
        return True
    if getattr(user, "role", None) and "admin" in str(user.role).lower():
        return True
    if getattr(user, "designation", None) and "admin" in str(user.designation).lower():
        return True
    if hasattr(user, "roles") and user.roles:
        return any(
            getattr(role, "name", "") == "Admin" or "admin" in str(getattr(role, "name", "")).lower()
            for role in user.roles
        )
    return False


def _has_admin_or_pm_role(user: models.User):
    return any(role.name in ("Admin", "ProjectManager") for role in user.roles)



def _serialize_admin_role(role: Any):
    return schemas_v2.AdminRole(id=role.id, name=role.name, description=role.description)


def _serialize_admin_user(user: models.User):
    from app.domains.auth.user_service import determine_access_level
    role_val = getattr(user, "role", None) or ""
    raw_level = determine_access_level(role_val) if role_val else None
    return schemas_v2.AdminUser(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=getattr(user, "first_name", None),
        last_name=getattr(user, "last_name", None),
        is_active=user.is_active,
        roles=[schemas_v2.AdminUserRole(id=role.id, name=role.name) for role in user.roles] if (role_val or getattr(user, "additional_roles", None)) else [],
        team=user.team,
        additional_roles=getattr(user, "additional_roles", None) or [],
        additional_teams=getattr(user, "additional_teams", None) or [],
        customer_access=user.customer_access or [],
        languages=getattr(user, "languages", None) or [],
        designation=user.designation,
        role=role_val or None,
        access_level=raw_level,
    )


def _serialize_viewer(user: models.User):
    from app.domains.auth.user_service import determine_access_level
    from app.domains.auth.rbac_config import get_user_permissions
    role_val = getattr(user, "role", None) or ""
    raw_level = determine_access_level(role_val) if role_val else None
    return schemas_v2.Viewer(
        id=user.id,
        username=user.username,
        email=user.email,
        first_name=getattr(user, "first_name", None),
        last_name=getattr(user, "last_name", None),
        roles=[role.name for role in user.roles] if (role_val or getattr(user, "additional_roles", None)) else [],
        role=role_val or None,
        additional_roles=getattr(user, "additional_roles", None) or [],
        additional_teams=getattr(user, "additional_teams", None) or [],
        customer_access=getattr(user, "customer_access", None) or [],
        languages=getattr(user, "languages", None) or [],
        is_active=user.is_active,
        team=user.team,
        designation=user.designation,
        access_level=raw_level,
        permissions=get_user_permissions(user),
    )


def _get_user_assigned_project_codes(db: Session, user: models.User) -> list[str]:
    from app.domains.workflow.models import ChapterInfo
    from app.domains.auth.rbac_config import has_permission

    if has_permission(user, "view_all_projects"):
        return []

    project_codes = set()

    from app.domains.workflow import access as wf_access
    from app.domains.projects.models import Project as _Project
    conds = [ChapterInfo.current_assignee_name == user.username]
    owned = wf_access.visible_stage_names(db, user)
    if owned is None:  # manages every stage -> every project with chapters
        return [code for (code,) in db.query(ChapterInfo.project).distinct().all() if code]
    if owned:
        conds.append(ChapterInfo.stage_name.in_(owned))  # stage owners see projects with chapters in their stages
    chapter_projects = db.query(ChapterInfo.project).filter(or_(*conds)).all()
    for (code,) in chapter_projects:
        if code:
            project_codes.add(code)

    # Also include projects where user is the project manager or hybrid project manager
    pm_projects = db.query(_Project.project_code).filter(
        or_(
            _Project.project_manager == user.username,
            _Project.hybrid_project_manager == user.username,
        )
    ).all()
    for (code,) in pm_projects:
        if code:
            project_codes.add(code)

    return list(project_codes)


def _get_filtered_projects_query(db: Session, user: models.User):
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client
    from app.domains.auth.rbac_config import has_permission

    # Soft-deleted projects (and the hidden JRNL-* projects that hold journal review files) stay out of lists.
    query = db.query(Project).filter(Project.is_deleted != True)  # noqa: E712

    # Filter projects based on user.customer_access for non-Admin users
    if not _has_admin_role(user) and getattr(user, "customer_access", None):
        allowed = [c.strip() for c in user.customer_access if c and isinstance(c, str) and c.strip()]
        if allowed:
            query = query.outerjoin(Client, Project.client_id == Client.id).filter(
                (Project.client_name.in_(allowed)) |
                (Project.division_code.in_(allowed)) |
                (Client.company.in_(allowed)) |
                (Client.division.in_(allowed)) |
                (Client.name_company.in_(allowed))
            )

    from app.services import project_intake
    if project_intake.is_estimation_user(user):
        # Estimation Team: the Manager sees every project the team created, the Operator their own.
        ids = [p.id for p in query.all() if project_intake.estimation_can_see(user, p)]
        return query.filter(Project.id.in_(ids))

    if has_permission(user, "view_all_projects"):
        return query

    assigned_codes = _get_user_assigned_project_codes(db, user)
    return query.filter(Project.project_code.in_(assigned_codes))


def _serialize_project_list(db: Session, projects) -> list:
    """Project summaries for list views, plus the additive B5 fields (chapter status, stages, MS/Proof pages)."""
    from app.domains.projects.list_stats import compute_project_list_stats
    projects = list(projects)
    stats = compute_project_list_stats(db, projects)
    return [_serialize_project_summary(p, extra=stats.get(p.id)) for p in projects]


def _serialize_project_summary(project: Project, extra: dict | None = None):
    due =project.due_date.isoformat() if getattr(project, "due_date", None) else None
    # Fall back to today for projects created before the created_at column was added
    _cat_raw = getattr(project, "created_at", None)
    cat = _cat_raw.isoformat() if _cat_raw else datetime.now(timezone.utc).date().isoformat()
    uat = project.updated_at.isoformat() if getattr(project, "updated_at", None) else None

    is_delayed = False
    # Projects in 'Planning' status have not had their schedule approved/started, so they should not be marked delayed
    if (getattr(project, "status", None) or "").lower() != "planning":
        for ch in project.chapters:
            # Exclude CE support from triggering delay
            if ch.chapters == "CE support":
                continue
            # Samples run their own sample workflow; a late sample doesn't make the book delayed
            from app.domains.workflow.stage_service import is_sample_label as _is_sample
            if _is_sample(ch.chapters):
                continue
            if ch.status != "complete" and ch.due_date:
                due_dt = ch.due_date
                if due_dt.tzinfo is not None:
                    now = datetime.now(due_dt.tzinfo)
                else:
                    now = now_ist_naive()
                if due_dt.date() < now.date():
                    is_delayed = True
                    break

    return schemas_v2.ProjectSummary(
        id=project.id,
        code=project.code,
        title=project.title,
        project_code=project.code,
        project_title=project.title,
        client_id=project.client_id,
        client_name=project.client_name,
        xml_standard=project.xml_standard or "",
        status=project.status,
        chapter_count=chapter_service.count_book_chapters(project.chapters),
        file_count=len(project.files),
        workflow_name=project.workflow_name,
        division_code=getattr(project, "division_code", None),
        customer_contact=getattr(project, "customer_contact", None),
        category=getattr(project, "category", None),
        composition=getattr(project, "composition", None),
        copyediting_level=getattr(project, "copyediting_level", None),
        project_manager=getattr(project, "project_manager", None),
        hybrid_project_manager=getattr(project, "hybrid_project_manager", None),
        client_project_manager=getattr(project, "client_project_manager", None),
        sales_person=getattr(project, "sales_person", None),
        priority=getattr(project, "priority", None),
        edition=getattr(project, "edition", None),
        color=getattr(project, "color", None),
        trim_size=getattr(project, "trim_size", None),
        copyright_year=getattr(project, "copyright_year", None),
        manuscript_pages=getattr(project, "manuscript_pages", None),
        estimated_pages=getattr(project, "estimated_pages", None),
        actual_pages=getattr(project, "actual_pages", None),
        isbn_no=getattr(project, "isbn_no", None),
        eisbn_no=getattr(project, "eisbn_no", None) or (
            (project.file_details or {}).get("ebook_isbn") if isinstance(project.file_details, dict) else None),
        kind=getattr(project, "kind", None) or "production",
        billing_location=getattr(project, "billing_location", None),
        billing_type=getattr(project, "billing_type", None),
        project_type=getattr(project, "project_type", None),
        alt_text=getattr(project, "alt_text", None),
        accessibility=getattr(project, "accessibility", None),
        due_date=due,
        due_date_history=getattr(project, "due_date_history", None) or [],
        file_details=getattr(project, "file_details", None),
        created_at=cat,
        updated_at=uat,
        is_delayed=is_delayed,
        author_name=getattr(project, "author_name", None)
        or ((project.file_details or {}).get("author_name") if isinstance(project.file_details, dict) else None),
        **(extra or {}),
    )


def _serialize_chapter_summary(chapter: models.Chapter):
    has_art = bool(getattr(chapter, "has_art", any(file.category == "Art" for file in chapter.files)))
    has_ms = bool(getattr(chapter, "has_ms", any(file.category == "Manuscript" for file in chapter.files)))
    has_ind = bool(getattr(chapter, "has_ind", any(file.category == "InDesign" for file in chapter.files)))
    has_proof = bool(
        getattr(chapter, "has_proof", any(file.category == "Proof" for file in chapter.files))
    )
    has_xml = bool(getattr(chapter, "has_xml", any(file.category == "XML" for file in chapter.files)))
    return schemas_v2.ChapterSummary(
        id=chapter.id,
        project_id=chapter.project_id,
        number=chapter.number,
        title=chapter.title,
        has_art=has_art,
        has_manuscript=has_ms,
        has_indesign=has_ind,
        has_proof=has_proof,
        has_xml=has_xml,
        xml_status=getattr(chapter, "xml_status", None),
        indesign_status=getattr(chapter, "indesign_status", None),
        final_delivery_status=getattr(chapter, "final_delivery_status", None),
        style_status=getattr(chapter, "style_status", None),
        design_match_status=getattr(chapter, "design_match_status", None),
        structuring_status=getattr(chapter, "structuring_status", None),
        art_status=getattr(chapter, "art_status", None),
    )


def _app_time(dt):
    """File timestamps are stored without a zone, in app time (APP_TIMEZONE, e.g. Asia/Kolkata): the DB session
    runs in that zone and the code writes now_ist_naive(). Send them with the offset attached, so the browser doesn't
    read them as UTC and show them 5h30 late. Aware values pass through unchanged."""
    if dt is None or getattr(dt, "tzinfo", None) is not None:
        return dt
    from app.utils.timezone import get_app_timezone
    return get_app_timezone().localize(dt)


def _serialize_lock(file_record: models.File, db: Session | None = None, viewer: models.User | None = None):
    from datetime import timezone as _tz
    checked_out_by_username = None
    if file_record.checked_out_by is not None:
        user_obj = file_record.checked_out_by
        full_name = f"{user_obj.first_name or ''} {user_obj.last_name or ''}".strip()
        checked_out_by_username = full_name if full_name else user_obj.username

    webdav_locked = False
    webdav_locked_by = None
    webdav_locked_at = None
    if db is not None:
        from sqlalchemy import or_
        now = __import__("datetime").datetime.now(_tz.utc)
        row = (
            db.query(models.WebDAVLock, models.User)
            .outerjoin(models.User, models.User.id == models.WebDAVLock.owner_user_id)
            .filter(
                models.WebDAVLock.file_id == file_record.id,
                or_(models.WebDAVLock.expires_at.is_(None), models.WebDAVLock.expires_at > now),
            )
            .order_by(models.WebDAVLock.created_at.desc())
            .first()
        )
        if row:
            active_lock, lock_owner = row
            webdav_locked = True
            webdav_locked_at = active_lock.created_at
            if lock_owner is not None:
                full_name = f"{lock_owner.first_name or ''} {lock_owner.last_name or ''}".strip()
                webdav_locked_by = full_name if full_name else lock_owner.username

    extra = {}
    if db is not None:
        from app.domains.files import lock_service
        try:
            extra = lock_service.lock_state(db, file_record, viewer)
        except Exception as exc:  # never break the file list over lock metadata
            logger.warning(f"lock_state failed for file {file_record.id}: {exc}")

    return schemas_v2.LockState(
        is_checked_out=bool(file_record.is_checked_out),
        checked_out_by_id=file_record.checked_out_by_id,
        checked_out_by_username=checked_out_by_username,
        checked_out_at=_app_time(file_record.checked_out_at),
        webdav_locked=webdav_locked,
        webdav_locked_by=webdav_locked_by,
        webdav_locked_at=_app_time(webdav_locked_at),
        **extra,
    )


def _serialize_file_record(file_record: models.File, *, viewer: models.User, db: Session | None = None):
    actions = list(_STANDARD_FILE_ACTIONS)
    if file_record.is_checked_out:
        if file_record.checked_out_by_id == viewer.id and file_record.lock_kind != "processing":
            actions.append("cancel_checkout")
            if file_record.lock_kind in (None, "download"):
                actions.append("checkin")
    else:
        actions.append("checkout")
        actions.append("download_with_lock")
    if file_record.category == "Manuscript":
        actions.append("structuring_review")
    if db is not None and viewer is not None:
        # Rename: stage owner / project PM / Admin. Same answer for every file of a chapter: work it out once.
        cache = db.info.setdefault("can_rename_cache", {})
        key = (viewer.id, file_record.project_id, file_record.chapter_id)
        if key not in cache:
            try:
                cache[key] = file_service.can_rename_file(db, viewer, file_record)
            except Exception:
                cache[key] = False
        if cache[key]:
            actions.append("rename")

    size_bytes = None
    file_size = None
    if file_record.path and os.path.exists(file_record.path):
        try:
            size_bytes = os.path.getsize(file_record.path)
            if size_bytes < 1024:
                file_size = f"{size_bytes} B"
            elif size_bytes < 1024 * 1024:
                file_size = f"{size_bytes / 1024:.1f} KB"
            else:
                file_size = f"{size_bytes / (1024 * 1024):.1f} MB"
        except Exception:
            pass

    page_count = None
    if file_record.filename.endswith(".docx") and file_record.path and os.path.exists(file_record.path):
        try:
            import zipfile
            from lxml import etree as ET
            NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
            with zipfile.ZipFile(file_record.path) as z:
                if "docProps/app.xml" in z.namelist():
                    with z.open("docProps/app.xml") as f:
                        tree = ET.parse(f)
                        pages_el = tree.find(f"{{{NS}}}Pages")
                        if pages_el is not None and pages_el.text:
                            page_count = int(pages_el.text)
        except Exception:
            pass

    uploaded_by = None
    if file_record.uploaded_by:
        user_obj = file_record.uploaded_by
        full_name = f"{user_obj.first_name or ''} {user_obj.last_name or ''}".strip()
        uploaded_by = full_name if full_name else user_obj.username

    # Image / PDF metadata for the chapter file list's Dimensions / DPI /
    # Color Profile columns. Cheap for images (PIL only reads the header);
    # for PDFs we grab first-page dimensions in points via PyMuPDF.
    width = height = dpi = None
    color_profile: str | None = None
    if file_record.path and os.path.exists(file_record.path):
        ext = os.path.splitext(file_record.filename or "")[1].lower()
        if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp"):
            try:
                from PIL import Image as _PILImage
                with _PILImage.open(file_record.path) as _im:
                    width, height = _im.size
                    dpi_info = _im.info.get("dpi") or _im.info.get("jfif_density")
                    if dpi_info and isinstance(dpi_info, (tuple, list)) and dpi_info[0]:
                        try:
                            dpi = int(round(float(dpi_info[0])))
                        except (TypeError, ValueError):
                            dpi = None
                    _MODE_LABELS = {
                        "1": "Bilevel", "L": "Grayscale", "LA": "Grayscale+A",
                        "P": "Palette", "PA": "Palette+A",
                        "RGB": "RGB", "RGBA": "RGB+A", "CMYK": "CMYK",
                        "YCbCr": "YCbCr", "LAB": "L*a*b*", "HSV": "HSV",
                        "I": "Grayscale-32", "F": "Grayscale-32F", "I;16": "Grayscale-16",
                    }
                    color_profile = _MODE_LABELS.get(_im.mode, _im.mode)
            except Exception:
                pass
        elif ext == ".pdf":
            try:
                try:
                    import pymupdf as _fitz
                except ImportError:
                    import fitz as _fitz
                with _fitz.open(file_record.path) as _doc:
                    if len(_doc) > 0:
                        r = _doc[0].rect
                        width = int(round(r.width))
                        height = int(round(r.height))
            except Exception:
                pass

    return schemas_v2.FileRecord(
        id=file_record.id,
        project_id=file_record.project_id,
        chapter_id=file_record.chapter_id,
        filename=file_record.filename,
        file_type=file_record.file_type,
        category=file_record.category,
        uploaded_at=_app_time(file_record.uploaded_at),
        version=file_record.version,
        lock=_serialize_lock(file_record, db=db, viewer=viewer),
        available_actions=actions,
        size_bytes=size_bytes,
        file_size=file_size,
        uploaded_by=uploaded_by,
        page_count=page_count,
        width=width,
        height=height,
        dpi=dpi,
        color_profile=color_profile,
        source_file_id=getattr(file_record, "source_file_id", None),
        is_original=bool(getattr(file_record, "is_original", True)),
        folder_id=getattr(file_record, "folder_id", None),
    )


def _build_category_counts(files: list[models.File]):
    counts = {
        "Art": 0,
        "Manuscript": 0,
        "InDesign": 0,
        "Proof": 0,
        "XML": 0,
        "Miscellaneous": 0,
    }
    for file_record in files:
        if file_record.category in counts:
            counts[file_record.category] += 1
        else:
            counts["Miscellaneous"] += 1
    return schemas_v2.ChapterCategoryCounts(**counts)


def _serialize_chapter_detail(chapter: models.Chapter, files: list[models.File]):
    summary = _serialize_chapter_summary(chapter)
    return schemas_v2.ChapterDetail(
        **summary.model_dump(),
        category_counts=_build_category_counts(files),
    )


def _exp_to_datetime(exp_value):
    if exp_value is None:
        return None
    try:
        return datetime.utcfromtimestamp(exp_value)
    except (TypeError, ValueError, OSError):
        return None


def _build_chapter_tab_redirect(file_record: models.File, message: str):
    return (
        f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}"
        f"?tab={file_record.category}&msg={message}"
    )


def _build_structuring_return_action(file_record: models.File):
    if file_record.project_id and file_record.chapter_id:
        return {
            "return_href": f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}?tab=Manuscript",
            "return_mode": "route",
        }
    if file_record.project_id:
        return {
            "return_href": f"/projects/{file_record.project_id}",
            "return_mode": "route",
        }
    return {"return_href": None, "return_mode": "history"}


def _serialize_upload_result(upload_result: dict, *, viewer: models.User):
    archive_entry = upload_result.get("archive_entry")
    archive_path = archive_entry.path if archive_entry else None
    archived_version_num = archive_entry.version_num if archive_entry else None
    return schemas_v2.UploadResultItem(
        file=_serialize_file_record(upload_result["file"], viewer=viewer),
        operation=upload_result["operation"],
        archive_path=archive_path,
        archived_version_num=archived_version_num,
    )


def _serialize_version_record(version_entry: models.FileVersion):
    uploader = getattr(version_entry, "uploaded_by", None)
    name = uploader.first_name if uploader and uploader.first_name else None
    username = uploader.username if uploader else None
    return schemas_v2.VersionRecord(
        id=version_entry.id,
        file_id=version_entry.file_id,
        version_num=version_entry.version_num,
        archived_filename=version_service.get_archived_filename(version_entry),
        archived_path=version_entry.path,
        uploaded_at=_app_time(version_entry.uploaded_at),
        uploaded_by_id=version_entry.uploaded_by_id,
        uploaded_by_name=name,
        uploaded_by_username=username,
    )


def _processing_check_permission(user, process_type: str):
    return processing_service.check_permission(user, process_type, logger=logger)


def _api_v2_background_processing_task(
    file_id: int,
    process_type: str,
    user_id: int,
    user_username: str,
    mode: str = "style",
    options: dict[str, Any] | None = None,
    job_id: int | None = None,
):
    return processing_service.background_processing_task(
        file_id=file_id,
        process_type=process_type,
        user_id=user_id,
        user_username=user_username,
        mode=mode,
        options=options,
        job_id=job_id,
        logger=logger,
        inject_publisher_styles_func=inject_publisher_styles,
        permissions_engine_cls=PermissionsEngine,
        ppd_engine_cls=PPDEngine,
        technical_engine_cls=TechnicalEngine,
        references_engine_cls=ReferencesEngine,
        structuring_engine_cls=StructuringEngine,
        bias_engine_cls=BiasEngine,
        ai_extractor_engine_cls=AIExtractorEngine,
        xml_engine_cls=XMLEngine,
    )


def _serialize_technical_issue(key: str, issue_data: dict[str, Any]):
    return schemas_v2.TechnicalIssue(
        key=key,
        label=issue_data.get("label", key),
        category=issue_data.get("category"),
        count=issue_data.get("count", 0),
        found=list(issue_data.get("found", [])),
        options=list(issue_data.get("options", [])),
    )


class ForgotPasswordCheckRequest(BaseModel):
    email: str


class ResetCustomerPasswordRequest(BaseModel):
    email: str
    otp: str
    new_password: str


_OTP_STORE_PATH = "/tmp/inkflow_reset_otps.json"


def _load_reset_otps() -> dict:
    import json, os
    if not os.path.exists(_OTP_STORE_PATH):
        return {}
    try:
        with open(_OTP_STORE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_reset_otps(data: dict) -> None:
    import json
    with open(_OTP_STORE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f)


@router.post("/auth/forgot-password")
def api_v2_forgot_password(payload: ForgotPasswordCheckRequest, db: Session = Depends(database.get_db)):
    import random, time
    email = (payload.email or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Email is required.")
    user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    from app.domains.auth.rbac_config import get_user_access_level
    if (get_user_access_level(user) or "").lower() != "customer":
        raise HTTPException(status_code=400, detail="Please change your password through PeopleHub: https://peoplehub.s4carlisle.com/login")
    otp = f"{random.randint(100000, 999999)}"
    otps = _load_reset_otps()
    otps[email] = [otp, time.time() + 600]
    _save_reset_otps(otps)
    try:
        from app.domains.notifications.email_service import send_email
        html_body = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; max-width: 520px; margin: 0 auto; padding: 24px; background-color: #f8fafc;">
          <div style="background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 32px;">
            <h2 style="margin: 0 0 12px 0; font-size: 20px; color: #0f172a;">Password Reset Verification</h2>
            <p style="margin: 0 0 20px 0; font-size: 14px; line-height: 1.6; color: #475569;">
              We received a request to reset your InkFlow account password. Use the verification code below to proceed:
            </p>
            <div style="background-color: #f1f5f9; border: 1px dashed #94a3b8; border-radius: 8px; padding: 16px; text-align: center; margin-bottom: 20px;">
              <span style="font-size: 28px; font-weight: 700; letter-spacing: 6px; color: #0f172a;">{otp}</span>
            </div>
            <p style="margin: 0 0 8px 0; font-size: 13px; color: #64748b;">
              This code will expire in <strong>10 minutes</strong>.
            </p>
            <p style="margin: 0; font-size: 12px; color: #94a3b8;">
              If you did not request a password reset, you can safely ignore this email.
            </p>
          </div>
        </div>
        """
        send_email(
            to_email=user.email,
            subject="InkFlow Password Reset OTP",
            text_body=f"Your OTP for resetting your InkFlow password is: {otp}\n\nThis code is valid for 10 minutes.",
            html_body=html_body,
        )
    except Exception as exc:
        logger.warning("Failed to send password reset OTP email to %s: %s", email, exc)
    return {"allowed": True, "email": user.email, "message": "OTP sent to your email."}


@router.post("/auth/reset-password")
def api_v2_reset_password(payload: ResetCustomerPasswordRequest, db: Session = Depends(database.get_db)):
    import time
    email = (payload.email or "").strip().lower()
    otp = (payload.otp or "").strip()
    new_pw = (payload.new_password or "").strip()
    if not email or not otp or len(new_pw) < 8:
        raise HTTPException(status_code=400, detail="Email, 6-digit OTP, and password (min 8 characters) are required.")
    otps = _load_reset_otps()
    record = otps.get(email)
    if not record or record[0] != otp or time.time() > record[1]:
        raise HTTPException(status_code=400, detail="Invalid or expired OTP.")
    user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    from app.domains.auth.rbac_config import get_user_access_level
    if (get_user_access_level(user) or "").lower() != "customer":
        raise HTTPException(status_code=400, detail="Please change your password through PeopleHub: https://peoplehub.s4carlisle.com/login")
    from app.domains.auth.security import hash_password
    user.password_hash = hash_password(new_pw)
    db.commit()
    otps.pop(email, None)
    _save_reset_otps(otps)
    return {"status": "ok", "message": "Password reset successfully."}


@router.post("/session/login", response_model=schemas_v2.SessionLoginResponse)
def api_v2_session_login(
    payload: schemas_v2.SessionLoginRequest,
    db: Session = Depends(database.get_db),
):
    try:
        auth_result = auth_service.authenticate_browser_user(db, payload.username, payload.password)
    except ValueError as exc:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="INVALID_CREDENTIALS",
            message=str(exc),
        )

    redirect_to = payload.redirect_to or "/dashboard"
    response_payload = schemas_v2.SessionLoginResponse(
        session=schemas_v2.SessionState(
            authenticated=True,
            auth_mode="cookie",
            expires_at=_exp_to_datetime(
                _decode_token_payload(auth_result["access_token"]).get("exp")
                if _decode_token_payload(auth_result["access_token"])
                else None
            ),
        ),
        viewer=_serialize_viewer(auth_result["user"]),
        redirect_to=redirect_to,
    )
    response = JSONResponse(status_code=status.HTTP_200_OK, content=response_payload.model_dump(mode="json"))
    session_service.set_access_token_cookie(response, auth_result["access_token"])
    return response


@router.post("/session/register", response_model=schemas_v2.SessionRegisterResponse)
def api_v2_session_register(
    payload: schemas_v2.SessionRegisterRequest,
    db: Session = Depends(database.get_db),
):
    try:
        registered_user = auth_service.register_browser_user(
            db,
            username=payload.username,
            email=payload.email,
            password=payload.password,
            confirm_password=payload.confirm_password,
        )
    except ValueError as exc:
        message = str(exc)
        code = "REGISTRATION_FAILED"
        field_errors = None
        if message == "Passwords do not match":
            code = "PASSWORD_MISMATCH"
            field_errors = {"confirm_password": message}
        elif message == "Username or email already exists":
            code = "DUPLICATE_USER"
            field_errors = {
                "username": message,
                "email": message,
            }
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=code,
            message=message,
            field_errors=field_errors,
        )

    return schemas_v2.SessionRegisterResponse(
        user=_serialize_viewer(registered_user),
        redirect_to=payload.redirect_to or "/ui/login",
    )


@router.get("/session", response_model=schemas_v2.SessionGetResponse)
def api_v2_get_session(
    request: Request,
    db: Session = Depends(database.get_db),
):
    user, auth_mode, exp_value = _resolve_session(request, db)
    if not user:
        return schemas_v2.SessionGetResponse(
            authenticated=False,
            viewer=None,
            auth=schemas_v2.SessionAuth(mode=None, expires_at=None),
        )

    return schemas_v2.SessionGetResponse(
        authenticated=True,
        viewer=_serialize_viewer(user),
        auth=schemas_v2.SessionAuth(mode=auth_mode, expires_at=_exp_to_datetime(exp_value)),
    )


@router.delete("/session", response_model=schemas_v2.SessionDeleteResponse)
def api_v2_delete_session():
    payload = schemas_v2.SessionDeleteResponse(redirect_to="/login")
    response = JSONResponse(status_code=status.HTTP_200_OK, content=payload.model_dump(mode="json"))
    session_service.clear_access_token_cookie(response)
    return response


@router.post("/session/refresh", response_model=schemas_v2.SessionLoginResponse)
def api_v2_session_refresh(
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    if not user:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    access_token = create_access_token(data={"sub": user.username})

    response_payload = schemas_v2.SessionLoginResponse(
        session=schemas_v2.SessionState(
            authenticated=True,
            auth_mode="cookie",
            expires_at=_exp_to_datetime(
                _decode_token_payload(access_token).get("exp")
                if _decode_token_payload(access_token)
                else None
            ),
        ),
        viewer=_serialize_viewer(user),
        redirect_to="",
    )
    response = JSONResponse(status_code=status.HTTP_200_OK, content=response_payload.model_dump(mode="json"))
    session_service.set_access_token_cookie(response, access_token)
    return response


@router.get("/session/active-locks", response_model=dict)
def api_v2_session_active_locks(
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    if not user:
        return {"has_active_locks": False}

    from datetime import timezone
    now = datetime.now(timezone.utc)
    lock = db.query(models.WebDAVLock).filter(
        models.WebDAVLock.owner_user_id == user.id,
        (models.WebDAVLock.expires_at.is_(None)) | (models.WebDAVLock.expires_at > now)
    ).first()

    has_active_locks = False
    if lock:
        has_active_locks = True
    else:
        from app.integrations.webdav.router import post_prod_locks
        for chapter_id, lock_data in list(post_prod_locks.items()):
            expires_at = lock_data.get("expires_at")
            owner_user_id = lock_data.get("owner_user_id")
            if owner_user_id == user.id:
                if not expires_at or expires_at > datetime.now(timezone.utc):
                    has_active_locks = True
                    break

    response_payload = {"has_active_locks": has_active_locks}
    response = JSONResponse(status_code=status.HTTP_200_OK, content=response_payload)
    if has_active_locks:
        access_token = create_access_token(data={"sub": user.username})
        session_service.set_access_token_cookie(response, access_token)

    return response


@router.get("/calendar/holidays")
def api_v2_calendar_holidays():
    """
    Returns published holidays and holiday_overrides from PeopleHub DB.
    """
    from app.db.peoplehub_db import get_peoplehub_holidays_and_overrides
    return get_peoplehub_holidays_and_overrides()


@router.get("/dashboard", response_model=schemas_v2.DashboardResponse)
def api_v2_dashboard(
    include_projects: bool = True,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    query = _get_filtered_projects_query(db, viewer)
    projects_list = query.all()
    
    total_projects = len(projects_list)
    
    # Gather all chapters
    all_chapters = []
    for p in projects_list:
        all_chapters.extend(p.chapters)
        
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    
    # 1. Delayed Count
    delayed_count = 0
    for p in projects_list:
        is_delayed = False
        if (getattr(p, "status", None) or "").lower() != "planning":
            for ch in p.chapters:
                if ch.chapters == "CE support":
                    continue
                if ch.status != "complete" and ch.due_date:
                    due_dt = ch.due_date
                    if due_dt.tzinfo is not None:
                        now = _dt.now(due_dt.tzinfo)
                    else:
                        now = now_ist_naive()
                    if due_dt.date() < now.date():
                        is_delayed = True
                        break
        if is_delayed:
            delayed_count += 1

    # 2. On Time Rate
    chapters_with_due = [c for c in all_chapters if c.due_date is not None]
    total_chapters_with_due = len(chapters_with_due)
    
    on_time_chapters_count = 0
    for ch in chapters_with_due:
        due_dt = ch.due_date
        if due_dt.tzinfo is not None:
            now_dt = _dt.now(due_dt.tzinfo)
        else:
            now_dt = _dt.now()
            
        if ch.status == "complete":
            comp_dt = ch.updated_at
            if comp_dt.tzinfo is None and due_dt.tzinfo is not None:
                comp_dt = comp_dt.replace(tzinfo=_tz.utc)
            elif comp_dt.tzinfo is not None and due_dt.tzinfo is None:
                comp_dt = comp_dt.replace(tzinfo=None)
            if comp_dt <= due_dt:
                on_time_chapters_count += 1
        else:
            if due_dt >= now_dt:
                on_time_chapters_count += 1
                
    if total_chapters_with_due > 0:
        on_time_rate = int(round((on_time_chapters_count / total_chapters_with_due) * 100))
    else:
        on_time_rate = 100

    # 3. Trends & Averages (using 30-day window)
    now_utc = _dt.now(_tz.utc)
    threshold_date = now_utc - _td(days=30)
    
    recent_chapters = []
    prior_chapters = []
    for ch in chapters_with_due:
        target_dt = ch.updated_at if ch.status == "complete" else ch.due_date
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=_tz.utc)
        if target_dt >= threshold_date:
            recent_chapters.append(ch)
        else:
            prior_chapters.append(ch)
            
    def _calc_on_time_rate(ch_list):
        if not ch_list:
            return 100.0
        ot_count = 0
        for ch in ch_list:
            due_dt = ch.due_date
            if due_dt.tzinfo is not None:
                now_dt = _dt.now(due_dt.tzinfo)
            else:
                now_dt = _dt.now()
            if ch.status == "complete":
                comp_dt = ch.updated_at
                if comp_dt.tzinfo is None and due_dt.tzinfo is not None:
                    comp_dt = comp_dt.replace(tzinfo=_tz.utc)
                elif comp_dt.tzinfo is not None and due_dt.tzinfo is None:
                    comp_dt = comp_dt.replace(tzinfo=None)
                if comp_dt <= due_dt:
                    ot_count += 1
            else:
                if due_dt >= now_dt:
                    ot_count += 1
        return (ot_count / len(ch_list)) * 100.0
        
    recent_rate = _calc_on_time_rate(recent_chapters)
    prior_rate = _calc_on_time_rate(prior_chapters)
    rate_diff = int(round(recent_rate - prior_rate))
    if rate_diff >= 0:
        on_time_trend = f"+{rate_diff}%"
    else:
        on_time_trend = f"{rate_diff}%"

    completed_chapters = [c for c in all_chapters if c.status == "complete"]
    def _calc_avg_days(ch_list):
        if not ch_list:
            return 0.0
        durations = []
        for ch in ch_list:
            dt_start = ch.created_at
            dt_end = ch.updated_at
            if dt_start.tzinfo is None and dt_end.tzinfo is not None:
                dt_start = dt_start.replace(tzinfo=_tz.utc)
            elif dt_start.tzinfo is not None and dt_end.tzinfo is None:
                dt_end = dt_end.replace(tzinfo=_tz.utc)
            diff = (dt_end - dt_start).total_seconds() / 86400.0
            durations.append(max(0.1, diff))
        return sum(durations) / len(durations)
        
    if completed_chapters:
        avg_days = round(_calc_avg_days(completed_chapters), 1)
    else:
        avg_days = 0.0
        
    recent_completed = [c for c in completed_chapters if (c.updated_at.replace(tzinfo=_tz.utc) if c.updated_at.tzinfo is None else c.updated_at) >= threshold_date]
    prior_completed = [c for c in completed_chapters if (c.updated_at.replace(tzinfo=_tz.utc) if c.updated_at.tzinfo is None else c.updated_at) < threshold_date]
    
    if recent_completed and prior_completed:
        avg_recent = _calc_avg_days(recent_completed)
        avg_prior = _calc_avg_days(prior_completed)
        days_diff = round(avg_recent - avg_prior, 1)
        if days_diff >= 0:
            avg_days_trend = f"+{days_diff} days"
        else:
            avg_days_trend = f"{days_diff} days"
    else:
        avg_days_trend = "Stable"

    recent_delayed = 0
    prior_delayed = 0
    for p in projects_list:
        p_recent_delayed = False
        p_prior_delayed = False
        for ch in p.chapters:
            if ch.status != "complete" and ch.due_date:
                due_dt = ch.due_date
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=_tz.utc)
                if due_dt.tzinfo is not None:
                    now_dt = _dt.now(due_dt.tzinfo)
                else:
                    now_dt = _dt.now()
                if due_dt < now_dt:
                    if due_dt >= threshold_date:
                        p_recent_delayed = True
                    else:
                        p_prior_delayed = True
        if p_recent_delayed:
            recent_delayed += 1
        if p_prior_delayed:
            prior_delayed += 1
            
    delayed_diff = recent_delayed - prior_delayed
    if delayed_diff >= 0:
        delayed_trend = f"+{delayed_diff}"
    else:
        delayed_trend = f"{delayed_diff}"

    serialized_projects = [_serialize_project_summary(p) for p in projects_list[:100]] if include_projects else []
    
    return schemas_v2.DashboardResponse(
        viewer=_serialize_viewer(viewer),
        stats=schemas_v2.DashboardStats(
            total_projects=total_projects,
            on_time_rate=on_time_rate,
            on_time_trend=on_time_trend,
            avg_days=avg_days,
            avg_days_trend=avg_days_trend,
            delayed_count=delayed_count,
            delayed_trend=delayed_trend,
        ),
        projects=serialized_projects,
    )


@router.get("/dashboard/workspaces", response_model=schemas_v2.WorkspaceDashboardResponse)
def api_v2_dashboard_workspaces(
    completed_days: int = Query(30, ge=1, le=90, description="Include chapters completed in the last N days"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.domains.auth.rbac_config import get_user_permissions
    if "view_workspace" not in get_user_permissions(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="You don't have access to the workspace.",
        )

    return dashboard_service.get_workspace_dashboard_data(db, viewer, completed_days=completed_days)


@router.get("/projects", response_model=schemas_v2.ProjectsListResponse)
def api_v2_projects(
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1),
    all_data: bool = Query(False, description="Company-wide reports: every non-deleted project, for any signed-in user"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    if all_data:
        from app.domains.projects.models import Project
        query = db.query(Project).filter(Project.is_deleted != True)  # noqa: E712
    else:
        query = _get_filtered_projects_query(db, viewer)
    total = query.count()
    projects = query.offset(offset).limit(limit).all()
    return schemas_v2.ProjectsListResponse(
        projects=_serialize_project_list(db, projects),
        pagination=schemas_v2.ProjectsPagination(offset=offset, limit=limit, total=total),
    )


@router.get("/projects/client/{client_id}")
def api_v2_projects_by_client(
    client_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    from sqlalchemy import or_
    from app.domains.clients.models import Client as _Client
    # Resolve client name for fallback match (projects created before client_id FK was stored)
    client_obj = db.query(_Client).filter(_Client.id == client_id).first()
    client_name = client_obj.company if client_obj else None

    query = _get_filtered_projects_query(db, viewer)

    if client_name:
        projects = query.filter(
            or_(
                Project.client_id == client_id,
                Project.client_name == client_name,
            )
        ).all()
    else:
        projects = query.filter(Project.client_id == client_id).all()

    # Back-fill client_id on projects that matched by name only
    for p in projects:
        if p.client_id != client_id:
            p.client_id = client_id
    db.commit()

    return _serialize_project_list(db, projects)


@router.get("/projects/{project_id}", response_model=schemas_v2.ProjectDetailResponse)
def api_v2_project_detail(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    page_data = project_read_service.get_project_chapters_page_data(db, project_id)
    project = page_data["project"]
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    from app.domains.workflow import access as _access
    project_summary = _serialize_project_summary(
        project, extra={"can_edit_info": _access.can_edit_project_info(db, viewer, project)})
    return schemas_v2.ProjectDetailResponse(
        project=schemas_v2.ProjectDetail(
            **project_summary.model_dump(),
            chapters=[_serialize_chapter_summary(chapter) for chapter in page_data["chapters"]],
        )
    )


@router.get("/projects/{project_id}/chapters", response_model=schemas_v2.ProjectChaptersResponse)
def api_v2_project_chapters(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    page_data = project_read_service.get_project_chapters_page_data(db, project_id)
    project = page_data["project"]
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    return schemas_v2.ProjectChaptersResponse(
        project=_serialize_project_summary(project),
        chapters=[_serialize_chapter_summary(chapter) for chapter in page_data["chapters"]],
    )


def _format_project_doc_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    else:
        return f"{size_bytes / (1024 * 1024):.1f} MB"


def _get_project_candidate_dirs(project: Project, db: Session) -> list[str]:
    candidates = []
    code = project.project_code or project.code or ""
    client_name = project.client_name or ""
    if not code:
        return []

    upload_root = file_service.UPLOAD_DIR

    if client_name:
        candidates.append(os.path.join(upload_root, client_name, code))
        candidates.append(os.path.join(upload_root, "uploads", client_name, code))

    if project.client_id:
        from app.domains.clients.models import Client as _Client
        c = db.query(_Client).filter(_Client.id == project.client_id).first()
        if c and c.company and c.company != client_name:
            candidates.append(os.path.join(upload_root, c.company, code))
            candidates.append(os.path.join(upload_root, "uploads", c.company, code))

    candidates.append(os.path.join(upload_root, "unknown", code))
    candidates.append(os.path.join(upload_root, code))
    candidates.append(os.path.join(upload_root, "uploads", code))

    seen = set()
    valid_dirs = []
    for d in candidates:
        if d not in seen and os.path.isdir(d):
            seen.add(d)
            valid_dirs.append(d)
    return valid_dirs


def _scan_project_documents(project: Project, db: Session) -> list[dict]:
    dirs = _get_project_candidate_dirs(project, db)
    seen_filenames = set()
    documents = []

    for c_dir in dirs:
        # 1. Scan po/ folder
        po_dir = os.path.join(c_dir, "po")
        if os.path.isdir(po_dir):
            for fname in sorted(os.listdir(po_dir)):
                fpath = os.path.join(po_dir, fname)
                if os.path.isfile(fpath) and not fname.startswith("."):
                    if fname not in seen_filenames:
                        seen_filenames.add(fname)
                        sz = os.path.getsize(fpath)
                        mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).isoformat()
                        rel_path = f"po/{fname}"
                        cat = "Extracted PO Data" if fname.endswith("_extracted.json") else "PO Document"
                        documents.append({
                            "filename": fname,
                            "relative_path": rel_path,
                            "category": cat,
                            "size_bytes": sz,
                            "size_formatted": _format_project_doc_size(sz),
                            "updated_at": mtime,
                        })

        # 2. Scan CE support/ folder
        ce_dir = os.path.join(c_dir, "CE support")
        if os.path.isdir(ce_dir):
            for fname in sorted(os.listdir(ce_dir)):
                fpath = os.path.join(ce_dir, fname)
                if os.path.isfile(fpath) and not fname.startswith("."):
                    if fname not in seen_filenames:
                        seen_filenames.add(fname)
                        sz = os.path.getsize(fpath)
                        mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).isoformat()
                        rel_path = f"CE support/{fname}"
                        cat = "Extracted PO Data" if fname.endswith("_extracted.json") else ("PO Document" if fname.lower().endswith((".pdf", ".xlsx", ".docx")) else "CE Support")
                        documents.append({
                            "filename": fname,
                            "relative_path": rel_path,
                            "category": cat,
                            "size_bytes": sz,
                            "size_formatted": _format_project_doc_size(sz),
                            "updated_at": mtime,
                        })

        # 3. Root files of the project directory (e.g. mapping zip, archive)
        for fname in sorted(os.listdir(c_dir)):
            fpath = os.path.join(c_dir, fname)
            if os.path.isfile(fpath) and not fname.startswith("."):
                if fname not in seen_filenames:
                    seen_filenames.add(fname)
                    sz = os.path.getsize(fpath)
                    mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).isoformat()
                    rel_path = fname
                    documents.append({
                        "filename": fname,
                        "relative_path": rel_path,
                        "category": "Input file",
                        "size_bytes": sz,
                        "size_formatted": _format_project_doc_size(sz),
                        "updated_at": mtime,
                    })

    return documents


def _resolve_project_document_path(project: Project, rel_path: str, db: Session) -> str | None:
    rel_path = rel_path.strip().lstrip("/\\")
    dirs = _get_project_candidate_dirs(project, db)
    upload_root_abs = os.path.abspath(file_service.UPLOAD_DIR)

    for c_dir in dirs:
        candidate_path = os.path.abspath(os.path.join(c_dir, rel_path))
        if candidate_path.startswith(upload_root_abs) and os.path.isfile(candidate_path):
            return candidate_path

    target_base = os.path.basename(rel_path)
    for c_dir in dirs:
        for sub in ("po", "CE support", ""):
            cand = os.path.abspath(os.path.join(c_dir, sub, target_base) if sub else os.path.join(c_dir, target_base))
            if cand.startswith(upload_root_abs) and os.path.isfile(cand):
                return cand

    return None


@router.get("/projects/{project_id}/documents")
def api_v2_get_project_documents(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    docs = _scan_project_documents(project, db)
    return {"documents": docs}


@router.get("/projects/{project_id}/documents/download")
def api_v2_download_project_document(
    project_id: int,
    path: str = Query(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    file_path = _resolve_project_document_path(project, path, db)
    if not file_path or not os.path.isfile(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )

    import mimetypes
    mime, _ = mimetypes.guess_type(file_path)
    from app.utils.downloads import content_disposition
    return FileResponse(
        path=file_path,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": content_disposition(os.path.basename(file_path))},
    )


@router.get("/projects/{project_id}/documents/view")
def api_v2_view_project_document(
    project_id: int,
    path: str = Query(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    file_path = _resolve_project_document_path(project, path, db)
    if not file_path or not os.path.isfile(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="DOCUMENT_NOT_FOUND",
            message="Document not found.",
        )

    import mimetypes
    mime, _ = mimetypes.guess_type(file_path)
    from app.utils.downloads import content_disposition
    return FileResponse(
        path=file_path,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": content_disposition(os.path.basename(file_path), inline=True)},
    )


def _get_ce_support_dirs(project: Project, db: Session, create_if_missing: bool = False) -> list[str]:
    """Return existing CE support directories for a project (or create the primary one)."""
    cand_dirs = _get_project_candidate_dirs(project, db)
    ce_dirs: list[str] = []
    for c_dir in cand_dirs:
        ce_dir = os.path.join(c_dir, "CE support")
        if os.path.isdir(ce_dir):
            ce_dirs.append(ce_dir)

    if not ce_dirs and create_if_missing:
        code = project.project_code or project.code or ""
        if code:
            base_dir = cand_dirs[0] if cand_dirs else os.path.join(
                file_service.UPLOAD_DIR,
                project.client_name or "unknown",
                code,
            )
            ce_dir = os.path.join(base_dir, "CE support")
            os.makedirs(os.path.join(ce_dir, "Style sheet template"), exist_ok=True)
            ce_dirs.append(ce_dir)
    return ce_dirs


def _resolve_ce_support_file_path(project: Project, rel_path: str, db: Session) -> Optional[str]:
    """Resolve a path strictly inside a project's CE support directory."""
    clean_rel = (rel_path or "").strip().lstrip("/\\")
    if not clean_rel:
        return None
    upload_root_abs = os.path.abspath(file_service.UPLOAD_DIR)
    for ce_dir in _get_ce_support_dirs(project, db):
        ce_dir_abs = os.path.abspath(ce_dir)
        target_abs = os.path.abspath(os.path.join(ce_dir_abs, clean_rel))
        try:
            in_ce = os.path.commonpath([ce_dir_abs, target_abs]) == ce_dir_abs
            in_uploads = os.path.commonpath([upload_root_abs, target_abs]) == upload_root_abs
        except ValueError:
            continue
        if in_ce and in_uploads and target_abs != ce_dir_abs and os.path.isfile(target_abs):
            return target_abs
    return None


@router.get("/projects/{project_id}/ce-support/files")
def api_v2_list_ce_support_files(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """List all files inside a project's CE support directory and its subfolders."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    ce_dirs = _get_ce_support_dirs(project, db, create_if_missing=False)
    seen_rel: set[str] = set()
    files: list[dict[str, Any]] = []
    folders: set[str] = {"Style sheet template"}

    for ce_dir in ce_dirs:
        for root, dirnames, filenames in os.walk(ce_dir):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            rel_root = os.path.relpath(root, ce_dir).replace("\\", "/")
            if rel_root == ".":
                rel_root = ""
            else:
                folders.add(rel_root)

            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                fpath = os.path.join(root, fname)
                if not os.path.isfile(fpath):
                    continue
                rel_path = f"{rel_root}/{fname}" if rel_root else fname
                if rel_path in seen_rel:
                    continue
                seen_rel.add(rel_path)
                sz = os.path.getsize(fpath)
                mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).isoformat()
                files.append({
                    "filename": fname,
                    "relative_path": rel_path,
                    "folder": rel_root,
                    "size_bytes": sz,
                    "size_formatted": _format_project_doc_size(sz),
                    "updated_at": mtime,
                })

    files.sort(key=lambda item: (item["folder"].lower(), item["filename"].lower()))
    return {"files": files, "folders": sorted(folders, key=str.lower)}


@router.post("/projects/{project_id}/ce-support/upload")
async def api_v2_upload_ce_support_files(
    project_id: int,
    files: List[UploadFile] = FastAPIFile(...),
    folder: str = Form("Style sheet template"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Upload one or more files directly into the project's CE support folder."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    ce_dirs = _get_ce_support_dirs(project, db, create_if_missing=True)
    if not ce_dirs:
        return _error_response(status_code=status.HTTP_400_BAD_REQUEST, code="NO_PROJECT_DIR", message="Project directory could not be resolved.")

    primary_ce_dir = os.path.abspath(ce_dirs[0])
    # Only Style sheet template is used inside CE support (do not create arbitrary subfolders)
    safe_folder = "Style sheet template"
    dest_dir = os.path.abspath(os.path.join(primary_ce_dir, safe_folder))

    os.makedirs(dest_dir, exist_ok=True)
    uploaded: list[dict[str, Any]] = []

    for upload in files:
        fname = os.path.basename(upload.filename or "").strip()
        if not fname or fname.startswith("."):
            continue
        dest_path = os.path.join(dest_dir, fname)
        content = await upload.read()
        with open(dest_path, "wb") as out_f:
            out_f.write(content)
        sz = os.path.getsize(dest_path)
        rel_path = f"{safe_folder}/{fname}" if safe_folder else fname
        uploaded.append({
            "filename": fname,
            "relative_path": rel_path,
            "folder": safe_folder,
            "size_bytes": sz,
            "size_formatted": _format_project_doc_size(sz),
            "updated_at": datetime.fromtimestamp(os.path.getmtime(dest_path)).isoformat(),
        })

    return {"uploaded": uploaded, "count": len(uploaded)}


@router.get("/projects/{project_id}/ce-support/download")
def api_v2_download_ce_support_file(
    project_id: int,
    path: str = Query(...),
    inline: bool = Query(False),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Download or view a file from the project's CE support directory."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    file_path = _resolve_ce_support_file_path(project, path, db)
    if not file_path:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="FILE_NOT_FOUND", message="CE support file not found.")

    import mimetypes
    mime, _ = mimetypes.guess_type(file_path)
    from app.utils.downloads import content_disposition
    return FileResponse(
        path=file_path,
        media_type=mime or "application/octet-stream",
        headers={"Content-Disposition": content_disposition(os.path.basename(file_path), inline=inline)},
    )


@router.delete("/projects/{project_id}/ce-support/files")
def api_v2_delete_ce_support_file(
    project_id: int,
    path: str = Query(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Delete a file from the project's CE support directory."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    file_path = _resolve_ce_support_file_path(project, path, db)
    if not file_path:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="FILE_NOT_FOUND", message="CE support file not found.")

    os.remove(file_path)
    return {"deleted": path}


@router.get("/projects/{project_id}/indesign-templates")
def api_v2_project_indesign_templates(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
        
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
        
    design_chapter = db.query(models.ChapterInfo).filter(
        models.ChapterInfo.project == project.project_code,
        models.ChapterInfo.chapters.ilike("design")
    ).first()
    
    from sqlalchemy import or_, func
    
    # Flexible DB query matching only .indt template files for project or design chapter
    query_filters = [
        models.File.project_id == project.id,
        models.File.filename.ilike("%.indt")
    ]
    if design_chapter:
        query_filters.append(
            or_(
                models.File.chapter_id == design_chapter.id,
                func.lower(models.File.category).in_(["template/indesign", "template_indesign", "indesign", "design", "template"])
            )
        )
    
    template_files = db.query(models.File).filter(*query_filters).all()
    
    # Fallback disk search if DB returned no templates or to find missing files
    project_dir = os.path.join(str(UPLOADS_DIR), project.code)
    if os.path.exists(project_dir):
        existing_filenames = {tf.filename.lower() for tf in template_files}
        for root, dirs, files in os.walk(project_dir):
            if "archive" in root.lower().replace("\\", "/"):
                continue
            for fname in files:
                if fname.lower().endswith(".indt") and fname.lower() not in existing_filenames:
                    fpath = os.path.join(root, fname)
                    rel_cat = "template/indesign"
                    existing_in_db = db.query(models.File).filter(
                        models.File.project_id == project.id,
                        func.lower(models.File.filename) == fname.lower()
                    ).first()
                    if not existing_in_db:
                        existing_in_db = models.File(
                            project_id=project.id,
                            chapter_id=design_chapter.id if design_chapter else None,
                            category=rel_cat,
                            filename=fname,
                            path=fpath,
                            uploaded_by_id=viewer.id,
                        )
                        db.add(existing_in_db)
                        db.commit()
                        db.refresh(existing_in_db)
                    if existing_in_db not in template_files:
                        template_files.append(existing_in_db)
                        existing_filenames.add(fname.lower())

    # Exclude files in Archive subfolders and ensure only .indt extensions
    valid_templates = []
    for tf in template_files:
        if not tf.filename or not tf.filename.lower().endswith(".indt"):
            continue
        if tf.path and "/archive/" in tf.path.lower().replace("\\", "/"):
            continue
        valid_templates.append(tf)

    return [_serialize_file_record(file_record, viewer=viewer, db=db) for file_record in valid_templates]


def _editor_token(db: Session, viewer, file_id: int) -> str | None:
    """Signed editor token for Collabora/OnlyOffice: names the user so saves can be checked (assignee/owner/Admin)."""
    if not viewer:
        return None
    from app.integrations.wopi import access_token as wopi_token
    return wopi_token.issue(db, viewer, file_id)


def _ensure_chapter_writable(db: Session, viewer, *, file_id: int | None = None, chapter_id: int | None = None) -> None:
    """Only the chapter's assignee, its stage owner or Admin may change its files (403 CHAPTER_READ_ONLY)."""
    from app.domains.workflow import access as wf_access
    if file_id is not None:
        wf_access.ensure_can_write_file_id(db, viewer, file_id)
    if chapter_id is not None:
        wf_access.ensure_can_write_chapter(db, viewer, db.get(ChapterInfo, chapter_id))


def _editor_save_guard(db: Session, viewer, file_id: int) -> None:
    """In-app editor saves (WYSIWYG / structuring / reference review): refuse when someone else holds the file
    (download lock, Word, another editor) or it is being processed (409)."""
    from app.domains.files import lock_service
    f = db.get(models.File, file_id)
    if f is not None:
        lock_service.assert_editor_save_allowed(db, f, viewer)


def _editor_save_done(db: Session, viewer, *file_ids) -> None:
    """Remember the version a save produced on the editor's open lock session (best effort)."""
    from app.domains.files import lock_service
    try:
        for fid in {i for i in file_ids if i}:
            f = db.get(models.File, fid)
            if f is not None:
                db.refresh(f)
                lock_service.record_new_version(db, f, viewer)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning(f"Could not record editor save on lock session: {exc}")


def _viewer_can_open_chapter(db: Session, viewer, chapter) -> bool:
    """Same rules as GET /chapters/{id}: all-chapters permission, assignee, stage owner, plus the Design/Art
    sharing rules there."""
    try:
        api_v2_get_chapter_by_id(chapter.id, db=db, user=viewer)
        return True
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            return False
        raise


@router.get(
    "/projects/{project_id}/chapters/{chapter_id}",
    response_model=schemas_v2.ChapterDetailResponse,
)
def api_v2_chapter_detail(
    project_id: int,
    chapter_id: int,
    tab: str = "Manuscript",
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    page_data = project_read_service.get_chapter_detail_page_data(db, project_id, chapter_id)
    project = page_data["project"]
    chapter = page_data["chapter"]
    if not chapter or chapter.project_id != project_id or not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CHAPTER_NOT_FOUND",
            message="Chapter not found.",
        )
    if not _viewer_can_open_chapter(db, viewer, chapter):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CHAPTER_NOT_ASSIGNED",
            message="This chapter isn't assigned to you.",
        )

    return schemas_v2.ChapterDetailResponse(
        project=_serialize_project_summary(project),
        chapter=_serialize_chapter_detail(chapter, page_data["files"]),
        active_tab=tab,
        viewer=_serialize_viewer(viewer),
    )


@router.get(
    "/projects/{project_id}/chapters/{chapter_id}/files",
    response_model=schemas_v2.ChapterFilesResponse,
)
def api_v2_chapter_files(
    project_id: int,
    chapter_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    page_data = project_read_service.get_chapter_detail_page_data(db, project_id, chapter_id)
    project = page_data["project"]
    chapter = page_data["chapter"]
    if not chapter or chapter.project_id != project_id or not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CHAPTER_NOT_FOUND",
            message="Chapter not found.",
        )

    try:
        chapter_service.sync_chapter_backup_files(
            db,
            project=project,
            chapter=chapter,
            upload_dir=file_service.UPLOAD_DIR,
        )
    except Exception:
        pass

    files = db.query(models.File).filter(models.File.chapter_id == chapter_id).all()
    from app.services import art_input as _art_input
    return schemas_v2.ChapterFilesResponse(
        project=_serialize_project_summary(project),
        chapter=_serialize_chapter_detail(chapter, files),
        files=[_serialize_file_record(file_record, viewer=viewer, db=db) for file_record in files],
        viewer=_serialize_viewer(viewer),
        can_write_art_input=_art_input.can_write(db, viewer, db.get(Project, project_id)),
    )


class CopyToArtRequest(BaseModel):
    file_ids: list[int] | None = None   # None = every Input file


@router.post("/projects/{project_id}/chapters/{chapter_id}/art-input/copy-to-art")
def api_v2_copy_art_input_to_art(
    project_id: int,
    chapter_id: int,
    payload: CopyToArtRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Copy the art chapter's Input files (art as received) into Art as working files. Input keeps the originals;
    a name already in Art is skipped. Anyone who may change the chapter's files (the art team included)."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED",
                               message="Authentication required.")
    project = db.get(Project, project_id)
    chapter = db.get(ChapterInfo, chapter_id)
    if not project or not chapter or chapter.project != project.project_code:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="CHAPTER_NOT_FOUND",
                               message="Chapter not found.")
    from app.services import art_input as _art_input
    if not _art_input.can_write(db, viewer, project):   # the PM / a Manager / an Admin may always copy
        _ensure_chapter_writable(db, viewer, chapter_id=chapter_id)
    res = _art_input.copy_to_art(db, project=project, chapter_id=chapter_id, file_ids=payload.file_ids,
                                 actor_user_id=viewer.id)
    db.commit()
    return res


@router.get("/projects/{project_id}/images")
def api_v2_project_images(
    project_id: int,
    chapter_id: int | None = Query(
        None,
        description=(
            "If provided, only return images belonging to this chapter. The "
            "Image Editor rail passes this so it mirrors the chapter/folder "
            "the user opened the editor from — without it, the rail would "
            "surface every image in the project and clicking a look-alike "
            "thumbnail from another chapter loads an unexpected file."
        ),
    ),
    is_original: bool | None = Query(
        None,
        description=(
            "Filters the returned files by origin: true = only user-uploaded "
            "originals, false = only converted/derived outputs. Used by the "
            "Image Editor so that opening a file from the Originals folder "
            "doesn't surface Converted files (and vice-versa) in the rail."
        ),
    ),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Return image files in the project, optionally scoped to a chapter.

    Powers the dedicated Image Editor page's thumbnail rail. Detects images by
    extension rather than by category so that image assets uploaded outside the
    "Art" category are also picked up.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    image_exts = {"jpg", "jpeg", "png", "gif", "webp", "tif", "tiff", "bmp", "eps"}
    files_q = db.query(models.File).filter(models.File.project_id == project_id)
    if chapter_id is not None:
        files_q = files_q.filter(models.File.chapter_id == chapter_id)
    if is_original is not None:
        files_q = files_q.filter(models.File.is_original == is_original)
    files = files_q.order_by(
        models.File.chapter_id.asc(), models.File.filename.asc()
    ).all()

    chapter_lookup = {
        ch.id: ch
        for ch in db.query(models.Chapter).filter(models.Chapter.project_id == project_id).all()
    }

    images = []
    for f in files:
        ext = (f.filename.rsplit(".", 1)[-1] if "." in f.filename else "").lower()
        if ext not in image_exts:
            continue
        # Skip records whose underlying file is gone — the /preview endpoint
        # would 404 and the UI would render "Failed to load preview" for them.
        # Better to omit orphans from the list entirely so users only see
        # openable images.
        if not (f.path and os.path.exists(f.path)):
            logger.warning(f"Skipping image file {f.id} ({f.filename!r}) — path missing on disk: {f.path!r}")
            continue
        needs_transcoding = image_preview_service.source_needs_transcoding(f.filename)
        ch = chapter_lookup.get(f.chapter_id)
        images.append(
            {
                "id": f.id,
                "project_id": f.project_id,
                "chapter_id": f.chapter_id,
                "chapter_number": getattr(ch, "number", None) if ch else None,
                "chapter_title": getattr(ch, "title", None) if ch else None,
                "filename": f.filename,
                "file_type": f.file_type,
                "category": f.category,
                "version": f.version,
                "is_original": bool(f.is_original),
                "uploaded_at": f.uploaded_at.isoformat() if f.uploaded_at else None,
                "download_url": f"/api/v2/files/{f.id}/download",
                "preview_url": f"/api/v2/files/{f.id}/preview?fmt=png&v={f.version or 1}",
                "needs_transcoding": needs_transcoding,
            }
        )

    return {
        "project": _serialize_project_summary(project),
        "images": images,
    }


@router.get("/notifications", response_model=schemas_v2.NotificationsResponse)
def api_v2_notifications(
    limit: int = Query(5, ge=1),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    recent_files = db.query(models.File).order_by(models.File.uploaded_at.desc()).limit(limit).all()
    notifications = [
        schemas_v2.NotificationItem(
            id=f"file:{file_record.id}:upload",
            type="file_upload",
            title="File Uploaded",
            description=file_record.filename,
            relative_time=notification_service._format_relative_time(file_record.uploaded_at),
            icon="fa-file-upload",
            color="text-primary",
            file_id=file_record.id,
            project_id=file_record.project_id,
            chapter_id=file_record.chapter_id,
        )
        for file_record in recent_files
    ]
    return schemas_v2.NotificationsResponse(
        notifications=notifications,
        refreshed_at=now_ist_naive(),
    )


@router.get("/activities", response_model=schemas_v2.ActivitiesResponse)
def api_v2_activities(
    limit: int = Query(50, ge=1),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    activities, today_count = activity_service.get_recent_activities(db, file_limit=limit, version_limit=limit)
    activity_items = [
        schemas_v2.ActivityItem(
            id=f"activity:{activity['type']}:{index}",
            type=activity["type"],
            title=activity["title"],
            description=activity["description"],
            project=schemas_v2.ActivityEntityRef(title=activity["project"]),
            chapter=schemas_v2.ActivityEntityRef(title=activity["chapter"]),
            category=activity["category"],
            timestamp=activity["timestamp"],
            relative_time=activity["time"],
            icon=activity["icon"],
            color=activity["color"],
        )
        for index, activity in enumerate(activities[:limit], start=1)
    ]
    return schemas_v2.ActivitiesResponse(
        summary=schemas_v2.ActivitiesSummary(total=len(activity_items), today=today_count),
        activities=activity_items,
    )


@router.post("/projects/extract-po", response_model=schemas_v2.POExtractionResponse)
def api_v2_extract_po(
    file: UploadFile = FastAPIFile(...),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    suffix = Path(file.filename or "").suffix
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            shutil.copyfileobj(file.file, tmp)
            tmp_path = tmp.name
        result = po_intake_service.extract_po(tmp_path, file.filename or "")
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    return schemas_v2.POExtractionResponse(**result)


def resolve_track_workflow(
    db: Session,
    project: Project,
    chapter_number: str,
    requested_wf: str | None = None
) -> tuple[str, str | None]:
    """
    Resolves the track-specific workflow name and initial stage for a chapter.
    Tracks:
      - 'design': chapter_number == "Design"
      - 'art': "Art" in chapter_number or chapter_number.endswith(" - Art")
      - 'manuscript': numeric chapters, FM, BM, etc.
    """
    from app.domains.workflow import stage_service as _ss_track
    track = "manuscript"
    if _ss_track.is_sample_label(chapter_number):
        track = "sample"
    elif chapter_number == "Design":
        track = "design"
    elif chapter_number == "Cover":
        track = "cover"
    elif "Art" in chapter_number or chapter_number.endswith(" - Art"):
        track = "art"

    file_details = getattr(project, "file_details", None) or {}
    if not isinstance(file_details, dict):
        file_details = {}
    track_wfs = file_details.get("track_workflows", {})
    if not isinstance(track_wfs, dict):
        track_wfs = {}

    target_wf = None
    if track == "sample":
        # Each sample runs its own workflow (stored on the sample chapter); never the project's track default,
        # so a second sample can't overwrite the first one's workflow.
        from app.domains.workflow.models import ChapterInfo as _CI
        own = db.query(_CI.workflow).filter(_CI.project == project.project_code, _CI.chapters == chapter_number).first()
        target_wf = ((requested_wf or "").strip() or (own[0] if own and own[0] else "") or track_wfs.get("sample") or "")
    elif requested_wf and requested_wf.strip():
        target_wf = requested_wf.strip()
        track_wfs[track] = target_wf
        file_details["track_workflows"] = track_wfs
        project.file_details = file_details
        flag_modified(project, "file_details")
        db.commit()
    elif track_wfs.get(track):
        target_wf = track_wfs.get(track)
    else:
        from app.domains.workflow.models import ChapterInfo as _ChapterInfo
        all_cis = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.project_code).all()
        matching_wf = None
        for ci in all_cis:
            if ci.chapters:
                ci_track = "manuscript"
                if _ss_track.is_sample_label(ci.chapters):
                    ci_track = "sample"
                elif ci.chapters == "Design":
                    ci_track = "design"
                elif ci.chapters == "Cover":
                    ci_track = "cover"
                elif "Art" in ci.chapters or ci.chapters.endswith(" - Art"):
                    ci_track = "art"
                if ci_track == track and ci.workflow:
                    matching_wf = ci.workflow
                    break
        if track == "art":
            target_wf = matching_wf or track_wfs.get("art") or ""
        elif track in ("design", "cover"):
            target_wf = matching_wf or track_wfs.get(track) or ""
        else:
            target_wf = matching_wf or track_wfs.get("manuscript") or project.workflow_name or ""

    first_stage = None
    if target_wf:
        from app.domains.workflow.models import WorkflowMaster as _WorkflowMaster
        from app.domains.workflow import stage_service as _ss
        from sqlalchemy import or_ as _or
        first_stage_row = db.query(_WorkflowMaster).filter(
            _WorkflowMaster.workflow_name == target_wf,
            _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
        ).first()
        if first_stage_row:
            first_stage = first_stage_row.stage_name
            skipped = _ss.project_skipped_stages(db, project.project_code, chapter_number)
            if first_stage in skipped:
                first_stage = _ss.next_stage_name(
                    db, target_wf, first_stage, project_code=project.project_code, chapter=chapter_number
                )

    return target_wf or "", first_stage


@router.post("/projects/bootstrap", response_model=schemas_v2.ProjectBootstrapResponse)
def api_v2_project_bootstrap(
    code: str = Form(...),
    title: str | None = Form(None),
    client_id: int | None = Form(None),
    client_name: str | None = Form(None),
    xml_standard: str = Form("N/A"),
    chapter_count: int | None = Form(None),
    workflow_name: str | None = Form(None),
    skip_planning: bool = Form(False),
    division_code: str | None = Form(None),
    customer_contact: str | None = Form(None),
    category: str | None = Form(None),
    composition: str | None = Form(None),
    copyediting_level: str | None = Form(None),
    project_manager: str | None = Form(None),
    hybrid_project_manager: str | None = Form(None),
    client_project_manager: str | None = Form(None),
    sales_person: str | None = Form(None),
    priority: str | None = Form(None),
    edition: str | None = Form(None),
    color: str | None = Form(None),
    trim_size: str | None = Form(None),
    copyright_year: int | None = Form(None),
    manuscript_pages: int | None = Form(None),
    estimated_pages: int | None = Form(None),
    actual_pages: int | None = Form(None),
    isbn_no: str | None = Form(None),
    eisbn_no: str | None = Form(None),
    billing_location: str | None = Form(None),
    billing_type: str | None = Form(None),
    project_type: str | None = Form(None),
    alt_text: str | None = Form(None),
    accessibility: str | None = Form(None),
    due_date: str | None = Form(None),
    design_workflow_name: str | None = Form(None),
    design_due_date: str | None = Form(None),
    manuscript_workflow_name: str | None = Form(None),
    manuscript_due_date: str | None = Form(None),
    art_workflow_name: str | None = Form(None),
    art_due_date: str | None = Form(None),
    art_chapter_count: int | None = Form(None),
    extracted_po_data: str | None = Form(None),
    po_file: UploadFile | None = FastAPIFile(None),
    zip_file: UploadFile | None = FastAPIFile(None),
    ma_first: bool = Form(False),
    ma_due: str | None = Form(None),
    files: list[UploadFile] | None = FastAPIFile(None),
    inputs_later: bool = Form(False),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    # "PM adds later": no inputs, no workflows, no chapters; the PM sends the manuscript to MA from the project page.
    # The Estimation Team always creates projects this way (it can't trigger MA or choose workflows).
    from app.services import project_intake
    if project_intake.is_estimation_user(viewer):
        inputs_later = True
    if inputs_later:
        if not (project_manager or "").strip():
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="PROJECT_MANAGER_REQUIRED",
                message="Choose the PM to send the project to.",
            )
        ma_first = True
        files, zip_file, ma_due = None, None, None
        workflow_name = design_workflow_name = manuscript_workflow_name = art_workflow_name = None
        skip_planning = False

    # Check if a project with the same code already exists
    existing_project = db.query(Project).filter(Project.project_code == code).first()
    if existing_project:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="PROJECT_ALREADY_EXISTS",
            message=f"Project code '{code}' already exists.",
        )

    if workflow_name:
        db_workflows = {w.workflow_name for w in db.query(models.WorkflowMaster).all()}
        if workflow_name not in db_workflows and workflow_name not in _WORKFLOW_TYPE_IDS:
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_WORKFLOW_TYPE",
                message=f"Unknown workflow type: {workflow_name}",
            )

    resolved_title = (title or "").strip() or code.strip()
    try:
        project = project_service.create_project_with_initial_files(
            db,
            code=code,
            title=resolved_title,
            client_name=client_name,
            xml_standard=xml_standard or "N/A",
            chapter_count=chapter_count,
            files=files,
            upload_dir=file_service.UPLOAD_DIR,
            uploaded_by_id=viewer.id,
            skip_planning=skip_planning,
            ma_first=ma_first,
        )
    except project_service.ProjectBootstrapValidationError as exc:
        logging.error(f"Project bootstrap validation error: {str(exc)}")
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="PROJECT_BOOTSTRAP_VALIDATION_ERROR",
            message=str(exc),
        )
    except Exception as exc:
        logging.error(f"Project bootstrap error: {type(exc).__name__}: {str(exc)}", exc_info=True)
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="PROJECT_BOOTSTRAP_ERROR",
            message=str(exc),
        )

    chapters = (
        db.query(models.Chapter)
        .filter(models.Chapter.project == project.project_code)
        .order_by(models.Chapter.chapters.asc())
        .all()
    )

    ingested_files = (
        db.query(models.File)
        .filter(models.File.project_id == project.id)
        .order_by(models.File.id.asc())
        .all()
    )
    if workflow_name and not ma_first:
        project.workflow_name = workflow_name

    if client_id is not None:
        project.client_id = client_id
        from app.domains.clients.models import Client as _Client
        c = db.query(_Client).filter(_Client.id == client_id).first()
        if c:
            project.client_name = c.company

    logging.error(f"DEBUG: client_project_manager from form: {locals().get('client_project_manager')}")
    for _f in ("division_code", "customer_contact", "category", "composition", "copyediting_level",
               "project_manager", "hybrid_project_manager", "client_project_manager", "sales_person", "priority", "edition", "color",
               "trim_size", "copyright_year", "manuscript_pages", "estimated_pages",
               "actual_pages", "isbn_no", "eisbn_no", "billing_location", "billing_type", "project_type", "alt_text", "accessibility"):
        _v = locals().get(_f)
        if _v is not None:
            setattr(project, _f, _v)

    if due_date:
        try:
            from datetime import date as _date
            project.due_date = _date.fromisoformat(due_date)
        except ValueError:
            pass

    parsed_po_data = None
    if extracted_po_data:
        try:
            parsed_po_data = json.loads(extracted_po_data)
        except (TypeError, ValueError):
            logging.error("Failed to parse extracted_po_data JSON for project %s", code)

    if not isinstance(parsed_po_data, dict):
        parsed_po_data = {}

    track_wfs = parsed_po_data.get("track_workflows", {})
    if not isinstance(track_wfs, dict):
        track_wfs = {}
    if ma_first:
        track_wfs = {}
        project.workflow_name = None
    else:
        if design_workflow_name:
            track_wfs["design"] = design_workflow_name
        if manuscript_workflow_name:
            track_wfs["manuscript"] = manuscript_workflow_name
        if art_workflow_name:
            track_wfs["art"] = art_workflow_name
    parsed_po_data["track_workflows"] = track_wfs

    if skip_planning:
        parsed_po_data["skip_planning"] = True
        parsed_po_data["project_mode"] = "weekly_batch"

    if po_file is not None and po_file.filename:
        parsed_po_data["po_filename"] = po_file.filename

    project.file_details = parsed_po_data
    # The author has its own column (file_details keeps it too, for older readers).
    _author = str(parsed_po_data.get("author_name") or "").strip()
    if _author:
        project.author_name = _author[:500]
    # E-ISBN: the form's value, else the PO's e-book ISBN.
    _eisbn = str(parsed_po_data.get("ebook_isbn") or "").strip()
    if _eisbn and not (project.eisbn_no or "").strip():
        project.eisbn_no = _eisbn[:30]

    if po_file is not None and po_file.filename:
        try:
            client_folder = project.client_name or client_name or "unknown"
            target_code = project.project_code or project.code or code
            po_dir = os.path.join(file_service.UPLOAD_DIR, client_folder, target_code, "po")
            os.makedirs(po_dir, exist_ok=True)

            po_dest_path = os.path.join(po_dir, po_file.filename)
            po_file.file.seek(0)
            with open(po_dest_path, "wb") as po_dest:
                shutil.copyfileobj(po_file.file, po_dest)

            json_stem = Path(po_file.filename).stem
            json_dest_path = os.path.join(po_dir, f"{json_stem}_extracted.json")
            with open(json_dest_path, "w", encoding="utf-8") as json_dest:
                json.dump(parsed_po_data or {}, json_dest, indent=2, ensure_ascii=False)
        except OSError as exc:
            logging.error("Failed to save PO file/JSON to po directory for project %s: %s", code, exc)

    db.commit()
    db.refresh(project)

    # Instruction Sheet: draft one instruction per PO section, for the stage it concerns (PM reviews + publishes)
    try:
        from app.domains.project_forms import service as project_forms
        if project_forms.draft_from_po(db, project, viewer.username):
            db.commit()
    except Exception:  # never block project creation on the drafts
        db.rollback()
        logging.exception("Drafting instructions from the PO failed for project %s", code)

    # Sync CMS chapters → WMS ChapterInfo records so planning page has data
    from app.domains.workflow.models import ChapterInfo as _ChapterInfo
    from app.domains.workflow.models import WorkflowMaster as _WorkflowMaster
    from sqlalchemy import or_ as _or
    from datetime import datetime
    
    def get_first_stage(wf_name: str | None) -> str | None:
        if not wf_name:
            return None
        row = db.query(_WorkflowMaster).filter(
            _WorkflowMaster.workflow_name == wf_name,
            _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
        ).first()
        return row.stage_name if row else None

    def parse_dt(dt_str: str | None) -> datetime | None:
        if not dt_str:
            return None
        try:
            # Handle ISO string with potential offset or suffix
            cleaned = dt_str.replace("Z", "+00:00")
            return datetime.fromisoformat(cleaned)
        except ValueError:
            try:
                # Handle simple date string
                from datetime import date as _date
                d = _date.fromisoformat(dt_str)
                return datetime.combine(d, datetime.min.time())
            except ValueError:
                return None

    # Resolve track parameters or fallback to default
    final_design_wf = design_workflow_name or project.workflow_name
    final_design_due = parse_dt(design_due_date) or (datetime.combine(project.due_date, datetime.min.time()) if project.due_date else None)

    final_ms_wf = manuscript_workflow_name or project.workflow_name
    final_ms_due = parse_dt(manuscript_due_date) or (datetime.combine(project.due_date, datetime.min.time()) if project.due_date else None)

    final_art_wf = art_workflow_name
    final_art_due = parse_dt(art_due_date) or (datetime.combine(project.due_date, datetime.min.time()) if project.due_date else None)

    if ma_first:
        from app.services import ma_intake
        ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
        all_ma_uploads = ([zip_file] if zip_file and zip_file.filename else []) + [
            u for u in (files or []) if u and u.filename
        ]
        if inputs_later:
            # Nothing for MA yet: the PM sends the manuscript (files or a path) from the project page.
            project_intake.start(project, viewer)
            db.commit()
            db.refresh(project)
        elif all_ma_uploads:
            ma_res = ma_intake.ingest_inputs_for_ma(
                db,
                project,
                uploads=all_ma_uploads,
                chapter_label="Inputs",
                chapter_title="Project Input",
                ma_due_str=ma_due,
                uploaded_by_id=viewer.id,
                actor_username=viewer.username,
                commit=True,
            )
            from app.domains.workflow.api_v1 import queue_ma_triggered_email
            queue_ma_triggered_email(
                background_tasks,
                project.id,
                batch_no=1,
                file_count=len(ma_res.get("files") or []),
                ma_due=ma_due,
                triggered_by=viewer.username,
            )
        else:
            fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
            fd["ma_first"] = {
                "enabled": True,
                "step": "done",
                "due": ma_due,
                "draft": [],
                "batches": {},
            }
            project.file_details = fd
            db.commit()
            db.refresh(project)
    else:
        # 1. Update/Setup Design virtual chapter
        if design_workflow_name:
            design_ci = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code, _ChapterInfo.chapters == "Design").first()
            if design_ci:
                design_ci.workflow = final_design_wf or ""
                design_ci.stage_name = get_first_stage(final_design_wf)
                design_ci.due_date = final_design_due
            else:
                db.add(_ChapterInfo(
                    client=project.division_code or "",
                    project=project.code,
                    chapters="Design",
                    chapter_title="Design",
                    workflow=final_design_wf or "",
                    stage_name=get_first_stage(final_design_wf),
                    due_date=final_design_due,
                    status="In-progress",
                    stage_level=1
                ))
        else:
            # Delete Design if disabled
            for row in db.query(_ChapterInfo).filter(
                _ChapterInfo.project == project.code,
                _ChapterInfo.chapters == "Design"
            ).all():
                db.delete(row)

    # CE support is an asset folder (stylesheets/rules), not a workflow or planning chapter
    for row in db.query(_ChapterInfo).filter(
        _ChapterInfo.project == project.code,
        _ChapterInfo.chapters.ilike("ce support")
    ).all():
        db.delete(row)

    if not ma_first:
        # 2. Update/Setup Manuscript chapters
        _existing_ci = {
            ci.chapters for ci in db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code).all()
        }
        
        # Update existing manuscript chapters (numeric ones)
        for _ch in chapters:
            if _ch.number:
                is_new = _ch.number not in _existing_ci
                if is_new:
                    db.add(_ChapterInfo(
                        client=project.division_code or "",
                        project=project.code,
                        chapters=_ch.number,
                        chapter_title=_ch.title or f"Chapter {_ch.number}",
                        workflow=final_ms_wf or "",
                        status="Received",
                        complexity_level=getattr(project, "composition", None) or "Medium",
                        stage_level=1,
                        stage_name=get_first_stage(final_ms_wf),
                        due_date=final_ms_due,
                        published_status="Draft",
                        priority=getattr(project, "priority", None) or "Normal",
                        project_manager_name=getattr(project, "project_manager", None) or None,
                    ))
                    _existing_ci.add(_ch.number)
                else:
                    db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code, _ChapterInfo.chapters == _ch.number).update({
                        _ChapterInfo.workflow: final_ms_wf or "",
                        _ChapterInfo.stage_name: get_first_stage(final_ms_wf),
                        _ChapterInfo.due_date: final_ms_due
                    }, synchronize_session=False)

        # 3. Update/Setup Art chapters
        if art_workflow_name:
            # Update all existing Art chapters to the selected workflow
            db.query(_ChapterInfo).filter(
                _ChapterInfo.project == project.code,
                _ChapterInfo.chapters.like("% - Art")
            ).update({
                _ChapterInfo.workflow: art_workflow_name,
                _ChapterInfo.stage_name: get_first_stage(art_workflow_name),
                _ChapterInfo.due_date: final_art_due
            }, synchronize_session=False)

            # Create an Art chapter for each manuscript chapter that exists
            for _ch in chapters:
                if _ch.number and _ch.number.isdigit():
                    art_ch_num = f"Ch {_ch.number.zfill(2)} - Art"
                    if art_ch_num not in _existing_ci:
                        db.add(_ChapterInfo(
                            client=project.division_code or "",
                            project=project.code,
                            chapters=art_ch_num,
                            chapter_title=f"Chapter {_ch.number.zfill(2)} Art",
                            workflow=art_workflow_name,
                            status="Received",
                            complexity_level=getattr(project, "composition", None) or "Medium",
                            stage_level=1,
                            stage_name=get_first_stage(art_workflow_name),
                            due_date=final_art_due,
                            published_status="Draft",
                            priority=getattr(project, "priority", None) or "Normal",
                            project_manager_name=getattr(project, "project_manager", None) or None,
                        ))
                        _existing_ci.add(art_ch_num)

        else:
            # Delete if any exist
            for row in db.query(_ChapterInfo).filter(
                _ChapterInfo.project == project.code,
                _ChapterInfo.chapters.like("Ch % - Art")
            ).all():
                db.delete(row)

    db.flush()
    chapter_service.sync_project_chapter_count(db, project)
    db.commit()

    chapters = (
        db.query(models.Chapter)
        .filter(models.Chapter.project == project.project_code)
        .order_by(models.Chapter.chapters.asc())
        .all()
    )
    ingested_files = (
        db.query(models.File)
        .filter(models.File.project_id == project.id)
        .order_by(models.File.id.asc())
        .all()
    )

    redirect_target = (
        (f"/clients/{project.client_id}/projects/{project.id}" if project.client_id else f"/projects/{project.id}")
        if (skip_planning or ma_first)
        else f"/projects/{project.id}/planning"
    )

    # "Project Created" email (only when configured + enabled in Transition Notifications)
    from app.domains.workflow.api_v1 import queue_project_created_email
    queue_project_created_email(background_tasks, project.id)

    return schemas_v2.ProjectBootstrapResponse(
        project=_serialize_project_summary(project),
        chapters=[_serialize_chapter_summary(chapter) for chapter in chapters],
        ingested_files=[_serialize_file_record(file_record, viewer=viewer) for file_record in ingested_files],
        redirect_to=redirect_target,
        next="project" if ma_first else None,
    )


@router.put("/projects/{project_id}", response_model=schemas_v2.ProjectSummary)
def api_v2_update_project(
    project_id: int,
    payload: schemas_v2.ProjectUpdateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    from app.services import project_intake
    from app.domains.workflow import access as _access
    is_est = project_intake.is_estimation_user(viewer)
    is_est_mgr = project_intake.is_estimation_manager(viewer)
    if is_est:
        # Estimation Manager: may edit project information at any time. Operator: only their own, until the
        # PM sends the manuscript to MA. Neither plans (status / workflow).
        if not is_est_mgr and not project_intake.can_edit_estimation_project(viewer, project):
            raise HTTPException(status_code=403, detail="This project is with the PM now; the Estimation Team can only view it.")
        if payload.status is not None or payload.workflow_name is not None:
            raise HTTPException(status_code=403, detail="The Estimation Team can't change the project's status or workflow.")

    # Project information: only the project's PM / Hybrid PM, an Estimation Manager or an Admin
    # (Estimation Operators: their own project until hand-off, checked above).
    sent = payload.model_dump(exclude_unset=True)
    info_sent = [f for f in sent if f in _PROJECT_INFO_FIELDS and sent[f] is not None]
    if info_sent and not is_est and not _access.can_edit_project_info(db, viewer, project):
        raise HTTPException(status_code=403,
                            detail="Only the project's PM, an Estimation Manager or an Admin can edit project information.")
    if payload.client_id is not None and project.client_id and int(payload.client_id) != int(project.client_id):
        raise HTTPException(status_code=409, detail="The client of a project can't be changed.")
    info_before = {f: _info_value(project, f) for f in info_sent}

    if payload.status is not None:
        if (payload.status or "").strip().lower() == "active" and project_intake.ms_state(project) == project_intake.WITH_PM:
            project_intake.mark_planned(project, viewer.username)
        project.status = payload.status
    if payload.workflow_name is not None:
        project.workflow_name = payload.workflow_name
    if payload.client_id is not None:
        project.client_id = payload.client_id
        from app.domains.clients.models import Client as _Client
        c = db.query(_Client).filter(_Client.id == payload.client_id).first()
        if c:
            project.client_name = c.company

    if payload.project_manager is not None or payload.hybrid_project_manager is not None:
        from app.domains.auth.rbac_config import has_permission
        if not is_est and not has_permission(viewer, "edit_assignee"):
            raise HTTPException(status_code=403, detail="Permission denied to edit assignee.")

    for _f in ("project_manager", "hybrid_project_manager", "client_project_manager", "priority", "composition", "copyediting_level", "category", "edition",
               "color", "trim_size", "copyright_year", "estimated_pages", "actual_pages", "manuscript_pages",
               "division_code", "customer_contact", "sales_person", "isbn_no", "eisbn_no", "billing_location", "billing_type", "project_type", "alt_text", "accessibility"):
        _v = getattr(payload, _f, None)
        if _v is not None:
            setattr(project, _f, _v)

    # Newly editable information.
    if payload.project_title is not None:
        t = payload.project_title.strip()
        if not t:
            raise HTTPException(status_code=422, detail="Project title can't be empty.")
        project.project_title = t[:2000]
    for _f in ("xml_standard", "chapter_count"):
        _v = getattr(payload, _f, None)
        if _v is not None:
            setattr(project, _f, _v)
    if payload.author_name is not None or payload.sample_chapter is not None:
        from sqlalchemy.orm.attributes import flag_modified as _flag
        _fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
        if payload.author_name is not None:
            project.author_name = payload.author_name.strip()[:500] or None
            _fd["author_name"] = project.author_name or ""   # kept in step for older readers
        if payload.sample_chapter is not None:
            _fd["sample_chapter"] = payload.sample_chapter.strip()
        project.file_details = _fd
        _flag(project, "file_details")

    # Change history of project information: who changed what (old → new) and when.
    changes = {}
    for f in info_sent:
        after = _info_value(project, f)
        before = info_before.get(f)
        if before in (None, "") and after in (None, "", 0):
            continue  # an empty field saved as empty / 0 is not a change
        if after != before:
            changes[f] = [info_before.get(f), after]
    if changes:
        from datetime import datetime as _dt_h, timezone as _tz_h
        from sqlalchemy.orm.attributes import flag_modified as _flag_h
        _fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
        hist = list(_fd.get("info_history") or [])
        hist.append({"at": _dt_h.now(_tz_h.utc).isoformat(timespec="seconds"), "by": viewer.username, "changes": changes})
        _fd["info_history"] = hist[-200:]
        project.file_details = _fd
        _flag_h(project, "file_details")

    if payload.due_date is not None:
        from datetime import date as _date, datetime as _datetime, timezone as _timezone
        from sqlalchemy.orm.attributes import flag_modified
        old_due_str = project.due_date.isoformat() if project.due_date else None
        new_due_str = payload.due_date if payload.due_date else None
        new_date_obj = None

        if payload.due_date:
            try:
                new_date_obj = _date.fromisoformat(payload.due_date)
            except ValueError:
                new_date_obj = None

        if old_due_str != new_due_str:
            project.due_date = new_date_obj

            # Determine who changed it
            user_full_name = None
            if hasattr(viewer, "first_name") or hasattr(viewer, "username"):
                fn = (getattr(viewer, "first_name", "") or "").strip()
                ln = (getattr(viewer, "last_name", "") or "").strip()
                user_full_name = f"{fn} {ln}".strip() or getattr(viewer, "username", None) or getattr(viewer, "user_name", "Unknown")
            else:
                user_full_name = str(viewer)

            history_list = list(project.due_date_history) if project.due_date_history else []
            history_list.append({
                "from_date": old_due_str,
                "to_date": new_due_str,
                "old_date": old_due_str,
                "new_date": new_due_str,
                "changed_by": user_full_name,
                "reason": payload.reason or None,
                "timestamp": _datetime.now(_timezone.utc).isoformat(),
            })
            project.due_date_history = history_list
            flag_modified(project, "due_date_history")

    if payload.skipped_stages is not None:
        from datetime import datetime as _datetime, timezone as _timezone
        from sqlalchemy.orm.attributes import flag_modified
        file_details = getattr(project, "file_details", None) or {}
        if not isinstance(file_details, dict):
            file_details = {}
        file_details["skipped_stages"] = payload.skipped_stages
        
        # Track history
        history_list = list(file_details.get("skipped_stages_history", []))
        user_full_name = None
        if hasattr(viewer, "first_name") or hasattr(viewer, "username"):
            fn = (getattr(viewer, "first_name", "") or "").strip()
            ln = (getattr(viewer, "last_name", "") or "").strip()
            user_full_name = f"{fn} {ln}".strip() or getattr(viewer, "username", None) or getattr(viewer, "user_name", "Unknown")
        else:
            user_full_name = str(viewer)
        
        history_list.append({
            "skipped_stages": payload.skipped_stages,
            "changed_by": user_full_name,
            "reason": payload.reason or None,
            "timestamp": _datetime.now(_timezone.utc).isoformat(),
        })
        file_details["skipped_stages_history"] = history_list
        project.file_details = file_details
        flag_modified(project, "file_details")

    db.commit()
    db.refresh(project)

    # Update related chapter_details in workflow schema if they exist
    from app.domains.workflow.models import ChapterInfo, StageDetail
    from datetime import datetime

    update_dict = {}
    if payload.project_manager is not None:
        update_dict[ChapterInfo.project_manager_name] = payload.project_manager
    if payload.priority is not None:
        update_dict[ChapterInfo.priority] = payload.priority
    if payload.due_date is not None:
        if payload.due_date:
            try:
                update_dict[ChapterInfo.due_date] = datetime.fromisoformat(payload.due_date.replace("Z", "+00:00"))
            except ValueError:
                pass
        else:
            update_dict[ChapterInfo.due_date] = None

    if update_dict:
        db.query(ChapterInfo).filter(ChapterInfo.project == project.code).update(update_dict, synchronize_session=False)
        db.commit()

    if payload.project_manager is not None:
        db.query(StageDetail).filter(StageDetail.project == project.code).update({
            StageDetail.project_manager_name: payload.project_manager
        }, synchronize_session=False)
        db.commit()

    return _serialize_project_summary(
        project, extra={"can_edit_info": _access.can_edit_project_info(db, viewer, project)})


# Project-information fields of PUT /projects/{id} that only the project's PM / Hybrid PM, an Estimation
# Manager or an Admin may change. Status, workflow, skipped stages, due date, composition (sent by plan
# approval), PM / Hybrid PM (edit_assignee permission) and priority keep their own rules.
_PROJECT_INFO_FIELDS = {
    "project_title", "author_name", "sample_chapter", "xml_standard", "manuscript_pages", "chapter_count",
    "client_project_manager", "copyediting_level", "category", "edition", "color", "trim_size", "copyright_year",
    "estimated_pages", "actual_pages", "division_code", "customer_contact", "sales_person", "isbn_no", "eisbn_no",
    "billing_location", "billing_type", "project_type", "alt_text", "accessibility",
}


def _info_value(project, field: str):
    if field == "sample_chapter":
        fd = project.file_details if isinstance(project.file_details, dict) else {}
        return fd.get("sample_chapter")
    return getattr(project, field, None)


def _art_row_label(part: str | None, no: str | None) -> tuple[str, str]:
    """(label, title) for an art row (see app/services/art_labels.py); a bad row is a 422."""
    from app.services import art_labels as _al
    try:
        return _al.art_label(part, no)
    except _al.ArtLabelError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


class ArtPlanRow(BaseModel):
    part: str = "CH"        # CH | Book | FM | BM | App | PT  (see app/services/art_labels.py)
    no: str | None = None   # chapter / part number, or the appendix letter; CH 00 = "Book 00 - Art"
    art: int | None = None  # planned art count (tat_counts.counts.art_planned)
    path: str | None = None  # where this chapter's art files are (shown with Copy on the chapter)


class ApplyWorkflowsRequest(BaseModel):
    tracks: dict[str, str | None] = {}
    skipped_stages: dict[str, list[str]] = {}
    # Art chapters the PM planned (chapter no + art count). None = old behaviour: one per manuscript chapter.
    art_rows: list[ArtPlanRow] | None = None
    design_title: str | None = None


@router.post("/projects/{project_id}/apply-workflows", response_model=schemas_v2.ProjectSummary)
def api_v2_apply_workflows(
    project_id: int,
    payload: ApplyWorkflowsRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Apply Design/Manuscript/Art workflows & skipped_stages on an MA-first project before plan approval."""
    from datetime import datetime as _dt, timezone as _tz
    from app.domains.workflow import stage_service as _ss
    from app.domains.workflow.models import ChapterInfo, StageDetail, WorkflowMaster

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    from app.domains.workflow import access as _access
    _access.ensure_not_estimation(viewer, "plan the project")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    # Art rows: "Ch NN - Art" / "Book 00 - Art" → (title, planned art count, path). Validated before anything is saved.
    art_plan: dict[str, tuple[str, int | None, str | None]] = {}
    if payload.art_rows is not None and (payload.tracks.get("art") or "").strip():
        for r in payload.art_rows:
            label, title = _art_row_label(r.part, r.no)
            if r.art is not None and r.art < 0:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"Art count for {label} can't be negative.")
            if label in art_plan:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"{label} is listed twice in Art.")
            path = None if r.path is None else (r.path.strip()[:1000] or "")
            art_plan[label] = (title, r.art, path)
        if not art_plan:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Add at least one art chapter, or turn the Art track off.")

    fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
    has_batches = any(isinstance(b, dict) and b.get("kind") in ("chapter", "art") for b in (fd.get("batches") or []))
    all_sds = db.query(StageDetail).filter(StageDetail.project == project.project_code).all()
    non_intake_sds = [
        sd for sd in all_sds
        if _ss.chapter_track(sd.chapters) not in ("intake", "sample")  # samples run on their own, before the plan
    ]
    # Samples first, live chapters later: approving the samples makes the project Active, but Step A stays open
    # for the live chapters until manuscript / art / design work is planned.
    samples_planned = any(_ss.chapter_track(sd.chapters) == "sample" for sd in all_sds)
    status_locked = (project.status or "").strip().lower() not in ("planning", "") and not samples_planned
    if status_locked or has_batches or non_intake_sds:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Workflows cannot be changed after the plan has been approved.",
        )

    clean_tracks: dict[str, str] = {}
    for k in ("design", "cover", "manuscript", "art", "sample"):
        v = (payload.tracks.get(k) or "").strip()
        if v:
            clean_tracks[k] = v
    if not clean_tracks:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Choose at least one track workflow.")

    # Samples come in through MA like chapters (Type = Sample); the PM must choose their workflow here.
    from app.domains.workflow import samples as _samples
    proj_labels = [c for (c,) in db.query(ChapterInfo.chapters).filter(ChapterInfo.project == project.project_code).all()]
    has_samples = any(_ss.chapter_track(c) == "sample" for c in proj_labels)
    has_ms = any(_ss.chapter_track(c) == "manuscript" for c in proj_labels)
    sample_wf = clean_tracks.get("sample")  # optional: samples without one stay unplanned until it is chosen
    if sample_wf:
        _samples.check_sample_workflow(db, project, sample_wf)

    ms_wf = clean_tracks.get("manuscript")
    if not ms_wf and (has_ms or not has_samples):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Manuscript track workflow is required.",
        )

    div_key = (project.division_code or "").strip().lower()
    for tkey, wf_name in clean_tracks.items():
        wf_rows = db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == wf_name).all()
        if not wf_rows:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unknown workflow {wf_name!r} for {tkey} track.",
            )
        mapped_divs = {
            str(d).strip().lower()
            for r in wf_rows
            for d in (getattr(r, "division_codes", None) or [])
            if d and str(d).strip()
        }
        if div_key and mapped_divs and div_key not in mapped_divs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Workflow {wf_name!r} is not mapped to client division {project.division_code!r}.",
            )

    clean_skipped: dict[str, list[str]] = {}
    for k in ("design", "cover", "manuscript", "art", "sample"):
        items = [str(s).strip() for s in (payload.skipped_stages.get(k) or []) if s and str(s).strip()]
        if k in ("manuscript", "art", "sample") and "Manuscript Analysis" not in items:
            items.append("Manuscript Analysis")
        if items:
            clean_skipped[k] = items
    # Stages run before the workflow (CE assessment, Art Analysis): their workflow copies are skipped, like MA
    from app.services import parallel_stages as _par
    clean_skipped = _par.add_skipped(db, project, clean_skipped)

    if ms_wf:
        project.workflow_name = ms_wf
    old_tw = fd.get("track_workflows") if isinstance(fd.get("track_workflows"), dict) else {}
    fd["track_workflows"] = {**({"sample": old_tw["sample"]} if old_tw.get("sample") else {}), **clean_tracks}
    fd["skipped_stages"] = clean_skipped

    now_iso = _dt.now(_tz.utc).isoformat()
    actor_name = getattr(viewer, "username", "system")
    hist = list(fd.get("skipped_stages_history") or [])
    hist.append({
        "skipped_stages": clean_skipped,
        "track_workflows": clean_tracks,
        "changed_by": actor_name,
        "reason": "Applied workflows on Planning page",
        "timestamp": now_iso,
    })
    fd["skipped_stages_history"] = hist

    wf_hist = list(fd.get("workflow_history") or [])
    wf_hist.append({
        "tracks": clean_tracks,
        "changed_by": actor_name,
        "timestamp": now_iso,
    })
    fd["workflow_history"] = wf_hist

    project.file_details = fd
    flag_modified(project, "file_details")
    db.flush()

    client_folder = project.client_name or "unknown"
    project_code = project.project_code or project.code

    # Design pseudo-chapter: create if design track enabled & move waiting Design files from Inputs
    design_wf = clean_tracks.get("design")
    design_ci = db.query(ChapterInfo).filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "Design").first()
    if design_wf:
        wf_name, start_stage = resolve_track_workflow(db, project, "Design")
        if not design_ci:
            design_ci = ChapterInfo(
                client=project.division_code or "",
                project=project_code,
                chapters="Design",
                chapter_title="Design",
                workflow=wf_name,
                status="In-progress",
                stage_level=1,
                stage_name=start_stage,
                priority=getattr(project, "priority", None) or "Normal",
                project_manager_name=getattr(project, "project_manager", None),
            )
            db.add(design_ci)
            db.flush()
        else:
            design_ci.workflow = wf_name
            design_ci.stage_name = start_stage
        if (payload.design_title or "").strip():
            design_ci.chapter_title = payload.design_title.strip()[:200]

        # Copy any category="Design" files from Inputs into Design (keep original copy inside Project Input)
        inputs_ids = [
            c.id for c in db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all()
            if _ss.chapter_track(c.chapters) == "intake"
        ]
        if inputs_ids:
            waiting_design = db.query(models.File).filter(
                models.File.project_id == project.id,
                models.File.chapter_id.in_(inputs_ids),
                models.File.category == "Design",
            ).all()
            for df in waiting_design:
                dest_dir = os.path.join(file_service.UPLOAD_DIR, client_folder, project_code, "Design", "InDesign")
                os.makedirs(dest_dir, exist_ok=True)
                dest_path = os.path.join(dest_dir, df.filename)
                if df.path and os.path.exists(df.path) and os.path.abspath(df.path) != os.path.abspath(dest_path):
                    shutil.copy2(df.path, dest_path)
                existing_design_file = (
                    db.query(models.File)
                    .filter(
                        models.File.project_id == project.id,
                        models.File.chapter_id == design_ci.id,
                        models.File.filename == df.filename,
                    )
                    .first()
                )
                if not existing_design_file:
                    db.add(models.File(
                        project_id=project.id,
                        chapter_id=design_ci.id,
                        filename=df.filename,
                        file_type=df.file_type or "indd",
                        category="Design",
                        path=dest_path,
                        version=1,
                        is_original=False,
                        folder_id=None,
                        uploaded_at=now_ist_naive(),
                        uploaded_by_id=viewer.id,
                    ))
                else:
                    existing_design_file.path = dest_path
    elif design_ci:
        has_files = db.query(models.File.id).filter(models.File.chapter_id == design_ci.id).first() is not None
        if not has_files:
            db.delete(design_ci)

    # Cover chapter: like Design — created when a Cover workflow is chosen; cover files waiting in Project Input
    # (MA Type = Cover) are copied into Cover/Input (the original stays in Project Input).
    if clean_tracks.get("cover"):
        from app.services import cover_track as _cover
        _cover.ensure_cover_chapter(db, project, viewer_id=viewer.id)
    else:
        cover_ci = db.query(ChapterInfo).filter(ChapterInfo.project == project_code, ChapterInfo.chapters == "Cover").first()
        if cover_ci and db.query(models.File.id).filter(models.File.chapter_id == cover_ci.id).first() is None:
            db.delete(cover_ci)

    # Art track: update existing Art chapters and ensure Ch NN - Art exist if art workflow chosen
    art_wf = clean_tracks.get("art")
    all_chapters = db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all()
    if art_wf and art_plan:
        # The PM's Art rows: exactly these art chapters, each with its planned art count (drives the Art TATs).
        wf_a, st_a = resolve_track_workflow(db, project, "Ch 01 - Art")
        by_label = {c.chapters: c for c in all_chapters if _ss.chapter_track(c.chapters) == "art"}
        for label, (title, art_n, path) in art_plan.items():
            ci = by_label.get(label)
            if ci is None:
                ci = ChapterInfo(
                    client=project.division_code or "",
                    project=project_code,
                    chapters=label,
                    chapter_title=title,
                    workflow=wf_a,
                    status="Received",
                    complexity_level=getattr(project, "composition", None) or "Medium",
                    stage_level=1,
                    stage_name=st_a,
                    published_status="Draft",
                    priority=getattr(project, "priority", None) or "Normal",
                    project_manager_name=getattr(project, "project_manager", None),
                )
                db.add(ci)
            tc = dict(ci.tat_counts or {}) if isinstance(ci.tat_counts, dict) else {}
            counts = dict(tc.get("counts") or {})
            if art_n is None:
                counts.pop("art_planned", None)
            else:
                counts["art_planned"] = int(art_n)
            tc["counts"] = counts
            ci.tat_counts = tc
            flag_modified(ci, "tat_counts")
            if path is not None:  # sent → set or clear; not sent → keep
                ci.input_path = path or None
        # Art chapters the PM removed (nothing planned on them yet; keep any that already hold files).
        for label, ci in by_label.items():
            if label not in art_plan and db.query(models.File.id).filter(models.File.chapter_id == ci.id).first() is None:
                db.delete(ci)
    elif art_wf:
        existing_art_labels = {c.chapters for c in all_chapters if _ss.chapter_track(c.chapters) == "art"}
        if not existing_art_labels:
            wf_a, st_a = resolve_track_workflow(db, project, "Ch 01 - Art")
            for c in all_chapters:
                if c.chapters and c.chapters.isdigit() and int(c.chapters) > 0:
                    art_label = f"Ch {c.chapters.zfill(2)} - Art"
                    if art_label not in existing_art_labels:
                        db.add(ChapterInfo(
                            client=project.division_code or "",
                            project=project_code,
                            chapters=art_label,
                            chapter_title=f"Chapter {c.chapters.zfill(2)} Art",
                            workflow=wf_a,
                            status="Received",
                            complexity_level=getattr(project, "composition", None) or "Medium",
                            stage_level=1,
                            stage_name=st_a,
                            published_status="Draft",
                            priority=getattr(project, "priority", None) or "Normal",
                            project_manager_name=getattr(project, "project_manager", None),
                        ))
                        existing_art_labels.add(art_label)

    # Re-resolve workflow & starting stage for every non-intake chapter
    db.flush()
    planned_labels = {c for (c,) in db.query(StageDetail.chapters).filter(StageDetail.project == project_code).all()}
    for ch in db.query(ChapterInfo).filter(ChapterInfo.project == project_code).all():
        trk = _ss.chapter_track(ch.chapters)
        if trk == "sample":
            # Unplanned samples take the chosen Sample workflow; a sample switched on its Planning row to another
            # sample workflow (or already running) keeps its own.
            if sample_wf and ch.chapters not in planned_labels and (
                    not (ch.workflow or "").strip() or ch.workflow == old_tw.get("sample")):
                first = _samples.chain(db, sample_wf)
                ch.workflow = sample_wf
                ch.stage_name = first[0] if first else ch.stage_name
            continue
        if trk in ("intake", "support"):
            continue
        if trk == "art" and not art_wf:
            continue
        if trk == "design" and not design_wf:
            continue
        if trk == "cover" and not clean_tracks.get("cover"):
            continue
        wf_name, start_stage = resolve_track_workflow(db, project, ch.chapters)
        ch.workflow = wf_name
        ch.stage_name = start_stage

    db.commit()
    db.refresh(project)
    return _serialize_project_summary(project)


class PathArtRow(BaseModel):
    part: str = "CH"     # CH | Book | FM | BM | App | PT  (see app/services/art_labels.py)
    no: str | None = None  # chapter / part number or appendix letter → "Ch NN - Art", "App A - Art", …
    art: int = 0         # planned art count (tat_counts.counts.art_planned)
    path: str            # where this chapter's art is (shown with Copy; the system never reads it)


class ChaptersFromPathRequest(BaseModel):
    track: str                           # "art" | "design" | "cover"
    workflow_name: str | None = None     # used when the track has no workflow yet
    rows: list[PathArtRow] = []          # art
    title: str | None = None             # design item
    path: str | None = None              # design
    note: str | None = None


# ── HOLD: a chapter (files missing) or the whole project (all tracks) ─────────
import datetime as _dt  # noqa: E402  (for the request models below)

class ChapterHoldRequest(BaseModel):
    chapter_ids: list[int]
    reason: str


class HoldResumeRequest(BaseModel):
    resume_date: _dt.date | None = None
    note: str | None = None
    extend_due: bool = False


class ProjectHoldRequest(BaseModel):
    reason: str


def _hold_project_or_404(db: Session, project_id: int, user):
    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return viewer, project


def _can_hold_chapter(db: Session, viewer, project, info) -> bool:
    """Only the project's PM (PM-level) or an Admin can hold / resume a chapter."""
    from app.domains.workflow import access as _access
    return _access.can_send_inputs(db, viewer, project)


def _hold_chapter_or_404(db: Session, project, chapter_id: int):
    from app.domains.workflow.models import ChapterInfo
    info = db.query(ChapterInfo).filter(ChapterInfo.id == chapter_id, ChapterInfo.project == project.project_code).first()
    if not info:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chapter not found in this project.")
    return info


@router.get("/projects/{project_id}/holds")
def api_v2_project_holds(project_id: int, db: Session = Depends(database.get_db),
                         user=Depends(get_current_user_from_cookie)):
    """Open holds (project + chapters) and the hold history of the project."""
    from app.domains.workflow.models import ChapterHold
    from app.services import chapter_hold
    _viewer, project = _hold_project_or_404(db, project_id, user)
    code = project.project_code
    rows = db.query(ChapterHold).filter(ChapterHold.project == code).order_by(ChapterHold.id.desc()).all()
    ph = chapter_hold.open_project_hold(db, code)
    return {
        "project_hold": chapter_hold.serialize(ph) if ph else None,
        "chapter_holds": [chapter_hold.serialize(h) for h in rows if h.scope == "chapter" and h.resolved_at is None],
        "history": [chapter_hold.serialize(h) for h in rows],
    }


@router.post("/projects/{project_id}/chapters/hold")
def api_v2_hold_chapters(project_id: int, payload: ChapterHoldRequest, db: Session = Depends(database.get_db),
                         user=Depends(get_current_user_from_cookie)):
    """Put chapters on hold until the missing items arrive. Planned dates don't change; moves are blocked."""
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not payload.chapter_ids:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose at least one chapter.")
    infos = [_hold_chapter_or_404(db, project, cid) for cid in payload.chapter_ids]
    for info in infos:
        if not _can_hold_chapter(db, viewer, project, info):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail=f"Only the project's PM or an Admin can put {info.chapters} on hold.")
    held = chapter_hold.hold_chapters(db, project.project_code, infos, payload.reason, viewer.username)
    db.commit()
    from app.services import hold_email
    return {"held": [chapter_hold.serialize(h) for h in held],
            "email_drafts": hold_email.drafts(db, project, hold_email.CHAPTER_HOLD, held, actor=viewer.username)}


@router.post("/projects/{project_id}/chapters/{chapter_id}/resume/preview")
def api_v2_resume_chapter_preview(project_id: int, chapter_id: int, payload: HoldResumeRequest,
                                  db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    """New dates for the held chapter's not-completed stages from the resume date. Nothing is saved."""
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    info = _hold_chapter_or_404(db, project, chapter_id)
    if not _can_hold_chapter(db, viewer, project, info):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM or an Admin can resume it.")
    return chapter_hold.resume_chapter_preview(db, project.project_code, info, payload.resume_date)


@router.post("/projects/{project_id}/chapters/{chapter_id}/resume")
def api_v2_resume_chapter(project_id: int, chapter_id: int, payload: HoldResumeRequest,
                          db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    """Resume a held chapter: only its not-completed stages are re-planned from the resume date."""
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    info = _hold_chapter_or_404(db, project, chapter_id)
    if not _can_hold_chapter(db, viewer, project, info):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM or an Admin can resume it.")
    plan = chapter_hold.resume_chapter(db, project.project_code, info, payload.resume_date, payload.note, viewer.username)
    db.commit()
    return plan


@router.post("/projects/{project_id}/hold")
def api_v2_hold_project(project_id: int, payload: ProjectHoldRequest, db: Session = Depends(database.get_db),
                        user=Depends(get_current_user_from_cookie)):
    """Put the whole project (Manuscript, Art and Design) on hold. Dates don't change; moves are blocked."""
    from app.domains.workflow import access as _access
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM can put the project on hold.")
    h = chapter_hold.hold_project(db, project, payload.reason, viewer.username)
    db.commit()
    from app.services import hold_email
    return {"hold": chapter_hold.serialize(h), "status": project.status,
            "email_drafts": hold_email.drafts(db, project, hold_email.PROJECT_HOLD, [h], actor=viewer.username)}


@router.post("/projects/{project_id}/resume/preview")
def api_v2_resume_project_preview(project_id: int, payload: HoldResumeRequest, db: Session = Depends(database.get_db),
                                  user=Depends(get_current_user_from_cookie)):
    """What resuming the project would do per track. Nothing is saved."""
    from app.domains.workflow import access as _access
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM can resume the project.")
    plan = chapter_hold.resume_project_preview(db, project, payload.resume_date, payload.extend_due)
    plan.pop("rows", None)
    return plan


@router.post("/projects/{project_id}/resume")
def api_v2_resume_project(project_id: int, payload: HoldResumeRequest, db: Session = Depends(database.get_db),
                          user=Depends(get_current_user_from_cookie)):
    """Resume the project: every not-completed stage moves by the held working days."""
    from app.domains.workflow import access as _access
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM can resume the project.")
    plan = chapter_hold.resume_project(db, project, payload.resume_date, payload.extend_due, payload.note, viewer.username)
    db.commit()
    plan.pop("rows", None)
    return {**plan, "status": project.status}


@router.post("/projects/{project_id}/chapters/{chapter_id}/hold/close")
def api_v2_close_chapter_hold(project_id: int, chapter_id: int, payload: HoldResumeRequest,
                              db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    """Resume via the Planning page: the re-plan is already approved there; this closes the hold (no date changes)."""
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    info = _hold_chapter_or_404(db, project, chapter_id)
    if not _can_hold_chapter(db, viewer, project, info):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM or an Admin can resume it.")
    hold = chapter_hold.close_chapter_hold(db, project.project_code, info, payload.resume_date, payload.note, viewer.username)
    db.commit()
    from app.domains.workflow.models import ChapterHold
    from app.services import hold_email
    row = db.get(ChapterHold, hold["id"])
    return {"hold": hold, "status": info.status,
            "email_drafts": hold_email.drafts(db, project, hold_email.CHAPTER_RESUMED, [row], actor=viewer.username)}


@router.post("/projects/{project_id}/hold/close")
def api_v2_close_project_hold(project_id: int, payload: HoldResumeRequest, db: Session = Depends(database.get_db),
                              user=Depends(get_current_user_from_cookie)):
    """Resume via the Planning page: the re-plan is already approved there; this closes the project hold."""
    from app.domains.workflow import access as _access
    from app.services import chapter_hold
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM can resume the project.")
    hold = chapter_hold.close_project_hold(db, project, payload.resume_date, payload.note, viewer.username)
    db.commit()
    from app.domains.workflow.models import ChapterHold
    from app.services import hold_email
    row = db.get(ChapterHold, hold["id"])
    return {"hold": hold, "status": project.status,
            "email_drafts": hold_email.drafts(db, project, hold_email.PROJECT_RESUMED, [row], actor=viewer.username)}


class HoldEmailSendRequest(BaseModel):
    kind: str
    hold_ids: list[int]
    subject: str | None = None
    to: list[str] | None = None
    cc: list[str] | None = None


@router.post("/projects/{project_id}/hold-email/send")
def api_v2_send_hold_email(project_id: int, payload: HoldEmailSendRequest, db: Session = Depends(database.get_db),
                           user=Depends(get_current_user_from_cookie)):
    """Send a hold / resume email the PM approved in the popup (rebuilt from the hold rows)."""
    from app.domains.workflow import access as _access
    from app.services import hold_email
    viewer, project = _hold_project_or_404(db, project_id, user)
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM or an Admin can send this email.")
    return hold_email.send(db, project, payload.kind, payload.hold_ids, subject=payload.subject, to=payload.to,
                           cc=payload.cc, actor=viewer.username)


@router.post("/projects/{project_id}/chapters/from-path")
def api_v2_chapters_from_path(
    project_id: int,
    payload: ChaptersFromPathRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """New Art chapters / a Design item whose files are at a path: created pending planning, the path saved on
    the chapter (input_path / input_note). Never changes an existing chapter's stage or files."""
    from app.domains.workflow import access as _access
    from app.domains.workflow.models import ChapterInfo

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if not _access.can_send_inputs(db, viewer, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project's PM can add chapters.")
    track = (payload.track or "").strip().lower()
    if track not in ("art", "design", "cover"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Track must be art, design or cover.")
    code = project.project_code or project.code
    note = (payload.note or "").strip()[:2000] or None

    def _err(msg: str):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)

    # Validate everything before saving anything.
    art_rows: list[tuple[str, str, int, str]] = []
    if track == "art":
        existing = {c.chapters for c in db.query(ChapterInfo.chapters).filter(ChapterInfo.project == code).all()}
        for r in payload.rows:
            label, title = _art_row_label(r.part, r.no)
            if r.art is None or r.art < 0:
                _err(f"Art count for {label} can't be negative.")
            p = (r.path or "").strip()
            if not p:
                _err(f"Give the path for {label}.")
            if label in existing:
                _err(f"{label} already exists — upload its files on the chapter instead.")
            if any(label == x[0] for x in art_rows):
                _err(f"{label} is listed twice.")
            art_rows.append((label, title, int(r.art), p[:1000]))
        if not art_rows:
            _err("Add at least one Art chapter.")
    else:
        if not (payload.path or "").strip():
            _err(f"Give the path to the {track} files.")

    wf_in = (payload.workflow_name or "").strip()
    if wf_in:
        fd = dict(project.file_details or {}) if isinstance(project.file_details, dict) else {}
        tw = dict(fd.get("track_workflows") or {}) if isinstance(fd.get("track_workflows"), dict) else {}
        if not (tw.get(track) or "").strip():
            tw[track] = wf_in
            fd["track_workflows"] = tw
            project.file_details = fd
            flag_modified(project, "file_details")
            db.flush()

    def _new(label: str, title: str) -> ChapterInfo:
        wf, start = resolve_track_workflow(db, project, label)
        ci = ChapterInfo(
            client=project.division_code or "", project=code, chapters=label, chapter_title=title,
            workflow=wf, status="Received", complexity_level=getattr(project, "composition", None) or "Medium",
            stage_level=1, stage_name=start, published_status="Draft",
            priority=getattr(project, "priority", None) or "Normal",
            project_manager_name=getattr(project, "project_manager", None),
        )
        db.add(ci)
        return ci

    created: list[str] = []
    if track == "art":
        for label, title, art_n, p in art_rows:
            ci = _new(label, title)
            ci.tat_counts = {"counts": {"art_planned": art_n}}
            ci.input_path, ci.input_note = p, note
            created.append(label)
    else:
        title = (payload.title or "").strip()[:200] or None
        label = "Cover" if track == "cover" else "Design"
        ci = db.query(ChapterInfo).filter(ChapterInfo.project == code, ChapterInfo.chapters == label).first()
        if ci is None:
            ci = _new(label, title or label)
            created.append(label)
        elif title:
            ci.chapter_title = title
        ci.input_path = payload.path.strip()[:1000]
        ci.input_note = note
    db.commit()
    return {"track": track, "created": created, "redirect": f"/projects/{project.id}/planning?track={track}"}


@router.post("/projects/{project_id}/intake")
def api_v2_project_intake(
    project_id: int,
    category: str = Form(...),  # "Manuscript" | "Art" | "Design"
    workflow_name: str = Form(...),
    due_date: str = Form(...),
    batch_name: str = Form(...),
    chapter_count: int = Form(...),
    files: list[UploadFile] | None = FastAPIFile(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    from app.domains.workflow.models import ChapterInfo as _ChapterInfo, WorkflowMaster as _WorkflowMaster
    from sqlalchemy import or_ as _or
    from datetime import datetime

    def get_first_stage(wf: str) -> str | None:
        row = db.query(_WorkflowMaster).filter(
            _WorkflowMaster.workflow_name == wf,
            _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
        ).first()
        return row.stage_name if row else None

    # Parse due date
    try:
        cleaned = due_date.replace("Z", "+00:00")
        parsed_due = datetime.fromisoformat(cleaned)
    except ValueError:
        try:
            from datetime import date as _date
            d = _date.fromisoformat(due_date)
            parsed_due = datetime.combine(d, datetime.min.time())
        except ValueError:
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_DUE_DATE",
                message="Due date must be in YYYY-MM-DD or ISO format.",
            )

    first_stage = get_first_stage(workflow_name)
    if not first_stage:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_WORKFLOW",
            message=f"Workflow '{workflow_name}' not found or has no start stage.",
        )

    # Determine starting index for new batch
    existing_chapters = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code).all()
    
    new_chapters = []
    
    if category == "Manuscript":
        nums = []
        for ec in existing_chapters:
            try:
                nums.append(int(ec.chapters))
            except ValueError:
                pass
        start_idx = max(nums) + 1 if nums else 1
        
        for i in range(chapter_count):
            ch_num = f"{start_idx + i:02d}"
            db_ch = _ChapterInfo(
                client=project.division_code or "",
                project=project.code,
                chapters=ch_num,
                chapter_title=f"Chapter {ch_num} Manuscript ({batch_name})",
                workflow=workflow_name,
                status="Received",
                complexity_level=project.composition or "Medium",
                stage_level=1,
                stage_name=first_stage,
                due_date=parsed_due,
                published_status="Draft",
                priority=project.priority or "Normal",
                project_manager_name=project.project_manager,
            )
            db.add(db_ch)
            new_chapters.append(db_ch)
            
    elif category == "Art":
        art_nums = []
        import re
        for ec in existing_chapters:
            m = re.match(r'^Ch\s+(\d+)\s+-\s+Art', ec.chapters)
            if m:
                art_nums.append(int(m.group(1)))
        start_idx = max(art_nums) + 1 if art_nums else 1
        
        for i in range(chapter_count):
            art_ch_num = f"Ch {start_idx + i:02d} - Art"
            db_ch = _ChapterInfo(
                client=project.division_code or "",
                project=project.code,
                chapters=art_ch_num,
                chapter_title=f"Chapter {start_idx + i:02d} Art ({batch_name})",
                workflow=workflow_name,
                status="Received",
                complexity_level=project.composition or "Medium",
                stage_level=1,
                stage_name=first_stage,
                due_date=parsed_due,
                published_status="Draft",
                priority=project.priority or "Normal",
                project_manager_name=project.project_manager,
            )
            db.add(db_ch)
            new_chapters.append(db_ch)
            
    elif category == "Design":
        design_ch = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code, _ChapterInfo.chapters == "Design").first()
        if design_ch:
            design_ch.workflow = workflow_name
            design_ch.stage_name = first_stage
            design_ch.due_date = parsed_due
            new_chapters.append(design_ch)
        else:
            db_ch = _ChapterInfo(
                client=project.division_code or "",
                project=project.code,
                chapters="Design",
                chapter_title="Design",
                workflow=workflow_name,
                status="In-progress",
                stage_level=1,
                stage_name=first_stage,
                due_date=parsed_due,
            )
            db.add(db_ch)
            new_chapters.append(db_ch)

    db.commit()
    
    if files:
        for idx, upload in enumerate(files):
            if not upload.filename:
                continue
            target_ch = new_chapters[idx % len(new_chapters)]
            
            dest_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, target_ch.chapters, category)
            os.makedirs(dest_dir, exist_ok=True)
            
            dest_path = os.path.join(dest_dir, upload.filename)
            with open(dest_path, "wb") as buffer:
                shutil.copyfileobj(upload.file, buffer)
                
            db_file = models.File(
                project_id=project.id,
                chapter_id=target_ch.id,
                filename=upload.filename,
                file_type=upload.filename.split(".")[-1].lower() if "." in upload.filename else "",
                category=category,
                path=dest_path,
                version=1,
            )
            db.add(db_file)
            
        db.commit()

    for c in new_chapters:
        db.refresh(c)
        
    return {
        "status": "success",
        "message": f"Successfully ingested {len(new_chapters)} track items for {category}.",
        "chapters": [_serialize_chapter_summary(c) for c in new_chapters]
    }


@router.delete("/projects/{project_id}", response_model=schemas_v2.ProjectDeleteResponse)
def api_v2_delete_project(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = project_service.delete_project_with_filesystem(
        db,
        project_id=project_id,
        upload_dir=file_service.UPLOAD_DIR,
    )
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    return schemas_v2.ProjectDeleteResponse(
        deleted=schemas_v2.ProjectDeleteInfo(
            project_id=project.id,
            code=project.code,
            db_cleanup=True,
            filesystem_cleanup=True,
        ),
        redirect_to="/dashboard?msg=Book+Deleted",
    )


@router.put("/projects/{project_id}/workflow", response_model=schemas_v2.ProjectWorkflowUpdateResponse)
def api_v2_update_project_workflow(
    project_id: int,
    payload: schemas_v2.ProjectWorkflowUpdateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    if payload.workflow_name is not None:
        db_workflows = {w.workflow_name for w in db.query(models.WorkflowMaster).all()}
        if payload.workflow_name not in db_workflows and payload.workflow_name not in _WORKFLOW_TYPE_IDS:
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_WORKFLOW_TYPE",
                message=f"Unknown workflow type: {payload.workflow_name}",
            )

    # Setting a workflow name
    if payload.workflow_name is not None:
        project.workflow_name = payload.workflow_name

    db.commit()
    db.refresh(project)
    return schemas_v2.ProjectWorkflowUpdateResponse(project=_serialize_project_summary(project))


@router.post("/projects/{project_id}/chapters", response_model=schemas_v2.ChapterCreateResponse)
def api_v2_create_chapter(
    project_id: int,
    payload: schemas_v2.ChapterCreateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    result = chapter_service.create_chapter(
        db,
        project_id=project_id,
        number=payload.number,
        title=payload.title,
        upload_dir=file_service.UPLOAD_DIR,
    )
    if not result["project"]:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    return schemas_v2.ChapterCreateResponse(
        chapter=_serialize_chapter_summary(result["chapter"]),
        redirect_to=f"/projects/{project_id}?msg=Chapter+Created+Successfully",
    )


@router.patch("/projects/{project_id}/chapters/{chapter_id}", response_model=schemas_v2.ChapterRenameResponse)
def api_v2_rename_chapter(
    project_id: int,
    chapter_id: int,
    payload: schemas_v2.ChapterRenameRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    original_chapter = db.query(models.Chapter).filter(models.Chapter.id == chapter_id).first()
    previous_number = original_chapter.number if original_chapter else ""
    result = chapter_service.rename_chapter(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        number=payload.number,
        title=payload.title,
        upload_dir=file_service.UPLOAD_DIR,
    )
    if not result["project"] or not result["chapter"]:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CHAPTER_OR_PROJECT_NOT_FOUND",
            message="Chapter or project not found.",
        )

    return schemas_v2.ChapterRenameResponse(
        chapter=_serialize_chapter_summary(result["chapter"]),
        previous_number=previous_number,
        redirect_to=f"/projects/{project_id}?msg=Chapter+Renamed+Successfully",
    )


@router.delete("/projects/{project_id}/chapters/{chapter_id}", response_model=schemas_v2.ChapterDeleteResponse)
def api_v2_delete_chapter(
    project_id: int,
    chapter_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required to delete chapters.",
        )

    chapter = db.query(models.Chapter).filter(models.Chapter.id == chapter_id).first()
    chapter_number = chapter.number if chapter else ""
    result = chapter_service.delete_chapter_primary(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        upload_dir=file_service.UPLOAD_DIR,
    )
    if not result["project"] or not result["chapter"]:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CHAPTER_OR_PROJECT_NOT_FOUND",
            message="Chapter or project not found.",
        )

    return schemas_v2.ChapterDeleteResponse(
        deleted=schemas_v2.ChapterDeleteInfo(
            project_id=project_id,
            chapter_id=chapter_id,
            chapter_number=chapter_number,
        ),
        redirect_to=f"/projects/{project_id}?msg=Chapter+Deleted+Successfully",
    )


# ─────────────────────────────────────────────────────────────────────────────
# STYLESHEET ENDPOINTS
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/ia-template", response_model=schemas_v2.IATemplateResponse)
def api_v2_ia_template(
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.data.ia_template_rows import IA_TEMPLATE_ROWS
    from app.processing.manuscript_core.rules.ce_rules import IA_ROW_TO_CE
    rows = []
    for element, subtype, pattern, example in IA_TEMPLATE_ROWS:
        ce_rule_no, ce_option = IA_ROW_TO_CE.get((element, pattern), (None, None))
        rows.append(schemas_v2.IATemplateRow(
            element=element, subtype=subtype, pattern=pattern, example=example,
            ce_rule_no=ce_rule_no, ce_option=ce_option,
        ))
    return schemas_v2.IATemplateResponse(rows=rows)


@router.get("/ce-rules", response_model=schemas_v2.CERulesResponse)
def api_v2_ce_rules(
    user=Depends(get_current_user_from_cookie),
):
    """The CE checklist catalog (72 technical-editing rules) for the stylesheet editor."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.processing.manuscript_core.rules.ce_rules import load_catalog
    return schemas_v2.CERulesResponse(rules=[schemas_v2.CERule(**r) for r in load_catalog()])


@router.get("/stylesheets/presets/springer")
def api_v2_get_springer_preset(
    book_type: str = "standard",
    list_style: str = "narrative",
    user=Depends(get_current_user_from_cookie),
):
    """Springer Publishing House Style Sheet (July 2026) preset for a book type
    (standard | pa | demos | qa) and list style (narrative | outline)."""
    from app.processing.manuscript_core.rules.presets.springer import get_springer_preset
    return get_springer_preset(book_type=book_type, list_style=list_style)



@router.get(
    "/projects/{project_id}/stylesheets",
    response_model=schemas_v2.StylesheetsListResponse,
)
def api_v2_list_stylesheets(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
    result = stylesheet_service.get_stylesheets_for_project(db, project_id=project_id)
    serialized = [stylesheet_service._serialize_stylesheet(s, db=db) for s in result["stylesheets"]]
    active = stylesheet_service._serialize_stylesheet(result["active"], db=db) if result["active"] else None
    return schemas_v2.StylesheetsListResponse(
        project_id=project_id,
        stylesheets=serialized,
        active_stylesheet=active,
    )


@router.post(
    "/projects/{project_id}/stylesheets",
    response_model=schemas_v2.StylesheetCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def api_v2_create_stylesheet(
    project_id: int,
    payload: schemas_v2.StylesheetCreateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
    ss = stylesheet_service.create_stylesheet(
        db,
        project_id=project_id,
        name=payload.name,
        description=payload.description,
        selected_ia_rows=payload.selected_ia_rows,
        created_by_id=viewer.id,
        analyzed_file_ids=payload.analyzed_file_ids,
        ce_rules=payload.ce_rules,
        style_profile=payload.style_profile,
    )
    return schemas_v2.StylesheetCreateResponse(
        stylesheet=stylesheet_service._serialize_stylesheet(ss, db=db)
    )


@router.patch(
    "/projects/{project_id}/stylesheets/{stylesheet_id}",
    response_model=schemas_v2.StylesheetUpdateResponse,
)
def api_v2_update_stylesheet(
    project_id: int,
    stylesheet_id: int,
    payload: schemas_v2.StylesheetUpdateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    ss = stylesheet_service.update_stylesheet(
        db,
        stylesheet_id=stylesheet_id,
        project_id=project_id,
        name=payload.name,
        description=payload.description,
        selected_ia_rows=payload.selected_ia_rows,
        analyzed_file_ids=payload.analyzed_file_ids,
        ce_rules=payload.ce_rules,
        style_profile=payload.style_profile,
    )
    if not ss:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="STYLESHEET_NOT_FOUND",
            message="Stylesheet not found.",
        )
    return schemas_v2.StylesheetUpdateResponse(
        stylesheet=stylesheet_service._serialize_stylesheet(ss, db=db)
    )


@router.delete(
    "/projects/{project_id}/stylesheets/{stylesheet_id}",
    response_model=schemas_v2.StylesheetDeleteResponse,
)
def api_v2_delete_stylesheet(
    project_id: int,
    stylesheet_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    deleted = stylesheet_service.delete_stylesheet(
        db, stylesheet_id=stylesheet_id, project_id=project_id
    )
    if not deleted:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="STYLESHEET_NOT_FOUND",
            message="Stylesheet not found.",
        )
    return schemas_v2.StylesheetDeleteResponse(deleted_id=stylesheet_id)


@router.post(
    "/projects/{project_id}/stylesheets/{stylesheet_id}/activate",
    response_model=schemas_v2.StylesheetActivateResponse,
)
def api_v2_activate_stylesheet(
    project_id: int,
    stylesheet_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    result = stylesheet_service.activate_stylesheet(
        db, stylesheet_id=stylesheet_id, project_id=project_id
    )
    if not result:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="STYLESHEET_NOT_FOUND",
            message="Stylesheet not found.",
        )
    return schemas_v2.StylesheetActivateResponse(**result)


@router.post(
    "/projects/{project_id}/analyze-files-for-stylesheet",
    response_model=schemas_v2.AnalyzeFilesForStylesheetResponse,
)
def api_v2_analyze_files_for_stylesheet(
    project_id: int,
    payload: schemas_v2.AnalyzeFilesRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    logger.info(f"Analyze files endpoint called with project_id={project_id}, file_ids={payload.file_ids}")
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    # Validate project exists
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    try:
        _processing_check_permission(viewer, "technical")
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="PERMISSION_DENIED",
            message="Permission denied.",
        )

    # Validate all files belong to the project
    file_ids = payload.file_ids
    if not file_ids:
        return schemas_v2.AnalyzeFilesForStylesheetResponse(
            analyzed_files=[],
            triggered_rules=[],
            total_findings=0,
        )

    files = db.query(models.File).filter(
        models.File.id.in_(file_ids),
        models.File.project_id == project_id,
    ).all()

    if len(files) != len(file_ids):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_IDS",
            message="Some file IDs do not belong to this project.",
        )

    # Run analysis on each file and aggregate findings
    all_findings = []
    analyzed_files = []

    for file_record in files:
        try:
            raw_scan = technical_editor_service.scan_errors(
                db,
                file_id=file_record.id,
                logger=logger,
                technical_editor_cls=TechnicalEditor,
            )
            findings = raw_scan.get("findings", [])
            all_findings.extend(findings)
            analyzed_files.append({"id": file_record.id, "filename": file_record.filename})
        except Exception as e:
            logger.error(f"Failed to analyze file {file_record.id}: {e}")
            continue

    # Aggregate findings by IA rule
    triggered_rules_map = {}  # key: (element, subtype, pattern), value: {count, example_surfaces}

    try:
        from manuscript_core.ia_mapping import RULE_ID_TO_IA
    except ImportError:
        RULE_ID_TO_IA = {}

    for finding in all_findings:
        rule_id = finding.get("rule_id")
        if rule_id and rule_id in RULE_ID_TO_IA:
            ia_row = RULE_ID_TO_IA[rule_id]
            # ia_row should be a tuple (element, subtype, pattern) or similar
            if isinstance(ia_row, (tuple, list)) and len(ia_row) >= 3:
                key = (ia_row[0], ia_row[1], ia_row[2])
                if key not in triggered_rules_map:
                    triggered_rules_map[key] = {"count": 0, "example_surfaces": []}
                triggered_rules_map[key]["count"] += 1
                # Collect up to 3 example surfaces
                surface = finding.get("surface", "")
                if surface and len(triggered_rules_map[key]["example_surfaces"]) < 3:
                    triggered_rules_map[key]["example_surfaces"].append(surface)

    # Convert to list of TriggeredIARule, sorted by count DESC
    from app.processing.manuscript_core.rules.ce_rules import IA_ROW_TO_CE, sno_for_rule_id, by_sno, option_text
    triggered_rules = [
        schemas_v2.TriggeredIARule(
            element=key[0],
            subtype=key[1],
            pattern=key[2],
            count=data["count"],
            example_surfaces=data["example_surfaces"],
            ce_rule_no=IA_ROW_TO_CE.get((key[0], key[2]), (None, None))[0],
            ce_option=IA_ROW_TO_CE.get((key[0], key[2]), (None, None))[1],
        )
        for key, data in triggered_rules_map.items()
    ]
    triggered_rules.sort(key=lambda x: x.count, reverse=True)

    # Build triggered_ce_rules with dominant options, occurrence counts and conflict detection (Phase C4)
    catalog = by_sno()
    ce_rule_findings: dict[int, list[dict]] = {}
    for f in all_findings:
        sno = f.get("ce_rule_no") or sno_for_rule_id(f.get("rule_id", ""))
        if sno:
            ce_rule_findings.setdefault(sno, []).append(f)

    triggered_ce_rules = []
    for sno, findings_list in ce_rule_findings.items():
        rule_meta = catalog.get(sno, {})
        rule_name = rule_meta.get("name", f"Rule {sno}")
        forms = rule_meta.get("forms") or []
        num_options = max(3, len(forms), len(rule_meta.get("options") or []))

        option_counts: dict[int, int] = {i: 0 for i in range(1, num_options + 1)}
        option_examples: dict[int, list[str]] = {i: [] for i in range(1, num_options + 1)}

        for f in findings_list:
            surf = f.get("surface", "")
            opt_repls = f.get("option_replacements") or {}
            matched_option = None
            for opt_idx in range(1, num_options + 1):
                rep = opt_repls.get(str(opt_idx))
                if rep is None or rep == surf:
                    matched_option = opt_idx
                    break
            if matched_option is None:
                matched_option = f.get("ce_option") or 1
            if matched_option in option_counts:
                option_counts[matched_option] += 1
                if surf and surf not in option_examples[matched_option] and len(option_examples[matched_option]) < 5:
                    option_examples[matched_option].append(surf)

        dominant_opt = max(option_counts.items(), key=lambda t: t[1])[0]
        active_options_count = sum(1 for c in option_counts.values() if c > 0)
        has_conflict = active_options_count > 1

        options_models = []
        for opt_idx in range(1, num_options + 1):
            lbl = option_text(sno, opt_idx) or f"Option {opt_idx}"
            options_models.append(schemas_v2.TriggeredCERuleOption(
                option=opt_idx,
                label=lbl,
                count=option_counts[opt_idx],
                examples=option_examples[opt_idx],
            ))

        triggered_ce_rules.append(schemas_v2.TriggeredCERule(
            sno=sno,
            name=rule_name,
            group=rule_meta.get("group", ""),
            dominant_option=dominant_opt,
            conflict=has_conflict,
            options=options_models,
        ))

    triggered_ce_rules.sort(key=lambda r: sum(o.count for o in r.options), reverse=True)

    return schemas_v2.AnalyzeFilesForStylesheetResponse(
        analyzed_files=analyzed_files,
        triggered_rules=triggered_rules,
        triggered_ce_rules=triggered_ce_rules,
        total_findings=len(all_findings),
    )



def _serve_docx_finalized(path: str, filename: str, media_type: str, inline: bool = False) -> FileResponse:
    """Serve `path` after stripping editor round-trip artefacts.

    For DOCX files, copies to a temp location and runs
    `finalize_docx_for_export` (strips `r_bm_*/p_bm_*/cell_bm_*/tbl_bm_*/fnpara_bm_*/enpara_bm_*`
    tracking bookmarks, renames `REF{N}` → `ref_{N}`, dedupes duplicate AQ
    comments). If the file needs no changes the finalizer is idempotent and
    the temp copy is streamed unchanged. For non-DOCX files the original path
    is returned directly.
    """
    if not os.path.isabs(path) or not os.path.exists(path):
        from app.domains.processing.service import resolve_physical_file_path
        from app.services.file_service import UPLOAD_DIR
        path = resolve_physical_file_path(path, UPLOAD_DIR)

    from app.utils.downloads import content_disposition

    if not filename.lower().endswith(".docx"):
        disp = "inline" if (inline or filename.lower().endswith((".html", ".htm", ".pdf"))) else "attachment"
        # Always send the real name (also for inline) so "Save as" never falls back to "download".
        return FileResponse(
            path=path,
            media_type=media_type,
            headers={"Content-Disposition": content_disposition(filename, inline=disp == "inline")},
        )

    from starlette.background import BackgroundTask
    from app.processing.citation_link_finalizer import finalize_docx_for_export

    fd, tmp_path = tempfile.mkstemp(suffix=".docx", prefix="download_finalized_")
    os.close(fd)
    shutil.copyfile(path, tmp_path)
    try:
        finalize_docx_for_export(tmp_path)
    except Exception as exc:
        logger.warning(
            "finalize_docx_for_export failed for %s (%s); serving unfinalized copy",
            filename, exc,
        )

    def _cleanup():
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return FileResponse(
        path=tmp_path,
        media_type=media_type,
        background=BackgroundTask(_cleanup),
        headers={"Content-Disposition": content_disposition(filename, inline=inline)},
    )


def _serve_indesign_package(db: Session, file_record, physical_path: str):
    """Zip an INDD as an InDesign package: ``{name}.indd`` + ``Links/`` built on the
    fly from the chapter's Art folder (+ project common art). Nothing is stored."""
    from starlette.background import BackgroundTask
    from app.services.file_service import UPLOAD_DIR, pack_chapter_art
    from app.utils.downloads import content_disposition

    project = db.query(models.Project).filter(models.Project.id == file_record.project_id).first()
    chapter = (
        db.query(models.ChapterInfo).filter(models.ChapterInfo.id == file_record.chapter_id).first()
        if file_record.chapter_id else None
    )
    stem = os.path.splitext(file_record.filename)[0]
    fd, tmp_zip = tempfile.mkstemp(suffix=".zip", prefix="indd_package_")
    os.close(fd)
    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(physical_path, file_record.filename)
        if project and chapter:
            project_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code)
            chapter_dir = os.path.join(project_dir, chapter.chapters)
            indd_dir = os.path.dirname(physical_path)
            pack_chapter_art(
                zf, project_dir, chapter_dir, chapter.chapters, db, project.id,
                prefix="Links", written={file_record.filename},
                fallback_dirs=[os.path.join(indd_dir, "Links"), os.path.join(indd_dir, "artfile")],
                logger=logger,
            )

    def _cleanup():
        try:
            os.unlink(tmp_zip)
        except OSError:
            pass

    return FileResponse(
        path=tmp_zip,
        media_type="application/zip",
        background=BackgroundTask(_cleanup),
        headers={"Content-Disposition": content_disposition(f"{stem}_package.zip")},
    )


@router.get("/files/{file_id}/download")
def api_v2_download_file(
    file_id: int,
    inline: bool = Query(False),
    package: bool = Query(False),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = file_service.get_file_for_download(db, file_id=file_id)
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    import mimetypes
    mime, _ = mimetypes.guess_type(file_record.filename)
    physical_path = getattr(file_record, "physical_path", None)
    if not physical_path or not os.path.exists(physical_path):
        from app.domains.processing.service import resolve_physical_file_path
        from app.services.file_service import UPLOAD_DIR
        physical_path = resolve_physical_file_path(file_record.path, UPLOAD_DIR)

    if package and file_record.filename.lower().endswith(".indd") and physical_path and os.path.exists(physical_path):
        return _serve_indesign_package(db, file_record, physical_path)

    return _serve_docx_finalized(
        path=physical_path,
        filename=file_record.filename,
        media_type=mime or "application/octet-stream",
        inline=inline,
    )


@router.get("/files/{file_id}/preview")
def api_v2_file_preview(
    file_id: int,
    fmt: str = Query("png", pattern="^(png|jpg)$"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Return a browser-safe raster preview of an image file.

    For PNG/JPG/GIF/WEBP/BMP sources this is essentially a downscaled
    re-encode; for TIFF and EPS it's the only way to display the image in a
    browser at all. Results are cached under runtime/previews/ keyed by the
    source's mtime, so an in-place save invalidates automatically.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = file_service.get_file_for_download(db, file_id=file_id)
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    physical_path = getattr(file_record, "physical_path", None)
    if not physical_path or not os.path.exists(physical_path):
        from app.domains.processing.service import resolve_physical_file_path
        from app.services.file_service import UPLOAD_DIR
        physical_path = resolve_physical_file_path(file_record.path, UPLOAD_DIR)

    try:
        preview_path = image_preview_service.get_or_build_preview(
            physical_path, file_id=file_id, fmt=fmt  # type: ignore[arg-type]
        )
    except FileNotFoundError:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_MISSING_ON_DISK",
            message="File is registered but missing on disk.",
        )
    except RuntimeError as exc:
        logger.warning(f"Preview build failed for file {file_id}: {exc}")
        return _error_response(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="PREVIEW_UNAVAILABLE",
            message=str(exc),
        )

    return FileResponse(
        path=str(preview_path),
        media_type=image_preview_service.preview_mime(fmt),  # type: ignore[arg-type]
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/files/{file_id}/metadata")
def api_v2_file_metadata(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Return organized image metadata (file info, EXIF, ICC, TIFF, Photoshop)
    for the Image Editor's Metadata panel.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = file_service.get_file_for_download(db, file_id=file_id)
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    physical_path = getattr(file_record, "physical_path", None)
    if not physical_path or not os.path.exists(physical_path):
        from app.domains.processing.service import resolve_physical_file_path
        from app.services.file_service import UPLOAD_DIR
        physical_path = resolve_physical_file_path(file_record.path, UPLOAD_DIR)

    from app.domains.files import image_metadata_service
    try:
        data = image_metadata_service.extract_metadata(
            physical_path, filename=file_record.filename
        )
    except FileNotFoundError:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_MISSING_ON_DISK",
            message="File is registered but missing on disk.",
        )

    return {
        "file": {
            "id": file_record.id,
            "filename": file_record.filename,
        },
        **data,
    }


@router.post("/files/{file_id}/convert")
def api_v2_file_convert(
    file_id: int,
    payload: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Convert an image to a different format (EPS/TIFF ↔ PNG/JPG/EPS).

    Body:
      {
        "target_format": "png" | "jpg" | "tif" | "eps",
        "mode":          "copy" | "in_place"    (default "copy")
      }
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    target_format = str(payload.get("target_format", "")).lower()
    mode = str(payload.get("mode", "copy")).lower()
    if mode not in ("copy", "in_place"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_MODE",
            message="mode must be 'copy' or 'in_place'.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    try:
        result = image_convert_service.convert_image(
            db,
            file_record=file_record,
            target_format=target_format,  # type: ignore[arg-type]
            mode=mode,  # type: ignore[arg-type]
            uploaded_by_id=viewer.id,
        )
    except ValueError as exc:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="UNSUPPORTED_FORMAT",
            message=str(exc),
        )
    except FileNotFoundError:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_MISSING_ON_DISK",
            message="File is registered but missing on disk.",
        )
    except RuntimeError as exc:
        logger.warning(f"Convert failed for file {file_id}: {exc}")
        return _error_response(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="CONVERT_FAILED",
            message=str(exc),
        )

    return {
        "status": "ok",
        "mode": mode,
        "file": {
            "id": result.id,
            "project_id": result.project_id,
            "chapter_id": result.chapter_id,
            "filename": result.filename,
            "file_type": result.file_type,
            "category": result.category,
            "version": result.version,
        },
    }


@router.post("/files/{file_id}/edit-save")
async def api_v2_edit_save_file(
    file_id: int,
    file: UploadFile = FastAPIFile(...),
    dpi: Optional[int] = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Save an edited image back to disk with optional DPI metadata.

    Called by the Image Review & Editor when a user hits Save. The frontend
    bakes crop / rotate / resize into the uploaded PNG or JPEG via canvas
    (canvas can't emit DPI metadata itself, nor can it produce TIFF/WebP/etc.).
    Pillow re-encodes the incoming bytes into the original file's format so a
    TIFF upload stays TIFF, a WebP stays WebP, etc. If `dpi` is provided the
    resulting file's pHYs/JFIF/EXIF density header is updated to match.
    Behaviour otherwise mirrors the upload endpoint: the previous version is
    archived and `file.version` is incremented.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    _ensure_chapter_writable(db, viewer, file_id=file_id)

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )
    from app.domains.files import lock_service as _lock_service
    _lock_service.assert_can_modify(db, file_record, viewer)

    raw = await file.read()
    if not raw:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="EMPTY_UPLOAD",
            message="Uploaded image is empty.",
        )

    # Guard against runaway sizes; 100 MP is the same cap used elsewhere.
    from io import BytesIO
    from PIL import Image, UnidentifiedImageError

    try:
        img = Image.open(BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        return _error_response(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            code="DECODE_FAILED",
            message=f"Could not decode uploaded image: {exc}",
        )

    if img.width * img.height > 100_000_000:
        return _error_response(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            code="IMAGE_TOO_LARGE",
            message=f"Edited image is too large ({img.width}×{img.height}); limit is 100 MP.",
        )

    # Preserve the ORIGINAL file's format: TIFF stays TIFF, EPS stays EPS, etc.
    # Ghostscript is required at runtime to read the EPS source; Pillow's
    # Level-2 EPS encoder handles the write side.
    import os
    from app.domains.files import version_service
    from app.utils.timezone import now_ist_naive

    FORMAT_MAP = {
        "png":  "PNG",
        "jpg":  "JPEG",
        "jpeg": "JPEG",
        "gif":  "GIF",
        "webp": "WEBP",
        "bmp":  "BMP",
        "tif":  "TIFF",
        "tiff": "TIFF",
        "eps":  "EPS",
    }

    orig_name = file_record.filename
    orig_ext = orig_name.rsplit(".", 1)[-1].lower() if "." in orig_name else ""
    pil_format = FORMAT_MAP.get(orig_ext)

    # EPS is vector; a canvas-edited round-trip is inherently raster. Pillow's
    # Level-2 EPS encoder would produce a raster-wrapped-in-EPS that pretends
    # to still be vector. Instead, always write a `-edited.png` sibling and
    # leave the original EPS untouched.
    if orig_ext == "eps" or pil_format is None:
        stem = orig_name.rsplit(".", 1)[0] if "." in orig_name else orig_name
        target_filename = f"{stem}-edited.png"
        target_ext = "png"
        pil_format = "PNG"
    else:
        target_filename = orig_name
        target_ext = "jpg" if orig_ext == "jpeg" else orig_ext

    base_path = os.path.dirname(file_record.path)
    target_path = os.path.join(base_path, target_filename)

    save_kwargs: dict = {}
    if dpi is not None and dpi > 0:
        save_kwargs["dpi"] = (int(dpi), int(dpi))

    # Per-format mode conversion & encoder options. JPEG/BMP/EPS need RGB (no
    # alpha); GIF needs a palette; PNG/WEBP/TIFF accept RGBA natively.
    if pil_format in ("JPEG", "BMP", "EPS"):
        if img.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        if pil_format == "JPEG":
            save_kwargs["quality"] = 92
            save_kwargs["optimize"] = True
    elif pil_format == "PNG":
        if img.mode == "P":
            img = img.convert("RGBA")
        save_kwargs["optimize"] = True
    elif pil_format == "WEBP":
        save_kwargs["quality"] = 92
    elif pil_format == "GIF":
        if img.mode not in ("P", "L", "1"):
            img = img.convert("P", palette=Image.ADAPTIVE)
    elif pil_format == "TIFF":
        # LZW is lossless and widely supported by print/prepress toolchains.
        save_kwargs["compression"] = "tiff_lzw"

    # Archive the current version only when we're about to overwrite it.
    # Sibling writes (EPS→-edited.png, or any unknown-format fallback) leave
    # the original file record intact, so archiving would just create noise.
    if target_path == file_record.path and os.path.exists(file_record.path):
        try:
            version_service.archive_existing_file(
                db,
                existing_file=file_record,
                base_path=base_path,
                uploaded_by_id=viewer.id,
            )
        except Exception as e:
            logger.error(f"Failed to archive existing file {file_id}: {e}")
            return _error_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="ARCHIVE_FAILED",
                message=f"Could not archive the previous version: {e}",
            )

    tmp_path = target_path + ".tmp"
    try:
        img.save(tmp_path, format=pil_format, **save_kwargs)
        os.replace(tmp_path, target_path)
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        logger.error(f"Failed to write edited image {target_path}: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="WRITE_FAILED",
            message=f"Could not save edited image: {e}",
        )

    # If we changed the on-disk filename (TIFF/EPS → PNG-edited copy) leave the
    # original file record intact and create a new one so both live side by
    # side. For same-filename overwrites, bump the existing record.
    if target_path == file_record.path:
        file_record.version = (file_record.version or 0) + 1
        file_record.uploaded_at = now_ist_naive()
        file_record.uploaded_by_id = viewer.id
        db.commit()
        db.refresh(file_record)
        result = file_record
    else:
        result = models.File(
            project_id=file_record.project_id,
            chapter_id=file_record.chapter_id,
            filename=target_filename,
            path=target_path,
            file_type=target_ext,
            category=file_record.category,
            version=1,
            uploaded_at=now_ist_naive(),
            # Fallback path for formats Pillow can't encode (e.g. EPS): we
            # write a `-edited.png` sibling. It's derived, not an upload —
            # and it nests under the source EPS via source_file_id so the
            # file list groups the edit under the original.
            is_original=False,
            source_file_id=file_record.id,
        )
        db.add(result)
        db.commit()
        db.refresh(result)

    return {
        "status": "ok",
        "dpi_applied": dpi if dpi else None,
        "file": {
            "id": result.id,
            "project_id": result.project_id,
            "chapter_id": result.chapter_id,
            "filename": result.filename,
            "file_type": result.file_type,
            "category": result.category,
            "version": result.version,
        },
    }


@router.post("/files/{file_id}/replace")
async def api_v2_replace_file(
    file_id: int,
    file: UploadFile = FastAPIFile(...),
    reason: str = Form(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Replace a file's bytes with a fresh upload, recording the audit reason.

    Called by the Image Review & Editor's Replace dialog. The dialog requires
    a non-empty reason before enabling the button, and this endpoint enforces
    the same rule server-side so a malformed client can't skip the audit.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    reason_clean = (reason or "").strip()
    if len(reason_clean) < 3:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="REASON_REQUIRED",
            message="A replacement reason of at least 3 characters is required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )
    from app.services import art_input as _art_input
    if _art_input.is_input(file_record.category):
        _art_input.ensure_can_write(db, viewer, file_record.project_id)
    from app.domains.files import lock_service
    lock_service.assert_can_modify(db, file_record, viewer)

    raw = await file.read()
    if not raw:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="EMPTY_UPLOAD",
            message="Uploaded replacement is empty.",
        )

    base_path = os.path.dirname(file_record.path)
    # Archive the current version with the audit reason attached before
    # overwriting the on-disk file.
    if os.path.exists(file_record.path):
        try:
            version_service.archive_existing_file(
                db,
                existing_file=file_record,
                base_path=base_path,
                uploaded_by_id=viewer.id,
                reason=reason_clean,
            )
        except Exception as e:
            logger.error(f"Failed to archive file {file_id} during replace: {e}")
            return _error_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="ARCHIVE_FAILED",
                message=f"Could not archive the previous version: {e}",
            )

    # Write the new bytes atomically. Preserves the original filename +
    # extension so downstream references stay valid; if the user uploads a
    # different-format image, they should use the Convert action instead.
    tmp_path = file_record.path + ".tmp"
    try:
        with open(tmp_path, "wb") as f:
            f.write(raw)
        os.replace(tmp_path, file_record.path)
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        logger.error(f"Failed to write replacement bytes for {file_id}: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="WRITE_FAILED",
            message=f"Could not write the replacement file: {e}",
        )

    file_record.version = (file_record.version or 0) + 1
    file_record.uploaded_at = now_ist_naive()
    lock_service.record_new_version(db, file_record, viewer)
    db.commit()
    db.refresh(file_record)

    return {
        "status": "ok",
        "reason": reason_clean,
        "file": {
            "id": file_record.id,
            "project_id": file_record.project_id,
            "chapter_id": file_record.chapter_id,
            "filename": file_record.filename,
            "file_type": file_record.file_type,
            "category": file_record.category,
            "version": file_record.version,
        },
    }


@router.post("/projects/{project_id}/images/export")
def api_v2_export_project_images(
    project_id: int,
    payload: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Bundle selected images into a ZIP for the Export Selected action.

    Body: {"file_ids": [int, ...]}. All ids must belong to the given project;
    unauthorized ids are silently dropped rather than leaking existence.
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    ids = payload.get("file_ids") or []
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_IDS",
            message="file_ids must be an array of integers.",
        )
    if not ids:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="NO_SELECTION",
            message="Select at least one image to export.",
        )

    files = (
        db.query(models.File)
        .filter(models.File.project_id == project_id, models.File.id.in_(ids))
        .all()
    )
    if not files:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOTHING_TO_EXPORT",
            message="None of the selected files were found in this project.",
        )

    import io
    import zipfile

    buf = io.BytesIO()
    seen_names: dict[str, int] = {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            if not f.path or not os.path.exists(f.path):
                continue
            # Prefix with chapter number so downloads are organised.
            chapter = db.query(models.Chapter).filter(models.Chapter.id == f.chapter_id).first()
            prefix = f"chapter-{chapter.number}" if chapter and getattr(chapter, "number", None) else "unassigned"
            name = f"{prefix}/{f.filename}"
            # Disambiguate any collisions rather than silently overwriting.
            if name in seen_names:
                seen_names[name] += 1
                stem, dot, ext = name.rpartition(".")
                name = f"{stem}-{seen_names[name]}.{ext}" if dot else f"{name}-{seen_names[name]}"
            else:
                seen_names[name] = 1
            zf.write(f.path, arcname=name)

    buf.seek(0)
    from fastapi.responses import Response
    from app.utils.downloads import bulk_zip_name, content_disposition

    _img_project = db.query(Project).filter(Project.id == project_id).first()
    _img_code = getattr(_img_project, "code", None) if _img_project else None
    zip_name = bulk_zip_name(_img_code or f"project-{project_id}", None, "Images")

    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition(zip_name),
        },
    )


@router.delete("/files/{file_id}", response_model=schemas_v2.FileDeleteResponse)
def api_v2_delete_file(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )
    from app.services import art_input as _art_input
    if _art_input.is_input(file_record.category):
        _art_input.ensure_can_write(db, viewer, file_record.project_id)
    else:
        _ensure_chapter_writable(db, viewer, file_id=file_id)
    from app.domains.files import lock_service
    lock_service.assert_can_modify(db, file_record, viewer)
    if file_record.is_checked_out and file_record.checked_out_by_id == viewer.id:
        lock_service.release(db, file_record, viewer, lock_service.CANCELLED, note="File deleted")

    deleted_info = schemas_v2.FileDeleteInfo(
        file_id=file_record.id,
        filename=file_record.filename,
        category=file_record.category,
        project_id=file_record.project_id,
        chapter_id=file_record.chapter_id,
    )
    redirect_to = (
        f"/projects/{file_record.project_id}/chapter/{file_record.chapter_id}"
        f"?tab={file_record.category}&msg=File+Deleted"
    )
    file_service.delete_file_and_capture_context(db, file_id=file_id)
    return schemas_v2.FileDeleteResponse(deleted=deleted_info, redirect_to=redirect_to)


class FileRenameRequest(BaseModel):
    new_name: str


@router.patch("/files/{file_id}/rename")
def api_v2_rename_file(
    file_id: int,
    payload: FileRenameRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Rename a file and keep its version history: vN is archived under the old name, the renamed file is vN+1.
    Only the stage owner of the chapter's current stage, the project's PM / Hybrid PM, or Admin."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED",
                               message="Authentication required.")
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="FILE_NOT_FOUND", message="File not found.")
    if not file_service.can_rename_file(db, viewer, file_record):
        return _error_response(status_code=status.HTTP_403_FORBIDDEN, code="RENAME_NOT_ALLOWED",
                               message="Only the stage owner, the project's PM or an Admin can rename files.")
    from app.services import art_input as _art_input
    if _art_input.is_input(file_record.category):
        _art_input.ensure_can_write(db, viewer, file_record.project_id)
    chapter = db.get(ChapterInfo, file_record.chapter_id) if file_record.chapter_id else None
    if chapter is not None:
        if (chapter.chapters or "").strip().lower().startswith("inputs") and chapter.stage_name == "Manuscript Analysis":
            return _error_response(status_code=status.HTTP_409_CONFLICT, code="MA_IN_PROGRESS",
                                   message="Project Input files can't be renamed while Manuscript Analysis is running.")
        from app.services import chapter_hold
        chapter_hold.ensure_not_frozen(db, chapter, viewer)
    from app.domains.files import lock_service
    lock_service.assert_can_modify(db, file_record, viewer)
    try:
        renamed = file_service.rename_file(db, file_record=file_record, new_name=payload.new_name, actor=viewer)
    except file_service.RenameError as exc:
        return _error_response(status_code=exc.status_code, code=exc.code, message=exc.message)
    return {"file_id": renamed.id, "filename": renamed.filename, "version": renamed.version,
            "file": _serialize_file_record(renamed, viewer=viewer, db=db)}


@router.post("/files/{file_id}/checkout", response_model=schemas_v2.FileCheckoutResponse)
def api_v2_checkout_file(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    _ensure_chapter_writable(db, viewer, file_id=file_id)

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    result = checkout_service.checkout_file(db, file_record=file_record, actor_user_id=viewer.id)
    if result["status"] == "locked_by_other":
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="LOCKED_BY_OTHER",
            message="File locked by other user.",
            details={"checked_out_by_id": file_record.checked_out_by_id},
        )

    db.refresh(file_record)
    return schemas_v2.FileCheckoutResponse(
        file_id=file_record.id,
        lock=_serialize_lock(file_record, db=db, viewer=viewer),
        redirect_to=_build_chapter_tab_redirect(file_record, "File+Checked+Out"),
    )


@router.delete("/files/{file_id}/checkout", response_model=schemas_v2.FileCheckoutResponse)
def api_v2_cancel_checkout(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    checkout_service.cancel_checkout(db, file_record=file_record, actor_user_id=viewer.id)
    db.refresh(file_record)
    return schemas_v2.FileCheckoutResponse(
        file_id=file_record.id,
        lock=_serialize_lock(file_record, db=db, viewer=viewer),
        redirect_to=_build_chapter_tab_redirect(file_record, "Checkout+Cancelled"),
    )


@router.post(
    "/projects/{project_id}/chapters/{chapter_id}/files/upload",
    response_model=schemas_v2.FileUploadResponse,
)
def api_v2_upload_chapter_files(
    project_id: int,
    chapter_id: int,
    background_tasks: BackgroundTasks,
    category: str = Form(...),
    files: list[UploadFile] = FastAPIFile(...),
    folder_id: int | None = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.services import art_input as _art_input
    if _art_input.is_input(category):
        # Art as received: the PM / a Manager / an Admin own it, whoever holds the chapter's stage.
        _art_input.ensure_can_write(db, viewer, project_id)
    else:
        _ensure_chapter_writable(db, viewer, chapter_id=chapter_id)
    if folder_id is not None:
        # Sub-folder must belong to this chapter and to the category being uploaded into.
        from app.routers.chapter_folders import validate_upload_folder
        validate_upload_folder(db, project_id=project_id, chapter_id=chapter_id, category=category, folder_id=folder_id)

    upload_result = file_service.upload_chapter_files(
        db,
        project_id=project_id,
        chapter_id=chapter_id,
        category=category,
        files=files,
        actor_user_id=viewer.id,
        upload_dir=file_service.UPLOAD_DIR,
        folder_id=folder_id,
    )
    if not upload_result["project"] or not upload_result["chapter"]:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_OR_CHAPTER_NOT_FOUND",
            message="Project or chapter not found.",
        )

    proj_obj = upload_result["project"]
    ch_obj = upload_result["chapter"]
    email_drafts: list[dict] = []
    if (
        category.strip().lower() == "manuscript"
        and upload_result["uploaded"]
        and _is_cgrn_no_schedule_project(proj_obj)
    ):
        ch_info = db.query(ChapterInfo).filter(
            ChapterInfo.project == proj_obj.project_code,
            ChapterInfo.chapters == ch_obj.number,
        ).first()
        if ch_info:
            _, _, wf_used = _ensure_workflow_stage_details_for_chapter(
                db,
                proj_obj,
                ch_info,
                workflow_name=ch_info.workflow or proj_obj.workflow_name,
                actor_username=viewer.username,
            )
            kind = _record_chapter_batch(db, proj_obj, [ch_info.chapters], operator=viewer.username)
            email_drafts = _plan_email_drafts(proj_obj, kind, [ch_info.chapters], operator=viewer.username,
                                              workflow_name=wf_used)

    return schemas_v2.FileUploadResponse(
        uploaded=[_serialize_upload_result(item, viewer=viewer) for item in upload_result["uploaded"]],
        skipped=[schemas_v2.UploadSkippedItem(**item) for item in upload_result["skipped"]],
        redirect_to=(
            f"/projects/{project_id}/chapter/{chapter_id}?tab={category}&msg=Files+Uploaded+Successfully"
        ),
        email_drafts=email_drafts,
    )


@router.post(
    "/projects/{project_id}/chapters/{chapter_id}/generate-figure-pdf",
    response_model=schemas_v2.GenerateFigurePdfResponse,
)
def api_v2_generate_figure_pdf(
    project_id: int,
    chapter_id: int,
    file_id: Optional[int] = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    from app.domains.post_prod.figure_pdf.service import generate_figure_pdf

    try:
        db_file, figures_included, error = generate_figure_pdf(
            db,
            project_id=project_id,
            chapter_id=chapter_id,
            actor_user_id=viewer.id,
            upload_dir=file_service.UPLOAD_DIR,
            source_file_id=file_id,
        )
    except Exception as exc:
        logger.exception("Figure PDF generation failed for chapter %s", chapter_id)
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="FIGURE_PDF_FAILED",
            message=f"Failed to generate Figure PDF: {exc}",
        )

    if error or not db_file:
        return _error_response(
            status_code=(
                status.HTTP_404_NOT_FOUND
                if error and ("not found" in error.lower())
                else status.HTTP_400_BAD_REQUEST
            ),
            code=(
                "FIGURE_PDF_EMPTY"
                if error and ("no figures" in error.lower() or "no images" in error.lower())
                else "FIGURE_PDF_FAILED"
            ),
            message=error or "Failed to generate Figure PDF.",
        )

    return schemas_v2.GenerateFigurePdfResponse(
        file=_serialize_file_record(db_file, viewer=viewer, db=db),
        figures_included=figures_included,
    )


@router.post(
    "/projects/{project_id}/chapters/{chapter_id}/generate-figure-assessment",
    response_model=schemas_v2.GenerateFigureAssessmentResponse,
)
def api_v2_generate_figure_assessment(
    project_id: int,
    chapter_id: int,
    file_id: Optional[int] = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    from app.domains.post_prod.figure_pdf.service import generate_figure_assessment

    try:
        result = generate_figure_assessment(
            db,
            project_id=project_id,
            chapter_id=chapter_id,
            actor_user_id=viewer.id,
            upload_dir=file_service.UPLOAD_DIR,
            source_file_id=file_id,
        )
    except Exception as exc:
        logger.exception("Figure Assessment generation failed for chapter %s", chapter_id)
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="FIGURE_ASSESSMENT_FAILED",
            message=f"Failed to generate Figure Assessment: {exc}",
        )

    if result.error or not result.file:
        message = result.error or "Failed to generate Figure Assessment."
        msg_lower = message.lower()
        return _error_response(
            status_code=(
                status.HTTP_404_NOT_FOUND
                if "not found" in msg_lower
                else status.HTTP_400_BAD_REQUEST
            ),
            code=(
                "FIGURE_ASSESSMENT_EMPTY"
                if (
                    "no figures" in msg_lower
                    or "no images" in msg_lower
                    or "no art assessment source" in msg_lower
                )
                else "FIGURE_ASSESSMENT_FAILED"
            ),
            message=message,
        )

    return schemas_v2.GenerateFigureAssessmentResponse(
        file=_serialize_file_record(result.file, viewer=viewer, db=db),
        figures_included=result.figures_included,
        source=result.source,
        parsed_row_count=result.parsed_row_count,
        unmapped_columns=result.unmapped_columns,
        warnings=result.warnings,
        assessment_id=result.assessment_id,
    )


@router.post(
    "/projects/{project_id}/chapters/{chapter_id}/parse-assessment-excel",
    response_model=schemas_v2.ParseAssessmentExcelResponse,
)
def api_v2_parse_assessment_excel(
    project_id: int,
    chapter_id: int,
    file_id: int = Query(..., description="ID of the uploaded Art Assessment xlsx"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Parse an uploaded Art Assessment workbook and return its contents.

    Read-only: the file on disk and the DB are unchanged. Intended for the
    review step before the user clicks Generate Assessment — the UI can show
    the detected sheet, column mapping, warnings, and every figure row with
    its values preserved verbatim (no RGB/CMYK coercion, no default fills).
    """
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = (
        db.query(models.File)
        .filter(
            models.File.id == file_id,
            models.File.project_id == project_id,
            models.File.chapter_id == chapter_id,
        )
        .first()
    )
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found in this chapter.",
        )

    filename = file_record.filename or ""
    if not filename.lower().endswith(".xlsx"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="ASSESSMENT_PARSE_INVALID_FORMAT",
            message="Only .xlsx workbooks can be parsed as Art Assessment files.",
        )

    file_path = file_record.path
    if not file_path or not os.path.exists(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_ON_DISK",
            message="The workbook record exists but its file is missing on disk.",
        )

    from app.domains.post_prod.figure_pdf.assessment_parser import (
        AssessmentParseError,
        parse_assessment_workbook,
    )

    try:
        parsed = parse_assessment_workbook(file_path)
    except AssessmentParseError as exc:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="ASSESSMENT_PARSE_FAILED",
            message=str(exc),
        )
    except Exception as exc:  # noqa: BLE001 — surface any lower-level failure uniformly
        logger.exception(
            "Art Assessment parse failed for file %s (chapter %s)",
            file_id,
            chapter_id,
        )
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="ASSESSMENT_PARSE_FAILED",
            message=f"Failed to parse Art Assessment workbook: {exc}",
        )

    return schemas_v2.ParseAssessmentExcelResponse(
        file_id=file_record.id,
        filename=filename,
        project_info_sheet=parsed.project_info_sheet,
        project_info=parsed.project_info,
        data_sheet_name=parsed.data_sheet_name,
        header_row_index=parsed.header_row_index,
        canonical_columns=parsed.canonical_columns,
        unmapped_columns=parsed.unmapped_columns,
        rows=[
            schemas_v2.ParsedAssessmentRowResponse(
                row_index=row.row_index,
                canonical=row.canonical,
                unmapped=row.unmapped,
            )
            for row in parsed.rows
        ],
        warnings=parsed.warnings,
    )


@router.get("/uploads/{project_id}/chapter/{chapter_name}/backup-list")
def api_v2_backup_list(
    project_id: int,
    chapter_name: str,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
        
    chapter_no = chapter_name.split("-")[-1]
    chapter = None
    if chapter_name.startswith("chapter-") and chapter_no.isdigit():
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            models.ChapterInfo.id == int(chapter_no)
        ).first()
    if not chapter:
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            (models.ChapterInfo.chapters == chapter_no) | (models.ChapterInfo.chapters == str(int(chapter_no)))
        ).first()
    
    if not chapter:
        return {"files": []}
        
    versions = db.query(models.FileVersion).join(
        models.File, models.FileVersion.file_id == models.File.id
    ).filter(
        models.File.chapter_id == chapter.id
    ).all()
    
    files_list = []
    for v in versions:
        size_bytes = 0
        if v.path and os.path.exists(v.path):
            size_bytes = os.path.getsize(v.path)
            
        file_size = f"{size_bytes} B"
        if size_bytes > 1024 * 1024:
            file_size = f"{size_bytes / (1024 * 1024):.1f} MB"
        elif size_bytes > 1024:
            file_size = f"{size_bytes / 1024:.1f} KB"
            
        uploaded_by_username = "System"
        if v.uploaded_by:
            uploaded_by_username = v.uploaded_by.username
            
        files_list.append({
            "file_name": os.path.basename(v.path) if v.path else f"v{v.version_num}",
            "path": v.path or "",
            "file_size": file_size,
            "size_bytes": size_bytes,
            "uploaded_by": uploaded_by_username,
            "uploaded_on": v.uploaded_at.isoformat() if v.uploaded_at else "",
        })
        
    return {"files": files_list}


@router.get("/uploads/{project_id}/chapter/{chapter_name}/backup-list")
def api_v2_backup_list(
    project_id: int,
    chapter_name: str,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
        
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )
        
    chapter_no = chapter_name.split("-")[-1]
    chapter = None
    if chapter_name.startswith("chapter-") and chapter_no.isdigit():
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            models.ChapterInfo.id == int(chapter_no)
        ).first()
    if not chapter:
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            (models.ChapterInfo.chapters == chapter_no) | (models.ChapterInfo.chapters == str(int(chapter_no)))
        ).first()
    
    if not chapter:
        return {"files": []}
        
    versions = db.query(models.FileVersion).join(
        models.File, models.FileVersion.file_id == models.File.id
    ).filter(
        models.File.chapter_id == chapter.id
    ).all()
    
    files_list = []
    for v in versions:
        size_bytes = 0
        if v.path and os.path.exists(v.path):
            size_bytes = os.path.getsize(v.path)
            
        file_size = f"{size_bytes} B"
        if size_bytes > 1024 * 1024:
            file_size = f"{size_bytes / (1024 * 1024):.1f} MB"
        elif size_bytes > 1024:
            file_size = f"{size_bytes / 1024:.1f} KB"
            
        uploaded_by_username = "System"
        if v.uploaded_by:
            uploaded_by_username = v.uploaded_by.username
            
        files_list.append({
            "file_name": os.path.basename(v.path) if v.path else f"v{v.version_num}",
            "path": v.path or "",
            "file_size": file_size,
            "size_bytes": size_bytes,
            "uploaded_by": uploaded_by_username,
            "uploaded_on": v.uploaded_at.isoformat() if v.uploaded_at else "",
        })
        
    return {"files": files_list}


@router.post(
    "/uploads/{customer_code}/{project_code}",
    response_model=schemas_v2.UploadZipResponse,
)
def api_v2_upload_zip(
    customer_code: str,
    project_code: str,
    project_id: int = Form(...),
    file: UploadFile = FastAPIFile(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    temp_dir = tempfile.mkdtemp()
    try:
        zip_path = os.path.join(temp_dir, file.filename)
        with open(zip_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        zip_archive_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code)
        os.makedirs(zip_archive_dir, exist_ok=True)
        project_service.create_predefined_project_folders(zip_archive_dir)
        zip_archive_path = os.path.join(zip_archive_dir, f"{project.code}_manuscript.zip")
        shutil.copy2(zip_path, zip_archive_path)

        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(temp_dir)

        extract_chapter_number = file_service.extract_chapter_number_from_filename

        def determine_category_and_type(name: str) -> tuple[str, str]:
            ext = name.split(".")[-1].lower() if "." in name else ""
            if ext in ["xml", "html", "xhtml", "log"]:
                return "XML", ext
            elif ext in ["png", "jpg", "jpeg", "gif", "tiff", "tif", "svg", "eps"]:
                return "Art", ext
            elif ext in ["indd"]:
                return "InDesign", ext
            elif ext in ["pdf"] and "proof" in name.lower():
                return "Proof", ext
            else:
                return "Manuscript", ext

        chapters_list = []
        images_list = []
        xml_list = []
        docs_list = []

        # First-pass validation: Check if we can identify any chapters in the ZIP file
        has_chapters = False
        for root, _, filenames in os.walk(temp_dir):
            for fname in filenames:
                if fname == file.filename or "__MACOSX" in root or fname.startswith("."):
                    continue
                chapter_no_str = extract_chapter_number(fname)
                if not chapter_no_str:
                    rel_path = os.path.relpath(os.path.join(root, fname), temp_dir)
                    path_parts = rel_path.replace("\\", "/").split("/")
                    for part in path_parts[:-1]:
                        chapter_no_str = extract_chapter_number(part)
                        if chapter_no_str:
                            break
                if chapter_no_str:
                    has_chapters = True
                    break
            if has_chapters:
                break

        if not has_chapters:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="NO_CHAPTERS_FOUND",
                message="Unable to identify any chapters in the uploaded ZIP file.",
            )
        
        initial_chapters_count = db.query(models.Chapter).filter(models.Chapter.project == project.project_code).count()

        for root, _, filenames in os.walk(temp_dir):
            for fname in filenames:
                if fname == file.filename or "__MACOSX" in root or fname.startswith("."):
                    continue

                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, temp_dir)
                category, ext = determine_category_and_type(fname)

                path_parts = rel_path.replace("\\", "/").split("/")
                is_design_path = any(part.lower() == "design" for part in path_parts[:-1])
                is_ce_path = any(part.lower() == "ce support" for part in path_parts[:-1])

                if is_design_path:
                    chapter_no_str = "Design"
                    design_idx = [i for i, part in enumerate(path_parts) if part.lower() == "design"][0]
                    if len(path_parts) > design_idx + 2:
                        category = path_parts[design_idx + 1]
                    else:
                        category = "InDesign"
                elif is_ce_path:
                    chapter_no_str = "CE support"
                    ce_idx = [i for i, part in enumerate(path_parts) if part.lower() == "ce support"][0]
                    if len(path_parts) > ce_idx + 2:
                        category = path_parts[ce_idx + 1]
                    else:
                        category = "Style sheet template"
                else:
                    # Prioritize extracting chapter number from parent directories (reversed to match deepest first)
                    chapter_no_str = None
                    for part in reversed(path_parts[:-1]):
                        chapter_no_str = extract_chapter_number(part)
                        if chapter_no_str:
                            break
                    # Fallback to checking the filename stem/suffix
                    if not chapter_no_str:
                        chapter_no_str = extract_chapter_number(fname)

                    # Route to Art track if file category is Art or sits inside an "art" folder, and chapter_no_str is a digit
                    if chapter_no_str and chapter_no_str.isdigit():
                        is_art_track = (category == "Art") or any("art" in part.lower() for part in path_parts)
                        if is_art_track:
                            chapter_no_str = f"Ch {chapter_no_str} - Art"

                chapter = None
                if chapter_no_str:
                    chapter = db.query(models.Chapter).filter(
                        models.Chapter.project == project.project_code,
                        models.Chapter.chapters == chapter_no_str,
                    ).first()
                    if not chapter:
                        wf_name, start_stage = resolve_track_workflow(db, project, chapter_no_str)

                        # Setup pretty title for Art pack track chapters
                        if "Art" in chapter_no_str:
                            digits_clean = chapter_no_str.replace("Ch ", "").replace(" - Art", "")
                            chapter_title = f"Chapter {digits_clean} Art"
                        elif chapter_no_str in ["Design", "CE support"]:
                            chapter_title = chapter_no_str
                        else:
                            chapter_title = f"Chapter {chapter_no_str}"

                        chapter = models.Chapter(
                            client=project.division_code or "",
                            project=project.project_code,
                            chapters=chapter_no_str,
                            chapter_title=chapter_title,
                            workflow=wf_name,
                            status="Received",
                            complexity_level=getattr(project, "composition", None) or "Medium",
                            stage_level=1,
                            stage_name=start_stage,
                            published_status="Draft",
                            priority=getattr(project, "priority", None) or "Normal",
                        )
                        db.add(chapter)
                        db.commit()
                        db.refresh(chapter)


                if chapter:
                    dest_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters, category)
                else:
                    dest_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, "project_files", category)

                os.makedirs(dest_dir, exist_ok=True)
                dest_path = os.path.join(dest_dir, fname)

                existing_file = db.query(models.File).filter(
                    models.File.project_id == project.id,
                    models.File.chapter_id == (chapter.id if chapter else None),
                    models.File.category == category,
                    models.File.filename == fname,
                ).first()

                if existing_file and checkout_service.is_locked_by_other(existing_file, viewer.id):
                    # Someone holds this file (download lock / editor): never overwrite it.
                    logger.info(f"ZIP upload skipped locked file {fname} (file {existing_file.id})")
                    continue

                if existing_file:
                    # Archive before overwriting so the archived copy is the previous version.
                    version_service.archive_existing_file(
                        db,
                        existing_file=existing_file,
                        base_path=dest_dir,
                        uploaded_by_id=viewer.id,
                    )
                shutil.copy2(full_path, dest_path)

                if existing_file:
                    existing_file.version += 1
                    existing_file.uploaded_at = now_ist_naive()
                    checkout_service.reset_checkout_after_overwrite(existing_file, db=db, user=viewer)
                else:
                    db_file = models.File(
                        project_id=project.id,
                        chapter_id=chapter.id if chapter else None,
                        filename=fname,
                        file_type=ext,
                        category=category,
                        path=dest_path,
                        version=1,
                        uploaded_at=now_ist_naive(),
                        uploaded_by_id=viewer.id,
                    )
                    db.add(db_file)

                file_entry = {"file_name": fname, "path": dest_path}
                if category == "Art":
                    images_list.append(schemas_v2.UploadZipFileEntry(**file_entry))
                elif category == "XML":
                    xml_list.append(schemas_v2.UploadZipFileEntry(**file_entry))
                elif category == "Manuscript":
                    docs_list.append(schemas_v2.UploadZipFileEntry(**file_entry))
                elif category == "Proof" or category == "InDesign":
                    docs_list.append(schemas_v2.UploadZipFileEntry(**file_entry))

                if chapter_no_str:
                    try:
                        digits_only = "".join(c for c in chapter_no_str if c.isdigit())
                        chapter_no_int = int(digits_only) if digits_only else 0
                    except ValueError:
                        chapter_no_int = 0
                    chapters_list.append(
                        schemas_v2.UploadZipChapterEntry(
                            chapter_no=chapter_no_int,
                            file_name=fname,
                            path=dest_path,
                        )
                    )

        db.commit()

        # Sync: ensure every CMS chapter has a matching WMS ChapterInfo record
        from app.domains.workflow.models import ChapterInfo as _ChapterInfo
        from app.domains.workflow.models import WorkflowMaster as _WorkflowMaster
        from sqlalchemy import or_ as _or

        first_stage = None
        if project.workflow_name:
            first_stage_row = db.query(_WorkflowMaster).filter(
                _WorkflowMaster.workflow_name == project.workflow_name,
                _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
            ).first()
            if first_stage_row:
                first_stage = first_stage_row.stage_name

        all_cms_chapters = db.query(models.Chapter).filter(models.Chapter.project == project.project_code).all()
        existing_ci_nums = {
            ci.chapters for ci in db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code).all()
        }
        for _ch in all_cms_chapters:
            if _ch.chapters and _ch.chapters not in existing_ci_nums:
                db.add(_ChapterInfo(
                    client=project.division_code or "",
                    project=project.code,
                    chapters=_ch.chapters,
                    chapter_title=_ch.chapter_title or f"Chapter {_ch.chapters}",
                    workflow=project.workflow_name or "",
                    status="Received",
                    complexity_level=getattr(project, "composition", None) or "Medium",
                    stage_level=1,
                    stage_name=first_stage,
                    published_status="Draft",
                    priority=getattr(project, "priority", None) or "Normal",
                    project_manager_name=getattr(project, "project_manager", None) or None,
                ))
                existing_ci_nums.add(_ch.chapters)
        db.commit()

        # Extract word count and manuscript pages from docx files
        try:
            import docx
            from lxml import etree as ET
            
            chapter_docx_map = {}
            for ch_entry in chapters_list:
                if ch_entry.chapter_no is not None and ch_entry.path.lower().endswith(".docx"):
                    if "Manuscript" in ch_entry.path:
                        if ch_entry.chapter_no not in chapter_docx_map:
                            chapter_docx_map[ch_entry.chapter_no] = []
                        chapter_docx_map[ch_entry.chapter_no].append(ch_entry.path)
            
            if chapter_docx_map:
                NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
                ci_records = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code).all()
                ci_dict = {ci.chapters: ci for ci in ci_records if ci.chapters}
                
                for chapter_no_int, docx_paths in chapter_docx_map.items():
                    chapter_no_str = f"{chapter_no_int:02d}"
                    ci_record = ci_dict.get(chapter_no_str)
                    
                    if ci_record:
                        total_word_count = 0
                        total_pages = 0
                        
                        for docx_path in docx_paths:
                            if not os.path.exists(docx_path):
                                continue
                            try:
                                doc = docx.Document(docx_path)
                                total_word_count += sum(len(p.text.split()) for p in doc.paragraphs)
                            except Exception as e:
                                pass
                                
                            try:
                                with zipfile.ZipFile(docx_path) as z:
                                    if "docProps/app.xml" in z.namelist():
                                        with z.open("docProps/app.xml") as f:
                                            tree = ET.parse(f)
                                            pages_el = tree.find(f"{{{NS}}}Pages")
                                            if pages_el is not None and pages_el.text:
                                                total_pages += int(pages_el.text)
                            except Exception as e:
                                pass
                                
                        if total_word_count >= 0 and docx_paths:
                            ci_record.word_count = (ci_record.word_count or 0) + total_word_count
                        if total_pages >= 0 and docx_paths:
                            ci_record.manuscript_pages = (ci_record.manuscript_pages or 0) + total_pages
                            
                db.commit()
        except Exception as e:
            pass

        chapters_rows = db.query(models.Chapter).filter(models.Chapter.project == project.project_code).all()
        final_chapters_count = chapter_service.count_book_chapters(chapters_rows)
        project.chapter_count = final_chapters_count
        db.commit()
        db.refresh(project)

        chapters_inserted = final_chapters_count - initial_chapters_count
        unique_extracted_chapters = len({c.chapter_no for c in chapters_list if c.chapter_no is not None})

        return schemas_v2.UploadZipResponse(
            zip_path=zip_archive_path,
            extracted_path=os.path.abspath(zip_archive_dir),
            total_chapters=unique_extracted_chapters,
            chapters=chapters_list,
            images=images_list,
            xml=xml_list,
            docs=docs_list,
            chapters_inserted=chapters_inserted,
        )

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.get("/files/{file_id}/editor")
def api_v2_file_editor(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Return Collabora editor URL for a file."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    import logging as _logging
    _logging.getLogger("app.editor").warning(f"EDITOR_DEBUG: viewer={viewer}, file_id={file_id}")
    from app.models import File as _File
    _test = db.query(_File).filter(_File.id == file_id).first()
    _logging.getLogger("app.editor").warning(f"EDITOR_DEBUG: direct_query={_test}, path={_test.path if _test else None}")
    from fastapi import HTTPException as _HTTPException
    try:
        page_state = wopi_service.build_editor_page_state(
            db,
            file_id=file_id,
            collabora_public_url=COLLABORA_PUBLIC_URL,
            wopi_base_url=WOPI_BASE_URL,
            access_token=_editor_token(db, viewer, file_id),
        )
        return {"collabora_url": page_state["collabora_url"], "filename": page_state["filename"]}
    except _HTTPException:
        raise
    except Exception as e:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message=str(e),
        )

@router.get("/files/{file_id}/onlyoffice-config")
def api_v2_onlyoffice_config(
    file_id: int,
    request: Request,
    mode: str = "original",
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    file_path, filename = wopi_service.get_target_path(file_record, mode=mode)
    if not os.path.exists(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="Physical file not found.",
        )

    # Compute key — include mtime so OnlyOffice re-downloads after content or
    # server changes (avoids stale cached-failure entries in the docservice).
    import hashlib
    with open(file_path, "rb") as f:
        _content = f.read()
    _mtime = int(os.path.getmtime(file_path))
    version_key = hashlib.sha256(_content + str(_mtime).encode()).hexdigest()[:20]

    # Document download URL (OnlyOffice container must reach this)
    if mode == "structuring":
        doc_url = f"{WOPI_BASE_URL}/wopi/files/{file_id}/structuring/contents"
    else:
        doc_url = f"{WOPI_BASE_URL}/wopi/files/{file_id}/contents"

    from app.integrations.wopi import access_token as wopi_token
    can_write = wopi_token.can_write_file(db, viewer, file_id)  # assignee / stage owner / Admin

    # Opening for edit takes the editor lock. When someone else holds the file (download lock, Word, another
    # editor) the document opens read-only and the client shows who has it.
    from app.domains.files import lock_service
    lock_session = None
    lock_conflict = None
    if can_write:
        try:
            lock_session = lock_service.acquire(
                db, file_record, viewer, lock_service.EDITOR_ONLYOFFICE, editor_ref=version_key,
                client_id=request.query_params.get("client_id"), check_write=False)
        except HTTPException as exc:
            if exc.status_code != status.HTTP_409_CONFLICT:
                raise
            db.rollback()
            can_write = False
            lock_conflict = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            db.refresh(file_record)

    callback_url = wopi_token.with_token(
        f"{WOPI_BASE_URL}/api/v2/onlyoffice/callback/{file_id}?mode={mode}", wopi_token.issue(db, viewer, file_id))

    from urllib.parse import urlparse
    _origin = request.headers.get("origin")
    if not _origin:
        _ref = request.headers.get("referer", "")
        if _ref:
            _p = urlparse(_ref)
            _origin = f"{_p.scheme}://{_p.netloc}"
    plugin_url = f"{_origin}/onlyoffice-plugins/style-connector/config.json" if _origin else ""

    config = {
        "document": {
            "fileType": "docx",
            "key": version_key,
            "title": filename,
            "url": doc_url,
        },
        "documentType": "word",
        "editorConfig": {
            "mode": "edit" if can_write else "view",
            "callbackUrl": callback_url,
            "user": {
                "id": str(viewer.id),
                "name": viewer.username,
            },
            "lang": "en",
            "customization": {
                "autosave": True,
                "chat": False,
                "comments": True,
                "compactHeader": True,
                "compactToolbar": True,
                "feedback": {"url": ""},
                "forcesave": True,
                "help": False,
                "plugins": False,
                "goback": {"url": ""},
                "hideRightMenu": True,
                "hideRulers": True,
                "layout": {
                    "leftMenu": False
                }
            },
            **({"plugins": {
                "autostart": ["asc.{4c1b92a4-793d-4251-ba23-1451e06eeafd}"],
                "pluginsData": [plugin_url],
            }} if plugin_url else {}),
        },
    }

    if ONLYOFFICE_JWT_ENABLED:
        config["token"] = sign_config(config)

    return {
        "config": config,
        "onlyoffice_public_url": ONLYOFFICE_PUBLIC_URL,
        "lock_session": lock_service.serialize_session(db, lock_session, viewer=viewer) if lock_session else None,
        "lock_conflict": lock_conflict,
        "lock": _serialize_lock(file_record, db=db, viewer=viewer).model_dump(mode="json"),
    }

@router.post("/onlyoffice/callback/{file_id}")
async def api_v2_onlyoffice_callback(
    file_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    mode: str = "original",
    access_token: str | None = None,
    db: Session = Depends(database.get_db),
):
    body = await request.json()
    
    # Verify JWT if enabled
    verified_body = verify_callback_token(dict(request.headers), body)
    if verified_body is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid JWT signature in OnlyOffice callback.",
        )
        
    status_code = verified_body.get("status")
    doc_key = verified_body.get("key")
    from app.domains.files import lock_service
    editor = None
    # 1 = being edited (users connect / disconnect): keep the editor lock alive.
    if status_code == 1 and doc_key:
        lock_service.touch_by_editor_ref(db, doc_key)
    # 4 = closed with no changes: release the lock, no new version.
    if status_code == 4 and doc_key:
        lock_service.close_by_editor_ref(db, doc_key, reason=lock_service.EDITOR_CLOSED)
    if status_code in (2, 6):
        # Saves only for the chapter's assignee / stage owner / Admin (token issued when the editor was opened).
        from app.integrations.wopi import access_token as wopi_token
        editor = wopi_token.read(db, access_token, file_id)
        if editor is None or not wopi_token.can_write_file(db, editor, file_id):
            logger.warning("OnlyOffice save refused for file %s (user %s): read-only", file_id, getattr(editor, "username", None))
            return {"error": 1}
        _oo_file = db.get(models.File, file_id)
        if _oo_file is not None and lock_service.is_locked_by_other(_oo_file, editor.id):
            logger.warning("OnlyOffice save refused for file %s (user %s): locked by user %s",
                           file_id, editor.username, _oo_file.checked_out_by_id)
            return {"error": 1}
        download_url = verified_body.get("url")
        if not download_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Download URL missing in OnlyOffice callback.",
            )

        # OnlyOffice sends the download URL using the public host (e.g. localhost:8083),
        # but inside Docker the backend cannot reach that. Rewrite to the internal URL.
        if ONLYOFFICE_PUBLIC_URL and ONLYOFFICE_INTERNAL_URL:
            download_url = download_url.replace(ONLYOFFICE_PUBLIC_URL, ONLYOFFICE_INTERNAL_URL, 1)

        import requests
        try:
            response = requests.get(download_url, timeout=30)
            response.raise_for_status()
            docx_bytes = response.content
        except Exception as e:
            logger.error(f"Failed to download edited file from OnlyOffice: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to download edited file: {str(e)}",
            )
            
        # Re-use wopi_service.write_file_bytes
        wopi_service.write_file_bytes(
            db,
            file_id=file_id,
            mode=mode,
            body=docx_bytes,
            logger=logger,
            uploaded_by_id=editor.id,
        )

        # Track the version on the editor's lock session; status 2 means every editor closed, so release it.
        try:
            _oo_file = db.get(models.File, file_id)
            if _oo_file is not None:
                db.refresh(_oo_file)
                lock_service.record_new_version(db, _oo_file, editor)
                db.commit()
                if status_code == 2 and doc_key:
                    lock_service.close_by_editor_ref(db, doc_key, reason=lock_service.EDITOR_CLOSED,
                                                     new_version=_oo_file.version)
        except Exception as exc:
            db.rollback()
            logger.warning("Could not update OnlyOffice lock session for file %s: %s", file_id, exc)

        # Trigger background task for XHTML regeneration if in structuring mode
        if mode == "structuring":
            from app.integrations.wopi.router import _regen_xhtml_background
            background_tasks.add_task(_regen_xhtml_background, file_id=file_id)

    return {"error": 0}


@router.get("/files/{file_id}/open-in-word")
def api_v2_open_in_word(
    file_id: int,
    mode: str = "original",
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    file_path, filename = wopi_service.get_target_path(file_record, mode=mode)
    if not os.path.exists(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="Physical file not found.",
        )

    import urllib.parse
    token = create_access_token({"sub": viewer.username}, expires_delta=timedelta(minutes=WEBDAV_TOKEN_EXPIRE_MINUTES))
    quoted_filename = urllib.parse.quote(filename, safe="")
    # Token is a path segment, not a `?token=` query param — Word (including
    # 2019) mis-parses ms-word:ofe|u| URLs that contain a query string.
    webdav_url = f"{WEBDAV_BASE_URL}/webdav/files/{file_id}/{mode}/{token}/{quoted_filename}"
    ms_word_uri = f"ms-word:ofe|u|{webdav_url}"

    return {"ms_word_uri": ms_word_uri, "webdav_url": webdav_url}

@router.get("/files/{file_id}/versions", response_model=schemas_v2.FileVersionsResponse)
def api_v2_file_versions(
    file_id: int,
    limit: int = Query(50, ge=1),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found.",
        )

    versions = version_service.get_versions_for_file(db, file_id=file_id, limit=limit)
    return schemas_v2.FileVersionsResponse(
        file=schemas_v2.FileVersionsFile(
            id=file_record.id,
            filename=file_record.filename,
            current_version=file_record.version,
        ),
        versions=[_serialize_version_record(version_entry) for version_entry in versions],
    )


@router.get("/files/{file_id}/versions/{version_id}/download")
def api_v2_download_file_version(
    file_id: int,
    version_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    version_entry = version_service.get_version_for_download(db, file_id=file_id, version_id=version_id)
    if not version_entry:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VERSION_NOT_FOUND",
            message="Version not found.",
        )

    return _serve_docx_finalized(
        path=version_entry.path,
        filename=version_service.get_archived_filename(version_entry),
        media_type="application/octet-stream",
    )


from pydantic import BaseModel
class BatchJobStartRequest(BaseModel):
    process_type: str
    chapter_ids: list[int]
    mode: str = "style"
    options: Optional[dict] = None


@router.post("/projects/{project_id}/batch-jobs")
def api_v2_start_batch_jobs(
    project_id: int,
    payload: BatchJobStartRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    results = []
    errors = []
    
    # Resolve batch options dictionary
    batch_options = payload.options or {}
    if payload.process_type in ("xml_to_indesign", "word_to_indesign") and "template_file_id" not in batch_options:
        try:
            from app.services import stylesheet_service
            active_ss = stylesheet_service.get_active_stylesheet_for_project(db, project_id=project.id)
            if active_ss:
                file_ids = stylesheet_service._deserialize_file_ids(active_ss.analyzed_file_ids)
                if file_ids:
                    batch_options["template_file_id"] = file_ids[0]
                    logger.info(f"Resolved default template_file_id={file_ids[0]} from active stylesheet for batch {payload.process_type}.")
        except Exception as ss_err:
            logger.warning(f"Failed to resolve stylesheet template: {ss_err}")
            
        if "template_file_id" not in batch_options:
            fallback_template = db.query(models.File).filter(
                models.File.project_id == project.id,
                func.lower(models.File.category).in_(["template/indesign", "template_indesign", "indesign", "design", "template"]),
                models.File.filename.ilike("%.indt")
            ).order_by(models.File.uploaded_at.desc()).first()
            
            if not fallback_template:
                fallback_template = db.query(models.File).filter(
                    models.File.project_id == project.id,
                    func.lower(models.File.category).in_(["template/indesign", "template_indesign", "indesign", "design", "template"]),
                    models.File.filename.ilike("%.indd")
                ).order_by(models.File.uploaded_at.desc()).first()

            if fallback_template:
                batch_options["template_file_id"] = fallback_template.id
                logger.info(f"Resolved fallback template_file_id={fallback_template.id} from templates.")

    # Determine target category and extension based on process_type
    target_category = None
    target_extensions = []
    
    if payload.process_type == "word_to_xml":
        target_category = "Manuscript"
        target_extensions = [".docx"]
    elif payload.process_type == "word_to_indesign":
        target_category = "Manuscript"
        target_extensions = [".docx"]
    elif payload.process_type == "xml_to_indesign":
        target_category = "XML"
        target_extensions = [".xml"]
    elif payload.process_type == "indesign_to_xml":
        target_category = "InDesign"
        target_extensions = [".indd", ".zip"]
    elif payload.process_type == "indesign_to_xhtml":
        target_category = "InDesign"
        target_extensions = [".indd"]
    elif payload.process_type == "xhtml_to_indesign":
        target_category = "XML"
        target_extensions = [".xhtml", ".html"]
    elif payload.process_type == "style_validation":
        target_category = "Manuscript"
        target_extensions = [".docx"]
    elif payload.process_type == "structuring":
        target_category = "Manuscript"
        target_extensions = [".docx"]
    else:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_PROCESS_TYPE",
            message=f"Batch processing not supported for type: {payload.process_type}",
        )

    for ch_id in payload.chapter_ids:
        # Load the chapter
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.id == ch_id,
            models.ChapterInfo.project == project.project_code
        ).first()
        if not chapter:
            errors.append({"chapter_id": ch_id, "error": "Chapter not found"})
            continue
            
        # Find the latest eligible file in this chapter matching the target extensions
        file_query = db.query(models.File).filter(
            models.File.project_id == project.id,
            models.File.chapter_id == chapter.id,
            models.File.category == target_category
        )
        
        if target_extensions:
            eligible_files = [
                f for f in file_query.all()
                if os.path.splitext(f.filename)[1].lower() in target_extensions
            ]
            eligible_files.sort(key=lambda x: x.uploaded_at or datetime.min, reverse=True)
            file_record = eligible_files[0] if eligible_files else None
        else:
            file_record = file_query.order_by(models.File.uploaded_at.desc()).first()
        
        if not file_record:
            errors.append({
                "chapter_id": ch_id, 
                "error": f"No eligible file found in category {target_category} with extensions {target_extensions}"
            })
            continue

        try:
            resp = processing_service.start_process(
                db,
                file_id=file_record.id,
                process_type=payload.process_type,
                background_tasks=background_tasks,
                mode=payload.mode,
                user=viewer,
                upload_dir=file_service.UPLOAD_DIR,
                logger=logger,
                background_task_callable=_api_v2_background_processing_task,
                options=batch_options,
            )
            results.append({
                "chapter_id": ch_id,
                "chapter_name": chapter.chapters,
                "file_id": file_record.id,
                "filename": file_record.filename,
                "job_id": resp.get("job_id"),
                "success": True
            })
        except Exception as e:
            errors.append({
                "chapter_id": ch_id,
                "chapter_name": chapter.chapters,
                "error": str(e)
            })

    return {
        "success": len(results) > 0,
        "triggered_count": len(results),
        "results": results,
        "errors": errors
    }


class CombineBookRequest(BaseModel):
    chapter_ids: List[int] | None = None


@router.get("/projects/{project_id}/final-delivery-files", response_model=schemas_v2.FinalDeliveryFilesResponse)
def api_v2_list_final_delivery_files(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    project = db.query(models.Project).filter(models.Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    from app.services.file_service import UPLOAD_DIR

    chapters = db.query(models.ChapterInfo).filter(models.ChapterInfo.project == project.project_code).all()

    items = []
    for chapter in chapters:
        if chapter.chapters.lower() == "final files":
            continue

        for f in chapter.files:
            if f.category == "Misc" and f.path:
                ext = os.path.splitext(f.filename)[1].lower()
                if ext in (".xml", ".epub") and not f.filename.endswith(".log"):
                    abs_path = os.path.join(UPLOAD_DIR, f.path) if not os.path.isabs(f.path) else f.path
                    size_bytes = None
                    if os.path.exists(abs_path):
                        try:
                            size_bytes = os.path.getsize(abs_path)
                        except Exception:
                            pass
                    items.append(schemas_v2.FinalDeliveryFileItem(
                        id=f.id,
                        chapter_id=chapter.id,
                        chapter_number=chapter.chapters,
                        chapter_title=chapter.chapter_title,
                        filename=f.filename,
                        extension=ext,
                        size_bytes=size_bytes,
                        uploaded_at=f.uploaded_at,
                    ))

    items.sort(key=lambda item: (item.chapter_number, item.filename))

    return schemas_v2.FinalDeliveryFilesResponse(files=items)


@router.post("/projects/{project_id}/combine-book")
def api_v2_combine_project_book(
    project_id: int,
    payload: CombineBookRequest | None = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    # Load the project
    project = db.query(models.Project).filter(models.Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    # Gather chapter-wise XML and ePUB files from the "Misc" category
    chapters_query = db.query(models.ChapterInfo).filter(models.ChapterInfo.project == project.project_code)
    if payload and payload.chapter_ids:
        chapters_query = chapters_query.filter(models.ChapterInfo.id.in_(payload.chapter_ids))
    chapters = chapters_query.all()

    files_to_package = []
    for chapter in chapters:
        # Avoid including files from "Final files" chapter itself to prevent infinite loop of merging merges
        if chapter.chapters.lower() == "final files":
            continue
            
        for f in chapter.files:
            if f.category == "Misc" and f.path:
                ext = os.path.splitext(f.filename)[1].lower()
                if ext in (".xml", ".epub", ".css", ".otf", ".ttf", ".woff", ".woff2", ".svg", ".png", ".jpg", ".jpeg"):
                    if not f.filename.endswith(".log"): # exclude log files
                        files_to_package.append(f)

    if not files_to_package:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="NO_ASSETS_FOUND",
            message="No XML, ePUB or associated assets found in the Final delivery folders of any chapters.",
        )

    # Create temporary zip archive of the files
    import tempfile
    import zipfile
    import shutil
    import requests
    from app.services.file_service import UPLOAD_DIR
    from app.core.config import get_settings
    settings = get_settings()

    temp_zip = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    temp_zip_path = temp_zip.name
    temp_zip.close()

    try:
        with zipfile.ZipFile(temp_zip_path, "w") as zf:
            for f in files_to_package:
                abs_path = os.path.join(UPLOAD_DIR, f.path) if not os.path.isabs(f.path) else f.path
                if os.path.exists(abs_path):
                    # Write to flat folder structure
                    zf.write(abs_path, f.filename)
                    
        # Send to remote Windows Conversion Server
        url = f"{settings.INDESIGN_SERVER_URL}/merge-book"
        logger.info(f"Sending combine-book request to remote server: {url}")
        
        with open(temp_zip_path, "rb") as zf_in:
            response = requests.post(
                url,
                files={"file": ("combine.zip", zf_in.read(), "application/octet-stream")},
                timeout=(30.0, 900)
            )
            
        if response.status_code != 200:
            logger.error(f"Remote server failed to combine book: Status {response.status_code}, Response: {response.text}")
            return _error_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="REMOTE_MERGE_FAILED",
                message=f"Remote merge script failed: {response.text}",
            )
            
        # Success! Save the merged ZIP content locally and register the output files.
        # Find or automatically create the "Final files" chapter folder.
        final_chap = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.project_code,
            models.ChapterInfo.chapters.ilike("final files")
        ).first()
        
        if not final_chap:
            final_chap = models.ChapterInfo(
                client=project.division_code or "",
                project=project.project_code,
                chapters="Final files",
                chapter_title="Merged Book and Final Files",
                status="complete",
                stage_name="Delivery",
                current_assignee_name=viewer.username,
                workflow=project.workflow_name
            )
            db.add(final_chap)
            db.commit()
            db.refresh(final_chap)
            logger.info(f"Automatically created 'Final files' chapter for project {project.project_code}")

        # Extract the returned ZIP containing merged.xml and merged.epub
        response_zip_path = tempfile.NamedTemporaryFile(suffix=".zip", delete=False).name
        with open(response_zip_path, "wb") as f_out:
            f_out.write(response.content)
            
        extract_dir = tempfile.mkdtemp()
        with zipfile.ZipFile(response_zip_path, "r") as z_res:
            z_res.extractall(extract_dir)

        dest_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.project_code, final_chap.chapters, "Misc")
        os.makedirs(dest_dir, exist_ok=True)
        
        from app.domains.files import version_service
        
        for fname in ("merged.xml", "merged.epub"):
            src_file_path = os.path.join(extract_dir, fname)
            if os.path.exists(src_file_path):
                dest_file_path = os.path.join(dest_dir, fname)
                
                # Check if it already exists in the database
                existing_file = db.query(models.File).filter(
                    models.File.project_id == project.id,
                    models.File.chapter_id == final_chap.id,
                    models.File.filename == fname,
                    models.File.category == "Misc"
                ).first()
                
                if existing_file:
                    base_path = os.path.dirname(existing_file.path) if existing_file.path and os.path.isabs(existing_file.path) else dest_dir
                    version_service.archive_existing_file(
                        db,
                        existing_file=existing_file,
                        base_path=base_path,
                        uploaded_by_id=viewer.id,
                    )
                    shutil.copy2(src_file_path, dest_file_path)
                    existing_file.version += 1
                    existing_file.uploaded_at = datetime.now(timezone.utc)
                    existing_file.uploaded_by_id = viewer.id
                    db.commit()
                    logger.info(f"Bumped version for {fname} in 'Final files' chapter.")
                else:
                    shutil.copy2(src_file_path, dest_file_path)
                    db_file = models.File(
                        project_id=project.id,
                        chapter_id=final_chap.id,
                        filename=fname,
                        file_type="text/xml" if fname.endswith(".xml") else "application/epub+zip",
                        category="Misc",
                        path=dest_file_path,
                        uploaded_by_id=viewer.id,
                        version=1,
                        is_original=False
                    )
                    db.add(db_file)
                    db.commit()
                    logger.info(f"Registered new file {fname} in 'Final files' chapter.")

        # Clean up local temporary directories and files
        try:
            os.remove(temp_zip_path)
            os.remove(response_zip_path)
            shutil.rmtree(extract_dir)
        except Exception as cleanup_err:
            logger.warning(f"Failed to clean up temp merge folders: {cleanup_err}")

        # Stream the ZIP back to frontend for browser download
        from starlette.responses import StreamingResponse
        import io
        return StreamingResponse(
            io.BytesIO(response.content),
            media_type="application/x-zip-compressed",
            headers={"Content-Disposition": content_disposition(
                f"{getattr(project, 'code', None) or 'book'}_merged_book_files.zip"
            )}
        )

    except Exception as err:
        logger.error(f"Error combining project book: {err}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="COMBINE_BOOK_FAILED",
            message=f"Failed to combine book: {str(err)}",
        )



@router.post("/files/{file_id}/processing-jobs", response_model=schemas_v2.ProcessingStartResponse)
def api_v2_start_processing(
    file_id: int,
    payload: schemas_v2.ProcessingStartRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        response = processing_service.start_process(
            db,
            file_id=file_id,
            process_type=payload.process_type,
            background_tasks=background_tasks,
            mode=payload.mode,
            user=viewer,
            upload_dir=file_service.UPLOAD_DIR,
            logger=logger,
            background_task_callable=_api_v2_background_processing_task,
            options=payload.options,
        )
    except HTTPException as exc:
        code = "PROCESSING_START_FAILED"
        if exc.status_code == 401:
            code = "AUTH_REQUIRED"
        elif exc.status_code == 403:
            code = "PERMISSION_DENIED"
        elif exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        elif exc.status_code == 400:
            code = "FILE_LOCKED"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    job_id = response.get("job_id")
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    return schemas_v2.ProcessingStartResponse(
        message=(
            f"{payload.process_type.capitalize()} started in background. "
            "The file is locked and will be updated shortly."
        ),
        source_file_id=file_id,
        process_type=payload.process_type,
        mode=payload.mode,
        source_version=file_record.version,
        lock=_serialize_lock(file_record),
        status_endpoint=f"/api/v2/files/{file_id}/processing-status?process_type={payload.process_type}",
        job_id=job_id,
        job_status_endpoint=f"/api/v2/processing-jobs/{job_id}" if job_id else None,
    )


@router.get("/tag-sets", response_model=schemas_v2.TagSetListResponse)
def api_v2_get_tag_sets():
    options = [schemas_v2.TagSetOption(key="lww", label="LWW")]
    options += [
        schemas_v2.TagSetOption(key=key, label=key.capitalize())
        for key in list_available_tag_sets()
    ]
    return schemas_v2.TagSetListResponse(tag_sets=options)


@router.get("/files/{file_id}/processing-status", response_model=schemas_v2.ProcessingStatusResponse)
def api_v2_processing_status(
    file_id: int,
    process_type: str = "structuring",
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    supported_types = (
        "structuring",
        "structuring_qa",
        "preediting_qa",
        "reference_validation",
        "reference_structuring",
        "ppd",
        "manuscript_analysis",
        "manuscript_analysis_qa",
        "bias_scan",
        "credit_extractor_ai",
        "word_to_xml",
        "word_to_indesign",
        "indesign_to_xhtml",
        "xhtml_to_indesign",
        "indesign_to_xml",
        "xml_to_indesign",
        "style_validation",
        "style_match_design",
        "art_validation",
        "extract_design_css",
        "extract_design_style",
        "view_proof",
        "indd_to_proof",
    )
    if process_type not in supported_types:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="STATUS_UNSUPPORTED",
            message=f"Status polling is only supported for: {', '.join(supported_types)}.",
        )

    try:
        if process_type in ("reference_validation", "reference_structuring"):
            status_payload = processing_service.get_reference_validation_status(db, file_id=file_id, user=viewer)
        else:
            status_payload = processing_service.get_structuring_status(db, file_id=file_id, user=viewer, process_type=process_type)
    except HTTPException as exc:
        code = "PROCESSING_STATUS_FAILED"
        if exc.status_code == 401:
            code = "AUTH_REQUIRED"
        elif exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    derived_file_id = status_payload.get("new_file_id")
    derived_filename = None
    if derived_file_id is not None:
        derived_file = db.query(models.File).filter(models.File.id == derived_file_id).first()
        if derived_file:
            derived_filename = derived_file.filename

    return schemas_v2.ProcessingStatusResponse(
        status=status_payload["status"],
        source_file_id=file_id,
        process_type=process_type,
        derived_file_id=derived_file_id,
        derived_filename=derived_filename,
        error=status_payload.get("error"),
        compatibility_status=status_payload["status"],
        legacy_status_endpoint=f"/api/v1/processing/files/{file_id}/structuring_status",
        current_step=status_payload.get("current_step"),
        progress_pct=status_payload.get("progress_pct"),
    )


def _resolve_art_directory(file_path: str, db: Session = None, file_record: models.File = None) -> str:
    """Finds the associated Art folder for a given manuscript docx file across CMS chapter/project structures."""
    parent_dir = os.path.dirname(file_path)
    chapter_dir = os.path.dirname(parent_dir)
    project_dir = os.path.dirname(chapter_dir)

    # Extract chapter number from manuscript filename, chapter folder, or DB record
    fname = os.path.basename(file_path)
    num_match = re.search(r'(?:Ch|Chapter)[\s_\-]*0*(\d+)', fname, re.IGNORECASE)
    if not num_match:
        num_match = re.search(r'(?:Ch|Chapter)[\s_\-]*0*(\d+)', os.path.basename(chapter_dir), re.IGNORECASE)
    if not num_match and re.search(r'^\d+$', os.path.basename(chapter_dir)):
        num_match = re.search(r'0*(\d+)', os.path.basename(chapter_dir))
    if not num_match and db and file_record and file_record.chapter_id:
        ch_rec = db.query(models.Chapter).filter(models.Chapter.id == file_record.chapter_id).first()
        if ch_rec and ch_rec.chapters:
            m = re.search(r'0*(\d+)', ch_rec.chapters)
            if m:
                ch_num = int(m.group(1))
            else:
                ch_num = None
        else:
            ch_num = None
    else:
        ch_num = int(num_match.group(1)) if num_match else None

    # 0. Check DB File records for category 'Art' specifically for this chapter_id
    if db and file_record and file_record.chapter_id:
        ch_art_files = db.query(models.File).filter(
            models.File.project_id == file_record.project_id,
            models.File.chapter_id == file_record.chapter_id,
            models.File.category.ilike('%art%')
        ).all()
        for af in ch_art_files:
            if af.path and os.path.exists(af.path) and 'indesign' not in af.path.lower():
                af_dir = os.path.dirname(af.path)
                if any(f.lower().endswith(('.eps', '.tif', '.tiff', '.jpg', '.jpeg', '.png', '.pdf')) and not f.lower().endswith('.converted.png') for f in os.listdir(af_dir)):
                    return af_dir

    # 1. Project-level explicit chapter art folder candidates (e.g. Ch 03 - Art/Art, Ch 03/Art, Book 00 - Art/Art)
    if ch_num is not None and os.path.exists(project_dir):
        ch_art_candidates = [
            os.path.join(project_dir, f"Ch {ch_num:02d} - Art", "Art"),
            os.path.join(project_dir, f"Ch {ch_num} - Art", "Art"),
            os.path.join(project_dir, f"Ch {ch_num:02d} - Art"),
            os.path.join(project_dir, f"Ch {ch_num} - Art"),
            os.path.join(project_dir, f"Book {ch_num:02d} - Art", "Art"),
            os.path.join(project_dir, f"Book {ch_num} - Art", "Art"),
            os.path.join(project_dir, f"Book {ch_num:02d} - Art"),
            os.path.join(project_dir, f"Book {ch_num} - Art"),
            os.path.join(project_dir, "Book 00 - Art", "Art"),
            os.path.join(project_dir, "Book 00 - Art"),
            os.path.join(project_dir, f"Ch{ch_num:02d}", "Art"),
            os.path.join(project_dir, f"Ch{ch_num}", "Art"),
            os.path.join(project_dir, f"Chapter {ch_num:02d}", "Art"),
            os.path.join(project_dir, f"Chapter {ch_num}", "Art"),
            os.path.join(project_dir, f"{ch_num:02d}", "Art"),
            os.path.join(project_dir, f"{ch_num}", "Art"),
        ]
        for c in ch_art_candidates:
            if os.path.exists(c) and os.path.isdir(c):
                if any(f.lower().endswith(('.eps', '.tif', '.tiff', '.jpg', '.jpeg', '.png', '.pdf')) and not f.lower().endswith('.converted.png') for f in os.listdir(c)):
                    return c

    # 2. Direct candidates relative to manuscript file (excluding InDesign)
    candidates_direct = [
        os.path.join(chapter_dir, "Art"),
        os.path.join(chapter_dir, "art"),
        os.path.join(chapter_dir, "ART"),
        os.path.join(parent_dir, "Art"),
        os.path.join(parent_dir, "art"),
        os.path.join(chapter_dir, "Input"),
    ]
    for c in candidates_direct:
        if os.path.exists(c) and os.path.isdir(c) and 'indesign' not in c.lower():
            if any(f.lower().endswith(('.eps', '.tif', '.tiff', '.jpg', '.jpeg', '.png', '.pdf')) and not f.lower().endswith('.converted.png') for f in os.listdir(c) if not f.startswith('.')):
                return c

    # 3. Check DB File records for category 'Art' matching this chapter number with boundary checks
    if db and file_record and ch_num is not None:
        art_files_db = db.query(models.File).filter(
            models.File.project_id == file_record.project_id,
            models.File.category.ilike('%art%')
        ).all()

        ch_regex = re.compile(rf'(?:\b(?:ch|chapter)[\s_\-]*0*{ch_num}(?!\d)|/(?:0*{ch_num})(?!\d)/)', re.IGNORECASE)
        for af in art_files_db:
            if af.path and os.path.exists(af.path) and 'indesign' not in af.path.lower():
                af_dir = os.path.dirname(af.path)
                rel_to_proj = os.path.relpath(af_dir, project_dir).replace('\\', '/')
                test_str = f"/{rel_to_proj}/"
                if ch_regex.search(test_str):
                    if any(f.lower().endswith(('.eps', '.tif', '.tiff', '.jpg', '.jpeg', '.png', '.pdf')) and not f.lower().endswith('.converted.png') for f in os.listdir(af_dir)):
                        return af_dir

    # 4. Ranked filesystem search in project directory (strictly requiring chapter number boundary match)
    if os.path.exists(project_dir):
        ranked_dirs = []
        ch_regex = re.compile(rf'(?:\b(?:ch|chapter)[\s_\-]*0*{ch_num}(?!\d)|/(?:0*{ch_num})(?!\d)/)', re.IGNORECASE) if ch_num is not None else None
        for root, dirs, files in os.walk(project_dir):
            if 'indesign' in root.lower():
                continue
            images = [f for f in files if f.lower().endswith(('.eps', '.tif', '.tiff', '.jpg', '.jpeg', '.png')) and not f.startswith('.') and not f.lower().endswith('.converted.png')]
            if not images:
                continue

            score = 0
            rel_lower = os.path.relpath(root, project_dir).lower().replace('\\', '/')
            test_str = f"/{rel_lower}/"

            if ch_regex is not None:
                if ch_regex.search(test_str):
                    score += 10
                else:
                    # Do not assign art folders of other chapters
                    continue

            if 'art' in rel_lower:
                score += 5

            ranked_dirs.append((score, len(images), root))

        if ranked_dirs:
            ranked_dirs.sort(key=lambda x: (x[0], x[1]), reverse=True)
            return ranked_dirs[0][2]

    # Default to standard chapter Art directory
    default_art = os.path.join(chapter_dir, "Art")
    return default_art


def _save_art_validation_html_report(db: Session, file_record: models.File, docx_path: str, html_report: str):
    """Saves the generated HTML validation report to disk and registers it in the DB File table."""
    try:
        report_filename = f"{os.path.splitext(os.path.basename(docx_path))[0]}_art_validation_report.html"
        report_path = os.path.join(os.path.dirname(docx_path), report_filename)
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(html_report)

        existing_file = db.query(models.File).filter(
            models.File.project_id == file_record.project_id,
            models.File.chapter_id == file_record.chapter_id,
            models.File.filename == report_filename
        ).first()

        if not existing_file:
            db_report_file = models.File(
                project_id=file_record.project_id,
                chapter_id=file_record.chapter_id,
                filename=report_filename,
                file_type="html",
                category="Manuscript",
                path=report_path,
            )
            db.add(db_report_file)
            db.commit()
    except Exception as e:
        print(f"[ArtValidation] Error saving report HTML file: {e}")


@router.get("/files/{file_id}/art-validation")
def api_v2_art_validation(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record or not file_record.path or not os.path.exists(file_record.path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="Source file not found on disk",
        )

    docx_path = file_record.path
    art_dir = _resolve_art_directory(docx_path, db=db, file_record=file_record)
    result = ArtValidationEngine.validate(docx_path, art_dir)

    _save_art_validation_html_report(db, file_record, docx_path, result["html_report"])

    return JSONResponse(status_code=200, content=result)


@router.get("/files/{file_id}/art-validation/html")
def api_v2_art_validation_html(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record or not file_record.path or not os.path.exists(file_record.path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="Source file not found on disk",
        )

    docx_path = file_record.path
    art_dir = _resolve_art_directory(docx_path, db=db, file_record=file_record)
    result = ArtValidationEngine.validate(docx_path, art_dir)

    _save_art_validation_html_report(db, file_record, docx_path, result["html_report"])

    return HTMLResponse(content=result["html_report"], status_code=200)


@router.get("/processing-jobs/{job_id}", response_model=schemas_v2.ProcessingJobResponse)
def api_v2_get_processing_job(
    job_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    from app.models import ProcessingJob
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    if not job:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="JOB_NOT_FOUND",
            message="Processing job not found.",
        )

    return job


@router.get("/processing-jobs", response_model=list[schemas_v2.ProcessingJobListItem])
def api_v2_list_processing_jobs(
    limit: int = Query(50, ge=1, le=200),
    status_filter: str | None = Query(None, alias="status"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    from app.models import ProcessingJob, File, ChapterInfo
    from app.domains.projects.models import Project
    from app.domains.auth.models import User

    from sqlalchemy import func

    query = db.query(
        ProcessingJob.id,
        ProcessingJob.file_id,
        ProcessingJob.process_type,
        ProcessingJob.status,
        ProcessingJob.current_step,
        ProcessingJob.progress_pct,
        ProcessingJob.error_message,
        ProcessingJob.created_at,
        ProcessingJob.updated_at,
        ProcessingJob.completed_at,
        ProcessingJob.priority,
        ProcessingJob.options,
        func.coalesce(ProcessingJob.filename, File.filename).label("filename"),
        func.coalesce(ProcessingJob.project_code, Project.project_code).label("project_code"),
        func.coalesce(ProcessingJob.chapter_number, ChapterInfo.chapters).label("chapter_number"),
        User.username.label("username"),
        User.first_name.label("first_name"),
        User.last_name.label("last_name"),
        User.role.label("user_role")
    ).outerjoin(File, ProcessingJob.file_id == File.id)\
     .outerjoin(Project, File.project_id == Project.id)\
     .outerjoin(ChapterInfo, File.chapter_id == ChapterInfo.id)\
     .outerjoin(User, ProcessingJob.user_id == User.id)

    if status_filter:
        query = query.filter(ProcessingJob.status == status_filter)

    jobs = query.order_by(
        ProcessingJob.status.in_(["pending", "processing"]).desc(),
        ProcessingJob.priority.desc(),
        ProcessingJob.created_at.desc()
    ).limit(limit).all()
    
    import json
    result = []
    for row in jobs:
        options_dict = None
        if row.options:
            if isinstance(row.options, str):
                try:
                    options_dict = json.loads(row.options)
                except Exception:
                    options_dict = {}
            elif isinstance(row.options, dict):
                options_dict = row.options

        user_display_name = f"{row.first_name or ''} {row.last_name or ''}".strip() or row.username

        result.append(schemas_v2.ProcessingJobListItem(
            id=row.id,
            file_id=row.file_id,
            process_type=row.process_type,
            status=row.status,
            current_step=row.current_step,
            progress_pct=row.progress_pct,
            error_message=row.error_message,
            created_at=row.created_at,
            updated_at=row.updated_at,
            completed_at=row.completed_at,
            filename=row.filename,
            project_code=row.project_code,
            chapter_number=row.chapter_number,
            priority=row.priority,
            options=options_dict,
            username=user_display_name,
            user_role=row.user_role
        ))
    return result


@router.post("/processing-jobs/{job_id}/cancel")
def api_v2_cancel_processing_job(
    job_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    from app.models import ProcessingJob
    import redis
    from app.core.config import get_settings

    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    if not job:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="JOB_NOT_FOUND",
            message="Processing job not found.",
        )

    job.status = "cancelled"
    job.error_message = "Cancelled by user"
    job.completed_at = datetime.now(timezone.utc)
    db.commit()

    # Force release InDesign Redis lock
    try:
        settings = get_settings()
        redis_client = redis.from_url(settings.REDIS_URL)
        redis_client.delete("indesign_conversion_lock")
    except Exception:
        pass

    return {"status": "cancelled", "job_id": job_id}


@router.post("/processing-jobs/{job_id}/priority")
def api_v2_update_job_priority(
    job_id: int,
    payload: schemas_v2.ProcessingJobPriorityUpdate,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    from app.models import ProcessingJob
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    if not job:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="JOB_NOT_FOUND",
            message="Processing job not found.",
        )

    job.priority = payload.priority
    db.commit()
    return {"status": "success", "job_id": job_id, "priority": payload.priority}


@router.get("/files/{file_id}/technical-review", response_model=schemas_v2.TechnicalScanResponse)
def api_v2_technical_scan(
    file_id: int,
    stylesheet_id: int | None = None,
    rescan: bool = Query(False, description="Force re-scan chapter manuscript from DOCX"),
    reload_rules: bool = Query(False, description="Force re-sync stylesheet from disk/DB"),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        _processing_check_permission(viewer, "technical")
        raw_scan = technical_editor_service.scan_errors(
            db,
            file_id=file_id,
            logger=logger,
            technical_editor_cls=TechnicalEditor,
            force_rescan=rescan,
        )
    except HTTPException as exc:
        code = "TECHNICAL_SCAN_FAILED"
        if exc.status_code == 401:
            code = "AUTH_REQUIRED"
        elif exc.status_code == 403:
            code = "PERMISSION_DENIED"
        elif exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    
    # Generate Collabora URL if available
    collabora_url = None
    try:
        editor_state = wopi_service.build_editor_page_state(
            db,
            file_id=file_id,
            collabora_public_url=COLLABORA_PUBLIC_URL,
            wopi_base_url=WOPI_BASE_URL,
            access_token=_editor_token(db, viewer, file_id),
        )
        collabora_url = editor_state.get("collabora_url")
    except Exception as e:
        logger.warning(f"Failed to generate Collabora launch URL: {e}")

    # Attach active stylesheet for this project (a Springer client without one gets the
    # Springer house-style stylesheet created and activated).
    active_stylesheet = None
    active_ss = None
    if file_record and file_record.project_id:
        if reload_rules:
            # Force re-sync stylesheet from disk (CE support/Style sheet template/stylesheet.json) or DB
            stylesheet_service.sync_stylesheet_from_ce_support(db, project_id=file_record.project_id)
        active_ss = stylesheet_service.ensure_publisher_stylesheet(db, project_id=file_record.project_id)

    # The chosen (or active) stylesheet decides every finding: the selected option is the
    # house style, other forms are errors with the selected form as the fix.
    findings = [dict(f) for f in raw_scan.get("findings", [])]
    applied_ss = active_ss
    if stylesheet_id and file_record:
        applied_ss = db.query(ProjectStylesheet).filter(
            ProjectStylesheet.id == stylesheet_id,
            ProjectStylesheet.project_id == file_record.project_id,
        ).first() or active_ss
    if applied_ss:
        active_stylesheet = stylesheet_service._serialize_stylesheet(applied_ss, db=db)
    if findings and applied_ss is not None:
        doc_path = None
        try:
            from app.domains.review.service import resolve_processed_target
            doc_path = os.path.abspath(resolve_processed_target(db, file_id=file_id)["processed_path"])
        except Exception as exc:
            logger.warning(f"Could not resolve document for style-profile rules: {exc}")
        findings = stylesheet_service.apply_stylesheet_to_findings(
            findings, applied_ss,
            rule_id_to_ia=raw_scan.get("ia_report", {}).get("rule_id_to_ia"),
            file_path=doc_path if doc_path and os.path.exists(doc_path) else None,
        )
        # Forms already in house style (the selected option) and rules switched off are not
        # errors: keep them out of the review list and the "Apply N changes" count.
        hidden = [f for f in findings if f.get("ce_status") in ("compliant", "off")]
        findings = [f for f in findings if f.get("ce_status") not in ("compliant", "off")]
        raw_scan["findings"] = findings
        from app.domains.processing.technical_editor_service import _map_findings_to_legacy_issues
        raw_scan["issues"] = _map_findings_to_legacy_issues(findings)
        stats = dict(raw_scan.get("stats") or {})
        stats["compliant_hidden"] = sum(1 for f in hidden if f.get("ce_status") == "compliant")
        stats["rule_off_hidden"] = sum(1 for f in hidden if f.get("ce_status") == "off")
        raw_scan["stats"] = stats

    # Accept / Ignore decisions kept on the server by a stable fingerprint: ignored points stay
    # hidden and completed ones stay done after saves, re-scans, reloads and on other machines.
    from app.services import te_decisions_service
    kept, ignored_hidden = te_decisions_service.annotate(file_id, list(raw_scan.get("findings") or []))
    raw_scan["findings"] = kept
    if ignored_hidden:
        stats = dict(raw_scan.get("stats") or {})
        stats["ignored_hidden"] = ignored_hidden
        raw_scan["stats"] = stats

    # Ensure inconsistencies is a dict (convert list to dict if needed)
    inconsistencies_data = raw_scan.get("inconsistencies", {})
    if isinstance(inconsistencies_data, list):
        inconsistencies_data = {}

    return schemas_v2.TechnicalScanResponse(
        file=_serialize_file_record(file_record, viewer=viewer),
        issues=raw_scan.get("issues", []),
        raw_scan=raw_scan.get("raw_scan", raw_scan),
        onlyoffice_available=bool(ONLYOFFICE_PUBLIC_URL),
        collabora_url=collabora_url,
        findings=raw_scan.get("findings", []),
        inconsistencies=inconsistencies_data,
        spelling_summary=raw_scan.get("spelling_summary", {}),
        ia_report=raw_scan.get("ia_report", {}),
        stats=raw_scan.get("stats", {}),
        active_stylesheet=active_stylesheet,
        engine_version=raw_scan.get("engine_version"),
        stylesheet_source=stylesheet_service.stylesheet_source(db, applied_ss) if applied_ss is not None else None,
    )


# --- Technical Review decisions (Accept / Ignore) and paragraph re-check ---
def _te_file_or_error(db: Session, user, file_id: int):
    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=401, detail="Not authenticated")
    _processing_check_permission(viewer, "technical")
    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")
    return viewer, file_record


@router.get("/files/{file_id}/technical-review/decisions")
def api_v2_te_decisions_get(file_id: int, db: Session = Depends(database.get_db),
                            user=Depends(get_current_user_from_cookie)):
    from app.services import te_decisions_service
    _te_file_or_error(db, user, file_id)
    return {"decisions": te_decisions_service.load(file_id)}


@router.post("/files/{file_id}/technical-review/decisions")
def api_v2_te_decisions_record(file_id: int, payload: dict = Body(...), db: Session = Depends(database.get_db),
                               user=Depends(get_current_user_from_cookie)):
    """Record decisions: {"items": [{"fingerprint", "action": "ignored"|"applied", "rule_id", "surface", "change_id"}]}."""
    from app.services import te_decisions_service
    viewer, _ = _te_file_or_error(db, user, file_id)
    items = [it for it in (payload.get("items") or []) if isinstance(it, dict)]
    data = te_decisions_service.record(file_id, items, user=getattr(viewer, "username", "") or "")
    return {"decisions": data}


@router.delete("/files/{file_id}/technical-review/decisions")
def api_v2_te_decisions_remove(file_id: int, payload: dict | None = Body(None), db: Session = Depends(database.get_db),
                               user=Depends(get_current_user_from_cookie)):
    """Remove decisions (Undo / Revert): {"fingerprints": [...]}; no body = remove all (reset)."""
    from app.services import te_decisions_service
    _te_file_or_error(db, user, file_id)
    fps = (payload or {}).get("fingerprints")
    data = te_decisions_service.remove(file_id, list(fps) if isinstance(fps, list) else None)
    return {"decisions": data}


@router.post("/files/{file_id}/technical-review/recheck")
def api_v2_te_recheck(file_id: int, payload: dict = Body(...), db: Session = Depends(database.get_db),
                      user=Depends(get_current_user_from_cookie)):
    """Re-run the Technical Edit rules on edited paragraphs (current editor text, unsaved edits included).

    Body: {"paragraphs": [{"para_index": int, "text": str, "style": str?}], "stylesheet_id": int?}.
    Returns the fresh findings for those paragraphs, decided by the stylesheet, with
    compliant / switched-off / ignored ones left out, exactly like the full review.
    """
    from app.services import te_decisions_service
    _, file_record = _te_file_or_error(db, user, file_id)
    paragraphs = [p for p in (payload.get("paragraphs") or []) if isinstance(p, dict)][:200]
    try:
        from app.processing.manuscript_core.analyzer import _run_all_rules
        from app.processing.manuscript_core.extractor import Segment, _classify_paragraph, build_segment_mask
    except ImportError:  # app/processing on sys.path
        from manuscript_core.analyzer import _run_all_rules  # type: ignore
        from manuscript_core.extractor import Segment, _classify_paragraph, build_segment_mask  # type: ignore

    findings: list[dict] = []
    for p in paragraphs:
        text = str(p.get("text") or "").rstrip()
        if not text.strip():
            continue
        style = str(p.get("style") or "")
        excluded, reason = _classify_paragraph(style, text)
        seg = Segment(
            chapter_index=1, chapter_name=os.path.splitext(file_record.filename or "")[0],
            source="table" if p.get("in_table") else "body", para_index=int(p.get("para_index") or 0),
            text=text, style=style, excluded=excluded, exclude_reason=reason,
            region="references" if reason == "reference" else ("table" if p.get("in_table") else "body"),
        )
        seg.mask = [True] * len(text) if excluded else build_segment_mask(text)
        findings.extend(f.to_dict() for f in _run_all_rules(seg))

    applied_ss = stylesheet_service.ensure_publisher_stylesheet(db, project_id=file_record.project_id) \
        if file_record.project_id else None
    sid = payload.get("stylesheet_id")
    if sid and file_record.project_id:
        applied_ss = db.query(ProjectStylesheet).filter(
            ProjectStylesheet.id == int(sid), ProjectStylesheet.project_id == file_record.project_id,
        ).first() or applied_ss
    if findings and applied_ss is not None:
        findings = stylesheet_service.apply_stylesheet_to_findings(findings, applied_ss)
        findings = [f for f in findings if f.get("ce_status") not in ("compliant", "off")]
    findings, _hidden = te_decisions_service.annotate(file_id, findings)
    return {"findings": findings, "para_indexes": [int(p.get("para_index") or 0) for p in paragraphs]}


# Excel export endpoints
@router.get("/files/{file_id}/technical-review/export/excel")
def api_v2_technical_export_excel(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    from app.processing.manuscript_core.exporters import build_combined_excel
    from starlette.responses import Response

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")

    scan_data = technical_editor_service.scan_errors(
        db,
        file_id=file_id,
        logger=logger,
        technical_editor_cls=TechnicalEditor,
    )

    excel_bytes = build_combined_excel(scan_data, job_id=str(file_id))
    filename = f"{Path(file_record.filename).stem}_consistency_report.xlsx"

    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(f"{filename}")},
    )


@router.get("/files/{file_id}/technical-review/export/ia-excel")
def api_v2_technical_export_ia_excel(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    from app.processing.manuscript_core.exporters import build_ia_excel
    from starlette.responses import Response

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")

    scan_data = technical_editor_service.scan_errors(
        db,
        file_id=file_id,
        logger=logger,
        technical_editor_cls=TechnicalEditor,
    )

    excel_bytes = build_ia_excel(scan_data, job_id=str(file_id))
    filename = f"{Path(file_record.filename).stem}_ia_report.xlsx"

    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition(f"{filename}")},
    )


@router.get("/files/{file_id}/technical-review/export/html")
def api_v2_technical_export_html(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    from app.utils.html_dashboard import build_html_dashboard
    from starlette.responses import Response

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        raise HTTPException(status_code=404, detail="File not found")

    scan_data = technical_editor_service.scan_errors(
        db,
        file_id=file_id,
        logger=logger,
        technical_editor_cls=TechnicalEditor,
    )

    html_content = build_html_dashboard(scan_data, file_record.filename)
    filename = f"{Path(file_record.filename).stem}_dashboard.html"

    return Response(
        content=html_content,
        media_type="text/html",
        headers={"Content-Disposition": content_disposition(f"{filename}")},
    )


@router.get("/files/{file_id}/technical-review/export")
def api_v2_technical_export(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        export_payload = structuring_review_service.get_export_payload(
            db,
            file_id=file_id,
            logger=logger,
        )
    except HTTPException as exc:
        code = "TECHNICAL_EXPORT_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "PROCESSED_FILE_MISSING" if "Processed file not found" in detail_message else "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )

    cleanup = None
    if export_payload.get("is_temp"):
        from starlette.background import BackgroundTask
        import os as _os
        tmp_path = export_payload["path"]
        cleanup = BackgroundTask(lambda: _os.path.exists(tmp_path) and _os.unlink(tmp_path))

    return FileResponse(
        path=export_payload["path"],
        filename=export_payload["filename"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=cleanup,
    )


@router.get("/projects/{project_id}/technical-review/export")
def api_v2_bulk_export_analysis(
    project_id: int,
    file_ids: str = "",  # comma-separated list e.g. "1,2,3"
    format: str = "excel",  # "excel" | "ia-excel" | "html"
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Pre-save consolidated export for a list of file IDs (no stylesheet required)."""
    from app.processing.manuscript_core.exporters import build_combined_excel, build_ia_excel
    from app.utils.html_dashboard import build_html_dashboard
    from starlette.responses import Response

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=401, detail="Authentication required.")

    ids = [int(x.strip()) for x in file_ids.split(",") if x.strip().isdigit()]
    if not ids:
        raise HTTPException(status_code=400, detail="No valid file_ids provided.")

    all_scan_data: list[dict] = []
    for fid in ids:
        file_record = db.query(models.File).filter(models.File.id == fid).first()
        if not file_record:
            continue
        try:
            scan_data = technical_editor_service.scan_errors(
                db, file_id=fid, logger=logger, technical_editor_cls=TechnicalEditor
            )
            all_scan_data.append(scan_data)
        except Exception:
            pass

    if not all_scan_data:
        raise HTTPException(status_code=422, detail="Could not scan any of the provided files.")

    merged = _merge_stylesheet_scan_data(all_scan_data)

    if format == "html":
        html_content = build_html_dashboard(merged, f"consolidated_{len(ids)}_files")
        return Response(
            content=html_content,
            media_type="text/html",
            headers={"Content-Disposition": content_disposition("consolidated_dashboard.html")},
        )
    elif format == "ia-excel":
        excel_bytes = build_ia_excel(merged, job_id=f"bulk_{project_id}")
        return Response(
            content=excel_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": content_disposition("consolidated_ia_report.xlsx")},
        )
    else:
        excel_bytes = build_combined_excel(merged, job_id=f"bulk_{project_id}")
        return Response(
            content=excel_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": content_disposition("consolidated_consistency_report.xlsx")},
        )


@router.post(
    "/projects/{project_id}/stylesheets/parse-docx",
    response_model=schemas_v2.DocxStylesheetParseResponse,
)
async def api_v2_parse_docx_stylesheet(
    project_id: int,
    file: UploadFile = FastAPIFile(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Parses an editorial stylesheet (.docx) file and returns structured rule recommendations."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    filename = file.filename or ""
    if not filename.lower().endswith(".docx"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_TYPE",
            message="Please upload a Microsoft Word document (.docx).",
        )

    try:
        content_bytes = await file.read()
        from app.processing.manuscript_core.parsers.docx_stylesheet_parser import DocxStylesheetParser
        parser = DocxStylesheetParser()
        result = parser.parse(content_bytes)
        if isinstance(result, dict) and "matched_ce_rules" in result and isinstance(result["matched_ce_rules"], dict):
            result["matched_ce_rules"] = {str(k): v for k, v in result["matched_ce_rules"].items()}
        return schemas_v2.DocxStylesheetParseResponse(**result)
    except Exception as e:
        logger.error(f"Failed to parse docx stylesheet: {e}", exc_info=True)
        return _error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="PARSE_FAILED",
            message=f"Failed to parse editorial style sheet: {str(e)}",
        )


@router.get("/projects/{project_id}/stylesheets/{stylesheet_id}/style-sheet.docx")
def api_v2_download_style_sheet_docx(
    project_id: int,
    stylesheet_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """The S4C Editorial Style Sheet (.docx) of a stylesheet, built from its current stylesheet.json payload."""
    from starlette.responses import Response
    from app.domains.projects.models import Project
    from app.services.stylesheet_docx_export import build_style_sheet_docx

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=401, detail="Authentication required.")
    ss = (
        db.query(ProjectStylesheet)
        .filter(ProjectStylesheet.id == stylesheet_id, ProjectStylesheet.project_id == project_id)
        .first()
    )
    if not ss:
        raise HTTPException(status_code=404, detail="Stylesheet not found.")
    project = db.query(Project).filter(Project.id == project_id).first()
    content = build_style_sheet_docx(stylesheet_service.stylesheet_json_payload(db, ss), project or {})
    code = re.sub(r"[^A-Za-z0-9_\-]", "_", (project.project_code if project and project.project_code else f"stylesheet_{ss.id}"))
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": content_disposition(f"{code}_Editorial_Style_Sheet.docx")},
    )


# --- Import edits made to the Editorial Style Sheet (.docx) back into the stylesheet ---
def _project_stylesheet_or_404(db: Session, project_id: int, stylesheet_id: int) -> ProjectStylesheet:
    ss = (
        db.query(ProjectStylesheet)
        .filter(ProjectStylesheet.id == stylesheet_id, ProjectStylesheet.project_id == project_id)
        .first()
    )
    if not ss:
        raise HTTPException(status_code=404, detail="Stylesheet not found.")
    return ss


def _docx_import_source(db: Session, project_id: int, source: str, upload_token: str | None,
                        filename: str | None) -> bytes:
    if source == "upload":
        content = stylesheet_service.load_docx_upload(upload_token or "")
        if content is None:
            raise HTTPException(status_code=410, detail="The uploaded file has expired. Upload it again.")
        return content
    path = stylesheet_service.ce_support_docx_path(db, project_id=project_id, filename=filename or "")
    if not path:
        raise HTTPException(status_code=404, detail="Style sheet .docx not found in CE support.")
    with open(path, "rb") as f:
        return f.read()


@router.get(
    "/projects/{project_id}/stylesheets/docx-import/pending",
    response_model=schemas_v2.DocxImportPendingResponse,
)
def api_v2_docx_import_pending(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Edited Editorial Style Sheets (.docx) in CE support with changes not yet reviewed."""
    if not _require_cookie_user(user):
        raise HTTPException(status_code=401, detail="Authentication required.")
    items = stylesheet_service.docx_pending_changes(db, project_id=project_id)
    return schemas_v2.DocxImportPendingResponse(items=items)


@router.post(
    "/projects/{project_id}/stylesheets/{stylesheet_id}/docx-import/preview",
    response_model=schemas_v2.DocxImportPreviewResponse,
)
async def api_v2_docx_import_preview(
    project_id: int,
    stylesheet_id: int,
    file: UploadFile | None = FastAPIFile(None),
    source: str = Form("upload"),
    filename: str | None = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Changes between an edited .docx (uploaded, or found in CE support) and the stylesheet. Saves nothing."""
    from app.services.stylesheet_docx_import import DocxImportError

    if not _require_cookie_user(user):
        raise HTTPException(status_code=401, detail="Authentication required.")
    ss = _project_stylesheet_or_404(db, project_id, stylesheet_id)
    token = None
    if source == "upload":
        if file is None or not (file.filename or "").lower().endswith(".docx"):
            raise HTTPException(status_code=400, detail="Please upload a Microsoft Word document (.docx).")
        content = await file.read()
        if len(content) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="The file is larger than 20 MB.")
        name = file.filename or "style_sheet.docx"
    elif source == "ce_support":
        content = _docx_import_source(db, project_id, source, None, filename)
        name = filename or ""
    else:
        raise HTTPException(status_code=400, detail="source must be 'upload' or 'ce_support'.")
    try:
        result = stylesheet_service.preview_docx_import(db, ss, content)
    except DocxImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.error("Style sheet .docx import preview failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=422, detail=f"Could not read the style sheet: {exc}")
    if source == "upload":
        token = stylesheet_service.store_docx_upload(content)
    return schemas_v2.DocxImportPreviewResponse(
        source=source, upload_token=token, filename=name, format=result["format"], stylesheet_id=ss.id,
        exported_from_id=result.get("stylesheet_id"), base_hash=result.get("base_hash"),
        current_hash=stylesheet_service._stylesheet_hash(ss), stale=result["stale"], snapshot=result["snapshot"],
        changes=result["changes"], warnings=result["warnings"],
    )


@router.post(
    "/projects/{project_id}/stylesheets/{stylesheet_id}/docx-import/apply",
    response_model=schemas_v2.DocxImportApplyResponse,
)
def api_v2_docx_import_apply(
    project_id: int,
    stylesheet_id: int,
    payload: schemas_v2.DocxImportApplyRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Apply the accepted changes; stylesheet.json and the .docx are regenerated."""
    from app.services.stylesheet_docx_import import DocxImportError

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=401, detail="Authentication required.")
    ss = _project_stylesheet_or_404(db, project_id, stylesheet_id)
    if not payload.accepted:
        raise HTTPException(status_code=400, detail="Select at least one change to apply.")
    content = _docx_import_source(db, project_id, payload.source, payload.upload_token, payload.filename)
    try:
        ss, applied = stylesheet_service.apply_docx_import(
            db, ss, content, accepted=payload.accepted, resolutions=payload.resolutions,
            source=payload.source, user_label=getattr(viewer, "username", "") or "",
        )
    except DocxImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return schemas_v2.DocxImportApplyResponse(
        stylesheet=stylesheet_service._serialize_stylesheet(ss, db=db), applied=[c["id"] for c in applied],
    )


@router.post("/projects/{project_id}/stylesheets/{stylesheet_id}/docx-import/dismiss")
def api_v2_docx_import_dismiss(
    project_id: int,
    stylesheet_id: int,
    payload: schemas_v2.DocxImportDismissRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Stop reporting an edited .docx in CE support as pending, without changing the stylesheet."""
    if not _require_cookie_user(user):
        raise HTTPException(status_code=401, detail="Authentication required.")
    ss = _project_stylesheet_or_404(db, project_id, stylesheet_id)
    content = _docx_import_source(db, project_id, "ce_support", None, payload.filename)
    stylesheet_service.mark_docx_handled(db, ss, stylesheet_service._sha256(content))
    return {"status": "ok"}


@router.get("/projects/{project_id}/stylesheets/{stylesheet_id}/export")
def api_v2_export_stylesheet_report(
    project_id: int,
    stylesheet_id: int,
    format: str = "excel",  # "excel" | "ia-excel" | "html"
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Merged export across all files that were used to build a stylesheet."""
    from app.processing.manuscript_core.exporters import build_combined_excel, build_ia_excel
    from app.utils.html_dashboard import build_html_dashboard
    from starlette.responses import Response

    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=401, detail="Authentication required.")

    ss = (
        db.query(ProjectStylesheet)
        .filter(
            ProjectStylesheet.id == stylesheet_id,
            ProjectStylesheet.project_id == project_id,
        )
        .first()
    )
    if not ss:
        raise HTTPException(status_code=404, detail="Stylesheet not found.")

    import json as _json
    file_ids: list[int] = _json.loads(ss.analyzed_file_ids or "[]")
    if not file_ids:
        raise HTTPException(status_code=404, detail="No analyzed files stored for this stylesheet.")

    # Scan each file and collect results
    all_scan_data: list[dict] = []
    filenames: list[str] = []
    for fid in file_ids:
        file_record = db.query(models.File).filter(models.File.id == fid).first()
        if not file_record:
            continue
        filenames.append(file_record.filename)
        try:
            scan_data = technical_editor_service.scan_errors(
                db, file_id=fid, logger=logger, technical_editor_cls=TechnicalEditor
            )
            all_scan_data.append(scan_data)
        except Exception:
            pass

    if not all_scan_data:
        raise HTTPException(status_code=422, detail="Could not scan any of the stored files.")

    # Merge all scan results into one combined dict
    merged = _merge_stylesheet_scan_data(all_scan_data)
    stylesheet_name = ss.name.replace(" ", "_")

    if format == "html":
        combined_filename = ", ".join(filenames)
        html_content = build_html_dashboard(merged, combined_filename)
        return Response(
            content=html_content,
            media_type="text/html",
            headers={"Content-Disposition": content_disposition(f"{stylesheet_name}_dashboard.html")},
        )
    elif format == "ia-excel":
        excel_bytes = build_ia_excel(merged, job_id=str(stylesheet_id))
        return Response(
            content=excel_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": content_disposition(f"{stylesheet_name}_ia_report.xlsx")},
        )
    else:
        excel_bytes = build_combined_excel(merged, job_id=str(stylesheet_id))
        return Response(
            content=excel_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": content_disposition(f"{stylesheet_name}_consistency_report.xlsx")},
        )


def _merge_stylesheet_scan_data(scan_data_list: list[dict]) -> dict:
    """Merge multiple per-file scan results into one combined dict for bulk export."""
    if len(scan_data_list) == 1:
        return scan_data_list[0]

    merged_findings: list[dict] = []
    merged_chapters: list[dict] = []
    merged_ia_rows: list[dict] = []
    merged_inconsistencies: list[dict] = []
    chapter_offset = 0

    for scan_data in scan_data_list:
        chapters = scan_data.get("chapters") or []
        findings = scan_data.get("findings") or []
        ia_report = scan_data.get("ia_report") or {}
        ia_rows = ia_report.get("rows") or []

        for f in findings:
            f_copy = dict(f)
            f_copy["chapter_index"] = (f.get("chapter_index") or 0) + chapter_offset
            merged_findings.append(f_copy)

        for i, ch in enumerate(chapters):
            ch_copy = dict(ch)
            ch_copy["index"] = i + chapter_offset
            merged_chapters.append(ch_copy)

        merged_ia_rows.extend(ia_rows)
        merged_inconsistencies.extend(scan_data.get("inconsistencies") or [])
        chapter_offset += len(chapters)

    # Aggregate category totals
    category_totals: dict[str, int] = {}
    for sd in scan_data_list:
        for cat, cnt in (sd.get("category_totals") or {}).items():
            category_totals[cat] = category_totals.get(cat, 0) + cnt

    first = scan_data_list[0]
    return {
        "meta": {
            "chapter_count": len(merged_chapters),
            "total_words": sum((sd.get("meta") or {}).get("total_words", 0) for sd in scan_data_list),
            "total_findings": len(merged_findings),
            "total_inconsistencies": len(merged_inconsistencies),
        },
        "chapters": merged_chapters,
        "findings": merged_findings,
        "inconsistencies": merged_inconsistencies,
        "ia_report": {"rows": merged_ia_rows},
        "category_totals": category_totals,
        "spelling_summary": (first.get("meta") or {}).get("spelling_summary") or first.get("spelling_summary") or {},
        "spelling_profile": {},
    }


@router.post("/files/{file_id}/technical-review/apply", response_model=schemas_v2.TechnicalApplyResponse)
def api_v2_technical_apply(
    file_id: int,
    payload: schemas_v2.TechnicalApplyRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    _ensure_chapter_writable(db, viewer, file_id=file_id)

    try:
        _processing_check_permission(viewer, "technical")
        apply_result = technical_editor_service.apply_edits(
            db,
            file_id=file_id,
            replacements=payload.replacements,
            selected_findings=payload.selected_findings,
            highlight_findings=payload.highlight_findings,
            username=viewer.username,
            logger=logger,
            technical_editor_cls=TechnicalEditor,
        )
    except HTTPException as exc:
        code = "TECHNICAL_APPLY_FAILED"
        if exc.status_code == 401:
            code = "AUTH_REQUIRED"
        elif exc.status_code == 403:
            code = "PERMISSION_DENIED"
        elif exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )

    new_file = db.query(models.File).filter(models.File.id == apply_result["new_file_id"]).first()
    return schemas_v2.TechnicalApplyResponse(
        source_file_id=file_id,
        new_file_id=apply_result["new_file_id"],
        new_file=_serialize_file_record(new_file, viewer=viewer),
    )


@router.get("/files/{file_id}/xhtml")
def api_v2_get_file_xhtml(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found",
        )

    # Read the current processed DOCX (falls back to the original upload when
    # none exists yet) — the same convention save_xhtml_and_convert already
    # uses for this file's plain save, so the editor and Technical Review's
    # scan/apply agree on which document is "current".
    resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
    file_path = os.path.abspath(resolved["processed_path"])
    if not os.path.exists(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PHYSICAL_FILE_MISSING",
            message="Physical file missing on disk",
        )

    dir_name = os.path.dirname(file_path)
    base_name = os.path.splitext(os.path.basename(file_path))[0]
    xhtml_dir = os.path.join(dir_name, "xhtml")
    xhtml_path = os.path.join(xhtml_dir, f"{base_name}.html")

    # Use cached XHTML if the file on disk hasn't changed since the XHTML was last written
    file_mtime = os.path.getmtime(file_path)
    if os.path.exists(xhtml_path) and os.path.getmtime(xhtml_path) >= file_mtime:
        logger.info(f"Serving cached XHTML for file {file_id}")
    else:
        # Use DocxToXhtmlRunsEngine to preserve track changes, highlights, math, and run bookmarks
        from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
        try:
            os.makedirs(os.path.dirname(xhtml_path), exist_ok=True)
            engine = DocxToXhtmlRunsEngine()
            content = engine.convert(file_path, file_id=file_id)
            with open(xhtml_path, "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as e:
            return _error_response(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                code="XHTML_GENERATION_FAILED",
                message=f"Failed to generate XHTML representation: {str(e)}",
            )

    try:
        with open(xhtml_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="XHTML_READ_FAILED",
            message=f"Failed to read converted XHTML: {str(e)}",
        )

    return {"content": content, "filename": file_record.filename}


def _save_author(stage, viewer) -> str:
    """Fallback Word author for untagged tracked changes: S4c_<first_name> on TE/LE, else stage."""
    from app.core.review_stages import human_author, normalize_stage, stage_author
    norm = normalize_stage(stage)
    if norm in ("te", "le") and viewer is not None:
        return human_author(viewer)
    return stage_author(stage, default=None) or human_author(viewer, default="S4c")


def _audit_save(db, viewer, file_id: int, payload, result=None) -> None:
    detail = None if payload.track_changes is not False else "Track Changes OFF"
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=payload.stage, action="save" if detail is None else "edit_tc_off",
        user=viewer, detail=detail,
    )
    # Footnotes / endnotes added, deleted or renumbered by this save
    for ev in (result or {}).get("note_events") or []:
        structuring_review_service.record_review_audit(
            db, file_id=file_id, stage=payload.stage, action=ev.get("action") or "note",
            user=viewer, detail=ev.get("detail"),
        )


@router.post("/files/{file_id}/xhtml/save")
def api_v2_save_file_xhtml(
    file_id: int,
    payload: schemas_v2.XhtmlSaveRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    _ensure_chapter_writable(db, viewer, file_id=file_id)
    _editor_save_guard(db, viewer, file_id)
    try:
        result = structuring_review_service.save_xhtml_and_convert(
            db,
            file_id=file_id,
            html_content=payload.html_content,
            username=_save_author(payload.stage, viewer),
            uploaded_by_id=getattr(viewer, "id", None),
            logger=logger,
        )
        _editor_save_done(db, viewer, file_id, result.get("file_id"))
        _audit_save(db, viewer, file_id, payload, result)
        structuring_review_service.invalidate_ref_review_cache(
            structuring_review_service.resolve_processed_target(db, file_id=file_id)["processed_path"],
            logger=logger,
        )
        return {"status": "ok", "file_id": result["file_id"]}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Unexpected error saving XHTML: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/files/{file_id}/xhtml-runs")
def api_v2_get_file_xhtml_runs(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Run-anchored XHTML for the formatting-preserving WYSIWYG editor."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    try:
        result = structuring_review_service.get_file_xhtml_runs(db, file_id=file_id, logger=logger)
        return {"content": result["content"], "filename": result["filename"]}
    except HTTPException:
        raise
    except Exception as exc:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="XHTML_RUNS_GENERATION_FAILED",
            message=str(exc),
        )


@router.post("/files/{file_id}/xhtml-runs/save")
def api_v2_save_file_xhtml_runs(
    file_id: int,
    payload: schemas_v2.XhtmlSaveRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Delta-patch save: apply only changed runs/marks back into a new DOCX version."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    _ensure_chapter_writable(db, viewer, file_id=file_id)
    _editor_save_guard(db, viewer, file_id)
    try:
        result = structuring_review_service.save_xhtml_delta_and_convert(
            db,
            file_id=file_id,
            html_content=payload.html_content,
            username=_save_author(payload.stage, viewer),
            uploaded_by_id=getattr(viewer, "id", None),
            logger=logger,
        )
        _editor_save_done(db, viewer, file_id, result.get("file_id"))
        _audit_save(db, viewer, file_id, payload, result)
        # Invalidate the reference review cache so next load is fresh
        structuring_review_service.invalidate_ref_review_cache(
            structuring_review_service.resolve_processed_target(db, file_id=file_id)["processed_path"],
            logger=logger,
        )
        return {"status": "ok", "file_id": result["file_id"]}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Unexpected error in delta save: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))

@router.get("/files/{file_id}/asset/{asset_path:path}")
def api_v2_get_file_asset(
    file_id: int,
    asset_path: str,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """
    Stream an image asset associated with a file's chapter (artfile, Links, Proof).
    Automatically resolves .eps files to matching .png/.jpg or converts EPS to PNG.
    """
    from fastapi.responses import FileResponse
    import mimetypes
    from app.services.file_service import UPLOAD_DIR
    from app.domains.review.service import resolve_processed_target

    clean_asset_name = os.path.basename(asset_path).strip()
    if not clean_asset_name:
        raise HTTPException(status_code=400, detail="Invalid asset name")

    try:
        file_record = db.query(models.File).filter(models.File.id == file_id).first()
        if not file_record:
            raise HTTPException(status_code=404, detail="File not found")

        project = db.query(models.Project).filter(models.Project.id == file_record.project_id).first()
        chapter = db.query(models.ChapterInfo).filter(models.ChapterInfo.id == file_record.chapter_id).first()
        if not project or not chapter:
            raise HTTPException(status_code=404, detail="Project or Chapter not found")

        chapter_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code, chapter.chapters)

        # The Art track (chapter Art folder or project-level "Book 00 - Art/Art") is
        # the home for art; legacy adjacent folders stay as fallbacks.
        from app.services.file_service import resolve_chapter_art_folder
        try:
            resolved_art_dir = resolve_chapter_art_folder(
                os.path.dirname(chapter_dir), chapter_dir, chapter.chapters
            )
        except Exception:
            resolved_art_dir = None

        candidate_folders = [
            *([resolved_art_dir] if resolved_art_dir else []),
            os.path.join(chapter_dir, "artfile"),
            os.path.join(chapter_dir, "Links"),
            os.path.join(chapter_dir, "Art"),
            os.path.join(chapter_dir, "Proof"),
            os.path.join(chapter_dir, "InDesign", "artfile"),
            os.path.join(chapter_dir, "InDesign", "Links"),
            chapter_dir,
        ]

        base_name_no_ext = os.path.splitext(clean_asset_name)[0]
        target_disk_file = None

        # Check exact match first
        for folder in candidate_folders:
            if os.path.exists(folder):
                test_p = os.path.join(folder, clean_asset_name)
                if os.path.exists(test_p) and os.path.isfile(test_p):
                    target_disk_file = test_p
                    break

        # Check raster variants (.png, .jpg, .jpeg, .webp) if missing or if .eps
        if not target_disk_file or clean_asset_name.lower().endswith(".eps"):
            for ext_variant in [".png", ".jpg", ".jpeg", ".webp", ".svg"]:
                variant_name = base_name_no_ext + ext_variant
                for folder in candidate_folders:
                    if os.path.exists(folder):
                        test_p = os.path.join(folder, variant_name)
                        if os.path.exists(test_p) and os.path.isfile(test_p):
                            target_disk_file = test_p
                            break
                if target_disk_file:
                    break

        # Fallback 1: search project directory recursively for asset file or raster variants
        if not target_disk_file or not os.path.exists(target_disk_file):
            search_names = [clean_asset_name]
            if clean_asset_name.lower().endswith(".eps"):
                search_names.extend([base_name_no_ext + ext for ext in [".png", ".jpg", ".jpeg", ".webp", ".svg"]])
            
            project_dir = os.path.join(UPLOAD_DIR, project.client_name or "unknown", project.code) if project else None
            if project_dir and os.path.exists(project_dir):
                for root, _, files in os.walk(project_dir):
                    lower_files = {f.lower(): f for f in files}
                    for sn in search_names:
                        if sn.lower() in lower_files:
                            target_disk_file = os.path.join(root, lower_files[sn.lower()])
                            break
                    if target_disk_file:
                        break

        # Fallback 2: search global UPLOAD_DIR recursively if file_id belong to another chapter/project
        if not target_disk_file or not os.path.exists(target_disk_file):
            search_names = [clean_asset_name]
            if clean_asset_name.lower().endswith(".eps"):
                search_names.extend([base_name_no_ext + ext for ext in [".png", ".jpg", ".jpeg", ".webp", ".svg"]])
            if os.path.exists(UPLOAD_DIR):
                for root, _, files in os.walk(UPLOAD_DIR):
                    lower_files = {f.lower(): f for f in files}
                    for sn in search_names:
                        if sn.lower() in lower_files:
                            target_disk_file = os.path.join(root, lower_files[sn.lower()])
                            break
                    if target_disk_file:
                        break

        # On-the-fly EPS to PNG conversion using PIL/PyMuPDF if no pre-converted image exists
        if target_disk_file and target_disk_file.lower().endswith(".eps"):
            png_cache_file = target_disk_file + ".converted.png"
            if os.path.exists(png_cache_file):
                return FileResponse(png_cache_file, media_type="image/png")
            try:
                from PIL import Image
                im = Image.open(target_disk_file)
                if hasattr(im, "load"):
                    try:
                        im.load()
                    except Exception:
                        pass
                im.convert("RGB").save(png_cache_file, "PNG")
                return FileResponse(png_cache_file, media_type="image/png")
            except Exception as conv_err:
                logger.warning(f"PIL EPS to PNG conversion failed for {target_disk_file}: {conv_err}")
                try:
                    import pymupdf
                    doc = pymupdf.open(target_disk_file)
                    page = doc[0]
                    pix = page.get_pixmap(dpi=150)
                    pix.save(png_cache_file)
                    return FileResponse(png_cache_file, media_type="image/png")
                except Exception as conv_err2:
                    logger.warning(f"PyMuPDF EPS conversion fallback failed for {target_disk_file}: {conv_err2}")

        if not target_disk_file or not os.path.exists(target_disk_file):
            raise HTTPException(status_code=404, detail=f"Image asset '{clean_asset_name}' not found")

        mime_type, _ = mimetypes.guess_type(target_disk_file)
        if not mime_type:
            mime_type = "image/png" if target_disk_file.lower().endswith(".png") else "application/octet-stream"

        return FileResponse(target_disk_file, media_type=mime_type)

    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Failed to serve asset {asset_path} for file {file_id}: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ── Comments CRUD ───────────────────────────────────────────────────────────
# Comments are attached to a File via a UUID generated client-side. The same
# UUID appears in saved HTML as `<span data-comment-id="UUID">…</span>`, so the
# DOCX export pipeline can pair each highlighted range with its metadata.

def _serialize_comment(c: "models.Comment") -> dict:
    def _iso(d):
        if not d:
            return ""
        return (d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d).isoformat()
    return {
        "comment_uuid": c.comment_uuid,
        "text": c.text or "",
        "author_id": c.author_id,
        "author_name": c.author_name or "",
        "created_at": _iso(c.created_at),
        "updated_at": _iso(c.updated_at),
        "resolved": bool(c.resolved),
        "parent_uuid": c.parent_uuid,
        "origin": c.origin,
        "stage": c.stage,
        "created_by_name": c.created_by_name,
        "word_date": c.word_date,
        "deleted": c.deleted_at is not None,
        "deleted_by_name": c.deleted_by_name,
        "deleted_stage": c.deleted_stage,
    }


def _comment_viewer(user):
    viewer = _require_cookie_user(user)
    if not viewer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return viewer


def _viewer_name(viewer) -> str:
    return get_user_full_name(viewer) or getattr(viewer, "username", "") or ""


def _comment_author(stage, viewer) -> str:
    """Word author of a comment written on a review page: the stage name (S4c_TE ...)."""
    from app.core.review_stages import stage_author
    return stage_author(stage, default=None) or _viewer_name(viewer)


def _get_comment(db, file_id: int, comment_uuid: str):
    row = (
        db.query(models.Comment)
        .filter(models.Comment.file_id == file_id, models.Comment.comment_uuid == comment_uuid)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Comment not found")
    return row


@router.get("/files/{file_id}/comments")
def api_v2_list_file_comments(
    file_id: int,
    include_deleted: bool = False,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """All comments of the file: Word originals, page comments and replies (flat; replies
    carry parent_uuid). Deleted comments only with include_deleted=1 (to restore them)."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    q = db.query(models.Comment).filter(models.Comment.file_id == file_id)
    if not include_deleted:
        q = q.filter(models.Comment.deleted_at.is_(None))
    rows = q.order_by(models.Comment.created_at.asc(), models.Comment.id.asc()).all()
    return {"comments": [_serialize_comment(c) for c in rows]}


@router.post("/files/{file_id}/comments")
def api_v2_create_file_comment(
    file_id: int,
    payload: schemas_v2.CommentCreateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _comment_viewer(user)
    if not db.query(models.File).filter(models.File.id == file_id).first():
        raise HTTPException(status_code=404, detail="File not found")

    existing = (
        db.query(models.Comment)
        .filter(models.Comment.file_id == file_id, models.Comment.comment_uuid == payload.comment_uuid)
        .first()
    )
    if existing:
        # Idempotent create - return what's there. Lets the editor retry safely.
        return _serialize_comment(existing)

    from app.core.review_stages import normalize_stage
    stage = normalize_stage(payload.stage)
    row = models.Comment(
        file_id=file_id,
        comment_uuid=payload.comment_uuid,
        text=payload.text or "",
        author_id=getattr(viewer, "id", None),
        author_name=_comment_author(payload.stage, viewer),
        created_by_name=_viewer_name(viewer),
        origin=f"page:{stage}" if stage else "page",
        stage=stage,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=stage, action="add_comment", user=viewer, comment_uuid=row.comment_uuid)
    return _serialize_comment(row)


@router.post("/files/{file_id}/comments/{comment_uuid}/replies")
def api_v2_reply_file_comment(
    file_id: int,
    comment_uuid: str,
    payload: schemas_v2.CommentReplyRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Reply to a comment (Word shows it as a reply under the comment)."""
    viewer = _comment_viewer(user)
    parent = _get_comment(db, file_id, comment_uuid)
    if parent.parent_uuid:  # reply to a reply -> same thread
        parent = _get_comment(db, file_id, parent.parent_uuid)
    existing = (
        db.query(models.Comment)
        .filter(models.Comment.file_id == file_id, models.Comment.comment_uuid == payload.comment_uuid)
        .first()
    )
    if existing:
        return _serialize_comment(existing)
    from app.core.review_stages import normalize_stage
    stage = normalize_stage(payload.stage)
    row = models.Comment(
        file_id=file_id,
        comment_uuid=payload.comment_uuid,
        text=payload.text or "",
        author_id=getattr(viewer, "id", None),
        author_name=_comment_author(payload.stage, viewer),
        created_by_name=_viewer_name(viewer),
        origin=f"page:{stage}" if stage else "page",
        stage=stage,
        parent_uuid=parent.comment_uuid,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=stage, action="reply", user=viewer, comment_uuid=row.comment_uuid)
    return _serialize_comment(row)


@router.patch("/files/{file_id}/comments/{comment_uuid}")
def api_v2_update_file_comment(
    file_id: int,
    comment_uuid: str,
    payload: schemas_v2.CommentUpdateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _comment_viewer(user)
    row = _get_comment(db, file_id, comment_uuid)
    action = "edit_comment"
    if payload.text is not None:
        row.text = payload.text
    if payload.resolved is not None:
        row.resolved = payload.resolved
        action = "resolve" if payload.resolved else "reopen"
    db.commit()
    db.refresh(row)
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=payload.stage, action=action, user=viewer, comment_uuid=comment_uuid)
    return _serialize_comment(row)


@router.delete("/files/{file_id}/comments/{comment_uuid}")
def api_v2_delete_file_comment(
    file_id: int,
    comment_uuid: str,
    stage: str | None = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Soft delete (any page may delete any comment, also the author's): the comment and its
    replies leave the Word file on the next save, and can be restored until export."""
    viewer = _comment_viewer(user)
    row = (
        db.query(models.Comment)
        .filter(models.Comment.file_id == file_id, models.Comment.comment_uuid == comment_uuid)
        .first()
    )
    if not row:
        return {"status": "ok"}
    from app.core.review_stages import normalize_stage
    now = datetime.now(timezone.utc)
    who = _viewer_name(viewer)
    replies = (
        db.query(models.Comment)
        .filter(models.Comment.file_id == file_id, models.Comment.parent_uuid == comment_uuid,
                models.Comment.deleted_at.is_(None))
        .all()
    )
    for r in [row, *replies]:
        if r.deleted_at is None:
            r.deleted_at = now
            r.deleted_by_name = who
            r.deleted_stage = normalize_stage(stage)
    db.commit()
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=stage, action="delete_comment", user=viewer, comment_uuid=comment_uuid,
        detail=f"by {row.author_name}" if row.author_name else None)
    return {"status": "ok", "deleted": [r.comment_uuid for r in [row, *replies]]}


@router.post("/files/{file_id}/comments/{comment_uuid}/restore")
def api_v2_restore_file_comment(
    file_id: int,
    comment_uuid: str,
    stage: str | None = None,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Undo a delete (until the file is exported): the comment and the replies deleted with it."""
    viewer = _comment_viewer(user)
    row = _get_comment(db, file_id, comment_uuid)
    stamp = row.deleted_at
    restored = [row]
    if stamp is not None:
        restored += (
            db.query(models.Comment)
            .filter(models.Comment.file_id == file_id, models.Comment.parent_uuid == comment_uuid,
                    models.Comment.deleted_at == stamp)
            .all()
        )
    for r in restored:
        r.deleted_at = None
        r.deleted_by_name = None
        r.deleted_stage = None
    db.commit()
    db.refresh(row)
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=stage, action="restore_comment", user=viewer, comment_uuid=comment_uuid)
    return _serialize_comment(row)


@router.get("/files/{file_id}/review-history")
def api_v2_review_history(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Stage history: who did what on which review page (newest first)."""
    _comment_viewer(user)
    from app.core.review_stages import STAGE_AUTHOR, STAGE_LABEL

    def _iso(d):
        if not d:
            return ""
        return (d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d).isoformat()

    rows = (
        db.query(models.ReviewChangeAudit)
        .filter(models.ReviewChangeAudit.file_id == file_id)
        .order_by(models.ReviewChangeAudit.at.desc(), models.ReviewChangeAudit.id.desc())
        .limit(500)
        .all()
    )
    return {"events": [{
        "stage": r.stage,
        "stage_label": STAGE_LABEL.get(r.stage or "", r.stage or ""),
        "stage_author": STAGE_AUTHOR.get(r.stage or ""),
        "action": r.action,
        "comment_uuid": r.comment_uuid,
        "change_id": r.change_id,
        "detail": r.detail,
        "user_name": r.user_name,
        "at": _iso(r.at),
    } for r in rows]}


@router.post("/files/{file_id}/changes/resolve")
def api_v2_resolve_tracked_changes(
    file_id: int,
    payload: schemas_v2.ChangesResolveRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Accept or reject tracked changes in the saved .docx (for files that are not open in an
    editor), selected by Word revision id, author or stage. Creates a new file version."""
    viewer = _comment_viewer(user)
    _ensure_chapter_writable(db, viewer, file_id=file_id)
    result = structuring_review_service.resolve_tracked_changes(
        db, file_id=file_id, action=payload.action, change_ids=payload.change_ids, authors=payload.authors,
        stages=payload.stages, user=viewer, logger=logger,
    )
    detail = f"{result.get('count', 0)} change(s)"
    if payload.authors:
        detail += " by " + ", ".join(payload.authors)
    if payload.stages:
        detail += " of stage " + ", ".join(payload.stages)
    structuring_review_service.record_review_audit(
        db, file_id=file_id, stage=payload.stage, action=payload.action, user=viewer, detail=detail)
    return result


def _para_to_html(para) -> str:
    """Convert a docx paragraph to HTML string."""
    import html
    result = []
    for run in para.runs:
        text = run.text
        if not text:
            continue
        tag = "span"
        if run.bold:
            tag = "strong"
        elif run.italic:
            tag = "em"
        elif run.underline:
            tag = "u"
        result.append(f"<{tag}>{html.escape(text)}</{tag}>")
    if not result:
        return f"<p>{html.escape(para.text)}</p>"
    return f"<p>{''.join(result)}</p>"


def _table_to_html(table) -> str:
    """Convert a docx table to HTML string."""
    import html
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            text = "".join(p.text for p in cell.paragraphs)
            cells.append(f"<td>{html.escape(text)}</td>")
        rows.append(f"<tr>{''.join(cells)}</tr>")
    return f"<table><tbody>{''.join(rows)}</tbody></table>"


def _extract_structured_blocks_from_docx(file_path: str) -> tuple[list[dict], list[str]]:
    """
    Extract structured blocks from DOCX with style names.
    Returns: (blocks, available_styles)
    """
    import docx
    from lxml import etree

    doc = docx.Document(file_path)
    blocks = []
    available_styles_set = set()
    idx = 0

    # Extract paragraphs and tables from body
    for elem in doc.element.body:
        tag = etree.QName(elem.tag).localname
        if tag == "p":
            para = docx.text.paragraph.Paragraph(elem, doc)
            style_name = para.style.name if para.style else "Normal"
            available_styles_set.add(style_name)
            html = _para_to_html(para)
            blocks.append({
                "index": idx,
                "type": "paragraph",
                "style": style_name,
                "html": html,
                "ref_index": None,
            })
            idx += 1
        elif tag == "tbl":
            table = docx.table.Table(elem, doc)
            available_styles_set.add("Table Grid")
            html = _table_to_html(table)
            blocks.append({
                "index": idx,
                "type": "table",
                "style": "Table Grid",
                "html": html,
                "ref_index": None,
            })
            idx += 1

    # Extract footnotes if present (simplified - skip for now due to python-docx limitations)
    # Footnotes in python-docx require accessing internal XML structures
    # For MVP, we'll skip footnotes - can be added later with proper extraction

    # Extract endnotes if present (simplified - skip for now due to python-docx limitations)
    # Endnotes in python-docx require accessing internal XML structures
    # For MVP, we'll skip endnotes - can be added later with proper extraction

    # Get all available style names from document
    available_styles = sorted(list(available_styles_set))

    return blocks, available_styles


@router.get(
    "/files/{file_id}/structured-content",
    response_model=schemas_v2.StructuredContentResponse,
)
def api_v2_get_structured_content(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    file_record = db.query(models.File).filter(models.File.id == file_id).first()
    if not file_record:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_FOUND",
            message="File not found",
        )

    file_path = os.path.abspath(file_record.path)
    if not os.path.exists(file_path):
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PHYSICAL_FILE_MISSING",
            message="Physical file missing on disk",
        )

    try:
        blocks, available_styles = _extract_structured_blocks_from_docx(file_path)
    except Exception as e:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="EXTRACTION_FAILED",
            message=f"Failed to extract document structure: {str(e)}",
        )

    return schemas_v2.StructuredContentResponse(
        filename=file_record.filename,
        blocks=[schemas_v2.StructuredBlock(**b) for b in blocks],
        available_styles=available_styles,
    )


@router.get(
    "/files/{file_id}/structuring-review",
    response_model=schemas_v2.StructuringReviewResponse,
)
def api_v2_structuring_review(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        page_state = structuring_review_service.build_review_page_state(
            db,
            file_id=file_id,
            collabora_public_url=COLLABORA_PUBLIC_URL,
            wopi_base_url=WOPI_BASE_URL,
            access_token=_editor_token(db, viewer, file_id),
            extract_document_structure_func=extract_document_structure,
            get_rules_loader_func=get_rules_loader,
        )
    except HTTPException as exc:
        code = "STRUCTURING_REVIEW_FAILED"
        if exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )
    except Exception as exc:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="STRUCTURING_REVIEW_FAILED",
            message=f"Error loading document structure: {str(exc)}",
        )

    if page_state["status"] == "error":
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROCESSED_FILE_MISSING",
            message=page_state["error_message"],
        )

    file_record = page_state["file"]
    return_action = _build_structuring_return_action(file_record)
    return schemas_v2.StructuringReviewResponse(
        viewer=_serialize_viewer(viewer),
        file=_serialize_file_record(file_record, viewer=viewer),
        processed_file=schemas_v2.StructuringProcessedFile(filename=page_state["filename"]),
        editor=schemas_v2.StructuringReviewEditor(
            onlyoffice_available=bool(ONLYOFFICE_PUBLIC_URL),
            collabora_url=page_state.get("collabora_url")
        ),
        actions=schemas_v2.StructuringReviewActions(
            save_endpoint=f"/api/v2/files/{file_id}/structuring-review/save",
            export_href=f"/api/v2/files/{file_id}/structuring-review/export",
            **return_action,
        ),
        styles=page_state["styles"],
        char_styles=page_state.get("char_styles", []),
        client_name=page_state.get("client_name"),
        tag_set=page_state.get("tag_set"),
    )


@router.post(
    "/files/{file_id}/structuring-review/save",
    response_model=schemas_v2.StructuringSaveResponse,
)
def api_v2_structuring_save(
    file_id: int,
    payload: schemas_v2.StructuringSaveRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Unauthorized",
        )
    _editor_save_guard(db, viewer, file_id)

    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
        structuring_review_service.save_changes(
            db,
            file_id=file_id,
            changes={"changes": payload.changes},
            update_document_structure_func=update_document_structure,
            logger=logger,
        )
        _editor_save_done(db, viewer, file_id)
    except HTTPException as exc:
        code = "STRUCTURING_SAVE_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "PROCESSED_FILE_MISSING" if "Processed file not found" in detail_message else "FILE_NOT_FOUND"
        elif exc.status_code == 401:
            code = "AUTH_REQUIRED"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )

    return schemas_v2.StructuringSaveResponse(
        file_id=file_id,
        saved_change_count=len(payload.changes),
        target_filename=resolved["processed_filename"],
    )


@router.get("/files/{file_id}/structuring-review/export")
def api_v2_structuring_export(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        export_payload = structuring_review_service.get_export_payload(
            db,
            file_id=file_id,
            logger=logger,
        )
    except HTTPException as exc:
        code = "STRUCTURING_EXPORT_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "PROCESSED_FILE_MISSING" if "Processed file not found" in detail_message else "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )

    cleanup = None
    if export_payload.get("is_temp"):
        from starlette.background import BackgroundTask
        import os as _os
        tmp_path = export_payload["path"]
        cleanup = BackgroundTask(lambda: _os.path.exists(tmp_path) and _os.unlink(tmp_path))

    return FileResponse(
        path=export_payload["path"],
        filename=export_payload["filename"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=cleanup,
    )


@router.get(
    "/files/{file_id}/reference-review",
    response_model=schemas_v2.ReferenceValidationReviewResponse,
)
def api_v2_reference_review(
    file_id: int,
    style: Optional[str] = Query(None),
    citation_format: Optional[str] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        page_state = structuring_review_service.build_reference_review_page_state(
            db,
            file_id=file_id,
            style=style,
            citation_format=citation_format,
            logger=logger,
        )
    except HTTPException as exc:
        code = "REFERENCE_REVIEW_FAILED"
        if exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=str(exc.detail),
        )
    except Exception as exc:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="REFERENCE_REVIEW_FAILED",
            message=f"Error loading reference review: {str(exc)}",
        )

    if page_state["status"] == "error":
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROCESSED_FILE_MISSING",
            message=page_state["error_message"],
        )

    file_record = page_state["file"]
    return schemas_v2.ReferenceValidationReviewResponse(
        viewer=_serialize_viewer(viewer),
        file=_serialize_file_record(file_record, viewer=viewer),
        content=page_state["content"],
        filename=page_state["filename"],
        styles=page_state["styles"],
        validation_logs=page_state["validation_logs"],
        save_endpoint=f"/files/{file_id}/reference-review/save",
        export_href=f"/api/v2/files/{file_id}/reference-review/export",
    )


@router.post(
    "/files/{file_id}/reference-review/save",
    response_model=schemas_v2.ReferenceSaveResponse,
)
def api_v2_reference_save(
    file_id: int,
    payload: schemas_v2.XhtmlSaveRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Unauthorized",
        )
    _editor_save_guard(db, viewer, file_id)

    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
        save_result = structuring_review_service.save_xhtml_delta_and_convert(
            db,
            file_id=file_id,
            html_content=payload.html_content,
            # Reference Validation stage: new changes are signed S4c_Reference
            username=_save_author(payload.stage or "reference", viewer),
            logger=logger,
        )
        _editor_save_done(db, viewer, file_id, (save_result or {}).get("file_id"))
        if payload.stage is None:
            payload.stage = "reference"
        _audit_save(db, viewer, file_id, payload, save_result)
        # Invalidate the reference review cache so next load is fresh
        structuring_review_service.invalidate_ref_review_cache(
            resolved["processed_path"],
            logger=logger,
        )
    except HTTPException as exc:
        code = "REFERENCE_SAVE_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "PROCESSED_FILE_MISSING" if "Processed file not found" in detail_message else "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )
    except Exception as exc:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="REFERENCE_SAVE_FAILED",
            message=f"Failed to save references: {str(exc)}",
        )

    return schemas_v2.ReferenceSaveResponse(
        file_id=file_id,
        target_filename=resolved["processed_filename"],
    )


@router.get("/files/{file_id}/reference-review/export")
def api_v2_reference_export(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        export_payload = structuring_review_service.get_export_payload(
            db,
            file_id=file_id,
            logger=logger,
        )
    except HTTPException as exc:
        code = "REFERENCE_EXPORT_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "PROCESSED_FILE_MISSING" if "Processed file not found" in detail_message else "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )

    return FileResponse(
        path=export_payload["path"],
        filename=export_payload["filename"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get(
    "/files/{file_id}/reference-review/search",
    response_model=schemas_v2.ReferenceSearchResponse,
)
def api_v2_reference_search(
    file_id: int,
    db_source: str = Query(..., alias="db", pattern="^(pubmed|crossref)$"),
    query: str = Query(..., min_length=2),
    year: Optional[str] = Query(None),
    max_results: int = Query(5, ge=1, le=20),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    try:
        # touching resolve_processed_target ensures the caller has access to the file
        structuring_review_service.resolve_processed_target(db, file_id=file_id)
    except HTTPException as exc:
        return _error_response(status_code=exc.status_code, code="FILE_NOT_FOUND",
                               message=str(exc.detail))

    from app.domains.review import reference_search_service
    results = reference_search_service.search(
        db_source, query, year=year, max_results=max_results,
    )
    return schemas_v2.ReferenceSearchResponse(
        db=db_source, query=query,
        results=[schemas_v2.ReferenceSearchHit(**r) for r in results],
    )


@router.post(
    "/files/{file_id}/reference-review/references/{ref_number}/edit",
    response_model=schemas_v2.ReferenceEditResponse,
)
def api_v2_reference_edit(
    file_id: int,
    ref_number: int,
    payload: schemas_v2.ReferenceEditRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
    except HTTPException as exc:
        return _error_response(status_code=exc.status_code, code="FILE_NOT_FOUND",
                               message=str(exc.detail))

    from app.domains.review import reference_edit_service
    try:
        result = reference_edit_service.apply_reference_edit(
            resolved["processed_path"],
            ref_number=ref_number,
            new_text=payload.new_text,
            author="S4c_Reference",  # Reference Validation stage (app/core/review_stages.py)
            track_changes=payload.track_changes,
        )
    except ValueError as exc:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="REFERENCE_NOT_FOUND",
            message=str(exc),
        )
    except Exception as exc:
        logger.exception("reference edit failed for file_id=%s ref=%s", file_id, ref_number)
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="REFERENCE_EDIT_FAILED",
            message=f"Failed to apply reference edit: {exc}",
        )

    structuring_review_service.invalidate_ref_review_cache(
        resolved["processed_path"], logger=logger,
    )
    return schemas_v2.ReferenceEditResponse(
        file_id=file_id,
        ref_number=ref_number,
        old_text=result["old_text"],
        new_text=result["new_text"],
        changed=result["changed"],
    )


@router.get(
    "/files/{file_id}/reference-review/manual-links",
    response_model=schemas_v2.ManualLinkListResponse,
)
def api_v2_reference_manual_links_list(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
    except HTTPException as exc:
        return _error_response(status_code=exc.status_code, code="FILE_NOT_FOUND",
                               message=str(exc.detail))
    doc = structuring_review_service.read_manual_links(resolved["processed_path"], logger=logger)
    return schemas_v2.ManualLinkListResponse(
        version=doc.get("version", 1),
        links=[schemas_v2.ManualLinkEntry(**lnk) for lnk in doc.get("links", [])],
    )


@router.post(
    "/files/{file_id}/reference-review/manual-links",
    response_model=schemas_v2.ManualLinkUpsertResponse,
)
def api_v2_reference_manual_links_upsert(
    file_id: int,
    payload: schemas_v2.ManualLinkUpsertRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
    except HTTPException as exc:
        return _error_response(status_code=exc.status_code, code="FILE_NOT_FOUND",
                               message=str(exc.detail))
    try:
        entry = structuring_review_service.upsert_manual_link(
            resolved["processed_path"],
            bookmark_name=payload.bookmark_name,
            ref_number=payload.ref_number,
            ref_text=payload.ref_text,
            citation_text=payload.citation_text,
            linked_by=get_user_full_name(viewer) or viewer.username,
            logger=logger,
        )
    except Exception as exc:
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="MANUAL_LINK_WRITE_FAILED",
            message=f"Failed to persist manual link: {exc}",
        )
    # Invalidate ref-review cache so next load reflects the new merged status
    structuring_review_service.invalidate_ref_review_cache(
        resolved["processed_path"], logger=logger,
    )
    return schemas_v2.ManualLinkUpsertResponse(link=schemas_v2.ManualLinkEntry(**entry))


@router.delete(
    "/files/{file_id}/reference-review/manual-links/{bookmark_name}",
    response_model=schemas_v2.ManualLinkDeleteResponse,
)
def api_v2_reference_manual_links_delete(
    file_id: int,
    bookmark_name: str,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )
    try:
        resolved = structuring_review_service.resolve_processed_target(db, file_id=file_id)
    except HTTPException as exc:
        return _error_response(status_code=exc.status_code, code="FILE_NOT_FOUND",
                               message=str(exc.detail))
    deleted = structuring_review_service.delete_manual_link(
        resolved["processed_path"],
        bookmark_name=bookmark_name,
        logger=logger,
    )
    structuring_review_service.invalidate_ref_review_cache(
        resolved["processed_path"], logger=logger,
    )
    return schemas_v2.ManualLinkDeleteResponse(
        bookmark_name=bookmark_name,
        deleted=deleted,
    )


@router.get("/files/{file_id}/reference-review/validate-only", response_model=schemas_v2.ReferenceValidateOnlyResponse)
def api_v2_reference_validate_only(
    file_id: int,
    style: Optional[str] = Query(None),
    citation_format: Optional[str] = Query(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        result = structuring_review_service.run_validation_only(
            db,
            file_id=file_id,
            style=style,
            citation_format=citation_format,
            logger=logger,
        )
        return result
    except HTTPException as exc:
        code = "VALIDATION_FAILED"
        detail_message = str(exc.detail)
        if exc.status_code == 404:
            code = "FILE_NOT_FOUND"
        return _error_response(
            status_code=exc.status_code,
            code=code,
            message=detail_message,
        )


@router.post("/files/{file_id}/citation-candidates")
def api_v2_citation_candidates(
    file_id: int,
    request: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Find candidate references for a missing citation."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        from app.processing.citation_matching import find_citation_candidates

        citation_text = request.get("citation_text", "")
        author = request.get("author", "")
        year = request.get("year")

        result = structuring_review_service.run_validation_only(
            db,
            file_id=file_id,
            logger=logger,
        )

        validation_logs = result.get("validation_logs", {})
        reference_entries = validation_logs.get("reference_entries", [])

        # Build bibliography dict for matching
        bibliography = {}
        for idx, ref_entry in enumerate(reference_entries):
            bibliography[idx] = {
                "full_author": ref_entry.get("text", "").split("(")[0].strip(),
                "year": year,
                "raw_text": ref_entry.get("text", ""),
                "text": ref_entry.get("text", ""),
            }

        candidates = find_citation_candidates(author or citation_text, year, bibliography)

        return {
            "status": "ok",
            "citation_text": citation_text,
            "candidates": candidates,
        }
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="VALIDATION_FAILED",
            message=str(exc.detail),
        )
    except Exception as e:
        logger.error(f"Citation candidates error: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=str(e),
        )


@router.post("/files/{file_id}/reference-candidates")
def api_v2_reference_candidates(
    file_id: int,
    request: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Find candidate citations for an unused reference."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        from app.processing.citation_matching import find_reference_candidates

        ref_text = request.get("ref_text", "")
        ref_idx = request.get("ref_idx")

        result = structuring_review_service.run_validation_only(
            db,
            file_id=file_id,
            logger=logger,
        )

        validation_logs = result.get("validation_logs", {})
        citation_pairs = validation_logs.get("citation_pairs", [])

        # Build citations list for reverse matching
        citations_in_doc = []
        for pair in citation_pairs:
            citations_in_doc.append({
                "text": pair.get("citation", ""),
                "author": pair.get("author", ""),
                "year": pair.get("year", ""),
                "para_idx": pair.get("para_idx"),
            })

        candidates = find_reference_candidates(ref_text, citations_in_doc)

        return {
            "status": "ok",
            "reference_key": f"ref_{ref_idx}",
            "candidates": candidates,
        }
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="VALIDATION_FAILED",
            message=str(exc.detail),
        )
    except Exception as e:
        logger.error(f"Reference candidates error: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=str(e),
        )


@router.post("/files/{file_id}/link-citation-to-reference")
def api_v2_link_citation(
    file_id: int,
    request: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Create a bidirectional link between citation and reference."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        from app.services.citation_linking_service import add_link, add_comment
        from app.services.file_service import get_processed_docx_path

        citation_key = request.get("citation_key", "")
        citation_text = request.get("citation_text", "")
        para_idx = request.get("para_idx")
        ref_idx = request.get("ref_idx")
        ref_text = request.get("ref_text", "")
        match_type = request.get("match_type", "user_selected")
        confidence = request.get("confidence", 0.85)
        link_flags = request.get("link_flags", {})

        # Get processed DOCX path
        processed_path = get_processed_docx_path(db, file_id, logger)
        if not processed_path:
            return _error_response(
                status_code=status.HTTP_404_NOT_FOUND,
                code="FILE_NOT_FOUND",
                message="Processed file not found",
            )

        # Add link to reflinks.json
        link_id = add_link(
            processed_path,
            citation_key=citation_key,
            citation_text=citation_text,
            para_idx=para_idx,
            ref_idx=ref_idx,
            ref_text=ref_text,
            match_type=match_type,
            confidence=confidence,
            linked_by=(get_user_full_name(viewer) or viewer.username) if viewer else None,
            link_flags=link_flags,
        )

        # Add automatic comment about the link
        comment_text = f"[LINKED] Matched citation to reference [{ref_idx}]: {ref_text[:100]}"
        comment_id = add_comment(
            processed_path,
            target_type="citation",
            comment_text=comment_text,
            citation_key=citation_key,
            para_idx=para_idx,
            ref_idx=ref_idx,
            created_by=(get_user_full_name(viewer) or viewer.username) if viewer else None,
            flags=["auto_linked"],
        )

        return {
            "status": "ok",
            "link_id": link_id,
            "citation_key": citation_key,
            "ref_idx": ref_idx,
            "comment_id": comment_id,
        }
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="LINKING_FAILED",
            message=str(exc.detail),
        )
    except Exception as e:
        logger.error(f"Link citation error: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=str(e),
        )


@router.get("/files/{file_id}/citation-comments")
def api_v2_citation_comments(
    file_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Fetch all comments on citations and references."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        from app.services.citation_linking_service import get_all_links_and_comments
        from app.services.file_service import get_processed_docx_path

        # Get processed DOCX path
        processed_path = get_processed_docx_path(db, file_id, logger)
        if not processed_path:
            return _error_response(
                status_code=status.HTTP_404_NOT_FOUND,
                code="FILE_NOT_FOUND",
                message="Processed file not found",
            )

        # Get links and comments
        data = get_all_links_and_comments(processed_path)

        return {
            "status": "ok",
            "links": data.get("links", []),
            "comments": data.get("comments", []),
        }
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="FETCH_FAILED",
            message=str(exc.detail),
        )
    except Exception as e:
        logger.error(f"Citation comments error: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=str(e),
        )


@router.post("/files/{file_id}/citation-comments")
def api_v2_add_citation_comment(
    file_id: int,
    request: dict,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Add a comment to a citation or reference."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Not authenticated",
        )

    try:
        from app.services.citation_linking_service import add_comment
        from app.services.file_service import get_processed_docx_path

        target_type = request.get("target_type", "citation")  # citation or reference
        comment_text = request.get("comment_text", "")
        citation_key = request.get("citation_key")
        para_idx = request.get("para_idx")
        ref_idx = request.get("ref_idx")
        flags = request.get("flags", [])

        if not comment_text.strip():
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_INPUT",
                message="Comment text cannot be empty",
            )

        # Get processed DOCX path
        processed_path = get_processed_docx_path(db, file_id, logger)
        if not processed_path:
            return _error_response(
                status_code=status.HTTP_404_NOT_FOUND,
                code="FILE_NOT_FOUND",
                message="Processed file not found",
            )

        # Add comment
        comment_id = add_comment(
            processed_path,
            target_type=target_type,
            comment_text=comment_text,
            citation_key=citation_key,
            para_idx=para_idx,
            ref_idx=ref_idx,
            created_by=(get_user_full_name(viewer) or viewer.username) if viewer else None,
            flags=flags,
        )

        return {
            "status": "ok",
            "comment_id": comment_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    except HTTPException as exc:
        return _error_response(
            status_code=exc.status_code,
            code="COMMENT_FAILED",
            message=str(exc.detail),
        )
    except Exception as e:
        logger.error(f"Add comment error: {e}")
        return _error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=str(e),
        )


@router.get("/paragraph-styles", response_model=list[str])
def api_v2_get_paragraph_styles(
    client: Optional[str] = Query(None),
    file_id: Optional[int] = Query(None),
    db: Session = Depends(database.get_db),
):
    """Return the list of publisher paragraph styles based on client/file_id."""
    from app.utils.client_styles import get_paragraph_styles_for_client

    client_name = client
    if not client_name and file_id:
        file_obj = db.query(models.File).filter(models.File.id == file_id).first()
        if file_obj:
            if file_obj.chapter:
                ch = file_obj.chapter
                client_name = getattr(ch, "client", None)
                if not client_name or not isinstance(client_name, str):
                    proj = getattr(ch, "project_rel", None)
                    if proj and proj.client:
                        client_name = (
                            getattr(proj.client, "company", None)
                            or getattr(proj.client, "name_company", None)
                            or getattr(proj.client, "division", None)
                        )
            if not client_name and file_obj.project:
                client_name = getattr(file_obj.project, "client_name", None)

    return get_paragraph_styles_for_client(client_name)




@router.get("/admin/users", response_model=schemas_v2.AdminUsersResponse)
def api_v2_admin_users(
    offset: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    page_data = admin_user_service.get_admin_users_page_data(db)
    all_users = page_data["users"]

    # Filter to only active users if the viewer is not admin/PM
    if not _has_admin_or_pm_role(viewer):
        all_users = [u for u in all_users if u.is_active]

    window = all_users[offset : offset + limit]
    return schemas_v2.AdminUsersResponse(
        users=[_serialize_admin_user(target_user) for target_user in window],
        roles=[_serialize_admin_role(role) for role in page_data["all_roles"]],
        pagination=schemas_v2.AdminUsersPagination(offset=offset, limit=limit, total=len(all_users)),
    )


@router.get("/admin/roles", response_model=schemas_v2.AdminRolesResponse)
def api_v2_admin_roles(
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required.",
        )

    return schemas_v2.AdminRolesResponse(
        roles=[_serialize_admin_role(role) for role in admin_user_service.get_available_roles(db)]
    )


@router.post("/users", response_model=schemas_v2.AdminUser)
def api_v2_create_user(
    payload: schemas_v2.UserCreate,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required.",
        )

    # Role Validation: Ensure role exists and is active (if in master)
    from app.domains.workflow.models import RolesMaster
    from app.domains.auth.user_service import determine_access_level
    role_record = db.query(RolesMaster).filter(
        RolesMaster.role_name.ilike(payload.role)
    ).first()
    if role_record and not role_record.active_status:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INACTIVE_ROLE",
            message=f"Role '{payload.role}' is inactive"
        )

    # Uniqueness Validation
    username_exists = db.query(models.User).filter(models.User.username == payload.username).first()
    if username_exists:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="DUPLICATE_USER",
            message="Username already registered"
        )
        
    email_exists = db.query(models.User).filter(models.User.email == payload.email).first()
    if email_exists:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="DUPLICATE_USER",
            message="Email already registered"
        )

    from app.domains.auth.security import hash_password
    assigned_role = role_record.role_name if role_record else payload.role
    db_user = models.User(
        username=payload.username,
        email=payload.email,
        first_name=getattr(payload, "first_name", None) or None,
        last_name=getattr(payload, "last_name", None) or None,
        password_hash=hash_password(payload.password),
        designation=payload.designation or assigned_role or "",
        role=assigned_role,
        access_level=determine_access_level(assigned_role),
        team=role_record.team if role_record else (payload.team or "General"),
        customer_access=payload.customer_access,
        languages=getattr(payload, "languages", None) or [],
        active_status=payload.active_status if payload.active_status is not None else True
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)

    return _serialize_admin_user(db_user)


@router.put("/users/{user_id}", response_model=schemas_v2.AdminUser)
def api_v2_update_user(
    user_id: int,
    payload: schemas_v2.UserUpdate,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required.",
        )

    db_user = db.query(models.User).filter(models.User.id == user_id).first()
    if not db_user:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="User not found"
        )

    # Role updates and validation
    if payload.role:
        from app.domains.workflow.models import RolesMaster
        from app.domains.auth.user_service import determine_access_level
        role_record = db.query(RolesMaster).filter(
            RolesMaster.role_name.ilike(payload.role)
        ).first()
        if role_record and not role_record.active_status:
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INACTIVE_ROLE",
                message=f"Role '{payload.role}' is inactive"
            )

        assigned_role = role_record.role_name if role_record else payload.role

        # Admin count check to protect the last admin
        from sqlalchemy import func
        was_admin = (
            (db_user.role and db_user.role.lower() == "admin") or
            (db_user.designation and db_user.designation.lower() == "admin")
        )
        is_new_admin = assigned_role.lower() == "admin"
        if was_admin and not is_new_admin:
            admin_count = db.query(models.User).filter(
                func.coalesce(models.User.role, models.User.designation).ilike("admin")
            ).count()
            if admin_count <= 1:
                return _error_response(
                    status_code=status.HTTP_409_CONFLICT,
                    code="LAST_ADMIN_PROTECTED",
                    message="Cannot remove the last Admin role"
                )

        db_user.role = assigned_role
        db_user.access_level = determine_access_level(assigned_role)
        if role_record and role_record.team:
            db_user.team = role_record.team

    if payload.additional_roles is not None:
        from app.domains.workflow.models import RolesMaster
        db_user.additional_roles = payload.additional_roles
        extra_teams = []
        if payload.additional_roles:
            role_records = db.query(RolesMaster).filter(
                RolesMaster.role_name.in_(payload.additional_roles)
            ).all()
            for r in role_records:
                if r.team and r.team not in extra_teams:
                    extra_teams.append(r.team)
        db_user.additional_teams = extra_teams

    # Other updates
    if payload.designation is not None:
        db_user.designation = payload.designation
    if payload.customer_access is not None:
        db_user.customer_access = payload.customer_access
    if getattr(payload, "languages", None) is not None:
        db_user.languages = payload.languages
    if payload.password:
        from app.domains.auth.security import hash_password
        db_user.password_hash = hash_password(payload.password)
    if payload.active_status is not None:
        # Check self lockout
        if db_user.id == viewer.id and payload.active_status is False:
            return _error_response(
                status_code=status.HTTP_409_CONFLICT,
                code="SELF_LOCKOUT_BLOCKED",
                message="Cannot disable your own account"
            )
        db_user.active_status = payload.active_status

    db.commit()
    db.refresh(db_user)

    return _serialize_admin_user(db_user)


@router.patch("/users/{user_id}/status", response_model=schemas_v2.AdminUser)
def api_v2_update_user_status(

    user_id: int,
    payload: schemas_v2.UserStatusUpdate,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required.",
        )

    db_user = db.query(models.User).filter(models.User.id == user_id).first()
    if not db_user:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="User not found"
        )

    # Check self lockout
    if db_user.id == viewer.id and payload.active_status is False:
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="SELF_LOCKOUT_BLOCKED",
            message="Cannot disable your own account"
        )

    db_user.active_status = payload.active_status
    db.commit()
    db.refresh(db_user)

    return _serialize_admin_user(db_user)



@router.delete("/admin/users/{user_id}", response_model=schemas_v2.AdminDeleteUserResponse)
def api_v2_admin_delete_user(
    user_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    if not _has_admin_role(viewer):
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="ADMIN_REQUIRED",
            message="Admin access required.",
        )

    delete_result = admin_user_service.delete_user(db, user_id=user_id, actor_username=viewer.username)
    if delete_result["status"] == "not_found":
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="User not found.",
        )
    if delete_result["status"] == "self_delete_blocked":
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="SELF_DELETE_BLOCKED",
            message="Cannot delete yourself.",
        )

    return schemas_v2.AdminDeleteUserResponse(
        deleted=schemas_v2.AdminDeleteUser(user_id=user_id),
        redirect_to="/admin/users?msg=User+deleted",
    )


# ── Standalone ChapterInfo (WMS Workflow Chapter details) Endpoints ───────────
from pydantic import BaseModel
from app.domains.workflow.models import ChapterInfo
from app.domains.workflow.schemas import ChapterInfoResponse, ChapterInfoUpdate

class BulkUpdatePriorityPayload(BaseModel):
    priority: str

class BulkUpdateStatusPayload(BaseModel):
    status: str

@router.get("/chapters/", response_model=List[ChapterInfoResponse])
def api_v2_list_chapters(all_data: bool = Query(False, description="Company-wide reports: every chapter, for any signed-in user"),
                         db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.domains.auth.rbac_config import has_permission
    from sqlalchemy import select
    if all_data or has_permission(viewer, "view_all_chapters"):
        return list(db.execute(select(ChapterInfo)).scalars().all())
    from app.domains.workflow import access as wf_access
    owned = wf_access.visible_stage_names(db, viewer)
    if owned is None:
        return list(db.execute(select(ChapterInfo)).scalars().all())
    cond = ChapterInfo.current_assignee_name == viewer.username
    if owned:
        cond = or_(cond, ChapterInfo.stage_name.in_(owned))
    return list(db.execute(select(ChapterInfo).where(cond)).scalars().all())

@router.get("/chapters/{chapter_id}", response_model=ChapterInfoResponse)
def api_v2_get_chapter_by_id(chapter_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.domains.auth.rbac_config import has_permission
    from sqlalchemy import select
    import re

    chapter = db.execute(select(ChapterInfo).where(ChapterInfo.id == chapter_id)).scalars().first()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")

    from app.domains.workflow import access as wf_access
    if wf_access.can_view_chapter(db, viewer, chapter):
        return chapter

    c_name = (chapter.chapters or "").strip()
    c_name_lower = c_name.lower()

    # Allow Design / Cover chapter view/download for project participants
    if c_name_lower in ("design", "cover"):
        return chapter

    # Allow Art Track chapter view/download if matching viewer's assigned chapters or if user is in graphics team
    if "art" in c_name_lower:
        roles_lower = set()
        if hasattr(viewer, "roles") and viewer.roles:
            for r in viewer.roles:
                roles_lower.add((getattr(r, "name", "") or "").lower())
        if getattr(viewer, "role", None):
            roles_lower.add(viewer.role.lower())
        if getattr(viewer, "designation", None):
            roles_lower.add(viewer.designation.lower())
        graphics_roles = {"graphics manager", "senior graphics designer", "graphics designer", "production manager", "admin"}
        if any(any(gr in r for gr in graphics_roles) for r in roles_lower):
            return chapter

        art_match = re.search(r'\d+', c_name)
        if art_match:
            num_str = art_match.group(0)
            viewer_assigned = db.execute(
                select(ChapterInfo)
                .where(ChapterInfo.project == chapter.project)
                .where(ChapterInfo.current_assignee_name == viewer.username)
            ).scalars().all()
            assigned_nums = set()
            for ac in viewer_assigned:
                m = re.search(r'\d+', ac.chapters or "")
                if m:
                    assigned_nums.add(m.group(0).zfill(2))
                    assigned_nums.add(str(int(m.group(0))))
            if num_str.zfill(2) in assigned_nums or str(int(num_str)) in assigned_nums:
                return chapter

    raise HTTPException(status_code=403, detail="Access denied to this chapter")

@router.get("/chapters/project/{project}", response_model=List[ChapterInfoResponse])
def api_v2_get_chapters_by_project(project: str, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.domains.auth.rbac_config import has_permission
    from sqlalchemy import select
    import re

    if has_permission(viewer, "view_all_chapters"):
        return list(db.execute(select(ChapterInfo).where(ChapterInfo.project == project)).scalars().all())

    all_proj_chapters = list(db.execute(select(ChapterInfo).where(ChapterInfo.project == project)).scalars().all())
    from app.domains.workflow import access as wf_access
    owned = wf_access.visible_stage_names(db, viewer)
    if owned is None:
        return all_proj_chapters
    assigned = [c for c in all_proj_chapters if c.current_assignee_name == viewer.username]
    # stage owners / leads also see the chapters currently in their stages
    assigned += [c for c in all_proj_chapters if c.stage_name in owned and c.current_assignee_name != viewer.username]
    assigned_ids = {c.id for c in assigned}

    assigned_nums = set()
    for c in assigned:
        raw_num = c.chapters or ""
        match = re.search(r'\d+', raw_num)
        if match:
            assigned_nums.add(match.group(0).zfill(2))
            assigned_nums.add(str(int(match.group(0))))

    roles_lower = set()
    if hasattr(viewer, "roles") and viewer.roles:
        for r in viewer.roles:
            roles_lower.add((getattr(r, "name", "") or "").lower())
    if getattr(viewer, "role", None):
        roles_lower.add(viewer.role.lower())
    if getattr(viewer, "designation", None):
        roles_lower.add(viewer.designation.lower())

    design_roles = {"compositor", "senior compositor", "production manager", "admin", "xml manager", "template team manager", "template designer"}
    graphics_roles = {"graphics manager", "senior graphics designer", "graphics designer", "production manager", "admin"}

    can_view_design = True
    can_view_all_art = any(any(gr in r for gr in graphics_roles) for r in roles_lower)

    result = list(assigned)
    for c in all_proj_chapters:
        if c.id in assigned_ids:
            continue
        c_name = (c.chapters or "").strip()
        c_name_lower = c_name.lower()

        if c_name_lower in ("design", "cover"):
            if can_view_design:
                result.append(c)
                assigned_ids.add(c.id)
                continue

        if "art" in c_name_lower:
            if can_view_all_art:
                result.append(c)
                assigned_ids.add(c.id)
                continue
            art_match = re.search(r'\d+', c_name)
            if art_match:
                num_str = art_match.group(0)
                if num_str.zfill(2) in assigned_nums or str(int(num_str)) in assigned_nums:
                    result.append(c)
                    assigned_ids.add(c.id)

    return result

@router.get("/chapters/client/{client}", response_model=List[ChapterInfoResponse])
def api_v2_get_chapters_by_client(client: str, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    from app.domains.auth.rbac_config import has_permission
    from sqlalchemy import select
    if has_permission(viewer, "view_all_chapters"):
        return list(db.execute(select(ChapterInfo).where(ChapterInfo.client == client)).scalars().all())
    return list(db.execute(select(ChapterInfo).where(ChapterInfo.client == client).where(ChapterInfo.current_assignee_name == viewer.username)).scalars().all())

@router.put("/chapters/{chapter_id}", response_model=ChapterInfoResponse)
def api_v2_update_chapter(chapter_id: int, payload: ChapterInfoUpdate, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )
    
    from sqlalchemy import select
    chapter = db.execute(select(ChapterInfo).where(ChapterInfo.id == chapter_id)).scalars().first()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
    
    update_data = payload.model_dump(exclude_unset=True)
    if "current_assignee_name" in update_data:
        new_assignee = update_data["current_assignee_name"]
        if chapter.current_assignee_name != new_assignee:
            from app.domains.auth.rbac_config import has_permission
            is_viewer_clearing_themselves = (new_assignee is None and chapter.current_assignee_name == viewer.username)
            if not (has_permission(viewer, "edit_assignee") or is_viewer_clearing_themselves):
                raise HTTPException(status_code=403, detail="Permission denied to edit assignee.")
    
    for field, value in update_data.items():
        setattr(chapter, field, value)

    # Sync due_date to active StageDetail row(s) so Workspace/ProjectWorkflow reflect edits immediately
    if "due_date" in update_data:
        from app.domains.workflow.models import StageDetail as _StageDetail
        from app.utils.timezone import get_app_timezone
        from datetime import time as _time, timezone as _tz
        sd_q = db.query(_StageDetail).filter(
            _StageDetail.project == chapter.project,
            _StageDetail.chapters == chapter.chapters,
            _StageDetail.stage_status != "Completed",
        )
        if chapter.stage_name:
            sd_q = sd_q.filter(_StageDetail.stage_name == chapter.stage_name)
        new_due_val = chapter.due_date
        if new_due_val is not None:
            if isinstance(new_due_val, datetime):
                if new_due_val.tzinfo is None:
                    new_due_val = get_app_timezone().localize(
                        datetime.combine(new_due_val.date(), _time(23, 59, 59))
                    ).astimezone(_tz.utc)
                else:
                    new_due_val = new_due_val.astimezone(_tz.utc)
            else:
                new_due_val = get_app_timezone().localize(
                    datetime.combine(new_due_val, _time(23, 59, 59))
                ).astimezone(_tz.utc)
        for sd_row in sd_q.all():
            sd_row.planned_end_date = new_due_val
            if new_due_val and sd_row.planned_start_date:
                sd_start = sd_row.planned_start_date
                if sd_start.tzinfo is None:
                    sd_start = sd_start.replace(tzinfo=_tz.utc)
                if new_due_val < sd_start:
                    sd_row.planned_start_date = new_due_val

    db.commit()
    db.refresh(chapter)
    return chapter

@router.put("/chapters/project/{project}/priority")
def api_v2_bulk_update_priority(project: str, payload: BulkUpdatePriorityPayload, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    from sqlalchemy import update
    result = db.execute(
        update(ChapterInfo)
        .where(ChapterInfo.project == project)
        .values(priority=payload.priority)
    )
    db.commit()
    return {"updated": result.rowcount}

@router.put("/chapters/project/{project}/status")
def api_v2_bulk_update_status(project: str, payload: BulkUpdateStatusPayload, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    from sqlalchemy import update
    result = db.execute(
        update(ChapterInfo)
        .where(ChapterInfo.project == project)
        .values(status=payload.status)
    )
    db.commit()
    return {"updated": result.rowcount}


@router.post("/projects/{project_id}/chapters/create-with-manuscript", response_model=schemas_v2.ChapterWithPlanEmailResponse)
def api_v2_create_chapter_with_manuscript(
    project_id: int,
    background_tasks: BackgroundTasks,
    number: str = Form(""),
    file: UploadFile = FastAPIFile(...),
    allow_revision: bool = Form(False),
    send_email: bool = Form(True),
    ma_first: bool = Form(False),
    ma_due: str | None = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    if ma_first:
        from app.services import ma_intake
        ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
        from app.domains.workflow.api_v1 import queue_ma_triggered_email
        res = ma_intake.ingest_ma_batch(
            db, project, uploads=[file], ma_due_str=ma_due, uploaded_by_id=viewer.id, actor_username=viewer.username
        )
        if send_email:
            queue_ma_triggered_email(
                background_tasks,
                project.id,
                batch_no=res["batch_no"],
                file_count=len(res.get("files") or []),
                ma_due=ma_due,
                triggered_by=viewer.username,
            )
        ci = res["inputs_chapter"]
        data = ChapterInfoResponse.model_validate(ci).model_dump()
        data.update({
            "plan_rows_created": 0,
            "email_queued": bool(send_email),
            "email_drafts": [],
            "batch_no": res["batch_no"],
            "inputs_chapter": res["chapter_label"],
        })
        return data

    raw_number = number.strip()
    if not raw_number.isdigit():
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="CHAPTER_NUMBER_INVALID",
            message="Chapter number must be numeric, e.g. 01.",
        )

    if not file.filename or not file.filename.lower().endswith(".docx"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_TYPE",
            message="Only .docx files are supported.",
        )

    all_cis = db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
    existing_by_num = {
        ci.chapters: ci for ci in all_cis
        if ci.chapters and ci.chapters.isdigit()
    }
    existing_numbers = sorted(int(num) for num in existing_by_num.keys())
    new_number = int(raw_number)
    number_padded = f"{new_number:02d}"

    existing_chapter = existing_by_num.get(number_padded) or existing_by_num.get(str(new_number))
    if existing_chapter and not allow_revision:
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="CHAPTER_NUMBER_DUPLICATE",
            message=f"Chapter {number_padded} already exists.",
        )

    if not existing_chapter:
        expected_next = (existing_numbers[-1] + 1) if existing_numbers else 1
        if new_number != expected_next:
            return _error_response(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="CHAPTER_NUMBER_NOT_SEQUENTIAL",
                message=f"Chapter numbers must be sequential. Expected {expected_next:02d}, got {number_padded}.",
            )

    title = Path(os.path.basename(file.filename)).stem.strip() if file.filename else f"Chapter {number_padded}"

    if existing_chapter and allow_revision:
        result = chapter_service.reset_chapter_for_revision(
            db,
            project_id=project_id,
            chapter_id=existing_chapter.id,
            upload_dir=file_service.UPLOAD_DIR,
            title=title,
        )
        new_chapter = result["chapter"]
    else:
        result = chapter_service.create_chapter(
            db,
            project_id=project_id,
            number=number_padded,
            title=title,
            upload_dir=file_service.UPLOAD_DIR,
            # "Received" — matches the pending-planning status used elsewhere (e.g. sync-chapters)
            # until this chapter is planned and approved on the Planning page.
            status="Received",
        )
        new_chapter = result["chapter"]
    if not new_chapter:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    upload_result = file_service.upload_chapter_files(
        db,
        project_id=project_id,
        chapter_id=new_chapter.id,
        category="Manuscript",
        files=[file],
        actor_user_id=viewer.id,
        upload_dir=file_service.UPLOAD_DIR,
    )

    # Best-effort manuscript page/word count extraction — a failure here must never
    # block chapter creation, it just leaves manuscript_pages/word_count unset.
    uploaded_path = (
        upload_result["uploaded"][0]["file"].path if upload_result["uploaded"] else None
    )
    if uploaded_path and os.path.exists(uploaded_path):
        word_count = None
        page_count = None
        try:
            import docx
            doc = docx.Document(uploaded_path)
            word_count = sum(len(p.text.split()) for p in doc.paragraphs)
        except Exception:
            pass
        try:
            from lxml import etree as ET
            NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
            with zipfile.ZipFile(uploaded_path) as z:
                if "docProps/app.xml" in z.namelist():
                    with z.open("docProps/app.xml") as f:
                        tree = ET.parse(f)
                        pages_el = tree.find(f"{{{NS}}}Pages")
                        if pages_el is not None and pages_el.text:
                            page_count = int(pages_el.text)
        except Exception:
            pass

        if word_count is not None:
            new_chapter.word_count = word_count
        if page_count is not None:
            new_chapter.manuscript_pages = page_count
            project.manuscript_pages = sum(
                ci.manuscript_pages or 0
                for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
            )

    db.commit()
    db.refresh(new_chapter)
    email_drafts: list[dict] = []
    if upload_result["uploaded"] and _is_cgrn_no_schedule_project(project):
        new_chapter.status = "In-progress"
        _, _, wf_used = _ensure_workflow_stage_details_for_chapter(
            db,
            project,
            new_chapter,
            workflow_name=new_chapter.workflow or project.workflow_name,
            actor_username=viewer.username,
        )
        db.commit()
        db.refresh(new_chapter)
        kind = _record_chapter_batch(db, project, [new_chapter.chapters], operator=viewer.username)
        db.refresh(new_chapter)
        if send_email:
            email_drafts = _plan_email_drafts(project, kind, [new_chapter.chapters], operator=viewer.username,
                                              workflow_name=wf_used)
    return {**ChapterInfoResponse.model_validate(new_chapter).model_dump(mode="json"), "email_drafts": email_drafts}


@router.post("/projects/{project_id}/chapters/create-with-art", response_model=schemas_v2.ChapterWithPlanEmailResponse)
def api_v2_create_chapter_with_art(
    project_id: int,
    number: str = Form(...),
    file: UploadFile = FastAPIFile(...),
    send_email: bool = Form(True),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    raw_number = number.strip()
    if not raw_number.isdigit():
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="CHAPTER_NUMBER_INVALID",
            message="Chapter number must be numeric, e.g. 01.",
        )

    if not file.filename:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE",
            message="No filename provided.",
        )

    import re as _re
    from sqlalchemy import or_ as _or
    existing_art_chapters = [
        ci for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
        if ci.chapters and _re.match(r'^Ch\s+(\d+)\s+-\s+Art$', ci.chapters)
    ]
    existing_art_numbers = sorted(
        int(_re.match(r'^Ch\s+(\d+)\s+-\s+Art$', ci.chapters).group(1)) for ci in existing_art_chapters
    )

    new_number = int(raw_number)
    art_chapter_name = f"Ch {new_number:02d} - Art"
    if new_number in existing_art_numbers:
        return _error_response(
            status_code=status.HTTP_409_CONFLICT,
            code="CHAPTER_NUMBER_DUPLICATE",
            message=f"{art_chapter_name} already exists.",
        )

    expected_next = (existing_art_numbers[-1] + 1) if existing_art_numbers else 1
    if new_number != expected_next:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="CHAPTER_NUMBER_NOT_SEQUENTIAL",
            message=f"Art chapter numbers must be sequential. Expected {expected_next:02d}, got {new_number:02d}.",
        )

    number_padded = f"{new_number:02d}"
    result = chapter_service.create_chapter(
        db,
        project_id=project_id,
        number=art_chapter_name,
        title=f"Chapter {number_padded} Art",
        upload_dir=file_service.UPLOAD_DIR,
        # "Received" — matches the pending-planning status used elsewhere (e.g. sync-chapters)
        # until this chapter is planned and approved on the Planning page.
        status="Received",
    )
    new_chapter = result["chapter"]
    if not new_chapter:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    # Inherit the Art track's workflow from an existing Art chapter, same derivation the
    # frontend already uses for activeWorkflowName (artChapters[0]?.workflow).
    existing_art_workflow = next((ci.workflow for ci in existing_art_chapters if ci.workflow), None)
    if existing_art_workflow:
        new_chapter.workflow = existing_art_workflow
        db.commit()
        db.refresh(new_chapter)

    dest_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, art_chapter_name, "Art")
    os.makedirs(dest_dir, exist_ok=True)

    if file.filename.lower().endswith(".zip"):
        temp_dir = tempfile.mkdtemp()
        try:
            zip_path = os.path.join(temp_dir, file.filename)
            with open(zip_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

            with zipfile.ZipFile(zip_path, "r") as z:
                for member in z.namelist():
                    fname = os.path.basename(member)
                    if not fname or member.endswith("/") or "__MACOSX" in member or fname.startswith("."):
                        continue
                    with z.open(member) as src, open(os.path.join(dest_dir, fname), "wb") as dst:
                        shutil.copyfileobj(src, dst)

                    ext = fname.split(".")[-1].lower() if "." in fname else ""
                    db.add(models.File(
                        project_id=project.id,
                        chapter_id=new_chapter.id,
                        filename=fname,
                        file_type=ext,
                        category="Art",
                        path=os.path.join(dest_dir, fname),
                        version=1,
                        uploaded_at=now_ist_naive(),
                        uploaded_by_id=viewer.id,
                    ))
            db.commit()
            db.refresh(new_chapter)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
    else:
        fname = file.filename
        dest_path = os.path.join(dest_dir, fname)
        with open(dest_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        ext = fname.split(".")[-1].lower() if "." in fname else ""
        db.add(models.File(
            project_id=project.id,
            chapter_id=new_chapter.id,
            filename=fname,
            file_type=ext,
            category="Art",
            path=dest_path,
            version=1,
            uploaded_at=now_ist_naive(),
            uploaded_by_id=viewer.id,
        ))
        db.commit()
        db.refresh(new_chapter)

    # Art auto-plan: Art schedule from the Art track workflow + "New Art batch" draft (sent after approval).
    from app.domains.workflow.api_v1 import plan_track_workflow
    art_wf = plan_track_workflow(db, project, "art")
    rows_created, email_drafts, plan_skip = _art_plan_and_email(
        db, project, [new_chapter], art_workflow=art_wf, viewer=viewer, send_email=send_email)
    db.refresh(new_chapter)
    return {**ChapterInfoResponse.model_validate(new_chapter).model_dump(mode="json"),
            "plan_rows_created": rows_created, "email_queued": False, "email_drafts": email_drafts,
            "plan_skipped_reason": plan_skip}


@router.post("/projects/{project_id}/chapters/create-with-manuscript-zip", response_model=schemas_v2.ChapterZipUploadResponse)
def api_v2_create_chapters_with_manuscript_zip(
    project_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = FastAPIFile(...),
    workflow_name: str | None = Form(None),
    allow_revision: bool = Form(False),
    ma_first: bool = Form(False),
    ma_due: str | None = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    if ma_first:
        from app.services import ma_intake
        ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
        from app.domains.workflow.api_v1 import queue_ma_triggered_email
        res = ma_intake.ingest_ma_batch(
            db, project, uploads=[file], ma_due_str=ma_due, uploaded_by_id=viewer.id, actor_username=viewer.username
        )
        queue_ma_triggered_email(
            background_tasks,
            project.id,
            batch_no=res["batch_no"],
            file_count=len(res.get("files") or []),
            ma_due=ma_due,
            triggered_by=viewer.username,
        )
        return {
            "created": [res["inputs_chapter"]],
            "skipped": [],
            "plan_rows_created": 0,
            "email_queued": True,
            "email_drafts": [],
            "batch_no": res["batch_no"],
            "inputs_chapter": res["chapter_label"],
        }

    if workflow_name and workflow_name.strip():
        file_details = getattr(project, "file_details", None) or {}
        if not isinstance(file_details, dict): file_details = {}
        track_wfs = file_details.get("track_workflows", {})
        if not isinstance(track_wfs, dict): track_wfs = {}
        track_wfs["manuscript"] = workflow_name.strip()
        file_details["track_workflows"] = track_wfs
        project.file_details = file_details
        flag_modified(project, "file_details")
        db.commit()

    if not file.filename or not file.filename.lower().endswith(".zip"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_TYPE",
            message="Only .zip files are supported.",
        )

    all_cis = db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
    existing_by_num = {
        ci.chapters: ci for ci in all_cis
        if ci.chapters and ci.chapters.isdigit()
    }

    created: list = []
    skipped: list = []

    temp_dir = tempfile.mkdtemp()
    try:
        zip_path = os.path.join(temp_dir, file.filename)
        with open(zip_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(temp_dir)

        for root, _dirs, filenames in os.walk(temp_dir):
            for fname in filenames:
                if fname == file.filename or "__MACOSX" in root or fname.startswith("."):
                    continue

                full_path = os.path.join(root, fname)
                number_padded = file_service.extract_chapter_number_from_filename(fname)
                if not number_padded:
                    rel_path = os.path.relpath(full_path, temp_dir)
                    for part in reversed(rel_path.replace("\\", "/").split("/")[:-1]):
                        number_padded = file_service.extract_chapter_number_from_filename(part)
                        if number_padded:
                            break

                if not number_padded:
                    skipped.append({"filename": fname, "reason": "Could not determine a chapter number from the file name."})
                    continue

                existing_chapter = existing_by_num.get(number_padded) or (existing_by_num.get(str(int(number_padded))) if number_padded.isdigit() else None)
                if existing_chapter and not allow_revision:
                    skipped.append({"filename": fname, "reason": f"Chapter {number_padded} already exists."})
                    continue

                title = Path(os.path.basename(fname)).stem.strip() if fname else f"Chapter {number_padded}"

                if existing_chapter and allow_revision:
                    result = chapter_service.reset_chapter_for_revision(
                        db,
                        project_id=project_id,
                        chapter_id=existing_chapter.id,
                        upload_dir=file_service.UPLOAD_DIR,
                        title=title,
                        workflow_name=workflow_name,
                    )
                else:
                    result = chapter_service.create_chapter(
                        db,
                        project_id=project_id,
                        number=number_padded,
                        title=title,
                        upload_dir=file_service.UPLOAD_DIR,
                        status="Received",
                        workflow_name=workflow_name,
                    )
                new_chapter = result["chapter"]
                if not new_chapter:
                    skipped.append({"filename": fname, "reason": "Project not found."})
                    continue

                with open(full_path, "rb") as fh:
                    upload_stub = UploadFile(filename=fname, file=fh)
                    file_service.upload_chapter_files(
                        db,
                        project_id=project_id,
                        chapter_id=new_chapter.id,
                        category="Manuscript",
                        files=[upload_stub],
                        actor_user_id=viewer.id,
                        upload_dir=file_service.UPLOAD_DIR,
                    )

                word_count = None
                page_count = None
                if full_path.lower().endswith(".docx") and os.path.exists(full_path):
                    try:
                        import docx
                        doc = docx.Document(full_path)
                        word_count = sum(len(p.text.split()) for p in doc.paragraphs)
                    except Exception:
                        pass
                    try:
                        from lxml import etree as ET
                        NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
                        with zipfile.ZipFile(full_path) as z:
                            if "docProps/app.xml" in z.namelist():
                                with z.open("docProps/app.xml") as f:
                                    tree = ET.parse(f)
                                    pages_el = tree.find(f"{{{NS}}}Pages")
                                    if pages_el is not None and pages_el.text:
                                        page_count = int(pages_el.text)
                    except Exception:
                        pass
                        
                if word_count is not None:
                    new_chapter.word_count = word_count
                if page_count is not None:
                    new_chapter.manuscript_pages = page_count
                    project.manuscript_pages = sum(
                        ci.manuscript_pages or 0
                        for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
                    )
                db.commit()

                existing_by_num[number_padded] = new_chapter
                db.refresh(new_chapter)
                created.append(new_chapter)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return schemas_v2.ChapterZipUploadResponse(
        created=created,
        skipped=[schemas_v2.ChapterZipSkippedItem(**item) for item in skipped],
    )


def _normalize_weekly_chapter_label(raw: str) -> str:
    """Normalize a weekly chapter label; converts YYYY-MM-DD to DD-MMM-YY (e.g. 02-Nov-26)."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        try:
            dt = datetime.strptime(cleaned, "%Y-%m-%d")
            return dt.strftime("%d-%b-%y")
        except ValueError:
            pass
    cleaned = re.sub(r"[\\/:*?\"<>|]+", "-", cleaned).strip(" .")
    return cleaned


def _parse_weekly_label_date(raw: str | None):
    """Best-effort parse of YYYY-MM-DD or DD-MMM-YY/YYYY into a date object."""
    val = (raw or "").strip()
    if not val:
        return None
    from datetime import date as _date
    try:
        return _date.fromisoformat(val[:10])
    except ValueError:
        pass
    for fmt in ("%d-%b-%y", "%d-%b-%Y"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def _to_app_utc_datetime(d, *, end_of_day: bool = True):
    """Convert a date into UTC datetime at start or end of day in app timezone."""
    from datetime import time as _time, timezone as _tz
    from app.utils.timezone import get_app_timezone
    app_tz = get_app_timezone()
    local_dt = datetime.combine(d, _time(23, 59, 59) if end_of_day else _time(9, 0, 0))
    if hasattr(app_tz, "localize"):
        return app_tz.localize(local_dt).astimezone(_tz.utc)
    return local_dt.replace(tzinfo=app_tz).astimezone(_tz.utc)


def _parse_weekly_due_datetime(due_str: str | None):
    """Parse YYYY-MM-DD or ISO date into UTC datetime at 23:59:59 in app timezone."""
    val = (due_str or "").strip()
    if not val:
        return None
    from datetime import date as _date, timezone as _tz
    try:
        d = _date.fromisoformat(val[:10])
        return _to_app_utc_datetime(d, end_of_day=True)
    except ValueError:
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt.astimezone(_tz.utc) if dt.tzinfo else dt.replace(tzinfo=_tz.utc)
        except ValueError:
            return None


def _normalize_weekly_category(raw: str | None) -> str | None:
    val = (raw or "Manuscript").strip().lower()
    if val in ("", "manuscript", "input", "inputs"):
        return "Manuscript"
    if val in ("misc", "final delivery", "final_delivery", "final edited", "final_edited", "edited"):
        return "Misc"
    return None


def _is_cgrn_no_schedule_project(project: Project) -> bool:
    fd = getattr(project, "file_details", None) or {}
    if isinstance(fd, dict) and (fd.get("skip_planning") or fd.get("project_mode") == "weekly_batch"):
        return True
    div = (getattr(project, "division_code", None) or "").upper()
    cname = (getattr(project, "client_name", None) or "").lower()
    pcode = (getattr(project, "project_code", None) or getattr(project, "code", None) or "").upper()
    return "CGRN" in div or "common ground" in cname or "CGRN" in pcode


def _ordered_workflow_stage_names(db: Session, workflow_name: str | None) -> list[str]:
    from app.domains.workflow.models import WorkflowMaster as _WorkflowMaster
    wf = (workflow_name or "").strip() or "Language Editing Only"
    rows = db.query(_WorkflowMaster).filter(_WorkflowMaster.workflow_name == wf).order_by(_WorkflowMaster.id.asc()).all()
    if not rows:
        return ["Language Editing"]
    by_name = {r.stage_name: r for r in rows}
    first = next((r for r in rows if not (r.previous_stage or "").strip()), rows[0])
    ordered: list[str] = []
    seen: set[str] = set()
    curr = first
    while curr and curr.stage_name not in seen:
        ordered.append(curr.stage_name)
        seen.add(curr.stage_name)
        curr = by_name.get(curr.next_stage) if curr.next_stage else None
    for r in rows:
        if r.stage_name not in seen:
            ordered.append(r.stage_name)
            seen.add(r.stage_name)
    return ordered


def _record_chapter_batch(db: Session, project: Project, chapters: list[str], *, operator: str | None,
                          label: str | None = None) -> str:
    """Record new manuscript chapters as the next chapter batch (Batch 1 on the project's first plan) and return
    the plan email kind to send: "launch" for the first planned chapters, else "chapter_batch". Commits."""
    from app.domains.workflow import stage_service as _ss
    first = _ss.is_first_plan(db, project, chapters)
    try:
        _ss.record_batch(db, project, "chapter", chapters, label=label, created_by=operator)
        db.commit()
    except Exception as e:  # never block the upload on batch bookkeeping
        db.rollback()
        logging.getLogger(__name__).warning("Recording chapter batch failed for %s: %s", project.project_code, e)
    return "launch" if first else "chapter_batch"


def _plan_email_drafts(project: Project, kind: str, chapters: list[str] | None, *, operator: str | None,
                       workflow_name: str | None = None, reason: str | None = None) -> list[dict]:
    """Draft of the plan email for the approve-&-send popup (nothing is sent here); [] when the template is
    disabled or there are no recipients."""
    from app.domains.workflow.api_v1 import plan_email_drafts
    chs = None if kind in ("launch", "plan_updated") else chapters
    return plan_email_drafts(project.project_code, [(kind, chs)], reason=reason, operator=operator,
                             workflow_name=workflow_name)


def _plan_art_chapters(db: Session, project: Project, chapters: list, *, art_workflow: str | None,
                       actor_username: str) -> tuple[int, str | None]:
    """Build the Art plan rows of new / revised Art chapters with the Art track workflow (SLA from Stage
    Management, bounded by the project due date). Returns (rows created, skip reason or None)."""
    from app.domains.workflow.api_v1 import _workflow_exists
    from app.domains.workflow.models import StageDetail as _SD
    if not art_workflow or not _workflow_exists(db, art_workflow):
        logging.getLogger(__name__).warning("Project %s has no Art workflow; Art plan not created.", project.project_code)
        return 0, "No Art workflow is set for this project; the Art schedule was not created."
    due_utc = _to_app_utc_datetime(project.due_date, end_of_day=True) if getattr(project, "due_date", None) else None
    created = 0
    for ch in chapters:
        before = db.query(_SD).filter(_SD.project == project.project_code, _SD.chapters == ch.chapters).count()
        ch.workflow = art_workflow
        _ensure_workflow_stage_details_for_chapter(db, project, ch, workflow_name=art_workflow, due_utc=due_utc,
                                                   actor_username=actor_username)
        after = db.query(_SD).filter(_SD.project == project.project_code, _SD.chapters == ch.chapters).count()
        created += max(0, after - before)
        if (ch.status or "") == "Received":
            ch.status = "In-progress"
    db.commit()
    return created, None


def _art_plan_and_email(db: Session, project: Project, chapters: list, *, art_workflow: str | None,
                        viewer, send_email: bool) -> tuple[int, list[dict], str | None]:
    """Art upload: build the Art schedule, record the Art batch and draft the "New Art batch" mail (sent only
    after the user approves it). Returns (plan_rows_created, email_drafts, skip reason)."""
    from app.domains.workflow import stage_service as _ss
    if not chapters:
        return 0, [], None
    try:
        rows, skip = _plan_art_chapters(db, project, chapters, art_workflow=art_workflow, actor_username=viewer.username)
    except Exception as e:
        db.rollback()
        logging.getLogger(__name__).error("Art plan failed for %s: %s", project.project_code, e, exc_info=True)
        return 0, [], f"Art schedule could not be created: {e}"
    if skip:
        return 0, [], skip
    labels = [c.chapters for c in chapters]
    try:
        _ss.record_batch(db, project, "art", labels, created_by=viewer.username)
        db.commit()
    except Exception as e:
        db.rollback()
        logging.getLogger(__name__).warning("Recording Art batch failed for %s: %s", project.project_code, e)
    drafts = _plan_email_drafts(project, "art_batch", labels, operator=viewer.username) if send_email else []
    return rows, drafts, None


def _plan_dates_snapshot(sd) -> dict:
    return {
        "planned_start_date": sd.planned_start_date.isoformat() if sd.planned_start_date else None,
        "planned_end_date": sd.planned_end_date.isoformat() if sd.planned_end_date else None,
        "sla": sd.sla,
    }


def _record_plan_date_change(sd, before: dict, actor: str | None, at: datetime) -> None:
    """History entry (same shape as the Planning page save) when a planned date really moved; read by the
    "Plan updated" email for old -> new due dates."""
    after = _plan_dates_snapshot(sd)
    day = lambda v: (v or "").split("T")[0]  # noqa: E731
    if day(before["planned_start_date"]) == day(after["planned_start_date"]) and             day(before["planned_end_date"]) == day(after["planned_end_date"]):
        return
    history = list(sd.history or [])
    history.append({"reason": "Due date updated", "changed_at": at.isoformat(), "changed_by": actor or "system",
                    "before": before, "after": after})
    sd.history = history
    try:
        flag_modified(sd, "history")
    except Exception:
        pass


def _ensure_workflow_stage_details_for_chapter(
    db: Session,
    project: Project,
    chapter: ChapterInfo,
    *,
    workflow_name: str | None = None,
    received_utc: datetime | None = None,
    due_utc: datetime | None = None,
    explicit_due_update: bool = False,
    actor_username: str = "system",
    clean_assignee: str | None = None,
    clean_qa: str | None = None,
):
    """Ensure StageDetail rows exist in topological workflow order for every stage in resolved_wf."""
    from datetime import timedelta as _td, timezone as _tz
    from app.domains.workflow import custody as _custody, stage_service as _stage_service
    from app.domains.workflow.models import StageDetail as _StageDetail, StageMaster as _StageMaster

    resolved_wf = (workflow_name or "").strip() or chapter.workflow or project.workflow_name or "Language Editing Only"
    ordered_stages = _ordered_workflow_stage_names(db, resolved_wf)
    skipped_stages = _stage_service.project_skipped_stages(db, project.project_code, chapter.chapters)
    if skipped_stages:
        filtered_stages = [s for s in ordered_stages if s not in skipped_stages]
        if filtered_stages:
            ordered_stages = filtered_stages
    first_stage = ordered_stages[0]

    now_utc = datetime.now(_tz.utc)
    base_start = received_utc or now_utc
    if base_start.tzinfo is None:
        base_start = base_start.replace(tzinfo=_tz.utc)

    overall_due = due_utc or chapter.due_date
    if overall_due and overall_due.tzinfo is None:
        overall_due = overall_due.replace(tzinfo=_tz.utc)

    if not chapter.stage_name:
        chapter.stage_name = first_stage
    if not chapter.workflow:
        chapter.workflow = resolved_wf

    import math
    from app.services import tat as _tat

    _lvl = _tat.level_index(getattr(project, "composition", None))
    _tc = chapter.tat_counts or {}
    _pages = chapter.manuscript_pages if getattr(chapter, "manuscript_pages", None) is not None else None
    stage_slas = {}
    for sm in db.query(_StageMaster).filter(_StageMaster.stage_name.in_(ordered_stages)).all():
        _days, _how, _est = _tat.stage_days(
            _tat.effective_rule(sm, project.division_code),
            _lvl,
            {
                "pages": _pages,
                "proof_pages": _tc.get("proof_pages"),
                "counts": _tc.get("counts") or {},
                "corrections": (_tc.get("corrections") or {}).get(sm.stage_name),
            },
        )
        stage_slas[sm.stage_name] = max(1, int(math.ceil(_days))) if _days else 1

    existing_rows = {
        r.stage_name: r
        for r in db.query(_StageDetail).filter(
            _StageDetail.project == project.project_code,
            _StageDetail.chapters == chapter.chapters,
        ).all()
    }

    # Same calendar as the Planning page: working days only (Sundays, 2nd/4th Saturdays and PeopleHub holidays
    # off), the start day counts as day 1, and the next stage starts the next working day after the previous due.
    from app.services import tat_replan as _replan
    _cal = _replan.load_calendar()
    _local = _stage_service.local_date

    created_or_loaded: list[_StageDetail] = []
    cur_day = _replan.ensure_working_day(_local(base_start), _cal)
    total_stages = len(ordered_stages)
    for idx, st_name in enumerate(ordered_stages):
        sla_days = stage_slas.get(st_name, 1)
        is_last = idx == total_stages - 1
        # first stage keeps the received time when that day is a working day
        st_start = base_start if idx == 0 and _local(base_start) == cur_day else _replan.at_local(cur_day, 9)
        cand_end = _replan.at_local(_replan.due_after(cur_day, sla_days, _cal))
        if total_stages == 1:
            st_end = overall_due or cand_end
            st_start = min(st_start, st_end) if overall_due else st_start
        else:
            if is_last and overall_due is not None:
                st_end = max(st_start, overall_due)
            elif overall_due is not None:
                st_end = min(overall_due, cand_end)
                if st_end < st_start:
                    st_end = st_start
            else:
                st_end = cand_end

        sd_row = existing_rows.get(st_name)
        if not sd_row:
            is_first = idx == 0
            row_assignee = clean_assignee if is_first else None
            row_qa = clean_qa if is_first else None
            initial_custody = _custody.IN_PROGRESS if row_assignee else _custody.UNASSIGNED
            sd_row = _StageDetail(
                client=project.division_code or "",
                project=project.project_code,
                chapters=chapter.chapters,
                project_manager_name=project.project_manager,
                assignee_name=row_assignee,
                qa_assignee=row_qa,
                planned_start_date=st_start,
                planned_end_date=st_end if (is_last or overall_due is not None or total_stages > 1) else overall_due,
                actual_start_date=now_utc if row_assignee else None,
                stage_name=st_name,
                workflow=resolved_wf,
                complexity_level=getattr(project, "composition", None) or "Medium",
                stage_level=idx + 1,
                stage_status="In-progress",
                custody_status=initial_custody,
                assigned_by=actor_username if row_assignee else None,
                priority=getattr(project, "priority", None) or "Normal",
                history=[],
            )
            _custody.record_event(
                sd_row,
                "assign" if row_assignee else "arrived",
                actor_username,
                to_status=initial_custody,
                extra={"assignee": row_assignee, "week_label": chapter.chapters},
                at=now_utc,
            )
            db.add(sd_row)
        elif idx == 0:
            if explicit_due_update and overall_due is not None:
                _before = _plan_dates_snapshot(sd_row)
                sd_row.planned_end_date = overall_due
                if sd_row.planned_start_date:
                    sd_s = sd_row.planned_start_date if sd_row.planned_start_date.tzinfo else sd_row.planned_start_date.replace(tzinfo=_tz.utc)
                    if overall_due < sd_s:
                        sd_row.planned_start_date = overall_due
                _record_plan_date_change(sd_row, _before, actor_username, now_utc)
            if clean_assignee is not None:
                before_c = _custody.effective_custody(sd_row)
                sd_row.assignee_name = clean_assignee
                if not sd_row.actual_start_date:
                    sd_row.actual_start_date = now_utc
                if before_c == _custody.UNASSIGNED:
                    _custody.set_status(sd_row, _custody.IN_PROGRESS)
                _custody.record_event(
                    sd_row,
                    "assign",
                    actor_username,
                    from_status=before_c,
                    to_status=_custody.effective_custody(sd_row),
                    extra={"assignee": clean_assignee},
                    at=now_utc,
                )
            if clean_qa is not None:
                sd_row.qa_assignee = clean_qa
        elif is_last and explicit_due_update and overall_due is not None:
            _before = _plan_dates_snapshot(sd_row)
            sd_row.planned_end_date = overall_due
            if sd_row.planned_start_date:
                sd_s = sd_row.planned_start_date if sd_row.planned_start_date.tzinfo else sd_row.planned_start_date.replace(tzinfo=_tz.utc)
                if overall_due < sd_s:
                    sd_row.planned_start_date = overall_due
            _record_plan_date_change(sd_row, _before, actor_username, now_utc)

        created_or_loaded.append(sd_row)
        cur_day = _replan.next_working_day(_local(st_end), _cal)

    db.commit()
    for r in created_or_loaded:
        db.refresh(r)
    return created_or_loaded[0], created_or_loaded, resolved_wf


_WEEKLY_BATCH_FOLDER_NAMES = {
    "Manuscript": "Inputs",
    "Misc": "Edited Files",
}


def _get_or_create_chapter_folder(
    db: Session,
    *,
    project_id: int,
    chapter_id: int,
    category: str,
    name: str,
    actor_user_id: int | None = None,
) -> models.ChapterFolder:
    """Return an existing top-level ChapterFolder (case-insensitive) or create it."""
    norm_cat = file_service.normalize_category(category)
    existing = db.query(models.ChapterFolder).filter(
        models.ChapterFolder.project_id == project_id,
        models.ChapterFolder.chapter_id == chapter_id,
        func.lower(models.ChapterFolder.category) == norm_cat.lower(),
        models.ChapterFolder.parent_id.is_(None),
        func.lower(models.ChapterFolder.name) == name.lower(),
    ).first()
    if existing:
        return existing
    folder = models.ChapterFolder(
        project_id=project_id,
        chapter_id=chapter_id,
        category=norm_cat,
        parent_id=None,
        name=name,
        created_by_id=actor_user_id,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


@router.post("/projects/{project_id}/chapters/weekly-batch")
def api_v2_create_weekly_batch_chapter(
    project_id: int,
    background_tasks: BackgroundTasks,
    week_label: str = Form(""),
    due_date: str | None = Form(None),
    received_date: str | None = Form(None),
    category: str | None = Form("Manuscript"),
    assignee: str | None = Form(None),
    qa_assignee: str | None = Form(None),
    workflow_name: str | None = Form(None),
    send_approval_mail: bool = Form(True),
    ma_first: bool = Form(False),
    ma_due: str | None = Form(None),
    files: List[UploadFile] = FastAPIFile(default=[]),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Create or append to a weekly chapter (e.g. 02-Nov-26), auto-generate workflow StageDetail
    schedules without ProjectPlanningPage, upload multiple .docx (or .zip) files into
    Manuscript (input) or Misc (Final Edited), and send Book-style Plan Approval mail on MSS upload."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    if ma_first:
        from app.services import ma_intake
        ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
        from app.domains.workflow.api_v1 import queue_ma_triggered_email
        res = ma_intake.ingest_ma_batch(
            db, project, uploads=files, ma_due_str=ma_due or due_date, uploaded_by_id=viewer.id, actor_username=viewer.username
        )
        if send_approval_mail:
            queue_ma_triggered_email(
                background_tasks,
                project.id,
                batch_no=res["batch_no"],
                file_count=len(res.get("files") or []),
                ma_due=ma_due or due_date,
                triggered_by=viewer.username,
            )
        return {
            "status": "ok",
            "chapter": ChapterInfoResponse.model_validate(res["inputs_chapter"]).model_dump(),
            "batch_no": res["batch_no"],
            "inputs_chapter": res["chapter_label"],
            "uploaded_count": len(res["files"]),
            "email_queued": bool(send_approval_mail),
            "email_drafts": [],
        }

    norm_label = _normalize_weekly_chapter_label(week_label)
    if not norm_label or norm_label in (".", ".."):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_WEEK_LABEL",
            message="Week chapter label is required (e.g. 02-Nov-26).",
        )

    target_category = _normalize_weekly_category(category)
    if not target_category:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_CATEGORY",
            message="Category must be Manuscript (input) or Misc (final edited).",
        )

    parsed_due_utc = _parse_weekly_due_datetime(due_date)
    if due_date and due_date.strip() and parsed_due_utc is None:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_DUE_DATE",
            message="Due date must be in YYYY-MM-DD or ISO format.",
        )

    parsed_received_date = _parse_weekly_label_date(received_date)
    if received_date and received_date.strip() and parsed_received_date is None:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_RECEIVED_DATE",
            message="Received date must be in YYYY-MM-DD or DD-MMM-YY format.",
        )
    if parsed_received_date is None:
        parsed_received_date = _parse_weekly_label_date(norm_label)

    from app.domains.workflow import custody as _custody, stage_service as _stage_service
    from app.domains.workflow.models import StageDetail as _StageDetail
    from datetime import timedelta as _td, timezone as _tz

    now_utc = datetime.now(_tz.utc)
    received_utc = _to_app_utc_datetime(parsed_received_date, end_of_day=False) if parsed_received_date else now_utc
    if parsed_due_utc is None and parsed_received_date is not None and not (due_date and due_date.strip()):
        # Default weekly SLA: Monday received -> Friday delivery (+4 days) when due_date is omitted on initial batch creation
        auto_due_utc = _to_app_utc_datetime(parsed_received_date + _td(days=4), end_of_day=True)
    else:
        auto_due_utc = parsed_due_utc

    resolved_wf = (workflow_name or "").strip() or project.workflow_name or "Language Editing Only"
    ordered_stage_names = _ordered_workflow_stage_names(db, resolved_wf)
    stage_name = ordered_stage_names[0]

    # Validate optional assignee / qa_assignee against the starting stage
    clean_assignee = (assignee or "").strip() or None
    clean_qa = (qa_assignee or "").strip() or None
    if clean_assignee:
        person = _stage_service.validate_assignee(db, clean_assignee)
        _stage_service.ensure_role_allowed(db, person, stage_name)
    if clean_qa:
        qa_person = _stage_service.validate_assignee(db, clean_qa)
        _stage_service.ensure_role_allowed(db, qa_person, stage_name)

    existing_ch = db.query(ChapterInfo).filter(
        ChapterInfo.project == project.project_code,
        ChapterInfo.chapters == norm_label,
    ).first()
    created_new_chapter = existing_ch is None

    if existing_ch:
        chapter = existing_ch
        if parsed_due_utc is not None:
            chapter.due_date = parsed_due_utc
        if clean_assignee is not None:
            chapter.current_assignee_name = clean_assignee
        if not chapter.stage_name:
            chapter.stage_name = stage_name
        if not chapter.workflow:
            chapter.workflow = resolved_wf
        db.commit()
        db.refresh(chapter)
    else:
        chapter = chapter_service.create_chapter(
            db,
            project_id=project_id,
            number=norm_label,
            title=norm_label,
            upload_dir=file_service.UPLOAD_DIR,
            status="In-progress",
            workflow_name=resolved_wf,
        )["chapter"]
        chapter.stage_name = stage_name
        chapter.workflow = resolved_wf
        if auto_due_utc is not None:
            chapter.due_date = auto_due_utc
        if clean_assignee is not None:
            chapter.current_assignee_name = clean_assignee
        db.commit()
        db.refresh(chapter)

    had_existing_sd = db.query(_StageDetail).filter(
        _StageDetail.project == project.project_code,
        _StageDetail.chapters == norm_label,
    ).first() is not None

    sd, all_sds, resolved_wf = _ensure_workflow_stage_details_for_chapter(
        db,
        project,
        chapter,
        workflow_name=resolved_wf,
        received_utc=received_utc,
        due_utc=parsed_due_utc if had_existing_sd else auto_due_utc,
        explicit_due_update=parsed_due_utc is not None,
        actor_username=viewer.username,
        clean_assignee=clean_assignee,
        clean_qa=clean_qa,
    )

    # Unpack any uploaded ZIPs into individual .docx UploadFiles, or pass direct .docx files through
    temp_dir = tempfile.mkdtemp()
    file_handles: list = []
    staged_uploads: list[UploadFile] = []
    skipped_items: list[dict] = []

    try:
        for upload in files or []:
            fname = os.path.basename(upload.filename or "").strip()
            if not fname or fname.startswith("."):
                continue
            if fname.lower().endswith(".zip"):
                zip_tmp = os.path.join(temp_dir, fname)
                with open(zip_tmp, "wb") as zbuf:
                    shutil.copyfileobj(upload.file, zbuf)
                try:
                    with zipfile.ZipFile(zip_tmp, "r") as zf:
                        for idx, member in enumerate(zf.namelist()):
                            m_name = os.path.basename(member)
                            if not m_name or member.endswith("/") or "__MACOSX" in member or m_name.startswith("."):
                                continue
                            if not m_name.lower().endswith(".docx"):
                                skipped_items.append({"filename": m_name, "code": "UNSUPPORTED_TYPE", "message": "Only .docx files are supported."})
                                continue
                            out_path = os.path.join(temp_dir, f"{idx}_{m_name}")
                            with zf.open(member) as src, open(out_path, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                            fh = open(out_path, "rb")
                            file_handles.append(fh)
                            staged_uploads.append(UploadFile(filename=m_name, file=fh))
                except zipfile.BadZipFile:
                    skipped_items.append({"filename": fname, "code": "INVALID_ZIP", "message": "Invalid ZIP archive."})
            elif fname.lower().endswith(".docx"):
                staged_uploads.append(upload)
            else:
                skipped_items.append({"filename": fname, "code": "UNSUPPORTED_TYPE", "message": "Only .docx or .zip files are supported."})

        uploaded_records = []
        target_folder = None
        if staged_uploads:
            folder_name = _WEEKLY_BATCH_FOLDER_NAMES.get(target_category)
            if folder_name:
                target_folder = _get_or_create_chapter_folder(
                    db,
                    project_id=project_id,
                    chapter_id=chapter.id,
                    category=target_category,
                    name=folder_name,
                    actor_user_id=viewer.id,
                )
            up_res = file_service.upload_chapter_files(
                db,
                project_id=project_id,
                chapter_id=chapter.id,
                category=target_category,
                files=staged_uploads,
                actor_user_id=viewer.id,
                upload_dir=file_service.UPLOAD_DIR,
                folder_id=target_folder.id if target_folder else None,
            )
            uploaded_records = [_serialize_upload_result(item, viewer=viewer) for item in up_res["uploaded"]]
            skipped_items.extend(up_res["skipped"])
    finally:
        for fh in file_handles:
            try:
                fh.close()
            except Exception:
                pass
        shutil.rmtree(temp_dir, ignore_errors=True)

    # Best-effort total word/page count across all Manuscript files in this week chapter
    total_words = 0
    total_pages = 0
    has_word_metrics = False
    has_page_metrics = False
    for db_file in db.query(models.File).filter(models.File.chapter_id == chapter.id, models.File.category == "Manuscript").all():
        fpath = db_file.path
        if fpath and os.path.isfile(fpath) and fpath.lower().endswith(".docx"):
            try:
                import docx as _docx
                d = _docx.Document(fpath)
                total_words += sum(len(p.text.split()) for p in d.paragraphs)
                has_word_metrics = True
            except Exception:
                pass
            try:
                from lxml import etree as _ET
                _NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
                with zipfile.ZipFile(fpath) as _z:
                    if "docProps/app.xml" in _z.namelist():
                        with _z.open("docProps/app.xml") as _f:
                            _tree = _ET.parse(_f)
                            _pages_el = _tree.find(f"{{{_NS}}}Pages")
                            if _pages_el is not None and _pages_el.text:
                                total_pages += int(_pages_el.text)
                                has_page_metrics = True
            except Exception:
                pass

    if has_word_metrics:
        chapter.word_count = total_words
    if has_page_metrics:
        chapter.manuscript_pages = total_pages
        project.manuscript_pages = sum(
            ci.manuscript_pages or 0
            for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
        )
    chapter_service.sync_project_chapter_count(db, project)
    db.commit()
    db.refresh(chapter)
    db.refresh(sd)

    stage_owner = _stage_service.resolve_stage_owner_by_designation(
        db, stage_name, project_code=project.project_code, client_identifier=project.division_code
    )
    input_count = db.query(models.File).filter(models.File.chapter_id == chapter.id, models.File.category == "Manuscript").count()
    final_edited_count = db.query(models.File).filter(models.File.chapter_id == chapter.id, models.File.category == "Misc").count()

    approval_mail_queued = False
    email_drafts: list[dict] = []
    if target_category == "Manuscript" and (uploaded_records or created_new_chapter):
        kind = _record_chapter_batch(db, project, [norm_label], operator=viewer.username, label=norm_label)
        db.refresh(chapter)
        db.refresh(sd)
        if send_approval_mail:
            email_drafts = _plan_email_drafts(project, kind, [norm_label], operator=viewer.username,
                                              workflow_name=resolved_wf)
            # Nothing is queued any more: the mail goes out only after the user approves the draft.

    return {
        "status": "ok",
        "chapter": ChapterInfoResponse.model_validate(chapter).model_dump(),
        "task_id": sd.id,
        "custody_status": _custody.effective_custody(sd),
        "stage_owner": stage_owner.username if stage_owner else None,
        "stages_initialized": [r.stage_name for r in all_sds],
        "approval_mail_queued": approval_mail_queued,
        "email_drafts": email_drafts,
        "category": target_category,
        "folder_id": target_folder.id if target_folder else None,
        "folder_name": target_folder.name if target_folder else None,
        "input_count": input_count,
        "final_edited_count": final_edited_count,
        "schedule": {
            "stage_name": stage_name,
            "start_date": sd.planned_start_date.isoformat() if sd.planned_start_date else None,
            "due_date": sd.planned_end_date.isoformat() if sd.planned_end_date else None,
        },
        "uploaded": uploaded_records,
        "skipped": skipped_items,
    }


class ManualPlanApprovalEmailPayload(BaseModel):
    chapter_label: str | None = None
    reason: str | None = None


@router.post("/projects/{project_id}/send-plan-approval-email")
def api_v2_send_plan_approval_email(
    project_id: int,
    background_tasks: BackgroundTasks,
    payload: ManualPlanApprovalEmailPayload | None = Body(default=None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Trigger the Book-style Plan Approval email to workflow Stage Owners for a CGRN / No-Schedule project."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    ch_label = (payload.chapter_label or "").strip() if payload else ""
    reason = (payload.reason or "").strip() if payload else ""
    wf_used = project.workflow_name or "Language Editing Only"

    if ch_label:
        ch = db.query(ChapterInfo).filter(
            ChapterInfo.project == project.project_code,
            ChapterInfo.chapters == ch_label,
        ).first()
        if ch:
            _, _, wf_used = _ensure_workflow_stage_details_for_chapter(
                db, project, ch, workflow_name=ch.workflow or wf_used, actor_username=viewer.username
            )
    else:
        for ch in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all():
            if (ch.chapters or "").strip().lower() in ("design", "cover", "ce support"):
                continue
            _, _, wf_used = _ensure_workflow_stage_details_for_chapter(
                db, project, ch, workflow_name=ch.workflow or wf_used, actor_username=viewer.username
            )

    # A picked chapter -> "New chapter batch" (its batch; recorded if new), else the "Project launch" mail.
    from app.domains.workflow import stage_service as _ss
    if ch_label:
        track = _ss.chapter_track(ch_label)
        kind = "art_batch" if track == "art" else "chapter_batch"
        try:
            _ss.record_batch(db, project, "art" if track == "art" else "chapter", [ch_label], created_by=viewer.username)
            db.commit()
        except Exception as e:
            db.rollback()
            logging.getLogger(__name__).warning("Recording batch failed for %s: %s", project.project_code, e)
    else:
        kind = "launch"
        try:
            _ss.record_launch_batches(db, project, created_by=viewer.username)
            db.commit()
        except Exception as e:
            db.rollback()
            logging.getLogger(__name__).warning("Recording launch batches failed for %s: %s", project.project_code, e)
    email_drafts = _plan_email_drafts(project, kind, [ch_label] if ch_label else None,
                                      operator=viewer.username, workflow_name=wf_used, reason=reason or None)
    return {
        "status": "ok",
        "project_code": project.project_code,
        "workflow_name": wf_used,
        "chapter_filter": ch_label or None,
        "kind": kind,
        "email_drafts": email_drafts,
        "message": ("Email draft ready for approval" if email_drafts
                    else "No plan email (disabled in Transition Notifications, or no recipients)."),
    }


def _resolve_weekly_dispatch_context(db: Session, project: Project, chapter: ChapterInfo):
    from app.domains.clients.models import Client as _Client
    from app.domains.workflow import stage_service as _stage_service
    from app.domains.workflow.models import StageDetail as _StageDetail, StageMaster as _StageMaster

    stage_name = chapter.stage_name or "Language Editing"
    sd = db.query(_StageDetail).filter(
        _StageDetail.project == project.project_code,
        _StageDetail.chapters == chapter.chapters,
        _StageDetail.stage_name == stage_name,
    ).first()
    if not sd:
        sd = db.query(_StageDetail).filter(
            _StageDetail.project == project.project_code,
            _StageDetail.chapters == chapter.chapters,
        ).order_by(_StageDetail.id.asc()).first()
        if sd:
            stage_name = sd.stage_name

    to_candidates: list[str] = []
    cc_candidates: list[str] = []

    if getattr(project, "customer_contact", None) and "@" in str(project.customer_contact):
        to_candidates.append(str(project.customer_contact).strip())

    client_row = None
    if getattr(project, "client_id", None):
        client_row = db.query(_Client).filter(_Client.id == project.client_id).first()
    elif getattr(project, "division_code", None):
        client_row = db.query(_Client).filter(_Client.division == project.division_code).first()
    if client_row and getattr(client_row, "email", None) and "@" in client_row.email:
        to_candidates.append(client_row.email.strip())

    if getattr(project, "project_manager", None):
        pm_user = db.query(models.User).filter(models.User.username == project.project_manager).first()
        if pm_user and pm_user.email and "@" in pm_user.email:
            to_candidates.append(pm_user.email.strip())

    owner = _stage_service.resolve_stage_owner_by_designation(
        db, stage_name, project_code=project.project_code, client_identifier=project.division_code
    )
    if owner and owner.email and "@" in owner.email:
        cc_candidates.append(owner.email.strip())

    st_master = db.query(_StageMaster).filter(_StageMaster.stage_name == stage_name).first()
    if st_master and st_master.group_email and "@" in st_master.group_email:
        cc_candidates.append(st_master.group_email.strip())

    dedup_to = list(dict.fromkeys(e for e in to_candidates if e))
    dedup_cc = [e for e in dict.fromkeys(e for e in cc_candidates if e) if e not in dedup_to]

    edited_files = [
        f.filename
        for f in db.query(models.File)
        .filter(models.File.chapter_id == chapter.id, models.File.category == "Misc")
        .order_by(models.File.filename.asc())
        .all()
    ]
    input_files = [
        f.filename
        for f in db.query(models.File)
        .filter(models.File.chapter_id == chapter.id, models.File.category == "Manuscript")
        .order_by(models.File.filename.asc())
        .all()
    ]

    return {
        "sd": sd,
        "stage_name": stage_name,
        "to_emails": dedup_to,
        "cc_emails": dedup_cc,
        "edited_files": edited_files,
        "input_files": input_files,
    }


@router.get("/projects/{project_id}/chapters/{chapter_id}/dispatch-email-preview")
def api_v2_weekly_dispatch_email_preview(
    project_id: int,
    chapter_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    chapter = db.query(ChapterInfo).filter(
        ChapterInfo.id == chapter_id,
        ChapterInfo.project == project.project_code,
    ).first()
    if not chapter:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="CHAPTER_NOT_FOUND", message="Chapter not found.")

    ctx = _resolve_weekly_dispatch_context(db, project, chapter)
    default_subject = f"[{project.project_code}] Weekly Batch {chapter.chapters} — Delivery Dispatch"
    return {
        "status": "ok",
        "project_code": project.project_code,
        "client_name": project.client_name,
        "week_label": chapter.chapters,
        "stage_name": ctx["stage_name"],
        "to_emails": ctx["to_emails"],
        "cc_emails": ctx["cc_emails"],
        "subject": default_subject,
        "edited_files": ctx["edited_files"],
        "input_files": ctx["input_files"],
    }


class WeeklyDispatchEmailPayload(BaseModel):
    to_emails: list[str]
    cc_emails: list[str] = []
    subject: str | None = None
    notes: str | None = None
    mark_completed: bool = True


@router.post("/projects/{project_id}/chapters/{chapter_id}/dispatch-email")
def api_v2_weekly_dispatch_email(
    project_id: int,
    chapter_id: int,
    payload: WeeklyDispatchEmailPayload,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    """Send final delivery dispatch email for a weekly batch and optionally mark it Completed."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    chapter = db.query(ChapterInfo).filter(
        ChapterInfo.id == chapter_id,
        ChapterInfo.project == project.project_code,
    ).first()
    if not chapter:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="CHAPTER_NOT_FOUND", message="Chapter not found.")

    valid_to = [e.strip() for e in (payload.to_emails or []) if e and "@" in e]
    valid_cc = [e.strip() for e in (payload.cc_emails or []) if e and "@" in e]
    if not valid_to:
        return _error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            code="RECIPIENT_REQUIRED",
            message="At least one valid recipient email (To) is required to trigger dispatch.",
        )

    from app.domains.notifications.email_service import send_email
    from app.domains.workflow import custody as _custody
    from html import escape
    from datetime import timezone as _tz

    ctx = _resolve_weekly_dispatch_context(db, project, chapter)
    deliverables = ctx["edited_files"] or ctx["input_files"]
    subject = (payload.subject or "").strip() or f"[{project.project_code}] Weekly Batch {chapter.chapters} — Delivery Dispatch"
    notes_clean = (payload.notes or "").strip()
    now_utc = datetime.now(_tz.utc)

    files_text = "\n".join(f"  - {name}" for name in deliverables) if deliverables else "  (No files attached/listed)"
    text_body = (
        f"Hello,\n\n"
        f"Weekly batch {chapter.chapters} for project {project.project_code} ({project.client_name or ''}) is ready for delivery.\n\n"
        f"Stage: {ctx['stage_name']}\n"
        f"Final Edited Articles ({len(ctx['edited_files'])}):\n{files_text}\n"
        + (f"\nDispatch Notes:\n{notes_clean}\n" if notes_clean else "")
        + "\nRegards,\nS4C Ninja Inkflow"
    )
    files_html = (
        "<ul>" + "".join(f"<li>{escape(name)}</li>" for name in deliverables) + "</ul>"
        if deliverables
        else "<p><em>No files listed</em></p>"
    )
    html_body = (
        "<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#111827'>"
        "<p>Hello,</p>"
        f"<p>Weekly batch <strong>{escape(chapter.chapters)}</strong> for project "
        f"<strong>{escape(project.project_code)}</strong> ({escape(project.client_name or '')}) is ready for delivery.</p>"
        f"<p><strong>Stage:</strong> {escape(ctx['stage_name'])}<br>"
        f"<strong>Final Edited Articles:</strong> {len(ctx['edited_files'])}</p>"
        f"{files_html}"
        + (f"<p><strong>Dispatch Notes:</strong><br>{escape(notes_clean)}</p>" if notes_clean else "")
        + "<p>Regards,<br>S4C Ninja Inkflow</p></div>"
    )

    send_email(
        to_email=", ".join(valid_to),
        subject=subject,
        text_body=text_body,
        html_body=html_body,
        cc_emails=valid_cc or None,
    )

    sd = ctx["sd"]
    custody_state = None
    stage_status = None
    if sd:
        before_c = _custody.effective_custody(sd)
        if payload.mark_completed:
            sd.stage_status = "Completed"
            sd.custody_status = _custody.TRANSITIONED
            sd.actual_end_date = now_utc
            chapter.status = "complete"
            chapter.current_assignee_name = None
        _custody.record_event(
            sd,
            "dispatch_email",
            viewer.username,
            from_status=before_c,
            to_status=_custody.effective_custody(sd),
            notes=notes_clean or None,
            extra={
                "to": valid_to,
                "cc": valid_cc,
                "subject": subject,
                "final_edited_count": len(ctx["edited_files"]),
            },
            at=now_utc,
        )
        custody_state = _custody.effective_custody(sd)
        stage_status = sd.stage_status
    elif payload.mark_completed:
        chapter.status = "complete"
        chapter.current_assignee_name = None

    if payload.mark_completed:
        _maybe_complete_project(db, chapter.project_id)

    db.commit()
    db.refresh(chapter)

    return {
        "status": "ok",
        "sent_to": valid_to,
        "cc": valid_cc,
        "subject": subject,
        "final_edited_count": len(ctx["edited_files"]),
        "custody_status": custody_state,
        "stage_status": stage_status,
        "chapter": ChapterInfoResponse.model_validate(chapter).model_dump(),
    }


@router.post("/projects/{project_id}/chapters/create-with-art-zip", response_model=schemas_v2.ChapterZipUploadResponse)
def api_v2_create_chapters_with_art_zip(
    project_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = FastAPIFile(...),
    workflow_name: str | None = Form(None),
    allow_revision: bool = Form(False),
    send_email: bool = Form(True),
    ma_first: bool = Form(False),
    ma_due: str | None = Form(None),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    if ma_first:
        from app.services import ma_intake
        ma_due = ma_intake.fixed_ma_due_iso()  # MA due is always 2 working days
        from app.domains.workflow.api_v1 import queue_ma_triggered_email
        res = ma_intake.ingest_ma_batch(
            db, project, uploads=[file], ma_due_str=ma_due, uploaded_by_id=viewer.id, actor_username=viewer.username
        )
        if send_email:
            queue_ma_triggered_email(
                background_tasks,
                project.id,
                batch_no=res["batch_no"],
                file_count=len(res.get("files") or []),
                ma_due=ma_due,
                triggered_by=viewer.username,
            )
        return {
            "created": [res["inputs_chapter"]],
            "skipped": [],
            "plan_rows_created": 0,
            "email_queued": bool(send_email),
            "email_drafts": [],
            "batch_no": res["batch_no"],
            "inputs_chapter": res["chapter_label"],
        }

    if workflow_name and workflow_name.strip():
        file_details = getattr(project, "file_details", None) or {}
        if not isinstance(file_details, dict): file_details = {}
        track_wfs = file_details.get("track_workflows", {})
        if not isinstance(track_wfs, dict): track_wfs = {}
        track_wfs["art"] = workflow_name.strip()
        file_details["track_workflows"] = track_wfs
        project.file_details = file_details
        flag_modified(project, "file_details")
        db.commit()

    if not file.filename or not file.filename.lower().endswith(".zip"):
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_TYPE",
            message="Only .zip files are supported.",
        )

    import re as _re
    from sqlalchemy import or_ as _or

    # Check if project has a book manuscript (e.g. 00 or title contains Book)
    has_book_manuscript = db.query(ChapterInfo).filter(
        ChapterInfo.project == project.project_code,
        _or(ChapterInfo.chapters == "00", ChapterInfo.chapter_title.ilike("%Book%"))
    ).first() is not None

    existing_art_chapters = [
        ci for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all()
        if ci.chapters and (_re.match(r'^Ch\s+(\d+)\s+-\s+Art$', ci.chapters) or ci.chapters == "Book 00 - Art")
    ]
    existing_art_by_key: dict[str, ChapterInfo] = {}
    for ci in existing_art_chapters:
        m = _re.match(r'^Ch\s+(\d+)\s+-\s+Art$', ci.chapters)
        if m:
            existing_art_by_key[f"ch_{int(m.group(1)):02d}"] = ci
        elif ci.chapters == "Book 00 - Art":
            existing_art_by_key["book_00"] = ci

    existing_art_workflow = next((ci.workflow for ci in existing_art_chapters if ci.workflow), None)

    created: list = []
    skipped: list = []

    temp_dir = tempfile.mkdtemp()
    try:
        zip_path = os.path.join(temp_dir, file.filename)
        with open(zip_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(temp_dir)

        # Map to hold temporary files grouped by chapter key ("book_00" or "ch_01", etc.)
        # and display info: (chapter_number, chapter_title, files_list)
        ch_files: dict[str, dict] = {}

        for root, _dirs, filenames in os.walk(temp_dir):
            for fname in filenames:
                if fname == file.filename or "__MACOSX" in root or fname.startswith("."):
                    continue

                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, temp_dir)
                rel_lower = rel_path.replace("\\", "/").lower()
                path_parts = rel_path.replace("\\", "/").split("/")

        # Determine whole-book vs chapter based ONLY on folder names or zip filename (not individual file names)
        zip_stem = os.path.splitext(file.filename)[0].strip().lower()

        for root, _dirs, filenames in os.walk(temp_dir):
            for fname in filenames:
                if fname == file.filename or "__MACOSX" in root or fname.startswith("."):
                    continue

                full_path = os.path.join(root, fname)
                rel_path = os.path.relpath(full_path, temp_dir)
                path_parts = rel_path.replace("\\", "/").split("/")
                dir_parts = path_parts[:-1]  # parent folders only

                matched_chapter = None
                matched_book = False

                # 1. Check parent folder names first (from closest folder upwards)
                for part in reversed(dir_parts):
                    p_clean = part.strip().lower()
                    if p_clean in ("art files", "art_files", "artfiles", "art file", "art-files", "book", "book art", "book_art", "common art", "common_art") or "art files" in p_clean:
                        matched_book = True
                        break
                    m = _re.search(r'(?:chapter|chap|ch)[_\s-]*(\d{1,3})\b', p_clean)
                    if m:
                        matched_chapter = int(m.group(1))
                        break
                    m = _re.match(r'^(\d{1,3})$', p_clean)
                    if m:
                        matched_chapter = int(m.group(1))
                        break

                # 2. If not determined by folder name, check zip filename
                if not matched_book and matched_chapter is None:
                    if zip_stem in ("art files", "art_files", "artfiles", "art file", "art-files", "book", "book art", "book_art") or "art files" in zip_stem:
                        matched_book = True
                    else:
                        m = _re.search(r'(?:chapter|chap|ch)[_\s-]*(\d{1,3})\b', zip_stem)
                        if m:
                            matched_chapter = int(m.group(1))
                        else:
                            m = _re.match(r'^(\d{1,3})$', zip_stem)
                            if m:
                                matched_chapter = int(m.group(1))

                # 3. Assign chapter vs book
                if matched_chapter is not None and matched_chapter > 0:
                    key = f"ch_{matched_chapter:02d}"
                    ch_number = f"Ch {matched_chapter:02d} - Art"
                    ch_title = f"Chapter {matched_chapter:02d} Art"
                elif matched_book or has_book_manuscript or not dir_parts:
                    # e.g. "Art Files.zip" or folder named "Art Files" -> Book 00 - Art
                    key = "book_00"
                    ch_number = "Book 00 - Art"
                    ch_title = "Book 00 Art"
                else:
                    key = "book_00"
                    ch_number = "Book 00 - Art"
                    ch_title = "Book 00 Art"

                if key not in ch_files:
                    ch_files[key] = {
                        "ch_number": ch_number,
                        "ch_title": ch_title,
                        "files": []
                    }
                ch_files[key]["files"].append((fname, full_path))

        for key, info in sorted(ch_files.items()):
            art_chapter_name = info["ch_number"]
            art_chapter_title = info["ch_title"]
            files_list = info["files"]

            existing_ch = existing_art_by_key.get(key)
            if existing_ch and not allow_revision:
                for fname, _ in files_list:
                    skipped.append({"filename": fname, "reason": f"Art chapter {art_chapter_name} already exists."})
                continue

            if existing_ch and allow_revision:
                result = chapter_service.reset_chapter_for_revision(
                    db,
                    project_id=project_id,
                    chapter_id=existing_ch.id,
                    upload_dir=file_service.UPLOAD_DIR,
                    title=art_chapter_title,
                    workflow_name=workflow_name,
                )
            else:
                result = chapter_service.create_chapter(
                    db,
                    project_id=project_id,
                    number=art_chapter_name,
                    title=art_chapter_title,
                    upload_dir=file_service.UPLOAD_DIR,
                    status="Received",
                    workflow_name=workflow_name,
                )
            new_chapter = result["chapter"]
            if not new_chapter:
                for fname, _ in files_list:
                    skipped.append({"filename": fname, "reason": "Failed to create chapter."})
                continue

            if existing_art_workflow:
                new_chapter.workflow = existing_art_workflow
                db.commit()

            dest_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, art_chapter_name, "Art")
            os.makedirs(dest_dir, exist_ok=True)

            for fname, full_path in files_list:
                dest_path = os.path.join(dest_dir, fname)
                shutil.copy2(full_path, dest_path)

                ext = fname.split(".")[-1].lower() if "." in fname else ""
                db.add(models.File(
                    project_id=project.id,
                    chapter_id=new_chapter.id,
                    filename=fname,
                    file_type=ext,
                    category="Art",
                    path=dest_path,
                    version=1,
                    uploaded_at=now_ist_naive(),
                    uploaded_by_id=viewer.id,
                ))

            existing_art_by_key[key] = new_chapter
            db.commit()
            db.refresh(new_chapter)
            created.append(new_chapter)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    # Art auto-plan for the new / revised Art chapters + "New Art batch" draft (sent after approval).
    from app.domains.workflow.api_v1 import plan_track_workflow
    art_wf = plan_track_workflow(db, project, "art")
    rows_created, email_drafts, plan_skip = _art_plan_and_email(
        db, project, created, art_workflow=art_wf, viewer=viewer, send_email=send_email)
    for ch in created:
        db.refresh(ch)

    return schemas_v2.ChapterZipUploadResponse(
        created=created,
        skipped=[schemas_v2.ChapterZipSkippedItem(**item) for item in skipped],
        plan_rows_created=rows_created,
        email_queued=False,
        email_drafts=email_drafts,
        plan_skipped_reason=plan_skip,
    )


from pydantic import BaseModel

class TrackWorkflowUpdateRequest(BaseModel):
    track: str
    workflow_name: str

@router.patch("/projects/{project_id}/track-workflows")
def api_v2_update_track_workflow(
    project_id: int,
    req: TrackWorkflowUpdateRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")
    from app.domains.workflow import access as _access
    _access.ensure_not_estimation(viewer, "choose workflows")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    track = req.track.lower().strip()
    if track not in ("design", "cover", "manuscript", "art"):
        return _error_response(status_code=status.HTTP_400_BAD_REQUEST, code="INVALID_TRACK", message="Track must be 'design', 'cover', 'manuscript', or 'art'.")

    file_details = getattr(project, "file_details", None) or {}
    if not isinstance(file_details, dict):
        file_details = {}
    track_wfs = file_details.get("track_workflows", {})
    if not isinstance(track_wfs, dict):
        track_wfs = {}
    track_wfs[track] = req.workflow_name.strip()
    file_details["track_workflows"] = track_wfs
    project.file_details = file_details
    flag_modified(project, "file_details")

    from app.domains.workflow.models import ChapterInfo as _ChapterInfo, WorkflowMaster as _WorkflowMaster
    from app.domains.workflow import stage_service as _ss_samples
    from sqlalchemy import or_ as _or

    first_stage_row = db.query(_WorkflowMaster).filter(
        _WorkflowMaster.workflow_name == req.workflow_name,
        _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
    ).first()
    first_stage = first_stage_row.stage_name if first_stage_row else None

    all_cis = db.query(_ChapterInfo).filter(_ChapterInfo.project == project.code).all()
    for ci in all_cis:
        if not ci.chapters:
            continue
        ci_track = "manuscript"
        if _ss_samples.is_sample_label(ci.chapters):
            ci_track = "sample"  # samples keep their own workflow
        elif ci.chapters == "Design":
            ci_track = "design"
        elif ci.chapters == "Cover":
            ci_track = "cover"
        elif "Art" in ci.chapters or ci.chapters.endswith(" - Art"):
            ci_track = "art"

        if ci_track == track:
            ci.workflow = req.workflow_name
            if first_stage:
                ci.stage_name = first_stage

    all_ch = db.query(models.Chapter).filter(models.Chapter.project == project.project_code).all()
    for ch in all_ch:
        if not ch.chapters:
            continue
        ch_track = "manuscript"
        if _ss_samples.is_sample_label(ch.chapters):
            ch_track = "sample"
        elif ch.chapters == "Design":
            ch_track = "design"
        elif ch.chapters == "Cover":
            ch_track = "cover"
        elif "Art" in ch.chapters or ch.chapters.endswith(" - Art"):
            ch_track = "art"

        if ch_track == track:
            ch.workflow = req.workflow_name
            if first_stage:
                ch.stage_name = first_stage

    db.commit()
    return {"success": True, "track": track, "workflow_name": req.workflow_name}


@router.post("/projects/{project_id}/sync-chapters")
def api_v2_sync_chapters(project_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    """Sync CMS chapters → WMS chapter_details for projects created before auto-sync was added."""
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")
    from app.domains.workflow.models import WorkflowMaster as _WorkflowMaster
    from sqlalchemy import or_ as _or

    first_stage = None
    if project.workflow_name:
        first_stage_row = db.query(_WorkflowMaster).filter(
            _WorkflowMaster.workflow_name == project.workflow_name,
            _or(_WorkflowMaster.previous_stage.is_(None), _WorkflowMaster.previous_stage == "")
        ).first()
        if first_stage_row:
            first_stage = first_stage_row.stage_name

    cms_chapters = db.query(models.Chapter).filter(models.Chapter.project == project.project_code).all()
    existing_nums = {ci.chapters for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.code).all()}
    created = 0
    for ch in cms_chapters:
        if ch.chapters and ch.chapters.strip().lower() != "ce support" and ch.chapters not in existing_nums:
            wf_name, start_stage = resolve_track_workflow(db, project, ch.chapters)
            db.add(ChapterInfo(
                client=project.division_code or "",
                project=project.code,
                chapters=ch.chapters,
                chapter_title=ch.chapter_title or f"Chapter {ch.chapters}",
                workflow=ch.workflow or wf_name,
                status="Received",
                complexity_level=getattr(project, "composition", None) or "Medium",
                stage_level=1,
                stage_name=ch.stage_name or start_stage or first_stage,
                published_status="Draft",
                priority=getattr(project, "priority", None) or "Normal",
                project_manager_name=getattr(project, "project_manager", None) or None,
            ))
            existing_nums.add(ch.chapters)
            created += 1
    db.flush()
    chapter_service.sync_project_chapter_count(db, project)
    db.commit()
    return {"synced": created, "total_chapters": len(cms_chapters)}


# ── Clients (v2) ─────────────────────────────────────────────────────────────
from app.domains.clients import crud as clients_crud
from app.domains.clients.schemas import (
    ClientCreate as V2ClientCreate,
    ClientListResponse as V2ClientListResponse,
    ClientResponse as V2ClientResponse,
    ClientUpdate as V2ClientUpdate,
)

class ClientStatusUpdate(BaseModel):
    active_status: bool

def _filter_clients_for_user(clients_list: list, user) -> list:
    if _has_admin_role(user):
        return clients_list
    allowed = set(user.customer_access or [])
    return [
        c for c in clients_list
        if (c.company in allowed or c.division in allowed or (getattr(c, 'name_company', None) in allowed))
    ]

@router.get("/clients/logos", response_model=List[str])
def api_v2_list_client_logos(user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    logos_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "logos")
    if not os.path.exists(logos_dir):
        return []
    allowed_exts = {".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif"}
    files = [
        f"/logos/{f}"
        for f in sorted(os.listdir(logos_dir))
        if os.path.splitext(f)[1].lower() in allowed_exts
    ]
    return files

@router.post("/clients/upload-logo")
async def api_v2_upload_client_logo(
    file: UploadFile = FastAPIFile(...),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    # Target directory in backend: app/static/logos
    logos_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "logos")
    os.makedirs(logos_dir, exist_ok=True)

    # Sanitize filename
    orig_name = os.path.basename(file.filename or "logo.png")
    name_clean = re.sub(r'[^a-zA-Z0-9_.-]', '_', orig_name)
    target_path = os.path.join(logos_dir, name_clean)

    # Write file to app/static/logos
    content = await file.read()
    with open(target_path, "wb") as f:
        f.write(content)

    # Also sync to frontend public/logos and dist/logos if present
    frontend_public = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend", "public", "logos"))
    if os.path.exists(frontend_public):
        try:
            with open(os.path.join(frontend_public, name_clean), "wb") as f:
                f.write(content)
        except Exception:
            pass

    frontend_dist = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend", "dist", "logos"))
    if os.path.exists(frontend_dist):
        try:
            with open(os.path.join(frontend_dist, name_clean), "wb") as f:
                f.write(content)
        except Exception:
            pass

    return {"logo_url": f"/logos/{name_clean}", "filename": name_clean}

@router.post("/clients", response_model=V2ClientListResponse, status_code=status.HTTP_201_CREATED)
def api_v2_create_client(client: V2ClientCreate, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    return clients_crud.create_client(db, client)

@router.get("/clients", response_model=List[V2ClientListResponse])
def api_v2_list_clients(skip: int = 0, limit: int = 500, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    all_clients = clients_crud.get_clients(db, skip=skip, limit=limit)
    return _filter_clients_for_user(all_clients, viewer)

@router.get("/clients/active", response_model=List[V2ClientListResponse])
def api_v2_list_active_clients(db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    all_clients = clients_crud.get_active_clients(db)
    return _filter_clients_for_user(all_clients, viewer)

@router.get("/clients/{client_id}", response_model=V2ClientResponse)
def api_v2_get_client(client_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    viewer = _require_cookie_user(user)
    client = clients_crud.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    if not _has_admin_role(viewer):
        allowed = set(viewer.customer_access or [])
        if client.company not in allowed and client.division not in allowed and getattr(client, 'name_company', None) not in allowed:
            raise HTTPException(status_code=404, detail="Client not found")
    return client

@router.put("/clients/{client_id}", response_model=V2ClientListResponse)
def api_v2_update_client(client_id: int, data: V2ClientUpdate, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    updated = clients_crud.update_client(db, client_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Client not found")
    return updated


class ClientFTPConfigPayload(BaseModel):
    enabled: bool = True
    host: str
    port: int = 21
    username: str
    password: str | None = None
    remote_folder: str = "/"
    use_tls: bool = True
    auto_create_mode: str = "ma_first"
    poll_interval_minutes: int = 10


@router.get("/clients/{client_id}/ftp-config")
def api_v2_get_client_ftp_config(
    client_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import _load_processed_state, load_ftp_configs
    from app.domains.clients.models import Client

    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    configs = load_ftp_configs()
    cfg = next(
        (
            c
            for c in configs
            if c.get("client_id") == client_id
            or (c.get("client_code") and c["client_code"].lower() == (client.division or "").lower())
        ),
        None,
    )
    if not cfg:
        return {"configured": False, "client_id": client_id}
    recent = _load_processed_state().get(str(client_id), [])[-20:]
    return {
        "configured": True,
        "client_id": client_id,
        "client_code": cfg.get("client_code"),
        "enabled": cfg.get("enabled", True),
        "host": cfg.get("host"),
        "port": cfg.get("port", 21),
        "username": cfg.get("username"),
        "has_password": bool(cfg.get("password")),
        "remote_folder": cfg.get("remote_folder", "/"),
        "use_tls": cfg.get("use_tls", True),
        "auto_create_mode": cfg.get("auto_create_mode", "ma_first"),
        "poll_interval_minutes": cfg.get("poll_interval_minutes", 10),
        "recent_folders": list(reversed(recent)),
    }


@router.put("/clients/{client_id}/ftp-config")
def api_v2_upsert_client_ftp_config(
    client_id: int,
    body: ClientFTPConfigPayload,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import load_ftp_configs, save_ftp_configs
    from app.domains.clients.models import Client

    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    configs = load_ftp_configs()
    idx = next(
        (
            i
            for i, c in enumerate(configs)
            if c.get("client_id") == client_id
            or (c.get("client_code") and c["client_code"].lower() == (client.division or "").lower())
        ),
        None,
    )
    entry = {
        "client_code": client.division,
        "client_id": client_id,
        "enabled": body.enabled,
        "host": body.host.strip(),
        "port": body.port,
        "username": body.username.strip(),
        "password": body.password if body.password else (configs[idx]["password"] if idx is not None else ""),
        "remote_folder": body.remote_folder.strip() or "/",
        "use_tls": body.use_tls,
        "auto_create_mode": body.auto_create_mode,
        "poll_interval_minutes": body.poll_interval_minutes,
    }
    if idx is None:
        if not body.password:
            raise HTTPException(status_code=400, detail="Password is required for new FTP configuration")
        configs.append(entry)
    else:
        configs[idx] = entry
    save_ftp_configs(configs)
    return {"status": "saved", "client_id": client_id, "enabled": entry["enabled"]}


@router.post("/clients/{client_id}/ftp-fetch")
def api_v2_trigger_client_ftp_fetch(
    client_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import fetch_client_ftp_folders

    try:
        return fetch_client_ftp_folders(db, client_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"FTP fetch failed: {exc}")

@router.delete("/clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_v2_delete_client(client_id: int, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    if not clients_crud.delete_client(db, client_id):
        raise HTTPException(status_code=404, detail="Client not found")

@router.patch("/clients/{client_id}/status", response_model=V2ClientListResponse)
def api_v2_set_client_status(client_id: int, body: ClientStatusUpdate, db: Session = Depends(database.get_db), user=Depends(get_current_user_from_cookie)):
    _require_cookie_user(user)
    updated = clients_crud.set_client_active_status(db, client_id, body.active_status)
    if not updated:
        raise HTTPException(status_code=404, detail="Client not found")
    return updated


class ClientFTPConfigPayload(BaseModel):
    enabled: bool = True
    host: str
    port: int = 21
    username: str
    password: str | None = None
    remote_folder: str = "/"
    use_tls: bool = True
    auto_create_mode: str = "ma_first"
    poll_interval_minutes: int = 10


@router.get("/clients/{client_id}/ftp-config")
def api_v2_get_client_ftp_config(
    client_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import _load_processed_state, load_ftp_configs
    from app.domains.clients.models import Client

    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    configs = load_ftp_configs()
    cfg = next(
        (
            c
            for c in configs
            if c.get("client_id") == client_id
            or (c.get("client_code") and c["client_code"].lower() == (client.division or "").lower())
        ),
        None,
    )
    if not cfg:
        return {"configured": False, "client_id": client_id}
    recent = _load_processed_state().get(str(client_id), [])[-20:]
    return {
        "configured": True,
        "client_id": client_id,
        "client_code": cfg.get("client_code"),
        "enabled": cfg.get("enabled", True),
        "host": cfg.get("host"),
        "port": cfg.get("port", 21),
        "username": cfg.get("username"),
        "has_password": bool(cfg.get("password")),
        "remote_folder": cfg.get("remote_folder", "/"),
        "use_tls": cfg.get("use_tls", True),
        "auto_create_mode": cfg.get("auto_create_mode", "ma_first"),
        "poll_interval_minutes": cfg.get("poll_interval_minutes", 10),
        "recent_folders": list(reversed(recent)),
    }


@router.put("/clients/{client_id}/ftp-config")
def api_v2_upsert_client_ftp_config(
    client_id: int,
    body: ClientFTPConfigPayload,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import load_ftp_configs, save_ftp_configs
    from app.domains.clients.models import Client

    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    configs = load_ftp_configs()
    idx = next(
        (
            i
            for i, c in enumerate(configs)
            if c.get("client_id") == client_id
            or (c.get("client_code") and c["client_code"].lower() == (client.division or "").lower())
        ),
        None,
    )
    entry = {
        "client_code": client.division,
        "client_id": client_id,
        "enabled": body.enabled,
        "host": body.host.strip(),
        "port": body.port,
        "username": body.username.strip(),
        "password": body.password if body.password else (configs[idx]["password"] if idx is not None else ""),
        "remote_folder": body.remote_folder.strip() or "/",
        "use_tls": body.use_tls,
        "auto_create_mode": body.auto_create_mode,
        "poll_interval_minutes": body.poll_interval_minutes,
    }
    if idx is None:
        if not body.password:
            raise HTTPException(status_code=400, detail="Password is required for new FTP configuration")
        configs.append(entry)
    else:
        configs[idx] = entry
    save_ftp_configs(configs)
    return {"status": "saved", "client_id": client_id, "enabled": entry["enabled"]}


@router.post("/clients/{client_id}/ftp-fetch")
def api_v2_trigger_client_ftp_fetch(
    client_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_cookie_user(user)
    from app.domains.clients.ftp_service import fetch_client_ftp_folders

    try:
        return fetch_client_ftp_folders(db, client_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"FTP fetch failed: {exc}")

class TransitionConfigResponse(BaseModel):
    has_config: bool
    custom_message: Optional[str] = None
    to: List[str] = []
    cc: List[str] = []
    subject: Optional[str] = None
    body: Optional[str] = None
    from_email: Optional[str] = None
    next_stage_due_date: Optional[str] = None
    next_stage_owner_name: Optional[str] = None
    next_stage_owner_username: Optional[str] = None

class TransitionEmailRequest(BaseModel):
    from_stage: str
    to_stage: str
    dt: Optional[str] = None
    to_emails: List[str]
    cc_emails: List[str]
    subject: str
    body: str
    shipment_notes: Optional[str] = None

class StageRevertRequest(BaseModel):
    target_stage: Optional[str] = None
    remarks: Optional[str] = None

def _get_stage_notification_config(client_name: str, stage_name: str, workflow_name: Optional[str] = None, db=None) -> Optional[dict]:
    import json
    import os

    wf_clean = workflow_name.strip() if workflow_name and workflow_name.strip() else None

    # 1. Check PostgreSQL DB first for customer override (matching workflow first, then general)
    if db and client_name:
        try:
            from app.domains.workflow.models import StageTransitionConfig
            
            db_rec = None
            if wf_clean:
                db_rec = (
                    db.query(StageTransitionConfig)
                    .filter(
                        StageTransitionConfig.client_code == client_name.strip(),
                        StageTransitionConfig.workflow_name == wf_clean
                    )
                    .first()
                )

            if not db_rec:
                db_rec = (
                    db.query(StageTransitionConfig)
                    .filter(
                        StageTransitionConfig.client_code == client_name.strip(),
                        (StageTransitionConfig.workflow_name.is_(None) | (StageTransitionConfig.workflow_name == ""))
                    )
                    .first()
                )
            if not db_rec:
                db_rec = db.query(StageTransitionConfig).filter(StageTransitionConfig.client_code == client_name.strip()).first()

            if db_rec and db_rec.stages_config:
                if stage_name in db_rec.stages_config:
                    cfg = db_rec.stages_config.get(stage_name)
                    if cfg and cfg.get("enabled", True) is False:
                        return None
                    # Ensure stage_owner_email is synced with stage_owner_username if username is provided
                    u_ident = cfg.get("stage_owner_username") if isinstance(cfg, dict) else None
                    if u_ident:
                        try:
                            from app.domains.auth.models import User
                            from sqlalchemy import select, or_
                            u_rec = db.execute(
                                select(User).where(User.username == str(u_ident).strip())
                            ).scalars().first()
                            if u_rec and u_rec.email:
                                cfg = dict(cfg)
                                cfg["stage_owner_email"] = u_rec.email.strip()
                                fn = (u_rec.first_name or "").strip() or (u_rec.last_name or "").strip()
                                if fn:
                                    cfg["stage_owner_first_name"] = fn
                        except Exception:
                            pass
                    return cfg
                else:
                    return None
        except Exception as e:
            print(f"Error reading DB stage notification config for {client_name}: {e}")

    # 2. Check DB default template (matching workflow first, then general default)
    if db:
        try:
            from app.domains.workflow.models import StageTransitionConfig
            db_default = None
            if wf_clean:
                db_default = (
                    db.query(StageTransitionConfig)
                    .filter(
                        StageTransitionConfig.client_code == "default",
                        StageTransitionConfig.workflow_name == wf_clean
                    )
                    .first()
                )
            if not db_default:
                db_default = (
                    db.query(StageTransitionConfig)
                    .filter(
                        StageTransitionConfig.client_code == "default",
                        (StageTransitionConfig.workflow_name.is_(None) | (StageTransitionConfig.workflow_name == ""))
                    )
                    .first()
                )
            if not db_default:
                db_default = db.query(StageTransitionConfig).filter(StageTransitionConfig.client_code == "default").first()

            if db_default and db_default.stages_config:
                stage_cfg = db_default.stages_config.get(stage_name)
                if stage_cfg and stage_cfg.get("enabled", True) is False:
                    return None
                if stage_cfg:
                    return stage_cfg
        except Exception as e:
            print(f"Error reading DB default stage notification config: {e}")

    return None

def _extract_stage_owner_recipients(db, stage_name: Optional[str],
                                    project_code: Optional[str] = None,
                                    client: Optional[str] = None) -> tuple[list[str], Optional[str], Optional[str], Optional[str]]:
    """Returns (emails_list, lead_email, group_email, lead_username) for a stage.

    Owner + group email come from Stage Management only (StageMaster.client_owners for the project's client,
    else owner_username, + group_email via stage_service.stage_recipients); the stage_owner_* / stage_owner_mode
    keys of the client's transition JSON are ignored. "Project's PM" stages resolve to the project's PM
    (+ hybrid PM). `client` (a client code) is only the fallback when the project has no client code."""
    if not db or not stage_name:
        return [], None, None, None
    from app.domains.workflow import stage_service as _ss
    try:
        owner_emails, group_email = _ss.stage_recipients(db, stage_name, project_code, client)
        owner = _ss.stage_owner_user(db, stage_name, project_code, client)
    except Exception as e:
        logging.getLogger(__name__).warning("Could not resolve stage owner recipients for %r: %s", stage_name, e)
        return [], None, None, None
    emails = list(owner_emails)
    if group_email and group_email.lower() not in {e.lower() for e in emails}:
        emails.append(group_email)
    return emails, (owner_emails[0] if owner_emails else None), group_email, (owner.username if owner else None)

def _resolve_placeholders(text: str, chapter, project, client, current_stage: str, next_stage: str, extra_placeholders: Optional[dict] = None) -> str:
    import re
    ch_num = chapter.chapters if hasattr(chapter, "chapters") else str(getattr(chapter, "chapter_number", ""))
    clean_ch_num = str(ch_num).strip()
    if clean_ch_num.lower().startswith("chapter "):
        clean_ch_num = clean_ch_num[8:].strip()
    
    is_book = clean_ch_num in ("00", "0") or clean_ch_num.lower() == "book"
    display_ch_name = "Book" if is_book else clean_ch_num

    # Format due date if available
    raw_due = getattr(chapter, "due_date", None) or (getattr(project, "due_date", None) if project else None)
    due_str = _format_transition_date(raw_due)

    # Stage flow
    stage_flow = f"{current_stage} → {next_stage}" if (current_stage and next_stage) else (next_stage or current_stage)
    client_display = getattr(client, "company", None) or getattr(client, "name_company", None) or (getattr(project, "client_name", "") if project else "") or ""

    placeholders = {
        "{chapter_name}": display_ch_name,
        "{chapter_title}": getattr(chapter, "chapter_title", None) or "",
        "{current_stage}": current_stage,
        "{current stage}": current_stage,
        "{next_stage}": next_stage,
        "{next stage}": next_stage,
        "{stage}": stage_flow,
        "{stage_transition}": stage_flow,
        "{due_date}": due_str,
        "{shipment_notes}": getattr(chapter, "remarks", "") or "—",
        "{project_code}": getattr(chapter, "project", None) or getattr(project, "project_code", "") or "",
        "{client_name}": client_display,
        "{customer_name}": client_display,
        "{author_email}": getattr(project, "customer_contact", None) or getattr(client, "email", None) or "",
        "{client_email}": getattr(client, "email", None) or "",
        "{languageediting_team_email}": "",
        "{pre_editing_team_email}": "",
        "{next_stage_team_email}": "",
    }
    if extra_placeholders:
        placeholders.update(extra_placeholders)
    resolved = text
    for key, value in placeholders.items():
        if value is not None:
            resolved = resolved.replace(key, str(value))
    resolved = re.sub(r"\bChapter\s+Chapter\b", "Chapter", resolved)

    if is_book:
        resolved = re.sub(r"\bChapter(?:s)?\s+(?:Book|00|0)\b", "Book", resolved, flags=re.IGNORECASE)
        resolved = re.sub(r"\bChapter\s*:\s*(?:Book|00|0)\b", "Chapter: Book", resolved, flags=re.IGNORECASE)
        resolved = re.sub(r"\|\s*00\s*\|", "| Book |", resolved)

    return resolved

def _format_transition_date(val) -> str:
    if not val:
        return "—"
    if hasattr(val, "strftime"):
        try:
            return val.strftime("%d-%b-%Y")
        except Exception:
            pass
    val_str = str(val).strip()
    if not val_str or val_str == "—" or val_str.lower() in ("none", "null"):
        return "—"
    import re
    from datetime import datetime
    # Match YYYY-MM-DD (with optional time / timezone)
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", val_str)
    if m:
        try:
            d = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.strftime("%d-%b-%Y")
        except Exception:
            return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    # Match DD-MM-YYYY or DD-Mon-YYYY
    m2 = re.match(r"^(\d{1,2})[-/](\d{1,2}|[A-Za-z]{3})[-/](\d{2,4})", val_str)
    if m2:
        return m2.group(0)
    # Strip any trailing time if separated by space or T
    if " " in val_str:
        return val_str.split(" ")[0]
    if "T" in val_str:
        return val_str.split("T")[0]
    return val_str


def _sort_chapter_key(ch_str: str):
    import re
    if ch_str in ('FM', 'Book'):
        return (0, 0, '')
    if ch_str == 'BM':
        return (2, 0, '')
    match = re.search(r'\d+', ch_str)
    if match:
        return (1, int(match.group(0)), ch_str)
    return (3, 0, ch_str)

def _resolve_next_stage_due_date(db, project_code: str, chapter_num: str, to_stage: str, chapter_obj=None) -> str:
    from app.domains.workflow.models import StageDetail, WorkflowMaster
    from sqlalchemy import select
    from datetime import datetime, timedelta

    clean_ch = chapter_num.strip() if chapter_num else ""
    if clean_ch.lower().startswith("chapter "):
        clean_ch = clean_ch[8:].strip()

    # 1. Check StageDetail for to_stage
    to_sd = None
    if project_code and clean_ch and to_stage:
        try:
            to_sd = db.execute(
                select(StageDetail).where(
                    StageDetail.project == project_code,
                    StageDetail.chapters == clean_ch,
                    StageDetail.stage_name == to_stage
                )
            ).scalars().first()
        except Exception:
            pass

    if to_sd and to_sd.planned_end_date:
        return _format_transition_date(to_sd.planned_end_date)

    # 2. Check SLA if planned_end_date not yet populated
    sla_days = getattr(to_sd, "sla", None) if to_sd else None
    if not sla_days and to_stage:
        try:
            wf_name = (to_sd.workflow if to_sd else None) or getattr(chapter_obj, "workflow", None) or "Workflow1"
            wm = db.execute(
                select(WorkflowMaster).where(
                    WorkflowMaster.workflow_name == wf_name,
                    WorkflowMaster.stage_name == to_stage
                )
            ).scalars().first()
            if wm and wm.sla:
                sla_days = wm.sla
        except Exception:
            pass

    if sla_days and sla_days > 0:
        base_date = datetime.now()
        target = base_date + timedelta(days=int(sla_days))
        return target.strftime("%d-%b-%Y")

    # 3. Fallback to chapter due_date
    if chapter_obj and getattr(chapter_obj, "due_date", None):
        return _format_transition_date(getattr(chapter_obj, "due_date", None))

    return "—"


def _build_html_table(rows: list[dict], next_stage: Optional[str] = None) -> str:
    """
    Generate an HTML table matching the Pathfinder report format.
    Columns: Chapter | Stage | Due Date ( {next_stage} ) | Shipment Notes
    Fully compatible with Microsoft Outlook, Gmail, Apple Mail, and webmail.
    """
    st_header_name = next_stage
    if not st_header_name and rows:
        st_header_name = rows[0].get("to_stage")
        if not st_header_name:
            st_raw = rows[0].get("stage", "")
            if "→" in st_raw:
                st_header_name = st_raw.split("→")[-1].strip()

    due_col_header = f"Due Date ( {st_header_name} )" if st_header_name else "Due Date"

    html_rows = []
    for r in rows:
        ch = r.get("chapter") or "—"
        if str(ch).strip() in ("00", "0") or str(ch).strip().lower() in ("chapter 00", "chapter 0", "book"):
            ch = "Book"
        st = r.get("stage")
        if not st or st == "—":
            from_st = r.get("from_stage")
            to_st = r.get("to_stage")
            if from_st and to_st:
                st = f"{from_st} → {to_st}"
            else:
                st = to_st or from_st or "—"
        due = _format_transition_date(r.get("due_date"))
        notes = r.get("notes") or r.get("shipment_notes") or "—"
        html_rows.append(
            f'    <tr>\n'
            f'      <td style="border: 1px solid #777777; padding: 6px 12px; font-family: Calibri, Arial, sans-serif; font-size: 13px; color: #222222;">{ch}</td>\n'
            f'      <td style="border: 1px solid #777777; padding: 6px 12px; font-family: Calibri, Arial, sans-serif; font-size: 13px; color: #222222;">{st}</td>\n'
            f'      <td style="border: 1px solid #777777; padding: 6px 12px; font-family: Calibri, Arial, sans-serif; font-size: 13px; color: #222222;">{due}</td>\n'
            f'      <td style="border: 1px solid #777777; padding: 6px 12px; font-family: Calibri, Arial, sans-serif; font-size: 13px; color: #222222;">{notes}</td>\n'
            f'    </tr>'
        )
    tbody = "\n".join(html_rows)
    return (
        '<table border="1" cellpadding="6" cellspacing="0" style="border-collapse: collapse; width: 100%; max-width: 720px; margin: 16px 0; border: 1px solid #777777; font-family: Calibri, Arial, sans-serif; font-size: 13px; text-align: left;">\n'
        '  <thead>\n'
        '    <tr style="background-color: #f2f2f2; color: #111111;">\n'
        '      <th style="border: 1px solid #777777; padding: 6px 12px; font-weight: bold; font-family: Calibri, Arial, sans-serif;">Chapter</th>\n'
        '      <th style="border: 1px solid #777777; padding: 6px 12px; font-weight: bold; font-family: Calibri, Arial, sans-serif;">Stage</th>\n'
        f'      <th style="border: 1px solid #777777; padding: 6px 12px; font-weight: bold; font-family: Calibri, Arial, sans-serif;">{due_col_header}</th>\n'
        '      <th style="border: 1px solid #777777; padding: 6px 12px; font-weight: bold; font-family: Calibri, Arial, sans-serif;">Shipment Notes</th>\n'
        '    </tr>\n'
        '  </thead>\n'
        '  <tbody>\n'
        f'{tbody}\n'
        '  </tbody>\n'
        '</table>'
    )


def _build_plain_table(rows: list[dict], next_stage: Optional[str] = None) -> str:
    """
    Generate clean plain text table fallback with dynamic Due Date ( {next_stage} ) header.
    """
    st_header_name = next_stage
    if not st_header_name and rows:
        st_header_name = rows[0].get("to_stage")
        if not st_header_name:
            st_raw = rows[0].get("stage", "")
            if "→" in st_raw:
                st_header_name = st_raw.split("→")[-1].strip()

    due_hdr = f"Due Date ( {st_header_name} )" if st_header_name else "Due Date"
    col_due_width = max(len(due_hdr), 14)
    due_hdr_padded = due_hdr.ljust(col_due_width)
    border_due = "-" * (col_due_width + 2)

    sep = f"+----------------------------+-----------------------------+{border_due}+------------------+"
    table_lines = [
        sep,
        f"| Chapter                    | Stage                       | {due_hdr_padded} | Shipment Notes   |",
        sep,
    ]
    for r in rows:
        raw_ch = str(r.get("chapter") or "—").strip()
        if raw_ch in ("00", "0") or raw_ch.lower() in ("chapter 00", "chapter 0", "book"):
            raw_ch = "Book"
        ch_val = raw_ch[:26].ljust(26)
        st_raw = r.get("stage")
        if not st_raw or st_raw == "—":
            from_st = r.get("from_stage")
            to_st = r.get("to_stage")
            if from_st and to_st:
                st_raw = f"{from_st} → {to_st}"
            else:
                st_raw = to_st or from_st or "—"
        st_val = str(st_raw)[:27].ljust(27)
        due_val = str(_format_transition_date(r.get("due_date"))).ljust(col_due_width)
        notes_val = str(r.get("notes") or r.get("shipment_notes") or "—")[:16].ljust(16)
        table_lines.append(f"| {ch_val} | {st_val} | {due_val} | {notes_val} |")
    table_lines.append(sep)
    return "\n".join(table_lines)


def _clean_body_template_tables(body_text: str) -> str:
    """
    Safely replace any ASCII box table in the body template with {chapter_table},
    strip any residual ASCII border or row lines, and ensure {chapter_table}
    is positioned right before 'Regards,'.
    """
    if not body_text:
        return ""
    import re
    # Match any multi-line ascii table starting and ending with +---+
    cleaned = re.sub(
        r'(?:^[ \t]*\+[-+]+\+[ \t]*(?:\r?\n|$))(?:[ \t]*[+|][^\r\n]*(?:\r?\n|$))*?[ \t]*\+[-+]+\+[ \t]*(?:\r?\n|$)?',
        '{chapter_table}\n',
        body_text,
        flags=re.MULTILINE
    )
    # Strip any stray leftover table border or row lines
    cleaned = re.sub(r'^[ \t]*\|[^\r\n]*\|[ \t]*(?:\r?\n|$)', '', cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r'^[ \t]*\+[-+]+\+[ \t]*(?:\r?\n|$)', '', cleaned, flags=re.MULTILINE)
    # Collapse multiple {chapter_table} placeholders into one
    cleaned = re.sub(r'(\{chapter_table\}\s*)+', '{chapter_table}\n', cleaned)

    if "{chapter_table}" not in cleaned:
        if "Regards," in cleaned:
            parts = cleaned.split("Regards,", 1)
            cleaned = parts[0].rstrip() + "\n\n{chapter_table}\n\nRegards," + parts[1]
        else:
            cleaned = cleaned.rstrip() + "\n\n{chapter_table}"

    return cleaned


def _normalize_transition_subject(
    subject: str,
    client_name: Optional[str] = None,
    project_code: Optional[str] = None,
    stage_transition: Optional[str] = None
) -> str:
    """
    Format transition email subject to the strict standard:
    {client_name}-- {project_code} - {stage_transition} | Stage Transition Notification
    - No brackets around client name; followed by '-- '
    - No brackets around project code
    - No chapter details in the subject line (chapters are listed in the table)
    - Separator between project code and stage transition is ' - '
    """
    import re
    clean_client = re.sub(r"^\[|\]$", "", (client_name or "").strip()).strip()
    clean_proj = re.sub(r"^\[|\]$", "", (project_code or "").strip()).strip()
    clean_flow = (stage_transition or "").strip()

    s = (subject or "").strip()
    # Replace leading [Client] with Client-- 
    s = re.sub(r"^\[([^\]]+)\]\s*", r"\1-- ", s)
    # Remove brackets around project code if any: -- [Project] -> -- Project
    s = re.sub(r"--\s*\[([^\]]+)\]", r"-- \1", s)
    # Remove chapter details: - Chapters? ... or - Book
    s = re.sub(r"\s*-\s*Chapters?\s+[^|\n]+", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*-\s*Book\b", "", s, flags=re.IGNORECASE)
    # Normalize separator between project and stage flow to ' - '
    s = re.sub(r"(--\s*[^\-|]+?)\s*[\|\-]\s*([^|]+?)\s*\|\s*Stage Transition Notification", r"\1 - \2 | Stage Transition Notification", s)

    if not s or s.lower() in ("—", "none", "null") or "stage transition notification" not in s.lower():
        if clean_client and clean_proj and clean_flow:
            return f"{clean_client}-- {clean_proj} - {clean_flow} | Stage Transition Notification"

    return s.strip()


def _normalize_transition_body_template(
    body_text: str,
    client_name: Optional[str] = None,
    project_code: Optional[str] = None,
    current_stage: Optional[str] = None
) -> str:
    """
    Ensure the body header places Client Name first, followed by one blank line,
    then Project Name next (with no enclosing brackets).
    Both details will be fully bolded when formatted to HTML and rendered in UI.
    """
    import re
    b = (body_text or "").strip()
    m_client = re.search(r"Client Name:\s*([^\n\r]+)", b, re.IGNORECASE)
    m_proj = re.search(r"Project Name:\s*([^\n\r]+)", b, re.IGNORECASE)

    c_val = m_client.group(1).strip() if m_client else (client_name or "{client_name}")
    p_val = m_proj.group(1).strip() if m_proj else (project_code or "{project_code}")

    c_val = re.sub(r"^\[|\]$", "", c_val).strip()
    p_val = re.sub(r"^\[|\]$", "", p_val).strip()

    header_block = f"Client Name: {c_val}\n\nProject Name: {p_val}"

    # Strip existing Project Name and Client Name lines from anywhere in the body
    cleaned = re.sub(r"^[ \t]*Project Name:.*(?:\r?\n|$)", "", b, flags=re.MULTILINE | re.IGNORECASE)
    cleaned = re.sub(r"^[ \t]*Client Name:.*(?:\r?\n|$)", "", cleaned, flags=re.MULTILINE | re.IGNORECASE)

    if "{chapter_table}" in cleaned:
        parts = cleaned.split("{chapter_table}", 1)
        res = f"{parts[0].rstrip()}\n\n{header_block}\n\n{{chapter_table}}{parts[1]}"
    elif "Regards," in cleaned:
        parts = cleaned.split("Regards,", 1)
        res = f"{parts[0].rstrip()}\n\n{header_block}\n\n{{chapter_table}}\n\nRegards,{parts[1]}"
    else:
        st = current_stage or "{current_stage}"
        res = (
            f"Hi,\n\n"
            f"Below Files are Completed {st} for your review and processing.\n\n"
            f"{header_block}\n\n"
            f"{{chapter_table}}\n\n"
            f"Regards,\n"
            f"S4C Ninja Inkflow Team\n\n"
            f"Note : This is an automated mail and please do not reply."
        )

    res = re.sub(r"\n{3,}", "\n\n", res)
    return res.strip()


def _prepare_transition_email_content(
    body_template: str,
    chapter_rows: list[dict],
    shipment_notes: Optional[str] = None,
    next_stage: Optional[str] = None
) -> tuple[str, str]:
    """
    Generate both plain text and rich HTML email documents.
    In the HTML version, {chapter_table} (or ASCII box) is replaced with
    a genuine <table> with borders, styling, and headers matching Pathfinder.
    Client Name: and Project Name: lines are fully bolded.
    """
    import re
    import html

    notes_str = (shipment_notes or "").strip() or "—"
    table_html = _build_html_table(chapter_rows, next_stage=next_stage)
    table_plain = _build_plain_table(chapter_rows, next_stage=next_stage)

    normalized = body_template or ""
    if "{shipment_notes}" in normalized:
        normalized = normalized.replace("{shipment_notes}", notes_str)

    # Normalize ASCII tables and guarantee {chapter_table} placement before Regards,
    normalized = _clean_body_template_tables(normalized)
    normalized = _normalize_transition_body_template(normalized)

    # Plain text version
    if "{chapter_table}" in normalized:
        plain_body = normalized.replace("{chapter_table}", table_plain)
    else:
        plain_body = f"{normalized.rstrip()}\n\n{table_plain}"

    # HTML version
    if "{chapter_table}" in normalized:
        parts = normalized.split("{chapter_table}")
        intro_text = parts[0].strip()
        outro_text = parts[1].strip() if len(parts) > 1 else ""
    else:
        intro_text = normalized.strip()
        outro_text = ""

    def _format_para_lines(text_block: str) -> str:
        if not text_block:
            return ""
        paras = [p.strip() for p in text_block.split("\n\n") if p.strip()]
        out = []
        for p in paras:
            lines = [html.escape(l.strip()) for l in p.split("\n")]
            formatted_lines = []
            for line in lines:
                if line.startswith("Client Name:") or line.startswith("Project Name:"):
                    clean_line = re.sub(r"^\[|\]$", "", line)
                    formatted_lines.append(f"<strong>{clean_line}</strong>")
                else:
                    formatted_lines.append(line)
            p_content = "<br>\n".join(formatted_lines)
            if "Note :" in p_content:
                p_content = f"<em>{p_content}</em>"
            out.append(f'<p style="margin: 0 0 12px 0; font-family: Calibri, Arial, sans-serif; font-size: 14px; color: #222222; line-height: 1.5;">{p_content}</p>')
        return "\n".join(out)

    intro_html = _format_para_lines(intro_text)
    outro_html = _format_para_lines(outro_text)

    html_doc = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
</head>
<body style="font-family: Calibri, Arial, sans-serif; font-size: 14px; color: #222222; line-height: 1.5; margin: 0; padding: 12px; background-color: #ffffff;">
{intro_html}
{table_html}
{outro_html}
</body>
</html>"""

    return plain_body, html_doc


def _format_multi_chapter_email(
    subject: str,
    body: str,
    first_ch_num: str,
    chapter_rows: list
) -> tuple[str, str]:
    import re

    # Extract chapter numbers and metadata
    unique_chs = []
    seen = set()

    for item in chapter_rows:
        if isinstance(item, dict):
            ch = str(item.get("chapter") or item.get("chapter_number") or "").strip()
        elif hasattr(item, "chapter_number"):
            ch = str(item.chapter_number or "").strip()
        else:
            ch = str(item).strip()

        if ch and ch not in seen:
            seen.add(ch)
            unique_chs.append(ch)

    sorted_chs = sorted(unique_chs, key=_sort_chapter_key)
    ch_names_str = ", ".join(sorted_chs)

    # 1. Subject does not include chapter details in the new format:
    # Target: Client-- Project - Stage Flow | Stage Transition Notification
    new_subject = _normalize_transition_subject(subject)

    # 2. Normalize body to retain clean {chapter_table} token positioned properly
    new_body = _clean_body_template_tables(body)
    new_body = _normalize_transition_body_template(new_body)

    # Adapt text phrases
    if first_ch_num and f"Chapter {first_ch_num}" in new_body:
        new_body = new_body.replace(f"Chapter {first_ch_num}", f"Chapters {ch_names_str}")
    elif first_ch_num and first_ch_num in new_body:
        new_body = new_body.replace(first_ch_num, ch_names_str)

    new_body = new_body.replace("The chapter has been moved", "The chapters have been moved")
    new_body = new_body.replace("is now ready for processing", "are now ready for processing")
    new_body = new_body.replace("The file has been moved", "The files have been moved")

    return new_subject, new_body

def _resolve_transition_extra_vars(
    db,
    client_identifier: str,
    current_stage: str,
    next_stage: str,
    project,
    chapter,
    workflow_name: Optional[str] = None
) -> dict:
    from app.domains.auth.models import User
    from sqlalchemy import select

    wf_name = workflow_name or getattr(project, "workflow_name", None) or getattr(chapter, "workflow_name", None)

    # Stage owner + group email of the next / current stage: from Stage Management, not the client's JSON.
    # Per-client owner ("Owner by client"): the project's client code wins; the chapter's client / the
    # identifier this mail is configured for are only fallbacks when the project has none.
    proj_code_for_owner = getattr(project, "project_code", None) or getattr(chapter, "project", None)
    client_for_owner = (getattr(project, "division_code", None) or getattr(chapter, "client", None)
                        or client_identifier or None)
    next_emails, next_lead_email, next_group_email, next_lead_username = _extract_stage_owner_recipients(
        db, next_stage, proj_code_for_owner, client_for_owner)
    curr_emails, curr_lead_email, curr_group_email, curr_lead_username = _extract_stage_owner_recipients(
        db, current_stage, proj_code_for_owner, client_for_owner)

    # Resolve Project Manager & Hybrid Project Manager
    pm_email = None
    pm_name = "Project Manager"
    pm_username = getattr(project, "project_manager", None) or getattr(chapter, "project_manager_name", None)
    if pm_username:
        pm_user = db.execute(select(User).where(User.username == pm_username)).scalars().first()
        if pm_user:
            pm_email = pm_user.email
            full_n = f"{pm_user.first_name or ''} {pm_user.last_name or ''}".strip()
            pm_name = full_n if full_n else pm_user.username

    hybrid_pm_email = None
    hybrid_pm_name = ""
    hybrid_pm_username = getattr(project, "hybrid_project_manager", None)
    if hybrid_pm_username:
        h_user = db.execute(select(User).where(User.username == hybrid_pm_username)).scalars().first()
        if h_user:
            hybrid_pm_email = h_user.email
            full_hn = f"{h_user.first_name or ''} {h_user.last_name or ''}".strip()
            hybrid_pm_name = full_hn if full_hn else h_user.username

    # Combine all PM emails (primary PM + hybrid PM)
    all_pm_emails = [e for e in [pm_email, hybrid_pm_email] if e]
    all_pm_emails_str = ", ".join(all_pm_emails) if all_pm_emails else (pm_email or "")

    # Fallback team email for next stage
    def_next_team = None
    if not next_emails:
        next_emails = []
        next_group_email = None

    # Resolve display names for stage leads
    curr_owner_display = curr_lead_username or f"{current_stage} Team"
    if curr_lead_username:
        u_obj = db.execute(select(User).where(User.username == curr_lead_username)).scalars().first()
        if u_obj:
            fn = f"{u_obj.first_name or ''} {u_obj.last_name or ''}".strip()
            curr_owner_display = fn if fn else u_obj.username

    next_owner_display = next_lead_username or f"{next_stage} Team"
    if next_lead_username:
        u_obj = db.execute(select(User).where(User.username == next_lead_username)).scalars().first()
        if u_obj:
            fn = f"{u_obj.first_name or ''} {u_obj.last_name or ''}".strip()
            next_owner_display = fn if fn else u_obj.username

    return {
        "{next_stage_owner_emails}": ", ".join(next_emails) if next_emails else "",
        "{next_stage_owner_email}": next_lead_email or (next_emails[0] if next_emails else ""),
        "{next_stage_group_email}": next_group_email or (next_emails[-1] if next_emails else ""),
        "{next_stage_team_email}": next_group_email or (next_emails[-1] if next_emails else ""),
        "{stage_owner_emails}": ", ".join(curr_emails) if curr_emails else "",
        "{stage_owner_email}": curr_lead_email or (curr_emails[0] if curr_emails else ""),
        "{stage_group_email}": curr_group_email or (curr_emails[-1] if curr_emails else ""),
        "{stage_owner_name}": curr_owner_display,
        "{next_stage_owner_name}": next_owner_display,
        "{project_manager_email}": all_pm_emails_str,
        "{project_manager_name}": pm_name,
        "{hybrid_project_manager_email}": hybrid_pm_email or "",
        "{hybrid_project_manager_name}": hybrid_pm_name,
    }


def _expand_and_clean_recipients(
    raw_list: list,
    chapter,
    project,
    client,
    current_stage: str,
    next_stage: str,
    extra_vars: dict
) -> list[str]:
    expanded = []
    for item in raw_list:
        res = _resolve_placeholders(item, chapter, project, client, current_stage, next_stage, extra_vars)
        for part in res.split(","):
            cleaned = part.strip()
            # Ensure valid email address: has @ and no { }
            if cleaned and "@" in cleaned and "{" not in cleaned and "}" not in cleaned and cleaned not in expanded:
                expanded.append(cleaned)
    return expanded


@router.get("/chapters/{chapter_id}/transition-config", response_model=TransitionConfigResponse)
def api_v2_get_chapter_transition_config(
    chapter_id: int,
    next_stage: str = Query(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    from sqlalchemy import select
    from app.domains.workflow.models import ChapterInfo
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client
    
    chapter = db.execute(select(ChapterInfo).where(ChapterInfo.id == chapter_id)).scalars().first()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
        
    project = db.execute(select(Project).where(Project.project_code == chapter.project)).scalars().first()
    client = None
    if project and project.client_id:
        client = db.execute(select(Client).where(Client.id == project.client_id)).scalars().first()
        
    client_name = project.client_name if project else chapter.client
    client_identifier = client.division if (client and client.division) else client_name
    current_stage = chapter.stage_name or ""
    ch_workflow = getattr(project, "workflow_name", None) or getattr(chapter, "workflow_name", None)
    
    cfg = _get_stage_notification_config(client_identifier, current_stage, workflow_name=ch_workflow, db=db)
    if not cfg:
        return TransitionConfigResponse(has_config=False)

    extra_vars = _resolve_transition_extra_vars(db, client_identifier, current_stage, next_stage, project, chapter, workflow_name=ch_workflow)
    raw_to = cfg.get("to", []) or ["{next_stage_owner_emails}"]
    to_resolved = _expand_and_clean_recipients(raw_to, chapter, project, client, current_stage, next_stage, extra_vars)
    raw_cc = cfg.get("cc", [])
    cc_resolved = _expand_and_clean_recipients(raw_cc, chapter, project, client, current_stage, next_stage, extra_vars)

    custom_msg = _resolve_placeholders(cfg.get("custom_message", ""), chapter, project, client, current_stage, next_stage, extra_vars)
    subj_resolved = _resolve_placeholders(cfg.get("subject", ""), chapter, project, client, current_stage, next_stage, extra_vars)
    body_resolved = _resolve_placeholders(cfg.get("body", ""), chapter, project, client, current_stage, next_stage, extra_vars)

    ch_raw = chapter.chapters.strip() if chapter.chapters else ""
    if ch_raw.lower().startswith("chapter "):
        ch_raw = ch_raw[8:].strip()
    if ch_raw in ("00", "0") or ch_raw.lower() == "book":
        import re
        subj_resolved = re.sub(r'\bChapter(?:s)?\s+(?:Book|00|0)\b', 'Book', subj_resolved, flags=re.IGNORECASE)
        subj_resolved = re.sub(r'\bChapter(?:s)?\s*:\s*(?:Book|00|0)\b', 'Book', subj_resolved, flags=re.IGNORECASE)
        body_resolved = re.sub(r'\bChapter(?:s)?\s+(?:Book|00|0)\b', 'Book', body_resolved, flags=re.IGNORECASE)
        body_resolved = re.sub(r'\bChapter(?:s)?\s*:\s*(?:Book|00|0)\b', 'Book', body_resolved, flags=re.IGNORECASE)
        body_resolved = re.sub(r'\|\s*00\s*\|', '| Book |', body_resolved)

    p_code = (project.project_code if project and project.project_code else (project.code if project else chapter.project)) or ""
    c_title = client_name or ""
    proj_code = project.code if project else (chapter.project if chapter else "")

    # Normalize body to match new standard format if using legacy template
    if not body_resolved or "Below Files are Completed" not in body_resolved:
        body_resolved = (
            f"Hi,\n\n"
            f"Below Files are Completed {current_stage} for your review and processing.\n\n"
            f"Client Name: {c_title}\n\n"
            f"Project Name: {p_code}\n\n"
            f"{{chapter_table}}\n\n"
            f"Regards,\n"
            f"S4C Ninja Inkflow Team\n\n"
            f"Note : This is an automated mail and please do not reply."
        )

    subj_resolved = _normalize_transition_subject(
        subj_resolved,
        client_name=c_title,
        project_code=p_code or proj_code,
        stage_transition=f"{current_stage} → {next_stage}" if current_stage and next_stage else None
    )
    body_resolved = _normalize_transition_body_template(
        body_resolved,
        client_name=c_title,
        project_code=p_code or proj_code,
        current_stage=current_stage
    )
    body_resolved = _clean_body_template_tables(body_resolved)
    next_stage_due = _resolve_next_stage_due_date(db, proj_code, chapter.chapters, next_stage, chapter_obj=chapter)

    from app.domains.workflow.api_v1 import resolve_stage_owner_by_designation
    owner_user = resolve_stage_owner_by_designation(db, next_stage, project_code=proj_code, client_identifier=client_identifier)
    owner_name = None
    owner_uname = None
    if owner_user:
        full_n = f"{owner_user.first_name or ''} {owner_user.last_name or ''}".strip()
        owner_name = full_n if full_n else owner_user.username
        owner_uname = owner_user.username

    return TransitionConfigResponse(
        has_config=True,
        custom_message=custom_msg,
        to=to_resolved,
        cc=cc_resolved,
        subject=subj_resolved,
        body=body_resolved,
        from_email=settings.SMTP_FROM,
        next_stage_due_date=next_stage_due,
        next_stage_owner_name=owner_name,
        next_stage_owner_username=owner_uname
    )

@router.post("/chapters/{chapter_id}/transition-email")
def api_v2_chapter_transition_email(
    chapter_id: int,
    payload: TransitionEmailRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    from sqlalchemy import select
    from app.domains.workflow.models import ChapterInfo, WorkflowMaster
    from app.domains.projects.models import Project
    from app.domains.workflow import stage_service
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    
    chapter = db.execute(select(ChapterInfo).where(ChapterInfo.id == chapter_id)).scalars().first()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")
        
    project = db.execute(select(Project).where(Project.project_code == chapter.project)).scalars().first()
    project_code = project.code if project else chapter.project
    if not project_code:
        raise HTTPException(status_code=400, detail="Project code not found")

    from app.domains.clients.models import Client
    client = None
    if project and project.client_id:
        client = db.execute(select(Client).where(Client.id == project.client_id)).scalars().first()
        
    # Execute stage transition
    # Transition stage details table (lenient: chapters without a planned row still move)
    stage_service.transition_stage(
        db, project=project_code, chapters=chapter.chapters, from_stage=payload.from_stage,
        to_stage=payload.to_stage, dt=payload.dt, actor=getattr(user, "username", None), strict=False,
    )
    
    # Update ChapterInfo table
    chapter.stage_name = payload.to_stage
    from app.domains.workflow.api_v1 import resolve_stage_owner_by_designation
    client_ident = client.division if (client and client.division) else (project.client_name if project else chapter.client)
    owner_user = resolve_stage_owner_by_designation(
        db, payload.to_stage, project_code=project_code, client_identifier=client_ident
    )
    if owner_user:
        chapter.current_assignee_name = owner_user.username
    else:
        chapter.current_assignee_name = None
    if payload.shipment_notes:
        chapter.remarks = payload.shipment_notes
    
    # Check if last stage — use the chapter's own workflow (Art/Design track)
    # first; fall back to the project's main workflow only if unset.
    stages = []
    chapter_workflow = (chapter.workflow or "").strip() or (project.workflow_name if project else "")
    if chapter_workflow:
        try:
            stages = db.execute(
                select(WorkflowMaster)
                .where(WorkflowMaster.workflow_name == chapter_workflow)
            ).scalars().all()
        except Exception:
            pass
            
    is_last_stage = False
    if stages:
        last_stage_obj = next((s for s in stages if not s.next_stage), None)
        if last_stage_obj and last_stage_obj.stage_name == payload.to_stage:
            is_last_stage = True
            
    if is_last_stage:
        chapter.status = "complete"
        _maybe_complete_project(db, chapter.project_id)
        
    db.commit()
    db.refresh(chapter)
    
    # Send transition email via SMTP (log failure but proceed)
    if payload.to_emails:
        from_st = payload.from_stage or getattr(chapter, "stage_name", "") or ""
        to_st = payload.to_stage or ""
        st_flow = f"{from_st} → {to_st}" if (from_st and to_st) else (to_st or from_st or "—")

        # Resolve next stage due date specifically for this chapter and target stage
        next_due_str = _resolve_next_stage_due_date(db, project_code, chapter.chapters, to_st, chapter_obj=chapter)

        clean_ch_num = chapter.chapters.strip() if chapter.chapters else ""
        if clean_ch_num.lower().startswith("chapter "):
            clean_ch_num = clean_ch_num[8:].strip()
        is_book = clean_ch_num in ("00", "0") or clean_ch_num.lower() == "book"
        display_ch = "Book" if is_book else (clean_ch_num or "01")

        send_subject = _normalize_transition_subject(
            payload.subject or "",
            client_name=client_ident,
            project_code=project_code,
            stage_transition=st_flow
        )
        send_body = _normalize_transition_body_template(
            payload.body or "",
            client_name=client_ident,
            project_code=project_code,
            current_stage=from_st
        )
        if is_book:
            import re
            send_subject = re.sub(r'\bChapter(?:s)?\s+(?:Book|00|0)\b', 'Book', send_subject, flags=re.IGNORECASE)
            send_body = re.sub(r'\bChapter(?:s)?\s+(?:Book|00|0)\b', 'Book', send_body, flags=re.IGNORECASE)

        row_item = {
            "chapter": display_ch,
            "stage": st_flow,
            "from_stage": from_st,
            "to_stage": to_st,
            "due_date": next_due_str,
            "notes": payload.shipment_notes or "—"
        }

        plain_body, html_body = _prepare_transition_email_content(
            body_template=send_body,
            chapter_rows=[row_item],
            shipment_notes=payload.shipment_notes,
            next_stage=to_st
        )

        valid_to = [e.strip() for e in payload.to_emails if e and "@" in e and "{" not in e and "}" not in e]
        valid_cc = [e.strip() for e in payload.cc_emails if e and "@" in e and "{" not in e and "}" not in e]
        recipients = valid_to + valid_cc

        if not valid_to:
            print(f"WARNING: No valid recipient email address for transition email (to: {payload.to_emails}, cc: {payload.cc_emails}). Skipping SMTP dispatch.")
        else:
            msg = MIMEMultipart('alternative')
            msg['From'] = settings.SMTP_FROM
            msg['To'] = ", ".join(valid_to)
            if valid_cc:
                msg['Cc'] = ", ".join(valid_cc)
            msg['Subject'] = send_subject
            msg.attach(MIMEText(plain_body, 'plain', 'utf-8'))
            msg.attach(MIMEText(html_body, 'html', 'utf-8'))
            
            print("================== SENDING TRANSITION EMAIL ==================")
            print(f"TO: {valid_to}")
            print(f"CC: {valid_cc}")
            print(f"SUBJECT: {payload.subject}")
            print(f"BODY:\n{plain_body}")
            print("==============================================================")
            
            try:
                from app.domains.notifications.email_service import get_smtp_client
                server = get_smtp_client()
                server.sendmail(msg['From'], recipients, msg.as_string())
                server.quit()
                logging.info("Successfully sent single transition email to %s", recipients)
            except Exception as e:
                logging.error("SMTP send failed: %s", e)
            
    return {"message": "Transition completed and email processed", "chapter": {
        "id": chapter.id,
        "stage_name": chapter.stage_name,
        "status": chapter.status
    }}


@router.post("/chapters/{chapter_id}/revert-stage")
def api_v2_chapter_revert_stage(
    chapter_id: int,
    payload: StageRevertRequest = StageRevertRequest(),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    if not _has_admin_role(user):
        raise HTTPException(status_code=403, detail="Only administrators can revert workflow stages.")

    from sqlalchemy import select
    from datetime import datetime, timezone
    from app.domains.workflow.models import ChapterInfo, WorkflowMaster, StageDetail
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client
    from app.domains.workflow.api_v1 import resolve_stage_owner_by_designation

    chapter = db.execute(select(ChapterInfo).where(ChapterInfo.id == chapter_id)).scalars().first()
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found")

    project = db.execute(select(Project).where(Project.project_code == chapter.project)).scalars().first()
    project_code = project.code if project else chapter.project
    if not project_code:
        raise HTTPException(status_code=400, detail="Project code not found")

    client = None
    if project and project.client_id:
        client = db.execute(select(Client).where(Client.id == project.client_id)).scalars().first()
    client_ident = client.division if (client and client.division) else (project.client_name if project else chapter.client)

    # Resolve workflow and stages
    chapter_workflow = (chapter.workflow or "").strip() or (project.workflow_name if project else "")
    wf_stages = []
    if chapter_workflow:
        try:
            wf_stages = db.execute(
                select(WorkflowMaster)
                .where(WorkflowMaster.workflow_name == chapter_workflow)
            ).scalars().all()
        except Exception:
            pass

    # Order stages topologically using previous_stage / next_stage
    ordered_stage_names = []
    if wf_stages:
        by_name = {s.stage_name: s for s in wf_stages}
        first_stage = next((s for s in wf_stages if not s.previous_stage), wf_stages[0] if wf_stages else None)
        curr = first_stage
        visited = set()
        while curr and curr.stage_name not in visited:
            ordered_stage_names.append(curr.stage_name)
            visited.add(curr.stage_name)
            curr = by_name.get(curr.next_stage) if curr.next_stage else None
        for s in wf_stages:
            if s.stage_name not in visited:
                ordered_stage_names.append(s.stage_name)
                visited.add(s.stage_name)

    current_stage = (chapter.stage_name or "").strip()
    target_stage = (payload.target_stage or "").strip()

    if not target_stage:
        if current_stage in ordered_stage_names:
            curr_idx = ordered_stage_names.index(current_stage)
            if curr_idx <= 0:
                raise HTTPException(status_code=400, detail="Already at the first stage; cannot revert.")
            target_stage = ordered_stage_names[curr_idx - 1]
        else:
            raise HTTPException(status_code=400, detail="Target stage not specified and cannot be determined from workflow.")

    if target_stage == current_stage:
        raise HTTPException(status_code=400, detail="Target stage is the same as current stage.")

    # Find stage details
    stage_details = db.execute(
        select(StageDetail).where(
            StageDetail.project == project_code,
            StageDetail.chapters == chapter.chapters
        )
    ).scalars().all()

    target_idx = ordered_stage_names.index(target_stage) if target_stage in ordered_stage_names else -1

    for sd in stage_details:
        sd_idx = ordered_stage_names.index(sd.stage_name) if sd.stage_name in ordered_stage_names else -1
        if sd.stage_name == target_stage:
            sd.stage_status = "In-progress"
            sd.actual_end_date = None
            sd.total_time_taken = None
            if not sd.actual_start_date:
                sd.actual_start_date = datetime.now(timezone.utc)
        elif sd.stage_name == current_stage or (target_idx >= 0 and sd_idx > target_idx):
            # Reset current and any subsequent stages
            sd.stage_status = "Pending"
            sd.actual_end_date = None
            sd.actual_start_date = None
            sd.total_time_taken = None
            sd.delayed = False
            sd.delay_days = 0

    target_sd = next((sd for sd in stage_details if sd.stage_name == target_stage), None)

    # Build structured JSON revert entry
    revert_time_iso = datetime.now(timezone.utc).isoformat()
    revert_user = getattr(user, "username", "admin")
    revert_entry = {
        "action": "revert",
        "from_stage": current_stage,
        "to_stage": target_stage,
        "reverted_by": revert_user,
        "timestamp": revert_time_iso,
        "reason": (payload.remarks or "").strip()
    }

    # Update StageDetail history and remarks
    if target_sd:
        sd_history = list(target_sd.history) if target_sd.history and isinstance(target_sd.history, list) else []
        sd_history.append(revert_entry)
        target_sd.history = sd_history
        existing_rem = target_sd.remarks or ""
        revert_human_note = f"[Reverted from {current_stage} by {revert_user} at {revert_time_iso[:19]}]: {payload.remarks or 'No reason provided'}"
        target_sd.remarks = f"{existing_rem}\n{revert_human_note}".strip() if existing_rem else revert_human_note

    # Update ChapterInfo and append to JSON remarks history
    chapter.stage_name = target_stage
    chapter.status = "In-progress"

    remarks_history = []
    if chapter.remarks:
        try:
            parsed = json.loads(chapter.remarks)
            if isinstance(parsed, list):
                remarks_history = parsed
            elif isinstance(parsed, dict):
                remarks_history = [parsed]
            else:
                remarks_history = [{"note": str(chapter.remarks)}]
        except Exception:
            remarks_history = [{"note": chapter.remarks}]

    remarks_history.append(revert_entry)
    import json as _json
    chapter.remarks = _json.dumps(remarks_history, indent=2)

    owner_user = resolve_stage_owner_by_designation(
        db, target_stage, project_code=project_code, client_identifier=client_ident
    )
    if owner_user:
        chapter.current_assignee_name = owner_user.username
    elif target_sd and target_sd.assignee_name:
        chapter.current_assignee_name = target_sd.assignee_name
    else:
        chapter.current_assignee_name = None

    if target_sd and target_sd.planned_end_date:
        chapter.due_date = target_sd.planned_end_date

    db.commit()
    db.refresh(chapter)

    return {
        "message": f"Successfully reverted to {target_stage}",
        "chapter": {
            "id": chapter.id,
            "stage_name": chapter.stage_name,
            "status": chapter.status,
            "current_assignee_name": chapter.current_assignee_name,
            "remarks": chapter.remarks
        },
        "revert_entry": revert_entry
    }


@router.post("/chapters/bulk-transition-config", response_model=schemas_v2.BulkTransitionConfigResponse)
def api_v2_bulk_transition_config(
    payload: schemas_v2.BulkTransitionConfigRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    from sqlalchemy import select
    from app.domains.workflow.models import ChapterInfo, WorkflowMaster
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client

    if not payload.chapter_ids:
        return schemas_v2.BulkTransitionConfigResponse(has_config=False, chapters=[])

    chapters = db.execute(select(ChapterInfo).where(ChapterInfo.id.in_(payload.chapter_ids))).scalars().all()
    if not chapters:
        return schemas_v2.BulkTransitionConfigResponse(has_config=False, chapters=[])

    previews: list[schemas_v2.BulkTransitionItemPreview] = []
    first_ch = chapters[0]
    first_project = db.execute(select(Project).where(Project.project_code == first_ch.project)).scalars().first()
    first_client = None
    if first_project and first_project.client_id:
        first_client = db.execute(select(Client).where(Client.id == first_project.client_id)).scalars().first()

    for ch in chapters:
        ch_project = first_project if (first_project and first_project.project_code == ch.project) else db.execute(select(Project).where(Project.project_code == ch.project)).scalars().first()
        ch_workflow = (ch.workflow or "").strip() or (ch_project.workflow_name if ch_project else "") or "Workflow1"
        
        stages = db.execute(
            select(WorkflowMaster)
            .where(WorkflowMaster.workflow_name == ch_workflow)
        ).scalars().all()

        current_stage = ch.stage_name or ""
        next_stage_name = None
        is_last = False

        # Check for skipped stages in project
        skipped_set = set()
        if ch_project and getattr(ch_project, "file_details", None) and isinstance(ch_project.file_details, dict):
            proj_skipped = ch_project.file_details.get("skipped_stages", {})
            if isinstance(proj_skipped, dict):
                for st_list in proj_skipped.values():
                    if isinstance(st_list, list):
                        skipped_set.update(st_list)
            elif isinstance(proj_skipped, list):
                skipped_set.update(proj_skipped)

        if stages:
            curr_obj = next((s for s in stages if s.stage_name == current_stage), None)
            while curr_obj and curr_obj.next_stage:
                target_stage = curr_obj.next_stage
                curr_obj = next((s for s in stages if s.stage_name == target_stage), None)
                if target_stage not in skipped_set:
                    next_stage_name = target_stage
                    break
            
            last_obj = next((s for s in stages if not s.next_stage or s.stage_name not in skipped_set), None)
            # Find the actual last active stage
            active_stages = [s for s in stages if s.stage_name not in skipped_set]
            if active_stages and active_stages[-1].stage_name == (next_stage_name or current_stage):
                is_last = True

        ch_proj_code = (ch_project.code if (ch_project and ch_project.code) else (ch_project.project_code if ch_project else ch.project)) or ""
        next_due_date_str = _resolve_next_stage_due_date(db, ch_proj_code, ch.chapters, next_stage_name or "", chapter_obj=ch)

        ch_raw = ch.chapters.strip() if ch.chapters else ""
        if ch_raw.lower().startswith("chapter "):
            ch_raw = ch_raw[8:].strip()
        ch_display = "Book" if (ch_raw in ("00", "0") or ch_raw.lower() == "book") else ch.chapters

        previews.append(schemas_v2.BulkTransitionItemPreview(
            chapter_id=ch.id,
            chapter_number=ch_display,
            chapter_title=ch.chapter_title,
            current_stage=current_stage,
            next_stage=next_stage_name,
            workflow_name=ch_workflow,
            is_last_stage=is_last,
            next_stage_due_date=next_due_date_str,
        ))

    client_name = first_project.client_name if first_project else first_ch.client
    client_identifier = first_client.division if (first_client and first_client.division) else client_name
    current_stage_label = first_ch.stage_name or ""
    sample_next_stage = previews[0].next_stage or ""
    sample_due_date = previews[0].next_stage_due_date if previews else None
    first_wf = previews[0].workflow_name if previews else None

    cfg = _get_stage_notification_config(client_identifier, current_stage_label, workflow_name=first_wf, db=db)
    if not cfg:
        return schemas_v2.BulkTransitionConfigResponse(has_config=False, chapters=previews, next_stage_due_date=sample_due_date)

    extra_vars = _resolve_transition_extra_vars(db, client_identifier, current_stage_label, sample_next_stage, first_project, first_ch, workflow_name=first_wf)
    raw_to = cfg.get("to", []) or ["{next_stage_owner_emails}"]
    to_resolved = _expand_and_clean_recipients(raw_to, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)
    raw_cc = cfg.get("cc", [])
    cc_resolved = _expand_and_clean_recipients(raw_cc, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)

    custom_msg = _resolve_placeholders(cfg.get("custom_message", ""), first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)
    subj_resolved = _resolve_placeholders(cfg.get("subject", ""), first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)
    body_resolved = _resolve_placeholders(cfg.get("body", ""), first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)
    first_p_code = (first_project.project_code if first_project and first_project.project_code else (first_project.code if first_project else first_ch.project)) or ""
    subj_resolved = _normalize_transition_subject(
        subj_resolved,
        client_name=client_name,
        project_code=first_p_code,
        stage_transition=f"{current_stage_label} → {sample_next_stage}" if current_stage_label and sample_next_stage else None
    )
    body_resolved = _normalize_transition_body_template(
        body_resolved,
        client_name=client_name,
        project_code=first_p_code,
        current_stage=current_stage_label
    )
    body_resolved = _clean_body_template_tables(body_resolved)

    if len(previews) > 1:
        subj_resolved, body_resolved = _format_multi_chapter_email(
            subj_resolved,
            body_resolved,
            first_ch.chapters,
            previews
        )

    return schemas_v2.BulkTransitionConfigResponse(
        has_config=True,
        chapters=previews,
        custom_message=custom_msg,
        to=to_resolved,
        cc=cc_resolved,
        subject=subj_resolved,
        body=body_resolved,
        from_email=settings.SMTP_FROM,
        next_stage_due_date=sample_due_date
    )


@router.post("/chapters/bulk-transition")
def api_v2_bulk_transition_execute(
    payload: schemas_v2.BulkTransitionExecuteRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie)
):
    _require_cookie_user(user)
    from sqlalchemy import select
    from app.domains.workflow.models import ChapterInfo, WorkflowMaster
    from app.domains.projects.models import Project
    from app.domains.workflow import stage_service
    import smtplib
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart

    if not payload.chapter_ids:
        return {"message": "No chapters selected", "transitioned_count": 0}

    chapters = db.execute(select(ChapterInfo).where(ChapterInfo.id.in_(payload.chapter_ids))).scalars().all()
    if not chapters:
        return {"message": "No matching chapters found", "transitioned_count": 0}

    transitioned_count = 0
    transitioned_chapters = []

    for ch in chapters:
        project = db.execute(select(Project).where(Project.project_code == ch.project)).scalars().first()
        project_code = project.code if project else ch.project
        if not project_code:
            continue

        ch_workflow = (ch.workflow or "").strip() or (project.workflow_name if project else "") or "Workflow1"
        stages = db.execute(
            select(WorkflowMaster)
            .where(WorkflowMaster.workflow_name == ch_workflow)
        ).scalars().all()

        current_stage = ch.stage_name or ""
        next_stage_name = None

        # Check for skipped stages in project
        skipped_set = set()
        if project and getattr(project, "file_details", None) and isinstance(project.file_details, dict):
            proj_skipped = project.file_details.get("skipped_stages", {})
            if isinstance(proj_skipped, dict):
                for st_list in proj_skipped.values():
                    if isinstance(st_list, list):
                        skipped_set.update(st_list)
            elif isinstance(proj_skipped, list):
                skipped_set.update(proj_skipped)

        if stages:
            curr_obj = next((s for s in stages if s.stage_name == current_stage), None)
            while curr_obj and curr_obj.next_stage:
                target_stage = curr_obj.next_stage
                curr_obj = next((s for s in stages if s.stage_name == target_stage), None)
                if target_stage not in skipped_set:
                    next_stage_name = target_stage
                    break

        if not next_stage_name:
            continue

        try:
            stage_service.transition_stage(
                db, project=project_code, chapters=ch.chapters, from_stage=current_stage,
                to_stage=next_stage_name, actor=getattr(user, "username", None), strict=False,
            )
        except Exception as err:
            logging.error("Failed internal stage transition for chapter %s: %s", ch.chapters, err)

        ch.stage_name = next_stage_name
        from app.domains.workflow.api_v1 import resolve_stage_owner_by_designation
        ch_client_ident = project.client_name if project else ch.client
        if project and project.client_id:
            from app.domains.clients.models import Client
            cl_obj = db.execute(select(Client).where(Client.id == project.client_id)).scalars().first()
            if cl_obj and cl_obj.division:
                ch_client_ident = cl_obj.division
        owner_user = resolve_stage_owner_by_designation(
            db, next_stage_name, project_code=project_code, client_identifier=ch_client_ident
        )
        ch.current_assignee_name = owner_user.username if owner_user else None
        if payload.shipment_notes:
            ch.remarks = payload.shipment_notes

        active_stages = [s for s in stages if s.stage_name not in skipped_set]
        if active_stages and active_stages[-1].stage_name == next_stage_name:
            ch.status = "complete"

        transitioned_count += 1
        transitioned_chapters.append({
            "id": ch.id,
            "chapter": ch.chapters,
            "from_stage": current_stage,
            "to_stage": next_stage_name,
            "status": ch.status
        })

    db.commit()

    if payload.send_email:
        to_emails = payload.to_emails or []
        cc_emails = payload.cc_emails or []
        subject = payload.subject or ""
        body = payload.body or ""

        if chapters:
            first_ch = chapters[0]
            first_project = db.execute(select(Project).where(Project.project_code == first_ch.project)).scalars().first()
            first_client = None
            if first_project and first_project.client_id:
                from app.domains.clients.models import Client
                first_client = db.execute(select(Client).where(Client.id == first_project.client_id)).scalars().first()

            client_name = first_project.client_name if first_project else first_ch.client
            client_identifier = first_client.division if (first_client and first_client.division) else client_name
            current_stage_label = transitioned_chapters[0]["from_stage"] if transitioned_chapters else (first_ch.stage_name or "")
            sample_next_stage = transitioned_chapters[0]["to_stage"] if transitioned_chapters else ""
            ch_workflow = getattr(first_project, "workflow_name", None) or getattr(first_ch, "workflow_name", None)

            cfg = _get_stage_notification_config(client_identifier, current_stage_label, workflow_name=ch_workflow, db=db)
            if cfg:
                extra_vars = _resolve_transition_extra_vars(db, client_identifier, current_stage_label, sample_next_stage, first_project, first_ch, workflow_name=ch_workflow)

                raw_to = payload.to_emails if payload.to_emails else (cfg.get("to", []) or ["{next_stage_owner_emails}"])
                raw_cc = payload.cc_emails if payload.cc_emails else cfg.get("cc", [])

                to_emails = _expand_and_clean_recipients(raw_to, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)
                cc_emails = _expand_and_clean_recipients(raw_cc, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_vars)

                raw_subject = payload.subject or cfg.get("subject", "")
                raw_body = payload.body or cfg.get("body", "")

                extra_p = {"{shipment_notes}": payload.shipment_notes or "—"}
                extra_p.update(extra_vars)

                subject = _resolve_placeholders(raw_subject, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_placeholders=extra_p)
                body = _resolve_placeholders(raw_body, first_ch, first_project, first_client, current_stage_label, sample_next_stage, extra_placeholders=extra_p)
                first_p_code = (first_project.project_code if first_project and first_project.project_code else (first_project.code if first_project else first_ch.project)) or ""
                subject = _normalize_transition_subject(
                    subject,
                    client_name=client_name,
                    project_code=first_p_code,
                    stage_transition=f"{current_stage_label} → {sample_next_stage}" if current_stage_label and sample_next_stage else None
                )
                body = _normalize_transition_body_template(
                    body,
                    client_name=client_name,
                    project_code=first_p_code,
                    current_stage=current_stage_label
                )

                chs_map = {c.id: c for c in chapters}
                chapter_row_items = []
                for item in transitioned_chapters:
                    if item.get("chapter"):
                        ch_obj = chs_map.get(item.get("id"))
                        from_st = item.get("from_stage", "")
                        to_st = item.get("to_stage", "")
                        st_flow = f"{from_st} → {to_st}" if (from_st and to_st) else (to_st or from_st or "—")

                        clean_ch = item["chapter"].strip()
                        if clean_ch.lower().startswith("chapter "):
                            clean_ch = clean_ch[8:].strip()
                        if clean_ch in ("00", "0") or clean_ch.lower() == "book":
                            clean_ch = "Book"

                        ch_p_code = ch_obj.project if ch_obj else (first_project.code if first_project else "")
                        next_due_str = _resolve_next_stage_due_date(db, ch_p_code, item["chapter"], to_st, chapter_obj=ch_obj)

                        chapter_row_items.append({
                            "chapter": clean_ch or item["chapter"],
                            "stage": st_flow,
                            "from_stage": from_st, 
                            "to_stage": to_st, 
                            "due_date": next_due_str,
                            "notes": payload.shipment_notes or "—"
                        })

                # Sort chapter rows naturally (01, 02, 03... 10, 11, CE support)
                chapter_row_items.sort(key=lambda r: _sort_chapter_key(r.get("chapter", "")))
                if len(transitioned_chapters) > 1:
                    subject, body = _format_multi_chapter_email(
                        subject,
                        body,
                        first_ch.chapters,
                        chapter_row_items
                    )

                valid_to = [e.strip() for e in to_emails if e and "@" in e and "{" not in e and "}" not in e]
                valid_cc = [e.strip() for e in cc_emails if e and "@" in e and "{" not in e and "}" not in e]
                recipients = valid_to + valid_cc

                if not valid_to:
                    logging.warning("No valid recipient email address resolved for bulk transition notification (to: %s, cc: %s). Skipping SMTP dispatch.", to_emails, cc_emails)
                else:
                    plain_body, html_body = _prepare_transition_email_content(
                        body_template=body or "",
                        chapter_rows=chapter_row_items,
                        shipment_notes=payload.shipment_notes,
                        next_stage=sample_next_stage
                    )

                    msg = MIMEMultipart('alternative')
                    msg['From'] = settings.SMTP_FROM
                    msg['To'] = ", ".join(valid_to)
                    if valid_cc:
                        msg['Cc'] = ", ".join(valid_cc)
                    msg['Subject'] = subject or "Bulk Stage Transition Notification"
                    msg.attach(MIMEText(plain_body, 'plain', 'utf-8'))
                    msg.attach(MIMEText(html_body, 'html', 'utf-8'))

                    try:
                        from app.domains.notifications.email_service import get_smtp_client
                        server = get_smtp_client()
                        server.sendmail(msg['From'], recipients, msg.as_string())
                        server.quit()
                        logging.info("Successfully sent bulk transition email to %s", recipients)
                    except Exception as e:
                        logging.error("SMTP bulk send failed: %s", e)

    return {
        "status": "ok",
        "message": f"Successfully advanced {transitioned_count} chapter(s).",
        "transitioned_count": transitioned_count,
        "chapters": transitioned_chapters
    }




@router.post("/projects/{project_id}/preview-zip", response_model=schemas_v2.PreviewZipResponse)
def api_v2_preview_zip(
    project_id: int,
    file: UploadFile = FastAPIFile(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    if not file.filename or not file.filename.lower().endswith(".zip"):
        return _error_response(status_code=status.HTTP_400_BAD_REQUEST, code="INVALID_FILE_TYPE", message="Only .zip files are supported.")

    session_id = str(uuid.uuid4())
    temp_dir = os.path.join(file_service.UPLOAD_DIR, "staging", session_id)
    os.makedirs(temp_dir, exist_ok=True)

    zip_path = os.path.join(temp_dir, file.filename)
    with open(zip_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    # Save permanently for resuming
    project_code = project.project_code or f"PRJ-{project.id}"
    client_name = project.client_name or "unknown"
    project_dir = os.path.join(file_service.UPLOAD_DIR, client_name, project_code)
    os.makedirs(project_dir, exist_ok=True)
    saved_zip_path = os.path.join(project_dir, f"{project_code}_mapping.zip")
    shutil.copyfile(zip_path, saved_zip_path)

    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(temp_dir)

    class_path = os.path.join(os.path.dirname(__file__), "..", "domains", "projects", "classification.json")
    classification_rules = []
    if os.path.exists(class_path):
        with open(class_path, "r") as f:
            classification_rules = json.load(f).get("heuristics", [])

    def classify_file(fname: str, rel_path: str):
        ext = fname.split(".")[-1].lower() if "." in fname else ""
        if ext == "docx": file_type = "Manuscript"
        elif ext in ["xml", "html", "xhtml"] and "art" not in fname.lower(): file_type = "XML"
        elif ext in ["indd"]: file_type = "InDesign"
        elif ext in ["pdf"] and "proof" in fname.lower() and "art" not in fname.lower(): file_type = "Proof"
        else: file_type = "Art"

        stem = os.path.splitext(fname)[0].lower()
        matched_cat = "Not Found"
        
        # Helper to check rules against a string
        def get_cat(s: str) -> str:
            for rule in classification_rules:
                for p in rule.get("patterns", []):
                    p_clean = p.lower()
                    if re.search(r'(?:^|[^a-z])' + re.escape(p_clean) + r'(?:[^a-z]|$)', s) or p_clean in s.split("_") or p_clean in s.split("-"):
                        return rule.get("category", "")
            return "Not Found"
            
        matched_cat = get_cat(stem)
        
        # If not found in filename, try parent directories
        if matched_cat == "Not Found":
            path_parts = rel_path.replace("\\", "/").split("/")
            for part in reversed(path_parts[:-1]):
                cat = get_cat(part.lower())
                if cat != "Not Found":
                    matched_cat = cat
                    break

        chapter_num = None
        if matched_cat == "Chapters":
            path_parts = rel_path.replace("\\", "/").split("/")
            
            # 1. Try parent folders first for explicit 'ch' or 'chapter' match
            for part in reversed(path_parts[:-1]):
                m = re.search(r'(?:chapter|chap|ch)[_\s-]*(\d+)', part.lower())
                if m:
                    chapter_num = f"{int(m.group(1)):02d}"
                    break
            
            # 2. If not found in folders explicitly, try the filename (which might be loose)
            if not chapter_num:
                chapter_num = file_service.extract_chapter_number_from_filename(fname)
            
            # 3. If STILL not found, try folders with loose matching
            if not chapter_num:
                for part in reversed(path_parts[:-1]):
                    chapter_num = file_service.extract_chapter_number_from_filename(part)
                    if chapter_num: break
        elif matched_cat == "Appendix":
            m = re.search(r'app(?:endix)?(?:_|\s|-)*([a-z0-9]+)\b', stem)
            if m:
                chapter_num = m.group(1).upper()
            else:
                chapter_num = file_service.extract_chapter_number_from_filename(fname)

        if matched_cat == "Book": chapter_num = "00"
        if matched_cat == "Front Matter": chapter_num = "FM"
        if matched_cat == "Back Matter": chapter_num = "BM"

        return matched_cat, chapter_num, file_type

    files_result = []
    for root, _, filenames in os.walk(temp_dir):
        for fname in filenames:
            if fname == file.filename or "__MACOSX" in root or fname.startswith("."): continue
            rel_path = os.path.relpath(os.path.join(root, fname), temp_dir)
            cat, num, ftype = classify_file(fname, rel_path)
            files_result.append({
                "original_filename": rel_path,
                "category": cat,
                "chapter_number": str(num) if num else None,
                "file_type": ftype
            })

    # If the zip has a Book manuscript (00), group all Art files under 00 as well
    has_book_manuscript = any(
        f.get("file_type") == "Manuscript" and (f.get("category") == "Book" or f.get("chapter_number") == "00")
        for f in files_result
    )
    if has_book_manuscript:
        for f in files_result:
            if f.get("file_type") == "Art":
                f["category"] = "Book"
                f["chapter_number"] = "00"

    return {"session_id": session_id, "files": files_result}


@router.get("/projects/{project_id}/resume-mapping", response_model=schemas_v2.PreviewZipResponse)
def api_v2_resume_mapping(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    project_code = project.project_code or f"PRJ-{project.id}"
    client_name = project.client_name or "unknown"
    project_dir = os.path.join(file_service.UPLOAD_DIR, client_name, project_code)
    saved_zip_path = os.path.join(project_dir, f"{project_code}_mapping.zip")

    if not os.path.exists(saved_zip_path):
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="ZIP_NOT_FOUND", message="No chapters found in this project. Please add chapters first.")

    session_id = str(uuid.uuid4())
    temp_dir = os.path.join(file_service.UPLOAD_DIR, "staging", session_id)
    os.makedirs(temp_dir, exist_ok=True)

    with zipfile.ZipFile(saved_zip_path, "r") as z:
        z.extractall(temp_dir)

    class_path = os.path.join(os.path.dirname(__file__), "..", "domains", "projects", "classification.json")
    classification_rules = []
    if os.path.exists(class_path):
        with open(class_path, "r") as f:
            classification_rules = json.load(f).get("heuristics", [])

    def classify_file(fname: str, rel_path: str):
        ext = fname.split(".")[-1].lower() if "." in fname else ""
        if ext in ["xml", "html", "xhtml", "log"]: file_type = "XML"
        elif ext in ["png", "jpg", "jpeg", "gif", "tiff", "tif", "svg", "eps"]: file_type = "Art"
        elif ext in ["indd"]: file_type = "InDesign"
        elif ext in ["pdf"] and "proof" in fname.lower(): file_type = "Proof"
        else: file_type = "Manuscript"

        stem = os.path.splitext(fname)[0].lower()
        matched_cat = "Not Found"
        
        # Helper to check rules against a string
        def get_cat(s: str) -> str:
            for rule in classification_rules:
                for p in rule.get("patterns", []):
                    p_clean = p.lower()
                    if re.search(r'(?:^|[^a-z])' + re.escape(p_clean) + r'(?:[^a-z]|$)', s) or p_clean in s.split("_") or p_clean in s.split("-"):
                        return rule.get("category", "")
            return "Not Found"
            
        matched_cat = get_cat(stem)
        
        # If not found in filename, try parent directories
        if matched_cat == "Not Found":
            path_parts = rel_path.replace("\\", "/").split("/")
            for part in reversed(path_parts[:-1]):
                cat = get_cat(part.lower())
                if cat != "Not Found":
                    matched_cat = cat
                    break

        chapter_num = None
        if matched_cat == "Chapters":
            chapter_num = file_service.extract_chapter_number_from_filename(fname)
            if not chapter_num:
                path_parts = rel_path.replace("\\", "/").split("/")
                for part in reversed(path_parts[:-1]):
                    chapter_num = file_service.extract_chapter_number_from_filename(part)
                    if chapter_num: break
        elif matched_cat == "Appendix":
            m = re.search(r'app(?:endix)?(?:_|\s|-)*([a-z0-9]+)\b', stem)
            if m:
                chapter_num = m.group(1).upper()
            else:
                chapter_num = file_service.extract_chapter_number_from_filename(fname)

        if matched_cat == "Book": chapter_num = "00"
        if matched_cat == "Front Matter": chapter_num = "FM"
        if matched_cat == "Back Matter": chapter_num = "BM"

        return matched_cat, chapter_num, file_type

    files_result = []
    for root, _, filenames in os.walk(temp_dir):
        for fname in filenames:
            if "__MACOSX" in root or fname.startswith("."): continue
            rel_path = os.path.relpath(os.path.join(root, fname), temp_dir)
            cat, num, ftype = classify_file(fname, rel_path)
            files_result.append({
                "original_filename": rel_path,
                "category": cat,
                "chapter_number": str(num) if num else None,
                "file_type": ftype
            })

    # If the zip has a Book manuscript (00), group all Art files under 00 as well
    has_book_manuscript = any(
        f.get("file_type") == "Manuscript" and (f.get("category") == "Book" or f.get("chapter_number") == "00")
        for f in files_result
    )
    if has_book_manuscript:
        for f in files_result:
            if f.get("file_type") == "Art":
                f["category"] = "Book"
                f["chapter_number"] = "00"

    return {"session_id": session_id, "files": files_result}


@router.post("/projects/{project_id}/finalize-mapping", response_model=schemas_v2.FinalizeMappingResponse)
def api_v2_finalize_mapping(
    project_id: int,
    request: schemas_v2.FinalizeMappingRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    temp_dir = os.path.join(file_service.UPLOAD_DIR, "staging", request.session_id)
    if not os.path.exists(temp_dir):
        return _error_response(status_code=status.HTTP_400_BAD_REQUEST, code="SESSION_EXPIRED", message="Session expired or not found.")

    from app.services import ma_intake

    def _row_part_and_nn(m):
        if m.category == "Front Matter":
            return "FM", ""
        if m.category == "Back Matter":
            return "BM", ""
        if m.category == "Book" or m.chapter_number == "00":
            return "Complete Book", "00"
        if m.category == "Appendix":
            return "Appendix", str(m.chapter_number or "A")
        return "CH", str(m.chapter_number or "")

    mapping_rows = []
    for mapping in request.mappings:
        if mapping.category == "Not Found" or not mapping.chapter_number:
            continue
        src_path = os.path.join(temp_dir, mapping.original_filename)
        if not os.path.exists(src_path):
            continue
        part, nn_val = _row_part_and_nn(mapping)
        mapping_rows.append({
            "src_path": src_path,
            "filename": os.path.basename(mapping.original_filename),
            "new_name": os.path.basename(mapping.original_filename),
            "type": mapping.file_type,
            "part": part,
            "nn": nn_val,
            "letter": nn_val if part == "Appendix" else "",
            "file_type": mapping.file_type.lower(),
        })

    res = ma_intake.create_chapters_from_files(
        db,
        project,
        mapping_rows,
        viewer_id=viewer.id,
        upload_dir=file_service.UPLOAD_DIR,
        source_mode="finalize_mapping",
    )
    db.commit()
    total_chapters = res["created_chapters"]

    shutil.rmtree(temp_dir, ignore_errors=True)

    # Clean up the staging mapping zip file now that mapping is finalized
    try:
        project_code = project.project_code or f"PRJ-{project.id}"
        client_name = project.client_name or "unknown"
        project_dir = os.path.join(file_service.UPLOAD_DIR, client_name, project_code)
        saved_zip_path = os.path.join(project_dir, f"{project_code}_mapping.zip")
        if os.path.exists(saved_zip_path):
            os.remove(saved_zip_path)
    except Exception:
        pass

    # Return synced countable chapter count
    return {"message": "Files mapped and chapters created.", "created_chapters": total_chapters}


@router.post("/uploads/{project_id}/chapter/{chapter_name}/bulk-download")
def api_v2_chapter_bulk_download(
    project_id: int,
    chapter_name: str,
    payload: schemas_v2.BulkDownloadPayload,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    from urllib.parse import unquote
    import io

    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    clean_chapter_name = unquote(chapter_name).strip()

    # Find chapter
    chapter = db.query(models.ChapterInfo).filter(
        models.ChapterInfo.project == project.code,
        (models.ChapterInfo.chapters == clean_chapter_name) | (models.ChapterInfo.chapter_title == clean_chapter_name)
    ).first()

    raw_num = clean_chapter_name.split("-")[-1] if clean_chapter_name else ""
    if not chapter and clean_chapter_name.startswith("chapter-") and raw_num.isdigit():
        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            models.ChapterInfo.id == int(raw_num)
        ).first()

    if not chapter and raw_num:
        try:
            chap_num = str(int(raw_num))
            padded_num = f"{int(raw_num):02d}"
        except (TypeError, ValueError):
            chap_num = raw_num
            padded_num = raw_num

        chapter = db.query(models.ChapterInfo).filter(
            models.ChapterInfo.project == project.code,
            (models.ChapterInfo.chapters == chap_num) | (models.ChapterInfo.chapters == padded_num)
        ).first()

        if not chapter and chap_num.isdigit():
            chapter = db.query(models.ChapterInfo).filter(
                models.ChapterInfo.project == project.code,
                (models.ChapterInfo.chapters.ilike(f"%{padded_num}%") | models.ChapterInfo.chapters.ilike(f"%{chap_num}%"))
            ).first()

    chapter_folder_str = chapter.chapters if chapter else clean_chapter_name

    zip_buffer = io.BytesIO()
    added_files = 0
    _written_arcs: set = set()
    _indd_dirs: dict = {}  # zip folder of an .indd -> its physical folder (Links/ added beside it)

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f_item in payload.files:
            sub = f_item.subfolder or ""
            fname = f_item.file_name
            found_path = None
            folder_sub = ""  # chapter sub-folder path (chapter_folders), kept inside the zip

            # 1. Search FileVersion table if subfolder is Backup
            if sub == "Backup" and chapter:
                version_entry = db.query(models.FileVersion).join(
                    models.File, models.FileVersion.file_id == models.File.id
                ).filter(
                    models.File.chapter_id == chapter.id,
                    models.FileVersion.path.like(f"%/{fname}")
                ).first()
                if version_entry and version_entry.path and os.path.exists(version_entry.path):
                    found_path = version_entry.path

            # 2. Search File table by project & chapter & filename (scoped by subfolder category when known)
            if not found_path and chapter:
                base_fq = db.query(models.File).filter(
                    models.File.project_id == project.id,
                    models.File.chapter_id == chapter.id,
                    models.File.filename == fname,
                )
                file_rec = None
                if sub:
                    norm_sub = file_service.normalize_category(sub)
                    file_rec = base_fq.filter(
                        func.lower(models.File.category) == norm_sub.lower()
                    ).first()
                if not file_rec:
                    file_rec = base_fq.first()
                if file_rec and file_rec.path:
                    cand = file_rec.path if os.path.isabs(file_rec.path) else os.path.join(file_service.UPLOAD_DIR, file_rec.path)
                    if os.path.exists(cand):
                        found_path = cand
                        if getattr(file_rec, "folder_id", None):
                            from app.services.chapter_folder_service import folder_path as _folder_path
                            folder_sub = _folder_path(db, file_rec.folder_id)

            # 3. Direct filesystem candidates
            if not found_path:
                candidates = [
                    os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, chapter_folder_str, sub, fname),
                    os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, chapter_folder_str, fname),
                    os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, sub, fname),
                    os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code, fname),
                ]
                for cand in candidates:
                    if os.path.exists(cand) and os.path.isfile(cand):
                        found_path = cand
                        break

            if found_path and os.path.exists(found_path):
                arcname = "/".join(p for p in (sub, folder_sub, fname) if p)
                zf.write(found_path, arcname)
                _written_arcs.add(arcname)
                added_files += 1
                if fname.lower().endswith(".indd"):
                    _indd_dirs.setdefault(
                        arcname.rsplit("/", 1)[0] if "/" in arcname else "",
                        os.path.dirname(found_path),
                    )

        # InDesign packages: Links/ beside each .indd folder, built from the chapter's Art folder.
        if _indd_dirs and chapter:
            from app.services.file_service import pack_indd_links_into_zip
            _project_dir = os.path.join(file_service.UPLOAD_DIR, project.client_name or "unknown", project.code)
            pack_indd_links_into_zip(
                zf, _project_dir, os.path.join(_project_dir, chapter.chapters), chapter.chapters,
                _indd_dirs, _written_arcs, db=db, project_id=project.id, logger=logger,
            )

    if added_files == 0:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILES_NOT_FOUND",
            message="None of the requested files could be located on disk.",
        )

    zip_buffer.seek(0)
    # {JobCode}_{Ch01}_{Folder}_{YYYYMMDD}.zip (Folder only when every file is from one folder)
    _subs = {(f_item.subfolder or "").strip() for f_item in payload.files}
    _one_folder = next(iter(_subs)) if len(_subs) == 1 else None
    zip_name = bulk_zip_name(project.code, chapter_folder_str, _one_folder)
    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition(zip_name),
            "Access-Control-Expose-Headers": "Content-Disposition",
        }
    )


# ── Project Bulk Download & Summary ──────────────────────────────────────────

@router.get(
    "/projects/{project_id}/bulk-files-summary",
    response_model=schemas_v2.ProjectBulkFilesSummaryResponse,
)
def api_v2_get_project_bulk_files_summary(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    # Fetch project chapters (excluding "Final files" pseudo-chapter)
    chapters = (
        db.query(models.ChapterInfo)
        .filter(
            models.ChapterInfo.project == project.project_code,
            ~models.ChapterInfo.chapters.ilike("final files"),
        )
        .all()
    )
    from app.domains.workflow import access as wf_access
    chapters = [ch for ch in chapters if wf_access.can_view_chapter(db, viewer, ch)]

    # Single grouped count query
    counts_query = (
        db.query(
            models.File.chapter_id,
            models.File.category,
            func.count(models.File.id).label("cnt"),
        )
        .filter(
            models.File.project_id == project.id,
            models.File.chapter_id.isnot(None),
        )
        .group_by(models.File.chapter_id, models.File.category)
        .all()
    )

    from app.services.file_service import CATEGORY_TO_LABEL
    counts_by_chapter: dict[int, dict[str, int]] = {}
    for ch_id, cat, cnt in counts_query:
        if ch_id not in counts_by_chapter:
            counts_by_chapter[ch_id] = {
                "Manuscript": 0,
                "XML": 0,
                "InDesign": 0,
                "Proof": 0,
                "Final Delivery": 0,
                "Art": 0,
            }
        folder_label = CATEGORY_TO_LABEL.get(cat, cat)
        counts_by_chapter[ch_id][folder_label] = counts_by_chapter[ch_id].get(folder_label, 0) + cnt

    result_chapters = []
    for ch in chapters:
        c_map = counts_by_chapter.get(
            ch.id,
            {
                "Manuscript": 0,
                "XML": 0,
                "InDesign": 0,
                "Proof": 0,
                "Final Delivery": 0,
                "Art": 0,
            },
        )
        result_chapters.append(
            schemas_v2.ChapterFilesSummaryItem(
                chapter_id=ch.id,
                number=ch.chapters,
                title=ch.chapter_title,
                counts=c_map,
            )
        )

    return schemas_v2.ProjectBulkFilesSummaryResponse(chapters=result_chapters)


@router.post("/projects/{project_id}/bulk-download")
def api_v2_project_bulk_download(
    project_id: int,
    payload: schemas_v2.ProjectBulkDownloadRequest,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    import os
    import tempfile
    import zipfile
    from starlette.background import BackgroundTask
    from app.services.file_service import normalize_category, get_file_for_download, CATEGORY_TO_LABEL

    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_REQUIRED",
            message="Authentication required.",
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PROJECT_NOT_FOUND",
            message="Project not found.",
        )

    if not payload.chapter_ids or not payload.categories:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="NO_FILES",
            message="No chapters or categories selected.",
        )

    # Validate chapter_ids belong to this project
    chapters = (
        db.query(models.ChapterInfo)
        .filter(
            models.ChapterInfo.project == project.project_code,
            models.ChapterInfo.id.in_(payload.chapter_ids),
        )
        .all()
    )
    if not chapters:
        return _error_response(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_CHAPTERS",
            message="None of the specified chapters belong to this project.",
        )

    # Only chapters the viewer may open (assignee / QA holder, stage owner or lead, PM, Admin, …).
    from app.domains.workflow import access as wf_access
    chapters = [ch for ch in chapters if wf_access.can_view_chapter(db, viewer, ch)]
    if not chapters:
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CHAPTERS_FORBIDDEN",
            message="You don't have access to the selected chapters.",
        )

    chapters_map = {ch.id: ch for ch in chapters}

    # Normalize categories
    normalized_categories = {normalize_category(c) for c in payload.categories}

    # Query latest active files (FileVersion records are excluded)
    files = (
        db.query(models.File)
        .filter(
            models.File.project_id == project.id,
            models.File.chapter_id.in_(chapters_map.keys()),
            models.File.category.in_(normalized_categories),
        )
        .all()
    )

    if not files:
        return _error_response(
            status_code=status.HTTP_404_NOT_FOUND,
            code="NO_FILES",
            message="No files found matching the selected chapters and categories.",
        )

    fd, temp_zip_path = tempfile.mkstemp(suffix=".zip", prefix="proj_bulk_")
    os.close(fd)

    added_files = 0
    missing_files = []
    _folder_path_cache: dict = {}
    _written_arcs: set = set()
    # chapter_id -> {zip folder of an .indd: physical folder}; Links/ is added beside each.
    _indd_dirs: dict = {}

    try:
        with zipfile.ZipFile(temp_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_rec in files:
                ch = chapters_map.get(file_rec.chapter_id)
                chap_name = ch.chapters if ch else str(file_rec.chapter_id)
                if chap_name.isdigit():
                    chap_folder = f"{int(chap_name):02d}"
                else:
                    chap_folder = chap_name

                folder_label = CATEGORY_TO_LABEL.get(file_rec.category, file_rec.category)
                # Keep the chapter's sub-folders (chapter_folders) in the zip: {chapter}/{Category}/{Folder}/{Sub}/file
                from app.services.chapter_folder_service import folder_path as _folder_path
                _sub = _folder_path(db, getattr(file_rec, "folder_id", None), _folder_path_cache)
                arcname = f"{chap_folder}/{folder_label}/{_sub + '/' if _sub else ''}{file_rec.filename}"

                # Resolve physical path
                resolved = get_file_for_download(db, file_id=file_rec.id)
                if resolved and hasattr(resolved, "physical_path") and resolved.physical_path and os.path.exists(resolved.physical_path):
                    zf.write(resolved.physical_path, arcname)
                    _written_arcs.add(arcname)
                    added_files += 1
                    if file_rec.category == "InDesign" and file_rec.filename.lower().endswith(".indd"):
                        _indd_dirs.setdefault(file_rec.chapter_id, {}).setdefault(
                            arcname.rsplit("/", 1)[0], os.path.dirname(resolved.physical_path)
                        )
                else:
                    missing_files.append(arcname)

            # InDesign packages: Links/ beside each chapter's .indd, built from the Art folder.
            if _indd_dirs:
                from app.services.file_service import UPLOAD_DIR as _UPLOAD_DIR, pack_indd_links_into_zip
                _project_dir = os.path.join(_UPLOAD_DIR, project.client_name or "unknown", project.code)
                for _ch_id, _dirs in _indd_dirs.items():
                    _ch = chapters_map.get(_ch_id)
                    if not _ch:
                        continue
                    pack_indd_links_into_zip(
                        zf, _project_dir, os.path.join(_project_dir, _ch.chapters), _ch.chapters,
                        _dirs, _written_arcs, db=db, project_id=project.id, logger=logger,
                    )

            if missing_files:
                missing_report = (
                    "The following files are registered in the database but could not be located on disk:\n\n"
                    + "\n".join(f"- {m}" for m in missing_files)
                    + "\n"
                )
                zf.writestr("_missing_files.txt", missing_report)

        if added_files == 0:
            if os.path.exists(temp_zip_path):
                os.unlink(temp_zip_path)
            return _error_response(
                status_code=status.HTTP_404_NOT_FOUND,
                code="NO_FILES",
                message="None of the matched files could be located on disk.",
            )

        cleanup = BackgroundTask(lambda: os.path.exists(temp_zip_path) and os.unlink(temp_zip_path))
        safe_code = (project.project_code or project.code or f"project_{project.id}").replace(" ", "_")
        # {JobCode}_{Ch01}_{Folder}_{YYYYMMDD}.zip: chapter only when one chapter is selected,
        # folder = the single category, else "bulk".
        _zip_chapter = chapters[0].chapters if len(chapters) == 1 else None
        _zip_folder = (
            CATEGORY_TO_LABEL.get(next(iter(normalized_categories)), next(iter(normalized_categories)))
            if len(normalized_categories) == 1 else "bulk"
        )
        zip_filename = bulk_zip_name(safe_code, _zip_chapter, _zip_folder)

        return FileResponse(
            path=temp_zip_path,
            media_type="application/zip",
            background=cleanup,
            headers={
                "Content-Disposition": content_disposition(zip_filename),
                "Access-Control-Expose-Headers": "Content-Disposition, X-Missing-Count",
                "X-Missing-Count": str(len(missing_files)),
            },
        )
    except Exception:
        if os.path.exists(temp_zip_path):
            os.unlink(temp_zip_path)
        raise


# ── Project Book Map ─────────────────────────────────────────────────────────

@router.get("/projects/{project_id}/bookmap")
def api_v2_get_project_bookmap(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    bookmap_data = getattr(project, "bookmap_details", None)
    if not bookmap_data and project.file_details and isinstance(project.file_details, dict):
        bookmap_data = project.file_details.get("bookmap")

    # Art per manuscript chapter from the "Ch NN - Art" chapters: files the Art team uploaded (category Art) and
    # the count the PM planned. The Book Map shows the uploaded count once there is one.
    import re as _re
    from app.domains.workflow import stage_service as _ss
    from app.domains.workflow.models import ChapterInfo
    art_uploaded: dict[str, int] = {}
    art_planned: dict[str, int] = {}
    for ci in db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).all():
        if _ss.chapter_track(ci.chapters) != "art":
            continue
        from app.services.art_labels import art_summary_key as _art_key
        key = _art_key(ci.chapters)
        if key is None:
            m = _re.search(r"(\d+)", ci.chapters or "")
            if not m:
                continue
            key = m.group(1).zfill(2)
        n = ci.art_count
        if n:
            art_uploaded[key] = art_uploaded.get(key, 0) + n
        planned = ((ci.tat_counts or {}).get("counts") or {}).get("art_planned") if isinstance(ci.tat_counts, dict) else None
        if planned is not None:
            art_planned[key] = int(planned)
    # The MA team's art plan counts until the PM plans that art chapter (the chapter's own count wins).
    from app.services.art_labels import art_summary_key as _art_key
    _fd = project.file_details if isinstance(project.file_details, dict) else {}
    _ma = _fd.get("ma_first") if isinstance(_fd.get("ma_first"), dict) else {}
    _plan = _ma.get("art_plan") if isinstance(_ma.get("art_plan"), dict) else {}
    for r in (_plan.get("rows") or []):
        if not isinstance(r, dict) or r.get("art") is None:
            continue
        key = _art_key(r.get("label") or "")
        if key is not None and key not in art_planned:
            art_planned[key] = int(r["art"])
    return {"project_id": project.id, "project_code": project.project_code, "bookmap": bookmap_data,
            "art_uploaded": art_uploaded, "art_planned": art_planned}


@router.put("/projects/{project_id}/bookmap")
def api_v2_update_project_bookmap(
    project_id: int,
    payload: dict = Body(...),
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    viewer = _require_cookie_user(user)
    if not viewer:
        return _error_response(status_code=status.HTTP_401_UNAUTHORIZED, code="AUTH_REQUIRED", message="Authentication required.")

    # Access control: Managers and Admins only
    user_role_str = ""
    if hasattr(viewer, "roles") and viewer.roles:
        user_role_str += " " + " ".join(getattr(r, "name", str(r)) for r in viewer.roles)
    if hasattr(viewer, "role") and viewer.role:
        user_role_str += " " + str(viewer.role)
    if hasattr(viewer, "designation") and viewer.designation:
        user_role_str += " " + str(viewer.designation)
    if hasattr(viewer, "access_level") and viewer.access_level:
        user_role_str += " " + str(viewer.access_level)

    user_role_str = user_role_str.lower()
    is_manager_or_admin = any(k in user_role_str for k in ["admin", "manager", "lead", "gm"])
    if not is_manager_or_admin:
        return _error_response(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="Only managers and administrators can edit project book map."
        )

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return _error_response(status_code=status.HTTP_404_NOT_FOUND, code="PROJECT_NOT_FOUND", message="Project not found.")

    from sqlalchemy.orm.attributes import flag_modified
    bookmap_payload = payload.get("bookmap")

    # Store in dedicated bookmap_details column
    project.bookmap_details = bookmap_payload
    flag_modified(project, "bookmap_details")

    # Keep file_details['bookmap'] in sync as well
    if project.file_details is None:
        project.file_details = {}
    elif not isinstance(project.file_details, dict):
        project.file_details = dict(project.file_details)
    project.file_details["bookmap"] = bookmap_payload
    flag_modified(project, "file_details")

    db.commit()
    db.refresh(project)

    return {
        "message": "Book map saved successfully.",
        "project_id": project.id,
        "bookmap": project.bookmap_details
    }





