import re
from datetime import datetime, date
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, model_validator, field_validator

from app.domains.workflow.models import (
    ProjectStatus, ProjectPriority, ComplexityLevel,
    ChapterStatus, PublishedStatus
)


# RolesMaster Schemas
class RolesMasterBase(BaseModel):
    role_name: str
    team: str
    description: Optional[str] = None
    active_status: bool = True


class RolesMasterCreate(RolesMasterBase):
    pass


class RolesMasterUpdate(BaseModel):
    role_name: Optional[str] = None
    team: Optional[str] = None
    description: Optional[str] = None
    active_status: Optional[bool] = None


class RolesMasterResponse(RolesMasterBase):
    id: int
    created_at: datetime

    model_config = {"from_attributes": True}


# StageMaster Schemas
MAX_CHECKLIST_ITEMS = 15


class ChecklistItem(BaseModel):
    """One hand-back checklist line: `confirm` = tick box; `question` = Yes/No (Yes needs a detail)."""
    key: str = ""
    label: str
    kind: Literal["confirm", "question"] = "confirm"

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("Checklist item label can't be empty.")
        if len(v) > 200:
            raise ValueError("Checklist item label is too long (200 characters max).")
        return v


def normalize_checklist(items: Optional[List[ChecklistItem]]) -> Optional[List[ChecklistItem]]:
    """Fill missing keys from the label (slug), keep keys unique, cap the length."""
    if items is None:
        return None
    if len(items) > MAX_CHECKLIST_ITEMS:
        raise ValueError(f"A checklist can have at most {MAX_CHECKLIST_ITEMS} items.")
    seen: set[str] = set()
    out: List[ChecklistItem] = []
    for it in items:
        base = re.sub(r"[^a-z0-9]+", "_", (it.key or it.label).lower()).strip("_")[:40] or "item"
        key, n = base, 2
        while key in seen:
            key, n = f"{base[:36]}_{n}", n + 1
        seen.add(key)
        out.append(ChecklistItem(key=key, label=it.label, kind=it.kind))
    return out


def _blank_to_none(v: Any) -> Any:
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _clean_clients(v: Any) -> Any:
    """Client codes: None -> [], trimmed, blanks and repeats dropped (existence is checked by the stage API)."""
    if v is None:
        return []
    if not isinstance(v, list):
        return v
    out: list[str] = []
    for c in v:
        s = str(c).strip() if c is not None else ""
        if s and s not in out:
            out.append(s)
    return out


def _clean_client_owners(v: Any) -> Any:
    """{client_code: username}: None -> {}, keys/values trimmed, entries with an empty key or value dropped.
    Whether the usernames / client codes exist is checked by the stage API (422)."""
    if v is None:
        return {}
    if not isinstance(v, dict):
        return v
    out: dict[str, str] = {}
    for k, val in v.items():
        key = str(k).strip() if k is not None else ""
        name = str(val).strip() if val is not None else ""
        if key and name:
            out[key] = name
    return out


class StageMasterBase(BaseModel):
    stage_name: str
    description: Optional[str] = None
    owner_designation: Optional[str] = None
    # Named stage owner (username) or "__project_pm__" (the project's PM); receives every stage email
    owner_username: Optional[str] = None
    # Stage owner per client {client_code: username}; overrides owner_username for that client's projects
    client_owners: Dict[str, str] = {}
    group_email: Optional[str] = None
    sla_level1: Optional[int] = None
    sla_level2: Optional[int] = None
    sla_level3: Optional[int] = None
    sla_level4: Optional[int] = None
    sla_level5: Optional[int] = None
    pages_level1: Optional[int] = None
    pages_level2: Optional[int] = None
    pages_level3: Optional[int] = None
    pages_level4: Optional[int] = None
    pages_level5: Optional[int] = None
    # TAT rule (app.services.tat); None = derived from sla_level*/pages_level*
    tat_rule: Optional[Dict[str, Any]] = None
    # TAT per client {client_code: tat_rule}
    client_tat: Dict[str, Dict[str, Any]] = {}
    roles: List[str] = []
    processing_actions: List[str] = []
    # Hand-back checklist for this stage; empty = the generic list (stage_service.GENERIC_HANDBACK_CHECKLIST)
    handback_checklist: List[ChecklistItem] = []
    # Single-person stage: no assign / hand back / QA, the stage owner just moves chapters to the next stage
    direct_move: bool = False
    # Default group on the planning page (e.g. "Revise 1"); a workflow can override it per stage
    stage_group: Optional[str] = None
    # Client codes this stage is for; [] = every client
    clients: List[str] = []
    # Runs before the workflow, in parallel with MA on the same input files (e.g. CE assessment)
    parallel_with_ma: bool = False
    active_status: bool = True

    @field_validator("clients", mode="before")
    @classmethod
    def _clients(cls, v: Any) -> Any:
        return _clean_clients(v)

    @field_validator("owner_username", "stage_group", mode="before")
    @classmethod
    def _owner_username(cls, v: Any) -> Any:
        return _blank_to_none(v)

    @field_validator("client_owners", mode="before")
    @classmethod
    def _client_owners(cls, v: Any) -> Any:
        return _clean_client_owners(v)

    @field_validator("client_tat", mode="before")
    @classmethod
    def _client_tat(cls, v: Any) -> Any:
        return v or {}

    @field_validator("handback_checklist", mode="before")
    @classmethod
    def _none_is_empty(cls, v: Any) -> Any:
        return v or []

    @field_validator("handback_checklist")
    @classmethod
    def _checklist(cls, v: List[ChecklistItem]) -> List[ChecklistItem]:
        return normalize_checklist(v) or []


