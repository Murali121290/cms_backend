# Recovered from WordToExcelExtractor 1.0.0 (S4Carlisle holds the rights); see docs/ec_tool_reference.
# Imports rewritten for CMS. Logic kept as recovered; EC Tool rules on top live in ec_tool/extract.py.
"""Low-level WordprocessingML helpers.

The parser reads XML that has already been loaded. It does not modify the
source tree and does not know about Excel or the user interface.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from lxml import etree

from .models import InvalidDocxError, ParagraphInfo


NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}

W_NS = NS["w"]
R_NS = NS["r"]
R_ID = f"{{{R_NS}}}id"


def qn(tag: str) -> str:
    # (line 31: docstring, not recoverable)
    return f"{{{W_NS}}}{tag}"


def local_name(element: Any) -> str:
    # (line 36: docstring, not recoverable)
    return etree.QName(element).localname


def parse_xml(data: bytes, part_name: str = "document.xml") -> etree._Element:
    # (line 41: docstring, not recoverable)
    try:
        return etree.fromstring(data)
    except etree.XMLSyntaxError as exc:
        raise InvalidDocxError(f"Invalid Word XML in {part_name}: {exc}") from exc


def paragraph_text(
    paragraph: etree._Element,
    *,
    include_inserted: bool = True,
    include_deleted: bool = False,
) -> str:
    # (lines 54-59: docstring, not recoverable)
    parts: list[str] = []  # RECON? annotation on local unknown

    def walk(node: etree._Element) -> None:
        for child in node:
            name = local_name(child)
            if name == "txbxContent":
                # Text boxes are emitted as their own paragraphs.
                continue
            if name in {"del", "moveFrom"}:
                if include_deleted:
                    walk(child)
                continue
            if name in {"ins", "moveTo"}:
                if include_inserted:
                    walk(child)
                continue
            if name == "AlternateContent":
                choice = _child(child, "Choice")
                walk(choice if choice is not None else child)
                continue
            if name in {"instrText", "delInstrText"}:
                continue
            if name == "delText":
                if include_deleted and child.text:
                    parts.append(child.text)
                continue
            if name == "t":
                if child.text:
                    parts.append(child.text)
                continue
            if name == "tab":
                parts.append("\t")
                continue
            if name in {"br", "cr"}:
                parts.append("\n")
                continue
            if name == "noBreakHyphen":
                parts.append("-")
                continue
            walk(child)

    walk(paragraph)
    return "".join(parts)


def paragraph_style_id(paragraph: etree._Element) -> str | None:
    # (line 105: docstring, not recoverable)
    properties = paragraph.find(qn("pPr"))
    if properties is None:
        return None
    style = properties.find(qn("pStyle"))
    if style is None:
        return None
    return style.get(qn("val"))


def paragraph_numbering(paragraph: etree._Element) -> tuple[str, str] | None:
    # (lines 116-119: docstring, not recoverable)
    properties = paragraph.find(qn("pPr"))
    if properties is None:
        return None
    numbering = properties.find(qn("numPr"))
    if numbering is None:
        return None
    num_id_element = numbering.find(qn("numId"))
    level_element = numbering.find(qn("ilvl"))
    num_id = num_id_element.get(qn("val")) if num_id_element is not None else None
    level = level_element.get(qn("val")) if level_element is not None else "0"
    if not num_id or num_id == "0":
        return None
    return num_id, level or "0"


def hyperlink_ids(paragraph: etree._Element) -> list[str]:
    # (line 136: docstring, not recoverable)
    found = []
    for element in paragraph.iter(qn("hyperlink")):
        relationship_id = element.get(R_ID)
        if relationship_id:
            found.append(relationship_id)
    return found


def iter_paragraph_elements(
    element: etree._Element,
    *,  # RECON? line 147 has no annotation NOP; '*' inferred (only index_start in kwdefaults)
    container: str,
    table_depth: int,
    include_inserted: bool,
    include_deleted: bool,
    index_start: int = 0,
) -> Iterator[ParagraphInfo]:
    # (line 154: docstring, not recoverable)
    index = index_start

    def emit(paragraph: etree._Element, parent: str, depth: int) -> Iterator[ParagraphInfo]:
        nonlocal index
        numbering = paragraph_numbering(paragraph)
        info = ParagraphInfo(
            index=index,
            text=paragraph_text(
                paragraph,
                include_inserted=include_inserted,
                include_deleted=include_deleted,
            ),
            style_id=paragraph_style_id(paragraph),
            numbering_id=numbering[0] if numbering else None,
            numbering_level=numbering[1] if numbering else None,
            parent_container=parent,
            table_nesting=depth,
            hyperlink_ids=hyperlink_ids(paragraph),
            element=paragraph,
        )
        index += 1
        yield info
        for text_box in _direct_text_boxes(paragraph):
            yield from walk(text_box, "textbox" if parent == "body" else parent, depth)

    def walk(node: etree._Element, parent: str, depth: int) -> Iterator[ParagraphInfo]:
        for child in node:
            name = local_name(child)
            if name == "p":
                yield from emit(child, parent, depth)
            elif name == "tbl":
                yield from walk_table(child, parent, depth)
            elif name in {"del", "moveFrom"}:
                if not include_deleted:
                    continue
                yield from walk(child, parent, depth)
            elif name in {"ins", "moveTo"}:
                if not include_inserted:
                    continue
                yield from walk(child, parent, depth)
            elif name == "sdt":
                content = child.find(qn("sdtContent"))
                if content is None:
                    continue
                yield from walk(content, parent, depth)
            elif name == "AlternateContent":
                choice = _child(child, "Choice")
                target = choice if choice is not None else _child(child, "Fallback")
                if target is None:
                    continue
                yield from walk(target, parent, depth)
            elif name in {
                "bookmarkStart",
                "bookmarkEnd",
                "commentRangeStart",
                "commentRangeEnd",
                "proofErr",
                "sectPr",
            }:
                continue
            elif _contains_block(child):
                yield from walk(child, parent, depth)

    def walk_table(table: etree._Element, parent: str, depth: int) -> Iterator[ParagraphInfo]:
        next_depth = depth + 1
        next_parent = parent if parent in {"header", "footer"} else "table"
        for child in table:
            name = local_name(child)
            if name == "tr":
                for cell_child in child:
                    cell_name = local_name(cell_child)
                    if cell_name == "tc":
                        yield from walk(cell_child, next_parent, next_depth)
                    elif cell_name == "sdt":
                        content = cell_child.find(qn("sdtContent"))
                        if content is None:
                            continue
                        yield from walk(content, next_parent, next_depth)
            elif name == "sdt":
                content = child.find(qn("sdtContent"))
                if content is None:
                    continue
                yield from walk(content, next_parent, next_depth)
            elif _contains_block(child) and name not in {"tblPr", "tblGrid"}:
                yield from walk(child, next_parent, next_depth)

    yield from walk(element, container, table_depth)


def style_name_map(styles_root: etree._Element | None) -> dict[str, str]:
    # (line 232: docstring, not recoverable)
    if styles_root is None:
        return {}
    mapping = {}
    for style in styles_root.findall(qn("style")):
        style_id = style.get(qn("styleId"))
        name_element = style.find(qn("name"))
        if not style_id or name_element is None:
            continue
        mapping[style_id] = name_element.get(qn("val")) or style_id
    return mapping


def _child(element: etree._Element, name: str) -> etree._Element | None:
    for child in element:
        if local_name(child) == name:
            return child
    return None


def _contains_block(element: etree._Element) -> bool:
    for descendant in element.iter():
        if descendant is element:
            continue
        if local_name(descendant) in {"p", "tbl"}:
            return True
    return False


def _direct_text_boxes(paragraph: etree._Element) -> list[etree._Element]:
    # (line 261: docstring, not recoverable)
    boxes = []
    for text_box in paragraph.iter(qn("txbxContent")):
        if _inside_fallback(text_box):
            continue
        node = text_box.getparent()
        nested_paragraph = False
        while node is not None and node is not paragraph:
            if local_name(node) == "p":
                nested_paragraph = True
                break
            node = node.getparent()
        if nested_paragraph:
            continue
        boxes.append(text_box)
    return boxes


def _inside_fallback(element: etree._Element) -> bool:
    node = element.getparent()
    while node is not None:
        if local_name(node) == "Fallback":
            return True
        node = node.getparent()
    return False
