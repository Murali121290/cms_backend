/**
 * Comments of the file, shared by all four review pages (Structuring, Reference,
 * Technical, Language). Shows every comment — from the Word file and from every stage —
 * as threads with replies. Any page can add, reply, resolve, delete (with confirmation,
 * restorable until export) and restore. New comments and replies are signed with the
 * page's stage name (S4c_TE …); the person who wrote them is shown next to it.
 */
import { useMemo, useState, type RefObject } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Check, ChevronDown, ChevronRight, History, Locate, MessageSquare, Pencil, Plus, Reply, RotateCcw, Trash2,
} from "lucide-react";
import { getReviewHistory, type CommentRecord } from "@/api/comments";
import { useAllCommentsQuery, useCommentMutations } from "./useComments";
import { STAGE_COLOR, stageOfAuthor, useReviewStage, stageAuthor } from "./reviewStage";
import type { WysiwygEditorHandle } from "./index";
import { formatDateTime } from "@/utils/dateUtils";

interface CommentsPanelProps {
  fileId: number | null;
  editorRef: RefObject<WysiwygEditorHandle | null>;
}

function when(c: CommentRecord): string {
  const iso = c.word_date || c.created_at;
  if (!iso) return "";
  return formatDateTime(iso, undefined, { dateStyle: "short", timeStyle: "short" });
}

function AuthorBadge({ name }: { name: string }) {
  const stage = stageOfAuthor(name);
  return (
    <span className={`text-[10px] font-semibold text-white px-1.5 py-0.5 rounded ${STAGE_COLOR[stage ?? "other"]}`}>
      {name || "Unknown"}
    </span>
  );
}

