"""Stage rounds: the same stage more than once ("Design correction · Round 2")."""
from sqlalchemy import text

from app.domains.workflow import rounds, stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster
from tests.test_samples_stage_edits import as_user, world  # noqa: F401  (fixtures)
from tests.test_stage_import import sqlite_arrays  # noqa: F401  (autouse: ARRAY on SQLite)


def test_round_names():
    assert rounds.round_name("Design correction", 2) == "Design correction · Round 2"
    assert rounds.parse("Design correction · Round 3") == ("Design correction", 3)
    assert rounds.parse("Design correction") is None
    assert rounds.next_round("Design correction", ["Design correction", "Design correction · Round 2"]) == \
        "Design correction · Round 3"
    assert rounds.next_round("Design correction · Round 2", ["Design correction"]) == "Design correction · Round 2"


def _chain(c, name):
    rows = c.get(f"/api/v1/workflows/{name}").json()
    first = next(r for r in rows if not r["previous_stage"])
    by = {r["stage_name"]: r for r in rows}
    out, cur = [], first
    while cur:
        out.append(cur["stage_name"])
        cur = by.get(cur["next_stage"])
    return out


def test_workflow_with_a_repeated_stage_gets_rounds(world, as_user):
    db = world["db"]
    db.execute(text("UPDATE stage_master SET group_email='design@example.com', stage_group='Design' "
                    "WHERE stage_name='Fact Check'"))
    db.commit()
    c = as_user(world["admin"])
    names = ["Job Initiation", "Fact Check", "Typesetting", "Fact Check", "Client review", "Fact Check", "Typesetting"]
    stages = [{"stage_name": n, "previous_stage": names[i - 1] if i else None,
               "next_stage": names[i + 1] if i < len(names) - 1 else None} for i, n in enumerate(names)]
    r = c.post("/api/v1/workflows", json={"workflow_name": "SPC-Design R", "division_codes": ["SPC"], "stages": stages})
    assert r.status_code == 201, r.text
    assert _chain(c, "SPC-Design R") == ["Job Initiation", "Fact Check", "Typesetting", "Fact Check · Round 2",
                                         "Client review", "Fact Check · Round 3", "Typesetting · Round 2"]
    db.expire_all()
    r2 = db.query(StageMaster).filter_by(stage_name="Fact Check · Round 2").one()
    assert (r2.round_of, r2.round_no, r2.group_email, r2.stage_group) == ("Fact Check", 2, "design@example.com", "Design")
    assert stage_service.next_stage_name(db, "SPC-Design R", "Client review") == "Fact Check · Round 3"

    # saving again keeps the rounds (no Round 4 / duplicates)
    r = c.put("/api/v1/workflows/SPC-Design R", json={"stages": stages})
    assert r.status_code == 200, r.text
    assert len(_chain(c, "SPC-Design R")) == 7
    assert db.query(StageMaster).filter(StageMaster.round_of == "Fact Check").count() == 2

    # the rounds follow the original
    r = c.put("/api/v1/stages/Fact Check", json={"group_email": "design-team@example.com"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert {s.group_email for s in db.query(StageMaster).filter_by(round_of="Fact Check")} == {"design-team@example.com"}
    listed = {s["stage_name"]: s for s in c.get("/api/v1/stages").json()}
    assert listed["Fact Check · Round 3"]["round_of"] == "Fact Check"


def test_repeat_a_completed_stage_on_one_project(world, as_user):
    db, pid = world["db"], world["project"].id
    c = as_user(world["admin"])
    body = {"action": "add", "stage": "Pre-editing · Round 2", "after": "Language Editing", "track": "manuscript"}
    pv = c.post(f"/api/v2/projects/{pid}/stage-edits/preview", json=body)
    assert pv.status_code == 200, pv.text
    assert sorted(a["chapter"] for a in pv.json()["affected"]) == ["02", "03"]
    assert db.query(StageMaster).filter_by(stage_name="Pre-editing · Round 2").count() == 0   # preview saves nothing
    r = c.post(f"/api/v2/projects/{pid}/stage-edits", json={**body, "reason": "Second pre-editing pass"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(StageMaster).filter_by(stage_name="Pre-editing · Round 2").one().round_of == "Pre-editing"
    ci2 = db.query(ChapterInfo).filter_by(project="BK1", chapters="02").one()
    assert stage_service.next_stage_name(db, ci2.workflow, "Language Editing") == "Pre-editing · Round 2"
    assert stage_service.next_stage_name(db, ci2.workflow, "Pre-editing · Round 2") == "Typesetting"
    # the completed first round is untouched; the shared workflow too
    first = db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Pre-editing").one()
    assert first.stage_status == "Completed" and first.actual_end_date is not None
    assert db.query(StageDetail).filter_by(project="BK1", chapters="02", stage_name="Pre-editing · Round 2").count() == 1
    assert stage_service.next_stage_name(db, "WF-M", "Language Editing") == "Typesetting"
