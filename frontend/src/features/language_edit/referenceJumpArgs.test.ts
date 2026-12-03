/**
 * Static source-level regression guard: the "First Occurrence ·
 * Reference" click handlers on the flat-card AB02 / AB04 / AB03 cards
 * (``LanguageReviewPage.tsx``) MUST pass ``endOffset`` as the 3rd
 * argument to ``scrollEditorToParaIndex``.
 *
 * Why: ``scrollEditorToParaIndex`` dispatches the
 * ``referenceHighlightKey`` meta only when ``endOffset > startOffset``;
 * otherwise it dispatches ``null`` (clear). Historical bug (QA report):
 * the flat-card handlers passed only 2 args, collapsing to
 * ``clampedEnd === clampedStart`` and clearing the highlight. The
 * reviewer saw scroll-only, no amber paint. The group-card handler
 * (``AbbreviationGroupCard.tsx``) always passed 3 args, so grouped
 * findings worked — the bug surfaced ONLY on singleton AB cards (e.g.
 * BP where the document has one AB02 occurrence).
 *
 * This test is a byte-level assertion against the source file so a
 * refactor that accidentally drops ``refEndOffset`` fails loudly here
 * before shipping — rather than regressing the user-visible highlight.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const PAGE_SRC = readFileSync(
  resolve(__dirname, "../../pages/LanguageReviewPage.tsx"),
  "utf-8",
);

describe("LanguageReviewPage flat-card reference jump handlers", () => {
  it("AB02/AB04 flat-card jumpToReference passes refEndOffset to scrollEditorToParaIndex", () => {
    // Locate the AB02/AB04 flat-card reference block.
    const anchor = "(f.rule_id === 'AB02' || f.rule_id === 'AB04') && f.first_definition";
    const idx = PAGE_SRC.indexOf(anchor);
    expect(idx).toBeGreaterThan(-1);
    // Grab the next ~400 chars of source — the jump handler body.
    const slice = PAGE_SRC.slice(idx, idx + 1500);
    // Must compute an endOffset fallback for backward-compatible payloads.
    expect(slice).toMatch(/refEndOffset\s*=/);
    // Must pass 3 args: paraIndex, startOffset, endOffset.
    expect(slice).toMatch(
      /scrollEditorToParaIndex\(\s*ref\.para_index\s*,\s*ref\.start_offset\s*,\s*refEndOffset\s*\)/,
    );
    // Must NOT call with only 2 args.
    expect(slice).not.toMatch(
      /scrollEditorToParaIndex\(\s*ref\.para_index\s*,\s*ref\.start_offset\s*\)/,
    );
  });

  it("AB03 flat-card jumpToRelated passes refEndOffset to scrollEditorToParaIndex", () => {
    const anchor = "f.rule_id === 'AB03' && f.related_occurrence";
    const idx = PAGE_SRC.indexOf(anchor);
    expect(idx).toBeGreaterThan(-1);
    const slice = PAGE_SRC.slice(idx, idx + 1500);
    expect(slice).toMatch(/refEndOffset\s*=/);
    expect(slice).toMatch(
      /scrollEditorToParaIndex\(\s*ref\.para_index\s*,\s*ref\.start_offset\s*,\s*refEndOffset\s*\)/,
    );
    expect(slice).not.toMatch(
      /scrollEditorToParaIndex\(\s*ref\.para_index\s*,\s*ref\.start_offset\s*\)/,
    );
  });

  it("ALL call-sites of scrollEditorToParaIndex on reference-row click paths pass 3 args", () => {
    // Enumerate all scrollEditorToParaIndex call sites — none inside
    // a jump-to-reference click handler may use the 2-arg form.
    const callSites = PAGE_SRC.matchAll(
      /scrollEditorToParaIndex\(([^)]*)\)/g,
    );
    const twoArgSites: string[] = [];
    for (const m of callSites) {
      const args = m[1].split(",").map((s) => s.trim()).filter(Boolean);
      if (args.length === 2) {
        // Capture ±100 chars of context so a failure points at the
        // offending callsite, not just a count.
        const at = m.index ?? 0;
        twoArgSites.push(
          PAGE_SRC.slice(Math.max(0, at - 60), at + m[0].length + 60),
        );
      }
    }
    expect(twoArgSites).toEqual([]);
  });
});
