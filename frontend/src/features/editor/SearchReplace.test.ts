/**
 * Regression tests for the TipTap SearchReplace extension.
 *
 * Load-bearing case (Issue 1): a search phrase that spans multiple
 * text nodes — because inline marks like bold / italic / highlight /
 * tracked-changes split the text into separate runs — must still
 * be found. Previously the extension iterated each text node in
 * isolation and ran the regex against ``node.text``, so a phrase
 * split by marks produced zero matches (editor Find would show
 * ``1 of 1`` when the visible document contained two occurrences).
 *
 * The fix flattens every textblock's inline content into a string +
 * a per-character ProseMirror-position map and runs the regex
 * against the flat string. Match offsets translate back to real
 * positions via the map. No document content is modified.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import Highlight from "@tiptap/extension-highlight";
import { SearchReplace } from "@/features/editor/SearchReplace";

function makeEditor(html: string) {
  return new Editor({
    extensions: [
      SearchReplace,
      StarterKit.configure({ history: false } as any),
      Highlight,
    ],
    content: html,
  });
}

describe("SearchReplace — flat-text matching across inline marks", () => {
  it("finds a phrase split across two text nodes by a bold mark", () => {
    // "psychiatric-mental health " is plain; "nurse practitioner"
    // is bolded; ProseMirror stores them as two text nodes within
    // the same paragraph.
    const editor = makeEditor(
      '<p>The <strong>psychiatric-mental</strong> health nurse practitioner reviewed the chart.</p>' +
      '<p>Later, the psychiatric-mental health nurse practitioner updated the chart.</p>'
    );

    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(2);
  });

  it("finds a phrase split by highlight marks (language-editing decorations)", () => {
    const editor = makeEditor(
      '<p>The <mark>psychiatric-mental</mark> health nurse <mark>practitioner</mark> arrived.</p>'
    );
    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(1);
  });

  it("finds the same phrase across three different inline marks", () => {
    const editor = makeEditor(
      '<p><em>psychiatric-mental</em> <strong>health</strong> nurse <mark>practitioner</mark> described.</p>'
    );
    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(1);
  });

  it("match count equals occurrences visible in the document", () => {
    // Two separate paragraphs, each with the full phrase but split
    // by at least one inline mark. User reports "2 visible, Find
    // shows 1 of 1". After the fix the count must be 2 of 2.
    const editor = makeEditor(
      '<p>psychiatric-mental health <strong>nurse practitioner</strong> is educated.</p>' +
      '<p>The <em>Psychiatric-Mental Health</em> Nurse Practitioner (PMHNP) role is central.</p>'
    );
    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(2);
    // Each result's (from, to) maps to a real contiguous range.
    for (const r of storage.results) {
      expect(r.to).toBeGreaterThan(r.from);
    }
    expect(storage.activeIndex).toBe(0);
  });

  it("findNext / findPrev cycle through every occurrence", () => {
    const editor = makeEditor(
      '<p>psychiatric-mental health <strong>nurse</strong> practitioner one.</p>' +
      '<p>psychiatric-mental health <strong>nurse</strong> practitioner two.</p>' +
      '<p>psychiatric-mental health <strong>nurse</strong> practitioner three.</p>'
    );
    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(3);

    expect(storage.activeIndex).toBe(0);
    editor.commands.findNext();
    expect(storage.activeIndex).toBe(1);
    editor.commands.findNext();
    expect(storage.activeIndex).toBe(2);
    editor.commands.findNext();
    // Wraps around.
    expect(storage.activeIndex).toBe(0);
    editor.commands.findPrev();
    expect(storage.activeIndex).toBe(2);
  });

  it("finds literal match in plain text (no inline marks)", () => {
    const editor = makeEditor("<p>The nurse practitioner reviewed the chart.</p>");
    editor.commands.setSearchTerm("nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(1);
  });

  it("case-insensitive by default; case-sensitive toggle respects case", () => {
    const editor = makeEditor(
      '<p>The Nurse Practitioner and the nurse practitioner met.</p>'
    );
    editor.commands.setSearchTerm("nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(2);

    editor.commands.setCaseSensitive(true);
    editor.commands.setSearchTerm("nurse practitioner");
    expect(storage.results).toHaveLength(1);
  });

  it("wholeWord toggle anchors at word boundaries", () => {
    const editor = makeEditor(
      '<p>The practitioner and the practitioners both arrived.</p>'
    );
    editor.commands.setSearchTerm("practitioner");
    const storage = (editor as any).storage.searchReplace;
    // Without wholeWord, "practitioners" contains "practitioner" → 2 hits.
    expect(storage.results).toHaveLength(2);

    editor.commands.setWholeWord(true);
    editor.commands.setSearchTerm("practitioner");
    // With wholeWord, only the standalone "practitioner" matches.
    expect(storage.results).toHaveLength(1);
  });

  it("does not modify document content on search", () => {
    const before = "<p>The <strong>nurse</strong> practitioner reviewed the chart.</p>";
    const editor = makeEditor(before);
    editor.commands.setSearchTerm("nurse practitioner");
    expect(editor.getHTML()).toBe(before);
  });

  it("does not match across paragraph boundaries", () => {
    // The phrase is split across two <p> blocks. Phrases that cross
    // block boundaries are intentionally NOT matched — each paragraph
    // is its own flat-text scope.
    const editor = makeEditor(
      "<p>psychiatric-mental health</p><p>nurse practitioner</p>"
    );
    editor.commands.setSearchTerm("psychiatric-mental health nurse practitioner");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(0);
  });
});

/*
 * ---------------------------------------------------------------------
 * Scope / direction / pattern-preset extensions
 * ---------------------------------------------------------------------
 *
 * These tests pin the enhanced Find-in-Document feature: Find in
 * Selection, Search Direction, and Common Patterns. Each test uses
 * ONLY the extension's public commands + storage so a future refactor
 * that renames internal helpers but preserves the surface contract
 * does not have to touch these tests.
 */
