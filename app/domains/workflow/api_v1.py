from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, Field

class StatusPayload(BaseModel):
    active_status: bool

from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.orm import Session

from app.database import get_db
from app.domains.auth.security import get_current_user_from_cookie
from app.domains.workflow import access, crud, stage_service
from app.domains.workflow.access import require_admin_actor, require_workflow_actor
from app.domains.workflow.models import StageDetail, StageMaster
# Re-exported: api_v2 and older code import this from here.
from app.domains.workflow.stage_service import resolve_stage_owner_by_designation  # noqa: F401
from app.domains.workflow.schemas import (
    RolesMasterCreate, RolesMasterResponse, RolesMasterUpdate,
    StageMasterCreate, StageMasterResponse, StageMasterUpdate,
    ProcessingActionDefinition, ProcessingActionsMappingUpdate,
    StageDetailCreate, StageDetailResponse, StageDetailUpdate, BulkPlannedCreate,
    WorkflowCreate, WorkflowStageResponse, WorkflowUpdate,
    ChapterInfoCreate, ChapterInfoResponse, ChapterInfoUpdate
)

AVAILABLE_PROCESSING_ACTIONS = [
    {
        "key": "structuring",
        "label": "Structuring",
        "description": "Generate structured document tags, styling, and XML markers",
        "icon": "Layers"
    },
    {
        "key": "structuringQa",
        "label": "Run QA Report",
        "description": "Run automated style and structuring QA report",
        "icon": "ShieldCheck"
    },
    {
        "key": "referenceValidation",
        "label": "Reference Validation",
        "description": "Validate citations and references against CrossRef and PubMed APIs",
        "icon": "BookCheck"
    },
    {
        "key": "referenceReview",
        "label": "Reference Review",
        "description": "Review and edit bibliography references in the Reference Editor",
        "icon": "BookCheck"
    },
    {
        "key": "styleValidation",
        "label": "Style Validation & Match",
        "description": "Validate and match manuscript styling against publisher templates",
        "icon": "ShieldCheck"
    },
    {
        "key": "artValidation",
        "label": "Art Validation",
        "description": "Inspect and validate embedded figures, resolution, and color profiles",
        "icon": "Image"
    },
    {
        "key": "languageEdit",
        "label": "Language Edit",
        "description": "Linguistic copyediting for grammar, syntax, and phrasing",
        "icon": "Languages"
    },
    {
        "key": "technicalEdit",
        "label": "Technical Edit",
        "description": "Review mathematical notation, equations, and technical nomenclature",
        "icon": "Wrench"
    },
    {
        "key": "unifiedReview",
        "label": "Review Studio",
        "description": "Unified interactive editor with track changes, comments, and side-by-side view",
        "icon": "Layout"
    },
    {
        "key": "manuscriptAnalysis",
        "label": "Manuscript Analysis",
        "description": "Automated analysis of manuscript content, structural integrity, and word count",
        "icon": "FileOutput"
    },
    {
        "key": "permissionsCheck",
        "label": "Permissions Check",
        "description": "Audit and track third-party copyright, figures, and citation permissions",
        "icon": "ShieldCheck"
    },
    {
        "key": "aiCreditExtraction",
        "label": "AI Credit Extraction",
        "description": "Extract contributor credits, affiliations, and funding sources using AI",
        "icon": "Sparkles"
    },
    {
        "key": "biasScan",
        "label": "Bias Scan",
        "description": "Scan text for cultural, gender, accessibility, or inclusivity bias",
        "icon": "ScanLine"
    },
    {
        "key": "wordToXml",
        "label": "Word to XML",
        "description": "Convert Word DOCX manuscript directly into JATS or BITS XML",
        "icon": "FileCode"
    },
    {
        "key": "wordToIndesign",
        "label": "Word to InDesign",
        "description": "Typeset Word document into Adobe InDesign INDD/IDML layout",
        "icon": "Layers"
    },
    {
        "key": "xmlToIndesign",
        "label": "Generate InDesign (XML to INDD)",
        "description": "Flow structured XML content into an InDesign template layout",
        "icon": "Layers"
    },
    {
        "key": "indesignToXml",
        "label": "InDesign to XML",
        "description": "Extract structured XML from an InDesign document",
        "icon": "FileCode",
        "category": "Layout & Proofing"
    },
    {
        "key": "indesignToXhtml",
        "label": "InDesign to XHTML (Stage R1)",
        "description": "Export InDesign layout to editable XHTML proof for author review (stored strictly in Proof folder)",
        "icon": "FileCode",
        "category": "Layout & Proofing"
    },
    {
        "key": "xhtmlToIndesign",
        "label": "Apply XHTML to InDesign (Stage R2)",
        "description": "Apply reviewed XHTML corrections back into InDesign layout and regenerate proof",
        "icon": "Layers",
        "category": "Layout & Proofing"
    },
    {
        "key": "viewProof",
        "label": "View Proof",
        "description": "Inspect and view rendered page proof PDF",
        "icon": "Eye",
        "category": "Layout & Proofing"
    }
]

router = APIRouter(prefix="/api/v1", tags=["Workflow"])


# ── RolesMaster Endpoints ─────────────────────────────────────────────────────

@router.post("/roles-master", response_model=RolesMasterResponse, status_code=status.HTTP_201_CREATED)
def create_role(data: RolesMasterCreate, db: Session = Depends(get_db)):
    return crud.create_role(db, data)


@router.get("/roles-master", response_model=List[RolesMasterResponse])
def list_roles(skip: int = 0, limit: int = 500, db: Session = Depends(get_db)):
    return crud.get_roles(db, skip=skip, limit=limit)


@router.get("/roles-master/{role_id}", response_model=RolesMasterResponse)
def get_role(role_id: int, db: Session = Depends(get_db)):
    role = crud.get_role(db, role_id)
    if not role:
        raise HTTPException(status_code=404, detail="Role not found")
    return role


