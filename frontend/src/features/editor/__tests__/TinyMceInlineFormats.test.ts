import { describe, expect, it } from "vitest";
import {
  parseAuthorQueriesToEditorHtml,
  serializeEditorHtmlToXhtml,
} from "../TinyMceEditor";

describe("TinyMceEditor inline formats & combined styles", () => {
  it("normalizes single inline formats with canonical class, data-xml-tag, and data-name", () => {
    const html = `<p data-xml-tag="p"><span class="sup" data-xml-tag="sup" data-name="superscript">2</span> <span class="sub" data-xml-tag="sub" data-name="subscript">i</span> <span class="bold" data-xml-tag="bold" data-name="bold">B</span> <span class="italic" data-xml-tag="italic" data-name="italic">I</span></p>`;
    const saved = serializeEditorHtmlToXhtml(html);

    expect(saved).toContain('<span class="sup" data-xml-tag="sup" data-name="superscript">2</span>');
    expect(saved).toContain('<span class="sub" data-xml-tag="sub" data-name="subscript">i</span>');
    expect(saved).toContain('<span class="bold" data-xml-tag="bold" data-name="bold">B</span>');
    expect(saved).toContain('<span class="italic" data-xml-tag="italic" data-name="italic">I</span>');
  });

  it("collapses full-overlap nested combinations (bolditalic, boldsuperscript, bolditalicsubscript) on save", () => {
    const editorHtml = [
      `<p data-xml-tag="p">`,
      `<span class="bold" data-xml-tag="bold" data-name="bold"><span class="italic" data-xml-tag="italic" data-name="italic">BI</span></span> `,
      `<span class="bold" data-xml-tag="bold" data-name="bold"><span class="sup" data-xml-tag="sup" data-name="superscript">BSup</span></span> `,
      `<span class="italic" data-xml-tag="italic" data-name="italic"><span class="sub" data-xml-tag="sub" data-name="subscript">ISub</span></span> `,
      `<span class="bold" data-xml-tag="bold" data-name="bold"><span class="italic" data-xml-tag="italic" data-name="italic"><span class="sub" data-xml-tag="sub" data-name="subscript">BISub</span></span></span>`,
      `</p>`,
    ].join("");

    const saved = serializeEditorHtmlToXhtml(editorHtml);
    expect(saved).toContain('<span class="bolditalic" data-xml-tag="bolditalic" data-name="bolditalic">BI</span>');
    expect(saved).toContain('<span class="boldsuperscript" data-xml-tag="boldsuperscript" data-name="boldsuperscript">BSup</span>');
    expect(saved).toContain('<span class="italicsubscript" data-xml-tag="italicsubscript" data-name="italicsubscript">ISub</span>');
    expect(saved).toContain('<span class="bolditalicsubscript" data-xml-tag="bolditalicsubscript" data-name="bolditalicsubscript">BISub</span>');
  });

  it("splits partially overlapping nested formats into non-nested sibling spans", () => {
    const editorHtml = `<p data-xml-tag="p"><span class="bold" data-xml-tag="bold" data-name="bold">hello <span class="italic" data-xml-tag="italic" data-name="italic">world</span></span></p>`;
    const saved = serializeEditorHtmlToXhtml(editorHtml);

    expect(saved).toContain(
      '<span class="bold" data-xml-tag="bold" data-name="bold">hello </span><span class="bolditalic" data-xml-tag="bolditalic" data-name="bolditalic">world</span>'
    );
  });

  it("expands combined spans back into nested editor spans on reload so toolbar buttons toggle independently", () => {
    const xhtml = `<?xml version="1.0" encoding="UTF-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head></head><body><p data-xml-tag="p"><span class="bolditalic" data-xml-tag="bolditalic" data-name="bolditalic">Combo</span></p></body></html>`;
    const loaded = parseAuthorQueriesToEditorHtml(xhtml);

    expect(loaded).toContain('<span class="bold" data-xml-tag="bold" data-name="bold"><span class="italic" data-xml-tag="italic" data-name="italic">Combo</span></span>');
  });

  it("leaves original d2id data-run native strong/em wrappers untouched", () => {
    const d2idHtml = `<p data-paragraph="1420:[]:0" class="TX"><span data-run="0" data-protected="false"><span><strong><em>Original</em></strong></span></span></p>`;
    const saved = serializeEditorHtmlToXhtml(d2idHtml);

    expect(saved).toContain('<span data-run="0" data-protected="false"><span><strong><em>Original</em></strong></span></span>');
  });

  it("upgrades merged class='bold italic' and adds missing data-name on existing chapter proof spans", () => {
    const sampleP = `<p xmlns="http://www.w3.org/1999/xhtml" data-xml-tag="p" data-paragraph="1420:[]:63" class="TX" data-name="TX" data-rev="f6f3cfffddea480c99fe5079d0b0ff8e"><span data-run="0" data-protected="false"><span>On that topic, articles praisi<span data-xml-tag="bold" class="bold">ng the advantages of using AI for psychological targeting</span> Altho<span data-xml-tag="italic" class="italic">ugh</span> do<span data-xml-tag="sub" class="sub">es not consider situatio</span> assumes <span data-xml-tag="italic" class="bold italic">humans live a linear life in an unshakable way</span>.</span></span><span data-run="1" data-protected="true"></span></p>`;

    const saved = serializeEditorHtmlToXhtml(sampleP);
    expect(saved).toContain('<span class="bold" data-xml-tag="bold" data-name="bold">ng the advantages of using AI for psychological targeting</span>');
    expect(saved).toContain('<span class="italic" data-xml-tag="italic" data-name="italic">ugh</span>');
    expect(saved).toContain('<span class="sub" data-xml-tag="sub" data-name="subscript">es not consider situatio</span>');
    expect(saved).toContain('<span class="bolditalic" data-xml-tag="bolditalic" data-name="bolditalic">humans live a linear life in an unshakable way</span>');
  });
});
