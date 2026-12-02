"""QA person per stage row (Unassigned → In progress → Assigned to QA → Ready to move).

Revision ID: 0077_stage_qa_assignee
Revises: 0076_stage_handback_checklist
Create Date: 2026-12-01 15:00:00.000000

The worker hands back to the QA person named at assignment (stages_details.qa_assignee).
The custody value stays 'returned_for_review'; the UI labels it "Assigned to QA".
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0077_stage_qa_assignee"
down_revision: Union[str, Sequence[str], None] = "0076_stage_handback_checklist"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    cols = {c["name"] for c in insp.get_columns("stages_details")}
    if "qa_assignee" not in cols:
        op.add_column("stages_details", sa.Column("qa_assignee", sa.String(150), nullable=True))
        if conn.dialect.name == "postgresql":
            op.create_foreign_key("fk_stages_details_qa_assignee_users", "stages_details", "users", ["qa_assignee"], ["username"],
                                  ondelete="SET NULL", onupdate="CASCADE")
    if "ix_stages_details_qa_assignee" not in {i["name"] for i in insp.get_indexes("stages_details")}:
        op.create_index("ix_stages_details_qa_assignee", "stages_details", ["qa_assignee"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if "ix_stages_details_qa_assignee" in {i["name"] for i in insp.get_indexes("stages_details")}:
        op.drop_index("ix_stages_details_qa_assignee", table_name="stages_details")
    if "qa_assignee" in {c["name"] for c in insp.get_columns("stages_details")}:
        op.drop_column("stages_details", "qa_assignee")
