"""EC Tool: Giusti 5e chapters → WK MS / Art / Permissions Log (baseline from the approved prototype)."""

from __future__ import annotations

import io
import math
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from app.domains.post_prod.ec_tool.compare import compare
from app.domains.post_prod.ec_tool.extract import ITEM_TYPES, analyze_files, figure_parts, join_authors
from app.domains.post_prod.ec_tool.router import TEMPLATE_PATH
from app.domains.post_prod.ec_tool.xlsx_patch import fill_template

FIX = Path(__file__).parent / "fixtures" / "ec_tool"


@pytest.fixture(scope="module")
def chapters():
    return {c["n"]: c for c in analyze_files(sorted((FIX / "input").glob("*.docx")))}


@pytest.fixture(scope="module")
def built(chapters):
    return fill_template(TEMPLATE_PATH.read_bytes(), list(chapters.values()))


@pytest.fixture(scope="module")
def comparison(chapters):
    return compare(list(chapters.values()), (FIX / "expected_giusti5e.xlsx").read_bytes())


def test_all_twelve_chapters_found(chapters):
    assert sorted(chapters) == [1, 4, 8, 10, 21, 36, 37, 43, 77, 94, 103, 106]
    assert all(not c["errors"] for c in chapters.values())


def test_ch1_values(chapters):
    c = chapters[1]
    assert c["title"] == "Philosophy of Osteopathic Medicine"
    assert (c["refs"], c["tables"], c["boxes"], c["item1_label"]) == (51, 2, 3, "Boxes")
    assert isinstance(c["msp"], int) and c["msp"] == math.ceil(c["words"] / 250)


def test_title_author_and_reference_fallbacks(chapters):
    assert chapters[43]["title"].startswith("Clinical Assessment")  # from <TITLE>
    assert chapters[94]["refs"] > 0  # untagged "References" heading
    assert chapters[36]["author"] == "Karen Snider and Adrian L. Woolley"


def test_ch4_photos(chapters):
    photos = [p for p in chapters[4]["perms"] if p["type"] == "Photo"]
    assert [p["num"] for p in photos] == ["4.1", "4.2", "4.3"]
    for p, site in zip(photos, ["stillpointcst", "johnwernham", "drjohndiamond"]):
        assert site in p["credit"]


def test_ch8_box_credit_and_figure_parts(chapters):
    box = next(p for p in chapters[8]["perms"] if p["type"] == "Box" and p["num"] == "8.1")
    assert box["credit"].startswith("Compiled in part from")
    assert chapters[8]["art"][0]["label"] == "8.1 A-D"


def test_helpers():
    assert figure_parts("Figure 8.1. A. Flexion. B. Extension. C. Left. D. Right.") == " A-D"
    assert join_authors(["Denise K. Burns, D.O., F, A.A.O.", "Mary Banihashem, DO"]) == "Denise K. Burns and Mary Banihashem"


def test_item_types_in_lookup(chapters):
    assert all(p["type"] in ITEM_TYPES for c in chapters.values() for p in c["perms"])


def test_baseline_against_expected_log(comparison):
    cells = [c for c in comparison["cells"] if c["field"] != "MSP"]
    assert sum(c["ok"] for c in cells) >= 67
    s = comparison["perm_stats"]
    assert s["expected"] == 123 and s["found"] >= 101 and s["credit_match"] >= 95
    assert sum(f["ok"] for f in comparison["figs"]) >= 7


def test_ch1_figure_credits_match_expected(comparison):
    rows = {p["num"]: p for p in comparison["perms"] if p["ch"] == 1 and p["type"] == "Figure"}
    for num in ("1.1", "1.2", "1.4", "1.5"):
        assert rows[num]["state"] == "ok", rows[num]


def test_xlsx_round_trip(built, chapters):
    data = built["xlsx"]
    s = built["sanity"]
    assert s == {**s, "dropdowns_kept": True, "recalc_on_open": True, "opens": True}
    assert s["external_links"] > 0 and s["custom_xml"] > 0
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert "xl/calcChain.xml" not in names
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb["Ch 1"]
    assert (ws["H1"].value, ws["H2"].value, ws["B7"].value) == (1, "Philosophy of Osteopathic Medicine", 51)
    assert wb["Look Up"]["A11"].value == "Photo"
    pl = wb["Permissions Log"]
    rows = [r for r in range(7, pl.max_row + 1) if pl.cell(r, 2).value is not None]
    assert len(rows) == sum(len(c["perms"]) for c in chapters.values())
    xml = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet" + _perm_sheet_no(data) + ".xml").decode()
    assert "'Look Up'!$A$5:$A$11" in xml


def test_edited_value_and_excluded_row_are_respected(chapters):
    edited = [dict(c) for c in chapters.values()]
    edited[0] = {**edited[0], "title": "Edited title", "perms": [{**p, "include": False} for p in edited[0]["perms"]],
                 "art": [{**a, "type": "4/c"} for a in edited[0]["art"]]}
    wb = openpyxl.load_workbook(io.BytesIO(fill_template(TEMPLATE_PATH.read_bytes(), edited)["xlsx"]))
    assert wb["Ch 1"]["H2"].value == "Edited title"
    assert wb["Ch 1"]["D26"].value == 1
    pl = wb["Permissions Log"]
    assert all(pl.cell(r, 2).value != 1 for r in range(7, pl.max_row + 1))


def test_book_details_and_preview(chapters):
    from app.domains.post_prod.ec_tool.xlsx_patch import Workbook

    book = {"updated": "2025-05-07", "title": "Foundations, 5e", "editor": "R. Giusti", "trim": "8 3/8 X 10 7/8",
            "msp_pp": "3", "chapters": "113", "budget": "1,776", "fm": "", "division": "Medical Education",
            "perm_updated": "2025-05-07", "perm_title": "Foundations, 5e", "isbn": "978-1-9751-9864-0", "pm": "x y",
            "refs_pp": "fifty"}
    r = fill_template(TEMPLATE_PATH.read_bytes(), list(chapters.values()), book, preview=True)
    out = Workbook(r["xlsx"])
    assert out.value("MS LOG", "D1") == "45784"  # Excel serial of 2025-05-07; the cell keeps its date format
    assert (out.value("MS LOG", "B3"), out.value("MS LOG", "B5"), out.value("MS LOG", "B7")) == ("Foundations, 5e", "R. Giusti", "8 3/8 X 10 7/8")
    assert (out.value("MS LOG", "E4"), out.value("MS LOG", "I4"), out.value("MS LOG", "I10")) == ("3", "113", "1776")
    assert out.value("MS LOG", "I7") is None  # empty field keeps the template's cell
    assert out.formula("MS LOG", "I8") is not None  # formula cells untouched
    assert (out.value("Permissions Log", "H1"), out.value("Permissions Log", "L3"), out.value("Permissions Log", "L4")) == ("Medical Education", "978-1-9751-9864-0", "x y")
    assert any("fifty" in w for w in r["warnings"])
    g = {s["name"]: s for s in r["grids"]["sheets"]}
    assert g["MS LOG"]["cells"]["D1"] == {**g["MS LOG"]["cells"]["D1"], "v": "5/7/2025", "w": 1}
    assert g["MS LOG"]["cells"]["A15"]["f"] == "='Ch 1'!H1"
    assert g["Ch 1"]["cells"]["H2"] == {"v": "Philosophy of Osteopathic Medicine", "w": 1}
    assert g["Permissions Log"]["cells"]["H1"]["bg"] == "#FFFF00"
    assert r["grids"]["other"] == [{"sheet": "Look Up", "cell": "A11", "value": "Photo"}]


