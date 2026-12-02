"""Per-stage hand-back checklist on stage_master.

Revision ID: 0076_stage_handback_checklist
Revises: 0079_fix_bod_tz_cols
Create Date: 2026-12-01 10:00:00.000000

Each item is {"key", "label", "kind": "confirm" | "question"}. An empty list means the stage uses the
generic checklist (app.domains.workflow.stage_service.GENERIC_HANDBACK_CHECKLIST).
"""
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0076_stage_handback_checklist"
down_revision: Union[str, Sequence[str], None] = "0079_fix_bod_tz_cols"  # after upstream 0076–0079 (file renamed 0080_…)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _c(key, label):
    return {"key": key, "label": label, "kind": "confirm"}


def _q(key, label):
    return {"key": key, "label": label, "kind": "question"}


_EDITING = [
    _c("track_changes", "Track changes reviewed and clean"),
    _c("author_queries", "Author queries inserted and numbered"),
    _c("style_sheet", "Style sheet updated"),
    _q("query", "Any query for the stage owner?"),
]

DEFAULT_CHECKLISTS = {
    "Pre-editing": [
        _c("qa_ran", "Pre-editing QA ran"),
        _c("figures_tagged", "Figures tagged"),
        _c("tables_tagged", "Tables tagged"),
        _c("references_validated", "References validated"),
        _q("missing_item", "Any missing item?"),
        _q("query", "Any query?"),
    ],
    "Copyediting": _EDITING,
    "Language Editing": _EDITING,
    "Technical Editing": _EDITING,
}


def upgrade() -> None:
    conn = op.get_bind()
    cols = {c["name"] for c in sa.inspect(conn).get_columns("stage_master")}
    if "handback_checklist" not in cols:
        op.add_column("stage_master", sa.Column("handback_checklist", sa.JSON(), nullable=False, server_default="[]"))

    for stage_name, items in DEFAULT_CHECKLISTS.items():
        conn.execute(
            sa.text(
                "UPDATE stage_master SET handback_checklist = CAST(:items AS JSON) "
                "WHERE LOWER(stage_name) = LOWER(:stage_name) "
                "AND (handback_checklist IS NULL OR CAST(handback_checklist AS TEXT) IN ('[]', 'null'))"
            ),
            {"items": json.dumps(items), "stage_name": stage_name},
        )


def downgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("stage_master")}
    if "handback_checklist" in cols:
        op.drop_column("stage_master", "handback_checklist")
