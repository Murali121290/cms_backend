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
