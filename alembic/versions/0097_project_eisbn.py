"""Project E-ISBN as its own column: projects.eisbn_no.

Revision ID: 0097_project_eisbn
Revises: 0096_project_workflow_copies
Create Date: 2026-12-14 19:00:00.000000

Until now the e-book ISBN was only in projects.file_details["ebook_isbn"] (from the PO). The column is added for
every project and filled from there; file_details keeps the value too.
Idempotent: the column is only added when missing; the backfill only fills empty columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0097_project_eisbn"
down_revision: Union[str, Sequence[str], None] = "0096_project_workflow_copies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table in insp.get_table_names() and any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if "projects" not in sa.inspect(op.get_bind()).get_table_names():
        return
    if not _has_column("projects", "eisbn_no"):
        op.add_column("projects", sa.Column("eisbn_no", sa.String(30), nullable=True))

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text(
            "UPDATE projects SET eisbn_no = LEFT(BTRIM(file_details::json ->> 'ebook_isbn'), 30) "
            "WHERE (eisbn_no IS NULL OR eisbn_no = '') "
            "AND file_details IS NOT NULL "
            "AND COALESCE(BTRIM(file_details::json ->> 'ebook_isbn'), '') <> ''"
        ))


def downgrade() -> None:
    if _has_column("projects", "eisbn_no"):
        op.drop_column("projects", "eisbn_no")
