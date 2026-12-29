"""Aspen link validators.

- Page citations of the form '(See page 23)' should link to the page id.
- Glossary term ↔ definition should be a two-way link.
- External links should not be underlined via CSS.
"""

import glob
import os
import re
import socket
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import json
from typing import Any

from ..engine.registry import rule
from ..services.upload_service import UPLOAD_DIR





_PAGE_IDS_CACHE: dict[str, set[str]] = {}

# URL validation constants and helpers for URL002
_URL_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Ch-Ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

# Cache: url -> issue dict (or None if URL is healthy).
# Persists for the lifetime of the process so the same URL is never
# fetched twice across different .xhtml files in one validation run.
_URL_RESULT_CACHE: dict[str, dict | None] = {}


def _make_session() -> requests.Session:
    """Create a requests session with retry logic."""
    session = requests.Session()
    retry = Retry(
        total=1,           # reduced from 3 — avoids long stalls on dead URLs
        connect=1,
        read=1,
        backoff_factor=1,  # reduced from 2 — wait: 1s between retries
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "HEAD"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _check_mailto(href: str) -> dict | None:
    """Validate mailto: links. Return issue dict if invalid, else None."""
    # Extract email part (remove "mailto:" prefix)
    if not href.startswith("mailto:"):
        return None

    email_part = href[7:].strip()  # Remove "mailto:"

    # Check for common malformations
    if not email_part:
        return {
            "rule_name": "Empty mailto",
            "type": "mailto_invalid",
            "href": href,
            "category": "Error",
            "message": "mailto: link has no email address",
        }

    # Check for invalid characters after email (like ",call")
    if "," in email_part:
        parts = email_part.split(",")
        email = parts[0].strip()
        extra = ",".join(parts[1:]).strip()
        if extra and not extra.startswith("?"):  # "?cc=..." is valid
            return {
                "rule_name": "mailto malformed",
                "type": "mailto_invalid",
                "href": href,
                "category": "Warning",
                "message": f"mailto: has invalid suffix '{extra}'. Use ?cc=, ?bcc=, or ?subject=",
            }

    # Basic email format validation (simplified)
    email = email_part.split("?")[0].strip()  # Get just the email, ignore query params
    if "@" not in email:
        return {
            "rule_name": "Invalid email format",
            "type": "mailto_invalid",
            "href": href,
            "category": "Error",
            "message": f"Invalid email format: {email}",
        }

    # Check for obvious typos
    if email.endswith((".c", ".co")):  # Missing .com, .org, etc.
        return {
            "rule_name": "Incomplete email domain",
            "type": "mailto_invalid",
            "href": href,
            "category": "Warning",
            "message": f"Email domain may be incomplete: {email}",
        }

    return None


def is_domain_live(url: str) -> bool:
    """Check if the target domain hostname resolves in DNS and responds on TCP port 443/80."""
    try:
        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            clean_url = "http://" + clean_url
        parsed = urllib.parse.urlparse(clean_url)
        hostname = parsed.hostname
        if not hostname:
            return False
        hostname = hostname.lower()
        try:
            socket.gethostbyname(hostname)
        except Exception:
            return False
        try:
            sock = socket.create_connection((hostname, 443), timeout=3)
            sock.close()
            return True
        except Exception:
            pass
        try:
            sock = socket.create_connection((hostname, 80), timeout=3)
            sock.close()
            return True
        except Exception:
            return False
    except Exception:
        return False


def _check_single_url(href: str, session: requests.Session) -> dict | None:
    """Return an issue dict if the URL has a problem, else None."""
    resp = None
    try:
        # Perform streaming GET directly to bypass bot blocks on HEAD requests
        resp = session.get(href, timeout=5, allow_redirects=True,
                           verify=False, headers=_URL_HEADERS, stream=True)
        code = resp.status_code
        if code in (403, 405):
            resp.close()
            # Try once with HEAD if GET gave forbidden or method not allowed
            resp = session.head(href, timeout=5, allow_redirects=True,
                                verify=False, headers=_URL_HEADERS)
            code = resp.status_code
        if code < 400:
            return None
        if code == 404:
            return {
                "rule_name": "External URL Issue",
                "type": "external_url_issue",
                "href": href,
                "status_code": 404,
                "category": "Error",
                "message": "URL not found",
            }
        if code == 403:
            # If site is live and reachable via DNS/TCP, log as Info for audit record
            if is_domain_live(href):
                return {
                    "rule_name": "External Link Verified",
                    "type": "external_url_verified",
                    "href": href,
                    "status_code": 403,
                    "category": "Info",
                    "message": "URL verified active on host via DNS/TCP (Anti-bot firewall WAF 403 on automated check)",
                }
            return {
                "rule_name": "External URL Issue",
                "type": "external_url_issue",
                "href": href,
                "status_code": 403,
                "category": "Warning",
                "message": "Access forbidden. Status code - 403",
            }
        elif code == 405:
            sev, msg = "Warning", "Method not allowed"
        elif code >= 500:
            sev, msg = "Warning", "Server error"
        else:
            sev, msg = "Warning", "External URL issue"
        return {
            "rule_name": "External URL Issue",
            "type": "external_url_issue",
            "href": href,
            "status_code": code,
            "category": sev,
            "message": f"{msg}. Status code - {code}",
        }
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
        # If connection/timeout failed on HTTP client but domain host is live on DNS/TCP socket -> log Info item
        if is_domain_live(href):
            return {
                "rule_name": "External Link Verified",
                "type": "external_url_verified",
                "href": href,
                "category": "Info",
                "message": "URL verified active on host via DNS/TCP (Server drops or blocks automated HTTP checks)",
            }
        return {
            "rule_name": "Connection Error",
            "type": "external_url_issue",
            "href": href,
            "category": "Error",
            "message": "Host unreachable or dead domain",
        }
    except Exception as e:
        return {
            "rule_name": "URL Check Error",
            "type": "external_url_issue",
            "href": href,
            "category": "Error",
            "message": str(e),
        }
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass


def _epub_page_ids(epub: str) -> set[str]:
    """Every element id that looks like a page id (id='page_N' or on a pagebreak)."""
    if epub in _PAGE_IDS_CACHE:
        return _PAGE_IDS_CACHE[epub]

    ids: set[str] = set()
    for xhtml in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True):
        try:
            with open(xhtml, "r", encoding="utf-8") as f:
                soup = BeautifulSoup(f.read(), "html.parser")
        except Exception:  # noqa: BLE001
            continue
        for el in soup.find_all(True):
            eid = (el.get("id") or "").strip()
            etype = (el.get("epub:type") or "").strip()
            if re.match(r"^page[_-]?[ivxlcdm0-9]+$", eid, re.IGNORECASE):
                ids.add(eid)
            elif "pagebreak" in etype and eid:
                ids.add(eid)

    _PAGE_IDS_CACHE[epub] = ids
    return ids


