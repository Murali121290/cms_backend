# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Configuration loading and small shared helpers."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

from .application_paths import application_directory, config_file


DEFAULT_CONFIG: dict[str, Any] = {
    "application": {
        "name": "Word to Excel Extractor",
        "version": "1.0.0",
    },
    "excel_template": {
        "filename": "Excel_Template.xlsx",
        "search_directories": [".", "templates", "resources/templates"],
        "auto_detect": True,
        "allow_manual_selection": True,
    },
    "tags": {
        "chapter_number": "CN",
        "chapter_title": "CT",
        "chapter_author": "CAU",
        "heading_level_1": "H1",
        "figure_patterns": ["FIG", "Photo"],
        "include_header_footer_tags": False,
    },
    "excel_mapping": {
        "chapter_number": "H1",
        "chapter_title": "H2",
        "chapter_author": "H3",
        "total_pages": "B6",
        "total_references": "B7",
        "total_tables": "B8",
        "figure_start_cell": "A2",
        "auto_detect_figure_column": True,
    },
    "statistics": {
        "reference_headings": ["References"],
        "stop_heading_level": "H1",
        "include_nested_tables": False,
        "include_header_footer_tables": False,
        "page_count_method": "word_com",
        "page_count_timeout_seconds": 120,
        "use_app_xml_page_fallback": True,
        "blank_line_separates_references": True,
        "merge_continuations": True,
        "reference_entry_styles": [],
        "reference_continuation_styles": [],
        "count_all_reference_sections": True,
        "reference_stop_markers": [
            "Figure Legends",
            "Figure Legend",
            "Figures",
            "Tables",
            "Index",
            "Appendix",
            "Glossary",
            "Acknowledgements",
            "Acknowledgments",
        ],
    },
    "xml": {
        "include_inserted_text": True,
        "include_deleted_text": False,
    },
    "processing": {
        "remove_duplicate_figure_tags": True,
        "recursive": False,
        "continue_on_error": True,
        "infer_chapter_from_filename": False,
    },
    "logging": {
        "level": "INFO",
        "file": "logs/application.log",
    },
}


class AppConfig:
    """JSON configuration merged over built-in defaults."""

    def __init__(self, data: dict[str, Any], source: Path | None = None) -> None:
        self.data = data
        self.source = source

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        # RECON? docstring for load() not present in constants
        selected = path if path is not None else config_file()
        merged = deepcopy(DEFAULT_CONFIG)
        if selected.is_file():
            with selected.open(encoding="utf-8") as handle:
                loaded = json.load(handle)
            if not isinstance(loaded, dict):
                raise ValueError(f"Configuration file must contain a JSON object: {selected}")
            merged = deep_merge(merged, loaded)
        return cls(merged, selected if selected.is_file() else None)

    def get(self, *keys: str, default: Any = None) -> Any:
        node = self.data
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def natural_sort_key(path: Path) -> list[Any]:
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", path.name)]


def output_workbook_path(directory: Path, moment: datetime | None = None) -> Path:
    moment = moment or datetime.now()
    stem = moment.strftime("Word_Extraction_Report_%Y%m%d_%H%M%S")
    candidate = directory / f"{stem}.xlsx"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}_{counter}.xlsx"
        counter += 1
    return candidate


def resolve_log_path(config: AppConfig) -> Path:
    configured = Path(str(config.get("logging", "file", default="logs/application.log")))
    if not configured.is_absolute():
        configured = application_directory() / configured
    configured.parent.mkdir(parents=True, exist_ok=True)
    return configured


def is_generated_tag(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return len(text) >= 3 and text.startswith("<") and text.endswith(">") and "<" not in text[1:-1]
