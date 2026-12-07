"""Chapter sub-folders (chapter_folders + files.folder_id) and files.page_count.

Revision ID: 0087_chapter_folders
Revises: 0086_alter_bod_csv_entries
Create Date: 2026-12-07 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0087_chapter_folders"
down_revision: Union[str, Sequence[str], None] = "0086_alter_bod_csv_entries"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def _has_column(table: str, column: str) -> bool:
    return any(c["name"] == column for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_table("chapter_folders"):
        op.create_table(
            "chapter_folders",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("chapter_id", sa.BigInteger(), sa.ForeignKey("chapter_details.id", ondelete="CASCADE"), nullable=True),
            sa.Column("category", sa.String(length=100), nullable=False),
            sa.Column("parent_id", sa.Integer(), sa.ForeignKey("chapter_folders.id", ondelete="CASCADE"), nullable=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_chapter_folders_id", "chapter_folders", ["id"])
        op.create_index("ix_chapter_folders_project_id", "chapter_folders", ["project_id"])
        op.create_index("ix_chapter_folders_chapter_id", "chapter_folders", ["chapter_id"])
        op.create_index("ix_chapter_folders_parent_id", "chapter_folders", ["parent_id"])

    if not _has_column("files", "folder_id"):
        op.add_column("files", sa.Column("folder_id", sa.Integer(), nullable=True))
        op.create_foreign_key(
            "fk_files_folder_id_chapter_folders", "files", "chapter_folders",
            ["folder_id"], ["id"], ondelete="SET NULL",
        )
        op.create_index("ix_files_folder_id", "files", ["folder_id"])

    if not _has_column("files", "page_count"):
        op.add_column("files", sa.Column("page_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    if _has_column("files", "page_count"):
        op.drop_column("files", "page_count")
    if _has_column("files", "folder_id"):
        op.drop_index("ix_files_folder_id", table_name="files")
        op.drop_constraint("fk_files_folder_id_chapter_folders", "files", type_="foreignkey")
        op.drop_column("files", "folder_id")
    if _has_table("chapter_folders"):
        op.drop_table("chapter_folders")