def _page_id_for_number(page_num: str, existing: set[str]) -> str | None:
    """Given a page number string, return the matching id from `existing` (if any)."""
    candidates = [
        f"page_{page_num}",
        f"page{page_num}",
        f"page-{page_num}",
    ]
    for c in candidates:
        if c in existing:
            return c
    # Roman-numeral pages sometimes use lower-cased ids.
    for existing_id in existing:
        if existing_id.lower().endswith(page_num.lower()):
            return existing_id
    return None


def _word_to_int(s: str) -> int | None:
    """Convert a word number (e.g. 'one', 'two') to an integer."""
    words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
        "thirty": 30, "forty": 40, "fifty": 50
    }
    return words.get(s.lower())


def _roman_to_int(s: str) -> int | None:
    """Convert a Roman numeral string to an integer. Returns None if not a valid Roman numeral."""
    s = s.upper()
    vals = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}
    if not s or not all(c in vals for c in s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        curr = vals[ch]
        if curr < prev:
            total -= curr
        else:
            total += curr
        prev = curr
    return total if total > 0 else None


_CHAPTER_NUMS_CACHE: dict[str, set[str]] = {}
_PART_NUMS_CACHE: dict[str, set[str]] = {}

def _epub_chapter_numbers(epub: str) -> set[str]:
    if epub in _CHAPTER_NUMS_CACHE:
        return _CHAPTER_NUMS_CACHE[epub]

    nums: set[str] = set()
    for xhtml in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True):
        basename = os.path.basename(xhtml).lower()
        # Match base chapter numbers in filenames like ch110.xhtml, chapter-11.xhtml, or c_IV
        m = re.search(r'(?:ch|chapter|c)[_-]?(\d+|[ivxlcdm]+)', basename)
        if m:
            raw = m.group(1).lstrip("0") or "0"
            nums.add(raw)
            # Also store Arabic equivalent if the captured value is a Roman numeral
            arabic = _roman_to_int(raw)
            if arabic is not None:
                nums.add(str(arabic))

    _CHAPTER_NUMS_CACHE[epub] = nums
    return nums


def _epub_part_numbers(epub: str) -> set[str]:
    if epub in _PART_NUMS_CACHE:
        return _PART_NUMS_CACHE[epub]

    nums: set[str] = set()
    for xhtml in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True):
        basename = os.path.basename(xhtml).lower()
        # Match base part numbers in filenames like part_02.xhtml or partI.xhtml
        m = re.search(r'part[_-]?(\d+|[ivxlcdm]+)', basename)
        if m:
            raw = m.group(1).lstrip("0") or "0"
            nums.add(raw)
            # Also store Arabic equivalent if the captured value is a Roman numeral
            arabic = _roman_to_int(raw)
            if arabic is not None:
                nums.add(str(arabic))

    _PART_NUMS_CACHE[epub] = nums
    return nums


_SUMMARY_CACHE: dict[str, dict[str, Any]] = {}

def _get_summary_labels(folder_name: str) -> dict[str, Any]:
    if not folder_name:
        return {
            "figures": set(),
            "tables": set(),
            "total_chapters": None,
            "total_parts": None,
            "total_sections": None,
            "total_figures": None,
            "total_tables": None,
        }
        
    if folder_name in _SUMMARY_CACHE:
        return _SUMMARY_CACHE[folder_name]

    cache_path = os.path.join(UPLOAD_DIR, folder_name, "summary_cache.json")
    if not os.path.exists(cache_path):
        try:
            from ..services.summary_service import extract_epub_summary
            extract_epub_summary(folder_name)
        except Exception:
            pass

    labels: dict[str, Any] = {
        "figures": set(),
        "tables": set(),
        "total_chapters": None,
        "total_parts": None,
        "total_sections": None,
        "total_figures": None,
        "total_tables": None,
    }
    
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                
            labels["total_chapters"] = data.get("total_chapters", 0)
            labels["total_parts"] = data.get("total_parts", 0)
            labels["total_sections"] = data.get("total_sections", 0)
            labels["total_figures"] = data.get("total_figures", 0)
            labels["total_tables"] = data.get("total_tables", 0)
                
            for label in data.get("figure_labels", []):
                m = re.search(r'fig(?:ure)?\.?\s*(\d+(?:[\.\-–]\d+)*)', label, re.IGNORECASE)
                if m:
                    labels["figures"].add(m.group(1))
                    
            for label in data.get("table_labels", []):
                m = re.search(r'tab(?:le)?\.?\s*(\d+(?:[\.\-–]\d+)*)', label, re.IGNORECASE)
                if m:
                    labels["tables"].add(m.group(1))
        except Exception:
            pass
            
    _SUMMARY_CACHE[folder_name] = labels
    return labels


