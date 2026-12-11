"""Stage custody lifecycle (/api/v2/workspace), legacy v1 auth, dashboard pipeline and schedule."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app import models
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster


# ── fixtures ──────────────────────────────────────────────────────────────────

def _stage(db, name, roles, owner=None, group_email=None, sla=3):
    db.execute(
        text("INSERT INTO stage_master (stage_name, description, roles, owner_designation, group_email, sla_level1, active_status) "
             "VALUES (:n, :n, :r, :o, :g, :s, 1)"),
        {"n": name, "r": roles, "o": owner, "g": group_email, "s": sla},
    )


def _user(db, username, role, team="Editorial Team", **kw):
    u = models.User(username=username, email=f"{username}@example.com", password_hash="x", role=role, team=team, **kw)
    db.add(u)
    return u


@pytest.fixture()
def world(db_session):
    db = db_session
    _stage(db, "Copyediting", '["Team Lead - Language Editing", "Copyeditor"]', owner="Team Lead - Language Editing",
           group_email="ce-leads@example.com")
    _stage(db, "Typesetting", '["Typesetter", "Team Lead - Production"]', owner="Team Lead - Production",
           group_email="ts-team@example.com")
    _stage(db, "Quality Control", '["QC Analyst"]')
    db.commit()
    for i, (stage, nxt) in enumerate([("Copyediting", "Typesetting"), ("Typesetting", "Quality Control"), ("Quality Control", None)]):
        db.add(WorkflowMaster(workflow_name="WF", stage_name=stage, next_stage=nxt))
    people = {
        "lead": _user(db, "ce_lead", "Team Lead - Language Editing"),
        "emp": _user(db, "ce_priya", "Copyeditor"),
        "emp2": _user(db, "ce_david", "Copyeditor"),
        "ts_lead": _user(db, "ts_lead", "Team Lead - Production", team="Production Team"),
        "pm": _user(db, "pm_marcus", "Project Manager", team="PM Team"),
        "admin": _user(db, "boss", "Admin", access_level="Admin"),
        "inactive": _user(db, "gone", "Copyeditor", active_status=False),
    }
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch01", workflow="WF", stage_name="Copyediting",
                       status="In-progress", manuscript_pages=30, project_manager_name="pm_marcus"))
    db.commit()
    now = datetime.now(timezone.utc)
    task = StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Copyediting", workflow="WF",
                       project_manager_name="pm_marcus", planned_start_date=now - timedelta(days=4),
                       planned_end_date=now - timedelta(days=2), stage_status="In-progress", custody_status="unassigned")
    ts = StageDetail(client="CUP", project="P1", chapters="Ch01", stage_name="Typesetting", workflow="WF",
                     planned_start_date=now + timedelta(days=1), planned_end_date=now + timedelta(days=4), stage_status="In-progress")
    db.add_all([task, ts])
    db.commit()
    return {"db": db, "task": task, "ts": ts, **people}


@pytest.fixture()
def as_user(auth_cookie_client):
    return lambda u: auth_cookie_client(u)


@pytest.fixture()
def mails(monkeypatch):
    sent = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    return sent


# ── custody lifecycle ─────────────────────────────────────────────────────────

def test_full_lifecycle_assign_handback_approve_move(world, as_user, mails):
    t = world["task"].id
    lead, emp = as_user(world["lead"]), as_user(world["emp"])

    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "priority": "High",
                                                              "notes": "Follow APA 7", "expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text
    assert r.json()["custody_status"] == "in_progress"
    assert r.json()["assignee_name"] == "ce_priya" and r.json()["priority"] == "High"
    assert any("assigned to you" in m["subject"] for m in mails)

    r = emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done, 2 author queries added.",
                                                               "checklist_confirmed": True, "expected_custody_status": "in_progress"})
    assert r.status_code == 200, r.text
    assert r.json()["custody_status"] == "returned_for_review"
    assert r.json()["handback_notes"].startswith("Done")

    r = lead.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve", "expected_custody_status": "returned_for_review"})
    assert r.status_code == 200 and r.json()["custody_status"] == "qa_approved"

    p = lead.get(f"/api/v2/workspace/tasks/{t}/move-next/preview").json()
    assert p["next_stage"] == "Typesetting"
    assert p["next_owner_username"] == "ts_lead"
    to = {x["email"] for x in p["to"]}
    cc = {x["email"] for x in p["cc"]}
    assert {"ts_lead@example.com", "ts-team@example.com"} <= to
    assert "pm_marcus@example.com" in cc
    assert p["late_days"] >= 2

    ts_plan = (world["db"].get(StageDetail, world["ts"].id).planned_start_date,
               world["db"].get(StageDetail, world["ts"].id).planned_end_date)
    mails.clear()
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "qa_approved"})
    assert r.status_code == 200, r.text
    assert r.json()["custody_status"] == "transitioned" and r.json()["stage_status"] == "Completed"
    assert r.json()["completion_delay_days"] >= 2
    assert len(mails) == 1 and "ts_lead@example.com" in mails[0]["to_email"]

    db = world["db"]
    db.expire_all()
    ts = db.get(StageDetail, world["ts"].id)
    assert ts.custody_status == "unassigned"          # arrives in the next owner's Inbound
    assert ts.assignee_name == "ts_lead"              # legacy: owner holds it
    # a delay stays a delay: the next stage keeps its approved dates
    assert (ts.planned_start_date, ts.planned_end_date) == ts_plan
    assert db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one().stage_name == "Typesetting"

    acts = lead.get(f"/api/v2/workspace/tasks/{t}/activity").json()["events"]
    actions = [e["action"] for e in acts]
    for a in ("assign", "handback", "approve", "move_next"):
        assert a in actions


def test_rework_loop_requires_notes_and_counts(world, as_user):
    t = world["task"].id
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "notify": False})
    emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "first pass done", "checklist_confirmed": True})

    assert lead.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "rework"}).status_code == 422
    r = lead.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "rework", "notes": "Fix the reference style"})
    assert r.status_code == 200
    assert r.json()["custody_status"] == "in_progress" and r.json()["rework_count"] == 1
    assert r.json()["rework_notes"] == "Fix the reference style"


def test_illegal_moves_and_stale_state_return_409(world, as_user):
    t = world["task"].id
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "CUSTODY_CONFLICT"

    lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "notify": False})
    # The screen still thinks it is unassigned -> conflict, and the current row is returned.
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_david", "qa_assignee": "ce_priya", "expected_custody_status": "unassigned"})
    assert r.status_code == 409
    assert r.json()["detail"]["current"]["assignee_name"] == "ce_priya"

    assert emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "done!", "checklist_confirmed": False}).status_code == 422


def test_permissions(world, as_user):
    t = world["task"].id
    emp, emp2, ts_lead = as_user(world["emp"]), as_user(world["emp2"]), as_user(world["ts_lead"])
    assert emp.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 403
    assert ts_lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 403
    as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "notify": False})
    assert emp2.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "not mine", "checklist_confirmed": True}).status_code == 403
    assert emp2.get(f"/api/v2/workspace/tasks/{t}/activity").status_code == 403
    assert as_user(world["admin"]).post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"}).status_code == 409


def _give_budget(world, days: int):
    """Move the fixture task's stage due date `days` ahead (it starts 2 days overdue)."""
    db = world["db"]
    sd = db.get(StageDetail, world["task"].id)
    sd.planned_end_date = datetime.now(timezone.utc) + timedelta(days=days)
    db.commit()


def _local_day(offset: int) -> str:
    from app.domains.workflow import stage_service
    return (stage_service.today_local() + timedelta(days=offset)).isoformat()


def test_assign_due_date_without_timezone_is_app_local_end_of_day(world, as_user):
    from app.domains.workflow import stage_service
    _give_budget(world, 6)
    day = _local_day(3)
    r = as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{world['task'].id}/assign",
                                    json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{day}T23:59:59", "notify": False})
    assert r.status_code == 200, r.text
    world["db"].expire_all()
    sd = world["db"].get(StageDetail, world["task"].id)
    assert stage_service.local_date(sd.planned_end_date).isoformat() == day


