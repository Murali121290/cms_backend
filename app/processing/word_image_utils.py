"""Shared Word (OOXML) image extraction, preview transcoding, and save helpers.

Design principle — decouple browser display preview from DOCX storage:
  1. On DOCX -> XHTML export, any Word image container (``w:drawing``,
     ``mc:AlternateContent``, ``asvg:svgBlip``, legacy VML ``w:pict``,
     embedded OLE ``w:object``, external ``r:link``, Charts/SmartArt) and any
     binary format (PNG/JPEG/GIF/WebP/BMP/TIFF/CMYK/SVG/EMF/WMF/EPS) is
     converted into a browser-renderable ``<img>`` tagged with a deterministic
     ``data-drawing-id``, ``data-drawing-hash``, and ``data-embed``.
  2. On XHTML -> DOCX save, images carrying ``data-drawing-id`` /
     ``data-drawing-hash`` restore their original OOXML element and
     ``word/media/*`` binary verbatim (updating ``wp:extent`` / ``a:ext`` only
     if resized in the editor). Newly pasted images without an original drawing
     anchor are decoded (rasterizing SVG if needed) and embedded via
     ``run.add_picture()``. Deleted images are omitted.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import html
import logging
import os
import re
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Inches
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from lxml import etree

logger = logging.getLogger("app.processing.word_image_utils")

# ── OOXML namespaces ──────────────────────────────────────────────────────────
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V_NS = "urn:schemas-microsoft-com:vml"
O_NS = "urn:schemas-microsoft-com:office:office"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
DGM_NS = "http://schemas.openxmlformats.org/drawingml/2006/diagram"

EMU_PER_INCH = 914400.0
CSS_DPI = 96.0
MAX_NEW_IMAGE_INCHES = 6.0

_NATIVE_WEB_MIMES = {
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
}

_DATA_URI_RE = re.compile(
    r"^data:image/([a-z0-9.+-]+)(?:;[^,]+)*;base64\s*,\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)

_SUPPORTED_RASTER_FMTS = {
    "png": "png",
    "jpg": "jpg",
    "jpeg": "jpg",
    "gif": "gif",
    "webp": "webp",
    "bmp": "bmp",
    "tif": "tiff",
    "tiff": "tiff",
}

_SVG_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
_SVG_ON_ATTR_RE = re.compile(r"\s+on[a-z]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)", re.IGNORECASE)
_SVG_JS_HREF_RE = re.compile(
    r"((?:xlink:)?href\s*=\s*[\"'])\s*javascript:[^\"']*([\"'])",
    re.IGNORECASE,
)


# ── Cache & Conversion Helpers ────────────────────────────────────────────────

def _preview_cache_dir() -> Path:
    root = os.environ.get("CMS_RUNTIME_ROOT")
    if root:
        p = Path(root) / "previews" / "word_images"
    else:
        p = Path(tempfile.gettempdir()) / "cms_word_image_previews"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _sniff_image_format(blob: bytes, content_type: str = "", ext: str = "") -> str:
    """Identify image format from magic bytes, falling back to content_type/ext."""
    if blob:
        if blob.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if blob.startswith(b"\xff\xd8\xff"):
            return "jpeg"
        if blob.startswith((b"GIF87a", b"GIF89a")):
            return "gif"
        if len(blob) >= 12 and blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
            return "webp"
        if blob.startswith(b"BM"):
            return "bmp"
        if blob.startswith((b"II*\x00", b"MM\x00*")):
            return "tiff"
        if len(blob) >= 44 and blob[:4] == b"\x01\x00\x00\x00" and blob[40:44] == b" EMF":
            return "emf"
        if blob.startswith(b"\xd7\xcd\xc6\x9a"):
            return "wmf"
        head = blob[:1024].lstrip()
        if head.startswith(b"%!PS-Adobe") or blob.startswith(b"\xc5\xd0\xd3\xc6"):
            return "eps"
        if b"<svg" in head.lower():
            return "svg"

    clean_ext = ext.lower().lstrip(".")
    if clean_ext == "jpg":
        return "jpeg"
    if clean_ext == "tif":
        return "tiff"
    if clean_ext in ("png", "jpeg", "gif", "webp", "bmp", "tiff", "svg", "emf", "wmf", "eps"):
        return clean_ext

    ct = (content_type or "").lower()
    for candidate in ("png", "jpeg", "jpg", "gif", "webp", "bmp", "tiff", "svg", "emf", "wmf", "eps"):
        if candidate in ct:
            return "jpeg" if candidate == "jpg" else candidate
    return "unknown"


def _sanitize_svg(blob: bytes) -> bytes:
    """Strip active scripting constructs from SVG before embedding in XHTML."""
    try:
        text = blob.decode("utf-8", errors="replace")
        text = _SVG_SCRIPT_RE.sub("", text)
        text = _SVG_ON_ATTR_RE.sub("", text)
        text = _SVG_JS_HREF_RE.sub(r"\1#\2", text)
        return text.encode("utf-8")
    except Exception:
        return blob


def _convert_metafile_to_png(blob: bytes, fmt: str) -> bytes | None:
    """Convert EMF/WMF bytes to PNG using LibreOffice, ImageMagick, or Pillow."""
    digest = hashlib.sha256(blob).hexdigest()
    cache_path = _preview_cache_dir() / f"{digest}.png"
    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path.read_bytes()

    ext = ".emf" if fmt == "emf" else ".wmf"
    with tempfile.TemporaryDirectory(prefix="wimg_") as tmpdir:
        tmp_dir = Path(tmpdir)
        src_path = tmp_dir / f"input{ext}"
        src_path.write_bytes(blob)
        out_png = tmp_dir / "input.png"

        # 1. LibreOffice headless (installed in Docker image)
        lo_bin = shutil.which("libreoffice") or shutil.which("soffice")
        if lo_bin:
            try:
                subprocess.run(
                    [lo_bin, "--headless", "--convert-to", "png", "--outdir", str(tmp_dir), str(src_path)],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                if out_png.exists() and out_png.stat().st_size > 0:
                    png_bytes = out_png.read_bytes()
                    cache_path.write_bytes(png_bytes)
                    return png_bytes
            except Exception as exc:
                logger.debug("LibreOffice %s->png failed: %s", fmt, exc)

        # 2. ImageMagick fallback
        im_bin = shutil.which("magick") or shutil.which("convert")
        if im_bin:
            try:
                subprocess.run(
                    [im_bin, str(src_path), str(out_png)],
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                if out_png.exists() and out_png.stat().st_size > 0:
                    png_bytes = out_png.read_bytes()
                    cache_path.write_bytes(png_bytes)
                    return png_bytes
            except Exception as exc:
                logger.debug("ImageMagick %s->png failed: %s", fmt, exc)

    # 3. Pillow fallback (works on Windows where GDI WMF loader may exist)
    try:
        from PIL import Image

        with Image.open(BytesIO(blob)) as im:
            mode = "RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB"
            buf = BytesIO()
            im.convert(mode).save(buf, format="PNG")
            png_bytes = buf.getvalue()
            cache_path.write_bytes(png_bytes)
            return png_bytes
    except Exception:
        return None


def _convert_eps_to_png(blob: bytes) -> bytes | None:
    """Rasterize EPS bytes to PNG using eps_service (Ghostscript) or Pillow."""
    digest = hashlib.sha256(blob).hexdigest()
    cache_path = _preview_cache_dir() / f"{digest}.png"
    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path.read_bytes()

    with tempfile.TemporaryDirectory(prefix="weps_") as tmpdir:
        tmp_dir = Path(tmpdir)
        src_path = tmp_dir / "input.eps"
        out_png = tmp_dir / "output.png"
        src_path.write_bytes(blob)
        try:
            from app.domains.files import eps_service

            eps_service.eps_to_png(src_path, out_png, target_px_edge=1600)
            if out_png.exists() and out_png.stat().st_size > 0:
                png_bytes = out_png.read_bytes()
                cache_path.write_bytes(png_bytes)
                return png_bytes
        except Exception as exc:
            logger.debug("Ghostscript eps->png failed, trying Pillow: %s", exc)

    try:
        from PIL import Image

        with Image.open(BytesIO(blob)) as im:
            buf = BytesIO()
            im.convert("RGBA" if "A" in im.mode else "RGB").save(buf, format="PNG")
            png_bytes = buf.getvalue()
            cache_path.write_bytes(png_bytes)
            return png_bytes
    except Exception:
        return None


def _pillow_to_png(blob: bytes) -> bytes | None:
    """Convert any Pillow-readable raster (TIFF, 16-bit, CMYK, etc.) to PNG."""
    try:
        from PIL import Image, ImageOps

        with Image.open(BytesIO(blob)) as im:
            im = ImageOps.exif_transpose(im) or im
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                im = im.convert("RGBA")
            elif im.mode != "RGB":
                im = im.convert("RGB")
            buf = BytesIO()
            im.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception:
        return None


def transcode_word_image_for_preview(
    blob: bytes,
    content_type: str = "",
    ext: str = "",
) -> tuple[str | None, bytes | None, str]:
    """Return ``(mime_type, preview_bytes, source_format)`` safe for browsers.

    Native PNG/GIF/WebP/BMP/RGB-JPEG pass through untouched (preserving alpha
    and original compression). CMYK JPEGs, TIFF, EPS, EMF, and WMF are
    converted to PNG for display. Returns ``(None, None, source_format)`` if
    no decoder is available so callers can render a placeholder.
    """
    fmt = _sniff_image_format(blob, content_type=content_type, ext=ext)

    if fmt in _NATIVE_WEB_MIMES:
        return _NATIVE_WEB_MIMES[fmt], blob, fmt

    if fmt == "jpeg":
        try:
            from PIL import Image

            with Image.open(BytesIO(blob)) as im:
                if im.mode in ("CMYK", "YCbCrK"):
                    buf = BytesIO()
                    im.convert("RGB").save(buf, format="JPEG", quality=92)
                    return "image/jpeg", buf.getvalue(), "jpeg"
        except Exception:
            pass
        return "image/jpeg", blob, "jpeg"

    if fmt == "svg":
        return "image/svg+xml", _sanitize_svg(blob), "svg"

    if fmt in ("emf", "wmf"):
        png_bytes = _convert_metafile_to_png(blob, fmt)
        if png_bytes:
            return "image/png", png_bytes, fmt
        return None, None, fmt

    if fmt == "eps":
        png_bytes = _convert_eps_to_png(blob)
        if png_bytes:
            return "image/png", png_bytes, "eps"
        return None, None, "eps"

    # TIFF or unknown format: attempt Pillow transcode
    png_bytes = _pillow_to_png(blob)
    if png_bytes:
        return "image/png", png_bytes, fmt
    return None, None, fmt


def _make_placeholder_svg_data_uri(title: str, subtitle: str = "") -> str:
    """Generate a compact offline SVG data URI placeholder for non-rasterizable items."""
    t_esc = html.escape(title[:48])
    s_esc = html.escape(subtitle[:60])
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="340" height="72" viewBox="0 0 340 72">'
        '<rect x="1" y="1" width="338" height="70" rx="6" fill="#f8fafc" stroke="#94a3b8" stroke-dasharray="4 3"/>'
        f'<text x="16" y="30" font-family="Segoe UI, Arial, sans-serif" font-size="13" font-weight="600" fill="#1e293b">{t_esc}</text>'
        f'<text x="16" y="50" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="#64748b">{s_esc}</text>'
        "</svg>"
    )
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


# ── OOXML Metadata & XML Traversal Helpers ────────────────────────────────────

def compute_drawing_hash(el: etree._Element) -> str:
    """Short deterministic hash of an OOXML drawing/pict/object subtree."""
    raw = etree.tostring(el, encoding="utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def _emu_to_px(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        emu = float(raw)
        if emu > 0:
            return max(1, int(round(emu / EMU_PER_INCH * CSS_DPI)))
    except (ValueError, TypeError):
        pass
    return None


def _css_len_to_px(val: str) -> int | None:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|in|px|cm|mm)?\s*$", val or "", re.IGNORECASE)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "pt").lower()
    if unit == "px":
        px = num
    elif unit == "pt":
        px = num * (96.0 / 72.0)
    elif unit == "in":
        px = num * 96.0
    elif unit == "cm":
        px = num * (96.0 / 2.54)
    elif unit == "mm":
        px = num * (96.0 / 25.4)
    else:
        px = num
    return max(1, int(round(px))) if px > 0 else None


def _extract_drawing_dimensions(el: etree._Element) -> tuple[int | None, int | None]:
    """Extract (width_px, height_px) from wp:extent, a:ext, or VML v:shape/@style."""
    extent = el.find(f".//{{{WP_NS}}}extent")
    if extent is not None:
        w = _emu_to_px(extent.get("cx"))
        h = _emu_to_px(extent.get("cy"))
        if w or h:
            return w, h

    a_ext = el.find(f".//{{{A_NS}}}xfrm/{{{A_NS}}}ext")
    if a_ext is None:
        a_ext = el.find(f".//{{{A_NS}}}ext")
    if a_ext is not None:
        w = _emu_to_px(a_ext.get("cx"))
        h = _emu_to_px(a_ext.get("cy"))
        if w or h:
            return w, h

    shape = el if el.tag == f"{{{V_NS}}}shape" else el.find(f".//{{{V_NS}}}shape")
    if shape is not None:
        style = shape.get("style") or ""
        w_m = re.search(r"(?:^|;)\s*width\s*:\s*([^;]+)", style, re.IGNORECASE)
        h_m = re.search(r"(?:^|;)\s*height\s*:\s*([^;]+)", style, re.IGNORECASE)
        w = _css_len_to_px(w_m.group(1)) if w_m else None
        h = _css_len_to_px(h_m.group(1)) if h_m else None
        if w or h:
            return w, h

    return None, None


def _extract_drawing_alt_title(el: etree._Element) -> tuple[str, str]:
    docpr = el.find(f".//{{{WP_NS}}}docPr")
    if docpr is not None:
        descr = (docpr.get("descr") or "").strip()
        title = (docpr.get("title") or "").strip()
        name = (docpr.get("name") or "").strip()
        return descr or name or "Figure", title
    return "Figure", ""


def _resolve_active_drawing_subtrees(drawing_el: etree._Element) -> list[etree._Element]:
    """Return active subtrees of a w:drawing, preferring mc:Choice over mc:Fallback."""
    subtrees: list[etree._Element] = []
    for child in drawing_el:
        if child.tag == f"{{{MC_NS}}}AlternateContent":
            choice = child.find(f"{{{MC_NS}}}Choice")
            fallback = child.find(f"{{{MC_NS}}}Fallback")
            if choice is not None and (
                choice.find(f".//{{{A_NS}}}blip") is not None
                or choice.find(f".//{{{ASVG_NS}}}svgBlip") is not None
                or choice.find(f".//{{{C_NS}}}chart") is not None
                or choice.find(f".//{{{DGM_NS}}}relIds") is not None
            ):
                subtrees.append(choice)
            elif fallback is not None:
                subtrees.append(fallback)
        else:
            subtrees.append(child)
    return subtrees or [drawing_el]


def _extract_rid_from_element(el: etree._Element) -> str | None:
    """Find the primary relationship ID inside a drawing, pict, or object element."""
    for subtree in _resolve_active_drawing_subtrees(el) if el.tag == qn("w:drawing") else [el]:
        svg_blip = subtree.find(f".//{{{ASVG_NS}}}svgBlip")
        if svg_blip is not None:
            rid = svg_blip.get(qn("r:embed")) or svg_blip.get(qn("r:link"))
            if rid:
                return rid
        blip = subtree.find(f".//{{{A_NS}}}blip")
        if blip is not None:
            rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
            if rid:
                return rid
    imagedata = el.find(f".//{{{V_NS}}}imagedata")
    if imagedata is not None:
        rid = imagedata.get(qn("r:id")) or imagedata.get(f"{{{O_NS}}}relid") or imagedata.get(qn("r:pict"))
        if rid:
            return rid
    return None


def _build_img_span_html(
    *,
    src: str,
    drawing_id: str,
    drawing_hash: str,
    embed_rid: str = "",
    display: str = "block",
    width_px: int | None = None,
    height_px: int | None = None,
    alt: str = "Figure",
    title: str = "",
    source_format: str = "",
    extra_attrs: dict[str, str] | None = None,
) -> str:
    attrs = [
        f'src="{html.escape(src, quote=True)}"',
        f'alt="{html.escape(alt or "Figure", quote=True)}"',
        f'data-drawing-id="{html.escape(drawing_id, quote=True)}"',
        f'data-drawing-hash="{html.escape(drawing_hash, quote=True)}"',
        f'data-display="{html.escape(display, quote=True)}"',
    ]
    if embed_rid:
        attrs.append(f'data-embed="{html.escape(embed_rid, quote=True)}"')
    if source_format:
        attrs.append(f'data-source-format="{html.escape(source_format, quote=True)}"')
    if title:
        attrs.append(f'title="{html.escape(title, quote=True)}"')
    if width_px:
        attrs.append(f'width="{width_px}"')
    if height_px:
        attrs.append(f'height="{height_px}"')
    if extra_attrs:
        for k, v in extra_attrs.items():
            if v:
                attrs.append(f'{k}="{html.escape(v, quote=True)}"')

    style = (
        "max-width:100%;height:auto;border-radius:4px;display:block;margin:10px auto;"
        if display == "block"
        else "max-width:100%;height:auto;vertical-align:middle;display:inline-block;margin:0 3px;"
    )
    attrs.append(f'style="{style}"')

    span_attrs = f'class="docx-figure-img" data-drawing-id="{html.escape(drawing_id, quote=True)}" data-drawing-hash="{html.escape(drawing_hash, quote=True)}"'
    if embed_rid:
        span_attrs += f' data-embed="{html.escape(embed_rid, quote=True)}"'
    return f'<span {span_attrs}><img {" ".join(attrs)} /></span>'


def _render_rel_image_html(
    *,
    part,
    rid: str,
    is_link_only: bool,
    drawing_id: str,
    drawing_hash: str,
    display: str,
    width_px: int | None,
    height_px: int | None,
    alt: str,
    title: str,
    extra_attrs: dict[str, str] | None = None,
) -> str:
    if not part or rid not in part.rels:
        placeholder = _make_placeholder_svg_data_uri("Missing Image Relationship", f"rId={rid}")
        return _build_img_span_html(
            src=placeholder,
            drawing_id=drawing_id,
            drawing_hash=drawing_hash,
            embed_rid=rid,
            display=display,
            width_px=width_px,
            height_px=height_px,
            alt=alt,
            title=title,
            extra_attrs=extra_attrs,
        )

    rel = part.rels[rid]
    if getattr(rel, "is_external", False) or is_link_only:
        target_ref = str(getattr(rel, "target_ref", "") or "")
        if target_ref.lower().startswith(("http://", "https://")):
            return _build_img_span_html(
                src=target_ref,
                drawing_id=drawing_id,
                drawing_hash=drawing_hash,
                embed_rid=rid,
                display=display,
                width_px=width_px,
                height_px=height_px,
                alt=alt,
                title=title,
                extra_attrs={**(extra_attrs or {}), "data-link-target": target_ref},
            )
        fname = os.path.basename(target_ref) or rid
        placeholder = _make_placeholder_svg_data_uri(
            f"Linked Word Image ({fname})",
            "External link preserved in DOCX on save",
        )
        return _build_img_span_html(
            src=placeholder,
            drawing_id=drawing_id,
            drawing_hash=drawing_hash,
            embed_rid=rid,
            display=display,
            width_px=width_px or 340,
            height_px=height_px or 72,
            alt=f"Linked image: {fname}",
            title=target_ref,
            source_format="linked",
            extra_attrs={**(extra_attrs or {}), "data-link-target": target_ref},
        )

    target_part = rel.target_part
    blob = target_part.blob
    partname = str(getattr(target_part, "partname", "") or "")
    ext = Path(partname).suffix
    content_type = str(getattr(target_part, "content_type", "") or "")

    mime, preview_bytes, src_fmt = transcode_word_image_for_preview(
        blob, content_type=content_type, ext=ext
    )
    if mime and preview_bytes:
        b64 = base64.b64encode(preview_bytes).decode("ascii")
        src = f"data:{mime};base64,{b64}"
    else:
        src = _make_placeholder_svg_data_uri(
            f"Word Image ({src_fmt.upper()})",
            "Original binary preserved in DOCX on save",
        )
        width_px = width_px or 340
        height_px = height_px or 72

    return _build_img_span_html(
        src=src,
        drawing_id=drawing_id,
        drawing_hash=drawing_hash,
        embed_rid=rid,
        display=display,
        width_px=width_px,
        height_px=height_px,
        alt=alt,
        title=title,
        source_format=src_fmt,
        extra_attrs=extra_attrs,
    )


def drawing_element_to_html(
    el: etree._Element,
    para,
    *,
    drawing_id: str,
    display: str = "block",
) -> str:
    """Convert a ``w:drawing``, ``w:pict``, or ``w:object`` element to editor HTML."""
    part = getattr(para, "part", None)
    drawing_hash = compute_drawing_hash(el)
    width_px, height_px = _extract_drawing_dimensions(el)
    alt, title = _extract_drawing_alt_title(el)
    tag_local = etree.QName(el.tag).localname

    # 1. Standard DrawingML (w:drawing)
    if tag_local == "drawing":
        is_anchor = el.find(f".//{{{WP_NS}}}anchor") is not None
        eff_display = "block" if is_anchor else display
        subtrees = _resolve_active_drawing_subtrees(el)
        rendered: list[str] = []

        for subtree in subtrees:
            # Modern Word stores vector SVG in asvg:svgBlip + raster PNG on a:blip
            svg_blip = subtree.find(f".//{{{ASVG_NS}}}svgBlip")
            blip = subtree.find(f".//{{{A_NS}}}blip")

            chosen_rid = None
            is_link_only = False
            if svg_blip is not None:
                chosen_rid = svg_blip.get(qn("r:embed"))
            if not chosen_rid and blip is not None:
                chosen_rid = blip.get(qn("r:embed"))
                if not chosen_rid:
                    chosen_rid = blip.get(qn("r:link"))
                    is_link_only = bool(chosen_rid)

            if chosen_rid:
                rendered.append(
                    _render_rel_image_html(
                        part=part,
                        rid=chosen_rid,
                        is_link_only=is_link_only,
                        drawing_id=drawing_id,
                        drawing_hash=drawing_hash,
                        display=eff_display,
                        width_px=width_px,
                        height_px=height_px,
                        alt=alt,
                        title=title,
                    )
                )
                continue

            # Chart or SmartArt without a:blip
            has_chart = subtree.find(f".//{{{C_NS}}}chart") is not None
            has_dgm = subtree.find(f".//{{{DGM_NS}}}relIds") is not None
            if has_chart or has_dgm:
                kind = "Word Chart" if has_chart else "Word SmartArt"
                placeholder = _make_placeholder_svg_data_uri(
                    kind, "Original diagram preserved in DOCX on save"
                )
                rendered.append(
                    _build_img_span_html(
                        src=placeholder,
                        drawing_id=drawing_id,
                        drawing_hash=drawing_hash,
                        display=eff_display,
                        width_px=width_px or 340,
                        height_px=height_px or 72,
                        alt=kind,
                        source_format=kind.lower().replace(" ", "_"),
                    )
                )

        if rendered:
            return "".join(rendered)

    # 2. Legacy VML (w:pict) or Embedded OLE Object (w:object)
    if tag_local in ("pict", "object"):
        ole_el = el.find(f".//{{{O_NS}}}OLEObject") if tag_local == "object" else None
        prog_id = (ole_el.get("ProgID") or "") if ole_el is not None else ""
        extra = {"data-ole": prog_id} if prog_id else None

        imagedata = el.find(f".//{{{V_NS}}}imagedata")
        if imagedata is not None:
            rid = (
                imagedata.get(qn("r:id"))
                or imagedata.get(f"{{{O_NS}}}relid")
                or imagedata.get(qn("r:pict"))
            )
            if rid:
                return _render_rel_image_html(
                    part=part,
                    rid=rid,
                    is_link_only=False,
                    drawing_id=drawing_id,
                    drawing_hash=drawing_hash,
                    display=display,
                    width_px=width_px,
                    height_px=height_px,
                    alt=prog_id or alt,
                    title=title,
                    extra_attrs=extra,
                )

        if ole_el is not None:
            placeholder = _make_placeholder_svg_data_uri(
                f"Embedded Object ({prog_id or 'OLE'})",
                "Original embedded object preserved in DOCX on save",
            )
            return _build_img_span_html(
                src=placeholder,
                drawing_id=drawing_id,
                drawing_hash=drawing_hash,
                display=display,
                width_px=width_px or 340,
                height_px=height_px or 72,
                alt=prog_id or "Embedded OLE Object",
                source_format="ole",
                extra_attrs=extra,
            )

    return ""


def iter_paragraph_drawing_elements(p_elem: etree._Element) -> list[etree._Element]:
    """Collect all w:drawing / w:pict / w:object elements inside a w:p in document order."""
    found: list[etree._Element] = []
    target_tags = {qn("w:drawing"), qn("w:pict"), qn("w:object")}

    def _walk(node: etree._Element) -> None:
        for child in node:
            if child.tag in target_tags:
                found.append(child)
            else:
                _walk(child)

    _walk(p_elem)
    return found


def paragraph_has_surrounding_text(p_elem: etree._Element) -> bool:
    """Return True when a paragraph has visible text alongside its drawings."""
    for t_el in p_elem.iter(qn("w:t")):
        if t_el.text and t_el.text.strip():
            return True
    for dt_el in p_elem.iter(qn("w:delText")):
        if dt_el.text and dt_el.text.strip():
            return True
    return False


# ── Save-Time Snapshot, Restore & New Image Embedding ─────────────────────────

def snapshot_paragraph_drawings(p_elem: etree._Element) -> dict[str, Any]:
    """Snapshot all drawings inside ``p_elem`` before run-clearing on save."""
    by_id: dict[str, etree._Element] = {}
    by_hash: dict[str, etree._Element] = {}
    by_rid: dict[str, etree._Element] = {}
    ordered: list[etree._Element] = []
    # Run formatting around each drawing (w:rPr of its run: position, size, char style)
    rpr_by_key: dict[str, etree._Element] = {}

    for idx, el in enumerate(iter_paragraph_drawing_elements(p_elem)):
        cloned = copy.deepcopy(el)
        drw_id = f"p_drw_{idx}"
        drw_hash = compute_drawing_hash(el)
        rid = _extract_rid_from_element(el)
        by_id[drw_id] = cloned
        by_hash.setdefault(drw_hash, cloned)
        if rid:
            by_rid.setdefault(rid, cloned)
        ordered.append(cloned)
        parent = el.getparent()
        if parent is not None and parent.tag == qn("w:r"):
            rpr = parent.find(qn("w:rPr"))
            if rpr is not None:
                rpr_clone = copy.deepcopy(rpr)
                rpr_by_key.setdefault(drw_id, rpr_clone)
                rpr_by_key.setdefault("h:" + drw_hash, rpr_clone)
                if rid:
                    rpr_by_key.setdefault("r:" + rid, rpr_clone)

    return {"by_id": by_id, "by_hash": by_hash, "by_rid": by_rid, "ordered": ordered, "rpr": rpr_by_key}


def snapshot_document_drawings(doc) -> dict[str, Any]:
    """Build a document-wide index of drawings so moved images can still restore."""
    by_hash: dict[str, etree._Element] = {}
    by_rid: dict[str, etree._Element] = {}
    body = getattr(getattr(doc, "element", None), "body", None)
    if body is not None:
        for p_elem in body.iter(qn("w:p")):
            for el in iter_paragraph_drawing_elements(p_elem):
                cloned = copy.deepcopy(el)
                by_hash.setdefault(compute_drawing_hash(el), cloned)
                rid = _extract_rid_from_element(el)
                if rid:
                    by_rid.setdefault(rid, cloned)
    return {"by_hash": by_hash, "by_rid": by_rid}


def _update_drawing_dimensions_if_resized(
    drawing_el: etree._Element,
    width_px: float | None,
    height_px: float | None,
) -> None:
    """Update OOXML dimensions only when the user actually resized the image."""
    if not width_px and not height_px:
        return

    orig_w, orig_h = _extract_drawing_dimensions(drawing_el)
    w_changed = bool(width_px and (orig_w is None or abs(width_px - orig_w) > 2))
    h_changed = bool(height_px and (orig_h is None or abs(height_px - orig_h) > 2))
    if not w_changed and not h_changed:
        return

    tag_local = etree.QName(drawing_el.tag).localname
    if tag_local == "drawing":
        new_cx = int(round((width_px or orig_w or 384) / CSS_DPI * EMU_PER_INCH))
        if height_px and h_changed:
            new_cy = int(round(height_px / CSS_DPI * EMU_PER_INCH))
        elif orig_w and orig_h and width_px:
            new_cy = int(round(new_cx * (orig_h / orig_w)))
        else:
            new_cy = int(round((orig_h or 200) / CSS_DPI * EMU_PER_INCH))

        for extent in drawing_el.findall(f".//{{{WP_NS}}}extent"):
            extent.set("cx", str(new_cx))
            extent.set("cy", str(new_cy))
        for ext in drawing_el.findall(f".//{{{A_NS}}}xfrm/{{{A_NS}}}ext"):
            ext.set("cx", str(new_cx))
            ext.set("cy", str(new_cy))
    elif tag_local in ("pict", "object"):
        shape = drawing_el.find(f".//{{{V_NS}}}shape")
        if shape is not None:
            style = shape.get("style") or ""
            if width_px:
                w_pt = round(width_px * 72.0 / CSS_DPI, 1)
                if re.search(r"width\s*:", style, re.IGNORECASE):
                    style = re.sub(r"(width\s*:\s*)[^;]+", rf"\1{w_pt}pt", style, flags=re.IGNORECASE)
                else:
                    style = f"{style};width:{w_pt}pt".lstrip(";")
            if height_px:
                h_pt = round(height_px * 72.0 / CSS_DPI, 1)
                if re.search(r"height\s*:", style, re.IGNORECASE):
                    style = re.sub(r"(height\s*:\s*)[^;]+", rf"\1{h_pt}pt", style, flags=re.IGNORECASE)
                else:
                    style = f"{style};height:{h_pt}pt".lstrip(";")
            shape.set("style", style)


def _rasterize_svg_to_png(svg_bytes: bytes) -> bytes | None:
    """Rasterize newly pasted SVG bytes to PNG so python-docx can embed it."""
    im_bin = shutil.which("magick") or shutil.which("convert")
    if im_bin:
        with tempfile.TemporaryDirectory(prefix="wsvg_") as tmpdir:
            in_svg = Path(tmpdir) / "in.svg"
            out_png = Path(tmpdir) / "out.png"
            in_svg.write_bytes(svg_bytes)
            try:
                subprocess.run([im_bin, "-background", "none", str(in_svg), str(out_png)], capture_output=True, timeout=20, check=True)
                if out_png.exists() and out_png.stat().st_size > 0:
                    return out_png.read_bytes()
            except Exception:
                pass

    lo_bin = shutil.which("libreoffice") or shutil.which("soffice")
    if lo_bin:
        with tempfile.TemporaryDirectory(prefix="wsvg_") as tmpdir:
            in_svg = Path(tmpdir) / "in.svg"
            out_png = Path(tmpdir) / "in.png"
            in_svg.write_bytes(svg_bytes)
            try:
                subprocess.run([lo_bin, "--headless", "--convert-to", "png", "--outdir", tmpdir, str(in_svg)], capture_output=True, timeout=20, check=True)
                if out_png.exists() and out_png.stat().st_size > 0:
                    return out_png.read_bytes()
            except Exception:
                pass

    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=svg_bytes, filetype="svg")
        pix = doc[0].get_pixmap(dpi=150, alpha=True)
        return pix.tobytes("png")
    except Exception:
        return None


def decode_image_data_uri(src: str) -> tuple[bytes | None, str | None]:
    """Decode a base64 ``data:image/...`` URI into ``(bytes, extension)``.

    Rasterizes ``image/svg+xml`` to PNG when a rasterizer is available so
    newly pasted SVGs can be embedded via ``python-docx`` ``add_picture()``.
    """
    if not src:
        return None, None
    m = _DATA_URI_RE.match(src.strip())
    if not m:
        return None, None
    fmt = m.group(1).lower()
    payload = re.sub(r"\s+", "", m.group(2))
    try:
        blob = base64.b64decode(payload, validate=False)
    except Exception:
        return None, None
    if not blob:
        return None, None

    if fmt == "svg+xml":
        png_blob = _rasterize_svg_to_png(blob)
        if png_blob:
            return png_blob, "png"
        return None, None

    ext = _SUPPORTED_RASTER_FMTS.get(fmt)
    if ext is None:
        return None, None
    return blob, ext


def _parse_px_attr(val: str | None) -> float | None:
    if not val:
        return None
    try:
        n = float(str(val).replace("px", "").strip())
        return n if n > 0 else None
    except (ValueError, TypeError):
        return None


def _compute_new_picture_width(image_bytes: bytes, width_px: float | None):
    if width_px:
        return Emu(int(round(width_px / CSS_DPI * EMU_PER_INCH)))
    try:
        from PIL import Image

        with Image.open(BytesIO(image_bytes)) as im:
            inches = min(MAX_NEW_IMAGE_INCHES, max(0.25, im.width / CSS_DPI))
            return Inches(inches)
    except Exception:
        return Inches(4)


def append_image_to_xml_parent(
    parent_xml: etree._Element,
    para: Paragraph,
    img_el: etree._Element,
    para_drawings: dict[str, Any] | None = None,
    doc_drawings: dict[str, Any] | None = None,
) -> bool:
    """Restore an existing OOXML drawing or embed a newly pasted ``<img>`` in-place."""
    drw_id = (img_el.get("data-drawing-id") or "").strip()
    drw_hash = (img_el.get("data-drawing-hash") or "").strip()
    embed_rid = (img_el.get("data-embed") or "").strip()
    width_px = _parse_px_attr(img_el.get("width"))
    height_px = _parse_px_attr(img_el.get("height"))

    # 1. Match existing OOXML drawing from this paragraph or moved from elsewhere in doc
    matched_el = None
    if para_drawings:
        if drw_id and drw_id in para_drawings["by_id"]:
            matched_el = copy.deepcopy(para_drawings["by_id"][drw_id])
        elif drw_hash and drw_hash in para_drawings["by_hash"]:
            matched_el = copy.deepcopy(para_drawings["by_hash"][drw_hash])
        elif embed_rid and embed_rid in para_drawings["by_rid"]:
            matched_el = copy.deepcopy(para_drawings["by_rid"][embed_rid])

    if matched_el is None and doc_drawings:
        if drw_hash and drw_hash in doc_drawings["by_hash"]:
            matched_el = copy.deepcopy(doc_drawings["by_hash"][drw_hash])
        elif embed_rid and embed_rid in doc_drawings["by_rid"]:
            matched_el = copy.deepcopy(doc_drawings["by_rid"][embed_rid])

    if matched_el is not None:
        _update_drawing_dimensions_if_resized(matched_el, width_px, height_px)
        r = OxmlElement("w:r")
        # Keep the original run formatting around the picture (raised/lowered position,
        # character style, size) instead of a bare run
        rpr_map = (para_drawings or {}).get("rpr") or {}
        rpr = (rpr_map.get(drw_id) if drw_id else None) or rpr_map.get("h:" + drw_hash) or             (rpr_map.get("r:" + embed_rid) if embed_rid else None)
        if rpr is not None:
            r.append(copy.deepcopy(rpr))
        r.append(matched_el)
        parent_xml.append(r)
        return True

    # 2. Newly pasted / inserted image: embed from data: URI in-place
    src = img_el.get("src", "")
    image_bytes, _ext = decode_image_data_uri(src)
    if image_bytes is None:
        return False

    width_arg = _compute_new_picture_width(image_bytes, width_px)
    r = OxmlElement("w:r")
    parent_xml.append(r)
    run = Run(r, para)
    run.add_picture(BytesIO(image_bytes), width=width_arg)
    return True


def _nearest_preceding_bookmarked(el) -> etree._Element | None:
    """Return the nearest bookmarked block-level ancestor or preceding sibling."""
    def _has_bm(node) -> bool:
        return bool(node.get("data-bookmark")) if hasattr(node, "get") else False

    current = el
    while current is not None:
        prev = current.getprevious()
        while prev is not None:
            if _has_bm(prev):
                return prev
            descendants = prev.xpath(".//*[@data-bookmark]")
            if descendants:
                return descendants[-1]
            prev = prev.getprevious()
        parent = current.getparent()
        if parent is None:
            return None
        if _has_bm(parent):
            return parent
        current = parent
    return None


def insert_unanchored_new_images(
    root: etree._Element,
    doc,
    para_index: dict[str, Paragraph] | None = None,
    find_note_fn=None,
) -> int:
    """Fallback pass for top-level ``<img>`` elements outside any bookmarked block."""
    all_imgs = root.xpath(".//img[@src]")
    if not all_imgs:
        return 0

    inserted = 0
    cursor_for_bm: dict[str, Paragraph] = {}
    para_index = para_index or {}

    for img_el in all_imgs:
        # Skip images inside any bookmarked block (already handled in-place)
        # or inside table cells (handled by table cell patching)
        if img_el.xpath("ancestor::*[@data-bookmark][1]") or img_el.xpath("ancestor::table[1]"):
            continue
        # Also skip existing Word images that were matched via data-drawing-id
        if img_el.get("data-drawing-id"):
            continue

        image_bytes, _ext = decode_image_data_uri(img_el.get("src", ""))
        if image_bytes is None:
            continue

        anchor_el = _nearest_preceding_bookmarked(img_el)
        anchor_key = ""
        target_para = None
        if anchor_el is not None:
            bm = anchor_el.get("data-bookmark") or ""
            anchor_key = bm
            if bm:
                target_para = cursor_for_bm.get(bm)
                if target_para is None:
                    target_para = para_index.get(bm)
                    if target_para is None and find_note_fn is not None:
                        target_para = find_note_fn(doc, bm)

        if target_para is None:
            anchor_key = "__doc_end__"
            paragraphs = list(doc.paragraphs)
            if not paragraphs:
                continue
            target_para = cursor_for_bm.get(anchor_key) or paragraphs[-1]

        try:
            new_p_xml = OxmlElement("w:p")
            target_para._element.addnext(new_p_xml)
            new_para = Paragraph(new_p_xml, target_para._parent)

            width_px = _parse_px_attr(img_el.get("width"))
            width_arg = _compute_new_picture_width(image_bytes, width_px)
            run = new_para.add_run()
            run.add_picture(BytesIO(image_bytes), width=width_arg)

            pPr = new_p_xml.find(qn("w:pPr"))
            if pPr is None:
                pPr = OxmlElement("w:pPr")
                new_p_xml.insert(0, pPr)
            for existing in pPr.findall(qn("w:jc")):
                pPr.remove(existing)
            jc = OxmlElement("w:jc")
            jc.set(qn("w:val"), "center")
            pPr.append(jc)

            if anchor_key:
                cursor_for_bm[anchor_key] = new_para
            inserted += 1
        except Exception as exc:
            logger.warning("Failed to embed unanchored pasted image: %s", exc, exc_info=True)

    return inserted


def renumber_drawing_ids(doc) -> None:
    """Rewrite every ``pic:cNvPr/@id`` and ``wp:docPr/@id`` sequentially to avoid Word collisions."""
    roots = [doc.element.body]
    try:
        for section in doc.sections:
            for hf in (
                section.header,
                section.footer,
                section.even_page_header,
                section.even_page_footer,
                section.first_page_header,
                section.first_page_footer,
            ):
                if hf is not None and getattr(hf, "_element", None) is not None:
                    roots.append(hf._element)
    except Exception:
        pass

    pic_counter = 1
    dp_counter = 1
    for root in roots:
        for pic_cnvpr in root.iter(f"{{{PIC_NS}}}cNvPr"):
            pic_cnvpr.set("id", str(pic_counter))
            pic_counter += 1
        for docpr in root.iter(f"{{{WP_NS}}}docPr"):
            docpr.set("id", str(dp_counter))
            dp_counter += 1