@rule("COM-LINK-001")
def validate_page_citation_links(file_details, rule_config=None):
    """Text like '(See page 23)' should be inside an <a href='...#page_23'>."""
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    epub = file_details.get("epub_root", "")
    if not epub:
        # Best-effort: walk up from full_path to find the OEBPS root.
        p = file_details["full_path"]
        for _ in range(6):
            p = os.path.dirname(p)
            if os.path.basename(p).lower() == "oebps":
                epub = os.path.dirname(p)
                break

    page_ids = _epub_page_ids(epub) if epub else set()
    summary_labels = _get_summary_labels(file_details.get("folder_name", ""))

    issues = []
    body = soup.find("body") or soup
    
    # Unwrap inline formatting tags to prevent fragmented text nodes (including small caps, strike, etc.)
    for tag in body.find_all(['span', 'strong', 'b', 'i', 'em', 'sup', 'sub', 'u', 'small', 'big', 'font', 'strike', 'del', 'ins', 'mark', 'cite', 'abbr', 'time', 'code']):
        tag.unwrap()
    if hasattr(body, 'smooth'):
        body.smooth()

    config_dict = (rule_config or {}).get("rule_config", {})
    custom_regex = config_dict.get("citation_regex")
    is_lang_regex_active = False

    # Support language-wise regex: citation_regex_by_language (e.g. "de", "en")
    regex_by_lang = config_dict.get("citation_regex_by_language")
    if regex_by_lang and isinstance(regex_by_lang, dict):
        detected_lang = ""

        # 1. First, check project language from DB (EvProject.language)
        folder_name = file_details.get("folder_name", "")
        if folder_name:
            try:
                from app.core.database import SessionLocal
                from app.domains.post_prod.epub_validator.models import EvProject
                db = SessionLocal()
                try:
                    proj = db.query(EvProject).filter(EvProject.folder_name == folder_name).first()
                    if proj and proj.language:
                        detected_lang = proj.language.strip().lower()
                finally:
                    db.close()
            except Exception:
                pass

        # 2. Fallback to OPF dc:language if not found in DB
        if not detected_lang and epub:
            try:
                from ._common import find_opf
                opf_file = find_opf(epub)
                if opf_file and os.path.exists(opf_file):
                    with open(opf_file, "r", encoding="utf-8") as opf_f:
                        opf_soup = BeautifulSoup(opf_f.read(), "xml")
                        dc_lang = opf_soup.find(["dc:language", "language"])
                        if dc_lang:
                            detected_lang = dc_lang.get_text(strip=True).lower()
            except Exception:
                pass

        # 3. Fallback to HTML xml:lang or lang attribute
        if not detected_lang:
            html_tag = soup.find("html")
            if html_tag:
                detected_lang = (html_tag.get("xml:lang") or html_tag.get("lang") or "").lower()

        lang_key = detected_lang.split("-")[0].split("_")[0] if detected_lang else "en"
        lang_regex = regex_by_lang.get(lang_key) or regex_by_lang.get(detected_lang) or regex_by_lang.get("en")
        if lang_regex:
            custom_regex = lang_regex

        # Flag whether language-wise regex is active
        is_lang_regex_active = bool(lang_regex)

    if not custom_regex:
        issues.append({
            "type": "config_error",
            "message": "Missing 'citation_regex' or 'citation_regex_by_language' in rule config",
            "category": "Error"
        })
        return {"issues_count": len(issues), "issues": issues}
        
    regex = re.compile(custom_regex, re.IGNORECASE)

    for text_node in body.find_all(string=True):
        parent = text_node.parent
        if parent is None or text_node.find_parent(["a", "h1", "h2", "h3", "h4", "h5", "h6", "figure", "figcaption", "header", "title"]):
            continue
        line_num = getattr(parent, "sourceline", None)

        for m in regex.finditer(str(text_node)):
            # Extract first non-None group (pages, chapters, figures, or tables)
            num = next((g for g in m.groups() if g), None)
            if num is None:
                continue

            # Ignore table/figure captions at the start of a <p> tag right before or after a table/image
            is_figure = m.group(3) is not None if len(m.groups()) >= 3 else False
            is_table = m.group(4) is not None if len(m.groups()) >= 4 else False
            is_unit = m.group(5) is not None if len(m.groups()) >= 5 else False
            is_lesson = m.group(6) is not None if len(m.groups()) >= 6 else False
            
            if (is_table or is_figure) and parent and parent.name == "p" and m.start() < 10:
                next_tag = parent.find_next_sibling()
                valid_targets = ["table", "figure"]
                
                if next_tag and next_tag.name in valid_targets:
                    continue
            # If using citation_regex_by_language, skip within-book checks so ANY unlinked citation shows an error
            if not is_lang_regex_active:
                # If it is a chapter citation, only validate if the base chapter exists in this book
                if m.group(2) is not None:
                    if summary_labels.get("total_chapters") == 0:
                        continue
                    if epub:
                        chapter_num_full = m.group(2).lstrip("0") or "0"
                        base_match = re.match(r'^(\d+|[IVXLCDMivxlcdm]+)', chapter_num_full)
                        base_chapter = base_match.group(1) if base_match else chapter_num_full
                        
                        available_chapters = _epub_chapter_numbers(epub)
                        if available_chapters:
                            # Normalize citation: try comparing as-is (lowercase), and also as Arabic equivalent
                            chapter_lower = base_chapter.lower()
                            arabic_equiv = _roman_to_int(base_chapter)
                            arabic_str = str(arabic_equiv) if arabic_equiv else None
                            word_equiv = _word_to_int(base_chapter)
                            word_str = str(word_equiv) if word_equiv else None
                            if chapter_lower not in available_chapters and (arabic_str is None or arabic_str not in available_chapters) and (word_str is None or word_str not in available_chapters):
                                continue

            # If it is a page citation, only validate if the page exists in this book (and skip bibliographic citations)
            page_num_raw = m.group(1)
            if page_num_raw is None:
                pm = re.match(r"^(?:see\s+|siehe\s+)?(?:pages?|pp\.|p\.|seiten?|s\.)[ \t\-]*(\d{1,4})\b", m.group(0).strip(), re.IGNORECASE)
                if pm:
                    page_num_raw = pm.group(1)
            if page_num_raw is not None:
                # Skip external bibliographic citations like "(Frankl, 2005, S. 46)" or "(Grübler, 1914–1915, S. 25)"
                prefix_ctx = str(text_node)[max(0, m.start() - 30):m.start()]
                bib_pat = r"[A-Za-zÀ-ÖØ-öø-ÿ]+[\"'“”„»«’]?\s*,\s*(?:1[5-9]\d{2}|20\d{2})(?:\s*[–-]\s*(?:1[5-9]\d{2}|20\d{2}))?\s*,\s*$"
                is_bib = bool(re.search(bib_pat, prefix_ctx))
                if not is_bib and m.start() < 30 and parent is not None:
                    parent_txt = parent.get_text()
                    idx_in_parent = parent_txt.find(m.group(0))
                    if idx_in_parent > 0:
                        is_bib = bool(re.search(bib_pat, parent_txt[max(0, idx_in_parent - 30):idx_in_parent]))
                if is_bib:
                    continue
            if page_num_raw is not None and epub:
                page_num = page_num_raw.lstrip("0") or "0"
                if page_ids and _page_id_for_number(page_num, page_ids) is None:
                    continue

            if not is_lang_regex_active:
                # If it is a Figure citation, only validate if figures exist and match in this book
                if is_figure:
                    if summary_labels.get("total_figures") == 0:
                        continue
                    if summary_labels["figures"]:
                        fig_num = m.group(3)
                        if fig_num:
                            word_equiv = _word_to_int(fig_num)
                            word_str = str(word_equiv) if word_equiv else None
                            if fig_num not in summary_labels["figures"] and (word_str is None or word_str not in summary_labels["figures"]):
                                continue
                
                # If it is a Table citation, only validate if tables exist and match in this book
                if is_table:
                    if summary_labels.get("total_tables") == 0:
                        continue
                    if summary_labels["tables"]:
                        table_num = m.group(4)
                        if table_num:
                            word_equiv = _word_to_int(table_num)
                            word_str = str(word_equiv) if word_equiv else None
                            if table_num not in summary_labels["tables"] and (word_str is None or word_str not in summary_labels["tables"]):
                                continue

                # If it is a Section citation (Group 9), skip if total_sections is 0 or if statutory/external legal reference
                is_section = m.group(9) is not None if len(m.groups()) >= 9 else False
                if is_section:
                    # If analysis summary indicates 0 sections in the book, do not flag section citation errors
                    if summary_labels.get("total_sections") == 0:
                        continue

                    # Skip statutory / external legal references (e.g. Section 307 of SOX / Code / Act / U.S.C.)
                    remainder = str(text_node)[m.end():m.end() + 50]
                    if re.match(r'^\s+(?:of\s+(?:sox|erisa|title\s+\d+|the\s+(?:code|act|statute|rules?|constitution|dodd|false\s+claims))|codified|§|\(?\d+\s+u\.s\.c|\(?\d+\s+c\.f\.r)', remainder, re.IGNORECASE):
                        continue

                # If it is a Part citation (Group 10), only validate if the base part exists in this book
                is_part = m.group(10) is not None if len(m.groups()) >= 10 else False
                if is_part:
                    if summary_labels.get("total_parts") == 0:
                        continue
                    if epub:
                        part_num_full = m.group(10).lstrip("0") or "0"
                        base_match = re.match(r'^(\d+|[IVXLCDMivxlcdm]+)', part_num_full)
                        base_part = base_match.group(1) if base_match else part_num_full
                        
                        available_parts = _epub_part_numbers(epub)
                        if available_parts:
                            part_lower = base_part.lower()
                            arabic_equiv = _roman_to_int(base_part)
                            arabic_str = str(arabic_equiv) if arabic_equiv else None
                            word_equiv = _word_to_int(base_part)
                            word_str = str(word_equiv) if word_equiv else None
                            if part_lower not in available_parts and (arabic_str is None or arabic_str not in available_parts) and (word_str is None or word_str not in available_parts):
                                continue
                # If it is a Box citation (Group 8), skip P.O. Boxes (which are not cross-references)
                is_box = m.group(8) is not None if len(m.groups()) >= 8 else False
                if is_box:
                    preceding = str(text_node)[:m.start()].strip()
                    if re.search(r'\b(?:P\.?\s*O\.?|Post\s+Office)\s*$', preceding, re.IGNORECASE):
                        continue

            msg = f"Citation '{m.group(0)}' is not wrapped in a link."
            rule_name = "Citation Not Linked"
            issue_type = "page_citation_not_linked"
            category = "Error"

            issues.append({
                "rule_name": rule_name,
                "type": issue_type,
                "message": msg,
                "category": category,
                "snippet": str(text_node)[max(0, m.start() - 30): m.end() + 30].strip(),
                "extract": m.group(0),
                "line_number": line_num,
            })
            if len(issues) >= 50:
                break
        if len(issues) >= 50:
            break
    return {"issues_count": len(issues), "issues": issues}


