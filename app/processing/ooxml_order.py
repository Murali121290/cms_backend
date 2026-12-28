"""Make a DOCX's XML acceptable to Microsoft Word.

LibreOffice and python-docx read almost anything; Word refuses the whole file
("cannot be opened because there are problems with the contents") when

* a part's ``mc:Ignorable`` names a prefix that is not declared on it, or
* children of ``w:rPr``, ``w:style`` or ``w:settings`` are out of the order
  the schema gives (e.g. ``<w:highlight>`` appended after ``<w:rPrChange>``,
  ``<w:rPr>`` after ``<w:tblPr>`` in a table style, ``<w:trackRevisions>`` at
  the end of settings).

Several writers append elements (``SubElement``/``append``), so the save and
the download both finish with :func:`normalize_docx_file`, which puts those
children back in schema order and drops undeclared ignorable prefixes. It only
moves elements; it never adds, removes or changes content.
"""

from __future__ import annotations

import logging
import os
import re
import zipfile
from pathlib import Path

from lxml import etree

logger = logging.getLogger(__name__)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
SL = "http://schemas.openxmlformats.org/schemaLibrary/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _keys(ns: str, names: str) -> list[str]:
    return [f"{{{ns}}}{n}" for n in names.split()]


# CT_ParaRPr / CT_RPr (ins..moveTo only occur in a paragraph mark's rPr).
RPR_ORDER = _keys(W, """
    ins del moveFrom moveTo
    rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss
    imprint noProof snapToGrid vanish webHidden color spacing w kern position sz
    szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang
    eastAsianLayout specVanish oMath""")
RPR_LAST = f"{{{W}}}rPrChange"

STYLE_ORDER = _keys(W, """
    name aliases basedOn next link autoRedefine hidden uiPriority semiHidden
    unhideWhenUsed qFormat locked personal personalCompose personalReply rsid
    pPr rPr tblPr trPr tcPr tblStylePr""")

SETTINGS_ORDER = (
    _keys(W, """
    writeProtection view zoom removePersonalInformation removeDateAndTime
    doNotDisplayPageBoundaries displayBackgroundShape printPostScriptOverText
    printFractionalCharacterWidth printFormsData embedTrueTypeFonts
    embedSystemFonts saveSubsetFonts saveFormsData mirrorMargins
    alignBordersAndEdges bordersDoNotSurroundHeader bordersDoNotSurroundFooter
    gutterAtTop hideSpellingErrors hideGrammaticalErrors activeWritingStyle
    proofState formsDesign attachedTemplate linkStyles stylePaneFormatFilter
    stylePaneSortMethod documentType mailMerge revisionView trackRevisions
    doNotTrackMoves doNotTrackFormatting documentProtection autoFormatOverride
    styleLockTheme styleLockQFSet defaultTabStop autoHyphenation
    consecutiveHyphenLimit hyphenationZone doNotHyphenateCaps showEnvelope
    summaryLength clickAndTypeStyle defaultTableStyle evenAndOddHeaders
    bookFoldRevPrinting bookFoldPrinting bookFoldPrintingSheets
    drawingGridHorizontalSpacing drawingGridVerticalSpacing
    displayHorizontalDrawingGridEvery displayVerticalDrawingGridEvery
    doNotUseMarginsForDrawingGridOrigin drawingGridHorizontalOrigin
    drawingGridVerticalOrigin doNotShadeFormData noPunctuationKerning
    characterSpacingControl printTwoOnOne strictFirstAndLastChars
    noLineBreaksAfter noLineBreaksBefore savePreviewPicture
    doNotValidateAgainstSchema saveInvalidXml ignoreMixedContent
    alwaysShowPlaceholderText doNotDemarcateInvalidXml saveXmlDataOnly
    useXSLTWhenSaving saveThroughXslt showXMLTags alwaysMergeEmptyNamespace
    updateFields hdrShapeDefaults footnotePr endnotePr compat docVars rsids""")
    + _keys(M, "mathPr")
    + _keys(W, """
    attachedSchema themeFontLang clrSchemeMapping doNotIncludeSubdocsInStats
    doNotAutoCompressPictures forceUpgrade captions readModeInkLockDown
    smartTagType""")
    + _keys(SL, "schemaLibrary")
    + _keys(W, "shapeDefaults doNotEmbedSmartTags decimalSymbol listSeparator")
)

