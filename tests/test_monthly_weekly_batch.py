from datetime import datetime, timezone
import io
import json
import zipfile

from sqlalchemy import text

from app import models
from app.domains.clients.models import Client
from app.domains.projects.models import Project
from app.domains.workflow.models import ChapterInfo, StageDetail, StageMaster, WorkflowMaster


def _mk_user(db_session, username: str, role: str, *, designation: str | None = None, access_level: str = "standard"):
    u = models.User(
        username=username,
        email=f"{username}@example.com",
        password_hash="test-hash",
        role=role,
        designation=designation or role,
        team="General",
        access_level=access_level,
        active_status=True,
    )
    db_session.add(u)
    return u


def _setup_weekly_env(db_session, docx_factory, tmp_path):
    cgrn = Client(
        category_type="organization",
        contact_type="Customer",
        company="Common Ground",
        division="CGRN",
        email="cgrn@example.com",
    )
    db_session.add(cgrn)

    db_session.execute(
        text(
            "INSERT INTO stage_master "
            "(stage_name, description, owner_designation, sla_level1, sla_level2, sla_level3, roles, processing_actions, handback_checklist, active_status) "
            "VALUES (:stage_name, :description, :owner_designation, 3, 5, 7, :roles, :actions, :checklist, 1)"
        ),
        {
            "stage_name": "Language Editing",
            "description": "Single-stage language editing.",
            "owner_designation": "Team Lead - LE",
            "roles": json.dumps(["Team Lead - LE", "Team Lead - Editorial", "Copyeditor"]),
            "actions": "[]",
            "checklist": "[]",
        },
    )

    le_wf = WorkflowMaster(
        workflow_name="Language Editing Only",
        stage_name="Language Editing",
        previous_stage=None,
        next_stage=None,
        description="Single-stage Language Editing workflow.",
        division_codes=["CGRN"],
        active_status=True,
    )
    db_session.add(le_wf)

    pm_user = _mk_user(db_session, "pm_cgrn", "manager", designation="Project Manager", access_level="Manager")
    le_lead = _mk_user(db_session, "le_lead", "Team Lead - LE")
    le_editor = _mk_user(db_session, "le_editor", "Copyeditor")
    le_qa = _mk_user(db_session, "le_qa", "Copyeditor")
    db_session.commit()
    db_session.refresh(cgrn)

    def make_docx_bytes(name: str, text: str) -> bytes:
        p = tmp_path / name
        docx_factory(p, [text])
        return p.read_bytes()

    return {
        "client_rec": cgrn,
        "pm": pm_user,
        "lead": le_lead,
        "editor": le_editor,
        "qa": le_qa,
        "make_docx_bytes": make_docx_bytes,
    }


