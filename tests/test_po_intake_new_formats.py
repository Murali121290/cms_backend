"""PO intake: LWW Book Launch Form PDF, Jones & Bartlett launch/handoff .docx, Human Kinetics RFQ PDF,
and the BLF workbook fixes (total chapter count, word editions, FTP date checks).

The sample-file tests read the customer files from PO_SAMPLES_DIR (default /tmp/po) and skip when a file
isn't there — the files hold client contact details, so they are not kept in the repo.
"""
import os

import pytest

from app.domains.projects.po_intake import detect
from app.domains.projects.po_intake import normalize as n
from app.domains.projects.po_intake.parsers import wk_blf
from app.domains.projects.po_intake.service import extract_po

SAMPLES = os.environ.get("PO_SAMPLES_DIR", "/tmp/po")


def _sample(name):
    path = os.path.join(SAMPLES, name)
    if not os.path.exists(path):
        pytest.skip(f"sample {name} not found in {SAMPLES}")
    return extract_po(path, name)


# ── helpers ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("5", "5th Edition"),
    ("Fifth", "5th Edition"),
    ("Fourth Edition", "4th Edition"),
    ("Revised Third Edition", "Revised 3rd Edition"),
    ("6E", "6th Edition"),
    ("11", "11th Edition"),
    ("21", "21st Edition"),
    ("2nd ed.", "2nd Edition"),
    ("Special", "Special"),
])
def test_normalize_edition(raw, expected):
    assert n.normalize_edition(raw) == expected


@pytest.mark.parametrize("raw, title, edition", [
    ("French AMLS, Fourth Edition", "French AMLS", "4th Edition"),
    ("Fundamentals of Automotive Technology: Principles and Practice, Revised Third Edition",
     "Fundamentals of Automotive Technology: Principles and Practice", "Revised 3rd Edition"),
    ("Management Strategies in Athletic Training, 6E", "Management Strategies in Athletic Training", "6th Edition"),
    ("Evidence-Based Practice for Rehabilitation Providers", "Evidence-Based Practice for Rehabilitation Providers", None),
    ("Health, Fitness, and Wellness", "Health, Fitness, and Wellness", None),
])
def test_split_title_edition(raw, title, edition):
    assert n.split_title_edition(raw) == (title, edition)


def test_parse_date_finds_a_date_inside_text():
    assert n.parse_date_loose("~10/13/2026")[0] == "2026-10-13"
    assert n.parse_date_loose("9/22/26")[0] == "2026-09-22"
    assert n.parse_date_loose("6/25") == (None, "Date '6/25' has no year on the source form — set it manually.")


def test_blf_ebook_isbn_and_ftp_checks():
    notes = "* ebook ISBNs: ePub3 (North American): 978-1-9752-8146-5; VST (North American): 978-1-9752-8147-2"
    assert wk_blf.ebook_isbn_from_notes(notes) == "9781975281465"
    assert wk_blf.ebook_isbn_from_notes("no isbns here") is None
    # FTP before launch + a different FTP in the notes -> one warning naming both
    [w] = wk_blf.date_sanity_warnings("2026-07-07", "2026-12-16", "* schedule = FTP cannot be later than 7/7/2027")
    assert "before the launch date 2026-12-16" in w and "notes say FTP 2027-07-07" in w
    assert wk_blf.date_sanity_warnings("2027-07-07", "2026-12-16", "FTP cannot be later than 7/7/2027") == []
    assert wk_blf.date_sanity_warnings(None, "2026-12-16", None) == []


def test_detection():
    assert detect.detect_pdf_template("Book Launch Form v 9.4\nISBN 13 (no hyphens) 978...") == detect.WK_BLF
    assert detect.detect_pdf_template("Publication Services Request\nfor Quote\nEMAIL x@hkusa.com") == detect.HUMAN_KINETICS
    assert detect.detect_pdf_template("Prepress Vendor Launch Form and Purchase Order") == detect.WK_LWW  # old LWW PO unchanged
    assert detect.detect_docx_template("Content/Project Launch Document\nBook alone ISBN: 1", "a.docx") == detect.JBL
    assert detect.detect_docx_template("Content/Production Handoff", "b.docx") == detect.JBL
    assert detect.detect_docx_template("Some other memo", "c.docx") == detect.UNKNOWN


# ── sample files ──────────────────────────────────────────────────────────────

BLF_EXPECTED = {
    "project_title": "COMMUNITY AND PUBLIC HEALTH NURSING",
    "isbn_no": "9781975281441",
    "edition": "5th Edition",
    "copyright_year": 2028,
    "chapter_count": 25,            # Total (7 at launch + 18 to come), not the 7 at launch
    "manuscript_pages": 1580,
    "estimated_pages": 672,
    "color": "4c (CMYK)",
    "trim_size": "8.375 x 10.875",
    "client_project_manager": "Catherine Ott",
    "copyediting_level": "Level 2",
    "sample_chapter": "4",
}


