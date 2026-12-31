import os
import json
import shutil
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.database import get_db
from app.domains.clients.models import Client
from app.domains.workflow.models import StageMaster, StageTransitionConfig
from app.domains.notifications.email_service import send_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/settings/stage-transitions", tags=["Stage Transition Settings"])

# ── Available Variables & Placeholders ────────────────────────────────────────

AVAILABLE_VARIABLES = [
    {
        "key": "{chapter_table}",
        "label": "Chapter Transition Table",
        "description": "Structured table: Chapter | Stage (Current → Next) | Due Date | Shipment Notes",
        "sample": "{chapter_table}",
        "category": "Layout"
    },
    {
        "key": "{chapter_name}",
        "label": "Chapter Number",
        "description": "Chapter number or identifier (e.g., 01, FM, BM)",
        "sample": "01",
        "category": "Chapter"
    },
    {
        "key": "{chapter_title}",
        "label": "Chapter Title",
        "description": "Full chapter title from manuscript",
        "sample": "Introduction to Digital Signal Processing",
        "category": "Chapter"
    },
    {
        "key": "{current_stage}",
        "label": "Current Stage",
        "description": "The stage that was just completed",
        "sample": "Manuscript Analysis",
        "category": "Workflow"
    },
    {
        "key": "{next_stage}",
        "label": "Next Stage",
        "description": "The destination stage moving into",
        "sample": "Pre-editing",
        "category": "Workflow"
    },
    {
        "key": "{project_code}",
        "label": "Project Code",
        "description": "The master project or book identifier code",
        "sample": "PRJ-2026-901",
        "category": "Project"
    },
    {
        "key": "{client_name}",
        "label": "Client Name",
        "description": "Name of the publishing client / imprint",
        "sample": "Wolters Kluwer Health",
        "category": "Project"
    },
    {
        "key": "{customer_name}",
        "label": "Customer Name",
        "description": "Alias for Client Name / Publishing Imprint",
        "sample": "Wolters Kluwer Health",
        "category": "Project"
    },
    {
        "key": "{author_email}",
        "label": "Author Email",
        "description": "Primary author or corresponding researcher email",
        "sample": "lead_author@university.edu",
        "category": "Contacts"
    },
    {
        "key": "{client_email}",
        "label": "Client Contact Email",
        "description": "Primary publisher contact email",
        "sample": "client-desk@publisher.org",
        "category": "Contacts"
    },
    {
        "key": "{languageediting_team_email}",
        "label": "Language Editing Team",
        "description": "Designated Language Editing department email",
        "sample": "languageediting_team@example.com",
        "category": "Teams"
    },
    {
        "key": "{pre_editing_team_email}",
        "label": "Pre-editing Team",
        "description": "Designated Pre-editing department email",
        "sample": "pre_editing_team@example.com",
        "category": "Teams"
    },
    {
        "key": "{next_stage_team_email}",
        "label": "Next Stage Team Email",
        "description": "Dynamic team address computed from next stage name",
        "sample": "pre_editing_team@example.com",
        "category": "Teams"
    },
    {
        "key": "{next_stage_owner_emails}",
        "label": "Next Stage Owner and Group Mail",
        "description": "Dynamic destination combining Next Stage Lead and Team Group Mail ID",
        "sample": "sarah.jenkins@example.com, preediting-team@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{next_stage_owner_email}",
        "label": "Next Stage Owner Email",
        "description": "Designated individual lead email for next stage",
        "sample": "sarah.jenkins@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{next_stage_group_email}",
        "label": "Next Stage Group Mail ID",
        "description": "Shared mailbox / DL for next stage department",
        "sample": "preediting-team@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{stage_owner_emails}",
        "label": "Current Stage Owner and Group Mail",
        "description": "Current Stage Lead and Team Group Mail ID combined",
        "sample": "david.ross@example.com, analysis-team@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{stage_owner_email}",
        "label": "Current Stage Owner Email",
        "description": "Designated individual lead email for completed stage",
        "sample": "david.ross@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{stage_group_email}",
        "label": "Current Stage Group Mail ID",
        "description": "Shared mailbox / DL for completed stage department",
        "sample": "analysis-team@example.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{stage_owner_name}",
        "label": "Current Stage Owner Name",
        "description": "Full name of the completed stage lead",
        "sample": "David Ross",
        "category": "Ownership and Routing"
    },
    {
        "key": "{next_stage_owner_name}",
        "label": "Next Stage Owner Name",
        "description": "Full name of the destination stage lead",
        "sample": "Sarah Jenkins",
        "category": "Ownership and Routing"
    },
    {
        "key": "{project_manager_email}",
        "label": "Project Manager Email",
        "description": "Assigned Project Manager (and Hybrid PM) email from project record",
        "sample": "pm.editorial@example.com",
        "category": "Project"
    },
    {
        "key": "{hybrid_project_manager_email}",
        "label": "Hybrid Project Manager Email",
        "description": "Assigned Hybrid Project Manager email from project record",
        "sample": "hybrid.pm@example.com",
        "category": "Project"
    },
    {
        "key": "{project_manager_name}",
        "label": "Project Manager Name",
        "description": "Assigned Project Manager full display name",
        "sample": "John Smith",
        "category": "Project"
    },
    {
        "key": "{hybrid_project_manager_name}",
        "label": "Hybrid Project Manager Name",
        "description": "Assigned Hybrid Project Manager full display name",
        "sample": "Murali",
        "category": "Project"
    },
    {
        "key": "{stage_transition}",
        "label": "Stage Transition Flow",
        "description": "Current stage to next stage flow (e.g. Pre-editing → XML)",
        "sample": "Pre-editing → XML",
        "category": "Workflow"
    },
    {
        "key": "{due_date}",
        "label": "Due Date",
        "description": "Chapter target completion or delivery due date",
        "sample": "04-Nov-2026",
        "category": "Chapter"
    },
    {
        "key": "{shipment_notes}",
        "label": "Shipment Notes",
        "description": "Transition shipment remarks or dispatch instructions",
        "sample": "Batch 01 priority ingest",
        "category": "Chapter"
    },
    {
        "key": "{chapter_table}",
        "label": "Chapter Transition Table",
        "description": "Multi-chapter table listing Chapter, Stage (Current → Next), Due Date, and Notes",
        "sample": "| Chapter | Stage | Due Date | Shipment Notes |",
        "category": "Chapter"
    },
    {
        "key": "{project_info_table}",
        "label": "Project Info Table",
        "description": "Project metadata table (Code, Client, Title, Composition, Due Date, Pages, etc.)",
        "sample": "{project_info_table}",
        "category": "Layout"
    },
    {
        "key": "{planning_schedule_table}",
        "label": "Planning Schedule Table",
        "description": "Stages schedule table with Start Date, Due Date, SLA, and Stage Owner",
        "sample": "{planning_schedule_table}",
        "category": "Layout"
    },
    {
        "key": "{workflow_stage_owners}",
        "label": "All Workflow Stage Owners",
        "description": "Comma-separated email addresses of all stage owners in the selected workflow",
        "sample": "le_lead@s4carlisle.com, pre_lead@s4carlisle.com",
        "category": "Ownership and Routing"
    },
    {
        "key": "{project_title}",
        "label": "Project Title",
        "description": "Full title of the project / book",
        "sample": "Digital Consumer Behavior",
        "category": "Project"
    },
    {
        "key": "{workflow_name}",
        "label": "Workflow Name",
        "description": "Name of the workflow template assigned to the project",
        "sample": "WF-01 Fresh Book",
        "category": "Workflow"
    },
    {
        "key": "{composition}",
        "label": "Composition Complexity",
        "description": "Complexity level (Low, Medium, High)",
        "sample": "Medium",
        "category": "Project"
    },
    {
        "key": "{priority}",
        "label": "Project Priority",
        "description": "Priority level (e.g. Normal, High, Urgent)",
        "sample": "Normal",
        "category": "Project"
    },
    {
        "key": "{approval_type}",
        "label": "Approval Type",
        "description": "Approved or Re-approved status label",
        "sample": "Approved",
        "category": "Workflow"
    },
    {
        "key": "{adjustment_reason}",
        "label": "Adjustment Reason",
        "description": "Reason provided when re-approving a project plan",
        "sample": "Author requested revised schedule",
        "category": "Workflow"
    },
    # ── plan emails (Project Launch / Chapter Batch Planned / Art Batch Planned / Plan Updated) ──
    {"key": "{batch_no}", "label": "Batch Number", "description": "Number of the chapter batch (or Art batch) this email is about",
     "sample": "2", "category": "Plan Emails"},
    {"key": "{batch_label}", "label": "Batch Label", "description": "Label of the batch (week label or the date it was added)",
     "sample": "02-Dec-26", "category": "Plan Emails"},
    {"key": "{batch_summary}", "label": "Batch Summary", "description": "Short summary, e.g. '3 new chapters' or '2 chapters, 18 figures'",
     "sample": "3 new chapters", "category": "Plan Emails"},
    {"key": "{chapter_count}", "label": "Chapters in Batch", "description": "Number of chapters in this batch",
     "sample": "3", "category": "Plan Emails"},
    {"key": "{batch_name}", "label": "Batch Name", "description": "'Project launch' for the first delivery, else 'Batch 1', 'Batch 2', ...",
     "sample": "Batch 1", "category": "Plan Emails"},
    {"key": "{client_short}", "label": "Client Short Name", "description": "Initials of the client name, e.g. WKH for Wolters Kluwer Health",
     "sample": "WKH", "category": "Plan Emails"},
    {"key": "{project_title_line}", "label": "Project Title Line",
     "description": "Code: title, edition. The title is left out when it equals the code",
     "sample": "Hashemi_190827: MRI: The Basics, 5e", "category": "Plan Emails"},
    {"key": "{edition_short}", "label": "Edition (short)", "description": "Edition as 5e; empty for a first edition",
     "sample": "5e", "category": "Plan Emails"},
    {"key": "{project_line}", "label": "Project Line", "description": "Short project line: code, title, client and PM",
     "sample": "{project_line}", "category": "Layout"},
    {"key": "{track_summary}", "label": "Track Summary", "description": "Chips: Batch 1 chapters, Design, Art batch, first / final due",
     "sample": "{track_summary}", "category": "Layout"},
    {"key": "{batch_chapters_table}", "label": "Batch Chapters Table", "description": "Chapters in this batch: Chapter | MS pages | Received",
     "sample": "{batch_chapters_table}", "category": "Layout"},
    {"key": "{batch_schedule_table}", "label": "Batch Schedule Table", "description": "Schedule of this batch only (its track): Stage | Start | Due | Owner",
     "sample": "{batch_schedule_table}", "category": "Layout"},
    {"key": "{art_summary_table}", "label": "Art Batch Table", "description": "Art chapter | Figures | For manuscript chapter",
     "sample": "{art_summary_table}", "category": "Layout"},
    {"key": "{batch_history_table}", "label": "Batch History Table", "description": "Batch | Chapters | Added on, for every batch of this kind",
     "sample": "{batch_history_table}", "category": "Layout"},
    {"key": "{batch_totals}", "label": "Batch Totals", "description": "e.g. 'Project now has 15 chapters in 2 batches.'",
     "sample": "{batch_totals}", "category": "Layout"},
    {"key": "{plan_changes_table}", "label": "Plan Changes Table", "description": "Changed due dates (old → new) from the last re-approval",
     "sample": "{plan_changes_table}", "category": "Layout"},
]