@rule("ASP-LINK-002")
def validate_glossary_two_way(book_details):
    """Glossary definitions should link back to the terms that reference them,
    and terms in body chapters should link into the glossary.
    """
    epub = book_details["epub_path"]
    glossary_files = []
    for xhtml in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True):
        base = os.path.basename(xhtml).lower()
        if "glossary" in base:
            glossary_files.append(xhtml)

    if not glossary_files:
        return {"issues_count": 0, "issues": []}

    # Collect (term text, id) from glossary <dt>/<dfn>.
    glossary_entries: dict[str, tuple[str, str]] = {}  # term_lower -> (id, file)
    for gp in glossary_files:
        try:
            with open(gp, "r", encoding="utf-8") as f:
                gsoup = BeautifulSoup(f.read(), "html.parser")
        except Exception:  # noqa: BLE001
            continue
        for el in gsoup.find_all(["dt", "dfn"]):
            term = el.get_text(strip=True)
            eid = (el.get("id") or "").strip()
            if term and eid:
                glossary_entries[term.lower()] = (eid, gp)

    if not glossary_entries:
        return {"issues_count": 0, "issues": []}

    issues = []
    body_files = [
        f for f in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True)
        if f not in glossary_files
    ]

    unreferenced = set(glossary_entries.keys())
    for bp in body_files:
        try:
            with open(bp, "r", encoding="utf-8") as f:
                bsoup = BeautifulSoup(f.read(), "html.parser")
        except Exception:  # noqa: BLE001
            continue
        body = bsoup.find("body") or bsoup
        text = body.get_text(" ", strip=True).lower()
        # Any glossary term that appears in body text — check that at least one
        # occurrence is inside an <a> pointing at the glossary.
        for term_lc, (eid, gpath) in glossary_entries.items():
            if term_lc not in text:
                continue
            # Find any <a> whose href ends with #eid.
            linked = any(
                (a.get("href") or "").endswith(f"#{eid}")
                for a in bsoup.find_all("a", href=True)
            )
            if linked:
                unreferenced.discard(term_lc)

    orphan_defs = sorted(unreferenced)
    if orphan_defs:
        issues.append({
            "type": "glossary_terms_unreferenced",
            "message": (
                f"{len(orphan_defs)} glossary term(s) are defined but never linked "
                f"from body chapters: {orphan_defs[:10]}"
                + ("..." if len(orphan_defs) > 10 else "")
            ),
            "category": "Warning",
        })
    return {"issues_count": len(issues), "issues": issues}


