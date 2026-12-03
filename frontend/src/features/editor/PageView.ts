/**
 * Page view: the document shown in pages like Word, with each page's footnotes at its
 * bottom (under a short separator line) and endnotes after the text.
 *
 * The footnotes stay real, editable nodes of the document (Notes.ts): this plugin only
 * places them. It measures the top-level blocks, breaks pages where a page's text plus
 * its footnotes no longer fit, inserts a page-break widget that fills the rest of the page
 * (its lower part is the page's footnote area), and positions each footnote over that
 * area with a node decoration. Editing a footnote in place therefore uses the same Track
 * Changes, comments, find/replace and findings as the body.
 *
 * Page breaks approximate Word's (fonts and printer metrics differ); the saved .docx keeps
 * Word's own layout. Toggle with editor.commands.togglePageView().
 */
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet, type EditorView } from "@tiptap/pm/view";
import type { Node as PMNode } from "@tiptap/pm/model";
import { noteKey } from "./noteNumbering";
import { noteSettingsOf } from "./Notes";

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    pageView: {
      togglePageView: (on?: boolean) => ReturnType;
    };
  }
}

export const pageViewKey = new PluginKey<PageViewState>("pageView");

/** Letter / A4 text area at 96 dpi: 9 in of text, a gap between pages. */
export const PAGE_TEXT_HEIGHT = 864;
const PAGE_GAP = 36;
const SEPARATOR = 14;

interface PageViewState {
  decos: DecorationSet;
  active: boolean;
}

interface Page {
  firstPos: number;
  used: number;
  notesH: number;
  notes: string[];
}

function blockHeight(el: HTMLElement | null): number {
  if (!el || el.nodeType !== 1) return 0;
  let h = el.offsetHeight;
  try {
    const cs = window.getComputedStyle(el);
    h += (parseFloat(cs.marginTop) || 0) + (parseFloat(cs.marginBottom) || 0);
  } catch { /* jsdom */ }
  return h;
}

function footnoteKeysIn(node: PMNode): string[] {
  const keys: string[] = [];
  node.descendants((n) => {
    if (n.type.name === "noteRef" && n.attrs.kind === "footnote" && n.attrs.noteId) {
      keys.push(noteKey("footnote", n.attrs.noteId));
    }
    return n.type.name !== "notesSection";
  });
  return keys;
}

/** Split the document into pages (pure, given measured heights). Exported for tests. */
export function paginate(
  blocks: { pos: number; height: number; footnotes: string[] }[],
  noteHeights: Map<string, number>,
  pageHeight = PAGE_TEXT_HEIGHT,
): Page[] {
  const pages: Page[] = [];
  let page: Page | null = null;
  const placed = new Set<string>();
  for (const b of blocks) {
    const fresh = b.footnotes.filter((k) => !placed.has(k));
    if (!page) page = { firstPos: b.pos, used: 0, notesH: 0, notes: [] };
    const nh = fresh.reduce((s, k) => s + (noteHeights.get(k) ?? 20), 0)
      + (fresh.length && !page.notes.length ? SEPARATOR : 0);
    if (page.used > 0 && page.used + b.height + page.notesH + nh > pageHeight) {
      pages.push(page);
      page = { firstPos: b.pos, used: 0, notesH: 0, notes: [] };
    }
    const nh2 = fresh.reduce((s, k) => s + (noteHeights.get(k) ?? 20), 0)
      + (fresh.length && !page.notes.length ? SEPARATOR : 0);
    page.used += b.height;
    page.notesH += nh2;
    page.notes.push(...fresh);
    fresh.forEach((k) => placed.add(k));
  }
  if (page) pages.push(page);
  return pages;
}

function spacer(pageNo: number, fill: number, notesH: number, last: boolean): HTMLElement {
  const el = document.createElement("div");
  el.className = "pv-break";
  el.setAttribute("contenteditable", "false");
  el.dataset.page = String(pageNo);
  el.style.height = `${Math.max(0, fill) + (last ? 0 : PAGE_GAP)}px`;
  el.dataset.notesH = String(notesH);
  if (notesH > 0) {
    const sep = document.createElement("div");
    sep.className = "pv-footnote-separator";
    sep.style.bottom = `${(last ? 0 : PAGE_GAP) + notesH - 4}px`;
    el.appendChild(sep);
  }
  const lab = document.createElement("div");
  lab.className = "pv-page-label";
  lab.textContent = `Page ${pageNo}`;
  el.appendChild(lab);
  if (!last) {
    const gap = document.createElement("div");
    gap.className = "pv-gap";
    gap.style.height = `${PAGE_GAP}px`;
    el.appendChild(gap);
  }
  return el;
}