class StageMasterCreate(StageMasterBase):
    pass


class StageMasterUpdate(BaseModel):
    stage_name: Optional[str] = None
    description: Optional[str] = None
    owner_designation: Optional[str] = None
    owner_username: Optional[str] = None
    client_owners: Optional[Dict[str, str]] = None
    group_email: Optional[str] = None
    sla_level1: Optional[int] = None
    sla_level2: Optional[int] = None
    sla_level3: Optional[int] = None
    sla_level4: Optional[int] = None
    sla_level5: Optional[int] = None
    pages_level1: Optional[int] = None
    pages_level2: Optional[int] = None
    pages_level3: Optional[int] = None
    pages_level4: Optional[int] = None
    pages_level5: Optional[int] = None
    tat_rule: Optional[Dict[str, Any]] = None
    client_tat: Optional[Dict[str, Dict[str, Any]]] = None
    roles: Optional[List[str]] = None
    processing_actions: Optional[List[str]] = None
    handback_checklist: Optional[List[ChecklistItem]] = None
    direct_move: Optional[bool] = None
    # Omitted keeps the current group; "" or null clears it
    stage_group: Optional[str] = None
    clients: Optional[List[str]] = None
    parallel_with_ma: Optional[bool] = None
    active_status: Optional[bool] = None

    @field_validator("clients", mode="before")
    @classmethod
    def _clients(cls, v: Any) -> Any:
        return _clean_clients(v)

    @field_validator("owner_username", mode="before")
    @classmethod
    def _owner_username(cls, v: Any) -> Any:
        return _blank_to_none(v)

    @field_validator("stage_group", mode="before")
    @classmethod
    def _stage_group(cls, v: Any) -> Any:
        # Sent but blank → None (clears it); omitted stays unset and keeps the current group
        return " ".join(str(v or "").split())[:100] or None

    @field_validator("client_owners", mode="before")
    @classmethod
    def _client_owners(cls, v: Any) -> Any:
        return _clean_client_owners(v)

    @field_validator("handback_checklist")
    @classmethod
    def _checklist(cls, v: Optional[List[ChecklistItem]]) -> Optional[List[ChecklistItem]]:
        return normalize_checklist(v)


class ProcessingActionDefinition(BaseModel):
    key: str
    label: str
    description: str
    icon: str
    category: Optional[str] = None


class ProcessingActionsMappingUpdate(BaseModel):
    mapping: dict[str, List[str]]  # action_key -> list of stage names



class StageMasterResponse(StageMasterBase):
    id: int
    created_at: datetime
    round_of: Optional[str] = None     # a repeated stage: the original's name
    round_no: Optional[int] = None

    model_config = {"from_attributes": True}


# StageDetail Schemas
class StageDetailBase(BaseModel):
    client: str
    project: str
    chapters: str
    project_manager_name: Optional[str] = None
    assignee_name: Optional[str] = None
    planned_start_date: Optional[datetime] = None
    planned_end_date: Optional[datetime] = None
    actual_start_date: Optional[datetime] = None
    actual_end_date: Optional[datetime] = None
    stage_name: str
    workflow: str = "Workflow1"
    complexity_level: Optional[str] = None
    stage_level: Optional[int] = None
    sla: Optional[int] = None
    stage_status: str = "In-progress"
    delayed: bool = False
    delay_days: Optional[int] = None
    remarks: Optional[str] = None
    history: Optional[List[Dict[str, Any]]] = None

    @model_validator(mode="after")
    def validate_dates_and_sla(self):
        if self.planned_end_date and self.planned_start_date and self.planned_end_date < self.planned_start_date:
            raise ValueError("planned_end_date must be >= planned_start_date")
        if self.actual_end_date and self.actual_start_date and self.actual_end_date < self.actual_start_date:
            raise ValueError("actual_end_date must be >= actual_start_date")
        if self.sla is not None and self.sla < 0:
            raise ValueError("sla must be >= 0")
        if self.stage_level is not None and self.stage_level < 0:
            raise ValueError("stage_level must be >= 0")
        return self