@router.put("/roles-master/{role_id}", response_model=RolesMasterResponse)
def update_role(role_id: int, data: RolesMasterUpdate, db: Session = Depends(get_db)):
    updated = crud.update_role(db, role_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Role not found")
    return updated


@router.delete("/roles-master/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(role_id: int, db: Session = Depends(get_db)):
    if not crud.delete_role(db, role_id):
        raise HTTPException(status_code=404, detail="Role not found")


# ── StageMaster Endpoints ─────────────────────────────────────────────────────

def _validate_stage_owner_username(db: Session, value: Optional[str]) -> None:
    """Stage owner (person): an active username, the "Project's PM" sentinel, or empty."""
    from app.domains.workflow.access import PROJECT_PM_OWNER
    if not value or value == PROJECT_PM_OWNER:
        return
    exists = db.query(User).filter(User.username == value, User.active_status == True).first()  # noqa: E712
    if not exists:
        raise HTTPException(status_code=422, detail=f"Stage owner '{value}' is not an active user.")


def _validate_stage_client_owners(db: Session, value: Optional[dict],
                                  current: Optional[dict] = None) -> dict[str, str]:
    """Owner by client {client_code: username}: every value an active username (not the "Project's PM"
    sentinel), every key an existing client code (clients.division, matched case-/space-insensitively and
    stored as the canonical code). Empty values were already dropped by the schema. 422 otherwise.
    Entries saved unchanged from `current` (the stored map) are kept as they are, so a later-deactivated
    owner does not block editing the rest of the stage."""
    from app.domains.clients.models import Client
    from app.domains.workflow.access import PROJECT_PM_OWNER, client_code_key
    if not value:
        return {}
    current = current if isinstance(current, dict) else {}
    canonical: dict[str, str] = {}
    for (division,) in db.query(Client.division).filter(Client.division.isnot(None)).all():
        key = client_code_key(division)
        if key and key not in canonical:
            canonical[key] = division.strip()
    out: dict[str, str] = {}
    for code, username in value.items():
        real = canonical.get(client_code_key(code))
        if current.get(code) == username and username != PROJECT_PM_OWNER:
            out[real or code] = username
            continue
        if username == PROJECT_PM_OWNER:
            raise HTTPException(status_code=422, detail=(
                f"\"Project's PM\" cannot be set per client ({code}); use the default stage owner for that."))
        if not real:
            raise HTTPException(status_code=422, detail=f"Client '{code}' does not exist.")
        exists = db.query(User).filter(User.username == username, User.active_status == True).first()  # noqa: E712
        if not exists:
            raise HTTPException(status_code=422, detail=f"Stage owner '{username}' for client '{real}' is not an active user.")
        out[real] = username
    return out


@router.post("/stages", response_model=StageMasterResponse, status_code=status.HTTP_201_CREATED)
def create_stage(data: StageMasterCreate, db: Session = Depends(get_db)):
    _validate_stage_owner_username(db, data.owner_username)
    data.client_owners = _validate_stage_client_owners(db, data.client_owners)
    return crud.create_stage(db, data)


@router.get("/stages", response_model=List[StageMasterResponse])
def list_stages(skip: int = 0, limit: int = 500, db: Session = Depends(get_db)):
    return crud.get_stages(db, skip=skip, limit=limit)


@router.get("/stages/processing-actions/definitions", response_model=List[ProcessingActionDefinition])
def get_processing_action_definitions():
    return AVAILABLE_PROCESSING_ACTIONS


@router.get("/stages/processing-actions/mapping")
def get_processing_actions_mapping(db: Session = Depends(get_db)):
    from sqlalchemy import select
    stages = list(db.execute(select(StageMaster).order_by(StageMaster.id)).scalars().all())
    mapping: dict[str, list[str]] = {a["key"]: [] for a in AVAILABLE_PROCESSING_ACTIONS}
    computed_stages = []
    for stage in stages:
        actions = list(stage.processing_actions or [])
        # Auto-include roundtrip actions if stage already has wordToIndesign
        if "wordToIndesign" in actions:
            if "indesignToXhtml" not in actions:
                actions.append("indesignToXhtml")
            if "xhtmlToIndesign" not in actions:
                actions.append("xhtmlToIndesign")
        for action in actions:
            if action in mapping:
                if stage.stage_name not in mapping[action]:
                    mapping[action].append(stage.stage_name)
            else:
                mapping[action] = [stage.stage_name]
        computed_stages.append({
            "id": stage.id,
            "stage_name": stage.stage_name,
            "active_status": stage.active_status,
            "processing_actions": actions
        })
    return {
        "definitions": AVAILABLE_PROCESSING_ACTIONS,
        "mapping": mapping,
        "stages": computed_stages
    }


@router.put("/stages/processing-actions/mapping")
def update_processing_actions_mapping(data: ProcessingActionsMappingUpdate, db: Session = Depends(get_db)):
    from sqlalchemy import select
    stages = list(db.execute(select(StageMaster)).scalars().all())
    
    # Invert mapping: for each stage name, compute list of action keys
    stage_actions_map: dict[str, list[str]] = {s.stage_name.lower(): [] for s in stages}
    for action_key, stage_names in data.mapping.items():
        for sname in stage_names:
            low = sname.strip().lower()
            if low in stage_actions_map:
                if action_key not in stage_actions_map[low]:
                    stage_actions_map[low].append(action_key)
            else:
                for real_stage in stages:
                    if real_stage.stage_name.lower() == low:
                        if action_key not in stage_actions_map[real_stage.stage_name.lower()]:
                            stage_actions_map[real_stage.stage_name.lower()].append(action_key)

    for stage in stages:
        stage.processing_actions = stage_actions_map.get(stage.stage_name.lower(), [])

    db.commit()
    for s in stages:
        db.refresh(s)

    mapping: dict[str, list[str]] = {a["key"]: [] for a in AVAILABLE_PROCESSING_ACTIONS}
    for stage in stages:
        for action in (stage.processing_actions or []):
            if action in mapping:
                mapping[action].append(stage.stage_name)
            else:
                mapping[action] = [stage.stage_name]

    return {
        "success": True,
        "message": "Processing actions mapping updated successfully",
        "definitions": AVAILABLE_PROCESSING_ACTIONS,
        "mapping": mapping,
        "stages": [{"id": s.id, "stage_name": s.stage_name, "active_status": s.active_status, "processing_actions": s.processing_actions} for s in stages]
    }


def resolve_stage(db: Session, identifier: str):
    from sqlalchemy import select
    if identifier.isdigit():
        return db.execute(select(StageMaster).where(StageMaster.id == int(identifier))).scalars().first()
    else:
        return db.execute(select(StageMaster).where(StageMaster.stage_name == identifier)).scalars().first()


@router.get("/stages/{stage_id_or_name}", response_model=StageMasterResponse)
def get_stage(stage_id_or_name: str, db: Session = Depends(get_db)):
    stage = resolve_stage(db, stage_id_or_name)
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")
    return stage


@router.put("/stages/{stage_id_or_name}", response_model=StageMasterResponse)
def update_stage(stage_id_or_name: str, data: StageMasterUpdate, db: Session = Depends(get_db)):
    stage = resolve_stage(db, stage_id_or_name)
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")
    if "owner_username" in data.model_fields_set and data.owner_username != stage.owner_username:
        _validate_stage_owner_username(db, data.owner_username)
    if "client_owners" in data.model_fields_set:
        data.client_owners = _validate_stage_client_owners(db, data.client_owners, stage.client_owners)
    updated =crud.update_stage(db, stage.id, data)
    return updated


@router.delete("/stages/{stage_id_or_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_stage(stage_id_or_name: str, db: Session = Depends(get_db)):
    stage = resolve_stage(db, stage_id_or_name)
    if not stage or not crud.delete_stage(db, stage.id):
        raise HTTPException(status_code=404, detail="Stage not found")


@router.patch("/stages/{stage_id_or_name}/status", response_model=StageMasterResponse)
def set_stage_status(stage_id_or_name: str, payload: StatusPayload, db: Session = Depends(get_db)):
    stage = resolve_stage(db, stage_id_or_name)
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found")
    stage.active_status = payload.active_status
    db.commit()
    db.refresh(stage)
    return stage


# ── StageDetail Endpoints ─────────────────────────────────────────────────────

def _ensure_stage_edit_rights(db: Session, user, stage_names) -> None:
    """Legacy v1 rule: anyone with the edit_assignee permission (team leads, managers, PMs, admins —
    the same check the UI already applied client-side), otherwise only managers of those stages."""
    from app.domains.auth.rbac_config import has_permission
    from app.domains.workflow.access import ensure_can_manage
    if has_permission(user, "edit_assignee"):
        return
    ensure_can_manage(db, user, stage_names)


@router.post("/stage-details", response_model=StageDetailResponse, status_code=status.HTTP_201_CREATED)
def create_stage_detail(data: StageDetailCreate, db: Session = Depends(get_db), actor=Depends(require_workflow_actor)):
    _ensure_stage_edit_rights(db, actor, [data.stage_name])
    return crud.create_stage_detail(db, data)


def _attach_link_ids(db: Session, rows: List[StageDetail], codes: set) -> None:
    """Add project_id / client_id / chapter_id (ChapterInfo.id) so report rows can link to the
    project and chapter folder pages. Additive: rows without a match keep None."""
    from app.domains.projects.models import Project
    from app.domains.workflow.models import ChapterInfo

    if not codes:
        return
    proj_ref = {
        code: (pid, cid)
        for pid, code, cid in db.query(Project.id, Project.project_code, Project.client_id).filter(
            Project.project_code.in_(codes), Project.is_deleted.isnot(True)
        ).all()
        if code
    }
    chapter_ids = {
        (proj, chap): ch_id
        for ch_id, proj, chap in db.query(ChapterInfo.id, ChapterInfo.project, ChapterInfo.chapters).filter(
            ChapterInfo.project.in_(codes)
        ).all()
    }
    for r in rows:
        pid, cid = proj_ref.get(r.project, (None, None))
        setattr(r, "project_id", pid)
        setattr(r, "client_id", cid)
        setattr(r, "chapter_id", chapter_ids.get((r.project, r.chapters)))


def _filter_stage_details_for_viewer(
    db: Session,
    viewer,
    skip: int = 0,
    limit: int = 500,
) -> List[StageDetail]:
    """Scope stage details cleanly by deleted status and logged-in user's customer_access."""
    from sqlalchemy import false, func, or_, select
    from app.domains.clients.models import Client
    from app.domains.projects.models import Project

    deleted_codes = {
        code for (code,) in db.query(Project.project_code).filter(Project.is_deleted == True).all() if code  # noqa: E712
    }

    is_admin_viewer = access._is_admin_role(viewer) or any(
        "admin" in (getattr(r, "name", "") or "").lower()
        for r in (getattr(viewer, "roles", None) or [])
    )

    stmt = select(StageDetail)
    if deleted_codes:
        stmt = stmt.where(~StageDetail.project.in_(deleted_codes))

    def _attach_titles(rows: List[StageDetail]) -> List[StageDetail]:
        codes = {r.project for r in rows if r.project}
        if not codes:
            return rows
        title_map = {
            pcode: ptitle
            for pcode, ptitle in db.query(Project.project_code, Project.project_title).filter(
                Project.project_code.in_(codes)
            ).all()
            if pcode and ptitle
        }
        for r in rows:
            setattr(r, "project_title", title_map.get(r.project))
        _attach_link_ids(db, rows, codes)
        return rows

    if is_admin_viewer:
        return _attach_titles(list(db.execute(stmt.offset(skip).limit(limit)).scalars().all()))

    allowed_raw = [
        c.strip()
        for c in (getattr(viewer, "customer_access", None) or [])
        if isinstance(c, str) and c.strip()
    ]
    if not allowed_raw:
        return []

    allowed_tokens = {c.lower() for c in allowed_raw}
    allowed_client_ids: set[int] = set()

    for client_row in db.query(Client.id, Client.company, Client.division, Client.name_company).all():
        cid, comp, div, name_comp = client_row
        row_tokens = {
            t.strip().lower()
            for t in (comp, div, name_comp)
            if isinstance(t, str) and t.strip()
        }
        if row_tokens & allowed_tokens:
            allowed_client_ids.add(cid)
            allowed_tokens.update(row_tokens)

    known_project_codes: set[str] = set()
    allowed_project_codes: set[str] = set()
    for proj_row in db.query(Project.project_code, Project.client_id, Project.client_name, Project.division_code).filter(
        Project.is_deleted != True  # noqa: E712
    ).all():
        pcode, cid, cname, dcode = proj_row
        if not pcode:
            continue
        known_project_codes.add(pcode)
        if cid in allowed_client_ids:
            allowed_project_codes.add(pcode)
            continue
        if any(isinstance(val, str) and val.strip().lower() in allowed_tokens for val in (cname, dcode)):
            allowed_project_codes.add(pcode)

    orphan_client_expr = func.lower(func.trim(func.coalesce(StageDetail.client, ""))).in_(allowed_tokens)
    if known_project_codes:
        orphan_filter = (~StageDetail.project.in_(known_project_codes)) & orphan_client_expr
    else:
        orphan_filter = orphan_client_expr

    if allowed_project_codes:
        stmt = stmt.where(or_(StageDetail.project.in_(allowed_project_codes), orphan_filter))
    else:
        stmt = stmt.where(orphan_filter if allowed_tokens else false())

    return _attach_titles(list(db.execute(stmt.offset(skip).limit(limit)).scalars().all()))


@router.get("/stage-details", response_model=List[StageDetailResponse])
def list_stage_details(
    skip: int = 0,
    limit: int = 500,
    db: Session = Depends(get_db),
    viewer=Depends(get_current_user_from_cookie),
):
    if viewer is None:
        return crud.get_stage_details(db, skip=skip, limit=limit)
    return _filter_stage_details_for_viewer(db, viewer, skip=skip, limit=limit)


@router.get("/stage-details/planning-email-preview")
def planning_email_preview(
    project: str,
    workflow: Optional[str] = None,
    reason: Optional[str] = None,
    kind: Optional[str] = None,
    chapters: Optional[str] = None,
    viewer=Depends(get_current_user_from_cookie),
):
    """Render a planning email without sending it (re-approve preview, Art upload confirmation).
    kind: launch | chapter_batch | art_batch | plan_updated (default: today's behaviour, Re-approved when a reason
    is given). chapters: comma-separated chapter labels for the batch kinds.
    Note: the body is built from the currently saved plan, not unsaved edits."""
    if viewer is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if kind:
        if kind not in PLAN_EMAIL_KINDS:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"kind must be one of {', '.join(PLAN_EMAIL_KINDS)}")
        result = send_plan_email(project, kind, chapters=[c for c in (chapters or "").split(",") if c.strip()],
                                 reason=reason, workflow_name=workflow, dry_run=True)
    else:
        result = _send_planning_approved_email(
            project_code=project,
            workflow_name=workflow,
            approval_type="Re-approved" if reason else "Approved",
            reason=reason,
            chapter_filter=(chapters or "").strip() if chapters and "," not in chapters else None,
            dry_run=True,
        )
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No planning email would be sent (not configured or disabled in Transition Notifications, or no recipients).",
        )
    if "error" in result:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=result["error"])
    return result


