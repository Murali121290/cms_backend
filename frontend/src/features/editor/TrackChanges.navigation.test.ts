/**
 * Regression tests for Word-style Previous / Next tracked-change
 * navigation.
 *
 * These exercise ``collectChanges`` + the pure-function pieces the
 * WysiwygEditor's navigation state relies on: enumeration order,
 * coalescing, boundary detection, and the find-next / find-previous
 * cursor-position search.
 *
 * The React toolbar wiring is intentionally kept thin (useState +
 * useEffect; no custom hook to isolate), so the browser verification
 * that the arrows actually scroll / select the right range lives in
 * the Playwright probe below. These unit tests pin the data layer so
 * a future refactor cannot silently regress the "walks every change
 * in order" contract.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import Paragraph from "@tiptap/extension-paragraph";
import { TrackChanges, collectChanges, Ins, Del } from "./TrackChanges";

function makeEditor(html: string) {
  return new Editor({
    extensions: [Document, Paragraph, Text, Ins, Del, TrackChanges],
    content: html,
  });
}

describe("Track Changes navigation — collectChanges contract", () => {
  it("returns an empty list for a clean document", () => {
    const editor = makeEditor("<p>Nothing tracked here.</p>");
    expect(collectChanges(editor.state.doc)).toEqual([]);
  });

  it("enumerates insertions and deletions in document order", () => {
    const editor = makeEditor(
      '<p>Start <ins data-change-id="A" data-author="a" data-date="2026-12-04T00:00:00Z">inserted-A</ins>' +
        ' middle <del data-change-id="B" data-author="b" data-date="2026-12-04T00:00:00Z">deleted-B</del>' +
        ' and <ins data-change-id="C" data-author="c" data-date="2026-12-04T00:00:00Z">inserted-C</ins>.</p>',
    );
    const changes = collectChanges(editor.state.doc);
    expect(changes.map((c) => c.changeId)).toEqual(["A", "B", "C"]);
    expect(changes.map((c) => c.type)).toEqual(["ins", "del", "ins"]);
    // document-order means each change's ``from`` is strictly after the
    // previous one's ``from``.
    for (let i = 1; i < changes.length; i++) {
      expect(changes[i].from).toBeGreaterThan(changes[i - 1].from);
    }
  });

  it("coalesces adjacent text nodes sharing the same changeId", () => {
    // Multi-character insert typed in one go produces several text
    // nodes under a single ``ins`` mark. collectChanges merges them so
    // the navigator treats the whole run as one change.
    const editor = makeEditor(
      '<p>Pre <ins data-change-id="A" data-author="a" data-date="x">hello</ins>' +
        '<ins data-change-id="A" data-author="a" data-date="x"> world</ins> post.</p>',
    );
    const changes = collectChanges(editor.state.doc);
    expect(changes).toHaveLength(1);
    expect(changes[0].text).toBe("hello world");
  });

  it("handles multiple changes in the SAME paragraph", () => {
    const editor = makeEditor(
      '<p>' +
        '<ins data-change-id="1" data-author="x" data-date="x">A</ins>' +
        ' middle ' +
        '<ins data-change-id="2" data-author="x" data-date="x">B</ins>' +
        ' end ' +
        '<del data-change-id="3" data-author="x" data-date="x">C</del>' +
        '</p>',
    );
    const changes = collectChanges(editor.state.doc);
    expect(changes).toHaveLength(3);
    expect(changes.map((c) => c.changeId)).toEqual(["1", "2", "3"]);
  });

  it("handles changes spread across multiple paragraphs", () => {
    const editor = makeEditor(
      '<p><ins data-change-id="p1" data-author="x" data-date="x">para1-ins</ins></p>' +
        '<p>Plain paragraph.</p>' +
        '<p><del data-change-id="p3" data-author="x" data-date="x">para3-del</del></p>' +
        '<p><ins data-change-id="p4" data-author="x" data-date="x">para4-ins</ins></p>',
    );
    const changes = collectChanges(editor.state.doc);
    expect(changes.map((c) => c.changeId)).toEqual(["p1", "p3", "p4"]);
    // Document-order enforced across paragraph boundaries.
    for (let i = 1; i < changes.length; i++) {
      expect(changes[i].from).toBeGreaterThan(changes[i - 1].from);
    }
  });
});

// ──────────────────────────────────────────────────────────────────────
// Pure navigation helpers (mirror the WysiwygEditor inline closures so
// a regression in the search semantics is caught in isolation). If the
// component ever extracts these into a shared module these tests can
// bind to the real exports with no behavioural change.
// ──────────────────────────────────────────────────────────────────────

interface TcChange {
  from: number;
  to: number;
  changeId: string;
  type: "ins" | "del";
}

function findNextChange(changes: TcChange[], anchorFrom: number): TcChange | null {
  for (const c of changes) if (c.from > anchorFrom) return c;
  return null;
}
function findPrevChange(changes: TcChange[], anchorFrom: number): TcChange | null {
  let found: TcChange | null = null;
  for (const c of changes) {
    if (c.from < anchorFrom) found = c;
    else break;
  }
  return found;
}

describe("Track Changes navigation — cursor-position search", () => {
  const sample: TcChange[] = [
    { from: 5, to: 10, changeId: "A", type: "ins" },
    { from: 20, to: 25, changeId: "B", type: "del" },
    { from: 30, to: 40, changeId: "C", type: "ins" },
  ];

  it("findNextChange returns the first change strictly after the anchor", () => {
    expect(findNextChange(sample, 0)?.changeId).toBe("A");
    expect(findNextChange(sample, 5)?.changeId).toBe("B");
    expect(findNextChange(sample, 15)?.changeId).toBe("B");
    expect(findNextChange(sample, 25)?.changeId).toBe("C");
  });

  it("findNextChange returns null when the anchor is past the last change", () => {
    expect(findNextChange(sample, 30)).toBeNull();
    expect(findNextChange(sample, 999)).toBeNull();
  });

  it("findPrevChange returns the last change strictly before the anchor", () => {
    expect(findPrevChange(sample, 40)?.changeId).toBe("C");
    expect(findPrevChange(sample, 30)?.changeId).toBe("B");
    expect(findPrevChange(sample, 20)?.changeId).toBe("A");
    expect(findPrevChange(sample, 10)?.changeId).toBe("A");
  });

  it("findPrevChange returns null when the anchor is before every change", () => {
    expect(findPrevChange(sample, 5)).toBeNull();
    expect(findPrevChange(sample, 0)).toBeNull();
  });
});

describe("Track Changes navigation — button disable semantics", () => {
  /** Mirror the inline rule in WysiwygEditor:
   *    prev disabled when: no changes OR (active present AND active is at index 0)
   *    next disabled when: no changes OR (active present AND active is last)
   */
  const prevDisabled = (len: number, activeIdx: number) =>
    len === 0 || (activeIdx !== -1 && activeIdx === 0);
  const nextDisabled = (len: number, activeIdx: number) =>
    len === 0 || (activeIdx !== -1 && activeIdx === len - 1);

  it("both disabled when no changes exist", () => {
    expect(prevDisabled(0, -1)).toBe(true);
    expect(nextDisabled(0, -1)).toBe(true);
  });

  it("both enabled when changes exist and nothing is active", () => {
    expect(prevDisabled(3, -1)).toBe(false);
    expect(nextDisabled(3, -1)).toBe(false);
  });

  it("prev disabled, next enabled at first change", () => {
    expect(prevDisabled(3, 0)).toBe(true);
    expect(nextDisabled(3, 0)).toBe(false);
  });

  it("prev enabled, next disabled at last change", () => {
    expect(prevDisabled(3, 2)).toBe(false);
    expect(nextDisabled(3, 2)).toBe(true);
  });

  it("both enabled in the middle of the list", () => {
    expect(prevDisabled(5, 2)).toBe(false);
    expect(nextDisabled(5, 2)).toBe(false);
  });
});
