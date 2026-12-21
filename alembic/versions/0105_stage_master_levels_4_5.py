"""Add Level 4 (High Complex) and Level 5 (Special) SLA/pages columns to stage_master.

Revision ID: 0105_stage_master_levels_4_5
Revises: 0104_stage_groups_project_types
Create Date: 2026-12-21 15:20:00.000000

Idempotent: each column is added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0105_stage_master_levels_4_5"
down_revision: Union[str, Sequence[str], None] = "0104_stage_groups_project_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    cols = _cols("stage_master")
    for name in ("sla_level4", "sla_level5", "pages_level4", "pages_level5"):
        if name not in cols:
            op.add_column("stage_master", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    cols = _cols("stage_master")
    for name in ("pages_level5", "pages_level4", "sla_level5", "sla_level4"):
        if name in cols:
            op.drop_column("stage_master", name)
