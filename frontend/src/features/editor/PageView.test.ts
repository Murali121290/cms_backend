import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { paginate } from "@/features/editor/PageView";
import { PageView } from "@/features/editor/PageView";
import { Notes } from "@/features/editor/Notes";
import { TrackChanges } from "@/features/editor/TrackChanges";

describe("page view pagination", () => {
  it("breaks a page when the text plus its footnotes no longer fit", () => {
    const notes = new Map([["footnote:1", 100], ["footnote:2", 100]]);
    const pages = paginate(
      [
        { pos: 0, height: 300, footnotes: [] },
        { pos: 10, height: 300, footnotes: ["footnote:1"] },
        { pos: 20, height: 200, footnotes: ["footnote:2"] },  // 600 + 200 + 214 notes > 864
        { pos: 30, height: 100, footnotes: [] },
      ],
      notes,
      864,
    );
    expect(pages.map((p) => p.firstPos)).toEqual([0, 20]);
    expect(pages[0].notes).toEqual(["footnote:1"]);
    expect(pages[1].notes).toEqual(["footnote:2"]);
    expect(pages[1].used).toBe(300);
  });

  it("keeps each footnote on the page of its first reference", () => {
    const pages = paginate(
      [
        { pos: 0, height: 800, footnotes: ["footnote:1"] },
        { pos: 5, height: 100, footnotes: ["footnote:1"] },
      ],
      new Map([["footnote:1", 30]]),
      864,
    );
    expect(pages).toHaveLength(2);
    expect(pages[0].notes).toEqual(["footnote:1"]);
    expect(pages[1].notes).toEqual([]);
  });
});

describe("page view in the editor", () => {
  it("never changes the saved HTML", async () => {
    const html = `<p>Text<sup class="note-ref" data-note="footnote" data-note-id="1" data-label="1">1</sup></p>
      <section class="notes" data-note="footnote"><div class="note" data-note="footnote" data-note-id="1"><p data-note-para="0">Note.</p></div></section>`;
    const editor = new Editor({ extensions: [TrackChanges, StarterKit.configure({ history: false }), Notes, PageView], content: html });
    await new Promise((r) => setTimeout(r, 10));
    const before = editor.getHTML();
    editor.commands.togglePageView(false);
    editor.commands.togglePageView(true);
    await new Promise((r) => setTimeout(r, 300));
    expect(editor.getHTML()).toBe(before);
    expect(before).not.toContain("pv-break");
    // numbered on load even without a label in the HTML
    expect(before).toMatch(/data-note-id="1" data-label="1" class="note"/);
    editor.destroy();
  });
});
