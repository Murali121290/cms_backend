/**
 * Review stage of the page that hosts the editor. New tracked changes and new comments
 * are signed with the stage name in the Word file (the person is recorded in the CMS):
 *
 *   Structuring           -> S4c_tagging
 *   Reference Validation  -> S4c_Reference
 *   Technical Review      -> S4c_TE
 *   Language Review       -> S4c_LE
 *
 * Mirrors app/core/review_stages.py.
 */
import { createContext, useContext, type ReactNode } from "react";

export type ReviewStage = "tagging" | "reference" | "te" | "le";

export const STAGE_AUTHOR: Record<ReviewStage, string> = {
  tagging: "S4c_tagging",
  reference: "S4c_Reference",
  te: "S4c_TE",
  le: "S4c_LE",
};

export const STAGE_LABEL: Record<ReviewStage, string> = {
  tagging: "Structuring",
  reference: "Reference Validation",
  te: "Technical Review",
  le: "Language Review",
};

/** Badge colour per stage (and for the manuscript author / anyone else). */
export const STAGE_COLOR: Record<ReviewStage | "other", string> = {
  tagging: "bg-violet-600",
  reference: "bg-cyan-700",
  te: "bg-orange-700",
  le: "bg-green-700",
  other: "bg-slate-500",
};

export function stageAuthor(stage: ReviewStage | null | undefined): string | null {
  return stage ? STAGE_AUTHOR[stage] : null;
}

/** Word author name for human/manual edits: "S4c_<first_name>" (fallback: username). */
export function humanAuthor(
  viewer?: { first_name?: string | null; username?: string | null } | null,
  fallback = "S4c_User",
): string {
  if (!viewer) return fallback;
  const raw = (viewer.first_name ?? "").trim() || (viewer.username ?? "").trim();
  if (!raw) return fallback;
  const clean = raw.replace(/\s+/g, "_");
  return clean.toLowerCase().startsWith("s4c_") ? clean : `S4c_${clean}`;
}

/** True when the author string is one of the automated/tool stage names (S4c_TE, S4c_LE, etc.). */
export function isToolAuthor(author: string | null | undefined): boolean {
  return stageOfAuthor(author) !== null;
}

/** "S4c_TE" -> "te"; null for the manuscript author or anyone else. */
export function stageOfAuthor(author: string | null | undefined): ReviewStage | null {
  const a = (author ?? "").trim().toLowerCase();
  for (const [k, v] of Object.entries(STAGE_AUTHOR)) {
    if (v.toLowerCase() === a) return k as ReviewStage;
  }
  return null;
}

const ReviewStageContext = createContext<ReviewStage | null>(null);

export function ReviewStageProvider({ stage, children }: { stage: ReviewStage; children: ReactNode }) {
  return <ReviewStageContext.Provider value={stage}>{children}</ReviewStageContext.Provider>;
}

export function useReviewStage(): ReviewStage | null {
  return useContext(ReviewStageContext);
}
