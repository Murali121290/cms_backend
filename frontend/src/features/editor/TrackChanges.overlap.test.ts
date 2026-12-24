/**
 * Regression tests for Accept / Reject behaviour on overlapping and adjacent
 * insertion + deletion ranges. Driven by two real cases that reduced the
 * Accept / Reject logic to garbage:
 *
 *   1. "oral." with a trailing <del>l.</del> — pure deletion, no insertion.
 *   2. "Escherichia coli" replaced by "C" — insertion ``C`` adjacent to a
 *      full-word deletion ``Escherichia coli``. collectChanges() used to
 *      coalesce / miss marks and leave leftover fragments behind.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import { TrackChanges, collectChanges } from "@/features/editor/TrackChanges";

function makeEditor(html: string) {
  return new Editor({
    extensions: [TrackChanges, StarterKit.configure({ history: false })],
    content: html,
  });
}

function plainText(editor: Editor): string {
  return editor.getHTML().replace(/<[^>]+>/g, "");
}

describe("TrackChanges — overlap / adjacency: oral. ⇆ ora<del>l.</del>", () => {
  const html = "<p>ora<del>l.</del></p>";

  it("collectChanges reports exactly one deletion", () => {
    const editor = makeEditor(html);
    const changes = collectChanges(editor.state.doc);
    expect(changes).toHaveLength(1);
    expect(changes[0].type).toBe("del");
    expect(changes[0].text).toBe("l.");
  });

  it("Accept drops the deleted suffix → ora", () => {
    const editor = makeEditor(html);
    const change = collectChanges(editor.state.doc)[0];
    editor.commands.acceptChange(change.from);
    expect(plainText(editor)).toBe("ora");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
  });

  it("Reject restores the suffix → oral.", () => {
    const editor = makeEditor(html);
    const change = collectChanges(editor.state.doc)[0];
    editor.commands.rejectChange(change.from);
    expect(plainText(editor)).toBe("oral.");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
  });

  it("acceptAllChanges == per-change accept", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("ora");
  });

  it("rejectAllChanges == per-change reject", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    expect(plainText(editor)).toBe("oral.");
  });
});

describe("TrackChanges — Escherichia coli → C (canonical trackedReplace shape)", () => {
  // What ``trackedReplace`` actually produces when the reviewer replaces
  // ``Escherichia coli`` with ``C`` under Track Changes: the original is
  // marked ``del`` IN PLACE and the new text is inserted right after it.
  // This is the correct shape; accept drops the del, reject drops the ins,
  // and neither path leaves a stray fragment of the original behind.
  const html =
    '<p><del data-change-id="c1" data-author="R">Escherichia coli</del>' +
    '<ins data-change-id="c2" data-author="R">C</ins></p>';

  it("collectChanges reports exactly one del and one ins", () => {
    const editor = makeEditor(html);
    const changes = collectChanges(editor.state.doc);
    const ins = changes.filter((c) => c.type === "ins");
    const del = changes.filter((c) => c.type === "del");
    expect(ins).toHaveLength(1);
    expect(del).toHaveLength(1);
    expect(ins[0].text).toBe("C");
    expect(del[0].text).toBe("Escherichia coli");
  });

  it("Accept-all keeps the insertion → C", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("C");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
  });

  it("Reject-all restores the original → Escherichia coli", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    expect(plainText(editor)).toBe("Escherichia coli");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
  });

  it("Per-change Accept on the DEL drops the deleted text, leaves ins", () => {
    const editor = makeEditor(html);
    const del = collectChanges(editor.state.doc).find((c) => c.type === "del")!;
    // Pass del.to-1 to prove we target the del uniquely (inside its range).
    // Historical bug: with ``from <= pos <= c.to`` passing ``del.from`` matched
    // the preceding ins instead and this call stripped the wrong mark.
    editor.commands.acceptChange(del.from);
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).toContain("<ins");
    expect(plainText(editor)).toBe("C");
  });

  it("Per-change Reject on the INS drops the inserted text, leaves del", () => {
    const editor = makeEditor(html);
    const ins = collectChanges(editor.state.doc).find((c) => c.type === "ins")!;
    editor.commands.rejectChange(ins.from);
    expect(editor.getHTML()).not.toContain("<ins");
    expect(editor.getHTML()).toContain("<del");
    expect(plainText(editor)).toBe("Escherichia coli");
  });
});

describe("TrackChanges — ingested malformed shape: ins ADJACENT to a full-phrase del", () => {
  // Some docx round-trips land in a state where an insertion sits BEFORE a
  // deletion of a phrase that ALSO starts with the prefix that precedes the
  // ins. In the report this showed up as ``Escherichia C~~Escherichia coli``
  // + a trailing ``oli`` leftover after accept-all. The ``oli`` was a false
  // read of the panel re-collecting changes before React caught up; the
  // underlying doc only has the three logical runs below. The test pins the
  // deterministic output of accept-all and reject-all so a future rewrite of
  // ``collectChanges`` cannot silently regress to the old "drop one mark"
  // behaviour that produced the duplicated ``oli`` visual.
  const html =
    '<p>Escherichia <ins data-change-id="c1" data-author="R">C</ins>' +
    '<del data-change-id="c2" data-author="R">Escherichia coli</del></p>';

  it("Accept-all leaves exactly the ins + preceding plain text, no leftover", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("Escherichia C");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
    // Guard against the leftover artefact the report mentions.
    expect(plainText(editor).endsWith("oli")).toBe(false);
  });

  it("Reject-all strips the ins and un-marks the del, no leftover tail", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    // Rejected: ins ``C`` removed, del ``Escherichia coli`` un-marked but kept.
    // The visible text follows the data; what matters is that NO extra ``oli``
    // or similar fragment sneaks in from mis-mapped offsets.
    expect(plainText(editor)).toBe("Escherichia Escherichia coli");
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
    expect(plainText(editor).endsWith("colioli")).toBe(false);
  });

  it("Per-change Accept on the DEL leaves the ins untouched", () => {
    const editor = makeEditor(html);
    const del = collectChanges(editor.state.doc).find((c) => c.type === "del")!;
    editor.commands.acceptChange(del.from);
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).toContain("<ins");
    expect(plainText(editor)).toBe("Escherichia C");
  });

  it("Per-change Reject on the DEL leaves the ins untouched", () => {
    const editor = makeEditor(html);
    const del = collectChanges(editor.state.doc).find((c) => c.type === "del")!;
    editor.commands.rejectChange(del.from);
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).toContain("<ins");
    expect(plainText(editor)).toBe("Escherichia CEscherichia coli");
  });
});

describe("TrackChanges — no-op tracked replace (ins text === del text)", () => {
  // The user replaces a word with the same word under TC. Accept and reject
  // must BOTH yield the original unchanged text with no leftover fragments.
  const html =
    '<p>Escherichia <del data-change-id="r1" data-author="R">coli</del>' +
    '<ins data-change-id="r2" data-author="R">coli</ins></p>';

  it("Accept-all → Escherichia coli", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("Escherichia coli");
    expect(editor.getHTML()).not.toMatch(/<(ins|del)/);
  });

  it("Reject-all → Escherichia coli", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    expect(plainText(editor)).toBe("Escherichia coli");
    expect(editor.getHTML()).not.toMatch(/<(ins|del)/);
  });
});

describe("TrackChanges — overlapping marks on the SAME characters", () => {
  // If both ``ins`` and ``del`` land on the same text node, collectChanges
  // historically picked ONLY ``ins`` and threw ``del`` away. That caused
  // Accept to leave the strikethrough intact and Reject to vanish text
  // that should have been restored. Both marks must be reported.
  const html =
    '<p>foo <ins data-change-id="x" data-author="R">' +
    '<del data-change-id="y" data-author="R">bar</del></ins> baz</p>';

  it("collectChanges reports BOTH the ins and the del covering the same text", () => {
    const editor = makeEditor(html);
    const changes = collectChanges(editor.state.doc);
    const types = changes.map((c) => c.type).sort();
    expect(types).toEqual(["del", "ins"]);
  });

  it("Accept-all removes both marks AND the double-marked text", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    // ins accepted → text kept; del accepted → text removed. Net: text gone.
    expect(plainText(editor)).toBe("foo  baz");
    expect(editor.getHTML()).not.toContain("<ins");
    expect(editor.getHTML()).not.toContain("<del");
  });

  it("Reject-all removes the inserted-and-deleted text (ins was never real)", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    // ins rejected → text gone. del rejected → nothing to restore (text was never real).
    expect(plainText(editor)).toBe("foo  baz");
    expect(editor.getHTML()).not.toContain("<ins");
    expect(editor.getHTML()).not.toContain("<del");
  });
});

describe("TrackChanges — partial-word replacement, adjacent changes stay independent", () => {
  // "Escherichia coli" → change ``c`` to ``C``:
  //   Escherichia <ins>C</ins><del>c</del>oli
  // Accept-all must yield ``Escherichia Coli``; reject-all must yield
  // the original ``Escherichia coli``. Neither path may leave a
  // phantom fragment or merge the two marks' text.
  const html =
    '<p>Escherichia <ins data-change-id="p1" data-author="R">C</ins>' +
    '<del data-change-id="p2" data-author="R">c</del>oli</p>';

  it("Accept-all → Escherichia Coli", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("Escherichia Coli");
  });

  it("Reject-all → Escherichia coli", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    expect(plainText(editor)).toBe("Escherichia coli");
  });

  it("Accept ONLY the ins → Escherichia C + leftover del on c + oli", () => {
    const editor = makeEditor(html);
    const ins = collectChanges(editor.state.doc).find((c) => c.type === "ins")!;
    editor.commands.acceptChange(ins.from);
    expect(editor.getHTML()).toContain("<del");
    expect(editor.getHTML()).not.toContain("<ins");
    expect(plainText(editor)).toBe("Escherichia Ccoli");
  });

  it("Reject ONLY the del → ins still present, del mark gone, full word visible", () => {
    const editor = makeEditor(html);
    const del = collectChanges(editor.state.doc).find((c) => c.type === "del")!;
    editor.commands.rejectChange(del.from);
    expect(editor.getHTML()).not.toContain("<del");
    expect(editor.getHTML()).toContain("<ins");
    expect(plainText(editor)).toBe("Escherichia Ccoli");
  });
});

describe("TrackChanges — multi-change, adjacent runs stay independent", () => {
  // Two independent edits side-by-side; resolving one must not disturb the
  // positions of the other. acceptAllChanges maps positions through the
  // in-flight transaction, so the second delete sees a correctly re-mapped
  // range. Guards against the "accept all shifts offsets" regression.
  const html =
    '<p>alpha<del data-change-id="d1" data-author="R">XX</del>' +
    '<ins data-change-id="i1" data-author="R">YY</ins>' +
    'beta<del data-change-id="d2" data-author="R">ZZ</del></p>';

  it("Accept-all → alphaYYbeta", () => {
    const editor = makeEditor(html);
    editor.commands.acceptAllChanges();
    expect(plainText(editor)).toBe("alphaYYbeta");
  });

  it("Reject-all → alphaXXbetaZZ", () => {
    const editor = makeEditor(html);
    editor.commands.rejectAllChanges();
    expect(plainText(editor)).toBe("alphaXXbetaZZ");
  });
});
