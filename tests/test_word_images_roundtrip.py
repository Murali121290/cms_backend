"""Round-trip tests for Word images (all containers & formats) through DOCX <-> XHTML <-> DOCX."""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import lxml.html
from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Inches
from PIL import Image

from app.processing.docx_to_xhtml_runs import DocxToXhtmlRunsEngine
from app.processing.word_image_utils import (
    ASVG_NS,
    A_NS,
    MC_NS,
    O_NS,
    PIC_NS,
    R_NS,
    V_NS,
    WP_NS,
    W_NS,
    transcode_word_image_for_preview,
)
from app.processing.xhtml_to_docx import XhtmlToDocxEngine
from app.processing.xhtml_to_docx_delta import XhtmlToDocxDeltaEngine


def _make_png_bytes(color=(37, 99, 235, 180), size=(80, 40), mode="RGBA") -> bytes:
    im = Image.new(mode, size, color)
    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpeg_bytes(color=(220, 38, 38), size=(60, 40), mode="RGB") -> bytes:
    im = Image.new(mode, size, color)
    buf = BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


def _make_tiff_bytes(color=(16, 185, 129), size=(50, 30)) -> bytes:
    im = Image.new("RGB", size, color)
    buf = BytesIO()
    im.save(buf, format="TIFF")
    return buf.getvalue()


def _data_uri_png() -> str:
    return "data:image/png;base64," + base64.b64encode(_make_png_bytes()).decode("ascii")


class TestPreviewTranscoding:
    def test_png_preserves_alpha_without_reencoding(self):
        raw = _make_png_bytes(color=(10, 20, 30, 128), mode="RGBA")
        mime, out, src_fmt = transcode_word_image_for_preview(raw, "image/png", ".png")
        assert mime == "image/png"
        assert src_fmt == "png"
        assert out == raw

    def test_rgb_jpeg_passes_through_unmodified(self):
        raw = _make_jpeg_bytes(mode="RGB")
        mime, out, src_fmt = transcode_word_image_for_preview(raw, "image/jpeg", ".jpg")
        assert mime == "image/jpeg"
        assert src_fmt == "jpeg"
        assert out == raw

    def test_cmyk_jpeg_converts_to_rgb_jpeg(self):
        raw = _make_jpeg_bytes(color=(0, 100, 100, 0), mode="CMYK")
        mime, out, src_fmt = transcode_word_image_for_preview(raw, "image/jpeg", ".jpg")
        assert mime == "image/jpeg"
        assert src_fmt == "jpeg"
        assert out is not None
        with Image.open(BytesIO(out)) as im:
            assert im.mode == "RGB"

    def test_tiff_transcodes_to_png(self):
        raw = _make_tiff_bytes()
        mime, out, src_fmt = transcode_word_image_for_preview(raw, "image/tiff", ".tif")
        assert mime == "image/png"
        assert src_fmt == "tiff"
        assert out is not None and out.startswith(b"\x89PNG")

    def test_svg_is_sanitized(self):
        raw = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>evil()</script><rect width="10" height="10"/></svg>'
        mime, out, src_fmt = transcode_word_image_for_preview(raw, "image/svg+xml", ".svg")
        assert mime == "image/svg+xml"
        assert src_fmt == "svg"
        decoded = out.decode("utf-8")
        assert "<script" not in decoded
        assert "onload=" not in decoded
        assert "<rect" in decoded

    def test_emf_uses_metafile_converter_or_graceful_none(self):
        fake_emf = b"\x01\x00\x00\x00" + b"\x00" * 36 + b" EMF" + b"\x00" * 20
        fake_png = _make_png_bytes()
        with patch("app.processing.word_image_utils._convert_metafile_to_png", return_value=fake_png):
            mime, out, src_fmt = transcode_word_image_for_preview(fake_emf, "image/x-emf", ".emf")
            assert mime == "image/png"
            assert src_fmt == "emf"
            assert out == fake_png

        with patch("app.processing.word_image_utils._convert_metafile_to_png", return_value=None):
            mime, out, src_fmt = transcode_word_image_for_preview(fake_emf, "image/x-emf", ".emf")
            assert mime is None and out is None and src_fmt == "emf"


