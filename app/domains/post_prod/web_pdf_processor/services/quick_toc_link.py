"""
Quick TOC Link — Acrobat-style one-key TOC linking, made faster.

  * quick_link():  the user selects a TOC line in the preview and presses Alt+L.
                   We read the printed page number at the end of the line, map it
                   to the PDF page via page labels (or the printed-number map),
                   find the heading on that page and link to it. Optional
                   two-way back-link (heading -> TOC line).
  * unlink():      remove the link on a selected TOC line (and its back-link).
  * check():       list every TOC line with a page number and say if it is
                   linked (ok), not linked (missing), linked to another page
                   (wrong) or its page number can't be found (unknown).

All rectangles exchanged with the UI are FRACTIONS of page.rect
([x0, y0, x1, y1], 0..1, top-left origin) so the viewer's zoom never matters.
Every link is inserted through link_guard.insert_link_replacing, so the usual
overlap / duplicate rules apply.
"""
from __future__ import annotations

import re
from typing import Optional

import fitz

from app.domains.post_prod.web_pdf_processor.services.link_guard import insert_link_replacing
from app.domains.post_prod.web_pdf_processor.services import toc_service

# a page number token, optionally glued to dot leaders ("....63", "63.")
_NUM_RE = re.compile(r'^[\.\u2026\u00b7\u2022_\s]*(\d{1,4}|[ivxlcdm]{1,7})[\.\)]?$', re.I)
_LEADER_RE = re.compile(r'^[\.\u2026\u00b7\u2022_\-\u2013\u2014\s]+$')
_ALPHA_RE = re.compile(r'[A-Za-z\u00c0-\uffff]')
_LABEL_ONLY_RE = re.compile(r'^(?:chapter|part|section|unit|module|lesson|book)$', re.I)


# ── geometry helpers ─────────────────────────────────────────────────────────
def _to_pts(page: fitz.Page, frac) -> fitz.Rect:
    r = page.rect
    return fitz.Rect(r.x0 + frac[0] * r.width, r.y0 + frac[1] * r.height,
                     r.x0 + frac[2] * r.width, r.y0 + frac[3] * r.height)


def _to_frac(page: fitz.Page, rect: fitz.Rect) -> list[float]:
    r = page.rect
    return [round((rect.x0 - r.x0) / r.width, 5), round((rect.y0 - r.y0) / r.height, 5),
            round((rect.x1 - r.x0) / r.width, 5), round((rect.y1 - r.y0) / r.height, 5)]


def _overlap_ratio(a: fitz.Rect, b: fitz.Rect) -> float:
    inter = fitz.Rect(a) & fitz.Rect(b)
    if inter.is_empty:
        return 0.0
    small = min(abs(a), abs(b)) or 1.0
    return abs(inter) / small


def _rows(words) -> list[dict]:
    """Group words into visual rows (same baseline band), each sorted left->right."""
    rows: list[dict] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        cy, h = (w[1] + w[3]) / 2, (w[3] - w[1])
        for r in rows[-6:]:
            if abs(r['cy'] - cy) < max(2.5, 0.45 * min(h, r['h'])):
                r['w'].append(w)
                break
        else:
            rows.append({'cy': cy, 'h': h, 'w': [w]})
    for r in rows:
        r['w'].sort(key=lambda w: w[0])
    rows.sort(key=lambda r: r['cy'])
    return rows


def _union(ws) -> fitz.Rect:
    r = fitz.Rect(ws[0][:4])
    for w in ws[1:]:
        r |= fitz.Rect(w[:4])
    return r


# ── page label resolution ───────────────────────────────────────────────────
class _Labels:
    def __init__(self, doc: fitz.Document):
        self.doc = doc
        self.labels = [(doc[i].get_label() or '').strip().lower() for i in range(len(doc))]
        self._pm = None

    def label_of(self, idx: int) -> str:
        l = self.labels[idx] if 0 <= idx < len(self.labels) else ''
        return l or str(idx + 1)

    def resolve(self, token: str, after_idx: int) -> Optional[int]:
        t = token.strip().lower()
        hits = [i for i, l in enumerate(self.labels) if l and l == t]
        if hits:
            later = [i for i in hits if i > after_idx]
            return (later or hits)[0]
        if any(self.labels):
            # the PDF has labels but none matches: still try the printed-number map
            pass
        if self._pm is None:
            try:
                self._pm = toc_service.build_page_map(self.doc) or {}
            except Exception:
                self._pm = {}
        if t.isdigit():
            v = self._pm.get(int(t))
            return v if isinstance(v, int) else None
        rm = self._pm.get('_roman') or {}
        v = rm.get(t)
        return v if isinstance(v, int) else None


