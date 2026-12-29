import { Extension, Mark, mergeAttributes } from "@tiptap/core";
import { Plugin, PluginKey, Selection } from "@tiptap/pm/state";
import { DecorationSet, Decoration } from "@tiptap/pm/view";
import { isHistoryTransaction } from "@tiptap/pm/history";
import { authorColorKey } from "./authorColors";

/** One action marking more text than this as inserted is not tracked automatically. */
export const LARGE_CHANGE_CHARS = 2000;
/** …or more than this share of the document (when it is also more than 500 characters). */
export const LARGE_CHANGE_SHARE = 0.2;

export interface LargeChangeInfo {
  /** characters the action would have marked as inserted */
  chars: number;
  /** share of the document's text (0–1) */
  share: number;
  /** the inserted ranges in the document right after the action */
  ranges: { from: number; to: number }[];
  author: string;
}

/** Inserted ranges of a transaction, in the positions of its resulting document. */
export function insertedRanges(tr: any): { from: number; to: number }[] {
  const out: { from: number; to: number }[] = [];
  tr.steps.forEach((step: any, si: number) => {
    const after = tr.mapping.slice(si + 1);
    step.getMap().forEach((_f: number, _t: number, newFrom: number, newTo: number) => {
      if (newTo <= newFrom) return;
      const from = after.map(newFrom, 1);
      const to = after.map(newTo, -1);
      if (to > from) out.push({ from, to });
    });
  });
  return out;
}

export function measureRanges(doc: any, ranges: { from: number; to: number }[]) {
  const size = doc.content.size;
  const chars = ranges.reduce(
    (n, r) => n + doc.textBetween(Math.max(0, r.from), Math.min(size, r.to), "\n", " ").length, 0);
  return { chars, share: chars / (doc.textContent.length || 1) };
}

export function isLargeChange(chars: number, share: number): boolean {
  return chars > LARGE_CHANGE_CHARS || (chars > 500 && share > LARGE_CHANGE_SHARE);
}

/** Undo / redo, and loads kept out of the undo history, are never new tracked edits. */
export function isUntrackedTransaction(tr: any): boolean {
  return Boolean(
    tr.getMeta("preventTrackChanges") ||
    tr.getMeta("addToHistory") === false ||
    isHistoryTransaction(tr),
  );
}

declare module '@tiptap/core' {
  interface Commands<ReturnType> {
    trackChanges: {
      acceptChange: (pos?: number) => ReturnType;
      rejectChange: (pos?: number) => ReturnType;
      acceptAllChanges: () => ReturnType;
      rejectAllChanges: () => ReturnType;
      /** Word "Accept" on a selection: only the selected part of each change; caret = the change under it. */
      acceptChangesInSelection: () => ReturnType;
      /** Word "Reject" on a selection: only the selected part of each change; caret = the change under it. */
      rejectChangesInSelection: () => ReturnType;
      /** Mark the given ranges as inserted by the current author (the large-change guard's "Keep it as tracked"). */
      trackRangesAsInserted: (ranges: { from: number; to: number }[]) => ReturnType;
    }
  }
}

