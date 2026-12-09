import { useQuery } from '@tanstack/react-query'

import { listChapterFolders } from '@/api/chapterFolders'

export const chapterFoldersKey = (projectId: number | null, chapterId: number | null) =>
  ['chapter-folders', projectId, chapterId] as const

/** Sub-folders of a chapter (all categories, flat list). Invalidate together with ['chapter-files', pid, cid]. */
export function useChapterFoldersQuery(projectId: number | null, chapterId: number | null) {
  return useQuery({
    queryKey: chapterFoldersKey(projectId, chapterId),
    queryFn: () => listChapterFolders(projectId as number, chapterId as number),
    enabled: !!projectId && !!chapterId,
    staleTime: 30_000,
  })
}
