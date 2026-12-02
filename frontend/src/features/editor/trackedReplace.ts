import type { Mark, Schema } from "@tiptap/pm/model";
import type { Transaction } from "@tiptap/pm/state";

/**
 * Replace a range so the new text carries EXACTLY the formatting of the text it replaces:
 * italic stays italic, bold stays bold, superscript / subscript, underline, the author's
 * own strikethrough, font, size, colour, highlight colour, character style, link and small
 * caps all carry over. Only the review marks (tracked-change and finding highlights) are
 * dropped. With Track Changes ON the original is marked deleted and the new text inserted
 * with an insertion mark; OFF, the text is replaced in place with the same marks.
 *
 * Used by every path that changes text on the review pages (Track Changes Fix, Quick Fix /
 * Accept, Replace & Next, Apply All, the Edit popover, Replace in Editor, special characters).
 */

/** Marks that only DISPLAY review state; they never move onto replacement text. */
const REVIEW_MARKS = new Set(["del", "ins", "occurrenceHighlight", "referenceHighlight", "searchReplace"]);
/** The yellow "Highlight Only" fix colour (a review marker, not the author's highlight). */
const REVIEW_HIGHLIGHT = "#fef08a";

export interface ReplaceFormat {
  italic?: boolean;
  bold?: boolean;
}

export interface TrackedReplaceOptions {
  track: boolean;
  author?: string;
  date?: string;
  changeId?: string;
  /** Formatting the chosen option sets (p value italic/roman, bold part labels). */
  format?: ReplaceFormat | null;
}

/** Formatting marks of the text being replaced: those of its first character. */
export function marksOfRange(tr: Transaction, from: number, to: number): readonly Mark[] {
  let marks: readonly Mark[] | null = null;
  tr.doc.nodesBetween(from, to, (node) => {
    if (marks === null && node.isText) {
      marks = node.marks;
      return false;
    }
    return marks === null;
  });
  return marks ?? tr.doc.resolve(from).marks();
}

/** Keep the author's formatting, drop review marks, then apply the option's format change. */
export function contentMarks(marks: readonly Mark[], schema: Schema, format?: ReplaceFormat | null): Mark[] {
  let kept = marks.filter(
    (m) =>
      !REVIEW_MARKS.has(m.type.name) &&
      !(m.type.name === "highlight" && String(m.attrs?.color || "").toLowerCase() === REVIEW_HIGHLIGHT),
  );
  const toggle = (name: "italic" | "bold", on: boolean | undefined) => {
    if (on === undefined) return;
    const type = schema.marks[name];
    if (!type) return;
    kept = kept.filter((m) => m.type !== type);
    if (on) kept.push(type.create());
  };
  toggle("italic", format?.italic);
  toggle("bold", format?.bold);
  return kept;
}

/**
 * Replace [from, to) with `text` (empty = delete). Returns the position after the new text.
 * The transaction is marked `preventTrackChanges`: the marks are set here explicitly.
 */
export function trackedReplace(
  tr: Transaction,
  schema: Schema,
  from: number,
  to: number,
  text: string,
  opts: TrackedReplaceOptions,
): number {
  const marks = contentMarks(marksOfRange(tr, from, to), schema, opts.format);
  const delType = schema.marks.del;
  const insType = schema.marks.ins;
  const attrs = { author: opts.author || "Reviewer", date: opts.date || new Date().toISOString(), changeId: opts.changeId };
  let end = to;

  if (opts.track && delType && insType) {
    if (to > from) tr.addMark(from, to, delType.create(attrs));
    if (text) {
      tr.insert(to, schema.text(text, [...marks, insType.create(attrs)]));
      end = to + text.length;
    }
  } else if (text) {
    tr.replaceWith(from, to, schema.text(text, marks));
    end = from + text.length;
  } else if (to > from) {
    tr.delete(from, to);
    end = from;
  }
  tr.setMeta("preventTrackChanges", true);
  return end;
}

/** True while any text in the document still carries this tracked-change id. */
export function hasChange(doc: { descendants: (f: (n: any) => boolean | void) => void }, changeId: string): boolean {
  let found = false;
  doc.descendants((node: any) => {
    if (found) return false;
    if (node.isText && node.marks?.some((m: Mark) => (m.type.name === "ins" || m.type.name === "del") && m.attrs?.changeId === changeId)) {
      found = true;
      return false;
    }
    return true;
  });
  return found;
}

/**
 * Reject one tracked change (Revert): its inserted text is removed and its deleted text is
 * restored, leaving every other edit alone. Returns false when the change is not found.
 */
export function rejectChange(tr: Transaction, schema: Schema, changeId: string): boolean {
  const insRanges: [number, number][] = [];
  const delRanges: [number, number][] = [];
  tr.doc.descendants((node, pos) => {
    if (!node.isText) return true;
    for (const m of node.marks) {
      if (m.attrs?.changeId !== changeId) continue;
      if (m.type.name === "ins") insRanges.push([pos, pos + node.nodeSize]);
      if (m.type.name === "del") delRanges.push([pos, pos + node.nodeSize]);
    }
    return true;
  });
  if (!insRanges.length && !delRanges.length) return false;
  const delType = schema.marks.del;
  for (const [a, b] of delRanges) tr.removeMark(a, b, delType);
  for (const [a, b] of insRanges.sort((x, y) => y[0] - x[0])) tr.delete(a, b);
  tr.setMeta("preventTrackChanges", true);
  return true;
}
