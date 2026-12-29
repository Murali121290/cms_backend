import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";

/**
 * A space the user types is always an ordinary space (U+0020).
 *
 * Browsers type a non-breaking space (U+00A0) instead when a space lands at the
 * end of a text run in contenteditable; on screen it showed as a special space
 * and Find could not match the typed words. Deliberate special spaces (Insert →
 * Special characters, paste) do not come through text input and are kept.
 */
export const TYPED_SPACE_RE = /[\u00a0]/g;

export function normaliseTypedText(text: string): string {
  return text.replace(TYPED_SPACE_RE, " ");
}

export const normalTypedSpacesKey = new PluginKey("normalTypedSpaces");

export const NormalTypedSpaces = Extension.create({
  name: "normalTypedSpaces",

  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: normalTypedSpacesKey,
        props: {
          handleTextInput(view, from, to, text) {
            if (!text.includes("\u00a0")) return false;
            view.dispatch(view.state.tr.insertText(normaliseTypedText(text), from, to));
            return true;
          },
        },
      }),
    ];
  },
});