class TestDeltaImageRoundTrip:
    def test_existing_body_inline_table_and_vml_images_survive_delta_save(self, tmp_path):
        doc = Document()

        # 1. Body standalone picture (with alt text & custom width)
        p1 = doc.add_paragraph()
        p1.add_run().add_picture(BytesIO(_make_png_bytes((255, 0, 0, 200), (160, 80))), width=Inches(2))
        docpr = p1._element.find(f".//{{{WP_NS}}}docPr")
        docpr.set("descr", "Red Alpha Banner")

        # 2. Inline image alongside text
        p2 = doc.add_paragraph("Before ")
        p2.add_run().add_picture(BytesIO(_make_jpeg_bytes()), width=Inches(0.5))
        p2.add_run(" After")

        # 3. Table cell image
        tbl = doc.add_table(rows=1, cols=1)
        cell_p = tbl.rows[0].cells[0].paragraphs[0]
        cell_p.add_run().add_picture(BytesIO(_make_png_bytes((0, 128, 0, 255), (100, 60))), width=Inches(1.5))

        # 4. Legacy VML w:pict referencing an existing media relationship
        rid_vml = p1._element.find(f".//{{{A_NS}}}blip").get(qn("r:embed"))
        p4 = doc.add_paragraph()
        pict_xml = parse_xml(
            f'<w:pict xmlns:w="{W_NS}" xmlns:v="{V_NS}" xmlns:r="{R_NS}">'
            f'  <v:shape style="width:150pt;height:75pt">'
            f'    <v:imagedata r:id="{rid_vml}"/>'
            f'  </v:shape>'
            f'</w:pict>'
        )
        p4.add_run()._element.append(pict_xml)

        # 5. Embedded OLE w:object referencing same preview rel
        p5 = doc.add_paragraph()
        obj_xml = parse_xml(
            f'<w:object xmlns:w="{W_NS}" xmlns:v="{V_NS}" xmlns:o="{O_NS}" xmlns:r="{R_NS}">'
            f'  <v:shape style="width:180pt;height:90pt">'
            f'    <v:imagedata r:id="{rid_vml}"/>'
            f'  </v:shape>'
            f'  <o:OLEObject Type="Embed" ProgID="Excel.Sheet.12" r:id="{rid_vml}"/>'
            f'</w:object>'
        )
        p5.add_run()._element.append(obj_xml)

        # 6. External r:link image (file://)
        ext_rid = doc.part.relate_to(
            "file:///C:/missing/external_diagram.tif",
            "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
            is_external=True,
        )
        p6 = doc.add_paragraph()
        link_drawing = parse_xml(
            f'<w:drawing xmlns:w="{W_NS}" xmlns:wp="{WP_NS}" xmlns:a="{A_NS}" xmlns:pic="{PIC_NS}" xmlns:r="{R_NS}">'
            f'  <wp:inline><wp:extent cx="914400" cy="457200"/><wp:docPr id="99" name="Linked"/>'
            f'    <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'      <pic:pic><pic:nvPicPr><pic:cNvPr id="99" name="Linked"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'        <pic:blipFill><a:blip r:link="{ext_rid}"/></pic:blipFill>'
            f'        <pic:spPr><a:xfrm><a:ext cx="914400" cy="457200"/></a:xfrm></pic:spPr>'
            f'      </pic:pic>'
            f'    </a:graphicData></a:graphic>'
            f'  </wp:inline>'
            f'</w:drawing>'
        )
        p6.add_run()._element.append(link_drawing)

        # 7. mc:AlternateContent (Choice + Fallback) should render ONCE, not twice
        p7 = doc.add_paragraph()
        alt_drawing = parse_xml(
            f'<w:drawing xmlns:w="{W_NS}" xmlns:mc="{MC_NS}" xmlns:wp="{WP_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">'
            f'  <mc:AlternateContent>'
            f'    <mc:Choice Requires="a14"><wp:inline><wp:extent cx="914400" cy="457200"/><wp:docPr id="50" name="AltChoice"/><a:blip r:embed="{rid_vml}"/></wp:inline></mc:Choice>'
            f'    <mc:Fallback><wp:inline><wp:extent cx="914400" cy="457200"/><wp:docPr id="51" name="AltFallback"/><a:blip r:embed="{rid_vml}"/></wp:inline></mc:Fallback>'
            f'  </mc:AlternateContent>'
            f'</w:drawing>'
        )
        p7.add_run()._element.append(alt_drawing)

        docx_path = tmp_path / "all_images.docx"
        doc.save(docx_path)

        # Export DOCX -> XHTML
        xhtml = DocxToXhtmlRunsEngine().convert(str(docx_path))
        root = lxml.html.fromstring(xhtml)
        imgs = root.xpath(".//img")

        # Exactly 7 images (mc:AlternateContent did not duplicate!)
        assert len(imgs) == 7
        assert imgs[0].get("alt") == "Red Alpha Banner"
        assert imgs[0].get("data-display") == "block"
        assert imgs[1].get("data-display") == "inline"
        assert imgs[4].get("data-ole") == "Excel.Sheet.12"
        assert imgs[5].get("data-link-target") == "file:///C:/missing/external_diagram.tif"

        # Simulate editing text in p2 ("After" -> "Updated"), resizing p1 width -> 288px (3 inches),
        # and pasting a new image into the table cell paragraph
        p2_html = root.xpath("//p")[1]
        for sp in p2_html.xpath(".//span[@data-run]"):
            if sp.text and "After" in sp.text:
                sp.text = " Updated"
        imgs[0].set("width", "288")

        tbl_p_html = root.xpath("//table//td//p")[0]
        new_img = lxml.html.fromstring(f'<img src="{_data_uri_png()}" width="144" alt="Pasted Cell Img"/>')
        tbl_p_html.append(new_img)

        saved_html_path = tmp_path / "edited.html"
        saved_html_path.write_text(lxml.html.tostring(root, encoding="utf-8").decode("utf-8"), encoding="utf-8")

        XhtmlToDocxDeltaEngine().convert(str(saved_html_path), str(docx_path), username="Tester")

        out_doc = Document(docx_path)
        # 1. Body image resized to 3 inches = 2743200 EMU
        p1_extent = out_doc.paragraphs[0]._element.find(f".//{{{WP_NS}}}extent")
        assert int(p1_extent.get("cx")) == 2743200

        # 2. Inline image + edited text both survived in p2
        assert "Updated" in out_doc.paragraphs[1].text
        assert out_doc.paragraphs[1]._element.find(f".//{{{W_NS}}}drawing") is not None

        # 3. Table cell kept original image AND gained newly pasted image (2 drawings!)
        cell_drawings = out_doc.tables[0].rows[0].cells[0].paragraphs[0]._element.findall(f".//{{{W_NS}}}drawing")
        assert len(cell_drawings) == 2

        # 4. VML w:pict, OLE w:object, external r:link, and mc:AlternateContent survived verbatim
        assert out_doc.paragraphs[2]._element.find(f".//{{{W_NS}}}pict") is not None
        ole_out = out_doc.paragraphs[3]._element.find(f".//{{{O_NS}}}OLEObject")
        assert ole_out is not None and ole_out.get("ProgID") == "Excel.Sheet.12"
        ext_blip = out_doc.paragraphs[4]._element.find(f".//{{{A_NS}}}blip")
        assert ext_blip is not None and ext_blip.get(qn("r:link")) == ext_rid
        assert out_doc.paragraphs[5]._element.find(f".//{{{MC_NS}}}AlternateContent") is not None

        # 5. All wp:docPr and pic:cNvPr IDs are strictly unique
        dp_ids = [el.get("id") for el in out_doc.element.body.iter(f"{{{WP_NS}}}docPr")]
        pic_ids = [el.get("id") for el in out_doc.element.body.iter(f"{{{PIC_NS}}}cNvPr")]
        assert len(dp_ids) == len(set(dp_ids))
        assert len(pic_ids) == len(set(pic_ids))

    def test_deleting_image_in_editor_removes_drawing_from_docx(self, tmp_path):
        doc = Document()
        p = doc.add_paragraph("Keep text ")
        p.add_run().add_picture(BytesIO(_make_png_bytes()), width=Inches(1))
        docx_path = tmp_path / "delete_img.docx"
        doc.save(docx_path)

        xhtml = DocxToXhtmlRunsEngine().convert(str(docx_path))
        root = lxml.html.fromstring(xhtml)
        for img in root.xpath(".//img"):
            parent = img.getparent()
            if parent is not None and "docx-figure-img" in (parent.get("class") or ""):
                parent.getparent().remove(parent)
            else:
                img.getparent().remove(img)

        html_path = tmp_path / "deleted.html"
        html_path.write_text(lxml.html.tostring(root, encoding="utf-8").decode("utf-8"), encoding="utf-8")

        XhtmlToDocxDeltaEngine().convert(str(html_path), str(docx_path), username="Tester")

        out_doc = Document(docx_path)
        assert "Keep text" in out_doc.paragraphs[0].text
        assert out_doc.paragraphs[0]._element.find(f".//{{{W_NS}}}drawing") is None


