import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges } from "@/features/editor/TrackChanges";
import { SearchReplace } from "@/features/editor/SearchReplace";
import { trackedReplace } from "@/features/editor/trackedReplace";
import { humanAuthor, isToolAuthor, stageAuthor } from "@/features/editor/reviewStage";

function makeEditor(html: string) {
  return new Editor({
    extensions: [
      TrackChanges,
      SearchReplace,
      StarterKit.configure({ history: false } as any),
    ],
    content: html,
  });
}

describe("humanAuthor and isToolAuthor", () => {
  it("formats S4c_<first_name> and falls back to username", () => {
    expect(humanAuthor({ first_name: "Murali", username: "murali.b" })).toBe("S4c_Murali");
    expect(humanAuthor({ first_name: "  Mary Jane ", username: "mj" })).toBe("S4c_Mary_Jane");
    expect(humanAuthor({ first_name: "", username: "alex" })).toBe("S4c_alex");
    expect(humanAuthor({ first_name: "S4c_Jane", username: "jane" })).toBe("S4c_Jane");
    expect(humanAuthor(null)).toBe("S4c_User");
  });

  it("distinguishes tool authors from human and manuscript authors", () => {
    expect(isToolAuthor("S4c_TE")).toBe(true);
    expect(isToolAuthor("S4c_LE")).toBe(true);
    expect(isToolAuthor("S4c_tagging")).toBe(true);
    expect(isToolAuthor("S4c_Reference")).toBe(true);
    expect(isToolAuthor("S4c_Murali")).toBe(false);
    expect(isToolAuthor("Dr. Smith")).toBe(false);
  });
});

describe("Tool vs. Human tracked changes in editor", () => {
  it("SearchReplace.replaceCurrent stamps human author and keeps del+ins when TC is ON", () => {
    const editor = makeEditor("<p>The <strong>patients</strong> improved.</p>");
    (editor as any).storage.trackChanges.enabled = true;
    (editor as any).storage.trackChanges.author = "S4c_Murali";

    editor.commands.setSearchTerm("patients");
    editor.commands.replaceCurrent("participants");

    const html = editor.getHTML();
    expect(html).toMatch(/<del[^>]*data-author="S4c_Murali"[^>]*><strong>patients<\/strong><\/del>/);
    expect(html).toMatch(/<ins[^>]*data-author="S4c_Murali"[^>]*><strong>participants<\/strong><\/ins>/);
    expect(html).toContain("<strong>");
  });

  it("SearchReplace.replaceAll supports empty replacement (tracked deletion) under human author", () => {
    const editor = makeEditor("<p>Alpha foo and beta foo.</p>");
    (editor as any).storage.trackChanges.enabled = true;
    (editor as any).storage.trackChanges.author = "S4c_Jane";

    editor.commands.setSearchTerm("foo");
    editor.commands.replaceAll("");

    const html = editor.getHTML();
    const dels = html.match(/<del[^>]*data-author="S4c_Jane"[^>]*>foo<\/del>/g) ?? [];
    expect(dels).toHaveLength(2);
  });

  it("SearchReplace performs plain swap when TC is OFF", () => {
    const editor = makeEditor("<p>The patients improved.</p>");
    (editor as any).storage.trackChanges.enabled = false;
    (editor as any).storage.trackChanges.author = "S4c_Murali";

    editor.commands.setSearchTerm("patients");
    editor.commands.replaceCurrent("participants");

    const html = editor.getHTML();
    expect(html).not.toContain("<del");
    expect(html).not.toContain("<ins");
    expect(html).toContain("participants");
  });

  it("keeps tool edits (S4c_TE) separate from adjacent human typing (S4c_Murali)", () => {
    const editor = makeEditor("<p>25 percent</p>");
    const store = (editor as any).storage.trackChanges;
    store.enabled = true;
    store.author = "S4c_Murali";

    const tr = editor.state.tr;
    trackedReplace(tr, editor.schema, 1, 11, "25%", {
      track: true,
      author: stageAuthor("te")!,
      changeId: "te-1",
    });
    editor.view.dispatch(tr);

    // Human types right after the S4c_TE insertion
    editor.commands.setTextSelection({ from: 14, to: 14 });
    editor.commands.insertContent(" today");

    const html = editor.getHTML();
    expect(html).toMatch(/<del[^>]*data-author="S4c_TE"[^>]*>25 percent<\/del>/);
    expect(html).toMatch(/<ins[^>]*data-author="S4c_TE"[^>]*>25%<\/ins>/);
    expect(html).toMatch(/<ins[^>]*data-author="S4c_Murali"[^>]*> today<\/ins>/);
  });
});
