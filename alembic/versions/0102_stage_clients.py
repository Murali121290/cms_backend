"""Stage clients: the clients a stage belongs to.

Revision ID: 0102_stage_clients
Revises: 0101_stage_groups_project_types
Create Date: 2026-12-19 14:00:00.000000

stage_master.clients  client codes (clients.division) this stage is for; [] = every client.
Edit stages › Add lists a client's tagged stages and hides stages tagged only for other clients.

Idempotent: the column is added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0102_stage_clients"
down_revision: Union[str, Sequence[str], None] = "0101_stage_groups_project_types"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    sm = _cols("stage_master")
    if sm and "clients" not in sm:
        op.add_column("stage_master", sa.Column("clients", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    if "clients" in _cols("stage_master"):
        op.drop_column("stage_master", "clients")
