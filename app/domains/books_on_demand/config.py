"""Configuration constants for Books on Demand (BOD)."""

import os
import re
from zoneinfo import ZoneInfo

from app.core.config import get_settings

# Timezone & schedule configuration
BOD_TIMEZONE_NAME = "Asia/Kolkata"
BOD_TIMEZONE = ZoneInfo(BOD_TIMEZONE_NAME)
BOD_DAILY_SUMMARY_SKIP_WEEKDAY = 6  # Sunday
BOD_DAILY_SUMMARY_WINDOW_MINUTES = 30
BOD_REPORT_DATE_FORMAT = "%m/%d/%Y"
BOD_INPUT_DATE_FORMAT = "%Y-%m-%d"

# Storage & FTP defaults
BOD_DEFAULT_UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER") or get_settings().UPLOAD_FOLDER
BOD_UPLOAD_SUBDIR = "bod"
BOD_PROJECT_ROOT_DIR = "BOD"
BOD_FTP_STATE_FILENAME = ".ftp_last_fetch.json"
BOD_FTP_DEFAULT_DIR = "BOD"
BOD_FTP_DEFAULT_PORT = 21
BOD_FTP_DEFAULT_TIMEOUT = 15
BOD_FTP_DEFAULT_TIMEZONE = "UTC"

# Workflow stage & job defaults
# Stage list comes from the environment (BOD_CUSTOM_STAGES); this is only read from settings, never typed here
BOD_DEFAULT_STAGES_CSV = get_settings().BOD_CUSTOM_STAGES
BOD_DEFAULT_INITIAL_STAGE = "Add job"
BOD_DEFAULT_ANALYSIS_STAGE = "Job Analysis"
BOD_DEFAULT_JOB_STATUS = "Active"
BOD_DEFAULT_STORED_CSV_SOURCE = "stored_csv"
BOD_DUE_DAYS_IMAGE = 7
BOD_DUE_DAYS_TEXT = 4
BOD_FASTRACK_DEFAULT_DAYS = 2
BOD_PRIORITY_FASTRACK_VALUE = "Y"

# File matching & PDF inspection defaults
BOD_COVER_EXTENSIONS = (".jpg", ".jpeg")
BOD_PDF_EXTENSIONS = (".pdf",)
BOD_CSV_EXTENSIONS = (".csv",)
BOD_BOOK_STEM_SUFFIX = "_b"
BOD_COVER_STEM_SUFFIX = "_C"
BOD_PDF_SAMPLE_PAGES = 5
BOD_PDF_TYPE_IMAGE = "Image PDF"
BOD_PDF_TYPE_TEXT = "Text PDF"
BOD_EMPTY_LANGUAGE_SENTINEL = "None"

# CSV parsing configuration
BOD_CSV_DELIMITERS = (",", "\t", ";", "|")

BOD_CSV_FIELD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("eisbn", re.compile(r"\b(?:e-?isbn|isbn[-_\s]*e-?book)\b", re.IGNORECASE)),
    ("isbn", re.compile(r"\b(?:p-?isbn|print\s*isbn|isbn[-_\s]*print|isbn)\b", re.IGNORECASE)),
    ("raw_filename", re.compile(r"\b(?:file\s*name|filename|file)\b", re.IGNORECASE)),
    ("type", re.compile(r"^\s*(?:type|pdf\s*type)\s*$", re.IGNORECASE)),
    ("language", re.compile(r"\b(?:lang|language|sprache)\b", re.IGNORECASE)),
    ("title", re.compile(r"^\s*(?:titel|title)\s*$", re.IGNORECASE)),
    ("author", re.compile(r"^\s*(?:autor|author)\s*$", re.IGNORECASE)),
    ("publisher", re.compile(r"^\s*(?:verlag|publisher)\s*$", re.IGNORECASE)),
    ("bod_country", re.compile(r"^\s*(?:bod[-_\s]*country|country)\s*$", re.IGNORECASE)),
    ("client", re.compile(r"^\s*(?:mandant|client)\s*$", re.IGNORECASE)),
    ("version", re.compile(r"^\s*version\s*$", re.IGNORECASE)),
    ("doi", re.compile(r"^\s*doi\s*$", re.IGNORECASE)),
    ("priority", re.compile(r"^\s*priority\s*$", re.IGNORECASE)),
    ("width", re.compile(r"^\s*(?:breite|width)\s*$", re.IGNORECASE)),
    ("height", re.compile(r"^\s*(?:hoehe|height)\s*$", re.IGNORECASE)),
    ("easytaz", re.compile(r"^\s*easytaz\s*$", re.IGNORECASE)),
]