class StageDetailCreate(StageDetailBase):
    pass


class StageDetailUpdate(BaseModel):
    client: Optional[str] = None
    project: Optional[str] = None
    chapters: Optional[str] = None
    project_manager_name: Optional[str] = None
    assignee_name: Optional[str] = None
    planned_start_date: Optional[datetime] = None
    planned_end_date: Optional[datetime] = None
    actual_start_date: Optional[datetime] = None
    actual_end_date: Optional[datetime] = None
    stage_name: Optional[str] = None
    workflow: Optional[str] = None
    complexity_level: Optional[str] = None
    stage_level: Optional[int] = None
    sla: Optional[int] = None
    stage_status: Optional[str] = None
    delayed: Optional[bool] = None
    delay_days: Optional[int] = None
    remarks: Optional[str] = None
    history: Optional[List[Dict[str, Any]]] = None


class BulkPlannedItem(BaseModel):
    chapters: str
    stage_name: str
    planned_start_date: datetime
    planned_end_date: datetime
    sla: Optional[int] = None
    workflow: Optional[str] = None


class BulkPlannedCreate(BaseModel):
    client: str
    project: str
    workflow: str
    complexity_level: Optional[str] = None
    project_manager_name: Optional[str] = None
    reason: Optional[str] = None
    changed_by: Optional[str] = None
    items: List[BulkPlannedItem]
    # False for silent date saves made while adjusting planning (no approval email).
    notify: bool = True
    # The Planning page track this save is for (manuscript | art | design | sample): its "Plan updated" mail goes
    # to that track's workflow owners only. None = inferred from the changed chapters (one track) or everyone.
    track: Optional[str] = None
    # Approve new chapters while a stage run in parallel with MA (CE assessment, Art Analysis) is still open:
    # the PM's reason (else 409)
    parallel_override_reason: Optional[str] = None


class StageDetailResponse(StageDetailBase):
    id: int
    project_title: Optional[str] = None
    total_time_taken: Optional[float] = None
    created_at: datetime
    updated_at: datetime
    # Link ids for report rows (set by GET /stage-details; None elsewhere). chapter_id = ChapterInfo.id.
    project_id: Optional[int] = None
    client_id: Optional[int] = None
    chapter_id: Optional[int] = None

    model_config = {"from_attributes": True}


# WorkflowMaster Schemas
class StageEntry(BaseModel):
    stage_name: str
    previous_stage: Optional[str] = None
    next_stage: Optional[str] = None
    # This workflow's group for the stage; None = the Stage Master group
    stage_group: Optional[str] = None

    @field_validator("stage_group", mode="before")
    @classmethod
    def _stage_group(cls, v: Any) -> Any:
        s = " ".join(str(v or "").split())[:100]
        return s or None


WORKFLOW_TRACKS = ("manuscript", "art", "design", "cover", "sample")


def _clean_types(v: Any) -> Any:
    from app.domains.workflow.project_types import clean_project_types
    return v if v is None else clean_project_types(v)


def _clean_track(v: Optional[str]) -> Optional[str]:
    s = (v or "").strip().lower()
    if not s:
        return None
    if s not in WORKFLOW_TRACKS:
        raise ValueError(f"Track must be one of {', '.join(WORKFLOW_TRACKS)}.")
    return s


class WorkflowCreate(BaseModel):
    workflow_name: str
    description: Optional[str] = None
    division_codes: List[str] = []
    active_status: bool = True
    track: Optional[str] = None  # manuscript | art | design | sample; None = any
    # Project types this workflow is chosen for after MA (app.domains.workflow.project_types.SERVICE_TYPES)
    project_types: List[str] = []
    stages: List[StageEntry]

    @field_validator("track")
    @classmethod
    def _track(cls, v):
        return _clean_track(v)

    @field_validator("project_types", mode="before")
    @classmethod
    def _types(cls, v):
        return _clean_types(v or [])


class WorkflowUpdate(BaseModel):
    workflow_name: Optional[str] = None
    description: Optional[str] = None
    division_codes: Optional[List[str]] = None
    active_status: Optional[bool] = None
    track: Optional[str] = None  # omitted keeps the current track; "" clears it
    project_types: Optional[List[str]] = None  # omitted keeps the current types
    stages: List[StageEntry]

    @field_validator("track")
    @classmethod
    def _track(cls, v):
        return v if v is None else (_clean_track(v) or "")

    @field_validator("project_types", mode="before")
    @classmethod
    def _types(cls, v):
        return _clean_types(v)


