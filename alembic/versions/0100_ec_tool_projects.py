"""EC Tool projects: projects, batches, runs, stored files.

Revision ID: 0098_ec_tool_projects
Revises: 0097_project_eisbn
Create Date: 2026-12-18 15:00:00.000000

Idempotent: each table is created only when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0100_ec_tool_projects"
down_revision: Union[str, Sequence[str], None] = "0099_user_languages"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    have = _tables()
    if "post_prod_ec_projects" not in have:
        op.create_table(
            "post_prod_ec_projects",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("client", sa.String(255), nullable=False, server_default=""),
            sa.Column("client_code", sa.String(100)),
            sa.Column("title", sa.String(500), nullable=False),
            sa.Column("edition", sa.String(20)),
            sa.Column("isbn", sa.String(40), index=True),
            sa.Column("author", sa.String(500)),
            sa.Column("expected_chapters", sa.Integer),
            sa.Column("assignee", sa.String(255)),
            sa.Column("setup", sa.JSON),
            sa.Column("chapters", sa.Integer, nullable=False, server_default="0"),
            sa.Column("latest_version", sa.Integer, nullable=False, server_default="0"),
            sa.Column("output_stale", sa.Boolean, nullable=False, server_default=sa.false()),
            sa.Column("status", sa.String(30), nullable=False, server_default="new"),
            sa.Column("owner_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="SET NULL"), index=True),
            sa.Column("owner_name", sa.String(255)),
            sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.Column("is_deleted", sa.Boolean, nullable=False, server_default=sa.false()),
            sa.Column("files_purged", sa.Boolean, nullable=False, server_default=sa.false()),
        )
    if "post_prod_ec_batches" not in have:
        op.create_table(
            "post_prod_ec_batches",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("project_id", sa.Integer, sa.ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("n", sa.Integer, nullable=False),
            sa.Column("label", sa.String(255)),
            sa.Column("status", sa.String(30), nullable=False, server_default="reading"),
            sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("user_name", sa.String(255)),
            sa.Column("files", sa.Integer, nullable=False, server_default="0"),
            sa.Column("n_new", sa.Integer, nullable=False, server_default="0"),
            sa.Column("n_replaced", sa.Integer, nullable=False, server_default="0"),
            sa.Column("n_updated", sa.Integer, nullable=False, server_default="0"),
            sa.Column("n_kept", sa.Integer, nullable=False, server_default="0"),
            sa.Column("summary", sa.JSON),
            sa.Column("output_version", sa.Integer),
            sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
            sa.Column("merged_at", sa.DateTime),
        )
    if "post_prod_ec_runs" not in have:
        op.create_table(
            "post_prod_ec_runs",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("project_id", sa.Integer, sa.ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("batch_id", sa.Integer, sa.ForeignKey("post_prod_ec_batches.id", ondelete="SET NULL")),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="running"),
            sa.Column("progress", sa.Float, nullable=False, server_default="0"),
            sa.Column("message", sa.String(500)),
            sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.id", ondelete="SET NULL"), index=True),
            sa.Column("user_name", sa.String(255)),
            sa.Column("files", sa.Integer, nullable=False, server_default="0"),
            sa.Column("chapters", sa.Integer, nullable=False, server_default="0"),
            sa.Column("started_at", sa.DateTime, nullable=False, server_default=sa.func.now(), index=True),
            sa.Column("finished_at", sa.DateTime),
            sa.Column("heartbeat_at", sa.DateTime),
            sa.Column("duration_s", sa.Float),
            sa.Column("error", sa.Text),
            sa.Column("output_version", sa.Integer),
        )
    if "post_prod_ec_files" not in have:
        op.create_table(
            "post_prod_ec_files",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("project_id", sa.Integer, sa.ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("batch_id", sa.Integer, sa.ForeignKey("post_prod_ec_batches.id", ondelete="SET NULL")),
            sa.Column("role", sa.String(20), nullable=False),
            sa.Column("rel", sa.String(1000), nullable=False),
            sa.Column("stored", sa.String(1000), nullable=False),
            sa.Column("size", sa.BigInteger, nullable=False, server_default="0"),
            sa.Column("sha256", sa.String(64), index=True),
            sa.Column("version", sa.Integer),
            sa.Column("state", sa.String(20), nullable=False, server_default="active"),
            sa.Column("note", sa.Text),
            sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        )


def downgrade() -> None:
    have = _tables()
    for t in ("post_prod_ec_files", "post_prod_ec_runs", "post_prod_ec_batches", "post_prod_ec_projects"):
        if t in have:
            op.drop_table(t)
