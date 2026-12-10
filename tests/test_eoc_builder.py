"""Tests for the Backlist Hub EOC Builder (RTF/DOCX + answer key → EOC Word files)."""

import base64
import io
import zipfile

import docx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domains.post_prod.eoc_builder import (
    BuildLog, build_docx, extract, match_answers, output_name, read_answer_key, read_rtf,
)
from app.domains.post_prod.eoc_builder.router import check_post_prod_access, router
from app.domains.post_prod.eoc_validator.parser import parse_docx
from app.domains.post_prod.eoc_validator.rules import check_run

PREFIX = "demo2028_eoc"


def rtf(*paras: str) -> bytes:
    """Minimal Word-like RTF: one \\par per paragraph; text may contain RTF codes."""
    head = r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0 Times New Roman;}}{\colortbl;\red0\green0\blue0;}" \
           r"{\stylesheet{\s0 Normal;}}{\*\generator Test;}{\info{\author Someone}}"
    return (head + "".join(p + r"\par " for p in paras) + "}").encode("latin-1")


SAMPLE = rtf(
    r"Review Your Knowledge",
    r"\tab 1.\tab _____ is a change in size, such as height. (1.1-1)",
    r"A.\tab Gene", r"B.\tab Growth", r"C.\tab Heredity", r"D.\tab Development",
    r"\tab 2.\tab Which theorist disagreed with Piaget\rquote s theory? (1.2-2)",
    r"A.\tab Erik Erikson", r"B.\tab Maria Montessori", r"C.\tab Lev Vygotsky", r"D.\tab All of the above",
    r"\tab 3.\tab {\i True or False?} The {\i bow lathe} was an early machine tool. (1.3-1)",
    r"Apply Your Knowledge",
    r"\tab 1.\tab A scenario question that is long enough to need a shortened title in the output file. (1.2-1, 1.2-2)",
    r"A.\tab first", r"B.\tab second", r"C.\tab third", r"D.\tab fourth",
    r"Expand Your Learning",
    r"\tab 1.\tab {\b Cause and effect.} Give an example of how a skill affects other areas.",
    r"\tab Share with the person what you have learned.",
)


def key_docx(sections: dict, chapter_title="Chapter 1: Demo Chapter") -> bytes:
    d = docx.Document()
    d.add_paragraph(chapter_title, style="Heading 1")
    styles = ["List Number", "List Number 2", "List Number 3"]
    for i, (name, answers) in enumerate(sections.items()):
        d.add_paragraph(name, style="Heading 2")
        for a in answers:
            d.add_paragraph(a, style=styles[i % 3])
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


KEY = key_docx({
    "Textbook: Review Your Knowledge": ["B. Growth", "C. Lev Vygotsky", "True"],
    "Textbook: Apply Your Knowledge": ["A. first"],
    "Workbook: Vocabulary Review": ["F", "K"],
})


def build(source=SAMPLE, key=KEY, name="ch01.rtf"):
    ex = extract(read_rtf(source))
    k = read_answer_key(key, "ch01_answerkey_final.docx") if key else None
    log = BuildLog(name, "ch01_answerkey_final.docx" if key else None, output_name(PREFIX, 1, 1), 1)
    answers = match_answers(ex, k, log)
    data = build_docx(ex, answers, PREFIX, 1, log, header_text=k.chapter_title if k else "")
    return data, log, ex


def lines(data: bytes) -> list[str]:
    return [p.text for p in docx.Document(io.BytesIO(data)).paragraphs]


# ── RTF reader ──────────────────────────────────────────────────────────────

def test_rtf_reader_text_symbols_and_formatting():
    em_dash = "\\" + "u8212?"  # RTF Unicode escape for U+2014 with '?' fallback
    paras = read_rtf(rtf(r"A\tab B\rquote s " + em_dash + r"dash \'93q\'94", r"{\b bold} {\i it}"))
    assert paras[0].text == "A\tB’s —dash “q”"
    runs = paras[1].runs
    assert any(r.bold and r.text == "bold" for r in runs) and any(r.italic and r.text == "it" for r in runs)
    # non-text parts (font table, info, generator) never leak into the text
    assert all("Times" not in p.text and "Someone" not in p.text for p in paras)


# ── extraction ──────────────────────────────────────────────────────────────

def test_extract_sections_numbering_lo_and_skips():
    ex = extract(read_rtf(SAMPLE))
    assert ex.sections == ["Review Your Knowledge", "Apply Your Knowledge", "Expand Your Learning"]
    assert [q.number for q in ex.questions] == [1, 2, 3, 4]
    assert [q.kind for q in ex.questions] == ["MC", "MC", "TF", "MC"]
    assert ex.questions[0].lo == "1.1-1" and "(1.1-1)" not in ex.questions[0].stem
    assert ex.questions[3].lo == "1.2-1, 1.2-2" and ex.questions[3].orig_number == 1
    assert ex.questions[2].stem.startswith("The bow lathe")  # "True or False?" removed
    assert len(ex.skipped) == 1  # Expand Your Learning item


# ── answer key ──────────────────────────────────────────────────────────────

def test_answer_key_reads_sections_kinds_and_chapter():
    k = read_answer_key(key_docx({
        "Textbook: Review Your Knowledge": ["B. Franklin D. Roosevelt", "False", "Matching:",
                                          "Daniel Tiger’s Neighborhood (PBS), A. Educational",
                                          "“Gina & Kevin’s Wedding,” F. Small Production", "D, E, B, F, A, C"],
        "Workbook: Chapter Review": ["1927"],
    }), "ch07_answerkey_final.docx")
    assert k.chapter == 7 and k.chapter_title == "Chapter 1: Demo Chapter"
    tb = k.textbook_sections[0]
    assert [e.kind for e in tb.entries] == ["MC", "TF", "LABEL", "MATCH", "MATCH", "ORDER"]
    assert tb.entries[0].letter == "B" and tb.entries[0].value == "Franklin D. Roosevelt"
    assert tb.entries[4].letter == "F" and tb.entries[5].value == "DEBFAC"
    assert k.sections[1].is_workbook


