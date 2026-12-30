"""End-to-end tests for Manuscript Analysis First (create, Inputs ①②③, apply-workflows, batches)."""
from __future__ import annotations

from io import BytesIO
import json
import os
import zipfile

from docx import Document
from sqlalchemy import text

from app import models
from app.domains.auth import security
from app.domains.chapters import service as chapter_service
from app.domains.clients.models import Client
from app.domains.projects import list_stats
from app.domains.projects.models import Project
from app.domains.workflow import access, stage_service
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster
from app.services import file_naming, ma_intake


def _make_docx_bytes(text: str = "Hello manuscript") -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    buf.seek(0)
    return buf.read()


def _setup_world(db):
    # Users: admin, pm, ma_owner (client owner for LWW), other_emp
    users = {}
    for uname, role, level in [
        ("admin_u", "Admin", "Admin"),
        ("pm_u", "Project Manager", "Manager"),
        ("ashok", "Team Lead - Editorial", "TeamLead"),
        ("emp_other", "Copyeditor", "Employee"),
    ]:
        u = db.query(models.User).filter(models.User.username == uname).first()
        if not u:
            u = models.User(
                username=uname,
                email=f"{uname}@example.com",
                password_hash="x",
                role=role,
                access_level=level,
                active_status=True,
                first_name=uname.title(),
            )
            db.add(u)
            db.flush()
        users[uname] = u

    client_row = Client(
        category_type="organization",
        contact_type="Customer",
        company="LWW Health",
        division="LWW001",
        email="prod@lww.com",
    )
    db.add(client_row)
    db.flush()

    for sname, owner_role, owner_user, client_owners, sla in [
        ("Job Initiation", "Project Manager", access.PROJECT_PM_OWNER, {}, 1),
        ("Manuscript Analysis", "Team Lead - Editorial", "ashok", {"LWW001": "ashok"}, 2),
        ("Pre-editing", "Team Lead - Pre", "ashok", {}, 3),
        ("Typesetting", "Typesetter", None, {}, 4),
        ("Design clean-up", "GraphicDesigner", None, {}, 2),
        ("Art Assessment", "GraphicDesigner", None, {}, 2),
    ]:
        if not db.query(StageMaster).filter(StageMaster.stage_name == sname).first():
            db.execute(
                text(
                    "INSERT INTO stage_master "
                    "(stage_name, description, roles, processing_actions, handback_checklist, "
                    "owner_designation, owner_username, client_owners, sla_level1, direct_move, active_status) "
                    "VALUES (:stage_name, :description, :roles, :processing_actions, :handback_checklist, "
                    ":owner_designation, :owner_username, :client_owners, :sla_level1, :direct_move, 1)"
                ),
                {
                    "stage_name": sname,
                    "description": sname,
                    "roles": json.dumps([owner_role]),
                    "processing_actions": "[]",
                    "handback_checklist": "[]",
                    "owner_designation": owner_role,
                    "owner_username": owner_user,
                    "client_owners": json.dumps(client_owners),
                    "sla_level1": sla,
                    "direct_move": 1 if sname in {"Job Initiation", "Manuscript Analysis"} else 0,
                },
            )

    ms_chain = [
        ("Non-XML Workflow", "Job Initiation", None, "Manuscript Analysis"),
        ("Non-XML Workflow", "Manuscript Analysis", "Job Initiation", "Pre-editing"),
        ("Non-XML Workflow", "Pre-editing", "Manuscript Analysis", "Typesetting"),
        ("Non-XML Workflow", "Typesetting", "Pre-editing", None),
        ("Design Workflow", "Design clean-up", None, None),
        ("Art-01", "Art Assessment", None, None),
        ("OtherClientWF", "Job Initiation", None, None),
    ]
    for wf, st, prev_s, nxt_s in ms_chain:
        divs = ["OTHER_DIV"] if wf == "OtherClientWF" else ["LWW001"]
        db.add(
            WorkflowMaster(
                workflow_name=wf,
                stage_name=st,
                previous_stage=prev_s,
                next_stage=nxt_s,
                division_codes=divs,
                active_status=True,
            )
        )

    file_naming.seed_default_file_naming_formats(db)
    lww_fmt = db.query(file_naming.FileNamingFormat).filter(file_naming.FileNamingFormat.name == "LWW").first()
    lww_fmt.client_codes = ["LWW001"]
    db.commit()
    return users, client_row


