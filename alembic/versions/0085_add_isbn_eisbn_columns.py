"""Add eisbn to bod_csv_entries and isbn to bod_jobs and post_prod_ev_projects.

Revision ID: 0085_add_isbn_eisbn_cols
Revises: 0084_word_roundtrip_comments
Create Date: 2026-12-03 09:50:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0085_add_isbn_eisbn_cols"
down_revision: Union[str, Sequence[str], None] = "0084_word_roundtrip_comments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    csv_cols = {c["name"] for c in inspector.get_columns("bod_csv_entries")}
    if "eisbn" not in csv_cols:
        op.add_column("bod_csv_entries", sa.Column("eisbn", sa.String(length=100), nullable=True))
    csv_idx = {i["name"] for i in inspector.get_indexes("bod_csv_entries")}
    if "ix_bod_csv_entries_eisbn" not in csv_idx:
        op.create_index("ix_bod_csv_entries_eisbn", "bod_csv_entries", ["eisbn"])

    bod_cols = {c["name"] for c in inspector.get_columns("bod_jobs")}
    if "isbn" not in bod_cols:
        op.add_column("bod_jobs", sa.Column("isbn", sa.String(length=100), nullable=True))

    ev_cols = {c["name"] for c in inspector.get_columns("post_prod_ev_projects")}
    if "isbn" not in ev_cols:
        op.add_column("post_prod_ev_projects", sa.Column("isbn", sa.String(length=100), nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    ev_cols = {c["name"] for c in inspector.get_columns("post_prod_ev_projects")}
    if "isbn" in ev_cols:
        op.drop_column("post_prod_ev_projects", "isbn")

    bod_cols = {c["name"] for c in inspector.get_columns("bod_jobs")}
    if "isbn" in bod_cols:
        op.drop_column("bod_jobs", "isbn")

    csv_idx = {i["name"] for i in inspector.get_indexes("bod_csv_entries")}
    if "ix_bod_csv_entries_eisbn" in csv_idx:
        op.drop_index("ix_bod_csv_entries_eisbn", table_name="bod_csv_entries")
    csv_cols = {c["name"] for c in inspector.get_columns("bod_csv_entries")}
    if "eisbn" in csv_cols:
        op.drop_column("bod_csv_entries", "eisbn")