def test_monthly_weekly_batch_end_to_end(
    auth_cookie_client,
    db_session,
    temp_upload_root,
    docx_factory,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr("app.domains.workflow.workspace_tasks._send_later", lambda *a, **kw: None)
    monkeypatch.setattr("app.domains.workflow.api_v1._send_planning_approved_email", lambda *a, **kw: None)
    env = _setup_weekly_env(db_session, docx_factory, tmp_path)
    pm_client = auth_cookie_client(env["pm"])
    lead_client = auth_cookie_client(env["lead"])
    editor_client = auth_cookie_client(env["editor"])
    qa_client = auth_cookie_client(env["qa"])

    # 1. Create monthly project with skip_planning=true (no Schedule gate, no Design chapter)
    res = pm_client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "CGRN_Nov_190615",
            "title": "",
            "client_id": str(env["client_rec"].id),
            "client_name": "Common Ground",
            "workflow_name": "Language Editing Only",
            "project_manager": "pm_cgrn",
            "skip_planning": "true",
        },
    )
    assert res.status_code == 200, res.text
    boot = res.json()
    assert boot["status"] == "ok"
    project_id = boot["project"]["id"]
    assert boot["project"]["status"] == "Active"
    assert boot["redirect_to"] == f"/clients/{env['client_rec'].id}/projects/{project_id}"
    assert boot["chapters"] == []

    proj = db_session.get(Project, project_id)
    assert proj is not None
    assert proj.file_details.get("skip_planning") is True
    assert proj.file_details.get("project_mode") == "weekly_batch"
    assert db_session.query(ChapterInfo).filter_by(project="CGRN_Nov_190615", chapters="Design").first() is None

    # 2. Upload week 1 (ISO date -> normalized "02-Nov-26") with 10 .docx files and due date
    files_10 = [
        (
            "files",
            (
                f"5_C26_{111000 + i}_CopyEditS4C.docx",
                env["make_docx_bytes"](f"w1_{i}.docx", f"Paragraph inside file {i} with sample words."),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ),
        )
        for i in range(1, 11)
    ]
    res = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={
            "week_label": "2026-11-02",
            "due_date": "2026-11-06",
        },
        files=files_10,
    )
    assert res.status_code == 200, res.text
    w1 = res.json()
    assert w1["status"] == "ok"
    assert w1["chapter"]["chapters"] == "02-Nov-26"
    assert w1["custody_status"] == "unassigned"
    assert w1["stage_owner"] == "le_lead"
    assert len(w1["uploaded"]) == 10
    task_id = w1["task_id"]
    ch_id = w1["chapter"]["id"]

    # Verify files on disk under Common Ground / CGRN_Nov_190615 / 02-Nov-26 / Manuscript
    w1_dir = temp_upload_root / "Common Ground" / "CGRN_Nov_190615" / "02-Nov-26" / "Manuscript"
    assert w1_dir.exists()
    assert len(list(w1_dir.glob("*.docx"))) == 10

    db_session.expire_all()
    proj = db_session.get(Project, project_id)
    assert proj.chapter_count == 1
    sd1 = db_session.get(StageDetail, task_id)
    assert sd1.stage_name == "Language Editing"
    assert sd1.assignee_name is None
    assert sd1.custody_status == "unassigned"
    assert sd1.planned_end_date.date().isoformat() == "2026-11-06"
    assert sd1.planned_start_date <= sd1.planned_end_date

    # 3a. Upload week 2 via ZIP archive (2 docx + 1 ignored txt)
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("nested/5_G26_2001_CopyEditS4C.docx", env["make_docx_bytes"]("z1.docx", "Zip doc one"))
        zf.writestr("nested/5_G26_2002_CopyEditS4C.docx", env["make_docx_bytes"]("z2.docx", "Zip doc two"))
        zf.writestr("nested/readme.txt", b"ignore me")
    zip_buf.seek(0)

    res = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={
            "week_label": "09-Nov-26",
            "due_date": "2026-11-13",
        },
        files=[("files", ("week2.zip", zip_buf.getvalue(), "application/zip"))],
    )
    assert res.status_code == 200, res.text
    w2 = res.json()
    assert w2["chapter"]["chapters"] == "09-Nov-26"
    assert len(w2["uploaded"]) == 2
    assert len(w2["skipped"]) == 1

    # 3b. Append an 11th file to existing "02-Nov-26" week without creating a duplicate chapter
    res = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "02-Nov-26"},
        files=[
            (
                "files",
                (
                    "5_C26_111099_CopyEditS4C.docx",
                    env["make_docx_bytes"]("w1_extra.docx", "Extra file appended later"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    assert res.status_code == 200, res.text
    assert res.json()["chapter"]["id"] == ch_id
    assert len(res.json()["uploaded"]) == 1

    db_session.expire_all()
    assert db_session.get(Project, project_id).chapter_count == 2
    assert db_session.query(StageDetail).filter_by(project="CGRN_Nov_190615", chapters="02-Nov-26").count() == 1

    # 4. Update chapter due_date via PUT and confirm StageDetail.planned_end_date syncs cleanly
    res = pm_client.put(
        f"/api/v2/chapters/{ch_id}",
        json={"due_date": "2026-11-04"},
    )
    assert res.status_code == 200, res.text
    db_session.expire_all()
    sd1 = db_session.get(StageDetail, task_id)
    from app.domains.workflow import stage_service as _stage_service
    assert _stage_service.local_date(sd1.planned_end_date).isoformat() == "2026-11-04"
    assert sd1.planned_start_date <= sd1.planned_end_date

    # 5. Single-stage Language Editing custody lifecycle -> complete
    r_assign = lead_client.post(
        f"/api/v2/workspace/tasks/{task_id}/assign",
        json={"assignee": "le_editor", "qa_assignee": "le_qa", "notify": False},
    )
    assert r_assign.status_code == 200, r_assign.text
    assert r_assign.json()["custody_status"] == "in_progress"

    r_handback = editor_client.post(
        f"/api/v2/workspace/tasks/{task_id}/handback",
        json={"notes": "Language editing done for week 1", "checklist_confirmed": True},
    )
    assert r_handback.status_code == 200, r_handback.text
    assert r_handback.json()["custody_status"] == "returned_for_review"

    r_review = qa_client.post(
        f"/api/v2/workspace/tasks/{task_id}/review",
        json={"decision": "approve"},
    )
    assert r_review.status_code == 200, r_review.text
    assert r_review.json()["custody_status"] == "qa_approved"

    r_move = lead_client.post(
        f"/api/v2/workspace/tasks/{task_id}/move-next",
        json={"expected_custody_status": "qa_approved"},
    )
    assert r_move.status_code == 200, r_move.text
    move_data = r_move.json()
    assert move_data["custody_status"] == "transitioned"
    assert move_data["stage_status"] == "Completed"
    assert move_data["next_stage"] is None

    db_session.expire_all()
    ch1_info = db_session.get(ChapterInfo, ch_id)
    assert ch1_info.status == "complete"
    assert ch1_info.current_assignee_name is None

    # 6. Bulk download two files from "02-Nov-26"
    r_dl = pm_client.post(
        f"/api/v2/uploads/{project_id}/chapter/02-Nov-26/bulk-download",
        json={
            "files": [
                {"subfolder": "Manuscript", "file_name": "5_C26_111001_CopyEditS4C.docx"},
                {"subfolder": "Manuscript", "file_name": "5_C26_111099_CopyEditS4C.docx"},
            ]
        },
    )
    assert r_dl.status_code == 200, r_dl.text
    with zipfile.ZipFile(io.BytesIO(r_dl.content), "r") as zf:
        names = {n.replace("\\", "/") for n in zf.namelist()}
        assert "Manuscript/Inputs/5_C26_111001_CopyEditS4C.docx" in names
        assert "Manuscript/Inputs/5_C26_111099_CopyEditS4C.docx" in names

    # 7. Auto-calculated Copyediting/LE schedule (+4 days Friday) when due_date omitted on Monday batch "16-Nov-26"
    from app.domains.workflow import stage_service as _stage_service
    r_auto = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "2026-11-16"},
        files=[
            (
                "files",
                (
                    "5_C26_3001_CopyEditS4C.docx",
                    env["make_docx_bytes"]("w3_1.docx", "Monday batch input"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    assert r_auto.status_code == 200, r_auto.text
    w3 = r_auto.json()
    assert w3["chapter"]["chapters"] == "16-Nov-26"
    w3_id = w3["chapter"]["id"]
    w3_task_id = w3["task_id"]
    db_session.expire_all()
    sd3 = db_session.get(StageDetail, w3_task_id)
    assert _stage_service.local_date(sd3.planned_start_date).isoformat() == "2026-11-16"
    assert _stage_service.local_date(sd3.planned_end_date).isoformat() == "2026-11-20"

    # 8. Upload Final Edited Files (category="Misc") into "16-Nov-26" & verify counts + folder
    r_edited = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "16-Nov-26", "category": "Misc"},
        files=[
            (
                "files",
                (
                    "5_C26_3001_Edited.docx",
                    env["make_docx_bytes"]("w3_1_ed.docx", "Final edited content"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    assert r_edited.status_code == 200, r_edited.text
    ed_data = r_edited.json()
    assert ed_data["category"] == "Misc"
    assert ed_data["input_count"] == 1
    assert ed_data["final_edited_count"] == 1
    assert ed_data["chapter"]["final_delivery_status"] == "generated"
    assert (temp_upload_root / "Common Ground" / "CGRN_Nov_190615" / "16-Nov-26" / "Misc" / "5_C26_3001_Edited.docx").exists()

    # 9. Dispatch email preview & send for "16-Nov-26"
    sent_mails = []
    monkeypatch.setattr(
        "app.domains.notifications.email_service.send_email",
        lambda to_email, subject, text_body, html_body=None, cc_emails=None, attachments=None: sent_mails.append(
            {"to": to_email, "subject": subject, "text": text_body, "cc": cc_emails}
        ),
    )

    r_prev = pm_client.get(f"/api/v2/projects/{project_id}/chapters/{w3_id}/dispatch-email-preview")
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert "cgrn@example.com" in prev["to_emails"]
    assert "pm_cgrn@example.com" in prev["to_emails"]
    assert "le_lead@example.com" in prev["cc_emails"]
    assert prev["edited_files"] == ["5_C26_3001_Edited.docx"]

    r_send = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/{w3_id}/dispatch-email",
        json={
            "to_emails": prev["to_emails"],
            "cc_emails": prev["cc_emails"],
            "subject": prev["subject"],
            "notes": "All week 3 articles edited and delivered.",
            "mark_completed": True,
        },
    )
    assert r_send.status_code == 200, r_send.text
    disp = r_send.json()
    assert disp["status"] == "ok"
    assert disp["stage_status"] == "Completed"
    assert disp["custody_status"] == "transitioned"
    assert disp["chapter"]["status"] == "complete"
    assert len(sent_mails) == 1
    assert "5_C26_3001_Edited.docx" in sent_mails[0]["text"]
    assert "16-Nov-26" in sent_mails[0]["subject"]

    db_session.expire_all()
    sd3 = db_session.get(StageDetail, w3_task_id)
    assert any(ev.get("action") == "dispatch_email" for ev in (sd3.history or []))


def test_cgrn_multistage_plan_approval_mail_on_mss_upload(
    app_env,
    auth_cookie_client,
    db_session,
    docx_factory,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr("app.database.SessionLocal", app_env["SessionLocal"])
    captured_mails = []
    monkeypatch.setattr(
        "app.domains.notifications.email_service.send_email",
        lambda to_email, subject, text_body, html_body=None, cc_emails=None, attachments=None: captured_mails.append(
            {
                "to": to_email,
                "subject": subject,
                "text": text_body,
                "html": html_body or "",
                "cc": cc_emails or [],
            }
        ),
    )

    cgrn = Client(
        category_type="organization",
        contact_type="Customer",
        company="Common Ground Research Networks",
        division="CGRN 001",
        email="jeremy.boehme@cgnetworks.org",
    )
    db_session.add(cgrn)

    for sname, desig, sla in [
        ("Job Initiation", "Project Manager", 1),
        ("CGRN-TE", "CGRN-TE-Manager", 1),
        ("CGRN-LE", "CGRN-LE-Manager", 2),
        ("Delivery", None, 1),
    ]:
        db_session.execute(
            text(
                "INSERT INTO stage_master "
                "(stage_name, description, owner_designation, sla_level1, sla_level2, sla_level3, roles, processing_actions, handback_checklist, active_status) "
                "VALUES (:stage_name, :description, :owner_designation, :sla1, 5, 7, :roles, '[]', '[]', 1)"
            ),
            {
                "stage_name": sname,
                "description": sname,
                "owner_designation": desig,
                "sla1": sla,
                "roles": json.dumps(["Project Manager", "CGRN-TE-Manager", "CGRN-LE-Manager", "Language Editor"]),
            },
        )

    db_session.add_all([
        WorkflowMaster(workflow_name="CGRN 4 Stage", stage_name="Job Initiation", previous_stage=None, next_stage="CGRN-TE", division_codes=["CGRN 001"], active_status=True),
        WorkflowMaster(workflow_name="CGRN 4 Stage", stage_name="CGRN-TE", previous_stage="Job Initiation", next_stage="CGRN-LE", division_codes=["CGRN 001"], active_status=True),
        WorkflowMaster(workflow_name="CGRN 4 Stage", stage_name="CGRN-LE", previous_stage="CGRN-TE", next_stage="Delivery", division_codes=["CGRN 001"], active_status=True),
        WorkflowMaster(workflow_name="CGRN 4 Stage", stage_name="Delivery", previous_stage="CGRN-LE", next_stage=None, division_codes=["CGRN 001"], active_status=True),
    ])

    pm = _mk_user(db_session, "pm_cgrn01", "manager", designation="Project Manager", access_level="Manager")
    pm.email = "pm_cgrn01@s4carlisle.com"
    te_mgr = _mk_user(db_session, "2188", "CGRN-TE-Manager")
    te_mgr.email = "rajkumarr@s4carlisle.com"
    le_mgr1 = _mk_user(db_session, "2059", "CGRN-LE-Manager")
    le_mgr1.email = "shalomkumars@s4carlisle.com"
    le_mgr2 = _mk_user(db_session, "2060", "CGRN-LE-Manager")
    le_mgr2.email = "le2@s4carlisle.com"
    db_session.commit()
    db_session.refresh(cgrn)

    # Recipients come from Stage Management (named owner + group email), and the mail is sent only when
    # "Planning Approved" is configured in Transition Notifications.
    from app.domains.workflow.models import StageTransitionConfig
    for sname, owner, group in [("Job Initiation", "__project_pm__", None), ("CGRN-TE", "2188", None),
                                ("CGRN-LE", "2059", "le2@s4carlisle.com")]:
        db_session.execute(text("UPDATE stage_master SET owner_username = :o, group_email = :g WHERE stage_name = :n"),
                           {"o": owner, "g": group, "n": sname})
    db_session.add(StageTransitionConfig(client_code="CGRN 001", stages_config={
        "Planning Approved": {"enabled": True, "to": ["{workflow_stage_owners}"], "cc": ["{project_manager_email}"]}}))
    db_session.commit()

    pm_client = auth_cookie_client(pm)

    boot = pm_client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "CGRN_Dec_190701",
            "title": "CGRN December Batch",
            "client_id": str(cgrn.id),
            "client_name": "Common Ground Research Networks",
            "division_code": "CGRN 001",
            "workflow_name": "CGRN 4 Stage",
            "project_manager": "pm_cgrn01",
            "skip_planning": "true",
        },
    )
    assert boot.status_code == 200, boot.text
    project_id = boot.json()["project"]["id"]

    doc_path = tmp_path / "batch1.docx"
    docx_factory(doc_path, ["Sample CGRN article text"])
    doc_bytes = doc_path.read_bytes()

    # 1. Upload weekly MSS -> initializes all 4 workflow StageDetails & triggers Plan Approval email to Stage Owners
    r_up = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "2026-12-07", "due_date": "2026-12-11", "send_approval_mail": "true"},
        files=[("files", ("5_C26_9001.docx", doc_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert r_up.status_code == 200, r_up.text
    up_data = r_up.json()
    assert up_data["stages_initialized"] == ["Job Initiation", "CGRN-TE", "CGRN-LE", "Delivery"]
    assert up_data["approval_mail_queued"] is False  # a draft is ready; nothing is sent until approved

    db_session.expire_all()
    sds = db_session.query(StageDetail).filter_by(project="CGRN_Dec_190701", chapters="07-Dec-26").order_by(StageDetail.stage_level.asc()).all()
    assert [s.stage_name for s in sds] == ["Job Initiation", "CGRN-TE", "CGRN-LE", "Delivery"]

    assert captured_mails == []
    drafts = up_data["email_drafts"]
    assert len(drafts) == 1 and drafts[0]["kind"] == "launch"
    r_send = pm_client.post("/api/v1/stage-details/plan-email/send", json={
        "project_code": drafts[0]["project_code"], "kind": drafts[0]["kind"], "chapters": drafts[0]["chapters"]})
    assert r_send.status_code == 200, r_send.text
    assert len(captured_mails) == 1
    mail = captured_mails[0]
    for addr in ("pm_cgrn01@s4carlisle.com", "rajkumarr@s4carlisle.com", "shalomkumars@s4carlisle.com", "le2@s4carlisle.com"):
        assert addr in mail["to"]
    assert "07-Dec-26" in mail["html"]
    assert "CGRN_Dec_190701" in mail["subject"]

    # 2. Uploading Misc (Final Edited) or send_approval_mail=false does NOT trigger Plan Approval mail
    r_misc = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "07-Dec-26", "category": "Misc"},
        files=[("files", ("5_C26_9001_Edited.docx", doc_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert r_misc.status_code == 200, r_misc.text
    assert r_misc.json()["approval_mail_queued"] is False
    assert len(captured_mails) == 1

    # 3. Manual Plan Approval mail endpoint works too
    r_man = pm_client.post(
        f"/api/v2/projects/{project_id}/send-plan-approval-email",
        json={"chapter_label": "07-Dec-26", "reason": "Schedule updated"},
    )
    assert r_man.status_code == 200, r_man.text
    assert len(captured_mails) == 1  # draft only
    d = r_man.json()["email_drafts"][0]
    assert d["kind"] == "chapter_batch"
    pm_client.post("/api/v1/stage-details/plan-email/send", json={
        "project_code": d["project_code"], "kind": d["kind"], "chapters": d["chapters"], "reason": d["reason"]})
    assert len(captured_mails) == 2
    assert "Re-approved" in captured_mails[1]["subject"] or "Schedule updated" in captured_mails[1]["html"]


def test_weekly_batch_auto_folders_inputs_and_edited_files(auth_cookie_client, db_session, tmp_path, docx_factory, temp_upload_root, monkeypatch):
    monkeypatch.setattr("app.domains.workflow.api_v1._send_planning_approved_email", lambda *a, **kw: None)
    env = _setup_weekly_env(db_session, docx_factory, tmp_path)
    pm_client = auth_cookie_client(env["pm"])

    boot = pm_client.post(
        "/api/v2/projects/bootstrap",
        data={
            "code": "CGRN_Dec_202608",
            "title": "December 2026 Weekly Batch",
            "client_id": str(env["client_rec"].id),
            "client_name": "Common Ground",
            "workflow_name": "Language Editing Only",
            "project_manager": "pm_cgrn",
            "skip_planning": "true",
        },
    )
    assert boot.status_code == 200, boot.text
    project_id = boot.json()["project"]["id"]

    in1 = tmp_path / "in1.docx"
    in2 = tmp_path / "in2.docx"
    ed1 = tmp_path / "ed1.docx"
    ed2 = tmp_path / "ed2.docx"
    docx_factory(in1, ["Original input article 8001"])
    docx_factory(in2, ["Original input article 8002"])
    docx_factory(ed1, ["Final edited article 8001"])
    docx_factory(ed2, ["Final edited article 8002"])
    in1_bytes = in1.read_bytes()
    ed1_bytes = ed1.read_bytes()

    # 1. Upload batch input files for "08-Dec-2026" -> creates "Inputs" folder under Manuscript
    r_in = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "08-Dec-2026"},
        files=[
            ("files", ("5_C26_8001.docx", in1_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("5_C26_8002.docx", in2.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
    )
    assert r_in.status_code == 200, r_in.text
    in_data = r_in.json()
    assert in_data["chapter"]["chapters"] == "08-Dec-2026"
    assert in_data["folder_name"] == "Inputs"
    assert in_data["folder_id"] is not None
    assert in_data["input_count"] == 2
    assert in_data["final_edited_count"] == 0
    assert in_data["schedule"]["due_date"].startswith("2026-12-12")
    inputs_folder_id = in_data["folder_id"]

    db_session.expire_all()
    inputs_folder = db_session.get(models.ChapterFolder, inputs_folder_id)
    assert inputs_folder is not None
    assert inputs_folder.name == "Inputs"
    assert inputs_folder.category == "Manuscript"
    assert inputs_folder.parent_id is None

    ch_id = in_data["chapter"]["id"]
    ms_files = db_session.query(models.File).filter_by(chapter_id=ch_id, category="Manuscript").all()
    assert len(ms_files) == 2
    assert all(f.folder_id == inputs_folder_id for f in ms_files)

    # 2. Upload final edited files for "08-Dec-2026" using the SAME filenames -> creates "Edited Files" under Misc
    #    and must NOT overwrite or move files out of Manuscript/Inputs
    r_ed = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "08-Dec-2026", "category": "Misc"},
        files=[
            ("files", ("5_C26_8001.docx", ed1_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("5_C26_8002.docx", ed2.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
    )
    assert r_ed.status_code == 200, r_ed.text
    ed_data = r_ed.json()
    assert ed_data["folder_name"] == "Edited Files"
    assert ed_data["folder_id"] is not None
    assert ed_data["folder_id"] != inputs_folder_id
    assert ed_data["input_count"] == 2
    assert ed_data["final_edited_count"] == 2
    edited_folder_id = ed_data["folder_id"]

    db_session.expire_all()
    edited_folder = db_session.get(models.ChapterFolder, edited_folder_id)
    assert edited_folder is not None
    assert edited_folder.name == "Edited Files"
    assert edited_folder.category == "Misc"

    ms_after = db_session.query(models.File).filter_by(chapter_id=ch_id, category="Manuscript").all()
    misc_after = db_session.query(models.File).filter_by(chapter_id=ch_id, category="Misc").all()
    assert len(ms_after) == 2
    assert len(misc_after) == 2
    assert all(f.folder_id == inputs_folder_id for f in ms_after)
    assert all(f.folder_id == edited_folder_id for f in misc_after)

    # 3. Uploading another input file reuses existing "Inputs" folder instead of creating a duplicate
    in3 = tmp_path / "in3.docx"
    docx_factory(in3, ["Original input article 8003"])
    r_in2 = pm_client.post(
        f"/api/v2/projects/{project_id}/chapters/weekly-batch",
        data={"week_label": "08-Dec-2026", "category": "Manuscript"},
        files=[("files", ("5_C26_8003.docx", in3.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert r_in2.status_code == 200, r_in2.text
    assert r_in2.json()["folder_id"] == inputs_folder_id
    assert r_in2.json()["input_count"] == 3
    assert db_session.query(models.ChapterFolder).filter_by(chapter_id=ch_id, category="Manuscript").count() == 1

    # 4. Bulk download selects both same-named files cleanly in their respective virtual sub-folders
    dl_resp = pm_client.post(
        f"/api/v2/uploads/{project_id}/chapter/08-Dec-2026/bulk-download",
        json={
            "files": [
                {"subfolder": "Manuscript", "file_name": "5_C26_8001.docx"},
                {"subfolder": "Misc", "file_name": "5_C26_8001.docx"},
            ]
        },
    )
    assert dl_resp.status_code == 200, dl_resp.text
    with zipfile.ZipFile(io.BytesIO(dl_resp.content)) as zf:
        names = set(zf.namelist())
        assert "Manuscript/Inputs/5_C26_8001.docx" in names
        assert "Misc/Edited Files/5_C26_8001.docx" in names
        assert zf.read("Manuscript/Inputs/5_C26_8001.docx") == in1_bytes
        assert zf.read("Misc/Edited Files/5_C26_8001.docx") == ed1_bytes

