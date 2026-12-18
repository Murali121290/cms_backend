"""Add bod_review_status, bod_assignee, bod_assignee_history, approved_on to bod_jobs

Revision ID: 0098_bod_review_assignee_fields
Revises: 0097_project_eisbn
Create Date: 2026-12-17 18:12:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0098_bod_review_assignee_fields'
down_revision = '0097_project_eisbn'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS bod_review_status VARCHAR(50)")
    op.execute("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS bod_assignee VARCHAR(255)")
    op.execute("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS bod_assignee_history JSONB DEFAULT '[]'::jsonb")
    op.execute("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS approved_on TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE bod_jobs DROP COLUMN IF EXISTS approved_on")
    op.execute("ALTER TABLE bod_jobs DROP COLUMN IF EXISTS bod_assignee_history")
    op.execute("ALTER TABLE bod_jobs DROP COLUMN IF EXISTS bod_assignee")
    op.execute("ALTER TABLE bod_jobs DROP COLUMN IF EXISTS bod_review_status")
