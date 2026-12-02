import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createComment,
  deleteComment,
  listComments,
  replyToComment,
  restoreComment,
  updateComment,
  type CommentRecord,
} from "@/api/comments";
import { useReviewStage, stageAuthor } from "./reviewStage";

const keyFor = (fileId: number | null) => ["comments", fileId] as const;

/**
 * One cache per file holding every comment, deleted ones included (the panel offers
 * Restore). The editor, the toolbar dialog and every page panel share it, so a comment
 * added in one place shows everywhere at once.
 */
function useAllComments<T>(fileId: number | null, select: (rows: CommentRecord[]) => T) {
  return useQuery({
    queryKey: keyFor(fileId),
    queryFn: () => listComments(fileId as number, { includeDeleted: true }),
    enabled: fileId != null,
    staleTime: 30_000,
    select,
  });
}

const liveOnly = (rows: CommentRecord[]) => rows.filter((c) => !c.deleted);
const everything = (rows: CommentRecord[]) => rows;

/** Live comments (not deleted), replies included. */
export function useCommentsQuery(fileId: number | null) {
  return useAllComments(fileId, liveOnly);
}

/** Live and deleted comments. */
export function useAllCommentsQuery(fileId: number | null) {
  return useAllComments(fileId, everything);
}

export function useCommentMutations(fileId: number | null, stageOverride?: string | null) {
  const qc = useQueryClient();
  // A page calls this above its own ReviewStageProvider, so it can pass the stage
  const ctxStage = useReviewStage();
  const stage = (stageOverride ?? ctxStage) as ReturnType<typeof useReviewStage>;
  const invalidate = () => qc.invalidateQueries({ queryKey: keyFor(fileId) });
  const upsert = (record: CommentRecord) =>
    qc.setQueryData<CommentRecord[]>(keyFor(fileId), (prev) => {
      if (!prev) return [record];
      const idx = prev.findIndex((c) => c.comment_uuid === record.comment_uuid);
      if (idx === -1) return [...prev, record];
      const next = prev.slice();
      next[idx] = record;
      return next;
    });

  const create = useMutation({
    mutationFn: ({ commentUuid, text }: { commentUuid: string; text: string }) =>
      createComment(fileId as number, commentUuid, text, stage),
    // Show it at once, signed with the stage name; the server row replaces it
    onMutate: ({ commentUuid, text }) => {
      const now = new Date().toISOString();
      upsert({
        comment_uuid: commentUuid, text, author_id: null, author_name: stageAuthor(stage) ?? "",
        created_at: now, updated_at: now, resolved: false, stage, origin: stage ? `page:${stage}` : "page",
      });
    },
    onSuccess: upsert,
    onError: invalidate,
  });

  const reply = useMutation({
    mutationFn: ({ parentUuid, text }: { parentUuid: string; text: string }) =>
      replyToComment(fileId as number, parentUuid, crypto.randomUUID(), text, stage),
    onSuccess: upsert,
    onError: invalidate,
  });

  const update = useMutation({
    mutationFn: ({
      commentUuid,
      text,
      resolved,
    }: {
      commentUuid: string;
      text?: string;
      resolved?: boolean;
    }) => updateComment(fileId as number, commentUuid, { text, resolved, stage }),
    onSuccess: upsert,
    onError: invalidate,
  });

  /** Soft delete: marks the comment and its replies deleted (restorable until export). */
  const remove = useMutation({
    mutationFn: ({ commentUuid }: { commentUuid: string }) => deleteComment(fileId as number, commentUuid, stage),
    onSuccess: (_data, vars) => {
      qc.setQueryData<CommentRecord[]>(keyFor(fileId), (prev) =>
        (prev ?? []).map((c) =>
          c.comment_uuid === vars.commentUuid || c.parent_uuid === vars.commentUuid
            ? { ...c, deleted: true, deleted_stage: stage }
            : c,
        ),
      );
    },
    onError: invalidate,
  });

  const restore = useMutation({
    mutationFn: ({ commentUuid }: { commentUuid: string }) => restoreComment(fileId as number, commentUuid, stage),
    onSuccess: () => invalidate(),
    onError: invalidate,
  });

  return { create, reply, update, remove, restore };
}