BOD_CSV_STRING_FIELDS: tuple[str, ...] = (
    "language",
    "title",
    "author",
    "publisher",
    "bod_country",
    "type",
    "client",
    "version",
    "doi",
    "priority",
    "width",
    "height",
    "easytaz",
)

# Receipt & acknowledgement email labels
BOD_STATUS_RECEIVED = "Received"
BOD_STATUS_NOT_RECEIVED = "Not Received"
# Book (PDF) column labels in the receipt summary
BOD_BOOK_STATUS_RECEIVED = "PDF Received"
BOD_BOOK_STATUS_NOT_RECEIVED = "PDF Not Received"
# 0 KB PDF handling
BOD_EMPTY_PDF_MIN_BYTES = 512  # the UI shows files under 512 bytes as 0 KB
BOD_EMPTY_PDF_QUERY = "PDF is 0 KB. Please re-upload the PDF to the BOD FTP folder."
BOD_REMARK_PDF_ZERO_KB = "PDF is 0 KB"  # acknowledgement remark for an unusable (0 KB) PDF
BOD_REMARK_COVER_MISSING = "-"
BOD_REMARK_PDF_NOT_RECEIVED = "-"
BOD_REMARK_PDF_NOT_IN_CSV = "-"

BOD_LANGUAGE_CODE_MAP: dict[str, str] = {
    "ger": "German",
    "eng": "English",
    "nob": "Norwegian",
    "spa": "Spanish",
    "swe": "Swedish",
    "fre": "French",
    "dan": "Danish",
    "fin": "Finnish",
    "ita": "Italian",
    "dut": "Dutch",
    "por": "Portuguese",
    "cat": "Catalan",
    "val": "Valencian"
}

BOD_LANGUAGE_NAME_TO_CODE_MAP: dict[str, str] = {
    name.lower(): code for code, name in BOD_LANGUAGE_CODE_MAP.items()
}


def to_bod_language_code(raw_lang: str | None) -> str | None:
    """Convert full language name (e.g. 'German') back to its 3-letter BOD code ('ger')."""
    val = (raw_lang or "").strip()
    if not val or val == "-" or val.lower() == BOD_EMPTY_LANGUAGE_SENTINEL.lower():
        return None
    lower = val.lower()
    if lower in BOD_LANGUAGE_CODE_MAP:
        return lower
    if lower in BOD_LANGUAGE_NAME_TO_CODE_MAP:
        return BOD_LANGUAGE_NAME_TO_CODE_MAP[lower]
    if lower in ("norwegian bokmål", "norwegian bokmal", "norwegian nynorsk"):
        return BOD_LANGUAGE_NAME_TO_CODE_MAP.get("norwegian", lower)
    return val


# Role-based BOD access: which stages each role can see.
# Keys are role names normalised (lowercase, no spaces, hyphens or underscores).
# Value is a list of stage names, or "ALL" for every stage in BOD_CUSTOM_STAGES.
# Admin and Manager roles always see every stage. Users with no BOD role see every stage.
BOD_ROLE_STAGE_ACCESS: dict[str, list[str] | str] = {
    "accessibilityspecialistmanager": "ALL",
    "teamleadaccessibility": "ALL",
    "accessibilityspecialist": ["Production","QC"],
    "accessibilityqcoperator": ["Production","QC"],
    "epubconversionoperator": ["Production"],
}

# Who may delete a BOD job (Admin always may). Normalised role names.
BOD_DELETE_ROLES: list[str] = ["accessibilityspecialistmanager"]
# Who may enable, change or turn off Fastrack (Admin always may). Normalised role names.
BOD_FASTRACK_ROLES: list[str] = ["accessibilityspecialistmanager", "teamleadaccessibility"]


