import { closeHistory, isHistoryTransaction, undoDepth } from "@tiptap/pm/history";
import { historyEpoch } from "../editor/undoHistory";

/**
 * Ctrl+Z / Redo for decisions made from the findings tabs.
 *
 * Accept / Edit / Highlight from a tab writes into the editor and resolves the
 * finding. Ctrl+Z took the text back but left the finding resolved, so it was
 * gone from its tab. Each decision is remembered with the editor's undo depth
 * right after its edit; when an undo goes below that depth the decision is
 * reverted (the finding is back in its tab), and a redo past it applies it again.
 */

export type FindingStatus = "pending" | "accepted" | "edited" | "rejected" | "highlighted";

export interface DecisionChange {
  id: number;
  from: FindingStatus;
  to: FindingStatus;
  editedText?: string | null;
}

interface Entry {
  depth: number;
  changes: DecisionChange[];
}

export interface HistoryOutcome {
  /** decisions an undo took back: set each finding to ``from`` */
  revert: DecisionChange[];
  /** decisions a redo applied again: set each finding to ``to`` */
  reapply: DecisionChange[];
}

export class DecisionHistory {
  private done: Entry[] = [];
  private undone: Entry[] = [];

  /** After the editor edit of one decision (or a batch): ``depth`` = undo depth right after it. */
  record(depth: number, changes: DecisionChange[]): void {
    if (!changes.length || depth <= 0) return;
    this.done.push({ depth, changes });
    this.undone = [];
  }

  /**
   * One editor transaction. ``kind``: 'undo' / 'redo' (history transactions),
   * 'edit' (a new change the history records), 'reset' (history rebuilt), 'other'.
   */
  onTransaction(depth: number, kind: "undo" | "redo" | "edit" | "reset" | "other"): HistoryOutcome {
    const out: HistoryOutcome = { revert: [], reapply: [] };
    if (kind === "reset") {
      this.done = [];
      this.undone = [];
      return out;
    }
    if (kind === "undo") {
      while (this.done.length && this.done[this.done.length - 1].depth > depth) {
        const e = this.done.pop()!;
        this.undone.push(e);
        out.revert.push(...[...e.changes].reverse());
      }
    } else if (kind === "redo") {
      while (this.undone.length && this.undone[this.undone.length - 1].depth <= depth) {
        const e = this.undone.pop()!;
        this.done.push(e);
        out.reapply.push(...e.changes);
      }
    } else if (kind === "edit") {
      // a new edit drops the redo stack in the editor: same here
      this.undone = [];
    }
    return out;
  }

  get size(): { done: number; undone: number } {
    return { done: this.done.length, undone: this.undone.length };
  }
}

function depthOf(editor: any): number {
  try {
    return undoDepth(editor.state) || 0;
  } catch {
    return 0;
  }
}

/** Start a new undo step, so a decision never merges with typing or with another decision. */
export function closeUndoStep(editor: any): void {
  try {
    const view = editor?.view;
    if (view?.state) view.dispatch(closeHistory(view.state.tr));
  } catch {
    /* no history plugin */
  }
}

/**
 * Wire a DecisionHistory to a TipTap editor. ``onOutcome`` gets the decisions to
 * revert / re-apply after each undo / redo. Returns { record, detach }.
 */
export function attachDecisionHistory(
  editor: any,
  history: DecisionHistory,
  onOutcome: (o: HistoryOutcome) => void,
): { record: (changes: DecisionChange[]) => void; detach: () => void } {
  let lastDepth = depthOf(editor);
  let lastEpoch = historyEpoch(editor);
  const handler = ({ transaction }: { transaction: any }) => {
    const depth = depthOf(editor);
    const epoch = historyEpoch(editor);
    let kind: "undo" | "redo" | "edit" | "reset" | "other" = "other";
    if (epoch !== lastEpoch) {
      history.onTransaction(depth, "reset");
      lastEpoch = epoch;
    }
    if (transaction && isHistoryTransaction(transaction)) {
      kind = depth < lastDepth ? "undo" : depth > lastDepth ? "redo" : "other";
    } else if (transaction?.docChanged && transaction.getMeta("addToHistory") !== false) {
      kind = "edit";
    }
    lastDepth = depth;
    const o = history.onTransaction(depth, kind);
    if (o.revert.length || o.reapply.length) onOutcome(o);
  };
  editor.on("transaction", handler);
  return {
    record: (changes) => {
      if (historyEpoch(editor) !== lastEpoch) {
        history.onTransaction(0, "reset");
        lastEpoch = historyEpoch(editor);
      }
      lastDepth = depthOf(editor);
      history.record(lastDepth, changes);
      closeUndoStep(editor);
    },
    detach: () => editor.off("transaction", handler),
  };
}
