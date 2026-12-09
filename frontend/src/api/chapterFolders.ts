import { apiClient } from "@/api/client";

/** A user-created folder inside a chapter's category folder (Manuscript, XML, InDesign, Proof, Final delivery…). */
export interface ChapterFolder {
  id: number;
  chapter_id: number;
  /** Normalized backend category: Manuscript | Art | InDesign | Proof | XML | Misc */
  category: string;
  parent_id: number | null;
  name: string;
  file_count: number;
  folder_count: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ChapterFoldersResponse {
  folders: ChapterFolder[];
  can_write: boolean;
}

export interface MoveFilesResult {
  file_id: number;
  filename: string;
  status: "moved" | "refused";
  folder_id?: number | null;
  code?: string;
  message?: string | null;
}

export interface MoveFilesResponse {
  folder_id: number | null;
  moved: number;
  refused: number;
  results: MoveFilesResult[];
}

const base = (projectId: number, chapterId: number) => `/projects/${projectId}/chapters/${chapterId}`;

export async function listChapterFolders(projectId: number, chapterId: number) {
  const res = await apiClient.get<ChapterFoldersResponse>(`${base(projectId, chapterId)}/folders`);
  return res.data;
}

export async function createChapterFolder(
  projectId: number,
  chapterId: number,
  body: { category: string; name: string; parent_id?: number | null },
) {
  const res = await apiClient.post<ChapterFolder>(`${base(projectId, chapterId)}/folders`, body);
  return res.data;
}

/** Rename and/or move a folder. Pass `parent_id: null` to move it to the category top level. */
export async function updateChapterFolder(
  projectId: number,
  chapterId: number,
  folderId: number,
  body: { name?: string; parent_id?: number | null },
) {
  const res = await apiClient.patch<ChapterFolder>(`${base(projectId, chapterId)}/folders/${folderId}`, body);
  return res.data;
}

/** Only empty folders can be deleted (409 FOLDER_NOT_EMPTY otherwise). */
export async function deleteChapterFolder(projectId: number, chapterId: number, folderId: number) {
  await apiClient.delete(`${base(projectId, chapterId)}/folders/${folderId}`);
}

/** Move files into a folder, or back to the category top level with `folderId = null`. */
export async function moveChapterFiles(projectId: number, chapterId: number, fileIds: number[], folderId: number | null) {
  const res = await apiClient.post<MoveFilesResponse>(`${base(projectId, chapterId)}/files/move`, {
    file_ids: fileIds,
    folder_id: folderId,
  });
  return res.data;
}
