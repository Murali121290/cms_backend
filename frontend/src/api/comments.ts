import { apiClient } from "@/api/client";

/**
 * A comment on a file. Comments from the uploaded Word file (origin "word") keep their
 * author and date; comments added on a review page are signed with the stage name
 * (author_name "S4c_TE" …) and remember who wrote them (created_by_name). Replies carry
 * parent_uuid. Deleted comments stay restorable until export.
 */
export interface CommentRecord {
  comment_uuid: string;
  text: string;
  author_id: number | null;
  author_name: string;
  created_at: string;
  updated_at: string;
  resolved: boolean;
  parent_uuid?: string | null;
  origin?: string | null;
  stage?: string | null;
  created_by_name?: string | null;
  word_date?: string | null;
  deleted?: boolean;
  deleted_by_name?: string | null;
  deleted_stage?: string | null;
}

export interface CommentListResponse {
  comments: CommentRecord[];
}

export async function listComments(
  fileId: number,
  opts: { includeDeleted?: boolean } = {},
): Promise<CommentRecord[]> {
  const res = await apiClient.get<CommentListResponse>(`/files/${fileId}/comments`, {
    params: opts.includeDeleted ? { include_deleted: true } : undefined,
  });
  return res.data.comments ?? [];
}

export async function createComment(
  fileId: number,
  commentUuid: string,
  text: string,
  stage?: string | null,
): Promise<CommentRecord> {
  const res = await apiClient.post<CommentRecord>(`/files/${fileId}/comments`, {
    comment_uuid: commentUuid,
    text,
    stage: stage ?? null,
  });
  return res.data;
}

export async function replyToComment(
  fileId: number,
  parentUuid: string,
  replyUuid: string,
  text: string,
  stage?: string | null,
): Promise<CommentRecord> {
  const res = await apiClient.post<CommentRecord>(`/files/${fileId}/comments/${parentUuid}/replies`, {
    comment_uuid: replyUuid,
    text,
    stage: stage ?? null,
  });
  return res.data;
}

export async function updateComment(
  fileId: number,
  commentUuid: string,
  patch: { text?: string; resolved?: boolean; stage?: string | null },
): Promise<CommentRecord> {
  const res = await apiClient.patch<CommentRecord>(`/files/${fileId}/comments/${commentUuid}`, patch);
  return res.data;
}

/** Soft delete: the comment (and its replies) leaves the Word file on the next save. */
export async function deleteComment(fileId: number, commentUuid: string, stage?: string | null): Promise<void> {
  await apiClient.delete(`/files/${fileId}/comments/${commentUuid}`, {
    params: stage ? { stage } : undefined,
  });
}

export async function restoreComment(
  fileId: number,
  commentUuid: string,
  stage?: string | null,
): Promise<CommentRecord> {
  const res = await apiClient.post<CommentRecord>(`/files/${fileId}/comments/${commentUuid}/restore`, null, {
    params: stage ? { stage } : undefined,
  });
  return res.data;
}

export interface ReviewHistoryEvent {
  stage: string | null;
  stage_label: string;
  stage_author: string | null;
  action: string;
  comment_uuid: string | null;
  change_id: string | null;
  detail: string | null;
  user_name: string | null;
  at: string;
}

export async function getReviewHistory(fileId: number): Promise<ReviewHistoryEvent[]> {
  const res = await apiClient.get<{ events: ReviewHistoryEvent[] }>(`/files/${fileId}/review-history`);
  return res.data.events ?? [];
}
