"""Project author as its own column: projects.author_name.

Revision ID: 0094_project_author_name
Revises: 0093_chapter_holds
Create Date: 2026-12-11 21:00:00.000000

Until now the author was only in projects.file_details["author_name"] (from the create page). The column is
added and filled from there; file_details keeps the value too, for older readers.
Idempotent: the column is only added when missing; the backfill only fills empty columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0094_project_author_name"
down_revision: Union[str, Sequence[str], None] = "0093_chapter_holds"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return table in insp.get_table_names() and any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if "projects" not in sa.inspect(op.get_bind()).get_table_names():
        return
    if not _has_column("projects", "author_name"):
        op.add_column("projects", sa.Column("author_name", sa.String(500), nullable=True))

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text(
            "UPDATE projects SET author_name = LEFT(BTRIM(file_details::json ->> 'author_name'), 500) "
            "WHERE (author_name IS NULL OR author_name = '') "
            "AND file_details IS NOT NULL "
            "AND COALESCE(BTRIM(file_details::json ->> 'author_name'), '') <> ''"
        ))
    else:  # sqlite / others: do it in Python
        import json
        rows = bind.execute(sa.text("SELECT id, file_details FROM projects WHERE author_name IS NULL OR author_name = ''")).fetchall()
        for pid, fd in rows:
            try:
                data = json.loads(fd) if isinstance(fd, str) else (fd or {})
            except (TypeError, ValueError):
                continue
            name = str((data or {}).get("author_name") or "").strip()[:500] if isinstance(data, dict) else ""
            if name:
                bind.execute(sa.text("UPDATE projects SET author_name = :n WHERE id = :i"), {"n": name, "i": pid})


def downgrade() -> None:
    if _has_column("projects", "author_name"):
        op.drop_column("projects", "author_name")
