import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { getApiErrorMessage } from "@/api/client";
import { cn } from "@/utils/cn";

import { workspaceApi } from "../api";
import { Hero, StatCards } from "../components/Header";
import { EmptyBox } from "../components/Primitives";
import { TaskCard } from "../components/TaskCard";
import { DASHBOARD_QUERY_KEY, TONE_CLASSES, type Tone } from "../constants";
import { BulkMoveModal } from "../modals/BulkMoveModal";
import type { BulkRequest, UserWorkspaceData, WorkspaceItem } from "../types";
import { isLate, isOpen } from "../utils/dates";
import { byUrgency, pagesOf, uniqueSorted } from "../utils/items";
import { canMoveDirect, isQaOf } from "../utils/moves";
import { useWorkspaceUi } from "../WorkspaceContext";

interface Props {
  data: UserWorkspaceData;
  viewerName: string;
  subtitle: string;
}

function Section({ title, tone, children, count }: { title: string; tone: Tone; count: number; children: React.ReactNode }) {
  return (
    <section className="mb-6">
      <h2 className="mb-2.5 flex items-center gap-2 text-[15px] font-semibold text-text">
        <span className={cn("size-2.5 rounded-full", TONE_CLASSES[tone].dot)} aria-hidden="true" />
        {title}
        <span className="rounded-full bg-slate-200 px-2 text-[11px] text-muted tabular-nums dark:bg-slate-700">{count}</span>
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
  const allOn = items.length > 0 && items.every((i) => sel.has(i.id));
  const toggle = (id: number, on: boolean) => setSel((s) => { const n = new Set(s); if (on) n.add(id); else n.delete(id); return n; });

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
      <div className="mb-2.5 flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => setSel(allOn ? new Set() : new Set(items.map((i) => i.id)))} className="rounded-lg border border-border bg-card px-3 py-1 text-xs font-medium text-text hover:bg-background">
          {allOn ? "Clear selection" : `Select all (${items.length})`}
        </button>
        {chosen.length > 0 && (
          <button type="button" disabled={busy} onClick={() => setOpen(true)} className="rounded-lg bg-primary px-3 py-1 text-xs font-semibold text-white hover:bg-primary/90 disabled:opacity-50">
            {busy ? "Moving…" : `Move to next stage (${chosen.length})`}
          </button>
        )}
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-2.5">
        {items.map((i) => (
          <TaskCard key={i.id} item={i} showStage={showStage} selected={sel.has(i.id)} onToggle={(on) => toggle(i.id, on)} />
        ))}
      </div>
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

export function EmployeeView({ data, viewerName, subtitle }: Props) {
  const [stage, setStage] = useState("all");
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
    list.length ? <div className={grid}>{list.map((i) => <TaskCard key={i.id} item={i} showStage={stages.length > 1} />)}</div> : <EmptyBox>{empty}</EmptyBox>;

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
      {toMove.length > 0 && (
        <Section title="In stage — yours to move on" tone="accent" count={toMove.length}>
          <DirectMoves items={toMove} showStage={stages.length > 1} />
        </Section>
      )}
      {toQa.length > 0 && <Section title="To QA" tone="violet" count={toQa.length}>{cards(toQa, "")}</Section>}
      {rework.length > 0 && <Section title="Needs rework" tone="warn" count={rework.length}>{cards(rework, "")}</Section>}
      <Section title="In progress" tone="accent" count={wip.length}>{cards(wip, "Nothing on your desk. New work appears here when your stage owner assigns it.")}</Section>
      {inbound.length > 0 && <Section title="Held for you (not started)" tone="warn" count={inbound.length}>{cards(inbound, "")}</Section>}
      <Section title="With QA" tone="violet" count={review.length}>{cards(review, "Nothing waiting for QA.")}</Section>
      <Section title="Approved" tone="ok" count={approved.length}>{cards(approved, "Nothing approved yet.")}</Section>
      <Section title="Completed recently" tone="muted" count={done.length}>{cards(done, "Nothing completed yet.")}</Section>
    </>
  );
}
