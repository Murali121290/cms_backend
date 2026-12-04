/**
 * Word footnotes and endnotes in the review editor.
 *
 * The importer (app/processing/docx_to_xhtml_runs.py) sends
 *   <sup class="note-ref" data-note="footnote" data-note-id="3" data-label="1">1</sup>
 *   <section class="notes" data-note="footnote" data-num-fmt="decimal" …>
 *     <div class="note" data-note="footnote" data-note-id="3"><p data-note-para="0">…</p></div>
 *   </section>
 * and the save (xhtml_to_docx_delta.py) writes note text back into footnotes.xml /
 * endnotes.xml. Here:
 *  - noteRef: inline atom; Track Changes marks it like text (ins / del, stage author).
 *  - notesSection > note > paragraphs: the note text, edited like body text (Track
 *    Changes, comments, find/replace and findings all work inside notes).
 *  - Labels are renumbered on every change from the section's numbering settings.
 *  - A note goes when its reference goes (deleted with Track Changes off, a tracked
 *    deletion accepted, a tracked insertion rejected); a note can't be removed while its
 *    reference stays.
 */
import { Node, mergeAttributes } from "@tiptap/core";
import { Plugin, PluginKey, TextSelection, type Transaction, type EditorState } from "@tiptap/pm/state";
import type { Node as PMNode } from "@tiptap/pm/model";
import {
  computeNoteLabels,
  NOTE_DEFAULTS,
  noteKey,
  type NoteKind,
  type NoteSettings,
  type RefOccurrence,
} from "./noteNumbering";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    notes: {
      /** Insert a footnote / endnote at the cursor and move the cursor into its text. */
      insertNote: (kind: NoteKind) => ReturnType;
      /** Delete a note: tracked (reference struck through) when Track Changes is on. */
      deleteNote: (kind: NoteKind, noteId: string) => ReturnType;
      /** Footnote & Endnote settings (number format, start, restart, position). */
      setNoteSettings: (kind: NoteKind, settings: Partial<NoteSettings>) => ReturnType;
      /** Page numbers of references (page view), used by "restart each page". */
      setNotePages: (pages: Map<string, number>) => ReturnType;
    };
  }
}

export const notesPluginKey = new PluginKey<NotesPluginState>("notes");
const NOTE_TYPES = new Set(["noteRef", "note", "notesSection"]);

interface NotesPluginState {
  pages: Map<string, number>;
}

const kindLabel = (kind: string) => (kind === "endnote" ? "Endnote" : "Footnote");

// ── Nodes ────────────────────────────────────────────────────────────────────

export const NoteRef = Node.create({
  name: "noteRef",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  marks: "_",

  addAttributes() {
    return {
      kind: {
        default: "footnote",
        parseHTML: (el) => (el.getAttribute("data-note") === "endnote" ? "endnote" : "footnote"),
        renderHTML: (a) => ({ "data-note": a.kind }),
      },
      noteId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-note-id"),
        renderHTML: (a) => (a.noteId ? { "data-note-id": a.noteId } : {}),
      },
      label: {
        default: "",
        parseHTML: (el) => el.getAttribute("data-label") || el.textContent || "",
        renderHTML: (a) => ({ "data-label": a.label || "" }),
      },
      customMark: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-custom-mark"),
        renderHTML: (a) => (a.customMark ? { "data-custom-mark": a.customMark } : {}),
      },
    };
  },

  parseHTML() {
    // Above the Superscript mark, which would otherwise turn the reference into a digit
    return [{ tag: "sup.note-ref", priority: 1000 }];
  },

  renderHTML({ node, HTMLAttributes }) {
    return [
      "sup",
      mergeAttributes(HTMLAttributes, {
        class: "note-ref",
        title: `${kindLabel(node.attrs.kind)} ${node.attrs.label || ""}`.trim(),
      }),
      node.attrs.label || "•",
    ];
  },

  renderText({ node }) {
    return "";  // a reference is not part of the sentence text (find/replace, findings)
  },

  addKeyboardShortcuts() {
    // With Track Changes on, Backspace / Delete strike the reference through (TrackChanges).
    // With it off they delete the reference and its note, after a confirmation.
    const guard = (dir: "back" | "fwd") => () => {
      const ed: any = this.editor;
      if (ed.storage?.trackChanges?.enabled) return false;
      const { state } = ed;
      const { selection } = state;
      const found: PMNode[] = [];
      if (!selection.empty) {
        state.doc.nodesBetween(selection.from, selection.to, (n: PMNode) => {
          if (n.type.name === "noteRef") found.push(n);
        });
      } else {
        const n = dir === "back" ? selection.$from.nodeBefore : selection.$from.nodeAfter;
        if (n?.type.name === "noteRef") found.push(n);
      }
      if (!found.length) return false;
      const what = found.length === 1
        ? `${kindLabel(found[0].attrs.kind)} ${found[0].attrs.label} and its text`
        : `${found.length} notes and their text`;
      const ok = typeof window === "undefined" || window.confirm(`Delete ${what}?`);
      return !ok;  // true = handled (cancelled); false = let the deletion run
    };
    return {
      Backspace: guard("back"),
      Delete: guard("fwd"),
      "Mod-Alt-f": () => this.editor.commands.insertNote("footnote"),
      "Mod-Alt-d": () => this.editor.commands.insertNote("endnote"),
    };
  },
});