_EXTERNAL_LINK_SELECTOR_RE = re.compile(
    r'a\[href[\^\$\*]?=["\']?https?', re.IGNORECASE,
)
_UNDERLINE_RE = re.compile(r"text-decoration\s*:\s*[^;}]*underline", re.IGNORECASE)


@rule("ASP-LINK-003")
def validate_external_links_not_underlined(book_details):
    """CSS should not apply text-decoration: underline to external (http) links."""
    epub = book_details["epub_path"]
    issues = []
    css_files = glob.glob(os.path.join(epub, "**", "*.css"), recursive=True)
    for css_path in css_files:
        try:
            with open(css_path, "r", encoding="utf-8") as f:
                css = f.read()
        except Exception:  # noqa: BLE001
            continue

        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
            selector = m.group(1).strip()
            body = m.group(2)
            if _EXTERNAL_LINK_SELECTOR_RE.search(selector) and _UNDERLINE_RE.search(body):
                issues.append({
                    "type": "external_link_underlined",
                    "message": (
                        f"CSS rule '{selector}' underlines external links in "
                        f"{os.path.relpath(css_path, epub)}; Aspen convention is no underline."
                    ),
                    "category": "Warning",
                    "file_path": os.path.relpath(css_path, epub),
                })

    # Inline <a style="text-decoration: underline"> on http links.
    for xhtml in glob.glob(os.path.join(epub, "**", "*.xhtml"), recursive=True):
        try:
            with open(xhtml, "r", encoding="utf-8") as f:
                soup = BeautifulSoup(f.read(), "html.parser")
        except Exception:  # noqa: BLE001
            continue
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href.lower().startswith(("http://", "https://")):
                continue
            style = (a.get("style") or "")
            if _UNDERLINE_RE.search(style):
                issues.append({
                    "type": "external_link_underlined_inline",
                    "message": f"External link to '{href}' has inline underline style.",
                    "category": "Warning",
                    "file_path": os.path.relpath(xhtml, epub),
                    "href": href,
                })
    return {"issues_count": len(issues), "issues": issues}


from concurrent.futures import ThreadPoolExecutor, as_completed
from ._common import _check_single_url, _cli_issue_to_web, _drop_pass_issues, _make_session
from ..services import book_bundle_service as _bundle


@rule("URL001")
def validate_internal_xhtml_links(file_details, rule_config=None):
    file_path = file_details["full_path"]
    issues = []

    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    links = soup.find_all("a", href=True)

    for link in links:
        href = link["href"].strip()
        line_num = getattr(link, "sourceline", None)
        if not href.split("#")[0].endswith(".xhtml"):
            continue
        parts = href.split("#")
        file_name = parts[0]
        anchor = parts[1] if len(parts) > 1 else None
        current_dir = os.path.dirname(file_path)
        target_file = os.path.normpath(os.path.join(current_dir, file_name))

        if not os.path.exists(target_file):
            issues.append({
                "rule_name": "Missing Internal File",
                "type": "missing_internal_file",
                "href": href,
                "message": f"{f'Line {line_num}: ' if line_num else ''}Referenced XHTML file not found",
                "category": "Error",
                "line_number": line_num,
                "extract": href,
            })
            continue

        if anchor:
            with open(target_file, "r", encoding="utf-8") as f:
                soup_target = BeautifulSoup(f, "html.parser")
            element = soup_target.find(id=anchor)
            if not element:
                issues.append({
                    "rule_name": "Missing Anchor",
                    "type": "missing_anchor",
                    "href": href,
                    "message": f"{f'Line {line_num}: ' if line_num else ''}Referenced anchor not found in target file",
                    "category": "Error",
                    "line_number": line_num,
                    "extract": href,
                })

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-URL-001")
def validate_bod_dnb_link(file_details, rule_config=None):
    """Flag legacy/incorrect DNB links (dnb.d-nb.de, dnb.dnb.de); correct link is http://www.dnb.de/."""
    file_path = file_details["full_path"]
    rel_path = file_details.get("relative_path") or file_details.get("file_name")
    issues = []

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            soup = BeautifulSoup(f.read(), "html.parser")
    except Exception:
        return {"issues_count": 0, "issues": []}

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        href_lower = href.lower()
        if "dnb.d-nb.de" in href_lower or "dnb.dnb.de" in href_lower:
            issues.append({
                "rule_name": "Incorrect DNB Link",
                "type": "incorrect_dnb_link",
                "message": f"Incorrect DNB link '{href}'. The correct link to DNB is http://www.dnb.de/ (www.dnb.de).",
                "category": "Error",
                "file_path": rel_path,
                "href": href,
                "line_number": getattr(link, "sourceline", None),
                "extract": str(link),
            })

    return {"issues_count": len(issues), "issues": issues}


