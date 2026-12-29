import { useEffect, useMemo, useState, useCallback } from "react";
import { Check, X, User, Bot } from "lucide-react";
import { collectChanges } from "./TrackChanges";
import { isToolAuthor } from "./reviewStage";
import { authorColor } from "./authorColors";

function AuthorSwatch({ author }: { author: string }) {
  const c = authorColor(author);
  if (!c) return null;
  return (
    <span
      className="inline-block w-2.5 h-2.5 rounded-full shrink-0"
      style={{ background: c }}
      data-testid="author-swatch"
      title={`${author}'s colour`}
    />
  );
}

function authorKindBadge(author: string) {
  if (isToolAuthor(author)) {
    return (
      <span className="px-1.5 py-0.5 rounded text-[8px] font-bold uppercase tracking-wide bg-amber-950/60 text-amber-300 border border-amber-700/50">
        Tool / AI
      </span>
    );
  }
  if (author.startsWith("S4c_")) {
    return (
      <span className="px-1.5 py-0.5 rounded text-[8px] font-bold uppercase tracking-wide bg-indigo-950/60 text-indigo-300 border border-indigo-700/50">
        Human
      </span>
    );
  }
  return null;
}

interface ChangesReviewPanelProps {
  editor: any;
}

/**
 * Every tracked change in the document — the author's own and every stage's (S4c_tagging,
 * S4c_Reference, S4c_TE, S4c_LE) — with a filter by author, Accept / Reject per change and
 * Accept / Reject for all changes shown (e.g. accept all S4c_tagging changes at once).
 */
