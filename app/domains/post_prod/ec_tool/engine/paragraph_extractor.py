# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Build ordered paragraph lists from a DOCX package."""

from __future__ import annotations

import re

from .docx_package_reader import DocxPackageReader
from .models import ParagraphInfo, ParsedDocument
from .word_xml_parser import iter_paragraph_elements, parse_xml, style_name_map
from ._log import get_logger


LOGGER = get_logger("paragraph_extractor")
_HEADER_RE = re.compile(r"word/header\d+\.xml$", re.IGNORECASE)
_FOOTER_RE = re.compile(r"word/footer\d+\.xml$", re.IGNORECASE)


class ParagraphExtractor:
    """Read document, header, and footer paragraphs in document order."""

    def __init__(
        self,
        package: DocxPackageReader,
        *,
        include_inserted: bool = True,
        include_deleted: bool = False,
    ) -> None:
        self.package = package
        self.include_inserted = include_inserted
        self.include_deleted = include_deleted

    def extract(self) -> ParsedDocument:
        # (line 27: docstring, not recoverable)
        document_bytes = self.package.read("word/document.xml")
        if document_bytes is None:
            from .models import InvalidDocxError

            raise InvalidDocxError(
                f"DOCX package is missing word/document.xml: {self.package.path.name}"
            )
        document_tree = parse_xml(document_bytes, "word/document.xml")
        styles_bytes = self.package.read("word/styles.xml")
        styles_tree = parse_xml(styles_bytes, "word/styles.xml") if styles_bytes else None
        names = style_name_map(styles_tree)

        body = _find_local(document_tree, "body")
        if body is None:
            body = document_tree
        paragraphs = list(
            iter_paragraph_elements(
                body,
                container="body",
                table_depth=0,
                include_inserted=self.include_inserted,
                include_deleted=self.include_deleted,
            )
        )
        _apply_style_names(paragraphs, names)

        headers, header_trees = self._read_stories(_HEADER_RE, "header", names)
        footers, footer_trees = self._read_stories(_FOOTER_RE, "footer", names)
        LOGGER.info(
            "Word XML parsed: %s body paragraphs, %s header paragraphs, %s footer paragraphs",
            len(paragraphs),
            len(headers),
            len(footers),
        )
        return ParsedDocument(
            body_paragraphs=paragraphs,
            header_paragraphs=headers,
            footer_paragraphs=footers,
            document_tree=document_tree,
            header_trees=header_trees,
            footer_trees=footer_trees,
            style_names=names,
        )

    def _read_stories(self, pattern: re.Pattern[str], container: str, names: dict[str, str]):
        paragraphs = []
        trees = []
        index = 0
        for part_name in self.package.list_parts():
            if not pattern.search(part_name):
                continue
            payload = self.package.read(part_name)
            if payload is None:
                continue
            tree = parse_xml(payload, part_name)
            trees.append(tree)
            extracted = list(
                iter_paragraph_elements(
                    tree,
                    container=container,
                    table_depth=0,
                    include_inserted=self.include_inserted,
                    include_deleted=self.include_deleted,
                    index_start=index,
                )
            )
            _apply_style_names(extracted, names)
            paragraphs.extend(extracted)
            index += len(extracted)
        return paragraphs, trees


def _apply_style_names(paragraphs: list[ParagraphInfo], names: dict[str, str]) -> None:
    for paragraph in paragraphs:
        if not paragraph.style_id:
            continue
        paragraph.style_name = names.get(paragraph.style_id, paragraph.style_id)


def _find_local(element, name: str):
    for child in element:
        from .word_xml_parser import local_name

        # (line 108: blank/comment, not recoverable)
        if local_name(child) == name:
            return child
    return None
