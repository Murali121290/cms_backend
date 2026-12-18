"""Add languages column to users

Revision ID: 0099_user_languages
Revises: 0098_bod_review_assignee_fields
Create Date: 2026-12-18 14:06:00.000000

"""
from alembic import op

revision = '0099_user_languages'
down_revision = '0098_bod_review_assignee_fields'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS languages JSONB DEFAULT '[]'::jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS languages")
