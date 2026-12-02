"""Direct-move stages: single person, no assign / hand back / QA — the stage owner moves chapters straight on.

Revision ID: 0082_stage_direct_move
Revises: 0077_stage_qa_assignee
Create Date: 2026-12-02 10:00:00.000000

Turned on for Job Initiation and Manuscript Analysis; switchable per stage in Settings → Stage Management.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0082_stage_direct_move"
down_revision: Union[str, Sequence[str], None] = "0077_stage_qa_assignee"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DIRECT_STAGES = ("job initiation", "manuscript analysis")


def upgrade() -> None:
    conn = op.get_bind()
    cols = {c["name"] for c in sa.inspect(conn).get_columns("stage_master")}
    if "direct_move" not in cols:
        op.add_column("stage_master", sa.Column("direct_move", sa.Boolean(), nullable=False, server_default=sa.false()))
        for name in DIRECT_STAGES:
            conn.execute(sa.text("UPDATE stage_master SET direct_move = true WHERE LOWER(stage_name) = :n"), {"n": name})


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("stage_master")}
    if "direct_move" in cols:
        op.drop_column("stage_master", "direct_move")
