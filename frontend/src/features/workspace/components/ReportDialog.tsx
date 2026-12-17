import { useMemo, useState } from "react";

import { Button } from "@/components/ui/Button";
import { cn } from "@/utils/cn";

import type { WorkspaceItem } from "../types";
import { QUEUE_COLUMNS, queueRows, reportFileName, summaryRows, type TeamRow } from "../utils/exportQueue";
import type { NameOf } from "../utils/items";
import { WsModal as Modal } from "./WsModal";

export interface ReportChip {
  label: string;
  value: string;
}

interface Props {
  /** Exactly the rows the viewer is looking at (after every filter). */
  items: WorkspaceItem[];
  nameOf: NameOf;
  /** board | queue | schedule | team | my_chapters_<bucket> */
  view: string;
  filtered: boolean;
  /** The filters in force, shown as chips. */
  chips: ReportChip[];
  /** Team sheet (Team view only). */
  team?: TeamRow[];
  onClose: () => void;
  onDownload: () => void;
}

const PREVIEW_ROWS = 50;

/** "Download report": what will be saved (file, filters, sheets) with a preview, before the .xlsx is written. */
export function ReportDialog({ items, nameOf, view, filtered, chips, team, onClose, onDownload }: Props) {
  const sheets = useMemo(() => {
    const list: { name: string; cols: string[]; rows: (string | number)[][] }[] = [
      { name: "Queue", cols: [...QUEUE_COLUMNS], rows: queueRows(items, nameOf).map((r) => QUEUE_COLUMNS.map((c) => r[c])) },
      { name: "Summary", cols: ["Stage", "Open", "Late", "Done"], rows: summaryRows(items).map((r) => [r.Stage, r.Open, r.Late, r.Done]) },
    ];
    if (team) list.push({ name: "Team", cols: ["Person", "Role", "Open", "Done"], rows: team.map((r) => [r.Person, r.Role, r.Open, r.Done]) });
    return list;
  }, [items, nameOf, team]);
  const [current, setCurrent] = useState("Queue");
  const sheet = sheets.find((s) => s.name === current) ?? sheets[0];
  const file = reportFileName(view, filtered);

  return (
    <Modal
      isOpen
      onClose={onClose}
      title="Download report"
      size="2xl"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={onDownload}>Download .xlsx</Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 rounded-xl bg-primary/10 px-3 py-2 text-sm">
          <b className="text-text" data-testid="report-file">{file}</b>
          <span className="ml-auto text-xs text-muted">{sheets.map((s) => `${s.name}: ${s.rows.length} rows`).join(" · ")}</span>
        </div>
        <div aria-label="Filters in this report" className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-muted">Based on what you see now:</span>
          {chips.length ? chips.map((c) => (
            <span key={`${c.label}-${c.value}`} className="rounded-full border border-primary/30 bg-primary/10 px-2 py-0.5 font-semibold text-text">
              {c.label}: {c.value}
            </span>
          )) : <span className="text-muted">no filters</span>}
        </div>
        <div role="tablist" aria-label="Sheets" className="inline-flex rounded-xl border border-border bg-background p-1">
          {sheets.map((s) => (
            <button
              key={s.name}
              type="button"
              role="tab"
              aria-selected={s.name === sheet.name}
              onClick={() => setCurrent(s.name)}
              className={cn("rounded-lg px-3 py-1 text-sm font-semibold", s.name === sheet.name ? "bg-primary text-white" : "text-muted hover:text-text")}
            >
              {s.name}
            </button>
          ))}
        </div>
        <div className="max-h-80 overflow-auto rounded-xl border border-border">
          <table className="w-full border-collapse text-xs">
            <thead className="sticky top-0 bg-background">
              <tr>{sheet.cols.map((c) => <th key={c} className="px-2 py-1.5 text-left font-semibold whitespace-nowrap text-muted">{c}</th>)}</tr>
            </thead>
            <tbody>
              {sheet.rows.slice(0, PREVIEW_ROWS).map((r, i) => (
                <tr key={i} className="border-t border-border">
                  {r.map((v, j) => <td key={j} className="px-2 py-1 whitespace-nowrap text-text">{String(v)}</td>)}
                </tr>
              ))}
              {sheet.rows.length === 0 && (
                <tr><td colSpan={sheet.cols.length} className="px-2 py-6 text-center text-muted">No rows match these filters.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        {sheet.rows.length > PREVIEW_ROWS && <p className="text-xs text-muted">Preview shows {PREVIEW_ROWS} of {sheet.rows.length} rows; the file has all of them.</p>}
      </div>
    </Modal>
  );
}