def _perm_sheet_no(data: bytes) -> str:
    from app.domains.post_prod.ec_tool.xlsx_patch import Workbook

    return Workbook(data).sheet_path["Permissions Log"].rsplit("sheet", 1)[1].split(".")[0]


# ---- other WK house styles (Jensen / Penny / Rapuano conventions)

def test_caption_formats_and_callouts():
    from app.domains.post_prod.ec_tool.extract import captions

    rows = captions([
        "<T1>TABLE 5.1 ADVANTAGES AND DISADVANTAGES",
        "TABLE 1-1\u2003Collaborative learning",
        "<NBX-TTL>BOX\t5.2\tConversion from Fahrenheit",
        "FIGURE 1-2\u2002Stress is inevitable. (Courtesy of the American Institute of Stress.)",
        "Figure 4.1.1 Superficial punctate keratopathy.",
        "TABLE 12.1.1 Grading of Anterior Chamber Cells",
        "Table 8.7 compares nursing hypotheses",  # running-text callout
        "Table 21.10 describes common conditions",  # running-text callout
    ])
    assert [(r["kind"], r["num"]) for r in rows] == [
        ("Table", "5.1"), ("Table", "1-1"), ("Box", "5.2"), ("Figure", "1-2"), ("Figure", "4.1.1"), ("Table", "12.1.1")]


def test_citation_cross_check():
    from app.domains.post_prod.ec_tool.citations import analyze

    r = analyze([("FIGURE 1-1 Legend", True), ("FIGURE 1-3 Legend", True), ("See Figures 1-1 and 1-2.", False)])
    assert r["Figure"]["caption"] == {"1.1", "1.3"} and r["Figure"]["citation"] == {"1.1", "1.2"}


# ---- phase 2 rules (52-file test): a synthetic Word file, no client text

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _p(text: str = "", style: str | None = None, comment: str | None = None, ins: str = "", dele: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    run = f'<w:r><w:t xml:space="preserve">{_esc(text)}</w:t></w:r>' if text else ""
    if ins:
        run += f'<w:ins w:id="90" w:author="a" w:date="2026-01-01T00:00:00Z"><w:r><w:t xml:space="preserve">{_esc(ins)}</w:t></w:r></w:ins>'
    if dele:
        run += f'<w:del w:id="91" w:author="a" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>{_esc(dele)}</w:delText></w:r></w:del>'
    if comment is not None:
        run = (f'<w:commentRangeStart w:id="{comment}"/>{run}<w:commentRangeEnd w:id="{comment}"/>'
               f'<w:r><w:commentReference w:id="{comment}"/></w:r>')
    return f"<w:p>{ppr}{run}</w:p>"


def _table(rows: list[list[str]]) -> str:
    grid = "".join('<w:gridCol w:w="4000"/>' for _ in rows[0])
    body = "".join("<w:tr>" + "".join(f"<w:tc>{_p(c)}</w:tc>" for c in r) + "</w:tr>" for r in rows)
    return f"<w:tbl><w:tblPr/><w:tblGrid>{grid}</w:tblGrid>{body}</w:tbl>"


def _docx(path: Path, body: list[str], comments: dict[str, str] | None = None) -> Path:
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          + ('<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
             if comments else "") + "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>")
    drels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
             + ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>'
                if comments else "") + "</Relationships>")
    styles = (f'<?xml version="1.0" encoding="UTF-8"?><w:styles {_W}>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="ref"><w:name w:val="ref"/></w:style></w:styles>')
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {_W}><w:body>{"".join(body)}<w:sectPr/></w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/_rels/document.xml.rels", drels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        if comments:
            z.writestr("word/comments.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:comments {_W}>' + "".join(
                f'<w:comment w:id="{k}" w:author="a">{_p(v)}</w:comment>' for k, v in comments.items()) + "</w:comments>")
    return path


@pytest.fixture(scope="module")
def phase2(tmp_path_factory):
    body = [
        _p("Chapter 8"), _p("Disorders of the Gut"), _p("Savanah D. Gisriel and Mina L. Xu"),
        _p("The gut is long. See Figures 8.1 to 8.4.", ins=" Newly inserted sentence.", dele=" Old deleted sentence."),
        _table([["Test Yourself"], ["1. What is the gut?"]]),  # feature box laid out as a 1-column table
        _table([["1. ________ Personality traits", "a. answer"]]),  # fill-in exercise, also not a table
        _p("Figure 8.1. The gut with arrows (arrow). Image courtesy of Jane Roe, City Hospital, Springfield."),
        _p("Figure 8.2. A drawing. This is figure 2-1 from my textbook; either redraw or include citation."),
        _p("Figure 8.3. A new photograph of the colon.", comment="1"),
        _p("<p/u Fig 8.4 Smith 5E page 9>"),
        _p("Figure 8.4. A figure picked up from the last edition."),
        _p("References"),
        _p("Alpha, A. (2024). First work. Journal, 1, 1–2.", style="ref"),
        _p("Beta, B. (2023). Second work. Journal, 2, 3–4.", style="ref"),
        _p("Gamma, C. (2022). Third work. Journal, 3, 5–6.", style="ref"),
        _p("Delta, D. (2021). Fourth work. Journal, 4, 7–8.", style="ref"),
    ]
    path = _docx(tmp_path_factory.mktemp("p2") / "Untagged chapter.docx", body,
                 comments={"1": "New figure Use shutterstock id 123456789"})
    return analyze_files([path])[0]


def _flags(ch, word):
    return [f["msg"] for f in ch["flags"] if word in f["msg"]]


def test_a2_untagged_opening(phase2):
    assert phase2["n"] == 8
    assert phase2["title"] == "Disorders of the Gut"
    assert phase2["author"] == "Savanah D. Gisriel and Mina L. Xu"
    assert _flags(phase2, "untagged line (no <CT>") and _flags(phase2, "untagged line (no <CAU>")


def test_a1_trailing_credit_and_a8_legend_note(phase2):
    by = {p["num"]: p for p in phase2["perms"] if p["type"] == "Figure" and p["include"]}
    assert by["8.1"]["credit"] == "Image courtesy of Jane Roe, City Hospital, Springfield."
    assert by["8.1"]["cap"].endswith("(arrow).") and by["8.1"]["cls"] == "Courtesy of"
    assert "8.2" not in by  # an author note is flagged, never logged
    assert _flags(phase2, "Permission note in the legend of Figure 8.2")


def test_a3_feature_tables_not_counted(phase2):
    assert phase2["tables"] == 0
    assert _flags(phase2, "2 Word table(s) look like feature boxes")


def test_a4_reference_entry_style(phase2):
    assert phase2["refs"] == 4


