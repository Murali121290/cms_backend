import { describe, it, expect, vi } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges, collectChanges } from "@/features/editor/TrackChanges";
import { Notes, findNote, findNoteRef, scanNotes } from "@/features/editor/Notes";
import { computeNoteLabels, formatNoteNumber } from "@/features/editor/noteNumbering";

const DOC = `
<p>First<sup class="note-ref" data-note="footnote" data-note-id="1" data-label="1">1</sup> and
second<sup class="note-ref" data-note="footnote" data-note-id="2" data-label="2">2</sup> and
star<sup class="note-ref" data-note="footnote" data-note-id="3" data-label="*" data-custom-mark="*">*</sup>.
End<sup class="note-ref" data-note="endnote" data-note-id="1" data-label="i">i</sup>.</p>
<section class="notes" data-note="footnote" data-num-fmt="decimal" data-num-start="1" data-num-restart="continuous" data-pos="pageBottom">
  <div class="note" data-note="footnote" data-note-id="1" data-label="1"><p data-note-para="0">Note one.</p></div>
  <div class="note" data-note="footnote" data-note-id="2" data-label="2"><p data-note-para="0">Note two.</p><p data-note-para="1">Second para.</p></div>
  <div class="note" data-note="footnote" data-note-id="3" data-label="*"><p data-note-para="0">Starred.</p></div>
</section>
<section class="notes" data-note="endnote" data-num-fmt="lowerRoman">
  <div class="note" data-note="endnote" data-note-id="1" data-label="i"><p data-note-para="0">Endnote one.</p></div>
</section>`;

function makeEditor(html = DOC) {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ history: false }), Notes],
    content: html,
  });
}

function pressKey(editor: Editor, key: string): boolean {
  const view = editor.view;
  const event = new KeyboardEvent("keydown", { key });
  return (view as any).someProp("handleKeyDown", (fn: any) => fn(view, event)) === true;
}

const tc = (editor: Editor, on: boolean, author = "S4c_TE") => {
  (editor as any).storage.trackChanges.enabled = on;
  (editor as any).storage.trackChanges.author = author;
};

const labels = (editor: Editor) =>
  scanNotes(editor.state.doc).refs.map((r) => `${r.kind}:${r.noteId}=${r.node.attrs.label}`);

describe("note numbering", () => {
  it("formats like Word", () => {
    expect(["decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman", "chicago"].map((f) => formatNoteNumber(4, f)))
      .toEqual(["4", "d", "D", "iv", "IV", "§"]);
    expect(formatNoteNumber(27, "lowerLetter")).toBe("aa");
    expect(formatNoteNumber(5, "chicago")).toBe("**");
  });

  it("restarts each page when pages are known", () => {
    const l = computeNoteLabels(
      [
        { kind: "footnote", noteId: "1", page: 1 },
        { kind: "footnote", noteId: "2", page: 1 },
        { kind: "footnote", noteId: "3", page: 2 },
      ],
      { footnote: { numRestart: "eachPage" } },
    );
    expect([...l.values()]).toEqual(["1", "2", "1"]);
  });
});

