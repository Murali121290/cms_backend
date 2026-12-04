import { useCallback, useEffect, useState } from "react";
import { CornerUpLeft, Crosshair, Trash2, X } from "lucide-react";
import { collectChanges } from "./TrackChanges";
import { locateNote, scanNotes } from "./Notes";
import type { NoteKind } from "./noteNumbering";

interface Props {
  editor: any;
  open: boolean;
  onClose: () => void;
  onOpenSettings: () => void;
  readOnly?: boolean;
}

interface Row {
  kind: NoteKind;
  noteId: string;
  label: string;
  text: string;
  changes: number;
  comments: number;
  referenced: boolean;
}

function readRows(editor: any): Row[] {
  const doc = editor.state.doc;
  const { refs, notes } = scanNotes(doc);
  const referenced = new Set(refs.map((r) => `${r.kind}:${r.noteId}`));
  const changes = collectChanges(doc);
  return notes.map((n) => {
    const end = n.pos + n.node.nodeSize;
    let comments = 0;
    n.node.descendants((c: any) => {
      if (c.isText && c.marks.some((m: any) => m.type.name === "comment")) comments += 1;
      return true;
    });
    return {
      kind: n.kind,
      noteId: n.noteId,
      label: n.label,
      text: n.node.textContent.trim(),
      changes: changes.filter((c) => c.from >= n.pos && c.to <= end).length,
      comments,
      referenced: referenced.has(`${n.kind}:${n.noteId}`),
    };
  });
}

/**
 * Footnotes and endnotes of the document: label, first words, tracked changes and
 * comments inside each note; Locate (the note), Go to reference, Delete (tracked when
 * Track Changes is on) and the Footnote & Endnote settings.
 */
export function NotesPanel({ editor, open, onClose, onOpenSettings, readOnly }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const refresh = useCallback(() => {
    if (!editor || editor.isDestroyed) return;
    try {
      setRows(readRows(editor));
    } catch {
      setRows([]);
    }
  }, [editor]);

  useEffect(() => {
    if (!editor || !open) return;
    refresh();
    editor.on("update", refresh);
    return () => {
      editor.off("update", refresh);
    };
  }, [editor, open, refresh]);

  if (!open) return null;
  const groups: [NoteKind, string][] = [["footnote", "Footnotes"], ["endnote", "Endnotes"]];

  return (
    <div
      className="fixed right-4 top-28 z-[250] flex max-h-[70vh] w-[340px] flex-col rounded-lg border border-slate-700 bg-slate-900 text-slate-200 shadow-xl"
      data-testid="notes-panel"
    >
      <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2">
        <h4 className="text-xs font-extrabold uppercase tracking-wider text-slate-400">
          Notes ({rows.length})
        </h4>
        <div className="flex items-center gap-1">
          <button
            onClick={onOpenSettings}
            disabled={readOnly}
            className="rounded px-2 py-0.5 text-[10px] font-semibold text-slate-300 hover:bg-slate-800 disabled:opacity-40"
            title="Footnote and Endnote settings"
          >
            Number format…
          </button>
          <button onClick={onClose} className="rounded p-1 hover:bg-slate-800" title="Close">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        {rows.length === 0 && (
          <p className="py-6 text-center text-xs text-slate-500">
            This document has no footnotes or endnotes. Use fn¹ / enⁱ in the toolbar to add one.
          </p>
        )}
        {groups.map(([kind, title]) => {
          const list = rows.filter((r) => r.kind === kind);
          if (!list.length) return null;
          return (
            <div key={kind}>
              <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500">{title}</div>
              <div className="space-y-1.5">
                {list.map((r) => (
                  <div
                    key={`${r.kind}:${r.noteId}`}
                    className="rounded border border-slate-800 bg-slate-950 p-2 text-xs"
                    data-testid="notes-panel-row"
                  >
                    <div className="flex items-start gap-2">
                      <span className={`min-w-[1.6em] font-bold ${kind === "endnote" ? "text-amber-400" : "text-sky-400"}`}>
                        {r.label || "•"}
                      </span>
                      <span className="line-clamp-2 flex-1 text-slate-300">{r.text || <em className="text-slate-500">Empty note</em>}</span>
                    </div>
                    <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-500">
                      {r.changes > 0 && <span className="text-emerald-400">{r.changes} change{r.changes > 1 ? "s" : ""}</span>}
                      {r.comments > 0 && <span className="text-sky-400">comment</span>}
                      {!r.referenced && <span className="text-rose-400">reference removed</span>}
                      <span className="ml-auto" />
                      <button
                        className="rounded p-1 hover:bg-slate-800"
                        title="Locate the note"
                        onClick={() => locateNote(editor, r.kind, r.noteId, "note")}
                      >
                        <Crosshair className="h-3 w-3" />
                      </button>
                      <button
                        className="rounded p-1 hover:bg-slate-800"
                        title="Go to the reference"
                        onClick={() => locateNote(editor, r.kind, r.noteId, "ref")}
                        disabled={!r.referenced}
                      >
                        <CornerUpLeft className="h-3 w-3" />
                      </button>
                      <button
                        className="rounded p-1 text-rose-400 hover:bg-slate-800 disabled:opacity-40"
                        title="Delete the note (tracked when Track Changes is on)"
                        disabled={readOnly}
                        onClick={() => {
                          const tracked = !!editor?.storage?.trackChanges?.enabled;
                          if (!tracked && !window.confirm(`Delete ${kind} ${r.label} and its text?`)) return;
                          editor.commands.deleteNote(r.kind, r.noteId);
                        }}
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
