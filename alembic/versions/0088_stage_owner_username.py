"""Named stage owner (person) per stage: stage_master.owner_username.

Revision ID: 0088_stage_owner_username
Revises: 0087_chapter_folders
Create Date: 2026-12-07 10:00:00.000000

Every stage email (chapter transitions, project created, planning approved) goes to this person + the stage's
group email. "__project_pm__" = the PM mapped on each project. Backfilled once when the column is created:
PM-role stages -> "__project_pm__"; exactly one active user whose Role matches owner_designation -> that
username; otherwise left empty ("Not set" in Stage Management).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0088_stage_owner_username"
down_revision: Union[str, Sequence[str], None] = "0087_chapter_folders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    cols = {c["name"] for c in sa.inspect(conn).get_columns("stage_master")}
    if "owner_username" not in cols:
        op.add_column("stage_master", sa.Column("owner_username", sa.String(length=100), nullable=True))
        from app.domains.workflow.access import backfill_stage_owner_usernames
        backfill_stage_owner_usernames(conn)


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("stage_master")}
    if "owner_username" in cols:
        op.drop_column("stage_master", "owner_username")