def test_assign_due_date_capped_at_stage_due(world, as_user):
    _give_budget(world, 2)
    lead, t = as_user(world["lead"]), world["task"].id
    stage_due = world["db"].get(StageDetail, t).planned_end_date
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{_local_day(5)}T23:59:59"})
    assert r.status_code == 422 and "stage due date" in r.text
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{_local_day(-1)}T23:59:59"})
    assert r.status_code == 422
    # pulling the date in is fine, and the stage due stays the planner's date for the next edit
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{_local_day(1)}T23:59:59", "notify": False})
    assert r.status_code == 200, r.text
    from app.domains.workflow import stage_service
    assert r.json()["stage_due_date"] == stage_service.local_date(stage_due).isoformat()
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_david", "qa_assignee": "ce_priya", "planned_end_date": f"{_local_day(2)}T23:59:59", "notify": False})
    assert r.status_code == 200, r.text


def test_due_before_planned_start_pulls_start_in(world, as_user):
    """Chapter arrived before its planned start (start tomorrow): due today must not break end >= start."""
    from app.domains.workflow import stage_service
    db, t = world["db"], world["task"].id
    sd = db.get(StageDetail, t)
    sd.planned_start_date = datetime.now(timezone.utc) + timedelta(days=1)
    sd.planned_end_date = datetime.now(timezone.utc) + timedelta(days=3)
    db.commit()
    r = as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{t}/assign",
                                    json={"assignee": "ce_priya", "qa_assignee": "ce_david", "notify": False,
                                          "planned_end_date": f"{_local_day(0)}T23:59:59"})
    assert r.status_code == 200, r.text
    db.expire_all()
    sd = db.get(StageDetail, t)
    assert stage_service.local_date(sd.planned_end_date) == stage_service.today_local()
    assert stage_service.as_utc(sd.planned_start_date) <= stage_service.as_utc(sd.planned_end_date)
    assert sd.history[-1].get("planned_start_moved_from")


def test_overdue_stage_can_only_be_assigned_due_today(world, as_user):
    lead, t = as_user(world["lead"]), world["task"].id   # fixture task is 2 days overdue
    assert lead.post(f"/api/v2/workspace/tasks/{t}/assign",
                     json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{_local_day(1)}T23:59:59"}).status_code == 422
    assert lead.post(f"/api/v2/workspace/tasks/{t}/assign",
                     json={"assignee": "ce_priya", "qa_assignee": "ce_david", "planned_end_date": f"{_local_day(0)}T23:59:59", "notify": False}).status_code == 200


def _rows(world, n, status, assignee):
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"Ch1{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status=status, assignee_name=assignee) for i in range(n)]
    db.add_all(rows)
    db.commit()
    return [r.id for r in rows]


def test_bulk_handback_by_assignee_and_owner(world, as_user, mails):
    mine = _rows(world, 2, "in_progress", "ce_priya")
    theirs = _rows(world, 1, "in_progress", "ce_david")
    emp = as_user(world["emp"])
    body = {"action": "handback", "task_ids": mine + theirs, "notes": "Pre-edit done, queries in file.",
            "checklist_confirmed": True, "item_notes": {str(mine[0]): "Fig 3 missing"}}
    r = emp.post("/api/v2/workspace/tasks/bulk", json=body)
    assert r.status_code == 200, r.text
    res = {x["task_id"]: x for x in r.json()["results"]}
    assert res[mine[0]]["status"] == "ok" and res[mine[1]]["status"] == "ok"
    assert res[theirs[0]]["status"] == "forbidden"            # an assignee can only hand back their own work
    assert res[mine[0]]["item"]["custody_status"] == "returned_for_review"
    assert "Fig 3 missing" in res[mine[0]]["item"]["handback_notes"]
    assert "Fig 3 missing" not in res[mine[1]]["item"]["handback_notes"]
    review_mails = [m for m in mails if "ready for review" in m["subject"]]
    assert len(review_mails) == 1 and "2 chapters" in review_mails[0]["subject"]   # one grouped email

    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={**body, "task_ids": theirs, "item_notes": None})
    assert r.json()["results"][0]["status"] == "ok"           # the stage owner may hand back anyone's work


def test_bulk_handback_validates_checklist_and_notes(world, as_user):
    ids = _rows(world, 1, "in_progress", "ce_priya")
    emp = as_user(world["emp"])
    base = {"action": "handback", "task_ids": ids}
    assert emp.post("/api/v2/workspace/tasks/bulk", json={**base, "notes": "Long enough note here", "checklist_confirmed": False}).status_code == 422
    assert emp.post("/api/v2/workspace/tasks/bulk", json={**base, "notes": "short", "checklist_confirmed": True}).status_code == 422
    done = _rows(world, 1, "returned_for_review", "ce_priya")
    r = emp.post("/api/v2/workspace/tasks/bulk", json={**base, "task_ids": done, "notes": "Long enough note here", "checklist_confirmed": True})
    assert r.json()["results"][0]["status"] == "skipped"


def test_bulk_rework_needs_note_and_owner(world, as_user, mails):
    ids = _rows(world, 2, "returned_for_review", "ce_priya")
    assert as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={"action": "rework", "task_ids": ids, "notes": "fix"}).status_code == 422
    r = as_user(world["emp"]).post("/api/v2/workspace/tasks/bulk", json={"action": "rework", "task_ids": ids, "notes": "Fix the reference style"})
    assert {x["status"] for x in r.json()["results"]} == {"forbidden"}
    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={"action": "rework", "task_ids": ids, "notes": "Fix the reference style"})
    assert {x["status"] for x in r.json()["results"]} == {"ok"}
    assert all(x["item"]["custody_status"] == "in_progress" and x["item"]["rework_count"] == 1 for x in r.json()["results"])
    assert len([m for m in mails if "rework" in m["subject"]]) == 1


def test_bulk_assign_with_due_date_cap(world, as_user):
    _give_budget(world, 2)
    lead, t = as_user(world["lead"]), world["task"].id
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "assign", "task_ids": [t], "assignee": "ce_priya", "qa_assignee": "ce_david",
                                                        "planned_end_date": f"{_local_day(9)}T23:59:59"})
    assert r.json()["results"][0]["status"] == "error" and "stage due date" in r.json()["results"][0]["message"]
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "assign", "task_ids": [t], "assignee": "ce_priya", "qa_assignee": "ce_david",
                                                        "planned_end_date": f"{_local_day(1)}T23:59:59", "notify": False})
    assert r.json()["results"][0]["status"] == "ok"


PRE_EDIT_LIST = [
    {"key": "qa_ran", "label": "Pre-editing QA ran", "kind": "confirm"},
    {"key": "figures", "label": "Figures tagged", "kind": "confirm"},
    {"key": "missing_item", "label": "Any missing item?", "kind": "question"},
    {"key": "query", "label": "Any query?", "kind": "question"},
]


def _set_checklist(world, stage="Copyediting", items=PRE_EDIT_LIST):
    from app.domains.workflow.models import StageMaster
    db = world["db"]
    st = db.query(StageMaster).filter(StageMaster.stage_name == stage).first()
    st.handback_checklist = items
    db.commit()


def _ok_answers(**over):
    base = {"qa_ran": True, "figures": True, "missing_item": "no", "query": "no"}
    base.update(over)
    return [{"key": k, "answer": v} for k, v in base.items()]


def test_stage_checklist_is_served_and_enforced(world, as_user):
    _set_checklist(world)
    ids = _rows(world, 1, "in_progress", "ce_priya")
    emp = as_user(world["emp"])
    url = f"/api/v2/workspace/tasks/{ids[0]}/handback"
    note = "Pre-edit done, see notes."

    # the stage's list travels with the task
    r = as_user(world["lead"]).get(f"/api/v2/workspace/tasks/{ids[0]}/activity")
    assert [i["key"] for i in r.json()["task"]["handback_checklist"]] == ["qa_ran", "figures", "missing_item", "query"]

    # old clients (tick-all flag only) can't skip a stage-specific list
    assert emp.post(url, json={"notes": note, "checklist_confirmed": True}).status_code == 422
    # unticked confirm / unanswered question / yes without detail
    assert emp.post(url, json={"notes": note, "checklist": _ok_answers(figures=False)}).status_code == 422
    assert "Any query" in emp.post(url, json={"notes": note, "checklist": _ok_answers()[:3]}).text
    bad = _ok_answers()
    bad[2] = {"key": "missing_item", "answer": "yes", "detail": ""}
    assert emp.post(url, json={"notes": note, "checklist": bad}).status_code == 422

    good = _ok_answers()
    good[2] = {"key": "missing_item", "answer": "yes", "detail": "Fig 3 missing"}
    r = emp.post(url, json={"notes": note, "checklist": good})
    assert r.status_code == 200, r.text
    item = r.json()
    assert "Any missing item: Yes — Fig 3 missing" in item["handback_notes"]
    assert "Any query: No" in item["handback_notes"]
    # the reviewer sees every point with its label and answer
    answers = {a["key"]: a for a in item["handback_checklist_answers"]}
    assert answers["qa_ran"]["answer"] is True and answers["qa_ran"]["label"] == "Pre-editing QA ran"
    assert answers["missing_item"]["answer"] == "yes" and answers["missing_item"]["detail"] == "Fig 3 missing"