# ── Schemas ───────────────────────────────────────────────────────────────────

class StageClientOwner(BaseModel):
    """One "Owner by client" entry of a stage (Stage Management StageMaster.client_owners); read-only here."""
    client_code: Optional[str] = None
    client_name: Optional[str] = None
    username: Optional[str] = None
    full_name: Optional[str] = None                # first + last name (fallback username)
    email: Optional[str] = None


class StageEmailConfig(BaseModel):
    enabled: bool = True
    stage_owner_username: Optional[str] = None
    stage_owner_first_name: Optional[str] = None
    stage_owner_last_name: Optional[str] = None    # read-only, from Stage Management
    stage_owner_full_name: Optional[str] = None    # first + last name (fallback username); read-only
    stage_owner_email: Optional[str] = None
    stage_group_email: Optional[str] = None
    # Owner by client (read-only, from Stage Management); ignored on save
    stage_client_owners: List[StageClientOwner] = Field(default_factory=list)
    stage_owner_mode: Optional[str] = "both"
    custom_message: Optional[str] = ""
    to: List[str] = Field(default_factory=list)
    cc: List[str] = Field(default_factory=list)
    subject: str = ""
    body: str = ""


class AddStagePayload(BaseModel):
    stage_name: str
    add_to_system_master: bool = False
    stage_owner_username: Optional[str] = None
    stage_owner_email: Optional[str] = None
    stage_group_email: Optional[str] = None
    stage_owner_mode: Optional[str] = "both"
    custom_message: Optional[str] = None
    to: Optional[List[str]] = None
    cc: Optional[List[str]] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    enabled: bool = True


class CustomerTransitionConfigUpdate(BaseModel):
    workflow_name: Optional[str] = None
    stages: Dict[str, StageEmailConfig]


class TestEmailRequest(BaseModel):
    to_email: str
    subject: str
    body: str
    client_code: Optional[str] = None
    workflow_name: Optional[str] = None
    stage_name: Optional[str] = None


class CustomerSummary(BaseModel):
    client_code: str
    client_name: str
    is_custom: bool
    has_file: bool
    is_in_db: bool = False
    stages_count: int
    last_modified: Optional[str] = None


