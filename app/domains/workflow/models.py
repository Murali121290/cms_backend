import enum
from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey,
    Index, Integer, JSON, String, Text, UniqueConstraint, false
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.compiler import compiles

@compiles(ARRAY, "sqlite")
def compile_array_sqlite(element, compiler, **kw):
    return "TEXT"

@compiles(BigInteger, "sqlite")
def compile_bigint_sqlite(element, compiler, **kw):
    return "INTEGER"

from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from typing import Optional

from app.database import Base


# Enums
class ProjectStatus(str, enum.Enum):
    active    = "Active"
    planning  = "Planning"
    completed = "Completed"


class ProjectPriority(str, enum.Enum):
    normal     = "Normal"
    fast_track = "Fast Track"


class ComplexityLevel(str, enum.Enum):
    low    = "Low"
    medium = "Medium"
    high   = "High"


class ChapterStatus(str, enum.Enum):
    in_progress = "In-progress"
    complete    = "complete"
    hold        = "Hold"
    in_query    = "In-query"


class PublishedStatus(str, enum.Enum):
    draft             = "Draft"
    ready_for_publish = "Ready for Publish"
    published         = "Published"
    archived          = "Archived"


# Models
class RolesMaster(Base):
    __tablename__ = "roles_master"

    __table_args__ = (
        UniqueConstraint("role_name", "team", name="uq_roles_name_team"),
    )

    id            = Column(BigInteger, primary_key=True, autoincrement=True)
    role_name     = Column(String(100), nullable=False, index=True)
    team          = Column(String(150), nullable=False)
    description   = Column(Text,        nullable=True)
    active_status = Column(Boolean,     nullable=False, default=True)
    created_at    = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    @property
    def name(self) -> str:
        # Compatibility mapping to capitalized roles for frontend/serializers
        from app.domains.auth.models import map_role_to_capitalized
        return map_role_to_capitalized(self.role_name)


