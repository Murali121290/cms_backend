"""Update bod_csv_entries manifest columns and add CSV metadata columns to bod_jobs.

Revision ID: 0086_alter_bod_csv_entries
Revises: 0085_add_isbn_eisbn_cols
Create Date: 2026-12-04 12:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0086_alter_bod_csv_entries"
down_revision: Union[str, Sequence[str], None] = "0085_add_isbn_eisbn_cols"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_BOD_CSV_RENAMES: list[tuple[str, str, int]] = [
    ("titel", "title", 500),
    ("autor", "author", 500),
    ("breite", "width", 50),
    ("hoehe", "height", 50),
]

_BOD_CSV_NEW_COLUMNS: list[tuple[str, sa.types.TypeEngine]] = [
    ("title", sa.String(length=500)),
    ("author", sa.String(length=500)),
    ("publisher", sa.String(length=255)),
    ("bod_country", sa.String(length=100)),
    ("type", sa.String(length=100)),
    ("client", sa.String(length=100)),
    ("version", sa.String(length=50)),
    ("doi", sa.String(length=255)),
    ("priority", sa.String(length=50)),
    ("width", sa.String(length=50)),
    ("height", sa.String(length=50)),
    ("easytaz", sa.String(length=50)),
]

_BOD_CSV_LEGACY_DROP_COLUMNS: tuple[str, ...] = (
    "titel",
    "autor",
    "breite",
    "hoehe",
    "pages",
    "pdf_type",
)

_BOD_JOBS_NEW_COLUMNS: list[tuple[str, sa.types.TypeEngine]] = [
    ("title", sa.String(length=500)),
    ("author", sa.String(length=500)),
    ("publisher", sa.String(length=255)),
    ("bod_country", sa.String(length=100)),
    ("version", sa.String(length=50)),
]


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    csv_cols = {c["name"] for c in inspector.get_columns("bod_csv_entries")}
    for old_name, new_name, length in _BOD_CSV_RENAMES:
        if old_name in csv_cols and new_name not in csv_cols:
            op.alter_column(
                "bod_csv_entries",
                old_name,
                new_column_name=new_name,
                existing_type=sa.String(length=length),
                existing_nullable=True,
            )
            csv_cols.remove(old_name)
            csv_cols.add(new_name)

    for col_name, col_type in _BOD_CSV_NEW_COLUMNS:
        if col_name not in csv_cols:
            op.add_column("bod_csv_entries", sa.Column(col_name, col_type, nullable=True))
            csv_cols.add(col_name)

    for legacy_col in _BOD_CSV_LEGACY_DROP_COLUMNS:
        if legacy_col in csv_cols:
            op.drop_column("bod_csv_entries", legacy_col)
            csv_cols.remove(legacy_col)

    job_cols = {c["name"] for c in inspector.get_columns("bod_jobs")}
    for col_name, col_type in _BOD_JOBS_NEW_COLUMNS:
        if col_name not in job_cols:
            op.add_column("bod_jobs", sa.Column(col_name, col_type, nullable=True))


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    job_cols = {c["name"] for c in inspector.get_columns("bod_jobs")}
    for col_name, _ in reversed(_BOD_JOBS_NEW_COLUMNS):
        if col_name in job_cols:
            op.drop_column("bod_jobs", col_name)

    csv_cols = {c["name"] for c in inspector.get_columns("bod_csv_entries")}
    for col_name, _ in reversed(_BOD_CSV_NEW_COLUMNS):
        if col_name in csv_cols:
            op.drop_column("bod_csv_entries", col_name)
    if "pages" not in csv_cols:
        op.add_column("bod_csv_entries", sa.Column("pages", sa.Integer(), nullable=True))
    if "pdf_type" not in csv_cols:
        op.add_column("bod_csv_entries", sa.Column("pdf_type", sa.String(length=50), nullable=True))
