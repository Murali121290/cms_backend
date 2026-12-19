"""Stage groups (Stage Master default + per-workflow override) and the project types a workflow is used for.

Revision ID: 0101_stage_groups_project_types
Revises: 0100_ec_tool_projects
Create Date: 2026-12-19 10:00:00.000000

stage_master.stage_group      the stage's default group on the planning page (e.g. "Revise 1")
workflow_master.stage_group   this workflow's group for the stage; NULL = the Stage Master group
workflow_master.project_types project types this workflow is chosen for after MA (e.g. ["FULL_SERVICE"])

Idempotent: each column is added only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0101_stage_groups_project_types"
down_revision: Union[str, Sequence[str], None] = "0100_ec_tool_projects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    sm = _cols("stage_master")
    if sm and "stage_group" not in sm:
        op.add_column("stage_master", sa.Column("stage_group", sa.String(100), nullable=True))
    wm = _cols("workflow_master")
    if wm and "stage_group" not in wm:
        op.add_column("workflow_master", sa.Column("stage_group", sa.String(100), nullable=True))
    if wm and "project_types" not in wm:
        op.add_column("workflow_master", sa.Column("project_types", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    if "project_types" in _cols("workflow_master"):
        op.drop_column("workflow_master", "project_types")
    if "stage_group" in _cols("workflow_master"):
        op.drop_column("workflow_master", "stage_group")
    if "stage_group" in _cols("stage_master"):
        op.drop_column("stage_master", "stage_group")
