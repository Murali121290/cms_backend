import io
import json
import zipfile
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.domains.auth.security import get_current_user_from_cookie
from app.processing import d2id_revisions


def test_save_revision_json_from_zip_and_backfill(tmp_path):
    revisions_dir = tmp_path / "d2id" / "revisions"
    payload = {
        "id": "rev_abc123",
        "pages": [{"width": 432, "height": 648}],
        "paragraphs": [{"id": "1420:[]:0", "regions": [{"page": 0, "x": 10, "y": 20, "width": 100, "height": 12}]}],
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("revision.json", json.dumps(payload))
        zf.writestr("book.xhtml", "<html/>")
    buf.seek(0)

    with zipfile.ZipFile(buf, "r") as zf:
        saved_id = d2id_revisions.save_revision_json_from_zip(zf, revisions_dir=revisions_dir)

    assert saved_id == "rev_abc123"
    saved_file = revisions_dir / "rev_abc123.json"
    assert saved_file.is_file()
    assert json.loads(saved_file.read_text(encoding="utf-8"))["id"] == "rev_abc123"

    # Path traversal / invalid revision ID is rejected
    assert d2id_revisions.resolve_revision_json_path("../etc/passwd", revisions_dir=revisions_dir) is None

    # Backfill from Stages/R1/revision.json
    uploads_dir = tmp_path / "uploads"
    stage_dir = uploads_dir / "Client" / "Proj" / "Ch01" / "Stages" / "R1"
    stage_dir.mkdir(parents=True)
    backfill_payload = {"id": "rev_stage1", "pages": [], "paragraphs": []}
    (stage_dir / "revision.json").write_text(json.dumps(backfill_payload), encoding="utf-8")

    resolved = d2id_revisions.resolve_revision_json_path(
        "rev_stage1", revisions_dir=revisions_dir, uploads_dir=uploads_dir
    )
    assert resolved == revisions_dir / "rev_stage1.json"
    assert resolved.is_file()


def test_save_revision_json_rejects_invalid_id(tmp_path):
    revisions_dir = tmp_path / "d2id" / "revisions"
    assert d2id_revisions.save_revision_json_bytes(b'{"id": "../bad"}', revisions_dir=revisions_dir) is None
    assert d2id_revisions.save_revision_json_bytes(b"{not-json", revisions_dir=revisions_dir) is None


def test_d2id_router_endpoints(app_env, monkeypatch, tmp_path):
    app = app_env["app"]
    revisions_dir = tmp_path / "revisions"
    revisions_dir.mkdir(parents=True)
    rev_id = "a7dac280c3894f938c1446970c755d6f"
    payload = {"id": rev_id, "pages": [{"width": 432, "height": 648}], "paragraphs": []}
    (revisions_dir / f"{rev_id}.json").write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(d2id_revisions, "DATA_DIR", tmp_path, raising=False)
    monkeypatch.setattr(d2id_revisions, "UPLOADS_DIR", tmp_path / "uploads", raising=False)
    monkeypatch.setattr(d2id_revisions, "get_d2id_revisions_dir", lambda: revisions_dir)

    client = TestClient(app)

    # Script endpoint serves JS with Shadow DOM traversal
    js_res = client.get("/d2id/pdf-xhtml-sync.js")
    assert js_res.status_code == 200
    assert "javascript" in js_res.headers["content-type"]
    assert "shadowRoot" in js_res.text
    assert "d2id-sync" in js_res.text

    # Unauthenticated request to revision map returns 401
    unauth_res = client.get(f"/d2id/revisions/{rev_id}.json")
    assert unauth_res.status_code == 401

    # Authenticated request returns the revision JSON
    app.dependency_overrides[get_current_user_from_cookie] = lambda: SimpleNamespace(id=1, username="tester")
    ok_res = client.get(f"/d2id/revisions/{rev_id}.json")
    assert ok_res.status_code == 200
    assert ok_res.json()["id"] == rev_id

    missing_res = client.get("/d2id/revisions/nonexistent_rev.json")
    assert missing_res.status_code == 404
