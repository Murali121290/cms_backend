import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { Table } from "@tiptap/extension-table";
import { TableRow } from "@tiptap/extension-table-row";
import { TableCell } from "@tiptap/extension-table-cell";
import { TableHeader } from "@tiptap/extension-table-header";
import Paragraph from "@tiptap/extension-paragraph";
import { CharStyle } from "@/features/editor/CharStyle";
import { ImageNode, normalizeWordClipboardHtml } from "@/features/editor/ImageNode";

const BookmarkParagraph = Paragraph.extend({
  addAttributes() {
    return {
      bookmark: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-bookmark"),
        renderHTML: (attrs) =>
          attrs.bookmark ? { "data-bookmark": attrs.bookmark } : {},
      },
    };
  },
});

function makeEditor(html: string) {
  return new Editor({
    extensions: [
      StarterKit.configure({ paragraph: false }),
      BookmarkParagraph,
      Table,
      TableRow,
      TableCell,
      TableHeader,
      CharStyle,
      ImageNode,
    ],
    content: html,
  });
}

const PNG_DATA_URI =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";

describe("ImageNode inline round-trip with CharStyle & bookmarks", () => {
  it("keeps docx-figure-img inside its bookmarked paragraph and preserves drawing attrs", () => {
    const backendHtml =
      `<p data-bookmark="p_bm_fig1">` +
      `<span class="docx-figure-img" data-embed="rId5" data-drawing-id="p_drw_0" data-drawing-hash="deadbeef1234">` +
      `<img src="${PNG_DATA_URI}" data-drawing-id="p_drw_0" data-drawing-hash="deadbeef1234" data-embed="rId5" data-display="block" width="320" alt="Fig 1" />` +
      `</span></p>`;

    const editor = makeEditor(backendHtml);
    const out = editor.getHTML();

    expect(out).toContain('data-bookmark="p_bm_fig1"');
    expect(out).toContain('data-drawing-id="p_drw_0"');
    expect(out).toContain('data-drawing-hash="deadbeef1234"');
    expect(out).toContain('data-embed="rId5"');
    expect(out).toContain('data-display="block"');
    expect(out).toContain('width="320"');
    expect(out).not.toContain('class="docx-figure-img"');

    // Ensure the img stayed inside the single bookmarked <p> instead of lifting out
    const parsed = new DOMParser().parseFromString(out, "text/html");
    const paras = parsed.body.querySelectorAll("p[data-bookmark='p_bm_fig1']");
    expect(paras.length).toBe(1);
    expect(paras[0].querySelector("img")?.getAttribute("data-drawing-id")).toBe("p_drw_0");
    editor.destroy();
  });

  it("keeps inline images alongside text inside one paragraph without splitting", () => {
    const html =
      `<p data-bookmark="p_bm_inl">Before ` +
      `<span class="docx-figure-img" data-embed="rId6" data-drawing-id="p_drw_0">` +
      `<img src="${PNG_DATA_URI}" data-drawing-id="p_drw_0" data-embed="rId6" data-display="inline" width="24" />` +
      `</span> After</p>`;

    const editor = makeEditor(html);
    const parsed = new DOMParser().parseFromString(editor.getHTML(), "text/html");
    const paras = parsed.body.querySelectorAll("p");
    expect(paras.length).toBe(1);
    expect(paras[0].textContent).toContain("Before");
    expect(paras[0].textContent).toContain("After");
    expect(paras[0].querySelector("img")?.getAttribute("data-display")).toBe("inline");
    editor.destroy();
  });

  it("keeps images inside table cells", () => {
    const html =
      `<table><tbody><tr><td>` +
      `<p data-bookmark="p_bm_tbl"><img src="${PNG_DATA_URI}" data-drawing-id="p_drw_0" data-embed="rId9" width="180" /></p>` +
      `</td></tr></tbody></table>`;

    const editor = makeEditor(html);
    const parsed = new DOMParser().parseFromString(editor.getHTML(), "text/html");
    const cellImg = parsed.body.querySelector("td p[data-bookmark='p_bm_tbl'] img");
    expect(cellImg).not.toBeNull();
    expect(cellImg?.getAttribute("data-drawing-id")).toBe("p_drw_0");
    editor.destroy();
  });
});

describe("normalizeWordClipboardHtml", () => {
  it("replaces Word file:// image src with clipboard data URI", () => {
    const wordHtml = `<p>Text <img src="file:///C:/Users/Test/AppData/Local/Temp/clip_image001.png" width="200"> end</p>`;
    const { html, replacedCount } = normalizeWordClipboardHtml(wordHtml, PNG_DATA_URI);
    expect(replacedCount).toBe(1);
    expect(html).toContain(PNG_DATA_URI);
    expect(html).not.toContain("file:///");
  });

  it("leaves https:// and data: images untouched", () => {
    const htmlIn = `<p><img src="https://example.com/a.png"></p>`;
    const { html, replacedCount } = normalizeWordClipboardHtml(htmlIn, PNG_DATA_URI);
    expect(replacedCount).toBe(0);
    expect(html).toContain("https://example.com/a.png");
  });
});
