from sqlalchemy import Column, Integer, BigInteger, String, ForeignKey, Text, JSON, DateTime, Date, Boolean, func
from sqlalchemy.orm import relationship, synonym
from datetime import datetime, timezone
from app.database import Base

class Project(Base):
    __tablename__ = "projects"

    id               = Column(Integer,     primary_key=True, autoincrement=True)
    client_id        = Column(BigInteger,  ForeignKey("clients.id", ondelete="CASCADE"), nullable=True)
    project_code     = Column(String(100), unique=True, nullable=True, index=True)
    client_name      = Column(String,      nullable=True)
    xml_standard     = Column(String,      nullable=True)
    division_code    = Column(String(100), nullable=True)
    customer_contact = Column(String(255), nullable=True)
    category         = Column(String(100), nullable=True)
    composition      = Column(String(50),  nullable=True)
    copyediting_level= Column(String(50),  nullable=True)
    workflow_name    = Column(String(255), nullable=True)
    status           = Column(String(50),  nullable=True)
    project_manager  = Column(String(150), ForeignKey("users.username", ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    hybrid_project_manager = Column(String(150), ForeignKey("users.username", ondelete="SET NULL", onupdate="CASCADE"), nullable=True)
    client_project_manager = Column(String(255), nullable=True)
    sales_person     = Column(String(255), nullable=True)
    priority         = Column(String(50),  nullable=True)
    project_title    = Column(Text,        nullable=True)
    author_name      = Column(String(500), nullable=True)   # also mirrored in file_details["author_name"]
    edition          = Column(String(50),  nullable=True)
    color            = Column(String(100), nullable=True)
    trim_size        = Column(String(50),  nullable=True)
    copyright_year   = Column(Integer,     nullable=True)
    manuscript_pages = Column(Integer,     nullable=True)
    estimated_pages  = Column(Integer,     nullable=True)
    actual_pages     = Column(Integer,     nullable=False, default=0)
    chapter_count    = Column(Integer,     nullable=True)
    isbn_no          = Column(String(20),  nullable=True)
    eisbn_no         = Column(String(30),  nullable=True)   # E-ISBN (e-book); filled from the PO's ebook_isbn. alembic 0097
    billing_location = Column(String(255), nullable=True)
    billing_type     = Column(String(50),  nullable=True)
    project_type     = Column(String(100), nullable=True)
    alt_text         = Column(String(10),  nullable=True)
    accessibility    = Column(String(10),  nullable=True)
    due_date         = Column(Date,        nullable=True)
    due_date_history = Column(JSON,        nullable=False, server_default='[]', default=list)
    file_details     = Column(JSON,        nullable=True)
    bookmap_details  = Column(JSON,        nullable=True)
    created_at       = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at       = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    is_deleted       = Column(Boolean, default=False, nullable=False)
    # "production" (a real book) | "trial" (a sample job before the book is awarded). alembic 0095
    kind             = Column(String(20),  nullable=False, default="production", server_default="production")


    # ORM Relationships (references by string string to prevent circular imports)
    files = relationship("File", back_populates="project")
    chapters = relationship("ChapterInfo", primaryjoin="Project.project_code == ChapterInfo.project", foreign_keys="[ChapterInfo.project]", back_populates="project_rel", cascade="all, delete-orphan")
    stylesheets = relationship("ProjectStylesheet", back_populates="project", cascade="all, delete-orphan")
    client = relationship("Client", back_populates="projects")

    # SQLAlchemy Synonyms for backward compatibility
    title = synonym("project_title")
    code = synonym("project_code")
    chapter_count_wms = synonym("chapter_count")


class ProjectStylesheet(Base):
    __tablename__ = "project_stylesheets"
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    selected_ia_rows = Column(String, nullable=False, default="[]")
    analyzed_file_ids = Column(String, nullable=True, default="[]")  # JSON list of file IDs used to build this stylesheet
    ce_rules = Column(String, nullable=True, default="{}")  # JSON {checklist S.No.: {enabled, option, severity}}
    style_profile = Column(String, nullable=True, default="{}")  # JSON project style settings (language, units, ...)
    is_active = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    project = relationship("Project", back_populates="stylesheets")
    created_by = relationship("User", foreign_keys=[created_by_id])
