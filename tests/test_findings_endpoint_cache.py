"""Regression tests for the ``GET /language-edit/jobs/{job_id}/findings``
analysis-context cache.

QA report: Language Editor took >10 minutes to load a Jensen chapter.
Profile:

    read_paragraphs:       0.58s   fast
    classify_paragraphs:   0.43s   fast
    build_document_state: 96.95s   bottleneck (627 abbrs × 271 paragraphs)
    3 helpers sequential: 356.99s  <- what GET /findings did PER request

Each of ``_build_first_definition_map``, ``_build_ab03_pair_map``, and
``_build_para_index_translator_for_job`` re-read the DOCX and re-ran
``build_document_state`` from scratch, tripling the cost on every call.
With the analyze POST also running state build (~97s for the engine's
pass) the cold first-visit page load easily exceeded 10 minutes.

Fix: one shared ``_cached_analysis_context(path, mtime)`` with
``@lru_cache(maxsize=8)``. All three helpers now delegate to it; the
expensive read/parse/state-build runs ONCE per DOCX revision and all
subsequent calls hit the LRU in microseconds. The ``(path, mtime)``
key invalidates automatically when the DOCX changes, so there is no
stale-data risk.
"""
from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _reset_cache():
    """Each test starts with a clean LRU so the hit / miss counts
    are deterministic. Reset on teardown too."""
    from app.routers.language_edit import _cached_analysis_context
    _cached_analysis_context.cache_clear()
    yield
    _cached_analysis_context.cache_clear()


def test_cached_analysis_context_returns_expected_keys(tmp_path):
    """The cached helper must return a dict with the four keys the
    serializer and the three helpers depend on. A missing key would
    break downstream code without the test catching it."""
    from app.routers.language_edit import _cached_analysis_context

    # Patch the three expensive dependencies so the test doesn't need a
    # real DOCX file. ``_cached_analysis_context`` only requires that
    # read_paragraphs returns (doc_obj, [(para_idx, text), …]).
    fake_doc = MagicMock()
    fake_doc.paragraphs = []
    fake_doc.element.body.iter.return_value = iter([])
    fake_paras = [(0, "First paragraph."), (1, "Second paragraph.")]

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        return_value=(fake_doc, fake_paras),
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={0: {"role": "body"}, 1: {"role": "body"}},
    ), patch(
        "app.routers.language_edit.abbreviations.build_document_state",
        return_value={},
    ):
        path = str(tmp_path / "fake.docx")
        tmp_path.joinpath("fake.docx").write_text("")
        ctx = _cached_analysis_context(path, os.path.getmtime(path))

    assert set(ctx.keys()) == {
        "paragraphs",
        "para_roles",
        "state",
        "idx_translator",
        "para_text_by_engine_idx",
    }
    assert ctx["paragraphs"] == fake_paras
    assert ctx["para_text_by_engine_idx"] == {0: "First paragraph.", 1: "Second paragraph."}


def test_cached_analysis_context_hits_cache_on_repeat_call(tmp_path):
    """The SAME ``(path, mtime)`` key must return the exact cached dict
    and NOT re-run the expensive dependencies. Guard against future
    refactors that forget to decorate with ``@lru_cache``."""
    from app.routers.language_edit import _cached_analysis_context

    read_count = {"n": 0}
    state_count = {"n": 0}

    def _fake_read(path):
        read_count["n"] += 1
        d = MagicMock()
        d.paragraphs = []
        d.element.body.iter.return_value = iter([])
        return d, []

    def _fake_state(*a, **kw):
        state_count["n"] += 1
        return {}

    with patch(
        "app.routers.language_edit.docx_io.read_paragraphs",
        side_effect=_fake_read,
    ), patch(
        "app.routers.language_edit.docx_io.classify_paragraphs",
        return_value={},
    ), patch(
        "app.routers.language_edit.abbreviations.build_document_state",
        side_effect=_fake_state,
    ):
        path = str(tmp_path / "doc.docx")
        tmp_path.joinpath("doc.docx").write_text("")
        mtime = os.path.getmtime(path)
        ctx1 = _cached_analysis_context(path, mtime)
        ctx2 = _cached_analysis_context(path, mtime)
        ctx3 = _cached_analysis_context(path, mtime)

    assert ctx1 is ctx2 is ctx3, (
        "LRU cache must return the same dict instance on identical key"
    )
    assert read_count["n"] == 1, (
        f"read_paragraphs should run exactly once; ran {read_count['n']} times"
    )
    assert state_count["n"] == 1, (
        f"build_document_state should run exactly once; ran {state_count['n']} times"
    )


