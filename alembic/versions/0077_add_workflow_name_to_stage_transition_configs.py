"""Add workflow_name column to stage_transition_configs.

Revision ID: 0077_stg_trans_wf_name
Revises: 0076_wf_division_codes
Create Date: 2026-11-30 13:06:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0077_stg_trans_wf_name"
down_revision: Union[str, Sequence[str], None] = "0076_wf_division_codes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "stage_transition_configs" not in set(inspector.get_table_names()):
        return

    cols = {c["name"] for c in inspector.get_columns("stage_transition_configs")}

    if "workflow_name" not in cols:
        op.add_column(
            "stage_transition_configs",
            sa.Column("workflow_name", sa.String(length=255), nullable=True),
        )

    # Drop old single unique constraint or unique index on client_code if present
    for uq in inspector.get_unique_constraints("stage_transition_configs"):
        if uq["column_names"] == ["client_code"]:
            op.drop_constraint(uq["name"], "stage_transition_configs", type_="unique")

    for idx in inspector.get_indexes("stage_transition_configs"):
        if idx["name"] == "ix_stage_transition_configs_client_code" and idx.get("unique"):
            op.drop_index("ix_stage_transition_configs_client_code", table_name="stage_transition_configs")
            op.create_index("ix_stage_transition_configs_client_code", "stage_transition_configs", ["client_code"], unique=False)

    # Create composite unique constraint on (client_code, workflow_name)
    existing_uqs = {uq["name"] for uq in inspector.get_unique_constraints("stage_transition_configs")}
    if "uq_stg_trans_client_workflow" not in existing_uqs:
        op.create_unique_constraint(
            "uq_stg_trans_client_workflow",
            "stage_transition_configs",
            ["client_code", "workflow_name"],
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "stage_transition_configs" not in set(inspector.get_table_names()):
        return

    for uq in inspector.get_unique_constraints("stage_transition_configs"):
        if uq["name"] == "uq_stg_trans_client_workflow":
            op.drop_constraint("uq_stg_trans_client_workflow", "stage_transition_configs", type_="unique")

    cols = {c["name"] for c in inspector.get_columns("stage_transition_configs")}
    if "workflow_name" in cols:
        op.drop_column("stage_transition_configs", "workflow_name")

    # Restore unique on client_code
    op.create_unique_constraint(
        "stage_transition_configs_client_code_key",
        "stage_transition_configs",
        ["client_code"],
    )
