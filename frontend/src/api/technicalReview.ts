import { apiClient } from "@/api/client";
import type { TechnicalApplyResponse, TechnicalScanResponse, XhtmlSaveResponse } from "@/types/api";

export async function getTechnicalReview(
  fileId: number,
  stylesheetId?: number,
  options?: { rescan?: boolean; reload_rules?: boolean }
) {
  const query = new URLSearchParams();
  if (stylesheetId) query.set("stylesheet_id", String(stylesheetId));
  if (options?.rescan) query.set("rescan", "true");
  if (options?.reload_rules) query.set("reload_rules", "true");
  const params = query.toString() ? `?${query.toString()}` : "";
  const response = await apiClient.get<TechnicalScanResponse>(`/files/${fileId}/technical-review${params}`);
  return response.data;
}

export async function applyTechnicalReview(
  fileId: number,
  replacements: Record<string, string> | null,
  selectedFindings?: any[],
  highlightFindings?: any[]
) {
  const response = await apiClient.post<TechnicalApplyResponse>(
    `/files/${fileId}/technical-review/apply`,
    {
      replacements,
      selected_findings: selectedFindings,
      highlight_findings: highlightFindings
    },
  );
  return response.data;
}

export async function getFileXhtml(fileId: number) {
  const response = await apiClient.get<{ content: string; filename: string }>(
    `/files/${fileId}/xhtml`
  );
  return response.data;
}

/** Review stage of the saving page: new tracked changes / comments are signed S4c_<stage>. */
export interface ReviewSaveOptions {
  stage?: string | null;
  trackChanges?: boolean;
}

export async function saveFileXhtml(fileId: number, htmlContent: string, opts: ReviewSaveOptions = {}) {
  const response = await apiClient.post<XhtmlSaveResponse>(
    `/files/${fileId}/xhtml/save`,
    { html_content: htmlContent, stage: opts.stage ?? null, track_changes: opts.trackChanges ?? null }
  );
  return response.data;
}

/** Run-anchored XHTML for the formatting-preserving WYSIWYG editor. */
export async function getFileXhtmlRuns(fileId: number) {
  const response = await apiClient.get<{ content: string; filename: string }>(
    `/files/${fileId}/xhtml-runs`
  );
  return response.data;
}

/** Delta-patch save: applies only changed runs/marks back into a new DOCX version. */
export async function saveFileXhtmlRuns(fileId: number, htmlContent: string, opts: ReviewSaveOptions = {}) {
  const response = await apiClient.post<XhtmlSaveResponse>(
    `/files/${fileId}/xhtml-runs/save`,
    { html_content: htmlContent, stage: opts.stage ?? null, track_changes: opts.trackChanges ?? null }
  );
  return response.data;
}


// --- Accept / Ignore decisions kept on the server (survive saves, re-scans, reloads) ---
export interface TeDecisionItem {
  fingerprint: string;
  action: "ignored" | "applied";
  rule_id?: string;
  surface?: string;
  change_id?: string | null;
}

export async function recordTeDecisions(fileId: number, items: TeDecisionItem[]) {
  const response = await apiClient.post<{ decisions: Record<string, unknown> }>(
    `/files/${fileId}/technical-review/decisions`,
    { items },
  );
  return response.data;
}

export async function removeTeDecisions(fileId: number, fingerprints?: string[]) {
  const response = await apiClient.delete<{ decisions: Record<string, unknown> }>(
    `/files/${fileId}/technical-review/decisions`,
    { data: fingerprints ? { fingerprints } : undefined },
  );
  return response.data;
}

/** Re-run the Technical Edit rules on paragraphs as they stand in the editor (unsaved edits included). */
export async function recheckTeParagraphs(
  fileId: number,
  paragraphs: { para_index: number; text: string }[],
  stylesheetId?: number | null,
) {
  const response = await apiClient.post<{ findings: any[]; para_indexes: number[] }>(
    `/files/${fileId}/technical-review/recheck`,
    { paragraphs, stylesheet_id: stylesheetId ?? undefined },
  );
  return response.data;
}
