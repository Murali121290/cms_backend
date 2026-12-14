"""Legacy reports (Schedules Report, Project Info & Timeline) ask for all_data=true: every signed-in user gets every
client's rows. Without the flag the endpoints keep their usual per-user scoping."""
from tests.test_reports_ops import as_user, ops  # noqa: F401  (fixtures)


def _projects(client, **params):
    r = client.get("/api/v2/projects", params={"limit": 1000, **params})
    assert r.status_code == 200, r.text
    return {p["code"] if "code" in p else p["project_code"] for p in r.json()["projects"]}


def test_stage_details_all_data_ignores_client_access(ops, as_user):  # noqa: F811
    c = as_user(ops["oup_only"])
    scoped = {r["project"] for r in c.get("/api/v1/stage-details", params={"limit": 100000}).json()}
    assert scoped == {"PB"}
    every = {r["project"] for r in c.get("/api/v1/stage-details", params={"limit": 100000, "all_data": True}).json()}
    assert every == {"PA", "PB"}  # deleted PX stays out
    none = as_user(ops["no_access"])
    assert none.get("/api/v1/stage-details", params={"limit": 100000}).json() == []
    assert {r["project"] for r in none.get("/api/v1/stage-details", params={"limit": 100000, "all_data": True}).json()} == {"PA", "PB"}


def test_projects_and_chapters_all_data(ops, as_user):  # noqa: F811
    c = as_user(ops["oup_only"])
    assert _projects(c, all_data=True) == {"PA", "PB"}
    assert "PA" not in _projects(c)
    chs = c.get("/api/v2/chapters/", params={"all_data": True}).json()
    # every chapter of every client, including PA chapters nobody on OUP works on
    assert {("PA", "Ch01"), ("PA", "Ch03"), ("PB", "Ch01"), ("PB", "Ch02")} <= {(x["project"], x["chapters"]) for x in chs}
