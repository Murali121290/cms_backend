"""Helpers for preserving XHTML <head> (<style>, <link>, <meta>) and <html> attributes on save."""

import os
import re
from typing import Optional


def merge_xhtml_body_preserving_head(
    new_content: str,
    existing_path: Optional[str] = None,
    backup_path: Optional[str] = None,
    default_css_href: Optional[str] = None,
) -> str:
    """
    If `new_content` is already a full XHTML document (contains <html> and <body>), return it as-is.
    If `new_content` is a <body>-only fragment, preserve the existing on-disk file's <?xml?>,
    <html ...> attributes (such as data-revision), and <head> (<title>, in-built <style>,
    <link>, <meta>) rather than overwriting them with a generic header.
    """
    if not new_content:
        return new_content

    lower = new_content.lower()
    if "<html" in lower and "<body" in lower:
        return new_content

    for cand_path in (existing_path, backup_path):
        if cand_path and os.path.exists(cand_path):
            try:
                with open(cand_path, "r", encoding="utf-8", errors="ignore") as fh:
                    existing_raw = fh.read()
                m_body = re.search(r"<body\b[^>]*>", existing_raw, flags=re.IGNORECASE)
                if m_body:
                    return f"{existing_raw[:m_body.end()]}\n{new_content}\n</body>\n</html>"
            except Exception:
                pass

    css_link = ""
    target_path = existing_path or backup_path
    if target_path:
        folder = os.path.dirname(target_path)
        base_css = f"{os.path.splitext(os.path.basename(target_path))[0]}.css"
        candidates = [base_css, "idGeneratedStyles.css", "style.css", "layout_design.css"]
        if default_css_href and default_css_href not in candidates:
            candidates.append(default_css_href)
        for cand_name in candidates:
            if os.path.exists(os.path.join(folder, cand_name)):
                css_link = f'    <link rel="stylesheet" type="text/css" href="{cand_name}"/>\n'
                break
    elif default_css_href:
        css_link = f'    <link rel="stylesheet" type="text/css" href="{default_css_href}"/>\n'

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink">\n'
        f"  <head>\n{css_link}  </head>\n"
        f"  <body>\n{new_content}\n  </body>\n"
        "</html>"
    )
