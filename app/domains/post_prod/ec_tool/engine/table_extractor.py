# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Count WordprocessingML tables."""

from __future__ import annotations

from typing import Any

from lxml import etree

from .word_xml_parser import local_name, qn
from ._log import get_logger


LOGGER = get_logger("table_extractor")


def count_tables(
    document_tree: etree._Element | None,
    header_trees: list[Any] | None = None,
    footer_trees: list[Any] | None = None,
    *,
    include_nested: bool = False,
    include_header_footer: bool = False,
) -> int:
    # RECON? lines 24-29 of the original are not visible; likely a docstring
    # (co_consts[0] of count_tables was not printed by dis) or comments.
    total = _count_tree(document_tree, include_nested=include_nested)
    if include_header_footer:
        for tree in list(header_trees or []) + list(footer_trees or []):
            total += _count_tree(tree, include_nested=include_nested)
    LOGGER.info(
        "Table count calculated: %s (nested=%s, header_footer=%s)",
        total,
        include_nested,
        include_header_footer,
    )
    return total


def _count_tree(tree: etree._Element | None, include_nested: bool) -> int:
    if tree is None:
        return 0
    total = 0
    for table in tree.iter(qn("tbl")):
        if _is_nested(table) and not include_nested:
            continue
        total += 1
    return total


def _is_nested(table: etree._Element) -> bool:
    parent = table.getparent()
    while parent is not None:
        if local_name(parent) == "tbl":
            return True
        parent = parent.getparent()
    return False
