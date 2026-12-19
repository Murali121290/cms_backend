"""Stage Management › Import stages from Excel: preview (nothing saved) then apply."""
from __future__ import annotations

import io
from typing import Any, Optional

from fastapi import APIRouter, Depends, File as FastAPIFile, Form, HTTPException, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import database
from app.domains.auth.rbac_config import has_permission
from app.domains.auth.security import get_current_user_from_cookie
from app.services import stage_import
from app.utils.downloads import content_disposition

router = APIRouter(prefix="/stages/import", tags=["Stage Import"])
MAX_BYTES = 5 * 1024 * 1024


def _require_settings_user(user=Depends(get_current_user_from_cookie)):
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    if not has_permission(user, "access_settings"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Settings access required.")
    return user


def _client(db: Session, code: str) -> str:
    if not code:
        return ""
    real = stage_import.client_code_canonical(db, code)
    if not real:
        raise HTTPException(status_code=422, detail=f"Client '{code}' does not exist.")
    return real


@router.post("/preview")
async def preview_import(
    file: UploadFile = FastAPIFile(...),
    prefix: str = Form("SPC-"),
    workflow_name: str = Form(""),
    client_code: str = Form(""),
    sheet: str = Form(""),
    db: Session = Depends(database.get_db),
    _user=Depends(_require_settings_user),
):
    content = await file.read()
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File is larger than 5 MB.")
    if not prefix.strip():
        raise HTTPException(status_code=422, detail="A stage name prefix is required (e.g. SPC-).")
    try:
        return stage_import.preview(db, file.filename or "", content, prefix=prefix.strip(),
                                    workflow_name=workflow_name.strip(), client_code=_client(db, client_code.strip()),
                                    sheet=sheet.strip())
    except stage_import.ImportError_ as e:
        raise HTTPException(status_code=422, detail=str(e))


class ApplyRow(BaseModel):
    sheet_name: str
    stage_name: Optional[str] = None
    action: str = "create"
    owner_username: Optional[str] = None
    rule: Optional[dict[str, Any]] = None
    roles: list[str] = Field(default_factory=list)
    in_workflow: bool = True
    stage_group: Optional[str] = None  # sheet's "Stage Group" (Stage Master group of a new stage; workflow override otherwise)


class ApplyPayload(BaseModel):
    prefix: str = "SPC-"
    workflow_name: str = ""
    client_code: str = ""
    replace_workflow: bool = False
    rows: list[ApplyRow]


@router.post("/apply")
def apply_import(payload: ApplyPayload, db: Session = Depends(database.get_db), _user=Depends(_require_settings_user)):
    data = payload.model_dump()
    data["client_code"] = _client(db, payload.client_code.strip())
    try:
        return stage_import.apply(db, data)
    except stage_import.ImportError_ as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/template")
def download_template(_user=Depends(_require_settings_user)):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Stage master"
    ws.append(["Stages", "Stage owners", "TAT for each stage"])
    for row in (["Job Initiation", "PM", "2 days"], ["Pre-editing", "Sangeetha", "125 pages/day"],
                ["Copyediting", "PM", "150 pages/week"], ["R2 EPR corrections to comp", "ilayaraja", "250 corrections in 2 days"],
                ["Indexing", "Uma Sangeetha", "40 pages/day + 1 day checking"], ["rPTR corrections by comp", "ilayaraja", "Same day"]):
        ws.append(row)
    ws.column_dimensions["A"].width = 36
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 34
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": content_disposition("stage_import_template.xlsx")})
