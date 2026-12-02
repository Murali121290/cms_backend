"""Add division_codes to workflow_master and remove client_ids.

Revision ID: 0076_wf_division_codes
Revises: 0070_art_assessment_match_status
Create Date: 2026-11-30 12:56:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "0076_wf_division_codes"
down_revision: Union[str, Sequence[str], None] = "0070_art_assessment_match_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "workflow_master" not in set(inspector.get_table_names()):
        return

    cols = {c["name"] for c in inspector.get_columns("workflow_master")}

    if "division_codes" not in cols:
        op.add_column(
            "workflow_master",
            sa.Column(
                "division_codes",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default="[]",
                nullable=False,
            ),
        )

    if "client_ids" in cols:
        op.drop_column("workflow_master", "client_ids")


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "workflow_master" not in set(inspector.get_table_names()):
        return

    cols = {c["name"] for c in inspector.get_columns("workflow_master")}

    if "client_ids" not in cols:
        op.add_column(
            "workflow_master",
            sa.Column(
                "client_ids",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default="[]",
                nullable=False,
            ),
        )

    if "division_codes" in cols:
        op.drop_column("workflow_master", "division_codes")
