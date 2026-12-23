"""Quality Hub: single table qh_complaints (client complaint / feedback register).

Revision ID: 0109_qh_complaints
Revises: 0108_bod_reopen_draft
Create Date: 2026-12-23 12:00:00.000000

One row per complaint. Intake (PM / Team Manager), analysis (QA), CAPA actions,
comments and audit history all live in this table (lists stored as JSON).
publisher_id -> clients.id, job_id -> projects.id, team_id -> users.team (name).
Idempotent: the table and each index are created only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0109_qh_complaints"
down_revision: Union[str, Sequence[str], None] = "0108_bod_reopen_draft"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "qh_complaints"
INDEXES = {
    "ix_qh_status": ["status"],
    "ix_qh_publisher": ["publisher_id"],
    "ix_qh_job": ["job_id"],
    "ix_qh_analyst": ["analyst"],
    "ix_qh_received": ["received_date"],
}


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("cc_no", sa.String(30), nullable=False, unique=True),
            # Intake (PM / Team Manager)
            sa.Column("received_date", sa.Date(), nullable=False),
            sa.Column("received_via", sa.String(30), nullable=False, server_default="Email"),
            sa.Column("publisher_id", sa.Integer(), nullable=False),
            sa.Column("publisher_name", sa.String(150), nullable=False),
            sa.Column("client_contact", sa.String(200)),
            sa.Column("job_id", sa.Integer(), nullable=False),
            sa.Column("job_number", sa.String(100), nullable=False),
            sa.Column("job_pm", sa.String(100)),
            sa.Column("production_stage", sa.String(50), nullable=False),
            sa.Column("chapter", sa.String(150)),
            sa.Column("severity", sa.String(20), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("team_id", sa.String(150)),
            sa.Column("team_name", sa.String(150)),
            sa.Column("teams", sa.JSON(), nullable=True, server_default=sa.text("'[]'::json")),
            sa.Column("employees", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
            sa.Column("analyst", sa.String(100)),
            sa.Column("raised_by", sa.String(100), nullable=False),
            # Analysis (QA Analyst)
            sa.Column("status", sa.String(30), nullable=False, server_default="Open"),
            sa.Column("root_cause_category", sa.String(500)),
            sa.Column("root_cause", sa.Text()),
            sa.Column("impact", sa.Text()),
            sa.Column("is_repeat", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("repeat_of", sa.String(30)),
            sa.Column("actions", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
            sa.Column("comments", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
            sa.Column("attachments", sa.JSON(), nullable=True, server_default=sa.text("'[]'::json")),
            sa.Column("history", sa.JSON(), nullable=False, server_default=sa.text("'[]'::json")),
            sa.Column("closure_date", sa.Date()),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    existing = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(TABLE)}
    for name, cols in INDEXES.items():
        if name not in existing:
            op.create_index(name, TABLE, cols)


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
