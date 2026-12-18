from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, DateTime, Date, JSON, Enum as SQLEnum, TypeDecorator, BigInteger, Text, func, true as sa_true
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY, JSONB
from sqlalchemy.orm import relationship, synonym
from datetime import datetime, timezone
from app.database import Base
import enum

class DialectArray(TypeDecorator):
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_ARRAY(String))
        return dialect.type_descriptor(JSON)

class WorkflowStatus(str, enum.Enum):
    Planning = "Planning"
    Inprogress = "In-progress"
    XML_GENERATED = "XML_GENERATED"
    Published = "Published"

from app.domains.auth.models import User, CompatibilityRoleItem, CompatibilityRolesList

class File(Base):
    __tablename__ = "files"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    chapter_id = Column(BigInteger, ForeignKey("chapter_details.id", ondelete="CASCADE"), nullable=True, index=True)
    filename = Column(String, index=True)
    file_type = Column(String)
    category = Column(String, default="Manuscript") # Art, Manuscript, InDesign, Proof, XML
    # Points at the file this row was derived from — e.g. a Figure PDF's DOCX
    # source. Lets the file list nest generated artefacts under their source
    # instead of showing them as siblings.
    source_file_id = Column(Integer, ForeignKey("files.id", ondelete="SET NULL"), nullable=True, index=True)
    path = Column(String)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    version = Column(Integer, default=1)
    # True when this row represents an actually-uploaded file; False when the
    # row was produced by a conversion, processing pipeline, or edit-derived
    # sibling. Drives the "Original" vs "Converted" badge in Image Review.
    is_original = Column(Boolean, default=True, server_default=sa_true(), nullable=False)

    project = relationship("Project", back_populates="files")
    chapter = relationship("ChapterInfo", back_populates="files")
    
    # Checkout Logic
    is_checked_out = Column(Boolean, default=False)
    checked_out_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    checked_out_at = Column(DateTime, nullable=True)
    # What kind of lock is_checked_out represents (alembic 0074): "download", "editor_*" or "processing".
    # NULL on rows locked before the migration (treated as a legacy/processing lock).
    lock_kind = Column(String(30), nullable=True)
    active_lock_session_id = Column(Integer, nullable=True)

    # Set when the last background processing job (structuring, PPD, etc.) raised
    # an error; cleared on the next successful run. Lets status endpoints report
    # "failed" instead of "completed" just because the file lock was released.
    processing_error = Column(Text, nullable=True)
    
    checked_out_by = relationship("User", foreign_keys=[checked_out_by_id])
    uploaded_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id])
    versions = relationship("FileVersion", back_populates="original_file", cascade="all, delete-orphan")

    # Virtual sub-folder inside the category (alembic 0087). NULL = category top level.
    # The category itself is unchanged, so processing / combine / has_* logic is unaffected.
    folder_id = Column(Integer, ForeignKey("chapter_folders.id", ondelete="SET NULL"), nullable=True, index=True)
    # Number of pages for PDFs (set for Proof PDFs on upload/generation; alembic 0087).
    page_count = Column(Integer, nullable=True)


class ChapterFolder(Base):
    """User-created folder inside a chapter's category folder (Manuscript, XML, ...).

    Folders are database-only: files stay where they are on disk; ``files.folder_id``
    says which folder a file is shown in.
    """
    __tablename__ = "chapter_folders"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    # NULL for project-level folders (e.g. Design), set for chapter category folders.
    chapter_id = Column(BigInteger, ForeignKey("chapter_details.id", ondelete="CASCADE"), nullable=True, index=True)
    category = Column(String(100), nullable=False)
    parent_id = Column(Integer, ForeignKey("chapter_folders.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(120), nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class FileVersion(Base):
    __tablename__ = "file_versions"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), index=True)
    version_num = Column(Integer)
    path = Column(String)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    uploaded_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # Free-text audit trail for why a file was replaced. Populated by the Image
    # Review & Editor's Replace dialog (which requires a reason); nullable
    # everywhere else so legacy version rows and the auto-versioning path
    # remain compatible.
    reason = Column(String, nullable=True)

    original_file = relationship("File", back_populates="versions")
    uploaded_by = relationship("User")


class Comment(Base):
    __tablename__ = "comments"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False, index=True)
    # UUID generated by the editor; stable across renames; what appears in `data-comment-id`
    # spans inside saved HTML. Unique per file.
    comment_uuid = Column(String(64), nullable=False, index=True)
    text = Column(Text, nullable=False, default="")
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    # Snapshot at creation time so the display name survives author deletion / rename.
    author_name = Column(String(150), nullable=False, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)
    resolved = Column(Boolean, default=False, nullable=False)
    # --- Word round-trip (comments carried through every review stage) ---
    # Reply: the parent comment's uuid (Word: commentsExtended w15:paraIdParent)
    parent_uuid = Column(String(64), nullable=True, index=True)
    # w:id of this comment in word/comments.xml (kept stable across saves)
    word_comment_id = Column(Integer, nullable=True)
    # "word" (came with the uploaded file) or "page:<stage>" (added in a review page)
    origin = Column(String(32), nullable=True)
    # Review stage that added it: tagging | reference | te | le (None for Word comments)
    stage = Column(String(16), nullable=True)
    # Who actually wrote it (author_name is the Word author: S4c_TE or the original author)
    created_by_name = Column(String(150), nullable=True)
    initials = Column(String(16), nullable=True)
    # Date as written in Word (w:date), kept verbatim for original comments
    word_date = Column(String(40), nullable=True)
    # Soft delete: restorable until export
    deleted_at = Column(DateTime, nullable=True)
    deleted_by_name = Column(String(150), nullable=True)
    deleted_stage = Column(String(16), nullable=True)

    file = relationship("File")
    author = relationship("User")


