/**
 * Regression tests for the ReferenceHighlight extension.
 *
 * QA reported that clicking the "★ First Occurrence · Reference" row on
 * an AB02 "Repeated Expansion" finding card scrolls to the right
 * paragraph but does NOT visibly highlight the ``blood pressure (BP)``
 * span. These tests exercise the full ``referenceHighlightKey`` meta
 * dispatch end-to-end: given a paragraph carrying ``paraIdx`` + inline
 * text, after dispatching a target the plugin's decoration set must
 * contain exactly one ``Decoration.inline`` over the intended range,
 * annotated with the ``data-reference-highlight`` attribute so the
 * green-outline CSS applies.
 *
 * The tests are deliberately self-contained — they mount TipTap with
 * only the custom Paragraph extension (that exposes ``paraIdx``) plus
 * ReferenceHighlight, so a regression in the plugin's apply /
 * buildDecorations path fails loudly without the full WysiwygEditor
 * stack.
 */
import { describe, it, expect } from "vitest";
import { Editor } from "@tiptap/core";
import { Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import {
  ReferenceHighlight,
  referenceHighlightKey,
} from "@/features/editor/ReferenceHighlight";

// Minimal paragraph with the ``paraIdx`` attribute exposed via
// ``data-para-idx`` — mirrors the CustomParagraph in WysiwygEditor.
const ParagraphWithParaIdx = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  addAttributes() {
    return {
      paraIdx: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-para-idx"),
        renderHTML: (attrs) =>
          attrs.paraIdx ? { "data-para-idx": attrs.paraIdx } : {},
      },
    };
  },
  parseHTML() {
    return [{ tag: "p" }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["p", HTMLAttributes, 0];
  },
});

function makeEditor(html: string) {
  return new Editor({
    extensions: [Document, Text, ParagraphWithParaIdx, ReferenceHighlight],
    content: html,
  });
}

