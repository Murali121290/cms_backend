import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges } from "@/features/editor/TrackChanges";

function makeEditor(html = "<p>Hello world</p>") {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ history: false })],
    content: html,
  });
}

function pressKey(editor: Editor, key: string): boolean {
  const view = editor.view;
  const event = new KeyboardEvent("keydown", { key });
  return (view as any).someProp("handleKeyDown", (fn: any) => fn(view, event)) === true;
}

describe("TrackChanges", () => {
  it("with TC OFF: Backspace is not intercepted (plugin returns false)", () => {
    const editor = makeEditor("<p>abcdef</p>");
    editor.commands.setTextSelection({ from: 4, to: 4 });
    const intercepted = pressKey(editor, "Backspace");
    expect(intercepted).toBe(false);
    expect(editor.getHTML()).not.toContain("<del");
  });

  it("with TC ON: Backspace marks one char with <del>, text NOT removed", () => {
    const editor = makeEditor("<p>abcdef</p>");
    (editor as any).storage.trackChanges.enabled = true;
    (editor as any).storage.trackChanges.author = "Test";

    editor.commands.setTextSelection({ from: 4, to: 4 });
    const intercepted = pressKey(editor, "Backspace");

    expect(intercepted).toBe(true);
    const html = editor.getHTML();
    expect(html).toContain("<del");
    expect(html).toContain('class="tc-delete"');
    expect(html.replace(/<[^>]+>/g, "")).toBe("abcdef");
  });

  it("with TC ON: Backspace over a selection marks the whole range", () => {
    const editor = makeEditor("<p>This is a line</p>");
    (editor as any).storage.trackChanges.enabled = true;

    editor.commands.setTextSelection({ from: 1, to: 15 });
    const intercepted = pressKey(editor, "Backspace");

    expect(intercepted).toBe(true);
    const html = editor.getHTML();
    expect(html).toContain("<del");
    expect(html.replace(/<[^>]+>/g, "")).toBe("This is a line");
  });

  it("with TC ON: Delete key also marks the char as <del>", () => {
    const editor = makeEditor("<p>abcdef</p>");
    (editor as any).storage.trackChanges.enabled = true;

    editor.commands.setTextSelection({ from: 4, to: 4 });
    const intercepted = pressKey(editor, "Delete");

    expect(intercepted).toBe(true);
    const html = editor.getHTML();
    expect(html).toContain("<del");
    expect(html.replace(/<[^>]+>/g, "")).toBe("abcdef");
  });

  // QA #26 "After saving the document, the document gets tracked fully".
  // Root cause: TipTap's ``setContent`` dispatches a document-replacing
  // transaction. With TC ON, the plugin's ``appendTransaction`` iterates
  // every step's new range and stamps the whole doc as ``<ins>``. The
  // fix in ``WysiwygEditor.loadContentWithoutTracking`` toggles
  // ``storage.enabled`` off around the setContent call. These tests
  // simulate the exact same toggle-and-restore flow directly on the
  // plugin so any regression in that mechanism fails loudly.
  describe("QA #26 — setContent must not stamp the whole doc as inserted", () => {
    it("baseline bug: raw setContent with TC ON stamps the loaded content", () => {
      // This test documents the WRONG behaviour the fix avoids. It must
      // pass today — if it stops passing, TipTap changed its transaction
      // meta handling and the toggle fix may no longer be needed.
      const editor = makeEditor("<p>Hello</p>");
      (editor as any).storage.trackChanges.enabled = true;
      (editor as any).storage.trackChanges.author = "Author";
      editor.commands.setContent("<p>Fresh paragraph one.</p><p>Fresh paragraph two.</p>");
      const html = editor.getHTML();
      // Without the fix, the loaded content gets wrapped in <ins>.
      expect(html).toContain("<ins");
    });

    it("the toggle-and-restore idiom suppresses tracking around setContent", () => {
      const editor = makeEditor("<p>Hello</p>");
      const store = (editor as any).storage.trackChanges;
      store.enabled = true;
      store.author = "Author";

      // Mirror ``loadContentWithoutTracking``:
      const prev = store.enabled;
      store.enabled = false;
      try {
        editor.commands.setContent(
          "<p>Fresh paragraph one.</p><p>Fresh paragraph two.</p>",
        );
      } finally {
        store.enabled = prev;
      }

      const html = editor.getHTML();
      expect(html).not.toContain("<ins");
      expect(html).toContain("Fresh paragraph one");
      expect(html).toContain("Fresh paragraph two");
    });

    it("subsequent user typing is still tracked after the toggle-restored load", () => {
      const editor = makeEditor("<p>Hello</p>");
      const store = (editor as any).storage.trackChanges;
      store.enabled = true;
      store.author = "Author";

      // Load unchanged content without tracking.
      const prev = store.enabled;
      store.enabled = false;
      try {
        editor.commands.setContent("<p>The quick brown fox.</p>");
      } finally {
        store.enabled = prev;
      }
      expect(editor.getHTML()).not.toContain("<ins");

      // Now simulate a user typing an insertion anywhere in the doc —
      // the TC plugin should wrap the inserted character in <ins>.
      editor.commands.setTextSelection({ from: 5, to: 5 });
      editor.commands.insertContent("X");
      const html = editor.getHTML();
      expect(html).toContain("<ins");
      expect(html).toContain('class="tc-insert"');
      // The visible text must contain the typed character.
      expect(html.replace(/<[^>]+>/g, "")).toContain("X");
    });

    it("multiple content reloads never carry tracking forward", () => {
      const editor = makeEditor("<p>Original</p>");
      const store = (editor as any).storage.trackChanges;
      store.enabled = true;
      store.author = "Author";

      for (let i = 0; i < 3; i += 1) {
        const prev = store.enabled;
        store.enabled = false;
        try {
          editor.commands.setContent(`<p>Reload number ${i}.</p>`);
        } finally {
          store.enabled = prev;
        }
        expect(editor.getHTML()).not.toContain("<ins");
      }
    });
  });
});
