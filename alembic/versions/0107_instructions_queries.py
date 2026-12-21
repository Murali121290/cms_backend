"""Project Instruction Sheet + Query Form.

Revision ID: 0104_instructions_queries
Revises: 0103_stage_rounds
Create Date: 2026-12-21 12:00:00.000000

project_instructions   one row per instruction (form stage or "All stages"; Draft → Published; version)
instruction_acks       who acknowledged which instruction version, per chapter
project_queries        From stage → To stage queries (Open → Answered | WithPM → Sent → Resolved)
query_routes           the Query form's From → To matrix (defaults: any later stage + PM)
po_instruction_rules   PO field → form stage per PO template (seeded with the defaults)
stage_master.form_stage the form stage a Stage Management stage counts as (NULL = from its group)
"Preediting" stage     added to Stage Management (group Preediting) when missing

Idempotent: tables / columns / rows are added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0107_instructions_queries"
down_revision: Union[str, Sequence[str], None] = "0106_estimation_records"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    t = _tables()
    if "project_instructions" not in t:
        op.create_table(
            "project_instructions",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_code", sa.String(100), nullable=False, index=True),
            sa.Column("form_stage", sa.String(50), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("source", sa.String(20), nullable=False, server_default="PM"),
            sa.Column("reference", sa.String(500), nullable=True),
            sa.Column("po_field", sa.String(255), nullable=True),
            sa.Column("chapters", sa.JSON(), nullable=True),
            sa.Column("priority", sa.String(10), nullable=False, server_default="Normal"),
            sa.Column("attachment_path", sa.String(1000), nullable=True),
            sa.Column("attachment_name", sa.String(255), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(20), nullable=False, server_default="Draft"),
            sa.Column("flag", sa.String(10), nullable=True),
            sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_by", sa.String(100), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_by", sa.String(100), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
    if "instruction_acks" not in t:
        op.create_table(
            "instruction_acks",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("instruction_id", sa.Integer(), sa.ForeignKey("project_instructions.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("project_code", sa.String(100), nullable=False, index=True),
            sa.Column("chapter", sa.String(100), nullable=False),
            sa.Column("form_stage", sa.String(50), nullable=True),
            sa.Column("stage_name", sa.String(100), nullable=True),
            sa.Column("username", sa.String(100), nullable=False),
            sa.Column("acked_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("instruction_id", "version", "chapter", "username", name="uq_instruction_ack"),
        )
    if "project_queries" not in t:
        op.create_table(
            "project_queries",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("project_code", sa.String(100), nullable=False, index=True),
            sa.Column("chapter", sa.String(100), nullable=False),
            sa.Column("query_no", sa.Integer(), nullable=False),
            sa.Column("from_stage", sa.String(50), nullable=False),
            sa.Column("to_stage", sa.String(50), nullable=False),
            sa.Column("location", sa.String(255), nullable=True),
            sa.Column("category", sa.String(50), nullable=True),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("attachment_path", sa.String(1000), nullable=True),
            sa.Column("attachment_name", sa.String(255), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="Open"),
            sa.Column("raised_by", sa.String(100), nullable=True),
            sa.Column("raised_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("stage_response", sa.Text(), nullable=True),
            sa.Column("responded_by", sa.String(100), nullable=True),
            sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("escalated_from", sa.String(50), nullable=True),
            sa.Column("sent_by", sa.String(100), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("customer_response", sa.Text(), nullable=True),
            sa.Column("resolved_by", sa.String(100), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("instruction_id", sa.Integer(), nullable=True),
        )
        op.create_index("ix_project_queries_chapter_to", "project_queries", ["project_code", "chapter", "to_stage", "status"])
    if "query_routes" not in t:
        op.create_table(
            "query_routes",
            sa.Column("from_stage", sa.String(50), primary_key=True),
            sa.Column("to_stage", sa.String(50), primary_key=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if "po_instruction_rules" not in t:
        op.create_table(
            "po_instruction_rules",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("template", sa.String(50), nullable=False),
            sa.Column("field", sa.String(255), nullable=False),
            sa.Column("form_stage", sa.String(50), nullable=False),
            sa.UniqueConstraint("template", "field", name="uq_po_rule"),
        )
        from app.domains.project_forms.po_rules import DEFAULT_RULES
        rules = sa.table("po_instruction_rules", sa.column("template"), sa.column("field"), sa.column("form_stage"))
        op.bulk_insert(rules, [{"template": a, "field": b, "form_stage": c} for a, b, c in DEFAULT_RULES])

    sm = _cols("stage_master")
    if sm and "form_stage" not in sm:
        op.add_column("stage_master", sa.Column("form_stage", sa.String(50), nullable=True))
    if sm:
        bind = op.get_bind()
        exists = bind.execute(sa.text("SELECT 1 FROM stage_master WHERE lower(stage_name) IN ('preediting', 'pre-editing')")).first()
        if not exists:
            bind.execute(sa.text(
                "INSERT INTO stage_master (stage_name, description, stage_group, active_status) "
                "VALUES ('Preediting', 'Pre-editing (reference style, numbering, cross-checks) before language editing', "
                "'Preediting', true)"))


def downgrade() -> None:
    if "form_stage" in _cols("stage_master"):
        op.drop_column("stage_master", "form_stage")
    t = _tables()
    for name in ("po_instruction_rules", "query_routes", "project_queries", "instruction_acks", "project_instructions"):
        if name in t:
            op.drop_table(name)
