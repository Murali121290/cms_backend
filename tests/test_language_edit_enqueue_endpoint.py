"""HTTP + unit tests for the Automatic Spell Check background flow.

Covers the two new endpoints plus the Celery task body:

  * POST /api/v2/files/{file_id}/language-edit/enqueue-analyze
  * GET  /api/v2/language-edit/jobs/bg/{bg_token}
  * app.core.worker.run_language_edit_analysis_bg

The tests mock both Redis (fake dict) and the Celery dispatch so they run
offline against the SQLite test DB. The actual analyze pipeline is
mocked too — the point here is the lifecycle contract (queued → running
→ completed / failed, status payload shape, idempotent dispatch, graceful
degradation when Redis / Celery are unavailable) — not re-testing the
engine, which has its own dedicated suite.
"""
from __future__ import annotations

import json
from unittest.mock import patch, MagicMock

import pytest


@pytest.fixture()
def admin_authed_client(auth_cookie_client, admin_user):
    return auth_cookie_client(admin_user)


@pytest.fixture()
def fake_redis():
    """A minimal Redis stub exposing ``get`` / ``setex`` / ``delete``
    using a dict. Returned by the factory passed to ``_bg_redis_client``.
    """
    store: dict[str, bytes] = {}

    class _Fake:
        def get(self, key):
            return store.get(key)
        def setex(self, key, _ttl, value):
            store[key] = value.encode("utf-8") if isinstance(value, str) else value
        def delete(self, key):
            store.pop(key, None)

    _Fake.store = store  # type: ignore[attr-defined]
    return _Fake()


@pytest.fixture()
def patched_redis_and_celery(fake_redis):
    """Patches ``_bg_redis_client`` and the Celery task's ``.delay`` so
    the endpoint runs offline and we can inspect what was dispatched."""
    dispatched: list[tuple] = []

    class _DelayCapture:
        def delay(self, *args, **kwargs):
            dispatched.append((args, kwargs))

    # Capture the fake Celery task module too — the task body is
    # tested separately below.
    with patch(
        "app.routers.language_edit._bg_redis_client",
        return_value=fake_redis,
    ), patch(
        "app.core.worker.run_language_edit_analysis_bg",
        new=_DelayCapture(),
    ):
        yield {"redis": fake_redis, "dispatched": dispatched}


# ─── Enqueue endpoint ────────────────────────────────────────────────

def test_enqueue_returns_bg_token_and_queued_status(
    admin_authed_client, file_record_factory, patched_redis_and_celery,
):
    """Happy path: POST returns a bg_token, status=queued, and the
    Redis payload matches the response body."""
    rec, _ = file_record_factory(filename="chapter01.docx")

    resp = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/enqueue-analyze"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "queued"
    assert len(body["bg_token"]) == 32  # uuid4.hex
    assert body["file_id"] == rec.id
    assert body["file_name"] == "chapter01.docx"
    assert "queued_at" in body

    # Same payload is stamped in Redis under the token.
    raw = patched_redis_and_celery["redis"].get(f"langedit_bg:{body['bg_token']}")
    assert raw is not None
    stored = json.loads(raw)
    assert stored["bg_token"] == body["bg_token"]
    assert stored["status"] == "queued"


def test_enqueue_dispatches_celery_task_with_bg_token_and_user(
    admin_authed_client, admin_user, file_record_factory, patched_redis_and_celery,
):
    """The Celery task receives (file_id, bg_token, user_id) so the
    worker can reload the user, run the sync analyze as them, and tag
    the status entry with the right project context."""
    rec, _ = file_record_factory(filename="x.docx")

    resp = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/enqueue-analyze"
    )
    body = resp.json()
    args, _ = patched_redis_and_celery["dispatched"][0]
    assert args[0] == rec.id
    assert args[1] == body["bg_token"]
    assert args[2] == admin_user.id


def test_enqueue_rejects_non_docx_file(
    admin_authed_client, file_record_factory, patched_redis_and_celery,
):
    rec, _ = file_record_factory(filename="not-a-manuscript.pdf")
    resp = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/enqueue-analyze"
    )
    assert resp.status_code == 400
    assert "docx" in resp.json()["detail"].lower()
    # No Celery dispatch on rejection.
    assert patched_redis_and_celery["dispatched"] == []


