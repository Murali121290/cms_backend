import { useMemo, useState, type DragEvent } from "react";
import { toast } from "sonner";

import { cn } from "@/utils/cn";

import { BOARD_COLUMNS, CUSTODY, TONE_CLASSES } from "../constants";
import { useWorkspaceUi } from "../WorkspaceContext";
import type { BulkAction, CustodyStatus, WorkspaceItem } from "../types";
import { isOpen } from "../utils/dates";
import { byUrgency } from "../utils/items";
import { boardMove, bulkActionsFor } from "../utils/moves";
import { EmptyBox } from "./Primitives";
import { TaskCard } from "./TaskCard";

interface Props {
  items: WorkspaceItem[]; // already filtered to the selected stage
  filtered: boolean;
  readOnly: boolean;
  /** Group selection (shared with the bulk action bar). */
  selected?: ReadonlySet<number>;
  onSelected?: (next: Set<number>) => void;
  /** Dropping a selected card opens the group dialog for every selected chapter. */
  onGroupAction?: (action: BulkAction) => void;
  /** Direct-move (single-person) stage: one "In stage" column, the owner just moves chapters on. */
  direct?: boolean;
  nextStage?: string | null;
}

const EMPTY_TEXT: Partial<Record<CustodyStatus, string>> = {
  returned_for_review: "Nothing with QA",
  qa_approved: "Nothing approved yet",
};