// ── Define Ins Mark ──────────────────────────────────────────────────────────
export const Ins = Mark.create({
  name: "ins",
  // Non-inclusive: the mark must NOT extend to typing that happens at its
  // left/right boundary. ProseMirror's default (``inclusive: true``) causes
  // ``storedMarks`` to carry the mark when the caret sits at the boundary,
  // so the next keystroke would inherit the previous insertion's attrs. For
  // Track Changes that would double-mark new typing (the appendTransaction
  // below adds its own fresh ins mark), and when the caret sits adjacent to
  // a <del> run it would render typed characters as strikethrough-red AND
  // underline-green at the same time. Setting ``inclusive: false`` on both
  // sides is what Word-style track changes expect.
  inclusive: false,
  addAttributes() {
    return {
      author: {
        default: "Unknown",
        parseHTML: element => element.getAttribute("data-author") || "Unknown",
        renderHTML: attributes => ({ "data-author": attributes.author }),
      },
      date: {
        default: null,
        parseHTML: element => element.getAttribute("data-date"),
        renderHTML: attributes => attributes.date ? { "data-date": attributes.date } : {},
      },
      changeId: {
        default: null,
        parseHTML: element => element.getAttribute("data-change-id"),
        renderHTML: attributes => attributes.changeId ? { "data-change-id": attributes.changeId } : {},
      },
      // Word move: "from" (old place, shown struck) / "to" (new place); saved back as
      // w:moveFrom / w:moveTo instead of a plain deletion / insertion
      move: {
        default: null,
        parseHTML: element => element.getAttribute("data-move"),
        renderHTML: attributes => attributes.move ? { "data-move": attributes.move } : {},
      },
    };
  },
  parseHTML() {
    return [
      { tag: "ins" },
      { tag: "span", getAttrs: (node) => (node as HTMLElement).classList.contains("tc-insert") && null },
    ];
  },
  renderHTML({ HTMLAttributes }) {
    const author = HTMLAttributes["data-author"];
    const title = author ? `Inserted by ${author}` : undefined;
    const c = authorColorKey(author);
    return ["ins", mergeAttributes(HTMLAttributes, { class: "tc-insert", ...(title ? { title } : {}), ...(c ? { "data-tc-c": c } : {}) }), 0];
  },
});

// ── Define Del Mark ──────────────────────────────────────────────────────────
export const Del = Mark.create({
  name: "del",
  // Same rationale as ``Ins`` — the caret sitting at the end of a <del> run
  // (e.g. right after the user Backspace-deletes a word) must not inherit
  // the del mark onto the next typed character. Default ``inclusive: true``
  // would make the first replacement character render as strikethrough on
  // top of its green insertion styling.
  inclusive: false,
  addAttributes() {
    return {
      author: {
        default: "Unknown",
        parseHTML: element => element.getAttribute("data-author") || "Unknown",
        renderHTML: attributes => ({ "data-author": attributes.author }),
      },
      date: {
        default: null,
        parseHTML: element => element.getAttribute("data-date"),
        renderHTML: attributes => attributes.date ? { "data-date": attributes.date } : {},
      },
      changeId: {
        default: null,
        parseHTML: element => element.getAttribute("data-change-id"),
        renderHTML: attributes => attributes.changeId ? { "data-change-id": attributes.changeId } : {},
      },
      // Word move: "from" (old place, shown struck) / "to" (new place); saved back as
      // w:moveFrom / w:moveTo instead of a plain deletion / insertion
      move: {
        default: null,
        parseHTML: element => element.getAttribute("data-move"),
        renderHTML: attributes => attributes.move ? { "data-move": attributes.move } : {},
      },
    };
  },
  parseHTML() {
    return [
      { tag: "del" },
      { tag: "span", getAttrs: (node) => (node as HTMLElement).classList.contains("tc-delete") && null },
    ];
  },
  renderHTML({ HTMLAttributes }) {
    const author = HTMLAttributes["data-author"];
    const title = author ? `Deleted by ${author}` : undefined;
    const c = authorColorKey(author);
    return ["del", mergeAttributes(HTMLAttributes, { class: "tc-delete", ...(title ? { title } : {}), ...(c ? { "data-tc-c": c } : {}) }), 0];
  },
});

// ── Formatting change (Word w:rPrChange) ─────────────────────────────────────
// Imported as <span class="tc-format" data-author data-date data-change-id
// data-old-rpr="base64 of the old w:rPr">; kept as a mark so the save writes the
// w:rPrChange back and Word still shows "Formatted: …" by the original reviewer.
export const FormatChange = Mark.create({
  name: "formatChange",
  inclusive: false,
  excludes: "",
  addAttributes() {
    return {
      author: { default: null, parseHTML: el => el.getAttribute("data-author"),
        renderHTML: a => a.author ? { "data-author": a.author } : {} },
      date: { default: null, parseHTML: el => el.getAttribute("data-date"),
        renderHTML: a => a.date ? { "data-date": a.date } : {} },
      changeId: { default: null, parseHTML: el => el.getAttribute("data-change-id"),
        renderHTML: a => a.changeId ? { "data-change-id": a.changeId } : {} },
      oldRpr: { default: "", parseHTML: el => el.getAttribute("data-old-rpr") || "",
        renderHTML: a => ({ "data-old-rpr": a.oldRpr || "" }) },
    };
  },
  parseHTML() {
    return [{ tag: "span.tc-format", priority: 60 }];
  },
  renderHTML({ HTMLAttributes }) {
    const title = `Formatted${HTMLAttributes["data-author"] ? ` by ${HTMLAttributes["data-author"]}` : ""}`;
    return ["span", mergeAttributes(HTMLAttributes, { class: "tc-format", title }), 0];
  },
});

