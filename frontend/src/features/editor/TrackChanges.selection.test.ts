/**
 * Word-style Accept / Reject on a selection: only the tracked changes inside
 * the selected text are resolved (partly-selected changes only for the
 * selected part); everything outside the selection stays tracked. An empty
 * selection resolves the change at the caret.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges, collectChanges } from "@/features/editor/TrackChanges";

const HTML =
  '<p>A <ins data-author="S4c_TE" data-change-id="t1">tech</ins> B ' +
  '<del data-author="S4c_LE" data-change-id="l1">lang</del> C ' +
  '<ins data-author="S4c_tagging" data-change-id="s1">struct</ins></p>';

function makeEditor(html = HTML) {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ history: false })],
    content: html,
  });
}
const text = (e: Editor) => e.getHTML().replace(/<[^>]+>/g, "");
const byId = (e: Editor, id: string) => collectChanges(e.state.doc).find((c) => c.changeId === id)!;

describe("TrackChanges — accept / reject in selection", () => {
  it("accepting a selection over the first two changes leaves the third tracked", () => {
    const ed = makeEditor();
    ed.commands.setTextSelection({ from: byId(ed, "t1").from, to: byId(ed, "l1").to });
    expect(ed.commands.acceptChangesInSelection()).toBe(true);
    expect(text(ed)).toBe("A tech B  C struct");
    const left = collectChanges(ed.state.doc);
    expect(left.map((c) => c.changeId)).toEqual(["s1"]);
  });

  it("rejecting a selection over the first two changes leaves the third tracked", () => {
    const ed = makeEditor();
    ed.commands.setTextSelection({ from: byId(ed, "t1").from, to: byId(ed, "l1").to });
    expect(ed.commands.rejectChangesInSelection()).toBe(true);
    expect(text(ed)).toBe("A  B lang C struct");
    expect(collectChanges(ed.state.doc).map((c) => c.changeId)).toEqual(["s1"]);
  });

  it("a partly selected change is resolved only for the selected part", () => {
    const ed = makeEditor();
    const t1 = byId(ed, "t1"); // "tech"
    ed.commands.setTextSelection({ from: t1.from, to: t1.from + 2 }); // "te"
    ed.commands.rejectChangesInSelection();
    expect(text(ed)).toBe("A ch B lang C struct");
    const rest = byId(ed, "t1");
    expect(rest.text).toBe("ch"); // still tracked
  });

  it("an empty selection resolves the change at the caret", () => {
    const ed = makeEditor();
    ed.commands.setTextSelection(byId(ed, "l1").from + 1);
    expect(ed.commands.acceptChangesInSelection()).toBe(true);
    expect(text(ed)).toBe("A tech B  C struct");
    expect(collectChanges(ed.state.doc).map((c) => c.changeId)).toEqual(["t1", "s1"]);
  });

  it("a selection with no tracked change does nothing", () => {
    const ed = makeEditor();
    ed.commands.setTextSelection({ from: 1, to: 2 }); // "A"
    expect(ed.commands.acceptChangesInSelection()).toBe(false);
    expect(collectChanges(ed.state.doc)).toHaveLength(3);
  });

  it("Accept All / Reject All still resolve every author's change", () => {
    const a = makeEditor();
    a.commands.acceptAllChanges();
    expect(text(a)).toBe("A tech B  C struct");
    expect(collectChanges(a.state.doc)).toHaveLength(0);
    const r = makeEditor();
    r.commands.rejectAllChanges();
    expect(text(r)).toBe("A  B lang C ");
    expect(collectChanges(r.state.doc)).toHaveLength(0);
  });
});
