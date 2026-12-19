"""Stage clients (Stage Management)."""
from tests.test_samples_stage_edits import as_user, world  # noqa: F401  (fixtures)


def test_stage_clients_are_validated(world, as_user):
    c = as_user(world["admin"])
    # (create on SQLite trips over the Postgres array columns; validation runs before the insert)
    assert c.post("/api/v1/stages", json={"stage_name": "X-1", "clients": ["NOPE"]}).status_code == 422
    r = c.put("/api/v1/stages/Fact Check", json={"clients": ["spc", "SPC"]})
    assert r.status_code == 200, r.text
    assert r.json()["clients"] == ["SPC"]
    assert c.put("/api/v1/stages/Fact Check", json={"clients": ["NOPE"]}).status_code == 422
    r = c.put("/api/v1/stages/Fact Check", json={"clients": []})
    assert r.status_code == 200 and r.json()["clients"] == []