class WorkflowStageUpdate(BaseModel):
    stage_name: Optional[str] = None
    previous_stage: Optional[str] = None
    next_stage: Optional[str] = None
    division_codes: Optional[List[str]] = None
    active_status: Optional[bool] = None


class WorkflowStageResponse(BaseModel):
    id: int
    workflow_name: str
    stage_name: str
    previous_stage: Optional[str]
    next_stage: Optional[str]
    description: Optional[str]
    division_codes: Optional[List[str]] = []
    active_status: bool
    track: Optional[str] = None
    project_code: Optional[str] = None   # set on a project's private copy (stage edits after approval)
    base_workflow: Optional[str] = None
    stage_group: Optional[str] = None    # this workflow's own group for the stage (None = Stage Master's)
    project_types: List[str] = []

    @field_validator("project_types", mode="before")
    @classmethod
    def _types_list(cls, v):
        return list(v or [])

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ChapterInfo Schemas
class ChapterInfoBase(BaseModel):
    client: str
    project: str
    chapters: str
    chapter_title: Optional[str] = None
    project_manager_name: Optional[str] = None
    due_date: Optional[date] = None
    stage_name: Optional[str] = None
    current_assignee_name: Optional[str] = None
    status: str = "In-progress"
    complexity_level: str = "Medium"
    stage_level: int = 1
    workflow: str = "Workflow1"
    published_status: str = "Draft"
    remarks: Optional[str] = None
    manuscript_pages: Optional[int] = None
    word_count: Optional[int] = None
    priority: str = "Normal"
    revision: int = 1
    delayed_stages: Optional[Dict[str, int]] = None

    @field_validator("due_date", mode="before")
    @classmethod
    def coerce_due_date(cls, v: Any) -> Optional[date]:
        if v is None:
            return None
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return None
            try:
                return datetime.fromisoformat(v.replace("Z", "+00:00")).date()
            except Exception:
                try:
                    return date.fromisoformat(v[:10])
                except Exception:
                    return None
        return v

    @field_validator("delayed_stages", mode="before")
    @classmethod
    def coerce_delayed_stages(cls, v: Any) -> Optional[Dict[str, int]]:
        if isinstance(v, str):
            import json
            try:
                v = json.loads(v)
            except Exception:
                return {}
        if isinstance(v, list):
            return {s: 0 for s in v if isinstance(s, str)}
        return v


def _coerce_due_date(v: Any) -> Optional[date]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        v = v.strip()
        if not v:
            return None
        if len(v) >= 10 and v[4] == "-" and v[7] == "-":
            try:
                return date.fromisoformat(v[:10])
            except ValueError:
                pass
        try:
            cleaned = v.replace("Z", "+00:00")
            return datetime.fromisoformat(cleaned).date()
        except Exception:
            return None
    return v


class ChapterInfoCreate(ChapterInfoBase):
    pass


class ChapterInfoUpdate(BaseModel):
    client: Optional[str] = None
    project: Optional[str] = None
    chapters: Optional[str] = None
    chapter_title: Optional[str] = None
    project_manager_name: Optional[str] = None
    due_date: Optional[date] = None
    stage_name: Optional[str] = None
    current_assignee_name: Optional[str] = None
    status: Optional[str] = None
    complexity_level: Optional[str] = None
    stage_level: Optional[int] = None
    workflow: Optional[str] = None
    published_status: Optional[str] = None
    remarks: Optional[str] = None
    manuscript_pages: Optional[int] = None
    priority: Optional[str] = None
    revision: Optional[int] = None
    delayed_stages: Optional[Dict[str, int]] = None

    @field_validator("due_date", mode="before")
    @classmethod
    def coerce_due_date(cls, v: Any) -> Optional[date]:
        if v is None:
            return None
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return None
            try:
                return datetime.fromisoformat(v.replace("Z", "+00:00")).date()
            except Exception:
                try:
                    return date.fromisoformat(v[:10])
                except Exception:
                    return None
        return v


class ChapterInfoResponse(ChapterInfoBase):
    id: int
    created_at: datetime
    updated_at: datetime
    art_count: Optional[int] = None
    # Counts the stage TATs need {proof_pages, counts: {key: n}, corrections: {stage: n}}
    tat_counts: Optional[Dict[str, Any]] = None
    # Share path + note the PM gave the MA team (Inputs batch only)
    input_path: Optional[str] = None
    input_note: Optional[str] = None
    xml_status: Optional[str] = None
    indesign_status: Optional[str] = None
    final_delivery_status: Optional[str] = None
    style_status: Optional[str] = None
    design_match_status: Optional[str] = None
    structuring_status: Optional[str] = None
    art_status: Optional[str] = None

    model_config = {"from_attributes": True}
