"""EC Tool projects: one per book, with its batches, runs (for the dashboard) and stored files.

Disk: <EC store>/p<project id>/... (store.py); the merged chapter state is a JSON file there, not a DB column
(a 100-chapter book's state is several MB).
"""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, Text

from app.database import Base


def _now():
    """Naive UTC (the columns are 'timestamp without time zone'); the API adds 'Z' when it sends them."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EcProject(Base):
    __tablename__ = "post_prod_ec_projects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client = Column(String(255), nullable=False, default="")  # client name at creation (kept as text)
    client_code = Column(String(100), nullable=True)
    title = Column(String(500), nullable=False)
    edition = Column(String(20), nullable=True)
    isbn = Column(String(40), nullable=True, index=True)
    author = Column(String(500), nullable=True)
    expected_chapters = Column(Integer, nullable=True)
    assignee = Column(String(255), nullable=True)
    setup = Column(JSON, nullable=True)  # book details, MS-page method, structure, naming, pickup pattern, previous log path
    chapters = Column(Integer, nullable=False, default=0)  # chapter sheets in the merged state
    latest_version = Column(Integer, nullable=False, default=0)
    output_stale = Column(Boolean, nullable=False, default=False)  # state changed after the latest output
    status = Column(String(30), nullable=False, default="new")  # new | in_progress | complete
    owner_id = Column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    owner_name = Column(String(255), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)
    is_deleted = Column(Boolean, nullable=False, default=False)
    files_purged = Column(Boolean, nullable=False, default=False)


class EcBatch(Base):
    __tablename__ = "post_prod_ec_batches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    n = Column(Integer, nullable=False)
    label = Column(String(255), nullable=True)
    # reading | review (conflicts / merge waiting) | merged | failed | discarded
    status = Column(String(30), nullable=False, default="reading")
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name = Column(String(255), nullable=True)
    files = Column(Integer, nullable=False, default=0)
    n_new = Column(Integer, nullable=False, default=0)
    n_replaced = Column(Integer, nullable=False, default=0)
    n_updated = Column(Integer, nullable=False, default=0)
    n_kept = Column(Integer, nullable=False, default=0)
    summary = Column(JSON, nullable=True)  # merge result: chapters per kind, lost edits, decisions
    output_version = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    merged_at = Column(DateTime, nullable=True)


class EcRun(Base):
    """One timed run (a batch read or an output build). The dashboard reads only this table."""

    __tablename__ = "post_prod_ec_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("post_prod_ec_batches.id", ondelete="SET NULL"), nullable=True)
    kind = Column(String(20), nullable=False)  # read | build
    status = Column(String(20), nullable=False, default="running")  # running | done | failed
    progress = Column(Float, nullable=False, default=0)
    message = Column(String(500), nullable=True)
    user_id = Column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_name = Column(String(255), nullable=True)
    files = Column(Integer, nullable=False, default=0)
    chapters = Column(Integer, nullable=False, default=0)
    started_at = Column(DateTime, nullable=False, default=_now, index=True)
    finished_at = Column(DateTime, nullable=True)
    heartbeat_at = Column(DateTime, nullable=True)
    duration_s = Column(Float, nullable=True)
    error = Column(Text, nullable=True)
    output_version = Column(Integer, nullable=True)


class EcFile(Base):
    __tablename__ = "post_prod_ec_files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("post_prod_ec_projects.id", ondelete="CASCADE"), nullable=False, index=True)
    batch_id = Column(Integer, ForeignKey("post_prod_ec_batches.id", ondelete="SET NULL"), nullable=True)
    role = Column(String(20), nullable=False)  # input | template | output | prev_log
    rel = Column(String(1000), nullable=False)  # path inside the upload, or the file name
    stored = Column(String(1000), nullable=False)  # path under the project folder
    size = Column(BigInteger, nullable=False, default=0)
    sha256 = Column(String(64), nullable=True, index=True)
    version = Column(Integer, nullable=True)  # outputs
    state = Column(String(20), nullable=False, default="active")  # active | replaced | not_used | duplicate
    note = Column(Text, nullable=True)  # outputs: JSON of the version's figures and the previous version's
    created_at = Column(DateTime, nullable=False, default=_now)