def test_text_key_with_several_answers_per_line():
    k = read_answer_key(b"Chapter 3\nReview\n1. B   2. C   3. True\n4) A\n", "key.txt")
    assert k.chapter == 3
    assert [(e.position, e.kind, e.letter or e.value) for e in k.sections[0].entries] == \
           [(1, "MC", "B"), (2, "MC", "C"), (3, "TF", "True"), (4, "MC", "A")]


# ── builder ─────────────────────────────────────────────────────────────────

def test_build_layout_answers_shuffle_titles_references():
    data, log, _ = build()
    out = lines(data)
    assert out[:2] == ["1.\t_____ is a change in size, such as height.", "A.\tGene"]
    assert "*B.\tGrowth" in out and "*C.\tLev Vygotsky" in out and "*True" in out and "False" in out
    # Shuffle: normal MC yes; "All of the above" no; True/False no; ordinals no
    q1 = out[: out.index("2.\tWhich theorist disagreed with Piaget’s theory?")]
    assert "Shuffle: True" in q1
    q2 = out[out.index("2.\tWhich theorist disagreed with Piaget’s theory?"): out.index("3.\tThe bow lathe was an early machine tool.")]
    assert "Shuffle: True" not in q2
    assert out.count("Shuffle: True") == 1
    assert "Learning Outcome: 1.2-1, 1.2-2" in out
    assert [l for l in out if l.startswith("Reference:")] == [f"Reference: {PREFIX}01_{n:03d}" for n in range(1, 5)]
    titles = [l[len("Title: "):] for l in out if l.startswith("Title:")]
    assert all(len(t) <= 60 for t in titles) and titles[3].endswith("...")
    assert log.answered == 4 and not log.missing_answers and not log.problems
    assert log.section_pairs[0].endswith("Review Your Knowledge")
    d = docx.Document(io.BytesIO(data))
    assert d.sections[0].header.paragraphs[0].text == "Chapter 1: Demo Chapter"
    assert any(r.italic and "bow lathe" in r.text for r in d.paragraphs[out.index("3.\tThe bow lathe was an early machine tool.")].runs)


def test_built_file_passes_the_validator():
    data, _, _ = build()
    issues = check_run([parse_docx(data, output_name(PREFIX, 1, 1))], PREFIX)
    assert [i for i in issues if i.severity == "error"] == []


def test_wrong_or_missing_key_answers_are_reported_not_guessed():
    bad = key_docx({"Textbook: Review Your Knowledge": ["B. Heredity", "C. Lev Vygotsky"],  # B is "Growth", not Heredity
                    "Textbook: Apply Your Knowledge": ["A. first"]})
    data, log, _ = build(key=bad)
    out = lines(data)
    assert "*B.\tGrowth" not in out and "B.\tGrowth" in out
    assert 1 in log.missing_answers and 3 in log.missing_answers  # Q1 contradicted, Q3 (T/F) not in key
    assert any("does not fit" in p for p in log.problems)


def test_no_key_still_builds_without_answers():
    data, log, _ = build(key=None)
    assert not any(l.startswith("*") for l in lines(data))
    assert log.missing_answers == [1, 2, 3, 4]


def test_matching_label_line_does_not_shift_answers():
    src = rtf(
        r"Review Your Knowledge",
        r"\tab 1.\tab First question here? (1.1-1)", r"A.\tab red", r"B.\tab blue",
        r"Match each term with its meaning.",
        r"\tab 2.\tab Term one", r"\tab 3.\tab Term two",
        r"A.\tab Meaning A", r"B.\tab Meaning B", r"C.\tab Meaning C",
        r"\tab 4.\tab Last question here? (1.1-2)", r"A.\tab up", r"B.\tab down",
    )
    key = key_docx({"Textbook: Review Your Knowledge": [
        "B. blue", "Matching:", "Term one, C. Meaning C", "Term two, A. Meaning A", "A. up"]})
    ex = extract(read_rtf(src))
    assert [q.kind for q in ex.questions] == ["MC", "MATCH", "MATCH", "MC"]
    log = BuildLog("ch01.rtf", "k", output_name(PREFIX, 1, 1), 1)
    answers = match_answers(ex, read_answer_key(key, "ch01_key.docx"), log)
    assert {n: a.letter for n, a in answers.items()} == {1: "B", 2: "C", 3: "A", 4: "A"}


def test_count_mismatch_10_questions_9_answers_is_not_built(client):
    paras = [r"Review Your Knowledge"]
    for n in range(1, 11):
        paras += [rf"\tab {n}.\tab Question number {n} asks something? (1.1-{n})", r"A.\tab yes", r"B.\tab no"]
    src = rtf(*paras)
    key9 = key_docx({"Textbook: Review Your Knowledge": ["A. yes"] * 9})
    res = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": PREFIX},
                      files=[("source_files", ("ch01.rtf", src)), ("answer_keys", ("ch01_answerkey_final.docx", key9))])
    assert res.status_code == 200, res.text
    b = res.json()["builds"][0]
    assert b["built"] and not b["answers_included"] and (b["source_count"], b["key_count"]) == (10, 9)
    assert any("10 question(s) in the source but 9 answer(s)" in p for p in b["problems"])
    assert b["count_rows"][0]["difference"] == 1
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(res.json()["artifacts"]["zip_base64"])))
    built = [p.text for p in docx.Document(io.BytesIO(z.read("demo2028_tx_ch01.docx"))).paragraphs]
    assert sum(t.startswith(tuple(f"{n}.\t" for n in range(1, 11))) for t in built) == 10
    assert not any(t.startswith("*") for t in built)  # built without answer marks
    err = docx.Document(io.BytesIO(z.read("errors/demo2028_tx_ch01_COUNT_ERROR.docx")))
    summary, by_section, side = err.tables
    assert ["10", "9"] == [summary.rows[4].cells[1].text, summary.rows[5].cells[1].text]
    assert by_section.rows[1].cells[4].text == "1"
    assert len(side.rows) == 11 and side.rows[-1].cells[3].text and not side.rows[-1].cells[6].text  # Q10 has no key answer