export function PipelineBoard({ items, filtered, readOnly, selected, onSelected, onGroupAction, direct, nextStage }: Props) {
  const ui = useWorkspaceUi();
  const [drag, setDrag] = useState<WorkspaceItem | null>(null);
  const [over, setOver] = useState<CustodyStatus | null>(null);

  const columns = useMemo(
    () => BOARD_COLUMNS.map((c) => ({ status: c, items: items.filter((i) => isOpen(i) && i.custody_status === c).sort(byUrgency) })),
    [items],
  );

  const groupActions = (i: WorkspaceItem) => bulkActionsFor(i, { viewer: ui.viewer, canManage: ui.canManage(i.stage_name, i) });
  const selectable = Boolean(selected && onSelected);
  const toggle = (ids: number[], on: boolean) => {
    if (!selected || !onSelected) return;
    const next = new Set(selected);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    onSelected(next);
  };

  const onDragStart = (e: DragEvent<HTMLElement>, item: WorkspaceItem) => {
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(item.id));
    setDrag(item);
  };
  const onDragEnd = () => {
    setDrag(null);
    setOver(null);
  };

  // Hand back is the assignee's move only; leads reassign or review instead.
  const moveFor = (item: WorkspaceItem, to: CustodyStatus) => {
    const move = boardMove(item.custody_status, to);
    return move === "handback" && item.assignee_name !== ui.viewer ? null : move;
  };

  // A selected card carries the whole selection: its drop opens the group dialog (assign keeps the single dialog).
  const groupMoveFor = (item: WorkspaceItem, to: CustodyStatus): BulkAction | null => {
    const move = boardMove(item.custody_status, to);
    if (!onGroupAction || !move || move === "assign" || !selected?.has(item.id) || selected.size < 2) return null;
    return groupActions(item).includes(move) ? move : null;
  };

  // While dragging, scroll a column's list when the pointer nears its top/bottom edge.
  const autoScroll = (e: DragEvent<HTMLElement>) => {
    const el = e.currentTarget;
    const r = el.getBoundingClientRect();
    const edge = 48;
    if (e.clientY < r.top + edge) el.scrollTop -= 12;
    else if (e.clientY > r.bottom - edge) el.scrollTop += 12;
  };

  const drop = (to: CustodyStatus) => {
    const item = drag;
    onDragEnd();
    if (!item || item.custody_status === to) return;
    const group = groupMoveFor(item, to);
    if (group) {
      onGroupAction?.(group);
      return;
    }
    const move = moveFor(item, to);
    if (!move) {
      if (boardMove(item.custody_status, to) === "handback") {
        toast.warning(`Only ${ui.nameOf(item.assignee_name)} can hand this back. You can reassign it instead.`);
        return;
      }
      toast.warning(`Can't move from ${CUSTODY[item.custody_status].label} to ${CUSTODY[to].label}. Chapters go Unassigned → In progress → Review → Ready.`);
      return;
    }
    if (move === "assign") ui.open.assign(item);
    else if (move === "handback") ui.open.handback(item);
    else ui.open.review(item, move === "rework" ? "rework" : "approve");
  };

  if (direct) {
    const open = items.filter(isOpen).sort(byUrgency);
    const pickable = selectable ? open.filter((i) => groupActions(i).length > 0) : [];
    const allOn = pickable.length > 0 && pickable.every((i) => selected?.has(i.id));
    return (
      <>
        <p className="mb-2 rounded-lg bg-slate-100 px-3 py-2 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-200">
          <b>Direct-move stage</b> — one person does the work, no assign / hand back / QA.
          {readOnly ? " Read only — you don't manage this stage." : ` Tick chapters and move them to ${nextStage ?? "the next stage"}.`}
        </p>
        <section aria-label={`In stage, ${open.length} items`} className="rounded-2xl border border-border bg-background/60 p-2.5">
          <header className="flex items-center gap-2 px-1 font-semibold text-text">
            <span className="size-2.5 rounded-full bg-slate-400" aria-hidden="true" />
            In stage
            <span className="rounded-full bg-slate-200 px-2 text-[11px] font-semibold text-muted tabular-nums dark:bg-slate-700">{open.length}</span>
            {pickable.length > 0 && (
              <button type="button" onClick={() => toggle(pickable.map((i) => i.id), !allOn)} className="ml-auto text-xs font-semibold text-primary hover:underline">
                {allOn ? "Clear" : `Select all (${pickable.length})`}
              </button>
            )}
          </header>
          <p className="mx-1 mt-0.5 mb-2.5 text-xs text-muted">Ready to move whenever the work is done.</p>
          {open.length ? (
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
              {open.map((i) => (
                <TaskCard
                  key={i.id}
                  item={i}
                  selected={selectable && groupActions(i).length > 0 ? Boolean(selected?.has(i.id)) : undefined}
                  onToggle={(on) => toggle([i.id], on)}
                />
              ))}
            </div>
          ) : (
            <EmptyBox>{filtered ? "Nothing matches your filters" : "No chapters in this stage"}</EmptyBox>
          )}
        </section>
      </>
    );
  }

  return (
    <>
      <p className="mb-2 text-xs text-muted">
        {readOnly ? "Read only — you don't manage this stage." : "Drag a card to the next column, or use its buttons. Tick cards to move several at once."}
      </p>
      <div className="grid grid-cols-1 items-start gap-3 md:grid-cols-2 xl:grid-cols-4">
        {columns.map(({ status, items: colItems }) => {
          const allowed = drag ? Boolean(moveFor(drag, status) || groupMoveFor(drag, status)) : false;
          const m = CUSTODY[status];
          const pickable = selectable ? colItems.filter((i) => groupActions(i).length > 0) : [];
          const allOn = pickable.length > 0 && pickable.every((i) => selected?.has(i.id));
          return (
            <section
              key={status}
              aria-label={`${m.label}, ${colItems.length} items`}
              onDragOver={(e) => {
                if (!allowed) return;
                e.preventDefault();
                setOver(status);
              }}
              onDragLeave={() => setOver((o) => (o === status ? null : o))}
              onDrop={(e) => {
                e.preventDefault();
                drop(status);
              }}
              className={cn(
                // Fixed to the window height; cards scroll inside the column, the header stays visible.
                "flex max-h-[calc(100vh-300px)] min-h-64 flex-col rounded-2xl border border-border bg-background/60 p-2.5 transition-colors motion-reduce:transition-none",
                drag && drag.custody_status !== status && (allowed ? "border-dashed border-blue-500 bg-blue-50/60 dark:bg-blue-950/30" : "opacity-50"),
                over === status && "ring-2 ring-blue-500",
              )}
            >
              <header className="flex items-center gap-2 px-1 font-semibold text-text">
                <span className={cn("size-2.5 rounded-full", TONE_CLASSES[m.tone].dot)} aria-hidden="true" />
                {m.label}
                <span className="rounded-full bg-slate-200 px-2 text-[11px] font-semibold text-muted tabular-nums dark:bg-slate-700">{colItems.length}</span>
                {pickable.length > 0 && (
                  <button
                    type="button"
                    onClick={() => toggle(pickable.map((i) => i.id), !allOn)}
                    className="ml-auto text-xs font-semibold text-primary hover:underline"
                  >
                    {allOn ? "Clear" : `Select all (${pickable.length})`}
                  </button>
                )}
              </header>
              <p className="mx-1 mt-0.5 mb-2.5 text-xs text-muted">{m.hint}</p>
              <div
                tabIndex={0}
                aria-label={`${m.label} cards`}
                onDragOver={drag ? autoScroll : undefined}
                className="-mx-1 flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto overscroll-contain px-1 pb-1 focus-visible:outline-2 focus-visible:outline-primary"
              >
                {colItems.length ? (
                  colItems.map((i) => (
                    <TaskCard
                      key={i.id}
                      item={i}
                      onDragStart={readOnly ? undefined : onDragStart}
                      onDragEnd={onDragEnd}
                      selected={selectable && groupActions(i).length > 0 ? Boolean(selected?.has(i.id)) : undefined}
                      onToggle={(on) => toggle([i.id], on)}
                    />
                  ))
                ) : (
                  <EmptyBox>{filtered ? "Nothing matches your filters" : EMPTY_TEXT[status] ?? "Empty"}</EmptyBox>
                )}
              </div>
            </section>
          );
        })}
      </div>
    </>
  );
}
