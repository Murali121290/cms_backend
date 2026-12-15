"""
Glossary Hyperlinking Service for PDF Post-Production.

Detects defined headwords in the Glossary section of a book (e.g. bold terms followed
by an em-dash, en-dash, hyphen, or colon) and locates their occurrences in the body
text chapters. Creates internal LINK_GOTO hyperlinks so clicking a term in the body
navigates directly to its definition in the Glossary.
"""
import fitz
import re
import os
import logging
from app.domains.post_prod.web_pdf_processor.services.section_headings import match_section_heading
from collections import defaultdict
from app.domains.post_prod.web_pdf_processor.services.link_guard import insert_link_replacing as _insert_link_replacing

logger = logging.getLogger(__name__)


def _rects_overlap(rect1, rect2, threshold: float = 0.5) -> bool:
    """Check if two rectangles overlap significantly."""
    if rect1 is None or rect2 is None:
        return False
    try:
        r1 = fitz.Rect(rect1)
        r2 = fitz.Rect(rect2)
        intersection = r1 & r2
        if intersection.is_empty:
            return False
        smaller_area = min(r1.get_area(), r2.get_area())
        if smaller_area <= 0:
            return False
        return (intersection.get_area() / smaller_area) >= threshold
    except Exception:
        return False


def find_glossary_pages(doc) -> tuple[int, int]:
    """
    Find start and end page indices (0-based) of the Glossary section.
    Checks bookmarks (TOC) first, then scans back-of-book pages.
    """
    start_p = None
    end_p = None

    # 1. Bookmark TOC check
    try:
        toc = doc.get_toc(False)
        for idx, item in enumerate(toc):
            title = item[1].strip()
            if match_section_heading(title, bookmark=True) == "glossary":
                start_p = max(0, item[2] - 1)
                # Next section determines end
                for next_idx in range(idx + 1, len(toc)):
                    next_p = max(0, toc[next_idx][2] - 1)
                    if next_p > start_p:
                        end_p = next_p
                        break
                if end_p is None:
                    end_p = len(doc)
                return start_p, end_p
    except Exception as e:
        logger.debug(f"Glossary TOC check error: {e}")

    # 2. Text scan fallback
    scan_start = max(0, len(doc) - 60)
    for p_idx in range(scan_start, len(doc)):
        text = doc[p_idx].get_text()
        first_lines = [l.strip().lower() for l in text.split('\n')[:5] if l.strip()]
        if any(match_section_heading(l) == "glossary" for l in first_lines):
            start_p = p_idx
            break

    if start_p is not None:
        # Scan until next section heading or empty pages
        for p_idx in range(start_p + 1, len(doc)):
            p_text = doc[p_idx].get_text()
            first_lines = [l.strip().lower() for l in p_text.split('\n')[:5] if l.strip()]
            if any(re.match(r'^(references|bibliography|index|about\s+the\s+author|appendix)', l)
                   or match_section_heading(l) in ("references", "endnotes", "index") for l in first_lines):
                end_p = p_idx
                break
            if len(p_text.strip()) < 20:
                end_p = p_idx
                break
        if end_p is None:
            end_p = len(doc)
        return start_p, end_p

    return None, None


def _clean_invisible(text: str) -> str:
    """Strip zero-width spaces, soft hyphens, and non-breaking spaces commonly inserted in PDF glossary terms."""
    return re.sub(r'[\u200b\u200c\u200d\ufeff\xad]', '', text).replace('\xa0', ' ')