export const Note = Node.create({
  name: "note",
  content: "block+",
  defining: true,
  isolating: true,
  selectable: false,
  draggable: false,

  addAttributes() {
    return {
      kind: {
        default: "footnote",
        parseHTML: (el) => (el.getAttribute("data-note") === "endnote" ? "endnote" : "footnote"),
        renderHTML: (a) => ({ "data-note": a.kind }),
      },
      noteId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-note-id"),
        renderHTML: (a) => (a.noteId ? { "data-note-id": a.noteId } : {}),
      },
      label: {
        default: "",
        parseHTML: (el) => el.getAttribute("data-label") || "",
        renderHTML: (a) => ({ "data-label": a.label || "" }),
      },
    };
  },

  parseHTML() {
    return [{
      tag: "div.note",
      priority: 1000,
      contentElement: (el: HTMLElement) =>
        (el.querySelector(":scope > .note-body") as HTMLElement | null) ?? el,
    }];
  },

  renderHTML({ node, HTMLAttributes }) {
    return [
      "div",
      mergeAttributes(HTMLAttributes, { class: "note" }),
      ["span", { class: "note-label", contenteditable: "false", title: "Go to the reference" }, node.attrs.label || "•"],
      ["div", { class: "note-body" }, 0],
    ];
  },
});

export const NotesSection = Node.create({
  name: "notesSection",
  group: "block",
  content: "note+",
  defining: true,
  isolating: true,
  selectable: false,
  draggable: false,

  addAttributes() {
    const a = (name: string, html: string, dflt: any = null) => ({
      default: dflt,
      parseHTML: (el: HTMLElement) => el.getAttribute(html),
      renderHTML: (attrs: any) => (attrs[name] != null && attrs[name] !== "" ? { [html]: String(attrs[name]) } : {}),
    });
    return {
      kind: {
        default: "footnote",
        parseHTML: (el) => (el.getAttribute("data-note") === "endnote" ? "endnote" : "footnote"),
        renderHTML: (at) => ({ "data-note": at.kind }),
      },
      numFmt: a("numFmt", "data-num-fmt"),
      numStart: a("numStart", "data-num-start"),
      numRestart: a("numRestart", "data-num-restart"),
      pos: a("pos", "data-pos"),
    };
  },

  parseHTML() {
    return [{
      tag: "section.notes",
      priority: 1000,
      contentElement: (el: HTMLElement) =>
        (el.querySelector(":scope > .notes-body") as HTMLElement | null) ?? el,
    }];
  },

  renderHTML({ node, HTMLAttributes }) {
    return [
      "section",
      mergeAttributes(HTMLAttributes, { class: "notes" }),
      ["div", { class: "notes-heading", contenteditable: "false" }, node.attrs.kind === "endnote" ? "Endnotes" : "Footnotes"],
      ["div", { class: "notes-body" }, 0],
    ];
  },
});

// ── Reading the document ─────────────────────────────────────────────────────

