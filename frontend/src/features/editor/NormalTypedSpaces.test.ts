/**
 * Typed spaces are ordinary spaces, and Find matches words whatever space joins them.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { NormalTypedSpaces, normaliseTypedText, normalTypedSpacesKey } from "@/features/editor/NormalTypedSpaces";
import { SearchReplace } from "@/features/editor/SearchReplace";

function makeEditor(html: string) {
  return new Editor({ extensions: [StarterKit, SearchReplace, NormalTypedSpaces], content: html });
}

/** Run the plugin's handleTextInput as the browser would on typing. */
function type(editor: Editor, pos: number, text: string) {
  const plugin = normalTypedSpacesKey.get(editor.state)!;
  const view = editor.view;
  const handled = plugin.props.handleTextInput!.call(plugin, view, pos, pos, text, () => view.state.tr);
  if (!handled) view.dispatch(view.state.tr.insertText(text, pos, pos));
}

describe("NormalTypedSpaces", () => {
  it("turns a typed NBSP into a normal space", () => {
    expect(normaliseTypedText("new\u00a0text\u00a0")).toBe("new text ");
    expect(normaliseTypedText("plain")).toBe("plain");
  });

  it("text typed with a browser NBSP is stored with a normal space", () => {
    const editor = makeEditor("<p>Pain</p>");
    type(editor, 5, "\u00a0");
    type(editor, 6, "relief");
    expect(editor.getText()).toBe("Pain relief");
    expect(editor.getText()).not.toContain("\u00a0");
  });

  it("leaves thin spaces from Insert / paste alone", () => {
    const editor = makeEditor("<p>10\u2009mg</p>");
    expect(editor.getText()).toBe("10\u2009mg");
  });
});

describe("Find matches any space between words", () => {
  it.each(["\u00a0", "\u2009", "\u202f", " "])("finds 'pain relief' joined by U+%s", (sp) => {
    const editor = makeEditor(`<p>Pain${sp}relief was reported.</p>`);
    editor.commands.setSearchTerm("Pain relief");
    expect((editor as any).storage.searchReplace.results).toHaveLength(1);
  });
});
