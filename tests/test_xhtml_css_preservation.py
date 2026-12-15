import os
import xml.etree.ElementTree as ET

from app.utils.xhtml_utils import merge_xhtml_body_preserving_head


def test_preserves_inbuilt_style_and_d2id_metadata_when_body_fragment_saved(tmp_path):
    xhtml_file = tmp_path / "book.xhtml"
    original = (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f">'
        "<head><title>Tracked author proof</title><style type=\"text/css\">\n"
        'p[class~="BL"]{font-family:"Adobe Garamond Pro",serif;margin:0pt 0pt 0pt 27pt}\n'
        '</style><meta name="d2id-native-objects" content="[{&quot;id&quot;:&quot;image:6326&quot;}]"/>'
        '</head><body><p class="BL">Old text</p></body></html>'
    )
    xhtml_file.write_text(original, encoding="utf-8")

    merged = merge_xhtml_body_preserving_head('<p class="BL">Updated text</p>', existing_path=str(xhtml_file))
    assert 'data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f"' in merged
    assert '<style type="text/css">' in merged
    assert 'p[class~="BL"]' in merged
    assert "d2id-native-objects" in merged
    assert "idGeneratedStyles.css" not in merged
    assert '<p class="BL">Updated text</p>' in merged
    ET.fromstring(merged)


def test_returns_full_reassembled_document_unchanged(tmp_path):
    xhtml_file = tmp_path / "book.xhtml"
    full_doc = (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" data-revision="abc123">'
        "<head><style>.TX{text-indent:15pt}</style></head>"
        "<body><p class=\"TX\">Edited</p></body></html>"
    )
    assert merge_xhtml_body_preserving_head(full_doc, existing_path=str(xhtml_file)) == full_doc


def test_preserves_custom_external_css_link_and_detects_folder_css(tmp_path):
    css_file = tmp_path / "style.css"
    css_file.write_text("p{color:black}", encoding="utf-8")
    brand_new_xhtml = tmp_path / "doc.xhtml"

    created = merge_xhtml_body_preserving_head("<p>Hi</p>", existing_path=str(brand_new_xhtml))
    assert 'href="style.css"' in created
    ET.fromstring(created)

    brand_new_xhtml.write_text(
        '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml">'
        '<head><link rel="stylesheet" href="custom.css"/></head>'
        "<body><p>Old</p></body></html>",
        encoding="utf-8",
    )
    updated = merge_xhtml_body_preserving_head("<p>New</p>", existing_path=str(brand_new_xhtml))
    assert 'href="custom.css"' in updated
    assert "<p>New</p>" in updated
    ET.fromstring(updated)


def test_large_d2id_single_line_xhtml_preserves_head(tmp_path):
    xhtml_file = tmp_path / "Kar00000_Complete Book.xhtml"
    css_rules = "\n".join(
        f'p[class~="S{i}"]{{font-family:"Adobe Garamond Pro",serif;font-size:10.5pt;margin:0pt 0pt 0pt {i}pt}}'
        for i in range(200)
    )
    large_body = "".join(
        f'<p data-paragraph="1420:[]:{i}" class="TX" data-name="TX"><span>Paragraph {i}</span></p>'
        for i in range(1500)
    )
    original = (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<html xmlns="http://www.w3.org/1999/xhtml" data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f">'
        f'<head><title>Tracked author proof</title><style type="text/css">\n{css_rules}\n</style>'
        '<meta name="d2id-native-objects" content="[{&quot;id&quot;: &quot;image:6326&quot;}]"/>'
        f"</head><body>{large_body}</body></html>"
    )
    xhtml_file.write_text(original, encoding="utf-8")

    merged = merge_xhtml_body_preserving_head('<p class="TX">Sample edit</p>', existing_path=str(xhtml_file))
    assert 'data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f"' in merged
    assert '<style type="text/css">' in merged
    assert 'p[class~="S199"]' in merged
    assert 'name="d2id-native-objects"' in merged
    assert "idGeneratedStyles.css" not in merged
    assert '<p class="TX">Sample edit</p>' in merged
    ET.fromstring(merged)
