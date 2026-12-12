import { Fragment, useCallback, useEffect, useMemo, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Clock, Download, FolderOpen, Search, X } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/Button";
import { uiPaths } from "@/utils/appPaths";
import { cn } from "@/utils/cn";

import { useWorkspaceUi } from "../WorkspaceContext";
import type { WorkspaceItem } from "../types";
import { dayKeyOf, daysBetween, dueInfo, fmtDay, isLate, isOpen } from "../utils/dates";
import { exportQueueToExcel } from "../utils/exportQueue";
import { chapterOf, clientOf, pagesOf, pmOf, sortItems, textMatch, type ColumnOption, type NameOf, type SortKey } from "../utils/items";
import { ColumnFilter } from "./ColumnFilter";
import { DueLabel, StatePanel } from "./Primitives";
import { GroupBySwitch, GroupHeaderRow, groupRows, useGroupBy, useOpenGroups, useRangeSelect, useReportVisible, useSelectAllShortcut } from "./SelectionTools";

/** Columns with an Excel-style header filter. */
export type DirectFilterKey = "job" | "client" | "pm" | "with" | "due" | "status";
/** Sortable columns. */
export type DirectSortKey = "chapter" | "job" | "title" | "client" | "pm" | "with" | "pages" | "due" | "status";

export type DueBucket = "Overdue" | "Today" | "This week" | "Later" | "No due date";
export type SlaStatus = "Late" | "Due soon" | "On time";

const DUE_ORDER: DueBucket[] = ["Overdue", "Today", "This week", "Later", "No due date"];
const SLA_ORDER: SlaStatus[] = ["Late", "Due soon", "On time"];
const FILTER_KEYS: DirectFilterKey[] = ["job", "client", "pm", "with", "due", "status"];
const FILTER_TITLE: Record<DirectFilterKey, string> = { job: "Job id", client: "Client", pm: "PM", with: "With", due: "Due", status: "Status" };
const SORT_KEYS: DirectSortKey[] = ["chapter", "job", "title", "client", "pm", "with", "pages", "due", "status"];
/** Queue sort helper keys for the columns it already knows. */
const QUEUE_SORT: Partial<Record<DirectSortKey, SortKey>> = {
  chapter: "chapter", job: "project", client: "client", pm: "pm", with: "assignee", pages: "pages", due: "due",
};

/** Due date bucket (Overdue / Today / This week / Later). */
export function dueBucket(i: WorkspaceItem, todayKey: string): DueBucket {
  const k = dayKeyOf(i.planned_end_date);
  if (!k) return "No due date";
  const d = daysBetween(todayKey, k);
  if (d < 0 || isLate(i)) return "Overdue";
  if (d === 0) return "Today";
  if (d <= 6) return "This week";
  return "Later";
}

/** SLA status: Late (past due), Due soon (within 2 days), On time. */
export function slaStatus(i: WorkspaceItem, todayKey: string): SlaStatus {
  const k = dayKeyOf(i.planned_end_date);
  const d = k ? daysBetween(todayKey, k) : null;
  if (isLate(i) || (d !== null && d < 0)) return "Late";
  if (d !== null && d <= 2) return "Due soon";
  return "On time";
}

/** Title column: book title, plus the chapter title when set; else the stored chapter name when it says more than the label. */
export function titleOf(i: WorkspaceItem): string {
  const book = (i.project_title ?? "").trim();
  const chapter = (i.chapter_title ?? "").trim();
  if (book || chapter) return [book, chapter].filter(Boolean).join(" — ");
  const raw = (i.chapters ?? "").trim();
  return raw && !/^\d+$/.test(raw) && raw !== chapterOf(i) ? raw : "—";
}

function valueOf(i: WorkspaceItem, key: DirectFilterKey, todayKey: string): string {
  switch (key) {
    case "job": return i.project || "";
    case "client": return clientOf(i);
    case "pm": return pmOf(i);
    case "with": return i.assignee_name || "";
    case "due": return dueBucket(i, todayKey);
    case "status": return slaStatus(i, todayKey);
  }
}

function labelOf(key: DirectFilterKey, value: string, nameOf: NameOf): string {
  if (key === "with") return value ? nameOf(value) : "Unassigned";
  return value || "(blank)";
}

export type DirectFilters = Record<DirectFilterKey, string[]>;