const trackChangesKey = new PluginKey<DecorationSet>("trackChanges");

// Look for an existing ins/del mark from the same author on the character
// immediately before `from` or immediately after `to`. When one is found we
// reuse its (author, date, changeId) so the new mark merges with it in
// ProseMirror's mark set — otherwise every keystroke would carry a fresh
// UUID and the DOM would fragment into one <ins>/<del> element per
// character. With per-element CSS padding on ``.tc-delete`` that fragmentation
// shows up as visible gaps between letters ("T H E  S T U D Y"); on the
// insertion side it causes discontinuous underlining and jittery kerning.
// Collapsing runs into a single DOM element also makes Accept/Reject operate
// on the whole edit session (one logical change) the way Word does.
export function findSessionChangeAttrs(
  doc: any,
  from: number,
  to: number,
  markName: "ins" | "del",
  author: string,
): { author: string; date: string; changeId: string } | null {
  const pickMark = (node: any) => {
    if (!node || !node.marks) return null;
    const m = node.marks.find(
      (mk: any) => mk.type.name === markName && mk.attrs.author === author,
    );
    if (!m) return null;
    return {
      author: m.attrs.author,
      date: m.attrs.date,
      changeId: m.attrs.changeId,
    };
  };
  try {
    if (from > 0) {
      const attrs = pickMark(doc.resolve(from).nodeBefore);
      if (attrs) return attrs;
    }
  } catch { /* position may be invalid mid-transaction; fall through */ }
  try {
    if (to < doc.content.size) {
      const attrs = pickMark(doc.resolve(to).nodeAfter);
      if (attrs) return attrs;
    }
  } catch { /* ignore */ }
  return null;
}

export function collectChanges(doc: any) {
  const changes: {
    from: number;
    to: number;
    type: "ins" | "del";
    text: string;
    author: string;
    date: string;
    changeId: string;
    move?: string | null;
    /** "Footnote 2" / "Endnote iii" for a change inside a note (or on its reference). */
    where?: string | null;
  }[] = [];

  // Changes inside a footnote / endnote say which one
  let inNote: { end: number; where: string } | null = null;
  const noteName = (kind: string, label: string) =>
    `${kind === "endnote" ? "Endnote" : "Footnote"} ${label || ""}`.trim();

  doc.descendants((node: any, pos: number) => {
    if (node.type?.name === "note") {
      inNote = { end: pos + node.nodeSize, where: noteName(node.attrs.kind, node.attrs.label) };
      return true;
    }
    if (inNote && pos >= inNote.end) inNote = null;
    // Text, and inline atoms such as a footnote reference, carry ins / del marks
    const isLeafInline = !node.isText && node.isInline && node.isLeaf;
    if (!node.isText && !isLeafInline) return true;

    const insMark = node.marks.find((m: any) => m.type.name === "ins");
    const delMark = node.marks.find((m: any) => m.type.name === "del");

    if (insMark || delMark) {
      let text = node.text || "";
      let where: string | null = inNote ? (inNote as { where: string }).where : null;
      if (node.type?.name === "noteRef") {
        text = `[${noteName(node.attrs.kind, node.attrs.label)}]`;
        where = where ?? noteName(node.attrs.kind, node.attrs.label);
      } else if (isLeafInline) {
        text = node.type?.name === "mathNode" ? "[equation]" : node.type?.name === "image" ? "[image]" : "";
      }

      // A text node can carry BOTH ins and del at once — that's the Word-style
      // "I inserted something, then deleted my own insertion" state. Emit a
      // separate entry per mark so Accept All / Reject All each drop the
      // right thing and the review panel lists both for review. Picking only
      // one (the previous ``activeMark = insMark || delMark``) would silently
      // discard the del, leaving a strikethrough run behind on Accept and
      // vanishing restored text on Reject.
      const emit = (mark: any, type: "ins" | "del") => {
        const { author, date, changeId, move } = mark.attrs;
        changes.push({
          from: pos,
          to: pos + node.nodeSize,
          type,
          text,
          author: author || "Unknown",
          date: date || "",
          changeId: changeId || "",
          move: move || null,
          where,
        });
      };
      if (insMark) emit(insMark, "ins");
      if (delMark) emit(delMark, "del");
    }
    return false;
  });

  // Coalesce consecutive same-type, same-changeId runs. When ins and del
  // entries interleave in ``changes`` (a text node that carries both marks
  // emits one entry per mark), the previous "merge with the immediately
  // preceding coalesced entry" rule would miss the real neighbour. Track the
  // last coalesced entry PER TYPE so ins–ins and del–del merges survive an
  // intervening entry of the other type.
  const coalesced: typeof changes = [];
  const lastIdxByKey = new Map<string, number>();
  const makeKey = (c: typeof changes[number]) =>
    `${c.type} ${c.changeId} ${c.where ?? ""}`;
  for (const change of changes) {
    const key = makeKey(change);
    const lastIdx = lastIdxByKey.get(key);
    if (lastIdx !== undefined) {
      const last = coalesced[lastIdx];
      if (last.to === change.from) {
        last.to = change.to;
        last.text += change.text;
        continue;
      }
    }
    lastIdxByKey.set(key, coalesced.length);
    coalesced.push(change);
  }

  return coalesced;
}

