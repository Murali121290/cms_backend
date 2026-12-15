import { describe, expect, it } from "vitest";
import {
  extractXhtmlEnvelope,
  parseAuthorQueriesToEditorHtml,
  reassembleXhtmlDocument,
  serializeEditorHtmlToXhtml,
} from "../TinyMceEditor";

describe("TinyMceEditor XHTML CSS envelope preservation", () => {
  it("preserves in-built <style>, data-revision, title, and d2id meta tags", () => {
    const original = `<?xml version='1.0' encoding='utf-8'?>
<html xmlns="http://www.w3.org/1999/xhtml" data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f"><head><title>Tracked author proof</title><style type="text/css">
p[class~="BL"]{font-family:"Adobe Garamond Pro",serif;margin:0pt 0pt 0pt 27pt;text-indent:-12pt}
</style><meta name="d2id-native-objects" content="[{&quot;id&quot;:&quot;image:6326&quot;}]"/></head><body><p data-paragraph="1420:[]:0" class="BL" data-name="BL"><span data-run="0" data-protected="false"><span>Edited item</span></span></p></body></html>`;

    const { envelope, bodyHtml } = extractXhtmlEnvelope(original);
    expect(envelope.hasEnvelope).toBe(true);
    expect(envelope.embeddedCss).toContain('p[class~="BL"]');
    expect(envelope.linkedCssHrefs).toEqual([]);
    expect(bodyHtml).toContain("Edited item");

    const editorHtml = parseAuthorQueriesToEditorHtml(original);
    expect(editorHtml).not.toContain("<style");
    expect(editorHtml).toContain("Edited item");

    const cleanedBody = serializeEditorHtmlToXhtml(editorHtml);
    const reassembled = reassembleXhtmlDocument(cleanedBody, envelope);

    expect(reassembled).toContain("<?xml version='1.0' encoding='utf-8'?>");
    expect(reassembled).toContain('data-revision="5d1c5dbd2cd84c7c9fe45b29a546598f"');
    expect(reassembled).toContain("<title>Tracked author proof</title>");
    expect(reassembled).toContain('p[class~="BL"]');
    expect(reassembled).toContain('name="d2id-native-objects"');
    expect(reassembled).not.toContain("idGeneratedStyles.css");
    expect(reassembled).toContain("Edited item");
  });

  it("extracts and preserves separate external <link> CSS references", () => {
    const externalXhtml = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:xlink="http://www.w3.org/1999/xlink">
  <head>
    <title>Journal Proof</title>
    <link rel="stylesheet" type="text/css" href="style.css"/>
  </head>
  <body><p class="Para-FL">Hello journal</p></body>
</html>`;

    const { envelope } = extractXhtmlEnvelope(externalXhtml);
    expect(envelope.hasEnvelope).toBe(true);
    expect(envelope.embeddedCss).toBe("");
    expect(envelope.linkedCssHrefs).toEqual(["style.css"]);

    const reassembled = reassembleXhtmlDocument('<p class="Para-FL">Updated journal</p>', envelope);
    expect(reassembled).toContain('<link rel="stylesheet" type="text/css" href="style.css"/>');
    expect(reassembled).toContain("Updated journal");
    expect(reassembled).not.toContain("idGeneratedStyles.css");
  });

  it("supports hybrid <link> + <style> in <head>", () => {
    const hybrid = `<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><link href="base.css" rel="stylesheet"/><style type="text/css">.override{color:red}</style></head><body><p>Test</p></body></html>`;

    const { envelope } = extractXhtmlEnvelope(hybrid);
    expect(envelope.linkedCssHrefs).toEqual(["base.css"]);
    expect(envelope.embeddedCss).toBe(".override{color:red}");

    const reassembled = reassembleXhtmlDocument("<p>Edited</p>", envelope);
    expect(reassembled).toContain('<link href="base.css" rel="stylesheet"/>');
    expect(reassembled).toContain("<style type=\"text/css\">.override{color:red}</style>");
  });
});