describe("Notes in the editor", () => {
  it("loads references and notes and keeps them in the saved HTML", () => {
    const editor = makeEditor();
    const html = editor.getHTML();
    expect(html).toContain('class="note-ref"');
    expect(html).toContain('data-note-id="2"');
    expect(html).toMatch(/<section(?=[^>]*class="notes")(?=[^>]*data-num-fmt="decimal")[^>]*>/);
    expect(html).toMatch(/<p data-note-para="1">Second para\.<\/p>/);
    expect(labels(editor)).toEqual(["footnote:1=1", "footnote:2=2", "footnote:3=*", "endnote:1=i"]);
  });

  it("the Footnote & Endnote settings renumber at once", () => {
    const editor = makeEditor();
    editor.commands.setNoteSettings("footnote", { numFmt: "lowerLetter", numStart: 2 });
    expect(labels(editor)).toEqual(["footnote:1=b", "footnote:2=c", "footnote:3=*", "endnote:1=i"]);
    const note2 = findNote(editor.state.doc, "footnote", "2");
    expect(note2?.node.attrs.label).toBe("c");
    expect(editor.getHTML()).toMatch(/data-num-fmt="lowerLetter"/);
    editor.commands.setNoteSettings("endnote", { numFmt: "decimal" });
    expect(labels(editor)[3]).toBe("endnote:1=1");
  });

  it("inserts a footnote at the cursor, in reference order, and renumbers", () => {
    const editor = makeEditor();
    editor.commands.setTextSelection(3);  // inside "First"
    expect(editor.commands.insertNote("footnote")).toBe(true);
    const { refs, notes } = scanNotes(editor.state.doc);
    const fn = refs.filter((r) => r.kind === "footnote");
    expect(fn[0].noteId).toMatch(/^new-/);
    expect(fn.map((r) => r.node.attrs.label)).toEqual(["1", "2", "3", "*"]);
    // the new note is first in the footnotes section, and the cursor is in it
    expect(notes.filter((n) => n.kind === "footnote")[0].noteId).toBe(fn[0].noteId);
    editor.commands.insertContent("New note text");
    expect(findNote(editor.state.doc, "footnote", fn[0].noteId)?.node.textContent).toBe("New note text");
  });

  it("with Track Changes on, a new reference is a tracked insertion by the stage", () => {
    const editor = makeEditor();
    tc(editor, true, "S4c_LE");
    editor.commands.setTextSelection(3);
    editor.commands.insertNote("endnote");
    const ch = collectChanges(editor.state.doc).filter((c) => c.text.startsWith("[Endnote"));
    expect(ch).toHaveLength(1);
    expect(ch[0].type).toBe("ins");
    expect(ch[0].author).toBe("S4c_LE");
  });

  it("with Track Changes on, Backspace strikes the reference through and keeps the note", () => {
    const editor = makeEditor();
    tc(editor, true);
    const ref = findNoteRef(editor.state.doc, "footnote", "1")!;
    editor.commands.setTextSelection(ref.pos + 1);
    expect(pressKey(editor, "Backspace")).toBe(true);
    const ch = collectChanges(editor.state.doc);
    expect(ch.some((c) => c.type === "del" && c.where === "Footnote 1" && c.author === "S4c_TE")).toBe(true);
    expect(findNote(editor.state.doc, "footnote", "1")).not.toBeNull();
    // accepting the deletion removes the reference and its note
    const del = ch.find((c) => c.type === "del")!;
    editor.commands.acceptChange(del.from);
    expect(findNoteRef(editor.state.doc, "footnote", "1")).toBeNull();
    expect(findNote(editor.state.doc, "footnote", "1")).toBeNull();
    expect(labels(editor)).toEqual(["footnote:2=1", "footnote:3=*", "endnote:1=i"]);
  });

  it("with Track Changes off, deleting a reference asks first and removes its note", () => {
    const editor = makeEditor();
    tc(editor, false);
    const ref = findNoteRef(editor.state.doc, "footnote", "2")!;
    editor.commands.setTextSelection(ref.pos + 1);
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    expect(pressKey(editor, "Backspace")).toBe(true);  // cancelled: handled, nothing deleted
    expect(findNoteRef(editor.state.doc, "footnote", "2")).not.toBeNull();
    confirm.mockReturnValueOnce(true);
    expect(pressKey(editor, "Backspace")).toBe(false);  // confirmed: the normal deletion runs
    editor.commands.deleteRange({ from: ref.pos, to: ref.pos + 1 });
    expect(findNote(editor.state.doc, "footnote", "2")).toBeNull();
    expect(labels(editor)).toEqual(["footnote:1=1", "footnote:3=*", "endnote:1=i"]);
    confirm.mockRestore();
  });

  it("deleting the last endnote removes the endnotes section", () => {
    const editor = makeEditor();
    editor.commands.deleteNote("endnote", "1");
    expect(editor.getHTML()).not.toContain('data-note="endnote"');
  });

  it("a note can't be removed while its reference stays", () => {
    const editor = makeEditor();
    const note = findNote(editor.state.doc, "footnote", "1")!;
    editor.commands.deleteRange({ from: note.pos, to: note.pos + note.node.nodeSize });
    expect(findNote(editor.state.doc, "footnote", "1")).not.toBeNull();
  });

  it("typing in a note with Track Changes on is a tracked insertion labelled with the note", () => {
    const editor = makeEditor();
    tc(editor, true);
    const note = findNote(editor.state.doc, "footnote", "2")!;
    editor.commands.setTextSelection(note.pos + 3);
    editor.commands.insertContent("X");
    const ch = collectChanges(editor.state.doc).find((c) => c.type === "ins");
    expect(ch?.where).toBe("Footnote 2");
    expect(ch?.author).toBe("S4c_TE");
  });

  it("Enter in a note starts a new note paragraph (no copied paragraph number)", () => {
    const editor = makeEditor();
    const note = findNote(editor.state.doc, "footnote", "1")!;
    editor.commands.setTextSelection(note.pos + 1 + 1 + "Note one.".length);
    editor.commands.splitBlock();
    editor.commands.insertContent("More.");
    expect(editor.getHTML()).toMatch(/<p data-note-para="0">Note one\.<\/p><p>More\.<\/p>/);
  });
});
