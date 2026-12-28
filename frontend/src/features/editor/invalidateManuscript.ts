import type { QueryClient } from "@tanstack/react-query";

/**
 * The editor pages keep the same manuscript under two query keys:
 *   ["file-xhtml", id]       Technical / Language Review
 *   ["file-xhtml-runs", id]  Structuring / Reference Review
 * Both come from the same DOCX (and the same cached editor HTML on the server).
 * A save, an apply or an accept/reject on one page must refresh both, or the
 * other page keeps showing the document from before - and saving from there
 * would undo the other stage's tracked changes.
 */
const MANUSCRIPT_KEYS = new Set(["file-xhtml", "file-xhtml-runs"]);

export function invalidateManuscript(
  queryClient: QueryClient,
  fileId: number | string | null | undefined,
): Promise<void> {
  if (fileId === null || fileId === undefined || fileId === "") return Promise.resolve();
  const id = Number(fileId);
  return queryClient.invalidateQueries({
    predicate: (q) =>
      MANUSCRIPT_KEYS.has(String(q.queryKey[0])) && Number(q.queryKey[1]) === id,
  });
}