# Default queries raised automatically when a job leaves "Job Analysis".
# Each one is added to hold_support_history as an Open "Query" record that must be resolved one by one.
# Keys are stable IDs so a query is never raised twice for the same job.
BOD_AUTO_QUERY_STAGE = "Job Analysis"
BOD_AUTO_QUERY_TYPE = "Query"
BOD_AUTO_QUERIES: list[tuple[str, str]] = [
    ("Q2", "Is the PDF file corrupted or unable to open?"),
    ("Q7", "Does the PDF contain non-selectable text? (Text or Image PDF)"),
    ("Q8", "Check whether programming code that may require special handling in the EPUB is present. "
           "(Flag the title for special review and record affected pages / examples.)"),
    ("Q9", "Verify whether interactive content is available."),
    ("Q10", "Verify whether sheet notes are available."),
    ("Q11", "Check whether the book only contains images, is heavily structured, or has illustrated designs "
            "not suitable for e-book production."),
    ("Q12", "Check for files with text extraction problems due to broken character mapping in the source PDF, "
            "or because text exists only as images. Raise a query to BoD so BoD can decide whether to skip the "
            "e-book or provide a new input file."),
    ("Q13", "References to material included only in the print version (such as CDs on front and back matter) "
            "must be removed, and the file must be flagged for special review."),
    ("Q14", "Verify whether the PDF contains mathematical or structural formulas that cannot be converted to text "
            "in the EPUB programming code. Flag the file for special review."),
    ("Q15", "Check for tables with more than 5 columns."),
]


# Queries raised only when a job field is empty in the database (CSV metadata missing).
# (key, query text, job attribute to check)
BOD_CONDITIONAL_QUERIES: list[tuple[str, str, str]] = [
    ("Q4", "Language details are missing in the database. Please check the language in the CSV.", "pdf_language"),
    ("Q5", "EISBN is missing in the database. Please check the EISBN in the CSV.", "eisbn"),
    ("Q6", "Book title is missing in the database. Please check the title in the CSV.", "title"),
]

# Queries raised when a job enters Production, only if the check fails.
BOD_PRODUCTION_STAGE = "Production"
BOD_PRODUCTION_CONDITIONAL_QUERIES: list[tuple[str, str, str]] = [
    ("Q1", "Cover image is missing. Please check the cover file is available.", "cover"),
]

# Query catalog: the title shown in the team's query list, and the default message sent to the customer
# when the query is raised (the team can edit it before Ask Customer). Keyed by query ID.
BOD_QUERY_CATALOG: dict[str, dict[str, str]] = {
    "Q1": {
        "title": "Cover Image",
        "customer_message": "Please provide the cover image for this title.",
    },
    "Q2": {
        "title": "PDF File Integrity",
        "customer_message": "Please review the PDF file and confirm whether it is opening correctly at your end.",
    },
    "Q4": {
        "title": "Language Details",
        "customer_message": "Please confirm the language of this title.",
    },
    "Q5": {
        "title": "eISBN Details",
        "customer_message": "Please confirm the eISBN for this title.",
    },
    "Q6": {
        "title": "Book Title",
        "customer_message": "Please confirm the book title.",
    },
    "Q7": {
        "title": "PDF Text Verification",
        "customer_message": "Please confirm whether the PDF is intended to be image-based or if a text-based PDF can be provided.",
    },
    "Q8": {
        "title": "Programming Code in EPUB",
        "customer_message": "Please confirm whether the identified programming code requires any special handling during EPUB conversion.",
    },
    "Q9": {
        "title": "Interactive Content",
        "customer_message": "Please confirm whether this title contains interactive content that should be included in the EPUB.",
    },
    "Q10": {
        "title": "Sheet Notes",
        "customer_message": "Please confirm whether the sheet notes should be included in the EPUB.",
    },
    "Q11": {
        "title": "Image-Based Content",
        "customer_message": "Please confirm whether this title is intended to be image-based or heavily illustrated, which may not be suitable for e-book production.",
    },
    "Q12": {
        "title": "Text Extraction",
        "customer_message": "Please confirm whether a new input file can be provided, or whether an e-book should not be produced.",
    },
    "Q13": {
        "title": "Print-Only References",
        "customer_message": "Please confirm whether references to print-only material (such as CDs) can be removed from the EPUB.",
    },
    "Q14": {
        "title": "Formulas",
        "customer_message": "Please confirm whether the mathematical or structural formulas require special handling in the EPUB.",
    },
    "Q15": {
        "title": "Complex Tables",
        "customer_message": "Please confirm whether tables with more than 5 columns can be reformatted for the EPUB.",
    },
}
