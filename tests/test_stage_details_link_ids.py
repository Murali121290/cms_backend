"""GET /api/v1/stage-details carries project_id / client_id / chapter_id for report row links."""
from app import models
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster


def test_stage_details_include_link_ids(db_session, auth_cookie_client):
    admin = models.User(username="links_admin", email="links_admin@example.com", password_hash="x", role="Admin", access_level="Admin")
    db_session.add(admin)
    db_session.add(StageMaster(stage_name="Copyediting", active_status=True))
    project = Project(code="LINK01", title="Linked Book", client_name="Client A", status="In-progress")
    db_session.add(project)
    chapter = ChapterInfo(client="Client A", project="LINK01", chapters="01", workflow="Workflow1", status="In-progress")
    db_session.add(chapter)
    db_session.commit()
    db_session.add_all([
        StageDetail(client="Client A", project="LINK01", chapters="01", stage_name="Copyediting", workflow="Workflow1", stage_status="In-progress"),
        StageDetail(client="Client A", project="LINK01", chapters="99", stage_name="Copyediting", workflow="Workflow1", stage_status="In-progress"),
    ])
    db_session.commit()

    client = auth_cookie_client(admin)
    res = client.get("/api/v1/stage-details?limit=1000")
    assert res.status_code == 200
    rows = {r["chapters"]: r for r in res.json() if r["project"] == "LINK01"}
    assert rows["01"]["project_id"] == project.id
    assert rows["01"]["chapter_id"] == chapter.id
    assert rows["01"]["project_title"] == "Linked Book"  # existing field unchanged
    assert "client_id" in rows["01"]
    # No ChapterInfo for "99": the link id stays None, the row is still returned.
    assert rows["99"]["project_id"] == project.id
    assert rows["99"]["chapter_id"] is None