def test_a5_comment_stock_id_suggested_row(phase2):
    row = next(p for p in phase2["perms"] if p["credit"] == "Shutterstock ID 123456789")
    assert (row["type"], row["num"], row["include"], row["cls"]) == ("Figure", "8.3", False, "Stock / URL")
    art = {a["label"]: a for a in phase2["art"]}
    assert "shutterstock" in art["8.3"]["note"]
    assert any(n["src"] == "Word comment" and n["num"] == "8.3" for n in phase2["notes"])


def test_a6_pickup_tag(phase2):
    art = {a["label"]: a for a in phase2["art"]}
    assert art["8.4"]["pickup"] == "Smith 5E page 9"
    assert "pickup" not in art["8.1"]


def test_a7_revisions_flag(phase2):
    assert _flags(phase2, "1 tracked insertion(s) / 1 deletion(s)")


def test_trailing_credit_helper():
    from app.domains.post_prod.ec_tool.extract import trailing_credit

    assert trailing_credit("A heart. If using the original: Used with permission from Kupinski AM. Book.")[1].startswith("Used with permission")
    assert trailing_credit("Reprinted hearts are shown. No credit here.") == ("Reprinted hearts are shown. No credit here.", "")
    assert trailing_credit("Scan of the arm. Reproduced from Smith J. Arms. 2020.")[1] == "Reproduced from Smith J. Arms. 2020."


def test_pickup_written_to_art_log(phase2):
    r = fill_template(TEMPLATE_PATH.read_bytes(), [phase2])
    h = [w for w in r["writes"] if w["sheet"] == "Ch 8" and w["cell"][0] == "H" and int(w["cell"][1:]) > 25 and not w.get("skipped")]
    assert [w["value"] for w in h] == ["Smith 5E page 9"]
    assert r["sanity"]["opens"]


# ---- art files (phase 3): headers read in the browser, matched here

def test_art_parse_name():
    from app.domains.post_prod.ec_tool.art_files import parse_name

    assert parse_name("Ch08/Fig08_01a.tif") == {"ch": 8, "fig": "8.1", "part": "A"}
    assert parse_name("Ch09\\f09-002b.tif") == {"ch": 9, "fig": "9.2", "part": "B"}
    assert parse_name("8-1A.jpg") == {"ch": 8, "fig": "8.1", "part": "A"}
    assert parse_name("Figure 12.3.eps") == {"ch": 12, "fig": "12.3", "part": ""}
    assert parse_name("Fig 8.10.tif")["fig"] == "8.10"
    assert parse_name("Ch08/IMG_4471.jpg") == {"ch": 8, "unmatched": "no figure number in the file name"}
    assert "old version" in parse_name("Ch09/old/f09-001.tif")["skip"]
    assert "old version" in parse_name("f09-001_v1.tif")["skip"]
    assert parse_name("Ch09/Thumbs.db") == {"skip": "not an art file"}


def test_art_suggest_and_checks():
    from app.domains.post_prod.ec_tool.art_files import checks, size_text, suggest

    f = lambda name, **h: {"name": name, "part": "", "h": h}
    assert suggest([f("a.tif", w=10, h=10, dpi=300, mode="CMYK")])[0] == "CP"
    assert suggest([f("a.ai", vec=1, mode="CMYK", plates=["Cyan", "Magenta", "Yellow", "Black"])])[0] == "4/c"
    assert suggest([f("a.eps", vec=1, mode="Spot", plates=["Black", "PANTONE 300 C"])])[0] == "2/c"
    assert suggest([f("a.tif", w=10, h=10, dpi=1200, mode="Bitmap", bits=1)])[0] == "1/c"
    assert suggest([f("a.eps", vec=1, mode="Gray", plates=["Black"])])[0] == "1/c"
    assert suggest([f("a.tif", w=10, h=10, dpi=300, mode="Gray")])[0] == "BW"
    assert suggest([{"name": "x.tif", "part": "", "h": None}]) == ("", "")

    low = {"label": "8.5", "files": [f("Ch08/Fig08_05.jpg", w=1024, h=768, dpi=72, mode="RGB")]}
    msgs = [c["msg"] for c in checks(low)]
    assert "Fig08_05.jpg: 72 dpi < 300 (photo)" in msgs and "Fig08_05.jpg: RGB — convert to CMYK for print" in msgs
    parts = {"label": "8.1 A-D", "files": [dict(f("a.tif", w=1, h=1, dpi=300, mode="CMYK"), part=p) for p in "ABC"]}
    assert checks(parts)[0]["msg"] == "legend has 4 parts, 3 file part(s) found"
    twofmt = {"label": "9.3", "files": [f("f09-003.eps", vec=1, mode="Gray"), f("f09-003.pdf", vec=1, mode="Gray")]}
    assert "same figure in 2 formats (EPS, PDF)" in checks(twofmt)[0]["msg"]
    assert checks({"label": "8.8", "files": []}) == [{"level": "rd", "msg": "no art file"}]
    assert checks({"label": "8.8", "files": [], "pickup": "4e p 9"})[0]["level"] == "bl"
    line = {"label": "8.10", "files": [f("x.tif", w=3000, h=2000, dpi=600, mode="Bitmap", bits=1)]}
    assert checks(line)[0]["msg"] == "x.tif: 600 dpi < 1200 (line art)"
    assert size_text({"files": [f("Ch08/Fig08_06.tif", w=2100, h=1500, dpi=300, mode="CMYK")]}) == "7.0 × 5.0 in · 300 dpi · CMYK · TIF"


def test_art_match_assign_and_keep_choices():
    from app.domains.post_prod.ec_tool.art_files import match

    hdr = {"w": 2100, "h": 1500, "dpi": 300, "mode": "CMYK"}
    chs = [{"n": 8, "flags": [{"area": "Art", "msg": "kept", "done": False}],
            "art": [{"label": "8.1 A-B", "type": "4/c", "note": "Redraw"}, {"label": "8.2", "type": "", "note": ""}]}]
    files = [{"name": "Ch08/Fig08_01a.tif", "h": hdr}, {"name": "Ch08/Fig08_01b.tif", "h": hdr},
             {"name": "Ch08/IMG_1.jpg", "h": hdr}, {"name": "Ch08/old/Fig08_02.tif", "h": hdr}, {"name": "Ch08/Fig08_09.tif", "h": hdr}]
    r = match(chs, files)
    a1, a2 = r["chapters"][0]["art"]
    assert [f["part"] for f in a1["files"]] == ["A", "B"] and a1["type"] == "4/c" and a1["note"] == "Redraw"  # choices kept
    assert a1["sug"] == "CP" and a1["checks"] == [{"level": "ok", "msg": "ok"}]
    assert a2["files"] == [] and a2["checks"][0]["msg"] == "no art file"
    assert {u["name"] for u in r["unmatched"]} == {"Ch08/IMG_1.jpg", "Ch08/Fig08_09.tif"}
    assert r["unmatched"][1]["why"] == "Figure 8.9 has no legend in Chapter 8"
    assert [s["name"] for s in r["skipped"]] == ["Ch08/old/Fig08_02.tif"]
    flags = r["chapters"][0]["flags"]
    assert flags[0]["msg"] == "kept" and any("Figure 8.2: no art file" in x["msg"] for x in flags)

    files[2] |= {"assign_ch": 8, "assign": "8.2"}  # the user assigns IMG_1.jpg to Figure 8.2
    files[4] |= {"skip": True}
    r = match(r["chapters"], files)
    assert [f["name"] for f in r["chapters"][0]["art"][1]["files"]] == ["Ch08/IMG_1.jpg"]
    assert r["unmatched"] == [] and len(r["skipped"]) == 2
    assert sum(1 for x in r["chapters"][0]["flags"] if "no art file" in x["msg"]) == 0  # old Art files flags replaced


