"""Settings & project-lookup endpoints for client file-naming formats."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File as FastAPIFile, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.rbac_config import has_permission
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.clients.models import Client, FileNamingFormat
from app.domains.projects.models import Project
from app.domains.workflow import access
from app.services import file_naming
from app.utils.downloads import content_disposition

router = APIRouter(prefix="/file-naming-formats", tags=["File Naming Formats"])


def _require_user(user):
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return user


def _require_settings_user(user=Depends(get_current_user_from_cookie)):
    viewer = _require_user(user)
    if not has_permission(viewer, "access_settings"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Settings access required.")
    return viewer


class RulePayload(BaseModel):
    job_folder: str = "{author_last}_{job_no}"
    chapter: str = ""
    part: str = ""
    parts: dict[str, str] = Field(default_factory=dict)
    art: str = "{base}_F{fig}"
    manual: bool = False
    case: str = "keep"


class FormatWritePayload(BaseModel):
    name: str
    client_codes: list[str] = Field(default_factory=list)
    kind: str = "book"
    rule: RulePayload = Field(default_factory=RulePayload)
    notes: Optional[str] = None
    source: str = "manual"
    active: bool = True


class PreviewPayload(BaseModel):
    rule: dict[str, Any] = Field(default_factory=dict)
    sample: dict[str, Any] = Field(default_factory=dict)


def _client_lookup_map(db: Session) -> dict[str, dict[str, Any]]:
    clients = db.query(Client).filter(Client.active_status == True).all()  # noqa: E712
    by_key: dict[str, dict[str, Any]] = {}
    for c in clients:
        code = (c.division or "").strip()
        if not code:
            continue
        by_key[access.client_code_key(code)] = {
            "id": c.id,
            "code": code,
            "company": c.company or c.name_company or code,
        }
    return by_key


def _serialize_format(fmt: FileNamingFormat, clients_by_key: dict[str, dict[str, Any]]) -> dict[str, Any]:
    codes = [str(c).strip() for c in (fmt.client_codes or []) if str(c).strip()]
    resolved_clients = []
    for code in codes:
        info = clients_by_key.get(access.client_code_key(code))
        resolved_clients.append({
            "code": code,
            "company": info["company"] if info else code,
        })
    return {
        "id": fmt.id,
        "name": fmt.name,
        "client_codes": codes,
        "clients": resolved_clients,
        "linked": bool(codes) if not fmt.is_general else True,
        "is_general": bool(fmt.is_general),
        "kind": fmt.kind,
        "rule": fmt.rule or {},
        "notes": fmt.notes or "",
        "source": fmt.source,
        "active": bool(fmt.active),
        "updated_by": fmt.updated_by,
        "created_at": fmt.created_at.isoformat() if fmt.created_at else None,
        "updated_at": fmt.updated_at.isoformat() if fmt.updated_at else None,
    }


def _clean_codes(codes: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in codes or []:
        c = str(raw).strip()
        k = access.client_code_key(c)
        if c and k not in seen:
            seen.add(k)
            out.append(c)
    return out


def _ensure_unique_client_codes(db: Session, codes: list[str], *, exclude_id: Optional[int] = None) -> None:
    if not codes:
        return
    wanted = {access.client_code_key(c): c for c in codes}
    others = db.query(FileNamingFormat).all()
    for fmt in others:
        if exclude_id is not None and fmt.id == exclude_id:
            continue
        if fmt.is_general:
            continue
        for existing in fmt.client_codes or []:
            ek = access.client_code_key(existing)
            if ek in wanted:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Client code {wanted[ek]!r} already belongs to format {fmt.name!r}.",
                )


def _validate_format_payload(payload: FormatWritePayload) -> tuple[str, dict[str, Any]]:
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Format name is required.")
    kind = (payload.kind or "book").strip().lower()
    if kind not in {"book", "journal"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Kind must be 'book' or 'journal'.")
    rule_dict = payload.rule.model_dump()
    errors = file_naming.validate_rule(rule_dict)
    if errors:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="; ".join(errors))
    return name, rule_dict


@router.get("")
def list_file_naming_formats(
    db: Session = Depends(database.get_db),
    _viewer=Depends(_require_settings_user),
):
    clients_by_key = _client_lookup_map(db)
    formats = (
        db.query(FileNamingFormat)
        .order_by(FileNamingFormat.is_general.desc(), FileNamingFormat.name.asc())
        .all()
    )
    assigned_keys: set[str] = set()
    for fmt in formats:
        if not fmt.is_general:
            for code in fmt.client_codes or []:
                assigned_keys.add(access.client_code_key(code))
    unlinked_clients = [
        info for key, info in sorted(clients_by_key.items(), key=lambda kv: kv[1]["code"].lower())
        if key not in assigned_keys
    ]
    return {
        "formats": [_serialize_format(fmt, clients_by_key) for fmt in formats],
        "unlinked_clients": unlinked_clients,
        "all_clients": sorted(clients_by_key.values(), key=lambda c: c["code"].lower()),
    }


@router.get("/for-project/{project_id}")
def get_format_for_project(
    project_id: int,
    db: Session = Depends(database.get_db),
    user=Depends(get_current_user_from_cookie),
):
    _require_user(user)
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    fmt = file_naming.get_format_for_project(db, project)
    if not fmt:
        return {"format": None}
    clients_by_key = _client_lookup_map(db)
    return {"format": _serialize_format(fmt, clients_by_key)}


@router.post("/preview")
def preview_file_naming_format(
    payload: PreviewPayload,
    _viewer=Depends(_require_settings_user),
):
    errors = file_naming.validate_rule(payload.rule)
    examples = file_naming.preview_examples(payload.rule, payload.sample)
    return {"valid": len(errors) == 0, "errors": errors, "examples": examples}


@router.post("/import")
async def import_file_naming_formats(
    file: UploadFile = FastAPIFile(...),
    apply: bool = Query(False),
    db: Session = Depends(database.get_db),
    viewer=Depends(_require_settings_user),
):
    content = await file.read()
    try:
        parsed = file_naming.parse_excel_import(content)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Could not read Excel workbook: {exc}")

    diff = file_naming.diff_excel_import(db, parsed)
    if apply:
        actor = getattr(viewer, "username", None) or "admin"
        for item in diff["new"]:
            db.add(
                FileNamingFormat(
                    name=item["name"],
                    client_codes=[],
                    is_general=item["name"].strip().lower() == "general",
                    kind="book",
                    rule=item["rule"],
                    notes=item.get("notes") or None,
                    source="Client-wise Details.xlsx",
                    active=True,
                    updated_by=actor,
                )
            )
        for item in diff["changed"]:
            rec = db.query(FileNamingFormat).filter(FileNamingFormat.id == item["id"]).first()
            if rec:
                rec.rule = item["rule"]
                rec.source = "Client-wise Details.xlsx"
                rec.updated_by = actor
        db.commit()
    return {"applied": apply, **diff}


@router.get("/export")
def export_file_naming_formats(
    db: Session = Depends(database.get_db),
    _viewer=Depends(_require_settings_user),
):
    formats = db.query(FileNamingFormat).all()
    xlsx_bytes = file_naming.build_excel_export(formats)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition("Client-wise Details.xlsx")},
    )


@router.get("/{format_id}")
def get_file_naming_format(
    format_id: int,
    db: Session = Depends(database.get_db),
    _viewer=Depends(_require_settings_user),
):
    fmt = db.query(FileNamingFormat).filter(FileNamingFormat.id == format_id).first()
    if not fmt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Format not found.")
    return _serialize_format(fmt, _client_lookup_map(db))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_file_naming_format(
    payload: FormatWritePayload,
    db: Session = Depends(database.get_db),
    viewer=Depends(_require_settings_user),
):
    name, rule_dict = _validate_format_payload(payload)
    if db.query(FileNamingFormat).filter(FileNamingFormat.name == name).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Format {name!r} already exists.")
    codes = _clean_codes(payload.client_codes)
    _ensure_unique_client_codes(db, codes)

    rec = FileNamingFormat(
        name=name,
        client_codes=codes,
        is_general=False,
        kind=payload.kind.strip().lower(),
        rule=rule_dict,
        notes=payload.notes,
        source=payload.source or "manual",
        active=payload.active,
        updated_by=getattr(viewer, "username", None),
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return _serialize_format(rec, _client_lookup_map(db))


@router.put("/{format_id}")
def update_file_naming_format(
    format_id: int,
    payload: FormatWritePayload,
    db: Session = Depends(database.get_db),
    viewer=Depends(_require_settings_user),
):
    fmt = db.query(FileNamingFormat).filter(FileNamingFormat.id == format_id).first()
    if not fmt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Format not found.")
    name, rule_dict = _validate_format_payload(payload)
    codes = _clean_codes(payload.client_codes)
    if fmt.is_general and codes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="General fallback format cannot be linked to specific clients.",
        )
    conflict_name = (
        db.query(FileNamingFormat)
        .filter(FileNamingFormat.name == name, FileNamingFormat.id != format_id)
        .first()
    )
    if conflict_name:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Format {name!r} already exists.")
    _ensure_unique_client_codes(db, codes, exclude_id=format_id)

    if not fmt.is_general:
        fmt.name = name
    fmt.client_codes = [] if fmt.is_general else codes
    fmt.kind = payload.kind.strip().lower()
    fmt.rule = rule_dict
    fmt.notes = payload.notes
    fmt.active = payload.active
    fmt.updated_by = getattr(viewer, "username", None)
    db.commit()
    db.refresh(fmt)
    return _serialize_format(fmt, _client_lookup_map(db))


@router.delete("/{format_id}")
def delete_file_naming_format(
    format_id: int,
    db: Session = Depends(database.get_db),
    _viewer=Depends(_require_settings_user),
):
    fmt = db.query(FileNamingFormat).filter(FileNamingFormat.id == format_id).first()
    if not fmt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Format not found.")
    if fmt.is_general:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The General fallback format cannot be deleted.",
        )
    db.delete(fmt)
    db.commit()
    return {"deleted": True, "id": format_id}


@router.post("/{format_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_file_naming_format(
    format_id: int,
    db: Session = Depends(database.get_db),
    viewer=Depends(_require_settings_user),
):
    fmt = db.query(FileNamingFormat).filter(FileNamingFormat.id == format_id).first()
    if not fmt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Format not found.")

    base_name = f"{fmt.name} (Copy)"
    candidate = base_name
    n = 2
    while db.query(FileNamingFormat).filter(FileNamingFormat.name == candidate).first():
        candidate = f"{fmt.name} (Copy {n})"
        n += 1

    dup = FileNamingFormat(
        name=candidate,
        client_codes=[],
        is_general=False,
        kind=fmt.kind,
        rule=dict(fmt.rule or {}),
        notes=fmt.notes,
        source="manual",
        active=True,
        updated_by=getattr(viewer, "username", None),
    )
    db.add(dup)
    db.commit()
    db.refresh(dup)
    return _serialize_format(dup, _client_lookup_map(db))
