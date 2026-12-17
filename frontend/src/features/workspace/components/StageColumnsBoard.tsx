import { useMemo } from "react";

import { cn } from "@/utils/cn";

import { STAGE_GROUPS, stageGroup } from "../constants";
import { useWorkspaceUi } from "../WorkspaceContext";
import type { WorkspaceItem, WorkspaceStageInfo } from "../types";
import { isLate, isOpen } from "../utils/dates";
import { byUrgency, resolveStageOwner } from "../utils/items";
import { bulkActionsFor } from "../utils/moves";
import { Avatar, EmptyBox } from "./Primitives";
import { useReportVisible } from "./SelectionTools";
import { TaskCard } from "./TaskCard";

/** Cards shown per column; above this the column says how to narrow it. */
export const COLUMN_CAP = 40;

interface Props {
  /** Open chapters in scope (every stage). */
  items: WorkspaceItem[];
  stages: WorkspaceStageInfo[];
  filtered: boolean;
  selected: ReadonlySet<number>;
  onSelected: (next: Set<number>) => void;
  /** Open one stage's own board (custody columns, direct-move table, schedule, team). */
  onOpenStage: (stage: string) => void;
}

/** One column per stage, busiest first: where the work is piling up, who owns it, and the same card buttons. */
export function StageColumnsBoard({ items, stages, filtered, selected, onSelected, onOpenStage }: Props) {
  const ui = useWorkspaceUi();
  const info = useMemo(() => new Map(stages.map((s) => [s.stage_name, s])), [stages]);
  const columns = useMemo(() => {
    const by = new Map<string, WorkspaceItem[]>();
    for (const i of items) if (isOpen(i)) by.set(i.stage_name, [...(by.get(i.stage_name) ?? []), i]);
    return [...by.entries()]
      .map(([stage, list]) => ({ stage, items: list.sort(byUrgency) }))
      .sort((a, b) => b.items.length - a.items.length || a.stage.localeCompare(b.stage));
  }, [items]);

  const pickable = (i: WorkspaceItem) => bulkActionsFor(i, { viewer: ui.viewer, canManage: ui.canManage(i.stage_name, i) }).length > 0;
  useReportVisible(columns.flatMap((c) => c.items.slice(0, COLUMN_CAP).filter(pickable).map((i) => i.id)));

  const toggle = (ids: number[], on: boolean) => {
    const next = new Set(selected);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    onSelected(next);
  };

  if (!columns.length) return <EmptyBox>{filtered ? "Nothing matches your filters" : "No open chapters in these stages."}</EmptyBox>;

  return (
    <div className="flex items-start gap-3 overflow-x-auto pb-2" aria-label="Board by stage">
      {columns.map(({ stage, items: list }) => {
        const st = info.get(stage);
        const g = STAGE_GROUPS[stageGroup(stage)];
        const owner = resolveStageOwner(st, list.length === 1 || st?.owner_per_project ? list[0] : null);
        const shown = list.slice(0, COLUMN_CAP);
        const ids = shown.filter(pickable).map((i) => i.id);
        const allOn = ids.length > 0 && ids.every((id) => selected.has(id));
        const late = list.filter(isLate).length;
        return (
          <section
            key={stage}
            aria-label={`${stage}, ${list.length} open`}
            className={cn("flex max-h-[calc(100vh-260px)] w-72 shrink-0 flex-col rounded-2xl border border-t-4 border-border p-2.5", g.top, g.col)}
          >
            <header className="space-y-1 px-1 pb-2">
              <div className="flex items-center justify-between gap-2">
                <h3 className="truncate font-serif text-base font-bold text-text" title={stage}>{stage}</h3>
                <span className="rounded-full bg-card px-2 text-xs font-semibold text-text tabular-nums">{list.length}</span>
              </div>
              <div className="flex items-center justify-between gap-2 text-xs text-muted">
                <span className="flex min-w-0 items-center gap-1.5">
                  {!st?.owner_per_project && <Avatar username={st?.owner_username ?? null} name={owner} />}
                  <span className="truncate font-medium text-text" title={`Stage owner: ${owner}`}>{owner}</span>
                </span>
                {ids.length > 0 && (
                  <button type="button" onClick={() => toggle(ids, !allOn)} className="shrink-0 font-semibold text-primary hover:underline">
                    {allOn ? "Clear" : `Select (${ids.length})`}
                  </button>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted">
                {st?.direct_move && <span>Direct move</span>}
                {late > 0 && <span className="font-semibold text-red-600">{late} late</span>}
                {!st?.can_manage && <span>View only</span>}
                <button type="button" onClick={() => onOpenStage(stage)} className="ml-auto font-semibold text-primary hover:underline">
                  Open stage →
                </button>
              </div>
              {list.length > COLUMN_CAP && (
                <p className="text-xs font-semibold text-amber-700 dark:text-amber-300">
                  Showing {COLUMN_CAP} of {list.length}. Filter by project or search, or open the stage.
                </p>
              )}
            </header>
            <div className="-mx-1 flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto overscroll-contain px-1 pb-1">
              {shown.map((i) => (
                <TaskCard
                  key={i.id}
                  item={i}
                  selected={pickable(i) ? selected.has(i.id) : undefined}
                  onToggle={(on) => toggle([i.id], on)}
                />
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