def test_generic_stage_still_accepts_checklist_confirmed(world, as_user):
    ids = _rows(world, 1, "in_progress", "ce_priya")
    r = as_user(world["emp"]).post(f"/api/v2/workspace/tasks/{ids[0]}/handback",
                                   json={"notes": "Done, all clean now.", "checklist_confirmed": True})
    assert r.status_code == 200, r.text
    assert len(r.json()["handback_checklist_answers"]) == 3 and all(a["answer"] is True for a in r.json()["handback_checklist_answers"])


def test_bulk_handback_uses_each_stage_list(world, as_user):
    _set_checklist(world)
    ids = _rows(world, 2, "in_progress", "ce_priya")
    emp = as_user(world["emp"])
    base = {"action": "handback", "task_ids": ids, "notes": "Pre-edit done, see notes."}
    # no answers for the stage → each row fails with a clear message
    r = emp.post("/api/v2/workspace/tasks/bulk", json={**base, "checklist_by_stage": {"Typesetting": []}})
    assert {x["status"] for x in r.json()["results"]} == {"error"}
    r = emp.post("/api/v2/workspace/tasks/bulk", json={**base, "checklist_by_stage": {"Copyediting": _ok_answers()}})
    assert {x["status"] for x in r.json()["results"]} == {"ok"}
    assert all("Any missing item: No" in x["item"]["handback_notes"] for x in r.json()["results"])


def test_stage_master_checklist_round_trip(world, as_user):
    admin = as_user(world["admin"])
    body = {"handback_checklist": [{"label": "Figures tagged"}, {"label": "Figures tagged", "kind": "question"}]}
    r = admin.put("/api/v1/stages/Copyediting", json=body)
    assert r.status_code == 200, r.text
    keys = [i["key"] for i in r.json()["handback_checklist"]]
    assert keys == ["figures_tagged", "figures_tagged_2"]
    too_many = {"handback_checklist": [{"label": f"Item {i}"} for i in range(16)]}
    assert admin.put("/api/v1/stages/Copyediting", json=too_many).status_code == 422
    assert admin.put("/api/v1/stages/Copyediting", json={"handback_checklist": [{"label": "  "}]}).status_code == 422


# ── worker + QA person ────────────────────────────────────────────────────────

def _assign(world, as_user, qa="ce_david", worker="ce_priya"):
    return as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{world['task'].id}/assign",
                                       json={"assignee": worker, "qa_assignee": qa, "notify": False})


def test_assign_requires_a_valid_qa_person(world, as_user):
    lead, t = as_user(world["lead"]), world["task"].id
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya"})
    assert r.status_code == 422 and "QA person" in r.text
    assert _assign(world, as_user, qa="ce_priya").status_code == 422            # QA can't be the worker
    assert _assign(world, as_user, qa="pm_marcus").status_code == 422           # not allowed in the stage
    r = _assign(world, as_user)
    assert r.status_code == 200 and r.json()["qa_assignee"] == "ce_david"
    # reassigning the worker keeps the QA person
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_lead", "notify": False})
    assert r.status_code == 200 and r.json()["qa_assignee"] == "ce_david"
    # unassigning clears both
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": None})
    assert r.json()["qa_assignee"] is None and r.json()["custody_status"] == "unassigned"


def test_handback_goes_to_qa_person_who_reviews(world, as_user, mails):
    db, t = world["db"], world["task"].id
    _assign(world, as_user)
    emp, qa, other = as_user(world["emp"]), as_user(world["emp2"]), as_user(world["ts_lead"])
    mails.clear()
    r = emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done, two queries added.", "checklist_confirmed": True})
    assert r.status_code == 200 and r.json()["custody_status"] == "returned_for_review"
    db.expire_all()
    info = db.query(ChapterInfo).filter(ChapterInfo.chapters == "Ch01").first()
    assert info.current_assignee_name == "ce_david"                            # chapter now with QA
    qa_mail = [m for m in mails if "assigned to you for QA" in m["subject"]]
    assert qa_mail and qa_mail[0]["to_email"] == "ce_david@example.com"

    # the QA person sees it in their workspace
    mine = qa.get("/api/v2/dashboard/workspaces").json()["user_workspace"]["assignments"]
    assert [i["id"] for i in mine if i["custody_status"] == "returned_for_review"] == [t]

    # someone else can't review; the QA person sends it back → holder is the worker again
    assert other.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"}).status_code == 403
    r = qa.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "rework", "notes": "Fix table 2"})
    assert r.status_code == 200 and r.json()["custody_status"] == "in_progress"
    db.expire_all()
    assert db.query(ChapterInfo).filter(ChapterInfo.chapters == "Ch01").first().current_assignee_name == "ce_priya"

    # hand back again → QA approves → only the stage owner moves it on
    emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Fixed table 2, all good.", "checklist_confirmed": True})
    r = qa.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["custody_status"] == "qa_approved" and r.json()["qa_approved_by"] == "ce_david"
    assert qa.post(f"/api/v2/workspace/tasks/{t}/move-next", json={}).status_code == 403
    assert as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{t}/move-next", json={"notify": False}).status_code == 200


def test_stage_owner_can_still_review_and_change_qa(world, as_user):
    db, t = world["db"], world["task"].id
    _assign(world, as_user)
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done, two queries added.", "checklist_confirmed": True})
    # change QA while it waits for QA → the chapter moves to the new QA person
    assert lead.post(f"/api/v2/workspace/tasks/{t}/qa", json={"qa_assignee": "ce_priya"}).status_code == 422   # = worker
    r = lead.post(f"/api/v2/workspace/tasks/{t}/qa", json={"qa_assignee": "ce_lead", "notify": False})
    assert r.status_code == 200 and r.json()["qa_assignee"] == "ce_lead"
    db.expire_all()
    assert db.query(ChapterInfo).filter(ChapterInfo.chapters == "Ch01").first().current_assignee_name == "ce_lead"
    assert as_user(world["emp2"]).post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"}).status_code == 403
    assert lead.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"}).status_code == 200
    # employees can't change QA
    assert emp.post(f"/api/v2/workspace/tasks/{t}/qa", json={"qa_assignee": "ce_david"}).status_code == 403


def test_bulk_review_by_qa_person(world, as_user):
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"Ch3{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="returned_for_review", assignee_name="ce_priya",
                        qa_assignee="ce_david" if i < 2 else "ce_lead") for i in range(3)]
    db.add_all(rows)
    db.commit()
    r = as_user(world["emp2"]).post("/api/v2/workspace/tasks/bulk", json={"action": "approve", "task_ids": [x.id for x in rows]})
    assert [x["status"] for x in r.json()["results"]] == ["ok", "ok", "forbidden"]


def test_group_move_with_edited_email_sends_one_mail(world, as_user, mails):
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"0{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="qa_approved", assignee_name="ce_priya") for i in (1, 2)]
    db.add_all(rows)
    for r in rows:
        db.add(ChapterInfo(client="CUP", project="P1", chapters=r.chapters, workflow="WF", stage_name="Copyediting", status="In-progress"))
    db.commit()
    mails.clear()
    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={
        "action": "move_next", "task_ids": [x.id for x in rows],
        "email": {"to": ["ts-owner@example.com", "{next_stage_owner_emails}"], "cc": ["pm@example.com"],
                  "subject": "Edited subject · Copyediting → Typesetting", "body": "Hello team,\n\n{chapter_table}\n\nThanks",
                  "shipment_notes": "Batch 1"}})
    assert r.status_code == 200, r.text
    assert {x["status"] for x in r.json()["results"]} == {"ok"}
    assert len(mails) == 1                                              # one edited mail, not one per chapter
    m = mails[0]
    assert m["to_email"] == "ts-owner@example.com"                      # unresolved placeholders dropped
    # edited CC kept, plus the stage owner (who moved them) and the chapters' assignee — always copied
    assert m["cc_emails"] == ["pm@example.com", "ce_lead@example.com", "ce_priya@example.com"]
    assert "Edited subject" in m["subject"]
    assert "Batch 1" in (m["html_body"] or "") or "Batch 1" in m["text_body"]