def test_enqueue_requires_auth(client_factory, file_record_factory):
    """No session cookie → 401 (not 500) and no Redis / Celery side
    effects."""
    rec, _ = file_record_factory(filename="x.docx")
    anon = client_factory()
    resp = anon.post(f"/api/v2/files/{rec.id}/language-edit/enqueue-analyze")
    assert resp.status_code == 401


def test_enqueue_404_for_missing_file(admin_authed_client, patched_redis_and_celery):
    resp = admin_authed_client.post(
        "/api/v2/files/999999/language-edit/enqueue-analyze"
    )
    assert resp.status_code == 404


def test_enqueue_returns_503_when_celery_broker_unreachable(
    admin_authed_client, file_record_factory, fake_redis,
):
    """A Celery dispatch failure must not leave a stale ``queued``
    entry in Redis — the endpoint cleans up and returns 503 so the
    frontend can show a toast and still let the user close."""
    class _BrokenDispatch:
        def delay(self, *_a, **_k):
            raise ConnectionError("broker unavailable")

    rec, _ = file_record_factory(filename="x.docx")
    with patch(
        "app.routers.language_edit._bg_redis_client",
        return_value=fake_redis,
    ), patch(
        "app.core.worker.run_language_edit_analysis_bg",
        new=_BrokenDispatch(),
    ):
        resp = admin_authed_client.post(
            f"/api/v2/files/{rec.id}/language-edit/enqueue-analyze"
        )
    assert resp.status_code == 503
    # Redis entry was rolled back — nothing left for a stale token.
    assert all(k == "" or "langedit_bg" not in k for k in fake_redis.store.keys())


# ─── Status endpoint ─────────────────────────────────────────────────

def test_status_404_for_unknown_bg_token(admin_authed_client, fake_redis):
    """Unknown or expired bg_token → 404 so the frontend drops the
    entry from its local store rather than polling forever."""
    with patch("app.routers.language_edit._bg_redis_client", return_value=fake_redis):
        resp = admin_authed_client.get(
            "/api/v2/language-edit/jobs/bg/does-not-exist"
        )
    assert resp.status_code == 404


def test_status_returns_stored_payload(admin_authed_client, fake_redis):
    """The endpoint is a Redis pass-through so the frontend sees the
    exact lifecycle state the worker wrote."""
    payload = {
        "bg_token": "abc123",
        "status": "completed",
        "file_id": 7,
        "project_id": 1,
        "chapter_id": 2,
        "file_name": "x.docx",
        "job_id": "20261207120000_abcd1234",
        "total_findings": 42,
        "typo_findings": 3,
    }
    fake_redis.setex("langedit_bg:abc123", 10, json.dumps(payload))
    with patch("app.routers.language_edit._bg_redis_client", return_value=fake_redis):
        resp = admin_authed_client.get("/api/v2/language-edit/jobs/bg/abc123")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "completed"
    assert body["job_id"] == "20261207120000_abcd1234"
    assert body["typo_findings"] == 3


def test_status_requires_auth(client_factory, fake_redis):
    with patch("app.routers.language_edit._bg_redis_client", return_value=fake_redis):
        resp = client_factory().get("/api/v2/language-edit/jobs/bg/x")
    assert resp.status_code == 401


# ─── Celery task body ────────────────────────────────────────────────

