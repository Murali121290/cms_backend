"""Add css_report_filepath to bod_jobs.

Revision ID: 0083_bod_css_report
Revises: 0082_stage_direct_move
Create Date: 2026-12-02 10:10:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "0083_bod_css_report"
down_revision = "0082_stage_direct_move"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [c["name"] for c in inspector.get_columns("bod_jobs")]
    if "css_report_filepath" not in columns:
        op.add_column("bod_jobs", sa.Column("css_report_filepath", sa.String(length=1024), nullable=True))


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [c["name"] for c in inspector.get_columns("bod_jobs")]
    if "css_report_filepath" in columns:
        op.drop_column("bod_jobs", "css_report_filepath")