def test_group_move_without_email_override_keeps_per_chapter_mails(world, as_user, mails):
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"0{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="qa_approved", assignee_name="ce_priya") for i in (3, 4)]
    db.add_all(rows)
    for r in rows:
        db.add(ChapterInfo(client="CUP", project="P1", chapters=r.chapters, workflow="WF", stage_name="Copyediting", status="In-progress"))
    db.commit()
    mails.clear()
    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={"action": "move_next", "task_ids": [x.id for x in rows]})
    assert {x["status"] for x in r.json()["results"]} == {"ok"}
    assert len(mails) == 2


# ── direct-move (single person) stages ────────────────────────────────────────

def _make_direct(world, stage="Copyediting", on=True):
    from app.domains.workflow.models import StageMaster
    db = world["db"]
    st = db.query(StageMaster).filter(StageMaster.stage_name == stage).first()
    st.direct_move = on
    db.commit()


def test_direct_stage_moves_from_any_status_without_qa(world, as_user, mails):
    _make_direct(world)
    db, t = world["db"], world["task"].id               # fixture task is Unassigned in Copyediting
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    # hand back / review don't apply here
    r = emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done with all of it now.", "checklist_confirmed": True})
    assert r.status_code in (403, 409)
    assert emp.post(f"/api/v2/workspace/tasks/{t}/move-next", json={}).status_code == 403   # owner only
    r = lead.get("/api/v2/dashboard/workspaces").json()
    assert any(i["id"] == t and i["direct_move"] for i in r["pipeline"]["items"])
    assert any(s["stage_name"] == "Copyediting" and s["direct_move"] for s in r["pipeline"]["stages"])
    mails.clear()
    r = lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={"expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text
    assert r.json()["custody_status"] == "transitioned"
    db.expire_all()
    assert db.query(ChapterInfo).filter(ChapterInfo.chapters == "Ch01").first().stage_name == "Typesetting"
    assert len(mails) == 1 and "QA-approved" not in mails[0]["text_body"]


def test_direct_stage_group_move_mixed_statuses(world, as_user, mails):
    _make_direct(world)
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"1{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status=s, assignee_name=None if s == "unassigned" else "ce_priya")
            for i, s in enumerate(["unassigned", "in_progress", "returned_for_review"])]
    db.add_all(rows)
    for r in rows:
        db.add(ChapterInfo(client="CUP", project="P1", chapters=r.chapters, workflow="WF", stage_name="Copyediting", status="In-progress"))
    db.commit()
    mails.clear()
    lead = as_user(world["lead"])
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "move_next", "task_ids": [x.id for x in rows],
                                                        "email": {"to": ["ts@example.com"], "subject": "JI done", "body": "{chapter_table}"}})
    assert [x["status"] for x in r.json()["results"]] == ["ok", "ok", "ok"]
    assert len(mails) == 1
    # hand back / QA group actions are skipped in a direct stage
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "handback", "task_ids": [world["task"].id],
                                                        "notes": "Done with all of it now.", "checklist_confirmed": True})
    assert r.json()["results"][0]["status"] == "skipped"


def test_direct_stage_owner_group_assigns_without_qa_and_worker_moves_on(world, as_user, mails):
    _make_direct(world)
    db = world["db"]
    rows = [StageDetail(client="CUP", project="P1", chapters=f"3{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="unassigned") for i in range(3)]
    db.add_all(rows)
    for r in rows:
        db.add(ChapterInfo(client="CUP", project="P1", chapters=r.chapters, workflow="WF", stage_name="Copyediting", status="In-progress"))
    db.commit()
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    # stage owner assigns 3 chapters to one team member — no QA person needed
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "assign", "task_ids": [x.id for x in rows], "assignee": "ce_priya"})
    assert [x["status"] for x in r.json()["results"]] == ["ok", "ok", "ok"], r.text
    db.expire_all()
    assert all(db.get(StageDetail, x.id).assignee_name == "ce_priya" and db.get(StageDetail, x.id).qa_assignee is None for x in rows)
    # single reassign works too, still no QA
    r = lead.post(f"/api/v2/workspace/tasks/{rows[0].id}/assign", json={"assignee": "ce_david"})
    assert r.status_code == 200, r.text
    # the team member moves their finished chapter straight to the next stage
    assert emp.post(f"/api/v2/workspace/tasks/{rows[1].id}/move-next", json={"notify": False}).status_code == 200
    db.expire_all()
    assert db.query(ChapterInfo).filter(ChapterInfo.chapters == rows[1].chapters).first().stage_name == "Typesetting"


def test_direct_stage_assignee_moves_own_chapters(world, as_user, mails):
    _make_direct(world)
    db = world["db"]
    mine = [StageDetail(client="CUP", project="P1", chapters=f"2{i}", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="in_progress", assignee_name="ce_priya") for i in range(3)]
    db.add_all(mine)
    for r in mine:
        db.add(ChapterInfo(client="CUP", project="P1", chapters=r.chapters, workflow="WF", stage_name="Copyediting", status="In-progress"))
    db.commit()
    emp, other = as_user(world["emp"]), as_user(world["emp2"])
    # someone else can't move Priya's chapters
    assert other.post(f"/api/v2/workspace/tasks/{mine[0].id}/move-next", json={}).status_code == 403
    # Priya moves one, then the rest as a group with an edited email (stage owner copied)
    mails.clear()
    assert emp.post(f"/api/v2/workspace/tasks/{mine[0].id}/move-next", json={}).status_code == 200
    single_cc = " ".join(mails[-1]["cc_emails"] or [])
    assert "ce_lead@example.com" in single_cc and "ce_priya@example.com" in single_cc   # owner + the person who moved it
    mails.clear()
    r = emp.post("/api/v2/workspace/tasks/bulk", json={"action": "move_next", "task_ids": [mine[1].id, mine[2].id, world["task"].id],
                                                       "email": {"to": ["ts@example.com"], "subject": "MA done", "body": "{chapter_table}"}})
    res = {x["task_id"]: x["status"] for x in r.json()["results"]}
    assert res[mine[1].id] == "ok" and res[mine[2].id] == "ok"
    assert res[world["task"].id] == "forbidden"                      # not hers (unassigned)
    assert len(mails) == 1 and "ce_lead@example.com" in (mails[0]["cc_emails"] or [])
    assert "ce_priya@example.com" in (mails[0]["cc_emails"] or [])


def test_employee_cannot_move_in_worker_qa_stage(world, as_user):
    ids = _rows(world, 1, "in_progress", "ce_priya")
    assert as_user(world["emp"]).post(f"/api/v2/workspace/tasks/{ids[0]}/move-next", json={}).status_code == 403


def test_non_direct_stage_still_needs_ready_to_move(world, as_user):
    t = world["task"].id
    r = as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{t}/move-next", json={})
    assert r.status_code == 409


def test_stage_master_direct_move_round_trip(world, as_user):
    admin = as_user(world["admin"])
    r = admin.put("/api/v1/stages/Copyediting", json={"direct_move": True})
    assert r.status_code == 200 and r.json()["direct_move"] is True
    r = admin.put("/api/v1/stages/Copyediting", json={"direct_move": False})
    assert r.json()["direct_move"] is False


def test_legacy_row_without_qa_is_reviewed_by_owner(world, as_user):
    ids = _rows(world, 1, "in_progress", "ce_priya")
    as_user(world["emp"]).post(f"/api/v2/workspace/tasks/{ids[0]}/handback", json={"notes": "Done, all clean now.", "checklist_confirmed": True})
    assert as_user(world["emp2"]).post(f"/api/v2/workspace/tasks/{ids[0]}/review", json={"decision": "approve"}).status_code == 403
    assert as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{ids[0]}/review", json={"decision": "approve"}).status_code == 200


