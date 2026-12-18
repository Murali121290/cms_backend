# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Shared data models for extraction, progress reporting, and Excel output."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


class ExtractionError(Exception):
    """Base error raised while reading a Word document."""


class InvalidDocxError(ExtractionError):
    """The file is missing, truncated, or not a valid DOCX package."""


class PasswordProtectedError(ExtractionError):
    """The DOCX package is encrypted and cannot be read."""


class TemplateError(Exception):
    """The Excel template is missing or cannot be opened."""


class ProcessingCancelled(Exception):
    """The user cancelled batch processing."""


@dataclass
class ParagraphInfo:
    """One paragraph reconstructed from WordprocessingML, in document order."""

    index: int
    text: str
    style_id: Optional[str] = None
    style_name: Optional[str] = None
    numbering_id: Optional[str] = None
    numbering_level: Optional[str] = None
    parent_container: str = "body"
    table_nesting: int = 0
    hyperlink_ids: list[str] = field(default_factory=list)
    element: Any = None

    @property
    def numbered(self) -> bool:
        # (docstring/comment line 46 not preserved in bytecode)
        return bool(self.numbering_id) and self.numbering_id != "0"


@dataclass
class ReferenceEntry:
    """One bibliographic entry inside a References section."""

    start_index: int
    end_index: int
    text: str
    kind: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class ReferenceResult:
    """Outcome of reference-section detection and entry counting."""

    section_found: bool
    start_paragraph_index: Optional[int] = None
    end_paragraph_index: Optional[int] = None
    total_count: Optional[int] = None
    entries: list[ReferenceEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    multiple_sections: bool = False
    section_count: int = 0
    strategy: str = ""


@dataclass
class PageCountResult:
    """Rendered page count, or an explicit unavailable result."""

    value: Optional[int]
    source: Optional[str]
    warning: Optional[str] = None


@dataclass
class LegendItem:
    """One figure, table, or box from the end-of-chapter legend sections."""

    kind: str
    number: str
    caption: str
    credit: str = ""


@dataclass
class DocumentMetadata:
    """Extraction result for a single DOCX file.

    ``None`` counts mean the value was not requested or is not applicable.
    State fields distinguish "not requested" from "could not be determined".
    """

    file_name: str
    file_path: str = ""

    chapter_number: Optional[str] = None
    chapter_title: Optional[str] = None
    chapter_author: Optional[str] = None
    normalized_chapter: Optional[int] = None
    worksheet_name: Optional[str] = None

    figure_tags: list[str] = field(default_factory=list)
    legends: list[LegendItem] = field(default_factory=list)
    legend_state: str = "skipped"

    total_pages: Optional[int] = None
    page_count_source: Optional[str] = None
    page_count_state: str = "skipped"

    total_references: Optional[int] = None
    reference_state: str = "skipped"
    reference_result: Optional[ReferenceResult] = None

    total_tables: Optional[int] = None
    table_state: str = "skipped"

    chapter_state: str = "skipped"
    figure_state: str = "skipped"

    status: str = "Pending"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def finalize_status(self) -> None:
        # (docstring/comment line 135 not preserved in bytecode)
        if self.errors:
            self.status = "Error"
            return
        if self.warnings:
            self.status = "Warning"
            return
        self.status = "Success"


@dataclass
class ProcessingOptions:
    """Switches shared by the GUI, the CLI, and the processor."""

    extract_chapter_metadata: bool = True
    extract_figure_tags: bool = True
    calculate_page_count: bool = True
    calculate_reference_count: bool = True
    calculate_table_count: bool = True
    remove_duplicate_figure_tags: bool = True
    include_nested_tables: bool = False
    include_header_footer_tables: bool = False
    recursive: bool = False
    continue_on_error: bool = True
    include_inserted_text: bool = True
    include_deleted_text: bool = False
    infer_chapter_from_filename: bool = False


@dataclass
class ProgressUpdate:
    """One progress notification emitted while a batch is running."""

    current_file: str
    completed: int
    total: int
    stage: str
    percent: int
    message: str = ""


@dataclass
class BatchResult:
    """Combined result of a batch extraction and optional Excel export."""

    documents: list[DocumentMetadata] = field(default_factory=list)
    output_path: Optional[str] = None
    cancelled: bool = False
    fatal_error: Optional[str] = None

    @property
    def success_count(self) -> int:
        return sum(1 for item in self.documents if item.status == "Success")

    @property
    def warning_count(self) -> int:
        return sum(1 for item in self.documents if item.status == "Warning")

    @property
    def error_count(self) -> int:
        return sum(1 for item in self.documents if item.status == "Error")


@dataclass
class CancellationToken:
    """Cooperative cancel flag checked between documents and stages."""

    _cancelled: bool = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled


@dataclass
class ParsedDocument:
    """WordprocessingML content kept in memory for one document."""

    body_paragraphs: list[ParagraphInfo] = field(default_factory=list)
    header_paragraphs: list[ParagraphInfo] = field(default_factory=list)
    footer_paragraphs: list[ParagraphInfo] = field(default_factory=list)
    document_tree: Any = None
    header_trees: list[Any] = field(default_factory=list)
    footer_trees: list[Any] = field(default_factory=list)
    style_names: dict[str, str] = field(default_factory=dict)
    stored_pages: Optional[int] = None
    stored_words: Optional[int] = None
    track_revisions: bool = False
