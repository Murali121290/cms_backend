"""
Suggest a link target from the text under a box the user drew (Edit Links → draw).

Order of trust:
  1. A URL / DOI the normal detector already finds on this page and that overlaps
     the box -> its full reconstructed URL (handles URLs wrapped over lines, even
     when the box covers only part of it).
  2. Parse the text under the box (plus the start of the next line when the text
     clearly continues): DOI -> https://doi.org/..., URL, e-mail -> mailto:,
     "page 45" / "p. 45" -> go to printed page 45.
  3. Nothing recognised -> return the text only; the user types the target.
"""
from __future__ import annotations

import re
from typing import Optional

import fitz

from app.domains.post_prod.web_pdf_processor.services.hyperlinks.url_detector import extract_page_urls

_DOI_RE = re.compile(r'(?:doi\s*[:.]?\s*)?(?:https?://)?(?:dx\.)?(?:doi\.org/)?(10\.\d{4,9}/[^\s"<>]+)', re.I)
_URL_RE = re.compile(r'((?:https?://|www\.)[^\s"<>]+)', re.I)
_MAIL_RE = re.compile(r'([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})')
_PAGE_RE = re.compile(r'\b(?:pages?|pp?\.)\s*([ivxlcdm]{1,7}|\d{1,4})\b', re.I)
_LISTNUM_RE = re.compile(r'^[\[\(]?\d{1,4}[\.\)\]]$')
_TRAIL = '.,;:)]}\'"\u2019\u201d'
_INVISIBLE = re.compile('[\u00ad\u200b-\u200f\u2028-\u202f\u2060-\u2064\ufeff]')


def _words(page: fitz.Page):
    out = []
    for w in page.get_text('words'):
        t = _INVISIBLE.sub('', w[4])
        if t:
            out.append((w[0], w[1], w[2], w[3], t) + tuple(w[5:]))
    return out


def _overlap(a: fitz.Rect, b: fitz.Rect) -> float:
    inter = fitz.Rect(a) & fitz.Rect(b)
    if inter.is_empty:
        return 0.0
    return abs(inter) / (min(abs(a), abs(b)) or 1.0)


def _rows(words):
    rows: list[dict] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        cy, h = (w[1] + w[3]) / 2, (w[3] - w[1])
        for r in rows[-4:]:
            if abs(r['cy'] - cy) < max(2.5, 0.45 * min(h, r['h'])):
                r['w'].append(w)
                break
        else:
            rows.append({'cy': cy, 'h': h, 'w': [w]})
    for r in rows:
        r['w'].sort(key=lambda w: w[0])
    rows.sort(key=lambda r: r['cy'])
    return rows