def _key(sections: dict) -> object:
    return read_answer_key(key_docx(sections), "cdev2028_ch01_txtanskey.docx")


def _run_build(src: bytes, sections: dict, heading_map=None):
    from app.domains.post_prod.eoc_builder.builder import count_check
    ex = extract(read_rtf(src))
    k = _key(sections)
    ok, s_n, k_n, rows = count_check(ex, k, heading_map)
    log = BuildLog("ch01.rtf", "k", output_name(PREFIX, 1, 1), 1)
    answers = match_answers(ex, k, log, heading_map)
    return ex, ok, (s_n, k_n), rows, answers, log


def test_sections_paired_by_name_and_lesson_reviews_ignored():
    src = rtf(r"Review Your Knowledge", r"\tab 1.\tab Q one? (1.1-1)", r"A.\tab a", r"B.\tab b",
              r"Apply Your Knowledge", r"\tab 1.\tab Q two? (1.2-1)", r"A.\tab c", r"B.\tab d",
              r"Expand Your Learning",
              r"\tab 1.\tab Cause and effect. Describe how one skill affects another.",
              r"\tab 2.\tab Activity with a list:", r"A.\tab step", r"B.\tab step",
              r"\tab 3.\tab Research and writing. Write a one-page report.")
    ex, ok, counts, rows, answers, log = _run_build(src, {
        "Lesson 1.1 Review and Assessment": ["A", "C", "False"],
        "Review Your Knowledge": ["B"],
        "Apply Your Knowledge": ["A"],
    })
    assert ok and counts == (2, 2)
    assert {a.letter for a in answers.values()} == {"A", "B"} and answers[1].letter == "B"
    assert any(r.get("unused") and r["key_section"].startswith("Lesson") for r in rows)
    assert any("Expand Your Learning" in p and "left out" in p for p in log.problems)


KEY_3 = {
    "Lesson 1.1 Review and Assessment": ["A", "B", "A", "B"],
    "Review Your Knowledge": ["B", "A"],
    "Apply Your Knowledge": ["A"],
}


def _three_questions(first_heading):
    return rtf(*(([first_heading] if first_heading else []) + [
        r"\tab 1.\tab Q one? (1.1-1)", r"A.\tab a", r"B.\tab b",
        r"\tab 2.\tab Q two? (1.1-2)", r"A.\tab a", r"B.\tab b",
        r"Apply Your Knowledge", r"\tab 1.\tab Q three? (1.2-1)", r"A.\tab c", r"B.\tab d",
    ]))


@pytest.mark.parametrize("heading,key_heading", [
    ("review   your  knowledge", "Review Your Knowledge"),
    ("REVIEW YOUR KNOWLEDGE", "Review Your Knowledge:"),
    ("Review Your Knowledge", "Textbook: Review Your Knowledge"),
])
def test_headings_match_on_the_same_words(heading, key_heading):
    key = {key_heading if k == "Review Your Knowledge" else k: v for k, v in KEY_3.items()}
    ex, ok, counts, rows, answers, log = _run_build(_three_questions(heading), key)
    assert ok and counts == (3, 3)
    assert [answers[n].letter for n in (1, 2, 3)] == ["B", "A", "A"]


@pytest.mark.parametrize("first_heading,expected", [
    ("Recall and Application", "“Recall and Application” has no matching heading in the answer key"),
    (None, "Questions 1–2 have no section heading"),
])
def test_unmatched_or_missing_heading_is_an_error(first_heading, expected):
    from app.domains.post_prod.eoc_builder.builder import plan_sections
    ex, ok, counts, rows, answers, log = _run_build(_three_questions(first_heading), KEY_3)
    assert not ok
    errs = plan_sections(ex, None).heading_errors  # cached plan
    assert any(expected in e for e in errs), errs
    assert "Review Your Knowledge" in " ".join(errs) or first_heading is None  # key headings listed
    assert 3 in answers and 1 not in answers  # only the matched section is answered


def test_heading_mapping_pairs_a_renamed_heading():
    hm = [{"source": "Recall and Application", "key": "Review Your Knowledge"}]
    ex, ok, counts, rows, answers, log = _run_build(_three_questions("Recall and Application"), KEY_3, hm)
    assert ok and [answers[n].letter for n in (1, 2, 3)] == ["B", "A", "A"]
    from app.domains.post_prod.eoc_builder.builder import plan_sections
    assert plan_sections(ex, None).mapped == ["Recall and Application → Review Your Knowledge"]


def test_heading_mapping_with_several_pairs_and_a_wrong_target():
    src = rtf(r"Recall", r"\tab 1.\tab Q one? (1.1-1)", r"A.\tab a", r"B.\tab b",
              r"Apply It", r"\tab 1.\tab Q two? (1.2-1)", r"A.\tab c", r"B.\tab d")
    key = {"Know and Understand": ["B"], "Apply and Analyze": ["A"]}
    ok_map = [{"source": "Recall", "key": "Textbook: Know and Understand"}, {"source": "apply it", "key": "Apply and Analyze"}]
    ex, ok, counts, rows, answers, log = _run_build(src, key, ok_map)
    assert ok and answers[1].letter == "B" and answers[2].letter == "A"
    bad_map = [{"source": "Recall", "key": "Know and Understand"}, {"source": "Apply It", "key": "Apply and Evaluate"}]
    from app.domains.post_prod.eoc_builder.builder import plan_sections
    ex, ok, counts, rows, answers, log = _run_build(src, key, bad_map)
    assert not ok
    assert any("answer key has no heading “Apply and Evaluate”" in e for e in plan_sections(ex, None).heading_errors)


