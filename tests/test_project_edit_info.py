"""Project information: author in its own column; PM / Hybrid PM of the project, an Estimation Manager or an
Admin edit everything except project code and client; each save goes into a change history."""
from __future__ import annotations

import json

from app import models
from app.domains.projects.models import Project
from app.services import file_naming

from tests.test_ma_first import _login_as, _setup_world
from tests.test_project_intake import _create, _est_users, _mails


def _user(db, uname, role, level):
    u = models.User(username=uname, email=f"{uname}@example.com", password_hash="x", role=role,
                    access_level=level, active_status=True, first_name=uname.title())
    db.add(u)
    db.commit()
    return u


def test_author_column_set_on_create_and_used_for_file_names(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    _login_as(client, users["pm_u"])
    res = _create(client, lww, "AUTH_01", inputs_later="true",
                  extracted_po_data=json.dumps({"author_name": "Sharon Jensen"}))
    assert res.status_code == 200, res.text
    pid = res.json()["project"]["id"]

    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert proj.author_name == "Sharon Jensen"
    assert proj.file_details["author_name"] == "Sharon Jensen"   # kept for older readers
    assert client.get(f"/api/v2/projects/{pid}").json()["project"]["author_name"] == "Sharon Jensen"

    # The PM changes the author → column + file_details + new file names follow.
    r = client.put(f"/api/v2/projects/{pid}", json={"author_name": "Ali Hashemi"})
    assert r.status_code == 200, r.text
    assert r.json()["author_name"] == "Ali Hashemi"
    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert proj.author_name == "Ali Hashemi" and proj.file_details["author_name"] == "Ali Hashemi"
    assert file_naming._project_token_values(proj, {})["author_last"] == "Hashemi"


def test_who_can_edit_project_information(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    est = _est_users(db_session)
    _mails(monkeypatch)
    hpm = _user(db_session, "hpm_u", "Project Manager", "Manager")
    other_pm = _user(db_session, "pm_other", "Project Manager", "Manager")

    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "EDIT_01", inputs_later="true", hybrid_project_manager="hpm_u").json()["project"]["id"]
    db_session.expire_all()
    proj = db_session.get(Project, pid)
    proj.hybrid_project_manager = "hpm_u"
    db_session.commit()

    def put(user, body):
        _login_as(client, user)
        return client.put(f"/api/v2/projects/{pid}", json=body)

    # The project's PM: title, author, category, pages, sample chapter …
    r = put(users["pm_u"], {"project_title": "Clinical Handbook 2e", "author_name": "Jensen", "category": "Book",
                            "manuscript_pages": 420, "sample_chapter": "Chapter 3", "division_code": "LWW001"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["can_edit_info"] is True and body["author_name"] == "Jensen"
    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert proj.project_title == "Clinical Handbook 2e" and proj.category == "Book"
    assert proj.manuscript_pages == 420 and proj.file_details["sample_chapter"] == "Chapter 3"
    hist = proj.file_details["info_history"]
    assert len(hist) == 1 and hist[0]["by"] == "pm_u"
    ch = hist[0]["changes"]
    assert ch["project_title"] == ["Clinical Handbook", "Clinical Handbook 2e"]
    assert ch["author_name"][1] == "Jensen" and ch["manuscript_pages"][1] == 420
    assert "division_code" not in ch   # unchanged → not recorded

    # Hybrid PM, Estimation Manager (any time, also after hand-off) and Admin: allowed.
    assert put(hpm, {"edition": "2nd"}).status_code == 200
    assert put(users["pm_u"], {}).status_code == 200
    _login_as(client, users["pm_u"])
    assert client.post(f"/api/v2/projects/{pid}/inputs/send", data={"path": r"\\nas\in\x"}).status_code == 200
    assert put(est["megha"], {"color": "4-color"}).status_code == 200
    assert put(users["admin_u"], {"trim_size": "8.5 x 11"}).status_code == 200

    # Not allowed: a PM of another project, a team lead, an employee, an Estimation Operator.
    for u in (other_pm, users["ashok"], users["emp_other"], est["ravi_est"]):
        r = put(u, {"project_title": "Hijacked"})
        assert r.status_code == 403, (u.username, r.text)
    db_session.expire_all()
    proj = db_session.get(Project, pid)
    assert proj.project_title == "Clinical Handbook 2e"
    assert [h["by"] for h in proj.file_details["info_history"]] == ["pm_u", "hpm_u", "megha", "admin_u"]

    # Their own detail view says they can't edit; the PM's says they can.
    _login_as(client, other_pm)
    assert client.get(f"/api/v2/projects/{pid}").json()["project"].get("can_edit_info") in (False, None)
    _login_as(client, users["pm_u"])
    assert client.get(f"/api/v2/projects/{pid}").json()["project"]["can_edit_info"] is True


def test_project_code_and_client_are_locked(client, db_session, monkeypatch):
    users, lww = _setup_world(db_session)
    _mails(monkeypatch)
    _login_as(client, users["pm_u"])
    pid = _create(client, lww, "LOCK_01", inputs_later="true").json()["project"]["id"]

    # project_code isn't part of the update body: ignored.
    assert client.put(f"/api/v2/projects/{pid}", json={"project_code": "NEW_CODE", "edition": "3rd"}).status_code == 200
    db_session.expire_all()
    assert db_session.get(Project, pid).project_code == "LOCK_01"

    from app.domains.clients.models import Client
    other = Client(category_type="organization", contact_type="Customer", company="Other Co", division="OTH",
                   email="prod@other.example.com")
    db_session.add(other)
    db_session.commit()
    r = client.put(f"/api/v2/projects/{pid}", json={"client_id": other.id})
    assert r.status_code == 409
    assert client.put(f"/api/v2/projects/{pid}", json={"client_id": lww.id}).status_code == 200   # same client: fine
    assert client.put(f"/api/v2/projects/{pid}", json={"project_title": "   "}).status_code == 422
