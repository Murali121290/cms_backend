import { apiClient } from "@/api/client";
import { getDownloadFilename } from "@/utils/download";
import type {
  ChapterTimeReport,
  FileCheckoutResponse,
  FileDeleteResponse,
  FileLockActionResponse,
  FileLockSession,
  FileRecord,
  FileUploadResponse,
  FileVersionsResponse,
  LockState,
} from "@/types/api";

export interface GenerateFigurePdfResponse {
  status: "ok";
  file: FileRecord;
  figures_included: number;
}

export interface GenerateFigureAssessmentResponse {
  status: "ok";
  file: FileRecord;
  figures_included: number;
  /** "excel" when an uploaded client workbook drove the output, "images" when the
   *  legacy image-scanning fallback ran. */
  source: "excel" | "images";
  /** Rows parsed from the client workbook (0 on the images path). */
  parsed_row_count: number;
  /** Raw client headers not in the backend alias registry (preserved verbatim
   *  in the output xlsx and in the persisted assessment). */
  unmapped_columns: string[];
  /** Non-fatal parser warnings surfaced to the UI. */
  warnings: string[];
  /** art_assessments.id — present when the Excel path ran. */
  assessment_id: number | null;
}


export interface ParsedAssessmentRow {
  row_index: number;
  /** Canonical field name → verbatim Excel value (null when blank). */
  canonical: Record<string, string | null>;
  /** Raw client header → verbatim Excel value. Preserved even when the header
   *  is not in the backend alias registry. */
  unmapped: Record<string, string | null>;
}

export interface ParseAssessmentExcelResponse {
  status: "ok";
  file_id: number;
  filename: string;
  project_info_sheet: string | null;
  project_info: Record<string, string | null>;
  data_sheet_name: string | null;
  header_row_index: number | null;
  /** canonical field name → raw client header that matched. */
  canonical_columns: Record<string, string>;
  /** raw client headers whose names did not match the alias registry. */
  unmapped_columns: string[];
  rows: ParsedAssessmentRow[];
  warnings: string[];
}


// One parser for Content-Disposition (RFC 6266), shared with saveBlob().
export { getDownloadFilename };

export interface BulkDownloadProjectFilesPayload {
  chapter_ids: number[];
  categories: string[];
}

export async function bulkDownloadProjectFiles(
  projectId: number,
  payload: BulkDownloadProjectFilesPayload
) {
  const response = await apiClient.post<Blob>(
    `/projects/${projectId}/bulk-download`,
    payload,
    {
      responseType: "blob",
    }
  );

  const fallbackFilename = `project_${projectId}_bulk.zip`;
  const filename = getDownloadFilename(response.headers["content-disposition"], fallbackFilename);
  const rawMissing = response.headers["x-missing-count"];
  const missingCount = rawMissing ? parseInt(rawMissing, 10) : 0;

  return {
    blob: response.data,
    filename,
    missingCount,
  };
}

export async function downloadFile(fileId: number, fallbackFilename: string) {
  const response = await apiClient.get<Blob>(`/files/${fileId}/download`, {
    responseType: "blob",
  });

  return {
    blob: response.data,
    filename: getDownloadFilename(response.headers["content-disposition"], fallbackFilename),
  };
}

/** "Download with links": an .indd zipped with a Links/ folder built from the chapter's Art folder. */
export async function downloadIndesignPackage(fileId: number, inddFilename: string) {
  const response = await apiClient.get<Blob>(`/files/${fileId}/download`, {
    params: { package: 1 },
    responseType: "blob",
  });
  const stem = inddFilename.replace(/\.[^/.]+$/, "") || `file_${fileId}`;
  return {
    blob: response.data,
    filename: getDownloadFilename(response.headers["content-disposition"], `${stem}_package.zip`),
  };
}

export async function checkoutFile(fileId: number) {
  const response = await apiClient.post<FileCheckoutResponse>(`/files/${fileId}/checkout`);
  return response.data;
}

export async function cancelCheckout(fileId: number) {
  const response = await apiClient.delete<FileCheckoutResponse>(`/files/${fileId}/checkout`);
  return response.data;
}

// ── File locks: download with lock / check-in / admin release / time log ────

/** Take a download lock, then fetch the file. Throws (409) when someone else holds it. */
export async function downloadWithLock(fileId: number, fallbackFilename: string) {
  const lock = await apiClient.post<FileLockActionResponse>(`/files/${fileId}/download-with-lock`);
  const file = await downloadFile(fileId, fallbackFilename);
  return { ...file, lock: lock.data };
}

export interface FileChecksumCandidate {
  size: number;
  sha256: string;
}

export async function getFileChecksum(fileId: number) {
  const response = await apiClient.get<{
    file_id: number;
    size: number | null;
    sha256: string | null;
    candidates?: FileChecksumCandidate[];
  }>(`/files/${fileId}/checksum`);
  return response.data;
}