def test_key_decides_true_false_for_option_less_items():
    src = rtf(r"Review Your Knowledge",
              r"\tab 1.\tab True or False. Teachers should show respect. (22.1-1)",
              r"\tab 2.\tab One way to build resilience is to give children big problems. (22.1-3)",
              r"\tab 3.\tab Pick one? (22.1-4)", r"A.\tab a", r"B.\tab b")
    ex, ok, counts, rows, answers, log = _run_build(src, {"Review Your Knowledge": ["True", "False", "B"]})
    assert ok and [q.kind for q in ex.questions] == ["TF", "TF", "MC"]
    assert ex.questions[0].stem == "Teachers should show respect."
    assert answers[2].tf == "False"


def test_options_beyond_h_and_numbered_items_and_statement_combinations():
    src = rtf(
        r"Apply Your Knowledge",
        r"\tab 1.\tab Pick the trait? (5.1-1)", r"A.\tab a", r"B.\tab b", r"C.\tab c", r"D.\tab d",
        r"E.\tab e", r"F.\tab f", r"G.\tab g", r"H.\tab h", r"I.\tab Dimples",
        r"\tab 2.\tab At birth the brain is small. Match each process to its age. (2.2-1)",
        r"1.\tab Maturation of the senses", r"2.\tab Motor control",
        r"A.\tab 3 to 10 months", r"B.\tab 2 to 4 years",
        r"\tab 3.\tab Which strategies help a reader? (20.1-1)",
        r"\tab 1.\tab Previewing", r"\tab 2.\tab Retelling", r"\tab 3.\tab Visualizing",
        r"A.\tab 1, 2", r"B.\tab 2 and 3", r"C.\tab 1, 2, 3",
    )
    ex, ok, counts, rows, answers, log = _run_build(src, {"Apply Your Knowledge": ["I", "B", "A", "C"]})
    assert ok and counts == (4, 4)
    q = ex.questions
    assert len(q[0].options) == 9 and answers[1].letter == "I"
    assert [x.kind for x in q[1:3]] == ["MATCH", "MATCH"] and q[1].stem == "Maturation of the senses"
    assert "Match each process" in "".join(r.text for r in q[1].instruction_runs)
    assert [answers[2].letter, answers[3].letter] == ["B", "A"]
    assert q[3].kind == "MC" and "\n1. Previewing" in q[3].stem and answers[4].letter == "C"


def test_malformed_learning_outcome_kept_and_reported():
    src = rtf(r"Review Your Knowledge", r"\tab 1.\tab Pick one? (3.1-.3)", r"A.\tab a", r"B.\tab b")
    ex, ok, counts, rows, answers, log = _run_build(src, {"Review Your Knowledge": ["A"]})
    assert ex.questions[0].lo == "3.1-.3" and "(3.1-.3)" not in ex.questions[0].stem
    assert any("3.1-.3" in p and "malformed" in p for p in log.problems)


def test_title_stopping_before_comma_is_not_too_short():
    from app.domains.post_prod.eoc_validator.fixer import make_title
    stem = "To help children build an internal moral system, caregivers should do all of the following except _____."
    t = make_title(stem)
    assert t == "To help children build an internal moral system..."
    lines = [f"1.\t{stem}", "*A.\ta", "B.\tb", "Shuffle: True", f"Title: {t}", "Learning Outcome: 1.1-1", f"Reference: {PREFIX}01_001"]
    d = docx.Document()
    for l in lines:
        d.add_paragraph(l)
    buf = io.BytesIO(); d.save(buf)
    issues = check_run([parse_docx(buf.getvalue(), "x_tx_ch01.docx")], PREFIX)
    assert not any(i.rule == "T1" for i in issues)


SA_SRC = rtf(
    r"Review Your Knowledge",
    r"\tab 1.\tab Explain the difference between a good and a service. (1.1-1)",
    r"\tab 2.\tab List the seven functions of marketing. (1.2-3)",
    r"Expand Your Learning",
    r"\tab 1.\tab {\b Writing}\enspace Conduct research on a marketing association. (1.1-1)",
    r"\tab 2.\tab {\b Speaking}\enspace Discuss the benefits of marketing. (1.2-5)",
)
SA_KEY = {
    "Review Your Knowledge": ["A good is a physical item. A service is an action.", "Channel management, pricing, and more."],
}


def _sa_key_with_note(sections: dict, notes: dict) -> object:
    d = docx.Document()
    d.add_paragraph("Chapter 1: Introduction to Marketing", style="Heading 1")
    for name, answers in sections.items():
        d.add_paragraph(name, style="Heading 2")
        for a in answers:
            d.add_paragraph(a, style="List Number")
    for name, note in notes.items():
        d.add_paragraph(name, style="Heading 2")
        d.add_paragraph(note)  # un-numbered shared answer
    buf = io.BytesIO()
    d.save(buf)
    return read_answer_key(buf.getvalue(), "md2028_ch01_txtanskey.docx")


def test_short_answer_book_text_answers_and_shared_note():
    from app.domains.post_prod.eoc_builder.builder import count_check
    ex = extract(read_rtf(SA_SRC))
    key = _sa_key_with_note(SA_KEY, {"Expand Your Learning": "Student answers will vary. Evaluate each answer individually."})
    ok, s_n, k_n, rows = count_check(ex, key)
    assert ok and (s_n, k_n) == (4, 4)
    log = BuildLog("ch01.rtf", "k", output_name("md2028_eoc", 1, 1), 1)
    answers = match_answers(ex, key, log)
    data = build_docx(ex, answers, "md2028_eoc", 1, log, header_text=key.chapter_title)
    out = lines(data)
    assert out[:2] == ["1.\tExplain the difference between a good and a service.",
                       "Solution: A good is a physical item. A service is an action."]
    # bold run-in label + en space → "Label: " (md6e ch04 sample)
    assert "3.\tWriting: Conduct research on a marketing association." in out
    assert out.count("Solution: Student answers will vary. Evaluate each answer individually.") == 2
    assert not any(l.startswith(("Shuffle", "*")) for l in out)
    assert [l for l in out if l.startswith("Reference:")] == [f"Reference: md2028_eoc01_{n:03d}" for n in range(1, 5)]
    issues = check_run([parse_docx(data, output_name("md2028_eoc", 1, 1))], "md2028_eoc")
    assert [i for i in issues if i.severity == "error"] == []


