"""Plan emails: the schedule table shows stage groups, then their stages ("grouped"), or group rows only
("groups_only"); the approval popup gets both versions and sends the one chosen."""
from sqlalchemy import text

from app import models
from app.domains.workflow.api_v1 import _group_blocks
from app.domains.workflow.models import WorkflowMaster
from tests.test_plan_emails import ENABLED, _config, _items, _plan, _stage, _wf, mails, world  # noqa: F401

FLOW = ["Pre-editing", "Language Editing", "Typesetting", "Final check"]
INDENT = "&nbsp;&nbsp;&nbsp;&nbsp;"


def _grouped_world(db):
    """WF: Pre-editing + Language Editing (Editing) → Typesetting (no group) → Final check (Editing on this workflow
    only; Stage Master says Proof) — so Editing comes back and is numbered."""
    _stage(db, "Typesetting", "le_lead", None)
    _stage(db, "Final check", "le_lead", None)
    db.execute(text("UPDATE stage_master SET stage_group = 'Editing' WHERE stage_name IN ('Pre-editing', 'Language Editing')"))
    db.execute(text("UPDATE stage_master SET stage_group = 'Proof' WHERE stage_name = 'Final check'"))
    db.query(WorkflowMaster).filter(WorkflowMaster.workflow_name == "WF").delete()
    _wf(db, "WF", FLOW)
    db.flush()
    db.query(WorkflowMaster).filter_by(workflow_name="WF", stage_name="Final check").update({"stage_group": "Editing"})
    db.commit()


def test_group_blocks_merge_and_number():
    blocks = _group_blocks([{"stage": "a", "group": "G"}, {"stage": "b", "group": "G"}, {"stage": "c", "group": None},
                            {"stage": "d", "group": "G"}, {"stage": "e", "group": "H"}])
    assert [(b["title"], [e["stage"] for e in b["entries"]]) for b in blocks] == [
        ("G (1)", ["a", "b"]), ("c", ["c"]), ("G (2)", ["d"]), ("H", ["e"])]


def test_launch_draft_grouped_and_groups_only(world, client, mails):
    db = world
    _grouped_world(db)
    _config(db, {"Planning Approved": ENABLED})
    res = _plan(client, _items("01", "WF", FLOW) + _items("02", "WF", FLOW))
    launch = res["email_drafts"][0]
    assert launch["kind"] == "launch" and launch["has_groups"] is True

    html = launch["html"]
    assert "<b>Editing (1)</b>" in html and "<b>Editing (2)</b>" in html  # workflow override wins over "Proof"
    assert "Proof" not in html
    assert "· 2 stages" in html and "· 1 stage<" in html
    assert f"{INDENT}Pre-editing" in html and f"{INDENT}Language Editing" in html and f"{INDENT}Final check" in html
    assert "<b>Typesetting</b>" in html and f"{INDENT}Typesetting" not in html  # no group: its own row
    assert "#eef2ff" in html  # group row shading

    short = launch["html_groups_only"]
    assert "<b>Editing (1)</b>" in short and "<b>Typesetting</b>" in short
    assert f"{INDENT}Pre-editing" not in short and "Final check" not in short
    assert short.index("Editing (1)") < short.index("Typesetting") < short.index("Editing (2)")
    assert mails == []


def test_send_uses_chosen_layout(world, client, auth_cookie_client, mails):
    db = world
    _grouped_world(db)
    _config(db, {"Planning Approved": ENABLED})
    _plan(client, _items("01", "WF", FLOW))
    c = auth_cookie_client(db.query(models.User).filter_by(username="pm_anna").first())

    r = c.post("/api/v1/stage-details/plan-email/send",
               json={"project_code": "P1", "kind": "launch", "layout": "groups_only"})
    assert r.status_code == 200, r.text
    assert "Editing (1)" in mails[-1]["html_body"] and f"{INDENT}Pre-editing" not in mails[-1]["html_body"]
    assert "EDITING (1) (2 stages)" in mails[-1]["text_body"] and "    - Pre-editing" not in mails[-1]["text_body"]

    r = c.post("/api/v1/stage-details/plan-email/send", json={"project_code": "P1", "kind": "launch"})
    assert r.status_code == 200
    assert f"{INDENT}Pre-editing" in mails[-1]["html_body"]  # default: groups -> stages
    assert "    - Pre-editing" in mails[-1]["text_body"]

    assert c.post("/api/v1/stage-details/plan-email/send",
                  json={"project_code": "P1", "kind": "launch", "layout": "bogus"}).status_code == 400
    assert len(mails) == 2


def test_no_groups_email_unchanged(world, client, mails):
    _config(world, {"Planning Approved": ENABLED})
    launch = _plan(client, _items("01", "WF", ["Pre-editing", "Language Editing"]))["email_drafts"][0]
    assert launch["has_groups"] is False and "html_groups_only" not in launch
    assert "<b>Pre-editing</b>" in launch["html"] and INDENT + "Pre-editing" not in launch["html"]
    assert "#eef2ff" not in launch["html"]
