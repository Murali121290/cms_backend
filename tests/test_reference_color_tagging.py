"""Step 4 — Reference Colour Tagging Only: PPH flag, local copy when PPH cannot do it, QA report."""
import io
import os
import zipfile
from types import SimpleNamespace

import pytest
from docx import Document

from app.integrations.pph.client import PPHClientError
from app.processing import ref_color_tagging, references_engine
from app.processing.ref_color_tagging import ReferenceConversion, ReferencesStructing, tag_reference_colors
from app.processing.reference_qa_analyzer import parse_reference_log
from app.processing.references_engine import ReferencesEngine

REF = "Smith, J. (2020). A study of things. Journal of Things, 10(2), 1-9."
COLOR_LOG = ("Reference Conversion Log\nMode:          colour only (Step 4) — no text edits\n\n"
             "[1]\n  TYPE:    journal\n  FROM:    [APA] a\n  TO:      [AUTO] a\n\n"
             "[2]\n  TYPE:    unknown\n  FROM:    [APA] b\n  TO:      [AUTO] b\n  NOTES:   x; NOT WRITTEN: y\n  ERROR:   no AI\n\n"
             "\nSUMMARY\n")
PPH_LOG = "\n--- COLOUR TAGGING (STEP 4) ---\n" + COLOR_LOG + "\nConversion successful."


def body_text(path):
    return [p.text for p in Document(path).paragraphs]


def rstyles(path):
    return {r.style.name: r.text for p in Document(path).paragraphs for r in p.runs if r.style.name.startswith("bib_")}


@pytest.fixture
def docx_file(tmp_path):
    path = tmp_path / "ch1.docx"
    doc = Document()
    for text in ("Intro text (Smith, 2020).", "<ref-open>", REF, "<ref-close>"):
        doc.add_paragraph(text)
    doc.save(path)
    return str(path)


@pytest.fixture
def no_ai(monkeypatch):
    """No network: the AI and database lookups find nothing, so the local tagger is used."""
    monkeypatch.setattr(ReferenceConversion, "convert_reference", lambda **kw: None)
    monkeypatch.setattr(ReferencesStructing, "find_best_metadata_for_reference", lambda *a: (None, "none", 0.0))
    monkeypatch.setattr("time.sleep", lambda s: None)


@pytest.fixture
def pph(monkeypatch):
    """Fake PPH. state: payloads seen, files to return, error to raise."""
    state = SimpleNamespace(payloads=[], files={}, error=None)

    class FakeClient:
        def submit_and_wait(self, endpoint, files, data):
            state.payloads.append(data)
            if state.error:
                raise state.error
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for name, content in state.files.items():
                    z.writestr(name, content)
            return buf.getvalue()

    monkeypatch.setattr(references_engine, "PPHClient", FakeClient)
    monkeypatch.setattr(references_engine, "get_settings", lambda: SimpleNamespace(PPH_BASE_URL="http://pph", PPH_ENABLED=True))
    return state


def run(path, **kw):
    opts = dict(run_conversion=False, run_num_validation=False, run_apa_validation=False, run_color_only=True)
    opts.update(kw)
    return ReferencesEngine().process_document(path, **opts)


def names(paths):
    return {os.path.basename(p) for p in paths}


def test_local_tagging_colours_without_changing_text(docx_file, no_ai):
    before = body_text(docx_file)
    log = tag_reference_colors(docx_file, docx_file)
    assert body_text(docx_file) == before
    assert rstyles(docx_file)["bib_year"] == "2020"
    assert ref_color_tagging.COLOR_LOG_MARKER in log


def test_changed_text_is_refused(docx_file, tmp_path, monkeypatch):
    def bad(src, out, color_only):
        doc = Document(src)
        doc.paragraphs[2].runs[0].text = "changed"
        doc.save(out / "x.docx")
        (out / "x.txt").write_text("log")
        return {"output_docx": out / "x.docx", "log_file": out / "x.txt"}
    monkeypatch.setattr(ReferenceConversion, "process_conversion", bad)
    with pytest.raises(RuntimeError, match="changed the document text"):
        tag_reference_colors(docx_file, str(tmp_path / "out.docx"))
    assert not (tmp_path / "out.docx").exists()