def test_short_answer_count_mismatch_is_reported():
    from app.domains.post_prod.eoc_builder.builder import count_check
    ex = extract(read_rtf(SA_SRC))
    key = _sa_key_with_note({"Review Your Knowledge": ["Only one answer."]}, {})
    ok, s_n, k_n, rows = count_check(ex, key)
    assert not ok and rows[0]["source_questions"] == 2 and rows[0]["key_answers"] == 1


def test_rtf_unicode_fallback_inside_skipped_group_does_not_eat_text():
    # \u inside a skipped list-text destination must not drop the 'R' of the next heading
    bullet = "\\" + "u8226?"  # RTF Unicode escape inside the skipped list-text group
    src = (r"{\rtf1\ansi{\*\pnseclvl1{\pntxtb " + bullet + r"}}\uc1 {\f0 Review Your Knowledge}\par"
           r"\tab 1.\tab Q? (1.1-1)\par}").encode("latin-1")
    assert read_rtf(src)[0].text == "Review Your Knowledge"


def test_output_name():
    assert output_name("cdev2028_eoc", 1, 9) == "cdev2028_tx_ch01.docx"
    assert output_name("abc_eol", None, 3) == "abc_tx_ch03.docx"


# ── endpoint ────────────────────────────────────────────────────────────────

@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/v2")
    app.dependency_overrides[check_post_prod_access] = lambda: object()
    return TestClient(app)


def test_endpoint_builds_multiple_chapters_and_pairs_keys(client):
    key2 = key_docx({"Textbook: Review Your Knowledge": ["B. Growth"]}, chapter_title="Chapter 2: Two")
    res = client.post(
        "/api/v2/eoc-builder/build",
        data={"reference_prefix": PREFIX},
        files=[
            ("source_files", ("ch01.rtf", SAMPLE)),
            ("source_files", ("ch02.rtf", SAMPLE)),
            ("source_files", ("ch03.rtf", SAMPLE)),
            ("answer_keys", ("ch01_answerkey_final.docx", KEY)),
            ("answer_keys", ("ch02_answerkey_final.docx", key2)),
            ("answer_keys", ("ch09_answerkey_final.docx", KEY)),
        ],
    )
    assert res.status_code == 200, res.text
    body = res.json()
    by_src = {b["source"]: b for b in body["builds"]}
    # ch01: 4 questions, 4 answers → built
    assert by_src["ch01.rtf"]["built"] and by_src["ch01.rtf"]["answered"] == 4
    assert (by_src["ch01.rtf"]["source_count"], by_src["ch01.rtf"]["key_count"]) == (4, 4)
    assert by_src["ch01.rtf"]["answers_included"]
    # ch02: key has 1 answer for 4 questions → built WITHOUT answers + Word error report
    assert by_src["ch02.rtf"]["built"] and not by_src["ch02.rtf"]["answers_included"]
    assert by_src["ch02.rtf"]["key_count"] == 1
    assert by_src["ch02.rtf"]["error_report"] == "demo2028_tx_ch02_COUNT_ERROR.docx"
    # ch03: no key → built without answers + error report
    assert by_src["ch03.rtf"]["built"] and not by_src["ch03.rtf"]["answers_included"] and by_src["ch03.rtf"]["key"] is None
    assert body["unused_keys"] == ["ch09_answerkey_final.docx"]
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(body["artifacts"]["zip_base64"])))
    assert set(z.namelist()) == {
        "demo2028_tx_ch01.docx", "demo2028_tx_ch02.docx", "demo2028_tx_ch03.docx",
        "errors/demo2028_tx_ch02_COUNT_ERROR.docx", "errors/demo2028_tx_ch03_COUNT_ERROR.docx",
        "EOC_Build_Report.xlsx",
    }
    ch02 = [p.text for p in docx.Document(io.BytesIO(z.read("demo2028_tx_ch02.docx"))).paragraphs]
    assert not any(t.startswith("*") for t in ch02)  # no answer marks
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(z.read("EOC_Build_Report.xlsx")))
    assert wb.sheetnames[0] == "Build log"


def test_endpoint_heading_map_and_heading_error_report(client):
    import json
    src = rtf(r"Recall and Application", r"\tab 1.\tab Q one? (1.1-1)", r"A.\tab a", r"B.\tab b")
    key = key_docx({"Textbook: Review Your Knowledge": ["B"]})
    files = [("source_files", ("ch01.rtf", src)), ("answer_keys", ("ch01_answerkey_final.docx", key))]
    # no mapping → heading error, built without answers, Word error report names the heading
    r = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": PREFIX}, files=files)
    b = r.json()["builds"][0]
    assert not b["answers_included"] and b["heading_errors"]
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r.json()["artifacts"]["zip_base64"])))
    rep = "\n".join(p.text for p in docx.Document(io.BytesIO(z.read("errors/demo2028_tx_ch01_COUNT_ERROR.docx"))).paragraphs)
    assert "headings do not match" in rep and "Recall and Application" in rep
    # with mapping → answers
    hm = json.dumps([{"source": "Recall and Application", "key": "Review Your Knowledge"}, {"source": "", "key": ""}])
    r = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": PREFIX, "heading_map": hm}, files=files)
    b = r.json()["builds"][0]
    assert b["answers_included"] and b["answered"] == 1 and b["mapped_headings"]


@pytest.mark.parametrize("bad", ["not json", '{"source": "a"}', '[{"source": "a"}]', '[{"source": "x", "key": "' + "y" * 200 + '"}]'])
def test_endpoint_rejects_malformed_heading_map(client, bad):
    r = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": PREFIX, "heading_map": bad},
                    files=[("source_files", ("ch01.rtf", SAMPLE))])
    assert r.status_code == 400


