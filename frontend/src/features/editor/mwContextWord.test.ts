/**
 * Tests for the Merriam-Webster context-menu word extractor.
 *
 * The component itself is pointer-driven and harder to test without a
 * live TipTap view; the extraction logic is extracted here as pure
 * functions so we can pin the hard cases (punctuation at edges,
 * hyphenated compounds, possessives, Unicode letters) without any
 * ProseMirror scaffolding.
 */
import { describe, it, expect } from "vitest";

import {
  captionFor,
  pickWordAtOffset,
  stripSurroundingPunctuation,
} from "./mwContextWord";

describe("stripSurroundingPunctuation", () => {
  it("removes leading and trailing punctuation but keeps interior", () => {
    expect(stripSurroundingPunctuation(",hello.")).toBe("hello");
    expect(stripSurroundingPunctuation('"nurse\'s"')).toBe("nurse's");
    expect(stripSurroundingPunctuation("…state-of-the-art!")).toBe("state-of-the-art");
  });

  it("returns empty string for whitespace or punctuation-only input", () => {
    expect(stripSurroundingPunctuation("   ")).toBe("");
    expect(stripSurroundingPunctuation("---")).toBe("");
    expect(stripSurroundingPunctuation("")).toBe("");
  });

  it("preserves Unicode letters and diacritics", () => {
    expect(stripSurroundingPunctuation("(café)")).toBe("café");
    expect(stripSurroundingPunctuation("«naïveté»")).toBe("naïveté");
  });
});

describe("pickWordAtOffset", () => {
  it("returns the word containing the offset", () => {
    //  0123456789012345678
    //  The quick brown fox
    const text = "The quick brown fox";
    expect(pickWordAtOffset(text, 0)).toBe("The");
    expect(pickWordAtOffset(text, 2)).toBe("The");
    expect(pickWordAtOffset(text, 4)).toBe("quick"); // start of "quick"
    expect(pickWordAtOffset(text, 7)).toBe("quick");
    expect(pickWordAtOffset(text, 10)).toBe("brown");
    expect(pickWordAtOffset(text, 16)).toBe("fox");
  });

  it("handles offsets at word boundaries inclusively", () => {
    const text = "cat dog";
    // Offset 3 is the trailing edge of "cat" — inclusive boundary
    // matching picks it up so right-clicking just past a word still
    // targets that word.
    expect(pickWordAtOffset(text, 3)).toBe("cat");
    // Offset 4 is at the leading edge of "dog".
    expect(pickWordAtOffset(text, 4)).toBe("dog");
  });

  it("strips surrounding punctuation from the extracted word", () => {
    const text = "Hello, world!";
    // Click on the comma or the trailing space → no word.
    expect(pickWordAtOffset(text, 2)).toBe("Hello");
    expect(pickWordAtOffset(text, 9)).toBe("world");
    expect(pickWordAtOffset(text, 12)).toBe("world");
  });

  it("keeps hyphenated compounds intact", () => {
    const text = "The state-of-the-art tool";
    expect(pickWordAtOffset(text, 10)).toBe("state-of-the-art");
    expect(pickWordAtOffset(text, 15)).toBe("state-of-the-art");
  });

  it("keeps possessives with straight and curly apostrophes", () => {
    const straight = "the nurse's chart";
    const curly = "the nurse’s chart";
    expect(pickWordAtOffset(straight, 5)).toBe("nurse's");
    expect(pickWordAtOffset(curly, 5)).toBe("nurse’s");
  });

  it("returns empty for out-of-range or non-word offsets", () => {
    const text = "word";
    expect(pickWordAtOffset(text, -1)).toBe("");
    expect(pickWordAtOffset(text, 999)).toBe("");
    expect(pickWordAtOffset("   ", 1)).toBe("");
    expect(pickWordAtOffset("", 0)).toBe("");
  });

  it("handles Unicode letters, digits, and medical shorthand", () => {
    const text = "ALS patient; IgG4 levels";
    expect(pickWordAtOffset(text, 1)).toBe("ALS");
    expect(pickWordAtOffset(text, 13)).toBe("IgG4");
  });
});

describe("captionFor", () => {
  it("quotes the word and prefixes the action", () => {
    expect(captionFor("pneumonia")).toBe("Look up “pneumonia” in Merriam-Webster");
  });

  it("falls back to a generic label for the empty string", () => {
    expect(captionFor("")).toBe("Look up in Merriam-Webster");
  });

  it("truncates very long compounds so the menu stays narrow", () => {
    const long = "a".repeat(40);
    const out = captionFor(long);
    expect(out).toContain("…");
    // Full label template is "Look up “{<= 32}…” in Merriam-Webster"
    // → upper bound is 32 + fixed chrome.
    expect(out.length).toBeLessThanOrEqual(64);
    // And the displayed word MUST be clipped to the 32-char budget.
    expect(out).toContain("a".repeat(32) + "…");
    expect(out).not.toContain("a".repeat(33));
  });
});
