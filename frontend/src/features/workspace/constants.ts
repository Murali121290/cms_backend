import type { CustodyStatus, Priority } from "./types";

export const DASHBOARD_QUERY_KEY = "workspace-dashboard";
export const SCHEDULE_QUERY_KEY = "workspace-schedule";
export const COMPLETED_WINDOW_DAYS = 30;
export const REFETCH_INTERVAL_MS = 60_000;

/** KRA ring bands (Phase 6 replaces these with per-role settings from Role Master). */
export const KRA_GREEN_FROM = 90;
export const KRA_AMBER_FROM = 80;

/** Open tasks per person before the workload bar turns red. */
export const WORKLOAD_CAPACITY = 4;

export const PRIORITIES: Priority[] = ["Normal", "High", "Urgent"];
export const PRIORITY_RANK: Record<string, number> = { Urgent: 0, High: 1, Normal: 2 };

export type Tone = "warn" | "accent" | "violet" | "ok" | "muted" | "bad";

export interface CustodyMeta {
  label: string;
  short: string;
  tone: Tone;
  hint: string;
}

export const CUSTODY: Record<CustodyStatus, CustodyMeta> = {
  unassigned: { label: "Unassigned", short: "Unassigned", tone: "warn", hint: "Arrived from the previous stage. Assign someone." },
  in_progress: { label: "In progress", short: "In progress", tone: "accent", hint: "Being worked on by your team." },
  // Internal value stays returned_for_review; the chapter is with its QA person (or the stage owner when none is set).
  returned_for_review: { label: "Assigned to QA", short: "With QA", tone: "violet", hint: "Handed back — with the QA person. Approve or send back." },
  qa_approved: { label: "Ready to move", short: "Ready", tone: "ok", hint: "QA approved. Move to the next stage." },
  transitioned: { label: "Completed", short: "Completed", tone: "muted", hint: "" },
};

export const BOARD_COLUMNS: CustodyStatus[] = ["unassigned", "in_progress", "returned_for_review", "qa_approved"];

/** Tailwind classes per tone (badge background + text; dot colour; solid bar colour). */
export const TONE_CLASSES: Record<Tone, { badge: string; dot: string; bar: string; border: string }> = {
  warn: { badge: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200", dot: "bg-amber-500", bar: "bg-amber-500", border: "border-l-amber-500" },
  accent: { badge: "bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-200", dot: "bg-blue-500", bar: "bg-blue-600", border: "border-l-blue-500" },
  violet: { badge: "bg-violet-100 text-violet-800 dark:bg-violet-900/40 dark:text-violet-200", dot: "bg-violet-500", bar: "bg-violet-600", border: "border-l-violet-500" },
  ok: { badge: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200", dot: "bg-emerald-500", bar: "bg-emerald-600", border: "border-l-emerald-500" },
  muted: { badge: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300", dot: "bg-slate-400", bar: "bg-slate-400", border: "border-l-slate-400" },
  bad: { badge: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200", dot: "bg-red-500", bar: "bg-red-600", border: "border-l-red-500" },
};

export type WorkspaceTab = "board" | "queue" | "schedule" | "team";
export const TABS: WorkspaceTab[] = ["board", "queue", "schedule", "team"];

export type StatusFilter = "all" | CustodyStatus | "delayed" | "done";

export const HANDBACK_MIN_NOTES = 15;
export const REWORK_MIN_NOTES = 5;

/** Generic hand-back checklist (stages without their own list in Stage Management). Mirrors the server. */
export const HANDBACK_CHECKLIST = [
  "Track changes reviewed and clean",
  "Author queries inserted and numbered",
  "Style sheet updated with new decisions",
] as const;
export const GENERIC_CHECKLIST_KEYS = ["track_changes", "author_queries", "style_sheet"] as const;

/** A "Yes" answer must say what it is. */
export const CHECKLIST_DETAIL_MIN = 3;

/** Department colour of a stage (stripes, pills and column tops only; buttons use the app theme). */
export type StageGroup = "pm" | "editorial" | "art" | "xml";
export const STAGE_GROUPS: Record<StageGroup, { label: string; dot: string; top: string; pill: string; col: string }> = {
  pm: { label: "Intake & PM", dot: "bg-indigo-500", top: "border-t-indigo-500", pill: "border-indigo-500/30 bg-indigo-500/10", col: "bg-indigo-500/5" },
  editorial: { label: "Editorial", dot: "bg-violet-500", top: "border-t-violet-500", pill: "border-violet-500/30 bg-violet-500/10", col: "bg-violet-500/5" },
  art: { label: "Art & design", dot: "bg-fuchsia-500", top: "border-t-fuchsia-500", pill: "border-fuchsia-500/30 bg-fuchsia-500/10", col: "bg-fuchsia-500/5" },
  xml: { label: "XML & production", dot: "bg-cyan-500", top: "border-t-cyan-500", pill: "border-cyan-500/30 bg-cyan-500/10", col: "bg-cyan-500/5" },
};
export function stageGroup(stageName: string | null | undefined): StageGroup {
  const s = (stageName ?? "").toLowerCase();
  if (/art|design|cover|illustr/.test(s)) return "art";
  if (/edit|copyedit|proofread|epr|cgrn-le|\ble\b/.test(s)) return "editorial";
  if (/xml|typeset|proof|corr|2p|index|indesign|archive|sample|conversion|epub|access/.test(s)) return "xml";
  return "pm";
}