def test_art_size_written_to_g(phase2):
    import copy

    ch = copy.deepcopy(phase2)
    ch["art"][2]["size"] = "7.0 × 5.0 in · 300 dpi · CMYK · TIF"  # Figure 8.3 already has a comment note
    r = fill_template(TEMPLATE_PATH.read_bytes(), [ch])
    g = {w["cell"]: w["value"] for w in r["writes"] if w["sheet"] == "Ch 8" and w["cell"][0] == "G" and not w.get("skipped")}
    assert g["G28"].endswith("; 7.0 × 5.0 in · 300 dpi · CMYK · TIF") and "shutterstock" in g["G28"]


# ---- cast-off (MS LOG I5–I11 worked out with the template's formulas)

GIUSTI_SPEC = {"msp_pp": "3", "refs_pp": "50", "tables_pp": "2", "figs_pp": "2", "item1_pp": "1", "item2_pp": "1",
               "chapters": "113", "fm": "26", "budget": "1776", "trim": "8 3/8 X 10 7/8"}


def test_castoff_images():
    from app.domains.post_prod.ec_tool.castoff import images

    assert [images(x) for x in ["8.1", "8.1 A-D", "8.2 A–B", "1-3 A-F", ""]] == [1, 4, 2, 6, 1]


def test_castoff_giusti(chapters):
    from app.domains.post_prod.ec_tool.castoff import castoff

    co = castoff(list(chapters.values()), GIUSTI_SPEC)
    assert co["logged"] == 12
    # phase 4: section reference counting and 'uncaptioned tables = 0' (Ch 8, as the manual log) moved these
    # from 213.95 / 2014.66 / 2040.66 / 264.66
    assert co["pages"] == {"I5": 210.51, "I6": 1982.27, "I8": 2008.27, "I11": 232.27}
    assert co["status"] == "over"  # positive difference = over budget
    # 31-Dec-2026 parts rules: 4.3 A-C and 10.6 A-B ('A: … B: …' legends) now counted as parts: 253 → 256
    assert co["untyped"] == 256 and co["pages_all_images"]["I5"] == round(210.51 + 128.0, 2)
    ms = co["calc"]["MS LOG"]
    assert ms["I8"] == 2008.27 and ms["C10"] == co["totals"]["msp"] and ms["C9"] == co["totals"]["tables"]
    assert ms["R15"] == co["rows"][0]["R"] and ms["Q15"] == 0
    assert co["estimate"]["msp_pp"] == 3


def test_castoff_status_and_div0():
    from app.domains.post_prod.ec_tool.castoff import castoff

    ch = [{"n": 1, "msp": 30, "refs": 0, "tables": 0, "boxes": 0, "art": [{"label": "1.1 A-B", "type": "4/c"}]}]
    spec = {"msp_pp": "3", "refs_pp": "50", "tables_pp": "2", "figs_pp": "2", "item1_pp": "1", "item2_pp": "1", "chapters": "1", "fm": "0"}
    assert castoff(ch, spec | {"budget": "11"})["pages"]["I8"] == 11.0  # 30/3 + 2/2
    assert castoff(ch, spec | {"budget": "11"})["status"] == "within"
    assert castoff(ch, spec | {"budget": "13"})["status"] == "under"  # 2 under 13 = 15% > 10%
    assert castoff(ch, spec | {"budget": "12"})["status"] == "within"  # 1 under 12 = 8%
    assert castoff(ch, spec | {"budget": "10"})["status"] == "over"
    bad = castoff(ch, spec | {"msp_pp": "", "budget": "11"})  # E4 empty → R = #DIV/0! in Excel
    assert bad["status"] == "error" and bad["pages"]["I8"] == "#DIV/0!" and bad["calc"]["MS LOG"]["R15"] == "#DIV/0!"
    assert castoff([], spec)["pages"]["I6"] == "#DIV/0!"  # D265 = 0 chapters logged


def test_ai_merge_without_network(monkeypatch):
    from app.domains.post_prod.ec_tool import ai_credits, extract as ex

    fake = [
        {"type": "Figure", "num": "1.1", "cap": "", "credit": "Still National Ostepathic Museum, Kirksville, MO."},  # same as rules
        {"type": "Figure", "num": "1.2", "cap": "", "credit": "A different credit line entirely"},  # differs
        {"type": "Figure", "num": "1.3", "cap": "", "credit": "Philosophy of Osteopathic Medicine"},  # printed in file → added
        {"type": "Figure", "num": "1.6", "cap": "", "credit": "Invented by the model, not in the file"},  # hallucination
    ]
    monkeypatch.setattr(ai_credits, "ask", lambda text: fake)
    ch = ex.analyze_files([next((FIX / "input").glob("*_Ch 1.docx"))], ai=True)[0]
    by = {p["num"]: p for p in ch["perms"] if p["type"] == "Figure"}
    assert by["1.1"]["ai"] == "confirmed"
    assert by["1.2"]["ai"] == "different" and by["1.2"]["ai_credit"] == "A different credit line entirely"
    assert by["1.3"]["ai"] == "added" and by["1.3"]["include"] is True
    assert by["1.6"]["ai"] == "unverified" and by["1.6"]["include"] is False
    assert ch["ai"]["confirmed"] == 1 and ch["ai"]["unverified"] == 1


# ---- phase 4 (12-book test): references, credit check, Item 1, grouping, sheet rename, MSP options, pickups

def _paras(rows):
    from types import SimpleNamespace

    return [SimpleNamespace(style_name=s, table_nesting=0) for s, _ in rows], [t for _, t in rows]


def test_section_refs_untagged_entries_and_annotations():
    from app.domains.post_prod.ec_tool.refs import section_refs

    # only the first entry tagged (Barnum): the untagged paragraphs after it are entries too
    paras, texts = _paras([("Normal", "Body text."), ("Normal", "<REFH1>References"), ("Normal", "<REF>1. Alpha A. One. J. 2020;1:1."),
                           ("Normal", "2. Beta B. Two. J. 2021;2:2."), ("Normal", "3. Gamma C. Three. J. 2022;3:3."),
                           ("Normal", "doi:10.1000/xyz"), ("Normal", "<H1>Figure Legends")])
    r = section_refs(paras, texts)
    assert r["count"] == 3 and r["sections"][0]["cont"] == 1
    # annotated list (Kollef): REF-U2 summaries are not entries
    paras, texts = _paras([("Normal", "Suggested Readings"), ("Normal", "<REF-U>Alpha A. One. J. 2020."),
                           ("Normal", "<REF-U2>A trial showing benefit."), ("Normal", "<REF-U>Beta B. Two. J. 2021."),
                           ("Normal", "<REF-U2>A review of the field.")])
    r = section_refs(paras, texts)
    assert r["count"] == 2 and r["annot"] == 2