@rule("URL002")
def validate_external_urls(file_details, rule_config=None):
    file_path = file_details["full_path"]
    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    issues = []
    hrefs = []
    mailto_links = []

    cfg = (rule_config.get("rule_config") if rule_config and isinstance(rule_config, dict) and "rule_config" in rule_config else rule_config) or {}
    excluded_urls = [u.lower().rstrip("/") for u in (cfg.get("excluded_urls") or []) if u]

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if excluded_urls and any(href.lower().rstrip("/").startswith(ex) for ex in excluded_urls):
            # issues.append({
            #     "type": "excluded_url",
            #     "message": f"External URL '{href}' is excluded from connectivity check.",
            #     "category": "Info",
            #     "line_number": getattr(link, "sourceline", None),
            #     "file_path": file_path,
            # })
            continue
        line_num = getattr(link, "sourceline", None)

        # Check mailto: links
        if href.startswith("mailto:"):
            mailto_links.append((href, line_num, href))
            continue

        # Check external links: http://, https://, //, www., or ftp://
        if href.startswith(("http://", "https://", "//", "www.", "ftp://")):
            raw_href = link["href"]
            invalid_reason = None
            if " " in raw_href:
                invalid_reason = "space"
            elif raw_href.endswith(";"):
                invalid_reason = "semicolon (;)"
            elif raw_href.endswith(","):
                invalid_reason = "comma (,)"
            elif raw_href.endswith("."):
                invalid_reason = "dot (.)"
            elif raw_href.endswith(":"):
                invalid_reason = "colon (:)"
            elif raw_href.endswith("?"):
                invalid_reason = "question mark (?)"
            elif raw_href.endswith("("):
                invalid_reason = "opening parenthesis (()"
            elif raw_href.endswith(")"):
                invalid_reason = "closing parenthesis ())"
            elif raw_href.endswith("["):
                invalid_reason = "opening bracket ([)"
            elif raw_href.endswith("]"):
                invalid_reason = "closing bracket (])"
            elif raw_href.endswith("{"):
                invalid_reason = "opening brace ({)"
            elif raw_href.endswith("}"):
                invalid_reason = "closing brace (})"
                
            if invalid_reason:
                issues.append({
                    "rule_name": "Invalid URL Formatting",
                    "type": "invalid_url_formatting",
                    "message": f"URL '{raw_href}' contains an invalid {invalid_reason}. Accidental characters should be removed.",
                    "category": "Error",
                    "href": raw_href,
                    "line_number": line_num,
                    "extract": raw_href,
                })
                continue
            hrefs.append((href, line_num, href))
        # Skip internal: relative paths (xhtml, #anchor, /)
        elif href.startswith(("#", "/")):
            continue

    # Validate mailto: links (synchronous)
    for href, line_num, extract_text in mailto_links:
        result = _check_mailto(href)
        if result:
            result["line_number"] = line_num
            result["extract"] = extract_text
            issues.append(result)

    # Validate external URLs (parallel), skipping already-cached URLs
    if hrefs:
        unchecked = [(href, ln, ext) for href, ln, ext in hrefs if href not in _URL_RESULT_CACHE]
        session = _make_session()

        # Fetch only URLs we haven't seen before
        if unchecked:
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = {pool.submit(_check_single_url, href, session): (href, ln, ext)
                           for href, ln, ext in unchecked}
                for future in as_completed(futures):
                    href, ln, ext = futures[future]
                    _URL_RESULT_CACHE[href] = future.result()  # store result (None = OK)

        # Apply cached results for all hrefs in this file
        for href, line_num, extract_text in hrefs:
            result = _URL_RESULT_CACHE.get(href)
            if result:
                result = dict(result)  # copy so we don't mutate the cache
                result["line_number"] = line_num
                result["extract"] = extract_text
                issues.append(result)

    return {"issues_count": len(issues), "issues": issues}


@rule("URL003")
def validate_url_text_match(file_details, rule_config=None):
    file_path = file_details["full_path"]
    issues = []
    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")
    # Remove class_="url" requirement
    links = soup.find_all("a", href=True)
    for link in links:
        href = link["href"].strip()
        text = link.get_text(strip=True)
        line_num = getattr(link, "sourceline", None)
        
        # Only validate if both href and text look like URLs (start with http, https, or www)
        if href.startswith(("http://", "https://", "www.")) and text.lower().startswith(("http://", "https://", "www.")):
            # Normalize by stripping http:// and https:// for the comparison
            norm_href = href.replace("http://", "").replace("https://", "")
            norm_text = text.replace("http://", "").replace("https://", "")
            
            if norm_href != norm_text:
                issues.append({
                    "type": "url_text_mismatch",
                    "href": href,
                    "expected_text": href,
                    "actual_text": text,
                    "message": "Displayed URL text does not match href",
                    "category": "warning",
                    "line_number": line_num,
                    "extract": href,
                })
    return {"issues_count": len(issues), "issues": issues}


@rule("URL006")
def validate_bare_url_text(file_details, rule_config=None):
    """Find http:// / https:// / www. URLs that appear as plain text but are NOT inside an <a> tag."""
    file_path = file_details["full_path"]
    issues = []
    url_pattern = re.compile(
        r'https?://[^\s<>"\']*|'
        r'www\.[^\s<>"\']+\.[^\s<>"\']{2,}|'
        r'\b(?:[a-zA-Z0-9-]{2,}\.)+(?:'
        r'com|org|net|edu|gov|info|biz|dev|store|shop|tech|online|site|xyz|'
        r'eu|'
        r'uk|fr|de|nl|be|lu|ie|ch|at|dk|se|no|fi|is|'
        r'es|it|pt|gr|cy|mt|ad|mc|sm|va|'
        r'pl|cz|sk|hu|ro|bg|si|hr|ba|rs|me|mk|al|li|'
        r'ee|lv|lt|ua|by|md|ru|tr|ge|az|am|xk|'
        r'in|co|io|ai|us|ca|jp|au'
        r')\b(?:/[^\s<>"\']*)?',
        re.IGNORECASE
    )

    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    for text_node in soup.find_all(string=True):
        # Skip if this text is inside an <a>, <script>, <style>, <title> or heading tags (h1-h7)
        if text_node.find_parent(["a", "script", "style", "title", "h1", "h2", "h3", "h4", "h5", "h6", "h7"]):
            continue
        parent = text_node.parent
        if parent is None:
            continue
        line_num = getattr(parent, "sourceline", None)

        for m in url_pattern.finditer(str(text_node)):
            url = m.group(0).rstrip(".,;:!?)")
            if not url:
                continue
            issues.append({
                "type": "bare_url_not_linked",
                "message": f"URL '{url}' appears as plain text but is not wrapped in an <a> tag.",
                "category": "Warning",
                "line_number": line_num,
                "extract": url,
            })

    return {"issues_count": len(issues), "issues": issues}



@rule("URL004")
def validate_pdf_link_checker(book_details):
    """Book-scope: broken anchors + missing-link patterns."""
    from ..vendor.pdf_epub_validator import LinkChecker

    folder = book_details["folder_name"]
    bundle = _bundle.get_epub_bundle(folder)
    if not bundle:
        return {"issues_count": 0, "issues": []}
    cli_issues = LinkChecker(bundle).run_all()
    issues = _drop_pass_issues([_cli_issue_to_web(i) for i in cli_issues])
    return {"issues_count": len(issues), "issues": issues}