export interface NoteInfo {
  kind: NoteKind;
  noteId: string;
  label: string;
  pos: number;
  node: PMNode;
}

export function sectionSettings(doc: PMNode): Partial<Record<NoteKind, Partial<NoteSettings>>> {
  const out: Partial<Record<NoteKind, Partial<NoteSettings>>> = {};
  doc.forEach((n) => {
    if (n.type.name !== "notesSection") return;
    const kind = n.attrs.kind as NoteKind;
    if (out[kind]) return;
    const s: Partial<NoteSettings> = {};
    if (n.attrs.numFmt) s.numFmt = n.attrs.numFmt;
    if (n.attrs.numStart) s.numStart = Number(n.attrs.numStart) || 1;
    if (n.attrs.numRestart) s.numRestart = n.attrs.numRestart;
    if (n.attrs.pos) s.pos = n.attrs.pos;
    out[kind] = s;
  });
  return out;
}

export function noteSettingsOf(doc: PMNode, kind: NoteKind): NoteSettings {
  return { ...NOTE_DEFAULTS[kind], ...(sectionSettings(doc)[kind] ?? {}) };
}

/** References (document order) and notes. */
export function scanNotes(doc: PMNode) {
  const refs: (RefOccurrence & { pos: number; node: PMNode })[] = [];
  const notes: NoteInfo[] = [];
  doc.descendants((node, pos) => {
    const t = node.type.name;
    if (t === "noteRef") {
      if (node.attrs.noteId) {
        refs.push({ kind: node.attrs.kind, noteId: node.attrs.noteId, customMark: node.attrs.customMark, pos, node });
      }
      return false;
    }
    if (t === "note") {
      if (node.attrs.noteId) {
        notes.push({ kind: node.attrs.kind, noteId: node.attrs.noteId, label: node.attrs.label, pos, node });
      }
      return true;  // references inside a note are not body references, but keep walking
    }
    return node.isBlock || node.type.name === "notesSection";
  });
  return { refs, notes };
}

export function findNoteRef(doc: PMNode, kind: string, noteId: string): { pos: number; node: PMNode } | null {
  let hit: { pos: number; node: PMNode } | null = null;
  doc.descendants((node, pos) => {
    if (hit) return false;
    if (node.type.name === "noteRef" && node.attrs.kind === kind && node.attrs.noteId === noteId) {
      hit = { pos, node };
      return false;
    }
    return true;
  });
  return hit;
}

export function findNote(doc: PMNode, kind: string, noteId: string): { pos: number; node: PMNode } | null {
  let hit: { pos: number; node: PMNode } | null = null;
  doc.descendants((node, pos) => {
    if (hit) return false;
    if (node.type.name === "note" && node.attrs.kind === kind && node.attrs.noteId === noteId) {
      hit = { pos, node };
      return false;
    }
    return node.type.name === "notesSection" || node.type.name === "doc";
  });
  return hit;
}

/** The note (kind / id / label) a document position sits in, if any. */
export function noteAt(doc: PMNode, pos: number): { kind: NoteKind; noteId: string; label: string } | null {
  try {
    const $p = doc.resolve(pos);
    for (let d = $p.depth; d > 0; d--) {
      const n = $p.node(d);
      if (n.type.name === "note") return { kind: n.attrs.kind, noteId: n.attrs.noteId, label: n.attrs.label };
    }
  } catch { /* position outside the doc */ }
  return null;
}

function touchesNotes(tr: Transaction): boolean {
  let hit = false;
  tr.steps.forEach((step, i) => {
    if (hit) return;
    const before = tr.docs[i];
    const after = i + 1 < tr.docs.length ? tr.docs[i + 1] : tr.doc;
    step.getMap().forEach((os, oe, ns, ne) => {
      if (hit) return;
      const check = (d: PMNode, a: number, b: number) => {
        if (b <= a) b = Math.min(a + 1, d.content.size);
        if (a >= d.content.size) return;
        d.nodesBetween(a, b, (n) => {
          if (NOTE_TYPES.has(n.type.name)) hit = true;
          return !hit;
        });
      };
      check(before, os, oe);
      check(after, ns, ne);
    });
  });
  return hit;
}