def test_credit_ok_keeps_credits_and_drops_remarks():
    from app.domains.post_prod.ec_tool.extract import credit_ok

    for good in ("From Smith J. Anatomy. 3rd ed. Wolters Kluwer; 2020.", "Courtesy of Jane Roe, City Hospital.",
                 "Still National Osteopathic Museum, Kirksville, MO", "Adapted from 5", "https://radiopaedia.org/x",
                 "Created with BioRender.com.", "Created using BioRender", "Data from cdc.gov"):
        assert credit_ok(good), good
    from app.domains.post_prod.ec_tool.extract import classify_credit, split_caption_and_credit, trailing_credit

    legend = "Overview of shock. VA, ventricular arrhythmia; VT, ventricular tachycardia. (Created with BioRender.com.)"
    assert split_caption_and_credit(legend)[1] == "Created with BioRender.com."  # Kollef Ch 4, Figure 4.1
    assert trailing_credit("Overview of shock. Created with BioRender.com.")[1] == "Created with BioRender.com."
    assert classify_credit("Created with BioRender.com.")[0] == "Stock / URL"
    for bad in ("arrows", "Hematoxylin and eosin stain, 20x", "day 17", "modified from Figure 1.9 in the second edition"):
        assert not credit_ok(bad), bad


def test_item1_split(tmp_path):
    body = [
        _p("<CN>Chapter 2"), _p("<CT>Boxes"),
        _p("<BXT>"), _p("<BX-TTL>Safety first"), _p("Wash hands."), _p("</BXT>"),  # unnumbered box
        _p("<BX>"), _table([["Mind Jogger"], ["What is it?"]]), _p("</BX>"),  # feature table wrapped in <BX>: one feature box
        _p("Visual Abstract 2.1"),
    ]
    ch = analyze_files([_docx(tmp_path / "Ch 2.docx", body)])[0]
    assert ch["item1_split"] == {"numbered boxes": 0, "unnumbered boxes": 1, "feature boxes": 1, "visual abstracts": 1}
    assert ch["boxes"] == 3 and "Unnumbered boxes" in ch["item1_label"]


def test_grouping_sections_and_rollup():
    from app.domains.post_prod.ec_tool.grouping import detect_structure, group, merge

    sec = [{"rel": "Restrepo/1.1 Mental status exam.docx", "file": "1.1 Mental status exam.docx", "words": 900, "title": "MENTAL STATUS EXAM", "refs": 4},
           {"rel": "Restrepo/1.2 NEUROPSYCHIATRIC TESTING_ab.docx", "file": "1.2 NEUROPSYCHIATRIC TESTING_ab.docx", "words": 800, "refs": 2},
           {"rel": "Restrepo/Glossary.docx", "file": "Glossary.docx", "words": 300}]
    assert detect_structure(sec)[0] == "sec"
    out = merge(sec, group(sec), naming="id_title")
    assert [(c["id"], c["slot"], c["sheet_name"]) for c in out] == [
        ("1.1", 1, "1.1 Mental status exam"), ("1.2", 2, "1.2 Neuropsychiatric testing"), ("Glossary", 3, "Glossary")]
    assert [c["sheet_name"] for c in merge(sec, group(sec), naming="id")][:2] == ["1.1", "1.2"]

    roll = [{"rel": f"Gomella/Section {s}_coded/topic {k}.docx", "file": f"topic {k}.docx", "words": 100, "msp": 1, "refs": 2,
             "msp_raw": {"words": 100, "chars": 600, "total_words": 120}} for s in ("1", "2") for k in range(3)]
    g = group(roll)
    assert g["structure"] == "roll"
    out = merge(roll, g)
    assert len(out) == 2 and out[0]["refs"] == 6 and out[0]["msp_raw"]["words"] == 300


def test_sheet_rename_updates_formulas():
    chs = [{"n": 1, "slot": 1, "id": "1.1", "sheet_name": "1.1 Mental status exam", "title": "Mental status exam", "msp": 3,
            "refs": 0, "tables": 0, "art": [], "perms": []}]
    out = fill_template(TEMPLATE_PATH.read_bytes(), chs)
    with zipfile.ZipFile(io.BytesIO(out["xlsx"])) as z:
        names = z.namelist()
        assert "1.1 Mental status exam" in z.read("xl/workbook.xml").decode()
        xml = "".join(z.read(n).decode("utf-8", "ignore") for n in names if n.startswith("xl/worksheets/sheet"))
    assert "&apos;1.1 Mental status exam&apos;!H1" in xml or "'1.1 Mental status exam'!H1" in xml
    assert "'Ch 1'!" not in xml and "&apos;Ch 1&apos;!" not in xml
    wb = openpyxl.load_workbook(io.BytesIO(out["xlsx"]))
    assert wb["1.1 Mental status exam"]["H1"].value == "1.1"


def test_msp_methods_and_rounding():
    from app.domains.post_prod.ec_tool.msp import apply_msp, msp_value

    raw = {"words": 2600, "chars": 15100, "total_words": 3000, "word_pages": 12}
    assert msp_value(raw)[0] == 11  # 10.4 → whole page up (default)
    assert msp_value(raw, round_to=4)[0] == 10.5
    assert msp_value(raw, round_to=2)[0] == 10.5
    assert msp_value(raw, round_to=0)[0] == 10.4
    assert msp_value(raw, "chars")[0] == 11  # 10.07
    assert msp_value(raw, "word_pages", round_to=4)[0] == 10.5  # 12 × 2600/3000 = 10.4
    assert msp_value({"words": 2600}, "word_pages")[0] == 11  # no page count saved → words ÷ 250
    chs = [{"msp_raw": raw, "msp": 0}]
    apply_msp(chs, {"method": "words", "per_page": "260", "round": "1"})
    assert chs[0]["msp"] == 10 and "÷ 260" in chs[0]["ev"]["B6"]["rule"]


def test_pickup_suggestions():
    from app.domains.post_prod.ec_tool.prev_log import suggest

    prev = {"isbn": "9781496329936", "surname": "Hall", "chapters": {"1": [
        {"key": "1.1", "label": "1.1 (A-D)", "legend": "The four chambers of the heart in diastole."},
        {"key": "1.2", "label": "1.2", "legend": "Coronary arteries seen from the front."},
        {"key": "1.3", "label": "1.3", "legend": "An old figure that was dropped."}]}}
    chs = [{"n": 1, "id": 1, "slot": 1, "art": [
        {"label": "1.1 A-D", "legend": "The four chambers of the heart in diastole."},
        {"label": "1.3", "legend": "Coronary arteries seen from the front."},  # renumbered 1.2 → 1.3
        {"label": "1.4", "legend": "A brand new drawing."}]}]
    s = suggest(chs, prev)
    by = {x["label"]: x for x in s["suggestions"]}
    assert by["1.1 A-D"]["text"] == "Pick up from Hall 9781496329936 ch 01 -1.1 (A-D)" and by["1.1 A-D"]["strong"]
    assert by["1.3"]["from"] == "1.2" and "renumbered" in by["1.3"]["why"]
    assert "1.4" not in by and s["unmatched_prev"] == {"1": ["1.3"]}