def test_bulk_files_follow_chapter_rights(world, as_user):
    from app.domains.projects.models import Project
    db = world["db"]
    p = Project(project_code="P1", project_title="Book P1", client_name="CUP")
    db.add(p)
    db.commit()
    ch = db.query(ChapterInfo).filter(ChapterInfo.chapters == "Ch01").first()
    lead, emp, other = as_user(world["lead"]), as_user(world["emp"]), as_user(world["emp2"])
    # stage owner may change the chapter's files; the employees may not (not theirs yet)
    assert ch.id in lead.get(f"/api/v2/workspace/projects/{p.id}/tasks").json()["writable_chapter_ids"]
    assert emp.get(f"/api/v2/workspace/projects/{p.id}/tasks").json()["writable_chapter_ids"] == []
    lead.post(f"/api/v2/workspace/tasks/{world['task'].id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_lead", "notify": False})
    assert ch.id in emp.get(f"/api/v2/workspace/projects/{p.id}/tasks").json()["writable_chapter_ids"]
    # bulk download: someone who can't open the chapter gets 403, not its files
    body = {"chapter_ids": [ch.id], "categories": ["Manuscript"]}
    assert other.post(f"/api/v2/projects/{p.id}/bulk-download", json=body).status_code == 403
    assert other.get(f"/api/v2/projects/{p.id}/bulk-files-summary").json()["chapters"] == []


def test_project_tasks_lists_current_stage_rows(world, as_user):
    db = world["db"]
    from app.domains.projects.models import Project
    p = Project(project_code="P1", project_title="Book P1", client_name="CUP")
    db.add(p)
    db.commit()
    r = as_user(world["lead"]).get(f"/api/v2/workspace/projects/{p.id}/tasks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["tasks"]) == 1
    row = body["tasks"][0]
    assert row["item"]["id"] == world["task"].id and row["can_manage"] is True
    assert "Copyediting" in body["people"]
    emp = as_user(world["emp"]).get(f"/api/v2/workspace/projects/{p.id}/tasks").json()
    assert all(not x["can_manage"] for x in emp["tasks"]) and emp["people"] == {}


def test_assign_rejects_unknown_or_inactive_user(world, as_user):
    lead = as_user(world["lead"])
    t = world["task"].id
    assert lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "nobody", "qa_assignee": "boss"}).status_code == 422
    assert lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "gone", "qa_assignee": "boss"}).status_code == 422


def test_bulk_reports_per_item(world, as_user):
    db = world["db"]
    extra = StageDetail(client="CUP", project="P1", chapters="Ch02", stage_name="Copyediting", workflow="WF",
                        stage_status="In-progress", custody_status="returned_for_review", assignee_name="ce_david")
    db.add(extra)
    db.commit()
    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk",
                                    json={"action": "approve", "task_ids": [world["task"].id, extra.id, 999999]})
    assert r.status_code == 200
    res = {x["task_id"]: x["status"] for x in r.json()["results"]}
    assert res[extra.id] == "ok" and res[world["task"].id] == "skipped" and res[999999] == "error"


# ── legacy v1 endpoints: auth + custody sync ──────────────────────────────────

def test_v1_mutations_require_login(client, world):
    assert client.post("/api/v1/stage-details/bulk-assign", json={"assignee_name": None, "targets": []}).status_code == 401
    assert client.post("/api/v1/stage-details/project/P1/chapter/Ch01/stage/Copyediting/assign", json={"assignee_name": None}).status_code == 401
    assert client.post("/api/v1/stage-details/project/P1/chapter/Ch01/stage-transition",
                       json={"from_stage": "Copyediting", "to_stage": "Typesetting"}).status_code == 401
    assert client.post("/api/v1/stage-details/project/P1/shift-planned-dates", json={"chapters": "Ch01", "stage_names": [], "days": 1}).status_code == 401
    assert client.delete(f"/api/v1/stage-details/{world['task'].id}").status_code == 401


def test_v1_role_rules(world, as_user):
    emp, lead, admin = as_user(world["emp"]), as_user(world["lead"]), as_user(world["admin"])
    url = "/api/v1/stage-details/project/P1/chapter/Ch01/stage/Copyediting/assign"
    assert emp.post(url, json={"assignee_name": "ce_priya"}).status_code == 403
    r = lead.post(url, json={"assignee_name": "ce_priya"})
    assert r.status_code == 200
    world["db"].expire_all()
    assert world["db"].get(StageDetail, world["task"].id).custody_status == "in_progress"   # legacy assign keeps custody in sync

    assert lead.post(url, json={"assignee_name": "ghost"}).status_code == 422
    assert lead.post(url, json={"assignee_name": "ce_priya", "dt": "not-a-date"}).status_code == 422
    assert lead.delete(f"/api/v1/stage-details/{world['task'].id}").status_code == 403
    big = {"assignee_name": None, "targets": [{"project": "P", "chapters": str(i), "stage_name": "Copyediting"} for i in range(501)]}
    assert admin.post("/api/v1/stage-details/bulk-assign", json=big).status_code == 422
    assert admin.post("/api/v1/stage-details/project/P1/shift-planned-dates",
                      json={"chapters": "Ch01", "stage_names": ["Copyediting"], "days": 400}).status_code == 422


def test_v1_transition_validation_and_self_proceed(world, as_user):
    emp, emp2, lead = as_user(world["emp"]), as_user(world["emp2"]), as_user(world["lead"])
    url = "/api/v1/stage-details/project/P1/chapter/Ch01/stage-transition"
    lead.post("/api/v1/stage-details/project/P1/chapter/Ch01/stage/Copyediting/assign", json={"assignee_name": "ce_priya"})
    # Not downstream in workflow WF
    assert lead.post(url, json={"from_stage": "Typesetting", "to_stage": "Copyediting"}).status_code == 422
    # Someone who neither manages the stage nor holds the chapter
    assert emp2.post(url, json={"from_stage": "Copyediting", "to_stage": "Typesetting"}).status_code == 403
    # The assignee may proceed their own chapter (Chapter detail page flow)
    r = emp.post(url, json={"from_stage": "Copyediting", "to_stage": "Typesetting"})
    assert r.status_code == 200, r.text
    assert r.json()["stage_name"] == "Typesetting"


def test_v1_assign_creates_missing_row_with_real_client(world, as_user):
    r = as_user(world["admin"]).post("/api/v1/stage-details/project/P1/chapter/Ch01/stage/Quality Control/assign",
                                     json={"assignee_name": None})
    assert r.status_code == 200
    assert r.json()["client"] == "CUP"        # was set to the project code before
    assert r.json()["workflow"] == "WF"


# ── dashboard pipeline + schedule ─────────────────────────────────────────────

def test_dashboard_pipeline_for_stage_owner(world, as_user):
    r = as_user(world["lead"]).get("/api/v2/dashboard/workspaces?completed_days=30")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["role"] == "teamlead"
    pipe = data["pipeline"]
    stage = next(s for s in pipe["stages"] if s["stage_name"] == "Copyediting")
    assert stage["can_manage"] is True and stage["group_email"] == "ce-leads@example.com"
    assert stage["owner_username"] == "ce_lead"
    assert stage["next_stage"] == "Typesetting"
    item = next(i for i in pipe["items"] if i["id"] == world["task"].id)
    assert item["custody_status"] == "unassigned" and item["next_stage"] == "Typesetting"
    assert item["delayed"] is True and item["delay_days"] >= 2
    assert {p["username"] for p in pipe["people"]} >= {"ce_priya", "ce_david"}


def test_dashboard_handles_user_without_role(world, as_user):
    db = world["db"]
    _user(db, "no_role_user", None)
    db.commit()
    mgr = _user(db, "big_boss", "Senior Project Manager", team="Management")
    db.commit()
    r = as_user(mgr).get("/api/v2/dashboard/workspaces")
    assert r.status_code == 200, r.text
    # Only Admin gets the all-users board now; a Senior PM with nothing mapped sees their own tasks.
    assert r.json()["role"] == "user" and r.json()["no_mapped_stages"] is True
    r = as_user(world["admin"]).get("/api/v2/dashboard/workspaces")
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "manager"
    assert any(m["username"] == "no_role_user" and m["role"] is None for m in r.json()["manager_workspace"]["members"])