# ── TOC line parsing ────────────────────────────────────────────────────────
def _split_number(row_words, start_x: float):
    """From a row, scan right of start_x, skipping dot leaders; return the first
    page-number token (word tuple) or None."""
    for w in row_words:
        if w[0] < start_x - 0.5:
            continue
        txt = w[4]
        if _LEADER_RE.match(txt):
            continue
        if _NUM_RE.match(txt):
            return w
        return None
    return None


def _num_value(w) -> str:
    return _NUM_RE.match(w[4]).group(1)


def _clean_title(text: str) -> str:
    t = re.sub(r'[\.\u2026\u00b7\u2022_]{2,}.*$', '', text)           # cut at dot leaders
    t = re.sub(r'\s+', ' ', t).strip(' .\u2026\t')
    return t


def _heading_rect(page: fitz.Page, title: str) -> Optional[fitz.Rect]:
    cands = [title]
    stripped = re.sub(r'^(?:chapter|part|section|unit)?\s*[\divxlcdm]+[\s\.:\-\u2013\u2014\u2018\u2019]+', '', title, flags=re.I).strip()
    if stripped and stripped != title:
        cands.append(stripped)
    words = stripped.split() if stripped else title.split()
    if len(words) > 6:
        cands.append(' '.join(words[:6]))
    for c in cands:
        try:
            r = toc_service.find_title_on_page(page, c)
        except Exception:
            r = None
        if r:
            return fitz.Rect(r)
    # sub-headings can sit anywhere on the page: search the whole page, top-most hit
    for c in cands:
        if len(c) < 4:
            continue
        try:
            hits = page.search_for(c)
        except Exception:
            hits = []
        if hits:
            hits = sorted(hits, key=lambda r: (r.y0, r.x0))
            r = fitz.Rect(hits[0])
            for h in hits[1:]:                      # wrapped heading: next line(s)
                if 0 < h.y0 - r.y1 < r.height * 1.2:
                    r |= h
            return r
    return None


def _goto_links(page: fitz.Page) -> list[dict]:
    return [l for l in page.get_links() if l.get('kind') == fitz.LINK_GOTO and l.get('from') is not None]