def test_endpoint_rejects_bad_input(client):
    r = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": "bad prefix"},
                    files=[("source_files", ("ch01.rtf", SAMPLE))])
    assert r.status_code == 400
    r = client.post("/api/v2/eoc-builder/build", data={"reference_prefix": PREFIX},
                    files=[("source_files", ("notes.pdf", b"%PDF"))])
    assert r.status_code == 400


# ── Matching tables, completion, short-answer options ───────────────────────

from app.domains.post_prod.eoc_builder.builder import BuildOptions, completion_fills, count_check  # noqa: E402

TABLE_SRC = rtf(
    r"Know and Understand",
    r"\tab 1.\tab {\i True or False?} Minor cuts do {\i not} need to be reported. (3.4)",
    r"{\i Match the proper fire extinguisher to each type of fire. (3.5)}",
    r"\tab 2.\tab Electrical fires \tab Class A extinguisher",
    r"\tab 3.\tab Wood, paper, and textile fires\tab Class B extinguisher",
    r"\tab 4.\tab Combustible metals\tab Class C extinguisher",
    r"\tab 5.\tab In the _____, OSHA uses pictograms. (3.6)",
    r"A.\tab HCS", r"B.\tab NFPA", r"C.\tab LOTO",
    r"Apply and Analyze",
    r"\tab 1.\tab Why is shop safety so important? (3.1)",
)
TABLE_KEY = key_docx({
    "Know and Understand": ["False (No matter how minor the injury may appear, report it.)",
                            "C. Class C extinguisher", "A. Class A extinguisher", "B. Class B extinguisher", "A. HCS"],
    "Apply and Analyze": ["Shop safety is important to prevent accidents."],
}, chapter_title="Chapter 3 Review Questions")


def build_opts(source, key, opts, prefix="mf2028_eoc", ch=3):
    ex = extract(read_rtf(source))
    k = read_answer_key(key, f"ch{ch:02d}_answerkey.docx")
    ok, *_ = count_check(ex, k, None, opts)
    log = BuildLog("src.rtf", "key", output_name(prefix, ch, 1), ch)
    answers = match_answers(ex, k, log, None, opts)
    data = build_docx(ex, answers, prefix, ch, log, options=opts)
    return ok, data, log


def test_table_matching_per_item_and_tf_key_with_explanation():
    ok, data, log = build_opts(TABLE_SRC, TABLE_KEY, BuildOptions(matching="per_item"))
    out = lines(data)
    assert ok and log.problems == []
    assert out[:3] == ["1.\tMinor cuts do not need to be reported.", "True", "*False"]  # "False (…)" read as False
    # each row = one question with the right-hand column as A–C options; LO from the "Match..." line
    assert out[out.index("2.\tElectrical fires") + 1:][:3] == ["A.\tClass A extinguisher", "B.\tClass B extinguisher", "*C.\tClass C extinguisher"]
    assert "3.\tWood, paper, and textile fires" in out
    assert out.count("Learning Outcome: 3.5") == 3
    # the next question keeps its own options (not swallowed into the matching set)
    i = out.index("5.\tIn the _____, OSHA uses pictograms.")
    assert out[i + 1:i + 4] == ["*A.\tHCS", "B.\tNFPA", "C.\tLOTO"]
    # Apply and Analyze (short answer) is left out: the chapter has objective questions
    assert not any("shop safety" in l for l in out)


def test_table_matching_combined_one_question():
    ok, data, log = build_opts(TABLE_SRC, TABLE_KEY, BuildOptions())  # fixed EOC style
    out = lines(data)
    i = out.index("2.\tMatch the proper fire extinguisher to each type of fire.")
    choices = ["Class A extinguisher", "Class B extinguisher", "Class C extinguisher"]

    def item(letter, text, star):
        return f"{letter}.\t{text} [[" + ", ".join(("*" if c == star else "") + c for c in choices) + "]]"

    assert out[i + 1:i + 4] == [item("A", "Electrical fires", "Class C extinguisher"),
                                item("B", "Wood, paper, and textile fires", "Class A extinguisher"),
                                item("C", "Combustible metals", "Class B extinguisher")]
    assert out[i + 4:i + 7] == ["Title: Match the proper fire extinguisher to each type of fire.",
                                "Learning Outcome: 3.5", "Reference: mf2028_eoc03_002"]
    assert "3.\tIn the _____, OSHA uses pictograms." in out  # the set takes one number
    assert log.kinds == {"TF": 1, "MATCH": 1, "MC": 1} and log.questions == 3
    issues = check_run([parse_docx(data, "mf2028_tx_ch03.docx")], "mf2028_eoc")
    assert [i for i in issues if i.severity == "error"] == []


COMP_SRC = rtf(
    r"Review Your Knowledge",
    r"\tab 1.\tab _____ development includes the changes to your body. (1.1-4)",
    r"\tab 2.\tab The process for finding a solution to a disagreement is called _____. (1.3-5)",
    r"\tab 3.\tab A(n) _____ view shows the inside of an object. (1.2-1)",
    r"\tab 4.\tab The _____ and the _____ are both measured. (1.2-2)",
    r"\tab 5.\tab {\i True or False?} Body language is a type of nonverbal communication. (1.3-1)",
)
COMP_KEY = key_docx({"Review Your Knowledge": [
    "Physical", "conflict resolution", "cutting-plane or cutting plane", "weight; thickness", "True"]})


