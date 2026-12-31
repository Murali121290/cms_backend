"""
One place to add links without stacking them.

Every linking step (TOC, URL, email, endnotes, cross-refs, index, glossary, citations) used to call
`page.insert_link` directly, so running a step again, or linking text that already had a link
(publisher links, links from an earlier run), left two or more links on the same text.

`insert_link_replacing` removes links already covering the same text before adding the new one
(or adds nothing when an identical link is already there). `dedupe_pdf` cleans PDFs that already
have stacked links.
"""
from __future__ import annotations

from typing import Optional
import os
import re

import fitz
import weakref

# Links added in this run per page. PyMuPDF does not return newly inserted links from
# page.get_links() until the file is saved, so overlap checks also look here.
_ADDED = weakref.WeakKeyDictionary()


def _added_on(page) -> list:
    try:
        return _ADDED.setdefault(page.parent, {}).setdefault(page.number, [])
    except TypeError:
        return []

# Two links are "on the same text" when their boxes overlap this much (intersection / union).
# Union (not the smaller box) so a small link nested inside a larger one is not treated as a duplicate.
SAME_TEXT_IOU = 0.6


def _iou(a: fitz.Rect, b: fitz.Rect) -> float:
    a, b = fitz.Rect(a), fitz.Rect(b)
    inter = a & b
    if inter.is_empty:
        return 0.0
    union = a.get_area() + b.get_area() - inter.get_area()
    return inter.get_area() / union if union > 0 else 0.0


def _norm_uri(u: Optional[str]) -> str:
    u = (u or "").strip().lower().rstrip("/")
    return re.sub(r"^https?://", "", u)


def _target(link: dict) -> tuple:
    kind = link.get("kind")
    if kind == fitz.LINK_URI:
        return (kind, _norm_uri(link.get("uri")))
    if kind == fitz.LINK_GOTO:
        return (kind, link.get("page"))
    if kind == fitz.LINK_GOTOR:
        return (kind, link.get("file"), link.get("page"))
    if kind == fitz.LINK_NAMED:
        return (kind, link.get("name") or link.get("nameddest"))
    return (kind,)


def _tight_rect(page: fitz.Page, rect: fitz.Rect) -> fitz.Rect:
    """Shrink a one-line link box to the visible text height of that line.

    PyMuPDF text boxes are ~1.7x the font size tall; in tightly-leaded books that is taller than the
    line gap, so links on neighbouring lines overlap. Left/right edges are kept (full text stays
    covered). Boxes spanning several lines (TOC entries, headings) are returned unchanged.
    """
    rect = fitz.Rect(rect)
    if rect.is_empty or rect.height <= 0:
        return rect
    try:
        d = page.get_text("dict", clip=rect + (-1, -1, 1, 1))
    except Exception:
        return rect
    lines = []
    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            spans = [sp for sp in ln.get("spans", []) if sp.get("text", "").strip()]
            if not spans:
                continue
            d_x, d_y = ln.get("dir", (1, 0))
            if abs(d_y) > 0.05 or d_x < 0:
                return rect  # rotated / vertical text -> keep box as is
            lb = fitz.Rect(ln["bbox"])
            inter = lb & rect
            if inter.is_empty or inter.height < 0.5 * min(lb.height, rect.height):
                continue  # only a sliver of a neighbouring line
            size = max(sp.get("size", 0) for sp in spans)
            base = max(sp["origin"][1] for sp in spans)
            lines.append((base, size))
    if not lines:
        return rect
    bases = sorted({round(b) for b, _ in lines})
    size = max(sz for _, sz in lines)
    if size <= 0 or bases[-1] - bases[0] > 0.6 * size:
        return rect  # several lines -> keep as is
    base = max(b for b, _ in lines)
    y0 = max(rect.y0, base - 0.85 * size)
    y1 = min(rect.y1, base + 0.30 * size)
    if y1 - y0 < 0.7 * size:
        return rect
    return fitz.Rect(rect.x0, y0, rect.x1, y1)


def _trim_vertical_overlap(new_rect: fitz.Rect, others) -> fitz.Rect:
    """Cut the top/bottom strip of new_rect that overlaps links on the line above/below.
    Links on the same line (vertical centres close) are left to the duplicate logic."""
    r = fitz.Rect(new_rect)
    min_h = r.height * 0.5
    for o in others:
        o = fitz.Rect(o)
        inter = r & o
        if inter.is_empty or inter.get_area() <= 0:
            continue
        if abs((o.y0 + o.y1) / 2 - (r.y0 + r.y1) / 2) < 0.5 * min(o.height, r.height):
            continue  # same line
        if o.y0 < r.y0:          # other link is above -> move our top down
            mid = (r.y0 + o.y1) / 2
            if r.y1 - mid >= min_h:
                r.y0 = mid
        else:                    # other link is below -> move our bottom up
            mid = (r.y1 + o.y0) / 2
            if mid - r.y0 >= min_h:
                r.y1 = mid
    return r


