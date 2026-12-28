import { describe, expect, it } from "vitest";
import { QueryClient } from "@tanstack/react-query";

import { invalidateManuscript } from "./invalidateManuscript";

describe("invalidateManuscript", () => {
  it("marks both editor copies of the manuscript stale (string or number ids), nothing else", async () => {
    const qc = new QueryClient();
    qc.setQueryData(["file-xhtml", 5358], { content: "te/le copy" });
    qc.setQueryData(["file-xhtml-runs", 5358], { content: "structuring copy" });
    qc.setQueryData(["file-xhtml-runs", "5358"], { content: "structuring copy (string id)" });
    qc.setQueryData(["file-xhtml", 99], { content: "another file" });
    qc.setQueryData(["technical-review", 5358], { findings: [] });

    await invalidateManuscript(qc, "5358");

    const stale = (key: unknown[]) => qc.getQueryState(key)?.isInvalidated;
    expect(stale(["file-xhtml", 5358])).toBe(true);
    expect(stale(["file-xhtml-runs", 5358])).toBe(true);
    expect(stale(["file-xhtml-runs", "5358"])).toBe(true);
    expect(stale(["file-xhtml", 99])).toBe(false);
    expect(stale(["technical-review", 5358])).toBe(false);
  });

  it("does nothing without a file id", async () => {
    const qc = new QueryClient();
    qc.setQueryData(["file-xhtml", 1], {});
    await invalidateManuscript(qc, null);
    expect(qc.getQueryState(["file-xhtml", 1])?.isInvalidated).toBe(false);
  });
});