/** Upload the new version of a file you hold; releases the lock and records the time taken. */
export async function checkinFile(fileId: number, file: File, note?: string) {
  const formData = new FormData();
  formData.append("file", file);
  if (note) formData.append("note", note);
  const response = await apiClient.post<FileLockActionResponse>(`/files/${fileId}/checkin`, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return response.data;
}

export async function cancelFileLock(fileId: number) {
  const response = await apiClient.post<FileLockActionResponse>(`/files/${fileId}/lock/cancel`);
  return response.data;
}

export async function forceReleaseFileLock(fileId: number, note: string) {
  const response = await apiClient.post<FileLockActionResponse>(`/files/${fileId}/lock/force-release`, { note });
  return response.data;
}

export async function getFileLockSessions(fileId: number) {
  const response = await apiClient.get<{
    file_id: number;
    filename: string;
    version: number;
    lock: LockState;
    sessions: FileLockSession[];
  }>(`/files/${fileId}/lock-sessions`);
  return response.data;
}

export async function getChapterTimeReport(projectId: number, chapterId: number) {
  const response = await apiClient.get<ChapterTimeReport>(`/projects/${projectId}/chapters/${chapterId}/time-report`);
  return response.data;
}

export async function getActiveFileLocks(params?: { project_id?: number; chapter_id?: number }) {
  const response = await apiClient.get<{ is_admin: boolean; locks: FileLockSession[] }>(`/file-locks`, { params });
  return response.data;
}

export async function deleteFile(fileId: number) {
  const response = await apiClient.delete<FileDeleteResponse>(`/files/${fileId}`);
  return response.data;
}

export interface FileRenameResponse {
  file_id: number;
  filename: string;
  version: number;
}

/** Rename a file and keep its history: vN is archived under the old name, the renamed file becomes vN+1.
 *  Pass the base name only; the extension is kept. */
export async function renameFile(fileId: number, newName: string) {
  const response = await apiClient.patch<FileRenameResponse>(`/files/${fileId}/rename`, { new_name: newName });
  return response.data;
}

export async function uploadChapterFiles({
  projectId,
  chapterId,
  category,
  files,
  folderId,
}: {
  projectId: number;
  chapterId: number;
  category: string;
  files: File[];
  /** Upload into this chapter sub-folder (must be a folder of `category`). */
  folderId?: number | null;
}) {
  const formData = new FormData();
  formData.append("category", category);
  if (folderId != null) formData.append("folder_id", String(folderId));
  files.forEach((file) => {
    formData.append("files", file);
  });

  const response = await apiClient.post<FileUploadResponse>(
    `/projects/${projectId}/chapters/${chapterId}/files/upload`,
    formData,
    {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    },
  );
  return response.data;
}

export async function getFileVersions(fileId: number, limit = 50) {
  const response = await apiClient.get<FileVersionsResponse>(`/files/${fileId}/versions`, {
    params: { limit },
  });
  return response.data;
}


export async function downloadFileVersion(fileId: number, versionId: number, fallbackFilename: string) {
  const response = await apiClient.get<Blob>(`/files/${fileId}/versions/${versionId}/download`, {
    responseType: "blob",
  });

  return {
    blob: response.data,
    filename: getDownloadFilename(response.headers["content-disposition"], fallbackFilename),
  };
}

export async function generateFigurePdf(projectId: number, chapterId: number, fileId?: number) {
  const response = await apiClient.post<GenerateFigurePdfResponse>(
    `/projects/${projectId}/chapters/${chapterId}/generate-figure-pdf`,
    undefined,
    fileId != null ? { params: { file_id: fileId } } : undefined,
  );
  return response.data;
}

/** Copy Art track Input files into Art (Input keeps the originals). No ids = every Input file. */
export async function copyArtInputToArt(projectId: number, chapterId: number, fileIds?: number[]) {
  const response = await apiClient.post<{ copied: string[]; skipped: { filename: string; reason: string }[] }>(
    `/projects/${projectId}/chapters/${chapterId}/art-input/copy-to-art`,
    { file_ids: fileIds && fileIds.length ? fileIds : null },
  );
  return response.data;
}

export async function generateFigureAssessment(projectId: number, chapterId: number, fileId?: number) {
  const response = await apiClient.post<GenerateFigureAssessmentResponse>(
    `/projects/${projectId}/chapters/${chapterId}/generate-figure-assessment`,
    undefined,
    fileId != null ? { params: { file_id: fileId } } : undefined,
  );
  return response.data;
}

/**
 * Parse an uploaded Art Assessment workbook (read-only preview).
 *
 * The backend never mutates the file or the DB here — callers use this to
 * show the detected sheet, column mapping, warnings, and figure rows before
 * the user confirms "Generate Assessment" (Phase 4).
 */
export async function parseAssessmentExcel(
  projectId: number,
  chapterId: number,
  fileId: number,
) {
  const response = await apiClient.post<ParseAssessmentExcelResponse>(
    `/projects/${projectId}/chapters/${chapterId}/parse-assessment-excel`,
    undefined,
    { params: { file_id: fileId } },
  );
  return response.data;
}
