// ReferenceHighlight — paints an inline decoration over the First
// Occurrence · Reference range when the reviewer clicks the reference
// row on an AB02 / AB04 / AB03 group card.
//
// A reference target is identified by (paraIdx, startOffset, endOffset)
// against the editor's DOCX paragraph indexing. Set via a transaction
// meta on ``referenceHighlightKey``; set to ``null`` to clear.
//
// Historical bug (fixed here): the span was previously decorated with
// ``occurrence-highlight`` + ``occurrence-abbreviations`` classes so it
// could inherit layout from the generic .occurrence-* rules. But
// WysiwygEditor's own ``.occurrence-highlight`` rule (an !important
// orange background) sits in a later-mounted <style> block and, with
// equal CSS specificity against the page's amber rule, blocked the
// amber outline from showing. QA reported this as "scroll works, no
// highlight". The fix:
//
//   1. Drop every generic ``occurrence-*`` class — the reference
//      decoration owns its own CSS surface via the dedicated
//      ``occurrence-reference-active`` class AND the
//      ``data-reference-highlight="true"`` attribute, both of which
//      are unique to this extension.
//   2. Set the visual styles INLINE on the decoration. Inline style
//      beats any external CSS regardless of specificity or !important
//      ordering, so no cascade collision can hide the highlight.
//   3. Keep the dedicated classes so the page-level CSS still gets
//      a shot at applying the pulse animation (which can't be done
//      inline).
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

export interface ReferenceTarget {
  paraIndex: number;
  startOffset: number;
  endOffset: number;
}

interface ReferenceHighlightState {
  decorations: DecorationSet;
  target: ReferenceTarget | null;
}

export const referenceHighlightKey = new PluginKey<ReferenceHighlightState>(
  "referenceHighlight",
);

function buildDecorations(
  doc: any,
  target: ReferenceTarget | null,
): DecorationSet {
  if (!target) return DecorationSet.empty;
  let fromPos: number | null = null;
  let toPos: number | null = null;
  doc.descendants((node: any, pos: number) => {
    if (fromPos !== null) return false;
    if (
      !node.isBlock ||
      !(node.type.name === "paragraph" || node.type.name.startsWith("heading"))
    ) {
      return true;
    }
    const raw = node.attrs?.paraIdx;
    const pi = raw != null ? parseInt(String(raw), 10) : NaN;
    if (!Number.isFinite(pi) || pi !== target.paraIndex) return true;
    const size = node.content.size;
    const s = Math.max(0, Math.min(size, target.startOffset));
    const e = Math.max(s, Math.min(size, target.endOffset));
    if (e <= s) return false;
    fromPos = pos + 1 + s;
    toPos = pos + 1 + e;
    return false;
  });
  if (fromPos === null || toPos === null) return DecorationSet.empty;
  // Dedicated classes ONLY — no ``occurrence-highlight`` /
  // ``occurrence-abbreviations`` so the generic .occurrence-* rules
  // defined elsewhere (WysiwygEditor's orange background, the page's
  // indigo abbreviation palette, selected-item green, …) cannot ever
  // claim the span and hide the amber outline.
  //
  // Inline ``style`` is authoritative — browsers apply inline style
  // above any external CSS rule regardless of specificity or
  // !important ordering, so the amber outline is guaranteed visible
  // even if a future stylesheet introduces a conflicting
  // ``.occurrence-*`` rule. The CSS also adds a pulse animation (which
  // must live in a stylesheet because keyframes can't be inlined).
  const classes = ["occurrence-reference", "occurrence-reference-active"].join(
    " ",
  );
  const inlineStyle = [
    "background-color: rgba(251, 191, 36, 0.35)",
    "color: inherit",
    "font-weight: 600",
    "text-decoration: none",
    "outline: 2px solid #d97706",
    "outline-offset: 1px",
    "border-radius: 4px",
    "box-shadow: 0 0 0 4px rgba(217, 119, 6, 0.22)",
    // border-bottom: none overrides WysiwygEditor's ``.occurrence-highlight``
    // orange border (which the span no longer has, but belt-and-braces).
    "border-bottom: 0",
    "padding: 1px 2px",
  ].join("; ");
  const dec = Decoration.inline(fromPos, toPos, {
    class: classes,
    "data-reference-highlight": "true",
    style: inlineStyle,
  });
  return DecorationSet.create(doc, [dec]);
}

export const ReferenceHighlight = Extension.create({
  name: "referenceHighlight",

  addProseMirrorPlugins() {
    return [
      new Plugin<ReferenceHighlightState>({
        key: referenceHighlightKey,
        state: {
          init() {
            return { decorations: DecorationSet.empty, target: null };
          },
          apply(tr, pluginState, _oldState, newState) {
            const meta = tr.getMeta(referenceHighlightKey);
            let target = pluginState.target;
            let changed = false;
            if (meta !== undefined) {
              // meta can be ``null`` to clear.
              target = meta as ReferenceTarget | null;
              changed = true;
            }
            if (tr.docChanged) changed = true;
            if (!changed) return pluginState;
            return {
              decorations: buildDecorations(newState.doc, target),
              target,
            };
          },
        },
        props: {
          decorations(state) {
            return (
              referenceHighlightKey.getState(state)?.decorations ??
              DecorationSet.empty
            );
          },
        },
      }),
    ];
  },
});
