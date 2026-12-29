"""Project Instruction Sheet + Query Form (app/domains/project_forms, alembic 0104)."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.domains.project_forms import po_rules, service as svc, stages as fs


# ── form stages ──────────────────────────────────────────────────────────────────────────────

def _sm(name, group=None, override=None):
    return SimpleNamespace(stage_name=name, stage_group=group, form_stage=override)


def test_stage_management_stages_map_to_form_stages():
    assert fs.form_stage_of(_sm("BEP-Typesetting", "FIrstProof")) == "First Proof"
    assert fs.form_stage_of(_sm("BEP-Corrections & 2P", "Revise 1")) == "Revise1"
    assert fs.form_stage_of(_sm("BEP-Indexing", "Revise 1")) == "Index"          # index beats the group
    assert fs.form_stage_of(_sm("BEP-Cover Proof", "Cover")) == "Design"
    assert fs.form_stage_of(_sm("BEP-Alt text writing", "AltText")) == "Digital"
    assert fs.form_stage_of(_sm("BEP-Finals", "Printer")) == "PM"
    assert fs.form_stage_of(_sm("BEP-Job Initiation", "Input")) == "PM"
    assert fs.form_stage_of(_sm("Manuscript Analysis")) == "Manuscript Analysis"
    assert fs.form_stage_of(_sm("Language Editing")) == "Language editing"
    assert fs.form_stage_of(_sm("Preediting", "Preediting")) == "Preediting"
    assert fs.form_stage_of(_sm("BEP-Finals", "Printer", override="Revise2")) == "Revise2"   # Admin override
    assert fs.form_stage_of(_sm("Something else")) is None


def test_chapter_labels_and_tracks():
    assert fs.chapter_label("PRJ123", "01") == "PRJ123 - CH 01"
    assert fs.chapter_label("PRJ123", "Ch 3 - Art") == "PRJ123 - CH 03 - Art"
    assert fs.chapter_label("PRJ123", "Design") == "PRJ123 - Design"
    assert fs.chapter_track("Ch 01 - Art") == "art" and fs.chapter_track("Design") == "design"
    assert fs.chapter_track("07") == "manuscript"


def test_default_routes_are_later_stages_and_pm():
    assert fs.default_route("Manuscript Analysis", "Preediting")
    assert fs.default_route("Language editing", "PM")
    assert not fs.default_route("Language editing", "Art")       # earlier stage
    assert not fs.default_route("Art", fs.ANY)                   # the "Stages" column is off by default


# ── PO → draft instructions ──────────────────────────────────────────────────────────────────

RULES = [SimpleNamespace(template=t, field=f, form_stage=s) for t, f, s in po_rules.DEFAULT_RULES]


def _by_stage(rows):
    out = {}
    for r in rows:
        out.setdefault(r["form_stage"], []).append(r)
    return out


def test_blf_sections_go_to_their_stages_and_child_rules_win():
    extras = {
        "publisher": "Wolters Kluwer", "author_names": ["A"],                       # identity data: left out
        "manuscript_info": {"file_and_page_breakdown": {"chapters": {"total": {"count": 25}}},
                            "index_details": {"prepared_by": "PPV", "include_drug_names": "yes"}},
        "art_info": {"art_prepared_by": "WK", "other_recommendations_or_concerns": "all art provided as final"},
        "production_info": {"copyediting": {"level": "Standard Offshore", "reference_style": "APA, 7e"},
                            "page_proofs": {"proof_routing_instructions": "Email PDFs", "corrections_to_come_from": "Authors"}},
        "production_specs": {"binding": "Softbound"},                                # duplicate section: ignored
        "additional_notes": "Target page count 672",
        "mystery_section": {"note": "Something new"},                               # no rule → All stages
    }
    rows = po_rules.draft_rows(extras, {"copyediting_level": "Level 2"}, "wk_blf", RULES)
    st = _by_stage(rows)
    assert "PPV" in st["Index"][0]["text"]
    assert all("PPV" not in r["text"] for r in st["Manuscript Analysis"])            # child rule took it
    assert "Reference style: APA, 7e" in [r["text"] for r in st["Preediting"]]
    le = " ".join(r["text"] for r in st["Language editing"])
    assert "Standard Offshore" in le and "APA" not in le and "Copyediting level: Level 2" in le
    assert st["Revise1"][0]["text"] == "Corrections to come from: Authors"
    assert "Email PDFs" in st["First Proof"][0]["text"]
    assert "final" in st["Art"][0]["text"]
    general = [r["text"] for r in st[fs.ALL]]
    assert "Additional notes: Target page count 672" in general
    assert any("Something new" in t for t in general)
    assert not any("Softbound" in r["text"] for r in rows)
    assert not any("Wolters" in r["text"] for r in rows)


def test_lww_services_split_per_stage():
    extras = {"services_required": [
        {"service": "Project management", "note": "offshore"}, {"service": "Copyediting", "note": "offshore"},
        {"service": "Art sizing & cropping", "note": "see logs"}, {"service": "Proofreading", "note": "offshore"},
        {"service": "Index preparation (standard)", "note": "use prev edition"},
        {"service": "Index preparation (premium)", "note": "N/A"},
        {"service": "Additional services req'd", "note": "Ancillaries to come"}]}
    st = _by_stage(po_rules.draft_rows(extras, {}, "wk_lww", RULES))
    assert [len(st[s]) for s in ("PM", "Language editing", "Art", "First Proof", "Index", fs.ALL)] == [1, 1, 1, 1, 1, 1]


def test_unknown_template_sends_everything_to_all_stages():
    rows = po_rules.draft_rows({"special_notes": "Rush job"}, {}, "unknown", RULES)
    assert rows == [{"form_stage": fs.ALL, "text": "Special notes: Rush job", "po_field": "special_notes"}]


# ── API ──────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def world(app_env, db_session, user_factory):
    from app.domains.projects.models import Project
    from app.domains.workflow import access
    from app.domains.workflow.models import StageMaster
    pm = user_factory("pmuser", role_names=("Viewer",))
    emp = user_factory("emp1", role_names=("Viewer",))
    emp2 = user_factory("emp2", role_names=("Viewer",))
    for name, group in (("Preediting", "Preediting"), ("BEP-Language Editing", "Language Editing"),
                        ("Manuscript Analysis", None), ("BEP-Art Processing", "Art")):
        db_session.add(StageMaster(stage_name=name, stage_group=group))
    p = Project(project_code="PRJ1", client_name="C", project_manager="pmuser", customer_contact="cust@example.com",
                project_title="Book", file_details={"po_template": "artech_house", "chapter_breakdown": [{"chapter": 1, "pages": 9}]},
                chapter_count=5)
    db_session.add(p)
    db_session.commit()
    who = {"user": pm}
    app_env["app"].dependency_overrides[access.require_workflow_actor] = lambda: who["user"]
    return SimpleNamespace(p=p, pm=pm, emp=emp, emp2=emp2, who=who,
                           as_=lambda u: who.__setitem__("user", u))


def test_instruction_sheet_publish_ack_and_new_version(client, world):
    w = world
    # PO drafts + a hand-added draft
    r = client.post("/api/v2/projects/PRJ1/instructions/draft-from-po")
    assert r.status_code == 200 and r.json()["drafted"] >= 2
    r = client.post("/api/v2/projects/PRJ1/instructions",
                    json={"form_stage": "Preediting", "text": "Use AMA 11", "source": "Client"})
    pre_id = r.json()["id"]
    sheet = client.get("/api/v2/projects/PRJ1/instructions").json()
    assert sheet["can_edit"] and all(i["status"] == "Draft" for i in sheet["instructions"])
    assert client.post("/api/v2/projects/PRJ1/instructions/publish").json()["published"] == len(sheet["instructions"])

    # an employee cannot edit
    w.as_(w.emp)
    assert client.post("/api/v2/projects/PRJ1/instructions", json={"text": "x"}).status_code == 403

    panel = client.get("/api/v2/projects/PRJ1/work-panel", params={"chapter": "1", "stage": "Preediting"}).json()
    assert panel["form_stage"] == "Preediting" and panel["label"] == "PRJ1 - CH 01"
    stages = {i["form_stage"] for i in panel["instructions"]}
    assert stages <= {fs.ALL, "Preediting"} and "Preediting" in stages
    assert panel["gate"]["blocked"] and panel["gate"]["pending_acks"] == len(panel["instructions"])
    with pytest.raises(HTTPException) as e:
        svc.enforce_gate(_db(client), "PRJ1", "01", "Preediting", "emp1")
    assert e.value.status_code == 409
    r = client.post("/api/v2/projects/PRJ1/instructions/ack", json={"chapter": "01", "stage_name": "Preediting"})
    assert r.json()["gate"]["blocked"] is False
    svc.enforce_gate(_db(client), "PRJ1", "01", "Preediting", "emp1")       # no error now

    # PM changes the Preediting instruction → v2, CHANGED → emp1 must acknowledge again
    w.as_(w.pm)
    r = client.patch(f"/api/v2/instructions/{pre_id}", json={"text": "Use AMA 11, numbered"})
    assert r.json()["version"] == 2 and r.json()["flag"] == "CHANGED"
    w.as_(w.emp)
    g = client.get("/api/v2/projects/PRJ1/work-panel", params={"chapter": "01", "stage": "Preediting"}).json()["gate"]
    assert g["pending_acks"] == 1

    # export
    r = client.get("/api/v2/projects/PRJ1/instructions/export.xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"


def _db(client):
    from app import database
    return database.SessionLocal()


def test_query_flow_routes_answer_escalate_send_resolve(client, world, monkeypatch):
    w = world
    w.as_(w.emp)
    ok = client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "01", "from_stage": "Manuscript Analysis", "to_stage": "Preediting", "text": "Refs in Vancouver", "location": "Refs"})
    assert ok.status_code == 200 and ok.json()["status"] == "Open" and ok.json()["q_label"] == "Q1"
    # earlier stage is not allowed by the matrix
    bad = client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "01", "from_stage": "Language editing", "to_stage": "Art", "text": "x"})
    assert bad.status_code == 422
    # an Art chapter has no MA in its chain → MA can still only go to later stages of that chain
    art = client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "Ch 01 - Art", "from_stage": "Art", "to_stage": "Design", "text": "x"})
    assert art.status_code == 422
    q2 = client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "01", "from_stage": "Manuscript Analysis", "to_stage": "Preediting", "text": "Fig 3 missing"}).json()

    # the open queries block Preediting
    db = _db(client)
    with pytest.raises(HTTPException):
        svc.enforce_gate(db, "PRJ1", "01", "Preediting", None, check_ack=False)
    w.as_(w.emp2)
    client.post(f"/api/v2/queries/{ok.json()['id']}/respond", json={"text": "Converted"})
    r = client.post(f"/api/v2/queries/{q2['id']}/escalate", json={"text": "Author must supply"})
    assert r.json()["status"] == "WithPM" and r.json()["escalated_from"] == "Preediting"
    svc.enforce_gate(_db(client), "PRJ1", "01", "Preediting", None, check_ack=False)   # nothing open now

    # only the PM sends; email is mocked
    assert client.post("/api/v2/projects/PRJ1/queries/send", json={"ids": [q2["id"]]}).status_code == 403
    sent = []
    monkeypatch.setattr("app.domains.notifications.email_service.send_email",
                        lambda to, subj, text, html_body=None, cc_emails=None, attachments=None: sent.append((to, attachments)) or True)
    w.as_(w.pm)
    assert client.post("/api/v2/projects/PRJ1/queries/send", json={"ids": [q2["id"]]}).json()["sent"] == 1
    assert sent[0][0] == "cust@example.com" and sent[0][1][0]["filename"] == "PRJ1_queries.xlsx"
    r = client.post(f"/api/v2/queries/{q2['id']}/resolve", json={"text": "Use Fig 3 from 4e"})
    assert r.json()["status"] == "Resolved"
    r = client.post(f"/api/v2/queries/{q2['id']}/add-to-instructions", json={"form_stage": "Art"})
    ins = r.json()["instruction"]
    assert ins["source"] == "Client" and ins["status"] == "Published" and ins["flag"] == "NEW"
    assert client.post(f"/api/v2/queries/{q2['id']}/add-to-instructions", json={"form_stage": "Art"}).status_code == 409


def test_routes_matrix_any_stage_column(client, world, admin_user):
    w = world
    w.as_(admin_user)
    m = client.get("/api/v2/project-forms/routes").json()
    assert m["matrix"]["Language editing"]["PM"] is True and m["matrix"]["Language editing"]["*"] is False
    client.put("/api/v2/project-forms/routes", json={"matrix": {"Language editing": {"*": True}}})
    w.as_(w.emp)
    r = client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "01", "from_stage": "Language editing", "to_stage": "Art", "text": "Label font in Fig 2"})
    assert r.status_code == 200
    assert client.put("/api/v2/project-forms/routes", json={"matrix": {}}).status_code == 403


def test_stage_map_override(client, world, admin_user):
    world.as_(admin_user)
    r = client.put("/api/v2/project-forms/stage-map", json={"overrides": {"BEP-Art Processing": "Design"}})
    row = next(s for s in r.json()["stages"] if s["stage_name"] == "BEP-Art Processing")
    assert row["form_stage"] == "Design" and row["override"] == "Design"


def test_form_chapters_lists_uploaded_chapters_with_stage_and_routes(client, world):
    from app.domains.workflow.models import ChapterInfo
    db = _db(client)
    for ch, stage in (("2", "Preediting"), ("1", "BEP-Language Editing"), ("Ch 01 - Art", "BEP-Art Processing")):
        db.add(ChapterInfo(client="C", project="PRJ1", chapters=ch, stage_name=stage, workflow="WF"))
    db.commit()
    rows = client.get("/api/v2/projects/PRJ1/form-chapters").json()["chapters"]
    assert [r["chapter"] for r in rows] == ["01", "02", "Ch 01 - Art"]
    one = rows[0]
    assert one["label"] == "PRJ1 - CH 01" and one["form_stage"] == "Language editing"
    assert "Art" not in one["allowed_to"]["Language editing"] and "PM" in one["allowed_to"]["Language editing"]
    art = rows[2]
    assert (art["track"], art["form_stage"]) == ("art", "Art"), art
    assert art["allowed_to"]["Art"][0] == "Preediting" and "Design" not in art["allowed_to"]["Art"]   # art track skips Design


def test_pm_removes_po_rows_in_bulk(client, world):
    w = world
    assert client.post("/api/v2/projects/PRJ1/instructions/draft-from-po").json()["drafted"] >= 2
    keep = client.post("/api/v2/projects/PRJ1/instructions", json={"form_stage": "Art", "text": "Keep me", "source": "PM"}).json()["id"]
    w.as_(w.emp)
    assert client.post("/api/v2/projects/PRJ1/instructions/remove", json={"source": "PO"}).status_code == 403
    w.as_(w.pm)
    r = client.post("/api/v2/projects/PRJ1/instructions/remove", json={"source": "PO"})
    assert r.status_code == 200 and r.json()["removed"] >= 2
    left = client.get("/api/v2/projects/PRJ1/instructions").json()["instructions"]
    assert [i["id"] for i in left] == [keep]
    assert client.post("/api/v2/projects/PRJ1/instructions/remove", json={"ids": [keep]}).json()["removed"] == 1
    assert client.get("/api/v2/projects/PRJ1/instructions").json()["instructions"] == []


def test_remove_queries_pm_any_raiser_only_open(client, world):
    w = world
    w.as_(w.emp)
    mk = lambda t: client.post("/api/v2/projects/PRJ1/queries", json={
        "chapter": "01", "from_stage": "Manuscript Analysis", "to_stage": "Preediting", "text": t}).json()["id"]
    a, b, c = mk("one"), mk("two"), mk("three")
    w.as_(w.emp2)
    assert client.delete(f"/api/v2/queries/{a}").status_code == 403                 # not theirs
    client.post(f"/api/v2/queries/{b}/respond", json={"text": "done"})
    w.as_(w.emp)
    assert client.delete(f"/api/v2/queries/{a}").status_code == 200                 # own, still Open
    assert client.delete(f"/api/v2/queries/{b}").status_code == 403                 # answered: PM only
    w.as_(w.pm)
    assert client.post("/api/v2/projects/PRJ1/queries/remove", json={"ids": [b, c]}).json()["removed"] == 2
    assert client.get("/api/v2/projects/PRJ1/queries").json()["queries"] == []


def test_instruction_attachment_upload_and_download(client, world, temp_upload_root):
    iid = client.post("/api/v2/projects/PRJ1/instructions",
                      json={"form_stage": "Preediting", "text": "See attached: style.pdf", "source": "Client"}).json()["id"]
    r = client.post(f"/api/v2/instructions/{iid}/attachment", files={"file": ("1-10_Murali.pdf", b"%PDF-1.4 demo", "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["has_attachment"] and r.json()["attachment_name"] == "1-10_Murali.pdf"
    d = client.get(f"/api/v2/instructions/{iid}/attachment")
    assert d.status_code == 200 and d.content == b"%PDF-1.4 demo"
    # a JSON body (what the old client sent) is what produced the 422
    assert client.post(f"/api/v2/instructions/{iid}/attachment", json={}).status_code == 422


def test_art_and_design_queries_reach_their_chapter_records():
    nos = {"03"}                                                   # the project has "Ch 03 - Art"
    r = svc.receives
    assert r("00", "Book 00 - Art", nos)                           # LE on CH 00 → Art: the book-level art chapter
    assert r("05", "Book 00 - Art", nos)                           # no "Ch 05 - Art": the book-level one covers it
    assert not r("03", "Book 00 - Art", nos)                       # CH 03 has its own art chapter …
    assert r("03", "Ch 3 - Art", nos)                              # … which gets it
    assert r("07", "Design", nos) and not r("Design", "07", nos)   # Design queries land on the Design chapter
    assert r("Ch 03 - Art", "03", nos)                             # art → Preediting lands on manuscript CH 03
    assert not r("01", "02", nos) and not r("Ch 03 - Art", "Book 00 - Art", nos)


def test_work_panel_of_art_chapter_shows_query_raised_on_manuscript_chapter(client, world):
    from app.domains.workflow.models import ChapterInfo
    db = _db(client)
    db.add_all([ChapterInfo(client="C", project="PRJ1", chapters="00", stage_name="BEP-Language Editing", workflow="WF"),
                ChapterInfo(client="C", project="PRJ1", chapters="Book 00 - Art", stage_name="BEP-Art Processing", workflow="ART")])
    db.commit()
    q = svc.ProjectQuery(project_code="PRJ1", chapter="00", query_no=1, from_stage="Language editing", to_stage="Art",
                         text="Figure missing in chapter 10", status="Open", raised_by="pmuser")
    db.add(q); db.commit()
    panel = client.get("/api/v2/projects/PRJ1/work-panel", params={"chapter": "Book 00 - Art", "stage": "BEP-Art Processing"}).json()
    assert panel["form_stage"] == "Art"
    assert [x["text"] for x in panel["incoming"]] == ["Figure missing in chapter 10"]
    assert panel["gate"]["open_queries"] == 1
    # the manuscript chapter at LE is not blocked by it
    assert client.get("/api/v2/projects/PRJ1/work-panel", params={"chapter": "00", "stage": "BEP-Language Editing"}).json()["incoming"] == []
