# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Read stored document statistics from DOCX property parts."""

from __future__ import annotations

from dataclasses import dataclass

from lxml import etree

from .word_xml_parser import local_name, parse_xml
from ._log import get_logger


LOGGER = get_logger("document_statistics")
_EXTENDED_PROPERTIES = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"


@dataclass
class StoredStatistics:
    """Values stored in ``docProps/app.xml``. These can be out of date."""

    pages: int | None = None
    words: int | None = None
    paragraphs: int | None = None


def read_stored_statistics(payload: bytes | None) -> StoredStatistics:
    # RECON? line 27 is unused; probably a docstring-less blank or comment line.
    if not payload:
        return StoredStatistics()
    try:
        root = parse_xml(payload, "docProps/app.xml")
    except Exception as exc:
        LOGGER.warning("Stored document statistics could not be read: %s", exc)
        return StoredStatistics()
    return StoredStatistics(
        pages=_integer_child(root, "Pages"),
        words=_integer_child(root, "Words"),
        paragraphs=_integer_child(root, "Paragraphs"),
    )


def has_tracked_revisions(payload: bytes | None) -> bool:
    if not payload:
        return False
    try:
        root = parse_xml(payload, "word/settings.xml")
    except Exception as exc:
        LOGGER.warning("Document settings could not be read: %s", exc)
        return False
    return any(local_name(element) == "trackRevisions" for element in root.iter())


def _integer_child(root: etree._Element, tag: str) -> int | None:
    element = root.find(f"{{{_EXTENDED_PROPERTIES}}}{tag}")
    if element is None or not element.text:
        return None
    try:
        return int(element.text.strip())
    except ValueError:
        return None


def settings_summary(track_revisions: bool) -> str | None:
    if track_revisions:
        return "Tracked revisions are enabled. Inserted text is included and deleted text is excluded."
    return None