# ---- Barnum (18-Dec-2026): en-space captions, unclosed credit bracket, bare-citation table credits, illustration sheets

def test_barnum_caption_and_credit_shapes():
    from app.domains.post_prod.ec_tool.extract import CAP_STRICT, TABLE_CAP, captions, open_bracket_credit, _one_para, _bare_cite

    t = "<TN>TABLE 11.2\u2002Review of Systems"  # en space, no full stop; title starts with 'Review'
    assert TABLE_CAP.match(t) and CAP_STRICT.match(t)
    assert captions([t])[0]["num"] == "11.2"
    assert captions(["Table 11.2 reviews the systems."]) == []  # running text is still left out
    legend = "CDC Workplace Health Model. (From Materials developed by the CDC Division of Population Health. CDC. Workplace health model."
    cap, credit = open_bracket_credit(legend)
    assert cap == "CDC Workplace Health Model." and credit.startswith("From Materials developed by the CDC")
    assert open_bracket_credit("Knee (arrows) and the (left side)")[1] == ""
    assert _one_para("CDC Workplace Health Model. Box Legends <BXT>Box 5.1 Cardiovascular Red Flags") == "CDC Workplace Health Model."
    assert _bare_cite("Conroy VM, Murray B, Alexopulos Q, McCreary J. Kendall's Muscles: Testing and Function. 6th ed. Philadelphia, PA: Wolters Kluwer; 2026.")
    assert not _bare_cite("ROM, range of motion; AROM, active range of motion.")


def test_barnum_table_credit_without_lead_word(tmp_path):
    body = [_p("<CN>Chapter 11"), _p("<CT>Assessment"), _p("Table Legends"),
            _p("<TN>TABLE 11.1\u2002Factors to Consider"),
            _table([["Purpose", "Notes"], ["Screen", "Soriano RP, Szilagyi PG, eds. Bates' Guide to Physical Examination. 13th ed. Wolters Kluwer; 2023."]]),
            _p("<TN>TABLE 11.2\u2002Review of Systems"), _table([["System", "Question"], ["Heart", "Pain?"]]),
            _p("<TFN>ROM, range of motion.")]
    ch = analyze_files([_docx(tmp_path / "Chapter 11.docx", body)])[0]
    assert ch["tables"] == 2
    t1 = next(p for p in ch["perms"] if p["type"] == "Table" and p["num"] == "11.1")
    assert t1["credit"].startswith("Soriano RP")
    assert not any(p["num"] == "11.2" for p in ch["perms"])  # an abbreviation footnote is not a credit


def test_illustration_sheets_and_art_file_chapter():
    from types import SimpleNamespace
    from app.domains.post_prod.ec_tool.extract import _illustration_sheets
    from app.domains.post_prod.ec_tool.grouping import group

    rows = [("ILLUSTRATION SHEET", 0), ("Author(s):", 1), ("Marcia K Anderson", 1), ("CDC Workplace Health Model.", 0), ("Renumber as Fig. 5.2", 0),
            ("ILLUSTRATION SHEET", 0), ("Reduce excessive force.", 0), ("Credit: (From OSHA. Ergonomics.)", 1),
            ("<Fig05-03> use in CH_5_Ergonomics Guidelines document on Lippincott Connect", 0),
            ("ILLUSTRATION SHEET", 0), ("Location:", 1), ("Anderson/ART/CH005/Links/Anderson-ch005-image013.eps", 1)]
    paras = [SimpleNamespace(table_nesting=k) for _, k in rows]
    out = _illustration_sheets([t for t, _ in rows], None, paras)
    assert [(x["num"], x["cap"]) for x in out[:2]] == [("5.2", "CDC Workplace Health Model."), ("5.3", "Reduce excessive force.")]
    assert out[1]["credit"] == "From OSHA. Ergonomics." and "Lippincott Connect" in out[1]["note"]
    assert out[-1] == {"num": None, "unplaced": ["5.13"]}  # file name only: reported, not logged
    g = group([{"rel": "Barnum/Chapter 10/ch_10_art_ms_1 revised.docx", "file": "x", "n": None},
               {"rel": "Barnum/Chapter 33/ch_33_artwork_mgb edits.docx", "file": "y", "n": None}], "ch")
    assert [(r["role"], r["sheet"]) for r in g["rows"]] == [("figures", "Ch 10"), ("figures", "Ch 33")]

# ---- user feedback (EC tool analysis.xlsx, 31-Dec-2026): synthetic copies of each missed shape

def test_feedback_part_letters():
    from app.domains.post_prod.ec_tool.extract import part_letters

    cases = {
        "Figure 26.3. A: Plaque on the arm. B: Close view. C and D: Biopsy.": "ABCD",  # Hall colon style
        "Figure 26.9. A and B: Papules. C: Scale.": "ABC",
        "Fig 1.7A-B. Forceps and snare.": "AB",  # Jain number suffix
        "Fig 4.2A : Low power. 4.2B: High power.": "AB",
        "FIGURE 13.6. Panel A shows sinus rhythm; panel B and panel C show block.": "ABC",  # Schocken panels
        "Figure 6.2. Mucosa (A, H&E, x400) and crypts (B).": "AB",
        "Figure 15.1. A: View.\xa0B:\xa0Side.": "AB",  # non-breaking spaces (Holzman)
        "Figure 36.7. A. Front. B. Back. (From Muscolino, J.E. Manual Therapy.)": "AB",  # 'J.E.' initials are not part E
        "Figure 2.1. Leads I, II and III (arrow at 20C).": "",
    }
    for text, want in cases.items():
        assert "".join(part_letters(text)) == want, text


def test_feedback_credit_helpers():
    from app.domains.post_prod.ec_tool.extract import CREDIT_START, strip_marker, split_fig_num, trailing_credit

    assert strip_marker("aModified from Sokolow M, Lyon TP.") == "Modified from Sokolow M, Lyon TP."
    assert strip_marker("Note: The late Dr. Brauer compiled this chart.").startswith("The late")
    for lead in ["Derived from Smith J.", "Reused with permission from Doe J.", "mage originally published in: Open Anesthesia.",
                 "Image created by Jane Roe, MD."]:
        assert CREDIT_START.match(lead), lead
    assert split_fig_num("1.7A")[0] == "1.7"
    cap, credit = trailing_credit("Atrial tachycardia sites. This is from: Kistler PM, et al. J Am Coll Cardiol. 2006;48:1010. [Permission.]")
    assert credit.startswith("This is from: Kistler PM")


