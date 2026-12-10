"""Stage TAT rules: stage_master.tat_rule + client_tat, chapter_details.tat_counts.

Revision ID: 0091_stage_tat_rules
Revises: 0090_file_naming_formats
Create Date: 2026-12-09 12:00:00.000000

tat_rule   JSON (nullable)  the stage's default TAT {kind, levels, ...} (app.services.tat). NULL = derived from
                            the legacy sla_level1..3 / pages_level1..3 columns, so existing stages plan exactly as before.
client_tat JSON {client_code: tat_rule}  per-client override, same keys as client_owners (0089).
tat_counts JSON (nullable)  per-chapter counts the TAT needs: {proof_pages, counts: {key: n}, corrections: {stage: n}}.
Idempotent: columns are only added when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0091_stage_tat_rules"
down_revision: Union[str, Sequence[str], None] = "0090_file_naming_formats"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    stage_cols = _cols("stage_master")
    if "tat_rule" not in stage_cols:
        op.add_column("stage_master", sa.Column("tat_rule", sa.JSON(), nullable=True))
    if "client_tat" not in stage_cols:
        op.add_column("stage_master", sa.Column("client_tat", sa.JSON(), nullable=False, server_default="{}"))
    if "tat_counts" not in _cols("chapter_details"):
        op.add_column("chapter_details", sa.Column("tat_counts", sa.JSON(), nullable=True))


def downgrade() -> None:
    stage_cols = _cols("stage_master")
    for col in ("client_tat", "tat_rule"):
        if col in stage_cols:
            op.drop_column("stage_master", col)
    if "tat_counts" in _cols("chapter_details"):
        op.drop_column("chapter_details", "tat_counts")
