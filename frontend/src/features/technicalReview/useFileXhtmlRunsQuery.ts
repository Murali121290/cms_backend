import { useQuery } from "@tanstack/react-query";

import { getFileXhtmlRuns } from "@/api/technicalReview";

/** Fetches run-anchored XHTML (the delta-patch-compatible representation). */
export function useFileXhtmlRunsQuery(fileId: number | null) {
  return useQuery({
    queryKey: ["file-xhtml-runs", fileId],
    queryFn: () => getFileXhtmlRuns(fileId as number),
    enabled: fileId !== null,
    // Refetched whenever a page opens it: Technical / Language Review save the same
    // manuscript under ["file-xhtml"], and a 60 s cache here showed (and on save
    // overwrote) the document from before their tracked changes.
    staleTime: 0,
    refetchOnWindowFocus: false,
  });
}