// Pick the tracked change whose range strictly contains ``pos`` (``from <=
// pos < to``). Prefers the change with the SMALLEST range when several
// qualify, so a del wrapped inside an ins is matched on its own and not
// via the surrounding ins. Falls back to any range whose ``to`` equals
// ``pos`` (caret sits at the end of the document) when nothing contains it.
function pickChangeAt(
  changes: ReturnType<typeof collectChanges>,
  pos: number,
) {
  let best: (typeof changes)[number] | null = null;
  for (const c of changes) {
    if (c.from <= pos && pos < c.to) {
      if (!best || c.to - c.from < best.to - best.from) best = c;
    }
  }
  if (best) return best;
  return changes.find((c) => c.to === pos) ?? null;
}

/** Changes overlapping [from, to), clipped to it (Word resolves only the selected part). */
export function changesInRange(
  changes: ReturnType<typeof collectChanges>,
  from: number,
  to: number,
) {
  return changes
    .filter((c) => c.from < to && c.to > from)
    .map((c) => ({ ...c, from: Math.max(c.from, from), to: Math.min(c.to, to) }));
}

/** Accept or reject the given changes in one transaction (mark removals first, then deletes high → low). */
function resolveChanges(
  state: any,
  changes: ReturnType<typeof collectChanges>,
  accept: boolean,
) {
  const tr = state.tr;
  tr.setMeta("preventTrackChanges", true);
  // accept: ins loses its mark, del text goes; reject: the other way round
  const keepType = accept ? "ins" : "del";
  const keepMark = state.schema.marks[keepType];
  changes.filter((c) => c.type === keepType).forEach((c) => {
    tr.removeMark(tr.mapping.map(c.from), tr.mapping.map(c.to), keepMark);
  });
  changes
    .filter((c) => c.type !== keepType)
    .sort((a, b) => b.from - a.from)
    .forEach((c) => {
      const f = tr.mapping.map(c.from);
      const t = tr.mapping.map(c.to);
      if (f < t) tr.delete(f, t);
    });
  return tr;
}

