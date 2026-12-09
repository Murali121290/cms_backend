"""File naming formats table + seed (General fallback + 19 Excel formats).

Revision ID: 0090_file_naming_formats
Revises: 0089_stage_client_owners
Create Date: 2026-12-08 13:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0090_file_naming_formats"
down_revision: Union[str, Sequence[str], None] = "0089_stage_client_owners"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "file_naming_formats" not in tables:
        op.create_table(
            "file_naming_formats",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(length=150), nullable=False, unique=True),
            sa.Column("client_codes", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("is_general", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("kind", sa.String(length=20), nullable=False, server_default="book"),
            sa.Column("rule", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("source", sa.String(length=100), nullable=False, server_default="Client-wise Details.xlsx"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("updated_by", sa.String(length=150), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    from sqlalchemy.orm import Session
    from app.services.file_naming import seed_default_file_naming_formats

    session = Session(bind=bind)
    try:
        seed_default_file_naming_formats(session)
    finally:
        session.close()


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "file_naming_formats" in set(inspector.get_table_names()):
        op.drop_table("file_naming_formats")
