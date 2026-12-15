"""Samples: workflow_master.track and projects.kind.

Revision ID: 0095_sample_track
Revises: 0094_project_author_name
Create Date: 2026-12-14 18:00:00.000000

workflow_master.track says which track a workflow is for (manuscript | art | design | sample; NULL = any, for the
workflows that exist today). The Sample picker lists only track = 'sample' workflows of the project's client.
projects.kind is "production" (every existing project) or "trial" (a sample job before the book is awarded).
Idempotent: columns are only added when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0095_sample_track"
down_revision: Union[str, Sequence[str], None] = "0094_project_author_name"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table in insp.get_table_names() and any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if _has_table("workflow_master") and not _has_column("workflow_master", "track"):
        op.add_column("workflow_master", sa.Column("track", sa.String(20), nullable=True))
    if _has_table("projects") and not _has_column("projects", "kind"):
        op.add_column("projects", sa.Column("kind", sa.String(20), nullable=False, server_default="production"))


def downgrade() -> None:
    if _has_column("projects", "kind"):
        op.drop_column("projects", "kind")
    if _has_column("workflow_master", "track"):
        op.drop_column("workflow_master", "track")
