/**
 * Tests for the Merriam-Webster URL helpers.
 *
 * The UI layer that calls these must NEVER leak the backend API key
 * (that key talks to ``dictionaryapi.com``, a DIFFERENT host). These
 * helpers return URLs for the public consumer site
 * ``merriam-webster.com`` — the two hosts are distinct and only the
 * public host is ever surfaced in the browser. Tests pin that
 * contract so a future refactor can't accidentally build a URL that
 * includes any secret.
 */
import { describe, it, expect } from "vitest";
import { mwDictionaryUrl, mwSearchUrl } from "./mwUrl";

describe("mwDictionaryUrl", () => {
  it("returns a well-formed dictionary URL for a plain word", () => {
    expect(mwDictionaryUrl("receipt")).toBe(
      "https://www.merriam-webster.com/dictionary/receipt",
    );
  });

  it("encodes special characters so the URL is always valid", () => {
    // Space → %20; non-ASCII preserved via encodeURIComponent.
    // Apostrophe (U+0027) is left literal — RFC 3986 permits it in a
    // path segment and ``encodeURIComponent`` does not encode it; MW
    // handles both ``nurse's`` and ``nurse%27s`` correctly.
    expect(mwDictionaryUrl("nurse's")).toBe(
      "https://www.merriam-webster.com/dictionary/nurse's",
    );
    expect(mwDictionaryUrl("ad hoc")).toBe(
      "https://www.merriam-webster.com/dictionary/ad%20hoc",
    );
    expect(mwDictionaryUrl("café")).toBe(
      "https://www.merriam-webster.com/dictionary/caf%C3%A9",
    );
  });

  it("strips surrounding whitespace before encoding", () => {
    expect(mwDictionaryUrl("  word  ")).toBe(
      "https://www.merriam-webster.com/dictionary/word",
    );
  });

  it("returns null for empty / whitespace-only / nullish input", () => {
    expect(mwDictionaryUrl("")).toBeNull();
    expect(mwDictionaryUrl("   ")).toBeNull();
    expect(mwDictionaryUrl(null)).toBeNull();
    expect(mwDictionaryUrl(undefined)).toBeNull();
  });

  it("escapes characters that could inject query / path separators", () => {
    // Slash, question mark, hash — all must be percent-encoded so the
    // host interprets the whole payload as a single path segment.
    expect(mwDictionaryUrl("foo/bar")).toBe(
      "https://www.merriam-webster.com/dictionary/foo%2Fbar",
    );
    expect(mwDictionaryUrl("foo?bar")).toBe(
      "https://www.merriam-webster.com/dictionary/foo%3Fbar",
    );
    expect(mwDictionaryUrl("foo#bar")).toBe(
      "https://www.merriam-webster.com/dictionary/foo%23bar",
    );
  });

  it("never contains the API key host or key placeholder shape", () => {
    // Defensive — guards against a copy-paste refactor that accidentally
    // mixes the public consumer URL with the developer API URL.
    const url = mwDictionaryUrl("anything") ?? "";
    expect(url).not.toContain("dictionaryapi.com");
    expect(url).not.toContain("key=");
  });
});

describe("mwSearchUrl", () => {
  it("returns a well-formed search URL", () => {
    expect(mwSearchUrl("receipt")).toBe(
      "https://www.merriam-webster.com/search?query=receipt",
    );
  });

  it("encodes characters safely into the query string", () => {
    expect(mwSearchUrl("ad hoc")).toBe(
      "https://www.merriam-webster.com/search?query=ad%20hoc",
    );
    expect(mwSearchUrl("foo&bar=baz")).toBe(
      "https://www.merriam-webster.com/search?query=foo%26bar%3Dbaz",
    );
  });

  it("returns null for empty-ish input", () => {
    expect(mwSearchUrl("")).toBeNull();
    expect(mwSearchUrl("   ")).toBeNull();
    expect(mwSearchUrl(null)).toBeNull();
  });
});