// URL encoding shared with the queue: "|" separates values, "_" stands for an empty value.
const list = (v: string | null) => (v ? v.split("|").map((x) => (x === "_" ? "" : x)) : []);
const enc = (vals: string[]) => vals.map((v) => (v === "" ? "_" : v)).join("|");
const PARAM = (k: string) => `dm_${k}`;

function matches(i: WorkspaceItem, q: string, f: DirectFilters, todayKey: string, nameOf: NameOf, skip?: DirectFilterKey): boolean {
  if (q && !textMatch(i, q, nameOf)) return false;
  for (const k of FILTER_KEYS) {
    if (k === skip || !f[k].length) continue;
    if (!f[k].includes(valueOf(i, k, todayKey))) return false;
  }
  return true;
}

interface Props {
  /** Chapters of the direct-move stage(s); completed ones are left out. */
  items: WorkspaceItem[];
  /** May the viewer move this chapter on (canMoveDirect)? Only these get a checkbox and a Move button. */
  canMove: (item: WorkspaceItem) => boolean;
  selected: ReadonlySet<number>;
  onSelected: (next: Set<number>) => void;
  /** Export handler (defaults to exportQueueToExcel with a toast). */
  onExport?: (rows: WorkspaceItem[], filtered: boolean) => void;
  /** Show the stage under the title (chapters from more than one stage). */
  showStage?: boolean;
  emptyText?: string;
}

/**
 * Direct-move stage as a spreadsheet: per-column Excel filters (values + counts), sortable headers, search,
 * filter chips, Select all (filtered only) and Export of exactly the rows shown. Filters/sort live in the URL (dm_*).
 */