class ReviewChangeAudit(Base):
    """Who did what on a review page: the Word file only carries the stage name (S4c_TE)."""
    __tablename__ = "review_change_audit"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False, index=True)
    stage = Column(String(16), nullable=True, index=True)
    # add_comment | reply | resolve | reopen | delete_comment | restore_comment |
    # save | accept | reject | edit_tc_off | add_note | delete_note | note_format
    action = Column(String(32), nullable=False)
    comment_uuid = Column(String(64), nullable=True)
    change_id = Column(String(64), nullable=True)
    detail = Column(Text, nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name = Column(String(150), nullable=True)
    at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)


class WebDAVLock(Base):
    __tablename__ = "webdav_locks"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), nullable=False, index=True)
    lock_token = Column(String(200), unique=True, nullable=False, index=True)
    owner_user_id = Column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    last_refresh_at = Column(DateTime(timezone=True), nullable=True, server_default=func.now(), onupdate=func.now())
    user_agent = Column(String(512), nullable=True)
    remote_addr = Column(String(128), nullable=True)

    file = relationship("File")
    owner = relationship("User")


class FileLockSession(Base):
    """One lock on a file (download-with-lock or an editor being open), from acquire to release.
    Doubles as the time log: duration_seconds is the wall-clock time the person held the file,
    attributed to the chapter's stage at the moment the lock was taken."""
    __tablename__ = "file_lock_sessions"
    id = Column(Integer, primary_key=True, index=True)
    # SET NULL so the time log survives the file being deleted; filename is a snapshot for that case.
    file_id = Column(Integer, ForeignKey("files.id", ondelete="SET NULL"), nullable=True, index=True)
    filename = Column(String(500), nullable=True)
    category = Column(String(100), nullable=True)
    project_id = Column(Integer, nullable=True, index=True)
    chapter_id = Column(BigInteger, nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    lock_kind = Column(String(30), nullable=False)
    stage_detail_id = Column(BigInteger, nullable=True, index=True)
    stage_name = Column(String(100), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    last_heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    ended_at = Column(DateTime(timezone=True), nullable=True, index=True)
    duration_seconds = Column(Integer, nullable=True)
    from_version = Column(Integer, nullable=True)
    to_version = Column(Integer, nullable=True)
    end_reason = Column(String(30), nullable=True)
    released_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    release_note = Column(Text, nullable=True)
    editor_ref = Column(String(200), nullable=True, index=True)
    clients = Column(JSON, nullable=True)

    file = relationship("File")
    user = relationship("User", foreign_keys=[user_id])
    released_by = relationship("User", foreign_keys=[released_by_id])

# Import all other domain models to register them in Base.metadata for foreign keys
from app.domains.projects.models import Project  # noqa: F401
from app.domains.clients.models import Client, FileNamingFormat  # noqa: F401
from app.domains.workflow.models import (  # noqa: F401
    RolesMaster,
    StageMaster,
    StageDetail,
    WorkflowMaster,
    ChapterInfo,
)
from app.domains.post_prod.epub_validator.models import EvProject, EvHistory  # noqa: F401
from app.domains.post_prod.ec_tool.models import EcProject, EcBatch, EcRun, EcFile  # noqa: F401
from app.domains.post_prod.word_conversion.models import PostProdProject, PostProdChapter  # noqa: F401
from app.domains.post_prod.xml_conversion.models import PostProdXMLConversionProject, PostProdXMLConversionHistory  # noqa: F401
from app.domains.books_on_demand.models import BodJob  # noqa: F401

Chapter = ChapterInfo


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("files.id", ondelete="CASCADE"), index=True)
    process_type = Column(String, index=True)
    status = Column(String, default="pending")  # pending, processing, completed, failed
    current_step = Column(String, nullable=True)
    progress_pct = Column(Integer, default=0)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    completed_at = Column(DateTime, nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    priority = Column(Integer, default=0, nullable=False)
    options = Column(JSON, nullable=True)
    project_code = Column(String, nullable=True)
    chapter_number = Column(String, nullable=True)
    filename = Column(String, nullable=True)

    file = relationship("File")
    user = relationship("User")


from app.domains.processing.language_edit_models import LanguageEditJob, LanguageEditFinding, ProjectLanguageRules, ProjectLanguageRulesHistory
from app.domains.term_lists.models import TermList, Term, ProjectTermList  # noqa: F401
from app.domains.journals.models import JournalClient, Journal, JournalArticle, JournalStageDetail, JournalStylesheet, JournalGrammarsheet, JournalFile, JournalDelivery, JournalCheckRun, JournalIssue, JournalWorkflow, JournalAsset
from app.domains.post_prod.figure_pdf.models import ArtAssessment, ArtAssessmentRow  # noqa: F401