export function CommentsPanel({ fileId, editorRef }: CommentsPanelProps) {
  const query = useAllCommentsQuery(fileId);
  const mutations = useCommentMutations(fileId);
  const stage = useReviewStage();
  const [tab, setTab] = useState<"comments" | "history">("comments");
  const [editingUuid, setEditingUuid] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [replyTo, setReplyTo] = useState<string | null>(null);
  const [replyText, setReplyText] = useState("");
  const [hiddenAuthors, setHiddenAuthors] = useState<Set<string>>(new Set());
  const [showDeleted, setShowDeleted] = useState(false);

  const all = query.data ?? [];
  const { threads, deleted, authors } = useMemo(() => {
    const live = all.filter((c) => !c.deleted);
    const repliesOf = new Map<string, CommentRecord[]>();
    for (const c of live) {
      if (c.parent_uuid) {
        const arr = repliesOf.get(c.parent_uuid) ?? [];
        arr.push(c);
        repliesOf.set(c.parent_uuid, arr);
      }
    }
    const tops = live.filter((c) => !c.parent_uuid);
    const authorSet = new Set<string>();
    for (const c of live) authorSet.add(c.author_name || "Unknown");
    return {
      threads: tops.map((c) => ({ comment: c, replies: repliesOf.get(c.comment_uuid) ?? [] })),
      deleted: all.filter((c) => c.deleted && !c.parent_uuid),
      authors: [...authorSet].sort(),
    };
  }, [all]);

  const shown = threads.filter(
    (t) => !hiddenAuthors.has(t.comment.author_name || "Unknown") ||
      t.replies.some((r) => !hiddenAuthors.has(r.author_name || "Unknown")),
  );

  const locate = (commentUuid: string) => {
    const editor = editorRef.current?.editor;
    if (!editor) return;
    const dom = editor.view.dom as HTMLElement;
    const span = dom.querySelector(`span[data-comment-id="${commentUuid}"]`);
    if (span) {
      span.scrollIntoView({ behavior: "smooth", block: "center" });
      (span as HTMLElement).style.outline = "2px solid #f97316";
      setTimeout(() => {
        (span as HTMLElement).style.outline = "";
      }, 1200);
    }
  };

  const remove = (c: CommentRecord) => {
    const fromWord = c.origin === "word";
    const msg = fromWord
      ? `Delete this comment by ${c.author_name || "the author"} (and its replies)?\n\n` +
        "It is removed from the Word file on the next save. You can restore it until the file is exported."
      : "Delete this comment and its replies? You can restore it until the file is exported.";
    if (!window.confirm(msg)) return;
    editorRef.current?.editor?.chain().removeComment(c.comment_uuid).run();
    mutations.remove.mutate({ commentUuid: c.comment_uuid });
  };

  const restore = (c: CommentRecord) => {
    mutations.restore.mutate({ commentUuid: c.comment_uuid });
    // Put the highlight back when the text is still selected-able: the editor keeps the
    // original range only until the next save, so restoring after a save re-anchors on
    // the current selection if there is one.
    const editor = editorRef.current?.editor;
    if (editor && !editor.view.dom.querySelector(`span[data-comment-id="${c.comment_uuid}"]`)) {
      const { from, to } = editor.state.selection;
      if (to > from) editor.chain().focus().addComment(c.comment_uuid).run();
    }
  };

  const sendReply = (parentUuid: string) => {
    const text = replyText.trim();
    if (!text) return;
    mutations.reply.mutate({ parentUuid, text });
    setReplyTo(null);
    setReplyText("");
  };

  const toggleAuthor = (a: string) =>
    setHiddenAuthors((prev) => {
      const next = new Set(prev);
      if (next.has(a)) next.delete(a);
      else next.add(a);
      return next;
    });

  const header = (
    <div className="px-3 py-2 border-b border-slate-200 bg-slate-50 sticky top-0 z-10 flex flex-col gap-2">
      <div className="flex gap-1 text-[11px]">
        <button
          type="button"
          onClick={() => setTab("comments")}
          className={`px-2 py-0.5 rounded ${tab === "comments" ? "bg-slate-800 text-white" : "hover:bg-slate-200 text-slate-600"}`}
        >
          Comments ({threads.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("history")}
          className={`px-2 py-0.5 rounded inline-flex items-center gap-1 ${tab === "history" ? "bg-slate-800 text-white" : "hover:bg-slate-200 text-slate-600"}`}
        >
          <History className="w-3 h-3" /> Stage history
        </button>
      </div>
      {tab === "comments" && (
        <>
          <button
            type="button"
            onClick={() => editorRef.current?.triggerCommentDialog()}
            className="w-full inline-flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-sky-600 text-white text-xs font-medium hover:bg-sky-700"
            title="Add a comment on the selected text"
          >
            <Plus className="w-3.5 h-3.5" /> New comment from selection
            {stage && <span className="opacity-80">as {stageAuthor(stage)}</span>}
          </button>
          {authors.length > 1 && (
            <div className="flex flex-wrap gap-1.5 text-[10px] text-slate-600">
              {authors.map((a) => (
                <label key={a} className="inline-flex items-center gap-1 cursor-pointer">
                  <input type="checkbox" checked={!hiddenAuthors.has(a)} onChange={() => toggleAuthor(a)} />
                  {a}
                </label>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );

  if (tab === "history") {
    return (
      <div className="flex flex-col">
        {header}
        <StageHistory fileId={fileId} />
      </div>
    );
  }

  return (
    <div className="flex flex-col">
      {header}
      {query.isLoading && <div className="px-3 py-4 text-xs text-slate-500">Loading comments…</div>}
      {!query.isLoading && !threads.length && (
        <div className="px-3 py-6 text-center text-xs text-slate-500 flex flex-col items-center gap-2">
          <MessageSquare className="w-6 h-6 text-slate-300" />
          <span>No comments yet. Select text in the editor, then click the button above.</span>
        </div>
      )}
      <div className="flex flex-col divide-y divide-slate-200">
        {shown.map(({ comment: c, replies }) => {
          const isEditing = editingUuid === c.comment_uuid;
          return (
            <div key={c.comment_uuid} className={`px-3 py-2.5 ${c.resolved ? "opacity-60" : ""}`} data-testid="comment-thread">
              <div className="flex items-center gap-1.5 flex-wrap">
                <AuthorBadge name={c.author_name} />
                {c.created_by_name && c.created_by_name !== c.author_name && (
                  <span className="text-[10px] text-slate-500">({c.created_by_name})</span>
                )}
                <span className="text-[10px] text-slate-400">{when(c)}</span>
                {c.origin === "word" && <span className="text-[9px] text-slate-500">from Word</span>}
                {c.resolved && (
                  <span className="text-[9px] uppercase tracking-wider bg-emerald-100 text-emerald-700 px-1.5 py-0.5 rounded">
                    Resolved
                  </span>
                )}
              </div>
              {isEditing ? (
                <textarea
                  value={draftText}
                  onChange={(e) => setDraftText(e.target.value)}
                  rows={3}
                  className="mt-1.5 w-full text-xs px-2 py-1.5 border border-slate-300 rounded resize-none focus:outline-none focus:ring-2 focus:ring-sky-500"
                />
              ) : (
                <p
                  className="mt-1 text-xs text-slate-700 whitespace-pre-wrap break-words cursor-pointer hover:text-slate-900"
                  onClick={() => locate(c.comment_uuid)}
                  title="Jump to this comment in the document"
                >
                  {c.text || <span className="italic text-slate-400">(empty)</span>}
                </p>
              )}
              {replies.map((r) => (
                <div key={r.comment_uuid} className="mt-1.5 ml-3 pl-2 border-l-2 border-slate-200" data-testid="comment-reply">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <AuthorBadge name={r.author_name} />
                    {r.created_by_name && r.created_by_name !== r.author_name && (
                      <span className="text-[10px] text-slate-500">({r.created_by_name})</span>
                    )}
                    <span className="text-[10px] text-slate-400">{when(r)}</span>
                  </div>
                  <p className="mt-0.5 text-xs text-slate-700 whitespace-pre-wrap break-words">{r.text}</p>
                </div>
              ))}
              {replyTo === c.comment_uuid && (
                <div className="mt-1.5 ml-3">
                  <textarea
                    autoFocus
                    value={replyText}
                    onChange={(e) => setReplyText(e.target.value)}
                    rows={2}
                    placeholder={`Reply as ${stageAuthor(stage) ?? "you"}`}
                    className="w-full text-xs px-2 py-1.5 border border-slate-300 rounded resize-none focus:outline-none focus:ring-2 focus:ring-sky-500"
                  />
                  <div className="flex gap-1 mt-1 text-[11px]">
                    <button onClick={() => sendReply(c.comment_uuid)} className="px-2 py-0.5 rounded bg-sky-600 text-white hover:bg-sky-700">
                      Reply
                    </button>
                    <button onClick={() => setReplyTo(null)} className="px-2 py-0.5 rounded border border-slate-300 hover:bg-slate-100">
                      Cancel
                    </button>
                  </div>
                </div>
              )}
              <div className="mt-2 flex items-center gap-1 text-[11px] flex-wrap">
                {isEditing ? (
                  <>
                    <button
                      onClick={() => {
                        if (draftText.trim()) mutations.update.mutate({ commentUuid: c.comment_uuid, text: draftText.trim() });
                        setEditingUuid(null);
                      }}
                      className="px-2 py-0.5 rounded bg-sky-600 text-white hover:bg-sky-700"
                    >
                      Save
                    </button>
                    <button onClick={() => setEditingUuid(null)} className="px-2 py-0.5 rounded border border-slate-300 hover:bg-slate-100">
                      Cancel
                    </button>
                  </>
                ) : (
                  <>
                    <button onClick={() => locate(c.comment_uuid)} className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-600 inline-flex items-center gap-1" title="Locate">
                      <Locate className="w-3 h-3" /> Locate
                    </button>
                    <button onClick={() => { setReplyTo(c.comment_uuid); setReplyText(""); }} className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-600 inline-flex items-center gap-1" title="Reply">
                      <Reply className="w-3 h-3" /> Reply
                    </button>
                    <button
                      onClick={() => { setEditingUuid(c.comment_uuid); setDraftText(c.text || ""); }}
                      className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-600 inline-flex items-center gap-1"
                      title="Edit"
                    >
                      <Pencil className="w-3 h-3" /> Edit
                    </button>
                    <button
                      onClick={() => mutations.update.mutate({ commentUuid: c.comment_uuid, resolved: !c.resolved })}
                      className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-600 inline-flex items-center gap-1"
                      title={c.resolved ? "Reopen" : "Mark resolved"}
                    >
                      <Check className="w-3 h-3" /> {c.resolved ? "Reopen" : "Resolve"}
                    </button>
                    <button
                      onClick={() => remove(c)}
                      className="px-1.5 py-0.5 rounded hover:bg-rose-50 text-rose-600 inline-flex items-center gap-1 ml-auto"
                      title="Delete (restorable until export)"
                    >
                      <Trash2 className="w-3 h-3" /> Delete
                    </button>
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>
      {deleted.length > 0 && (
        <div className="border-t border-slate-200">
          <button
            type="button"
            onClick={() => setShowDeleted((v) => !v)}
            className="w-full px-3 py-2 text-left text-[11px] text-slate-500 hover:bg-slate-50 inline-flex items-center gap-1"
          >
            {showDeleted ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
            Deleted ({deleted.length}) — restorable until export
          </button>
          {showDeleted && deleted.map((c) => (
            <div key={c.comment_uuid} className="px-3 py-2 opacity-70" data-testid="comment-deleted">
              <div className="flex items-center gap-1.5 flex-wrap">
                <AuthorBadge name={c.author_name} />
                <span className="text-[10px] text-rose-600">
                  deleted{c.deleted_by_name ? ` by ${c.deleted_by_name}` : ""}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-600 line-through whitespace-pre-wrap break-words">{c.text}</p>
              <button
                onClick={() => restore(c)}
                className="mt-1 px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-700 text-[11px] inline-flex items-center gap-1"
                title="Restore (select the text first to put the highlight back)"
              >
                <RotateCcw className="w-3 h-3" /> Restore
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

const ACTION_LABEL: Record<string, string> = {
  add_comment: "added a comment",
  reply: "replied to a comment",
  resolve: "resolved a comment",
  reopen: "reopened a comment",
  edit_comment: "edited a comment",
  delete_comment: "deleted a comment",
  restore_comment: "restored a comment",
  save: "saved to Word",
  edit_tc_off: "saved edits with Track Changes OFF",
  accept: "accepted changes",
  reject: "rejected changes",
  add_note: "inserted a note",
  delete_note: "deleted a note",
  note_format: "changed note numbering",
};

function StageHistory({ fileId }: { fileId: number | null }) {
  const q = useQuery({
    queryKey: ["review-history", fileId],
    queryFn: () => getReviewHistory(fileId as number),
    enabled: fileId != null,
    staleTime: 10_000,
  });
  if (q.isLoading) return <div className="px-3 py-4 text-xs text-slate-500">Loading history…</div>;
  const events = q.data ?? [];
  if (!events.length) return <div className="px-3 py-4 text-xs text-slate-500">No review actions recorded yet.</div>;
  return (
    <div className="flex flex-col divide-y divide-slate-200">
      {events.map((e, i) => (
        <div key={i} className="px-3 py-2 text-xs">
          <div className="flex items-center gap-1.5 flex-wrap">
            {e.stage_author && <AuthorBadge name={e.stage_author} />}
            <span className="text-slate-700">{e.user_name ?? "Someone"}</span>
            <span className="text-slate-500">{ACTION_LABEL[e.action] ?? e.action}</span>
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {e.at ? formatDateTime(e.at, undefined, { dateStyle: "short", timeStyle: "short" }) : ""}
            {e.detail ? ` · ${e.detail}` : ""}
          </div>
        </div>
      ))}
    </div>
  );
}
