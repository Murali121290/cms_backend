"""Stage Management: a stage can run before the workflow, in parallel with Manuscript Analysis (CE assessment).

Revision ID: 0111_stage_parallel_with_ma
Revises: 0110_forms_stage_groups
Create Date: 2026-12-30 12:00:00.000000

stage_master.parallel_with_ma: when true, sending inputs to MA for one of the stage's clients (stage_master.clients;
[] = every client) also creates this stage's task on the same input files (app/services/ce_assessment.py).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0111_stage_parallel_with_ma"
down_revision: Union[str, Sequence[str], None] = "0110_forms_stage_groups"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("stage_master")}
    if "parallel_with_ma" not in cols:
        op.add_column("stage_master", sa.Column("parallel_with_ma", sa.Boolean(), nullable=False,
                                                server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("stage_master", "parallel_with_ma")
