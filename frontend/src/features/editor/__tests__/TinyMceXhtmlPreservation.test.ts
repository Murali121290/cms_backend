import { describe, expect, it } from "vitest";
import {
  extractXhtmlEnvelope,
  parseAuthorQueriesToEditorHtml,
  reassembleXhtmlDocument,
  serializeEditorHtmlToXhtml,
} from "../TinyMceEditor";

/** Simulates TinyMCE's HTML5 DOM parse + serialize pass between load and save. */
function simulateHtml5EditorRoundTrip(xhtml: string, fileId = "42"): string {
  const { envelope } = extractXhtmlEnvelope(xhtml);
  const editorHtml = parseAuthorQueriesToEditorHtml(xhtml, fileId);
  const html5Doc = new DOMParser().parseFromString(editorHtml, "text/html");
  const afterEditorHtml = html5Doc.body.innerHTML;
  const savedBody = serializeEditorHtmlToXhtml(afterEditorHtml);
  return envelope.hasEnvelope ? reassembleXhtmlDocument(savedBody, envelope) : savedBody;
}

describe("TinyMceEditor XHTML preservation across HTML5 editor round-trip", () => {
  it("preserves <ul>/<ol> lists containing <span data-xml-tag='enter'> and <?tsp /T?> between <li> items", () => {
    const source = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink"><head><title>Ch32</title></head><body><ul data-xml-tag="list" list-type="alpha-upper">
<li data-xml-tag="list-item" class="Uc-AlphaList1_first" data-ns-aid-pstyle="Uc-AlphaList1_first">
<p data-xml-tag="p" class="Uc-AlphaList1_first" data-ns-aid-pstyle="Uc-AlphaList1_first">First item.</p>
</li><span data-xml-tag="enter"></span>
<li data-xml-tag="list-item" class="Uc-AlphaList1" data-ns-aid-pstyle="Uc-AlphaList1">
<p data-xml-tag="p" class="Uc-AlphaList1" data-ns-aid-pstyle="Uc-AlphaList1">Second item.</p><?tsp /T?><span data-xml-tag="enter"></span>
<ol data-xml-tag="list" list-type="order">
<li data-xml-tag="list-item" class="NumberList2_first" data-ns-aid-pstyle="NumberList2_first">
<p data-xml-tag="p" class="NumberList2_first" data-ns-aid-pstyle="NumberList2_first">Nested 1.</p>
</li><?tsp /T?><span data-xml-tag="enter"></span>
<li data-xml-tag="list-item" class="NumberList2" data-ns-aid-pstyle="NumberList2">
<p data-xml-tag="p" class="NumberList2" data-ns-aid-pstyle="NumberList2">Nested 2.</p>
</li>
</ol>
</li>
</ul></body></html>`;

    const saved = simulateHtml5EditorRoundTrip(source);

    expect(saved.match(/<ul\b/g)?.length).toBe(1);
    expect(saved.match(/<ol\b/g)?.length).toBe(1);
    expect(saved).toContain('</li><span data-xml-tag="enter"></span>');
    expect(saved).toContain('</li><?tsp /T?><span data-xml-tag="enter"></span>');
    expect(saved).not.toContain("data-list-sep-");
    expect(saved).not.toContain('xmlns=""');
  });

  it("preserves <div data-xml-tag='fig' data-in-p='1'>, graphic attributes, and <?tsp ...?> inside <p>", () => {
    const source = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink"><head><title>Ch32</title></head><body><ol data-xml-tag="list" list-type="order">
<li data-xml-tag="list-item" class="NumberList2" data-ns-aid-pstyle="NumberList2">
<p data-xml-tag="p" class="NumberList2" data-ns-aid-pstyle="NumberList2">See (<span data-xml-tag="xref" class="xref" ref-type="fig" rid="fig32_1">Figure 32.1</span>).<div data-xml-tag="fig" data-in-p="1" class="Image" data-ns-aid-pstyle="Image" id="fig32_1" orientation="portrait" position="float"><?tsp P sb=0;sa=4.65?><?tsp W m=NONE;s=BOTH_SIDES;o=NOTHING;ap=INLINE_POSITION;ao=BOTTOM_RIGHT_ANCHOR;hr=TEXT_FRAME;vr=LINE_BASELINE;ax=0;ay=0;pp=1?><span data-xml-tag="graphic" class="graphic has-preview" mime-subtype="jpeg" orientation="landscape" data-ns-xlink-href="Secor_F32-01.eps" href="Secor_F32-01.eps"><img src="Secor_F32-01.jpg" class="graphic-preview" data-tsp-preview="1" alt="Secor_F32-01.eps"/></span><span data-xml-tag="enter"></span>
<?tsp P j=LEFT_ALIGN?><span data-xml-tag="label" class="label">Figure 32.1</span><span data-xml-tag="onlyforpdf" class="onlyforpdf">&#8194;</span><div data-xml-tag="caption" class="caption"><h2 data-xml-tag="title" class="title FigureLegend" data-ns-aid-pstyle="FigureLegend">Pelvic floor muscles.</h2></div></div></p>
</li>
</ol></body></html>`;

    const loaded = parseAuthorQueriesToEditorHtml(source, "99");
    expect(loaded).toContain('src="/api/v2/files/99/asset/Secor_F32-01.jpg"');

    const saved = simulateHtml5EditorRoundTrip(source, "99");

    // Must remain <div data-xml-tag="fig">, NOT <span data-xml-tag="fig">
    expect(saved).toContain('<div data-xml-tag="fig" data-in-p="1" class="Image" data-ns-aid-pstyle="Image" id="fig32_1" orientation="portrait" position="float">');
    expect(saved).not.toContain('<span data-xml-tag="fig"');

    // Must remain inside owning <p>, with no stray empty <p></p>
    expect(saved).toMatch(/<div data-xml-tag="fig"[\s\S]*<\/div><\/p>/);
    expect(saved).not.toContain('<p data-xml-tag="p"></p>');

    // Graphic wrapper attributes and inner preview <img> must remain intact
    expect(saved).toContain(
      '<span data-xml-tag="graphic" class="graphic has-preview" mime-subtype="jpeg" orientation="landscape" data-ns-xlink-href="Secor_F32-01.eps" href="Secor_F32-01.eps"><img src="Secor_F32-01.jpg" class="graphic-preview" data-tsp-preview="1" alt="Secor_F32-01.eps" /></span>'
    );

    // Processing instructions must survive intact
    expect(saved).toContain("<?tsp P sb=0;sa=4.65?>");
    expect(saved).toContain("<?tsp W m=NONE;s=BOTH_SIDES;o=NOTHING;ap=INLINE_POSITION;ao=BOTTOM_RIGHT_ANCHOR;hr=TEXT_FRAME;vr=LINE_BASELINE;ax=0;ay=0;pp=1?>");
    expect(saved).toContain("<?tsp P j=LEFT_ALIGN?>");
    expect(saved).not.toContain("data-xml-pi");
    expect(saved).not.toContain("data-restore-into-p");

    // No stray namespaces in body
    const bodyMatch = saved.match(/<body>([\s\S]*)<\/body>/);
    expect(bodyMatch?.[1]).not.toContain('xmlns=""');
    expect(bodyMatch?.[1]).not.toContain('xmlns="http://www.w3.org/1999/xhtml"');
  });

  it("preserves <div data-xml-tag='boxed-text' data-in-p='1'> inside <p> without splitting <p>", () => {
    const source = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head></head><body><p data-xml-tag="p" class="NumberList2">Factors are in <span data-xml-tag="xref" class="xref" ref-type="boxed-text" rid="box32_1">Box 32.1</span>.<div data-xml-tag="boxed-text" data-in-p="1" id="box32_1"><span data-xml-tag="label" class="label">Box 32.1</span><ul data-xml-tag="list" list-type="bullet"><li data-xml-tag="list-item"><p data-xml-tag="p">Item A</p></li><span data-xml-tag="enter"></span><li data-xml-tag="list-item"><p data-xml-tag="p">Item B</p></li></ul></div></p></body></html>`;

    const saved = simulateHtml5EditorRoundTrip(source);
    expect(saved.match(/<p\b/g)?.length).toBe(3);
    expect(saved.match(/<ul\b/g)?.length).toBe(1);
    expect(saved).toMatch(/<div data-xml-tag="boxed-text"[\s\S]*<\/div><\/p>/);
    expect(saved).not.toContain('<p data-xml-tag="p"></p>');
  });

  it("remains backwards compatible with empty <span data-xml-tag='graphic'>, <span data-xml-tag='fig'>, and <fig>", () => {
    const spanFig = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head></head><body><span data-xml-tag="fig" id="f1"><span data-xml-tag="graphic" href="art/Fig1.eps"></span></span></body></html>`;

    const loadedSpan = parseAuthorQueriesToEditorHtml(spanFig, "12");
    expect(loadedSpan).toContain('data-original-tag="span"');
    expect(loadedSpan).toContain('src="/api/v2/files/12/asset/Fig1.eps"');

    const savedSpan = simulateHtml5EditorRoundTrip(spanFig, "12");
    expect(savedSpan).toContain('<span data-xml-tag="fig" id="f1">');
    expect(savedSpan).toContain('<span data-xml-tag="graphic" href="art/Fig1.eps"></span>');

    const xmlFig = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head></head><body><fig id="f2"><graphic href="art/Fig2.eps"/></fig></body></html>`;

    const loadedXmlFig = parseAuthorQueriesToEditorHtml(xmlFig, "12");
    expect(loadedXmlFig).toContain("<figure");
    expect(loadedXmlFig).toContain('src="/api/v2/files/12/asset/Fig2.eps"');

    const savedXmlFig = simulateHtml5EditorRoundTrip(xmlFig, "12");
    expect(savedXmlFig).toContain('<fig id="f2">');
    expect(savedXmlFig).toContain('<graphic href="art/Fig2.eps"></graphic>');
  });
});