export function ChangesReviewPanel({ editor }: ChangesReviewPanelProps) {
  const [allChanges, setChanges] = useState<any[]>([]);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const authors = useMemo(
    () => [...new Set(allChanges.map((c) => c.author || "Unknown"))].sort(),
    [allChanges],
  );
  const changes = allChanges.filter((c) => !hidden.has(c.author || "Unknown"));
  const toggle = (a: string) =>
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(a)) next.delete(a);
      else next.add(a);
      return next;
    });
  // Last to first, so resolving one change never shifts the positions of the next
  const resolveShown = (action: "accept" | "reject") => {
    const ordered = [...changes].sort((a, b) => b.from - a.from);
    for (const c of ordered) {
      if (action === "accept") editor.commands.acceptChange(c.from);
      else editor.commands.rejectChange(c.from);
    }
    updateChanges();
  };

  const updateChanges = useCallback(() => {
    if (!editor || editor.isDestroyed) return;
    try {
      const docChanges = collectChanges(editor.state.doc);
      setChanges(docChanges);
    } catch (e) {
      console.error("Failed to collect changes", e);
    }
  }, [editor]);

  useEffect(() => {
    if (!editor) return;
    editor.on("update", updateChanges);
    editor.on("selectionUpdate", updateChanges);
    updateChanges();

    return () => {
      editor.off("update", updateChanges);
      editor.off("selectionUpdate", updateChanges);
    };
  }, [editor, updateChanges]);

  if (!editor) return null;

  const handleJumpTo = (from: number, to: number) => {
    editor.commands.focus();
    editor.commands.setTextSelection({ from, to });
    try {
      const domInfo = editor.view.domAtPos(from);
      const el = domInfo.node.nodeType === Node.TEXT_NODE
        ? domInfo.node.parentElement
        : (domInfo.node as Element);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (e) {
      // ignore
    }
  };

  return (
    <div className="bg-slate-900 border border-slate-800 rounded-lg p-4 flex flex-col h-full text-slate-200">
      <div className="flex items-center justify-between border-b border-slate-800 pb-3 mb-3">
        <h4 className="text-xs font-extrabold uppercase tracking-wider text-slate-400">
          Tracked Changes ({changes.length}{hidden.size ? ` of ${allChanges.length}` : ""})
        </h4>
        {changes.length > 0 && (
          <div className="flex gap-2">
            <button
              onClick={() => {
                if (hidden.size) resolveShown("accept");
                else {
                  editor.commands.acceptAllChanges();
                  updateChanges();
                }
              }}
              className="px-2 py-1 bg-emerald-600 hover:bg-emerald-700 text-white rounded text-[9px] font-bold uppercase transition-colors cursor-pointer"
              title={hidden.size ? "Accept the changes shown" : "Accept all changes"}
            >
              {hidden.size ? "Accept shown" : "Accept All"}
            </button>
            <button
              onClick={() => {
                if (hidden.size) resolveShown("reject");
                else {
                  editor.commands.rejectAllChanges();
                  updateChanges();
                }
              }}
              className="px-2 py-1 bg-rose-600 hover:bg-rose-700 text-white rounded text-[9px] font-bold uppercase transition-colors cursor-pointer"
              title={hidden.size ? "Reject the changes shown" : "Reject all changes"}
            >
              {hidden.size ? "Reject shown" : "Reject All"}
            </button>
          </div>
        )}
      </div>
      {authors.length > 1 && (
        <div className="flex flex-wrap gap-x-3 gap-y-1 mb-3 text-[10px] text-slate-300" data-testid="changes-author-filter">
          {authors.map((a) => (
            <label key={a} className="inline-flex items-center gap-1 cursor-pointer">
              <input type="checkbox" checked={!hidden.has(a)} onChange={() => toggle(a)} />
              <AuthorSwatch author={a} />
              <span>{a}</span>
              <span className="text-slate-500" data-testid="author-count">
                ({allChanges.filter((c) => (c.author || "Unknown") === a).length})
              </span>
              {authorKindBadge(a)}
            </label>
          ))}
        </div>
      )}
      {allChanges.length > 0 && (
        <p className="mb-3 text-[9px] text-slate-500" data-testid="word-colour-help">
          Each author has their own colour here. To get colours by author in Word: Review → Track Changes Options → Color: By author.
        </p>
      )}

      <div className="flex-1 overflow-y-auto space-y-2.5 pr-1 min-h-0">
        {changes.length === 0 ? (
          <div className="text-center py-8 text-slate-500 text-xs font-semibold">
            No tracked changes found in the document.
          </div>
        ) : (
          changes.map((change, idx) => {
            const isIns = change.type === "ins";
            return (
              <div
                key={idx}
                onClick={() => handleJumpTo(change.from, change.to)}
                className={`p-3 rounded-lg border text-xs cursor-pointer transition-all duration-200 bg-slate-950 ${
                  isIns
                    ? "border-emerald-950/60 hover:border-emerald-500/50"
                    : "border-rose-950/60 hover:border-rose-500/50"
                }`}
              >
                <div className="flex items-center justify-between mb-1.5 font-sans">
                  <span className={`px-2 py-0.5 rounded text-[8px] font-extrabold uppercase tracking-wide ${
                    isIns
                      ? "bg-emerald-950/40 text-emerald-400 border border-emerald-800/40"
                      : "bg-rose-950/40 text-rose-400 border border-rose-800/40"
                  }`}>
                    {change.move ? (isIns ? "Moved to" : "Moved from") : isIns ? "Inserted" : "Deleted"}
                  </span>
                  {change.where && (
                    <span className="px-1.5 py-0.5 rounded text-[8px] font-bold uppercase tracking-wide bg-sky-950/40 text-sky-300 border border-sky-800/40" data-testid="change-where">
                      {change.where}
                    </span>
                  )}
                  <span className="text-[10px] text-slate-500 font-mono">
                    {new Date(change.date).toLocaleDateString([], { month: "short", day: "numeric" })}
                  </span>
                </div>

                <p className="text-slate-200 font-medium mb-3 leading-relaxed break-words font-sans">
                  {change.text || "Empty text"}
                </p>

                <div className="flex items-center gap-2 pt-2 border-t border-slate-900/60 font-sans">
                  <span className="text-[10px] text-slate-400 flex items-center gap-1 font-semibold truncate max-w-[55%]">
                    {isToolAuthor(change.author)
                      ? <Bot className="w-3 h-3 text-amber-400 shrink-0" />
                      : <User className="w-3 h-3 text-indigo-400 shrink-0" />}
                    <AuthorSwatch author={change.author || ""} />
                    <span className="truncate">{change.author}</span>
                  </span>
                  {authorKindBadge(change.author)}
                  <span className="ml-auto" />
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      editor.commands.acceptChange(change.from);
                      updateChanges();
                    }}
                    className="p-1 hover:bg-slate-800 text-emerald-400 rounded transition-colors cursor-pointer"
                    title="Accept change"
                  >
                    <Check className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      editor.commands.rejectChange(change.from);
                      updateChanges();
                    }}
                    className="p-1 hover:bg-slate-800 text-rose-400 rounded transition-colors cursor-pointer"
                    title="Reject change"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