def extract_glossary_definitions(doc, start_p: int, end_p: int) -> dict:
    """
    Extract headwords defined in the Glossary section.
    Handles single-line and multi-line headwords.
    Returns: dict mapping lowercase term to {
        'term': str (original casing),
        'page_idx': int,
        'page': int (1-based),
        'rect': fitz.Rect,
        'point': fitz.Point
    }
    """
    definitions = {}

    for page_idx in range(start_p, end_p):
        page = doc[page_idx]
        blocks = [b for b in page.get_text('dict')['blocks'] if b['type'] == 0]
        # Ignore top running header and bottom footer
        content_blocks = [b for b in blocks if not (b['bbox'][1] < 45 or b['bbox'][1] > 740)]

        for b in content_blocks:
            lines = b.get('lines', [])
            for l_idx, l in enumerate(lines):
                spans = l.get('spans', [])
                for s_idx, s in enumerate(spans):
                    font = s.get('font', '').lower()
                    is_bold = 'bold' in font or 'heavy' in font or 'black' in font or (s.get('flags', 0) & 16)
                    if not is_bold:
                        continue

                    txt = _clean_invisible(s.get('text', '')).strip()
                    # Check if bold headword ends with dash or colon on this span
                    matched_spans = [s]
                    accum_txt = txt

                    # If bold span doesn't end with dash/colon, check if next span or next line continues the bold headword
                    if not any(accum_txt.endswith(d) for d in ['—', '–', '-', ':']):
                        # Check subsequent bold spans on same line
                        for k in range(s_idx + 1, len(spans)):
                            ns = spans[k]
                            n_font = ns.get('font', '').lower()
                            n_bold = 'bold' in n_font or 'heavy' in n_font or 'black' in n_font or (ns.get('flags', 0) & 16)
                            if not n_bold:
                                break
                            n_txt = _clean_invisible(ns.get('text', '')).strip()
                            accum_txt += ' ' + n_txt
                            matched_spans.append(ns)
                            if any(accum_txt.endswith(d) for d in ['—', '–', '-', ':']):
                                break

                        # If still not ending with dash/colon and at line end, check start of next line
                        wrapped_to_next_line = False
                        if not any(accum_txt.endswith(d) for d in ['—', '–', '-', ':']) and s_idx == len(spans) - 1 and l_idx + 1 < len(lines):
                            next_l = lines[l_idx + 1]
                            next_spans = next_l.get('spans', [])
                            if next_spans:
                                ns = next_spans[0]
                                n_font = ns.get('font', '').lower()
                                n_bold = 'bold' in n_font or 'heavy' in n_font or 'black' in n_font or (ns.get('flags', 0) & 16)
                                if n_bold:
                                    n_txt = _clean_invisible(ns.get('text', '')).strip()
                                    if accum_txt.endswith('-'):
                                        accum_txt = accum_txt[:-1] + n_txt
                                    else:
                                        accum_txt += ' ' + n_txt
                                    matched_spans.append(ns)
                                    wrapped_to_next_line = True

                    # Accept headword if:
                    # 1. Ends with dash or colon (e.g. "Term — Definition" or "Term: Definition")
                    # 2. Or is a bold start-of-line entry followed by non-bold definition (e.g. "Advocacy\u2002 Campaigning...")
                    has_punct = any(accum_txt.endswith(d) for d in ['—', '–', '-', ':'])
                    is_start_of_entry = (s_idx == 0 or (s_idx == 1 and not lines[l_idx]['spans'][0].get('text', '').strip()))
                    followed_by_nonbold = (len(lines[l_idx + 1].get('spans', [])) > 1) if wrapped_to_next_line else (len(matched_spans) < len(spans))

                    if has_punct or (is_start_of_entry and followed_by_nonbold):
                        clean_term = accum_txt.rstrip('—–-:\u2002\u2003\t ').strip()
                        # Exclude single letter alphabet headings like 'A', 'B', 'C'
                        if clean_term and 2 <= len(clean_term) < 90 and not clean_term.isdigit() and not re.match(r'^[A-Z]$', clean_term):
                            norm_key = clean_term.lower()
                            if norm_key not in definitions:
                                r = fitz.Rect(matched_spans[0]['bbox'])
                                for ms in matched_spans[1:]:
                                    r |= fitz.Rect(ms['bbox'])
                                definitions[norm_key] = {
                                    'term': clean_term,
                                    'page_idx': page_idx,
                                    'page': page_idx + 1,
                                    'rect': r,
                                    'point': fitz.Point(max(0, r.x0 - 10), max(0, r.y0 - 20))
                                }

    return definitions