export const PageView = Extension.create({
  name: "pageView",

  addStorage() {
    return { enabled: true };
  },

  addCommands() {
    return {
      togglePageView:
        (on?: boolean) =>
        ({ tr, dispatch }) => {
          const st: any = (this as any).storage;
          st.enabled = on ?? !st.enabled;
          if (dispatch) {
            tr.setMeta(pageViewKey, { refresh: true });
            tr.setMeta("addToHistory", false);
            dispatch(tr);
          }
          return true;
        },
    };
  },

  addProseMirrorPlugins() {
    const storage: any = this.storage;
    const editor: any = this.editor;

    const layout = (view: EditorView) => {
      if ((view as any).isDestroyed || !view.dom.isConnected) return;
      const doc = view.state.doc;
      const st = pageViewKey.getState(view.state);
      const hasFootnotes = (() => {
        let found = false;
        doc.forEach((n) => {
          if (n.type.name === "notesSection" && n.attrs.kind === "footnote") found = true;
        });
        return found;
      })();
      if (!storage.enabled || !hasFootnotes) {
        if (st?.active || st?.decos !== DecorationSet.empty) {
          view.dispatch(view.state.tr
            .setMeta(pageViewKey, { decos: DecorationSet.empty, active: false })
            .setMeta("addToHistory", false));
        }
        return;
      }
      if (!st?.active) {
        // Switch the page-view CSS on first, then measure with it applied
        view.dispatch(view.state.tr.setMeta(pageViewKey, { active: true }).setMeta("addToHistory", false));
        requestAnimationFrame(() => layout(view));
        return;
      }

      // Footnote heights (the notes are laid out at the page width, out of the flow)
      const noteHeights = new Map<string, number>();
      const notePos = new Map<string, { pos: number; size: number }>();
      const blocks: { pos: number; height: number; footnotes: string[] }[] = [];
      doc.forEach((node, offset) => {
        if (node.type.name === "notesSection" && node.attrs.kind === "footnote") {
          node.forEach((n, off) => {
            const p = offset + 1 + off;
            const k = noteKey("footnote", n.attrs.noteId);
            notePos.set(k, { pos: p, size: n.nodeSize });
            const dom = view.nodeDOM(p) as HTMLElement | null;
            noteHeights.set(k, dom?.offsetHeight || 20);
          });
          return;
        }
        blocks.push({
          pos: offset,
          height: blockHeight(view.nodeDOM(offset) as HTMLElement | null),
          footnotes: footnoteKeysIn(node),
        });
      });
      const pages = paginate(blocks, noteHeights);

      // Page breaks (fill the rest of each page; its lower part is the footnote area)
      const decos: Decoration[] = [];
      pages.forEach((p, i) => {
        const last = i === pages.length - 1;
        const at = last ? doc.content.size : pages[i + 1].firstPos;
        decos.push(Decoration.widget(at, () => spacer(i + 1, PAGE_TEXT_HEIGHT - p.used, p.notesH, last), {
          side: last ? 1 : -1,
          key: `pv-${i}-${Math.round(p.used)}-${Math.round(p.notesH)}-${last ? "l" : ""}`,
          ignoreSelection: true,
        }));
      });
      // Restart each page: tell the numbering which page each reference is on
      if (noteSettingsOf(doc, "footnote").numRestart === "eachPage" && editor?.commands?.setNotePages) {
        const pageOf = new Map<string, number>();
        pages.forEach((p, i) => p.notes.forEach((k) => pageOf.set(k, i + 1)));
        const sig = [...pageOf.entries()].join("|");
        if (sig !== (storage as any)._pagesSig) {
          (storage as any)._pagesSig = sig;
          setTimeout(() => editor.commands.setNotePages(pageOf), 0);
        }
      }
      view.dispatch(view.state.tr
        .setMeta(pageViewKey, { decos: DecorationSet.create(doc, decos), pages, notePos })
        .setMeta("addToHistory", false));

      // Second pass: put each footnote over its page's footnote area
      requestAnimationFrame(() => placeNotes(view, pages, notePos, noteHeights));
    };

    const placeNotes = (
      view: EditorView,
      pages: Page[],
      notePos: Map<string, { pos: number; size: number }>,
      noteHeights: Map<string, number>,
    ) => {
      if ((view as any).isDestroyed) return;
      const root = view.dom as HTMLElement;
      const breaks = Array.from(root.querySelectorAll<HTMLElement>(":scope > .pv-break"));
      const current = pageViewKey.getState(view.state)?.decos ?? DecorationSet.empty;
      const nodeDecos: Decoration[] = [];
      const orphanTop = (() => {
        const lastBreak = breaks[breaks.length - 1];
        return lastBreak ? lastBreak.offsetTop + lastBreak.offsetHeight : root.scrollHeight;
      })();
      const placed = new Set<string>();
      pages.forEach((p, i) => {
        const br = breaks[i];
        if (!br) return;
        const gap = i === pages.length - 1 ? 0 : PAGE_GAP;
        let top = br.offsetTop + br.offsetHeight - gap - p.notesH + SEPARATOR;
        for (const k of p.notes) {
          const np = notePos.get(k);
          if (!np) continue;
          nodeDecos.push(Decoration.node(np.pos, np.pos + np.size, { class: "pv-placed", style: `top:${Math.round(top)}px` }));
          top += noteHeights.get(k) ?? 20;
          placed.add(k);
        }
      });
      // Notes without a reference on any page go after the last page
      let top = orphanTop + 8;
      notePos.forEach((np, k) => {
        if (placed.has(k)) return;
        nodeDecos.push(Decoration.node(np.pos, np.pos + np.size, { class: "pv-placed pv-orphan", style: `top:${Math.round(top)}px` }));
        top += noteHeights.get(k) ?? 20;
      });
      const merged = current.add(view.state.doc, nodeDecos);
      view.dispatch(view.state.tr.setMeta(pageViewKey, { decos: merged, placed: true }).setMeta("addToHistory", false));
    };

    return [
      new Plugin<PageViewState>({
        key: pageViewKey,
        state: {
          init: () => ({ decos: DecorationSet.empty, active: false }),
          apply(tr, value) {
            const meta = tr.getMeta(pageViewKey);
            const active = typeof meta?.active === "boolean" ? meta.active : value.active;
            if (meta?.decos) return { decos: meta.decos, active };
            return { decos: value.decos.map(tr.mapping, tr.doc), active };
          },
        },
        props: {
          decorations(state) {
            return pageViewKey.getState(state)?.decos ?? DecorationSet.empty;
          },
          attributes(state): Record<string, string> {
            return pageViewKey.getState(state)?.active ? { class: "page-view" } : {};
          },
        },
        view(view) {
          let timer: ReturnType<typeof setTimeout> | null = null;
          const schedule = (ms = 180) => {
            if (timer) clearTimeout(timer);
            timer = setTimeout(() => {
              timer = null;
              try {
                layout(view);
              } catch (e) {
                console.warn("Page view layout failed", e);
              }
            }, ms);
          };
          let ro: ResizeObserver | null = null;
          if (typeof ResizeObserver !== "undefined") {
            let lastW = 0;
            ro = new ResizeObserver((entries) => {
              const w = Math.round(entries[0]?.contentRect.width ?? 0);
              if (w !== lastW) {
                lastW = w;
                schedule(250);
              }
            });
            ro.observe(view.dom);
          }
          schedule(50);
          return {
            update(v, prev) {
              if (v.state.doc !== prev.doc) schedule();
            },
            destroy() {
              if (timer) clearTimeout(timer);
              ro?.disconnect();
            },
          };
        },
        appendTransaction(trs) {
          // A toggle asks for a new layout through a transaction meta
          if (trs.some((t) => t.getMeta(pageViewKey)?.refresh)) {
            setTimeout(() => {
              const view = editor?.view;
              if (view && !view.isDestroyed) layout(view);
            }, 0);
          }
          return null;
        },
      }),
    ];
  },
});
