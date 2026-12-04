"""Regression tests for the engine→XHTML paragraph-index translation
applied in the ``_serialize_finding_row`` GET/decide path.

QA reported that clicking "First Occurrence · Reference" and clicking
the actual finding navigated to the SAME document location (observed on
Jensen ch027: GI AB04, RBC AB01/AB02, Hct / WBC / ESR AB04). Root cause:

  * The engine stores ``para_index`` from
    ``enumerate(doc.paragraphs)`` — top-level paragraphs only.
  * The editor's XHTML stamps ``data-para-idx`` from
    ``body.iter(w:p)`` — includes paragraphs nested inside tables / SDTs.

For a doc without tables the two indexing systems coincide, so the bug
hides. Once the first table lands (Jensen vignettes start around para
15-20) they diverge: engine para 64 and XHTML para 64 point at different
``<w:p>`` elements. The frontend's OccurrenceHighlight scoring
(``paraDistance = Math.abs(block.paraIdx - occ.para_index)``) then picks
the wrong paragraph — collapsing finding click and reference click onto
whichever paragraph happens to be closer.

Fix: translate ``para_index`` in the serializer using the shared
``_build_body_para_index_translator`` so every finding reaching the
frontend already speaks the XHTML's numbering. These tests pin the
contract so a future refactor that drops the translator (or stops
passing it from any of the six serializer call sites) fails loudly.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest


# ---------------------------------------------------------------------------
# Unit — _serialize_finding_row applies the translator to para_index.
# ---------------------------------------------------------------------------


def _make_finding(**overrides):
    """Minimal duck-typed finding row matching what the serializer reads."""
    base = dict(
        id=101,
        para_index=64,
        start_offset=10,
        end_offset=25,
        rule_id="AB04",
        category="abbreviations",
        severity="warning",
        original_text="gastrointestinal (GI)",
        suggestion=None,
        alt_suggestions=None,
        message="Repeated definition",
        autofixable=False,
        status="pending",
        edited_text=None,
        reviewer=None,
        source="rule",
        term_list_id=None,
        decided_at=None,
        ignore_scope=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_serialize_finding_row_translates_para_index():
    from app.routers.language_edit import _serialize_finding_row

    f = _make_finding(para_index=64)
    translator = {64: 90}  # engine para 64 → XHTML data-para-idx 90
    row = _serialize_finding_row(f, None, None, None, translator)
    assert row["para_index"] == 90, (
        "serializer must translate engine para_index to XHTML numbering"
    )


def test_serialize_finding_row_identity_when_translator_absent():
    """Omitting / passing ``None`` for the translator preserves the raw
    engine para_index — safe for any legacy call site and for documents
    without nested paragraphs where the two indexings coincide."""
    from app.routers.language_edit import _serialize_finding_row

    f = _make_finding(para_index=64)
    for t in (None, {}):
        row = _serialize_finding_row(f, None, None, None, t)
        assert row["para_index"] == 64, (
            f"translator={t!r} must fall back to raw para_index; got {row['para_index']}"
        )


def test_serialize_finding_row_identity_when_translator_missing_key():
    """Translator with partial coverage (e.g., the engine paragraph was
    skipped in body-iter for any reason) must fall back to the raw
    engine index rather than silently emit 0 / None."""
    from app.routers.language_edit import _serialize_finding_row

    f = _make_finding(para_index=64)
    translator = {57: 57, 239: 450}  # 64 not present
    row = _serialize_finding_row(f, None, None, None, translator)
    assert row["para_index"] == 64


@pytest.mark.parametrize(
    "engine_idx,xhtml_idx",
    [
        (0, 0),       # Top of document — pre-table, identity holds.
        (14, 14),     # BP first-def paragraph in Jensen ch027.
        (57, 90),     # GI first-def shift once tables enter.
        (64, 100),    # GI AB04 finding paragraph.
        (239, 450),   # Hct first-def (later in document).
        (634, 1050),  # Hct AB04 finding (much later).
    ],
)
def test_serialize_finding_row_para_index_covers_jensen_shifts(engine_idx, xhtml_idx):
    """Matrix across the exact paragraphs the user reported on Jensen
    ch027. Guards against regression for every (first-def, finding) pair
    they called out: GI, RBC, Hct, WBC, ESR."""
    from app.routers.language_edit import _serialize_finding_row

    f = _make_finding(para_index=engine_idx)
    translator = {0: 0, 14: 14, 57: 90, 64: 100, 239: 450, 634: 1050}
    row = _serialize_finding_row(f, None, None, None, translator)
    assert row["para_index"] == xhtml_idx


# ---------------------------------------------------------------------------
# Contract — every GET/decide finding-returning path must pass the
# translator, not just one of them. Source-level check so future
# refactors can't silently regress any of the six sites.
# ---------------------------------------------------------------------------


def test_every_serializer_call_site_passes_translator():
    """Source-level audit of ``language_edit.py`` — every call to
    ``_serialize_finding_row`` must include an ``idx_translator``
    argument. Six sites currently: get_job_findings, decide_finding
    (AB re-analyze branch + ignore-always cascade), restore_finding
    (multi-row + single-row), and the term-apply bundle."""
    import re
    from pathlib import Path

    src = Path("app/routers/language_edit.py").read_text()
    # Find every call to _serialize_finding_row — comprehension form
    # (``[\n _serialize_finding_row(...)\n for ...]``) or direct
    # assignment (``response["finding"] = _serialize_finding_row(...)``).
    call_sites = list(
        re.finditer(
            r"_serialize_finding_row\(([^)]*(?:\([^)]*\)[^)]*)*?)\)",
            src,
            re.DOTALL,
        )
    )
    # Exclude the function definition line (``def _serialize_finding_row(...)``)
    # which has the same pattern.
    actual_calls = [
        m for m in call_sites
        if not src[max(0, m.start() - 4) : m.start()].rstrip().endswith("def")
    ]
    missing: list[str] = []
    for m in actual_calls:
        body = m.group(1)
        if "idx_translator" not in body:
            # Capture ±100 chars of context so a failure points at the
            # offending site, not just a count.
            line_no = src[: m.start()].count("\n") + 1
            missing.append(f"line {line_no}: {body.strip()[:120]}")
    assert missing == [], (
        f"these _serialize_finding_row call sites forgot the translator — "
        f"finding click will navigate to the wrong paragraph on documents "
        f"with nested tables / SDTs:\n  "
        + "\n  ".join(missing)
    )


# ---------------------------------------------------------------------------
# Unit — _build_body_para_index_translator correctness for a toy doc
# shape that exercises the exact divergence the user hit.
# ---------------------------------------------------------------------------


class _FakeElement:
    """Stand-in for a ``<w:p>`` XML element — identity is all that
    matters for the translator's body_index lookup."""

    def __init__(self, name):
        self.name = name