@router.get("/stage-details/{detail_id}", response_model=StageDetailResponse)
def get_stage_detail(detail_id: int, db: Session = Depends(get_db)):
    detail = crud.get_stage_detail(db, detail_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Stage detail not found")
    return detail


@router.put("/stage-details/{detail_id}", response_model=StageDetailResponse)
def update_stage_detail(detail_id: int, data: StageDetailUpdate, db: Session = Depends(get_db), actor=Depends(require_workflow_actor)):
    existing = crud.get_stage_detail(db, detail_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Stage detail not found")
    _ensure_stage_edit_rights(db, actor, {existing.stage_name, data.stage_name or existing.stage_name})
    updated = crud.update_stage_detail(db, detail_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Stage detail not found")
    return updated


@router.delete("/stage-details/{detail_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_stage_detail(detail_id: int, db: Session = Depends(get_db), actor=Depends(require_admin_actor)):
    if not crud.delete_stage_detail(db, detail_id):
        raise HTTPException(status_code=404, detail="Stage detail not found")


from app.domains.auth.security import get_current_user_from_cookie
from app.domains.auth.models import User


# ── stage / project event emails: shared helpers ───────────────────────────────

PLANNING_APPROVED_TEMPLATE_KEY = "Planning Approved"
PROJECT_CREATED_TEMPLATE_KEY = "Project Created"


def _event_template_config(db: Session, client_div: str, wf_name: Optional[str], key: str) -> Optional[dict]:
    """The event's entry in the client's Transition Notifications config (or the Default template) when it exists
    and is enabled; None otherwise (=> no email is sent)."""
    import logging
    from app.domains.workflow.transition_settings_api import _get_raw_config_for_client

    cfg, _, _ = _get_raw_config_for_client(db, client_div, workflow_name=wf_name)
    entry = cfg.get(key) if isinstance(cfg, dict) else None
    if not isinstance(entry, dict):
        logging.getLogger(__name__).info("'%s' is not configured in Transition Notifications for %s; no email sent.",
                                         key, client_div)
        return None
    if entry.get("enabled", True) is False:
        logging.getLogger(__name__).info("'%s' notification is disabled for %s.", key, client_div)
        return None
    return entry


def _ordered_workflow_rows(db: Session, wf_name: Optional[str]) -> list:
    """WorkflowMaster rows of a workflow in flow order (previous_stage -> next_stage), unlinked rows last."""
    from app.domains.workflow.models import WorkflowMaster

    out: list = []
    if not wf_name:
        return out
    raw = db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == wf_name).order_by(WorkflowMaster.id.asc()).all()
    if not raw:
        return out
    by_name = {w.stage_name: w for w in raw}
    seen: set = set()
    curr = next((w for w in raw if not (w.previous_stage or "").strip()), raw[0])
    while curr and curr.stage_name not in seen:
        out.append(curr)
        seen.add(curr.stage_name)
        curr = by_name.get(curr.next_stage) if curr.next_stage else None
    for w in raw:
        if w.stage_name not in seen:
            out.append(w)
            seen.add(w.stage_name)
    return out


def _workflow_stage_owner_emails(db: Session, wf_rows: list, project_code: Optional[str]) -> list[str]:
    """{workflow_stage_owners}: for each workflow stage in order, its owner email(s) then its group email, both
    from Stage Management (stage_service.stage_recipients). Deduplicated; never a whole role."""
    out: list[str] = []
    seen: set[str] = set()
    for w in wf_rows:
        owner_emails, group = stage_service.stage_recipients(db, w.stage_name, project_code)
        for em in [*owner_emails, group]:
            if em and "@" in em and em.lower() not in seen:
                seen.add(em.lower())
                out.append(em.strip())
    return out


def _project_pm_contacts(db: Session, project) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """(pm_email, pm_display_name, hybrid_pm_email) for a project."""
    from sqlalchemy import or_

    pm_email = pm_name = None
    pm_ident = project.project_manager
    if not pm_ident:
        sd_with_pm = db.query(StageDetail).filter(
            StageDetail.project == project.project_code,
            StageDetail.project_manager_name.isnot(None)
        ).first()
        if sd_with_pm:
            pm_ident = sd_with_pm.project_manager_name
    if pm_ident:
        pm_u = db.query(User).filter(or_(User.username == pm_ident, User.email == pm_ident)).first()
        if pm_u:
            if pm_u.email:
                pm_email = pm_u.email.strip()
            full_name = f"{pm_u.first_name or ''} {pm_u.last_name or ''}".strip()
            if full_name:
                pm_name = full_name
    if not pm_name:
        pm_name = pm_ident

    hybrid_pm_email = None
    hybrid_pm_ident = getattr(project, "hybrid_project_manager", None)
    if hybrid_pm_ident:
        h_u = db.query(User).filter(or_(User.username == hybrid_pm_ident, User.email == hybrid_pm_ident)).first()
        if h_u and h_u.email:
            hybrid_pm_email = h_u.email.strip()
    return pm_email, pm_name, hybrid_pm_email


def _resolve_event_recipients(configured_to: list, configured_cc: list, stage_owner_emails: list[str],
                              pm_email: Optional[str], hybrid_pm_email: Optional[str]) -> tuple[list[str], list[str]]:
    """TO / CC lists of an event email: expands {workflow_stage_owners} / {project_manager_email}, keeps literal
    addresses, dedupes (TO wins), and always CCs the PM + hybrid PM."""
    final_to: list[str] = []
    seen: set[str] = set()

    def _add(target: list[str], em: Optional[str]) -> None:
        if em and "@" in em and "{" not in em and em.strip().lower() not in seen:
            seen.add(em.strip().lower())
            target.append(em.strip())

    pm_emails = [pm_email, hybrid_pm_email]
    for item in configured_to:
        if item == "{workflow_stage_owners}":
            for em in stage_owner_emails:
                _add(final_to, em)
        elif item == "{project_manager_email}":
            for em in pm_emails:
                _add(final_to, em)
        else:
            _add(final_to, item)
    final_cc: list[str] = []
    for item in configured_cc:
        if item == "{project_manager_email}":
            for em in pm_emails:
                _add(final_cc, em)
        elif item == "{workflow_stage_owners}":
            for em in stage_owner_emails:
                _add(final_cc, em)
        else:
            _add(final_cc, item)
    for em in pm_emails:
        _add(final_cc, em)
    return final_to, final_cc


def _fmt_email_date(dt, default: Optional[str] = None):
    if not dt:
        return default
    if hasattr(dt, "strftime"):
        return dt.strftime("%d %b %Y")
    return str(dt)


def _fmt_composition(comp: Optional[str]) -> Optional[str]:
    if not comp:
        return None
    comp_clean = str(comp).strip()
    comp_map = {"low": "Level 1", "medium": "Level 2", "high": "Level 3",
                "level 1": "Level 1", "level 2": "Level 2", "level 3": "Level 3"}
    return comp_map.get(comp_clean.lower(), comp_clean)


def _build_project_info_tables(project, pm_name: Optional[str], extra_fields: Optional[list] = None) -> tuple[str, str]:
    """(html, text) Project Information table used by the planning-approved and project-created emails.
    Empty fields are left out."""
    import html
    from app.domains.chapters.service import count_book_chapters

    proj_fields_raw = [
        ("project_title", "Project Title", project.project_title),
        ("category", "Category", project.category),
        ("priority", "Priority", project.priority),
        ("copyediting_level", "Copyediting Level", project.copyediting_level),
        ("composition", "Composition", _fmt_composition(project.composition)),
        ("due_date", "Due Date", _fmt_email_date(project.due_date, default=None)),
        ("project_manager", "Project Manager", pm_name or project.project_manager),
        ("edition", "Edition", project.edition),
        ("color", "Color", project.color),
        ("trim_size", "Trim Size", project.trim_size),
        ("copyright_year", "Copyright Year", project.copyright_year),
        ("manuscript_pages", "Manuscript Pages", project.manuscript_pages),
        ("estimated_pages", "Estimated Pages", project.estimated_pages),
        ("chapter_count", "Chapter Count", count_book_chapters(project.chapters) if project.chapters else project.chapter_count),
        ("isbn_no", "ISBN No", project.isbn_no),
        ("billing_type", "Billing Type", project.billing_type),
        ("alt_text", "Alt Text", project.alt_text),
        ("accessibility", "Accessibility", project.accessibility),
        ("project_type", "Project Type", project.project_type),
    ]
    proj_fields_raw.extend(extra_fields or [])

    proj_fields = []
    for key, label, val in proj_fields_raw:
        if val is not None and str(val).strip() != "" and str(val).strip() != "—":
            proj_fields.append((key, label, str(val).strip()))

    proj_html_rows = "".join(
        f"""<tr>
                <td style="padding: 7px 12px; font-weight: 600; color: #4b5563; background-color: #f9fafb; border: 1px solid #e5e7eb; width: 30%; font-size: 13px;">{html.escape(label)}</td>
                <td style="padding: 7px 12px; color: #111827; border: 1px solid #e5e7eb; font-size: 13px;">{html.escape(val)}</td>
            </tr>"""
        for _, label, val in proj_fields
    )
    proj_info_html = f"""<table style="width: 100%; border-collapse: collapse; margin: 12px 0 20px 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;">{proj_html_rows}</table>"""
    proj_info_text = "\n".join(f"{label:22}: {val}" for _, label, val in proj_fields)
    return proj_info_html, proj_info_text


def _wrap_event_html(title: str, project_code: str, client_name: str, body_html_content: str, *,
                     color: Optional[str] = None, kicker: Optional[str] = None,
                     template_name: Optional[str] = None) -> str:
    """Event email page. With `color`: a coloured header (kicker + title) per plan email kind and a footer naming
    the Transition Notifications template."""
    import html
    if color:
        tpl_note = (f' · Template "{html.escape(template_name)}", editable in Settings › Transition Notifications'
                    if template_name else "")
        return f"""
        <!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"></head>
        <body style="margin: 0; padding: 20px; background-color: #eef1f4; font-family: 'Segoe UI', Arial, sans-serif; color: #1f2937; line-height: 1.5; font-size: 13px;">
            <div style="max-width: 760px; margin: 0 auto; background: #ffffff; border: 1px solid #e4e7eb; border-radius: 10px; overflow: hidden;">
                <div style="padding: 16px 20px; color: #ffffff; background: {html.escape(color)};">
                    <div style="font-size: 12px; opacity: .85;">{html.escape(kicker or '')}</div>
                    <div style="margin: 2px 0 0; font-size: 19px; font-weight: 700;">{html.escape(title)}</div>
                    <div style="font-size: 12px; opacity: .85;">Project Code: <strong>{html.escape(project_code or '')}</strong> | Client: <strong>{html.escape(client_name or '')}</strong></div>
                </div>
                <div style="padding: 18px 20px;">{body_html_content}</div>
                <div style="font-size: 11.5px; color: #6b7280; border-top: 1px solid #e5e7eb; padding: 10px 20px; background: #fafafa;">
                    Sent by S4C Ninja Inkflow{tpl_note}. This is an automated notification; please do not reply directly to this email.
                </div>
            </div>
        </body>
        </html>
        """
    return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8">
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; color: #1f2937; line-height: 1.5; }}
            </style>
        </head>
        <body style="margin: 0; padding: 20px; background-color: #f9fafb;">
            <div style="max-width: 800px; margin: 0 auto; background: #ffffff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
                <div style="border-bottom: 2px solid #4f46e5; padding-bottom: 12px; margin-bottom: 20px;">
                    <h2 style="margin: 0; color: #111827; font-size: 18px;">{html.escape(title)}</h2>
                    <p style="margin: 4px 0 0 0; color: #6b7280; font-size: 13px;">Project Code: <strong>{html.escape(project_code or '')}</strong> | Client: <strong>{html.escape(client_name or '')}</strong></p>
                </div>
                <div>{body_html_content}</div>
                <div style="margin-top: 28px; padding-top: 14px; border-top: 1px solid #e5e7eb; font-size: 11px; color: #9ca3af; text-align: center;">
                    This is an automated notification from S4C Ninja Inkflow CMS. Please do not reply directly to this email.
                </div>
            </div>
        </body>
        </html>
        """


def send_project_created_email(project_id: int, dry_run: bool = False):
    """"Project Created" email. Sent only when the "Project Created" entry exists in the client's Transition
    Notifications config (or the Default template) and is enabled. TO = {workflow_stage_owners} (owner + group
    email of every workflow stage, from Stage Management); CC = {project_manager_email} (PM + hybrid PM).
    Opens its own session, so it can run as a background task. dry_run returns the rendered email."""
    import html
    import logging
    import app.database as _app_db
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client
    from app.domains.notifications.email_service import send_email

    logger = logging.getLogger(__name__)
    db = _app_db.SessionLocal()
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            logger.warning("[send_project_created_email] Project id %s not found.", project_id)
            return None
        client_div = project.division_code or "default"
        client_obj = db.query(Client).filter(Client.id == project.client_id).first() if project.client_id else None
        client_name = project.client_name or (client_obj.company if client_obj else client_div)
        wf_name = project.workflow_name or ""

        tpl = _event_template_config(db, client_div, wf_name, PROJECT_CREATED_TEMPLATE_KEY)
        if tpl is None:
            return None

        owner_emails = _workflow_stage_owner_emails(db, _ordered_workflow_rows(db, wf_name), project.project_code)
        pm_email, pm_name, hybrid_pm_email = _project_pm_contacts(db, project)
        final_to, final_cc = _resolve_event_recipients(
            tpl.get("to") or ["{workflow_stage_owners}"], tpl.get("cc") or ["{project_manager_email}"],
            owner_emails, pm_email, hybrid_pm_email)
        if not final_to:
            logger.warning("[send_project_created_email] No recipients resolved for project %s.", project.project_code)
            return None

        proj_info_html, proj_info_text = _build_project_info_tables(project, pm_name)
        replacements = {
            "{client_name}": client_name or "",
            "{customer_name}": client_name or "",
            "{project_code}": project.project_code or "",
            "{project_title}": project.project_title or "",
            "{workflow_name}": wf_name or "",
            "{composition}": _fmt_composition(project.composition) or "Level 2",
            "{priority}": project.priority or "Normal",
            "{project_manager_email}": ", ".join(e for e in [pm_email, hybrid_pm_email] if e),
            "{project_manager_name}": pm_name or project.project_manager or "Project Manager",
            "{workflow_stage_owners}": ", ".join(final_to),
            "{chapter_table}": "",
            "{planning_schedule_table}": "",
        }
        from app.domains.workflow.transition_settings_api import PROJECT_CREATED_DEFAULT_ENTRY
        raw_subject = (tpl.get("subject") or "").strip() or PROJECT_CREATED_DEFAULT_ENTRY["subject"]
        raw_body = tpl.get("body") or PROJECT_CREATED_DEFAULT_ENTRY["body"]

        subj = raw_subject
        body_text = raw_body
        for k, v in replacements.items():
            subj = subj.replace(k, str(v))
            body_text = body_text.replace(k, str(v))
        subj = subj.replace("{project_info_table}", "")
        body_text = body_text.replace("{project_info_table}", proj_info_text)

        body_html_content = html.escape(raw_body).replace("\n", "<br>")
        for k, v in replacements.items():
            body_html_content = body_html_content.replace(k, html.escape(str(v)))
        body_html_content = body_html_content.replace("{project_info_table}", proj_info_html)
        html_body = _wrap_event_html("Project Created", project.project_code or "", client_name or "", body_html_content)

        result = {"to": final_to, "cc": final_cc, "subject": subj, "body_text": body_text, "html_body": html_body}
        if dry_run:
            return result
        logger.info("[send_project_created_email] Dispatching to: %s, cc: %s, subject: %s", final_to, final_cc, subj)
        send_email(to_email=", ".join(final_to), subject=subj, text_body=body_text, html_body=html_body,
                   cc_emails=final_cc or None)
        return result
    except Exception as e:
        logger.error("[send_project_created_email] Failed for project id %s: %s", project_id, e, exc_info=True)
        return {"error": str(e)} if dry_run else None
    finally:
        db.close()


def queue_project_created_email(background_tasks: Optional[BackgroundTasks], project_id: Optional[int]) -> None:
    """Send the "Project Created" email after the response (BackgroundTasks), or on a daemon thread when the
    caller has no BackgroundTasks. Never raises."""
    if not project_id:
        return
    try:
        if background_tasks is not None:
            background_tasks.add_task(send_project_created_email, project_id)
        else:
            import threading
            threading.Thread(target=send_project_created_email, args=(project_id,), daemon=True).start()
    except Exception as e:  # pragma: no cover - never block project creation on mail
        import logging
        logging.getLogger(__name__).warning("Could not queue project-created email for %s: %s", project_id, e)


# ── plan emails: Project launch · New chapter batch · New Art batch · Plan updated ─────────────────────────

PLAN_EMAIL_KINDS = ("launch", "chapter_batch", "art_batch", "plan_updated")

_PLAN_KIND_TEMPLATE = {
    "launch": "Project Launch",
    "chapter_batch": "Chapter Batch Planned",
    "art_batch": "Art Batch Planned",
    "plan_updated": "Plan Updated",
}
_PLAN_KIND_COLOR = {"launch": "#2f6f7e", "chapter_batch": "#1d4ed8", "art_batch": "#c2410c", "plan_updated": "#b45309"}
_TRACK_LABEL = {"manuscript": "Manuscript", "design": "Design", "art": "Art"}

_TH = "padding:6px 8px;border:1px solid #e5e7eb;background:#f3f4f6;text-align:left;font-size:12.5px;color:#374151;"
_TD = "padding:6px 8px;border:1px solid #e5e7eb;font-size:12.5px;color:#111827;"
_ROW_NEW = "#ecfdf5"
_ROW_CHANGED = "#fffbeb"
_H3 = ("font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:#374151;margin:18px 0 6px;"
       "border-bottom:1px solid #e5e7eb;padding-bottom:4px;")


def _plan_template_config(db: Session, client_div: str, wf_name: Optional[str], key: str) -> Optional[dict]:
    """Enabled entry of a plan email key (a stored key, else inherited from "Planning Approved"); None => no mail."""
    import logging
    from app.domains.workflow.transition_settings_api import _get_raw_config_for_client, plan_event_entry

    cfg, _, _ = _get_raw_config_for_client(db, client_div, workflow_name=wf_name)
    entry = plan_event_entry(cfg, key)
    if entry is None:
        logging.getLogger(__name__).info("'%s' is not configured in Transition Notifications for %s; no email sent.",
                                         key, client_div)
        return None
    if entry.get("enabled", True) is False:
        logging.getLogger(__name__).info("'%s' notification is disabled for %s.", key, client_div)
        return None
    return entry


def _workflow_exists(db: Session, wf_name: Optional[str]) -> bool:
    from app.domains.workflow.models import WorkflowMaster
    return bool(wf_name) and db.query(WorkflowMaster.id).filter(WorkflowMaster.workflow_name == wf_name).first() is not None


def plan_track_workflow(db: Session, project, track: str, main_wf: Optional[str] = None) -> Optional[str]:
    """Workflow of a project track: file_details.track_workflows[track]; else the manuscript / design track uses
    the project's main workflow and the Art track the workflow already used on existing Art chapters (only a
    workflow that exists). None when the track has no workflow."""
    from app.domains.workflow.models import ChapterInfo
    fd = getattr(project, "file_details", None) or {}
    tw = fd.get("track_workflows") if isinstance(fd, dict) else None
    wf = ((tw or {}).get(track) or "").strip() if isinstance(tw, dict) else ""
    if wf:
        return wf
    main = (main_wf or project.workflow_name or "").strip() or None
    if track != "art":
        return main
    rows = db.query(ChapterInfo).filter(ChapterInfo.project == project.project_code).order_by(ChapterInfo.id.asc()).all()
    for ci in rows:
        cand = (ci.workflow or "").strip()
        if stage_service.chapter_track(ci.chapters) == "art" and cand and _workflow_exists(db, cand):
            return cand
    sd = db.query(StageDetail).filter(StageDetail.project == project.project_code).all()
    for s in sd:
        cand = (s.workflow or "").strip()
        if stage_service.chapter_track(s.chapters) == "art" and cand and _workflow_exists(db, cand):
            return cand
    return None


def _html_table(headers: Optional[list], rows: list, row_bg: Optional[list] = None) -> str:
    """rows: lists of already-escaped HTML cells."""
    head = ""
    if headers:
        head = "<tr>" + "".join(f'<th style="{_TH}">{h}</th>' for h in headers) + "</tr>"
    body = []
    for i, r in enumerate(rows):
        bg = (row_bg[i] if row_bg and i < len(row_bg) else None)
        td = _TD + (f"background:{bg};" if bg else "")
        body.append("<tr>" + "".join(f'<td style="{td}">{c}</td>' for c in r) + "</tr>")
    return ('<table style="width:100%;border-collapse:collapse;margin:4px 0 12px 0;font-family:-apple-system,'
            'BlinkMacSystemFont,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;">' + head + "".join(body) + "</table>")


def _text_table(headers: list, rows: list) -> str:
    out = ["  " + " | ".join(headers)] if headers else []
    out += ["  " + " | ".join(str(c) for c in r) for r in rows]
    return "\n".join(out) if out else "  —"


def _chapter_display(label: Optional[str]) -> str:
    """Chapter number only: "Ch 03 - Art" -> "03", "Book 00 - Art" -> "Book", "01" -> "01"."""
    import re
    s = (label or "").strip()
    if stage_service.chapter_track(s) == "art":
        if s.lower().startswith("book"):
            return "Book"
        m = re.search(r"(\d+)", s)
        return m.group(1) if m else s
    return s


def _chapter_range(labels: list) -> str:
    shown = [_chapter_display(c) for c in sorted(labels or [], key=stage_service.chapter_sort_key)]
    if not shown:
        return "—"
    if all(x.isdigit() for x in shown):
        nums = [int(x) for x in shown]
        if len(nums) > 1 and nums == list(range(nums[0], nums[0] + len(nums))):
            return f"{shown[0]} – {shown[-1]}"
    return ", ".join(shown)


def _iso_to_dt(value):
    if not value:
        return None
    if hasattr(value, "strftime"):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def _render_event_body(raw_body: str, inline: dict, blocks: dict) -> tuple[str, str]:
    """(text, html) of a template body. A "## Heading" line is a section heading; a line holding only a block
    placeholder renders that block; other lines are text with inline placeholders substituted."""
    import html as _html
    text_lines: list[str] = []
    html_parts: list[str] = []

    def _sub(s: str, escape: bool) -> str:
        for k, v in inline.items():
            s = s.replace(k, _html.escape(str(v)) if escape else str(v))
        return s

    for line in (raw_body or "").replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("## "):
            heading = _sub(stripped[3:].strip(), False)
            html_parts.append(f'<h3 style="{_H3}">{_html.escape(heading)}</h3>')
            text_lines += ["", heading, "-" * len(heading)]
            continue
        if stripped in blocks:
            bh, bt = blocks[stripped]
            html_parts.append(bh)
            text_lines.append(bt)
            continue
        h = _sub(_html.escape(line), True).replace("&lt;br&gt;", "<br>")
        t = _sub(line, False)
        for k, (bh, bt) in blocks.items():
            h = h.replace(k, bh)
            t = t.replace(k, bt)
        html_parts.append(h + "<br>")
        text_lines.append(t)
    return "\n".join(text_lines), "".join(html_parts)


def send_plan_email(project_code: str, kind: str, *, chapters=None, reason: Optional[str] = None,
                    operator: Optional[str] = None, workflow_name: Optional[str] = None, dry_run: bool = False):
    """Planning email of one kind: "launch" | "chapter_batch" | "art_batch" | "plan_updated".

    Sent only when its Transition Notifications entry ("Project Launch", "Chapter Batch Planned", "Art Batch
    Planned", "Plan Updated"; else inherited from "Planning Approved") exists and is enabled.
    TO: launch / plan_updated -> owners + group emails of the project's main workflow stages; chapter_batch ->
    the manuscript workflow's stages only; art_batch -> the Art workflow's stages only. CC: PM + hybrid PM.
    Opens its own session (background-task safe). Read-only: batch numbers are recorded by the callers
    (stage_service.record_batch); a preview of an unrecorded batch shows the number it would get.
    dry_run returns the rendered email instead of sending it (None / {"error": ...} when nothing would be sent).
    """
    import html
    import logging
    import app.database as _app_db
    from collections import defaultdict
    from sqlalchemy import or_
    from app import models as _models
    from app.domains.projects.models import Project
    from app.domains.clients.models import Client
    from app.domains.workflow.models import ChapterInfo
    from app.domains.notifications.email_service import send_email
    from app.domains.workflow.transition_settings_api import PLAN_EVENT_DEFAULT_ENTRIES

    logger = logging.getLogger(__name__)
    if kind not in PLAN_EMAIL_KINDS:
        raise ValueError(f"Unknown plan email kind {kind!r}")
    if isinstance(chapters, str):
        chapters = [c for c in chapters.split(",")]
    chapters = [c.strip() for c in (chapters or []) if c and c.strip()]
    template_key = _PLAN_KIND_TEMPLATE[kind]

    db = _app_db.SessionLocal()
    try:
        project = db.query(Project).filter(or_(Project.project_code == project_code, Project.code == project_code)).first()
        if not project:
            logger.warning("[send_plan_email] Project '%s' not found.", project_code)
            return None
        code = project.project_code or project_code
        client_div = project.division_code or "default"
        client_obj = db.query(Client).filter(Client.id == project.client_id).first() if project.client_id else None
        client_name = project.client_name or (client_obj.company if client_obj else client_div)
        main_wf = (workflow_name or project.workflow_name or "").strip()

        tpl = _plan_template_config(db, client_div, main_wf, template_key)
        if tpl is None:
            return None

        fd = project.file_details if isinstance(project.file_details, dict) else {}
        skipped_cfg = fd.get("skipped_stages") or {}

        # ── recipients ──
        if kind == "chapter_batch":
            rcpt_wf = plan_track_workflow(db, project, "manuscript", main_wf)
        elif kind == "art_batch":
            rcpt_wf = plan_track_workflow(db, project, "art", main_wf)
            if not rcpt_wf:
                logger.warning("[send_plan_email] %s has no Art workflow; Art batch mail skipped.", code)
                return None
        else:
            rcpt_wf = main_wf
        owner_emails = _workflow_stage_owner_emails(db, _ordered_workflow_rows(db, rcpt_wf), code)
        pm_email, pm_name, hybrid_pm_email = _project_pm_contacts(db, project)
        final_to, final_cc = _resolve_event_recipients(
            tpl.get("to") or ["{workflow_stage_owners}"], tpl.get("cc") or ["{project_manager_email}"],
            owner_emails, pm_email, hybrid_pm_email)
        if not final_to:
            logger.warning("[send_plan_email] No recipients resolved for %s (%s).", code, kind)
            return None

        # ── plan rows ──
        all_sds = [s for s in db.query(StageDetail).filter(StageDetail.project == code)
                   .order_by(StageDetail.planned_start_date.asc(), StageDetail.id.asc()).all()
                   if stage_service.chapter_track(s.chapters) != "support"]
        track_of = lambda s: stage_service.chapter_track(s.chapters)  # noqa: E731

        batch_kind = {"chapter_batch": "chapter", "art_batch": "art"}.get(kind)
        batch_no, batches, this_batch = 0, [], None
        if batch_kind:
            track = stage_service._BATCH_TRACK[batch_kind]
            if not chapters:
                recorded = stage_service.project_batches(project, batch_kind)
                chapters = list(recorded[-1].get("chapters") or []) if recorded else \
                    sorted({s.chapters for s in all_sds if track_of(s) == track}, key=stage_service.chapter_sort_key)
            chapters = [c for c in chapters if stage_service.chapter_track(c) == track] or chapters
            batch_no, batches, this_batch = stage_service.plan_batches(db, project, batch_kind, chapters,
                                                                       created_by=operator)
        chapter_set = set(chapters)

        # ── shared helpers ──
        wf_cache: dict = {}

        def _track_stage_order(track: str) -> list[str]:
            wf = plan_track_workflow(db, project, track, main_wf) or main_wf
            if wf not in wf_cache:
                wf_cache[wf] = [w.stage_name for w in _ordered_workflow_rows(db, wf)]
            skipped = set(skipped_cfg.get(track) or []) if isinstance(skipped_cfg, dict) else set()
            return [s for s in wf_cache[wf] if s not in skipped]

        owner_cache: dict = {}

        def _owner(stage_name: str) -> str:
            if stage_name not in owner_cache:
                users = stage_service.stage_owner_users(db, stage_name, code)
                names = [" ".join(p for p in ((u.first_name or "").strip(), (u.last_name or "").strip()) if p) or u.username
                         for u in users]
                if not names:
                    _, group = stage_service.stage_recipients(db, stage_name, code)
                    names = [group] if group else []
                owner_cache[stage_name] = ", ".join(names) or "—"
            return owner_cache[stage_name]

        def _schedule(rows: list, track: str, changed: Optional[set] = None) -> tuple[str, str, list]:
            by_stage = defaultdict(list)
            for s in rows:
                by_stage[s.stage_name].append(s)
            order = [st for st in _track_stage_order(track) if st in by_stage]
            skipped = set(skipped_cfg.get(track) or []) if isinstance(skipped_cfg, dict) else set()
            extra = [st for st in by_stage if st not in order and st not in skipped]
            extra.sort(key=lambda st: min((r.planned_start_date for r in by_stage[st] if r.planned_start_date),
                                          default=datetime.max.replace(tzinfo=timezone.utc)).isoformat())
            html_rows, text_rows, bgs = [], [], []
            for st in order + extra:
                rs = by_stage[st]
                starts = [r.planned_start_date for r in rs if r.planned_start_date]
                dues = [r.planned_end_date for r in rs if r.planned_end_date]
                start = _fmt_email_date(min(starts) if starts else None, "—")
                due = _fmt_email_date(max(dues) if dues else None, "—")
                owner = _owner(st)
                html_rows.append([f"<b>{html.escape(st)}</b>", html.escape(start), html.escape(due), html.escape(owner)])
                text_rows.append([st, start, due, owner])
                bgs.append(_ROW_CHANGED if changed and st in changed else None)
            return (_html_table(["Stage", "Start", "Due", "Owner"], html_rows, bgs),
                    _text_table(["Stage", "Start", "Due", "Owner"], text_rows), dues_all(rows))

        def dues_all(rows):
            return [r.planned_end_date for r in rows if r.planned_end_date]

        def _full_schedule(rows: list, changed_by_track: Optional[dict] = None) -> tuple[str, str]:
            h_parts, t_parts = [], []
            for track in ("manuscript", "design", "art"):
                trs = [s for s in rows if track_of(s) == track]
                if not trs:
                    continue
                h, t, _ = _schedule(trs, track, (changed_by_track or {}).get(track))
                label = _TRACK_LABEL[track]
                h_parts.append(f'<div style="font-weight:700;margin:12px 0 4px;">{label}</div>{h}')
                t_parts.append(f"[{label}]\n{t}")
            if not h_parts:
                return "<p style='color:#6b7280;'>No schedule items found.</p>", "No schedule items found."
            return "".join(h_parts), "\n\n".join(t_parts)

        def _history_table(kind_: str) -> tuple[str, str, list]:
            of_kind = [b for b in batches if b.get("kind") == kind_]
            of_kind.sort(key=lambda b: int(b.get("no") or 0))
            word = "Batch" if kind_ == "chapter" else "Art batch"
            h_rows, t_rows, bgs = [], [], []
            for b in of_kind:
                is_this = this_batch is not None and int(b.get("no") or 0) == int(this_batch.get("no") or 0)
                name = f"{word} {b.get('no')}"
                added = _fmt_email_date(_iso_to_dt(b.get("created_at")), "—")
                rng = _chapter_range(b.get("chapters") or [])
                h_rows.append([f"<b>{html.escape(name)}</b> (this batch)" if is_this else html.escape(name),
                               html.escape(rng), html.escape(added)])
                t_rows.append([name + (" (this batch)" if is_this else ""), rng, added])
                bgs.append(_ROW_NEW if is_this else None)
            return (_html_table([word, "Chapters", "Added on"], h_rows, bgs),
                    _text_table([word, "Chapters", "Added on"], t_rows), of_kind)

        # project line (+ reason when given)
        pm_display = pm_name or project.project_manager or "—"
        line_h = (f'<p style="margin:0 0 6px"><b>{html.escape(code)}</b> · {html.escape(project.project_title or "")}<br>'
                  f'<span style="color:#6b7280">{html.escape(client_name or "")} · PM {html.escape(pm_display)}</span>')
        line_t = f"{code} · {project.project_title or ''}\n{client_name or ''} · PM {pm_display}"
        if reason and kind != "plan_updated":
            line_h += f'<br><span style="color:#92400e">Reason: {html.escape(reason)}</span>'
            line_t += f"\nReason: {reason}"
        line_h += "</p>"

        extra_fields = [("adjustment_reason", "Adjustment Reason", reason)] if reason else []
        proj_info_html, proj_info_text = _build_project_info_tables(project, pm_name, extra_fields)

        empty = ("", "")
        blocks: dict = {
            "{project_info_table}": (proj_info_html, proj_info_text),
            "{project_line}": (line_h, line_t),
            "{planning_schedule_table}": empty, "{track_summary}": empty, "{batch_chapters_table}": empty,
            "{batch_schedule_table}": empty, "{art_summary_table}": empty, "{batch_history_table}": empty,
            "{batch_totals}": empty, "{plan_changes_table}": empty,
        }
        batch_summary = ""
        header_kicker = header_title = ""
        approval_type = "Re-approved" if kind == "plan_updated" else "Approved"
        batch_label = (this_batch or {}).get("label") or ""

        if kind == "launch":
            sds = [s for s in all_sds if not chapter_set or s.chapters in chapter_set]
            blocks["{planning_schedule_table}"] = _full_schedule(sds)
            ms = sorted({s.chapters for s in sds if track_of(s) == "manuscript"}, key=stage_service.chapter_sort_key)
            art = sorted({s.chapters for s in sds if track_of(s) == "art"}, key=stage_service.chapter_sort_key)
            design = {s.chapters for s in sds if track_of(s) == "design"}
            chips_h, chips_t = [], []

            def _chip(text_, bg, fg):
                chips_h.append(f'<span style="display:inline-block;border-radius:99px;padding:2px 10px;margin:0 6px 4px 0;'
                               f'font-size:12px;font-weight:600;background:{bg};color:{fg}">{html.escape(text_)}</span>')
                chips_t.append(text_)

            def _batch_chip(kind_, chs, word):
                no, _, b = stage_service.plan_batches(db, project, kind_, chs)
                rng = _chapter_range(chs)
                if all(_chapter_display(c).isdigit() for c in chs):
                    rng = f"Chapters {rng}"
                return f"{word} {no or 1} · {rng}"

            if ms:
                _chip(_batch_chip("chapter", ms, "Batch"), "#e7f2f3", "#2f6f7e")
            if design:
                _chip(f"Design · {len(design)}", "#f3e8ff", "#7e22ce")
            if art:
                _chip(_batch_chip("art", art, "Art batch"), "#fff7ed", "#c2410c")
            dues = [s.planned_end_date for s in sds if s.planned_end_date]
            if dues:
                final = _fmt_email_date(project.due_date, None) or _fmt_email_date(max(dues))
                _chip(f"First due {_fmt_email_date(min(dues))} · Final {final}", "#f1f5f9", "#334155")
            blocks["{track_summary}"] = ("<div>" + "".join(chips_h) + "</div>", " · ".join(chips_t))
            header_kicker = "Project launch · Batch 1"
            header_title = f"{code} : {project.project_title or ''}"

        elif kind == "chapter_batch":
            sds = [s for s in all_sds if s.chapters in chapter_set and track_of(s) == "manuscript"]
            h, t, _ = _schedule(sds, "manuscript")
            blocks["{batch_schedule_table}"] = (h, t)
            infos = {ci.chapters: ci for ci in db.query(ChapterInfo).filter(
                ChapterInfo.project == code, ChapterInfo.chapters.in_(list(chapter_set) or [""])).all()}
            h_rows, t_rows = [], []
            for c in sorted(chapter_set, key=stage_service.chapter_sort_key):
                ci = infos.get(c)
                pages = str(ci.manuscript_pages) if ci is not None and ci.manuscript_pages is not None else "—"
                received = _fmt_email_date(ci.created_at, "—") if ci is not None else "—"
                h_rows.append([f"<b>{html.escape(_chapter_display(c))}</b>", html.escape(pages), html.escape(received)])
                t_rows.append([_chapter_display(c), pages, received])
            blocks["{batch_chapters_table}"] = (
                _html_table(["Chapter", "MS pages", "Received"], h_rows, [_ROW_NEW] * len(h_rows)),
                _text_table(["Chapter", "MS pages", "Received"], t_rows))
            hh, ht, of_kind = _history_table("chapter")
            blocks["{batch_history_table}"] = (hh, ht)
            total = len({c for b in of_kind for c in (b.get("chapters") or [])})
            n_b = len(of_kind)
            blocks["{batch_totals}"] = (
                f'<p style="margin-top:12px">Project now has <b>{total} chapter{"s" if total != 1 else ""}</b> in '
                f'<b>{n_b} batch{"es" if n_b != 1 else ""}</b>.</p>',
                f"Project now has {total} chapter{'s' if total != 1 else ''} in {n_b} batch{'es' if n_b != 1 else ''}.")
            n = len(chapter_set)
            batch_summary = f"{n} new chapter{'s' if n != 1 else ''}"
            header_kicker = f"New chapter batch · Batch {batch_no}" + (f" ({batch_label})" if batch_label else "")
            header_title = f"{code} · Batch {batch_no}: {batch_summary} planned"

        elif kind == "art_batch":
            sds = [s for s in all_sds if s.chapters in chapter_set and track_of(s) == "art"]
            h, t, _ = _schedule(sds, "art")
            blocks["{batch_schedule_table}"] = (h, t)
            all_infos = db.query(ChapterInfo).filter(ChapterInfo.project == code).all()
            by_label = {ci.chapters: ci for ci in all_infos}
            h_rows, t_rows = [], []
            figures_total_batch = 0
            for c in sorted(chapter_set, key=stage_service.chapter_sort_key):
                ci = by_label.get(c)
                files = db.query(_models.File).filter(_models.File.chapter_id == ci.id,
                                                      _models.File.category == "Art").all() if ci is not None else []
                figures_total_batch += len(files)
                exts: dict = defaultdict(int)
                for f in files:
                    exts[(f.filename or "").rsplit(".", 1)[-1].lower() if "." in (f.filename or "") else "other"] += 1
                fig = str(len(files)) + (" (" + " · ".join(f"{e} {n}" for e, n in sorted(exts.items())) + ")" if files else "")
                num = _chapter_display(c)
                linked = "—"
                if num.isdigit():
                    for cand in (f"{int(num):02d}", str(int(num))):
                        if cand in by_label:
                            linked = cand
                            break
                h_rows.append([f"<b>{html.escape(num)}</b>", html.escape(fig), html.escape(linked)])
                t_rows.append([num, fig, linked])
            blocks["{art_summary_table}"] = (
                _html_table(["Art chapter", "Figures", "For manuscript chapter"], h_rows, [_ROW_NEW] * len(h_rows)),
                _text_table(["Art chapter", "Figures", "For manuscript chapter"], t_rows))
            hh, ht, of_kind = _history_table("art")
            blocks["{batch_history_table}"] = (hh, ht)
            art_total = len({c for b in of_kind for c in (b.get("chapters") or [])})
            n_b = len(of_kind)
            fig_total = db.query(_models.File).filter(_models.File.project_id == project.id,
                                                      _models.File.category == "Art").count()
            blocks["{batch_totals}"] = (
                f'<p style="margin-top:12px">Art chapters now <b>{art_total}</b> in <b>{n_b} Art batch'
                f'{"es" if n_b != 1 else ""}</b> · {fig_total} figures in total.</p>',
                f"Art chapters now {art_total} in {n_b} Art batch{'es' if n_b != 1 else ''} · {fig_total} figures in total.")
            n = len(chapter_set)
            batch_summary = f"{n} chapter{'s' if n != 1 else ''}, {figures_total_batch} figure{'s' if figures_total_batch != 1 else ''}"
            header_kicker = f"New Art batch · Art batch {batch_no}" + (f" ({batch_label})" if batch_label else "")
            header_title = f"{code} · Art batch {batch_no}: Art for {n} chapter{'s' if n != 1 else ''} planned"

        else:  # plan_updated
            sds = [s for s in all_sds if not chapter_set or s.chapters in chapter_set]
            changes = plan_due_changes(sds)
            changed_by_track: dict = defaultdict(set)
            h_rows, t_rows = [], []
            for (track, st), (old, new) in changes.items():
                changed_by_track[track].add(st)
                old_s, new_s = _fmt_email_date(old, "—"), _fmt_email_date(new, "—")
                h_rows.append([_TRACK_LABEL.get(track, track), f"<b>{html.escape(st)}</b>",
                               f'<span style="color:#9ca3af;text-decoration:line-through">{html.escape(old_s)}</span>'
                               f" → <b>{html.escape(new_s)}</b>"])
                t_rows.append([_TRACK_LABEL.get(track, track), st, f"{old_s} -> {new_s}"])
            if h_rows:
                blocks["{plan_changes_table}"] = (_html_table(["Track", "Stage", "Due"], h_rows, [_ROW_CHANGED] * len(h_rows)),
                                                  _text_table(["Track", "Stage", "Due"], t_rows))
            else:
                blocks["{plan_changes_table}"] = ('<p style="color:#6b7280">No due dates changed.</p>', "No due dates changed.")
            blocks["{planning_schedule_table}"] = _full_schedule(sds, changed_by_track)
            header_kicker = "Plan updated"
            header_title = f"{code} : planning re-approved"

        inline = {
            "{client_name}": client_name or "",
            "{customer_name}": client_name or "",
            "{project_code}": code,
            "{project_title}": project.project_title or "",
            "{workflow_name}": rcpt_wf or main_wf or "",
            "{composition}": _fmt_composition(project.composition) or "Level 2",
            "{priority}": project.priority or "Normal",
            "{approval_type}": approval_type,
            "{planning_status_label}": "Project Planning Re-approved" if kind == "plan_updated" else "Project launch",
            "{adjustment_reason}": reason or "—",
            "{project_manager_email}": ", ".join(e for e in [pm_email, hybrid_pm_email] if e),
            "{project_manager_name}": pm_name or project.project_manager or "Project Manager",
            "{workflow_stage_owners}": ", ".join(final_to),
            "{chapter_table}": "",
            "{batch_no}": str(batch_no or ""),
            "{batch_label}": batch_label,
            "{batch_summary}": batch_summary,
            "{chapter_count}": str(len(chapter_set)),
        }
        defaults = PLAN_EVENT_DEFAULT_ENTRIES[template_key]
        raw_subject = (tpl.get("subject") or "").strip() or defaults["subject"]
        raw_body = tpl.get("body") or defaults["body"]

        subj = raw_subject
        for k, v in inline.items():
            subj = subj.replace(k, str(v))
        for k in blocks:
            subj = subj.replace(k, "")
        body_text, body_html = _render_event_body(raw_body, inline, blocks)
        html_body = _wrap_event_html(header_title, code, client_name or "", body_html,
                                     color=_PLAN_KIND_COLOR[kind], kicker=header_kicker, template_name=template_key)

        result = {"kind": kind, "template_key": template_key, "batch_no": batch_no or None,
                  "to": list(final_to), "cc": list(final_cc), "subject": subj,
                  "body_text": body_text, "html_body": html_body}
        if dry_run:
            return result
        logger.info("[send_plan_email] %s to: %s, cc: %s, subject: %s", kind, final_to, final_cc, subj)
        send_email(to_email=", ".join(final_to), subject=subj, text_body=body_text, html_body=html_body,
                   cc_emails=final_cc or None)
        return result
    except Exception as e:
        logger.error("[send_plan_email] Failed (%s, %s): %s", project_code, kind, e, exc_info=True)
        return {"error": str(e)} if dry_run else None
    finally:
        db.close()


def plan_due_changes(sds: list) -> dict:
    """{(track, stage): (old_due, new_due)} from StageDetail.history: date-change entries (before/after with
    planned_end_date) of the latest adjustment (within 10 minutes of the newest one), due date actually moved.
    Per stage: the latest old / new due across chapters."""
    from datetime import timedelta as _td

    def _entries(s):
        return [h for h in (s.history or []) if isinstance(h, dict) and isinstance(h.get("before"), dict)
                and isinstance(h.get("after"), dict) and "planned_end_date" in h["after"]]

    newest = None
    for s in sds:
        for h in _entries(s):
            ts = _iso_to_dt(h.get("changed_at"))
            if ts is not None and ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts is not None and (newest is None or ts > newest):
                newest = ts
    out: dict = {}
    if newest is None:
        return out
    for s in sds:
        hits = []
        for h in _entries(s):
            ts = _iso_to_dt(h.get("changed_at"))
            if ts is not None and ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts is not None and newest - ts <= _td(minutes=10):
                hits.append(h)
        if not hits:
            continue
        h = hits[-1]
        b = (h["before"].get("planned_end_date") or "").split("T")[0]
        a = (h["after"].get("planned_end_date") or "").split("T")[0]
        if not a or b == a:
            continue
        key = (stage_service.chapter_track(s.chapters), s.stage_name)
        old_d, new_d = _iso_to_dt(b) if b else None, _iso_to_dt(a)
        prev = out.get(key)
        if prev:
            old_d = max([d for d in (prev[0], old_d) if d is not None], default=None)
            new_d = max([d for d in (prev[1], new_d) if d is not None], default=None)
        out[key] = (old_d, new_d)
    return out


def plan_email_draft(project_code: str, kind: str, *, chapters=None, reason: Optional[str] = None,
                     operator: Optional[str] = None, workflow_name: Optional[str] = None) -> Optional[dict]:
    """Draft of a plan email for the "approve & send" popup (nothing is sent): {kind, project_code, chapters,
    reason, subject, to, cc, html}; None when the template is disabled / missing or there are no recipients.
    Looks send_plan_email up at call time so tests can patch it."""
    import app.domains.workflow.api_v1 as _self
    chs = [c.strip() for c in (chapters or []) if c and c.strip()]
    res = _self.send_plan_email(project_code, kind, chapters=chs or None, reason=reason, operator=operator,
                                workflow_name=workflow_name, dry_run=True)
    if not res or "error" in res:
        return None
    return {"kind": kind, "project_code": project_code, "chapters": chs, "reason": reason or None,
            "subject": res["subject"], "to": res["to"], "cc": res["cc"], "html": res["html_body"]}


def plan_email_drafts(project_code: str, kinds: list, *, reason: Optional[str] = None, operator: Optional[str] = None,
                      workflow_name: Optional[str] = None) -> list[dict]:
    """Drafts for [(kind, chapters), ...]; never raises."""
    import logging
    out: list[dict] = []
    for kind, chs in kinds:
        try:
            d = plan_email_draft(project_code, kind, chapters=chs, reason=reason, operator=operator,
                                 workflow_name=workflow_name)
        except Exception as e:  # pragma: no cover
            logging.getLogger(__name__).warning("Plan email draft failed (%s, %s): %s", project_code, kind, e)
            d = None
        if d:
            out.append(d)
    return out


def _send_planning_approved_email(
    project_code: str,
    workflow_name: Optional[str] = None,
    approval_type: str = "Approved",
    reason: Optional[str] = None,
    operator: Optional[str] = None,
    chapter_filter: Optional[str] = None,
    dry_run: bool = False,
):
    """Legacy entry point, kept for old callers and the preview: maps to send_plan_email.
    chapter_filter -> chapter_batch (art_batch for an Art chapter); Re-approved -> plan_updated; else launch."""
    if chapter_filter:
        kind = "art_batch" if stage_service.chapter_track(chapter_filter) == "art" else "chapter_batch"
    elif approval_type == "Re-approved":
        kind = "plan_updated"
    else:
        kind = "launch"
    return send_plan_email(project_code, kind, chapters=[chapter_filter] if chapter_filter else None,
                           reason=reason, operator=operator, workflow_name=workflow_name, dry_run=dry_run)


class PlanEmailSendPayload(BaseModel):
    project_code: str
    kind: str
    chapters: Optional[List[str]] = None
    reason: Optional[str] = None
    subject: Optional[str] = None
    to: Optional[List[str]] = None
    cc: Optional[List[str]] = None


@router.post("/stage-details/plan-email/send")
def send_plan_email_approved(payload: PlanEmailSendPayload, viewer=Depends(get_current_user_from_cookie)):
    """Send a plan email the user approved in the draft popup. Rebuilds the same mail (same kind / chapters, so
    the same batch number), applies optional subject / To / CC overrides and sends it."""
    import logging
    from app.domains.notifications.email_service import send_email

    if viewer is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if payload.kind not in PLAN_EMAIL_KINDS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"kind must be one of {', '.join(PLAN_EMAIL_KINDS)}")
    operator = " ".join(p for p in ((viewer.first_name or "").strip(), (viewer.last_name or "").strip()) if p)         or viewer.username
    chs = [c.strip() for c in (payload.chapters or []) if c and c.strip()]
    res = send_plan_email(payload.project_code, payload.kind, chapters=chs or None, reason=payload.reason,
                          operator=operator, dry_run=True)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="No email to send (disabled in Transition Notifications, or no recipients).")
    if "error" in res:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=res["error"])

    def _clean(lst):
        out, seen = [], set()
        for em in lst or []:
            em = (em or "").strip()
            if em and "@" in em and em.lower() not in seen:
                seen.add(em.lower())
                out.append(em)
        return out

    subject = (payload.subject or "").strip() or res["subject"]
    to = _clean(payload.to) if payload.to is not None else res["to"]
    cc = _clean(payload.cc) if payload.cc is not None else res["cc"]
    if not to:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one To address is required.")
    cc = [c for c in cc if c.lower() not in {t.lower() for t in to}]
    logging.getLogger(__name__).info("[plan-email/send] %s %s by %s to %s cc %s", payload.project_code,
                                     payload.kind, viewer.username, to, cc)
    send_email(to_email=", ".join(to), subject=subject, text_body=res["body_text"], html_body=res["html_body"],
               cc_emails=cc or None)
    return {"sent": True, "subject": subject, "to": to, "cc": cc}


@router.post("/stage-details/plan")
def create_planning_rows(
    payload: BulkPlannedCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_from_cookie),
):
    from sqlalchemy import select, or_
    from sqlalchemy.orm.attributes import flag_modified
    from datetime import datetime, timezone
    from app.domains.projects.models import Project

    def _format_user_full_name(u) -> Optional[str]:
        if not u:
            return None
        fn = (getattr(u, "first_name", None) or "").strip()
        ln = (getattr(u, "last_name", None) or "").strip()
        if fn and ln:
            if fn.endswith(f" {ln}") or fn.endswith(ln):
                return fn
            return f"{fn} {ln}"
        return fn or ln or getattr(u, "username", None)

    operator = None
    if payload.changed_by:
        matched = db.query(User).filter(
            or_(
                User.username == payload.changed_by,
                User.email == payload.changed_by,
            )
        ).first()
        if matched:
            operator = _format_user_full_name(matched)
        else:
            operator = payload.changed_by

    if not operator and current_user:
        operator = _format_user_full_name(current_user)

    if not operator and payload.project_manager_name:
        matched_pm = db.query(User).filter(
            or_(
                User.username == payload.project_manager_name,
                User.email == payload.project_manager_name,
            )
        ).first()
        if matched_pm:
            operator = _format_user_full_name(matched_pm)
        else:
            operator = payload.project_manager_name

    if not operator:
        operator = "System"

    # Validate against project due date
    project = db.query(Project).filter(
        or_(Project.project_code == payload.project, Project.code == payload.project)
    ).first()

    if project and project.due_date:
        due_str = str(project.due_date)
        for item in payload.items:
            if item.planned_end_date:
                end_str = str(item.planned_end_date).split("T")[0]
                if end_str > due_str:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Planned date {end_str} for {item.chapters} - {item.stage_name} cannot be above the project due date {due_str}.",
                    )

    # Change detection (plan emails): chapters that had plan rows before this save.
    before_chapters = {
        (r[0] or "").strip()
        for r in db.query(StageDetail.chapters).filter(StageDetail.project == payload.project).distinct().all()
        if r[0] and stage_service.chapter_track(r[0]) != "support"
    }
    any_existing_changed = False

    details = []
    for item in payload.items:
        if (item.chapters or "").strip().lower() == "ce support":
            continue
        existing = db.execute(
            select(StageDetail).where(
                StageDetail.project == payload.project,
                StageDetail.chapters == item.chapters,
                StageDetail.stage_name == item.stage_name,
            )
        ).scalars().first()

        if existing:
            if existing.stage_status == "Completed":
                details.append(existing)
                continue

            old_start = existing.planned_start_date.isoformat() if existing.planned_start_date else None
            old_due = existing.planned_end_date.isoformat() if existing.planned_end_date else None
            old_sla = existing.sla

            new_start = item.planned_start_date.isoformat() if item.planned_start_date else None
            new_due = item.planned_end_date.isoformat() if item.planned_end_date else None
            new_sla = item.sla

            # Check if dates or SLA actually changed
            dates_changed = (
                (old_start and new_start and old_start.split("T")[0] != new_start.split("T")[0]) or
                (bool(old_start) != bool(new_start)) or
                (old_due and new_due and old_due.split("T")[0] != new_due.split("T")[0]) or
                (bool(old_due) != bool(new_due)) or
                (old_sla != new_sla)
            )

            if dates_changed:
                any_existing_changed = True
                history_list = list(existing.history or [])
                history_entry = {
                    "reason": payload.reason or "Planning adjustment",
                    "changed_at": datetime.now(timezone.utc).isoformat(),
                    "changed_by": operator,
                    "before": {
                        "planned_start_date": old_start,
                        "planned_end_date": old_due,
                        "sla": old_sla,
                    },
                    "after": {
                        "planned_start_date": new_start,
                        "planned_end_date": new_due,
                        "sla": new_sla,
                    }
                }
                history_list.append(history_entry)
                existing.history = history_list
                flag_modified(existing, "history")

            existing.workflow = item.workflow if item.workflow else payload.workflow
            existing.complexity_level = payload.complexity_level
            existing.project_manager_name = payload.project_manager_name
            existing.planned_start_date = item.planned_start_date
            existing.planned_end_date = item.planned_end_date
            existing.sla = item.sla
            details.append(existing)
        else:
            db_detail = StageDetail(
                client=payload.client,
                project=payload.project,
                workflow=item.workflow if item.workflow else payload.workflow,
                complexity_level=payload.complexity_level,
                project_manager_name=payload.project_manager_name,
                chapters=item.chapters,
                stage_name=item.stage_name,
                planned_start_date=item.planned_start_date,
                planned_end_date=item.planned_end_date,
                sla=item.sla,
                stage_status="In-progress",
            )
            db.add(db_detail)
            details.append(db_detail)
    db.commit()
    for d in details:
        db.refresh(d)

    # Plan emails (skipped for silent date saves; batches are recorded either way):
    #   no plan rows before -> "launch" (Batch 1 / Art batch 1 recorded)
    #   new manuscript chapters -> "chapter_batch" (only those chapters), new Art chapters -> "art_batch"
    #   date changes on existing chapters, a re-approval reason, or nothing else -> "plan_updated"
    # At most one mail per kind per save.
    saved_chapters = []
    for d in details:
        c = (d.chapters or "").strip()
        if c and c not in saved_chapters:
            saved_chapters.append(c)
    new_chapters = [c for c in saved_chapters if c not in before_chapters]
    new_ms = [c for c in new_chapters if stage_service.chapter_track(c) == "manuscript"]
    new_art = [c for c in new_chapters if stage_service.chapter_track(c) == "art"]
    kinds: list[tuple[str, list]] = []
    if project is not None:
        try:
            if not before_chapters:
                stage_service.record_launch_batches(db, project, created_by=operator)
                kinds.append(("launch", []))
            else:
                if new_ms:
                    stage_service.record_batch(db, project, "chapter", new_ms, created_by=operator)
                    kinds.append(("chapter_batch", new_ms))
                if new_art:
                    stage_service.record_batch(db, project, "art", new_art, created_by=operator)
                    kinds.append(("art_batch", new_art))
                if any_existing_changed or payload.reason or not kinds:
                    kinds.append(("plan_updated", []))
            db.commit()
        except Exception as e:  # never fail the plan save on batch bookkeeping
            import logging
            db.rollback()
            logging.getLogger(__name__).warning("Recording plan batches failed for %s: %s", payload.project, e)
    # Nothing is sent here: the user approves each draft (POST /stage-details/plan-email/send).
    email_drafts = plan_email_drafts(payload.project, kinds, reason=payload.reason, operator=operator,
                                     workflow_name=payload.workflow or None) if payload.notify else []

    return {"items": [StageDetailResponse.model_validate(d).model_dump(mode="json") for d in details],
            "email_drafts": email_drafts}


@router.get("/stage-details/project/{project}", response_model=List[StageDetailResponse])
def get_stage_details_by_project(project: str, db: Session = Depends(get_db)):
    from sqlalchemy import select
    return list(db.execute(select(StageDetail).where(StageDetail.project == project)).scalars().all())


@router.get("/stage-details/project/{project}/chapter/{chapters}", response_model=List[StageDetailResponse])
def get_stage_details_by_chapter(project: str, chapters: str, db: Session = Depends(get_db)):
    from sqlalchemy import select
    return list(db.execute(select(StageDetail).where(StageDetail.project == project, StageDetail.chapters == chapters)).scalars().all())


class AssignPayload(BaseModel):
    assignee_name: Optional[str]
    dt: Optional[str] = None


@router.post("/stage-details/project/{project}/chapter/{chapters}/stage/{stage_name}/assign", response_model=Optional[StageDetailResponse])
def assign_stage(project: str, chapters: str, stage_name: str, payload: AssignPayload,
                 db: Session = Depends(get_db), actor=Depends(require_workflow_actor)):
    _ensure_stage_edit_rights(db, actor, [stage_name])
    return stage_service.assign_stage(db, project=project, chapters=chapters, stage_name=stage_name,
                                      assignee=payload.assignee_name, dt=payload.dt, actor=actor.username)


class AssignmentTarget(BaseModel):
    project: str
    chapters: str
    stage_name: str


class BulkAssignPayload(BaseModel):
    assignee_name: Optional[str]
    targets: List[AssignmentTarget] = Field(max_length=stage_service.MAX_BULK_TARGETS)
    dt: Optional[str] = None


@router.post("/stage-details/bulk-assign", response_model=List[StageDetailResponse])
def bulk_assign_stages(payload: BulkAssignPayload, db: Session = Depends(get_db), actor=Depends(require_workflow_actor)):
    _ensure_stage_edit_rights(db, actor, {t.stage_name for t in payload.targets})
    targets = [stage_service.AssignTarget(t.project, t.chapters, t.stage_name) for t in payload.targets]
    return stage_service.bulk_assign(db, targets=targets, assignee=payload.assignee_name, dt=payload.dt, actor=actor.username)


class TransitionPayload(BaseModel):
    from_stage: str
    to_stage: str
    dt: Optional[str] = None


@router.post("/stage-details/project/{project}/chapter/{chapters}/stage-transition", response_model=Optional[StageDetailResponse])
def stage_transition(project: str, chapters: str, payload: TransitionPayload,
                     db: Session = Depends(get_db), actor=Depends(require_workflow_actor)):
    from app.domains.auth.rbac_config import has_permission
    from app.domains.workflow.access import can_manage_stage
    if not has_permission(actor, "edit_assignee") and not can_manage_stage(db, actor, payload.from_stage):
        # The person working on the chapter may still "proceed" it to the next stage (Chapter detail page).
        current = stage_service.get_detail(db, project, chapters, payload.from_stage)
        if not current or current.assignee_name != actor.username:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail=f"You can't move chapters out of {payload.from_stage}.")
    return stage_service.transition_stage(db, project=project, chapters=chapters, from_stage=payload.from_stage,
                                          to_stage=payload.to_stage, dt=payload.dt, actor=actor.username, strict=True)


class ShiftDatesPayload(BaseModel):
    chapters: str
    stage_names: List[str]
    days: int = Field(ge=-stage_service.MAX_SHIFT_DAYS, le=stage_service.MAX_SHIFT_DAYS)


@router.post("/stage-details/project/{project}/shift-planned-dates")
def shift_planned_dates(project: str, payload: ShiftDatesPayload, db: Session = Depends(get_db),
                        actor=Depends(require_workflow_actor)):
    _ensure_stage_edit_rights(db, actor, payload.stage_names)
    stage_service.shift_planned_dates(db, project=project, chapters=payload.chapters,
                                      stage_names=payload.stage_names, days=payload.days)
    return {"ok": True}


# ── WorkflowMaster Endpoints ──────────────────────────────────────────────────

@router.post("/workflows", response_model=List[WorkflowStageResponse], status_code=status.HTTP_201_CREATED)
def create_workflow(data: WorkflowCreate, db: Session = Depends(get_db)):
    return crud.create_workflow(db, data)


@router.get("/workflows", response_model=List[str])
def list_workflows(db: Session = Depends(get_db)):
    workflows = crud.get_all_workflows(db)
    seen = set()
    names = []
    for wf in workflows:
        if wf.workflow_name not in seen:
            seen.add(wf.workflow_name)
            names.append(wf.workflow_name)
    return names


@router.get("/workflows/all", response_model=List[WorkflowStageResponse])
def list_all_workflow_stages(db: Session = Depends(get_db)):
    return crud.get_all_workflows(db)


@router.get("/workflows/{workflow_name}", response_model=List[WorkflowStageResponse])
def get_workflow(workflow_name: str, db: Session = Depends(get_db)):
    workflows = crud.get_workflow_by_name(db, workflow_name)
    if not workflows:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflows


@router.put("/workflows/{workflow_name}", response_model=List[WorkflowStageResponse])
def update_workflow(workflow_name: str, data: WorkflowUpdate, db: Session = Depends(get_db)):
    existing = crud.get_workflow_by_name(db, workflow_name)
    if not existing:
        raise HTTPException(status_code=404, detail="Workflow not found")
    crud.delete_workflow(db, workflow_name)
    division_codes = data.division_codes if data.division_codes is not None else (existing[0].division_codes if (existing and hasattr(existing[0], 'division_codes')) else [])
    new_data = WorkflowCreate(
        workflow_name=data.workflow_name or workflow_name,
        description=data.description,
        division_codes=division_codes,
        active_status=data.active_status if data.active_status is not None else True,
        stages=data.stages
    )
    return crud.create_workflow(db, new_data)


@router.delete("/workflows/{workflow_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(workflow_name: str, db: Session = Depends(get_db)):
    if not crud.delete_workflow(db, workflow_name):
        raise HTTPException(status_code=404, detail="Workflow not found")


@router.get("/workflows/{workflow_name}/next/{stage_name}", response_model=dict)
def get_next_stage(workflow_name: str, stage_name: str, db: Session = Depends(get_db)):
    stages = crud.get_workflow_by_name(db, workflow_name)
    if not stages:
        raise HTTPException(status_code=404, detail="Workflow not found")
    stage = next((s for s in stages if s.stage_name == stage_name), None)
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found in workflow")
    return {"next_stage": stage.next_stage}


@router.get("/workflows/{workflow_name}/previous/{stage_name}", response_model=dict)
def get_previous_stage(workflow_name: str, stage_name: str, db: Session = Depends(get_db)):
    stages = crud.get_workflow_by_name(db, workflow_name)
    if not stages:
        raise HTTPException(status_code=404, detail="Workflow not found")
    stage = next((s for s in stages if s.stage_name == stage_name), None)
    if not stage:
        raise HTTPException(status_code=404, detail="Stage not found in workflow")
    return {"previous_stage": stage.previous_stage}


# ── ChapterInfo Endpoints ─────────────────────────────────────────────────────

@router.post("/chapter-infos", response_model=ChapterInfoResponse, status_code=status.HTTP_201_CREATED)
def create_chapter_info(data: ChapterInfoCreate, db: Session = Depends(get_db)):
    return crud.create_chapter_info(db, data)


@router.get("/chapter-infos", response_model=List[ChapterInfoResponse])
def list_chapter_infos(skip: int = 0, limit: int = 500, db: Session = Depends(get_db)):
    return crud.get_chapter_infos(db, skip=skip, limit=limit)


@router.get("/chapter-infos/{chapter_id}", response_model=ChapterInfoResponse)
def get_chapter_info(chapter_id: int, db: Session = Depends(get_db)):
    chapter = crud.get_chapter_info(db, chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter info not found")
    return chapter


@router.put("/chapter-infos/{chapter_id}", response_model=ChapterInfoResponse)
def update_chapter_info(chapter_id: int, data: ChapterInfoUpdate, db: Session = Depends(get_db)):
    updated = crud.update_chapter_info(db, chapter_id, data)
    if not updated:
        raise HTTPException(status_code=404, detail="Chapter info not found")
    return updated


@router.delete("/chapter-infos/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chapter_info(chapter_id: int, db: Session = Depends(get_db)):
    if not crud.delete_chapter_info(db, chapter_id):
        raise HTTPException(status_code=404, detail="Chapter info not found")


@router.get("/users-lookup")
def list_users_lookup(db: Session = Depends(get_db)):
    from app.domains.auth.models import User
    users = db.query(User).all()
    results = []
    for u in users:
        fn = (u.first_name or "").strip()
        ln = (u.last_name or "").strip()
        full_name = fn
        if fn and ln:
            if fn.lower().endswith(ln.lower()):
                full_name = fn
            else:
                full_name = f"{fn} {ln}"
        elif not full_name:
            full_name = ln or u.username
        results.append({
            "id": u.id,
            "username": u.username,
            "first_name": u.first_name,
            "last_name": u.last_name,
            "full_name": full_name,
            "role": u.role,
        })
    return results

