"""Add bod_review_history to bod_jobs

Revision ID: 0101_bod_review_history
Revises: 0100_ec_tool_projects
Create Date: 2026-12-19 11:56:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0101_bod_review_history"
down_revision = "0100_ec_tool_projects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE bod_jobs ADD COLUMN IF NOT EXISTS bod_review_history JSON DEFAULT '[]'::json")


def downgrade() -> None:
    op.execute("ALTER TABLE bod_jobs DROP COLUMN IF EXISTS bod_review_history")
