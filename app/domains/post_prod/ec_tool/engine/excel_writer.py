# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Populate a copy of the Excel template without modifying the original."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from .chapter_detector import match_worksheet
from .models import DocumentMetadata, TemplateError
from .helpers import is_generated_tag, output_workbook_path
from ._log import get_logger


LOGGER = get_logger("excel_writer")
_FIGURE_HEADERS = {"figure #", "figure#"}
_PERMISSION_SHEETS = {"permissionslog", "permissionlog"}
_DEFAULT_PERMISSION_COLUMNS = {
    "chapter_column": "B",
    "type_column": "C",
    "number_column": "D",
    "caption_column": "G",
    "credit_column": "H",
}


class ExcelWriter:
    """Copy a template and write chapter rows into the matching worksheets."""

    def __init__(
        self,
        mapping: dict[str, str],
        *,
        auto_detect_figures: bool = True,
        permission_columns: dict[str, str] | None = None,
    ) -> None:
        self.mapping = mapping
        self.auto_detect_figures = auto_detect_figures
        self.permission_columns = {**_DEFAULT_PERMISSION_COLUMNS, **(permission_columns or {})}

    def sheet_names(self, template_path: Path) -> list[str]:
        workbook = load_workbook(template_path, read_only=True, data_only=False)
        try:
            return list(workbook.sheetnames)
        finally:
            workbook.close()

    def write(
        self,
        template_path: Path,
        output_dir: Path,
        documents: list[DocumentMetadata],
    ) -> Path | None:
        template_path = template_path.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        destination = output_workbook_path(output_dir)
        if destination.resolve() == template_path:
            raise TemplateError("Refusing to overwrite the original Excel template.")

        writable = [document for document in documents if self._can_write(document)]
        if not writable:
            LOGGER.warning("Excel workbook was not created because no chapter worksheets could be updated.")
            return None

        shutil.copy2(template_path, destination)
        # NOTE: plain load_workbook(destination) -- no keep_vba, no data_only.
        workbook = load_workbook(destination)
        used: dict[str, str] = {}
        try:
            for document in documents:
                if not self._can_write(document):
                    continue
                self._write_document(workbook, document, used)
            self._write_permission_log(workbook, documents)
            workbook.save(destination)
        except PermissionError as exc:
            raise TemplateError(
                f"Excel report could not be saved. Close the file if it is open in Excel. {exc}"
            ) from exc
        finally:
            workbook.close()
        LOGGER.info("Excel output saved: %s", destination)
        return destination

    def _can_write(self, document: DocumentMetadata) -> bool:
        if document.worksheet_name is None:
            return False
        if any(message.startswith("Duplicate chapter assignment") for message in document.errors):
            return False
        return True

    def _write_document(self, workbook: Workbook, document: DocumentMetadata, used: dict[str, str]) -> None:
        expected = document.worksheet_name or ""
        matched = match_worksheet(expected, list(workbook.sheetnames))
        if matched is None:
            document.errors.append(f"Worksheet '{expected}' was not found in the Excel template.")
            document.finalize_status()
            LOGGER.error("Excel worksheet missing for %s: %s", document.file_name, expected)
            return
        if matched in used:
            document.errors.append(
                f"Duplicate chapter assignment: {matched} was already populated from "
                f"{used[matched]}. Existing worksheet data was not overwritten."
            )
            document.finalize_status()
            LOGGER.error("Duplicate chapter assignment for %s on %s", document.file_name, matched)
            return

        worksheet = workbook[matched]
        document.worksheet_name = matched
        notes = self._write_values(worksheet, document)
        document.warnings.extend(notes)
        used[matched] = document.file_name
        document.finalize_status()
        LOGGER.info("Excel worksheet identified and populated: %s for %s", matched, document.file_name)

    def _write_values(self, worksheet: Worksheet, document: DocumentMetadata) -> list[str]:
        notes: list[str] = []
        if document.chapter_state == "extracted":
            notes.extend(self._assign(worksheet, self.mapping.get("chapter_number", "H1"), document.chapter_number))
            notes.extend(self._assign(worksheet, self.mapping.get("chapter_title", "H2"), document.chapter_title))
            notes.extend(self._assign(worksheet, self.mapping.get("chapter_author", "H3"), document.chapter_author))
        if document.page_count_state == "ok":
            notes.extend(self._assign(worksheet, self.mapping.get("total_pages", "B6"), document.total_pages))
        elif document.page_count_state == "unavailable":
            notes.extend(self._assign(worksheet, self.mapping.get("total_pages", "B6"), "N/A"))
        if document.reference_state == "ok":
            notes.extend(self._assign(worksheet, self.mapping.get("total_references", "B7"), document.total_references))
        elif document.reference_state == "unavailable":
            notes.extend(self._assign(worksheet, self.mapping.get("total_references", "B7"), "N/A"))
        if document.table_state == "ok":
            notes.extend(self._assign(worksheet, self.mapping.get("total_tables", "B8"), document.total_tables))
        if document.figure_state == "extracted":
            notes.extend(self._write_figures(worksheet, document.figure_tags))
        return [note for note in notes if note]

    def _write_permission_log(self, workbook: Workbook, documents: list[DocumentMetadata]) -> None:
        legends = [(document, item) for document in documents for item in document.legends]
        if not legends:
            return
        worksheet = _permission_sheet(workbook)
        if worksheet is None:
            LOGGER.warning("Permissions Log sheet was not found. Legend rows were not written.")
            return
        columns = self.permission_columns
        row = _first_permission_row(worksheet, columns)
        written = 0
        for document, item in legends:
            notes: list[str] = []
            chapter = document.normalized_chapter
            notes.extend(self._assign(worksheet, f"{columns['chapter_column']}{row}", chapter))
            notes.extend(self._assign(worksheet, f"{columns['type_column']}{row}", item.kind))
            number_cell = f"{columns['number_column']}{row}"
            notes.extend(self._assign(worksheet, number_cell, item.number))
            if not _blocked_reason(worksheet[number_cell]):
                worksheet[number_cell].number_format = "@"
            notes.extend(self._assign(worksheet, f"{columns['caption_column']}{row}", item.caption))
            notes.extend(self._assign(worksheet, f"{columns['credit_column']}{row}", item.credit))
            document.warnings.extend(note for note in notes if note)
            row += 1
            written += 1
            if row > 20000:
                LOGGER.warning("Permissions Log row limit was reached. Later legend rows were not written.")
                break
        LOGGER.info("Permissions Log rows written: %s", written)

    def _assign(self, worksheet: Worksheet, coordinate: str, value) -> list[str]:  # 'value' is unannotated in the original
        if value is None or not coordinate:
            return []
        cell = worksheet[coordinate]
        blocked = _blocked_reason(cell)
        if blocked:
            return [blocked]
        cell.value = value
        return []

    def _write_figures(self, worksheet: Worksheet, tags: list[str]) -> list[str]:
        start_cell = self.mapping.get("figure_start_cell", "A2")
        column, row, mode = resolve_figure_origin(worksheet, start_cell, self.auto_detect_figures)
        notes: list[str] = []
        if mode == "occupied":
            return [
                f"Figure start cell {start_cell} contains template content and no figure column was detected. "
                "Figure tags were not written."
            ]
        if mode.startswith("figure table"):
            LOGGER.info("Figure tags start at row %s (%s).", row, mode)
        _clear_generated_tags(worksheet, column, row)
        cursor = row
        last_row = row + max(len(tags) + 40, len(tags) * 2)
        for tag in tags:
            placed = False
            while cursor <= last_row:
                cell = worksheet.cell(cursor, column)
                cursor += 1
                blocked = _blocked_reason(cell)
                if blocked:
                    notes.append(blocked)
                    continue
                if cell.value not in (None, "") and not is_generated_tag(cell.value):
                    continue
                cell.value = tag
                placed = True
                break
            if placed:
                continue
            notes.append(f"No empty figure cell was available for {tag}.")
        return notes