describe("SearchReplace — scope filter (Find in Selection)", () => {
  it("restricts matches to the saved selection range", () => {
    const editor = makeEditor(
      "<p>nurse one</p><p>nurse two</p><p>nurse three</p>"
    );
    editor.commands.setSearchTerm("nurse");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(3);
    // Pick the middle paragraph's range directly off the 2nd match —
    // avoids hand-math over doc positions that varies with how the
    // parser chooses to shape block nodes.
    const midMatch = storage.results[1];
    const $mid = editor.state.doc.resolve(midMatch.from);
    const midStart = $mid.before($mid.depth);
    const midEnd = $mid.after($mid.depth);

    editor.commands.setSearchScope("selection", { from: midStart, to: midEnd });

    expect(storage.scope).toBe("selection");
    expect(storage.results).toHaveLength(1);
    expect(storage.results[0].from).toBeGreaterThanOrEqual(midStart);
    expect(storage.results[0].to).toBeLessThanOrEqual(midEnd);
  });

  it("falls back to document scope when selection is empty", () => {
    const editor = makeEditor("<p>alpha beta gamma</p>");
    editor.commands.setSearchTerm("alpha");
    // Caller passes no range AND no selection exists → should degrade
    // gracefully rather than hide every match.
    editor.commands.setSearchScope("selection");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.scope).toBe("document");
    expect(storage.results).toHaveLength(1);
  });

  it("returning to document scope restores the full match pool", () => {
    const editor = makeEditor(
      "<p>a</p><p>a</p><p>a</p>"
    );
    editor.commands.setSearchTerm("a");
    // Scope to a narrow range, then expand back to the whole document.
    editor.commands.setSearchScope("selection", { from: 1, to: 4 });
    const storage = (editor as any).storage.searchReplace;
    const scopedCount = storage.results.length;
    editor.commands.setSearchScope("document");
    expect(storage.scope).toBe("document");
    expect(storage.results.length).toBeGreaterThan(scopedCount);
  });
});

