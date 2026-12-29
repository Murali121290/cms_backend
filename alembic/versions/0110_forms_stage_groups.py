"""Instruction Sheet + Query Form: old fixed form stages → each project's own stage groups.

Revision ID: 0110_forms_stage_groups
Revises: 0109_qh_complaints
Create Date: 2026-12-29 12:00:00.000000

The forms used one fixed list (Manuscript Analysis, Art, Design, Preediting, Language editing, First Proof,
Revise1, Revise2, Index, Digital, PM). They now use the stage groups of the project's own workflows
("Manuscript › Language Editing", "Art › Art", PM-owned stages → PM, Index separate; see
app/domains/project_forms/groups.py). For every project with instructions or queries, the stored values are
translated with groups.translate_legacy: project_instructions.form_stage, project_queries.from_stage / to_stage /
escalated_from and instruction_acks.form_stage. An old stage that maps to two groups (Digital → AltText + Digital
Delivery) copies the instruction to the second group; one with no match goes to All stages, flagged CHECK.
Projects without workflow stages keep the old names. Idempotent: values that already are group keys are skipped.
No schema change; downgrade is a no-op.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0110_forms_stage_groups"
down_revision: Union[str, Sequence[str], None] = "0109_qh_complaints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("project_instructions"):
        return
    from sqlalchemy.orm import Session
    import app.main  # noqa: F401  (configures every mapper before the ORM is used)
    from app.domains.project_forms import groups as G

    codes = {r[0] for r in bind.execute(sa.text(
        "SELECT project_code FROM project_instructions UNION SELECT project_code FROM project_queries"))}
    db = Session(bind=bind)
    try:
        for code in sorted(c for c in codes if c):
            G.convert_project(db, code)
        db.flush()
    finally:
        db.close()


def downgrade() -> None:
    pass
