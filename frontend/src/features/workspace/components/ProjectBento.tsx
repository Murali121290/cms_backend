import { cn } from "@/utils/cn";

import { STAGE_GROUPS, type StatusFilter } from "../constants";
import type { WorkspaceProjectSummary } from "../types";
import { KraRing, KRA_LABEL, kraBand } from "./KraRing";

const STRIPES = ["border-t-indigo-500", "border-t-primary", "border-t-fuchsia-500", "border-t-cyan-500", "border-t-amber-500", "border-t-violet-500"];
const stripeOf = (code: string) => STRIPES[[...code].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 0) % STRIPES.length];

export interface PulseCounts {
  open: number;
  unassigned: number;
  delayed: number;
  done: number;
}

interface Props {
  projects: WorkspaceProjectSummary[];
  /** Project codes picked (the queue's Project filter); empty = all. */
  selected: string[];
  onProject: (code: string | null) => void;
  pulse: PulseCounts;
  /** Status the tiles drive (the queue's status chip). */
  status: StatusFilter;
  onStatus: (status: StatusFilter) => void;
  /** On-time rate (KRA), the same number the hero showed. */
  rate: number;
  windowDays: number;
  /** Shown in place of the cards when no project has open work in scope. */
  emptyNote?: string;
}

/** Portfolio (busiest projects first, with a jump picker) beside the Custody Pulse tiles and the on-time ring. */
export function ProjectBento({ projects, selected, onProject, pulse, status, onStatus, rate, windowDays, emptyNote }: Props) {
  const current = selected.length === 1 ? selected[0] : null;
  const tiles: { key: StatusFilter; label: string; value: number; edge: string }[] = [
    { key: "all", label: "Open", value: pulse.open, edge: "bg-primary" },
    { key: "unassigned", label: "Unassigned", value: pulse.unassigned, edge: "bg-amber-500" },
    { key: "delayed", label: "Delayed", value: pulse.delayed, edge: "bg-red-500" },
    { key: "done", label: "Done", value: pulse.done, edge: "bg-emerald-500" },
  ];
  return (
    <section aria-label="Portfolio and custody pulse" className="mb-3.5 grid grid-cols-1 gap-3 lg:grid-cols-12">
      <div className="rounded-2xl border border-border bg-card shadow-sm lg:col-span-7">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3.5 pb-2">
          <h2 className="font-serif text-lg font-bold text-text">
            Active projects <span className="font-sans text-xs font-normal text-muted">({projects.length})</span>
          </h2>
          <div className="flex items-center gap-2">
            <select
              aria-label="Jump to project"
              value={current ?? ""}
              onChange={(e) => onProject(e.target.value || null)}
              className="max-w-60 rounded-lg border border-border bg-card px-2 py-1 text-sm font-medium"
            >
              <option value="">Jump to project…</option>
              {projects.map((p) => <option key={p.code} value={p.code}>{p.code} · {p.open_count} open</option>)}
            </select>
            {selected.length > 0 && (
              <button type="button" onClick={() => onProject(null)} className="text-sm font-semibold text-primary hover:underline">Show all</button>
            )}
          </div>
        </div>
        {emptyNote ? (
          <p className="px-4 pb-4 text-sm text-muted">{emptyNote}</p>
        ) : (
          <div className="grid max-h-60 grid-cols-1 gap-2.5 overflow-y-auto px-4 pb-4 sm:grid-cols-2">
            {projects.map((p) => {
              const total = p.open_count + p.done_count;
              const on = selected.includes(p.code);
              return (
                <button
                  key={p.code}
                  type="button"
                  aria-pressed={on}
                  onClick={() => onProject(on ? null : p.code)}
                  className={cn(
                    "rounded-xl border border-t-4 border-border p-2.5 text-left transition-colors hover:border-primary/60 motion-reduce:transition-none",
                    stripeOf(p.code),
                    on ? "bg-primary/10 ring-2 ring-primary" : "bg-card",
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <b className="truncate text-sm text-text">{p.code}</b>
                    <span className="text-xs text-muted tabular-nums">{p.open_count} open</span>
                  </div>
                  <div className="truncate text-xs text-muted" title={p.title ?? undefined}>{[p.title, p.client].filter(Boolean).join(" · ")}</div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-background" aria-label={`${p.done_count} of ${total} done`}>
                    <div className="h-full bg-primary" style={{ width: `${total ? Math.round((100 * p.done_count) / total) : 0}%` }} />
                  </div>
                  <div className="mt-1 flex items-center justify-between gap-2 text-xs text-muted">
                    <span className="truncate">PM {p.pm_name ?? p.pm_username ?? "—"}{p.hpm_username ? ` · HPM ${p.hpm_name ?? p.hpm_username}` : ""}</span>
                    {p.delayed_count > 0 && <span className="font-semibold text-red-600">{p.delayed_count} late</span>}
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-3 rounded-2xl border border-border bg-card px-4 py-3.5 shadow-sm lg:col-span-5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-serif text-lg font-bold text-text">Custody pulse</h2>
          <div className="flex items-center gap-2.5">
            <KraRing rate={rate} />
            <div className="text-left">
              <small className="block text-xs text-muted">On-time rate (KRA)</small>
              <b className="text-[15px] text-text">{KRA_LABEL[kraBand(rate)]}</b>
              <small className="block text-xs text-muted">last {windowDays} days</small>
            </div>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          {tiles.map((t) => (
            <button
              key={t.key}
              type="button"
              aria-pressed={status === t.key}
              onClick={() => onStatus(t.key)}
              className={cn("relative overflow-hidden rounded-2xl border border-border bg-card px-4 py-2.5 text-left hover:border-primary/60", status === t.key && "ring-2 ring-primary")}
            >
              <span aria-hidden="true" className={cn("absolute inset-y-0 left-0 w-1", t.edge)} />
              <span className="block text-[13px] font-semibold text-muted">{t.label}</span>
              <span className="block text-[28px] leading-tight font-bold text-text tabular-nums">{t.value}</span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

/** Small legend for the stage-group colours. */
export function StageGroupLegend() {
  return (
    <span className="flex flex-wrap items-center gap-3 text-xs text-muted">
      {Object.values(STAGE_GROUPS).map((g) => (
        <span key={g.label} className="inline-flex items-center gap-1.5"><span className={cn("size-2 rounded-full", g.dot)} aria-hidden="true" />{g.label}</span>
      ))}
    </span>
  );
}
