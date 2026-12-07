import { describe, it, expect, vi, afterEach } from "vitest";
import { Editor, Node } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import type { Node as PMNode } from "@tiptap/pm/model";
import {
  OccurrenceHighlight,
  occurrenceHighlightKey,
  computeOccurrencePlacements,
  type Occurrence,
} from "@/features/editor/OccurrenceHighlight";

const ParagraphWithParaIdx = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  addAttributes() {
    return {
      paraIdx: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-para-idx"),
        renderHTML: (attrs) => (attrs.paraIdx ? { "data-para-idx": attrs.paraIdx } : {}),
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
    extensions: [Document, Text, ParagraphWithParaIdx, OccurrenceHighlight],
    content: html,
  });
}

/** The original (pre-optimisation) full-scan matcher, kept as the oracle. */
function referencePlacements(doc: PMNode, occurrences: Occurrence[]) {
  const blocks: { pos: number; size: number; text: string; paraIdx: number | null }[] = [];
  doc.descendants((node, pos) => {
    if (node.isBlock && node.type.name === "paragraph") {
      const raw = node.attrs?.paraIdx != null ? parseInt(node.attrs.paraIdx, 10) : null;
      blocks.push({ pos, size: node.content.size, text: node.textContent, paraIdx: Number.isFinite(raw) ? raw : null });
    }
  });
  const out: { occIndex: number; from: number; to: number }[] = [];
  occurrences.forEach((occ, occIndex) => {
    if (!occ.surface) return;
    let best: (typeof blocks)[0] | null = null;
    let bestScore = Infinity;
    let bestStart = -1;
    for (let bi = 0; bi < blocks.length; bi++) {
      const b = blocks[bi];
      if (!b.text || !b.text.includes(occ.surface)) continue;
      const pd = b.paraIdx !== null ? Math.abs(b.paraIdx - occ.para_index) : Math.abs(bi - occ.para_index);
      let mp = -1;
      if (
        occ.match_start >= 0 &&
        occ.match_start + occ.surface.length <= b.text.length &&
        b.text.substring(occ.match_start, occ.match_start + occ.surface.length) === occ.surface
      ) {
        mp = occ.match_start;
      } else {
        let si = 0;
        let cd = Infinity;
        while (si <= b.text.length - occ.surface.length) {
          const f = b.text.indexOf(occ.surface, si);
          if (f === -1) break;
          const d = Math.abs(f - occ.match_start);
          if (d < cd) {
            cd = d;
            mp = f;
          }
          si = f + 1;
        }
      }
      if (mp !== -1) {
        const score = pd * 1000 + Math.abs(mp - occ.match_start);
        if (score < bestScore) {
          bestScore = score;
          best = b;
          bestStart = mp;
        }
      }
    }
    if (best && bestStart !== -1) {
      const from = best.pos + 1 + bestStart;
      out.push({ occIndex, from, to: from + occ.surface.length });
    }
  });
  out.sort((a, b) => a.from - b.from || a.to - b.to);
  return out;
}

function rng(seed: number) {
  return () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff;
    return seed / 0x7fffffff;
  };
}

afterEach(() => {
  vi.useRealTimers();
});

describe("computeOccurrencePlacements", () => {
  it("matches the original full-scan algorithm on randomized documents", () => {
    const words = ["blood", "pressure", "BP", "ICU", "care", "the", "unit", "of", "colour", "color"];
    for (let seed = 1; seed <= 40; seed++) {
      const r = rng(seed);
      const nParas = 1 + Math.floor(r() * 25);
      const paras: string[] = [];
      for (let i = 0; i < nParas; i++) {
        const len = 1 + Math.floor(r() * 30);
        const text = Array.from({ length: len }, () => words[Math.floor(r() * words.length)]).join(" ");
        // Mix of missing, duplicated and shuffled data-para-idx values.
        const roll = r();
        const attr = roll < 0.15 ? "" : ` data-para-idx="${roll < 0.3 ? Math.floor(r() * nParas) : i * 2}"`;
        paras.push(`<p${attr}>${text}</p>`);
      }
      const editor = makeEditor(paras.join(""));
      const occs: Occurrence[] = Array.from({ length: 60 }, () => {
        const w = r() < 0.1 ? "" : r() < 0.3 ? "blood pressure" : words[Math.floor(r() * words.length)];
        return {
          para_index: Math.floor(r() * nParas * 2) - 2,
          match_start: Math.floor(r() * 120) - 5,
          match_end: 0,
          surface: w,
          category: "grammar",
        };
      });
      expect(computeOccurrencePlacements(editor.state.doc, occs)).toEqual(
        referencePlacements(editor.state.doc, occs),
      );
      editor.destroy();
    }
  });
});

describe("OccurrenceHighlight plugin", () => {
  const html = `<p data-para-idx="0">The blood pressure rose.</p><p data-para-idx="1">ICU stay was long.</p>`;
  const occs: Occurrence[] = [
    { para_index: 0, match_start: 4, match_end: 18, surface: "blood pressure", category: "abbreviations" },
    { para_index: 1, match_start: 0, match_end: 3, surface: "ICU", category: "grammar" },
  ];

  function decoClasses(editor: Editor) {
    return occurrenceHighlightKey
      .getState(editor.state)!
      .decorations.find()
      .map((d: any) => `${editor.state.doc.textBetween(d.from, d.to)}|${d.type.attrs.class}`);
  }

  it("restyles selection and category filter without losing placements", () => {
    const editor = makeEditor(html);
    editor.view.dispatch(editor.state.tr.setMeta("occurrenceHighlight", { occurrences: occs, selectedIndex: -1 }));
    expect(decoClasses(editor)).toEqual([
      "blood pressure|occurrence-highlight occurrence-abbreviations",
      "ICU|occurrence-highlight occurrence-grammar",
    ]);
    editor.view.dispatch(
      editor.state.tr.setMeta("occurrenceHighlight", { selectedIndex: 1, allowedCategories: ["grammar"] }),
    );
    expect(decoClasses(editor)).toEqual([
      "ICU|occurrence-highlight occurrence-highlight-selected occurrence-grammar occurrence-grammar-selected",
    ]);
    editor.destroy();
  });

  it("maps highlights while typing and re-matches after the idle delay", () => {
    vi.useFakeTimers();
    const editor = makeEditor(html);
    editor.view.dispatch(editor.state.tr.setMeta("occurrenceHighlight", { occurrences: occs, selectedIndex: -1 }));
    // Type at the very start of the document: positions shift by 4.
    editor.view.dispatch(editor.state.tr.insertText("Now ", 1));
    expect(occurrenceHighlightKey.getState(editor.state)!.stale).toBe(true);
    expect(decoClasses(editor).map((s) => s.split("|")[0])).toEqual(["blood pressure", "ICU"]);
    vi.advanceTimersByTime(400);
    const st = occurrenceHighlightKey.getState(editor.state)!;
    expect(st.stale).toBe(false);
    expect(decoClasses(editor).map((s) => s.split("|")[0])).toEqual(["blood pressure", "ICU"]);
    editor.destroy();
  });
});
