# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Batch processor shared by the command-line and desktop interfaces."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .chapter_detector import (
    infer_chapter_from_filename,
    normalize_chapter_number,
    worksheet_name_for,
    match_worksheet,
)
from .docx_package_reader import DocxPackageReader
from .document_statistics import has_tracked_revisions, read_stored_statistics, settings_summary
from .excel_writer import ExcelWriter
from .legend_extractor import extract_legends
from .models import (
    BatchResult,
    CancellationToken,
    DocumentMetadata,
    ExtractionError,
    PageCountResult,
    ProcessingCancelled,
    ProcessingOptions,
    ProgressUpdate,
)
from .page_count_service import PageCountService
from .paragraph_extractor import ParagraphExtractor
from .reference_extractor import extract_references
from .table_extractor import count_tables
from .tag_extractor import extract_chapter_fields, extract_figure_tags
from .helpers import AppConfig
from ._log import get_logger


LOGGER = get_logger("processor")


class DocumentProcessor:
    """Run the WordprocessingML extraction pipeline and write Excel output."""

    def __init__(self, config: AppConfig, page_count_service: PageCountService | None = None) -> None:
        self.config = config
        self.page_count_service = page_count_service
        mapping = {
            "chapter_number": config.get("excel_mapping", "chapter_number", default="H1"),
            "chapter_title": config.get("excel_mapping", "chapter_title", default="H2"),
            "chapter_author": config.get("excel_mapping", "chapter_author", default="H3"),
            "total_pages": config.get("excel_mapping", "total_pages", default="B6"),
            "total_references": config.get("excel_mapping", "total_references", default="B7"),
            "total_tables": config.get("excel_mapping", "total_tables", default="B8"),
            "figure_start_cell": config.get("excel_mapping", "figure_start_cell", default="A2"),
        }
        permission_columns = {
            "chapter_column": config.get("permission_log", "chapter_column", default="B"),
            "type_column": config.get("permission_log", "type_column", default="C"),
            "number_column": config.get("permission_log", "number_column", default="D"),
            "caption_column": config.get("permission_log", "caption_column", default="G"),
            "credit_column": config.get("permission_log", "credit_column", default="H"),
        }
        self.writer = ExcelWriter(
            mapping,
            auto_detect_figures=bool(config.get("excel_mapping", "auto_detect_figure_column", default=True)),
            permission_columns=permission_columns,
        )

    def process_files(
        self,
        files: list[Path],
        options: ProcessingOptions,
        template_path: Path | None = None,
        progress: Callable[[ProgressUpdate], None] | None = None,
        cancellation: CancellationToken | None = None,
    ) -> BatchResult:
        # (docstring line ~76 not preserved)
        sheet_names = self._sheet_names(template_path)
        result = BatchResult()
        service, owns_service = self._page_service(options)
        total = len(files)
        try:
            for index, path in enumerate(files):
                self._check_cancelled(cancellation)
                metadata = self.process_file(
                    path,
                    options,
                    sheet_names=sheet_names,
                    page_service=service,
                    progress=progress,
                    cancellation=cancellation,
                    completed_files=index,
                    total_files=total,
                )
                result.documents.append(metadata)
                self._emit(
                    progress,
                    ProgressUpdate(
                        current_file=path.name,
                        completed=index + 1,
                        total=total,
                        stage="Document complete",
                        percent=_percent(index + 1, total),
                        message=f"{path.name} finished with status {metadata.status}.",
                    ),
                )
                if not options.continue_on_error and metadata.status == "Error":
                    LOGGER.error("Processing stopped after an error in %s.", path.name)
                    break
        except ProcessingCancelled:
            result.cancelled = True
            LOGGER.warning("Processing cancelled.")
        finally:
            if owns_service and service is not None:
                service.close()
        self._flag_duplicate_chapters(result.documents)
        LOGGER.info(
            "Processing completed: %s success, %s warning, %s error.",
            result.success_count,
            result.warning_count,
            result.error_count,
        )
        return result

    def process_file(
        self,
        path: Path,
        options: ProcessingOptions,
        *,
        sheet_names: list[str] | None = None,
        page_service: PageCountService | None = None,
        progress: Callable[[ProgressUpdate], None] | None = None,
        cancellation: CancellationToken | None = None,
        completed_files: int = 0,
        total_files: int = 1,
    ) -> DocumentMetadata:
        # (docstring line ~136 not preserved)
        metadata = DocumentMetadata(file_name=path.name, file_path=str(path))
        stages = _stages(options)
        try:
            self._stage(progress, path, completed_files, total_files, stages, "Loading DOCX package", cancellation)
            with DocxPackageReader(path) as package:
                self._stage(progress, path, completed_files, total_files, stages, "Parsing Word XML", cancellation)
                parsed = ParagraphExtractor(
                    package,
                    include_inserted=options.include_inserted_text,
                    include_deleted=options.include_deleted_text,
                ).extract()
                stored = read_stored_statistics(package.read("docProps/app.xml"))
                parsed.stored_pages = stored.pages
                parsed.track_revisions = has_tracked_revisions(package.read("word/settings.xml"))
                numbering = package.read("word/numbering.xml")
                if numbering:
                    LOGGER.info("Numbering information loaded for %s.", path.name)
                if parsed.track_revisions:
                    message = settings_summary(True)
                    if message:
                        metadata.warnings.append(message)
                paragraphs = parsed.body_paragraphs
                if options.extract_chapter_metadata:
                    self._stage(progress, path, completed_files, total_files, stages, "Extracting chapter metadata", cancellation)
                    self._chapters(metadata, paragraphs, options)
                if options.extract_figure_tags:
                    self._stage(progress, path, completed_files, total_files, stages, "Extracting figure tags", cancellation)
                    self._figures(metadata, paragraphs, parsed, options)
                # Legends are ALWAYS extracted (no option gate).
                self._stage(progress, path, completed_files, total_files, stages, "Extracting legends", cancellation)
                metadata.legends = extract_legends(paragraphs)
                metadata.legend_state = "extracted"
                if options.calculate_table_count:
                    self._stage(progress, path, completed_files, total_files, stages, "Calculating table count", cancellation)
                    metadata.total_tables = count_tables(
                        parsed.document_tree,
                        parsed.header_trees,
                        parsed.footer_trees,
                        include_nested=options.include_nested_tables,
                        include_header_footer=options.include_header_footer_tables,
                    )
                    metadata.table_state = "ok"
                if options.calculate_reference_count:
                    self._stage(progress, path, completed_files, total_files, stages, "Extracting references", cancellation)
                    reference_result = extract_references(paragraphs, self.config)
                    metadata.reference_result = reference_result
                    metadata.warnings.extend(reference_result.warnings)
                    if reference_result.section_found:
                        metadata.total_references = reference_result.total_count
                        metadata.reference_state = "ok"
                    else:
                        metadata.total_references = None
                        metadata.reference_state = "unavailable"
                stored_pages = parsed.stored_pages
            # Page count runs after the DOCX package is closed.
            if options.calculate_page_count:
                self._stage(progress, path, completed_files, total_files, stages, "Calculating page count", cancellation)
                self._pages(metadata, path, stored_pages, page_service)
            # NOTE: "Identifying worksheet" is listed in _stages() but no _stage() call is made for it.
            self._assign_worksheet(metadata, sheet_names or [], options)
        except ProcessingCancelled:
            raise
        except ExtractionError as exc:
            metadata.errors.append(str(exc))
            LOGGER.error("Document failed: %s (%s)", path.name, exc)
        except Exception as exc:
            metadata.errors.append(f"Unexpected error while processing {path.name}: {exc}")
            LOGGER.exception("Unexpected error while processing %s", path.name)
        metadata.finalize_status()
        return metadata

    def write_workbook(
        self,
        documents: list[DocumentMetadata],
        template_path: Path,
        output_dir: Path,
    ) -> Path | None:
        # (docstring line ~213 not preserved)
        LOGGER.info("Populating Excel workbook from %s", template_path)
        return self.writer.write(template_path, output_dir, documents)

    def _chapters(self, metadata: DocumentMetadata, paragraphs, options: ProcessingOptions) -> None:
        number, title, author, warnings = extract_chapter_fields(
            paragraphs,
            number_tag=str(self.config.get("tags", "chapter_number", default="CN")),
            title_tag=str(self.config.get("tags", "chapter_title", default="CT")),
            author_tag=str(self.config.get("tags", "chapter_author", default="CAU")),
        )
        metadata.chapter_number = number
        metadata.chapter_title = title
        metadata.chapter_author = author
        metadata.chapter_state = "extracted"
        metadata.warnings.extend(warnings)
        normalized = normalize_chapter_number(number)
        if normalized is None and options.infer_chapter_from_filename:
            inferred = infer_chapter_from_filename(metadata.file_name)
            if inferred is not None:
                normalized = inferred
                metadata.warnings.append(f"Chapter number was inferred from the file name as {inferred}.")
        elif normalized is None:
            inferred = infer_chapter_from_filename(metadata.file_name)
            if inferred is not None:
                metadata.warnings.append(
                    f"No chapter-number tag was found. The file name contains {inferred}, "
                    "but chapter numbers are not inferred unless that option is enabled."
                )
        metadata.normalized_chapter = normalized

    def _figures(self, metadata: DocumentMetadata, paragraphs, parsed, options: ProcessingOptions) -> None:
        selected = list(paragraphs)
        if bool(self.config.get("tags", "include_header_footer_tags", default=False)):
            selected.extend(parsed.header_paragraphs)
            selected.extend(parsed.footer_paragraphs)
        keywords = [str(item) for item in self.config.get("tags", "figure_patterns", default=["FIG", "Photo"])]
        metadata.figure_tags = extract_figure_tags(
            selected,
            keywords=keywords,
            remove_duplicates=options.remove_duplicate_figure_tags,
        )
        metadata.figure_state = "extracted"

    def _pages(
        self,
        metadata: DocumentMetadata,
        path: Path,
        stored_pages: int | None,
        service: PageCountService | None,
    ) -> None:
        if service is None:
            metadata.page_count_state = "unavailable"
            metadata.warnings.append("Page count could not be obtained reliably and is reported as N/A.")
            return
        counted = service.page_count(path, fallback_pages=stored_pages)
        metadata.total_pages = counted.value
        metadata.page_count_source = counted.source
        if counted.warning:
            metadata.warnings.append(counted.warning)
        metadata.page_count_state = "ok" if counted.value is not None else "unavailable"

    def _assign_worksheet(self, metadata: DocumentMetadata, sheet_names: list[str], options: ProcessingOptions) -> None:
        if not options.extract_chapter_metadata and metadata.normalized_chapter is None:
            return
        if metadata.normalized_chapter is None:
            metadata.warnings.append("No worksheet was selected because the chapter number is missing.")
            return
        expected = worksheet_name_for(metadata.normalized_chapter)
        if sheet_names:
            matched = match_worksheet(expected, sheet_names)
            if matched is None:
                metadata.worksheet_name = expected
                metadata.warnings.append(f"Worksheet '{expected}' was not found in the template.")
            else:
                metadata.worksheet_name = matched
        else:
            metadata.worksheet_name = expected
        LOGGER.info("Excel worksheet identified for %s: %s", metadata.file_name, metadata.worksheet_name)

    def _flag_duplicate_chapters(self, documents: list[DocumentMetadata]) -> None:
        seen: dict[str, str] = {}
        for document in documents:
            name = document.worksheet_name
            if not name:
                continue
            if name in seen:
                document.errors.append(
                    f"Duplicate chapter assignment: {name} is already used by "
                    f"{seen[name]}. The worksheet was not overwritten."
                )
                document.finalize_status()
                LOGGER.error("Duplicate chapter assignment: %s and %s both map to %s", seen[name], document.file_name, name)
            else:
                seen[name] = document.file_name

    def _sheet_names(self, template_path: Path | None) -> list[str]:
        if template_path is None:
            return []
        try:
            return self.writer.sheet_names(template_path)
        except Exception as exc:
            LOGGER.warning("Template worksheets could not be read before processing: %s", exc)
            return []

    def _page_service(self, options: ProcessingOptions) -> tuple[PageCountService | None, bool]:
        if not options.calculate_page_count:
            return None, False
        if self.page_count_service is not None:
            return self.page_count_service, False
        timeout = int(self.config.get("statistics", "page_count_timeout_seconds", default=120))
        allow_fallback = bool(self.config.get("statistics", "use_app_xml_page_fallback", default=True))
        return PageCountService(timeout_seconds=timeout, allow_fallback=allow_fallback), True

    def _stage(
        self,
        progress,
        path: Path,
        completed: int,
        total: int,
        stages: list[str],
        stage: str,
        cancellation,
    ) -> None:
        self._check_cancelled(cancellation)
        if stage not in stages:
            return
        position = stages.index(stage) + 1
        fraction = (completed + position / max(len(stages), 1)) / max(total, 1)
        self._emit(
            progress,
            ProgressUpdate(
                current_file=path.name,
                completed=completed,
                total=total,
                stage=stage,
                percent=max(0, min(99, int(fraction * 100))),
                message=f"{path.name}: {stage}",
            ),
        )

    @staticmethod
    def _emit(progress, update: ProgressUpdate) -> None:
        if progress is not None:
            progress(update)

    @staticmethod
    def _check_cancelled(cancellation: CancellationToken | None) -> None:
        if cancellation is not None and cancellation.is_cancelled():
            raise ProcessingCancelled("Processing was cancelled.")