@pytest.mark.parametrize("name", ["DeMarco5e_9781975281441_PO_FINAL.pdf", "DeMarco5e_9781975281441_BLF_FINAL.xlsx"])
def test_lww_blf_pdf_and_workbook_agree(name):
    r = _sample(name)
    assert r["template_detected"] == detect.WK_BLF
    for key, value in BLF_EXPECTED.items():
        assert r["fields"][key] == value, key
    assert r["extras"]["ebook_isbn"] == "9781975281465"      # from the notes (VST eISBN cell is blank)
    assert any("Confirm the Due date" in w for w in r["warnings"])  # form says 7/7/26, notes say 7/7/2027


def test_lww_blf_pdf_extras():
    e = _sample("DeMarco5e_9781975281441_PO_FINAL.pdf")["extras"]
    assert [a["name"] for a in e["author_details"]] == ["Rosanna F. DeMarco", "Ezihe Ahanonu-Essiet", "Julianne Mazzawi"]
    assert e["team"]["development_editor"] == "Stephanie Dunnigan"
    assert e["art_info"]["figure_counts"]["Total"] == {"at_launch": 63, "to_come": 72, "total": 135}
    assert [b["delivery_date"] for b in e["batch_schedule"]] == ["2027-01-20", "2027-02-22", "2027-03-24"]
    assert e["description"].startswith("Community and Public Health Nursing, 5th Edition")
    assert e["description"].rstrip().endswith("ethical considerations.")


def test_jbl_launch_document():
    r = _sample("9781284311846_FAT3r_LMxx_DRAFT 06.09.25.docx")
    f, e = r["fields"], r["extras"]
    assert r["template_detected"] == detect.JBL
    assert f["project_title"] == "Fundamentals of Automotive Technology: Principles and Practice"
    assert f["edition"] == "Revised 3rd Edition"
    assert (f["isbn_no"], e["ebook_isbn"]) == ("9781284311846", "9781284311853")
    assert (f["due_date"], f["copyright_year"], f["chapter_count"]) == ("2026-09-22", 2027, 76)
    assert (f["trim_size"], f["color"], f["estimated_pages"]) == ("8 ½ x 10 7/8", "4c", 2500)
    assert f["client_project_manager"] == "Madelene Nieman"
    assert f["copyediting_level"] == "Level 3"                    # "(Moderate, Onshore)"
    assert e["author_names"] == ["Kirk VanGelder"]
    assert e["partial_launch"] == "Yes"                          # resolved from the ticked checkbox
    assert e["batch_schedule"][0] == {"batch": "Batch 7", "items": "CH26-29", "person": "Jennnifer Lynn", "delivery_date": "6/25"}
    assert any("missing 55" in w for w in r["warnings"])         # the form lists chapter 54 twice


def test_jbl_production_handoff():
    r = _sample("9781284315943_HMxx_FrenchAMLS4e_Final_rev1.docx")
    f, e = r["fields"], r["extras"]
    assert r["template_detected"] == detect.JBL
    assert (f["project_title"], f["edition"]) == ("French AMLS", "4th Edition")
    assert e["ebook_isbn"] == "9781284333381"
    # dropdown answers (content controls) are read; unfilled "Click or tap…" placeholders are not
    assert (f["trim_size"], f["color"], f["manuscript_pages"], f["estimated_pages"]) == ("8.5 x 10.875", "4c", 1681, 1000)
    assert f["chapter_count"] == 14
    assert f["client_project_manager"] == "Alison Lozeau"
    assert f["due_date"] is None and e["key_dates"]["eftp"] == "2026-10-13"
    assert e["copyediting"]["reference_style"] == "AMA (follow Domestic Edition)"
    assert e["alt_text_needed"] == "No"


def test_human_kinetics_copyedit_level():
    from app.domains.projects.po_intake.parsers.human_kinetics import _copyedit_level
    assert _copyedit_level("B") == "Level 2"
    assert _copyedit_level("b ") == "Level 2"
    assert _copyedit_level("A") == "Level 1"
    assert _copyedit_level("C") == "Level 2"
    assert _copyedit_level("D") is None          # not mapped — left blank, not guessed
    assert _copyedit_level(None) is None


@pytest.mark.parametrize("name, title, edition, pm, pages, colors, sample, ce", [
    ("Dolbow (E9656) Publication Services Request for Quote.pdf",
     "Evidence-Based Practice for Rehabilitation Providers", None, "Anna Seaman", 232, "1c", "4", "Level 1"),
    ("Konin6E (E9623) Publication Services Request for Quote.pdf",
     "Management Strategies in Athletic Training", "6th Edition", "Lauren Hayataka", 408, "4c", "9 and 11", "Level 2"),
])
def test_human_kinetics_rfq(name, title, edition, pm, pages, colors, sample, ce):
    r = _sample(name)
    f, e = r["fields"], r["extras"]
    assert r["template_detected"] == detect.HUMAN_KINETICS
    assert f["copyediting_level"] == ce
    assert (f["project_title"], f["edition"], f["client_project_manager"]) == (title, edition, pm)
    assert (f["estimated_pages"], f["color"], f["sample_chapter"], f["trim_size"]) == (pages, colors, sample, "8-1/2 x 11")
    assert e["key_dates"]["final_acceptable_release_date"]
    assert all(b["item"] and "provided_by" in b for b in e["back_matter"])
    assert any(b["item"] == "About the Authors" for b in e["back_matter"])
