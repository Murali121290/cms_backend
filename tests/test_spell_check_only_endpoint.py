"""HTTP tests for POST /api/v2/files/{file_id}/language-edit/spell-check-only.

This endpoint powers the Language Review close dialog's **Review
Findings** button. Contract:

  * Runs ONLY the pyspellchecker + Merriam-Webster typo pass — rule
    engine, term matcher, abbreviation state, basic-grammar state are
    all skipped.
  * Returns the same response envelope as ``/analyze`` so the frontend
    reuses its findings-fetch path, but ``rule_findings`` and
    ``term_matches`` are always zero.
  * Caches on ``(file_id, content_hash, spell_only_rules_hash)`` so a
    repeat call returns the same ``job_id`` with ``cached: true``.
  * The rules_hash is distinct from the full-analyze rules_hash so
    the two pools never collide.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture()
def admin_authed_client(auth_cookie_client, admin_user):
    return auth_cookie_client(admin_user)


# ─── Guard rails ─────────────────────────────────────────────────────

def test_requires_auth(client_factory, file_record_factory):
    rec, _ = file_record_factory(filename="x.docx")
    anon = client_factory()
    resp = anon.post(f"/api/v2/files/{rec.id}/language-edit/spell-check-only")
    assert resp.status_code == 401


def test_404_for_missing_file(admin_authed_client):
    resp = admin_authed_client.post(
        "/api/v2/files/999999/language-edit/spell-check-only"
    )
    assert resp.status_code == 404


def test_rejects_non_docx_file(admin_authed_client, file_record_factory):
    rec, _ = file_record_factory(filename="manuscript.pdf")
    resp = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    )
    assert resp.status_code == 400


# ─── Contract ────────────────────────────────────────────────────────

def test_happy_path_returns_only_typo_findings(
    admin_authed_client, file_record_factory,
):
    """One real DOCX, one real typo. Response must carry
    ``typo_matches`` ≥ 1, ``rule_findings == 0``, ``term_matches == 0``.
    The persisted job's findings table must contain only typo-category
    rows."""
    rec, _ = file_record_factory(
        filename="typo_chapter.docx",
        paragraphs=["The quick brown fox jumpd over the lazy dog."],
    )
    resp = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["rule_findings"] == 0
    assert body["term_matches"] == 0
    assert body["typo_matches"] >= 1, body
    assert body["total_findings"] == body["typo_matches"]
    assert body["term_lists_applied"] == []
    assert body["file_name"] == "typo_chapter.docx"

    # Hit the findings endpoint and confirm EVERY row is a typo.
    findings_resp = admin_authed_client.get(
        f"/api/v2/language-edit/jobs/{body['job_id']}/findings"
    )
    assert findings_resp.status_code == 200
    rows = findings_resp.json()["findings"]
    assert len(rows) == body["typo_matches"]
    assert all(r["category"] == "typo" for r in rows)


def test_second_call_hits_cache(admin_authed_client, file_record_factory):
    """Repeat call for the same file returns the same ``job_id`` and
    ``cached: true`` — no new DB row."""
    rec, _ = file_record_factory(
        filename="cache_test.docx",
        paragraphs=["pneumonia is a condition."],
    )
    first = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    ).json()
    second = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    ).json()
    assert first["job_id"] == second["job_id"]
    assert second["cached"] is True
    assert first["cached"] is False


def test_rules_hash_distinct_from_full_analyze(
    admin_authed_client, file_record_factory,
):
    """The spell-only cache must not shadow the full-analyze cache.
    Different rules_hash → different job_id, both coexist in the DB."""
    from app.domains.processing.language_edit_models import LanguageEditJob

    rec, _ = file_record_factory(
        filename="distinct.docx",
        paragraphs=["The patient was given paracetomol for pain."],  # misspelled 'paracetamol'
    )
    spell_body = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    ).json()
    full_body = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/analyze"
    ).json()

    assert spell_body["job_id"] != full_body["job_id"]
    # Spell-only never emits rule or term findings even if the full
    # engine does on the same document.
    assert spell_body["rule_findings"] == 0
    assert spell_body["term_matches"] == 0
    # Both rows must be visible in the DB simultaneously.
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        both = (
            db.query(LanguageEditJob)
            .filter(LanguageEditJob.file_id == rec.id)
            .all()
        )
        job_ids = {j.job_id for j in both}
        assert spell_body["job_id"] in job_ids
        assert full_body["job_id"] in job_ids
        # The two rows must carry DIFFERENT rules_hash values — that is
        # what keeps the caches independent.
        rules_hashes = {j.rules_hash for j in both}
        assert len(rules_hashes) == 2
    finally:
        db.close()


def test_clean_text_returns_zero_typos(admin_authed_client, file_record_factory):
    """A clean paragraph produces zero typo findings — the endpoint
    still returns 200 with ``typo_matches == 0`` so the UI can show
    the Review-Findings panel in its "no issues" state."""
    rec, _ = file_record_factory(
        filename="clean.docx",
        paragraphs=["The cat sat on the mat."],
    )
    body = admin_authed_client.post(
        f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
    ).json()
    assert body["typo_matches"] == 0
    assert body["rule_findings"] == 0
    assert body["term_matches"] == 0
    assert body["total_findings"] == 0


def test_endpoint_calls_spell_check_paragraph_once_per_body_paragraph(
    admin_authed_client, file_record_factory,
):
    """The spell-check-only loop must call
    ``spell_check.spell_check_paragraph`` exactly once per non-excluded
    body paragraph — no accidental double-pass, no accidental skip of
    paragraphs that aren't headings / tables / references.

    The doc-wide dedupe inside ``spell_check_paragraph`` itself is
    covered by ``tests/test_spell_check_mw_integration.py`` and is not
    re-asserted here; this test pins only the endpoint's loop body."""
    rec, _ = file_record_factory(
        filename="loop_pass.docx",
        paragraphs=[
            "The first paragraph is plain text.",
            "The second paragraph is also plain text.",
            "The third paragraph closes it out.",
        ],
    )

    call_count = {"n": 0}
    from app.processing.language_editing import spell_check as _sc

    original = _sc.spell_check_paragraph

    def _counting_wrapper(text, sc, *, doc_cache=None, **kwargs):
        call_count["n"] += 1
        return original(text, sc, doc_cache=doc_cache, **kwargs)

    with patch.object(_sc, "spell_check_paragraph", side_effect=_counting_wrapper):
        resp = admin_authed_client.post(
            f"/api/v2/files/{rec.id}/language-edit/spell-check-only"
        )
    assert resp.status_code == 200
    assert call_count["n"] == 3
