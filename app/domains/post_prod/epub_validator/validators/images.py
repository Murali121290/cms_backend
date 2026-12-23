import fnmatch
import fnmatch
import glob
import os
import re

from bs4 import BeautifulSoup
from PIL import Image

from ..engine.registry import rule
from ._common import find_opf

_ALLOWED_EXT = {".jpg", ".jpeg"}

_EPUB_IMAGE_CONTEXT_CACHE: dict[str, dict[str, tuple[set[str], str | None]]] = {}


def _get_epub_image_context(epub_root: str) -> dict[str, tuple[set[str], str | None]]:
    """Parse all XHTML/HTML files under epub_root once and cache {img_filename_lower: (ancestor_tags, first_parent_str)}."""
    if epub_root in _EPUB_IMAGE_CONTEXT_CACHE:
        return _EPUB_IMAGE_CONTEXT_CACHE[epub_root]

    ctx: dict[str, tuple[set[str], str | None]] = {}
    if epub_root and os.path.isdir(epub_root):
        for root_dir, _dirs, files in os.walk(epub_root):
            for fn in files:
                if fn.lower().endswith(".css"):
                    try:
                        with open(os.path.join(root_dir, fn), "r", encoding="utf-8", errors="ignore") as cf:
                            css_text = cf.read()
                        for m in re.finditer(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", css_text, re.IGNORECASE):
                            fname = os.path.basename(m.group(1).split("?")[0].split("#")[0]).lower()
                            if fname:
                                existing_anc, existing_pt = ctx.get(fname, (set(), None))
                                ctx[fname] = (existing_anc | {"css"}, existing_pt)
                    except Exception:
                        pass
                    continue
                if not fn.lower().endswith((".xhtml", ".html", ".htm")):
                    continue
                xhtml_path = os.path.join(root_dir, fn)
                try:
                    with open(xhtml_path, "r", encoding="utf-8", errors="ignore") as xf:
                        soup = BeautifulSoup(xf.read(), "xml")
                    for img_tag in soup.find_all("img"):
                        src = img_tag.get("src") or ""
                        fname = os.path.basename(src.split("?")[0].split("#")[0]).lower()
                        if not fname:
                            continue
                        ancestors = {p.name.lower() for p in img_tag.parents if p and p.name}
                        pt = img_tag.parent
                        parent_str = None
                        if pt and pt.name:
                            cls = pt.get("class")
                            cls_str = f' class="{" ".join(cls) if isinstance(cls, list) else cls}"' if cls else ""
                            parent_str = f"<{pt.name}{cls_str}>"
                        if fname not in ctx:
                            ctx[fname] = (ancestors, parent_str)
                        else:
                            existing_anc, existing_pt = ctx[fname]
                            ctx[fname] = (existing_anc | ancestors, existing_pt or parent_str)
                except Exception:
                    continue
    _EPUB_IMAGE_CONTEXT_CACHE[epub_root] = ctx
    return ctx


def _iter_manifest_images(opf_path: str):
    with open(opf_path, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f.read(), "xml")
    for item in soup.find_all("item"):
        media = (item.get("media-type") or "").lower()
        href = (item.get("href") or "").strip()
        if not href:
            continue
        if media.startswith("image/") or href.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp")):
            yield href, media


@rule("ASP-IMG-001")
@rule("BOD-IMG-005")
def validate_images_are_jpeg(file_details, rule_config=None):
    """All image files in OEBPS/images must match allowed extensions."""
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")

    ext = os.path.splitext(file_path)[1].lower()
    base_name = os.path.basename(file_path).lower()

    # Get allowed extensions and exclude_files from rule config
    inner_config = rule_config.get("rule_config", {}) if rule_config else {}
    exclude_files = [f.lower() for f in inner_config.get("exclude_files", [])]

    # Skip excluded files (e.g. cover.jpg)
    if base_name in exclude_files:
        return {"issues_count": 0, "issues": []}

    allowed_extensions = []
    if "allowed_extensions" in inner_config:
        allowed_extensions = [
            (e if e.startswith(".") else f".{e}").lower()
            for e in inner_config["allowed_extensions"]
        ]
    if not allowed_extensions:
        return {"issues_count": 1, "issues": [{
            "type": "rule_configuration_error",
            "message": "Rule configuration is missing 'allowed_extensions'. Please configure it in customer.json.",
            "category": "Error",
            "file_path": file_path,
        }]}

    # Skip non-image files
    image_extensions = {
        ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".tiff", ".bmp", 
        ".ico", ".heic", ".heif", ".avif", ".jxl", ".eps", ".raw"
    }
    if ext not in image_extensions:
        return {"issues_count": 0, "issues": []}

    # Check if the image file has an allowed extension
    if ext not in allowed_extensions:
        return {"issues_count": 1, "issues": [{
            "type": "image_not_allowed_extension",
            "message": f"Image '{file_path}' has extension {ext}; allowed: {', '.join(allowed_extensions)}",
            "category": "Error",
            "file_path": file_path,
            "extract":  f"Image '{file_path}' has extension {ext}; allowed: {', '.join(allowed_extensions)}",
        }]}

    # Verify actual image format using PIL (ensure image properties match expected format)
    # Note: SVG files are vector XML files, skip PIL for .svg
    if ext != ".svg" and full_path and os.path.exists(full_path):
        try:
            with Image.open(full_path) as img:
                actual_format = (img.format or "").upper()
                expected_formats = set()
                for e in allowed_extensions:
                    clean_e = e.lstrip(".").lower()
                    if clean_e in ("jpg", "jpeg"):
                        expected_formats.add("JPEG")
                    elif clean_e == "png":
                        expected_formats.add("PNG")
                    elif clean_e == "gif":
                        expected_formats.add("GIF")
                    elif clean_e == "webp":
                        expected_formats.add("WEBP")
                    elif clean_e == "tiff":
                        expected_formats.add("TIFF")
                    elif clean_e == "bmp":
                        expected_formats.add("BMP")

                if expected_formats and actual_format not in expected_formats:
                    return {"issues_count": 1, "issues": [{
                        "type": "image_invalid_image_property",
                        "message": f"Image '{file_path}' has extension '{ext}' but internal image format is {actual_format}. Expected {'/'.join(sorted(expected_formats))}.",
                        "category": "Error",
                        "file_path": file_path,
                        "extract": actual_format,
                    }]}
        except Exception as e:
            return {"issues_count": 1, "issues": [{
                "type": "image_corrupt_or_unreadable",
                "message": f"Image '{file_path}' could not be decoded or is corrupted: {str(e)}",
                "category": "Error",
                "file_path": file_path,
            }]}

    return {"issues_count": 0, "issues": []}


@rule("ASP-IMG-002")
def validate_no_empty_alt(file_details, rule_config=None):
    """<img> elements must not have empty alt attributes."""
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        content = f.read()

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    for img in soup.find_all("img"):
        alt = img.get("alt")
        if alt is None or alt.strip() == "":
            role = img.get("role", "")
            if isinstance(role, list):
                role = " ".join(role)
            if role.lower() == "presentation":
                continue

            src = img.get("src", "")
            line_num = None
            if hasattr(img, 'sourceline') and img.sourceline:
                line_num = img.sourceline
            else:
                img_str = str(img)
                for idx, line in enumerate(lines, 1):
                    if "src=" in line and src in line:
                        line_num = idx
                        break

            import re
            extract_text = str(img)
            if line_num and line_num <= len(lines):
                raw_line = lines[line_num - 1]
                img_match = re.search(r'<img[^>]*>', raw_line, re.IGNORECASE)
                if img_match:
                    img_tag = img_match.group(0)
                    alt_match = re.search(r'alt\s*=\s*["\'][^"\']*["\']|alt\b', img_tag, re.IGNORECASE)
                    extract_text = alt_match.group(0) if alt_match else img_tag

            issue = {
                "type": "empty_alt_text",
                "message": f"<img src='{src}'> has empty or missing alt attribute",
                "category": "Error",
                "href": src,
                "extract": extract_text,
            }
            if line_num:
                issue["line_number"] = line_num
            issues.append(issue)
    return {"issues_count": len(issues), "issues": issues}

@rule("BOD-IMG-003")
def validate_bod_alt(file_details, rule_config=None):
    """<img> elements must not have empty alt attributes (unless decorative or captioned)."""
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        content = f.read()

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    for img in soup.find_all("img"):
        alt = img.get("alt")
        # Missing alt attribute is always invalid (images MUST have an alt attribute)
        if alt is None:
            is_invalid = True
        elif alt.strip() == "":
            # Empty alt (alt="") is valid ONLY for:
            # 1. Decorative images: role="presentation", role="none", or aria-hidden="true"
            role = img.get("role", "")
            if isinstance(role, list):
                role = " ".join(role)
            is_decorative = role.lower() in ("presentation", "none") or img.get("aria-hidden", "").lower() == "true"

            # 2. Images with captions that function as alt tags:
            # - inside <figure> with <figcaption> containing text
            # - referenced by aria-labelledby or aria-describedby with matching non-empty element
            # - adjacent sibling or parent containing a caption class (e.g. class="caption", "fig-caption", "image-caption")
            has_caption = False
            figure_parent = img.find_parent("figure")
            if figure_parent:
                figcaption = figure_parent.find("figcaption")
                if figcaption and figcaption.get_text(strip=True):
                    has_caption = True

            if not has_caption:
                for attr in ("aria-labelledby", "aria-describedby"):
                    ref_id = img.get(attr)
                    if ref_id:
                        ref_elem = soup.find(id=ref_id)
                        if ref_elem and ref_elem.get_text(strip=True):
                            has_caption = True
                            break

            if not has_caption:
                # Check parent or direct adjacent sibling element with caption class
                parent = img.parent
                if parent:
                    # check sibling caption tags or elements with class containing 'caption'
                    caption_sibling = parent.find(lambda el: el != img and (
                        el.name == "figcaption" or
                        any("caption" in c.lower() for c in el.get("class", []))
                    ))
                    if caption_sibling and caption_sibling.get_text(strip=True):
                        has_caption = True

            is_invalid = not (is_decorative or has_caption)
        else:
            is_invalid = False

        if is_invalid:
            src = img.get("src", "")
            line_num = None
            if hasattr(img, 'sourceline') and img.sourceline:
                line_num = img.sourceline
            else:
                for idx, line in enumerate(lines, 1):
                    if "src=" in line and src in line:
                        line_num = idx
                        break

            import re
            extract_text = str(img)
            if line_num and line_num <= len(lines):
                raw_line = lines[line_num - 1]
                img_match = re.search(r'<img[^>]*>', raw_line, re.IGNORECASE)
                if img_match:
                    img_tag = img_match.group(0)
                    alt_match = re.search(r'alt\s*=\s*["\'][^"\']*["\']|alt\b', img_tag, re.IGNORECASE)
                    extract_text = alt_match.group(0) if alt_match else img_tag

            msg = f"<img src='{src}'> is missing alt attribute" if alt is None else f"<img src='{src}'> has empty alt attribute without caption or decorative role"
            issue = {
                "type": "empty_alt_text",
                "message": msg,
                "category": "Error",
                "href": src,
                "extract": extract_text,
            }
            if line_num:
                issue["line_number"] = line_num
            issues.append(issue)
    return {"issues_count": len(issues), "issues": issues}

@rule("ASP-IMG-003")
@rule("BOD-IMG-002")
def validate_image_dimensions(file_details, rule_config=None):
    """Validate image dimensions against configurable limits (max pixels, min width or height, etc.)."""
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")

    cfg = (rule_config.get("rule_config") if rule_config and isinstance(rule_config, dict) and "rule_config" in rule_config else rule_config) or {}
    max_pixels = cfg.get("max_pixels")
    min_dimension = cfg.get("min_dimension") or cfg.get("min_width_or_height")
    min_width = cfg.get("min_width")
    min_height = cfg.get("min_height")
    ignore_below_dimension = cfg.get("ignore_below_dimension")
    exclude_files = [f.lower() for f in cfg.get("exclude_files", ["cover.jpg"])]

    # Skip excluded files
    if os.path.basename(file_path).lower() in exclude_files:
        return {"issues_count": 0, "issues": []}

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    issues = []
    try:
        with Image.open(full_path) as img:
            w, h = img.size

            # Ignore small icons/spacers below configured dimension (e.g. 50x50 px)
            if ignore_below_dimension is not None and w < ignore_below_dimension and h < ignore_below_dimension:
                issues.append({
                    "type": "image_excluded_icon",
                    "message": f"Image ({w}x{h} px) excluded in validation due to icons.",
                    "category": "Info",
                    "file_path": file_path,
                })
                return {"issues_count": len(issues), "issues": issues}

            # 1. Check max total pixels budget
            if max_pixels is not None and (w * h > max_pixels):
                issues.append({
                    "type": "image_over_pixel_budget",
                    "message": (
                        f"Image is {w}x{h} = {w*h:,} pixels; max allowed is {max_pixels:,} pixels."
                    ),
                    "category": "Error",
                    "file_path": file_path,
                })

            # 2. Check min dimension (e.g. at least min_dimension in width OR height)
            if min_dimension is not None:
                if max(w, h) < min_dimension:
                    issues.append({
                        "type": "image_dimension_too_small",
                        "message": (
                            f"Image dimensions are {w}x{h} px. Images must have a minimum of {min_dimension} px "
                            f"in width or height."
                        ),
                        "category": "Error",
                        "file_path": file_path,
                    })

            # 3. Optional specific min_width / min_height checks
            if min_width is not None and w < min_width:
                issues.append({
                    "type": "image_width_too_small",
                    "message": f"Image width is {w} px (minimum required is {min_width} px).",
                    "category": "Error",
                    "file_path": file_path,
                })
            if min_height is not None and h < min_height:
                issues.append({
                    "type": "image_height_too_small",
                    "message": f"Image height is {h} px (minimum required is {min_height} px).",
                    "category": "Error",
                    "file_path": file_path,
                })

    except Exception:
        pass

    return {"issues_count": len(issues), "issues": issues}

_LONG_ALT_THRESHOLD = 150

@rule("ASP-IMG-004")
def validate_long_alt_hidden(file_details, rule_config=None):
    """Long alt text (>150 chars) should be moved to a hidden container
    (aria-describedby, <figcaption class='hidden'>, or details/summary) rather
    than crammed into the alt attribute.
    """
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        content = f.read()

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        if len(alt) <= _LONG_ALT_THRESHOLD:
            continue
        # Passing conditions: aria-describedby points to a real id, or the image
        # sits in a <figure> whose <figcaption> is marked hidden.
        aria_describedby = (img.get("aria-describedby") or "").strip()
        if aria_describedby:
            target = soup.find(id=aria_describedby)
            if target is not None:
                continue
        parent_fig = img.find_parent("figure")
        if parent_fig:
            cap = parent_fig.find("figcaption")
            if cap:
                classes = " ".join(cap.get("class") or [])
                style = (cap.get("style") or "").lower()
                if "hidden" in classes.lower() or "sr-only" in classes or "display:none" in style.replace(" ", ""):
                    continue
        src = img.get("src", "")

        line_num = None
        if hasattr(img, 'sourceline') and img.sourceline:
            line_num = img.sourceline
        else:
            img_str = str(img)
            for idx, line in enumerate(lines, 1):
                if "src=" in line and src in line:
                    line_num = idx
                    break

        issue = {
            "type": "long_alt_not_hidden",
            "message": (
                f"<img src='{src}'> has {len(alt)}-char alt text; long descriptions "
                f"should be in a hidden container (aria-describedby or hidden <figcaption>)."
            ),
            "category": "Warning",
            "href": src,
        }
        if line_num:
            issue["line_number"] = line_num
        issues.append(issue)
    return {"issues_count": len(issues), "issues": issues}


_CENTER_HINTS_RE = re.compile(r"(?:^|\s)(center|centered|center-image|figure-center|img-center)(?:\s|$)", re.IGNORECASE)


def _css_center_declarations(epub: str) -> set[str]:
    """Return CSS class names whose ruleset makes children center-aligned."""
    centering_classes: set[str] = set()
    for css_path in glob.glob(os.path.join(epub, "**", "*.css"), recursive=True):
        try:
            with open(css_path, "r", encoding="utf-8") as f:
                css = f.read()
        except Exception:  # noqa: BLE001
            continue
        for m in re.finditer(r"\.([\w-]+)\s*\{([^{}]*)\}", css):
            cls = m.group(1)
            body = m.group(2).lower()
            if "text-align" in body and "center" in body:
                centering_classes.add(cls)
            elif "margin" in body and "auto" in body:
                centering_classes.add(cls)
    return centering_classes


@rule("ASP-IMG-005")
def validate_image_center_alignment(file_details, rule_config=None):
    """Body <img> elements should be center-aligned via a class only,
    or wrapped in a <figure>/<div> whose class centers content.
    """
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        content = f.read()

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()

    epub = file_details.get("epub_root")
    if not epub:
        # walk up to find EPUB root (contains OEBPS or META-INF)
        p = file_details["full_path"]
        for _ in range(8):
            p = os.path.dirname(p)
            if os.path.isdir(os.path.join(p, "META-INF")) or os.path.basename(p).lower() == "epub":
                epub = p if os.path.isdir(os.path.join(p, "META-INF")) else os.path.dirname(p)
                break
    css_centered_classes = _css_center_declarations(epub) if epub else set()

    def _is_centered_via_class(el) -> bool:
        classes = el.get("class") or []
        if isinstance(classes, str):
            classes = classes.split()
        if any(_CENTER_HINTS_RE.search(c) for c in classes):
            return True
        if any(c in css_centered_classes for c in classes):
            return True
        return False

    issues = []
    for img in soup.find_all("img"):
        # Only check figure images
        if not img.find_parent("figure"):
            continue

        if _is_centered_via_class(img):
            continue
        parent = img.parent
        centered = False
        while parent is not None and parent.name != "body":
            if _is_centered_via_class(parent):
                centered = True
                break
            parent = parent.parent
        if not centered:
            src = img.get("src", "")
            line_num = None
            if hasattr(img, 'sourceline') and img.sourceline:
                line_num = img.sourceline
            else:
                for idx, line in enumerate(lines, 1):
                    if "src=" in line and src in line:
                        line_num = idx
                        break

            issue = {
                "type": "image_not_centered_via_class",
                "rule_name": "Image Center Alignment Check",
                "message": (
                    f"<figure> <img src='{src}'> is not center-aligned via class. "
                    "Aspen convention requires figure images to be center-aligned via class assignment."
                ),
                "category": "Warning",
                "href": src,
                "extract": str(img)[:150],
            }
            if line_num:
                issue["line_number"] = line_num
            issues.append(issue)
    return {"issues_count": len(issues), "issues": issues}

@rule("GWP-IMG-001")
def validate_gwp_image_filename_format(file_details, rule_config=None):
    """GWP000: Image file name format: Chapter and figure should be separated by a dash. Do not use a period."""
    file_path = file_details.get("file_path", "")
    filename = os.path.basename(file_path)
    stem, ext = os.path.splitext(filename)
    
    issues = []
    if "." in stem:
        issues.append({
            "type": "invalid_image_filename_format",
            "message": f"Image file name '{filename}' contains a period before the extension. Chapter and figure numbers should be separated by a dash.",
            "category": "Error",
            "file_path": file_path,
        })
    return {"issues_count": len(issues), "issues": issues}

@rule("GWP-IMG-002")
def validate_gwp_alt_tags(file_details, rule_config=None):
    """GWP000: Include alt placeholder on all image tags. Decorative image indicator: alt=\"\" and role=\"presentation\"."""
    with open(file_details["full_path"], "r", encoding="utf-8") as f:
        content = f.read()

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    for img in soup.find_all("img"):
        has_alt = img.has_attr("alt")
        alt = img.get("alt", "")
        
        role = img.get("role", "")
        if isinstance(role, list):
            role = " ".join(role)
        is_presentation = (role.lower() == "presentation")

        error_msg = None
        rule_name = None
        if not has_alt:
            error_msg = f"<img src='{img.get('src', '')}'> is missing the alt attribute entirely (must have at least alt=\"\")"
            rule_name = "Missing Alt Attribute"
        elif alt.strip() == "" and not is_presentation:
            error_msg = f"<img src='{img.get('src', '')}'> has empty alt attribute but is missing role=\"presentation\""
            rule_name = "Missing Presentation Role"
        elif is_presentation and alt.strip() != "":
            error_msg = f"Decorative <img src='{img.get('src', '')}'> (role=\"presentation\") must have empty alt=\"\""
            rule_name = "Invalid Decorative Alt"
            
        if not error_msg:
            continue

        src = img.get("src", "")
        line_num = None
        if hasattr(img, 'sourceline') and img.sourceline:
            line_num = img.sourceline
        else:
            img_str = str(img)
            for idx, line in enumerate(lines, 1):
                if "src=" in line and src in line:
                    line_num = idx
                    break

        import re
        extract_text = str(img)
        if line_num and line_num <= len(lines):
            raw_line = lines[line_num - 1]
            img_match = re.search(r'<img[^>]*>', raw_line, re.IGNORECASE)
            if img_match:
                img_tag = img_match.group(0)
                alt_match = re.search(r'alt\s*=\s*["\'][^"\']*["\']|alt\b', img_tag, re.IGNORECASE)
                extract_text = alt_match.group(0) if alt_match else img_tag

        issue = {
            "type": "alt_attribute_error",
            "rule_name": rule_name,
            "message": error_msg,
            "category": "Error",
            "href": src,
            "extract": extract_text,
        }
        if line_num:
            issue["line_number"] = line_num
        issues.append(issue)

    return {"issues_count": len(issues), "issues": issues}


@rule("GWP-IMG-003")
def validate_all_images_in_opf(file_details, rule_config=None):
    """GWP000: All images are tagged in the OPF file."""
    inner_config = rule_config.get("rule_config", {}) if rule_config else {}
    target_image_folder = inner_config.get("image_folder", "images").lower()

    epub_folder = file_details.get("epub_path")
    full_path = file_details.get("full_path")
    if not epub_folder or not full_path:
        return {"issues_count": 0, "issues": []}
        
    path_parts = [p.lower() for p in os.path.normpath(full_path).split(os.sep)]
    if target_image_folder not in path_parts:
        return {"issues_count": 0, "issues": []}
        
    opf = find_opf(epub_folder)
    configured_opf_path = inner_config.get("opf_path")
    if configured_opf_path:
        possible_opf = os.path.join(epub_folder, configured_opf_path)
        if os.path.isfile(possible_opf):
            opf = possible_opf

    if not opf or not os.path.isfile(opf):
        return {"issues_count": 1, "issues": [{
            "type": "missing_opf",
            "message": "OPF file not found to verify image tags.",
            "category": "Error"
        }]}
        
    opf_dir = os.path.dirname(opf)
    manifest_images = set()
    import urllib.parse
    for href, _ in _iter_manifest_images(opf):
        href_unquoted = urllib.parse.unquote(href)
        manifest_images.add(os.path.normpath(os.path.join(opf_dir, href_unquoted)))
        
    abs_path = os.path.normpath(full_path)
    issues = []
    if abs_path not in manifest_images:
        rel_path = os.path.relpath(abs_path, epub_folder)
        issues.append({
            "type": "untagged_image",
            "rule_name": "Image Not in OPF",
            "message": f"Image file '{rel_path}' is physically present but not declared in the OPF manifest.",
            "category": "Error"
        })
                    
    return {"issues_count": len(issues), "issues": issues}


@rule("IMG-001")
@rule("BOD-IMG-001")
def validate_body_image_dpi(file_details, rule_config=None):
    """Every body image (not just the cover) must be exactly 300 DPI."""
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")

    expected_dpi = None
    exclude_files = []

    if rule_config and "rule_config" in rule_config:
        config = rule_config["rule_config"]
        expected_dpi = config.get("expected_dpi")
        if "exclude_files" in config:
            exclude_files = [f.lower() for f in config["exclude_files"]]

    if expected_dpi is None:
        return {"issues_count": 1, "issues": [{
            "type": "rule_configuration_error",
            "message": "Rule configuration is missing 'expected_dpi'. Please configure it in customer.json.",
            "category": "Error",
            "file_path": file_path,
        }]}

    # Skip excluded files
    if os.path.basename(file_path).lower() in exclude_files:
        return {"issues_count": 0, "issues": []}

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    issues = []
    try:
        with Image.open(full_path) as img:
            dpi = img.info.get("dpi")
    except Exception:
        return {"issues_count": 0, "issues": []}

    if dpi is None:
        return {"issues_count": 1, "issues": [{
            "type": "image_dpi_unknown",
            "message": f"Image has no DPI metadata; cannot confirm exact {expected_dpi} DPI.",
            "category": "Warning",
            "file_path": file_path,
        }]}

    x_dpi, y_dpi = dpi[0], dpi[1]
    if round(x_dpi) != expected_dpi or round(y_dpi) != expected_dpi:
        return {"issues_count": 1, "issues": [{
            "type": "image_invalid_dpi",
            "message": f"Image is {x_dpi}x{y_dpi} DPI; required exact resolution is {expected_dpi} DPI.",
            "category": "Error",
            "file_path": file_path,
        }]}

    return {"issues_count": 0, "issues": []}

@rule("IMG-002")
def validate_image_width(file_details, rule_config=None):
    """Images should have a width between min_width and max_width, excluding icons/headers/asides."""
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")

    min_width = None
    max_width = None
    exclude_files = []
    exclude_patterns = []

    if rule_config and "rule_config" in rule_config:
        config = rule_config["rule_config"]
        min_width = config.get("min_width")
        max_width = config.get("max_width")
        if "exclude_files" in config:
            exclude_files = [f.lower() for f in config["exclude_files"]]
        if "exclude_patterns" in config:
            exclude_patterns = [p.lower() for p in config["exclude_patterns"]]

    if min_width is None or max_width is None:
        return {"issues_count": 1, "issues": [{
            "type": "rule_configuration_error",
            "message": "Rule configuration is missing 'min_width' or 'max_width'. Please configure it in customer.json.",
            "category": "Error",
            "file_path": file_path,
        }]}

    filename_lower = os.path.basename(file_path).lower()
    
    # Check exclusions
    if filename_lower in exclude_files:
        return {"issues_count": 0, "issues": []}
        
    for pattern in exclude_patterns:
        if pattern in filename_lower:
             return {"issues_count": 0, "issues": []}

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    issues = []
    try:
        with Image.open(full_path) as img:
            w, _h = img.size
            parent_suffix = f" Parent tag: {parent_tag_info}" if parent_tag_info else ""
            if w < min_width:
                issues.append({
                    "type": "image_width_too_small",
                    "message": f"Image width is {w}px (less than recommended {min_width}px). Content may appear unclear.{parent_suffix}",
                    "category": "Warning",
                    "file_path": file_path,
                })
            elif w > max_width:
                issues.append({
                    "type": "image_width_too_large",
                    "message": f"Image width is {w}px (greater than recommended {max_width}px). May lead to longer load times.{parent_suffix}",
                    "category": "Warning",
                    "file_path": file_path,
                })
    except Exception:
        pass

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-AUT-001")
def validate_author_alt_tag(file_details, rule_config=None):
    """Author image(s) in About the Author / Über die Autorin files must have the default alt attribute."""
    import html as html_lib
    import itertools

    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")
    rel_path = file_details.get("relative_path") or file_path

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    filename = os.path.basename(full_path)
    filename_lower = filename.lower()

    # Skip files that are Table of Authorities
    if "authority" in filename_lower or "authorities" in filename_lower:
        return {"issues_count": 0, "issues": []}

    try:
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return {"issues_count": 1, "issues": [{
            "type": "read_error",
            "message": f"Could not read file '{filename}': {e}",
            "category": "Error",
            "file_path": rel_path,
        }]}

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()

    # Find author images inside this file
    images = soup.find_all("img")
    if not images:
        return {"issues_count": 0, "issues": []}

    # Determine language
    detected_lang = ""

    # 1. First check DB language (EvProject.language)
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

    # 2. Find OPF to extract dc:creator and dc:language
    epub_root = file_details.get("epub_root") or file_details.get("epub_path")
    if not epub_root and full_path:
        curr = os.path.dirname(os.path.abspath(full_path))
        while curr and curr != "/":
            if glob.glob(os.path.join(curr, "*.opf")) or os.path.exists(os.path.join(curr, "mimetype")):
                epub_root = curr
                break
            curr = os.path.dirname(curr)

    author_creators = []
    if epub_root:
        opf_file = find_opf(epub_root)
        if opf_file and os.path.exists(opf_file):
            try:
                with open(opf_file, "r", encoding="utf-8") as opf_f:
                    opf_soup = BeautifulSoup(opf_f.read(), "xml")
                    for c_tag in opf_soup.find_all(["dc:creator", "creator"]):
                        c_text = c_tag.get_text(strip=True)
                        if c_text and c_text not in author_creators:
                            author_creators.append(c_text)
                    if not detected_lang:
                        lang_tag = opf_soup.find(["dc:language", "language"])
                        if lang_tag:
                            detected_lang = lang_tag.get_text(strip=True).lower()
            except Exception:
                pass

    # 3. Fallback language to HTML lang / xml:lang
    if not detected_lang:
        html_tag = soup.find("html")
        if html_tag:
            detected_lang = (html_tag.get("xml:lang") or html_tag.get("lang") or "").lower()

    # Normalize language code
    lang_key = detected_lang.strip().lower()
    if "-" in lang_key:
        lang_key = lang_key.split("-")[0]
    if "_" in lang_key:
        lang_key = lang_key.split("_")[0]

    lang_map = {
        "german": "de", "danish": "da", "finnish": "fi", "french": "fr",
        "swedish": "sv", "norwegian": "no", "spanish": "es", "english": "en",
        "italian": "it", "portuguese": "pt", "dutch": "nl", "catalan": "ca",
        "valencian": "va"
    }
    if lang_key in lang_map:
        lang_key = lang_map[lang_key]
    if not lang_key:
        lang_key = "en"

    # Read configuration from customer.json
    config_dict = (rule_config or {}).get("rule_config", {})
    expected_by_lang = config_dict.get("expected_alt_by_language", {})

    lang_entry = expected_by_lang.get(lang_key) or expected_by_lang.get(detected_lang)
    if not lang_entry and "en" in expected_by_lang:
        lang_entry = expected_by_lang["en"]

    template = None
    if lang_entry:
        if isinstance(lang_entry, dict):
            template = lang_entry.get("template") or lang_entry.get("alt")
        elif isinstance(lang_entry, str):
            template = lang_entry

    if not template:
        return {"issues_count": 0, "issues": []}

    # Primary author string for error message
    primary_author = " & ".join(author_creators) if author_creators else ""
    default_expected_alt = template.replace("{author}", primary_author) if primary_author else template

    def normalize_str(s: str) -> str:
        s = html_lib.unescape(s or "")
        s = s.replace("“", '"').replace("”", '"').replace("„", '"').replace("«", '"').replace("»", '"')
        return " ".join(s.split()).strip()

    # Build allowed expected alt forms (support single creator, multiple creators, with or without quotes)
    base_creators = []
    for c in author_creators:
        if "&" in c:
            for sub in c.split("&"):
                sub_clean = sub.strip()
                if sub_clean and sub_clean not in base_creators:
                    base_creators.append(sub_clean)
        elif " and " in c.lower():
            for sub in re.split(r'\band\b', c, flags=re.IGNORECASE):
                sub_clean = sub.strip()
                if sub_clean and sub_clean not in base_creators:
                    base_creators.append(sub_clean)
        else:
            c_clean = c.strip()
            if c_clean and c_clean not in base_creators:
                base_creators.append(c_clean)

    candidates = list(author_creators) + list(base_creators)
    if len(base_creators) > 1:
        for perm in itertools.permutations(base_creators):
            for sep in [" & ", " and ", ", "]:
                candidates.append(sep.join(perm))

    issues = []

    for img in images:
        # Skip pure decorative images (role="presentation" or aria-hidden="true" with empty alt)
        role = img.get("role", "")
        if isinstance(role, list):
            role = " ".join(role)
        is_decorative = role.lower() in ("presentation", "none") or img.get("aria-hidden", "").lower() == "true"
        alt = img.get("alt")
        if is_decorative and alt == "":
            continue

        src = img.get("src", "")
        line_num = getattr(img, "sourceline", None)
        if not line_num:
            for idx, line in enumerate(lines, 1):
                if src and src in line:
                    line_num = idx
                    break

        # 1. Missing alt attribute
        if alt is None:
            issues.append({
                "type": "author_missing_alt",
                "message": f"Author image (<img src='{src}'>) is missing the 'alt' attribute.",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "href": src,
                "expected_text": default_expected_alt,
            })
            continue

        # 2. Empty alt attribute
        if not alt.strip():
            issues.append({
                "type": "author_empty_alt",
                "message": f"Author image (<img src='{src}'>) has an empty alt attribute (alt=\"\").",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "href": src,
                "expected_text": default_expected_alt,
            })
            continue

        # 3. Match against expected author templates
        actual_norm = normalize_str(alt)
        matched = False

        if candidates:
            for cand in candidates:
                exp_cand = template.replace("{author}", cand)
                # Exact match with quotes required (typographical “”, „“, «», or straight quotes)
                if actual_norm == normalize_str(exp_cand):
                    matched = True
                    break

        if not matched:
            issues.append({
                "type": "author_alt_mismatch",
                "message": f"Author image alt text does not match expected format based on language ('{lang_key}'). Expected: '{default_expected_alt}'. Found: '{alt}'.",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "href": src,
                "expected_text": default_expected_alt,
                "actual_text": alt,
            })

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-IMG-004")
def validate_figure_container(file_details, rule_config=None):
    """Images and captions have to be contained inside a <figure> element."""
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")
    rel_path = file_details.get("relative_path") or file_path

    # Check exclude_files pattern from rule configuration if provided
    cfg = (rule_config.get("rule_config") if rule_config and isinstance(rule_config, dict) and "rule_config" in rule_config else rule_config) or {}
    exclude_files = cfg.get("exclude_files") if isinstance(cfg, dict) else []
    if exclude_files:
        filename = (file_details.get("file_name") or os.path.basename(full_path or file_path)).lower()
        for pattern in exclude_files:
            if fnmatch.fnmatch(filename, pattern.lower()):
                return {"issues_count": 0, "issues": []}

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    try:
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return {"issues_count": 1, "issues": [{
            "type": "read_error",
            "message": f"Could not read file '{os.path.basename(full_path)}': {e}",
            "category": "Error",
            "file_path": rel_path,
        }]}

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    def get_line_num(tag, tag_name, identifier):
        line = getattr(tag, "sourceline", None)
        if not line:
            for idx, l in enumerate(lines, 1):
                if f"<{tag_name}" in l and identifier in l:
                    return idx
        return line

    # 1. Check all <img> tags are contained inside a <figure>
    for img in soup.find_all("img"):
        figure_parent = img.find_parent("figure")
        if not figure_parent:
            src = img.get("src", "")
            line_num = get_line_num(img, "img", src) if src else getattr(img, "sourceline", None)
            issues.append({
                "type": "image_not_in_figure",
                "message": f"Image (<img src='{src}'>) is not contained inside a <figure> element.",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "href": src,
                "extract": str(img)[:150],
            })

    # 2. Check all <figcaption> tags are direct children or descendants of a <figure>
    for figcap in soup.find_all("figcaption"):
        figure_parent = figcap.find_parent("figure")
        if not figure_parent:
            figcap_text = figcap.get_text(strip=True)[:30]
            line_num = get_line_num(figcap, "figcaption", figcap_text) if figcap_text else getattr(figcap, "sourceline", None)
            issues.append({
                "type": "figcaption_not_in_figure",
                "message": f"Caption (<figcaption>) is not contained inside a <figure> element.",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "extract": str(figcap)[:150],
            })

    return {"issues_count": len(issues), "issues": issues}


@rule("BOD-IMG-006")
def validate_image_caption_structure_and_classes(file_details, rule_config=None):
    """
    Image captions must have the same alignment as the image and must be coded as instructed in BoD Standard CSS:
    1. <figure> element wrapping images must include class="image".
    2. Any caption element (<p class="caption"> or elements with 'caption' class) must be enclosed inside a <figcaption> tag.
    3. Caption text inside <figcaption> should use <p class="caption">.
    4. If figure has an alignment class (e.g. 'center', 'left', 'right'), the caption must match the same alignment class.
    """
    file_path = file_details.get("file_path", "")
    full_path = file_details.get("full_path", "")
    rel_path = file_details.get("relative_path") or file_path

    # Check exclude_files pattern from rule configuration if provided
    cfg = (rule_config.get("rule_config") if rule_config and isinstance(rule_config, dict) and "rule_config" in rule_config else rule_config) or {}
    exclude_files = cfg.get("exclude_files") if isinstance(cfg, dict) else []
    if exclude_files:
        filename = (file_details.get("file_name") or os.path.basename(full_path or file_path)).lower()
        for pattern in exclude_files:
            if fnmatch.fnmatch(filename, pattern.lower()):
                return {"issues_count": 0, "issues": []}

    if not full_path or not os.path.exists(full_path):
        return {"issues_count": 0, "issues": []}

    exclude_tags = (
        (rule_config.get("rule_config") or {}).get("exclude_tags")
        if isinstance(rule_config, dict)
        else None
    )
    if exclude_tags is None:
        exclude_tags = ["aside", "h1", "h2", "h3", "h4", "h5", "h6", "css"]

    # Exclude images that appear inside configured tags (e.g. <aside>, <h1>-<h6>) in any XHTML/HTML file
    # and record the first parent tag for clearer error messages
    parent_tag_info = None
    epub_root = file_details.get("epub_folder")
    if not epub_root:
        p = os.path.abspath(full_path)
        while p and os.path.basename(p).lower() not in ("oebps", "ops", "epub", "") and os.path.dirname(p) != p:
            p = os.path.dirname(p)
        epub_root = p if os.path.isdir(p) else os.path.dirname(os.path.dirname(full_path))
    if epub_root and os.path.isdir(epub_root):
        img_ctx = _get_epub_image_context(epub_root).get(os.path.basename(file_path).lower())
        if img_ctx:
            ancestors, parent_tag_info = img_ctx
            if exclude_tags and any(t.lower() in ancestors for t in exclude_tags):
                return {"issues_count": 0, "issues": []}

    try:
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return {"issues_count": 1, "issues": [{
            "type": "read_error",
            "message": f"Could not read file '{os.path.basename(full_path)}': {e}",
            "category": "Error",
            "file_path": rel_path,
        }]}

    soup = BeautifulSoup(content, "html.parser")
    lines = content.splitlines()
    issues = []

    def get_line_num(tag, tag_name, identifier):
        line = getattr(tag, "sourceline", None)
        if not line:
            for idx, l in enumerate(lines, 1):
                if f"<{tag_name}" in l and identifier in l:
                    return idx
        return line

    # 1. Every <figure> that contains an <img> must have class="image"
    for fig in soup.find_all("figure"):
        img = fig.find("img")
        if not img:
            continue

        fig_classes = fig.get("class", [])
        if isinstance(fig_classes, str):
            fig_classes = fig_classes.split()
        fig_classes_lower = [c.lower() for c in fig_classes]

        if "image" not in fig_classes_lower:
            src = img.get("src", "")
            line_num = getattr(fig, "sourceline", None) or get_line_num(fig, "figure", src or "figure")
            issues.append({
                "type": "figure_missing_image_class",
                "message": f"<figure> element containing image ('{src or 'unknown'}') is missing required class='image'. Found class='{' '.join(fig_classes)}'.",
                "category": "Error",
                "file_path": rel_path,
                "line_number": line_num,
                "extract": str(fig)[:150],
            })

        # 2. Check caption alignment matching figure/image alignment if present
        # Common alignment classes in BoD standard CSS: 'center', 'left', 'right', 'image-center', 'image-left', 'image-right'
        align_classes = {"center", "left", "right", "image-center", "image-left", "image-right", "text-center", "text-left", "text-right"}
        fig_align = next((c for c in fig_classes_lower if c in align_classes or c.replace("image-", "") in {"center", "left", "right"}), None)
        norm_fig_align = fig_align.replace("image-", "").replace("text-", "") if fig_align else None

        figcaption = fig.find("figcaption")
        if figcaption:
            cap_p = figcaption.find("p")
            if cap_p:
                cap_classes = cap_p.get("class", [])
                if isinstance(cap_classes, str):
                    cap_classes = cap_classes.split()
                cap_classes_lower = [c.lower() for c in cap_classes]

                # Check if <p> has class="caption"
                if not any("caption" in c for c in cap_classes_lower):
                    line_num = getattr(cap_p, "sourceline", None) or get_line_num(cap_p, "p", cap_p.get_text(strip=True)[:20])
                    issues.append({
                        "type": "caption_missing_class",
                        "message": f"Paragraph inside <figcaption> must have class='caption'. Found class='{' '.join(cap_classes)}'.",
                        "category": "Error",
                        "file_path": rel_path,
                        "line_number": line_num,
                        "extract": str(cap_p)[:150],
                    })

                # Check alignment match if figure has alignment
                if norm_fig_align:
                    cap_align = next((c for c in cap_classes_lower if c in align_classes or c.replace("text-", "").replace("caption-", "") in {"center", "left", "right"}), None)
                    norm_cap_align = cap_align.replace("text-", "").replace("caption-", "") if cap_align else None
                    if norm_cap_align and norm_cap_align != norm_fig_align:
                        line_num = getattr(cap_p, "sourceline", None) or get_line_num(cap_p, "p", cap_p.get_text(strip=True)[:20])
                        issues.append({
                            "type": "caption_alignment_mismatch",
                            "message": f"Image caption alignment ('{norm_cap_align}') does not match the image/figure alignment ('{norm_fig_align}'). Image captions must have the same alignment as the image.",
                            "category": "Error",
                            "file_path": rel_path,
                            "line_number": line_num,
                            "extract": str(cap_p)[:150],
                        })

    # 3. Check for any <p class="caption"> whose parent is NOT <figcaption>
    for p_tag in soup.find_all("p"):
        p_classes = p_tag.get("class", [])
        if isinstance(p_classes, str):
            p_classes = p_classes.split()
        p_classes_lower = [c.lower() for c in p_classes]

        if any(c == "caption" or "caption" in c for c in p_classes_lower):
            parent = p_tag.parent
            if not parent or parent.name.lower() != "figcaption":
                p_text = p_tag.get_text(strip=True)[:30]
                line_num = getattr(p_tag, "sourceline", None) or get_line_num(p_tag, "p", p_text)
                issues.append({
                    "type": "caption_parent_not_figcaption",
                    "message": f"<p class='{' '.join(p_classes)}'> parent element must be <figcaption>, but found <{parent.name if parent else 'none'}>.",
                    "category": "Error",
                    "file_path": rel_path,
                    "line_number": line_num,
                    "extract": str(p_tag)[:150],
                })

    return {"issues_count": len(issues), "issues": issues}