def test_cached_analysis_context_invalidates_on_mtime_change(tmp_path):
    """When the DOCX is edited and saved (mtime bumps), the cache key
    changes → a fresh build runs. This guarantees no stale state is
    served after a user saves edits to the manuscript."""
    from app.routers.language_edit import _cached_analysis_context

    build_count = {"n": 0}

    def _fake_state(*a, **kw):
        build_count["n"] += 1
        return {}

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
        path = str(tmp_path / "doc.docx")
        tmp_path.joinpath("doc.docx").write_text("")

        _cached_analysis_context(path, 1000.0)
        _cached_analysis_context(path, 1000.0)  # same mtime → hit
        _cached_analysis_context(path, 1001.0)  # different mtime → miss
        _cached_analysis_context(path, 1001.0)  # hit again

    assert build_count["n"] == 2, (
        f"state build should re-run when mtime changes; ran {build_count['n']} times"
    )


# ---------------------------------------------------------------------------
# Call-site audit — every one of the 3 helpers that used to re-build
# the context must now delegate to ``_get_analysis_context``. A refactor
# that bypasses the helper would re-introduce the ~5-minute cold GET.
# ---------------------------------------------------------------------------


def test_every_helper_routes_through_shared_context():
    """Source-level audit — the three expensive helpers must all
    delegate through ``_get_analysis_context`` so the LRU is populated
    uniformly. Checks the current source of language_edit.py."""
    import re
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()

    helpers = [
        "_build_first_definition_map",
        "_build_ab03_pair_map",
        "_build_para_index_translator_for_job",
    ]
    for name in helpers:
        # Find the function body and verify it mentions _get_analysis_context.
        match = re.search(
            rf"def {name}\([^)]*\)[^:]*:(.*?)(?=\ndef |\Z)",
            src,
            re.DOTALL,
        )
        assert match is not None, f"could not locate {name} definition in source"
        body = match.group(1)
        assert "_get_analysis_context" in body, (
            f"{name} must delegate to _get_analysis_context to share the "
            f"LRU-cached DOCX parse; otherwise it re-runs the ~97-second "
            f"build_document_state and the Language Review page takes "
            f">10 min to load"
        )


def test_every_helper_does_not_call_build_document_state_directly():
    """Mirror audit — the three helpers must NOT call
    ``build_document_state`` or ``read_paragraphs`` directly (they must
    get both from the shared context). A direct call signals the
    refactor regressed. Strips docstrings and ``#`` comments so a prose
    mention in a docstring doesn't count as a direct call."""
    import ast
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()
    tree = ast.parse(src)

    helpers = {
        "_build_first_definition_map",
        "_build_ab03_pair_map",
        "_build_para_index_translator_for_job",
    }
    forbidden_calls = {"build_document_state", "read_paragraphs"}

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.name not in helpers:
            continue
        # Walk the function's body and collect every function-call target name.
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                func = sub.func
                if isinstance(func, ast.Attribute):
                    called = func.attr
                elif isinstance(func, ast.Name):
                    called = func.id
                else:
                    called = None
                if called in forbidden_calls:
                    pytest.fail(
                        f"{node.name} calls {called!r} directly — "
                        f"should use _get_analysis_context instead"
                    )


# ---------------------------------------------------------------------------
# Cache size — the LRU must be bounded so long-running backends don't
# leak memory across hundreds of files.
# ---------------------------------------------------------------------------


def test_cache_has_bounded_size():
    from app.routers.language_edit import _cached_analysis_context
    info = _cached_analysis_context.cache_info()
    assert info.maxsize is not None
    assert 0 < info.maxsize <= 32, (
        f"LRU maxsize should be small (fits typical review session), got {info.maxsize}"
    )