describe("SearchReplace — direction toggle", () => {
  it("defaults to forward with activeIndex 0 after a new search", () => {
    const editor = makeEditor(
      "<p>x</p><p>x</p><p>x</p>"
    );
    editor.commands.setSearchTerm("x");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.direction).toBe("forward");
    expect(storage.activeIndex).toBe(0);
  });

  it("switching to backward moves the active match to the last result", () => {
    const editor = makeEditor(
      "<p>x</p><p>x</p><p>x</p>"
    );
    editor.commands.setSearchTerm("x");
    editor.commands.setSearchDirection("backward");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.direction).toBe("backward");
    expect(storage.activeIndex).toBe(storage.results.length - 1);
  });

  it("flipping direction back to forward resets activeIndex to 0", () => {
    const editor = makeEditor("<p>x</p><p>x</p><p>x</p>");
    editor.commands.setSearchTerm("x");
    editor.commands.setSearchDirection("backward");
    editor.commands.setSearchDirection("forward");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.activeIndex).toBe(0);
  });
});

describe("SearchReplace — pattern presets", () => {
  it("multiple-spaces matches 2+ consecutive spaces only", () => {
    // HTML parsers collapse adjacent spaces, so build via JSON which
    // keeps the raw text node untouched.
    const editor = new Editor({
      extensions: [SearchReplace, StarterKit.configure({ history: false } as any)],
      content: {
        type: "doc",
        content: [
          { type: "paragraph", content: [{ type: "text", text: "one two" }] },
          { type: "paragraph", content: [{ type: "text", text: "three  four" }] },
          { type: "paragraph", content: [{ type: "text", text: "five   six" }] },
        ],
      },
    });
    editor.commands.applySearchPattern("multiple-spaces");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.regexMode).toBe(true);
    // Single-space "one two" skipped; the other two paragraphs match.
    expect(storage.results).toHaveLength(2);
  });

  it("repeated-words matches identical word pairs ignoring case", () => {
    const editor = makeEditor(
      "<p>the the quick brown</p><p>a fox The The jumped</p><p>no repeats here</p>"
    );
    editor.commands.applySearchPattern("repeated-words");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.regexMode).toBe(true);
    // Case-insensitive by default — both "the the" and "The The" count.
    expect(storage.results).toHaveLength(2);
  });

  it("tab-characters matches literal TAB characters", () => {
    const editor = new Editor({
      extensions: [SearchReplace, StarterKit.configure({ history: false } as any)],
      content: {
        type: "doc",
        content: [
          { type: "paragraph", content: [{ type: "text", text: "a\tb\tc" }] },
          { type: "paragraph", content: [{ type: "text", text: "no tabs" }] },
        ],
      },
    });
    editor.commands.applySearchPattern("tab-characters");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(2);
  });

  it("repeated-punctuation matches runs of the same punctuation", () => {
    const editor = makeEditor(
      "<p>wait!! then..</p><p>really???</p><p>ok.</p>"
    );
    editor.commands.applySearchPattern("repeated-punctuation");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.results).toHaveLength(3);
  });

  it("empty-paragraphs scans doc nodes, not text regex", () => {
    // Can't build empty <p> via setContent HTML (parser collapses them),
    // so build via JSON which keeps the paragraph nodes intact.
    const editor = new Editor({
      extensions: [SearchReplace, StarterKit.configure({ history: false } as any)],
      content: {
        type: "doc",
        content: [
          { type: "paragraph", content: [{ type: "text", text: "one" }] },
          { type: "paragraph" },
          { type: "paragraph", content: [{ type: "text", text: "two" }] },
          { type: "paragraph" },
        ],
      },
    });
    editor.commands.applySearchPattern("empty-paragraphs");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.emptyParagraphMode).toBe(true);
    expect(storage.results).toHaveLength(2);
  });

  it("a normal text search after empty-paragraphs resets the mode flag", () => {
    const editor = new Editor({
      extensions: [SearchReplace, StarterKit.configure({ history: false } as any)],
      content: {
        type: "doc",
        content: [
          { type: "paragraph" },
          { type: "paragraph", content: [{ type: "text", text: "two" }] },
        ],
      },
    });
    editor.commands.applySearchPattern("empty-paragraphs");
    editor.commands.setSearchTerm("two");
    const storage = (editor as any).storage.searchReplace;
    expect(storage.emptyParagraphMode).toBe(false);
    expect(storage.results).toHaveLength(1);
  });
});
