/**
 * "One accidental Ctrl+Z after 46 pages of corrections, and the entire file is now tracked."
 *
 * Loading / reloading the document was recorded in the undo history and undo / redo
 * transactions were tracked like typing: one Ctrl+Z after a reload swapped the whole
 * document back in and every character was marked as inserted by the current user.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { undoDepth } from "@tiptap/pm/history";
import { TrackChanges, collectChanges, type LargeChangeInfo } from "@/features/editor/TrackChanges";
import { clearUndoHistory } from "@/features/editor/undoHistory";
import { authorColorKey, authorColor } from "@/features/editor/authorColors";

const DOC = "<p>The thorax is one of the most dynamic regions of the body.</p>" +
  "<p>Respiration is primarily an automatic process.</p>";

function makeEditor() {
  const editor = new Editor({ extensions: [TrackChanges, StarterKit], content: "<p></p>" });
  const tc = (editor.storage as any).trackChanges;
  tc.author = "S4c_Ramya";
  return { editor, tc };
}

/** What WysiwygEditor's loadContentWithoutTracking does now. */
function load(editor: Editor, tc: any, html: string) {
  const prev = tc.enabled;
  tc.enabled = false;
  (editor.chain() as any).setMeta("addToHistory", false).setContent(html, {}).run();
  clearUndoHistory(editor);
  tc.enabled = prev;
}

const insertedText = (e: Editor) =>
  collectChanges(e.state.doc).filter((c) => c.type === "ins").map((c) => c.text).join("");
const tick = () => new Promise((r) => setTimeout(r, 0));

describe("Ctrl+Z never tracks the whole document", () => {
  it("Ctrl+Z right after a load does nothing", () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    expect(undoDepth(editor.state)).toBe(0);
    editor.commands.undo();
    expect(collectChanges(editor.state.doc)).toHaveLength(0);
    expect(editor.getText()).toContain("The thorax");
  });

  it("extra Ctrl+Z after corrections only removes the corrections", () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    editor.commands.insertContentAt(5, "very ");
    expect(insertedText(editor)).toBe("very ");
    for (let i = 0; i < 5; i++) editor.commands.undo();
    expect(collectChanges(editor.state.doc)).toHaveLength(0);
    expect(editor.getText()).toContain("The thorax is one");
  });

  it("a reload after save, then Ctrl+Z, does not mark the reloaded text", () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    editor.commands.insertContentAt(5, "very ");
    load(editor, tc, editor.getHTML()); // what happens after Save / Apply
    editor.commands.undo();
    expect(insertedText(editor)).toBe("very "); // only the real correction stays tracked
  });

  it("undo of a load that IS in the history is still not tracked", () => {
    // older content loaded the old way (in the history): the undo swaps the document,
    // but an undo is never a new tracked insertion
    const { editor, tc } = makeEditor();
    editor.commands.setContent(DOC);
    tc.enabled = true;
    editor.commands.setContent("<p>Something else entirely, loaded later on.</p>");
    tc.enabled = true;
    editor.commands.undo();
    expect(collectChanges(editor.state.doc).filter((c) => c.type === "ins")).toHaveLength(0);
  });

  it("redo brings back the correction exactly as it was (one insertion, same author)", () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    editor.commands.insertContentAt(5, "very ");
    editor.commands.undo();
    editor.commands.redo();
    const ins = collectChanges(editor.state.doc).filter((c) => c.type === "ins");
    expect(ins).toHaveLength(1);
    expect(ins[0].text).toBe("very ");
    expect(ins[0].author).toBe("S4c_Ramya");
  });
});

describe("large-change guard", () => {
  const big = "x".repeat(3000);

  it("a huge single action is not tracked; the page is asked", async () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    let asked: LargeChangeInfo | null = null;
    tc.onLargeChange = (i: LargeChangeInfo) => { asked = i; };
    editor.commands.insertContentAt(5, big);
    await tick();
    expect(asked).not.toBeNull();
    expect(asked!.chars).toBeGreaterThanOrEqual(3000);
    expect(insertedText(editor)).toBe("");
    // "Keep it as tracked"
    editor.commands.trackRangesAsInserted(asked!.ranges);
    expect(insertedText(editor).length).toBe(3000);
  });

  it("'Undo it' removes the huge action and tracks nothing", async () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    tc.onLargeChange = () => {};
    editor.commands.insertContentAt(5, big);
    await tick();
    editor.commands.undo();
    expect(editor.getText()).not.toContain("xxxx");
    expect(collectChanges(editor.state.doc)).toHaveLength(0);
  });

  it("normal corrections are tracked as before", () => {
    const { editor, tc } = makeEditor();
    tc.enabled = true;
    load(editor, tc, DOC);
    tc.onLargeChange = () => { throw new Error("should not ask"); };
    editor.commands.insertContentAt(5, "a short pasted phrase ".repeat(5));
    expect(insertedText(editor).length).toBe(110);
  });
});

describe("author colours", () => {
  it("tools have fixed colours, people a stable palette colour, unknown none", () => {
    expect(authorColorKey("S4c_TE")).toBe("te");
    expect(authorColorKey("S4c_LE")).toBe("le");
    expect(authorColorKey("S4c_tagging")).toBe("tag");
    expect(authorColorKey("S4C Reference Converter")).toBe("ref");
    expect(authorColorKey("S4c_Reference")).toBe("ref");
    const ramya = authorColorKey("S4c_Ramya");
    expect(ramya).toMatch(/^p\d$/);
    expect(authorColorKey("S4c_Ramya")).toBe(ramya);
    expect(authorColorKey("Unknown")).toBe("");
    expect(authorColor("S4c_TE")).toBe("#2563eb");
  });

  it("the editor HTML carries the colour key on each change", () => {
    const { editor } = makeEditor();
    editor.commands.setContent('<p>a <ins data-author="S4c_TE">b</ins> <del data-author="S4c_Ramya">c</del></p>');
    const html = editor.getHTML();
    expect(html).toContain('data-tc-c="te"');
    expect(html).toMatch(/<del[^>]*data-tc-c="p\d"/);
  });
});
