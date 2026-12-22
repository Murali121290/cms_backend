"""Add reopen_draft JSON column to bod_jobs.

Revision ID: 0106_bod_reopen_draft
Revises: 0105_stage_master_levels_4_5
Create Date: 2026-12-22 11:37:00.000000

Idempotent: column is added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0108_bod_reopen_draft"
down_revision: Union[str, Sequence[str], None] = "0107_instructions_queries"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("bod_jobs")}
    if "reopen_draft" not in cols:
        op.add_column("bod_jobs", sa.Column("reopen_draft", sa.JSON(), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("bod_jobs")}
    if "reopen_draft" in cols:
        op.drop_column("bod_jobs", "reopen_draft")
