"""Instruction Sheet + Query Form tables (alembic 0104_instructions_queries)."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, false, func

from app.database import Base


class ProjectInstruction(Base):
    """One row of a project's Instruction Sheet. form_stage = a form stage or "All stages"."""
    __tablename__ = "project_instructions"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    project_code    = Column(String(100), nullable=False, index=True)
    form_stage      = Column(String(50), nullable=False)
    text            = Column(Text, nullable=False)
    source          = Column(String(20), nullable=False, default="PM")       # Client | PM | PO
    reference       = Column(String(500), nullable=True)                     # "PO · art_info", "Client email 20 Dec"
    po_field        = Column(String(255), nullable=True)
    chapters        = Column(JSON, nullable=True)                            # None = every chapter
    priority        = Column(String(10), nullable=False, default="Normal")   # Normal | High
    attachment_path = Column(String(1000), nullable=True)
    attachment_name = Column(String(255), nullable=True)
    version         = Column(Integer, nullable=False, default=1)
    status          = Column(String(20), nullable=False, default="Draft")    # Draft | Published
    flag            = Column(String(10), nullable=True)                      # NEW | CHANGED (after publish)
    deleted         = Column(Boolean, nullable=False, default=False, server_default=false())
    created_by      = Column(String(100), nullable=True)
    created_at      = Column(DateTime(timezone=True), server_default=func.now())
    updated_by      = Column(String(100), nullable=True)
    updated_at      = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class InstructionAck(Base):
    """An employee acknowledged one version of an instruction for one chapter."""
    __tablename__ = "instruction_acks"
    __table_args__ = (UniqueConstraint("instruction_id", "version", "chapter", "username", name="uq_instruction_ack"),)

    id             = Column(Integer, primary_key=True, autoincrement=True)
    instruction_id = Column(Integer, ForeignKey("project_instructions.id", ondelete="CASCADE"), nullable=False, index=True)
    version        = Column(Integer, nullable=False)
    project_code   = Column(String(100), nullable=False, index=True)
    chapter        = Column(String(100), nullable=False)
    form_stage     = Column(String(50), nullable=True)
    stage_name     = Column(String(100), nullable=True)
    username       = Column(String(100), nullable=False)
    acked_at       = Column(DateTime(timezone=True), server_default=func.now())


class ProjectQuery(Base):
    """A query from one form stage to another (or to the PM). Status: Open → Answered | WithPM → Sent → Resolved."""
    __tablename__ = "project_queries"

    id                = Column(Integer, primary_key=True, autoincrement=True)
    project_code      = Column(String(100), nullable=False, index=True)
    chapter           = Column(String(100), nullable=False)
    query_no          = Column(Integer, nullable=False)
    from_stage        = Column(String(50), nullable=False)
    to_stage          = Column(String(50), nullable=False)
    location          = Column(String(255), nullable=True)
    category          = Column(String(50), nullable=True)
    text              = Column(Text, nullable=False)
    attachment_path   = Column(String(1000), nullable=True)
    attachment_name   = Column(String(255), nullable=True)
    status            = Column(String(20), nullable=False, default="Open")
    raised_by         = Column(String(100), nullable=True)
    raised_at         = Column(DateTime(timezone=True), server_default=func.now())
    stage_response    = Column(Text, nullable=True)
    responded_by      = Column(String(100), nullable=True)
    responded_at      = Column(DateTime(timezone=True), nullable=True)
    escalated_from    = Column(String(50), nullable=True)                    # stage that raised it to the PM
    sent_by           = Column(String(100), nullable=True)
    sent_at           = Column(DateTime(timezone=True), nullable=True)
    customer_response = Column(Text, nullable=True)
    resolved_by       = Column(String(100), nullable=True)
    resolved_at       = Column(DateTime(timezone=True), nullable=True)
    instruction_id    = Column(Integer, nullable=True)                       # set when added to the sheet


class QueryRoute(Base):
    """From → To matrix of the Query form. to_stage "*" = the "Stages" column (any other stage)."""
    __tablename__ = "query_routes"

    from_stage = Column(String(50), primary_key=True)
    to_stage   = Column(String(50), primary_key=True)
    enabled    = Column(Boolean, nullable=False, default=True)


class PoInstructionRule(Base):
    """PO field (dotted path in the parsed PO) → form stage, per PO template ("*" = every template)."""
    __tablename__ = "po_instruction_rules"
    __table_args__ = (UniqueConstraint("template", "field", name="uq_po_rule"),)

    id         = Column(Integer, primary_key=True, autoincrement=True)
    template   = Column(String(50), nullable=False)
    field      = Column(String(255), nullable=False)
    form_stage = Column(String(50), nullable=False)      # a form stage, "All stages", or "Ignore"
