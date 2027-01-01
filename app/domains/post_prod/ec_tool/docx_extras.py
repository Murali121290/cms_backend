"""Word package details the engine does not report (EC Tool, phase 2 — 52-file test, Dec 2026).

- tracked revisions actually present in the file (not just the Track Changes switch)
- the top-level Word tables, so feature boxes laid out as tables are not counted as tables
- Word comments with the paragraph they are attached to (authors put art / permission sources there)
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _q(tag: str) -> str:
    return f"{{{W}}}{tag}"


# first-cell titles of WK nursing / allied-health feature boxes that are laid out as Word tables
FEATURE_TITLE = re.compile(
    r"(?i)^\s*(?:<[^<>]*>\s*)*(?:test yourself|fact|mind jogger|pause to self[- ]reflect|case study|think about it|"
    r"key (?:points?|terms?|concepts?)|clinical (?:alert|tip|pearl|judgment|application)s?|nursing (?:alert|tip|care plan)|"
    r"critical thinking|concept mastery|did you know|learning objectives?|check your understanding)\b"
)
BOX_TAG = re.compile(r"(?i)^\s*<\s*(?:CSN|CS[-\w]*|N?BX\d?[-\w]*|BOX[-\w]*|FEAT[-\w]*|SB[-\w]*)\s*>")


def _text(el) -> str:
    """Text with tracked changes accepted (inserted kept, deleted left out)."""
    out = []
    for r in el.iter(_q("r")):
        if any(a.tag == _q("del") for a in r.iterancestors()):
            continue
        for x in r:
            if x.tag == _q("t"):
                out.append(x.text or "")
            elif x.tag == _q("tab"):
                out.append("\t")
    return re.sub(r"\s+", " ", "".join(out)).strip()


class DocxExtras:
    def __init__(self, path: Path | str):
        self.zip = zipfile.ZipFile(path)
        self.doc = etree.fromstring(self.zip.read("word/document.xml"))
        self.body = self.doc.find(_q("body"))

    def close(self):
        self.zip.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- revisions
    def revisions(self) -> tuple[int, int]:
        return sum(1 for _ in self.doc.iter(_q("ins"))), sum(1 for _ in self.doc.iter(_q("del")))

    # ---- tables
    def tables(self) -> list[dict]:
        """Top-level body tables (nested tables are part of their parent): columns and first-cell text."""
        out = []
        for tbl in self.body.iter(_q("tbl")):
            if any(a.tag == _q("tbl") for a in tbl.iterancestors()):
                continue
            grid = tbl.find(_q("tblGrid"))
            cols = len(grid.findall(_q("gridCol"))) if grid is not None else 0
            if not cols:
                first_row = tbl.find(_q("tr"))
                cols = len(first_row.findall(_q("tc"))) if first_row is not None else 0
            cell = tbl.find(f"{_q('tr')}/{_q('tc')}")
            first, cell1 = "", ""
            if cell is not None:
                lines = [t for t in (_text(p) for p in cell.iter(_q("p"))) if t]
                first = lines[0] if lines else ""
                cell1 = " ".join(lines)
            all_lines = [t for t in (_text(p) for p in tbl.iter(_q("p"))) if t]
            after, sib = "", tbl.getnext()
            for _ in range(3):  # the first text line right under the table (Restrepo: 'Adapted from Clauw DJ …')
                if sib is None or sib.tag != _q("p"):
                    break
                after = _text(sib)
                if after:
                    break
                sib = sib.getnext()
            out.append({"cols": cols, "first": first[:120], "cell1": cell1[:400], "feature": is_feature(cols, first),
                        "last": (all_lines[-1] if all_lines else "")[:400], "after": (after or "")[:400]})
        return out

    # ---- comments
    def pages(self) -> int | None:
        """The page count Word saved in docProps/app.xml (as of the file's last save in Word), if any."""
        if "docProps/app.xml" not in self.zip.namelist():
            return None
        m = re.search(rb"<(?:\w+:)?Pages>(\d+)<", self.zip.read("docProps/app.xml"))
        return int(m.group(1)) if m and int(m.group(1)) > 0 else None

    def endnotes(self) -> list[str]:
        """Text of each real Word endnote (separators left out): some books keep the reference list there."""
        if "word/endnotes.xml" not in self.zip.namelist():
            return []
        root = etree.fromstring(self.zip.read("word/endnotes.xml"))
        out = []
        for en in root.iter(_q("endnote")):
            if en.get(_q("type")):
                continue
            t = _text(en)
            if t:
                out.append(t)
        return out

    def comments(self) -> list[dict]:
        """[{id, text, anchor}] — anchor = text of the paragraph where the comment starts."""
        if "word/comments.xml" not in self.zip.namelist():
            return []
        croot = etree.fromstring(self.zip.read("word/comments.xml"))
        texts = {c.get(_q("id")): re.sub(r"\s+", " ", " ".join(_text(p) for p in c.iter(_q("p")))).strip()
                 for c in croot.iter(_q("comment"))}
        anchors: dict[str, str] = {}
        for p in self.body.iter(_q("p")):
            ids = [e.get(_q("id")) for e in p.iter() if e.tag in (_q("commentRangeStart"), _q("commentReference"))]
            for cid in ids:
                anchors.setdefault(cid, _text(p))
        return [{"id": cid, "text": t, "anchor": anchors.get(cid, "")} for cid, t in texts.items() if t]


def is_feature(cols: int, first: str) -> bool:
    """A Word table that is a feature box (Test Yourself, Case Study …), not a numbered table."""
    return (cols <= 1 or bool(BOX_TAG.match(first or "")) or bool(FEATURE_TITLE.match(first or ""))
            or bool(re.search(r"_{4,}", first or "")))  # a fill-in-the-blank exercise ('1. _______ Personality traits')