class TestStandardXhtmlEngineImages:
    def test_standard_save_preserves_existing_edits_text_and_embeds_new_images(self, tmp_path):
        doc = Document()
        p1 = doc.add_paragraph("Caption before ")
        p1.add_run().add_picture(BytesIO(_make_jpeg_bytes()), width=Inches(1.5))

        tbl = doc.add_table(rows=1, cols=1)
        tbl.rows[0].cells[0].paragraphs[0].add_run().add_picture(BytesIO(_make_png_bytes()), width=Inches(1.0))

        docx_path = tmp_path / "std_save.docx"
        doc.save(docx_path)

        xhtml = DocxToXhtmlRunsEngine().convert(str(docx_path))
        root = lxml.html.fromstring(xhtml)

        # Edit text in p1 (which also contains an inline drawing)
        p1_html = root.xpath("//p")[0]
        for sp in p1_html.xpath(".//span[@data-run]"):
            if sp.text and "Caption" in sp.text:
                sp.text = "Edited caption "

        # Add a brand-new pasted image paragraph at the end
        body = root.find("body")
        new_p = lxml.html.fromstring(f'<p class="Normal" data-style-label="Normal"><img src="{_data_uri_png()}" width="192" alt="Pasted"/></p>')
        body.append(new_p)

        html_path = tmp_path / "std_edited.html"
        html_path.write_text(lxml.html.tostring(root, encoding="utf-8").decode("utf-8"), encoding="utf-8")

        XhtmlToDocxEngine().convert(str(html_path), str(docx_path), username="Tester")

        out_doc = Document(docx_path)
        assert "Edited caption" in out_doc.paragraphs[0].text
        assert out_doc.paragraphs[0]._element.find(f".//{{{W_NS}}}drawing") is not None
        assert out_doc.tables[0].rows[0].cells[0].paragraphs[0]._element.find(f".//{{{W_NS}}}drawing") is not None
        # New pasted paragraph at end has a drawing
        assert out_doc.paragraphs[-1]._element.find(f".//{{{W_NS}}}drawing") is not None