class StageInfo(BaseModel):
    stage_name: str
    description: Optional[str] = None


class CustomerConfigResponse(BaseModel):
    client_code: str
    workflow_name: Optional[str] = None
    client_name: str
    is_custom: bool
    is_in_db: bool = False
    stages: Dict[str, StageEmailConfig]
    all_system_stages: List[StageInfo]
    # Stages of the chosen workflow that were not configured yet: listed with the default transition mail
    # (recipients from Stage Management), stored on the next Save.
    auto_added: List[str] = Field(default_factory=list)


# ── Event templates (not workflow stages) ──────────────────────────────────────

PLANNING_APPROVED_KEY = "Planning Approved"
PROJECT_CREATED_KEY = "Project Created"
MA_TRIGGERED_KEY = "Manuscript Analysis Triggered"
MA_COMPLETED_KEY = "Manuscript Analysis Completed"
PROJECT_LAUNCH_KEY = "Project Launch"
CHAPTER_BATCH_KEY = "Chapter Batch Planned"
ART_BATCH_KEY = "Art Batch Planned"
PLAN_UPDATED_KEY = "Plan Updated"
# First plan of a track planned after the launch (Design, Samples): to that track's workflow owners only.
TRACK_PLANNED_KEY = "Track Planned"
# The planning emails (+ re-approval) that replace the single "Planning Approved" template.
PLAN_EVENT_KEYS = (PROJECT_LAUNCH_KEY, CHAPTER_BATCH_KEY, ART_BATCH_KEY, PLAN_UPDATED_KEY, TRACK_PLANNED_KEY)
# Hold / resume emails to the stage owners (app/services/hold_email.py). Drafts: sent only after the PM approves.
CHAPTER_ON_HOLD_KEY = "Chapter On Hold"
CHAPTER_RESUMED_KEY = "Chapter Resumed"
PROJECT_ON_HOLD_KEY = "Project On Hold"
PROJECT_RESUMED_KEY = "Project Resumed"
HOLD_EVENT_KEYS = (CHAPTER_ON_HOLD_KEY, CHAPTER_RESUMED_KEY, PROJECT_ON_HOLD_KEY, PROJECT_RESUMED_KEY)
EVENT_TEMPLATE_KEYS = (PLANNING_APPROVED_KEY, PROJECT_CREATED_KEY, MA_TRIGGERED_KEY, MA_COMPLETED_KEY, *PLAN_EVENT_KEYS,
                       *HOLD_EVENT_KEYS)

_MAIL_FOOTER = "Regards,\nS4C Ninja Inkflow Team\n\nNote : This is an automated mail and please do not reply."

# Defaults of the plan emails. "## Heading" lines render as section headings; a line holding only a table
# placeholder renders that table.
PLAN_EVENT_DEFAULT_ENTRIES: Dict[str, Dict[str, Any]] = {
    PROJECT_LAUNCH_KEY: {
        "enabled": False,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "New Title: {client_short} | {project_title_line} | Launch",
        "body": (
            "Hi Team,\n\n"
            "A new project has been created and its plan is approved. Your stages and dates are below.\n"
            "## Project information\n{project_info_table}\n"
            "## At a glance\n{track_summary}\n"
            "## Planning schedule\n{planning_schedule_table}\n\n"
            + _MAIL_FOOTER
        ),
    },
    CHAPTER_BATCH_KEY: {
        "enabled": False,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "{client_name} - {project_code} : Batch {batch_no} - {batch_summary} - Plan updated",
        "body": (
            "Hi Team,\n\n"
            "Batch {batch_no} with {chapter_count} chapter(s) was added to this project and planned.\n\n"
            "{project_line}\n"
            "## Chapters in Batch {batch_no}\n{batch_chapters_table}\n"
            "## Schedule for Batch {batch_no}\n{batch_schedule_table}\n"
            "## Batch history\n{batch_history_table}\n"
            "{batch_totals}\n\n"
            + _MAIL_FOOTER
        ),
    },
    ART_BATCH_KEY: {
        "enabled": False,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "{client_name} - {project_code} : Art batch {batch_no} - {batch_summary} - Art plan created",
        "body": (
            "Hi Team,\n\n"
            "Art batch {batch_no} was uploaded and its Art schedule was created automatically.\n\n"
            "{project_line}\n"
            "## Art in Art batch {batch_no}\n{art_summary_table}\n"
            "## Art schedule\n{batch_schedule_table}\n"
            "## Art batch history\n{batch_history_table}\n"
            "{batch_totals}\n\n"
            + _MAIL_FOOTER
        ),
    },
    PLAN_UPDATED_KEY: {
        "enabled": False,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "{client_name} - {project_code} : {project_title} - Project Planning Re-approved",
        "body": (
            "Hi Team,\n\n"
            "The plan was re-approved. Changed dates are highlighted.\n\n"
            "{project_line}\n"
            "## Reason\n{adjustment_reason}\n"
            "## Changed dates\n{plan_changes_table}\n"
            "## Full schedule\n{planning_schedule_table}\n\n"
            + _MAIL_FOOTER
        ),
    },
    TRACK_PLANNED_KEY: {
        "enabled": False,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "{client_name} - {project_code} : {track_label} plan created",
        "body": (
            "Hi Team,\n\n"
            "The {track_label} plan for this project is approved. Your stages and dates are below.\n\n"
            "{project_line}\n"
            "## {track_label} schedule\n{batch_schedule_table}\n\n"
            + _MAIL_FOOTER
        ),
    },
    MA_TRIGGERED_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{ma_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "{client_name} - {project_code} : {batch_name} - Manuscript Analysis Triggered",
        "body": (
            "Hi {ma_owner},\n\n"
            "Manuscript Analysis has been triggered for {project_code} ({project_title}).\n"
            "{summary_line}\n\n"
            "{ma_details_table}\n\n"
            "Please open Project Input/{batch_folder}/ to analyse, rename, create chapters, and complete the task.\n\n"
            + _MAIL_FOOTER
        ),
    },
    MA_COMPLETED_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{project_manager_email}"],
        "cc": ["{ma_stage_owners}"],
        "subject": "{client_name} - {project_code} : {batch_label}Manuscript Analysis Completed",
        "body": (
            "Hi {pm_name},\n\n"
            "Manuscript Analysis has been completed for {project_code} ({project_title}) — Project Input/{batch_folder}/.\n"
            "{summary_line}\n\n"
            "{ma_details_table}\n\n"
            "{created_chapters_table}\n\n"
            "Please open the Planning page to choose workflows & stages and approve the schedule.\n\n"
            + _MAIL_FOOTER
        ),
    },
    CHAPTER_ON_HOLD_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "On Hold: {client_short} | {project_title_line} | {chapter_list}",
        "body": (
            "Hi Team,\n\n"
            "The chapters below are on hold from {held_since}. Please stop work on them; they can't be moved or "
            "changed until the PM resumes them. Their planned dates are kept for now.\n"
            "## Reason\n{hold_reason}\n"
            "## Chapters on hold\n{hold_chapter_table}\n"
            "Put on hold by {held_by}.\n\n"
            + _MAIL_FOOTER
        ),
    },
    CHAPTER_RESUMED_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "Resumed: {client_short} | {project_title_line} | {chapter_list}",
        "body": (
            "Hi Team,\n\n"
            "{chapter_list} is back in production. It was on hold from {held_since} to {resume_date} ({hold_reason}). "
            "Received date for the current stage: {resume_date}.\n"
            "## New schedule (stages not completed)\n{resume_schedule_table}\n"
            "{resume_note_line}\n"
            "Resumed by {resumed_by}.\n\n"
            + _MAIL_FOOTER
        ),
    },
    PROJECT_ON_HOLD_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "Project On Hold: {client_short} | {project_title_line}",
        "body": (
            "Hi Team,\n\n"
            "The whole project is on hold from {held_since}. Please stop all work on Manuscript, Art and Design. "
            "Nothing can be moved or changed until the PM resumes the project.\n"
            "## Reason\n{hold_reason}\n"
            "## Work paused\n{hold_track_summary}\n"
            "Put on hold by {held_by}.\n\n"
            + _MAIL_FOOTER
        ),
    },
    PROJECT_RESUMED_KEY: {
        "enabled": True,
        "custom_message": "",
        "to": ["{workflow_stage_owners}"],
        "cc": ["{project_manager_email}"],
        "subject": "Project Resumed: {client_short} | {project_title_line}",
        "body": (
            "Hi Team,\n\n"
            "The project is back in production. It was on hold from {held_since} to {resume_date} ({hold_reason}). "
            "Received date for the current stages: {resume_date}. The new dates are below.\n"
            "## At a glance\n{resume_track_summary}\n"
            "## New schedule (stages not completed)\n{resume_schedule_table}\n"
            "{still_on_hold}\n"
            "{resume_note_line}\n"
            "Resumed by {resumed_by}.\n\n"
            + _MAIL_FOOTER
        ),
    },
}


