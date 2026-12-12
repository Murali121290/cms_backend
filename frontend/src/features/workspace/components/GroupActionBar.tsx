import { Download } from "lucide-react";

import type { BulkAction, WorkspaceItem } from "../types";
import type { NameOf } from "../utils/items";
import { AssigneePicker, type PickerPerson } from "./AssigneePicker";

interface Props {
  selected: WorkspaceItem[];
  /** Group moves the viewer may run on a chapter (see utils/moves.bulkActionsFor). */
  actionsOf: (item: WorkspaceItem) => BulkAction[];
  people: PickerPerson[];
  nameOf: NameOf;
  peopleFootnote?: string;
  onAction: (action: BulkAction, assignee?: string | null) => void;
  onClear: () => void;
  /** Toolbar placement (chapter page): sits in the page instead of floating, and shows only the actions that apply. */
  inline?: boolean;
  /** Download the selected chapters (same Excel sheet as the table's Export). */
  onExport?: () => void;
  /** Tick every selectable chapter in view (shown while some are still unticked). */
  selectAll?: { count: number; run: () => void };
}

const floatBtn = "inline-flex h-7 items-center gap-1 rounded-lg bg-white/15 px-2.5 text-xs font-semibold text-white hover:bg-white/25 disabled:opacity-35 dark:bg-black/15 dark:text-black";
const inlineBtn = "inline-flex h-7 items-center gap-1 rounded-lg bg-primary px-2.5 text-xs font-semibold text-white hover:bg-primary/90 disabled:opacity-40";

const LABEL: Record<Exclude<BulkAction, "assign">, string> = {
  handback: "Hand back",
  approve: "Approve",
  rework: "Send back",
  move_next: "Move to next stage",
};

/** Floating bar for group moves; shows only the actions the viewer has on at least one selected chapter. */
export function GroupActionBar({ selected, actionsOf, people, nameOf, peopleFootnote, onAction, onClear, inline, onExport, selectAll }: Props) {
  if (!selected.length) return null;
  const count = (a: BulkAction) => selected.filter((i) => actionsOf(i).includes(a)).length;
  const anyManage = selected.some((i) => actionsOf(i).some((a) => a !== "handback"));
  const assignN = count("assign");
  const suffix = (n: number) => (n ? ` (${n})` : "");
  const barBtn = inline ? inlineBtn : floatBtn;

  return (
    <div
      role="region"
      aria-label="Bulk actions"
      className={inline
        ? "flex flex-wrap items-center gap-1.5 rounded-xl border border-primary/30 bg-primary/5 py-1.5 pr-1.5 pl-3 text-text shadow-sm"
        : "fixed bottom-5 left-1/2 z-[25] flex w-max max-w-[calc(100vw-32px)] -translate-x-1/2 flex-wrap items-center gap-2 rounded-2xl bg-slate-900 py-2 pr-2 pl-4 text-white shadow-2xl dark:bg-slate-100 dark:text-black"}
    >
      <b className={inline ? "text-xs" : "text-sm"}>{selected.length} selected</b>
      {selectAll && (
        <button
          type="button"
          onClick={selectAll.run}
          className={inline ? "inline-flex h-7 items-center rounded-lg px-2 text-xs font-semibold text-primary hover:underline" : "inline-flex h-7 items-center rounded-lg px-2 text-xs font-semibold text-sky-200 underline-offset-2 hover:underline dark:text-sky-800"}
        >
          Select all {selectAll.count}
        </button>
      )}
      {anyManage && (!inline || assignN > 0) && (
        <AssigneePicker
          people={people}
          nameOf={nameOf}
          triggerLabel="Assign selected"
          disabled={!assignN}
          onChoose={(u) => onAction("assign", u)}
          footnote={peopleFootnote}
          trigger={
            <button type="button" className={barBtn} disabled={!assignN} aria-haspopup="menu">
              Assign to…{assignN && assignN < selected.length ? ` (${assignN})` : ""}
            </button>
          }
        />
      )}
      {(["handback", "approve", "rework", "move_next"] as const).map((a) => {
        const n = count(a);
        if (a !== "handback" && !anyManage) return null;
        if (inline && !n) return null; // toolbar: only the actions that apply to the selection
        return (
          <button key={a} type="button" className={barBtn} disabled={!n} onClick={() => onAction(a)}>
            {LABEL[a]}{suffix(n)}
          </button>
        );
      })}
      {onExport && (
        <button type="button" className={barBtn} onClick={onExport}>
          <Download className="size-3.5" aria-hidden="true" />
          Export selected
        </button>
      )}
      <button
        type="button"
        className={inline ? "inline-flex h-7 items-center rounded-lg px-2 text-xs font-semibold text-muted hover:bg-background hover:text-text" : "inline-flex h-7 items-center rounded-lg px-2.5 text-xs font-semibold text-white/80 underline-offset-2 hover:text-white hover:underline dark:text-black/70"}
        onClick={onClear}
        title="Deselect all (Esc)"
      >
        Deselect all
      </button>
    </div>
  );
}