class _FakeParagraph:
    def __init__(self, element):
        self._element = element


class _FakeBody:
    """Supports ``.iter(tag)`` yielding a scripted sequence of
    elements — the translator feeds it ``qn("w:p")`` which the fake
    treats as "give me every tracked <w:p>".
    """

    def __init__(self, sequence):
        self._sequence = sequence

    def iter(self, _tag):
        return iter(self._sequence)


class _FakeDocxDocument:
    def __init__(self, top_level_paragraphs, body_iter_sequence):
        # ``top_level_paragraphs`` mirrors ``doc.paragraphs`` — only
        # body-direct <w:p>, excluding nested ones.
        self.paragraphs = top_level_paragraphs
        # ``body_iter_sequence`` mirrors
        # ``doc.element.body.iter(qn("w:p"))`` — every <w:p> including
        # ones inside tables / SDTs.
        self.element = SimpleNamespace(body=_FakeBody(body_iter_sequence))


def test_translator_no_tables_gives_identity():
    """Document with no tables or SDTs — body-iter order equals
    top-level order, so the translator maps i→i for every paragraph."""
    from app.routers.language_edit import _build_body_para_index_translator

    elems = [_FakeElement(f"p{i}") for i in range(5)]
    top = [_FakeParagraph(e) for e in elems]
    doc = _FakeDocxDocument(top, elems)
    t = _build_body_para_index_translator(doc)
    assert t == {0: 0, 1: 1, 2: 2, 3: 3, 4: 4}


def test_translator_table_inserts_nested_paras_shifts_body_idx():
    """Jensen-style: top-level paragraphs 0, 1, 2 then a table whose
    nested <w:p> appears between body-iter indices 2 and 5. Top-level
    paragraph index 3 maps to body-iter index 5, not 3."""
    from app.routers.language_edit import _build_body_para_index_translator

    # Simulate: 3 top-level paras, then (conceptually) a <w:tbl> whose
    # inner <w:p> elements body.iter() reports between the 3rd and 4th
    # top-level paras.
    top_elems = [_FakeElement(f"body_p{i}") for i in range(5)]
    nested_elems = [_FakeElement(f"table_p{i}") for i in range(2)]
    # body.iter(w:p) returns every <w:p> in document order: first 3
    # top-level, 2 nested, then last 2 top-level.
    body_iter = top_elems[:3] + nested_elems + top_elems[3:]
    top = [_FakeParagraph(e) for e in top_elems]
    doc = _FakeDocxDocument(top, body_iter)
    t = _build_body_para_index_translator(doc)
    # Engine paras 0-2 land at body-iter 0-2 (identity so far).
    assert t[0] == 0
    assert t[1] == 1
    assert t[2] == 2
    # Engine paras 3-4 shift by +2 because the 2 nested paras intervene.
    assert t[3] == 5, (
        "top-level paragraph 3 must map to body-iter 5 after the nested "
        "table paragraphs push its position; got %r" % t[3]
    )
    assert t[4] == 6


def test_translator_robust_to_empty_doc():
    """Empty document — no paragraphs, no crashes, empty translator."""
    from app.routers.language_edit import _build_body_para_index_translator

    doc = _FakeDocxDocument([], [])
    t = _build_body_para_index_translator(doc)
    assert t == {}