# ── core: link one TOC line ─────────────────────────────────────────────────
def _selected_rows(page: fitz.Page, sel_rects: list[fitz.Rect]):
    words = page.get_text('words')
    rows = _rows(words)
    out = []
    for r in rows:
        picked = [w for w in r['w']
                  if any(fitz.Rect(s.x0 - 2, s.y0 - 2, s.x1 + 2, s.y1 + 2).contains(
                      fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for s in sel_rects)]
        if picked:
            out.append((r, picked))
    return out


def _parse_selection(page: fitz.Page, sel_rects: list[fitz.Rect]):
    """Return (title, number_token|None, link_rects[list[Rect]])."""
    sel_rows = _selected_rows(page, sel_rects)
    if not sel_rows:
        return None, None, []
    number = None
    link_rects: list[fitz.Rect] = []
    title_parts: list[str] = []
    for i, (row, picked) in enumerate(sel_rows):
        last = i == len(sel_rows) - 1
        words = list(picked)
        num_w = None
        if last:
            # number inside the selection (trailing) …
            tail = [w for w in words if not _LEADER_RE.match(w[4])]
            if len(tail) > 1 and _NUM_RE.match(tail[-1][4]):
                num_w = tail[-1]
                words = [w for w in words if w is not num_w and w[0] < num_w[0]]
            # … or just right of it, after leaders
            if num_w is None:
                num_w = _split_number(row['w'], max(w[2] for w in words))
            if num_w is not None:
                number = _num_value(num_w)
        words = [w for w in words if not _LEADER_RE.match(w[4])]
        if not words:
            continue
        rect = _union(words)
        if num_w is not None:
            rect |= fitz.Rect(num_w[:4])
        link_rects.append(rect)
        title_parts.append(' '.join(w[4] for w in words))
    # A wrapped entry gets ONE box over all its lines (number to page number),
    # like the auto TOC linker does — not one box per line.
    if len(link_rects) > 1:
        whole = fitz.Rect(link_rects[0])
        for r in link_rects[1:]:
            whole |= r
        link_rects = [whole]
    return _clean_title(' '.join(title_parts)), number, link_rects


def quick_link(doc: fitz.Document, page_no: int, sel_fracs: list, two_way: bool = False,
               target_page_no: Optional[int] = None, target_fracs: Optional[list] = None) -> dict:
    """Link a TOC line. page_no / target_page_no are 1-based."""
    if page_no < 1 or page_no > len(doc):
        return {'status': 'error', 'message': f'Page {page_no} out of range'}
    src = doc[page_no - 1]
    sel = [_to_pts(src, f) for f in (sel_fracs or []) if f and len(f) == 4]
    title, number, link_rects = _parse_selection(src, sel)
    if not link_rects:
        return {'status': 'error', 'message': 'No text found in the selection'}
    labels = _Labels(doc)

    # 1. target page
    if target_page_no:
        tidx = target_page_no - 1
    elif number:
        tidx = labels.resolve(number, page_no - 1)
    else:
        tidx = None
    if tidx is None or not (0 <= tidx < len(doc)):
        return {'status': 'need_target', 'title': title, 'number': number,
                'message': (f'Printed page "{number}" not found' if number else 'No page number at the end of this line')}
    if tidx == page_no - 1:
        return {'status': 'error', 'message': 'Target is the same page as the TOC line'}
    tgt = doc[tidx]

    # 2. heading on the target page
    heading = None
    if target_fracs:
        t_rows = _selected_rows(tgt, [_to_pts(tgt, f) for f in target_fracs if f and len(f) == 4])
        ws = [w for _, p in t_rows for w in p]
        if ws:
            heading = _union(ws)
    if heading is None and title:
        heading = _heading_rect(tgt, title)

    # 3. forward link (no duplicates; a wrong link on the same line is replaced)
    existing = [l for l in _goto_links(src) if any(_overlap_ratio(fitz.Rect(l['from']), r) > 0.5 for r in link_rects)]
    same = [l for l in existing if l.get('page') == tidx]
    wrong = [l for l in existing if l.get('page') != tidx]
    for l in wrong:
        src.delete_link(l)
    status = 'already' if same and not wrong else ('fixed' if wrong else 'linked')
    if not same:
        for r in link_rects:
            insert_link_replacing(src, {'kind': fitz.LINK_GOTO, 'from': fitz.Rect(r), 'page': tidx})

    # 4. back-link
    back = None
    if two_way:
        if heading is None:
            back = 'not_found'
        else:
            has = any(l.get('page') == page_no - 1 and _overlap_ratio(fitz.Rect(l['from']), heading) > 0.3
                      for l in _goto_links(tgt))
            if has:
                back = 'exists'
            else:
                insert_link_replacing(tgt, {'kind': fitz.LINK_GOTO, 'from': fitz.Rect(heading), 'page': page_no - 1})
                back = 'added'

    return {
        'status': status,
        'title': title,
        'number': number,
        'target_page': tidx + 1,
        'target_label': labels.label_of(tidx),
        'back_link': back,
        'heading_found': heading is not None,
        'rects': [_to_frac(src, r) for r in link_rects],
    }


def unlink(doc: fitz.Document, page_no: int, sel_fracs: list) -> dict:
    src = doc[page_no - 1]
    sel = [_to_pts(src, f) for f in (sel_fracs or []) if f and len(f) == 4]
    title, _number, link_rects = _parse_selection(src, sel)
    if not link_rects:
        return {'removed': 0, 'back_removed': 0}
    hits = [l for l in _goto_links(src) if any(_overlap_ratio(fitz.Rect(l['from']), r) > 0.5 for r in link_rects)]
    targets = {l.get('page') for l in hits if l.get('page') is not None}
    for l in hits:
        src.delete_link(l)
    back_removed = 0
    for tidx in targets:
        if not (0 <= tidx < len(doc)) or not title:
            continue
        tgt = doc[tidx]
        heading = _heading_rect(tgt, title)
        if heading is None:
            continue
        for l in _goto_links(tgt):
            if l.get('page') == page_no - 1 and _overlap_ratio(fitz.Rect(l['from']), heading) > 0.3:
                tgt.delete_link(l)
                back_removed += 1
    return {'removed': len(hits), 'back_removed': back_removed, 'title': title}


# ── TOC check ───────────────────────────────────────────────────────────────
def _page_entries(page: fitz.Page) -> list[dict]:
    """TOC entries on one page: rows ending in a page number; wrapped lines joined."""
    ph = page.rect.height
    entries: list[dict] = []
    pending: Optional[dict] = None
    for row in _rows(page.get_text('words')):
        if row['cy'] < 0.06 * ph or row['cy'] > 0.94 * ph:   # running head / folio
            continue
        ws = row['w']
        seg: list = []
        joined_this_row = False
        for i, w in enumerate(ws):
            nxt = ws[i + 1] if i + 1 < len(ws) else None
            is_num = bool(_NUM_RE.match(w[4])) and not _LEADER_RE.match(w[4])
            gap_after = (nxt[0] - w[2]) if nxt else 999
            real = [x for x in seg if not _LEADER_RE.match(x[4])]
            label_only = len(real) == 1 and _LABEL_ONLY_RE.match(real[0][4] or '')
            if is_num and real and not label_only and any(_ALPHA_RE.search(x[4]) for x in real) and (gap_after >= 25 or nxt is None):
                rects = [_union(real) | fitz.Rect(w[:4])]
                title = ' '.join(x[4] for x in real)
                if pending and not joined_this_row and abs(pending['x0'] - real[0][0]) < 40 \
                        and 0 < row['cy'] - pending['cy'] <= pending['h'] * 2.2:
                    rects = pending['rects'] + rects
                    title = pending['title'] + ' ' + title
                pending = None
                joined_this_row = True
                if len(rects) > 1:
                    whole = fitz.Rect(rects[0])
                    for r in rects[1:]:
                        whole |= r
                    rects = [whole]
                entries.append({'title': _clean_title(title), 'number': _num_value(w), 'rects': rects})
                seg = []
            else:
                seg.append(w)
        real = [x for x in seg if not _LEADER_RE.match(x[4])]
        if real and any(_ALPHA_RE.search(x[4]) for x in real):
            if pending and abs(pending['x0'] - real[0][0]) < 40 and 0 < row['cy'] - pending['cy'] <= pending['h'] * 2.2 \
                    and len(pending['rects']) < 3:
                pending = {'x0': pending['x0'], 'cy': row['cy'], 'h': row['h'],
                           'rects': pending['rects'] + [_union(real)], 'title': pending['title'] + ' ' + ' '.join(x[4] for x in real)}
            else:
                pending = {'x0': real[0][0], 'cy': row['cy'], 'h': row['h'],
                           'rects': [_union(real)], 'title': ' '.join(x[4] for x in real)}
        else:
            pending = None if not joined_this_row else pending
    return entries


def check(doc: fitz.Document) -> dict:
    labels = _Labels(doc)
    try:
        toc_pages = toc_service.get_toc_page_indices(doc) or []
    except Exception:
        toc_pages = []
    out = []
    counts = {'ok': 0, 'missing': 0, 'wrong': 0, 'unknown': 0}
    for pidx in toc_pages:
        page = doc[pidx]
        links = _goto_links(page)
        for e in _page_entries(page):
            tidx = labels.resolve(e['number'], pidx)
            on_line = [l for l in links if any(_overlap_ratio(fitz.Rect(l['from']), r) > 0.5 for r in e['rects'])]
            linked_to = sorted({l.get('page') for l in on_line if l.get('page') is not None})
            if tidx is None:
                status = 'unknown'
            elif not on_line:
                status = 'missing'
            elif tidx in linked_to:
                status = 'ok'
            else:
                status = 'wrong'
            has_back = None
            if tidx is not None and 0 <= tidx < len(doc):
                has_back = any(l.get('page') == pidx for l in _goto_links(doc[tidx]))
            counts[status] += 1
            out.append({
                'toc_page': pidx + 1,
                'toc_label': labels.label_of(pidx),
                'title': e['title'],
                'number': e['number'],
                'target_page': (tidx + 1) if tidx is not None else None,
                'target_label': labels.label_of(tidx) if tidx is not None else None,
                'linked_to': [p + 1 for p in linked_to],
                'linked_to_labels': [labels.label_of(p) for p in linked_to],
                'status': status,
                'has_back_link': has_back,
                'rects': [_to_frac(page, r) for r in e['rects']],
            })
    return {'toc_pages': [p + 1 for p in toc_pages], 'counts': counts, 'total': len(out), 'entries': out}