export const TrackChanges = Extension.create({
  name: "trackChanges",

  addStorage() {
    return {
      enabled: false,
      author: "Unknown",
      /** Called instead of tracking when one action would mark a very large amount of text as inserted. */
      onLargeChange: null as null | ((info: LargeChangeInfo) => void),
    };
  },

  addExtensions() {
    return [Ins, Del, FormatChange];
  },

  addCommands() {
    return {
      acceptChange: (pos?: number) => ({ state, dispatch }) => {
        const targetPos = pos !== undefined ? pos : state.selection.from;
        const changes = collectChanges(state.doc);
        // STRICT upper bound: at the boundary between two adjacent changes
        // (ins.to === del.from) an inclusive upper would match BOTH and
        // ``find`` would return the earlier one, so accepting the del
        // actually removed the ins mark. The review panel always passes
        // ``change.from`` for a specific change, which strict upper matches
        // uniquely because ``from < to`` for any non-empty change range.
        const change = pickChangeAt(changes, targetPos);
        if (!change) return false;

        if (dispatch) {
          const tr = state.tr;
          tr.setMeta("preventTrackChanges", true);
          if (change.type === "ins") {
            tr.removeMark(change.from, change.to, state.schema.marks.ins);
          } else {
            tr.delete(change.from, change.to);
          }
          dispatch(tr);
        }
        return true;
      },
      rejectChange: (pos?: number) => ({ state, dispatch }) => {
        const targetPos = pos !== undefined ? pos : state.selection.from;
        const changes = collectChanges(state.doc);
        const change = pickChangeAt(changes, targetPos);
        if (!change) return false;

        if (dispatch) {
          const tr = state.tr;
          tr.setMeta("preventTrackChanges", true);
          if (change.type === "ins") {
            tr.delete(change.from, change.to);
          } else {
            tr.removeMark(change.from, change.to, state.schema.marks.del);
          }
          dispatch(tr);
        }
        return true;
      },
      acceptAllChanges: () => ({ state, dispatch }) => {
        const changes = collectChanges(state.doc);
        if (changes.length === 0) return false;

        if (dispatch) {
          const tr = state.tr;
          tr.setMeta("preventTrackChanges", true);

          // Accept insertions first: just remove the "ins" mark (no position shift).
          const insChanges = changes.filter(c => c.type === "ins");
          insChanges.forEach(c => {
            const mappedFrom = tr.mapping.map(c.from);
            const mappedTo = tr.mapping.map(c.to);
            tr.removeMark(mappedFrom, mappedTo, state.schema.marks.ins);
          });

          // Delete deletions from highest to lowest position so each delete
          // does not shift positions of later (lower-index) deletes.
          const delChanges = changes
            .filter(c => c.type === "del")
            .sort((a, b) => b.from - a.from);
          delChanges.forEach(c => {
            // Re-map position through all prior steps in this transaction.
            const mappedFrom = tr.mapping.map(c.from);
            const mappedTo = tr.mapping.map(c.to);
            if (mappedFrom < mappedTo) {
              tr.delete(mappedFrom, mappedTo);
            }
          });

          dispatch(tr);
        }
        return true;
      },
      rejectAllChanges: () => ({ state, dispatch }) => {
        const changes = collectChanges(state.doc);
        if (changes.length === 0) return false;

        if (dispatch) {
          const tr = state.tr;
          tr.setMeta("preventTrackChanges", true);

          // Reject deletions first: just remove the "del" mark (no position shift).
          const delChanges = changes.filter(c => c.type === "del");
          delChanges.forEach(c => {
            const mappedFrom = tr.mapping.map(c.from);
            const mappedTo = tr.mapping.map(c.to);
            tr.removeMark(mappedFrom, mappedTo, state.schema.marks.del);
          });

          // Delete insertions from highest to lowest position so each delete
          // does not shift positions of later (lower-index) deletes.
          const insChanges = changes
            .filter(c => c.type === "ins")
            .sort((a, b) => b.from - a.from);
          insChanges.forEach(c => {
            // Re-map position through all prior steps in this transaction.
            const mappedFrom = tr.mapping.map(c.from);
            const mappedTo = tr.mapping.map(c.to);
            if (mappedFrom < mappedTo) {
              tr.delete(mappedFrom, mappedTo);
            }
          });

          dispatch(tr);
        }
        return true;
      },
      acceptChangesInSelection: () => ({ state, dispatch, commands }) => {
        const { from, to, empty } = state.selection;
        if (empty) return commands.acceptChange(from);
        const picked = changesInRange(collectChanges(state.doc), from, to);
        if (picked.length === 0) return false;
        if (dispatch) dispatch(resolveChanges(state, picked, true));
        return true;
      },
      trackRangesAsInserted: (ranges) => ({ state, dispatch }) => {
        const valid = ranges.filter((r) => r.from < r.to && r.to <= state.doc.content.size);
        if (valid.length === 0) return false;
        if (dispatch) {
          const tr = state.tr;
          tr.setMeta("preventTrackChanges", true);
          const attrs = {
            author: this.storage.author || "Unknown",
            date: new Date().toISOString(),
            changeId: crypto.randomUUID(),
          };
          valid.forEach((r) => tr.addMark(r.from, r.to, state.schema.marks.ins.create(attrs)));
          dispatch(tr);
        }
        return true;
      },
      rejectChangesInSelection: () => ({ state, dispatch, commands }) => {
        const { from, to, empty } = state.selection;
        if (empty) return commands.rejectChange(from);
        const picked = changesInRange(collectChanges(state.doc), from, to);
        if (picked.length === 0) return false;
        if (dispatch) dispatch(resolveChanges(state, picked, false));
        return true;
      },
    };
  },

  addProseMirrorPlugins() {
    const extension = this;

    return [
      new Plugin({
        key: trackChangesKey,
        state: {
          init: () => DecorationSet.empty,
          apply(tr, decorations, _oldState, newState) {
            decorations = decorations.map(tr.mapping, newState.doc);

            if (!extension.storage.enabled || !tr.docChanged || isUntrackedTransaction(tr)) {
              return decorations;
            }
            const m = measureRanges(newState.doc, insertedRanges(tr));
            if (isLargeChange(m.chars, m.share) && extension.storage.onLargeChange) {
              return decorations; // the large-change guard asks first
            }

            tr.steps.forEach((step) => {
              step.getMap().forEach((_f, _t, from, to) => {
                if (to > from) {
                  decorations = decorations.add(newState.doc, [
                    Decoration.inline(from, to, { class: "tc-insert" }),
                  ]);
                }
              });
            });

            return decorations;
          },
        },
        props: {
          decorations: (state) =>
            trackChangesKey.getState(state) ?? DecorationSet.empty,

          handleKeyDown(view, event) {
            if (!extension.storage.enabled) return false;

            const { state, dispatch } = view;
            const { selection } = state;
            const { empty, from, to } = selection;

            if (event.key === "Backspace") {
              const author = extension.storage.author || "Unknown";
              const freshAttrs = () => ({
                author,
                date: new Date().toISOString(),
                changeId: crypto.randomUUID(),
              });

              if (!empty) {
                const attrs =
                  findSessionChangeAttrs(state.doc, from, to, "del", author) ??
                  freshAttrs();
                const tr = state.tr.addMark(from, to, state.schema.marks.del.create(attrs));
                tr.setSelection(Selection.near(tr.doc.resolve(to)));
                tr.setMeta("preventTrackChanges", true);
                dispatch(tr);
                return true;
              } else {
                if (from > 1) {
                  const charFrom = from - 1;
                  const attrs =
                    findSessionChangeAttrs(state.doc, charFrom, from, "del", author) ??
                    freshAttrs();
                  const tr = state.tr.addMark(charFrom, from, state.schema.marks.del.create(attrs));
                  tr.setSelection(Selection.near(tr.doc.resolve(charFrom)));
                  tr.setMeta("preventTrackChanges", true);
                  dispatch(tr);
                  return true;
                }
              }
            }

            if (event.key === "Delete") {
              const author = extension.storage.author || "Unknown";
              const freshAttrs = () => ({
                author,
                date: new Date().toISOString(),
                changeId: crypto.randomUUID(),
              });

              if (!empty) {
                const attrs =
                  findSessionChangeAttrs(state.doc, from, to, "del", author) ??
                  freshAttrs();
                const tr = state.tr.addMark(from, to, state.schema.marks.del.create(attrs));
                tr.setSelection(Selection.near(tr.doc.resolve(from)));
                tr.setMeta("preventTrackChanges", true);
                dispatch(tr);
                return true;
              } else {
                if (from < state.doc.content.size - 1) {
                  const charTo = from + 1;
                  const attrs =
                    findSessionChangeAttrs(state.doc, from, charTo, "del", author) ??
                    freshAttrs();
                  const tr = state.tr.addMark(from, charTo, state.schema.marks.del.create(attrs));
                  tr.setSelection(Selection.near(tr.doc.resolve(charTo)));
                  tr.setMeta("preventTrackChanges", true);
                  dispatch(tr);
                  return true;
                }
              }
            }

            return false;
          },

          handleDOMEvents: {
            cut(view, event) {
              if (!extension.storage.enabled) return false;

              const { state, dispatch } = view;
              const { selection } = state;
              const { empty, from, to } = selection;

              if (!empty) {
                const text = state.doc.textBetween(from, to);
                event.clipboardData?.setData("text/plain", text);

                const author = extension.storage.author || "Unknown";
                const attrs =
                  findSessionChangeAttrs(state.doc, from, to, "del", author) ?? {
                    author,
                    date: new Date().toISOString(),
                    changeId: crypto.randomUUID(),
                  };

                const tr = state.tr.addMark(from, to, state.schema.marks.del.create(attrs));
                tr.setMeta("preventTrackChanges", true);
                dispatch(tr);

                event.preventDefault();
                return true;
              }
              return false;
            },
          },
        },

        appendTransaction(transactions, oldState, newState) {
          const isEnabled = extension.storage.enabled;
          if (!isEnabled) return;

          const docChanged = transactions.some((tr) => tr.docChanged);
          if (!docChanged) return;

          const tr = newState.tr;
          let modified = false;

          // Large-change guard: one action that would mark a very large amount of text as
          // inserted (a whole-document swap, an accidental mass replace) is not tracked
          // automatically; the page asks the user (undo it / keep it as tracked).
          const tracked = transactions.filter((t) => t.docChanged && !isUntrackedTransaction(t));
          if (tracked.length === 0) return;
          const ranges: { from: number; to: number }[] = [];
          tracked.forEach((t) => {
            const rest = transactions.slice(transactions.indexOf(t) + 1);
            ranges.push(...insertedRanges(t).map((r) => {
              let { from, to } = r;
              for (const later of rest) { from = later.mapping.map(from, 1); to = later.mapping.map(to, -1); }
              return { from, to };
            }).filter((r) => r.to > r.from));
          });
          const { chars, share } = measureRanges(newState.doc, ranges);
          if (isLargeChange(chars, share)) {
            const cb = extension.storage.onLargeChange;
            if (cb) {
              const info: LargeChangeInfo = { chars, share, ranges, author: extension.storage.author || "Unknown" };
              setTimeout(() => cb(info), 0);
              return; // not tracked until the user says so
            }
          }

          transactions.forEach((transaction) => {
            if (isUntrackedTransaction(transaction)) {
              return;
            }

            const author = extension.storage.author || "Unknown";
            // Per-transaction default used only when no adjacent ins run
            // exists to extend. Keeping it per-transaction (rather than
            // per-step) preserves the previous behaviour where multiple
            // simultaneous inserts in one transaction share a changeId.
            let defaultAttrs: { author: string; date: string; changeId: string } | null = null;
            const takeDefaultAttrs = () => {
              if (!defaultAttrs) {
                defaultAttrs = {
                  author,
                  date: new Date().toISOString(),
                  changeId: crypto.randomUUID(),
                };
              }
              return defaultAttrs;
            };

            transaction.steps.forEach((step) => {
              const map = step.getMap();
              map.forEach((_from, _to, newFrom, newTo) => {
                if (newTo > newFrom) {
                  const mappedFrom = tr.mapping.map(newFrom);
                  const mappedTo = tr.mapping.map(newTo);

                  // Reuse an adjacent ins run's attrs when the caret is
                  // continuing the same author's insertion. This makes
                  // consecutive keystrokes collapse into a single <ins>
                  // DOM element instead of one <ins> per character.
                  const attrs =
                    findSessionChangeAttrs(tr.doc, mappedFrom, mappedTo, "ins", author) ??
                    takeDefaultAttrs();
                  tr.addMark(mappedFrom, mappedTo, newState.schema.marks.ins.create(attrs));
                  modified = true;
                }
              });
            });
          });

          if (modified) {
            tr.setMeta("preventTrackChanges", true);
            return tr;
          }
        },
      }),
    ];
  },
});
