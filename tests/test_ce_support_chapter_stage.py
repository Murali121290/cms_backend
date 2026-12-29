"""Saving project language rules auto-creates the "CE support" chapter.

Its stage_name is a foreign key to stage_master. It was hard-coded to
"Job Initiation", so on a server without that stage every save failed with
ForeignKeyViolation (chapter_details_stage_name_fkey).
"""
from types import SimpleNamespace

from app.domains.workflow.models import ChapterInfo, StageMaster
from app.services.language_rule_service import _ensure_ce_support_chapter

PROJECT = SimpleNamespace(project_code="WKH_TEST_001")


def test_no_job_initiation_stage_creates_chapter_without_stage(db_session):
    ce = _ensure_ce_support_chapter(db_session, PROJECT)
    db_session.commit()
    assert ce.id and ce.stage_name is None


def test_uses_job_initiation_when_it_exists(db_session):
    db_session.add(StageMaster(stage_name="Job Initiation"))
    db_session.flush()
    ce = _ensure_ce_support_chapter(db_session, PROJECT)
    db_session.commit()
    assert ce.stage_name == "Job Initiation"


def test_falls_back_to_the_first_chapters_stage(db_session):
    db_session.add(StageMaster(stage_name="Copyediting"))
    db_session.flush()
    db_session.add(ChapterInfo(client="KLUPA02", project=PROJECT.project_code, chapters="ch001",
                               stage_name="Copyediting", status="In-progress"))
    db_session.flush()
    ce = _ensure_ce_support_chapter(db_session, PROJECT)
    db_session.commit()
    assert ce.stage_name == "Copyediting" and ce.client == "KLUPA02"
    # second save finds the same chapter
    assert _ensure_ce_support_chapter(db_session, PROJECT).id == ce.id
