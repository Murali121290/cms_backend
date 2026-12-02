import { X } from "lucide-react";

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
}

const barBtn = "inline-flex h-7 items-center gap-1 rounded-lg bg-white/15 px-2.5 text-xs font-semibold text-white hover:bg-white/25 disabled:opacity-35 dark:bg-black/15 dark:text-black";

const LABEL: Record<Exclude<BulkAction, "assign">, string> = {
  handback: "Hand back",
  approve: "Approve",
  rework: "Send back",
  move_next: "Move to next stage",
};

/** Floating bar for group moves; shows only the actions the viewer has on at least one selected chapter. */
export function GroupActionBar({ selected, actionsOf, people, nameOf, peopleFootnote, onAction, onClear }: Props) {
  if (!selected.length) return null;
  const count = (a: BulkAction) => selected.filter((i) => actionsOf(i).includes(a)).length;
  const anyManage = selected.some((i) => actionsOf(i).some((a) => a !== "handback"));
  const assignN = count("assign");
  const suffix = (n: number) => (n ? ` (${n})` : "");

  return (
    <div role="region" aria-label="Bulk actions" className="fixed bottom-5 left-1/2 z-[25] flex max-w-[calc(100vw-32px)] -translate-x-1/2 flex-wrap items-center gap-2 rounded-2xl bg-slate-900 py-2 pr-2 pl-4 text-white shadow-2xl dark:bg-slate-100 dark:text-black">
      <b className="text-sm">{selected.length} selected</b>
      {anyManage && (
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
        return (
          <button key={a} type="button" className={barBtn} disabled={!n} onClick={() => onAction(a)}>
            {LABEL[a]}{suffix(n)}
          </button>
        );
      })}
      <button type="button" className={barBtn} onClick={onClear} aria-label="Clear selection"><X className="size-3.5" /></button>
    </div>
  );
}