class StageMaster(Base):
    __tablename__ = "stage_master"

    id               = Column(BigInteger, primary_key=True, autoincrement=True)
    stage_name       = Column(String(100), unique=True, nullable=False, index=True)
    description      = Column(Text, nullable=True)
    owner_designation = Column(String(100), nullable=True)                          # e.g., "Team Lead - LE"
    group_email      = Column(String(255), nullable=True)                           # team distribution list for hand-off emails
    # Named stage owner (username) who receives every stage email; "__project_pm__" = the project's PM (alembic 0088)
    owner_username   = Column(String(100), nullable=True)
    # Stage owner per client {client_code: username}; overrides owner_username for that client's projects (alembic 0089)
    client_owners    = Column(JSON, nullable=False, default=dict, server_default="{}")
    sla_level1     = Column(Integer,           nullable=True)                        # SLA in days for Level 1
    sla_level2       = Column(Integer,           nullable=True)                        # SLA in days for Level 2
    sla_level3       = Column(Integer,           nullable=True)                        # SLA in days for Level 3
    sla_level4       = Column(Integer,           nullable=True)                        # SLA in days for Level 4
    sla_level5       = Column(Integer,           nullable=True)                        # SLA in days for Level 5
    pages_level1     = Column(Integer,           nullable=True)                        # Pages capacity/norm for Level 1
    pages_level2     = Column(Integer,           nullable=True)                        # Pages capacity/norm for Level 2
    pages_level3     = Column(Integer,           nullable=True)                        # Pages capacity/norm for Level 3
    pages_level4     = Column(Integer,           nullable=True)                        # Pages capacity/norm for Level 4
    pages_level5     = Column(Integer,           nullable=True)                        # Pages capacity/norm for Level 5
    # TAT rule {kind, levels, ...} (app.services.tat); NULL = derived from sla_level*/pages_level* (alembic 0091)
    tat_rule         = Column(JSON,              nullable=True)
    # TAT per client {client_code: tat_rule}; overrides tat_rule for that client's projects (alembic 0091)
    client_tat       = Column(JSON,              nullable=False, default=dict, server_default="{}")
    roles           = Column(ARRAY(String),     nullable=False, server_default="{}")  # array of role names
    processing_actions = Column(ARRAY(String),   nullable=False, server_default="{}")  # array of processing action keys
    # [{key, label, kind: confirm|question}] shown when handing a chapter back in this stage; [] = generic list
    handback_checklist = Column(JSON,            nullable=False, default=list, server_default="[]")
    # Single-person stage: no assign / hand back / QA — the stage owner moves chapters straight on (alembic 0082)
    direct_move      = Column(Boolean,           nullable=False, default=False, server_default=false())
    # Default stage group on the planning page (e.g. "Revise 1"); a workflow can override it (alembic 0101)
    stage_group      = Column(String(100),       nullable=True)
    # Client codes this stage is for (clients.division); [] = every client (alembic 0102)
    clients          = Column(JSON,              nullable=False, default=list, server_default="[]")
    # A repeated stage ("Design correction · Round 2"): the original's name and the round number (alembic 0103)
    round_of         = Column(String(100),       nullable=True)
    # Instruction Sheet / Query Form stage this stage counts as ("First Proof"); NULL = from its stage group (alembic 0104)
    form_stage       = Column(String(50),        nullable=True)
    round_no         = Column(Integer,           nullable=True)
    # Runs before the workflow, in parallel with MA on the same input files (CE assessment; alembic 0111)
    parallel_with_ma = Column(Boolean,           nullable=False, default=False, server_default=false())
    active_status    = Column(Boolean,           nullable=False, default=True)
    created_at       = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class StageDetail(Base):
    __tablename__ = "stages_details"

    __table_args__ = (
        CheckConstraint("planned_end_date IS NULL OR planned_start_date IS NULL OR planned_end_date >= planned_start_date", name="ck_stage_detail_planned_end_after_start"),
        CheckConstraint("actual_end_date IS NULL OR actual_start_date IS NULL OR actual_end_date >= actual_start_date",     name="ck_stage_detail_actual_end_after_start"),
        CheckConstraint("sla >= 0",         name="ck_stage_detail_sla_non_negative"),
        CheckConstraint("stage_level >= 0", name="ck_stage_detail_level_non_negative"),
        # Created on existing databases by alembic 0072 / the startup DDL in app.main
        Index("ix_stages_details_assignee", "assignee_name"),
        Index("ix_stages_details_stage_status", "stage_name", "stage_status"),
        Index("ix_stages_details_project_chapter", "project", "chapters"),
        Index("ix_stages_details_stage_end", "stage_name", "actual_end_date"),
        Index("ix_stages_details_stage_custody", "stage_name", "custody_status"),
        Index("ix_stages_details_qa_assignee", "qa_assignee"),
    )

    id                    = Column(BigInteger,  primary_key=True, autoincrement=True)
    client                = Column(String(150), nullable=False)
    project               = Column(String(200), nullable=False)
    chapters              = Column(String(100), nullable=False)
    project_manager_name  = Column(String(150), ForeignKey("users.username",                          ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    assignee_name         = Column(String(150), ForeignKey("users.username",                          ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    planned_start_date    = Column(DateTime(timezone=True), nullable=True)
    planned_end_date      = Column(DateTime(timezone=True), nullable=True)
    actual_start_date     = Column(DateTime(timezone=True), nullable=True)
    actual_end_date       = Column(DateTime(timezone=True), nullable=True)
    stage_name            = Column(String(100), ForeignKey("stage_master.stage_name",                  ondelete="RESTRICT",  onupdate="CASCADE"), nullable=False)
    total_time_taken      = Column(Float,       nullable=True)
    workflow              = Column(Text,        nullable=False, default="Workflow1")
    complexity_level      = Column(String(20),  nullable=True)
    stage_level           = Column(Integer,     nullable=True)
    sla                   = Column(Integer,     nullable=True)
    stage_status          = Column(String(20),  nullable=False, default="In-progress")
    delayed               = Column(Boolean,     nullable=False, default=False)
    delay_days            = Column(Integer,     nullable=True)
    remarks               = Column(Text,        nullable=True)
    history               = Column(JSON,        nullable=True, default=list)
    # Stage custody lifecycle (alembic 0073). custody_status may be NULL on rows written before the
    # migration; app.domains.workflow.custody.effective_custody() derives it from the legacy fields.
    custody_status        = Column(String(30),  nullable=True, default="unassigned")
    assigned_by           = Column(String(150), nullable=True)
    # QA person for this stage row: gets the chapter automatically at hand-back and reviews it (alembic 0077).
    qa_assignee           = Column(String(150), ForeignKey("users.username", ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    assignment_notes      = Column(Text,        nullable=True)
    handback_notes        = Column(Text,        nullable=True)
    handback_at           = Column(DateTime(timezone=True), nullable=True)
    qa_approved_by        = Column(String(150), nullable=True)
    qa_approved_at        = Column(DateTime(timezone=True), nullable=True)
    rework_notes          = Column(Text,        nullable=True)
    rework_count          = Column(Integer,     nullable=False, default=0, server_default="0")
    priority              = Column(String(10),  nullable=False, default="Normal", server_default="Normal")
    created_at            = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at            = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ChapterHold(Base):
    """A hold on one chapter (scope "chapter") or on a whole project (scope "project", chapters NULL).

    Open while resolved_at is NULL. Holding never changes planned dates; resuming re-plans the not-completed
    stages (only that chapter, or every chapter of the project). Kept as history (alembic 0093).
    """
    __tablename__ = "chapter_holds"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    scope           = Column(String(10),  nullable=False, default="chapter")
    project         = Column(String(200), nullable=False, index=True)
    chapters        = Column(String(100), nullable=True)
    stage_name      = Column(String(255), nullable=True)   # stage the chapter was in when held
    reason          = Column(Text,        nullable=False)
    prev_status     = Column(String(50),  nullable=True)   # chapter / project status before the hold
    held_by         = Column(String(150), nullable=True)
    held_at         = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_by     = Column(String(150), nullable=True)
    resolved_at     = Column(DateTime(timezone=True), nullable=True)
    resume_date     = Column(DateTime(timezone=True), nullable=True)
    resolution_note = Column(Text,        nullable=True)


class WorkflowMaster(Base):
    __tablename__ = "workflow_master"

    id             = Column(Integer,  primary_key=True, autoincrement=True)
    workflow_name  = Column(String(255), nullable=False, index=True)
    stage_name     = Column(String(255), nullable=False)
    previous_stage = Column(String(255), nullable=True)
    next_stage     = Column(String(255), nullable=True)
    description    = Column(String(500), nullable=True)
    division_codes = Column(JSON,        nullable=False, default=list)
    active_status  = Column(Boolean,  nullable=False, default=True)
    # Track this workflow is for: manuscript | art | design | sample; None = any (older workflows). alembic 0095
    track          = Column(String(20),  nullable=True)
    # A private copy made for one project when its PM added / removed stages after the plan was approved
    # (hidden from Workflow Management and the pickers). alembic 0096
    project_code   = Column(String(100), nullable=True, index=True)
    base_workflow  = Column(String(255), nullable=True)
    # This workflow's group for the stage; NULL = StageMaster.stage_group (alembic 0101)
    stage_group    = Column(String(100), nullable=True)
    # Project types this workflow is chosen for after MA, e.g. ["FULL_SERVICE", "REPRINT"]; same on every row (0101)
    project_types  = Column(JSON,        nullable=False, default=list, server_default="[]")
    created_at     = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at     = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ChapterInfo(Base):
    __tablename__ = "chapter_details"

    id                     = Column(BigInteger, primary_key=True, autoincrement=True)
    client                 = Column(String(150), nullable=False)
    project                = Column(String(200), nullable=False)
    chapters               = Column(String(100), nullable=False)
    chapter_title          = Column(Text,        nullable=True)
    project_manager_name   = Column(String(150), ForeignKey("users.username",          ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    due_date               = Column(DateTime(timezone=True), nullable=True)
    stage_name             = Column(String(100), ForeignKey("stage_master.stage_name",  ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    current_assignee_name  = Column(String(150), ForeignKey("users.username",          ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    status                 = Column(String(20),  nullable=False, default="In-progress")
    complexity_level       = Column(String(20),  nullable=True,  default="Medium")
    stage_level            = Column(Integer,     nullable=True,  default=1)
    workflow               = Column(Text,        nullable=False, default="Workflow1")
    published_status       = Column(String(30),  nullable=False, default="Draft")
    remarks                = Column(Text,        nullable=True)
    manuscript_pages       = Column(Integer,     nullable=True)
    word_count             = Column(Integer,     nullable=True)
    priority               = Column(String(20),  nullable=False, default="Normal")
    revision               = Column(Integer,     nullable=False, default=1, server_default='1')
    delayed_stages         = Column(String,      nullable=True)  # JSON stored as text
    # Counts the stage TATs need {proof_pages, counts: {key: n}, corrections: {stage: n}} (alembic 0091)
    tat_counts             = Column(JSON,        nullable=True)
    # Share path + note the PM gave the MA team for an Inputs batch (alembic 0092; instructions only)
    input_path             = Column(Text,        nullable=True)
    input_note             = Column(Text,        nullable=True)
    created_at            = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at             = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    project_rel = relationship("Project", primaryjoin="Project.project_code == ChapterInfo.project", foreign_keys="[ChapterInfo.project]", back_populates="chapters")
    files = relationship("File", back_populates="chapter", cascade="all, delete-orphan")

    # Compatibility properties for WMS chapters table
    @property
    def project_id(self) -> Optional[int]:
        return self.project_rel.id if self.project_rel else None

    @property
    def number(self) -> str:
        return self.chapters

    @number.setter
    def number(self, val: str):
        self.chapters = val

    @property
    def title(self) -> Optional[str]:
        return self.chapter_title

    @title.setter
    def title(self, val: Optional[str]):
        self.chapter_title = val

    @property
    def art_count(self) -> int:
        # The Art folder; while it is still empty, the art received in the Input folder ("Art Input")
        art = sum(1 for f in self.files if f.category == "Art")
        return art or sum(1 for f in self.files if f.category == "Art Input")

    @property
    def xml_status(self) -> Optional[str]:
        """Derive XML validation status from uploaded files.
        - None      → no XML file present
        - 'pending' → XML present but no .log file yet
        - 'valid'   → .log has no error/invalid markers
        - 'invalid' → .log contains error/invalid markers
        """
        import os
        xml_files = [f for f in self.files if f.category == "XML" and f.filename.lower().endswith(".xml")]
        if not xml_files:
            return None
        # Pick the latest XML file
        xml_file = sorted(xml_files, key=lambda f: f.uploaded_at)[-1]
        base = os.path.splitext(xml_file.filename)[0]
        log_files = [f for f in self.files if f.filename == f"{base}.log"]
        if not log_files:
            return "pending"
        log_file = sorted(log_files, key=lambda f: f.uploaded_at)[-1]
        if log_file.path:
            from app.services.file_service import UPLOAD_DIR
            full_path = os.path.join(UPLOAD_DIR, log_file.path) if not os.path.isabs(log_file.path) else log_file.path
            if os.path.exists(full_path):
                try:
                    content = open(full_path, encoding="utf-8", errors="ignore").read()
                    content_upper = content.upper()
                    # Explicit pass marker written by the DTD validator (e.g. "? VALIDATION PASSED")
                    if "VALIDATION PASSED" in content_upper:
                        return "valid"
                    # Explicit fail/skip markers
                    if "VALIDATION FAILED" in content_upper or "VALIDATION SKIPPED" in content_upper:
                        return "invalid"
                    # Fallback: any line prefixed "ERROR:" is a failure
                    if any(line.strip().lower().startswith("error") for line in content.splitlines()):
                        return "invalid"
                    # Log exists but no clear marker yet
                    return "pending"
                except Exception:
                    pass
        return "pending"

    @property
    def indesign_status(self) -> Optional[str]:
        """Returns 'generated' if an .indd/.idml file exists in the InDesign/Indesign category."""
        import os
        from app.services.file_service import UPLOAD_DIR
        for f in self.files:
            cat = (f.category or "").strip().lower()
            fname = (f.filename or "").strip().lower()
            if cat in ("indesign", "design", "template") or fname.endswith((".indd", ".idml", ".indt")):
                if f.path:
                    full = os.path.join(UPLOAD_DIR, f.path) if not os.path.isabs(f.path) else f.path
                    if os.path.exists(full):
                        return "generated"
                    # Fallback for Linux case-sensitive directory mismatch (InDesign vs Indesign)
                    alt = full.replace("/InDesign/", "/Indesign/") if "/InDesign/" in full else full.replace("/Indesign/", "/InDesign/")
                    if os.path.exists(alt):
                        return "generated"
                    # Return generated if file record exists in database
                    return "generated"
        return None

    @property
    def final_delivery_status(self) -> Optional[str]:
        """Returns 'generated' if any file exists in the Misc (Final delivery) category (and on disk)."""
        import os
        from app.services.file_service import UPLOAD_DIR
        for f in self.files:
            if f.category.lower() in ("misc", "final delivery", "miscellaneous"):
                if f.path:
                    full = os.path.join(UPLOAD_DIR, f.path) if not os.path.isabs(f.path) else f.path
                    if os.path.exists(full):
                        return "generated"
        return None

    @property
    def style_status(self) -> Optional[str]:
        """Derive style validation status from uploaded files.
        - None      → no style report file present
        - 'valid'   → compliance is 100% (PASS)
        - 'invalid' → compliance is < 100% (FAIL or WARNING)
        """
        import os
        from app.services.file_service import UPLOAD_DIR
        report_files = [f for f in self.files if f.category == "Manuscript" and f.filename.lower().endswith("_style_report.html")]
        if not report_files:
            return None
        report_file = sorted(report_files, key=lambda f: f.uploaded_at)[-1]
        if report_file.path:
            full_path = os.path.join(UPLOAD_DIR, report_file.path) if not os.path.isabs(report_file.path) else report_file.path
            if os.path.exists(full_path):
                try:
                    content = open(full_path, encoding="utf-8", errors="ignore").read()
                    if 'gauge-status tag-allowed">PASS' in content:
                        return "valid"
                    else:
                        return "invalid"
                except Exception:
                    pass
        return "pending"

    @property
    def design_match_status(self) -> Optional[str]:
        """Derive design template style match status from uploaded files or background jobs.
        - None      → no style match report file present
        - 'valid'   → PASS
        - 'invalid' → FAIL
        - 'pending' → job currently processing
        """
        import os
        import json
        from app.services.file_service import UPLOAD_DIR
        from app.models import ProcessingJob
        from app.database import SessionLocal

        file_ids = [f.id for f in self.files if f.category == "Manuscript"]
        if file_ids:
            db = SessionLocal()
            try:
                job = db.query(ProcessingJob).filter(
                    ProcessingJob.file_id.in_(file_ids),
                    ProcessingJob.process_type == "style_match_design"
                ).order_by(ProcessingJob.created_at.desc()).first()
                if job and job.status == "processing":
                    return "pending"
            except Exception:
                pass
            finally:
                db.close()

        report_files = [f for f in self.files if f.category == "Manuscript" and (f.filename.lower().endswith("_style_match_report.json") or f.filename.lower().endswith("_style_match_report.html"))]
        if not report_files:
            return None
        report_file = sorted(report_files, key=lambda f: f.uploaded_at)[-1]
        if report_file.path:
            full_path = os.path.join(UPLOAD_DIR, report_file.path) if not os.path.isabs(report_file.path) else report_file.path
            if os.path.exists(full_path):
                try:
                    if full_path.endswith(".json"):
                        with open(full_path, "r", encoding="utf-8") as jf:
                            data = json.load(jf)
                            if data.get("status") == "PASS":
                                return "valid"
                            else:
                                return "invalid"
                    else:
                        content = open(full_path, encoding="utf-8", errors="ignore").read()
                        if 'badge-pass">PASS' in content or '>PASS</span>' in content:
                            return "valid"
                        else:
                            return "invalid"
                except Exception:
                    pass
        return "pending"

    @property
    def structuring_status(self) -> Optional[str]:
        """Derive structuring status from processing jobs or files.
        - None        → no structuring job or file present
        - 'completed' → structuring completed successfully
        - 'pending'   → structuring job is running/processing
        - 'failed'    → structuring job failed
        """
        from app.models import ProcessingJob
        from app.database import SessionLocal
        
        file_ids = [f.id for f in self.files if f.category == "Manuscript"]
        if not file_ids:
            return None
            
        db = SessionLocal()
        try:
            job = db.query(ProcessingJob).filter(
                ProcessingJob.file_id.in_(file_ids),
                ProcessingJob.process_type == "structuring"
            ).order_by(ProcessingJob.created_at.desc()).first()
            if job:
                if job.status == "processing":
                    return "pending"
                elif job.status == "completed":
                    return "completed"
                elif job.status in ("failed", "error"):
                    return "failed"
        except Exception:
            pass
        finally:
            db.close()
            
        # Fallback to check file presence
        for f in self.files:
            if f.category == "Manuscript":
                if "_processed.docx" in f.filename.lower() or "_structured.docx" in f.filename.lower():
                    return "completed"
                    
        return None

    @property
    def art_status(self) -> Optional[str]:
        """Derive art validation status from uploaded files.
        - None      -> no art report file present
        - 'no_art'  -> chapter has 0 figures and captions
        - 'valid'   -> 0 missing files and 0 warnings (PASS)
        - 'warning' -> missing files or warnings exist
        """
        import os
        from app.services.file_service import UPLOAD_DIR
        report_files = [f for f in self.files if f.filename.lower().endswith("_art_validation_report.html")]
        if not report_files:
            return None
        report_file = sorted(report_files, key=lambda f: f.uploaded_at)[-1]
        if report_file.path:
            full_path = os.path.join(UPLOAD_DIR, report_file.path) if not os.path.isabs(report_file.path) else report_file.path
            if os.path.exists(full_path):
                try:
                    content = open(full_path, encoding="utf-8", errors="ignore").read()
                    if 'There is no art and caption in this chapter' in content or ('Docx Figures' in content and 'val" style="color: #0284c7;">0</div>' in content and 'val" style="color: #dc2626;">0</div>' in content and 'val" style="color: #d97706;">0</div>' in content):
                        return "no_art"
                    elif 'Missing Art' in content and 'val" style="color: #dc2626;">0</div>' in content and 'Unreferenced Art' in content and 'val" style="color: #d97706;">0</div>' in content:
                        return "valid"
                    else:
                        return "warning"
                except Exception:
                    pass
        return None


class StageTransitionConfig(Base):
    __tablename__ = "stage_transition_configs"

    id = Column(Integer, primary_key=True, index=True)
    client_code = Column(String(100), index=True, nullable=False)
    workflow_name = Column(String(255), index=True, nullable=True)
    stages_config = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