def _text_in_box(page: fitz.Page, rect: fitz.Rect) -> tuple[str, str]:
    """(display text, joined text). Lines are joined WITHOUT a space so a URL/DOI
    split over lines comes back whole; the next line's first word is added when the
    boxed text clearly continues ('…/j' + '.arthro…', '10.1001' + '/jama…')."""
    all_words = _words(page)
    box = fitz.Rect(rect.x0 - 1, rect.y0 - 1, rect.x1 + 1, rect.y1 + 1)
    inside = [w for w in all_words if box.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
    if not inside:
        return '', ''
    rows = _rows(inside)
    parts = [' '.join(w[4] for w in r['w']) for r in rows]
    joined = ''.join(parts)
    last = rows[-1]['w'][-1]
    tail = last[4]
    col_x = min(w[0] for w in inside)
    # the DOI / URL continues on the NEXT line ('…/j' + '.arthro…', '10.1001' + '/jama…')
    nxt = [w for w in all_words
           if w[1] > last[1] + 2 and w[1] - last[3] < (last[3] - last[1]) * 1.2
           and col_x - 200 < w[0] < rect.x1 + 5]
    nxt.sort(key=lambda w: (w[1], w[0]))
    looks_link = bool(re.search(r'(doi|10\.\d{4,9}|https?:|www\.|/)', tail, re.I))
    if nxt and not _LISTNUM_RE.match(nxt[0][4]) and not box.contains(fitz.Point(nxt[0][0] + 1, nxt[0][1] + 1)):
        nw = nxt[0][4]
        if (re.search(r'[/.\-_]$', tail) or re.match(r'^(?:doi:?)?10\.\d{4,9}$', tail, re.I)
                or (looks_link and re.match(r'^[./\-_]', nw))):
            joined += nw
    # the box starts in the MIDDLE of a wrapped DOI / URL ('/cmaj.109-5072')
    first = rows[0]['w'][0]
    if re.match(r'^[./\-_]', first[4]) or re.match(r'^[a-z0-9]', first[4]) and len(rows[0]['w']) == 1:
        prev = [w for w in all_words if w[3] < first[1] + 2 and first[1] - w[3] < (first[3] - first[1]) * 1.2
                and w[3] > first[1] - (first[3] - first[1]) * 2
                and first[0] - 5 < w[2] and w[0] < first[0] + page.rect.width * 0.45]  # same column only
        if prev:
            ly = max(w[1] for w in prev)                                     # nearest line above
            prev = [w for w in prev if abs(w[1] - ly) < 2]
        prev.sort(key=lambda w: w[0])
        # walk right from the column start; stop at the column gutter (big gap)
        chain = []
        for w in prev:
            if w[2] < first[0] - 5:
                continue
            if chain and w[0] - chain[-1][2] > 18:
                break
            chain.append(w)
        prev = chain
        if prev:
            pw = prev[-1][4]
            if re.search(r'(doi|10\.\d{4,9}|https?:|www\.)', pw, re.I) or re.search(r'[/.\-_]$', pw):
                joined = pw + joined
    return ' '.join(parts), joined


def _labels_resolve(doc: fitz.Document, token: str, after: int) -> Optional[int]:
    t = token.strip().lower()
    hits = [i for i in range(len(doc)) if (doc[i].get_label() or '').strip().lower() == t]
    if hits:
        later = [i for i in hits if i > after]
        return (later or hits)[0]
    if t.isdigit() and not any((doc[i].get_label() or '') for i in range(min(len(doc), 40))):
        n = int(t)
        return n - 1 if 1 <= n <= len(doc) else None
    return None


def suggest(doc: fitz.Document, page_no: int, rect_pts: list) -> dict:
    page = doc[page_no - 1]
    rect = fitz.Rect(*rect_pts)
    shown, joined = _text_in_box(page, rect)
    out = {'text': shown, 'kind': None, 'uri': None, 'target_page': None, 'target_label': None,
           'source': 'none', 'note': ''}

    # 1. the detector's own result (best for wrapped URLs)
    try:
        best, best_ov = None, 0.0
        for d in extract_page_urls(page):
            for r in (d.rects or ([d.primary_rect] if d.primary_rect else [])):
                ov = _overlap(rect, fitz.Rect(r))
                if ov > best_ov:
                    best, best_ov = d, ov
        if best is not None and best_ov >= 0.3 and best.reconstructed_url:
            u = best.reconstructed_url.strip()
            if not re.match(r'^(https?|ftp|mailto):', u, re.I):
                u = 'https://' + u
            out.update(kind='uri', uri=u, source='detected', note='Full URL found on the page')
            return out
    except Exception:
        pass

    if not joined:
        out['note'] = 'No text under the box'
        return out

    # 2. parse the text
    m = _DOI_RE.search(joined)
    if m:
        num = m.group(1).rstrip(_TRAIL)
        out.update(kind='uri', uri=f'https://doi.org/{num}', source='text', note='DOI')
        return out
    m = _URL_RE.search(joined)
    if m:
        u = m.group(1).rstrip(_TRAIL)
        if not u.lower().startswith('http'):
            u = 'https://' + u
        out.update(kind='uri', uri=u, source='text', note='Web address')
        return out
    m = _MAIL_RE.search(joined)
    if m:
        out.update(kind='uri', uri=f'mailto:{m.group(1)}', source='text', note='E-mail')
        return out
    m = _PAGE_RE.search(shown)
    if m:
        idx = _labels_resolve(doc, m.group(1), page_no - 1)
        if idx is not None:
            out.update(kind='goto', target_page=idx + 1, target_label=(doc[idx].get_label() or str(idx + 1)),
                       source='text', note=f'Printed page {m.group(1)}')
            return out
    out['note'] = 'No URL, DOI, e-mail or page number in this text'
    return out
