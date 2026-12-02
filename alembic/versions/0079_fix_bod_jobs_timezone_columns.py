"""Convert bod_jobs timestamp columns to TIMESTAMP WITH TIME ZONE.

Revision ID: 0079_fix_bod_tz_cols
Revises: 0078_add_hybrid_pm
Create Date: 2026-12-01 14:38:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "0079_fix_bod_tz_cols"
down_revision: Union[str, Sequence[str], None] = "0078_add_hybrid_pm"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BOD_DATETIME_COLUMNS = (
    "created_at",
    "updated_at",
    "due_date",
    "dispatched_at",
    "fastrack_requested_date",
)


def upgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return

    inspector = sa.inspect(conn)
    if "bod_jobs" not in set(inspector.get_table_names()):
        return

    rows = conn.execute(
        sa.text(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'bod_jobs'
              AND column_name = ANY(:cols)
            """
        ),
        {"cols": list(BOD_DATETIME_COLUMNS)},
    ).fetchall()

    col_types = {row[0]: row[1] for row in rows}
    for col in BOD_DATETIME_COLUMNS:
        if col_types.get(col) == "timestamp without time zone":
            # Existing naive values were converted to the DB session timezone (PGTZ, e.g. Asia/Kolkata)
            # when inserted; re-attach that session timezone so the stored UTC instant is preserved.
            op.execute(
                sa.text(
                    f"""
                    ALTER TABLE bod_jobs
                    ALTER COLUMN {col} TYPE TIMESTAMP WITH TIME ZONE
                    USING {col} AT TIME ZONE COALESCE(NULLIF(current_setting('TIMEZONE', true), ''), 'Asia/Kolkata')
                    """
                )
            )


def downgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name != "postgresql":
        return

    inspector = sa.inspect(conn)
    if "bod_jobs" not in set(inspector.get_table_names()):
        return

    rows = conn.execute(
        sa.text(
            """
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'bod_jobs'
              AND column_name = ANY(:cols)
            """
        ),
        {"cols": list(BOD_DATETIME_COLUMNS)},
    ).fetchall()

    col_types = {row[0]: row[1] for row in rows}
    for col in BOD_DATETIME_COLUMNS:
        if col_types.get(col) == "timestamp with time zone":
            op.execute(
                sa.text(
                    f"""
                    ALTER TABLE bod_jobs
                    ALTER COLUMN {col} TYPE TIMESTAMP WITHOUT TIME ZONE
                    USING {col} AT TIME ZONE COALESCE(NULLIF(current_setting('TIMEZONE', true), ''), 'Asia/Kolkata')
                    """
                )
            )
