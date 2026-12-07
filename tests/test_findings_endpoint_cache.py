"""Regression tests for the ``GET /language-edit/jobs/{job_id}/findings``
document-context cache (``_JobDocContext`` + ``_get_doc_context`` +
``_job_doc_context``).

QA report: Language Editor took >10 minutes to load a Jensen chapter.
Profile:

    read_paragraphs:       0.58s   fast
    classify_paragraphs:   0.43s   fast
    build_document_state: 96.95s   bottleneck (627 abbrs × 271 paragraphs)
    3 helpers sequential: 356.99s  <- what GET /findings did PER request

Each of ``_build_first_definition_map``, ``_build_ab03_pair_map``, and
``_build_para_index_translator_for_job`` re-read the DOCX and re-ran
``build_document_state`` from scratch, tripling the cost on every call.

Fix: one shared ``_JobDocContext`` built once per DOCX revision,
stored in a bounded LRU keyed by ``(path, mtime, size)``. All three
helpers now delegate through ``_job_doc_context`` so the read + parse
runs ONCE per revision and all subsequent calls hit the cache. The
``build_document_state`` call is further deferred inside
``_JobDocContext.abbr_state()`` — the translator-only path doesn't
pay for it.

These tests pin the cache contract so a future refactor that drops
delegation (and re-introduces the ~5-minute cold GET) fails loudly.
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _reset_cache():
    """Each test starts with a clean cache so hit / miss counts are
    deterministic. Reset on teardown too."""
    from app.routers.language_edit import _DOC_CTX_CACHE
    _DOC_CTX_CACHE.clear()
    yield
    _DOC_CTX_CACHE.clear()


def test_doc_context_builds_expected_shape(tmp_path):
    """The context dataclass must expose the three fields downstream
    callers depend on — paragraphs, para_roles, idx_translator — plus
    the lazy ``abbr_state()`` method."""
    from app.routers.language_edit import _JobDocContext, _get_doc_context

    fake_doc = MagicMock()
    fake_doc.paragraphs = []
    fake_doc.element.body.iter.return_value = iter([])
    fake_paras = [(0, "First."), (1, "Second.")]

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        return_value=(fake_doc, fake_paras),
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={0: {"role": "body"}, 1: {"role": "body"}},
    ):
        path = str(tmp_path / "fake.docx")
        tmp_path.joinpath("fake.docx").write_text("")
        ctx = _get_doc_context(path)

    assert isinstance(ctx, _JobDocContext)
    assert ctx.paragraphs == fake_paras
    assert ctx.para_roles == {0: {"role": "body"}, 1: {"role": "body"}}
    assert hasattr(ctx, "idx_translator")
    assert callable(getattr(ctx, "abbr_state"))


def test_repeat_call_hits_cache(tmp_path):
    """The SAME ``(path, mtime, size)`` key must return the exact
    cached instance and NOT re-run read_paragraphs. Guards against a
    future refactor that forgets to look up the cache before building.
    """
    from app.routers.language_edit import _get_doc_context

    read_count = {"n": 0}

    def _fake_read(path):
        read_count["n"] += 1
        d = MagicMock()
        d.paragraphs = []
        d.element.body.iter.return_value = iter([])
        return d, []

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        side_effect=_fake_read,
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={},
    ):
        path = str(tmp_path / "doc.docx")
        tmp_path.joinpath("doc.docx").write_text("")
        ctx1 = _get_doc_context(path)
        ctx2 = _get_doc_context(path)
        ctx3 = _get_doc_context(path)

    assert ctx1 is ctx2 is ctx3, (
        "cache must return the same instance on identical key"
    )
    assert read_count["n"] == 1, (
        f"read_paragraphs should run exactly once; ran {read_count['n']} times"
    )


def test_cache_invalidates_on_mtime_change(tmp_path):
    """Modifying the file (mtime bumps) must cause a fresh context —
    no stale state after a user saves edits to the DOCX."""
    from app.routers.language_edit import _get_doc_context

    read_count = {"n": 0}

    def _fake_read(path):
        read_count["n"] += 1
        d = MagicMock()
        d.paragraphs = []
        d.element.body.iter.return_value = iter([])
        return d, [(0, f"v{read_count['n']}")]

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        side_effect=_fake_read,
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={},
    ):
        p = tmp_path / "doc.docx"
        p.write_text("x")
        _get_doc_context(str(p))
        # Simulate a save that bumps mtime by writing again.
        import time; time.sleep(0.02)
        p.write_text("y")
        os.utime(str(p), None)  # ensure mtime changes
        _get_doc_context(str(p))

    assert read_count["n"] == 2, (
        f"cache must miss on mtime change; read_paragraphs ran {read_count['n']}"
    )


def test_abbr_state_is_lazy(tmp_path):
    """``abbr_state()`` must build on first access and reuse the
    result on subsequent calls — critical for the translator-only
    path (first_def / ab03 / para-index) to share state cheaply."""
    from app.routers.language_edit import _get_doc_context

    build_count = {"n": 0}

    def _fake_state(*a, **kw):
        build_count["n"] += 1
        return {"OK": object()}

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        return_value=(MagicMock(paragraphs=[], element=MagicMock()), []),
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={},
    ), patch(
        "app.routers.language_edit.abbreviations.build_document_state",
        side_effect=_fake_state,
    ):
        p = tmp_path / "doc.docx"
        p.write_text("")
        ctx = _get_doc_context(str(p))
        assert build_count["n"] == 0, "state build must NOT run at context creation"
        s1 = ctx.abbr_state()
        s2 = ctx.abbr_state()
        s3 = ctx.abbr_state()

    assert s1 is s2 is s3
    assert build_count["n"] == 1, (
        f"abbr_state must cache the result; ran build {build_count['n']} times"
    )


# ---------------------------------------------------------------------------
# Call-site audit — the 3 expensive helpers MUST route through
# ``_job_doc_context``. A refactor that bypasses it would re-introduce
# the ~5-minute cold GET.
# ---------------------------------------------------------------------------


def test_every_helper_routes_through_shared_context():
    """Source-level audit — the three helpers must delegate through
    ``_job_doc_context`` so the LRU is populated uniformly."""
    import re
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()

    helpers = [
        "_build_first_definition_map",
        "_build_ab03_pair_map",
        "_build_para_index_translator_for_job",
    ]
    for name in helpers:
        match = re.search(
            rf"def {name}\([^)]*\)[^:]*:(.*?)(?=\ndef |\Z)",
            src,
            re.DOTALL,
        )
        assert match is not None, f"could not locate {name} definition"
        body = match.group(1)
        assert "_job_doc_context" in body, (
            f"{name} must delegate to _job_doc_context to share the cached "
            f"DOCX parse; otherwise it re-runs the ~97-second "
            f"build_document_state and the Language Review page takes "
            f">10 min to load"
        )


def test_every_helper_does_not_call_build_document_state_directly():
    """Audit via AST (docstring-safe) — the three helpers must NOT
    call ``build_document_state`` or ``read_paragraphs`` directly."""
    import ast
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()
    tree = ast.parse(src)

    helpers = {
        "_build_first_definition_map",
        "_build_ab03_pair_map",
        "_build_para_index_translator_for_job",
    }
    forbidden = {"build_document_state", "read_paragraphs"}

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.name not in helpers:
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                func = sub.func
                if isinstance(func, ast.Attribute):
                    called = func.attr
                elif isinstance(func, ast.Name):
                    called = func.id
                else:
                    called = None
                if called in forbidden:
                    pytest.fail(
                        f"{node.name} calls {called!r} directly — "
                        f"should go through _job_doc_context instead"
                    )


# ---------------------------------------------------------------------------
# Cache bound — long-running backends must not leak memory across many
# analyzed files.
# ---------------------------------------------------------------------------


def test_cache_has_bounded_size():
    from app.routers.language_edit import _DOC_CTX_CACHE_MAX
    assert _DOC_CTX_CACHE_MAX is not None
    assert 0 < _DOC_CTX_CACHE_MAX <= 64, (
        f"_DOC_CTX_CACHE_MAX should be small (fits typical review session), "
        f"got {_DOC_CTX_CACHE_MAX}"
    )


# ---------------------------------------------------------------------------
# Container-path resolver on the analyze precheck — bundled with the
# perf fix because both land in the same commit. Guards against the
# regression where a legacy host-absolute DB path fails the precheck.
# ---------------------------------------------------------------------------


def test_analyze_endpoint_uses_resolver_not_raw_path():
    """Source-level guard — the ``POST /language-edit/analyze``
    precheck must use ``_resolve_file_path`` (not raw
    ``file_record.path``) so legacy stored paths that only exist via
    container bind mounts still succeed."""
    import re
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()
    # Locate the analyze-entrypoint function (it has the file-id path).
    # Any function containing "Target file does not exist on disk" must
    # use _resolved_source, not file_record.path directly for the check.
    m = re.search(
        r"def (\w+)\([^)]*\)[^:]*:(.*?)Target file does not exist on disk",
        src,
        re.DOTALL,
    )
    assert m is not None, "analyze endpoint should raise the standard missing-file message"
    block = m.group(2)
    assert "_resolve_file_path" in block, (
        "the analyze precheck must call _resolve_file_path on the stored "
        "DB path before testing existence — raw file_record.path fails "
        "after any container recreate (host path not visible)"
    )