/** Note keys whose reference / note was wholly removed by the transaction's steps. */
function removedKeys(tr: Transaction, type: "noteRef" | "note"): Set<string> {
  const out = new Set<string>();
  tr.steps.forEach((step, i) => {
    const d = tr.docs[i];
    step.getMap().forEach((os, oe) => {
      if (oe <= os) return;
      d.nodesBetween(os, oe, (n, p) => {
        if (n.type.name === type && p >= os && p + n.nodeSize <= oe && n.attrs.noteId) {
          out.add(noteKey(n.attrs.kind, n.attrs.noteId));
        }
        return true;
      });
    });
  });
  return out;
}

// ── Extension ────────────────────────────────────────────────────────────────

export const Notes = NotesSection.extend({
  addExtensions() {
    return [NoteRef, Note];
  },

  addGlobalAttributes() {
    return [{
      types: ["paragraph", "heading"],
      attributes: {
        // Paragraph number inside a footnote / endnote (the save matches note paragraphs
        // by it). A paragraph split off with Enter is a new note paragraph.
        notePara: {
          default: null,
          keepOnSplit: false,
          parseHTML: (el: HTMLElement) => el.getAttribute("data-note-para"),
          renderHTML: (a: Record<string, any>) =>
            a.notePara != null ? { "data-note-para": a.notePara } : {},
        },
      },
    }];
  },

  addCommands() {
    return {
      insertNote:
        (kind: NoteKind) =>
        ({ state, tr, dispatch }) => {
          const { schema } = state;
          if (!schema.nodes.noteRef || !schema.nodes.note) return false;
          const $from = state.selection.$from;
          if (noteAt(state.doc, $from.pos)) return false;  // no notes inside notes
          if (!dispatch) return true;
          const noteId = `new-${crypto.randomUUID().slice(0, 8)}`;
          const ref = schema.nodes.noteRef.create({ kind, noteId, label: "" });
          tr.replaceSelectionWith(ref, true);
          const refPos = tr.mapping.map(state.selection.from, -1);

          const textStyle = kind === "endnote" ? "EndnoteText" : "FootnoteText";
          const para = schema.nodes.paragraph.create({ styleLabel: textStyle });
          const note = schema.nodes.note.create({ kind, noteId }, para);

          // Place the note in reference order inside its section
          const { refs, notes } = scanNotes(tr.doc);
          const order = refs.filter((r) => r.kind === kind).map((r) => noteKey(r.kind, r.noteId));
          const myIdx = order.indexOf(noteKey(kind, noteId));
          const notePos = new Map(notes.filter((n) => n.kind === kind).map((n) => [noteKey(n.kind, n.noteId), n]));
          let insertAt: number | null = null;
          for (const k of order.slice(myIdx + 1)) {
            const n = notePos.get(k);
            if (n) {
              insertAt = n.pos;
              break;
            }
          }
          let caret: number;
          if (insertAt === null) {
            let section: { pos: number; node: PMNode } | null = null;
            tr.doc.forEach((n, p) => {
              if (!section && n.type.name === "notesSection" && n.attrs.kind === kind) section = { pos: p, node: n };
            });
            if (section) {
              const s = section as { pos: number; node: PMNode };
              insertAt = s.pos + s.node.nodeSize - 1;
              tr.insert(insertAt, note);
              caret = insertAt + 2;
            } else {
              // New section; footnotes go before endnotes, both after the text
              let at = tr.doc.content.size;
              if (kind === "footnote") {
                tr.doc.forEach((n, p) => {
                  if (n.type.name === "notesSection" && n.attrs.kind === "endnote" && p < at) at = p;
                });
              }
              const sec = schema.nodes.notesSection.create({ kind }, note);
              tr.insert(at, sec);
              caret = at + 3;
            }
          } else {
            tr.insert(insertAt, note);
            caret = insertAt + 2;
          }
          try {
            tr.setSelection(TextSelection.create(tr.doc, caret));
          } catch {
            /* keep the selection after the reference */
          }
          void refPos;
          tr.scrollIntoView();
          dispatch(tr);
          return true;
        },

      deleteNote:
        (kind: NoteKind, noteId: string) =>
        ({ state, tr, dispatch, editor }) => {
          const ref = findNoteRef(state.doc, kind, noteId);
          const tc: any = (editor as any).storage?.trackChanges;
          if (!dispatch) return true;
          if (ref && tc?.enabled) {
            const delMark = state.schema.marks.del;
            if (!delMark) return false;
            tr.addMark(ref.pos, ref.pos + ref.node.nodeSize, delMark.create({
              author: tc.author || "Unknown",
              date: new Date().toISOString(),
              changeId: crypto.randomUUID(),
            }));
            tr.setMeta("preventTrackChanges", true);
          } else if (ref) {
            tr.delete(ref.pos, ref.pos + ref.node.nodeSize);  // the plugin removes the note
            tr.setMeta("preventTrackChanges", true);
          } else {
            const note = findNote(state.doc, kind, noteId);
            if (!note) return false;
            tr.delete(note.pos, note.pos + note.node.nodeSize);
            tr.setMeta(notesPluginKey, { internal: true });
            tr.setMeta("preventTrackChanges", true);
          }
          dispatch(tr);
          return true;
        },

      setNoteSettings:
        (kind: NoteKind, settings: Partial<NoteSettings>) =>
        ({ state, tr, dispatch }) => {
          let found = false;
          state.doc.forEach((n, p) => {
            if (n.type.name !== "notesSection" || n.attrs.kind !== kind) return;
            found = true;
            if (dispatch) {
              tr.setNodeMarkup(p, undefined, {
                ...n.attrs,
                ...(settings.numFmt ? { numFmt: settings.numFmt } : {}),
                ...(settings.numStart ? { numStart: String(settings.numStart) } : {}),
                ...(settings.numRestart ? { numRestart: settings.numRestart } : {}),
                ...(settings.pos ? { pos: settings.pos } : {}),
              });
            }
          });
          if (!found) return false;
          if (dispatch) {
            tr.setMeta("preventTrackChanges", true);
            tr.setMeta(notesPluginKey, { internal: true, relabel: true });
            dispatch(tr);
          }
          return true;
        },

      setNotePages:
        (pages: Map<string, number>) =>
        ({ tr, dispatch }) => {
          if (dispatch) {
            tr.setMeta(notesPluginKey, { pages, relabel: true });
            tr.setMeta("addToHistory", false);
            dispatch(tr);
          }
          return true;
        },
    };
  },

  addProseMirrorPlugins() {
    const relabel = (state: EditorState, pages: Map<string, number>, tr: Transaction): boolean => {
      const { refs, notes } = scanNotes(tr.doc);
      const settings = sectionSettings(tr.doc);
      const labels = computeNoteLabels(
        refs.map((r) => ({ ...r, page: pages.get(noteKey(r.kind, r.noteId)) })),
        settings,
      );
      let changed = false;
      const apply = (pos: number, node: PMNode) => {
        const want = labels.get(noteKey(node.attrs.kind, node.attrs.noteId));
        if (want !== undefined && want !== node.attrs.label) {
          tr.setNodeMarkup(pos, undefined, { ...node.attrs, label: want }, node.marks);
          changed = true;
        }
      };
      refs.forEach((r) => apply(r.pos, r.node));
      notes.forEach((n) => apply(n.pos, n.node));
      void state;
      return changed;
    };

    return [
      new Plugin<NotesPluginState>({
        key: notesPluginKey,
        state: {
          init: () => ({ pages: new Map() }),
          apply(tr, value) {
            const meta = tr.getMeta(notesPluginKey);
            if (meta?.pages) return { pages: meta.pages };
            return value;
          },
        },

        // A note can't disappear while its reference stays in the text
        filterTransaction(tr) {
          if (!tr.docChanged || tr.getMeta(notesPluginKey)?.internal) return true;
          const gone = removedKeys(tr, "note");
          if (!gone.size) return true;
          const { refs, notes } = scanNotes(tr.doc);
          const stillNoted = new Set(notes.map((n) => noteKey(n.kind, n.noteId)));
          const referenced = new Set(refs.map((r) => noteKey(r.kind, r.noteId)));
          for (const k of gone) {
            if (!stillNoted.has(k) && referenced.has(k)) return false;
          }
          return true;
        },

        appendTransaction(transactions, _old, newState) {
          const changedDoc = transactions.some((t) => t.docChanged);
          const forced = transactions.some((t) => t.getMeta(notesPluginKey)?.relabel);
          if (!changedDoc && !forced) return null;
          if (!forced && !transactions.some((t) => t.docChanged && touchesNotes(t))) return null;

          const tr = newState.tr;
          // Notes whose reference was removed go too (and an emptied section)
          const goneRefs = new Set<string>();
          transactions.forEach((t) => removedKeys(t, "noteRef").forEach((k) => goneRefs.add(k)));
          if (goneRefs.size) {
            const { refs, notes } = scanNotes(newState.doc);
            const present = new Set(refs.map((r) => noteKey(r.kind, r.noteId)));
            const doomed = notes
              .filter((n) => goneRefs.has(noteKey(n.kind, n.noteId)) && !present.has(noteKey(n.kind, n.noteId)))
              .sort((a, b) => b.pos - a.pos);
            for (const n of doomed) {
              const $p = tr.doc.resolve(tr.mapping.map(n.pos));
              const section = $p.parent;
              if (section.type.name === "notesSection" && section.childCount === 1) {
                const start = $p.before();
                tr.delete(start, start + section.nodeSize);
              } else {
                const p = tr.mapping.map(n.pos);
                tr.delete(p, p + n.node.nodeSize);
              }
            }
          }
          const pages = notesPluginKey.getState(newState)?.pages ?? new Map();
          const relabelled = relabel(newState, pages, tr);
          if (!tr.docChanged && !relabelled) return null;
          tr.setMeta("preventTrackChanges", true);
          tr.setMeta("addToHistory", false);
          tr.setMeta(notesPluginKey, { internal: true });
          return tr;
        },

        // Content given when the editor is created arrives without a transaction: number it once
        view(view) {
          setTimeout(() => {
            if ((view as any).isDestroyed) return;
            view.dispatch(view.state.tr
              .setMeta(notesPluginKey, { relabel: true })
              .setMeta("addToHistory", false)
              .setMeta("preventTrackChanges", true));
          }, 0);
          return {};
        },

        props: {
          handleClickOn(view, _pos, node, nodePos, event) {
            const target = event.target as HTMLElement | null;
            if (target?.closest?.(".note-label") && node.type.name === "note") {
              const ref = findNoteRef(view.state.doc, node.attrs.kind, node.attrs.noteId);
              if (ref) {
                scrollToPos(view, ref.pos);
                flash(view.nodeDOM(ref.pos) as HTMLElement | null);
              }
              return true;
            }
            if (node.type.name === "noteRef") {
              const note = findNote(view.state.doc, node.attrs.kind, node.attrs.noteId);
              if (note) flash(view.nodeDOM(note.pos) as HTMLElement | null, true);
              void nodePos;
              return false;  // keep the normal node selection
            }
            return false;
          },
        },
      }),
    ];
  },
});

export function scrollToPos(view: any, pos: number) {
  try {
    const dom = view.nodeDOM(pos) as HTMLElement | null;
    const el = dom && dom.nodeType === 1 ? dom : (view.domAtPos(pos).node as HTMLElement)?.parentElement;
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  } catch { /* ignore */ }
}

export function flash(el: HTMLElement | null, scroll = false) {
  if (!el || el.nodeType !== 1) return;
  if (scroll) el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("note-flash");
  window.setTimeout(() => el.classList.remove("note-flash"), 1600);
}

/** Jump to a note (or its reference) from a panel. */
export function locateNote(editor: any, kind: string, noteId: string, target: "note" | "ref" = "note") {
  if (!editor || editor.isDestroyed) return;
  const view = editor.view;
  const hit = target === "note"
    ? findNote(view.state.doc, kind, noteId)
    : findNoteRef(view.state.doc, kind, noteId);
  if (!hit) return;
  const el = view.nodeDOM(hit.pos) as HTMLElement | null;
  if (target === "note") {
    try {
      editor.chain().setTextSelection(hit.pos + 2).run();
    } catch { /* ignore */ }
  }
  flash(el, true);
}