describe("ReferenceHighlight", () => {
  it("paints an inline decoration over the target span when the meta is dispatched", () => {
    const editor = makeEditor(
      `<p data-para-idx="15">Her blood pressure (BP) is lower than normal.</p>`,
    );

    // Pre-dispatch: no decoration.
    const stateBefore = referenceHighlightKey.getState(editor.state);
    expect(stateBefore?.decorations.find().length).toBe(0);

    // "blood pressure (BP)" lives at offset [4, 23) in the paragraph
    // textContent: ``Her `` (4 chars) + ``blood pressure (BP)`` (19
    // chars) + `` is ...`` (remainder).
    const target = { paraIndex: 15, startOffset: 4, endOffset: 23 };
    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, target),
    );

    const stateAfter = referenceHighlightKey.getState(editor.state);
    const decos = stateAfter!.decorations.find();
    expect(decos.length).toBe(1);

    // The decoration must cover EXACTLY the target span in PM positions.
    // The paragraph opens at PM position 0; its first text pos is 1
    // (the paragraph's open token). So the span maps to [1+4, 1+23).
    expect(decos[0].from).toBe(1 + 4);
    expect(decos[0].to).toBe(1 + 23);

    // Decoration must declare the dedicated reference-highlight CSS
    // classes + data attribute. The amber/outline pulse CSS keys on
    // ``[data-reference-highlight="true"]`` AND
    // ``.occurrence-reference-active`` so both selectors must be set.
    const spec: any = (decos[0] as any).type.attrs;
    expect(spec.class).toContain("occurrence-reference");
    expect(spec.class).toContain("occurrence-reference-active");
    // The generic ``occurrence-*`` classes must NOT be on the span —
    // they would let the WysiwygEditor ``.occurrence-highlight`` orange
    // background (same !important weight) claim the span and hide the
    // amber reference colour. QA regression: this is the root cause of
    // the "scroll works, no highlight" bug reported against AB02 BP.
    expect(spec.class).not.toContain("occurrence-highlight");
    expect(spec.class).not.toContain("occurrence-abbreviations");
    expect(spec["data-reference-highlight"]).toBe("true");
    // The inline style on the decoration encodes amber background,
    // orange outline, and box-shadow — inline style beats every
    // external CSS rule regardless of specificity or !important, so
    // the highlight is guaranteed visible even against a conflicting
    // future stylesheet.
    expect(spec.style).toContain("background-color: rgba(251, 191, 36");
    expect(spec.style).toContain("outline: 2px solid #d97706");
    expect(spec.style).toContain("box-shadow: 0 0 0 4px rgba(217, 119, 6");
    expect(spec.style).toContain("border-bottom: 0");
  });

  it("renders the data-reference-highlight attribute in the DOM so the CSS applies", () => {
    const editor = makeEditor(
      `<p data-para-idx="7">The patient was treated for high blood pressure (BP).</p>`,
    );

    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 7,
        startOffset: 33,  // "blood pressure (BP)" begins at offset 33
        endOffset: 52,
      }),
    );

    // The decoration should be present in the editor DOM.
    const highlighted = editor.view.dom.querySelector(
      "[data-reference-highlight]",
    );
    expect(highlighted).not.toBeNull();
    expect(highlighted!.textContent).toBe("blood pressure (BP)");
  });

  it("supports jumping between different paragraphs without stale highlights", () => {
    const editor = makeEditor(
      `<p data-para-idx="1">blood pressure (BP) first mention.</p>` +
      `<p data-para-idx="2">A later BP reading.</p>`,
    );

    // First click: highlight the Para 1 reference.
    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 1,
        startOffset: 0,
        endOffset: 19,
      }),
    );
    let decos = referenceHighlightKey.getState(editor.state)!.decorations.find();
    expect(decos.length).toBe(1);
    // Para 1 text node starts at PM pos 1.
    expect(decos[0].from).toBe(1);
    expect(decos[0].to).toBe(20);

    // Second click: move to Para 2 — the old highlight should clear.
    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 2,
        startOffset: 8,
        endOffset: 10,
      }),
    );
    decos = referenceHighlightKey.getState(editor.state)!.decorations.find();
    expect(decos.length).toBe(1);
    // Para 1 closes at PM pos len(34)+1 = 35; Para 2 opens at 36.
    // Para 2 first text pos = 37.
    const expectedFrom = 37 + 8;
    expect(decos[0].from).toBe(expectedFrom);
    expect(decos[0].to).toBe(expectedFrom + 2);
  });

  it("clears the highlight when meta is dispatched as null", () => {
    const editor = makeEditor(
      `<p data-para-idx="1">blood pressure (BP) reference.</p>`,
    );

    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 1, startOffset: 0, endOffset: 19,
      }),
    );
    expect(
      referenceHighlightKey.getState(editor.state)!.decorations.find().length,
    ).toBe(1);

    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, null),
    );
    expect(
      referenceHighlightKey.getState(editor.state)!.decorations.find().length,
    ).toBe(0);
    expect(
      editor.view.dom.querySelector("[data-reference-highlight]"),
    ).toBeNull();
  });

  it("silently no-ops when the target paragraph does not exist", () => {
    const editor = makeEditor(
      `<p data-para-idx="1">Only this paragraph exists.</p>`,
    );

    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 999, startOffset: 0, endOffset: 5,
      }),
    );
    expect(
      referenceHighlightKey.getState(editor.state)!.decorations.find().length,
    ).toBe(0);
  });

  it("clamps the end offset to the paragraph size so an over-sized end still highlights the available range", () => {
    const editor = makeEditor(
      `<p data-para-idx="1">short</p>`,
    );

    editor.view.dispatch(
      editor.state.tr.setMeta(referenceHighlightKey, {
        paraIndex: 1, startOffset: 0, endOffset: 500,
      }),
    );
    const decos = referenceHighlightKey.getState(editor.state)!.decorations.find();
    expect(decos.length).toBe(1);
    expect(decos[0].from).toBe(1);
    expect(decos[0].to).toBe(1 + "short".length);
  });
});
