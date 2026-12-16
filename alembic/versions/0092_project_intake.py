"""Project intake: chapter_details.input_path + input_note.

Revision ID: 0092_project_intake
Revises: 0091_stage_tat_rules
Create Date: 2026-12-09 15:00:00.000000

input_path TEXT (nullable)  the share path the PM gave the MA team for an Inputs batch (instructions only;
                            the system never reads the share).
input_note TEXT (nullable)  the PM's note for that batch.
Intake state itself lives in projects.file_details["intake"] (no column).
Idempotent: columns are only added when missing.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0092_project_intake"
down_revision: Union[str, Sequence[str], None] = "0091_stage_tat_rules"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _cols(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    cols = _cols("chapter_details")
    for col in ("input_path", "input_note"):
        if col not in cols:
            op.add_column("chapter_details", sa.Column(col, sa.Text(), nullable=True))


def downgrade() -> None:
    cols = _cols("chapter_details")
    for col in ("input_note", "input_path"):
        if col in cols:
            op.drop_column("chapter_details", col)