def plan_event_entry(cfg: Optional[Dict[str, Any]], key: str) -> Optional[Dict[str, Any]]:
    """The stored entry of a plan email key; when the key is not stored but "Planning Approved" is, an entry
    inheriting its enabled state / To / CC (with this key's default subject and body), so configs saved before the
    split keep sending. None when neither exists."""
    if not isinstance(cfg, dict):
        return None
    entry = cfg.get(key)
    if isinstance(entry, dict):
        return entry
    # "Track Planned" came later: until it is saved it follows "Chapter Batch Planned" (enabled / To / CC).
    if key == TRACK_PLANNED_KEY and isinstance(cfg.get(CHAPTER_BATCH_KEY), dict):
        return _derived_plan_entry(key, cfg[CHAPTER_BATCH_KEY])
    legacy = cfg.get(PLANNING_APPROVED_KEY)
    if key in PLAN_EVENT_DEFAULT_ENTRIES and isinstance(legacy, dict):
        return _derived_plan_entry(key, legacy)
    return None


def _derived_plan_entry(key: str, legacy: Dict[str, Any]) -> Dict[str, Any]:
    base = dict(PLAN_EVENT_DEFAULT_ENTRIES[key])
    base["enabled"] = legacy.get("enabled", True) is not False
    if isinstance(legacy.get("to"), list) and legacy.get("to"):
        base["to"] = list(legacy["to"])
    if isinstance(legacy.get("cc"), list) and legacy.get("cc"):
        base["cc"] = list(legacy["cc"])
    base["custom_message"] = legacy.get("custom_message") or ""
    return base


_OLD_LAUNCH_SUBJECT = "New title - {client_name} - {project_code} : {project_title} - Project launch"
_OLD_MA_DETAILS_LINES = (
    "Folder: Project Input/{batch_folder}/\n"
    "Stage: Manuscript Analysis\n"
    "Due Date: {ma_due_date}\n"
    "Files Uploaded: {file_count}\n"
    "Triggered by (PM): {pm_name}\n"
)
_OLD_MA_COMPLETED_LINES = "{created_chapters_table}\n\nCompleted by: {actor}\n"
_NEW_MA_COMPLETED_LINES = "{ma_details_table}\n\n{created_chapters_table}\n\n"
_OLD_MA_TRIGGERED_SUBJECT ="{client_name} - {project_code} : Project Input/{batch_folder}/ - Manuscript Analysis Triggered"


def migrate_planning_event_templates(db: Session) -> int:
    """One-time (idempotent) upgrade: every stored config holding "Planning Approved" gets the four plan email
    keys with the same enabled state / To / CC. Never overwrites a key that is already stored. Returns the number
    of configs changed. Commits."""
    from sqlalchemy.orm.attributes import flag_modified
    changed = 0
    for rec in db.query(StageTransitionConfig).all():
        cfg = rec.stages_config
        if not isinstance(cfg, dict):
            continue
        new_cfg = dict(cfg)
        dirty = False
        if isinstance(cfg.get(PLANNING_APPROVED_KEY), dict):
            for k in [k for k in PLAN_EVENT_KEYS if k not in cfg]:
                new_cfg[k] = _derived_plan_entry(k, cfg[PLANNING_APPROVED_KEY])
                dirty = True
        launch = new_cfg.get(PROJECT_LAUNCH_KEY)
        # The launch subject moves to the new format only when nobody edited the old default.
        if isinstance(launch, dict) and (launch.get("subject") or "").strip() == _OLD_LAUNCH_SUBJECT:
            new_cfg[PROJECT_LAUNCH_KEY] = {**launch, "subject": PLAN_EVENT_DEFAULT_ENTRIES[PROJECT_LAUNCH_KEY]["subject"]}
            dirty = True
        trig = new_cfg.get(MA_TRIGGERED_KEY)
        if isinstance(trig, dict) and (trig.get("subject") or "").strip() == _OLD_MA_TRIGGERED_SUBJECT:
            new_cfg[MA_TRIGGERED_KEY] = trig = {**trig, "subject": PLAN_EVENT_DEFAULT_ENTRIES[MA_TRIGGERED_KEY]["subject"]}
            dirty = True
        # The Folder / Stage / Due Date / Files / Triggered-by lines become one table, wherever they are unedited.
        if isinstance(trig, dict) and _OLD_MA_DETAILS_LINES in (trig.get("body") or "").replace("\r\n", "\n"):
            new_cfg[MA_TRIGGERED_KEY] = {
                **trig,
                "body": trig["body"].replace("\r\n", "\n").replace(_OLD_MA_DETAILS_LINES, "{ma_details_table}\n"),
            }
            dirty = True
        done = new_cfg.get(MA_COMPLETED_KEY)
        if isinstance(done, dict) and _OLD_MA_COMPLETED_LINES in (done.get("body") or "").replace("\r\n", "\n"):
            new_cfg[MA_COMPLETED_KEY] = {
                **done,
                "body": done["body"].replace("\r\n", "\n").replace(_OLD_MA_COMPLETED_LINES, _NEW_MA_COMPLETED_LINES),
            }
            dirty = True
        if not dirty:
            continue
        rec.stages_config = new_cfg
        flag_modified(rec, "stages_config")
        changed += 1
    if changed:
        db.commit()
        logger.info("Copied 'Planning Approved' into the plan email templates for %s config(s).", changed)
    return changed