def test_completion_answers_go_into_the_blank():
    ok, data, log = build_opts(COMP_SRC, COMP_KEY, BuildOptions(), prefix="elc2028_eoc", ch=1)
    out = lines(data)
    assert ok and log.problems == [] and log.kinds == {"COMP": 4, "TF": 1}
    assert out[:4] == ["1.\t[[Physical]] development includes the changes to your body.",
                       "Title: _____ development includes the changes to your body.",
                       "Learning Outcome: 1.1-4", "Reference: elc2028_eoc01_001"]
    assert "2.\tThe process for finding a solution to a disagreement is called [[conflict resolution]]." in out
    assert "3.\tA(n) [[cutting-plane, cutting plane]] view shows the inside of an object." in out
    assert "4.\tThe [[weight]] and the [[thickness]] are both measured." in out
    assert not any(l.startswith("Shuffle") for l in out)
    issues = check_run([parse_docx(data, "elc2028_tx_ch01.docx")], "elc2028_eoc")
    assert [i for i in issues if i.severity == "error"] == []


def test_completion_fills():
    assert completion_fills("weight/thickness.", 1) == (["weight, thickness"], True)
    assert completion_fills("a; b", 2) == (["a", "b"], True)
    assert completion_fills("one answer", 2) == (["one answer"], False)


def test_short_answer_options_always_and_solution_prefix():
    assert BuildOptions() == BuildOptions(matching="combined", solution_prefix=True, short_answers="auto")
    opts = BuildOptions(matching="per_item", short_answers="always")
    ok, data, log = build_opts(TABLE_SRC, TABLE_KEY, opts)
    out = lines(data)
    assert ok
    i = out.index("6.\tWhy is shop safety so important?")
    assert out[i + 1] == "Solution: Shop safety is important to prevent accidents."


def _nested_key(rows):
    """rows: (level, text) list items under one 'Apply Your Knowledge' heading."""
    d = docx.Document()
    d.add_paragraph("Apply Your Knowledge", style="Heading 2")
    for level, text in rows:
        d.add_paragraph(text, style="List Number" if level == 1 else "List Number 2")
    buf = io.BytesIO(); d.save(buf)
    return read_answer_key(buf.getvalue(), "cdev2028_ch05_txtanskey.docx")


def test_key_sub_answers_grouped_or_split():
    # cdev ch05: empty "2." with "1) B, C, F" / "2) A, D, E" under it = one grouped answer
    key = _nested_key([(1, "A"), (1, ""), (2, "B, C, F"), (2, "A, D, E"), (1, "B"), (1, "A")])
    e = key.sections[0].entries
    assert [(x.position, x.kind) for x in e] == [(1, "MC"), (2, "GROUPS"), (3, "MC"), (4, "MC")]
    assert e[1].raw == "1) B, C, F; 2) A, D, E" and key.sections[0].answerable == 4
    # cdev ch02: one letter per sub-answer = the items of a matching set, kept separate
    key = _nested_key([(1, "C"), (1, ""), (2, "B"), (2, "D"), (2, "A"), (2, "C"), (1, "A")])
    assert [(x.position, x.kind, x.letter) for x in key.sections[0].entries] == [
        (1, "MC", "C"), (2, "MC", "B"), (3, "MC", "D"), (4, "MC", "A"), (5, "MC", "C"), (6, "MC", "A")]


def test_grouped_key_answer_left_without_star_and_reported():
    src = rtf(
        r"Apply Your Knowledge",
        r"\tab 1.\tab Pick one. (5.1-2)", r"A.\tab One", r"B.\tab Two",
        r"\tab 2.\tab Categorize the following as dominant or recessive. (5.2-1)",
        r"A.\tab Green eyes", r"B.\tab Blue eyes", r"C.\tab Right-handedness", r"D.\tab Left-handedness",
        r"\tab 3.\tab Pick another. (5.2-3)", r"A.\tab One", r"B.\tab Two",
    )
    key = _nested_key([(1, "A"), (1, ""), (2, "B, C"), (2, "A, D"), (1, "B")])
    ex = extract(read_rtf(src))
    ok, s_n, k_n, _ = count_check(ex, key)
    assert ok and (s_n, k_n) == (3, 3)
    log = BuildLog("ch05.rtf", "k", output_name(PREFIX, 5, 1), 5)
    answers = match_answers(ex, key, log)
    assert sorted(answers) == [1, 3]
    assert any("Q2" in p and "1) B, C; 2) A, D" in p for p in log.problems)
    out = lines(build_docx(ex, answers, PREFIX, 5, log))
    i = out.index("2.\tCategorize the following as dominant or recessive.")
    assert not any(l.startswith("*") for l in out[i + 1:i + 5])


def test_draft_eoc_lines_in_source_are_ignored():
    src = rtf(
        r"Review Your Knowledge",
        r"1.\tab What is not a major goal of adulthood?",
        r"Title: What is not a major goal of adulthood?",
        r"Learning Outcome: 1.2-5",
        r"Reference: elc2028_eoc01_003",
        r"A.\tab To gain independence", r"B.\tab To accumulate possessions",
        r"2.\tab The group of traits that make you unique are called heredity.",
        r"True", r"False",
        r"Learning Outcome: 1.1-1",
    )
    ex = extract(read_rtf(src))
    assert ex.sections == ["Review Your Knowledge"]
    assert [(q.kind, q.lo, len(q.options)) for q in ex.questions] == [("MC", "1.2-5", 2), ("TF", "1.1-1", 0)]


def test_validator_matching_and_completion_rules():
    def check(lines_):
        d = docx.Document()
        for l in lines_:
            d.add_paragraph(l)
        buf = io.BytesIO(); d.save(buf)
        return [(i.rule, i.severity) for i in check_run([parse_docx(buf.getvalue(), "x_tx_ch01.docx")], PREFIX)
                if i.severity == "error"]

    tail = ["Title: Match each item.", "Learning Outcome: 1.1", f"Reference: {PREFIX}01_001"]
    good = ["1.\tMatch each item.", "A.\tone [[*x, y]]", "B.\ttwo [[x, *y]]"] + tail
    assert check(good) == []
    assert ("M1", "error") in check(["1.\tMatch each item.", "A.\tone [[*x, *y]]", "B.\ttwo [[x, *y]]"] + tail)
    assert ("M1", "error") in check(["1.\tMatch each item.", "A.\tone [[*x, y]]", "B.\ttwo [[x, *z]]"] + tail)
    assert ("SH3", "error") in check(["1.\tMatch each item.", "A.\tone [[*x, y]]", "B.\ttwo [[x, *y]]", "Shuffle: True"] + tail)
    comp_tail = ["Title: A _____ test.", "Learning Outcome: 1.1", f"Reference: {PREFIX}01_001"]
    assert check(["1.\tA [[short]] test."] + comp_tail) == []
    assert ("C1", "error") in check(["1.\tA [[ ]] test."] + comp_tail)


