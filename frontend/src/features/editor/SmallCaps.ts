import { Mark, mergeAttributes } from "@tiptap/core";

/**
 * Small capitals (Word w:smallCaps). AMA sets am/pm and AD/BC in small caps, so the
 * formatting must survive load → edit → save: the DOCX import writes
 * `<span style="font-variant: small-caps">`, this mark keeps it in the editor, and the
 * DOCX save turns `font-variant: small-caps` back into `w:smallCaps`.
 *
 * A style rule (not a tag rule) so it combines with other marks on the same span
 * (text style, character style, links).
 */
export const SmallCaps = Mark.create({
  name: "smallCaps",
  keepOnSplit: true,
  inclusive: true,

  parseHTML() {
    return [
      {
        style: "font-variant",
        getAttrs: (value) => (typeof value === "string" && value.toLowerCase().includes("small-caps") ? {} : false),
      },
    ];
  },

  renderHTML({ HTMLAttributes }) {
    return ["span", mergeAttributes(HTMLAttributes, { style: "font-variant: small-caps" }), 0];
  },
});