def test_schedule_range_and_scope(world, as_user):
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    today = datetime.now(timezone.utc).date()
    q = f"date_from={(today - timedelta(days=6)).isoformat()}&date_to={(today + timedelta(days=7)).isoformat()}"
    r = lead.get(f"/api/v2/workspace/stages/Copyediting/schedule?{q}")
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()["items"]] == [world["task"].id]

    assert emp.get(f"/api/v2/workspace/stages/Copyediting/schedule?{q}").status_code == 403
    far = f"date_from={today.isoformat()}&date_to={(today + timedelta(days=200)).isoformat()}"
    assert lead.get(f"/api/v2/workspace/stages/Copyediting/schedule?{far}").status_code == 422
    assert lead.get(f"/api/v2/workspace/stages/Nope/schedule?{q}").status_code == 404

    # Completed rows are included or excluded on request
    db = world["db"]
    done = StageDetail(client="CUP", project="P1", chapters="Ch09", stage_name="Copyediting", workflow="WF",
                       planned_start_date=datetime.now(timezone.utc) - timedelta(days=3),
                       planned_end_date=datetime.now(timezone.utc) - timedelta(days=1),
                       actual_end_date=datetime.now(timezone.utc) - timedelta(days=1), stage_status="Completed",
                       custody_status="transitioned")
    db.add(done)
    db.commit()
    ids = [i["id"] for i in lead.get(f"/api/v2/workspace/stages/Copyediting/schedule?{q}").json()["items"]]
    assert done.id in ids
    ids = [i["id"] for i in lead.get(f"/api/v2/workspace/stages/Copyediting/schedule?{q}&include_completed=false").json()["items"]]
    assert done.id not in ids


def test_admin_sees_every_stage_and_process_in_order(world, as_user):
    db = world["db"]
    # Admin by access level, role text is something else (like real accounts: "Admin / COO", "Admin Team")
    admin = _user(db, "coo_admin", "Process Automation Specialist", team="Editorial Team", access_level="Admin")
    db.add(WorkflowMaster(workflow_name="WF2", stage_name="Typesetting", next_stage="Copyediting"))
    db.add(WorkflowMaster(workflow_name="WF2", stage_name="Copyediting", previous_stage="Typesetting"))
    db.commit()
    r = as_user(admin).get("/api/v2/dashboard/workspaces")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["role"] == "manager"
    pipe = data["pipeline"]
    assert {s["stage_name"] for s in pipe["stages"]} == {"Copyediting", "Typesetting", "Quality Control"}
    assert all(s["can_manage"] for s in pipe["stages"])
    flows = {w["workflow_name"]: w["stages"] for w in pipe["workflows"]}
    assert flows["WF"] == ["Copyediting", "Typesetting", "Quality Control"]
    assert flows["WF2"] == ["Typesetting", "Copyediting"]
    # Editorial-team admin is not narrowed to editorial staff
    assert any(m["username"] == "ts_lead" for m in data["manager_workspace"]["members"])


def test_items_show_client_company_and_pm_first_name(world, as_user):
    from app.domains.clients.models import Client
    from app.domains.projects.models import Project
    db = world["db"]
    world["pm"].first_name = "Marcus"
    cl = Client(category_type="organization", contact_type="Customer", company="Cambridge University Press",
                division="CUP", email="cup@example.com")
    db.add(cl)
    db.commit()
    db.add(Project(project_code="P1", client_id=cl.id, client_name="CUP"))
    db.commit()
    item = next(i for i in as_user(world["lead"]).get("/api/v2/dashboard/workspaces").json()["pipeline"]["items"]
                if i["id"] == world["task"].id)
    assert item["client"] == "CUP"
    assert item["client_name"] == "Cambridge University Press"
    assert item["project_manager_display"] == "Marcus"


def test_chapter_label():
    from app.domains.workflow.stage_service import chapter_label
    assert chapter_label("01") == "Chapter 01"
    assert chapter_label("10") == "Chapter 10"
    assert chapter_label("00") == "Book"
    assert chapter_label("Ch 02 - Art") == "Ch 02 - Art"


def test_bulk_assign_sends_one_email_with_group_cc(world, as_user, mails):
    db = world["db"]
    ids = []
    for ch in ("01", "02", "03", "04"):
        sd = StageDetail(client="CUP", project="P1", chapters=ch, stage_name="Copyediting", workflow="WF",
                         stage_status="In-progress", custody_status="unassigned")
        db.add(sd)
        db.commit()
        ids.append(sd.id)
    r = as_user(world["lead"]).post("/api/v2/workspace/tasks/bulk", json={"action": "assign", "task_ids": ids, "assignee": "ce_priya", "qa_assignee": "ce_david"})
    assert r.status_code == 200
    assert all(x["status"] == "ok" for x in r.json()["results"])
    assert all(x["item"]["chapter_label"].startswith("Chapter 0") for x in r.json()["results"])
    work = [x for x in mails if "assigned to you" in x["subject"]]
    qa = [x for x in mails if x["subject"].startswith("[P1] QA for")]
    assert len(work) == 1 and len(qa) == 1                          # one mail each, not four
    assert qa[0]["to_email"] == "ce_david@example.com" and "4 chapters" in qa[0]["subject"]
    m = work[0]
    assert m["to_email"] == "ce_priya@example.com"
    assert m["cc_emails"] == ["ce-leads@example.com"]             # the stage's team group mail
    assert "4 chapters assigned to you" in m["subject"]
    for ch in ("Chapter 01", "Chapter 02", "Chapter 03", "Chapter 04"):
        assert ch in m["text_body"] and ch in m["html_body"]


