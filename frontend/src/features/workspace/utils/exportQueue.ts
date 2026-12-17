import * as XLSX from "xlsx";

import { CUSTODY } from "../constants";
import type { WorkspaceItem } from "../types";
import { isOpen } from "./dates";
import { chapterOf, clientOf, pmOf, type NameOf } from "./items";

const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB") : "-");

/** The Queue sheet's 16 columns, in order. */
export const QUEUE_COLUMNS = [
  "Client", "Project Code", "PM", "Chapter", "Stage", "Due Date", "Status", "Assignee", "Priority",
  "MSS Pages", "CE Pages", "Start Date", "SLA Status", "Completed On", "Client Code", "Chapter No",
] as const;
export type QueueRow = Record<(typeof QUEUE_COLUMNS)[number], string | number>;

/**
 * Exactly the rows on screen (after search, status chip and column filters), in the queue's column
 * order: Client, Project code, PM, Chapter, Stage, Due date, then status/assignee/priority/pages and
 * the extra legacy export columns.
 */
export function queueRows(items: WorkspaceItem[], nameOf: NameOf): QueueRow[] {
  return items.map((item) => ({
    Client: clientOf(item),
    "Project Code": item.project || "",
    PM: pmOf(item),
    Chapter: chapterOf(item),
    Stage: item.stage_name || "",
    "Due Date": fmt(item.planned_end_date),
    Status: CUSTODY[item.custody_status].label,
    Assignee: item.assignee_name ? nameOf(item.assignee_name) : "Unassigned",
    Priority: item.priority || "Normal",
    "MSS Pages": item.manuscript_pages || 0,
    "CE Pages": item.ce_pages || 0,
    "Start Date": fmt(item.planned_start_date),
    "SLA Status": isOpen(item)
      ? item.delayed ? `Delayed (${item.delay_days ?? 0}d)` : "On Schedule"
      : (item.completion_delay_days ?? 0) > 0 ? `Completed ${item.completion_delay_days}d late` : "Completed on time",
    "Completed On": fmt(item.actual_end_date && !isOpen(item) ? item.actual_end_date : null),
    "Client Code": item.client || "",
    "Chapter No": item.chapters || "",
  }));
}

/** Summary sheet: per stage, open / late / done (busiest first). */
export function summaryRows(items: WorkspaceItem[]): { Stage: string; Open: number; Late: number; Done: number }[] {
  const by = new Map<string, { Stage: string; Open: number; Late: number; Done: number }>();
  for (const i of items) {
    const r = by.get(i.stage_name) ?? { Stage: i.stage_name, Open: 0, Late: 0, Done: 0 };
    if (isOpen(i)) {
      r.Open += 1;
      if (i.delayed) r.Late += 1;
    } else r.Done += 1;
    by.set(i.stage_name, r);
  }
  return [...by.values()].sort((a, b) => b.Open - a.Open || a.Stage.localeCompare(b.Stage));
}

export interface TeamRow { Person: string; Role: string; Open: number; Done: number }

/** Extra sheets and the file's view name for the "Download report" button (every view, every role). */
export interface ReportOptions {
  /** board | queue | schedule | team | my_chapters_<bucket> */
  view: string;
  summary?: boolean;
  team?: TeamRow[];
}

export function reportFileName(view: string, filtered: boolean, day = new Date().toISOString().slice(0, 10)): string {
  return `workspace_${view}${filtered ? "_filtered" : ""}_${day}.xlsx`;
}

/** `kind` only changes the file name ("selected" = the ticked chapters); the sheet is the same.
 * `report` adds the Summary (and Team) sheets and names the file after the view. */
export function exportQueueToExcel(items: WorkspaceItem[], nameOf: NameOf, filtered = false, kind?: "selected", report?: ReportOptions): void {
  const sheet = XLSX.utils.json_to_sheet(queueRows(items, nameOf), { header: [...QUEUE_COLUMNS] });
  sheet["!cols"] = [26, 18, 14, 16, 22, 12, 18, 18, 10, 10, 10, 12, 22, 14, 12, 10].map((wch) => ({ wch }));
  sheet["!autofilter"] = { ref: sheet["!ref"] ?? "A1" };
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, "Queue");
  if (report) {
    if (report.summary !== false) XLSX.utils.book_append_sheet(book, XLSX.utils.json_to_sheet(summaryRows(items), { header: ["Stage", "Open", "Late", "Done"] }), "Summary");
    if (report.team) XLSX.utils.book_append_sheet(book, XLSX.utils.json_to_sheet(report.team, { header: ["Person", "Role", "Open", "Done"] }), "Team");
    XLSX.writeFile(book, reportFileName(report.view, filtered));
    return;
  }
  XLSX.writeFile(book, `workspace_queue${kind === "selected" ? "_selected" : filtered ? "_filtered" : ""}_${new Date().toISOString().slice(0, 10)}.xlsx`);
}