_RPR_RANK = {k: i for i, k in enumerate(RPR_ORDER)}
_STYLE_RANK = {k: i for i, k in enumerate(STYLE_ORDER)}
_SETTINGS_RANK = {k: i for i, k in enumerate(SETTINGS_ORDER)}


def _reorder(parent, rank: dict, unknown_rank: float) -> bool:
    """Stable-sort parent's element children by rank. Elements the table does not
    know (Word extensions such as w14:*) get ``unknown_rank``; comments and
    processing instructions stay with the element after them."""
    kids = list(parent)
    if not kids:
        return False
    keyed, pending = [], []
    for k in kids:
        if not isinstance(k.tag, str):
            pending.append(k)
            continue
        keyed.append((rank.get(k.tag, unknown_rank), pending + [k]))
        pending = []
    ranks = [r for r, _ in keyed]
    if ranks == sorted(ranks) and not pending:
        return False
    ordered = [n for _, grp in sorted(keyed, key=lambda t: t[0]) for n in grp] + pending
    if ordered == kids:
        return False
    for k in kids:
        parent.remove(k)
    parent.extend(ordered)
    return True


def _order_rpr(rpr) -> bool:
    # Extensions (w14:ligatures …) after the known ones; rPrChange always last.
    rank = dict(_RPR_RANK)
    rank[RPR_LAST] = len(RPR_ORDER) + 2
    return _reorder(rpr, rank, len(RPR_ORDER) + 1)


def _fix_ignorable(root) -> bool:
    attr = f"{{{MC}}}Ignorable"
    val = root.get(attr)
    if val is None:
        return False
    declared = {p for p in root.nsmap if p}
    keep = [p for p in val.split() if p in declared]
    if keep == val.split():
        return False
    if keep:
        root.set(attr, " ".join(keep))
    else:
        del root.attrib[attr]
    return True


def normalize_part(name: str, xml: bytes) -> tuple[bytes | None, int]:
    """Return (new bytes or None when nothing changed, number of fixes)."""
    try:
        root = etree.fromstring(xml)
    except etree.XMLSyntaxError:
        return None, 0
    fixes = int(_fix_ignorable(root))
    for rpr in root.iter(f"{{{W}}}rPr"):
        fixes += _order_rpr(rpr)
    if name == "word/styles.xml":
        for st in root.iter(f"{{{W}}}style"):
            fixes += _reorder(st, _STYLE_RANK, len(STYLE_ORDER))
    if name == "word/settings.xml":
        fixes += _reorder(root, _SETTINGS_RANK, len(SETTINGS_ORDER))
    if not fixes:
        return None, 0
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True), fixes


_PARTS = re.compile(r"^word/[^/]+\.xml$")


def normalize_docx_file(path: str | os.PathLike) -> int:
    """Normalize every word/*.xml part in place; rewrites the zip only if needed.
    Entry order and compression are kept. Returns the number of fixes."""
    path = Path(path)
    changed: dict[str, bytes] = {}
    total = 0
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if _PARTS.match(name):
                new, n = normalize_part(name, z.read(name))
                if new is not None:
                    changed[name] = new
                    total += n
    if not changed:
        return 0
    tmp = path.with_suffix(path.suffix + ".ooxml-tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, changed.get(item.filename) or zin.read(item.filename))
    os.replace(tmp, path)
    logger.info("ooxml_order: %d fix(es) in %s (%s)", total, path.name, ", ".join(sorted(changed)))
    return total


def insert_rpr_child(rpr, child) -> None:
    """Insert ``child`` into ``rpr`` at its schema position (instead of append)."""
    rpr.append(child)
    _order_rpr(rpr)