def test_single_assign_email_uses_chapter_label_and_group_cc(world, as_user, mails):
    db = world["db"]
    sd = StageDetail(client="CUP", project="P1", chapters="10", stage_name="Copyediting", workflow="WF",
                     stage_status="In-progress", custody_status="unassigned")
    db.add(sd)
    db.commit()
    assert as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{sd.id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 200
    assert len(mails) == 2                                          # worker + QA person
    assert mails[0]["subject"] == "[P1] Chapter 10 assigned to you · Copyediting"
    assert mails[0]["cc_emails"] == ["ce-leads@example.com"]
    assert mails[1]["to_email"] == "ce_david@example.com" and mails[1]["subject"] == "[P1] QA for Chapter 10 · Copyediting"


def test_stage_owner_with_unlisted_role_gets_board_for_every_owned_stage(world, as_user):
    """Owner designation in Stage Master (e.g. "Manuscript Analysis Manager") is enough to get the owner board,
    for all the stages they own, with every chapter of those stages, not just the ones assigned to them."""
    db = world["db"]
    _stage(db, "Manuscript Analysis", '["Project Manager", "Manuscript Analysis Operator", "Manuscript Analysis Manager"]',
           owner="Manuscript Analysis Manager")
    _stage(db, "Job Initiation", '["Manuscript Analysis Operator"]', owner="Manuscript Analysis Manager")
    owner = _user(db, "hema", "Manuscript Analysis Manager", team="Project Management Team")
    _user(db, "ma_op", "Manuscript Analysis Operator", team="Ops Team")
    db.commit()
    now = datetime.now(timezone.utc)
    rows = [StageDetail(client="CUP", project="P9", chapters=f"{n:02d}", stage_name="Manuscript Analysis", workflow="WF",
                        planned_end_date=now + timedelta(days=n), stage_status="In-progress",
                        assignee_name="hema" if n == 1 else None,
                        custody_status="in_progress" if n == 1 else "unassigned") for n in range(1, 6)]
    rows.append(StageDetail(client="CUP", project="P9", chapters="01", stage_name="Job Initiation", workflow="WF",
                            planned_end_date=now, stage_status="In-progress", custody_status="unassigned"))
    db.add_all(rows)
    db.commit()

    data = as_user(owner).get("/api/v2/dashboard/workspaces").json()
    assert data["role"] == "teamlead"
    pipe = data["pipeline"]
    assert {s["stage_name"] for s in pipe["stages"]} == {"Manuscript Analysis", "Job Initiation"}
    assert all(s["can_manage"] for s in pipe["stages"])
    ma = [i for i in pipe["items"] if i["stage_name"] == "Manuscript Analysis"]
    assert len(ma) == 5
    assert "ma_op" in {p["username"] for p in pipe["people"]}
    members = {m["username"] for m in data["teamlead_workspace"]["members"]}
    assert "ma_op" in members


def test_pm_owned_stage_is_owned_by_each_projects_pm(world, as_user):
    """Job Initiation owner = "Project Manager": each chapter's owner is its project's PM, not the first PM found."""
    from app.domains.projects.models import Project
    from app.domains.workflow import access, stage_service
    db = world["db"]
    _stage(db, "Job Initiation", '["Project Manager", "Manuscript Analysis Operator"]', owner="Project Manager")
    ann = _user(db, "pm_ann", "Project Manager", team="PM Team")
    _user(db, "pm_lead", "Project Manager", team="PM Team", designation="Senior Account Manager")  # matches by role, owns no project
    spm = _user(db, "spm_raj", "Senior Project Manager", team="PM Team")
    _user(db, "ma_op", "Manuscript Analysis Operator", team="Ops Team")
    _user(db, "desig_only", "Copyeditor", designation="Project Manager")  # designation alone never makes an owner
    db.add_all([Project(project_code="P1", project_manager="pm_marcus"), Project(project_code="P2", project_manager="pm_ann"),
                Project(project_code="P3")])
    db.commit()
    now = datetime.now(timezone.utc)
    rows = {}
    for code in ("P1", "P2", "P3"):
        db.add(ChapterInfo(client="CUP", project=code, chapters="J1", workflow="WF", stage_name="Job Initiation", status="In-progress"))
        rows[code] = StageDetail(client="CUP", project=code, chapters="J1", stage_name="Job Initiation", workflow="WF",
                                 planned_end_date=now + timedelta(days=1), stage_status="In-progress", custody_status="unassigned")
        db.add(rows[code])
    db.commit()

    owner = lambda code: stage_service.resolve_stage_owner_by_designation(db, "Job Initiation", project_code=code)  # noqa: E731
    assert owner("P1").username == "pm_marcus" and owner("P2").username == "pm_ann"
    assert owner("P3") is None and owner(None) is None    # no PM on the project: waits unassigned, no random PM

    data = as_user(ann).get("/api/v2/dashboard/workspaces").json()["pipeline"]
    info = next(s for s in data["stages"] if s["stage_name"] == "Job Initiation")
    assert info["owner_per_project"] is True and info["owner_username"] is None and "per project" in info["owner_name"]
    can = {i["project"]: i["can_manage"] for i in data["items"] if i["stage_name"] == "Job Initiation"}
    assert can == {"P2": True}     # Workspace shows a PM only their own projects' rows of a "Project's PM" stage

    pm_ann = as_user(ann)
    r = pm_ann.post(f"/api/v2/workspace/tasks/{rows['P1'].id}/assign", json={"assignee": "ma_op", "qa_assignee": "pm_lead"})
    assert r.status_code == 403, r.text                    # another PM's project
    assert pm_ann.post(f"/api/v2/workspace/tasks/{rows['P2'].id}/assign", json={"assignee": "ma_op", "qa_assignee": "pm_lead"}).status_code == 200
    # Senior PM / Admin aren't limited to their own projects
    assert as_user(spm).post(f"/api/v2/workspace/tasks/{rows['P1'].id}/assign", json={"assignee": "ma_op", "qa_assignee": "pm_lead"}).status_code == 200
    assert as_user(world["admin"]).post(f"/api/v2/workspace/tasks/{rows['P3'].id}/assign", json={"assignee": "ma_op", "qa_assignee": "pm_lead"}).status_code == 200

    ch = {c.project: c for c in db.query(ChapterInfo).filter_by(chapters="J1").all()}
    assert access.can_write_chapter(db, world["pm"], ch["P1"]) is True     # owner of P1's Job Initiation
    assert access.can_write_chapter(db, ann, ch["P1"]) is False            # not her project


def test_assignee_role_must_be_one_of_the_stage_roles(world, as_user):
    t = world["task"].id
    lead = as_user(world["lead"])
    # Project Manager isn't in Copyediting's roles -> refused, row untouched
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "pm_marcus", "qa_assignee": "boss", "expected_custody_status": "unassigned"})
    assert r.status_code == 422, r.text
    assert "isn't one of the roles for Copyediting" in r.json()["detail"]
    # Bulk reports it per item instead of failing the batch
    r = lead.post("/api/v2/workspace/tasks/bulk", json={"action": "assign", "task_ids": [t], "assignee": "pm_marcus", "qa_assignee": "boss", "notify": False})
    assert r.json()["results"][0]["status"] == "error"
    # Picker list: only people whose Role is in the stage's roles
    pipe = lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]
    eligible = {p["username"] for p in pipe["people"] if "Copyediting" in p["stage_names"]}
    assert "pm_marcus" not in eligible and {"ce_priya", "ce_david"} <= eligible and "gone" not in eligible
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david", "expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text


def test_admin_role_is_assignable_only_where_the_stage_lists_it(world, as_user, db_session):
    # Only people whose Role is in the stage's Stage Management Roles may be assigned — no Admin exception.
    t = world["task"].id
    lead = as_user(world["lead"])
    pipe = lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]
    assert "Copyediting" not in next((p["stage_names"] for p in pipe["people"] if p["username"] == "boss"), [])
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "boss", "qa_assignee": "ce_priya", "expected_custody_status": "unassigned"})
    assert r.status_code == 422, r.text
    assert "isn't one of the roles for Copyediting" in r.json()["detail"]

    # Listing Admin on the stage makes the Admin role assignable there.
    st = db_session.query(StageMaster).filter(StageMaster.stage_name == "Copyediting").one()
    from app.domains.workflow.access import parse_stage_roles
    import json
    db_session.execute(text("UPDATE stage_master SET roles = :r WHERE id = :i"),
                       {"r": json.dumps(parse_stage_roles(st.roles) + ["Admin"]), "i": st.id})
    db_session.commit()
    db_session.expire_all()
    pipe = lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]
    assert "Copyediting" in next(p["stage_names"] for p in pipe["people"] if p["username"] == "boss")
    r = lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "boss", "qa_assignee": "ce_priya", "expected_custody_status": "unassigned"})
    assert r.status_code == 200, r.text


# ── a chapter is workable only in the stage it is in now ─────────────────────

def test_future_stage_rows_are_hidden_until_the_chapter_arrives(world, as_user):
    """Ch01 is in Copyediting; its pre-created Typesetting row is planning data, not Typesetting's work."""
    ts_lead, lead, emp = as_user(world["ts_lead"]), as_user(world["lead"]), as_user(world["emp"])
    t, ts = world["task"].id, world["ts"].id

    pipe = ts_lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]
    assert ts not in {i["id"] for i in pipe["items"]}
    sched = ts_lead.get("/api/v2/workspace/stages/Typesetting/schedule").json()["items"]
    row = next(i for i in sched if i["id"] == ts)
    assert row["live"] is False and row["upcoming_from"] == "Copyediting"

    # no assigning ahead — workspace and project-page routes
    r = ts_lead.post(f"/api/v2/workspace/tasks/{ts}/assign", json={"assignee": "ts_lead", "qa_assignee": "boss"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NOT_AT_STAGE"
    assert "still in Copyediting" in r.json()["detail"]["message"]
    r = ts_lead.post("/api/v1/stage-details/project/P1/chapter/Ch01/stage/Typesetting/assign", json={"assignee_name": "ts_lead"})
    assert r.status_code == 409, r.text
    # clearing an early assignment is allowed
    assert ts_lead.post(f"/api/v2/workspace/tasks/{ts}/assign", json={"assignee": None}).status_code == 200

    # the full flow moves it: assign -> hand back -> approve -> move next
    assert lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 200
    assert lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={}).status_code == 409   # not approved yet
    assert emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done, all queries raised.", "checklist_confirmed": True}).status_code == 200
    assert lead.post(f"/api/v2/workspace/tasks/{t}/review", json={"decision": "approve"}).status_code == 200
    assert lead.post(f"/api/v2/workspace/tasks/{t}/move-next", json={}).status_code == 200

    pipe = ts_lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]
    arrived = next(i for i in pipe["items"] if i["id"] == ts)
    assert arrived["live"] is True and arrived["custody_status"] == "unassigned"
    # ... and it left Copyediting's open work
    ce = lead.get("/api/v2/dashboard/workspaces").json()["pipeline"]["items"]
    assert all(i["stage_status"] == "Completed" for i in ce if i["chapters"] == "Ch01" and i["stage_name"] == "Copyediting")
    _user(world["db"], "ts_op", "Typesetter", team="Production Team"); world["db"].commit()  # QA must hold a Typesetting role
    assert ts_lead.post(f"/api/v2/workspace/tasks/{ts}/assign", json={"assignee": "ts_lead", "qa_assignee": "ts_op"}).status_code == 200


