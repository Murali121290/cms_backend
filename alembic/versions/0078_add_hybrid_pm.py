"""Add hybrid_project_manager column to projects.

Revision ID: 0078_add_hybrid_pm
Revises: 0077_stg_trans_wf_name
Create Date: 2026-11-30 18:05:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0078_add_hybrid_pm"
down_revision: Union[str, Sequence[str], None] = "0077_stg_trans_wf_name"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "projects" not in set(inspector.get_table_names()):
        return

    cols = {c["name"] for c in inspector.get_columns("projects")}
    if "hybrid_project_manager" not in cols:
        op.add_column(
            "projects",
            sa.Column(
                "hybrid_project_manager",
                sa.String(length=150),
                sa.ForeignKey("users.username", ondelete="SET NULL", onupdate="CASCADE"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "projects" not in set(inspector.get_table_names()):
        return

    cols = {c["name"] for c in inspector.get_columns("projects")}
    if "hybrid_project_manager" in cols:
        op.drop_column("projects", "hybrid_project_manager")
