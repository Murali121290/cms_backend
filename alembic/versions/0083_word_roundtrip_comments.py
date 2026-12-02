"""Word round-trip: comment replies, Word ids, stage authors, soft delete; review audit trail.

Revision ID: 0083_word_roundtrip_comments
Revises: 0082_stage_direct_move
Create Date: 2026-12-02 16:00:00.000000

Comments from the uploaded Word file and comments added on the review pages are carried
through Structuring -> Reference -> Technical -> Language and written back into the .docx
(comments.xml, commentsExtended.xml, people.xml) on every save.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0083_word_roundtrip_comments"
down_revision: Union[str, Sequence[str], None] = "0082_stage_direct_move"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COMMENT_COLUMNS = (
    ("parent_uuid", sa.String(64)),
    ("word_comment_id", sa.Integer()),
    ("origin", sa.String(32)),
    ("stage", sa.String(16)),
    ("created_by_name", sa.String(150)),
    ("initials", sa.String(16)),
    ("word_date", sa.String(40)),
    ("deleted_at", sa.DateTime()),
    ("deleted_by_name", sa.String(150)),
    ("deleted_stage", sa.String(16)),
)


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    cols = {c["name"] for c in insp.get_columns("comments")}
    for name, type_ in _COMMENT_COLUMNS:
        if name not in cols:
            op.add_column("comments", sa.Column(name, type_, nullable=True))
    idx = {i["name"] for i in insp.get_indexes("comments")}
    if "ix_comments_parent_uuid" not in idx:
        op.create_index("ix_comments_parent_uuid", "comments", ["parent_uuid"])

    if "review_change_audit" not in insp.get_table_names():
        op.create_table(
            "review_change_audit",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("file_id", sa.Integer(), sa.ForeignKey("files.id", ondelete="CASCADE"), nullable=False),
            sa.Column("stage", sa.String(16), nullable=True),
            sa.Column("action", sa.String(32), nullable=False),
            sa.Column("comment_uuid", sa.String(64), nullable=True),
            sa.Column("change_id", sa.String(64), nullable=True),
            sa.Column("detail", sa.Text(), nullable=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("user_name", sa.String(150), nullable=True),
            sa.Column("at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_review_change_audit_file_id", "review_change_audit", ["file_id"])
        op.create_index("ix_review_change_audit_stage", "review_change_audit", ["stage"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if "review_change_audit" in insp.get_table_names():
        op.drop_index("ix_review_change_audit_stage", table_name="review_change_audit")
        op.drop_index("ix_review_change_audit_file_id", table_name="review_change_audit")
        op.drop_table("review_change_audit")
    idx = {i["name"] for i in insp.get_indexes("comments")}
    if "ix_comments_parent_uuid" in idx:
        op.drop_index("ix_comments_parent_uuid", table_name="comments")
    cols = {c["name"] for c in insp.get_columns("comments")}
    for name, _ in reversed(_COMMENT_COLUMNS):
        if name in cols:
            op.drop_column("comments", name)