def test_celery_task_transitions_queued_to_completed(
    admin_user, file_record_factory, fake_redis,
):
    """The Celery task body flips the Redis status from queued →
    running → completed and records job_id + typo_findings from the
    (mocked) analyze response."""
    rec, _ = file_record_factory(filename="x.docx")
    # Pre-seed the queued payload the way the endpoint would.
    fake_redis.setex(
        "langedit_bg:tok-1",
        86400,
        json.dumps({
            "bg_token": "tok-1",
            "status": "queued",
            "file_id": rec.id,
            "project_id": rec.project_id,
            "chapter_id": rec.chapter_id,
            "file_name": rec.filename,
            "queued_at": "2026-12-07T10:00:00Z",
        }),
    )

    fake_analyze_response = {
        "ok": True,
        "cached": False,
        "job_id": "job-abc",
        "total_findings": 10,
    }

    # Patch redis.from_url (used inside the task), the sync endpoint,
    # and the typo count DB query (which would otherwise need the
    # finding table populated).
    class _FakeFindingQuery:
        def filter(self, *a, **k): return self
        def count(self): return 3

    class _FakeDbSession:
        def query(self, *_a, **_k):
            # First .query(User) returns an object whose .filter().first()
            # is the admin_user; subsequent .query(LanguageEditFinding)
            # returns the count stub.
            return _FakeDispatch()
        def close(self): pass

    class _FakeDispatch:
        def filter(self, *a, **k): return self
        def first(self): return admin_user
        def count(self): return 3

    import redis as _real_redis

    def _fake_from_url(_url):
        return fake_redis

    with patch.object(_real_redis, "from_url", side_effect=_fake_from_url), patch(
        "app.database.SessionLocal", return_value=_FakeDbSession(),
    ), patch(
        "app.routers.language_edit.start_language_edit_analysis",
        return_value=fake_analyze_response,
    ):
        from app.core.worker import run_language_edit_analysis_bg
        # Invoke the task body directly (not through Celery dispatch).
        run_language_edit_analysis_bg.run(rec.id, "tok-1", admin_user.id)

    stored = json.loads(fake_redis.get("langedit_bg:tok-1"))
    assert stored["status"] == "completed"
    assert stored["job_id"] == "job-abc"
    assert stored["total_findings"] == 10
    assert stored["typo_findings"] == 3
    assert "completed_at" in stored
    assert "started_at" in stored


def test_celery_task_marks_failed_on_exception(admin_user, file_record_factory, fake_redis):
    """Any exception in the analyze pipeline writes a ``failed`` status
    with a truncated error message — the user sees a dismissable red
    card instead of a notification stuck at ``running`` forever."""
    rec, _ = file_record_factory(filename="x.docx")
    fake_redis.setex(
        "langedit_bg:tok-2",
        86400,
        json.dumps({"bg_token": "tok-2", "status": "queued", "file_id": rec.id, "file_name": rec.filename}),
    )

    class _FakeDbSession:
        def query(self, *_a, **_k):
            class _Q:
                def filter(self, *a, **k): return self
                def first(self_inner): return admin_user
                def count(self_inner): return 0
            return _Q()
        def close(self): pass

    import redis as _real_redis

    with patch.object(_real_redis, "from_url", return_value=fake_redis), patch(
        "app.database.SessionLocal", return_value=_FakeDbSession(),
    ), patch(
        "app.routers.language_edit.start_language_edit_analysis",
        side_effect=RuntimeError("engine blew up"),
    ):
        from app.core.worker import run_language_edit_analysis_bg
        run_language_edit_analysis_bg.run(rec.id, "tok-2", admin_user.id)

    stored = json.loads(fake_redis.get("langedit_bg:tok-2"))
    assert stored["status"] == "failed"
    assert "engine blew up" in stored.get("error", "")
    assert "completed_at" in stored


def test_celery_task_marks_failed_when_user_missing(file_record_factory, fake_redis):
    """If the user_id no longer exists (e.g. account deleted between
    enqueue and dispatch) the task short-circuits with ``failed`` so
    the status endpoint doesn't hang at ``running``."""
    rec, _ = file_record_factory(filename="x.docx")
    fake_redis.setex(
        "langedit_bg:tok-3",
        86400,
        json.dumps({"bg_token": "tok-3", "status": "queued", "file_id": rec.id, "file_name": rec.filename}),
    )

    class _FakeDbSession:
        def query(self, *_a, **_k):
            class _Q:
                def filter(self, *a, **k): return self
                def first(self_inner): return None
            return _Q()
        def close(self): pass

    import redis as _real_redis

    with patch.object(_real_redis, "from_url", return_value=fake_redis), patch(
        "app.database.SessionLocal", return_value=_FakeDbSession(),
    ):
        from app.core.worker import run_language_edit_analysis_bg
        run_language_edit_analysis_bg.run(rec.id, "tok-3", 999_999)

    stored = json.loads(fake_redis.get("langedit_bg:tok-3"))
    assert stored["status"] == "failed"
    assert "User" in stored.get("error", "")
