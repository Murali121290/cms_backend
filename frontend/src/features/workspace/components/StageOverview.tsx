import { useMemo, useState } from "react";

import { cn } from "@/utils/cn";

import { CUSTODY, TONE_CLASSES } from "../constants";
import { useWorkspaceUi } from "../WorkspaceContext";
import type { StageMetric, WorkspaceItem, WorkspaceStageInfo, WorkspaceWorkflow } from "../types";
import { dayKeyOf, daysBetween, isLate, isOpen } from "../utils/dates";
import { clientOf } from "../utils/items";
import { kraBand } from "./KraRing";
import { ToneBadge } from "./Primitives";

const STORE_KEY = "workspace.overview";

interface Prefs {
  process: string; // "all" or a workflow name
  client: string; // "all" or a client name
  scope: "all" | "active"; // default "active" (With work): idle stages are folded into one line
  view: "cards" | "table";
}

function readPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (raw) {
      const v = JSON.parse(raw) as Partial<Prefs>;
      return {
        process: typeof v.process === "string" ? v.process : "all",
        client: typeof v.client === "string" ? v.client : "all",
        scope: v.scope === "all" ? "all" : "active",
        view: v.view === "table" ? "table" : "cards",
      };
    }
  } catch {
    /* storage unavailable: use defaults */
  }
  return { process: "all", client: "all", scope: "active", view: "cards" };
}

function savePrefs(p: Prefs) {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(p));
  } catch {
    /* ignore */
  }
}

interface Props {
  stages: WorkspaceStageInfo[];
  items: WorkspaceItem[];
  workflows: WorkspaceWorkflow[];
  metrics: StageMetric[];
  current: string;
  onStage: (stage: string) => void;
  /** Summary chip clicked: open the chapter list filtered to it. */
  onSummary?: (kind: SummaryKind, client?: string) => void;
  /** Controlled process (workflow) filter: when given, picking a process filters the whole page, not just this overview. */
  process?: string;
  onProcess?: (process: string) => void;
  /** Controlled client filter ("all" = every client), shared with the board, pulse, chapter list and report. */
  client?: string;
  onClient?: (client: string) => void;
  /** Summary chips already shown elsewhere on the page (e.g. the custody pulse). */
  hideChips?: SummaryKind[];
}

export type SummaryKind = "active" | "late" | "week" | "qa" | "ready";

interface StageStats {
  stage: WorkspaceStageInfo;
  step: number;
  active: number;
  unassigned: number;
  inProgress: number;
  withQa: number;
  ready: number;
  late: number;
  dueToday: number;
  /** On-time % (stage metric when the server sends one, else from chapters completed in the window); null = no data. */
  onTime: number | null;
}

type TableKey = "stage" | "owner" | "unassigned" | "inProgress" | "withQa" | "ready" | "late" | "onTime";
const TABLE_COLS: [TableKey, string][] = [
  ["stage", "Stage"], ["owner", "Owner"], ["unassigned", "Unassigned"], ["inProgress", "In progress"],
  ["withQa", "With QA"], ["ready", "Ready"], ["late", "Late"], ["onTime", "On-time %"],
];
const LEGEND = "Bar: Unassigned → In progress → With QA → Ready to move";
const ownerOf = (s: WorkspaceStageInfo) => s.owner_name ?? s.owner_username ?? (s.owner_per_project ? "Project PM" : "Not set");

/**
 * Overview of every stage the viewer oversees (all stages for admins/managers), optionally narrowed to
 * one process (workflow). Stages with work come first (late, then busiest); idle stages fold into one line.
 */
