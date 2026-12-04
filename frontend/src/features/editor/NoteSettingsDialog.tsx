import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { noteSettingsOf } from "./Notes";
import { formatNoteNumber, NUM_FORMATS, type NoteKind, type NoteSettings, type NumFmt, type NumRestart } from "./noteNumbering";

interface Props {
  editor: any;
  open: boolean;
  onClose: () => void;
}

const LOCATIONS: Record<NoteKind, { value: string; label: string }[]> = {
  footnote: [
    { value: "pageBottom", label: "Bottom of page" },
    { value: "beneathText", label: "Below text" },
  ],
  endnote: [
    { value: "docEnd", label: "End of document" },
    { value: "sectEnd", label: "End of section" },
  ],
};

const RESTARTS: Record<NoteKind, { value: NumRestart; label: string }[]> = {
  footnote: [
    { value: "continuous", label: "Continuous" },
    { value: "eachSect", label: "Restart each section" },
    { value: "eachPage", label: "Restart each page" },
  ],
  endnote: [
    { value: "continuous", label: "Continuous" },
    { value: "eachSect", label: "Restart each section" },
  ],
};

/**
 * Word's "Footnote and Endnote" dialog: location, number format (1 2 3 · a b c · A B C ·
 * i ii iii · I II III · * † ‡ §), start at, and numbering. Apply renumbers the document at
 * once; the save writes the settings into Word's settings.xml and every section, and the
 * change is listed in Stage history.
 */
export function NoteSettingsDialog({ editor, open, onClose }: Props) {
  const [kind, setKind] = useState<NoteKind>("footnote");
  const [values, setValues] = useState<NoteSettings | null>(null);
  const [available, setAvailable] = useState<Record<NoteKind, boolean>>({ footnote: false, endnote: false });

  useEffect(() => {
    if (!open || !editor || editor.isDestroyed) return;
    const doc = editor.state.doc;
    const has: Record<NoteKind, boolean> = { footnote: false, endnote: false };
    doc.forEach((n: any) => {
      if (n.type.name === "notesSection") has[n.attrs.kind as NoteKind] = true;
    });
    setAvailable(has);
    const k: NoteKind = has[kind] ? kind : has.footnote ? "footnote" : has.endnote ? "endnote" : kind;
    setKind(k);
    setValues(noteSettingsOf(doc, k));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, editor]);

  const pick = (k: NoteKind) => {
    setKind(k);
    if (editor && !editor.isDestroyed) setValues(noteSettingsOf(editor.state.doc, k));
  };

  if (!open || !values) return null;
  const sample = [1, 2, 3].map((n) => formatNoteNumber(values.numStart - 1 + n, values.numFmt)).join(", ");
  const apply = () => {
    const ok = editor.chain().focus().setNoteSettings(kind, values).run();
    if (ok) onClose();
  };

  return (
    <div className="fixed inset-0 z-[300] flex items-center justify-center bg-black/40" role="dialog" aria-label="Footnote and Endnote">
      <div className="w-[380px] rounded-lg border border-slate-700 bg-slate-900 p-4 text-slate-200 shadow-xl">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-bold">Footnote and Endnote</h3>
          <button onClick={onClose} className="rounded p-1 hover:bg-slate-800" title="Close">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mb-3 flex gap-2 text-xs">
          {(["footnote", "endnote"] as NoteKind[]).map((k) => (
            <button
              key={k}
              onClick={() => pick(k)}
              disabled={!available[k]}
              className={`flex-1 rounded px-2 py-1.5 font-semibold ${kind === k ? "bg-amber-600 text-white" : "bg-slate-800 text-slate-300"} ${available[k] ? "" : "opacity-40 cursor-not-allowed"}`}
              title={available[k] ? "" : `This document has no ${k}s`}
            >
              {k === "footnote" ? "Footnotes" : "Endnotes"}
            </button>
          ))}
        </div>

        <div className="space-y-2.5 text-xs">
          <label className="flex items-center justify-between gap-3">
            <span className="text-slate-400">Location</span>
            <select
              className="w-48 rounded border border-slate-700 bg-slate-950 px-2 py-1"
              value={values.pos}
              onChange={(e) => setValues({ ...values, pos: e.target.value })}
            >
              {LOCATIONS[kind].map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
          <label className="flex items-center justify-between gap-3">
            <span className="text-slate-400">Number format</span>
            <select
              data-testid="note-num-fmt"
              className="w-48 rounded border border-slate-700 bg-slate-950 px-2 py-1"
              value={values.numFmt}
              onChange={(e) => setValues({ ...values, numFmt: e.target.value as NumFmt })}
            >
              {NUM_FORMATS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
          <label className="flex items-center justify-between gap-3">
            <span className="text-slate-400">Start at</span>
            <input
              type="number"
              min={1}
              className="w-48 rounded border border-slate-700 bg-slate-950 px-2 py-1"
              value={values.numStart}
              onChange={(e) => setValues({ ...values, numStart: Math.max(1, Number(e.target.value) || 1) })}
            />
          </label>
          <label className="flex items-center justify-between gap-3">
            <span className="text-slate-400">Numbering</span>
            <select
              className="w-48 rounded border border-slate-700 bg-slate-950 px-2 py-1"
              value={values.numRestart}
              onChange={(e) => setValues({ ...values, numRestart: e.target.value as NumRestart })}
            >
              {RESTARTS[kind].map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </label>
          <div className="flex items-center justify-between gap-3">
            <span className="text-slate-400">Apply changes to</span>
            <span className="w-48 px-2">Whole document</span>
          </div>
          <div className="rounded bg-slate-950 px-2 py-1.5 text-slate-400">
            Preview: <span className="font-semibold text-slate-200" data-testid="note-format-preview">{sample}</span>
            <span className="block text-[10px] text-slate-500">Notes with a custom mark (e.g. *) keep it.</span>
          </div>
        </div>

        <div className="mt-4 flex justify-end gap-2 text-xs">
          <button onClick={onClose} className="rounded bg-slate-800 px-3 py-1.5 hover:bg-slate-700">Cancel</button>
          <button onClick={apply} className="rounded bg-amber-600 px-3 py-1.5 font-semibold text-white hover:bg-amber-500">Apply</button>
        </div>
      </div>
    </div>
  );
}
