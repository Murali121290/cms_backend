import { useEffect, useMemo, useState } from "react";
import { getApiErrorMessage } from "@/api/client";
import { toast } from "@/store/useToastStore";

import { workspaceApi } from "../api";
import { BulkConfirmModal, BulkHandbackModal, BulkResultsModal, BulkReworkModal } from "../modals/BulkModals";
import { BulkMoveModal } from "../modals/BulkMoveModal";
import type { BulkAction, BulkRequest, BulkResultItem, WorkspaceItem } from "../types";
import type { NameOf } from "../utils/items";
import type { PickerPerson } from "./AssigneePicker";
import { GroupActionBar } from "./GroupActionBar";

type Dialog =
  | { kind: "confirm"; action: BulkAction; assignee: string | null }
  | { kind: "handback" }
  | { kind: "rework" }
  | { kind: "results"; results: BulkResultItem[] }
  | null;

interface Props {
  /** Every task on the page (selected ids are looked up here). */
  tasks: WorkspaceItem[];
  selected: ReadonlySet<number>;
  onSelected: (next: Set<number>) => void;
  actionsOf: (item: WorkspaceItem) => BulkAction[];
  /** Assignable people for a set of stages, lightest load first. */
  peopleFor: (stages: string[]) => PickerPerson[];
  ownerOf: (stage: string) => string | null | undefined;
  nameOf: NameOf;
  todayKey: string;
  /** Refetch whatever the page shows after a group move. */
  onDone: () => void;
  /** Open a group dialog from outside (e.g. a card's own "Move to next stage" button); a new nonce re-opens it. */
  openAction?: { action: BulkAction; nonce: number } | null;
  /** Render the action bar inside the page toolbar instead of floating at the bottom. */
  inline?: boolean;
}

/** Group action bar + dialogs + results for pages outside the workspace (e.g. the project chapter page). */
export function GroupMoves({ tasks, selected, onSelected, actionsOf, peopleFor, ownerOf, nameOf, todayKey, onDone, openAction, inline }: Props) {
  const [dialog, setDialog] = useState<Dialog>(null);
  useEffect(() => {
    if (!openAction) return;
    if (openAction.action === "handback") setDialog({ kind: "handback" });
    else if (openAction.action === "rework") setDialog({ kind: "rework" });
    else setDialog({ kind: "confirm", action: openAction.action, assignee: null });
  }, [openAction]);
  const [busy, setBusy] = useState(false);
  const byId = useMemo(() => new Map(tasks.map((t) => [t.id, t])), [tasks]);
  const chosen = useMemo(() => [...selected].map((id) => byId.get(id)).filter((i): i is WorkspaceItem => Boolean(i)), [selected, byId]);
  const isEligible = (a: BulkAction, i: WorkspaceItem) => actionsOf(i).includes(a);
  const assignStages = [...new Set(chosen.filter((i) => isEligible("assign", i)).map((i) => i.stage_name))];
  const close = () => setDialog(null);

  const run = async (action: BulkAction, body: Partial<BulkRequest> = {}) => {
    // A dialog may narrow the chapters (e.g. Move: one stage at a time) by passing task_ids.
    const ids = body.task_ids ?? chosen.filter((i) => isEligible(action, i)).map((i) => i.id);
    close();
    if (!ids.length) return;
    setBusy(true);
    try {
      const res = await workspaceApi.bulk({ action, notify: true, ...body, task_ids: ids });
      // Keep the rest of the selection (e.g. the other stage's chapters) for the next move.
      onSelected(new Set([...selected].filter((id) => !ids.includes(id))));
      setDialog({ kind: "results", results: res.results });
    } catch (error) {
      toast.error(getApiErrorMessage(error, "The group move failed."));
    } finally {
      setBusy(false);
      onDone();
    }
  };

  // Hand-back goes to each chapter's QA person (the stage owner when a chapter has none).
  const owners = [...new Set(chosen.map((i) => (i.qa_assignee ? nameOf(i.qa_assignee) : ownerOf(i.stage_name))).filter(Boolean))];

  return (
    <>
      {!busy && (
        <GroupActionBar
          selected={chosen}
          actionsOf={actionsOf}
          people={peopleFor(assignStages)}
          nameOf={nameOf}
          peopleFootnote={assignStages.length > 1 ? `People from ${assignStages.length} stages · sorted by workload` : undefined}
          onAction={(action, assignee) => {
            if (action === "handback") setDialog({ kind: "handback" });
            else if (action === "rework") setDialog({ kind: "rework" });
            else setDialog({ kind: "confirm", action, assignee: assignee ?? null });
          }}
          onClear={() => onSelected(new Set())}
          inline={inline}
        />
      )}
      {busy && (
        <div
          role="status"
          className={inline
            ? "rounded-lg border border-primary/30 bg-primary/5 px-3 py-1.5 text-xs text-text"
            : "fixed bottom-5 left-1/2 z-[25] -translate-x-1/2 rounded-2xl bg-slate-900 px-4 py-2 text-sm text-white shadow-2xl"}
        >
          Moving {chosen.length} chapter{chosen.length === 1 ? "" : "s"}…
        </div>
      )}
      {dialog?.kind === "confirm" && dialog.action === "move_next" && (
        <BulkMoveModal items={chosen} nameOf={nameOf} isEligible={isEligible} onClose={close} onConfirm={(extra) => void run("move_next", extra)} />
      )}
      {dialog?.kind === "confirm" && dialog.action !== "move_next" && (
        <BulkConfirmModal
          action={dialog.action}
          items={chosen}
          assignee={dialog.assignee}
          nameOf={nameOf}
          todayKey={todayKey}
          isEligible={isEligible}
          qaPeople={dialog.action === "assign" ? peopleFor(assignStages) : undefined}
          onClose={close}
          onConfirm={(extra) => void run(dialog.action, { assignee: dialog.assignee, ...extra })}
        />
      )}
      {dialog?.kind === "handback" && (
        <BulkHandbackModal
          items={chosen}
          ownerName={owners.length === 1 ? String(owners[0]) : "the stage owner"}
          nameOf={nameOf}
          isEligible={isEligible}
          onClose={close}
          onSubmit={(b) => void run("handback", { notes: b.notes, item_notes: b.item_notes, checklist_by_stage: b.checklist_by_stage })}
        />
      )}
      {dialog?.kind === "rework" && (
        <BulkReworkModal items={chosen} nameOf={nameOf} isEligible={isEligible} onClose={close} onSubmit={(notes) => void run("rework", { notes })} />
      )}
      {dialog?.kind === "results" && (
        <BulkResultsModal results={dialog.results} byId={byId} onClose={close} onRefresh={() => { close(); onDone(); }} />
      )}
    </>
  );
}