export function DirectStageTable({ items, canMove, selected, onSelected, onExport, showStage, emptyText }: Props) {
  const ui = useWorkspaceUi();
  const { nameOf, todayKey } = ui;
  const [params, setParams] = useSearchParams();

  const q = params.get(PARAM("q")) ?? "";
  const filters = useMemo(
    () => Object.fromEntries(FILTER_KEYS.map((k) => [k, list(params.get(PARAM(k)))])) as DirectFilters,
    [params],
  );
  const rawSort = params.get(PARAM("sort")) as DirectSortKey | null;
  const sortKey: DirectSortKey = rawSort && SORT_KEYS.includes(rawSort) ? rawSort : "due";
  const sortDir = params.get(PARAM("dir")) === "desc" ? -1 : 1;

  const update = useCallback(
    (patch: Record<string, string | null>) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(patch)) {
            if (v === null || v === "") next.delete(PARAM(k));
            else next.set(PARAM(k), v);
          }
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const setFilter = (key: DirectFilterKey, values: string[]) => update({ [key]: values.length ? enc(values) : null });
  const clearAll = () => update(Object.fromEntries([["q", null], ...FILTER_KEYS.map((k) => [k, null])]));

  const open = useMemo(() => items.filter(isOpen), [items]);
  const rows = useMemo(() => {
    const kept = open.filter((i) => matches(i, q, filters, todayKey, nameOf));
    const queueKey = QUEUE_SORT[sortKey];
    if (queueKey) return sortItems(kept, queueKey, sortDir as 1 | -1, nameOf);
    const val = (i: WorkspaceItem) => (sortKey === "status" ? SLA_ORDER.indexOf(slaStatus(i, todayKey)) : titleOf(i));
    return [...kept].sort((a, b) => {
      const x = val(a), y = val(b);
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
      return c * sortDir;
    });
  }, [open, q, filters, todayKey, nameOf, sortKey, sortDir]);

  const activeKeys = FILTER_KEYS.filter((k) => filters[k].length > 0);
  const filtered = Boolean(q) || activeKeys.length > 0;
  const movable = useMemo(() => rows.filter(canMove), [rows, canMove]);
  const allOn = movable.length > 0 && movable.every((i) => selected.has(i.id));
  const someOn = movable.some((i) => selected.has(i.id));
  const headerBox = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (headerBox.current) headerBox.current.indeterminate = someOn && !allOn;
  }, [someOn, allOn]);

  const movableIds = useMemo(() => movable.map((i) => i.id), [movable]);
  const rangeClick = useRangeSelect(movableIds, selected, onSelected);
  useSelectAllShortcut(movableIds, selected, onSelected);
  useReportVisible(movableIds);
  const [groupBy, setGroupBy] = useGroupBy();
  const openGroups = useOpenGroups();
  const groups = groupRows(rows, groupBy, (i) => i);
  const allGroupsOpen = groups.length > 0 && groups.every((g) => openGroups.isOpen(g.key));
  const movableSet = new Set(movableIds);

  const toggle = (ids: number[], on: boolean) => {
    const next = new Set(selected);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    onSelected(next);
  };

  /** Like Excel: a column's list shows the values left after every *other* filter, with counts. */
  const optionsFor = (key: DirectFilterKey) => (): ColumnOption[] => {
    const counts = new Map<string, number>();
    for (const i of open) {
      if (!matches(i, q, filters, todayKey, nameOf, key)) continue;
      const v = valueOf(i, key, todayKey);
      counts.set(v, (counts.get(v) ?? 0) + 1);
    }
    for (const v of filters[key]) if (!counts.has(v)) counts.set(v, 0);
    const opts = [...counts].map(([value, count]) => ({ value, count, label: labelOf(key, value, nameOf) }));
    if (key === "due") return opts.sort((a, b) => DUE_ORDER.indexOf(a.value as DueBucket) - DUE_ORDER.indexOf(b.value as DueBucket));
    if (key === "status") return opts.sort((a, b) => SLA_ORDER.indexOf(a.value as SlaStatus) - SLA_ORDER.indexOf(b.value as SlaStatus));
    return opts.sort((a, b) => Number(a.value === "") - Number(b.value === "") || a.label.localeCompare(b.label, undefined, { numeric: true }));
  };

  const doExport = () => {
    if (onExport) {
      onExport(rows, filtered);
      return;
    }
    try {
      exportQueueToExcel(rows, nameOf, filtered);
      toast.info(`Exported ${rows.length} row${rows.length === 1 ? "" : "s"}${filtered ? " matching your filters" : ""}.`);
    } catch {
      toast.error("Export failed.");
    }
  };

  const header = (key: DirectSortKey, label: string, filterKey?: DirectFilterKey, className?: string) => {
    const on = sortKey === key;
    return (
      <th
        scope="col"
        aria-sort={on ? (sortDir > 0 ? "ascending" : "descending") : undefined}
        className={cn("sticky top-0 z-[2] bg-background px-3 py-2 text-left font-semibold whitespace-nowrap shadow-[inset_0_-1px_0_var(--color-border)]", className)}
      >
        <span className="inline-flex items-center">
          <button
            type="button"
            aria-label={`Sort by ${label}`}
            onClick={() => update({ sort: key === "due" ? null : key, dir: on && sortDir > 0 ? "desc" : null })}
            className="inline-flex items-center gap-1 uppercase hover:text-text"
          >
            {label}{on ? (sortDir > 0 ? " ↑" : " ↓") : ""}
          </button>
          {filterKey && (
            <ColumnFilter title={FILTER_TITLE[filterKey]} getOptions={optionsFor(filterKey)} selected={filters[filterKey]} onChange={(v) => setFilter(filterKey, v)} />
          )}
        </span>
      </th>
    );
  };

  const renderRow = (i: WorkspaceItem, idx: number) => {
                const sla = slaStatus(i, todayKey);
                const move = canMove(i);
                const pending = ui.pending.has(i.id);
                const link = i.project_id && i.chapter_id ? uiPaths.chapterDetail(i.project_id, i.chapter_id) : null;
                const inputsMatch = /^inputs(?:\s+b(\d+))?$/i.exec((i.chapters || "").trim());
                const inputsLink = i.project_id && inputsMatch
                  ? `/projects/${i.project_id}/inputs${inputsMatch[1] ? `?batch=${inputsMatch[1]}` : ""}`
                  : link;
                return (
                  <tr
                    key={i.id}
                    aria-busy={pending || undefined}
                    data-sla={sla}
                    className={cn(
                      "border-t border-border align-middle",
                      idx % 2 === 1 && "bg-background/60",
                      sla === "Late" && "bg-red-50 dark:bg-red-950/30",
                      sla === "Due soon" && "bg-amber-50 dark:bg-amber-950/30",
                      selected.has(i.id) && "bg-blue-50 dark:bg-blue-950/40",
                      pending && "opacity-55",
                    )}
                  >
                    <td className="px-3 py-2">
                      {move ? (
                        <input
                          type="checkbox"
                          aria-label={`Select ${chapterOf(i)}`}
                          checked={selected.has(i.id)}
                          onClick={(e) => rangeClick(i.id, e)}
                          onChange={() => undefined}
                          className="size-4 accent-primary"
                        />
                      ) : null}
                    </td>
                    <td className="px-3 py-2 font-semibold whitespace-nowrap text-text">
                      {inputsLink ? (
                        <Link to={inputsLink} className="hover:text-primary hover:underline" title={inputsMatch ? "Open Inputs MA workspace" : "Open chapter folder"}>{chapterOf(i)}</Link>
                      ) : (
                        chapterOf(i)
                      )}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs whitespace-nowrap text-text">{i.project || "—"}</td>
                    <td className="max-w-64 truncate px-3 py-2 text-muted" title={titleOf(i)}>
                      {titleOf(i)}
                      {i.ma_substatus && <span className="block text-[11px] font-medium text-blue-700 dark:text-blue-300">{i.ma_substatus}</span>}
                      {showStage && <span className="block text-[11px]">{i.stage_name}</span>}
                    </td>
                    <td className="px-3 py-2 text-text" title={i.client}>{clientOf(i)}</td>
                    <td className="px-3 py-2 text-muted">{pmOf(i)}</td>
                    <td className="px-3 py-2 whitespace-nowrap text-text">{i.assignee_name ? nameOf(i.assignee_name) : <span className="text-muted">Unassigned</span>}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{pagesOf(i)}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className="text-xs text-muted">{fmtDay(i.planned_end_date)} · </span>
                      <DueLabel info={dueInfo(i, todayKey)} />
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span
                        className={cn(
                          "rounded-full px-2 py-0.5 text-[11.5px] font-semibold",
                          sla === "Late" && "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200",
                          sla === "Due soon" && "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
                          sla === "On time" && "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200",
                        )}
                      >
                        {sla}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right">
                      <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                        {/* Stage owner hands the chapter to a team member (no QA); that person moves it on when done. */}
                        {ui.canManage(i.stage_name, i) && (i.custody_status === "unassigned" || i.custody_status === "in_progress") && (
                          <Button size="sm" variant="ghost" disabled={pending} onClick={() => ui.open.assign(i)}>
                            {i.custody_status === "unassigned" ? "Assign" : "Reassign"}
                          </Button>
                        )}
                        {move && (
                          <Button size="sm" variant="secondary" disabled={pending} onClick={() => ui.open.moveNext(i)}>
                            {i.next_stage ? `Move to ${i.next_stage}` : "Mark complete"} →
                          </Button>
                        )}
                        {link && (
                          <Link
                            to={link}
                            aria-label={`Open chapter folder for ${chapterOf(i)}`}
                            title="Open chapter folder"
                            className="grid size-7 place-items-center rounded-lg border border-border text-muted hover:text-text"
                          >
                            <FolderOpen className="size-3.5" aria-hidden="true" />
                          </Link>
                        )}
                        <button
                          type="button"
                          onClick={() => ui.open.activity(i)}
                          aria-label={`Activity for ${chapterOf(i)}`}
                          title="Activity"
                          className="grid size-7 place-items-center rounded-lg border border-border text-muted hover:text-text"
                        >
                          <Clock className="size-3.5" aria-hidden="true" />
                        </button>
                      </span>
                    </td>
                  </tr>
                );
  };

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <label className="relative max-w-sm min-w-60 flex-1">
          <span className="sr-only">Search chapters in this stage</span>
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted" aria-hidden="true" />
          <input
            id="workspace-search"
            type="search"
            value={q}
            onChange={(e) => update({ q: e.target.value })}
            placeholder="Search chapter, job id, title or person"
            autoComplete="off"
            className="w-full rounded-lg border border-border bg-card py-1.5 pr-3 pl-8 text-sm"
          />
        </label>
        <GroupBySwitch value={groupBy} onChange={(g) => { setGroupBy(g); openGroups.setAll([], false); }} />
        {groups.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => openGroups.setAll(groups.map((g) => g.key), !allGroupsOpen)}>
            {allGroupsOpen ? "Collapse all" : "Expand all"}
          </Button>
        )}
        {filtered && (
          <Button size="sm" variant="ghost" onClick={clearAll} leftIcon={<X className="size-3.5" />}>Clear filters</Button>
        )}
        <span className="flex-1" />
        <span className="text-xs text-muted tabular-nums" aria-live="polite">
          {rows.length} of {open.length} chapter{open.length === 1 ? "" : "s"}
        </span>
        {movable.length > 0 && (
          <Button size="sm" variant="secondary" onClick={() => toggle(movable.map((i) => i.id), !allOn)}>
            {allOn ? "Clear selection" : `Select all (${movable.length}${filtered ? " filtered" : ""})`}
          </Button>
        )}
        <Button
          size="sm"
          variant="secondary"
          disabled={!rows.length}
          title={filtered ? "Download only the rows matching the current filters" : "Download all rows"}
          onClick={doExport}
          leftIcon={<Download className="size-3.5" />}
        >
          Export to Excel ({rows.length} row{rows.length === 1 ? "" : "s"})
        </Button>
      </div>

      {activeKeys.length > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs" aria-label="Active column filters">
          <span className="font-semibold text-muted">Filtered by</span>
          {activeKeys.map((k) => {
            const vals = filters[k];
            const shown = vals.slice(0, 2).map((v) => labelOf(k, v, nameOf)).join(", ");
            return (
              <span key={k} className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-primary/10 py-0.5 pr-1 pl-2.5 text-text">
                <b>{FILTER_TITLE[k]}:</b> {shown}{vals.length > 2 ? ` +${vals.length - 2}` : ""}
                <button
                  type="button"
                  aria-label={`Remove ${FILTER_TITLE[k]} filter`}
                  onClick={() => setFilter(k, [])}
                  className="grid size-4 place-items-center rounded-full hover:bg-primary/20"
                >
                  <X className="size-3" aria-hidden="true" />
                </button>
              </span>
            );
          })}
        </div>
      )}

      {open.length === 0 ? (
        <StatePanel title={emptyText ?? "No chapters in this stage"} body="Chapters appear here when they arrive from the previous stage." />
      ) : (
        <div
          tabIndex={0}
          aria-label="Chapters in stage"
          className="max-h-[calc(100vh-300px)] min-h-48 overflow-auto overscroll-contain rounded-2xl border border-border bg-card focus-visible:outline-2 focus-visible:outline-primary"
        >
          <table className="w-full text-sm">
            <thead className="text-[11px] tracking-wide text-muted">
              <tr>
                <th scope="col" className="sticky top-0 z-[2] w-9 bg-background px-3 py-2 shadow-[inset_0_-1px_0_var(--color-border)]">
                  <input
                    ref={headerBox}
                    type="checkbox"
                    aria-label="Select all visible"
                    checked={allOn}
                    disabled={!movable.length}
                    onChange={(e) => toggle(movable.map((i) => i.id), e.target.checked)}
                    className="size-4 accent-primary"
                  />
                </th>
                {header("chapter", "Chapter")}
                {header("job", "Job id", "job")}
                {header("title", "Title")}
                {header("client", "Client", "client")}
                {header("pm", "PM", "pm")}
                {header("with", "With", "with")}
                {header("pages", "Pages", undefined, "text-right")}
                {header("due", "Due", "due")}
                {header("status", "Status", "status")}
                <th scope="col" className="sticky top-0 z-[2] bg-background px-3 py-2 shadow-[inset_0_-1px_0_var(--color-border)]">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={11} className="px-3 py-8 text-center text-sm text-muted">
                    No chapters match.{" "}
                    <button type="button" onClick={clearAll} className="font-semibold text-primary hover:underline">Clear filters</button>
                  </td>
                </tr>
              )}
              {groups.length === 0
                ? rows.map((i, idx) => renderRow(i, idx))
                : groups.map((g) => (
                  <Fragment key={g.key}>
                    <GroupHeaderRow
                      group={g}
                      items={g.rows}
                      open={openGroups.isOpen(g.key)}
                      onToggle={() => openGroups.toggle(g.key)}
                      colSpan={11}
                      selectableIds={g.rows.map((i) => i.id).filter((id) => movableSet.has(id))}
                      selected={selected}
                      onSelected={onSelected}
                    />
                    {openGroups.isOpen(g.key) && g.rows.map((i, idx) => renderRow(i, idx))}
                  </Fragment>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
