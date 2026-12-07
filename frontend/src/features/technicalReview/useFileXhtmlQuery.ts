import { useQuery } from "@tanstack/react-query";

import { getFileXhtml } from "@/api/technicalReview";

export function useFileXhtmlQuery(fileId: number | null) {
  return useQuery({
    queryKey: ["file-xhtml", fileId],
    queryFn: () => getFileXhtml(fileId as number),
    enabled: fileId !== null,
    // Still refetched on mount and after saves (callers invalidate this key),
    // but not every time the browser window regains focus: the manuscript is
    // a large payload and re-downloading it on each tab switch was wasted work.
    staleTime: 0,
    refetchOnWindowFocus: false,
  });
}