def insert_link_replacing(page: fitz.Page, link: dict, tighten: bool = True) -> bool:
    """Add `link` to `page`, first removing links that cover the same text.
    Returns False (and adds nothing) when an identical link is already there.
    tighten=True (auto link steps): fit a one-line box to its text and keep it from overlapping links
    on the lines above/below. tighten=False (manual Edit Links): keep the box exactly as drawn."""
    orig_rect = fitz.Rect(link["from"])
    new_rect = _tight_rect(page, orig_rect) if tighten else orig_rect
    new_target = _target(link)
    # Re-read the links after each delete: link dicts go stale once the page changes.
    added = _added_on(page)
    for ar, at in added:
        if at == new_target and (_iou(new_rect, ar) >= SAME_TEXT_IOU or _iou(orig_rect, ar) >= SAME_TEXT_IOU):
            return False  # same link already added in this run
    while True:
        clash = None
        for ex in page.get_links():
            if ex.get("from") is None:
                continue
            # Compare with the original size too, so old full-height links from earlier runs are replaced, not stacked
            if _iou(new_rect, ex["from"]) < SAME_TEXT_IOU and _iou(orig_rect, ex["from"]) < SAME_TEXT_IOU:
                continue
            if _target(ex) == new_target:
                return False  # already linked to the same place
            clash = ex
            break
        if clash is None:
            break
        page.delete_link(clash)
    if tighten:
        new_rect = _trim_vertical_overlap(
            new_rect,
            [ex["from"] for ex in page.get_links() if ex.get("from") is not None] + [ar for ar, _ in added],
        )
    link = dict(link)
    link["from"] = new_rect
    page.insert_link(link)
    added.append((fitz.Rect(new_rect), new_target))
    return True


def _printed_target_match(page, link: dict) -> Optional[bool]:
    """For a TOC-style line ('Module 2 ... 13'): does the link go to the printed page number?"""
    if page is None or link.get("kind") != fitz.LINK_GOTO or link.get("page") is None or link["page"] < 0:
        return None
    m = re.search(r"([0-9]+|[ivxlcdm]+)\s*$", page.get_textbox(link["from"]).strip(), re.I)
    if not m:
        return None
    try:
        return (page.parent[link["page"]].get_label() or str(link["page"] + 1)).strip().lower() == m.group(1).lower()
    except Exception:
        return None


def _loser(a: dict, b: dict, page=None) -> dict:
    """Of two links on the same text, the one to remove. `b` is the newer one (later on the page)."""
    ka, kb = a.get("kind"), b.get("kind")
    # Two page links: keep the one that goes to the page number printed on the line.
    if ka == kb == fitz.LINK_GOTO:
        ma, mb = _printed_target_match(page, a), _printed_target_match(page, b)
        if ma and not mb:
            return b
        if mb and not ma:
            return a
    # A link into another PDF file (left over from the source files) loses to a real link.
    if ka == fitz.LINK_GOTOR and kb != fitz.LINK_GOTOR:
        return a
    if kb == fitz.LINK_GOTOR and ka != fitz.LINK_GOTOR:
        return b
    if ka == kb == fitz.LINK_URI:
        ua, ub = _norm_uri(a.get("uri")), _norm_uri(b.get("uri"))
        # Keep the full address over a cut-off one ('.../ConferenceIn-vestorPre')
        ca, cb = ua.replace("-", ""), ub.replace("-", "")
        if ca == cb and ua != ub:
            # Same address apart from hyphens: the extra one is a line-break hyphen ('in-ter-disciplinary')
            return a if ua.count("-") > ub.count("-") else b
        if ca != cb:
            if ca.startswith(cb) or (cb and cb in ca):
                return b
            if cb.startswith(ca) or (ca and ca in cb):
                return a
    return a  # otherwise the newer link wins


def dedupe_page(page: fitz.Page) -> list[dict]:
    """Remove stacked links on one page (in memory). Returns what was removed."""
    removed = []
    while True:
        links = [l for l in page.get_links() if l.get("from") is not None]
        pair = None
        for i in range(len(links)):
            for j in range(i + 1, len(links)):
                if _iou(links[i]["from"], links[j]["from"]) >= SAME_TEXT_IOU:
                    pair = (links[i], links[j])
                    break
            if pair:
                break
        if not pair:
            return removed
        lose = _loser(*pair, page=page)
        keep = pair[1] if lose is pair[0] else pair[0]
        removed.append({
            "page": page.number + 1,
            "label": page.get_label() or str(page.number + 1),
            "text": page.get_textbox(lose["from"]).strip().replace("\n", " ")[:60],
            "removed": _describe(lose),
            "kept": _describe(keep),
        })
        page.delete_link(lose)


def _describe(link: dict) -> str:
    k = link.get("kind")
    if k == fitz.LINK_URI:
        return link.get("uri") or ""
    if k == fitz.LINK_GOTO:
        return f"page {link.get('page', -1) + 1}"
    if k == fitz.LINK_GOTOR:
        return f"other file: {link.get('file') or '?'}"
    return f"link kind {k}"


def dedupe_pdf(pdf_path: str, analyze_only: bool = True) -> dict:
    """Find (and unless analyze_only, remove) stacked links in the whole PDF."""
    doc = fitz.open(pdf_path)
    try:
        removed = []
        for page in doc:
            removed.extend(dedupe_page(page))
        if removed and not analyze_only:
            tmp = pdf_path + ".dedupe.tmp.pdf"
            doc.save(tmp, garbage=0, deflate=True)
            doc.close()
            os.replace(tmp, pdf_path)
        else:
            doc.close()  # analyze: changes made in memory only, never saved
    except Exception:
        try:
            doc.close()
        except Exception:
            pass
        raise
    return {"count": len(removed), "details": removed[:500]}