@pytest.fixture(scope="module")
def feedback(tmp_path_factory):
    body = [
        _p("<CN>Chapter 5"), _p("<CT>Feedback Rules"),
        _p("<CAU>Ann Lee,"), _p("Bob Ray and Cy Doe"),  # names go on after <CAU> (Hall 13, 20)
        _p("Body text. See Figure 5.1, Figure 5.2, Table 5.1 and Table 5.2."),
        _p("<UNTAB 1>"), _table([["Drug", "Dose"], ["A", "1 mg"]]), _p("</UNTAB 1>"),  # Hall 20 → Item 2
        _p("<UNNUM>"), _table([["Step", "Action"], ["1", "Rest"]]), _p("</UNNUM>"),  # Hall 1 → Item 2
        _p("<UN_BX>"), _p("Key fact"), _p("Wash hands."), _p("</UN_BX>"),  # Schocken unnumbered box
        _p("<Table 5-1>"), _table([["Drugs", "Use"], ["X", "Y"]]),  # Holzman 12: tag, no 'TABLE 5-1' caption
        _p("<TFN>aDerived from Smith J. Drug Handbook. 2020."),
        _p("TABLE 5.2 Causes Based on Location. Adapted from Roe A et al. J Med. 2018;4:1-2."),  # Holzman 38 caption-line credit
        _table([["Site", "Cause"], ["Left", "Z"]]),
        _p("<FIG5.4>"),  # Holzman 23: placed, no legend
        _p("ALGORITHM 5.1\tApproach to chest pain", style="Normal"),  # Kollef
        _p("Watch Animation 5.1 for the cycle."),  # Schocken
        _p("Figure Legends"),
        _p("Figure 5.2. Panel A shows the heart; panel B shows the lung."),  # out of order on purpose
        _p("Figure 5.1. A: Hand. B: Foot. C: Leg."),
        _p("Reused with permission from Doe J. Hands. Wolters Kluwer; 2019."),
        _p("Fig 5.3A-B. Two views."),
        _p("References"), _p("Alpha, A. (2024). First work. Journal, 1, 1–2.", style="ref"),
    ]
    return analyze_files([_docx(tmp_path_factory.mktemp("fb") / "Chapter 5.docx", body)])[0]


def test_feedback_author_continues(feedback):
    assert feedback["author"] == "Ann Lee, Bob Ray and Cy Doe"
    assert _flags(feedback, "Author names go on")


def test_feedback_tables_item2_and_boxes(feedback):
    assert feedback["tables"] == 2 and feedback["ev"]["B8"]["items"] == ["5-1", "5.2"]  # numbers as written in the file
    assert (feedback["item2"], feedback["item2_label"]) == (2, "Unnumbered tables")
    assert feedback["boxes"] == 1 and "Unnumbered boxes" in feedback["item1_label"]


def test_feedback_art_rows(feedback):
    rows = [(a.get("kind", "Figure"), a["label"]) for a in feedback["art"]]
    assert rows[:4] == [("Figure", "5.1 A-C"), ("Figure", "5.2 A-B"), ("Figure", "5.3 A-B"), ("Figure", "5.4")]
    assert ("Algorithm", "5.1") in rows and ("Animation", "5.1") in rows
    assert _flags(feedback, "out of order") and _flags(feedback, "no legend: 5.4")


def test_feedback_credits(feedback):
    got = {(p["type"], p["num"].replace("-", ".")): p["credit"] for p in feedback["perms"]}
    assert got[("Figure", "5.1")].startswith("Reused with permission from Doe J")
    assert got[("Table", "5.1")].startswith("Derived from Smith J")
    assert got[("Table", "5.2")].startswith("Adapted from Roe A")
    assert not any("Based on Location" in c for c in got.values())


def test_feedback_item2_and_parts_style_in_workbook(feedback):
    from app.domains.post_prod.ec_tool.xlsx_patch import art_rows

    out = fill_template(TEMPLATE_PATH.read_bytes(), [feedback], {"parts_style": "paren"})
    ws = openpyxl.load_workbook(io.BytesIO(out["xlsx"]))["Ch 5"]
    assert (ws["B10"].value, ws["C10"].value) == (2, "Unnumbered tables")
    labels = [ws.cell(r, 1).value for r in range(26, 34) if ws.cell(r, 1).value]
    assert "Figure 5.1 (A-C)" in labels or "5.1 (A-C)" in labels
    per_part = [r["_text"] for r in art_rows([{"kind": "Figure", "num": "5.1", "label": "5.1 A-C", "parts": "A-C"}], "rows")]
    assert len(per_part) == 3 and per_part[0].endswith("5.1A")


# ---- MSP by standard layout (POC, 31-Dec-2026)

def test_msp_layout_value_and_nearest_quarter():
    from app.domains.post_prod.ec_tool.msp import add_raw, end_index, msp_value

    raw = {"words": 2600, "layout_pages": 10.37, "layout": {"found": {"font": "Calibri", "size": 11, "spacing": 1.0, "margins": 1.0}}}
    value, rule = msp_value(raw, "layout", round_to=-4)
    assert value == 10.25 and "reformatted for counting (file: Calibri, 11 pt" in rule and "nearest quarter" in rule
    assert msp_value(raw, "layout", round_to=4)[0] == 10.5  # 'up to ¼' still available
    est, why = msp_value({"words": 2760, "layout": {"error": "LibreOffice is not installed on this server"}}, "layout", round_to=-4)
    assert est == 10 and "layout count not available (LibreOffice is not installed" in why
    assert add_raw({"words": 1, "layout_pages": 2.5}, {"words": 1, "layout_pages": 1.25})["layout_pages"] == 3.75
    # Hall 20: a 'Table' column header inside <UNTAB> is not the end of the body; 'Suggested Reading:' is
    texts = ["Body", "<UNTAB 1>", "Table", "</UNTAB 1>", "More body", "Suggested Reading:", "Ref 1"]
    assert end_index(texts) == 5


