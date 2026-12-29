import { EditorState } from "@tiptap/pm/state";
import { undoDepth } from "@tiptap/pm/history";

/**
 * Forget the undo history (after loading / reloading the document): Ctrl+Z must
 * only ever undo the user's own corrections made since, never step back past a
 * load. ProseMirror's history has no "clear", so when anything is left the state
 * is rebuilt from the same document, selection and plugins (plugin views stay).
 */
export function clearUndoHistory(editor: any): void {
  const view = editor?.view;
  const state = view?.state;
  if (!state) return;
  let depth = 0;
  try {
    depth = undoDepth(state) || 0;
  } catch {
    return; // no history plugin
  }
  if (depth === 0) return;
  const fresh = EditorState.create({
    doc: state.doc,
    selection: state.selection,
    plugins: state.plugins,
    storedMarks: state.storedMarks,
  });
  view.updateState(fresh);
  // updateState dispatches no transaction: let listeners that remember undo
  // depths (decisionHistory.ts) see that the history started over.
  editor.__historyEpoch = (editor.__historyEpoch || 0) + 1;
}

/** Bumped every time clearUndoHistory rebuilt the history (0 before the first time). */
export function historyEpoch(editor: any): number {
  return editor?.__historyEpoch || 0;
}
