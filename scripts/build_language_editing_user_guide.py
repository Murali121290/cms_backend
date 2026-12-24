"""
Build the Inkflow CMS — Language Editing User Guide (.docx).

Facts in this guide were verified against the live code under
``/Users/kavuthamapriya/cms_backend`` on 2026-11-14 (branch ``dev-priya``).
Hidden UI controls (Presets / View JSON / Download / History in the
Rules toolbar, the Spelling Document-Variant dropdown, and the
Abbreviations / Medical Terms sidebar panels) are deliberately omitted
from the guide because they are not rendered in the current build.

Run:
    .venv/bin/python scripts/build_language_editing_user_guide.py \
        --output /Users/kavuthamapriya/Inkflow_CMS_Language_Editing_User_Guide.docx
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


# ── helpers ───────────────────────────────────────────────────────────────

GREY_600 = RGBColor(0x4B, 0x55, 0x63)
INDIGO_700 = RGBColor(0x43, 0x38, 0xCA)
SLATE_900 = RGBColor(0x0F, 0x17, 0x2A)
EMERALD_700 = RGBColor(0x04, 0x78, 0x57)
AMBER_700 = RGBColor(0xB4, 0x53, 0x09)
ROSE_700 = RGBColor(0xBE, 0x12, 0x3C)


def set_run(run, *, color=None, bold=False, italic=False, size=None, font=None):
    if color is not None:
        run.font.color.rgb = color
    if bold:
        run.bold = True
    if italic:
        run.italic = True
    if size is not None:
        run.font.size = Pt(size)
    if font is not None:
        run.font.name = font


def add_toc(doc: Document):
    """Insert a Word field that generates a 1–3 heading TOC on update."""
    paragraph = doc.add_paragraph()
    run = paragraph.add_run()
    fld_char_begin = OxmlElement("w:fldChar")
    fld_char_begin.set(qn("w:fldCharType"), "begin")
    instr_text = OxmlElement("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = r'TOC \o "1-3" \h \z \u'
    fld_char_sep = OxmlElement("w:fldChar")
    fld_char_sep.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "Right-click here and choose 'Update Field' to generate the Table of Contents."
    fld_char_end = OxmlElement("w:fldChar")
    fld_char_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_char_begin)
    run._r.append(instr_text)
    run._r.append(fld_char_sep)
    run._r.append(placeholder)
    run._r.append(fld_char_end)


def add_page_number_footer(doc: Document):
    section = doc.sections[0]
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    t = OxmlElement("w:t")
    t.text = "1"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    for n in (fld_begin, instr, fld_sep, t, fld_end):
        run._r.append(n)
    run.font.size = Pt(9)
    run.font.color.rgb = GREY_600


def add_header_text(doc: Document, text: str):
    header = doc.sections[0].header
    p = header.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run = p.add_run(text)
    run.font.size = Pt(9)
    run.font.color.rgb = GREY_600
    run.italic = True


def add_callout(doc: Document, kind: str, text: str):
    """Coloured single-cell table used as an info/warning callout box."""
    palette = {
        "note": (RGBColor(0xEE, 0xF2, 0xFF), INDIGO_700, "Note"),
        "tip": (RGBColor(0xEC, 0xFD, 0xF5), EMERALD_700, "Tip"),
        "warning": (RGBColor(0xFF, 0xF7, 0xED), AMBER_700, "Important"),
        "gap": (RGBColor(0xFF, 0xF1, 0xF2), ROSE_700, "Documentation gap"),
    }
    bg, fg, label = palette.get(kind, palette["note"])
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.rows[0].cells[0]
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), f"{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}")
    tc_pr.append(shd)
    p = cell.paragraphs[0]
    label_run = p.add_run(f"{label}: ")
    set_run(label_run, color=fg, bold=True)
    body_run = p.add_run(text)
    set_run(body_run, color=SLATE_900)
    doc.add_paragraph()  # breathing room


def add_screenshot_placeholder(doc: Document, caption: str):
    """Boxed placeholder row where a screenshot should be dropped in later."""
    table = doc.add_table(rows=2, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    img_cell = table.rows[0].cells[0]
    tc_pr = img_cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "F8FAFC")
    tc_pr.append(shd)
    p = img_cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("[Screenshot placeholder — insert image here]")
    set_run(run, italic=True, color=GREY_600)
    img_cell.height = Cm(4)

    cap_cell = table.rows[1].cells[0]
    cap_p = cap_cell.paragraphs[0]
    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_run = cap_p.add_run(f"Figure — {caption}")
    set_run(cap_run, italic=True, size=9, color=GREY_600)
    doc.add_paragraph()


def add_numbered_steps(doc: Document, steps: list[str]):
    for step in steps:
        p = doc.add_paragraph(step, style="List Number")
        p.paragraph_format.space_after = Pt(4)


def add_bullets(doc: Document, bullets: list[str]):
    for b in bullets:
        p = doc.add_paragraph(b, style="List Bullet")
        p.paragraph_format.space_after = Pt(3)


def add_two_column_table(doc: Document, header: tuple[str, str], rows: list[tuple[str, str]]):
    table = doc.add_table(rows=1 + len(rows), cols=2)
    table.style = "Light List Accent 1"
    hdr_cells = table.rows[0].cells
    for i, text in enumerate(header):
        hdr_cells[i].text = ""
        run = hdr_cells[i].paragraphs[0].add_run(text)
        set_run(run, bold=True, color=SLATE_900)
    for i, (a, b) in enumerate(rows, start=1):
        cells = table.rows[i].cells
        cells[0].text = a
        cells[1].text = b
    doc.add_paragraph()


# ── document body ─────────────────────────────────────────────────────────

def build(path: Path) -> None:
    doc = Document()

    # Global style tweaks — slightly larger body, softer colour.
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)

    for heading, size, color in (
        ("Heading 1", 22, INDIGO_700),
        ("Heading 2", 16, SLATE_900),
        ("Heading 3", 13, SLATE_900),
    ):
        st = doc.styles[heading]
        st.font.size = Pt(size)
        st.font.color.rgb = color
        st.font.name = "Calibri"
        st.font.bold = True

    add_header_text(doc, "Inkflow CMS — Language Editing User Guide")
    add_page_number_footer(doc)

    # ── Title page ────────────────────────────────────────────────────────
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for _ in range(6):
        doc.add_paragraph()
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = t.add_run("Inkflow CMS")
    set_run(r, size=28, bold=True, color=INDIGO_700)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sr = sub.add_run("Language Editing User Guide")
    set_run(sr, size=22, bold=True, color=SLATE_900)
    doc.add_paragraph()
    stamp = doc.add_paragraph()
    stamp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    date_run = stamp.add_run(
        f"Prepared for Editors and Language Reviewers · {dt.date(2026, 11, 14).strftime('%B %Y')}"
    )
    set_run(date_run, italic=True, color=GREY_600)
    audience = doc.add_paragraph()
    audience.alignment = WD_ALIGN_PARAGRAPH.CENTER
    audience_run = audience.add_run(
        "Audience: Editors, Copyeditors, Language Reviewers, Project Managers"
    )
    set_run(audience_run, color=GREY_600)
    doc.add_page_break()

    # ── Table of Contents ─────────────────────────────────────────────────
    doc.add_heading("Table of Contents", level=1)
    add_toc(doc)
    add_callout(
        doc,
        "note",
        "In Microsoft Word, right-click the Table of Contents above and choose "
        "'Update Field' to populate it after you first open this document.",
    )
    doc.add_page_break()

    # ── 1. About this guide ───────────────────────────────────────────────
    doc.add_heading("1. About this guide", level=1)
    doc.add_paragraph(
        "This guide walks you through the complete Language Editing workflow in "
        "Inkflow CMS — from signing in, opening a chapter, selecting editorial "
        "standards, assigning term lists, to resolving every finding in the "
        "sequential category workflow."
    )
    doc.add_paragraph(
        "It is written against the current build of Inkflow CMS and reflects "
        "the controls that are actually visible in the application today. "
        "Features that are hidden in the current release are not documented "
        "here even if they exist in the codebase."
    )
    add_callout(
        doc,
        "tip",
        "Keep this guide alongside the application. Each section mirrors a real "
        "screen in Inkflow, so you can follow along click-by-click.",
    )

    # ── 2. Logging in and opening a project ───────────────────────────────
    doc.add_heading("2. Logging in and opening a project", level=1)

    doc.add_heading("2.1 Signing in", level=2)
    add_numbered_steps(
        doc,
        [
            "Open your web browser and navigate to the Inkflow CMS URL provided "
            "by your administrator.",
            "On the Sign-in page, enter your Username and Password.",
            "Click Sign in. Inkflow routes you to your home screen based on your "
            "role — Admins and Project Managers land on the Dashboard; other "
            "roles land on the workspace most relevant to them.",
        ],
    )
    add_screenshot_placeholder(doc, "Inkflow CMS sign-in page")

    doc.add_heading("2.2 Opening a project and chapter", level=2)
    add_numbered_steps(
        doc,
        [
            "From the Dashboard, click the project tile for the book or journal "
            "you want to edit. You land on the Project detail page.",
            "On the Project page, open the Chapters area and click the chapter "
            "you want to work on. You land on the Chapter detail page, which "
            "lists every file (manuscript DOCX, figures, XML outputs, etc.) "
            "associated with that chapter.",
            "Locate the chapter's manuscript file in the file list. This is the "
            "file you will open in Language Editing in section 5.",
        ],
    )
    add_screenshot_placeholder(doc, "Project → Chapter → Files navigation path")

    doc.add_heading("2.3 Finding the Editorial Standards area", level=2)
    doc.add_paragraph(
        "The Editorial Standards (also called Language Editing Rules) are "
        "configured at the project level. You reach them from the project:"
    )
    add_numbered_steps(
        doc,
        [
            "Open the project you want to configure.",
            "Open the Editorial section of the project.",
            "Select the Rules tab. Inkflow opens the Language Editing Rules "
            "page with the title 'Language Editing Rules' in the header.",
        ],
    )

    # ── 3. Editorial Standards / Rules ────────────────────────────────────
    doc.add_heading("3. Selecting Editorial Standards and Rules", level=1)
    doc.add_paragraph(
        "The Language Editing Rules page lets Admins, Project Managers, and "
        "Team Leads choose the editorial style that applies to a project and "
        "fine-tune which rules the engine will surface during analysis."
    )

    doc.add_heading("3.1 Choosing the style", level=2)
    doc.add_paragraph("Open the Styles filter in the top-right of the Rules page. "
                      "The filter supports the following options in the current build:")
    add_two_column_table(
        doc,
        ("Style", "What it means"),
        [
            ("APA", "American Psychological Association style."),
            ("AMA", "American Medical Association style."),
            ("NE", "Nursing Education house style (display-only filter)."),
            ("UK", "British English conventions (standard -ise spelling)."),
            ("US", "American English conventions (standard -ize spelling)."),
            ("Canadian", "Canadian English conventions."),
            ("Chicago", "Chicago Manual of Style conventions."),
        ],
    )
    add_callout(
        doc,
        "note",
        "APA, AMA, UK, US, Canadian, and Chicago are saved against the project. "
        "NE is a display-only filter that narrows the visible rule list without "
        "changing what the analysis engine uses.",
    )

    doc.add_heading("3.2 Toggling rule categories", level=2)
    doc.add_paragraph(
        "The left sidebar of the Rules page groups rules by category. In the "
        "current build you can toggle rules for:"
    )
    add_bullets(
        doc,
        [
            "Grammar",
            "Spelling",
            "Punctuation and Capitalization",
            "Compounds and Hyphenation",
            "Abbreviations",
            "Medical Terms",
            "Inclusive",
            "Custom and Other (project-specific or ad-hoc rules)",
        ],
    )
    doc.add_paragraph(
        "Expand a category to see every rule it owns. Each rule has a checkbox — "
        "clear the checkbox to disable the rule, tick it to re-enable."
    )
    add_screenshot_placeholder(doc, "Rules page — category sidebar and rule list")

    doc.add_heading("3.3 Saving your changes", level=2)
    add_numbered_steps(
        doc,
        [
            "After adjusting the style or toggling rules, look at the Save "
            "button in the top-right of the Rules page.",
            "When you have unsaved changes the Save button becomes enabled. "
            "Click Save (or press ⌘S on macOS / Ctrl+S on Windows) to persist "
            "your selection against the project.",
            "You will see a confirmation that your rules have been saved.",
        ],
    )
    add_callout(
        doc,
        "warning",
        "Only users with Admin, Project Manager, Editorial Manager, or Team "
        "Lead – Language Editing roles can save changes to the Rules page. "
        "Other roles see the Rules page in read-only mode.",
    )

    doc.add_heading("3.4 How the selected rules affect Language Editing", level=2)
    add_bullets(
        doc,
        [
            "When you open a chapter in Language Editing, the analysis engine "
            "uses the project's saved style and enabled rules to generate "
            "findings.",
            "Disabling a rule in the Rules page means Language Editing will not "
            "produce findings for that rule the next time the document is "
            "analysed.",
            "Changing the style (for example switching from US to UK) changes "
            "which spelling and punctuation conventions the engine treats as "
            "correct.",
        ],
    )

    # ── 4. Term Library and assignment ────────────────────────────────────
    doc.add_heading("4. Assigning Term Lists to a project", level=1)
    doc.add_paragraph(
        "Term lists let you drive project-specific or house-specific "
        "vocabulary into the Language Editing engine. They surface as "
        "findings in the Inclusive category of the Language Review page."
    )

    doc.add_heading("4.1 Browsing the Term Library", level=2)
    add_numbered_steps(
        doc,
        [
            "Open the side navigation and choose Settings.",
            "On the Settings page, open the Term Library tile. Inkflow opens "
            "the Term Library at /settings/term-lists.",
            "The library shows every term list available to you, grouped as "
            "Generic (shared across clients) or Client-specific. Use the search "
            "box or the All / Client-specific / Generic filter to narrow the "
            "list.",
            "Click a term list card to open its detail drawer. The drawer lists "
            "every imported term, lets you upload more Excel files, replace the "
            "list contents, and (for editors) delete the list permanently.",
        ],
    )
    add_screenshot_placeholder(doc, "Term Library landing page with filter chips")

    doc.add_heading("4.2 Assigning Term Lists to a project", level=2)
    add_numbered_steps(
        doc,
        [
            "Open the project you want to configure.",
            "Open the Editorial section and select the Term Lists tab.",
            "You will see two columns: the term lists already assigned to this "
            "project, and the lists available to assign.",
            "Tick the lists you want to assign (or clear the ones you want to "
            "remove) and click Save. Inkflow updates the project's term "
            "assignment and refreshes the engine's term pack.",
        ],
    )
    add_callout(
        doc,
        "note",
        "Term lists are assigned at the project level, not the chapter level. "
        "Every chapter in the project inherits the same term assignment.",
    )

    doc.add_heading("4.3 How terms appear during Language Editing", level=2)
    add_bullets(
        doc,
        [
            "Assigned terms surface in the Inclusive category on the Language "
            "Review page.",
            "Term matches are rendered with the Inclusive colour (soft rose) in "
            "the editor, and each finding card shows the matched term and the "
            "name of the term list it came from.",
            "Because Inclusive is a view-only category, term findings are "
            "informational — you cannot Accept, Edit, or Ignore them. Use them "
            "to verify that the document uses the house vocabulary correctly.",
        ],
    )

    # ── 5. Opening a chapter in Language Editing ──────────────────────────
    doc.add_heading("5. Opening a chapter in Language Editing", level=1)

    doc.add_heading("5.1 Launching the Language Editor", level=2)
    add_numbered_steps(
        doc,
        [
            "From the chapter's file list, locate the manuscript file (typically "
            "a .docx).",
            "Click the Language Editing action on that file. Inkflow navigates "
            "to the Language Review page at "
            "/projects/<id>/chapters/<id>/files/<id>/language-review.",
            "Wait for the document and findings to load. On the first open, "
            "Inkflow runs the analysis engine; subsequent opens read findings "
            "from the cache and load within a few seconds.",
        ],
    )

    doc.add_heading("5.2 Screen layout", level=2)
    add_two_column_table(
        doc,
        ("Region", "What it contains"),
        [
            (
                "Header bar",
                "File name and breadcrumb, progress bar showing resolved / "
                "total findings, and bulk actions (Accept remaining, Highlight "
                "pending, Export clean copy).",
            ),
            (
                "Document editor (left)",
                "The WYSIWYG manuscript canvas. Findings are highlighted in "
                "place with category colours. Clicking a highlight or a card "
                "focuses the exact phrase in view.",
            ),
            (
                "Findings sidebar (right)",
                "Category chip strip at the top (see section 6) and a scrollable "
                "list of finding cards for the current category.",
            ),
            (
                "Editor toolbar",
                "Font, style, insert, Track Changes toggle, Find, and Save "
                "Edits to DOCX. Track Changes is ON by default.",
            ),
        ],
    )
    add_screenshot_placeholder(doc, "Language Review page — three-region layout")

    doc.add_heading("5.3 What you see right after loading", level=2)
    add_bullets(
        doc,
        [
            "Two chips in the category strip: All and Abbreviations. All is "
            "always visible; Abbreviations is the first actionable category.",
            "The first abbreviation finding is scrolled into view and selected.",
            "The progress bar shows how many findings have already been "
            "resolved (across all categories) out of the total.",
        ],
    )

    # ── 6. Sequential category workflow ───────────────────────────────────
    doc.add_heading("6. Sequential category workflow", level=1)
    doc.add_paragraph(
        "Language Editing uses a sequential, one-category-at-a-time workflow. "
        "Only the current actionable category appears next to All at any given "
        "moment. Completed categories disappear from the strip and the next "
        "category in the sequence takes their place."
    )

    doc.add_heading("6.1 Category order", level=2)
    add_two_column_table(
        doc,
        ("Step", "Category"),
        [
            ("1", "Abbreviations"),
            ("2", "Medical Terms"),
            ("3", "Hyphenated Words (Hyphenation)"),
            ("4", "Grammar"),
            ("5", "Spelling"),
            ("6", "Punctuation and Capitalization"),
            ("7", "Spell Check"),
            ("8", "Inclusive (view-only)"),
            ("9", "Comments (view-only)"),
        ],
    )
    add_callout(
        doc,
        "note",
        "Inclusive and Comments unlock only after every actionable category "
        "(steps 1–7) is complete. They always appear together.",
    )

    doc.add_heading("6.2 How a category completes", level=2)
    add_bullets(
        doc,
        [
            "A finding is resolved when its status becomes Accepted, Edited, or "
            "Ignored.",
            "Highlighting a finding is a review aid, not a resolution — a "
            "highlighted finding keeps the category active.",
            "When every finding in the current category reaches a resolved "
            "status, the category chip disappears and the next category in the "
            "sequence becomes active.",
            "Categories that have no findings in the document are skipped "
            "automatically — the strip jumps straight to the next category "
            "that does have findings.",
        ],
    )

    doc.add_heading("6.3 Step 1 — Abbreviations", level=2)
    doc.add_paragraph(
        "Abbreviations is always the first active category. Expect to see "
        "findings for first use, repeated expansion, repeated definition, "
        "single use, ambiguous abbreviations, and definition after use."
    )
    add_two_column_table(
        doc,
        ("Finding type", "What it means"),
        [
            (
                "First use",
                "An abbreviation is used but hasn't been expanded. The "
                "suggestion typically inserts 'full name (ABBR)'.",
            ),
            (
                "Repeated expansion",
                "The full term is written out again after it has already been "
                "defined. The suggestion collapses it to the abbreviation.",
            ),
            (
                "Repeated definition",
                "The abbreviation is defined a second time. The card shows the "
                "earlier First Definition reference so you can jump back and "
                "compare (see section 7.4).",
            ),
            (
                "Single use",
                "An abbreviation that appears only once. The suggestion "
                "replaces it with the full term since it doesn't need an "
                "abbreviation.",
            ),
            (
                "Ambiguous (AB07)",
                "An abbreviation has more than one valid expansion. You must "
                "pick the correct meaning from the dropdown before you can "
                "Accept.",
            ),
            (
                "Definition after use",
                "The abbreviation appears before it is defined. The suggestion "
                "moves the definition in front of the first use.",
            ),
        ],
    )
    doc.add_paragraph(
        "For each card, review the suggestion, read the surrounding "
        "paragraph, and choose one action:"
    )
    add_bullets(
        doc,
        [
            "Accept — apply the engine's suggestion as-is.",
            "Edit — adjust the suggested text, then Save.",
            "Highlight — mark the finding for later review; the card stays "
            "visible.",
            "Ignore — dismiss the finding without changing the document.",
        ],
    )
    add_callout(
        doc,
        "note",
        "When you resolve every abbreviation finding, the Abbreviations chip "
        "disappears and the Medical Terms chip (if there are medical findings) "
        "takes its place.",
    )

    doc.add_heading("6.4 Step 2 — Medical Terms", level=2)
    doc.add_paragraph(
        "Medical Terms surfaces matches against the medical terminology "
        "workbook (preferred forms, variant spellings, deprecated terms). "
        "Review each card and choose Accept, Edit, Highlight, or Ignore, "
        "exactly as you did for Abbreviations. The chip disappears when all "
        "Medical Terms findings are resolved."
    )

    doc.add_heading("6.5 Step 3 — Hyphenated Words (Hyphenation)", level=2)
    doc.add_paragraph(
        "Hyphenation covers dash rules, en-dash terms, closed/open/hyphenated "
        "compounds, and the curated compound list. Suggestions typically "
        "change a space to a hyphen, or vice versa. Resolve every card to "
        "move on."
    )

    doc.add_heading("6.6 Step 4 — Grammar", level=2)
    doc.add_paragraph(
        "Grammar surfaces subject-verb agreement, article usage, tense, and "
        "other grammar-rule findings. Some findings are advisory (for example "
        "passive voice or maximum sentence length) and only offer Highlight or "
        "Ignore — these are intentional review prompts, not fixable errors."
    )

    doc.add_heading("6.7 Step 5 — Spelling", level=2)
    doc.add_paragraph(
        "Spelling surfaces house-style spelling findings using the project's "
        "selected style (for example -ise vs -ize). Each card offers Accept, "
        "Edit, Highlight, or Ignore. The Spelling chip disappears when every "
        "spelling finding is resolved."
    )

    doc.add_heading("6.8 Step 6 — Punctuation and Capitalization", level=2)
    doc.add_paragraph(
        "Punctuation and Capitalization groups sentence-level findings: "
        "capitalisation, comma usage, quotation style, and similar. Review "
        "and resolve each card using the four action buttons."
    )

    doc.add_heading("6.9 Step 7 — Spell Check", level=2)
    doc.add_paragraph(
        "Spell Check runs an engine-level dictionary pass and flags words it "
        "does not recognise. Accept promotes the suggested spelling; Ignore "
        "tells the engine the word is intentional. Resolving Spell Check is "
        "the final actionable step before Inclusive and Comments unlock."
    )

    doc.add_heading("6.10 Inclusive (view-only)", level=2)
    doc.add_paragraph(
        "Inclusive appears after Spell Check. It surfaces bias-free and "
        "term-list findings — the house terminology matches assigned via the "
        "Term Library (see section 4)."
    )
    add_bullets(
        doc,
        [
            "Inclusive is view-only: Accept, Edit, and Ignore buttons are not "
            "shown on these cards.",
            "You can still use Highlight to flag an occurrence that needs "
            "editorial attention.",
            "Review each finding to confirm the document uses the preferred "
            "terminology.",
        ],
    )

    doc.add_heading("6.11 Comments", level=2)
    doc.add_paragraph(
        "Comments is the last chip in the strip and unlocks together with "
        "Inclusive. Open it to:"
    )
    add_bullets(
        doc,
        [
            "Read and resolve author queries (AQs) added by the author or "
            "previous reviewers.",
            "Post a new AQ against a selected range of text.",
            "Mark comments as resolved or delete them.",
        ],
    )

    # ── 7. Finding cards and navigation ───────────────────────────────────
    doc.add_heading("7. Finding cards and navigation", level=1)

    doc.add_heading("7.1 Anatomy of a finding card", level=2)
    add_bullets(
        doc,
        [
            "Category colour stripe on the left matches the chip colour of the "
            "card's category.",
            "Paragraph number (for example 'Para 42') indicates where the "
            "finding sits in the document.",
            "Rule badge identifies the rule that produced the finding (for "
            "example AB04, HY001).",
            "Original text and the engine's suggested replacement, shown as a "
            "red strikethrough → green insertion.",
            "Action buttons: Accept, Edit, Highlight, Ignore (plus category-"
            "specific extras such as the meaning picker for AB07).",
        ],
    )

    doc.add_heading("7.2 Navigating from a card to the document", level=2)
    add_numbered_steps(
        doc,
        [
            "Click a finding card. Inkflow scrolls the editor so the finding's "
            "exact phrase is centred in the view.",
            "The matching span in the editor is outlined in green to confirm "
            "you are looking at the right occurrence.",
            "Use the arrow keys or click the next card to move through the "
            "findings in order.",
        ],
    )

    doc.add_heading("7.3 Grouped abbreviations", level=2)
    doc.add_paragraph(
        "When an abbreviation appears several times, Inkflow groups the "
        "occurrences into a single card so you can review them together:"
    )
    add_bullets(
        doc,
        [
            "The group header shows the abbreviation and its expansion.",
            "Each row inside the group is a separate occurrence; click a row "
            "to jump to that occurrence in the document.",
            "Row-level Accept / Edit / Highlight / Ignore buttons let you "
            "decide one occurrence at a time without affecting the others.",
            "The group also offers bulk Accept all / Ignore all for pending "
            "rows when every occurrence needs the same decision.",
        ],
    )

    doc.add_heading("7.4 First Definition · Reference row (AB04)", level=2)
    doc.add_paragraph(
        "AB04 (repeated definition) cards include a special reference row at "
        "the top of the group, labelled '★ First Definition · Reference'. It "
        "points to the occurrence where the abbreviation was first defined "
        "earlier in the document."
    )
    add_bullets(
        doc,
        [
            "Click the reference row to jump to the exact first-definition "
            "phrase in the editor — the view scrolls so the phrase is centred, "
            "the same way a search result behaves in Microsoft Word.",
            "The target phrase is briefly outlined in the same green highlight "
            "used for the active finding, so you can confirm you are looking "
            "at the earlier definition.",
            "The reference row itself is view-only. It is a navigational aid, "
            "not a finding — it has no Accept / Edit / Ignore buttons and is "
            "not counted in Accept All.",
        ],
    )

    # ── 8. Best practices ─────────────────────────────────────────────────
    doc.add_heading("8. Best practices for editors", level=1)
    add_bullets(
        doc,
        [
            "Work through the categories in the order the strip presents them. "
            "The sequence is deliberate — resolving Abbreviations first keeps "
            "later Grammar and Spelling findings coherent.",
            "Always read the surrounding paragraph before you Accept. A "
            "suggestion that is technically correct can still be wrong in "
            "context.",
            "Use Edit when the suggestion is close but needs a small change — "
            "do not Accept a wrong suggestion and fix it afterwards; the "
            "engine's audit trail will record what you actually accepted.",
            "Use Ignore for genuine false positives (brand names, intentional "
            "stylistic choices, proper nouns the engine does not recognise).",
            "Use Highlight when you want a second pair of eyes on a finding — "
            "it keeps the card in the active category for the next reviewer.",
            "Save your work with 'Save Edits to DOCX' on the editor toolbar "
            "before leaving the page. The findings panel saves automatically, "
            "but editor-side edits need an explicit save.",
            "Treat the engine as an assistant, not an authority. Not every "
            "finding is a real issue, and not every missed issue is covered by "
            "a rule.",
        ],
    )

    # ── 9. Workflow overview ──────────────────────────────────────────────
    doc.add_heading("9. Workflow overview", level=1)
    doc.add_paragraph("The end-to-end path for a single chapter:")
    add_two_column_table(
        doc,
        ("Stage", "Where it happens in Inkflow"),
        [
            ("1. Sign in", "Inkflow sign-in page"),
            ("2. Open project", "Dashboard → Project tile"),
            (
                "3. Configure editorial standards",
                "Project → Editorial → Rules tab",
            ),
            (
                "4. Assign term lists",
                "Project → Editorial → Term Lists tab (library at "
                "Settings → Term Library)",
            ),
            (
                "5. Open the chapter",
                "Project → Chapters → Chapter → file → Language Editing",
            ),
            (
                "6. Resolve categories in order",
                "Language Review page: Abbreviations → Medical Terms → "
                "Hyphenation → Grammar → Spelling → Punctuation → Spell Check",
            ),
            (
                "7. Review Inclusive and Comments",
                "Language Review page: Inclusive (view-only) and Comments",
            ),
            (
                "8. Save edits",
                "Editor toolbar → Save Edits to DOCX, then Export clean copy "
                "when the chapter is complete",
            ),
        ],
    )
    add_screenshot_placeholder(doc, "End-to-end workflow diagram")

    # ── 10. Documentation gaps ────────────────────────────────────────────
    doc.add_heading("10. Documentation gaps and current limitations", level=1)
    doc.add_paragraph(
        "The following items are either hidden in the current release, "
        "behave in a way that may change, or are not yet surfaced in the UI. "
        "They are listed here so editors do not expect them."
    )
    add_callout(
        doc,
        "gap",
        "Rules page — Presets, View JSON, Download, and History buttons are "
        "temporarily hidden from the Rules toolbar. Handlers exist in the "
        "codebase but the controls are not rendered in the current build.",
    )
    add_callout(
        doc,
        "gap",
        "Rules page — the Spelling panel (Document variant selector: en-US, "
        "en-GB, en-GB-oxendict) is hidden. The project's style profile still "
        "drives the default variant on the server, so analysis behaviour is "
        "unchanged, but editors cannot override the variant from the UI.",
    )
    add_callout(
        doc,
        "gap",
        "Rules page — the Abbreviations and Medical Terms settings sub-panels "
        "in the left sidebar are hidden. Rule-level toggles for those "
        "categories remain available in the main rule list.",
    )
    add_callout(
        doc,
        "gap",
        "Term Library — term lists are assigned at the project level only. "
        "There is no per-chapter term assignment in the current build.",
    )
    add_callout(
        doc,
        "gap",
        "Inclusive category — Accept, Edit, and Ignore buttons are "
        "intentionally not rendered. Only Highlight is available. This is by "
        "design: Inclusive findings are view-only in the current workflow.",
    )
    add_callout(
        doc,
        "gap",
        "Screenshots in this guide are placeholders. Capture them from the "
        "live application and replace each placeholder before you circulate "
        "the guide externally.",
    )

    # ── Appendix: role matrix ─────────────────────────────────────────────
    doc.add_heading("Appendix A — Who can do what", level=1)
    add_two_column_table(
        doc,
        ("Capability", "Required role(s)"),
        [
            (
                "Save changes on the Rules page",
                "Admin, Project Manager, Editorial Manager, Team Lead – "
                "Language Editing, Team Lead – Editorial, Technical Editor.",
            ),
            (
                "Create, upload to, or delete term lists",
                "Admin, Project Manager, Editorial Manager, Team Lead – "
                "Language Editing, Team Lead – Editorial, Technical Editor.",
            ),
            (
                "Assign term lists to a project",
                "Admin, Project Manager.",
            ),
            (
                "Resolve findings in the Language Review page",
                "Any role that can open the project's chapter files.",
            ),
            (
                "Post or resolve comments",
                "Any role that can open the project's chapter files.",
            ),
        ],
    )

    doc.save(str(path))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("/Users/kavuthamapriya/Inkflow_CMS_Language_Editing_User_Guide.docx"),
    )
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    build(args.output)
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