# Listed in every config until someone saves it; disabled, so nothing is sent until it is enabled.
PROJECT_CREATED_DEFAULT_ENTRY: Dict[str, Any] = {
    "enabled": False,
    "custom_message": "",
    "to": ["{workflow_stage_owners}"],
    "cc": ["{project_manager_email}"],
    "subject": "New project - {client_name} - {project_code} : {project_title} - Project created",
    "body": (
        "Hi Team,\n\n"
        "A new project {project_code} has been created for {client_name}.\n\n"
        "Project Information:\n{project_info_table}\n\n"
        "Regards,\n"
        "S4C Ninja Inkflow Team\n\n"
        "Note : This is an automated mail and please do not reply."
    ),
}

# Keys of a transition entry that are owned by Stage Management (read-only here, never stored).
STAGE_OWNER_KEYS = ("stage_owner_username", "stage_owner_first_name", "stage_owner_last_name",
                    "stage_owner_full_name", "stage_owner_email",
                    "stage_group_email", "stage_owner_mode", "stage_client_owners")

PROJECT_PM_OWNER_LABEL = "Project's PM"


def _stage_owner_view(db: Session) -> Dict[str, Dict[str, Optional[str]]]:
    """stage_name -> {stage_owner_username, stage_owner_first_name, stage_owner_email, stage_group_email}
    computed from Stage Management (StageMaster.owner_username / group_email)."""
    from app.domains.auth.models import User
    from app.domains.clients.models import Client
    from app.domains.workflow.access import PROJECT_PM_OWNER, client_code_key, stage_client_owners

    out: Dict[str, Dict[str, Any]] = {}
    try:
        stages = db.query(StageMaster).all()
        per_client = {s.stage_name: stage_client_owners(s) for s in stages}
        names = {(s.owner_username or "").strip() for s in stages} - {"", PROJECT_PM_OWNER}
        names |= {u for m in per_client.values() for u in m.values()}
        names.discard(PROJECT_PM_OWNER)
        users = {u.username: u for u in db.query(User).filter(User.username.in_(names)).all()} if names else {}
        client_names: Dict[str, str] = {}
        if any(per_client.values()):
            for c in db.query(Client).filter(Client.division.isnot(None)).all():
                key = client_code_key(c.division)
                if key and key not in client_names:
                    client_names[key] = (c.company or c.name_company or "").strip()
        for s in stages:
            client_rows = []
            for code, uname in sorted(per_client.get(s.stage_name, {}).items(), key=lambda kv: kv[0].lower()):
                u = users.get(uname)
                full = email = None
                if u is not None:
                    full = " ".join(p for p in ((u.first_name or "").strip(), (u.last_name or "").strip()) if p) or u.username
                    email = (u.email or "").strip() or None
                client_rows.append({"client_code": code, "client_name": client_names.get(client_code_key(code)) or None,
                                    "username": uname, "full_name": full or uname, "email": email})
            named = (getattr(s, "owner_username", None) or "").strip() or None
            first = last = full = email = None
            if named == PROJECT_PM_OWNER:
                first = full = PROJECT_PM_OWNER_LABEL
            elif named:
                u = users.get(named)
                if u is not None and getattr(u, "active_status", True) is not False:
                    first = (u.first_name or "").strip() or None
                    last = (u.last_name or "").strip() or None
                    full = " ".join(p for p in (first, last) if p) or u.username
                    email = (u.email or "").strip() or None
            out[s.stage_name] = {
                "stage_owner_username": named,
                "stage_owner_first_name": first,
                "stage_owner_last_name": last,
                "stage_owner_full_name": full,
                "stage_owner_email": email,
                "stage_group_email": (s.group_email or "").strip() or None,
                "stage_client_owners": client_rows,
            }
    except Exception as e:
        logger.warning(f"Could not resolve stage owners from Stage Management: {e}")
    return out


def default_stage_entry() -> Dict[str, Any]:
    """The transition mail a workflow stage gets by default: TO the next stage's owners (+ group mail),
    CC the PM and this stage's owners."""
    return {
        "enabled": True,
        "custom_message": "The {current_stage} stage has been completed. The chapter has been moved to the {next_stage} stage.",
        "to": ["{next_stage_owner_emails}"],
        "cc": ["{project_manager_email}", "{stage_owner_emails}"],
        "subject": "{client_name}-- {project_code} - {stage_transition} | Stage Transition Notification",
        "body": "Hi,\n\nBelow Files are Completed {current_stage} for your review and processing.\n\nClient Name: {client_name}\n\nProject Name: {project_code}\n\n{chapter_table}\n\nRegards,\nS4C Ninja Inkflow Team\n\nNote : This is an automated mail and please do not reply.",
    }


def workflow_stage_names(db: Session, workflow_name: str) -> List[str]:
    """The workflow's stages in order (Workflow Management)."""
    from app.domains.workflow.api_v1 import _ordered_workflow_rows
    try:
        return [w.stage_name for w in _ordered_workflow_rows(db, workflow_name) if w.stage_name]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not read workflow {workflow_name}: {e}")
        return []


def _normalize_template(stage_name: str, subject: str, body: str) -> tuple[str, str]:
    """Workflow-stage templates are normalised to the transition-mail layout (subject format, Client/Project
    header, {chapter_table}). Event templates (Planning Approved / Project Created) are kept as written."""
    if stage_name in EVENT_TEMPLATE_KEYS:
        return subject or "", body or ""
    import re
    from app.routers.api_v2 import _normalize_transition_subject, _normalize_transition_body_template
    subject = _normalize_transition_subject(subject or "")
    body = _normalize_transition_body_template(body or "")
    body = re.sub(r'\+[-+]+\+[\s\S]*?\+[-+]+\+[\s\S]*?\+[-+]+\+', '{chapter_table}', body)
    body = re.sub(r'\|[^\n\r]*\|[\r\n\s]*\+[-+]+\+', '', body)
    if "{chapter_table}" not in body:
        if "Regards," in body:
            parts = body.split("Regards,")
            body = parts[0].rstrip() + "\n\n{chapter_table}\n\nRegards," + parts[1]
        else:
            body = body.rstrip() + "\n\n{chapter_table}"
    return subject, body


