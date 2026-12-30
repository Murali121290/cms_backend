"""MA page Step ③ Queries: required tick-or-query before Complete, queries in the MA mail, later ones mailed short."""
from app.domains.projects.models import Project
from app.domains.project_forms.models import ProjectQuery
from app.services import ma_queries
from tests.test_ma_first import _login_as, _setup_world
from tests.test_ma_inputs_preview import _bootstrap, _row


def _ready(client, db_session, monkeypatch):
    users, lww_client = _setup_world(db_session)
    from app.domains.notifications import email_service
    sent = []
    monkeypatch.setattr(email_service, "send_email", lambda **kw: sent.append(kw))
    _login_as(client, users["pm_u"])
    pid = _bootstrap(client, lww_client)
    _login_as(client, users["ashok"])
    base = f"/api/v2/projects/{pid}/inputs"
    assert client.post(f"{base}/step", json={"step": "prepare"}).status_code == 200
    parts = {"AI Risk Manuscript.docx": "Complete Book", "Ibrahim _ BCC_Final.docx": "BCC", "KEYWORDS.docx": "Keyword"}
    rows = [_row(r, part=parts[r["filename"]], nn="") for r in client.get(base).json()["files"]]
    assert client.post(f"{base}/create-chapters", json={"rows": rows}).status_code == 200
    sent.clear()
    return pid, base, sent


def test_complete_needs_a_query_or_the_no_queries_tick(client, db_session, monkeypatch):
    pid, base, sent = _ready(client, db_session, monkeypatch)
    r = client.post(f"{base}/complete")
    assert r.status_code == 409 and "No queries" in r.text
    assert client.post(f"{base}/complete", json={"no_queries": True}).status_code == 200


def test_queries_go_with_the_ma_mail_then_new_ones_go_short(client, db_session, monkeypatch):
    pid, base, sent = _ready(client, db_session, monkeypatch)
    info = client.get(f"{base}/ma-queries").json()
    key = info["from_stage"]
    ch = info["chapters"][0]
    to_keys = [t["key"] for t in ch["to"]]
    assert "PM" in to_keys
    assert "Missing figure" in info["categories"]
    team = next((k for k in to_keys if k != "PM"), None)
    assert team, to_keys

    code = info["project_code"]
    def raise_q(to, text):
        r = client.post(f"/api/v2/projects/{code}/queries",
                        json={"chapter": ch["chapter"], "from_stage": key, "to_stage": to, "text": text,
                              "category": "Missing figure", "location": "Fig 3.2"})
        assert r.status_code == 200, r.text
        return r.json()

    q1 = raise_q("PM", "Figure 3.2 is cited but not supplied.")
    assert q1["status"] == "WithPM"
    if team:
        q2 = raise_q(team, "References mix styles.")
        assert q2["status"] == "Open"

    assert client.post(f"{base}/complete").status_code == 200      # a query counts as checked
    mail = next(m for m in sent if "Manuscript Analysis" in m["subject"])
    assert "Queries for the customer (1)" in mail["html_body"] and "Figure 3.2 is cited" in mail["html_body"]
    assert "1 query for the customer" in mail["subject"]
    if team:
        assert "Notes passed to later teams (1)" in mail["html_body"]
    listed = client.get(f"{base}/ma-queries").json()["queries"]
    assert listed and all(q["mailed"] for q in listed)

    # After MA is complete: nothing new → 409; a new query → short mail to the PM, then marked.
    assert client.post(f"{base}/ma-queries/send").status_code == 409
    raise_q("PM", "Keywords file is empty.")
    sent.clear()
    r = client.post(f"{base}/ma-queries/send")
    assert r.status_code == 200, r.text
    assert r.json()["sent"] == 1
    assert sent and "1 new query from Manuscript Analysis" in sent[0]["subject"]
    assert "Keywords file is empty." in sent[0]["html_body"]
    assert client.post(f"{base}/ma-queries/send").status_code == 409


def test_no_queries_mail_says_so(client, db_session, monkeypatch):
    pid, base, sent = _ready(client, db_session, monkeypatch)
    assert client.post(f"{base}/complete", json={"no_queries": True}).status_code == 200
    mail = next(m for m in sent if "Manuscript Analysis" in m["subject"])
    assert "MA found no queries." in mail["html_body"]