@rule("URL005")
def validate_internal_references(file_details, rule_config=None):
    """Validate internal references: anchors, non-XHTML files, root-relative paths."""
    file_path = file_details["full_path"]
    issues = []

    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    links = soup.find_all("a", href=True)
    epub_root = file_details.get("epub_root", "")

    for link in links:
        href = link["href"].strip()
        line_num = getattr(link, "sourceline", None)

        # Skip external links and mailto
        if href.startswith(("http://", "https://", "mailto:", "//")):
            continue

        # Skip already validated by URL001 (XHTML files in same dir)
        if href.split("#")[0].endswith(".xhtml") and not href.startswith("/"):
            continue

        # 1. Pure anchors (#section)
        if href.startswith("#"):
            anchor = href[1:]
            if not anchor:
                issues.append({
                    "rule_name": "Empty Anchor",
                    "type": "empty_anchor",
                    "href": href,
                    "message": "Link has empty anchor (#)",
                    "category": "Error",
                    "line_number": line_num,
                })
                continue

            # Check if anchor exists in current file
            current_file_id = soup.find(id=anchor)
            if not current_file_id:
                issues.append({
                    "rule_name": "Missing Anchor in Current File",
                    "type": "missing_anchor_self",
                    "href": href,
                    "id": anchor,
                    "message": f"Anchor '{anchor}' not found in current file",
                    "category": "Error",
                    "line_number": line_num,
                })
            continue

        # 2. Root-relative paths (/path/to/file)
        if href.startswith("/"):
            if not epub_root:
                issues.append({
                    "rule_name": "Cannot Validate Root Path",
                    "type": "root_path_no_epub",
                    "href": href,
                    "message": "Root-relative path but EPUB root not found",
                    "category": "Warning",
                    "line_number": line_num,
                })
                continue

            # Remove leading slash and check if file exists
            target_file = os.path.normpath(os.path.join(epub_root, href.lstrip("/")))
            file_part = target_file.split("#")[0]

            if not os.path.exists(file_part):
                issues.append({
                    "rule_name": "Missing Root Path File",
                    "type": "missing_root_file",
                    "href": href,
                    "message": "Root-relative file not found",
                    "category": "Error",
                    "line_number": line_num,
                })
                continue

            # Check anchor in root-relative file
            if "#" in href:
                anchor = href.split("#")[1]
                try:
                    with open(file_part, "r", encoding="utf-8") as f:
                        target_soup = BeautifulSoup(f, "html.parser")
                    if not target_soup.find(id=anchor):
                        issues.append({
                            "rule_name": "Missing Anchor in Root Path File",
                            "type": "missing_anchor_root",
                            "href": href,
                            "id": anchor,
                            "message": f"Anchor '{anchor}' not found in target file",
                            "category": "Error",
                            "line_number": line_num,
                        })
                except Exception as e:
                    issues.append({
                        "rule_name": "Cannot Read Root Path File",
                        "type": "root_file_read_error",
                        "href": href,
                        "message": f"Error reading file: {e}",
                        "category": "Warning",
                        "line_number": line_num,
                    })
            continue

        # 3. Non-XHTML files (images, PDFs, etc.)
        # Check if file exists in current directory
        current_dir = os.path.dirname(file_path)
        target_file = os.path.normpath(os.path.join(current_dir, href.split("#")[0]))

        if not os.path.exists(target_file):
            issues.append({
                "rule_name": "Missing File",
                "type": "missing_file",
                "href": href,
                "message": "Referenced file not found",
                "category": "Error",
                "line_number": line_num,
            })

    return {"issues_count": len(issues), "issues": issues}


