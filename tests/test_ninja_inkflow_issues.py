"""Ninja Inkflow Technical Edit issues (AMA style): one test per reported case.

Sentences are taken from the QA screenshots (Ninja Inkflow Error_Screenshots.docx).
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import docx
import pytest
from docx.oxml import parse_xml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "processing"))

from manuscript_core.analyzer import _run_all_rules  # noqa: E402
from manuscript_core.extractor import Segment, build_segment_mask, paragraph_text_fmt  # noqa: E402
from manuscript_core.rules import ce_rules  # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
AMA = {14: 2, 6: 1, 139: 1, 13: 1, 5: 1, 133: 1, 138: 1, 117: 2, 126: 1, 7: 5, 30: 1}


def decide(text: str, cfg: dict, *, source: str = "body", exclude: str = "", fmt: list[str] | None = None):
    seg = Segment(chapter_index=1, chapter_name="ch", source=source, para_index=0, text=text,
                  mask=[True] * len(text) if exclude and exclude != "caption" else build_segment_mask(text),
                  region="table" if source == "table" else "body", excluded=bool(exclude), exclude_reason=exclude,
                  fmt=fmt or [])
    resolved = ce_rules.resolve_ce_config([], {str(k): {"option": o, "enabled": True} for k, o in cfg.items()})
    out = []
    for f in _run_all_rules(seg):
        d = f.to_dict()
        if not set(d.get("ce_rule_nos") or [d.get("ce_rule_no")]) & set(cfg):
            continue
        c = ce_rules.choose_replacement(d["surface"], d["ce_rule_no"], d["option_replacements"], resolved=resolved,
                                        ce_steps=d.get("ce_steps"), option_formats=d.get("option_formats"),
                                        current_format=d.get("current_format"))
        out.append({"rule": d["rule_id"], "rules": d["ce_rule_nos"], "surface": d["surface"],
                    "status": c["status"], "fix": c["suggestion"], "format": c.get("format")})
    return out


def fixes(text: str, cfg: dict, **kw) -> dict[str, str | None]:
    return {r["surface"]: r["fix"] for r in decide(text, cfg, **kw) if r["status"] == "error"}


# 1. In-line list markers keep their own ordinal
def test_list_markers_follow_their_own_position():
    got = fixes("development are ( a) the effects of exercise, and b) the influence of activity.", {117: 2})
    assert got == {"( a)": "(1)", "b)": "(2)"}
    got = fixes("development are (1) the effects of exercise, and (2) the influence of activity.", {117: 1})
    assert got == {"(1)": "(a)", "(2)": "(b)"}


# 3. Ranges with % in running text and in parentheses
def test_percent_ranges_found_in_text_and_parentheses():
    assert fixes("approximately 6-7% used marijuana", AMA) == {"6-7%": "6% to 7%"}
    assert fixes("approximately 6- 7% used it", AMA) == {"6- 7%": "6% to 7%"}
    assert fixes("rates were low (6- 7%) overall", AMA) == {"6- 7%": "6%–7%"}


# 4. "3 to 5": one combined finding carrying every rule, the same on every occurrence
def test_same_range_gets_the_same_combined_finding_each_time():
    rows = decide("(e.g., 3 to 5 hours) daily; for a young child (3 to 5 years) and 3 to 5 patients", AMA)
    ranges = [r for r in rows if r["rule"] == "quantity_range"]
    assert [r["surface"] for r in ranges] == ["3 to 5 hours", "3 to 5 years", "3 to 5"]
    assert all(14 in r["rules"] for r in ranges)
    assert 13 in ranges[2]["rules"]  # a range without a unit also carries the number style
    assert not [r for r in rows if r["rule"].startswith("num_")]


# 6. "bone" with a tracked insertion or soft hyphen is not "one"
def test_word_split_by_tracked_insertion_or_soft_hyphen_is_whole():
    d = docx.Document()
    p = d.add_paragraph()
    p._p.append(parse_xml(f'<w:ins xmlns:w="{W}" w:id="1" w:author="a"><w:r><w:t>b</w:t></w:r></w:ins>'))
    p._p.append(parse_xml(f'<w:r xmlns:w="{W}"><w:t xml:space="preserve">one­ density</w:t></w:r>'))
    text, fmt = paragraph_text_fmt(p)
    assert text == "bone density" and len(fmt) == len(text)
    assert not [r for r in decide(text, {13: 1}) if r["surface"].lower() == "one"]


# 7. Name–date citation years are not list markers
def test_citation_years_are_not_list_markers():
    text = "The CDC (2020) indicates 58% are breastfed. The AAP ( 2016) recommends it (Jones, 2009, 2) too."
    assert not [r for r in decide(text, {117: 1}) if r["rule"].startswith("list_")]


# 8. "1)" without "(" gets the list-marker fix, never 1 -> one
def test_closing_paren_list_marker_gets_list_fix_not_number_style():
    rows = decide("This is the addition of 1) unoccupied play [child appears], and 2) onlooker.", {117: 2, 13: 1})
    assert {r["surface"]: r["fix"] for r in rows if r["status"] == "error"} == {"1)": "(1)", "2)": "(2)"}
    assert not [r for r in rows if r["rule"].startswith("num_")]


# 10 / 23. Words with no number are plain English: never highlighted, never changed
@pytest.mark.parametrize("text", ["a smaller percentage of children", "important factors in the degree of",
                                  "more than their peers", "greater than expected", "the Celsius scale"])
def test_words_without_a_number_are_not_findings(text):
    assert decide(text, {6: 1, 7: 5, 30: 1, 5: 1}) == []


def test_words_with_a_number_are_still_checked():
    assert fixes("we saw more than 5 visits", {7: 5}) == {}  # option 5: words in running text are right
    assert fixes("we saw more than 5 visits", {7: 4}) == {"more than ": ">"}


# 11. Caption label run into the text
def test_caption_label_without_space_is_caught():
    got = fixes("Figure 14.2Parental beliefs and attitudes toward a healthy lifestyle.", {76: 1}, exclude="caption")
    assert got == {"Figure 14.2": "Figure 14.2 "}


# 13 / 17. per <-> virgule, both ways
@pytest.mark.parametrize("opt,text,expect", [
    (1, "a blood volume of 85 milliliters per kilogram", {"85 milliliters per kilogram": "85 mL/kg"}),
    (1, "the dose was 80 mL per kg daily", {"80 mL per kg": "80 mL/kg"}),
    (2, "a rate of 60 per minute", {"60 per minute": "60/min"}),
    (4, "a rate of 60/min", {"60/min": "60 per minute"}),
    (4, "a dose of 80 mL/kg", {"80 mL/kg": "80 mL per kg"}),
])
def test_per_and_slash(opt, text, expect):
    assert fixes(text, {133: opt}) == expect


# 15. (see Ch 9) -> (see Chapter 9), and no stray list/number findings on "9"
def test_chapter_abbreviation():
    rows = decide("as is imaging (see Ch 9).", {126: 1, 117: 1, 13: 1})
    assert [(r["surface"], r["fix"]) for r in rows if r["status"] == "error"] == [("Ch 9", "Chapter 9")]


# 16. A number that opens a sentence is spelled out AND capitalised
def test_number_at_sentence_start_is_capitalised():
    assert fixes("There were five groups. 4 patients were transferred.", {13: 1}) == {"4": "Four"}
    assert fixes("4 patients were transferred to the unit.", {13: 1}) == {"4": "Four"}


# 18. p value style (case + italic)
def test_p_value_style_case_and_italics():
    text = "The result was significant (p = .03)."
    fmt = [""] * len(text)
    fmt[text.index("p =")] = "i"
    by_opt = {o: decide(text, {142: o}, fmt=fmt)[0] for o in (1, 2, 3, 4)}
    assert (by_opt[1]["status"], by_opt[1]["fix"], by_opt[1]["format"]) == ("error", "P", {"italic": True})
    assert by_opt[2]["status"] == "compliant"
    assert (by_opt[4]["status"], by_opt[4]["fix"], by_opt[4]["format"]) == ("error", "p", {"italic": False})


# 19. mm Hg <-> mmHg, also inside a range
def test_pressure_unit():
    assert fixes("BP was 120 mmHg at rest", {143: 1}) == {"mmHg": "mm Hg"}
    assert fixes("BP of 130-140 mmHg at rest", {143: 1, 14: 2}) == {"130-140 mmHg": "130 to 140 mm Hg"}


# 20. Replace with nothing (delete)
def test_delete_option_is_an_empty_replacement():
    rows = decide("Give Tylenol® daily.", {43: 1})
    assert [(r["surface"], r["status"], r["fix"]) for r in rows] == [("®", "error", "")]


# 21. Figure part labels: bold / parentheses variants
def test_figure_part_label_bold_options():
    cap = "Figure 5.1 Block. A. Two-to-one block with a narrow QRS (B) pacing."
    fmt = [""] * len(cap)
    fmt[cap.index("A.")] = "b"
    rows = {o: {r["surface"]: (r["status"], r["fix"], r["format"]) for r in decide(cap, {114: o}, exclude="caption", fmt=fmt)}
            for o in (4, 6)}
    assert rows[4]["(B)"] == ("error", "(B)", {"bold": True})
    assert rows[6]["A."][0] == "compliant" and rows[6]["(B)"] == ("error", "B", {"bold": True})


# 22. References tagged REF-U between <ref-open> / <ref-close> are never checked
def test_reference_block_with_ref_u_style_is_excluded(tmp_path):
    from manuscript_core.extractor import extract_segments
    d = docx.Document()
    d.add_paragraph("Body text with 3 to 5 hours of play.")
    d.add_paragraph("<ref-open>")
    for t in ("Ibrahim, K. (2019). Resistance. Urology Nursing Review, 7(1), 22-30.",
              "Lee, A. (2017). Mortality. Journal of Hospital Medicine, 12(1), 1-9.<ref-close>"):
        d.add_paragraph(t)
    d.add_paragraph("After the references, 4 patients returned.")
    path = tmp_path / "refs.docx"
    d.save(path)
    segs = extract_segments(str(path), chapter_index=1, chapter_name="ch")
    regions = {s.text[:12]: (s.region, s.excluded) for s in segs}
    assert regions["Ibrahim, K. "] == ("references", True)
    assert regions["Lee, A. (201"] == ("references", True)  # last reference on the <ref-close> line
    assert regions["After the re"][0] == "body"


# 2. Saved fixes keep formatting; small caps survive; the green display colour never leaks
def test_save_keeps_formatting_and_drops_review_colours():
    import lxml.html
    from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
    from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine

    d = docx.Document()
    d.add_paragraph("Value 25% here")
    fd, docx_path = tempfile.mkstemp(suffix=".docx")
    os.close(fd)
    try:
        d.save(docx_path)
        root = lxml.html.fromstring(DocxToXhtmlRunsEngine().convert(docx_path))
        p = root.xpath("//p")[0]
        for c in list(p):
            p.remove(c)
        p.text = "Rate "
        for frag in lxml.html.fragments_fromstring(
                '<em><del data-author="Ed" class="tc-delete">25%</del>'
                '<ins data-author="Ed" class="tc-insert" style="color: rgb(21, 128, 61)">25 percent</ins></em>'
                ' and <strong><sup>2</sup></strong> at <span style="font-variant: small-caps">am</span> end'):
            if isinstance(frag, str):
                p.text += frag
            else:
                p.append(frag)
        html_path = docx_path + ".html"
        Path(html_path).write_text(lxml.html.tostring(root, encoding="unicode"), encoding="utf-8")
        XhtmlToDocxDeltaEngine().convert(html_path, docx_path, username="Ed")
        xml = zipfile.ZipFile(docx_path).read("word/document.xml").decode()
        ins = re.search(r"<w:ins\b.*?</w:ins>", xml).group(0)
        assert "<w:i/>" in ins and "w:color" not in ins and "25 percent" in ins
        assert re.search(r"<w:b/><w:vertAlign w:val=\"superscript\"/></w:rPr><w:t>2</w:t>", xml)
        assert re.search(r"<w:smallCaps/></w:rPr><w:t>am</w:t>", xml)
        assert not re.search(r"<w:smallCaps/></w:rPr><w:t xml:space=\"preserve\"> end", xml)
    finally:
        for f in (docx_path, docx_path + ".html"):
            if os.path.exists(f):
                os.remove(f)


# 24 / 25. Decisions survive re-scans; undo brings the finding back
def test_decisions_by_stable_fingerprint(tmp_path, monkeypatch):
    from app.services import te_decisions_service as dec
    monkeypatch.setattr(dec, "UPLOADS_DIR", tmp_path)
    f1 = {"rule_id": "num_single_numeral", "surface": "4", "context": "… shift. ⟪4⟫ patients were …"}
    f2 = {"rule_id": "range_hyphen", "surface": "6-7", "context": "about ⟪6-7⟫ used"}
    fp1 = dec.fingerprint(f1)
    # same point after an edit elsewhere in the chapter (positions moved, context the same)
    assert dec.fingerprint(dict(f1, match_start=999)) == fp1
    dec.record(5, [{"fingerprint": fp1, "action": "ignored"}])
    kept, hidden = dec.annotate(5, [dict(f1), dict(f2)])
    assert hidden == 1 and [k["surface"] for k in kept] == ["6-7"]
    dec.remove(5, [fp1])
    kept, hidden = dec.annotate(5, [dict(f1)])
    assert hidden == 0 and kept[0]["decision"] is None


# F2 / G3 / E7 endpoints: re-check paragraphs on the current text, decisions round trip
def test_recheck_and_decisions_endpoints(auth_cookie_client, editor_user, file_record, tmp_path, monkeypatch):
    from app.services import te_decisions_service as dec
    monkeypatch.setattr(dec, "UPLOADS_DIR", tmp_path)
    client = auth_cookie_client(editor_user)
    base = f"/api/v2/files/{file_record.id}/technical-review"

    res = client.post(f"{base}/recheck", json={"paragraphs": [
        {"para_index": 3, "text": "Rates were approximately 6-7% and 4 patients left. (see Ch 9)."}]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["para_indexes"] == [3]
    by_rule = {f["rule_id"]: f for f in body["findings"]}
    assert "quantity_range" in by_rule and by_rule["quantity_range"]["para_index"] == 3
    fp = by_rule["quantity_range"]["fingerprint"]

    assert client.post(f"{base}/decisions", json={"items": [{"fingerprint": fp, "action": "ignored"}]}).status_code == 200
    again = client.post(f"{base}/recheck", json={"paragraphs": [
        {"para_index": 3, "text": "Rates were approximately 6-7% and 4 patients left. (see Ch 9)."}]}).json()
    assert "quantity_range" not in {f["rule_id"] for f in again["findings"]}  # stays ignored

    assert client.request("DELETE", f"{base}/decisions", json={"fingerprints": [fp]}).status_code == 200
    third = client.post(f"{base}/recheck", json={"paragraphs": [
        {"para_index": 3, "text": "Rates were approximately 6-7% and 4 patients left. (see Ch 9)."}]}).json()
    assert "quantity_range" in {f["rule_id"] for f in third["findings"]}  # undo brings it back
    assert client.get(f"{base}/decisions").json() == {"decisions": {}}


# Front matter between <front> and <body> (chapter opener + contents list) is never checked,
# even though <CN> / <CT> tags sit inside it.
def test_front_block_until_body_is_not_checked(tmp_path):
    from manuscript_core.analyzer import _run_all_rules as run_all
    from manuscript_core.extractor import extract_segments
    d = docx.Document()
    for t in ("<front>", "<CN>Chapter", "<CT>Diagnostic Testing", "<COUT>",
              "Overview of Laboratory and Diagnostic Testing / 2", "The Diagnostic Testing Model / 2",
              "<H1>Not a heading here / 4", "</COUT>", "<body>",
              "<H1>Overview of Laboratory and Diagnostic Testing",
              "We saw 4 patients and rates of 6-7% here."):
        d.add_paragraph(t)
    path = tmp_path / "front.docx"
    d.save(path)
    segs = extract_segments(str(path), chapter_index=1, chapter_name="ch")
    region = {s.text: s.region for s in segs}
    assert region["<CN>Chapter"] == "front"
    assert region["Overview of Laboratory and Diagnostic Testing / 2"] == "front"
    assert region["<H1>Not a heading here / 4"] == "front"
    assert region["We saw 4 patients and rates of 6-7% here."] == "body"
    front_findings = [f for s in segs if s.region == "front" for f in run_all(s) if f.ce_rule_no]
    assert front_findings == []
    body = [f for s in segs if s.region == "body" for f in run_all(s) if f.ce_rule_no]
    assert any(f.rule_id == "quantity_range" for f in body)


# Time units in tables follow "Specific preferences in Tables" of the style sheet
# (AMA: year y, month mo, week wk, day d, hour h, minute min, second s).
@pytest.mark.parametrize("cell, want", [
    ("6 months", "6 mo"), ("1 yr", "1 y"), ("1 year", "1 y"), ("2 wks", "2 wk"), ("3 days", "3 d"),
    ("12 hrs", "12 h"), ("12hrs", "12 h"), ("30 mins", "30 min"), ("4 hours", "4 h"),
    ("45 sec", "45 s"), ("20 seconds", "20 s"), ("3-5 hrs", "3–5 h"), ("3 to 5 days", "3–5 d"),
])
def test_time_units_in_tables_are_abbreviated(cell, want):
    got = [r for r in decide(cell, {**AMA, 4: 1, 1: 1}, source="table") if r["status"] == "error"]
    assert [(r["surface"], r["fix"]) for r in got] == [(cell, want)]


@pytest.mark.parametrize("cell", ["45 s", "6 mo", "12 h", "Table 3", "2 wk"])
def test_house_time_units_in_tables_are_left_alone(cell):
    assert [r for r in decide(cell, {**AMA, 4: 1, 1: 1}, source="table") if r["status"] == "error"] == []


def test_time_units_in_running_text_are_not_abbreviated():
    got = fixes("Patients were seen at 6 months and 3 days after surgery.", {**AMA, 4: 1})
    assert got == {}


def test_sheet_abbreviations_override_the_table_set():
    from manuscript_core.rules.profile_rules import adjust_findings
    seg = Segment(chapter_index=1, chapter_name="ch", source="table", para_index=0, text="12 hrs",
                  mask=build_segment_mask("12 hrs"), region="table")
    d = [f.to_dict() for f in _run_all_rules(seg)]
    adjust_findings(d, {"unit_style": {"abbreviations": {"hour": "hr"}}})  # Springer: hour -> hr
    resolved = ce_rules.resolve_ce_config([], {"4": {"option": 1, "enabled": True}})
    (f,) = [f for f in d if f["rule_id"] == "quantity_time"]
    c = ce_rules.choose_replacement(f["surface"], f["ce_rule_no"], f["option_replacements"], resolved=resolved,
                                    ce_steps=f.get("ce_steps"))
    assert c["suggestion"] == "12 hr"


def test_capital_mu_in_sheet_means_micro():
    from manuscript_core.parsers.lww_sheet import SpecRow, _unit_preferences
    row = SpecRow(section="Unit preferences", label="micrometer", house="Μm", book_specific="")

    class Ctx:
        profile: dict = {}
    ctx = Ctx()
    _unit_preferences("Μm", "μm", row, ctx)
    assert ctx.profile["unit_style"]["preferred"]["micrometer"] == "μm"


def test_table_time_unit_keeps_no_break_space():
    got = fixes("50 yr", {**AMA, 4: 1}, source="table")
    assert got == {"50 yr": "50 y"}