# ── WWYC feedback: underlined blanks, character-style italics, broken LO ────

UL_SRC = rtf(
    r"Lesson 24.1 Review",
    r"\tab 1.\tab Each of the following is a focus of technology {\i except}{\ul      }. (24.1-1)",
    r"A.\tab using tools", r"B.\tab making things work", r"C.\tab understanding", r"D.\tab identifying problems",
    r"\tab 2.\tab The acronym STEM stands for{\ul \tab\tab}. (24.1-3)",
    r"A.\tab one", r"B.\tab two", r"C.\tab three", r"D.\tab four",
    r"\tab 3.{\ul \tab\tab} is sexual abuse by a relative. (24.1-2)",
    r"A.\tab Neglect", r"B.\tab Incest", r"C.\tab Molestation", r"D.\tab Injury",
    r"\tab 4.\tab{\ul     }{\ul\i    } questions promote discussion. (24.1-3)",
    r"A.\tab Single-answer", r"B.\tab Open-ended", r"C.\tab Review", r"D.\tab Reflection",
    r"\tab 5.\tab Read the {\ul Safety Rules} first. Which rule is first? (24.1-4)",
    r"A.\tab one", r"B.\tab two", r"C.\tab three", r"D.\tab four",
)
UL_KEY = key_docx({"Lesson 24.1 Review": ["C", "C", "B", "B", "A"]}, chapter_title="Chapter 24")


def test_underlined_blanks_become_underscores():
    ex = extract(read_rtf(UL_SRC))
    stems = [q.stem for q in ex.questions]
    assert stems == [
        "Each of the following is a focus of technology except _____.",
        "The acronym STEM stands for _____.",
        "_____ is sexual abuse by a relative.",   # question starting with a blank is kept
        "_____ questions promote discussion.",    # two underlined pieces = one blank
        "Read the Safety Rules first. Which rule is first?",
    ]
    assert [len(q.options) for q in ex.questions] == [4] * 5
    assert [q.lo for q in ex.questions] == ["24.1-1", "24.1-3", "24.1-2", "24.1-3", "24.1-4"]
    # italics kept; an underlined word stays underlined; the blank itself is plain
    q1 = ex.questions[0].runs
    assert any(r.italic and r.text.strip() == "except" for r in q1)
    assert not any(r.underline for r in q1)
    assert any(r.underline and r.text == "Safety Rules" for r in ex.questions[4].runs)


def test_underlined_blanks_build_with_title_and_answers():
    key = read_answer_key(UL_KEY, "wwyc2028_ch24_txtanswerkey.docx")
    ex = extract(read_rtf(UL_SRC))
    log = BuildLog("ch24.rtf", "k", output_name(PREFIX, 24, 1), 24)
    answers = match_answers(ex, key, log)
    assert len(answers) == 5 and log.problems == []
    out = lines(build_docx(ex, answers, PREFIX, 24, log))
    assert "3.\t_____ is sexual abuse by a relative." in out
    assert "Title: _____ is sexual abuse by a relative." in out
    assert "Title: The acronym STEM stands for _____." in out
    issues = check_run([parse_docx(build_docx(ex, answers, PREFIX, 24, log), output_name(PREFIX, 24, 1))], PREFIX)
    assert [i for i in issues if i.severity == "error"] == []


def test_character_style_italic_is_kept():
    head = (r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0 Times;}}"
            r"{\stylesheet{\s0 Normal;}{\*\cs15 \additive \i \sbasedon10 Emphasis;}{\*\cs16 \additive \b\i0 Strong;}}")
    body = r"\tab 1.\tab Each is a focus {\cs15 except} this {\cs16 one}. (24.1-1)\par "
    paras = read_rtf((head + body + "}").encode("latin-1"))
    runs = paras[0].runs
    assert any(r.italic and r.text == "except" for r in runs)
    assert any(r.bold and not r.italic and r.text == "one" for r in runs)
    # direct \i0 after the style wins
    paras = read_rtf((head + r"{\cs15\i0 plain}\par }").encode("latin-1"))
    assert not paras[0].runs[0].italic


def test_docx_italic_from_character_style_is_kept():
    from docx.enum.style import WD_STYLE_TYPE
    from app.domains.post_prod.eoc_builder.rtf_reader import read_docx
    d = docx.Document()
    st = d.styles.add_style("Ital", WD_STYLE_TYPE.CHARACTER)
    st.font.italic = True
    p = d.add_paragraph("1.\tEach is a focus ")
    p.add_run("except", style="Ital")
    buf = io.BytesIO(); d.save(buf)
    runs = read_docx(buf.getvalue())[0].runs
    assert any(r.italic and r.text == "except" for r in runs)


def test_broken_learning_outcome_is_reported():
    src = rtf(
        r"Lesson 25.2 Review",
        r"\tab 1.\tab Which category is reflected in this routine? (, 25.2-2)",
        r"A.\tab Democracy", r"B.\tab Gender",
    )
    ex = extract(read_rtf(src))
    key = read_answer_key(key_docx({"Lesson 25.2 Review": ["A"]}, "Chapter 25"), "x_ch25_txtanswerkey.docx")
    log = BuildLog("ch25.rtf", "k", output_name(PREFIX, 25, 1), 25)
    match_answers(ex, key, log)
    assert any("Learning Outcome looks broken" in p for p in log.problems)
