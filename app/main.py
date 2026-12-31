from app.core.paths import ensure_runtime_dirs
ensure_runtime_dirs()

import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from app.domains.auth import api_v1 as users
from app.domains.files import api_v1 as files
from app.domains.projects import api_v1 as projects
from app.domains.workflow import api_v1 as workflow
from app.routers import web as routers_web
from app.routers import api_v2
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.PROJECT_NAME)

app.mount("/static", StaticFiles(directory="app/static"), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# UI Router (Root) - Legacy SSR pages
app.include_router(routers_web.router, tags=["Web UI"])
from app.routers import d2id as d2id_router
app.include_router(d2id_router.router)

# API Routers
from app.routers import language_edit
app.include_router(language_edit.router)
from app.routers import term_lists
app.include_router(term_lists.router)
app.include_router(api_v2.router, prefix="/api/v2", tags=["API v2"])
from app.routers import workspace_v2
app.include_router(workspace_v2.router)  # /api/v2/workspace — stage custody lifecycle + schedule
from app.routers import file_locks
app.include_router(file_locks.router, prefix="/api/v2", tags=["File Locks"])  # download-with-lock, editor sessions
from app.routers import chapter_folders
app.include_router(chapter_folders.router, prefix="/api/v2", tags=["Chapter Folders"])  # sub-folders inside chapter categories
from app.routers import file_naming
app.include_router(file_naming.router, prefix="/api/v2", tags=["File Naming Formats"])
from app.routers import ma_inputs
app.include_router(ma_inputs.router, prefix="/api/v2", tags=["MA Inputs"])
from app.routers import stage_import as stage_import_router
app.include_router(stage_import_router.router, prefix="/api/v2", tags=["Stage Import"])
from app.routers import reports_ops
app.include_router(reports_ops.router, prefix="/api/v2")  # /api/v2/reports/ops — role-scoped Operations report
from app.routers import project_tracks
app.include_router(project_tracks.router, prefix="/api/v2")  # samples, trial projects, stage edits after approval
from app.domains.project_forms import router as project_forms_router
app.include_router(project_forms_router.router, prefix="/api/v2")  # Instruction Sheet + Query Form


@app.on_event("startup")
async def start_file_lock_sweeper():
    """Close editor locks whose browser stopped sending heartbeats (crash, closed laptop)."""
    import asyncio
    app.state.file_lock_sweeper = asyncio.create_task(file_locks.sweeper_loop())

app.include_router(users.router, prefix=f"{settings.API_V1_STR}/users", tags=["Users"])
app.include_router(projects.router, prefix=f"{settings.API_V1_STR}/projects", tags=["Projects"])
app.include_router(files.router, prefix=f"{settings.API_V1_STR}/files", tags=["Files"])
# Processing Router
from app.routers import processing
app.include_router(processing.router, prefix=f"{settings.API_V1_STR}/processing", tags=["Processing"])
# Structuring (Book Styler) Router
from app.routers import structuring
app.include_router(structuring.router, prefix=f"{settings.API_V1_STR}", tags=["Structuring"])
# WOPI Router (LibreOffice Online / Collabora)
from app.integrations.wopi import router as wopi
app.include_router(wopi.router, tags=["WOPI"])
# WebDAV Router (MS Word desktop integration)
from app.integrations.webdav import router as webdav_router
app.include_router(webdav_router.router, prefix="/webdav", tags=["WebDAV"])

# Workflow & Clients Routers (WMS Integration)
app.include_router(workflow.router, tags=["Workflow"])
from app.domains.workflow.transition_settings_api import router as transition_settings_router
app.include_router(transition_settings_router)

# Document Conversion Router
from app.routers import conversion
app.include_router(conversion.router, prefix=f"{settings.API_V1_STR}", tags=["Conversion"])

# Document Conversion Router
from app.routers import conversion
app.include_router(conversion.router, prefix=f"{settings.API_V1_STR}", tags=["Conversion"])

# Post Production Router (Word Conversion)
from app.domains.post_prod.word_conversion.api_v1 import router as post_prod_router
app.include_router(post_prod_router, prefix="/api/v2", tags=["Post Production"])

# CSS Matcher Router
from app.domains.post_prod.css_matcher import router as css_matcher
app.include_router(css_matcher, prefix="/api/v2", tags=["CSS Matcher"])

# Word Conversion Router
from app.domains.post_prod.word_conversion.router import router as word_conversion_router
app.include_router(word_conversion_router, prefix="/api/v2", tags=["Word Conversion"])

# EPUB Validator Router
from app.domains.post_prod.epub_validator import router as epub_validator
app.include_router(epub_validator, prefix="/api/v2", tags=["EPUB Validator"])

# PPT Builder Router
from app.domains.post_prod.ppt_builder import router as ppt_builder
app.include_router(ppt_builder, prefix="/api/v2", tags=["PPT Builder"])

# EOC/EOL Question Validator Router (Backlist Hub)
from app.domains.post_prod.eoc_validator import router as eoc_validator
app.include_router(eoc_validator, prefix="/api/v2", tags=["EOC Validator"])

# EOC Builder Router (Backlist Hub)
from app.domains.post_prod.eoc_builder import router as eoc_builder
app.include_router(eoc_builder, prefix="/api/v2", tags=["EOC Builder"])

# EC Tool Router (Word chapters → WK MS / Art / Permissions Log)
from app.domains.post_prod.ec_tool.router import router as ec_tool_router
app.include_router(ec_tool_router, prefix="/api/v2", tags=["WKH EC Tool"])
from app.domains.post_prod.ec_tool.projects_api import router as ec_tool_projects_router
app.include_router(ec_tool_projects_router, prefix="/api/v2", tags=["WKH EC Tool"])
from app.domains.post_prod.ec_tool.review_api import router as ec_tool_review_router
app.include_router(ec_tool_review_router, prefix="/api/v2", tags=["WKH EC Tool"])

# XML Conversion Router
from app.domains.post_prod.xml_conversion.router import router as xml_conversion_router
app.include_router(xml_conversion_router, prefix="/api/v2/post-prod", tags=["XML Conversion"])

# Journal Production Router
from app.domains.journals.router import router as journals_router
app.include_router(journals_router, prefix="/api/v2", tags=["Journal Production"])
app.include_router(journals_router, prefix="/api", tags=["Journal Production Fallback"], include_in_schema=False)

# Books on Demand Router
from app.domains.books_on_demand.router import router as bod_router
app.include_router(bod_router, prefix="/api/v2/bod", tags=["Books on Demand"])
app.include_router(bod_router, prefix="/api/bod", tags=["Books on Demand Fallback"], include_in_schema=False)
# Web PDF Processor Router
from app.domains.post_prod.web_pdf_processor.router import router as web_pdf_processor
app.include_router(web_pdf_processor, prefix="/api/v2", tags=["Web PDF Processor"])

# Book estimation (Estimation team → PM)
from app.domains.estimation.router import router as estimation_router
app.include_router(estimation_router, prefix="/api/v2")

@app.get("/")
def read_root():
    return {"message": "Welcome to the Publishing CMS API"}

@app.on_event("startup")
def init_data():
    import os
    env = os.getenv("ENVIRONMENT", "development").lower()
    if env in ("production", "staging") and settings.SECRET_KEY in (
        "changeme_in_production_secret_key_12345",
        "dev-secret-key-please-change-in-production"
    ):
        raise ValueError("SECRET_KEY must be changed from the default value in production/staging environments!")

    from app.database import SessionLocal, Base, engine
    import app.models
    from app.domains.post_prod.word_conversion.models import PostProdProject, PostProdChapter
    from app.domains.workflow.models import RolesMaster
    from sqlalchemy import text
    db = SessionLocal()
    try:
        # Use advisory lock on PostgreSQL to serialize initialization across concurrent workers
        if db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(424242);"))
            
        # Dynamically add columns if they don't exist
        try:
            db.execute(text("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS complexity VARCHAR(50);"))
            db.commit()
        except Exception:
            db.rollback()

        try:
            db.execute(text("ALTER TABLE processing_jobs ADD COLUMN IF NOT EXISTS priority INTEGER DEFAULT 0 NOT NULL;"))
            db.commit()
        except Exception:
            db.rollback()

        try:
            db.execute(text("ALTER TABLE processing_jobs ADD COLUMN IF NOT EXISTS options TEXT;"))
            db.commit()
        except Exception:
            db.rollback()

        for col in ["project_code", "chapter_number", "filename"]:
            try:
                db.execute(text(f"ALTER TABLE processing_jobs ADD COLUMN IF NOT EXISTS {col} TEXT;"))
                db.commit()
            except Exception:
                db.rollback()

        # CE checklist settings on stylesheets (alembic 0060); added here too so the
        # stylesheet queries keep working before the migration has been run.
        for col in ["ce_rules", "style_profile"]:
            try:
                db.execute(text(f"ALTER TABLE project_stylesheets ADD COLUMN IF NOT EXISTS {col} VARCHAR DEFAULT '{{}}';"))
                db.commit()
            except Exception:
                db.rollback()

        try:
            db.execute(text("ALTER TABLE users ALTER COLUMN team DROP NOT NULL;"))
            db.execute(text("ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS owner_designation VARCHAR(100);"))
            db.execute(text("UPDATE stage_master SET owner_designation = 'Team Lead - LE' WHERE stage_name = 'Language Editing' AND (owner_designation IS NULL OR owner_designation = '');"))
            db.commit()
        except Exception:
            db.rollback()

        try:
            from app.domains.workflow.models import StageTransitionConfig
            from app.domains.workflow.transition_settings_api import EVENT_TEMPLATE_KEYS
            from sqlalchemy.orm.attributes import flag_modified
            configs = db.query(StageTransitionConfig).all()
            for cfg in configs:
                if cfg.stages_config and isinstance(cfg.stages_config, dict):
                    cfg_mod = False
                    for s_name, s_data in cfg.stages_config.items():
                        if isinstance(s_data, dict) and s_name not in EVENT_TEMPLATE_KEYS:
                            old_subj = s_data.get("subject", "")
                            if old_subj and ("[" in old_subj or "Chapter" in old_subj):
                                s_data["subject"] = "{client_name}-- {project_code} - {stage_transition} | Stage Transition Notification"
                                cfg_mod = True
                            old_body = s_data.get("body", "")
                            if old_body and ("Project Name: [" in old_body or (old_body.find("Project Name:") != -1 and old_body.find("Client Name:") != -1 and old_body.find("Project Name:") < old_body.find("Client Name:"))):
                                s_data["body"] = (
                                    "Hi,\n\n"
                                    "Below Files are Completed {current_stage} for your review and processing.\n\n"
                                    "Client Name: {client_name}\n\n"
                                    "Project Name: {project_code}\n\n"
                                    "{chapter_table}\n\n"
                                    "Regards,\n"
                                    "S4C Ninja Inkflow Team\n\n"
                                    "Note : This is an automated mail and please do not reply."
                                )
                                cfg_mod = True
                    if cfg_mod:
                        flag_modified(cfg, "stages_config")
            db.commit()
        except Exception:
            db.rollback()

        # Plan emails: copy an existing "Planning Approved" entry into "Project Launch", "Chapter Batch Planned",
        # "Art Batch Planned" and "Plan Updated" (same enabled state). Idempotent; never overwrites a stored key.
        try:
            from app.domains.workflow.transition_settings_api import migrate_planning_event_templates
            migrate_planning_event_templates(db)
        except Exception as e:
            db.rollback()
            logging.getLogger(__name__).warning("Plan email template upgrade failed: %s", e)

        # Workspace redesign (alembic 0072 + 0073). Kept here too so the app works before the
        # migrations run. The unique (project, chapters, stage_name) index is migration-only because
        # it needs the duplicate pre-check.
        if db.bind.dialect.name == "postgresql":
            for stmt in [
                "ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS group_email VARCHAR(255)",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS custody_status VARCHAR(30)",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS assigned_by VARCHAR(150)",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS assignment_notes TEXT",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS handback_notes TEXT",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS handback_at TIMESTAMPTZ",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS qa_approved_by VARCHAR(150)",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS qa_approved_at TIMESTAMPTZ",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS rework_notes TEXT",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS rework_count INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE stages_details ADD COLUMN IF NOT EXISTS priority VARCHAR(10) NOT NULL DEFAULT 'Normal'",
                "UPDATE stages_details SET custody_status = CASE WHEN stage_status = 'Completed' THEN 'transitioned' "
                "WHEN COALESCE(assignee_name, '') <> '' THEN 'in_progress' ELSE 'unassigned' END WHERE custody_status IS NULL",
                "CREATE INDEX IF NOT EXISTS ix_stages_details_assignee ON stages_details (assignee_name)",
                "CREATE INDEX IF NOT EXISTS ix_stages_details_stage_status ON stages_details (stage_name, stage_status)",
                "CREATE INDEX IF NOT EXISTS ix_stages_details_project_chapter ON stages_details (project, chapters)",
                "CREATE INDEX IF NOT EXISTS ix_stages_details_stage_end ON stages_details (stage_name, actual_end_date)",
                "CREATE INDEX IF NOT EXISTS ix_stages_details_stage_custody ON stages_details (stage_name, custody_status)",
                # File lock sessions (alembic 0074); the table itself comes from create_all below.
                "ALTER TABLE files ADD COLUMN IF NOT EXISTS lock_kind VARCHAR(30)",
                "ALTER TABLE files ADD COLUMN IF NOT EXISTS active_lock_session_id INTEGER",
                # BOD CSS Match HTML report column (alembic 0083)
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS css_report_filepath VARCHAR(1024)",
                # BOD CSV manifest columns (alembic 0086)
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS title VARCHAR(500)",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS titel",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS author VARCHAR(500)",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS autor",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS publisher VARCHAR(255)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS bod_country VARCHAR(100)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS type VARCHAR(100)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS client VARCHAR(100)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS version VARCHAR(50)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS doi VARCHAR(255)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS priority VARCHAR(50)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS width VARCHAR(50)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS height VARCHAR(50)",
                "ALTER TABLE bod_csv_entries ADD COLUMN IF NOT EXISTS easytaz VARCHAR(50)",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS breite",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS hoehe",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS pages",
                "ALTER TABLE bod_csv_entries DROP COLUMN IF EXISTS pdf_type",
                # BOD jobs CSV metadata columns (alembic 0086)
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS title VARCHAR(500)",
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS author VARCHAR(500)",
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS publisher VARCHAR(255)",
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS bod_country VARCHAR(100)",
                "ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS version VARCHAR(50)",
                # Chapter sub-folders + PDF page count (alembic 0087; FK added by the migration)
                "ALTER TABLE files ADD COLUMN IF NOT EXISTS folder_id INTEGER",
                "ALTER TABLE files ADD COLUMN IF NOT EXISTS page_count INTEGER",
                # Stage owner per client {client_code: username} (alembic 0089)
                "ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS client_owners JSON NOT NULL DEFAULT '{}'",
                # Stage TAT rules (alembic 0091)
                "ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS tat_rule JSON",
                "ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS client_tat JSON NOT NULL DEFAULT '{}'",
                "ALTER TABLE chapter_details ADD COLUMN IF NOT EXISTS tat_counts JSON",
                # Project intake: path + note the PM gave the MA team (alembic 0092)
                "ALTER TABLE chapter_details ADD COLUMN IF NOT EXISTS input_path TEXT",
                "ALTER TABLE chapter_details ADD COLUMN IF NOT EXISTS input_note TEXT",
            ]:
                try:
                    db.execute(text(stmt))
                    db.commit()
                except Exception:
                    db.rollback()

            # Direct-move stages (alembic 0082): seeded only when the column is first created.
            try:
                has_direct = db.execute(text(
                    "SELECT 1 FROM information_schema.columns WHERE table_name = 'stage_master' AND column_name = 'direct_move'"
                )).first()
                if not has_direct:
                    db.execute(text("ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS direct_move BOOLEAN NOT NULL DEFAULT false"))
                    db.execute(text("UPDATE stage_master SET direct_move = true "
                                    "WHERE LOWER(stage_name) IN ('job initiation', 'manuscript analysis')"))
                    db.commit()
            except Exception as e:
                db.rollback()
                logging.getLogger(__name__).warning("direct_move column setup failed: %s", e)

            # Named stage owner (alembic 0088): backfilled only when the column is first created.
            try:
                has_owner_username = db.execute(text(
                    "SELECT 1 FROM information_schema.columns WHERE table_name = 'stage_master' AND column_name = 'owner_username'"
                )).first()
                if not has_owner_username:
                    from app.domains.workflow.access import backfill_stage_owner_usernames
                    db.execute(text("ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS owner_username VARCHAR(100)"))
                    backfill_stage_owner_usernames(db)
                    db.commit()
            except Exception as e:
                db.rollback()
                logging.getLogger(__name__).warning("owner_username column setup failed: %s", e)

            # Per-stage hand-back checklist (alembic 0076). Defaults are seeded only when the column is first
            # added, so a stage an admin later sets back to the generic list stays that way.
            try:
                exists = db.execute(text(
                    "SELECT 1 FROM information_schema.columns WHERE table_name = 'stage_master' AND column_name = 'handback_checklist'"
                )).first()
                if not exists:
                    import json as _json
                    from app.domains.workflow.stage_service import DEFAULT_HANDBACK_CHECKLISTS
                    db.execute(text("ALTER TABLE stage_master ADD COLUMN IF NOT EXISTS handback_checklist JSON NOT NULL DEFAULT '[]'"))
                    for stage_name, items in DEFAULT_HANDBACK_CHECKLISTS.items():
                        db.execute(
                            text("UPDATE stage_master SET handback_checklist = CAST(:items AS JSON) WHERE LOWER(stage_name) = LOWER(:name)"),
                            {"items": _json.dumps(items), "name": stage_name},
                        )
                    db.commit()
            except Exception as e:
                db.rollback()
                logging.getLogger(__name__).warning("handback_checklist column setup failed: %s", e)

        try:
            Base.metadata.create_all(bind=engine)
        except Exception as e:
            # Another worker may have created the tables first; log anything else instead of hiding it.
            logging.getLogger(__name__).warning("create_all failed during startup: %s", e)
            
        # Define all required roles in RolesMaster
        roles = [
            {"role_name": "admin", "team": "Admin Team", "description": "Full system access — all modules and settings"},
            {"role_name": "viewer", "team": "General", "description": "Read-only access across all permitted modules"},
            {"role_name": "manager", "team": "General", "description": "General management access"},
            {"role_name": "copyeditor", "team": "Copyediting Team", "description": "Language and style editing of manuscript content"},
            # Estimation Team: create projects without inputs and hand them to the PM.
            {"role_name": "Estimation Manager", "team": "Estimation Team", "description": "Creates projects and sends them to the PM; edits any Estimation Team project until hand-off"},
            {"role_name": "Estimation Operator", "team": "Estimation Team", "description": "Creates projects and sends them to the PM; edits own projects until hand-off"},
        ]
        
        for r_data in roles:
            role = db.query(RolesMaster).filter(
                RolesMaster.role_name == r_data["role_name"],
                RolesMaster.team == r_data["team"]
            ).first()
            if not role:
                new_role = RolesMaster(
                    role_name=r_data["role_name"],
                    team=r_data["team"],
                    description=r_data["description"]
                )
                db.add(new_role)
                try:
                    db.commit()
                except Exception:
                    db.rollback()

        # Ensure Language Editing stage and single-stage "Language Editing Only" workflow exist
        try:
            from app.domains.workflow.models import StageMaster, WorkflowMaster
            from app.domains.clients.models import Client

            cgrn_clients = [
                c for c in db.query(Client).all()
                if (c.division and "cgrn" in c.division.lower())
                or (c.company and "common ground" in c.company.lower())
            ]
            cgrn_divs = [c.division.strip() for c in cgrn_clients if c.division and c.division.strip()]
            # Seed Language Editing + single-stage workflow on production/CGRN DBs,
            # leaving minimal unit-test databases with custom stage sets untouched.
            if cgrn_clients or db.query(StageMaster).count() >= 5:
                le_stage = db.query(StageMaster).filter(StageMaster.stage_name == "Language Editing").first()
                if not le_stage:
                    is_pg = bool(db.bind and db.bind.dialect.name == "postgresql")
                    if is_pg:
                        le_stage = StageMaster(
                            stage_name="Language Editing",
                            description="Single-stage language editing and style compliance.",
                            owner_designation="Team Lead - LE",
                            sla_level1=3,
                            sla_level2=5,
                            sla_level3=7,
                            roles=["Team Lead - LE", "Team Lead - Editorial", "Copyeditor"],
                            processing_actions=[],
                            handback_checklist=[],
                            active_status=True,
                        )
                        db.add(le_stage)
                    else:
                        import json as _json
                        db.execute(
                            text(
                                "INSERT INTO stage_master "
                                "(stage_name, description, owner_designation, sla_level1, sla_level2, sla_level3, roles, processing_actions, handback_checklist, active_status) "
                                "VALUES (:stage_name, :description, :owner_designation, 3, 5, 7, :roles, :actions, :checklist, 1)"
                            ),
                            {
                                "stage_name": "Language Editing",
                                "description": "Single-stage language editing and style compliance.",
                                "owner_designation": "Team Lead - LE",
                                "roles": _json.dumps(["Team Lead - LE", "Team Lead - Editorial", "Copyeditor"]),
                                "actions": "[]",
                                "checklist": "[]",
                            },
                        )
                    db.commit()

                le_wf = db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == "Language Editing Only").first()
                if not le_wf:
                    db.add(WorkflowMaster(
                        workflow_name="Language Editing Only",
                        stage_name="Language Editing",
                        previous_stage=None,
                        next_stage=None,
                        description="Single-stage Language Editing workflow for monthly/weekly batch projects.",
                        division_codes=cgrn_divs,
                        active_status=True,
                    ))
                    db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()
