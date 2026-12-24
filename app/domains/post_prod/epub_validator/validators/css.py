import os

import requests
from bs4 import BeautifulSoup

from ..engine.registry import rule
from ._common import _call_w3c_css_validator


_CSS_CACHE: dict[str, list] = {}


@rule("CSS001")
@rule("CSS002")
def validate_css_w3c(file_details, rule_config=None):
    """CSS001 (xhtml → linked css) and CSS002 (direct .css) share one function.

    Registering it twice matches the legacy behaviour where two rule entries
    both mapped to the same function name.
    """
    file_path = file_details["full_path"]
    issues = []

    if file_path.endswith(".css"):
        with open(file_path, "r", encoding="utf-8") as f:
            css_content = f.read()
        if not css_content.strip():
            return {"issues_count": 0, "issues": []}
        css_label = file_details["file_name"]

        config_dict = (rule_config or {}).get("rule_config", {})
        ignore_patterns = [str(p).lower() for p in (config_dict.get("ignore_patterns") or []) if p]

        def _filter_ignored(issue_list):
            if not ignore_patterns:
                return issue_list
            return [
                iss for iss in issue_list
                if not any(pat in str(iss.get("message", "")).lower() for pat in ignore_patterns)
            ]

        if file_path in _CSS_CACHE:
            filtered = _filter_ignored(_CSS_CACHE[file_path])
            return {"issues_count": len(filtered), "issues": filtered}

        try:
            issues = _call_w3c_css_validator(css_content, css_label)
            _CSS_CACHE[file_path] = issues
            issues = _filter_ignored(issues)
        except requests.exceptions.Timeout:
            issues = [{
                "type": "css_validation_failed",
                "css_file": css_label,
                "message": "W3C CSS Validator request timed out",
                "category": "Warning",
            }]
        except requests.exceptions.ConnectionError:
            issues = [{
                "type": "css_validation_failed",
                "css_file": css_label,
                "message": "Could not reach W3C CSS Validator",
                "category": "Warning",
            }]
        except Exception as e:  # noqa: BLE001
            issues = [{
                "type": "css_validation_failed",
                "css_file": css_label,
                "message": f"CSS validation error: {str(e)}",
                "category": "Warning",
            }]
        return {"issues_count": len(issues), "issues": issues}

    with open(file_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    css_links = soup.find_all("link", rel=lambda r: r and "stylesheet" in r)

    for link_tag in css_links:
        href = (link_tag.get("href") or "").strip()
        if not href or href.startswith("http"):
            continue

        current_dir = os.path.dirname(file_path)
        css_path = os.path.normpath(os.path.join(current_dir, href))

        if not os.path.exists(css_path):
            issues.append({
                "type": "css_file_missing",
                "css_file": href,
                "message": f"Linked CSS file not found: {href}",
                "category": "Error",
            })
            continue

        if css_path in _CSS_CACHE:
            for issue in _CSS_CACHE[css_path]:
                issues.append(dict(issue, css_file=href))
            continue

        with open(css_path, "r", encoding="utf-8") as f:
            css_content = f.read()

        if not css_content.strip():
            _CSS_CACHE[css_path] = []
            continue

        try:
            css_file_issues = _call_w3c_css_validator(css_content, href)
            _CSS_CACHE[css_path] = css_file_issues
            issues.extend(css_file_issues)
        except requests.exceptions.Timeout:
            issues.append({
                "type": "css_validation_failed",
                "css_file": href,
                "message": "W3C CSS Validator request timed out",
                "category": "Warning",
            })
        except requests.exceptions.ConnectionError:
            issues.append({
                "type": "css_validation_failed",
                "css_file": href,
                "message": "Could not reach W3C CSS Validator",
                "category": "Warning",
            })
        except Exception as e:  # noqa: BLE001
            issues.append({
                "type": "css_validation_failed",
                "css_file": href,
                "message": f"CSS validation error: {str(e)}",
                "category": "Warning",
            })

    return {"issues_count": len(issues), "issues": issues}


def resolve_master_css_path(master_css_rel: str | None) -> str | None:
    """Resolve a master CSS path from rule_config to an existing file on disk."""
    import os

    if not master_css_rel:
        return None
    if os.path.isabs(master_css_rel):
        return master_css_rel if os.path.exists(master_css_rel) else None
    possible_paths = [
        os.path.abspath(master_css_rel),
        os.path.join("/app", master_css_rel),
    ]
    return next((p for p in possible_paths if os.path.exists(p)), None)


@rule("BOD-CSS-001")
def validate_css_matcher(file_details, rule_config=None):
    """
    Compare the EPUB's CSS against the customer's master/standard CSS template
    using the CSS Matcher engine.
    Flags modified standard rules and untracked additional CSS rules.
    """
    import os
    import re
    from app.domains.post_prod.css_matcher.css_diff import parse_css, compare

    file_path = file_details["full_path"]
    rel_path = file_details.get("relative_path") or os.path.basename(file_path)
    issues = []

    if not file_path.endswith(".css"):
        return {"issues_count": 0, "issues": []}

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            epub_css_text = f.read()
    except Exception as e:
        return {"issues_count": 1, "issues": [{
            "rule_name": "CSS Read Error",
            "type": "css_read_error",
            "message": f"Could not read CSS file: {e}",
            "category": "Error",
            "file_path": rel_path,
        }]}

    if not epub_css_text.strip():
        return {"issues_count": 0, "issues": []}

    lines = epub_css_text.splitlines()

    def find_selector_line(sel):
        clean_sel = sel.strip()
        for idx, line in enumerate(lines, 1):
            if clean_sel in line:
                return idx
        return 1

    # Load master CSS strictly from rule_config
    inner_config = rule_config.get("rule_config", {}) if rule_config else {}
    master_css_rel = inner_config.get("master_css_file")

    if not master_css_rel:
        return {"issues_count": 1, "issues": [{
            "rule_name": "Configuration Error",
            "type": "configuration_error",
            "message": "Missing 'master_css_file' in rule_config for BOD-CSS-001 in customer.json.",
            "category": "Error",
            "file_path": rel_path,
        }]}

    master_css_path = resolve_master_css_path(master_css_rel)

    if not master_css_path:
        return {"issues_count": 1, "issues": [{
            "rule_name": "Master CSS Missing",
            "type": "master_css_missing",
            "message": f"Master standard CSS template file configured in customer.json not found: '{master_css_rel}'",
            "category": "Error",
            "file_path": rel_path,
        }]}

    with open(master_css_path, "r", encoding="utf-8") as mf:
        master_css_text = mf.read()

    # 0. Check Version Banner
    from app.domains.post_prod.css_matcher.css_diff import VERSION_BANNER_RE
    m_banner = VERSION_BANNER_RE.search(master_css_text)
    e_banner = VERSION_BANNER_RE.search(epub_css_text)
    m_ver = m_banner.group(2) if m_banner else None
    e_ver = e_banner.group(2) if e_banner else None
    if m_ver and e_ver and m_ver != e_ver:
        issues.append({
            "rule_name": "CSS Version Mismatch",
            "type": "css_version_mismatch",
            "message": f"Stylesheet version banner mismatch: Expected Version {m_ver}, found Version {e_ver}.",
            "category": "Warning",
            "file_path": rel_path,
            "line_number": 1,
            "extract": e_banner.group(0) if e_banner else f"Version {e_ver}",
            "snippet": e_banner.group(0) if e_banner else f"Version {e_ver}",
        })
    elif m_ver and not e_banner:
        issues.append({
            "rule_name": "CSS Version Banner Missing",
            "type": "css_version_missing",
            "message": f"Stylesheet is missing the required BoD standard header banner (Expected: '/* BoD Standard CSS ... Version {m_ver} */').",
            "category": "Warning",
            "file_path": rel_path,
            "line_number": 1,
            "extract": "/* BoD Standard CSS",
            "snippet": f"Expected banner Version {m_ver}",
        })

    master_rules = parse_css(master_css_text)
    epub_rules = parse_css(epub_css_text)
    diffs = compare(master_rules, epub_rules, epub_css_text)

    # 1. Report MODIFIED rules (declarations altered on standard classes)
    check_modified = inner_config.get("flag_modified", True)
    if check_modified:
        for d in diffs:
            if d.status == "modified":
                line_no = find_selector_line(d.selector)
                change_descs = []
                for c in (d.decl_diffs or []):
                    if c.kind == "changed":
                        change_descs.append(f"{c.prop}: changed from '{c.master_value}' to '{c.epub_value}'")
                    elif c.kind == "removed":
                        change_descs.append(f"{c.prop}: removed (expected '{c.master_value}')")
                    elif c.kind == "added":
                        change_descs.append(f"{c.prop}: added '{c.epub_value}'")

                summary_str = "; ".join(change_descs[:3])
                if len(change_descs) > 3:
                    summary_str += f" (+{len(change_descs) - 3} more)"

                m_decls_str = "; ".join(f"{p}: {v}" for p, v in (d.master_declarations or []))
                e_decls_str = "; ".join(f"{p}: {v}" for p, v in (d.epub_declarations or []))

                issues.append({
                    "rule_name": "Standard CSS Modified",
                    "type": "css_standard_modified",
                    "message": f"Standard CSS rule '{d.selector}' modified: {summary_str}",
                    "category": inner_config.get("modified_severity", "Warning"),
                    "file_path": rel_path,
                    "line_number": line_no,
                    "extract": d.selector,
                    "snippet": d.selector,
                    "expected_text": f"{d.selector} {{ {m_decls_str} }}",
                    "actual_text": f"{d.selector} {{ {e_decls_str} }}",
                })

    # 2. Report UNMARKED ADDITIONAL rules (hand-added rules without /* additional css */ marker)
    check_unmarked = inner_config.get("flag_unmarked_additional", True)
    if check_unmarked:
        for d in diffs:
            if d.status == "additional" and not d.after_marker:
                line_no = find_selector_line(d.selector)
                e_decls_str = "; ".join(f"{p}: {v}" for p, v in (d.epub_declarations or []))
                issues.append({
                    "rule_name": "Untracked Additional CSS",
                    "type": "css_unmarked_additional",
                    "message": f"Additional CSS selector '{d.selector}' is placed outside the '/* additional css */' section.",
                    "category": inner_config.get("unmarked_severity", "Warning"),
                    "file_path": rel_path,
                    "line_number": line_no,
                    "extract": d.selector,
                    "snippet": d.selector,
                    "expected_text": "/* additional css */\n" + f"{d.selector} {{ {e_decls_str} }}",
                    "actual_text": f"{d.selector} {{ {e_decls_str} }}",
                })

    # 3. Report MISSING rules (standard selectors removed from EPUB)
    check_missing = inner_config.get("flag_missing", True)
    if check_missing:
        for d in diffs:
            if d.status == "missing":
                decls_str = ";\n  ".join(f"{p}: {v}" for p, v in (d.master_declarations or []))
                expected_rule = f"{d.selector} {{\n  {decls_str};\n}}" if decls_str else f"{d.selector} {{}}"
                issues.append({
                    "rule_name": "Standard CSS Rule Missing",
                    "type": "css_standard_missing",
                    "message": f"Standard CSS rule '{d.selector}' is missing from the stylesheet.",
                    "category": inner_config.get("missing_severity", "Error"),
                    "file_path": rel_path,
                    "line_number": 1,
                    "extract": d.selector,
                    "snippet": f"Missing: {d.selector}",
                    "expected_text": expected_rule,
                    "actual_text": "",
                })

    # 4. Report MISSING SEMICOLON (every declaration in CSS must terminate with ';')
    check_semicolon = inner_config.get("flag_missing_semicolon", True)
    if check_semicolon:
        # Strip comments while preserving character offsets and line count
        def _strip_comments(text: str) -> str:
            def repl(m):
                return re.sub(r"[^\n]", " ", m.group(0))
            return re.sub(r"/\*.*?\*/", repl, text, flags=re.DOTALL)

        stripped_css = _strip_comments(epub_css_text)
        
        # 1. Catch missing semicolon before '}'
        no_semi_pattern = re.compile(r"([a-zA-Z0-9\-_]+)\s*:\s*([^;{}]+?)\s*(?=\})")
        for m in no_semi_pattern.finditer(stripped_css):
            prop = m.group(1).strip()
            val = m.group(2).strip()
            line_no = epub_css_text[:m.start()].count("\n") + 1
            faulty_decl = f"{prop}: {val}"
            expected_decl = f"{prop}: {val};"

            issues.append({
                "rule_name": "Missing Semicolon in CSS",
                "type": "css_missing_semicolon",
                "message": f"Declaration '{faulty_decl}' is missing a terminating semicolon (';').",
                "category": inner_config.get("semicolon_severity", "Error"),
                "file_path": rel_path,
                "line_number": line_no,
                "extract": faulty_decl,
                "snippet": faulty_decl,
                "expected_text": expected_decl,
                "actual_text": faulty_decl,
            })

        # 2. Catch missing semicolon on any intermediate declaration line inside { ... }
        in_block = False
        for idx, line in enumerate(stripped_css.splitlines(), 1):
            trimmed = line.strip()
            if "{" in trimmed:
                in_block = True
            if in_block and ":" in trimmed:
                # If line is not a selector, not an @-rule, not an opening or closing brace
                if not trimmed.startswith("@") and not trimmed.endswith("{") and not trimmed.endswith("}"):
                    if not trimmed.endswith(";"):
                        # Extract the declaration
                        prop_val = trimmed.split(";")[0].strip()
                        expected_decl = f"{prop_val};"
                        # Only add if not already caught
                        if not any(iss.get("line_number") == idx and iss.get("type") == "css_missing_semicolon" for iss in issues):
                            issues.append({
                                "rule_name": "Missing Semicolon in CSS",
                                "type": "css_missing_semicolon",
                                "message": f"Declaration '{prop_val}' is missing a terminating semicolon (';').",
                                "category": inner_config.get("semicolon_severity", "Error"),
                                "file_path": rel_path,
                                "line_number": idx,
                                "extract": prop_val,
                                "snippet": prop_val,
                                "expected_text": expected_decl,
                                "actual_text": prop_val,
                            })
            if "}" in trimmed:
                in_block = False

    # Save CSS Matcher report files (report.html, report.csv, report.json) under {UPLOAD_DIR}/{folder_name}/css/
    try:
        folder_name = file_details.get("folder_name")
        epub_root = file_details.get("epub_root")
        if folder_name and epub_root and os.path.isdir(epub_root):
            import json
            from app.domains.post_prod.css_matcher.epub_utils import load_epub_from_dir
            from app.domains.post_prod.css_matcher.report import build_report, to_csv, to_html
            from app.domains.post_prod.epub_validator.services.upload_service import UPLOAD_DIR

            epub_info = load_epub_from_dir(epub_root)
            if epub_info.stylesheets:
                only_used_classes = bool(inner_config.get("only_used_classes", False))
                css_report = build_report(epub_info, master_css_text, only_used_classes=only_used_classes)
                css_report_dir = os.path.join(UPLOAD_DIR, folder_name, "css")
                os.makedirs(css_report_dir, exist_ok=True)
                with open(os.path.join(css_report_dir, "report.html"), "w", encoding="utf-8") as rf:
                    rf.write(to_html(css_report))
                with open(os.path.join(css_report_dir, "report.csv"), "w", encoding="utf-8") as rf:
                    rf.write(to_csv(css_report))
                with open(os.path.join(css_report_dir, "report.json"), "w", encoding="utf-8") as rf:
                    json.dump(css_report, rf, indent=2, ensure_ascii=False)
    except Exception:
        pass

    return {"issues_count": len(issues), "issues": issues}

@rule("BOD-CSS-002")
def validate_unused_css_classes(file_details, rule_config=None):
    """Warn if a CSS class defined in a stylesheet is not used in any XHTML/HTML file."""
    import os
    import glob
    import re

    file_path = file_details["full_path"]
    rel_path = file_details.get("relative_path") or os.path.basename(file_path)

    if not file_path.endswith(".css"):
        return {"issues_count": 0, "issues": []}

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            css_text = f.read()
    except Exception:
        return {"issues_count": 0, "issues": []}

    epub_root = file_details.get("epub_root") or file_details.get("epub_path")
    if not epub_root and file_path:
        curr = os.path.dirname(os.path.abspath(file_path))
        while curr and curr != "/":
            if glob.glob(os.path.join(curr, "*.opf")) or os.path.exists(os.path.join(curr, "mimetype")):
                epub_root = curr
                break
            curr = os.path.dirname(curr)

    if not epub_root or not os.path.isdir(epub_root):
        return {"issues_count": 0, "issues": []}

    # Collect all class, id, and tag names used in XHTML/HTML files
    used_classes = set()
    used_ids = set()
    used_tags = set()
    class_attr_re = re.compile(r'''\bclass\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
    id_attr_re = re.compile(r'''\bid\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
    tag_re = re.compile(r"<\s*([A-Za-z][A-Za-z0-9:_-]*)")
    for root, _, files in os.walk(epub_root):
        for fname in files:
            if not fname.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            xhtml_path = os.path.join(root, fname)
            try:
                with open(xhtml_path, "r", encoding="utf-8", errors="replace") as xf:
                    content = xf.read()
            except Exception:
                continue
            for match in class_attr_re.findall(content):
                used_classes.update(match.split())
            for match in id_attr_re.findall(content):
                used_ids.update(match.split())
            for match in tag_re.findall(content):
                used_tags.add(match.lower())

    # Strip CSS comments and rule bodies to extract class and id selectors
    css_no_comments = re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)
    # Remove declaration blocks {...} (non-nested) to inspect only selectors
    selectors_only = re.sub(r"\{[^{}]*\}", " ", css_no_comments)

    css_classes = []
    seen_classes = set()
    for cls in re.findall(r"\.([A-Za-z_-][A-Za-z0-9_-]*)", selectors_only):
        if cls not in seen_classes:
            seen_classes.add(cls)
            css_classes.append(cls)

    css_ids = []
    seen_ids = set()
    for id_name in re.findall(r"#([A-Za-z_-][A-Za-z0-9_-]*)", selectors_only):
        if id_name not in seen_ids:
            seen_ids.add(id_name)
            css_ids.append(id_name)

    # Extract element/tag selectors (strip @-rules, pseudo-classes, attributes, .class, #id)
    cleaned_for_tags = re.sub(r"@[A-Za-z_-]+[^;{}]*;?", " ", selectors_only)
    cleaned_for_tags = re.sub(r"\[[^\]]*\]", " ", cleaned_for_tags)
    cleaned_for_tags = re.sub(r":{1,2}[A-Za-z_-][A-Za-z0-9_-]*(?:\([^)]*\))?", " ", cleaned_for_tags)
    cleaned_for_tags = re.sub(r"[.#][A-Za-z_-][A-Za-z0-9_-]*", " ", cleaned_for_tags)
    css_tags = []
    seen_tags = set()
    for tag_name in re.findall(r"\b([A-Za-z][A-Za-z0-9_-]*)\b", cleaned_for_tags):
        tag_lower = tag_name.lower()
        if tag_lower not in seen_tags:
            seen_tags.add(tag_lower)
            css_tags.append(tag_lower)

    css_lines = css_text.splitlines()
    issues = []
    for cls in css_classes:
        if cls not in used_classes:
            line_num = 1
            pattern = f".{cls}"
            for idx, line in enumerate(css_lines, 1):
                if pattern in line:
                    line_num = idx
                    break
            issues.append({
                "rule_name": "Unused CSS Class",
                "type": "unused_css_class",
                "message": f"CSS class '.{cls}' in '{rel_path}' is not used in any XHTML/HTML file.",
                "category": "Warning",
                "file_path": rel_path,
                "line_number": line_num,
                "extract": f".{cls}",
            })

    for id_name in css_ids:
        if id_name not in used_ids:
            line_num = 1
            pattern = f"#{id_name}"
            for idx, line in enumerate(css_lines, 1):
                if pattern in line:
                    line_num = idx
                    break
            issues.append({
                "rule_name": "Unused CSS ID",
                "type": "unused_css_id",
                "message": f"CSS ID '#{id_name}' in '{rel_path}' is not used in any XHTML/HTML file.",
                "category": "Warning",
                "file_path": rel_path,
                "line_number": line_num,
                "extract": f"#{id_name}",
            })

    for tag_name in css_tags:
        if tag_name not in used_tags:
            line_num = 1
            tag_pat = re.compile(rf"(?<![.#A-Za-z0-9_-]){re.escape(tag_name)}(?![A-Za-z0-9_-])", re.IGNORECASE)
            for idx, line in enumerate(css_lines, 1):
                if tag_pat.search(line):
                    line_num = idx
                    break
            issues.append({
                "rule_name": "Unused CSS Element Selector",
                "type": "unused_css_element",
                "message": f"CSS element selector '{tag_name}' in '{rel_path}' is not used in any XHTML/HTML file.",
                "category": "Warning",
                "file_path": rel_path,
                "line_number": line_num,
                "extract": tag_name,
            })

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-CSS-003")
def validate_undefined_css_classes(file_details, rule_config=None):
    """Warn if a class used in an XHTML/HTML file is not defined in any CSS file in the EPUB."""
    import os
    import glob
    import re

    file_path = file_details["full_path"]
    rel_path = file_details.get("relative_path") or os.path.basename(file_path)

    if not file_path.lower().endswith((".xhtml", ".html", ".htm")):
        return {"issues_count": 0, "issues": []}

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            xhtml_text = f.read()
    except Exception:
        return {"issues_count": 0, "issues": []}

    epub_root = file_details.get("epub_root") or file_details.get("epub_path")
    if not epub_root and file_path:
        curr = os.path.dirname(os.path.abspath(file_path))
        while curr and curr != "/":
            if glob.glob(os.path.join(curr, "*.opf")) or os.path.exists(os.path.join(curr, "mimetype")):
                epub_root = curr
                break
            curr = os.path.dirname(curr)

    if not epub_root or not os.path.isdir(epub_root):
        return {"issues_count": 0, "issues": []}

    # Collect all .class selectors defined across all CSS files in the EPUB
    defined_classes = set()
    for root, _, files in os.walk(epub_root):
        for fname in files:
            if not fname.lower().endswith(".css"):
                continue
            css_path = os.path.join(root, fname)
            try:
                with open(css_path, "r", encoding="utf-8", errors="replace") as cf:
                    css_text = cf.read()
            except Exception:
                continue
            css_no_comments = re.sub(r"/\*.*?\*/", "", css_text, flags=re.DOTALL)
            selectors_only = re.sub(r"\{[^{}]*\}", " ", css_no_comments)
            defined_classes.update(re.findall(r"\.([A-Za-z_-][A-Za-z0-9_-]*)", selectors_only))

    class_attr_re = re.compile(r'''\bclass\s*=\s*["']([^"']+)["']''', re.IGNORECASE)
    issues = []
    seen_missing = set()
    for line_num, line in enumerate(xhtml_text.splitlines(), 1):
        for match in class_attr_re.findall(line):
            for cls in match.split():
                if cls not in defined_classes and cls not in seen_missing:
                    seen_missing.add(cls)
                    issues.append({
                        "rule_name": "Undefined CSS Class",
                        "type": "undefined_css_class",
                        "message": f"Class '{cls}' used in '{rel_path}' is not defined in any CSS file.",
                        "category": "Warning",
                        "file_path": rel_path,
                        "line_number": line_num,
                        "extract": f'class="{match}"',
                    })

    return {"issues_count": len(issues), "issues": issues}


@rule("GWP-CSS-001")
def validate_gwp_inline_css(file_details, rule_config=None):
    """GWP000: Ensure CSS is in a separate file, not inline or embedded."""
    file_path = file_details["full_path"]
    issues = []
    
    # We only want to run this check on XHTML files, not CSS files
    if not file_path.lower().endswith(".xhtml") and not file_path.lower().endswith(".html"):
        return {"issues_count": 0, "issues": []}
    
    try:
        from bs4 import BeautifulSoup
        with open(file_path, "r", encoding="utf-8") as f:
            html_text = f.read()
            soup = BeautifulSoup(html_text, "xml")
    except Exception:
        return {"issues_count": 0, "issues": []}

    def get_element_info(el):
        line = getattr(el, 'sourceline', None)
        s = str(el)
        end = s.find('>')
        extract = s[:end+1] if end != -1 else s
        
        if not line:
            import re
            masked_html = re.sub(r'<!--.*?-->', lambda m: ' ' * len(m.group(0)), html_text, flags=re.DOTALL)
            all_tags = soup.find_all(el.name)
            try:
                tag_index = next(i for i, tag in enumerate(all_tags) if tag is el)
                pattern = re.compile(rf"<{el.name}\b", re.IGNORECASE)
                matches = list(pattern.finditer(masked_html))
                if tag_index < len(matches):
                    idx = matches[tag_index].start()
                    line = masked_html.count('\n', 0, idx) + 1
                    raw_end = html_text.find('>', idx)
                    if raw_end != -1:
                        extract = html_text[idx:raw_end+1]
            except StopIteration:
                pass
                
            if not line:
                idx = masked_html.find(extract)
                if idx != -1:
                    line = masked_html.count('\n', 0, idx) + 1
                        
        if len(extract) > 150:
            extract = extract[:150] + "..."
        return line, extract

    # Check for <style> tags
    style_tags = soup.find_all("style")
    for tag in style_tags:
        line, extract = get_element_info(tag)
        issue = {
            "type": "embedded_style_tag",
            "rule_name": "Embedded style tag",
            "message": "CSS is in a separate file, not inline. Remove <style> tags. See http://kb.daisy.org/publishing/docs/html/separation.html",
            "category": "Error",
            "file_path": file_details.get("relative_path"),
            "extract": extract
        }
        if line: issue["line_number"] = line
        issues.append(issue)

    # Check for inline style attributes
    for tag in soup.find_all(style=True):
        line, extract = get_element_info(tag)
        issue = {
            "type": "inline_style_attribute",
            "rule_name": "Inline style attribute",
            "message": "CSS is in a separate file, not inline. Remove 'style' attribute. See http://kb.daisy.org/publishing/docs/html/separation.html",
            "category": "Error",
            "file_path": file_details.get("relative_path"),
            "extract": extract
        }
        if line: issue["line_number"] = line
        issues.append(issue)

    return {"issues_count": len(issues), "issues": issues}

@rule("GWP-CSS-002")
def validate_meta_viewport(file_details, rule_config=None):
    """GWP001: Include meta viewport on all pages."""
    file_path = file_details["full_path"]
    issues = []
    
    # We only want to run this check on XHTML/HTML files
    if not file_path.lower().endswith(".xhtml") and not file_path.lower().endswith(".html"):
        return {"issues_count": 0, "issues": []}
    
    try:
        from bs4 import BeautifulSoup
        with open(file_path, "r", encoding="utf-8") as f:
            html_text = f.read()
            soup = BeautifulSoup(html_text, "xml")
    except Exception:
        return {"issues_count": 0, "issues": []}

    viewport_meta = soup.find("meta", attrs={"name": "viewport"})
    expected_content = "width=device-width, initial-scale=1"
    
    if not viewport_meta or viewport_meta.get("content") != expected_content:
        import re
        # Find the <head> tag to attach the error to, or default to line 1
        head_tag = soup.find("head")
        line = 1
        extract = "<head>"
        
        if head_tag:
            line = getattr(head_tag, 'sourceline', 1)
            extract_end = str(head_tag).find('>')
            extract = str(head_tag)[:extract_end+1] if extract_end != -1 else "<head>"
            
            if not getattr(head_tag, 'sourceline', None):
                masked_html = re.sub(r'<!--.*?-->', lambda m: ' ' * len(m.group(0)), html_text, flags=re.DOTALL)
                idx = masked_html.find("<head")
                if idx != -1:
                    line = masked_html.count('\n', 0, idx) + 1
                    raw_end = html_text.find('>', idx)
                    if raw_end != -1:
                        extract = html_text[idx:raw_end+1]

        issue = {
            "type": "missing_meta_viewport",
            "message": 'Include meta viewport on all pages: <meta content="width=device-width, initial-scale=1" name="viewport"/>',
            "category": "Error",
            "file_path": file_details.get("relative_path"),
            "extract": extract,
            "line_number": line
        }
        issues.append(issue)

    return {"issues_count": len(issues), "issues": issues}

@rule("GWP-CSS-003")
def validate_relative_units(file_details, rule_config=None):
    """GWP000: Font-size and line-height should be defined in relative units (em, %, or rem)"""
    file_path = file_details["full_path"]
    issues = []
    
    if not file_path.lower().endswith(".css"):
        return {"issues_count": 0, "issues": []}
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            lines = content.split('\n')
    except Exception:
        return {"issues_count": 0, "issues": []}

    import re
    # Matches font-size or line-height declarations
    pattern = re.compile(r'(font-size|line-height)\s*:\s*([^;}]+)', re.IGNORECASE)
    # Matches absolute units
    absolute_pattern = re.compile(r'\b([\d\.]+)\s*(px|pt|cm|mm|in|pc)\b', re.IGNORECASE)
    
    for i, line in enumerate(lines):
        for prop_match in pattern.finditer(line):
            prop_name = prop_match.group(1).lower()
            prop_val = prop_match.group(2)
            
            for abs_match in absolute_pattern.finditer(prop_val):
                val = abs_match.group(1)
                unit = abs_match.group(2).lower()
                
                extract = line.strip()
                if len(extract) > 150:
                    extract = extract[:150] + "..."
                    
                issues.append({
                    "type": "absolute_unit_used",
                    "message": f"{prop_name} should be defined in relative units (em, %, or rem) for proper scaling. Found {val}{unit}.",
                    "category": "Error",
                    "file_path": file_details.get("relative_path"),
                    "extract": extract,
                    "line_number": i + 1
                })

    return {"issues_count": len(issues), "issues": issues}

@rule("GWP-CSS-004")
def validate_font_size(file_details, rule_config=None):
    """GWP000: No font sizes smaller than 10px, 7.5pt, 0.625em, 62.5%"""
    file_path = file_details["full_path"]
    issues = []
    
    if not file_path.lower().endswith(".css"):
        return {"issues_count": 0, "issues": []}
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
            lines = content.split('\n')
    except Exception:
        return {"issues_count": 0, "issues": []}

    import re
    # Matches font-size: <number><unit>
    pattern = re.compile(r'font-size\s*:\s*([\d\.]+)\s*(px|pt|em|%)', re.IGNORECASE)
    
    inner_config = rule_config.get("rule_config", {}) if rule_config else {}
    if not inner_config or "thresholds" not in inner_config:
        issues.append({
            "type": "missing_rule_config",
            "rule_name": rule_config.get("name", "Font Size Check") if rule_config else "Font Size Check",
            "message": "Rule configuration for GWP-CSS-004 must include 'thresholds'.",
            "category": "Error",
            "file_path": file_details.get("relative_path")
        })
        return {"issues_count": len(issues), "issues": issues}
        
    thresholds = inner_config["thresholds"]
    
    for i, line in enumerate(lines):
        for match in pattern.finditer(line):
            val_str = match.group(1)
            unit = match.group(2).lower()
            
            try:
                val = float(val_str)
            except ValueError:
                continue
                
            if val < thresholds.get(unit, 0):
                extract = line.strip()
                if len(extract) > 150:
                    extract = extract[:150] + "..."
                    
                issues.append({
                    "type": "small_font_size",
                    "message": f"Font size {val}{unit} is too small. Minimum allowed is {thresholds[unit]}{unit}.",
                    "category": "Error",
                    "file_path": file_details.get("relative_path"),
                    "extract": extract,
                    "line_number": i + 1
                })

    return {"issues_count": len(issues), "issues": issues}
