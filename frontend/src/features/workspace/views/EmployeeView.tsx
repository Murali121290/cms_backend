import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { getApiErrorMessage } from "@/api/client";
import { cn } from "@/utils/cn";

import { workspaceApi } from "../api";
import { Clock, Download } from "lucide-react";

import { DirectStageTable } from "../components/DirectStageTable";
import { Hero, StatCards } from "../components/Header";
import { DueLabel, EmptyBox } from "../components/Primitives";
import { ReportDialog, type ReportChip } from "../components/ReportDialog";
import { TaskActionButtons, TaskCard, TaskMoveButton } from "../components/TaskCard";
import { CUSTODY, DASHBOARD_QUERY_KEY, TONE_CLASSES, type Tone } from "../constants";
import { BulkMoveModal } from "../modals/BulkMoveModal";
import type { BulkRequest, UserWorkspaceData, WorkspaceItem } from "../types";
import { dueInfo, isLate, isOpen } from "../utils/dates";
import { exportQueueToExcel } from "../utils/exportQueue";
import { byUrgency, chapterOf, pagesOf, uniqueSorted } from "../utils/items";
import { availableActions, canMoveDirect, isQaOf } from "../utils/moves";
import { useWorkspaceUi } from "../WorkspaceContext";

interface Props {
  data: UserWorkspaceData;
  viewerName: string;
  subtitle: string;
}

function Section({ title, tone, children, count }: { title: string; tone: Tone; count: number; children: React.ReactNode }) {
  return (
    <section className="mb-6">
      <h2 className="mb-2.5 flex items-center gap-2 font-serif text-lg font-bold text-text">
        <span className={cn("size-2.5 rounded-full", TONE_CLASSES[tone].dot)} aria-hidden="true" />
        {title}
        <span className="rounded-full bg-slate-200 px-2 font-sans text-[11px] font-semibold text-muted tabular-nums dark:bg-slate-700">{count}</span>
      </h2>
      {children}
    </section>
  );
}

/** My chapters in direct-move stages: tick them (or Select all) and move them to the next stage in one go. */
function DirectMoves({ items, showStage }: { items: WorkspaceItem[]; showStage: boolean }) {
  const ui = useWorkspaceUi();
  const qc = useQueryClient();
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const chosen = items.filter((i) => sel.has(i.id));
  const canMove = useCallback((i: WorkspaceItem) => canMoveDirect(i, { viewer: ui.viewer, canManage: false }), [ui.viewer]);

  const run = async (extra: Partial<BulkRequest>) => {
    const ids = extra.task_ids ?? chosen.map((i) => i.id);
    setOpen(false);
    setBusy(true);
    try {
      const res = await workspaceApi.bulk({ action: "move_next", notify: true, ...extra, task_ids: ids });
      const ok = res.results.filter((r) => r.status === "ok").length;
      const failed = res.results.length - ok;
      if (failed) toast.warning(`${ok} moved. ${failed} not moved — refresh and try again.`);
      else toast.success(`${ok} chapter${ok === 1 ? "" : "s"} moved to the next stage.`);
      setSel((s) => new Set([...s].filter((id) => !ids.includes(id))));
    } catch (error) {
      toast.error(getApiErrorMessage(error, "The move failed."));
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: [DASHBOARD_QUERY_KEY] });
    }
  };

  return (
    <>
      <p className="mb-2 text-xs text-muted">Direct-move stages (no QA): when the work is done, move them to the next stage yourself.</p>
      {chosen.length > 0 && (
        <div className="mb-2.5 flex flex-wrap items-center gap-2">
          <button type="button" disabled={busy} onClick={() => setOpen(true)} className="rounded-lg bg-primary px-3 py-1 text-xs font-semibold text-white hover:bg-primary/90 disabled:opacity-50">
            {busy ? "Moving…" : `Move to next stage (${chosen.length})`}
          </button>
          <button type="button" onClick={() => setSel(new Set())} className="text-xs font-semibold text-muted hover:text-text hover:underline">
            Clear selection
          </button>
        </div>
      )}
      <DirectStageTable items={items} canMove={canMove} selected={sel} onSelected={setSel} showStage={showStage} />
      {open && (
        <BulkMoveModal
          items={chosen}
          nameOf={ui.nameOf}
          isEligible={(a, i) => a === "move_next" && canMoveDirect(i, { viewer: ui.viewer, canManage: false })}
          onClose={() => setOpen(false)}
          onConfirm={(extra) => void run(extra)}
        />
      )}
    </>
  );
}