def test_flag_is_sent_and_confirmed_pph_result_is_used(docx_file, pph, monkeypatch):
    monkeypatch.setattr(ref_color_tagging, "tag_reference_colors", lambda *a: pytest.fail("must not run locally"))
    pph.files = {"ch1_Processed.docx": open(docx_file, "rb").read(), "ch1_log.txt": PPH_LOG}
    out = run(docx_file, run_conversion=True)
    assert pph.payloads[0]["run_color_only"] == "true"
    assert pph.payloads[0]["run_gemini"] == "false"
    assert "ch1_Colour_Tagging_QA_Report.html" in names(out)


def test_other_jobs_send_the_same_payload_as_before(docx_file, pph):
    pph.files = {"ch1_log.txt": "x"}
    run(docx_file, run_color_only=False, run_conversion=True)
    assert "run_color_only" not in pph.payloads[0]
    assert pph.payloads[0]["run_gemini"] == "true"


def test_old_pph_that_ignores_step4_is_coloured_locally(docx_file, pph, no_ai):
    pph.files = {"ch1_Processed.docx": open(docx_file, "rb").read(), "ch1_log.txt": "nothing done"}
    out = run(docx_file)
    processed = next(p for p in out if p.endswith("_Processed.docx"))
    assert rstyles(processed)["bib_year"] == "2020"
    assert body_text(processed) == body_text(docx_file)


@pytest.mark.parametrize("bookmarks", [False, True])
def test_pph_down_uses_local_tagging(docx_file, pph, no_ai, bookmarks):
    pph.error = PPHClientError("down")
    out = run(docx_file, run_apa_validation=bookmarks)
    processed = next(p for p in out if p.endswith("_Processed.docx"))
    assert rstyles(processed)["bib_year"] == "2020"
    assert body_text(processed) == body_text(docx_file)
    assert "ch1_Colour_Tagging_QA_Report.html" in names(out)


def test_report_only_never_writes_a_docx(docx_file, pph, no_ai):
    pph.error = PPHClientError("down")
    assert not [p for p in run(docx_file, report_only=True) if p.endswith(".docx")]
    pph.error, pph.files = None, {"ch1_log.txt": "nothing done"}
    assert not [p for p in run(docx_file, report_only=True) if p.endswith(".docx")]


def test_qa_report_says_tagged_not_converted(tmp_path):
    log = tmp_path / "ch1_log.txt"
    log.write_text(PPH_LOG, encoding="utf-8")
    parsed = parse_reference_log(str(log))
    assert parsed["log_type"] == "color_tagging"
    assert (parsed["raw_counts"]["references_tagged"], parsed["raw_counts"]["references_found"]) == (1, 2)
    assert not [c for c in parsed["qa_checks"] if "Conversion" in c["title"]]


def test_combined_report_shows_tagged_count(tmp_path):
    log = tmp_path / "ch1_log.txt"
    log.write_text("--- NUMERICAL VALIDATION ---\n" + PPH_LOG, encoding="utf-8")
    from app.processing.reference_qa_analyzer import generate_reference_qa_report_html
    html = open(generate_reference_qa_report_html(str(tmp_path / "ch1.docx"), str(log)), encoding="utf-8").read()
    assert "Colour tagged: 1" in html and "Colour Tagged References" in html
    assert "Converted" not in html


def test_service_passes_the_option(db_session, admin_user, file_record, monkeypatch):
    seen = {}

    class FakeEngine:
        def process_document(self, path, **kwargs):
            seen.update(kwargs)
            return []

    monkeypatch.setattr("app.routers.processing.ReferencesEngine", FakeEngine)
    lock = SimpleNamespace(acquire=lambda *a, **k: True, release=lambda: None)
    monkeypatch.setattr("redis.from_url", lambda *a, **k: SimpleNamespace(lock=lambda *x, **y: lock))
    from app.routers.processing import background_processing_task
    background_processing_task(file_id=file_record.id, process_type="reference_validation", user_id=admin_user.id,
                               user_username=admin_user.username, options={"run_color_only": True, "run_conversion": True})
    assert seen["run_color_only"] is True and seen["run_conversion"] is False
