"""Project copies of a workflow: workflow_master.project_code and base_workflow.

Revision ID: 0096_project_workflow_copies
Revises: 0095_sample_track
Create Date: 2026-12-14 18:05:00.000000

When a PM adds or removes a stage after the plan is approved, the project gets its own copy of the workflow
(e.g. "SPC-Full-Book · Blakey_190874 · v1"). project_code marks the copy as private to that project (hidden from
Workflow Management and the pickers); base_workflow is the workflow it was copied from.
Idempotent: columns / index are only added when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0096_project_workflow_copies"
down_revision: Union[str, Sequence[str], None] = "0095_sample_track"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table in insp.get_table_names() and any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if "workflow_master" not in sa.inspect(op.get_bind()).get_table_names():
        return
    if not _has_column("workflow_master", "project_code"):
        op.add_column("workflow_master", sa.Column("project_code", sa.String(100), nullable=True))
    if not _has_column("workflow_master", "base_workflow"):
        op.add_column("workflow_master", sa.Column("base_workflow", sa.String(255), nullable=True))
    names = {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes("workflow_master")}
    if "ix_workflow_master_project_code" not in names:
        op.create_index("ix_workflow_master_project_code", "workflow_master", ["project_code"])


def downgrade() -> None:
    names = {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes("workflow_master")}
    if "ix_workflow_master_project_code" in names:
        op.drop_index("ix_workflow_master_project_code", table_name="workflow_master")
    for col in ("base_workflow", "project_code"):
        if _has_column("workflow_master", col):
            op.drop_column("workflow_master", col)