def options_from_config(config: AppConfig) -> ProcessingOptions:
    # (docstring line 351 not preserved)
    return ProcessingOptions(
        remove_duplicate_figure_tags=bool(config.get("processing", "remove_duplicate_figure_tags", default=True)),
        recursive=bool(config.get("processing", "recursive", default=False)),
        continue_on_error=bool(config.get("processing", "continue_on_error", default=True)),
        include_nested_tables=bool(config.get("statistics", "include_nested_tables", default=False)),
        include_header_footer_tables=bool(config.get("statistics", "include_header_footer_tables", default=False)),
        include_inserted_text=bool(config.get("xml", "include_inserted_text", default=True)),
        include_deleted_text=bool(config.get("xml", "include_deleted_text", default=False)),
        infer_chapter_from_filename=bool(config.get("processing", "infer_chapter_from_filename", default=False)),
    )


def _stages(options: ProcessingOptions) -> list[str]:
    stages = ["Loading DOCX package", "Parsing Word XML"]
    if options.extract_chapter_metadata:
        stages.append("Extracting chapter metadata")
    if options.extract_figure_tags:
        stages.append("Extracting figure tags")
    stages.append("Extracting legends")
    if options.calculate_table_count:
        stages.append("Calculating table count")
    if options.calculate_reference_count:
        stages.append("Extracting references")
    if options.calculate_page_count:
        stages.append("Calculating page count")
    stages.append("Identifying worksheet")
    return stages


def _percent(completed: int, total: int) -> int:
    if total <= 0:
        return 0
    return max(0, min(100, int(completed / total * 100)))