def _layout_doc(tmp_path, name, rpr, spacing):
    para = lambda t: (f'<w:p><w:pPr><w:spacing w:line="{spacing}" w:lineRule="auto"/></w:pPr>'
                      f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{_esc(t)}</w:t></w:r></w:p>')
    text = " ".join(["The quick brown fox jumps over the lazy dog near the riverbank today."] * 6)
    body = ([para("<H1>Introduction")] + [para(text) for _ in range(40)] + [_table([["Drug", "Dose"], ["A", "1 mg"]])]
            + [para("References")] + [para("Alpha A. A reference that must not be counted. 2024.") for _ in range(60)])
    return _docx(tmp_path / name, body)


def test_msp_layout_standard_copy(tmp_path):
    from app.domains.post_prod.ec_tool.msp_layout import standard_copy

    src = _layout_doc(tmp_path, "calibri.docx", '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/>', 240)
    found = standard_copy(src, tmp_path / "copy.docx")
    assert (found["font"], found["size"], found["spacing"], found["standard"]) == ("Calibri", 11.0, 1.0, False)
    xml = zipfile.ZipFile(tmp_path / "copy.docx").read("word/document.xml").decode()
    assert "<w:tbl>" not in xml and "References" not in xml and "&lt;H1&gt;" not in xml and "Introduction" in xml
    assert 'w:sz w:val="24"' in xml and 'w:line="480"' in xml and "Calibri" not in xml
    assert 'w:w="12240"' in xml and 'w:left="1440"' in xml


@pytest.mark.skipif(not __import__("shutil").which("soffice"), reason="LibreOffice not installed here (runs in the backend container)")
def test_msp_layout_same_pages_whatever_the_format(tmp_path):
    from app.domains.post_prod.ec_tool.msp_layout import layout_pages

    a = layout_pages(_layout_doc(tmp_path, "calibri.docx", '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/>', 240))
    b = layout_pages(_layout_doc(tmp_path, "tnr.docx", '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/>', 480))
    assert a["pages"] and abs(a["pages"] - b["pages"]) <= 0.25


def test_status_check_fixes_31_dec():
    """Status check of the feedback file (31-Dec-2026): three rules that were still open."""
    from app.domains.post_prod.ec_tool.extract import fig_label, trailing_credit
    # Jain 4: suffix-numbered legends and short part references
    assert fig_label("4.5A", "Atrophy (5A) or moderate blunting (4.5B).") == "4.5 A-B"
    assert fig_label("4.13A", ",B: The mucosa shows ischemic changes") == "4.13 A-B"
    assert fig_label("4.29", "In the mucosa (29A) or submucosa (29B).") == "4.29 A-B"
    assert fig_label("4.22A", "Malakoplakia.") == "4.22A" and fig_label("27-15", "Courtesy of J.E. Moore.") == "27-15"
    # Schocken 8: credit as the last sentence, reference number glued on
    assert trailing_credit("Rhythm strip. Reused with permission from the Holter ECG Warehouse.114")[1].startswith("Reused with permission")
    assert trailing_credit("Rhythm strip. Derived from Smith J. 2019.")[1] == "Derived from Smith J. 2019."


def test_short_part_references_jain4():
    from app.domains.post_prod.ec_tool.extract import short_ref_letters
    assert short_ref_letters("4.5", "Atrophy (5A), blunting (4.5B) and (4.5C).", True) == {"A", "B", "C"}
    assert short_ref_letters("4.13", ",B: The mucosa shows ischemic changes", True) == {"B"}
    assert short_ref_letters("4.29", "In the mucosa (29A) or submucosa (29B).", False) == {"A", "B"}
    assert short_ref_letters("13.2", "Seen in (A) and (12B).", False) == set()  # another figure's reference


def _p_sup(text: str, sup: str, style: str | None = None) -> str:
    """A paragraph ending in a superscript citation ('… after PCI' + '3' superscript)."""
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return (f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{_esc(text)}</w:t></w:r>'
            f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>{_esc(sup)}</w:t></w:r></w:p>')


def test_img_photo_is_unnumbered_figure_with_credit(tmp_path):
    """Kincheloe: '<IMG_PHOTO>' under a case study + 'name/Shutterstock' → UnFig 1.1 and its permission row."""
    body = [_p("<CN>1"), _p("<CT>Stress and Coping"), _p("<CSN>CASE STUDY 1.1"), _p("<H1>“Viktor”"), _p("<IMG_PHOTO>"),
            _p("YAKOBCHUK VIACHESLAV/Shutterstock"), _p("You are working in the emergency department when a client arrives."),
            _p("<CSN>CASE STUDY 1.2"), _p("<IMG_PHOTO>"), _p("fizkes/Shutterstock"), _p("The clinic nurse is assessing Art.")]
    ch = analyze_files([_docx(tmp_path / "Chapter 1.docx", body)])[0]
    unf = [a for a in ch["art"] if a["kind"] == "UnFig"]
    assert [a["num"] for a in unf] == ["1.1", "1.2"]
    perms = {p["num"]: p["credit"] for p in ch["perms"]}
    assert perms["UnFig 1.1"] == "YAKOBCHUK VIACHESLAV/Shutterstock"
    assert perms["UnFig 1.2"] == "fizkes/Shutterstock"


def test_table_title_citing_a_reference_gets_that_credit(tmp_path):
    """Sweitzer: 'Table 2.2-1. Summary … after PCI³' with no credit line → credit = reference 3, marked Check."""
    body = [_p("<CN>2"), _p("<CT>Revascularization"), _p("Text cites the table (Table 2.2-1)."),
            _p_sup("Table 2.2-1. Summary of Recommendations for the Timing of NCS after PCI", "3"), _p("Class of Recommendation"),
            _p("<H1>References"), _p("1. Alpha A. First paper. J One. 2020;1:1-2.", "ref"), _p("2. Beta B. Second paper. J Two. 2021;2:3-4.", "ref"),
            _p("3. Thompson A, Fleischmann KE. 2024 Guideline for Perioperative Evaluation. Circulation. 2024;150:e351.", "ref")]
    ch = analyze_files([_docx(tmp_path / "Chapter 2.docx", body)])[0]
    p = next(p for p in ch["perms"] if p["type"] == "Table")
    assert p["num"] == "2.2-1" and p["credit"].startswith("Thompson A, Fleischmann KE") and p["likely"] == "Check"
    assert p["cap"] == "Summary of Recommendations for the Timing of NCS after PCI"


def test_visual_abstracts_are_art_rows_with_the_cited_study(tmp_path):
    """Koyner: '(Visual Abstract 17.1).¹' → art row 'Visual abstract 17.1' and a permission row crediting reference 1."""
    body = [_p("<CN>17"), _p("<CT>Biomarkers"), _p_sup("NGAL outperformed other biomarkers (Visual Abstract 17.1).", "1"),
            _p("<FIG-LEG>Visual Abstract 17.1"), _p("<H1>References"),
            _p("1. Gamma G, Delta D. NGAL in cardiac surgery. Crit Care. 2022;26:10.", "ref"), _p("2. Eps E. Other. J. 2020;1:2.", "ref")]
    ch = analyze_files([_docx(tmp_path / "Chapter 17.docx", body)])[0]
    assert [a["num"] for a in ch["art"] if a["kind"] == "Visual abstract"] == ["17.1"]
    p = next(p for p in ch["perms"] if p["num"] == "Visual abstract 17.1")
    assert p["credit"].startswith("Gamma G, Delta D")


def test_section_numbers_three_levels():
    """Sweitzer 8.7: 'Figure 8.4-1' in section 8.7 → 8.7-1; Restrepo 1.2: 'UnFig 1.1' → 'UnFig 1.2.1'."""
    from app.domains.post_prod.ec_tool.grouping import section_numbers
    c = {"n": 8, "art": [{"kind": "Figure", "label": "8.4-1", "num": "8.4-1"}], "figs": ["8.4-1"],
         "perms": [{"type": "Figure", "num": "8.4-1"}, {"type": "Table", "num": "8.7-1"}], "ev": {"B8": {"items": ["8.7-1"]}}}
    section_numbers(c, "8.7")
    assert c["art"][0]["label"] == "8.7-1" and c["perms"][0]["num"] == "8.7-1" and c["figs"] == ["8.7-1"]
    assert any("8.4-x" in f["msg"] for f in c["flags"])
    r = {"n": 1, "art": [{"kind": "UnFig", "label": "1.1", "num": "1.1"}], "perms": [{"type": "Figure", "num": "UnFig 1.1"}]}
    section_numbers(r, "1.2")
    assert r["art"][0]["num"] == "1.2.1" and r["perms"][0]["num"] == "UnFig 1.2.1"