def _login_as(client, user):
    token = security.create_access_token({"sub": user.username, "user_id": user.id})
    client.cookies.set("access_token", token)


def test_ma_first_bootstrap_exclusions_and_access(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    _login_as(client, users["pm_u"])
    sent_mails = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent_mails.append(kw))
    zip_bytes = _make_zip_bytes({
        "Front matter_final.docx": _make_docx_bytes("Front matter"),
        "Manuscript/SubA/chap 1 Introduction.docx": _make_docx_bytes("Chapter 1 text"),
        "Figures/Fig 1.1.eps": b"EPSDATA",
        "Design/Cover_design.indd": b"INDDDATA",
        "Misc/Author notes.pdf": b"%PDF",
    })

    resp = client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "TEST_124590",
            "title": "Health Assessment",
            "client_id": str(lww_client.id),
            "client_name": "LWW Health",
            "division_code": "LWW001",
            "project_manager": "pm_u",
            "isbn_no": "9781284338119",
            "ma_first": "true",
            "ma_due": "2026-12-10",
            "extracted_po_data": '{"author_name": "Ali Hashemi, PhD"}',
        },
        files={"zip_file": ("Hashemi_inputs.zip", zip_bytes, "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next"] == "project"
    assert body["project"]["workflow_name"] in (None, "")

    proj = db_session.query(Project).filter(Project.project_code == "TEST_124590").first()
    assert proj is not None
    assert proj.file_details["ma_first"]["enabled"] is True
    assert proj.file_details["ma_first"]["step"] == "analysis"
    assert proj.file_details["track_workflows"] == {}

    chs = db_session.query(ChapterInfo).filter(ChapterInfo.project == "TEST_124590").all()
    assert [c.chapters for c in chs] == ["Inputs"]
    inputs_ci = chs[0]
    assert inputs_ci.stage_name == "Manuscript Analysis"

    # Excluded from countable chapters and project list stats
    assert chapter_service.count_book_chapters(chs) == 0
    stats = list_stats.compute_project_list_stats(db_session, [proj])[proj.id]
    assert stats["wms_chapter_total"] == 0

    # StageDetail exists with MA owner ashok
    sd = db_session.query(StageDetail).filter(StageDetail.project == "TEST_124590").all()
    assert len(sd) == 1
    assert sd[0].chapters == "Inputs"
    assert sd[0].stage_name == "Manuscript Analysis"
    assert sd[0].assignee_name == "ashok"

    # Files stored under Inputs/<Category>/... with category="Input"
    files = db_session.query(models.File).filter(models.File.project_id == proj.id).all()
    assert len(files) == 5
    assert all(f.category == "Input" for f in files)
    ch1_file = next(f for f in files if f.filename == "chap 1 Introduction.docx")
    assert os.path.exists(ch1_file.path)
    assert "Inputs" in ch1_file.path and "Manuscript" in ch1_file.path
    assert ch1_file.folder_id is not None  # SubA preserved via chapter_folders

    # Access checks: ashok (MA owner), pm_u (PM), and emp_other (denied)
    assert access.can_manage_row(db_session, users["ashok"], "Manuscript Analysis", "TEST_124590", "LWW001") is True
    assert access.can_manage_row(db_session, users["pm_u"], "Manuscript Analysis", "TEST_124590", "LWW001") is True
    assert access.can_write_chapter(db_session, users["ashok"], inputs_ci) is True
    assert access.can_view_chapter(db_session, users["ashok"], inputs_ci) is True

    _login_as(client, users["emp_other"])
    assert client.get(f"/api/v2/projects/{proj.id}/inputs").status_code == 403


def test_ma_steps_create_chapters_complete_apply_workflows_and_batches(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    sent_mails = []
    from app.domains.notifications import email_service
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent_mails.append(kw))

    _login_as(client, users["pm_u"])
    zip_bytes = _make_zip_bytes({
        "Front matter_final.docx": _make_docx_bytes("FM"),
        "chap 1 Introduction.docx": _make_docx_bytes("Ch 1"),
        "ch02_Methods.docx": _make_docx_bytes("Ch 2"),
        "References all.docx": _make_docx_bytes("Refs"),
        "Fig 1.1.eps": b"EPS1",
        "Cover_design.indd": b"INDD",
        "Author notes.pdf": b"%PDF",
    })
    res = client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "TEST_124590",
            "title": "Health Assessment",
            "client_id": str(lww_client.id),
            "client_name": "LWW Health",
            "division_code": "LWW001",
            "project_manager": "pm_u",
            "isbn_no": "9781284338119",
            "ma_first": "true",
            "extracted_po_data": '{"author_name": "Ali Hashemi, PhD"}',
        },
        files={"zip_file": ("Hashemi_inputs.zip", zip_bytes, "application/zip")},
    )
    assert res.status_code == 200
    proj_id = res.json()["project"]["id"]

    # Verify Mail 1 (PM -> MA Team) triggered on bootstrap
    assert any("ashok@example.com" in m["to_email"] and "Manuscript Analysis Triggered" in m["subject"] for m in sent_mails)
    trig = next(m for m in sent_mails if "Manuscript Analysis Triggered" in m["subject"])
    # Folder / Stage / Due Date / Files / Triggered-by come as a two-column table, not loose lines.
    assert ">Files Uploaded</th><td" in trig["html_body"] and ">Project Input/batch1/</td>" in trig["html_body"]
    assert "Folder: Project Input" not in trig["html_body"]
    assert "Files Uploaded: 7" in trig["text_body"]

    # Switch to MA owner ashok
    _login_as(client, users["ashok"])

    # Step ①: GET inputs + upload updated files (suffixes, .doc -> .docx, 1 unmatched)
    inp = client.get(f"/api/v2/projects/{proj_id}/inputs")
    assert inp.status_code == 200
    assert inp.json()["format"]["name"] == "LWW"
    assert inp.json()["step"] == "analysis"

    up = client.post(
        f"/api/v2/projects/{proj_id}/inputs/upload-updated",
        files=[
            ("files", ("chap 1 Introduction_MA.docx", _make_docx_bytes("Ch 1 updated"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("ch02_Methods_updated.doc", b"DOC2", "application/msword")),
            ("files", ("Fig 1.1_corrected.eps", b"EPS1_NEW", "application/postscript")),
            ("files", ("ch03_Vital signs.docx", _make_docx_bytes("Ch 3"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
    )
    assert up.status_code == 200, up.text
    up_json = up.json()
    assert len(up_json["matched"]) == 3
    assert [u["name"] for u in up_json["unmatched"]] == ["ch03_Vital signs.docx"]

    # Resolve unmatched as new
    r_res = client.post(
        f"/api/v2/projects/{proj_id}/inputs/resolve",
        json=[{"name": "ch03_Vital signs.docx", "action": "new", "staging_id": up_json["unmatched"][0]["staging_id"]}],
    )
    assert r_res.status_code == 200

    # Mark Author notes.pdf as not_needed
    inp2 = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    notes_row = next(r for r in inp2["files"] if r["filename"] == "Author notes.pdf")
    assert client.patch(f"/api/v2/projects/{proj_id}/inputs/{notes_row['file_id']}", json={"not_needed": True}).status_code == 200

    # Step guard: create-chapters fails in 'analysis' step (409)
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/create-chapters").status_code == 409

    # Workspace move_next before chapters created -> 409 "Create chapters first"
    sd = db_session.query(StageDetail).filter(StageDetail.project == "TEST_124590", StageDetail.chapters == "Inputs").first()
    mv_early = client.post(f"/api/v2/workspace/tasks/{sd.id}/move-next", json={})
    assert mv_early.status_code == 409
    assert "Create chapters first" in mv_early.text

    # Move to step ② Prepare
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/step", json={"step": "prepare"}).status_code == 200
    prep = client.get(f"/api/v2/projects/{proj_id}/inputs").json()
    ch1_row = next(r for r in prep["files"] if r["nn"] == "01" and r["type"] == "Manuscript")
    assert ch1_row["suggested"] == "Hashemi9781284338119-ch001.docx"
    assert ch1_row["version"] == 2

    # Create chapters (atomic + idempotent)
    mk = client.post(f"/api/v2/projects/{proj_id}/inputs/create-chapters")
    assert mk.status_code == 200, mk.text
    mk_json = mk.json()
    assert set(mk_json["ms_chapters"]) >= {"FM", "01", "02", "03", "BM"}
    assert "Ch 01 - Art" in mk_json["art_chapters"]

    # Idempotent second call
    mk2 = client.post(f"/api/v2/projects/{proj_id}/inputs/create-chapters")
    assert mk2.status_code == 200

    # Chapters created without workflow yet; Design file & Manuscript copies kept inside Inputs
    db_session.expire_all()
    ch01 = db_session.query(ChapterInfo).filter(ChapterInfo.project == "TEST_124590", ChapterInfo.chapters == "01").first()
    assert ch01.workflow == ""
    inputs_ci_row = db_session.query(ChapterInfo).filter(ChapterInfo.project == "TEST_124590", ChapterInfo.chapters == "Inputs").first()
    ch01_copied_file = db_session.query(models.File).filter(models.File.project_id == proj_id, models.File.chapter_id == ch01.id).first()
    inputs_kept_file = db_session.query(models.File).filter(
        models.File.project_id == proj_id,
        models.File.chapter_id == inputs_ci_row.id,
        models.File.filename.like("chap 1%"),
    ).first()
    assert ch01_copied_file is not None and os.path.exists(ch01_copied_file.path)
    assert inputs_kept_file is not None and os.path.exists(inputs_kept_file.path)

    design_file = db_session.query(models.File).filter(models.File.project_id == proj_id, models.File.filename == "Cover_design.indd").first()
    assert design_file.category == "Design"

    # Step ③ Complete: transitions Inputs MA row, adds skip, emails PM
    comp = client.post(f"/api/v2/projects/{proj_id}/inputs/complete", json={"no_queries": True})
    assert comp.status_code == 200, comp.text
    assert any(m["to_email"] == "pm_u@example.com" and "Manuscript Analysis Completed" in m["subject"] for m in sent_mails)
    done = next(m for m in sent_mails if "Manuscript Analysis Completed" in m["subject"])
    assert ">Completed by</th><td" in done["html_body"] and ">Chapters Created</th><td" in done["html_body"]
    assert "Completed by:" not in done["html_body"]

    db_session.expire_all()
    proj = db_session.get(Project, proj_id)
    assert proj.file_details["ma_first"]["step"] == "done"
    assert "Manuscript Analysis" in proj.file_details["skipped_stages"]["manuscript"]
    assert "Manuscript Analysis" in proj.file_details["skipped_stages"]["art"]

    # PM applies workflows on Planning Step A
    _login_as(client, users["pm_u"])
    bad_div = client.post(f"/api/v2/projects/{proj_id}/apply-workflows", json={
        "tracks": {"manuscript": "OtherClientWF"},
        "skipped_stages": {},
    })
    assert bad_div.status_code == 422

    app_res = client.post(f"/api/v2/projects/{proj_id}/apply-workflows", json={
        "tracks": {"design": "Design Workflow", "manuscript": "Non-XML Workflow", "art": "Art-01"},
        "skipped_stages": {"manuscript": []},
    })
    assert app_res.status_code == 200, app_res.text
    db_session.expire_all()
    proj = db_session.get(Project, proj_id)
    assert proj.workflow_name == "Non-XML Workflow"
    assert "Manuscript Analysis" in proj.file_details["skipped_stages"]["manuscript"]

    # Design pseudo-chapter created and Cover_design.indd copied there (original copy kept in Inputs)
    design_ci = db_session.query(ChapterInfo).filter(ChapterInfo.project == "TEST_124590", ChapterInfo.chapters == "Design").first()
    assert design_ci is not None
    design_copies = db_session.query(models.File).filter(
        models.File.project_id == proj_id,
        models.File.filename == "Cover_design.indd",
    ).all()
    assert {f.chapter_id for f in design_copies} >= {inputs_ci_row.id, design_ci.id}

    # Chapter 01 gets Non-XML Workflow and next_stage_name skips MA (Job Initiation -> Pre-editing)
    db_session.refresh(ch01)
    assert ch01.workflow == "Non-XML Workflow"
    assert stage_service.next_stage_name(
        db_session, "Non-XML Workflow", "Job Initiation", project_code="TEST_124590", chapter="01"
    ) == "Pre-editing"

    # Build plan rows -> MA is skipped!
    from app.routers.api_v2 import _ensure_workflow_stage_details_for_chapter
    _ensure_workflow_stage_details_for_chapter(db_session, proj, ch01)
    db_session.commit()
    ch01_stages = [
        r.stage_name
        for r in db_session.query(StageDetail).filter(StageDetail.project == "TEST_124590", StageDetail.chapters == "01").all()
    ]
    assert "Manuscript Analysis" not in ch01_stages
    assert ch01_stages == ["Job Initiation", "Pre-editing", "Typesetting"]

    # After plan rows / approval, apply-workflows returns 409
    assert client.post(f"/api/v2/projects/{proj_id}/apply-workflows", json={
        "tracks": {"manuscript": "Non-XML Workflow"},
        "skipped_stages": {},
    }).status_code == 409

    # Phase 4: New batch (Batch 2) with ma_first=True
    b2_zip = _make_zip_bytes({"ch05_Results.docx": _make_docx_bytes("Ch 5")})
    b2 = client.post(
        f"/api/v2/projects/{proj_id}/chapters/create-with-manuscript-zip",
        data={"ma_first": "true", "ma_due": "2026-12-15"},
        files={"file": ("batch2.zip", b2_zip, "application/zip")},
    )
    assert b2.status_code == 200, b2.text
    b2_json = b2.json()
    assert b2_json["batch_no"] == 2
    assert b2_json["inputs_chapter"] == "Inputs"
    assert b2_json["plan_rows_created"] == 0
    assert b2_json["email_queued"] is True
    assert any("Batch 1 - Manuscript Analysis Triggered" in m["subject"] for m in sent_mails)  # stored batch 2 = Batch 1

    # Single Inputs ChapterInfo (no duplicate Inputs B2 row)
    intake_cis = [c for c in db_session.query(ChapterInfo).filter(ChapterInfo.project == "TEST_124590").all() if stage_service.chapter_track(c.chapters) == "intake"]
    assert [c.chapters for c in intake_cis] == ["Inputs"]

    # Clash check in Batch 2: trying to use chapter "01" (already exists) fails 422
    _login_as(client, users["ashok"])
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/step?batch=2", json={"step": "prepare"}).status_code == 200
    b2_data = client.get(f"/api/v2/projects/{proj_id}/inputs?batch=2").json()
    b2_fid = b2_data["files"][0]["file_id"]
    clash = client.post(
        f"/api/v2/projects/{proj_id}/inputs/create-chapters?batch=2",
        json={"rows": [{"file_id": b2_fid, "type": "Manuscript", "part": "CH", "nn": "01", "new_name": "clash.docx"}]},
    )
    assert clash.status_code == 422
    assert "already exists" in clash.json()["detail"]

    # Create chapter 05 and complete Batch 2 only
    ok_b2 = client.post(
        f"/api/v2/projects/{proj_id}/inputs/create-chapters?batch=2",
        json={"rows": [{"file_id": b2_fid, "type": "Manuscript", "part": "CH", "nn": "05", "new_name": "Hashemi9781284338119-ch005.docx"}]},
    )
    assert ok_b2.status_code == 200, ok_b2.text
    comp2 = client.post(f"/api/v2/projects/{proj_id}/inputs/complete?batch=2", json={"no_queries": True})
    assert comp2.status_code == 200
    assert any("Batch 1 ready for planning" in m["subject"] for m in sent_mails)


def test_ma_sequential_batch_gate_assign_and_transition_templates(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    # Add an MA Employee (same stage role as Manuscript Analysis)
    priya = models.User(
        username="priya_ma",
        email="priya_ma@example.com",
        password_hash="x",
        role="Team Lead - Editorial",
        access_level="Employee",
        active_status=True,
        first_name="Priya",
    )
    db_session.add(priya)
    db_session.commit()

    from app.domains.notifications import email_service
    sent_mails = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent_mails.append(kw))

    _login_as(client, users["pm_u"])
    b1_zip = _make_zip_bytes({"chap 1 Intro.docx": _make_docx_bytes("Ch 1")})
    res = client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "SEQ_TEST_01",
            "title": "Sequential Book",
            "client_id": str(lww_client.id),
            "client_name": "LWW Health",
            "division_code": "LWW001",
            "project_manager": "pm_u",
            "isbn_no": "9781284338119",
            "ma_first": "true",
        },
        files={"zip_file": ("b1.zip", b1_zip, "application/zip")},
    )
    assert res.status_code == 200
    proj_id = res.json()["project"]["id"]

    # Add Batch 2 BEFORE Batch 1 completes
    b2_zip = _make_zip_bytes({"chap 2 Body.docx": _make_docx_bytes("Ch 2")})
    b2 = client.post(
        f"/api/v2/projects/{proj_id}/chapters/create-with-manuscript-zip",
        data={"ma_first": "true", "ma_due": "2026-12-16"},
        files={"file": ("b2.zip", b2_zip, "application/zip")},
    )
    assert b2.status_code == 200

    # Sequential lock: batch2 is blocked until batch1 is done!
    _login_as(client, users["ashok"])
    locked = client.post(f"/api/v2/projects/{proj_id}/inputs/step?batch=2", json={"step": "prepare"})
    assert locked.status_code == 409
    assert "complete project launch first" in locked.text.lower()

    # MA Manager assigns batch2 to MA Employee priya_ma
    asgn = client.post(f"/api/v2/projects/{proj_id}/inputs/assign?batch=2", json={"assignee": "priya_ma"})
    assert asgn.status_code == 200, asgn.text
    assert asgn.json()["assignee"] == "priya_ma"

    # Assigned MA Employee priya_ma can access batch2; unassigned emp_other cannot
    _login_as(client, priya)
    b2_view = client.get(f"/api/v2/projects/{proj_id}/inputs?batch=2")
    assert b2_view.status_code == 200
    assert b2_view.json()["blocked_by_batch"] == 1
    assert b2_view.json()["assignee"] == "priya_ma"

    _login_as(client, users["emp_other"])
    assert client.get(f"/api/v2/projects/{proj_id}/inputs?batch=2").status_code == 403

    # Finish Batch 1 -> unlocks Batch 2
    _login_as(client, users["ashok"])
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/step?batch=1", json={"step": "prepare"}).status_code == 200
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/create-chapters?batch=1").status_code == 200
    assert client.post(f"/api/v2/projects/{proj_id}/inputs/complete?batch=1", json={"no_queries": True}).status_code == 200

    _login_as(client, priya)
    unlocked = client.post(f"/api/v2/projects/{proj_id}/inputs/step?batch=2", json={"step": "prepare"})
    assert unlocked.status_code == 200

    # Both MA email event templates are exposed in Transition Notifications settings
    _login_as(client, users["admin_u"])
    cfg_resp = client.get("/api/v1/settings/stage-transitions/default")
    assert cfg_resp.status_code == 200
    stages_cfg = cfg_resp.json()["stages"]
    assert "Manuscript Analysis Triggered" in stages_cfg
    assert "Manuscript Analysis Completed" in stages_cfg