export function StageOverview({ stages, items: allItems, workflows, metrics, current, onStage, onSummary, process, onProcess, client: clientProp, onClient, hideChips = [] }: Props) {
  const { todayKey } = useWorkspaceUi();
  const [prefs, setPrefs] = useState<Prefs>(readPrefs);
  const [showIdle, setShowIdle] = useState(false);
  const [sort, setSort] = useState<{ key: TableKey; dir: 1 | -1 } | null>(null);
  const update = (patch: Partial<Prefs>) => setPrefs((prev) => {
    const next = { ...prev, ...patch };
    savePrefs(next);
    return next;
  });

  const clients = useMemo(
    () => [...new Set(allItems.map(clientOf))].filter((c) => c && c !== "-").sort((a, b) => a.localeCompare(b)),
    [allItems],
  );
  const pickedClient = clientProp ?? prefs.client;
  const client = pickedClient !== "all" && clients.includes(pickedClient) ? pickedClient : "all";
  const pickedProcess = process ?? prefs.process;
  const items = useMemo(
    () => (client === "all" ? allItems : allItems.filter((i) => clientOf(i) === client)),
    [allItems, client],
  );

  const byStage = useMemo(() => {
    const m = new Map<string, { open: WorkspaceItem[]; done: WorkspaceItem[] }>();
    for (const i of items) {
      let e = m.get(i.stage_name);
      if (!e) m.set(i.stage_name, (e = { open: [], done: [] }));
      (isOpen(i) ? e.open : e.done).push(i);
    }
    return m;
  }, [items]);

  const summary = useMemo(() => {
    const open = items.filter(isOpen);
    const week = open.filter((i) => {
      const k = dayKeyOf(i.planned_end_date);
      if (!k || isLate(i)) return false;
      const d = daysBetween(todayKey, k);
      return d >= 0 && d <= 6;
    }).length;
    return {
      active: open.length,
      late: open.filter(isLate).length,
      week,
      qa: open.filter((i) => i.custody_status === "returned_for_review").length,
      ready: open.filter((i) => i.custody_status === "qa_approved").length,
    };
  }, [items, todayKey]);

  const workflow = workflows.find((w) => w.workflow_name === pickedProcess);
  const byName = new Map(stages.map((s) => [s.stage_name, s]));
  const ordered: WorkspaceStageInfo[] = workflow
    ? workflow.stages.map((n) => byName.get(n)).filter((s): s is WorkspaceStageInfo => Boolean(s))
    : [...stages].sort((a, b) => a.stage_name.localeCompare(b.stage_name, undefined, { sensitivity: "base", numeric: true }));

  const stats: StageStats[] = ordered.map((s, idx) => {
    const e = byStage.get(s.stage_name) ?? { open: [], done: [] };
    const metric = metrics.find((m) => m.stage_name === s.stage_name);
    const by = (c: string) => e.open.filter((i) => i.custody_status === c).length;
    const onTimeDone = e.done.filter((i) => (i.completion_delay_days ?? 0) <= 0).length;
    return {
      stage: s,
      step: workflow ? workflow.stages.indexOf(s.stage_name) + 1 : idx + 1,
      active: e.open.length,
      unassigned: by("unassigned"),
      inProgress: by("in_progress"),
      withQa: by("returned_for_review"),
      ready: by("qa_approved"),
      late: e.open.filter(isLate).length,
      dueToday: e.open.filter((i) => dayKeyOf(i.planned_end_date) === todayKey && !isLate(i)).length,
      onTime: metric ? Math.round(metric.kra_meet_rate) : e.done.length ? Math.round((100 * onTimeDone) / e.done.length) : null,
    };
  });
  // Attention order (late first, then busiest) unless a process is picked: then its flow order.
  const attention = workflow
    ? stats
    : [...stats].sort((a, b) => b.late - a.late || b.active - a.active || a.stage.stage_name.localeCompare(b.stage.stage_name, undefined, { numeric: true }));
  const busy = attention.filter((x) => x.active > 0);
  const idle = attention.filter((x) => x.active === 0);
  const folded = prefs.scope === "active" && !showIdle;
  const shown = folded ? busy : prefs.scope === "active" ? [...busy, ...idle] : attention;

  const tableRows = useMemo(() => {
    if (!sort) return shown;
    const val = (x: StageStats): string | number =>
      sort.key === "stage" ? x.stage.stage_name : sort.key === "owner" ? ownerOf(x.stage) : sort.key === "onTime" ? x.onTime ?? -1 : x[sort.key];
    return [...shown].sort((a, b) => {
      const x = val(a), y = val(b);
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
      return c * sort.dir;
    });
  }, [shown, sort]);

  const allChips: [SummaryKind, string, number, string][] = [
    ["active", "active chapters", summary.active, ""],
    ["late", "late", summary.late, summary.late ? "border-red-300 text-red-700 dark:text-red-300" : ""],
    ["week", "due this week", summary.week, ""],
    ["qa", "waiting for QA", summary.qa, ""],
    ["ready", "ready to move", summary.ready, ""],
  ];
  const chips = allChips.filter(([kind]) => !hideChips.includes(kind));

  const card = (x: StageStats) => {
    const s = x.stage;
    const total = Math.max(1, x.active);
    const segs: [string, number, string][] = [
      ["Unassigned", x.unassigned, TONE_CLASSES[CUSTODY.unassigned.tone].bar],
      ["In progress", x.inProgress, TONE_CLASSES[CUSTODY.in_progress.tone].bar],
      ["With QA", x.withQa, TONE_CLASSES[CUSTODY.returned_for_review.tone].bar],
      ["Ready", x.ready, TONE_CLASSES[CUSTODY.qa_approved.tone].bar],
    ];
    return (
      <button
        key={s.stage_name}
        type="button"
        aria-current={s.stage_name === current}
        onClick={() => onStage(s.stage_name)}
        className={cn(
          "rounded-xl border bg-card px-3.5 py-3 text-left",
          s.stage_name === current ? "border-primary ring-1 ring-primary" : "border-border hover:border-slate-400",
          x.late > 0 && s.stage_name !== current && "border-l-[3px] border-l-red-500",
          x.active === 0 && "opacity-70",
        )}
      >
        <h3 className="flex items-start justify-between gap-2 text-sm font-semibold text-text">
          <span>
            {workflow && <span className="mr-1 text-xs font-semibold text-muted">{x.step}.</span>}
            {s.stage_name}
          </span>
          {x.onTime !== null ? (
            <ToneBadge tone={kraBand(x.onTime)}>{x.onTime}% on time</ToneBadge>
          ) : (
            <span className="text-xs font-normal text-muted">{x.active ? "— on time" : "idle"}</span>
          )}
        </h3>
        <div className="mt-1.5 flex flex-wrap items-baseline gap-x-3 text-xs text-muted">
          <span><b className="text-base text-text tabular-nums">{x.active}</b> active</span>
          <span className={x.late ? "font-semibold text-red-600 dark:text-red-400" : undefined}><b className="tabular-nums">{x.late}</b> late</span>
          <span className={x.dueToday ? "font-semibold text-amber-700 dark:text-amber-300" : undefined}><b className="tabular-nums">{x.dueToday}</b> due today</span>
        </div>
        <div className="my-2 flex h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700" title={LEGEND} aria-hidden="true">
          {segs.map(([label, n, bar]) => <i key={label} className={bar} style={{ width: `${(100 * n) / total}%` }} />)}
        </div>
        <div className="text-[11px] text-muted tabular-nums">
          {x.unassigned} unassigned · {x.inProgress} in progress · {x.withQa} with QA · {x.ready} ready
        </div>
        <div className="mt-1 truncate text-xs text-muted">Owner: {ownerOf(s)}</div>
      </button>
    );
  };

  return (
    <section aria-label="Stage overview" className="mb-4">
      <div role="group" aria-label="Production summary" className="mb-2.5 flex flex-wrap gap-1.5">
        {chips.map(([kind, label, n, tone]) => (
          <button
            key={kind}
            type="button"
            disabled={!onSummary}
            onClick={() => onSummary?.(kind, client === "all" ? undefined : client)}
            title="Open the chapter list filtered to these"
            className={cn("inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-[12.5px] text-muted hover:text-text enabled:hover:border-slate-400", tone)}
          >
            <b className="text-sm text-text tabular-nums">{n}</b> {label}
          </button>
        ))}
      </div>
      <div className="mb-2.5 flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm font-semibold text-text">
          Process
          <select
            value={workflow ? workflow.workflow_name : "all"}
            onChange={(e) => (onProcess ? onProcess(e.target.value) : update({ process: e.target.value }))}
            className="rounded-lg border border-border bg-card px-2 py-1.5 text-sm font-normal"
          >
            <option value="all">All processes ({stages.length} stages)</option>
            {workflows.map((w) => (
              <option key={w.workflow_name} value={w.workflow_name}>{w.workflow_name} ({w.stages.length} stages)</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm font-semibold text-text">
          Client
          <select
            value={client}
            onChange={(e) => (onClient ? onClient(e.target.value) : update({ client: e.target.value }))}
            className="max-w-[260px] rounded-lg border border-border bg-card px-2 py-1.5 text-sm font-normal"
            aria-label="Client"
          >
            <option value="all">All clients ({clients.length})</option>
            {clients.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <div role="group" aria-label="Which stages to show" className="inline-flex rounded-lg border border-border bg-slate-100 p-0.5 dark:bg-slate-800">
          {([["active", `With work (${busy.length})`], ["all", `All stages (${ordered.length})`]] as const).map(([k, label]) => (
            <button
              key={k}
              type="button"
              aria-pressed={prefs.scope === k}
              onClick={() => update({ scope: k })}
              className={cn("rounded-md px-3 py-1 text-xs font-semibold", prefs.scope === k ? "bg-card text-text shadow-sm" : "text-muted")}
            >
              {label}
            </button>
          ))}
        </div>
        <div role="group" aria-label="Overview layout" className="inline-flex rounded-lg border border-border bg-slate-100 p-0.5 dark:bg-slate-800">
          {([["cards", "Cards"], ["table", "Table"]] as const).map(([k, label]) => (
            <button
              key={k}
              type="button"
              aria-pressed={prefs.view === k}
              onClick={() => update({ view: k })}
              className={cn("rounded-md px-3 py-1 text-xs font-semibold", prefs.view === k ? "bg-card text-text shadow-sm" : "text-muted")}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-xs text-muted" title={LEGEND}>
          {workflow ? "Shown in process order" : "Late first, then busiest"} · click a stage to open its board
        </span>
      </div>

      {shown.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border px-4 py-6 text-center text-sm text-muted">
          No open work in {workflow ? workflow.workflow_name : "any stage"}.
        </div>
      ) : prefs.view === "table" ? (
        <div className="max-h-[420px] overflow-auto rounded-2xl border border-border bg-card">
          <table className="w-full text-sm" aria-label="Stages">
            <thead className="text-[11px] tracking-wide text-muted">
              <tr>
                {TABLE_COLS.map(([key, label]) => {
                  const on = sort?.key === key;
                  return (
                    <th
                      key={key}
                      scope="col"
                      aria-sort={on ? (sort.dir > 0 ? "ascending" : "descending") : undefined}
                      className={cn("sticky top-0 z-[1] bg-background px-3 py-2 font-semibold whitespace-nowrap shadow-[inset_0_-1px_0_var(--color-border)]", key === "stage" || key === "owner" ? "text-left" : "text-right")}
                    >
                      <button
                        type="button"
                        aria-label={`Sort by ${label}`}
                        onClick={() => setSort((s) => ({ key, dir: s?.key === key ? ((-s.dir) as 1 | -1) : key === "stage" || key === "owner" ? 1 : -1 }))}
                        className="uppercase hover:text-text"
                      >
                        {label}{on ? (sort.dir > 0 ? " ↑" : " ↓") : ""}
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody>
              {tableRows.map((x, idx) => (
                <tr
                  key={x.stage.stage_name}
                  className={cn(
                    "border-t border-border",
                    idx % 2 === 1 && "bg-background/60",
                    x.stage.stage_name === current && "bg-primary/10",
                    x.active === 0 && "text-muted",
                  )}
                >
                  <td className="px-3 py-1.5">
                    <button type="button" onClick={() => onStage(x.stage.stage_name)} className="text-left font-semibold text-text hover:text-primary hover:underline">
                      {workflow && <span className="mr-1 text-xs text-muted">{x.step}.</span>}
                      {x.stage.stage_name}
                    </button>
                  </td>
                  <td className="px-3 py-1.5 text-muted">{ownerOf(x.stage)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{x.unassigned}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{x.inProgress}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{x.withQa}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{x.ready}</td>
                  <td className={cn("px-3 py-1.5 text-right tabular-nums", x.late > 0 && "font-semibold text-red-600 dark:text-red-400")}>{x.late}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{x.onTime === null ? "—" : `${x.onTime}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-2.5">{shown.map(card)}</div>
      )}

      {prefs.scope === "active" && idle.length > 0 && (
        <button
          type="button"
          aria-expanded={showIdle}
          onClick={() => setShowIdle((v) => !v)}
          className="mt-2 text-xs font-semibold text-muted hover:text-text hover:underline"
        >
          {idle.length} idle stage{idle.length === 1 ? "" : "s"} {showIdle ? "▾" : "▸"}
        </button>
      )}
    </section>
  );
}