def resolve_figure_origin(worksheet: Worksheet, start_cell: str, auto_detect: bool) -> tuple[int, int, str]:
    letters, row = coordinate_from_string(start_cell)
    column = column_index_from_string(letters)
    current = worksheet.cell(row, column).value
    if current in (None, "") or is_generated_tag(current):
        return column, row, "configured"
    if auto_detect:
        header_row = _find_figure_header(worksheet, column)
        if header_row is not None:
            return column, header_row + 1, f"figure table header in row {header_row}"
    return column, row, "occupied"


def _find_figure_header(worksheet: Worksheet, column: int) -> int | None:
    last_row = max(worksheet.max_row or 1, 1)
    for row in range(1, last_row + 1):
        value = worksheet.cell(row, column).value
        if isinstance(value, str) and value.strip().casefold() in _FIGURE_HEADERS:
            return row
    return None


def _clear_generated_tags(worksheet: Worksheet, column: int, start_row: int) -> None:
    last_row = max(worksheet.max_row or start_row, start_row)
    for row in range(start_row, last_row + 1):
        cell = worksheet.cell(row, column)
        if is_generated_tag(cell.value) and not _is_formula(cell):
            cell.value = None


def _permission_sheet(workbook: Workbook) -> Worksheet | None:
    for name in workbook.sheetnames:
        compact = re.sub(r"\s+", "", name).casefold()
        if compact in _PERMISSION_SHEETS:
            return workbook[name]
    return None


def _first_permission_row(worksheet: Worksheet, columns: dict[str, str]) -> int:
    letters = [
        columns["chapter_column"],
        columns["type_column"],
        columns["number_column"],
        columns["caption_column"],
        columns["credit_column"],
    ]
    header_row = 6
    chapter_column = columns["chapter_column"]
    for row in range(1, 16):
        value = worksheet[f"{chapter_column}{row}"].value
        if isinstance(value, str) and "chap" in value.casefold():
            header_row = row
            break
    row = header_row + 1
    while row < header_row + 20000:
        if all(_cell_empty(worksheet[f"{letter}{row}"].value) for letter in letters):
            return row
        row += 1
    return row


def _cell_empty(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _blocked_reason(cell: Cell) -> str | None:
    if _is_formula(cell):
        return f"{cell.coordinate} contains a formula and was left unchanged."
    worksheet = cell.parent
    coordinate = cell.coordinate
    for merged in worksheet.merged_cells.ranges:
        if coordinate in merged and coordinate != merged.start_cell.coordinate:
            return f"{coordinate} is inside merged range {merged.coord} and was left unchanged."
    return None


def _is_formula(cell: Cell) -> bool:
    value = cell.value
    return cell.data_type == "f" or (isinstance(value, str) and value.startswith("="))
