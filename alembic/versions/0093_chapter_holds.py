"""Chapter / project holds: chapter_holds table.

Revision ID: 0093_chapter_holds
Revises: 0092_project_intake
Create Date: 2026-12-10 15:00:00.000000

One row per hold. scope "chapter" holds one chapter (chapters set); scope "project" holds every chapter of the
project on all tracks (chapters NULL). Open while resolved_at is NULL; kept as history after resume.
Idempotent: the table is only created when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0093_chapter_holds"
down_revision: Union[str, Sequence[str], None] = "0092_project_intake"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "chapter_holds" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "chapter_holds",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("scope", sa.String(10), nullable=False, server_default="chapter"),
        sa.Column("project", sa.String(200), nullable=False),
        sa.Column("chapters", sa.String(100), nullable=True),
        sa.Column("stage_name", sa.String(255), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("prev_status", sa.String(50), nullable=True),
        sa.Column("held_by", sa.String(150), nullable=True),
        sa.Column("held_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_by", sa.String(150), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resume_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
    )
    op.create_index("ix_chapter_holds_project", "chapter_holds", ["project"])


def downgrade() -> None:
    if "chapter_holds" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_chapter_holds_project", table_name="chapter_holds")
        op.drop_table("chapter_holds")