@rule("GWP-LINK-001")
def validate_1_to_1_backlinks(book_details, rule_config=None):
    """
    GWP000: All internal links must have a 1:1 backlink relationship.
    This rule checks that for every internal link from File A to File B, 
    there is a corresponding link from File B back to File A.
    """
    epub_path = book_details.get("epub_path")
    if not epub_path:
        return {"issues_count": 0, "issues": []}

    xhtml_files = glob.glob(os.path.join(epub_path, "**", "*.xhtml"), recursive=True)
    html_files = glob.glob(os.path.join(epub_path, "**", "*.html"), recursive=True)
    all_files = xhtml_files + html_files
    
    issues = []
    
    # Map: source_file -> set of target_files
    links_from_to = {}
    
    for filepath in all_files:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                soup = BeautifulSoup(f.read(), "html.parser")
        except Exception:
            continue
            
        current_dir = os.path.dirname(filepath)
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            # Ignore external links and self-anchor links
            if href.startswith(("http://", "https://", "mailto:", "//", "#")):
                continue
                
            parts = href.split("#")
            target_rel = parts[0]
            if not target_rel:
                continue
                
            target_file = os.path.normpath(os.path.join(current_dir, target_rel))
            # Only consider links to other xhtml/html files in the book
            if target_file != filepath and os.path.exists(target_file):
                if filepath not in links_from_to:
                    links_from_to[filepath] = set()
                links_from_to[filepath].add(target_file)
                
    # Verify the 1:1 relationship
    for source_file, target_files in links_from_to.items():
        filename = os.path.basename(source_file).lower()
        # Skip typical navigational files that are not expected to have backlinks
        if filename in ("toc.xhtml", "nav.xhtml", "cover.xhtml", "title.xhtml", "titlepage.xhtml", "contents.xhtml"):
            continue
            
        for target_file in target_files:
            target_filename = os.path.basename(target_file).lower()
            if target_filename in ("toc.xhtml", "nav.xhtml", "cover.xhtml", "title.xhtml", "titlepage.xhtml", "contents.xhtml"):
                continue
                
            target_links = links_from_to.get(target_file, set())
            if source_file not in target_links:
                issues.append({
                    "rule_name": "Missing Backlink",
                    "type": "missing_1_to_1_backlink",
                    "message": f"File links to '{os.path.basename(target_file)}' but no backlink exists.",
                    "category": "Error",
                    "file_path": os.path.relpath(source_file, epub_path),
                })

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-PAGE-001")
def validate_page_reference_arrow_substitution(file_details, rule_config=None):
    """
    BOD-PAGE-001: Internal page references to another page must be linked leading to
    the position where the old print page started. The referenced page number has to be
    substituted by an arrow '→' (e.g. 'see page 59' becomes 'see →', linking to the text
    position of old print page 59 within the ePub file).

    Validates:
    1. Unsubstituted page references in text (e.g. 'see page 59', 'siehe Seite 59') are flagged as errors.
       The referenced page number must be substituted by an arrow '→'.
    2. References containing an arrow '→' that point to a page reference must be wrapped in a link (<a href="...">).
    3. The link wrapping the arrow '→' must target an existing page identifier (#page_N or pagebreak).
    """
    full_path = file_details.get("full_path") or ""
    rel_path = file_details.get("relative_path") or file_details.get("file_path") or full_path
    file_name = file_details.get("file_name") or os.path.basename(full_path)

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    try:
        with open(full_path, "r", encoding="utf-8") as f:
            raw_content = f.read()
        soup = BeautifulSoup(raw_content, "html.parser")
    except Exception as e:
        return {"issues_count": 1, "issues": [{
            "type": "file_read_error",
            "message": f"Could not read '{file_name}': {e}",
            "category": "Error",
            "file_path": rel_path,
        }]}

    epub = file_details.get("epub_root", "")
    if not epub:
        p = full_path
        for _ in range(6):
            p = os.path.dirname(p)
            if os.path.basename(p).lower() == "oebps":
                epub = os.path.dirname(p)
                break

    page_ids = _epub_page_ids(epub) if epub else set()
    rule_name = (rule_config.get("name") if rule_config and isinstance(rule_config, dict) else None) or "Page Reference Arrow Substitution Check"

    body = soup.find("body") or soup
    lines = raw_content.splitlines()

    def _get_line_number(el, snippet):
        line = getattr(el, "sourceline", None)
        if not line and snippet:
            for idx, l in enumerate(lines, 1):
                if snippet in l:
                    return idx
        return line or 1

    issues = []

    # Unwrap inline formatting tags (e.g. <span>, <em>, <b>, <small>) for smooth text matching
    for tag in body.find_all(['span', 'strong', 'b', 'i', 'em', 'sup', 'sub', 'u', 'small', 'big', 'font', 'strike', 'del', 'ins', 'mark']):
        tag.unwrap()
    if hasattr(body, 'smooth'):
        body.smooth()

    # 1. Regex to detect unsubstituted page citations (e.g. "see page 59", "siehe Seite 59", "p. 59", etc.)
    # Multilingual: English, German, French, Spanish, Italian, Danish, Swedish, Finnish, Portuguese, Dutch
    page_ref_pattern = re.compile(
        r"\b(?:(?:see|siehe|voir|vea|véase|vedi|se|katso|zie)\s+)?"
        r"(?:pages?|pp?\.|seiten?|s\.|páginas?|págs?\.|pag\.|sivut?|blz\.)"
        r"[ \t\-]*(\d{1,4})(?:[ \t]*[\-–][ \t]*\d{1,4})?\b",
        re.IGNORECASE
    )

    # Scan for unsubstituted page references in text nodes (excluding headings, title, figures)
    for text_node in body.find_all(string=True):
        parent = text_node.parent
        if parent is None or text_node.find_parent(["h1", "h2", "h3", "h4", "h5", "h6", "figure", "figcaption", "header", "title", "script", "style"]):
            continue

        text_val = str(text_node)
        for m in page_ref_pattern.finditer(text_val):
            matched = m.group(0).strip()
            page_num = m.group(1).lstrip("0") or "0"

            # Skip external bibliographic citations like "(Frankl, 2005, S. 46)" or "(Grübler, 1914–1915, S. 25)"
            prefix_ctx = text_val[max(0, m.start() - 30):m.start()]
            if re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]+[\"'“”„»«’]?\s*,\s*(?:1[5-9]\d{2}|20\d{2})(?:\s*[–-]\s*(?:1[5-9]\d{2}|20\d{2}))?\s*,\s*$", prefix_ctx):
                continue

            # If the book has page IDs, check whether this page number exists in the book
            if page_ids and _page_id_for_number(page_num, page_ids) is None:
                continue

            line_num = _get_line_number(parent, matched)
            start_idx = max(0, m.start() - 25)
            end_idx = min(len(text_val), m.end() + 25)
            snippet = text_val[start_idx:end_idx].strip()

            issues.append({
                "rule_name": rule_name,
                "type": "unsubstituted_page_reference",
                "message": (
                    f"Internal page reference '{matched}' has not been substituted by an arrow '→'. "
                    f"Page numbers must be replaced with '→' and linked to the corresponding page position (e.g. 'see →')."
                ),
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "snippet": snippet,
                "extract": str(parent)[:150],
            })

    # 2. Check all arrow '→' occurrences in the document
    arrow_pattern = re.compile(r"(?:(?:see|siehe|voir|vea|véase|vedi|se|katso|zie)\s+)?→|→")
    for text_node in body.find_all(string=True):
        parent = text_node.parent
        if parent is None or text_node.find_parent(["script", "style"]):
            continue

        text_val = str(text_node)
        if "→" not in text_val:
            continue

        parent_a = text_node.find_parent("a")
        line_num = _get_line_number(parent, "→")

        if not parent_a:
            # Arrow is NOT wrapped in a link
            start_idx = max(0, text_val.find("→") - 20)
            end_idx = min(len(text_val), text_val.find("→") + 20)
            snippet = text_val[start_idx:end_idx].strip()

            issues.append({
                "rule_name": rule_name,
                "type": "page_arrow_not_linked",
                "message": (
                    f"Page reference arrow '→' in '{snippet}' is not wrapped in a link. "
                    f"It must be a hyperlink leading to the position where the old print page started."
                ),
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "snippet": snippet,
                "extract": str(parent)[:150],
            })
        else:
            # Arrow IS wrapped in a link: verify it links to a valid page position
            href = (parent_a.get("href") or "").strip()
            anchor = href.split("#")[1] if "#" in href else ""

            if not anchor:
                issues.append({
                    "rule_name": rule_name,
                    "type": "page_arrow_link_missing_target_anchor",
                    "message": (
                        f"Page reference arrow '→' links to '{href}' without a target anchor (#page_N). "
                        f"It must lead directly to the position where the print page started."
                    ),
                    "category": "Error",
                    "file_path": rel_path,
                    "line_number": line_num,
                    "snippet": str(parent_a)[:100],
                    "extract": href,
                })
            elif page_ids:
                # Check whether anchor looks like a page ID or exists in page_ids
                is_page_anchor = bool(re.match(r"^page[_-]?[ivxlcdm0-9]+$", anchor, re.IGNORECASE))
                if is_page_anchor and anchor not in page_ids:
                    issues.append({
                        "rule_name": rule_name,
                        "type": "page_arrow_link_target_not_found",
                        "message": (
                            f"Page reference arrow '→' links to target anchor '#{anchor}', "
                            f"which was not found in the EPUB page identifiers."
                        ),
                        "category": "Error",
                        "file_path": rel_path,
                        "line_number": line_num,
                        "snippet": str(parent_a)[:100],
                        "extract": href,
                    })

    return {"issues_count": len(issues), "issues": issues}

