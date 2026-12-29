/**
 * Language Edit: Ctrl+Z on an Accept / Edit / Highlight made from a findings tab
 * must bring the finding back into its tab; Redo applies it again.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import StarterKit from "@tiptap/starter-kit";
import {
  DecisionHistory,
  attachDecisionHistory,
  closeUndoStep,
  type HistoryOutcome,
} from "@/features/language_edit/decisionHistory";
import { clearUndoHistory } from "@/features/editor/undoHistory";

function setup() {
  const editor = new Editor({ extensions: [StarterKit], content: "<p>The patient have pain .</p>" });
  clearUndoHistory(editor);
  const outcomes: HistoryOutcome[] = [];
  const wiring = attachDecisionHistory(editor, new DecisionHistory(), (o) => outcomes.push(o));
  return { editor, outcomes, wiring };
}

/** What handleDecide does: close the undo step, edit, record. */
function decide(editor: Editor, wiring: ReturnType<typeof attachDecisionHistory>, id: number, find: string, repl: string) {
  closeUndoStep(editor);
  const text = editor.state.doc.textContent;
  const from = 1 + text.indexOf(find);
  editor.chain().insertContentAt({ from, to: from + find.length }, repl).run();
  wiring.record([{ id, from: "pending", to: "accepted" }]);
}

describe("DecisionHistory", () => {
  it("Ctrl+Z reverts the decision, Redo re-applies it", () => {
    const { editor, outcomes, wiring } = setup();
    decide(editor, wiring, 7, "have", "has");
    expect(editor.getText()).toContain("patient has pain");

    editor.commands.undo();
    expect(editor.getText()).toContain("patient have pain");
    expect(outcomes.at(-1)!.revert.map((c) => c.id)).toEqual([7]);

    editor.commands.redo();
    expect(editor.getText()).toContain("patient has pain");
    expect(outcomes.at(-1)!.reapply.map((c) => c.id)).toEqual([7]);
  });

  it("undoes decisions one at a time, newest first", () => {
    const { editor, outcomes, wiring } = setup();
    decide(editor, wiring, 1, "have", "has");
    decide(editor, wiring, 2, "pain .", "pain.");
    editor.commands.undo();
    expect(outcomes.at(-1)!.revert.map((c) => c.id)).toEqual([2]);
    editor.commands.undo();
    expect(outcomes.at(-1)!.revert.map((c) => c.id)).toEqual([1]);
    expect(editor.getText()).toBe("The patient have pain .");
  });

  it("undoing ordinary typing does not touch a decision", () => {
    const { editor, outcomes, wiring } = setup();
    decide(editor, wiring, 1, "have", "has");
    closeUndoStep(editor);
    editor.commands.insertContentAt(1, "X");
    editor.commands.undo();
    expect(editor.getText()).toContain("patient has pain");
    expect(outcomes).toHaveLength(0);
  });

  it("a new edit after undo drops the redo of the decision", () => {
    const { editor, outcomes, wiring } = setup();
    decide(editor, wiring, 1, "have", "has");
    editor.commands.undo();
    editor.commands.insertContentAt(1, "X");
    editor.commands.redo();
    expect(outcomes.filter((o) => o.reapply.length)).toHaveLength(0);
  });

  it("a reload (history cleared) forgets the decisions", () => {
    const { editor, outcomes, wiring } = setup();
    decide(editor, wiring, 1, "have", "has");
    clearUndoHistory(editor);
    editor.commands.insertContentAt(1, "X");
    editor.commands.undo();
    expect(outcomes.filter((o) => o.revert.length)).toHaveLength(0);
    wiring.detach();
  });
});