type Bucket = "all" | "action" | "waiting" | "done";
type Layout = "cards" | "table";
const LAYOUT_KEY = "workspace.desk.layout";
const BUCKETS: { key: Bucket; label: string }[] = [
  { key: "all", label: "All" },
  { key: "action", label: "Action needed" },
  { key: "waiting", label: "Waiting / queued" },
  { key: "done", label: "Completed" },
];

/** Table layout of the desk: the same rows and the same buttons as the cards. */
export function DeskTable({ items, showStage }: { items: WorkspaceItem[]; showStage: boolean }) {
  const ui = useWorkspaceUi();
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <table className="w-full text-sm">
        <thead className="bg-background text-left text-xs text-muted">
          <tr>
            <th className="px-3 py-2 font-semibold">Chapter</th>
            <th className="px-3 py-2 font-semibold">Project</th>
            {showStage && <th className="px-3 py-2 font-semibold">Stage</th>}
            <th className="px-3 py-2 font-semibold">Status</th>
            <th className="px-3 py-2 font-semibold">Due</th>
            <th className="px-3 py-2 font-semibold">Next stage</th>
            <th className="px-3 py-2 font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id} className={cn("border-t border-border align-top", isLate(i) && "bg-red-500/5")} aria-busy={ui.pending.has(i.id) || undefined}>
              <td className="px-3 py-2 font-semibold text-text">{chapterOf(i)}</td>
              <td className="px-3 py-2 text-muted">{i.project}</td>
              {showStage && <td className="px-3 py-2 text-muted">{i.stage_name}</td>}
              <td className="px-3 py-2">
                {isOpen(i) ? CUSTODY[i.custody_status as keyof typeof CUSTODY]?.label ?? i.custody_status : "Done"}
                {i.rework_count > 0 && <span className="ml-1 text-xs text-amber-600">· rework ×{i.rework_count}</span>}
              </td>
              <td className="px-3 py-2"><DueLabel info={dueInfo(i, ui.todayKey)} /></td>
              <td className="px-3 py-2 text-muted">{i.next_stage ?? "—"}</td>
              <td className="px-3 py-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <TaskActionButtons item={i} />
                  {availableActions(i, { viewer: ui.viewer, canManage: ui.canManage(i.stage_name, i) }).includes("move_next") && <TaskMoveButton item={i} />}
                  <button type="button" onClick={() => ui.open.activity(i)} aria-label={`Activity for ${chapterOf(i)}`} title="Activity" className="grid size-7 place-items-center rounded-lg border border-border text-muted hover:text-text">
                    <Clock className="size-3.5" aria-hidden="true" />
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EmployeeView({ data, viewerName, subtitle }: Props) {
  const [stage, setStage] = useState("all");
  const [bucket, setBucket] = useState<Bucket>("all");
  const [layout, setLayoutState] = useState<Layout>(() => (typeof localStorage !== "undefined" && localStorage.getItem(LAYOUT_KEY) === "table" ? "table" : "cards"));
  const [report, setReport] = useState(false);
  const setLayout = (l: Layout) => {
    setLayoutState(l);
    try { localStorage.setItem(LAYOUT_KEY, l); } catch { /* private mode */ }
  };
  const stages = useMemo(() => uniqueSorted(data.assignments.map((a) => a.stage_name)), [data.assignments]);
  const mine = useMemo(() => data.assignments.filter((a) => stage === "all" || a.stage_name === stage), [data.assignments, stage]);

  const ui = useWorkspaceUi();
  // Chapters handed to me as their QA person come in the same list; my own work is where I'm the worker.
  const toQa = mine.filter((i) => isOpen(i) && i.custody_status === "returned_for_review" && isQaOf(i, ui.viewer) && i.assignee_name !== ui.viewer).sort(byUrgency);
  // Direct-move (single-person) stages: no hand back / QA — I move these on myself when the work is done.
  const toMove = mine.filter((i) => canMoveDirect(i, { viewer: ui.viewer, canManage: false })).sort(byUrgency);
  const open = mine.filter((i) => isOpen(i) && !toQa.includes(i) && !toMove.includes(i));
  const rework = open.filter((i) => i.custody_status === "in_progress" && i.rework_count > 0).sort(byUrgency);
  const wip = open.filter((i) => i.custody_status === "in_progress" && i.rework_count === 0).sort(byUrgency);
  const review = open.filter((i) => i.custody_status === "returned_for_review");
  const approved = open.filter((i) => i.custody_status === "qa_approved");
  const inbound = open.filter((i) => i.custody_status === "unassigned");
  const done = mine.filter((i) => !isOpen(i)).sort((a, b) => (b.actual_end_date ?? "").localeCompare(a.actual_end_date ?? "")).slice(0, 6);
  const grid = "grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-2.5";
  const cards = (list: typeof mine, empty: string) =>
    !list.length ? <EmptyBox>{empty}</EmptyBox>
      : layout === "table" ? <DeskTable items={list} showStage={stages.length > 1} />
      : <div className={grid}>{list.map((i) => <TaskCard key={i.id} item={i} showStage={stages.length > 1} />)}</div>;
  const show = (b: Exclude<Bucket, "all">) => bucket === "all" || bucket === b;
  const bucketCounts: Record<Bucket, number> = {
    all: toMove.length + toQa.length + rework.length + wip.length + inbound.length + review.length + approved.length + done.length,
    action: toMove.length + toQa.length + rework.length + wip.length,
    waiting: inbound.length + review.length + approved.length,
    done: done.length,
  };
  const reportRows = [
    ...(show("action") ? [...toMove, ...toQa, ...rework, ...wip] : []),
    ...(show("waiting") ? [...inbound, ...review, ...approved] : []),
    ...(show("done") ? done : []),
  ];
  const reportView = `my_chapters_${bucket}`;
  const reportFiltered = bucket !== "all" || stage !== "all";
  const chips: ReportChip[] = [
    { label: "Bucket", value: BUCKETS.find((b) => b.key === bucket)!.label },
    ...(stage !== "all" ? [{ label: "Stage", value: stage }] : []),
  ];

  return (
    <>
      <Hero title={`Hi ${viewerName.split(" ")[0]}`} subtitle={subtitle} rate={data.stats.kra_meet_rate} delayed={open.filter(isLate).length} total={open.length} />
      <StatCards
        cards={[
          { key: "desk", value: wip.length + rework.length, label: "On my desk", hint: `${[...wip, ...rework].reduce((a, i) => a + pagesOf(i), 0)} pages`, tone: "accent" },
          { key: "rework", value: rework.length, label: "Needs rework", hint: "Sent back by your owner", tone: rework.length ? "warn" : undefined },
          { key: "qa", value: toQa.length, label: "To QA", hint: "Handed to me for QA", tone: toQa.length ? "violet" : undefined },
          { key: "review", value: review.length, label: "With QA", hint: "My hand-backs", tone: "violet" },
          { key: "late", value: open.filter(isLate).length, label: "Delayed", hint: "Past due", tone: open.some(isLate) ? "bad" : undefined },
          { key: "today", value: data.stats.today_assigned, label: "Assigned today", hint: `${data.stats.yesterday_assigned} yesterday` },
          { key: "done", value: data.stats.completed_count, label: "Completed", hint: "Recent window" },
        ]}
      />
      {stages.length > 1 && (
        <div role="group" aria-label="Filter by stage" className="mb-4 flex flex-wrap gap-1.5">
          {["all", ...stages].map((s) => (
            <button key={s} type="button" aria-pressed={stage === s} onClick={() => setStage(s)} className={cn("rounded-full border px-3 py-1 text-[12.5px] font-medium", stage === s ? "border-text bg-text text-card" : "border-border bg-card text-muted")}>
              {s === "all" ? "All stages" : s}
            </button>
          ))}
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Show" className="inline-flex flex-wrap gap-0.5 rounded-xl border border-border bg-card p-1">
          {BUCKETS.map((b) => (
            <button key={b.key} type="button" aria-pressed={bucket === b.key} onClick={() => setBucket(b.key)} className={cn("rounded-lg px-3 py-1 text-sm font-semibold", bucket === b.key ? "bg-primary text-white" : "text-muted hover:text-text")}>
              {b.label} <span className="tabular-nums opacity-80">{bucketCounts[b.key]}</span>
            </button>
          ))}
        </div>
        <div role="group" aria-label="Layout" className="inline-flex gap-0.5 rounded-xl border border-border bg-card p-1">
          {(["cards", "table"] as Layout[]).map((l) => (
            <button key={l} type="button" aria-pressed={layout === l} onClick={() => setLayout(l)} className={cn("rounded-lg px-3 py-1 text-sm font-semibold", layout === l ? "bg-primary text-white" : "text-muted hover:text-text")}>
              {l === "cards" ? "Cards" : "Table"}
            </button>
          ))}
        </div>
        <button type="button" onClick={() => setReport(true)} className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white hover:bg-primary/90">
          <Download className="size-4" aria-hidden="true" /> Download Excel ({reportRows.length})
        </button>
      </div>
      {show("action") && toMove.length > 0 && (
        <Section title="In stage — yours to move on" tone="accent" count={toMove.length}>
          <DirectMoves items={toMove} showStage={stages.length > 1} />
        </Section>
      )}
      {show("action") && toQa.length > 0 && <Section title="To QA" tone="violet" count={toQa.length}>{cards(toQa, "")}</Section>}
      {show("action") && rework.length > 0 && <Section title="Needs rework" tone="warn" count={rework.length}>{cards(rework, "")}</Section>}
      {show("action") && <Section title="In progress" tone="accent" count={wip.length}>{cards(wip, "Nothing on your desk. New work appears here when your stage owner assigns it.")}</Section>}
      {show("waiting") && inbound.length > 0 && <Section title="Held for you (not started)" tone="warn" count={inbound.length}>{cards(inbound, "")}</Section>}
      {show("waiting") && <Section title="With QA" tone="violet" count={review.length}>{cards(review, "Nothing waiting for QA.")}</Section>}
      {show("waiting") && <Section title="Approved" tone="ok" count={approved.length}>{cards(approved, "Nothing approved yet.")}</Section>}
      {show("done") && <Section title="Completed recently" tone="muted" count={done.length}>{cards(done, "Nothing completed yet.")}</Section>}
      {report && (
        <ReportDialog
          items={reportRows}
          nameOf={ui.nameOf}
          view={reportView}
          filtered={reportFiltered}
          chips={chips}
          onClose={() => setReport(false)}
          onDownload={() => {
            setReport(false);
            try {
              exportQueueToExcel(reportRows, ui.nameOf, reportFiltered, undefined, { view: reportView, summary: true });
              toast.info(`Downloaded a report of ${reportRows.length} row${reportRows.length === 1 ? "" : "s"}.`);
            } catch (err) {
              toast.error(getApiErrorMessage(err, "Download failed."));
            }
          }}
        />
      )}
    </>
  );
}