def find_glossary_terms_in_pdf(pdf_path: str, analyze_only: bool = True) -> dict:
    """
    Scans the PDF for Glossary definitions and finds all bold/key term occurrences
    in the chapter body text (including multi-line wrapped bold terms).
    Creates links from body terms to their glossary definitions.
    """
    doc = fitz.open(pdf_path)
    start_p, end_p = find_glossary_pages(doc)

    if start_p is None:
        doc.close()
        return {
            "total_terms": 0,
            "linked": 0,
            "not_linked": 0,
            "details": [],
            "glossary_pages": []
        }

    definitions = extract_glossary_definitions(doc, start_p, end_p)
    logger.debug(f"Found {len(definitions)} glossary definitions on pages {start_p + 1} to {end_p}")

    details = []
    linked_count = 0
    not_linked_count = 0

    # Scan body pages (from chapter start up to glossary start)
    for page_idx in range(start_p):
        page = doc[page_idx]
        existing_links = page.get_links()

        blocks = [b for b in page.get_text('dict')['blocks'] if b['type'] == 0]
        p_h = page.rect.height
        content_blocks = [b for b in blocks if not (b['bbox'][3] < min(55.0, p_h * 0.08) or b['bbox'][1] > max(p_h - 50.0, p_h * 0.92))]

        # Determine dominant body font size on this page
        size_counts: dict[float, int] = {}
        for b in content_blocks:
            for l in b.get('lines', []):
                for s in l.get('spans', []):
                    txt_s = s.get('text', '').strip()
                    if txt_s:
                        sz = round(s.get('size', 0.0), 1)
                        size_counts[sz] = size_counts.get(sz, 0) + len(txt_s)
        body_size = max(size_counts, key=size_counts.get) if size_counts else 10.0

        for b in content_blocks:
            lines = b.get('lines', [])
            for l_idx, l in enumerate(lines):
                lb = l.get('bbox', [0, 0, 0, 0])
                if lb[3] < min(55.0, p_h * 0.08) or lb[1] > max(p_h - 50.0, p_h * 0.92):
                    continue
                spans = l.get('spans', [])
                non_empty_spans = [sp for sp in spans if sp.get('text', '').strip()]
                line_all_bold = bool(non_empty_spans) and all(
                    'bold' in sp.get('font', '').lower()
                    or 'heavy' in sp.get('font', '').lower()
                    or 'black' in sp.get('font', '').lower()
                    or (sp.get('flags', 0) & 16)
                    for sp in non_empty_spans
                )
                line_word_count = len(" ".join(sp.get('text', '') for sp in non_empty_spans).split())
                if line_all_bold and line_word_count <= 8:
                    continue
                for s_idx, s in enumerate(spans):
                    if round(s.get('size', 0.0), 1) >= body_size + 1.5:
                        continue
                    font = s.get('font', '').lower()
                    is_bold = 'bold' in font or 'heavy' in font or 'black' in font or (s.get('flags', 0) & 16)
                    if not is_bold:
                        continue

                    # Clean candidate text
                    cand_raw = _clean_invisible(s.get('text', '')).strip().rstrip('.,;:!?')
                    if not cand_raw or len(cand_raw) < 2 or cand_raw.isdigit():
                        continue

                    candidates_to_try = [
                        (cand_raw, [fitz.Rect(s['bbox'])])
                    ]

                    # Multi-line wrapped bold term detection:
                    # If this span is at line end and next line starts with bold span
                    if s_idx == len(spans) - 1 and l_idx + 1 < len(lines):
                        next_l = lines[l_idx + 1]
                        next_spans = next_l.get('spans', [])
                        if next_spans:
                            ns = next_spans[0]
                            n_font = ns.get('font', '').lower()
                            n_bold = 'bold' in n_font or 'heavy' in n_font or 'black' in n_font or (ns.get('flags', 0) & 16)
                            if n_bold:
                                n_raw = _clean_invisible(ns.get('text', '')).strip().rstrip('.,;:!?')
                                if cand_raw.endswith('-'):
                                    stitched = cand_raw[:-1] + n_raw
                                else:
                                    stitched = cand_raw + ' ' + n_raw
                                candidates_to_try.insert(0, (stitched, [fitz.Rect(s['bbox']), fitz.Rect(ns['bbox'])]))

                    for candidate, rect_list in candidates_to_try:
                        norm_key = candidate.lower()
                        if norm_key in definitions:
                            defn = definitions[norm_key]

                            # Check if already linked to the glossary page
                            already_linked = any(
                                l.get('kind') == fitz.LINK_GOTO and
                                l.get('page') == defn['page_idx'] and
                                any(_rects_overlap(r, fitz.Rect(l.get('from')), threshold=0.4) for r in rect_list)
                                for l in existing_links
                            )

                            if already_linked:
                                linked_count += 1
                            else:
                                not_linked_count += 1
                                if not analyze_only:
                                    for r_click in rect_list:
                                        r_expanded = fitz.Rect(r_click.x0 - 1.5, r_click.y0 - 1.5, r_click.x1 + 1.5, r_click.y1 + 1.5)
                                        _insert_link_replacing(page, {
                                            "kind": fitz.LINK_GOTO,
                                            "from": r_expanded,
                                            "page": defn['page_idx'],
                                            "to": defn['point']
                                        })
                                    already_linked = True

                            if not rect_list:
                                continue

                            details.append({
                                "term": defn['term'],
                                "body_term": candidate,
                                "body_page": page_idx + 1,
                                "glossary_page": defn['page'],
                                "is_linked": already_linked,
                                "rect": [rect_list[0].x0, rect_list[0].y0, rect_list[0].x1, rect_list[0].y1],
                                "all_rects": [[r.x0, r.y0, r.x1, r.y1] for r in rect_list]
                            })
                            break

    for item in details:
        gp = item.get("glossary_page")
        if gp and 1 <= gp <= len(doc):
            item["glossary_label"] = doc[gp - 1].get_label() or str(gp)

    if not analyze_only and (not_linked_count > 0 or details):
        temp_path = pdf_path.replace('.pdf', '_temp.pdf')
        doc.save(temp_path, incremental=False, garbage=0, deflate=True)
        doc.close()
        os.replace(temp_path, pdf_path)
    else:
        doc.close()

    return {
        "total_terms": len(details),
        "linked": linked_count if analyze_only else len(details),
        "not_linked": not_linked_count if analyze_only else 0,
        "details": details,
        "glossary_pages": list(range(start_p + 1, end_p + 1))
    }

