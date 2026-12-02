import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { Superscript } from "@tiptap/extension-superscript";
import { Subscript } from "@tiptap/extension-subscript";
import { Underline } from "@tiptap/extension-underline";
import { TrackChanges } from "@/features/editor/TrackChanges";
import { SmallCaps } from "@/features/editor/SmallCaps";
import { insertSpecialChar } from "@/features/editor/SpecialCharPicker";
import { trackedReplace, hasChange, rejectChange } from "@/features/editor/trackedReplace";

function makeEditor(html: string) {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ underline: false } as any), Superscript, Subscript, Underline, SmallCaps],
    content: html,
  });
}

/** Range of the first occurrence of `text` in the document. */
function rangeOf(editor: Editor, text: string): [number, number] {
  let found: [number, number] | null = null;
  editor.state.doc.descendants((node, pos) => {
    if (found || !node.isText) return !found;
    const i = (node.text ?? "").indexOf(text);
    if (i >= 0) found = [pos + i, pos + i + text.length];
    return !found;
  });
  if (!found) throw new Error(`"${text}" not found`);
  return found;
}

function replace(editor: Editor, surface: string, text: string, track: boolean, format?: { italic?: boolean; bold?: boolean }) {
  const [from, to] = rangeOf(editor, surface);
  const tr = editor.state.tr;
  trackedReplace(tr, editor.schema, from, to, text, { track, changeId: "c1", format });
  editor.view.dispatch(tr);
}

/** Mark names on the inserted text. */
function marksOf(editor: Editor, text: string): string[] {
  const [from] = rangeOf(editor, text);
  const node = editor.state.doc.nodeAt(from);
  return (node?.marks ?? []).map((m) => m.type.name).sort();
}

const CASES: [string, string, string[]][] = [
  ["italic", "<p>only <em>25%</em> of</p>", ["italic"]],
  ["bold", "<p>only <strong>25%</strong> of</p>", ["bold"]],
  ["bold italic", "<p>only <strong><em>25%</em></strong> of</p>", ["bold", "italic"]],
  ["superscript", "<p>x<sup>25%</sup> of</p>", ["superscript"]],
  ["subscript", "<p>x<sub>25%</sub> of</p>", ["subscript"]],
  ["underline", "<p>only <u>25%</u> of</p>", ["underline"]],
  ["author strikethrough", "<p>only <s>25%</s> of</p>", ["strike"]],
  ["small caps", '<p>at <span style="font-variant: small-caps">25%</span> of</p>', ["smallCaps"]],
];

describe("trackedReplace keeps the formatting of the text it replaces", () => {
  it.each(CASES)("%s, Track Changes ON", (_name, html, marks) => {
    const editor = makeEditor(html);
    replace(editor, "25%", "25 percent", true);
    expect(marksOf(editor, "25 percent")).toEqual([...marks, "ins"].sort());
    expect(marksOf(editor, "25%")).toEqual([...marks, "del"].sort());
    editor.destroy();
  });

  it.each(CASES)("%s, Track Changes OFF", (_name, html, marks) => {
    const editor = makeEditor(html);
    replace(editor, "25%", "25 percent", false);
    expect(marksOf(editor, "25 percent")).toEqual([...marks].sort());
    expect(editor.state.doc.textContent).not.toContain("25%");
    editor.destroy();
  });

  it("mixed formatting follows the first character", () => {
    const editor = makeEditor("<p>a <strong>25</strong>% b</p>");
    const from = rangeOf(editor, "25")[0];
    const to = rangeOf(editor, "%")[1]; // "25%" spans a bold and a plain text node
    const tr = editor.state.tr;
    trackedReplace(tr, editor.schema, from, to, "25 percent", { track: true, changeId: "m1" });
    editor.view.dispatch(tr);
    expect(marksOf(editor, "25 percent")).toEqual(["bold", "ins"]);
    editor.destroy();
  });

  it("a format option changes only its own mark (p value italic -> roman)", () => {
    const editor = makeEditor("<p>(<strong><em>p</em></strong> = .03)</p>");
    replace(editor, "p", "P", true, { italic: false });
    expect(marksOf(editor, "P")).toEqual(["bold", "ins"]);
    editor.destroy();
  });

  it("an empty replacement deletes (tracked: marked deleted, untracked: removed)", () => {
    const a = makeEditor("<p>Tylenol® daily</p>");
    replace(a, "®", "", true);
    expect(marksOf(a, "®")).toEqual(["del"]);
    a.destroy();
    const b = makeEditor("<p>Tylenol® daily</p>");
    replace(b, "®", "", false);
    expect(b.state.doc.textContent).toBe("Tylenol daily");
    b.destroy();
  });

  it("revert takes back one change only and reports it gone", () => {
    const editor = makeEditor("<p>rates 25% and 30%</p>");
    replace(editor, "25%", "25 percent", true);
    const [f2, t2] = rangeOf(editor, "30%");
    const tr2 = editor.state.tr;
    trackedReplace(tr2, editor.schema, f2, t2, "30 percent", { track: true, changeId: "c2" });
    editor.view.dispatch(tr2);
    expect(hasChange(editor.state.doc, "c1")).toBe(true);
    const tr = editor.state.tr;
    expect(rejectChange(tr, editor.schema, "c1")).toBe(true);
    editor.view.dispatch(tr);
    expect(hasChange(editor.state.doc, "c1")).toBe(false);
    expect(hasChange(editor.state.doc, "c2")).toBe(true);
    expect(editor.state.doc.textContent).toBe("rates 25% and 30%30 percent");
    editor.destroy();
  });
});

describe("special characters with Track Changes ON", () => {
  it("a symbol next to a tracked deletion is inserted, not deleted, and keeps italic", () => {
    const editor = makeEditor("<p>a <em>b</em> c</p>");
    const [from, to] = rangeOf(editor, "b");
    const tr = editor.state.tr;
    trackedReplace(tr, editor.schema, from, to, "", { track: true, changeId: "d1" }); // "b" tracked-deleted
    editor.view.dispatch(tr);
    (editor as any).storage.trackChanges.enabled = true;
    editor.commands.setTextSelection(to); // right after the deleted "b"
    insertSpecialChar(editor, "≤");
    expect(marksOf(editor, "≤")).toEqual(["ins", "italic"]);
    editor.destroy();
  });
});
