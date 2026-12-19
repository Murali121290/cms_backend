"""Stage rounds: a stage repeated in one workflow ("Design correction · Round 2").

Revision ID: 0103_stage_rounds
Revises: 0102_stage_clients
Create Date: 2026-12-19 16:00:00.000000

stage_master.round_of  the original stage's name (NULL for an ordinary stage)
stage_master.round_no  2, 3, … for a round stage

Each round is its own stage_master row (same owner / TAT / group / clients as the original), so the
previous/next chain, stage rows, dates and reports keep working by stage name.

Idempotent: columns are added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0103_stage_rounds"
down_revision: Union[str, Sequence[str], None] = "0102_stage_clients"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    sm = _cols("stage_master")
    if sm and "round_of" not in sm:
        op.add_column("stage_master", sa.Column("round_of", sa.String(100), nullable=True))
    if sm and "round_no" not in sm:
        op.add_column("stage_master", sa.Column("round_no", sa.Integer(), nullable=True))


def downgrade() -> None:
    sm = _cols("stage_master")
    for col in ("round_no", "round_of"):
        if col in sm:
            op.drop_column("stage_master", col)