# ── Database Helpers ──────────────────────────────────────────────────────────

def _sanitize_code(code: str) -> str:
    cleaned = code.strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise HTTPException(status_code=400, detail="Invalid client code identifier")
    return cleaned


def _get_raw_config_for_client(
    db: Session,
    safe_code: str,
    workflow_name: Optional[str] = None
) -> tuple[Dict[str, Any], bool, bool]:
    """
    Returns (stages_data, is_custom, is_in_db).
    1. If workflow_name is provided, checks PostgreSQL for (safe_code, workflow_name).
    2. Checks PostgreSQL for safe_code (global/default workflow for that client).
    3. Fallback to default in DB (matching workflow or global).
    """
    wf_clean = workflow_name.strip() if workflow_name and workflow_name.strip() else None

    # 1. Check DB for client with specific workflow
    if wf_clean:
        try:
            db_rec = (
                db.query(StageTransitionConfig)
                .filter(
                    StageTransitionConfig.client_code == safe_code,
                    StageTransitionConfig.workflow_name == wf_clean
                )
                .first()
            )
            if db_rec and db_rec.stages_config:
                clean = {k: v for k, v in db_rec.stages_config.items() if not k.startswith("_")}
                return clean, (safe_code != "default"), True
        except Exception as e:
            logger.warning(f"Error querying StageTransitionConfig for {safe_code} with wf {wf_clean}: {e}")

    # 2. Check DB for client (general/null workflow)
    try:
        db_rec = (
            db.query(StageTransitionConfig)
            .filter(
                StageTransitionConfig.client_code == safe_code,
                (StageTransitionConfig.workflow_name.is_(None) | (StageTransitionConfig.workflow_name == ""))
            )
            .first()
        )
        if not db_rec:
            db_rec = db.query(StageTransitionConfig).filter(StageTransitionConfig.client_code == safe_code).first()

        if db_rec and db_rec.stages_config:
            clean = {k: v for k, v in db_rec.stages_config.items() if not k.startswith("_")}
            return clean, (safe_code != "default"), True
    except Exception as e:
        logger.warning(f"Error querying StageTransitionConfig for {safe_code}: {e}")

    # 3. Fallback to default in DB (try with workflow_name first, then general)
    if safe_code != "default":
        try:
            if wf_clean:
                db_default_wf = (
                    db.query(StageTransitionConfig)
                    .filter(
                        StageTransitionConfig.client_code == "default",
                        StageTransitionConfig.workflow_name == wf_clean
                    )
                    .first()
                )
                if db_default_wf and db_default_wf.stages_config:
                    clean = {k: v for k, v in db_default_wf.stages_config.items() if not k.startswith("_")}
                    return clean, False, True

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
                clean = {k: v for k, v in db_default.stages_config.items() if not k.startswith("_")}
                return clean, False, True
        except Exception:
            pass

    return {}, False, False


def _save_raw_config_to_db(
    db: Session,
    safe_code: str,
    stages_dict: Dict[str, Any],
    workflow_name: Optional[str] = None
):
    """Save or update transition configuration directly in PostgreSQL by client_code and workflow_name."""
    from sqlalchemy.orm.attributes import flag_modified
    wf_clean = workflow_name.strip() if workflow_name and workflow_name.strip() else None

    query = db.query(StageTransitionConfig).filter(StageTransitionConfig.client_code == safe_code)
    if wf_clean:
        query = query.filter(StageTransitionConfig.workflow_name == wf_clean)
    else:
        query = query.filter(
            (StageTransitionConfig.workflow_name.is_(None)) | (StageTransitionConfig.workflow_name == "")
        )

    db_rec = query.first()

    if db_rec:
        db_rec.stages_config = dict(stages_dict)
        db_rec.workflow_name = wf_clean
        flag_modified(db_rec, "stages_config")
        db_rec.updated_at = datetime.utcnow()
    else:
        db_rec = StageTransitionConfig(
            client_code=safe_code,
            workflow_name=wf_clean,
            stages_config=dict(stages_dict)
        )
        db.add(db_rec)
    db.commit()
    db.refresh(db_rec)


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/variables", response_model=List[dict])
def get_template_variables():
    """Return all available template placeholders and documentation."""
    return AVAILABLE_VARIABLES


@router.get("", response_model=List[CustomerSummary])
@router.get("/customers", response_model=List[CustomerSummary])
def list_transition_customers(db: Session = Depends(get_db)):
    """
    List all customers from PostgreSQL.
    Includes default template and indicators for whether customer has custom overrides in stage_transition_configs.
    """
    # 1. Fetch DB clients
    db_clients = []
    try:
        db_clients = db.query(Client).order_by(Client.company.asc()).all()
    except Exception as e:
        logger.warning(f"Could not fetch DB clients: {e}")

    client_map = {}
    for c in db_clients:
        code = (c.division or "").strip()
        name = (c.company or c.name_company or code).strip()
        if code:
            client_map[code] = name

    # 2. Inspect DB configs
    db_configs: Dict[str, dict] = {}
    try:
        all_db_cfgs = db.query(StageTransitionConfig).all()
        for cfg in all_db_cfgs:
            mtime_str = cfg.updated_at.strftime("%Y-%m-%d %H:%M") if cfg.updated_at else None
            stg_cnt = len([k for k in cfg.stages_config.keys() if not k.startswith("_")]) if cfg.stages_config else 0
            # If not yet set or higher stage count, record it
            if cfg.client_code not in db_configs or stg_cnt > db_configs[cfg.client_code]["stages_count"]:
                db_configs[cfg.client_code] = {"mtime": mtime_str, "stages_count": stg_cnt}
    except Exception as e:
        logger.warning(f"Could not fetch StageTransitionConfig from DB: {e}")

    default_info = db_configs.get("default", {"mtime": None, "stages_count": 0})

    results: List[CustomerSummary] = []

    # Always put "default" at index 0
    results.append(
        CustomerSummary(
            client_code="default",
            client_name="Default Template (Global Fallback)",
            is_custom=False,
            has_file=True,
            is_in_db="default" in db_configs,
            stages_count=default_info["stages_count"],
            last_modified=default_info["mtime"]
        )
    )

    seen_codes = {"default"}

    # Add DB clients
    for code, name in sorted(client_map.items(), key=lambda x: x[1].lower()):
        seen_codes.add(code)
        has_custom = code in db_configs
        stages_cnt = db_configs[code]["stages_count"] if has_custom else default_info["stages_count"]
        mtime = db_configs[code]["mtime"] if has_custom else None

        results.append(
            CustomerSummary(
                client_code=code,
                client_name=name,
                is_custom=has_custom,
                has_file=has_custom,
                is_in_db=has_custom,
                stages_count=stages_cnt,
                last_modified=mtime
            )
        )

    # Add DB configs not matching any known client
    for code in sorted(db_configs.keys(), key=lambda x: x.lower()):
        if code not in seen_codes:
            info = db_configs[code]
            results.append(
                CustomerSummary(
                    client_code=code,
                    client_name=f"{code} (Custom)",
                    is_custom=True,
                    has_file=True,
                    is_in_db=True,
                    stages_count=info["stages_count"],
                    last_modified=info["mtime"]
                )
            )

    return results