def test_employee_desk_excludes_early_assignments_and_cleanup_clears_them(world, as_user):
    from app.domains.workflow import maintenance
    db = world["db"]
    ts = db.get(StageDetail, world["ts"].id)
    ts.assignee_name, ts.custody_status = "ce_priya", "in_progress"   # assigned before the chapter got there
    db.commit()

    desk = as_user(world["emp"]).get("/api/v2/dashboard/workspaces").json()["user_workspace"]["assignments"]
    assert ts.id not in {i["id"] for i in desk}

    found = maintenance.find_early_assignments(db)
    assert [(e.id, e.assignee, e.chapter_is_in) for e in found] == [(ts.id, "ce_priya", "Copyediting")]
    maintenance.clear_early_assignments(db, "boss")
    db.expire_all()
    ts = db.get(StageDetail, ts.id)
    assert ts.assignee_name is None and ts.custody_status == "unassigned"
    assert "not yet at this stage" in str(ts.history)
    assert maintenance.find_early_assignments(db) == []


def test_employee_sees_only_chapters_assigned_to_them(world, as_user):
    db = world["db"]
    emp, emp2, lead = as_user(world["emp"]), as_user(world["emp2"]), as_user(world["lead"])
    ch = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()

    assert emp.get("/api/v2/chapters/project/P1").json() == []
    assert emp.get(f"/api/v2/chapters/{ch.id}").status_code == 403

    assert lead.post(f"/api/v2/workspace/tasks/{world['task'].id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 200
    assert [c["chapters"] for c in emp.get("/api/v2/chapters/project/P1").json()] == ["Ch01"]
    assert emp.get(f"/api/v2/chapters/{ch.id}").status_code == 200
    # a colleague in the same team still doesn't see it
    assert emp2.get("/api/v2/chapters/project/P1").json() == []
    assert emp2.get(f"/api/v2/chapters/{ch.id}").status_code == 403
    # the stage lead sees the chapters in their stage
    assert "Ch01" in [c["chapters"] for c in lead.get("/api/v2/chapters/project/P1").json()]


def test_stage_owner_without_lead_access_level_sees_their_stage_chapters(world, as_user):
    from app.domains.workflow import access
    db = world["db"]
    _stage(db, "Manuscript Analysis", '["Manuscript Analysis Operator"]', owner="Manuscript Analysis Manager")
    owner = _user(db, "ma_owner", "Manuscript Analysis Manager", team="PM Team")
    db.add(ChapterInfo(client="CUP", project="P1", chapters="Ch02", workflow="WF", stage_name="Manuscript Analysis", status="In-progress"))
    db.commit()
    ch2 = db.query(ChapterInfo).filter_by(chapters="Ch02").one()
    ch1 = db.query(ChapterInfo).filter_by(chapters="Ch01").one()
    assert access.can_view_chapter(db, owner, ch2)
    if not access.sees_all_chapters(owner):
        assert not access.can_view_chapter(db, owner, ch1)
        assert [c["chapters"] for c in as_user(owner).get("/api/v2/chapters/project/P1").json()] == ["Ch02"]


def test_chapter_page_task_endpoint_drives_the_same_workflow(world, as_user):
    db = world["db"]
    ch = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()
    lead, emp, emp2 = as_user(world["lead"]), as_user(world["emp"]), as_user(world["emp2"])

    r = lead.get(f"/api/v2/workspace/chapters/{ch.id}/task").json()
    assert r["stage_name"] == "Copyediting" and r["can_manage"] is True
    assert r["item"]["id"] == world["task"].id and r["item"]["chapter_id"] == ch.id and r["item"]["live"] is True
    names = [p["username"] for p in r["people"]]
    assert {"ce_priya", "ce_david"} <= set(names) and "pm_marcus" not in names and "gone" not in names
    assert "boss" not in names  # Admin role, but Copyediting's roles don't list Admin

    assert emp.get(f"/api/v2/workspace/chapters/{ch.id}/task").status_code == 403   # not assigned yet
    lead.post(f"/api/v2/workspace/tasks/{world['task'].id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"})
    r = emp.get(f"/api/v2/workspace/chapters/{ch.id}/task").json()
    assert r["is_assignee"] is True and r["can_manage"] is False and r["people"] == []
    assert r["item"]["custody_status"] == "in_progress"
    assert emp2.get(f"/api/v2/workspace/chapters/{ch.id}/task").status_code == 403


# ── only the assignee / stage owner / Admin change a chapter's files ─────────

@pytest.fixture()
def chapter_file(world, tmp_path):
    from app.models import File
    db = world["db"]
    ch = db.query(ChapterInfo).filter_by(project="P1", chapters="Ch01").one()
    path = tmp_path / "ch01.docx"
    path.write_bytes(b"original")
    f = File(chapter_id=ch.id, filename="ch01.docx", file_type="docx", category="Manuscript", path=str(path), version=1)
    db.add(f)
    db.commit()
    return f


def test_only_assignee_owner_or_admin_can_change_chapter_files(world, as_user, chapter_file):
    lead, emp, emp2, pm, admin = (as_user(world[k]) for k in ("lead", "emp", "emp2", "pm", "admin"))
    fid = chapter_file.id
    assert lead.post(f"/api/v2/workspace/tasks/{world['task'].id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"}).status_code == 200

    for who in (emp2, pm):   # colleague, PM: read-only
        r = who.post(f"/api/v2/files/{fid}/checkout")
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["code"] == "CHAPTER_READ_ONLY"
        assert "assigned to" in r.json()["detail"]["message"]
    assert emp.post(f"/api/v2/files/{fid}/checkout").status_code == 200   # assignee
    emp.delete(f"/api/v2/files/{fid}/checkout")
    assert lead.post(f"/api/v2/files/{fid}/checkout").status_code == 200  # stage owner
    lead.delete(f"/api/v2/files/{fid}/checkout")
    assert admin.post(f"/api/v2/files/{fid}/checkout").status_code == 200  # Admin


def test_word_editor_saves_need_a_token_of_someone_who_may_write(world, as_user, chapter_file, client):
    from app.integrations.wopi import access_token as wopi_token
    db = world["db"]
    fid = chapter_file.id
    as_user(world["lead"]).post(f"/api/v2/workspace/tasks/{world['task'].id}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"})

    info = client.get(f"/wopi/files/{fid}").json()                       # no token: read-only session
    assert info["UserCanWrite"] is False and info["ReadOnly"] is True
    assert client.post(f"/wopi/files/{fid}/contents", content=b"hacked").status_code == 401

    other = wopi_token.issue(db, world["emp2"], fid)
    assert client.get(f"/wopi/files/{fid}", params={"access_token": other}).json()["UserCanWrite"] is False
    assert client.post(f"/wopi/files/{fid}/contents", params={"access_token": other}, content=b"nope").status_code == 403

    mine = wopi_token.issue(db, world["emp"], fid)
    info = client.get(f"/wopi/files/{fid}", params={"access_token": mine}).json()
    assert info["UserCanWrite"] is True and info["UserId"] == "ce_priya"
    assert client.post(f"/wopi/files/{fid}/contents", params={"access_token": mine}, content=b"edited by priya").status_code == 200
    with open(chapter_file.path, "rb") as fh:
        assert fh.read() == b"edited by priya"
    # a token for another file doesn't work
    assert client.post(f"/wopi/files/{fid}/contents", params={"access_token": wopi_token.issue(db, world["emp"], fid + 999)},
                       content=b"x").status_code == 401


def test_hand_back_releases_the_file_lock(world, as_user, chapter_file):
    db = world["db"]
    lead, emp = as_user(world["lead"]), as_user(world["emp"])
    t = world["task"].id
    lead.post(f"/api/v2/workspace/tasks/{t}/assign", json={"assignee": "ce_priya", "qa_assignee": "ce_david"})
    assert emp.post(f"/api/v2/files/{chapter_file.id}/checkout").status_code == 200
    db.expire_all()
    assert db.get(type(chapter_file), chapter_file.id).is_checked_out is True
    assert emp.post(f"/api/v2/workspace/tasks/{t}/handback", json={"notes": "Done, queries raised.", "checklist_confirmed": True}).status_code == 200
    db.expire_all()
    f = db.get(type(chapter_file), chapter_file.id)
    assert f.is_checked_out is False and f.checked_out_by_id is None


def test_file_times_are_sent_in_app_time_not_read_as_utc():
    """Naive file timestamps are app time (DB session runs in APP_TIMEZONE); the API attaches that offset."""
    from datetime import datetime
    from app.routers.api_v2 import _app_time
    out = _app_time(datetime(2026, 11, 12, 10, 57))
    assert out.isoformat() == "2026-11-12T10:57:00+05:30"
    aware = datetime(2026, 11, 12, 5, 27, tzinfo=timezone.utc)
    assert _app_time(aware) is aware and _app_time(None) is None
