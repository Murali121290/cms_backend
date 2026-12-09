"""Stage owner per client: stage_master.client_owners.

Revision ID: 0089_stage_client_owners
Revises: 0088_stage_owner_username
Create Date: 2026-12-08 10:00:00.000000

JSON {client_code: username}. For a project of a listed client (projects.division_code, else clients.division)
that person is the stage owner (emails, Workspace ownership); every other client keeps the default owner
(stage_master.owner_username). Idempotent: the column is only added when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0089_stage_client_owners"
down_revision: Union[str, Sequence[str], None] = "0088_stage_owner_username"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("stage_master")}
    if "client_owners" not in cols:
        op.add_column("stage_master", sa.Column("client_owners", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("stage_master")}
    if "client_owners" in cols:
        op.drop_column("stage_master", "client_owners")