@router.get("/{client_code}", response_model=CustomerConfigResponse)
def get_customer_transition_config(
    client_code: str,
    workflow_name: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    Get stage transition notification settings for a specific client (or 'default')
    and optional workflow_name.
    Reads from PostgreSQL first; if not found, falls back to disk seed.
    """
    safe_code = _sanitize_code(client_code)
    wf_name = workflow_name.strip() if workflow_name and workflow_name.strip() else None

    # Get system stages
    all_stages: List[StageInfo] = []
    try:
        system_stages = (
            db.query(StageMaster)
            .filter(StageMaster.active_status == True)
            .order_by(StageMaster.id.asc())
            .all()
        )
        all_stages = [
            StageInfo(stage_name=s.stage_name, description=s.description)
            for s in system_stages
        ]
    except Exception as e:
        logger.warning(f"Could not fetch StageMaster from DB: {e}")

    # Fallback to stages from disk default if DB stages unavailable
    if not all_stages:
        default_path = _get_file_path("default")
        default_data = _read_json_file(default_path)
        all_stages = [
            StageInfo(stage_name=k)
            for k in default_data.keys()
            if not k.startswith("_")
        ]

    # Resolve customer name
    client_name = "Default Template"
    if safe_code != "default":
        try:
            client_obj = db.query(Client).filter(Client.division == safe_code).first()
            if client_obj:
                client_name = client_obj.company or client_obj.name_company or safe_code
            else:
                client_name = safe_code
        except Exception:
            client_name = safe_code

    stages_data, is_custom, is_in_db = _get_raw_config_for_client(db, safe_code, workflow_name=wf_name)
    stages_data = dict(stages_data)
    if PROJECT_CREATED_KEY not in stages_data:
        # Listed (disabled) until saved, like "Planning Approved"; not stored, so nothing is sent.
        stages_data[PROJECT_CREATED_KEY] = dict(PROJECT_CREATED_DEFAULT_ENTRY)
    for ma_key in (MA_TRIGGERED_KEY, MA_COMPLETED_KEY, *HOLD_EVENT_KEYS):
        if ma_key not in stages_data:
            stages_data[ma_key] = dict(PLAN_EVENT_DEFAULT_ENTRIES[ma_key])
    for key in PLAN_EVENT_KEYS:
        if key not in stages_data:
            # Always listed: inherits "Planning Approved" when that is configured, else the disabled default.
            stages_data[key] = plan_event_entry(stages_data, key) or dict(PLAN_EVENT_DEFAULT_ENTRIES[key])

    # Every stage of the chosen workflow is listed: a stage not configured yet gets the default transition mail
    # (TO next stage owners, CC PM + stage owners; owner and group mail come from Stage Management).
    auto_added: List[str] = []
    if wf_name and safe_code != "default":
        for st in workflow_stage_names(db, wf_name):
            if st not in stages_data:
                stages_data[st] = default_stage_entry()
                auto_added.append(st)

    # Stage owner + group email are read-only here: computed from Stage Management, not the stored JSON.
    owner_view = _stage_owner_view(db)
    empty_owner = {"stage_owner_username": None, "stage_owner_first_name": None, "stage_owner_last_name": None,
                   "stage_owner_full_name": None, "stage_owner_email": None, "stage_group_email": None,
                   "stage_client_owners": []}

    parsed_stages: Dict[str, StageEmailConfig] = {}
    for stage_name, cfg in stages_data.items():
        if isinstance(cfg, dict):
            owner = owner_view.get(stage_name)
            if owner is None and stage_name in (MA_TRIGGERED_KEY, MA_COMPLETED_KEY):
                owner = owner_view.get("Manuscript Analysis", empty_owner)
            elif owner is None:
                owner = empty_owner

            stage_subject, stage_body = _normalize_template(stage_name, cfg.get("subject", ""), cfg.get("body", ""))

            parsed_stages[stage_name] = StageEmailConfig(
                enabled=cfg.get("enabled", True),
                stage_owner_username=owner["stage_owner_username"],
                stage_owner_first_name=owner["stage_owner_first_name"],
                stage_owner_last_name=owner["stage_owner_last_name"],
                stage_owner_full_name=owner["stage_owner_full_name"],
                stage_owner_email=owner["stage_owner_email"],
                stage_group_email=owner["stage_group_email"],
                stage_client_owners=owner.get("stage_client_owners") or [],
                stage_owner_mode=None,
                custom_message=cfg.get("custom_message", ""),
                to=cfg.get("to") if isinstance(cfg.get("to"), list) else [],
                cc=cfg.get("cc") if isinstance(cfg.get("cc"), list) else [],
                subject=stage_subject,
                body=stage_body
            )

    return CustomerConfigResponse(
        client_code=safe_code,
        workflow_name=wf_name,
        client_name=client_name,
        is_custom=is_custom,
        is_in_db=is_in_db,
        stages=parsed_stages,
        all_system_stages=all_stages,
        auto_added=auto_added,
    )


@router.put("/{client_code}")
def save_customer_transition_config(
    client_code: str,
    payload: CustomerTransitionConfigUpdate,
    db: Session = Depends(get_db)
):
    """
    Save or update notification settings for a customer or the default template.
    Persists directly into PostgreSQL (stage_transition_configs table).
    """
    safe_code = _sanitize_code(client_code)
    stages_dict: Dict[str, Any] = {}

    # stage_owner_* / stage_group_email / stage_owner_mode in the payload are ignored: the stage owner and group
    # email come from Stage Management only.
    for stage_name, stage_cfg in payload.stages.items():
        normalized_subject, body_text = _normalize_template(stage_name, stage_cfg.subject or "", stage_cfg.body or "")

        stages_dict[stage_name] = {
            "enabled": stage_cfg.enabled,
            "custom_message": stage_cfg.custom_message or "",
            "to": [t.strip() for t in stage_cfg.to if t and t.strip()],
            "cc": [c.strip() for c in stage_cfg.cc if c and c.strip()],
            "subject": normalized_subject,
            "body": body_text
        }

    _save_raw_config_to_db(db, safe_code, stages_dict, workflow_name=payload.workflow_name)

    return {
        "success": True,
        "message": f"Settings for '{safe_code}' saved successfully in database.",
        "client_code": safe_code,
        "is_custom": safe_code != "default"
    }


@router.post("/{client_code}/stages")
def add_stage_to_config(
    client_code: str,
    payload: AddStagePayload,
    db: Session = Depends(get_db)
):
    """
    Add a new stage template to a customer's configuration or default template.
    Optionally registers the stage in StageMaster if requested.
    Persists into PostgreSQL.
    """
    safe_code = _sanitize_code(client_code)
    stage_name = payload.stage_name.strip()
    if not stage_name:
        raise HTTPException(status_code=400, detail="Stage name cannot be empty.")

    # 1. Optionally register in StageMaster table
    if payload.add_to_system_master:
        try:
            existing_sm = db.query(StageMaster).filter(StageMaster.stage_name == stage_name).first()
            if not existing_sm:
                new_sm = StageMaster(
                    stage_name=stage_name,
                    description=f"Workflow stage for {stage_name}",
                    roles=[],
                    processing_actions=[],
                    active_status=True
                )
                db.add(new_sm)
                db.commit()
                logger.info(f"Registered new stage in StageMaster: {stage_name}")
        except Exception as e:
            logger.warning(f"Could not register {stage_name} in StageMaster: {e}")
            db.rollback()

    # 2. Load existing config (from DB or seed fallback)
    existing, _, _ = _get_raw_config_for_client(db, safe_code)

    # Stage owner / group email are not stored here (Stage Management owns them).
    base = default_stage_entry()
    default_template = {
        "enabled": payload.enabled,
        "custom_message": payload.custom_message or base["custom_message"],
        "to": [t.strip() for t in (payload.to or base["to"]) if t and t.strip()],
        "cc": [c.strip() for c in (payload.cc or base["cc"]) if c and c.strip()],
        "subject": payload.subject or base["subject"],
        "body": payload.body or base["body"],
    }
    if stage_name == PROJECT_CREATED_KEY or stage_name in PLAN_EVENT_DEFAULT_ENTRIES:
        defaults = PLAN_EVENT_DEFAULT_ENTRIES.get(stage_name) or PROJECT_CREATED_DEFAULT_ENTRY
        default_template.update({
            "to": [t.strip() for t in (payload.to or defaults["to"]) if t and t.strip()],
            "cc": [c.strip() for c in (payload.cc or defaults["cc"]) if c and c.strip()],
            "subject": payload.subject or defaults["subject"],
            "body": payload.body or defaults["body"],
            "custom_message": payload.custom_message or "",
        })

    existing[stage_name] = default_template
    _save_raw_config_to_db(db, safe_code, existing)

    return {
        "success": True,
        "message": f"Stage '{stage_name}' added to {safe_code} transition settings.",
        "stage_name": stage_name,
        "stage_config": default_template
    }


@router.delete("/{client_code}/stages/{stage_name}")
def delete_stage_from_config(
    client_code: str,
    stage_name: str,
    disable_only: bool = False,
    db: Session = Depends(get_db)
):
    """
    Remove or disable an email notification configuration for a specific stage.
    Persists directly into PostgreSQL.
    """
    safe_code = _sanitize_code(client_code)
    existing, _, _ = _get_raw_config_for_client(db, safe_code)

    if stage_name not in existing:
        raise HTTPException(
            status_code=404,
            detail=f"Stage '{stage_name}' was not found in '{safe_code}' configuration."
        )

    if disable_only:
        if isinstance(existing[stage_name], dict):
            existing[stage_name]["enabled"] = False
        message = f"Email notifications for stage '{stage_name}' have been disabled."
    else:
        del existing[stage_name]
        message = f"Stage '{stage_name}' was removed from '{safe_code}' configuration."

    _save_raw_config_to_db(db, safe_code, existing)

    return {
        "success": True,
        "message": message,
        "stage_name": stage_name,
        "disabled": disable_only
    }


@router.post("/{client_code}/initialize")
def initialize_from_default(client_code: str, db: Session = Depends(get_db)):
    """
    Explicitly clone the default template to create a customer-specific override in PostgreSQL.
    """
    safe_code = _sanitize_code(client_code)
    if safe_code == "default":
        raise HTTPException(status_code=400, detail="Cannot initialize default from default.")

    default_stages, _, _ = _get_raw_config_for_client(db, "default")
    _save_raw_config_to_db(db, safe_code, default_stages)

    return {
        "success": True,
        "message": f"Initialized custom configuration for '{safe_code}' from default template in database.",
        "client_code": safe_code
    }


@router.delete("/{client_code}")
def delete_customer_config(client_code: str, db: Session = Depends(get_db)):
    """
    Delete a customer-specific custom configuration from PostgreSQL.
    The customer will seamlessly revert to using the default template.
    """
    safe_code = _sanitize_code(client_code)
    if safe_code == "default":
        raise HTTPException(status_code=400, detail="Cannot delete the default template.")

    deleted = False

    # 1. Delete from DB
    try:
        deleted_count = db.query(StageTransitionConfig).filter(StageTransitionConfig.client_code == safe_code).delete()
        db.commit()
        if deleted_count > 0:
            deleted = True
    except Exception as e:
        logger.error(f"Error deleting config from DB for {safe_code}: {e}")
        db.rollback()

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail=f"No custom configuration found for '{safe_code}'."
        )

    return {
        "success": True,
        "message": f"Custom configuration for '{safe_code}' removed. System will now use default template.",
        "client_code": safe_code
    }


@router.post("/send-test")
def send_test_notification(req: TestEmailRequest):
    """
    Send a test email using the currently configured subject and body templates.
    """
    if not req.to_email or "@" not in req.to_email:
        raise HTTPException(status_code=400, detail="A valid recipient email address is required.")

    sample_mapping = {var["key"]: var["sample"] for var in AVAILABLE_VARIABLES}
    rendered_subject = req.subject
    rendered_body = req.body

    for placeholder, sample_val in sample_mapping.items():
        rendered_subject = rendered_subject.replace(placeholder, sample_val)
        rendered_body = rendered_body.replace(placeholder, sample_val)

    final_subject = f"[TEST] {rendered_subject}" if not rendered_subject.startswith("[TEST]") else rendered_subject

    sample_rows = [{
        "chapter": "01",
        "stage": f"{req.stage_name or 'Manuscript Analysis'} → Editorial Assessment",
        "due_date": datetime.now().strftime("%d-%b-%Y"),
        "notes": "—"
    }]
    from app.routers.api_v2 import _prepare_transition_email_content
    plain_body, html_body = _prepare_transition_email_content(
        body_template=rendered_body,
        chapter_rows=sample_rows
    )

    try:
        send_email(
            to_email=req.to_email,
            subject=final_subject,
            text_body=plain_body,
            html_body=html_body
        )
        return {
            "success": True,
            "message": f"Test email sent to {req.to_email}.",
            "rendered_subject": final_subject,
            "rendered_body": plain_body
        }
    except Exception as e:
        logger.error(f"Failed to send test email: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to send email: {str(e)}")
