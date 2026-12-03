/**
 * Word's footnote / endnote numbering, shared by the editor (labels, page view) and tests.
 * Mirrors app/processing/word_notes.py (format_number / note_labels).
 */
export type NoteKind = "footnote" | "endnote";
export type NumFmt = "decimal" | "lowerLetter" | "upperLetter" | "lowerRoman" | "upperRoman" | "chicago";
export type NumRestart = "continuous" | "eachSect" | "eachPage";

export interface NoteSettings {
  pos: string;
  numFmt: NumFmt;
  numStart: number;
  numRestart: NumRestart;
}

export const NOTE_DEFAULTS: Record<NoteKind, NoteSettings> = {
  footnote: { pos: "pageBottom", numFmt: "decimal", numStart: 1, numRestart: "continuous" },
  endnote: { pos: "docEnd", numFmt: "lowerRoman", numStart: 1, numRestart: "continuous" },
};

export const NUM_FORMATS: { value: NumFmt; label: string }[] = [
  { value: "decimal", label: "1, 2, 3, …" },
  { value: "lowerLetter", label: "a, b, c, …" },
  { value: "upperLetter", label: "A, B, C, …" },
  { value: "lowerRoman", label: "i, ii, iii, …" },
  { value: "upperRoman", label: "I, II, III, …" },
  { value: "chicago", label: "*, †, ‡, §, …" },
];

const ROMAN: [number, string][] = [
  [1000, "m"], [900, "cm"], [500, "d"], [400, "cd"], [100, "c"], [90, "xc"],
  [50, "l"], [40, "xl"], [10, "x"], [9, "ix"], [5, "v"], [4, "iv"], [1, "i"],
];
const CHICAGO = ["*", "†", "‡", "§"];

export function formatNoteNumber(n: number, fmt: string): string {
  const k = Math.max(1, Math.floor(n));
  if (fmt === "lowerLetter" || fmt === "upperLetter") {
    // Word repeats the letter: a … z, aa … zz, aaa …
    const s = String.fromCharCode(97 + ((k - 1) % 26)).repeat(Math.floor((k - 1) / 26) + 1);
    return fmt === "upperLetter" ? s.toUpperCase() : s;
  }
  if (fmt === "lowerRoman" || fmt === "upperRoman") {
    let out = "";
    let rest = k;
    for (const [v, sym] of ROMAN) {
      while (rest >= v) {
        out += sym;
        rest -= v;
      }
    }
    return fmt === "upperRoman" ? out.toUpperCase() : out;
  }
  if (fmt === "chicago") return CHICAGO[(k - 1) % 4].repeat(Math.floor((k - 1) / 4) + 1);
  return String(k);
}

/**
 * Paragraph indexes of note paragraphs (app/processing/word_notes.py note_para_index):
 * footnote 3, paragraph 2 → 10_003_002; endnote 1, paragraph 0 → 20_001_000.
 */
const NOTE_PARA_BASE: [NoteKind, number][] = [["footnote", 10_000_000], ["endnote", 20_000_000]];

export function parseNoteParaIndex(idx: number): { kind: NoteKind; noteId: string; para: number } | null {
  for (const [kind, base] of NOTE_PARA_BASE) {
    if (idx >= base && idx < base + 10_000_000) {
      const rel = idx - base;
      return { kind, noteId: String(Math.floor(rel / 1000)), para: rel % 1000 };
    }
  }
  return null;
}

/** "Para 5" for body text, "Footnote #3 ¶2" for a note paragraph (shown on finding cards). */
export function paraLabel(idx: number): string {
  const n = parseNoteParaIndex(idx);
  if (!n) return `Para ${idx + 1}`;
  return `${n.kind === "footnote" ? "Footnote" : "Endnote"} #${n.noteId} ¶${n.para + 1}`;
}

/** "paragraph 5" / "footnote #3, paragraph 2" for tooltips. */
export function paraPhrase(idx: number): string {
  const n = parseNoteParaIndex(idx);
  if (!n) return `paragraph ${idx + 1}`;
  return `${n.kind} #${n.noteId}, paragraph ${n.para + 1}`;
}

export function noteKey(kind: string, id: string): string {
  return `${kind}:${id}`;
}

export interface RefOccurrence {
  kind: NoteKind;
  noteId: string;
  customMark?: string | null;
  /** Page number (page view only); restart each page counts per page. */
  page?: number;
}

/** Labels in reference order: {"footnote:3": "1", …}. A custom mark keeps its mark. */
export function computeNoteLabels(
  refs: RefOccurrence[],
  settings: Partial<Record<NoteKind, Partial<NoteSettings>>>,
): Map<string, string> {
  const s: Record<NoteKind, NoteSettings> = {
    footnote: { ...NOTE_DEFAULTS.footnote, ...(settings.footnote ?? {}) },
    endnote: { ...NOTE_DEFAULTS.endnote, ...(settings.endnote ?? {}) },
  };
  const counters: Record<NoteKind, number> = {
    footnote: s.footnote.numStart - 1,
    endnote: s.endnote.numStart - 1,
  };
  const lastPage: Record<NoteKind, number | undefined> = { footnote: undefined, endnote: undefined };
  const labels = new Map<string, string>();
  for (const r of refs) {
    const key = noteKey(r.kind, r.noteId);
    if (labels.has(key)) continue;
    if (r.customMark) {
      labels.set(key, r.customMark);
      continue;
    }
    const cfg = s[r.kind];
    if (cfg.numRestart === "eachPage" && r.page !== undefined && r.page !== lastPage[r.kind]) {
      counters[r.kind] = cfg.numStart - 1;
      lastPage[r.kind] = r.page;
    }
    counters[r.kind] += 1;
    labels.set(key, formatNoteNumber(counters[r.kind], cfg.numFmt));
  }
  return labels;
}
