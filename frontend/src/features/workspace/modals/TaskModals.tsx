import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";

import { getApiErrorMessage } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { WsModal as Modal } from "../components/WsModal";
import { cn } from "@/utils/cn";

import { workspaceApi } from "../api";
import { Avatar, CustodyBadge, LoadBar, Skeleton, ToneBadge } from "../components/Primitives";
import type { PickerPerson } from "../components/AssigneePicker";
import { ChecklistAnswers, checklistOf, emptyChecklistState, HandbackChecklist, openItems, toAnswers, type ChecklistState } from "../components/HandbackChecklist";
import { HANDBACK_MIN_NOTES, PRIORITIES, REWORK_MIN_NOTES, WORKLOAD_CAPACITY } from "../constants";
import type { AssignRequest, CustodyConflict, HandbackRequest, MoveNextPreview, Priority, ReviewRequest, WorkspaceItem } from "../types";
import { dayKeyOf, dueInfo, fmtDateTime } from "../utils/dates";
import { chapterOf, pagesOf, type NameOf } from "../utils/items";

const field = "flex flex-col gap-1.5 text-[13px] font-semibold text-text";
const input = "rounded-lg border border-border bg-card px-2.5 py-2 text-sm font-normal";

// ── Assign / reassign one task ───────────────────────────────────────────────

interface AssignProps {
  item: WorkspaceItem;
  /** Worker pre-picked from a quick-assign dropdown. */
  initialWorker?: string | null;
  people: PickerPerson[];
  nameOf: NameOf;
  todayKey: string;
  onSubmit: (body: Omit<AssignRequest, "expected_custody_status">) => void;
  onClose: () => void;
}

/** Compact QA person picker: everyone allowed in the stage except the worker, lightest load first. */
export function QaPicker({ people, worker, value, onChange, nameOf, legend = "QA person" }: {
  people: PickerPerson[];
  worker: string | null;
  value: string | null;
  onChange: (u: string) => void;
  nameOf: NameOf;
  legend?: string;
}) {
  const options = people.filter((p) => p.username !== worker);
  return (
    <fieldset>
      <legend className="mb-1.5 text-[13px] font-semibold text-text">
        {legend} <span className="font-normal text-muted">— required · gets the chapter automatically when the worker hands back</span>
      </legend>
      {options.length === 0 ? (
        <p className="text-sm text-muted">No one else is mapped to this stage.</p>
      ) : (
        <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-3">
          {options.map((p) => (
            <label key={p.username} className={cn("flex cursor-pointer items-center gap-2 rounded-lg border border-border px-2 py-1.5 text-[13px] has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary", value === p.username && "border-violet-500 bg-violet-50 dark:bg-violet-950/30")}>
              <input type="radio" name="qa" value={p.username} checked={value === p.username} onChange={() => onChange(p.username)} className="sr-only" />
              <Avatar username={p.username} name={nameOf(p.username)} />
              <span className="min-w-0 flex-1 truncate">{nameOf(p.username)}</span>
              <small className="text-[11px] text-muted">{p.open}</small>
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}

export function AssignTaskModal({ item, initialWorker, people, nameOf, todayKey, onSubmit, onClose }: AssignProps) {
  const [who, setWho] = useState<string | null>(initialWorker ?? item.assignee_name);
  const [qa, setQa] = useState<string | null>(item.qa_assignee && item.qa_assignee !== (initialWorker ?? item.assignee_name) ? item.qa_assignee : null);
  // The worker can't be their own QA: picking them as worker clears the QA choice.
  const pickWorker = (u: string) => { setWho(u); if (qa === u) setQa(null); };
  // Direct-move stage: one team member, no QA step — they move the chapter to the next stage when done.
  const direct = Boolean(item.direct_move);
  const qaMissing = !direct && !qa;
  const [priority, setPriority] = useState<Priority>((PRIORITIES as string[]).includes(item.priority) ? (item.priority as Priority) : "Normal");
  const [due, setDue] = useState(dayKeyOf(item.planned_end_date) ?? "");
  const [notes, setNotes] = useState(item.assignment_notes ?? "");
  const [notify, setNotify] = useState(true);
  const originalDue = dayKeyOf(item.planned_end_date) ?? "";
  // The assignee's due date may not pass the stage due (the stage's day budget); an overdue stage allows today only.
  const maxDue = item.stage_due_date ? (item.stage_due_date < todayKey ? todayKey : item.stage_due_date) : undefined;
  const dueChanged = Boolean(due) && due !== originalDue;
  const dueBad = dueChanged && (due < todayKey || Boolean(maxDue && due > maxDue));

  const submit = () => {
    if (!who || dueBad || qaMissing) return;
    onSubmit({
      assignee: who,
      qa_assignee: direct ? null : qa,
      priority,
      planned_end_date: due && due !== originalDue ? `${due}T23:59:59` : undefined,
      notes: notes.trim() || null,
      notify,
    });
  };

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="xl"
      title={`${item.assignee_name ? "Reassign" : "Assign"} “${chapterOf(item)}”`}
      description={`${item.stage_name} · ${item.project} · ${pagesOf(item)} pages`}
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          <span className={cn("mr-auto text-xs", who && qaMissing ? "text-red-600" : "text-muted")}>
            {!who ? "Pick a worker" : qaMissing ? "Pick a QA person" : "You can undo from the confirmation message."}
          </span>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={!who || dueBad || qaMissing}>{item.assignee_name ? "Save" : "Assign"}</Button>
        </div>
      }
    >
      <form id="ws-assign" onSubmit={(e) => { e.preventDefault(); submit(); }} className="flex flex-col gap-4">
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-semibold text-text">Worker</legend>
          {people.length === 0 ? (
            <p className="text-sm text-muted">No team members are mapped to this stage.</p>
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {people.map((p, i) => (
                <label key={p.username} className={cn("relative flex cursor-pointer items-center gap-2.5 rounded-xl border border-border px-2.5 py-2 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-primary", who === p.username && "border-blue-500 bg-blue-50 dark:bg-blue-950/30")}>
                  <input type="radio" name="who" value={p.username} checked={who === p.username} onChange={() => pickWorker(p.username)} className="sr-only" />
                  <Avatar username={p.username} name={nameOf(p.username)} size="lg" />
                  <span className="flex min-w-0 flex-1 flex-col gap-1">
                    <b className="truncate text-[13px] text-text">{nameOf(p.username)}</b>
                    <small className="text-[11.5px] text-muted">{p.open} open · {p.pages} pages</small>
                    <LoadBar open={p.open} />
                  </span>
                  {i === 0 && <ToneBadge tone="ok" className="absolute -top-2 right-2">Lightest load</ToneBadge>}
                </label>
              ))}
            </div>
          )}
        </fieldset>
        {direct ? (
          <p className="rounded-lg bg-blue-50 px-3 py-2 text-xs text-blue-900 dark:bg-blue-950/40 dark:text-blue-200">
            {item.stage_name} has no QA step — the team member moves the chapter to {item.next_stage || "the next stage"} when they finish.
          </p>
        ) : (
          <QaPicker people={people} worker={who} value={qa} onChange={setQa} nameOf={nameOf} />
        )}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <fieldset>
            <legend className="mb-1.5 text-[13px] font-semibold text-text">Priority</legend>
            <div className="inline-flex overflow-hidden rounded-lg border border-border">
              {PRIORITIES.map((p) => (
                <label key={p} className={cn("cursor-pointer border-r border-border px-3 py-1.5 text-sm last:border-r-0 has-[:focus-visible]:outline-2", priority === p && "bg-text text-card")}>
                  <input type="radio" name="priority" value={p} checked={priority === p} onChange={() => setPriority(p)} className="sr-only" />
                  {p}
                </label>
              ))}
            </div>
          </fieldset>
          <label className={field}>
            Due date
            <input type="date" value={due} min={todayKey} max={maxDue} onChange={(e) => setDue(e.target.value)} className={input} aria-invalid={dueBad || undefined} aria-describedby={maxDue ? "assign-due-hint" : undefined} />
          </label>
          {maxDue && (
            <span id="assign-due-hint" className={cn("-mt-1.5 text-[11.5px] sm:col-start-2", dueBad ? "text-red-600" : "text-muted")} aria-live="polite">
              {dueBad ? "Must be between today and the stage due date" : "Stage due"}: {new Date(`${maxDue}T00:00:00`).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })}
            </span>
          )}
        </div>
        <label className={field}>
          <span>Instructions <span className="font-normal text-muted">— optional, shown on the person&apos;s task</span></span>
          <textarea rows={3} value={notes} maxLength={2000} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. Follow APA 7. Check equations in §3 carefully." className={input} />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} className="size-4 accent-primary" /> Email the assignee with these details
        </label>
      </form>
    </Modal>
  );
}

// ── Change the QA person (stage owner) ───────────────────────────────────────

export function ChangeQaModal({ item, people, nameOf, onSubmit, onClose }: { item: WorkspaceItem; people: PickerPerson[]; nameOf: NameOf; onSubmit: (qa: string) => void; onClose: () => void }) {
  const [qa, setQa] = useState<string | null>(item.qa_assignee ?? null);
  const changed = Boolean(qa) && qa !== item.qa_assignee;
  const withQa = item.custody_status === "returned_for_review";
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`Change QA for “${chapterOf(item)}”`}
      description={`Worker: ${nameOf(item.assignee_name)} · current QA: ${item.qa_assignee ? nameOf(item.qa_assignee) : "none"}`}
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!changed} onClick={() => qa && onSubmit(qa)}>Save</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        {withQa && (
          <p className="rounded-lg bg-violet-50 px-3 py-2 text-sm text-violet-900 dark:bg-violet-950/30 dark:text-violet-200">
            This chapter is waiting for QA now — it moves to the new QA person straight away and they get an email.
          </p>
        )}
        <QaPicker people={people} worker={item.assignee_name} value={qa} onChange={setQa} nameOf={nameOf} legend="New QA person" />
      </div>
    </Modal>
  );
}

// ── Person-first: assign inbound chapters to one employee ───────────────────

interface AssignWorkProps {
  username: string;
  nameOf: NameOf;
  stageNames: string[];
  inbound: WorkspaceItem[];
  load: { open: number; pages: number };
  todayKey: string;
  /** QA candidates for these stages (the worker is filtered out). */
  qaPeople: PickerPerson[];
  onSubmit: (ids: number[], notify: boolean, qa: string) => void;
  onClose: () => void;
}

export function AssignWorkModal({ username, nameOf, stageNames, inbound, load, todayKey, qaPeople, onSubmit, onClose }: AssignWorkProps) {
  const [picked, setPicked] = useState<ReadonlySet<number>>(new Set());
  const [notify, setNotify] = useState(true);
  const [qa, setQa] = useState<string | null>(null);
  const first = nameOf(username).split(" ")[0];
  const n = picked.size;
  const addPages = inbound.filter((i) => picked.has(i.id)).reduce((a, i) => a + pagesOf(i), 0);
  const after = load.open + n;
  const toggle = (id: number) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`Assign work to ${nameOf(username)}`}
      description={stageNames.join(", ")}
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          {n > 0 && !qa && <span className="mr-auto self-center text-xs text-red-600">Pick a QA person</span>}
          <Button disabled={!n || !qa} onClick={() => qa && onSubmit([...picked], notify, qa)}>{n ? `Assign ${n} chapter${n > 1 ? "s" : ""}` : "Assign"}</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3.5">
        <div className={cn("rounded-lg px-3 py-2 text-sm", after > WORKLOAD_CAPACITY ? "bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200" : "bg-blue-50 text-blue-900 dark:bg-blue-950/40 dark:text-blue-200")} aria-live="polite">
          {first} has <b>{load.open}</b> open task{load.open === 1 ? "" : "s"} ({load.pages} pages)
          {n ? <> → <b>{after}</b> ({load.pages + addPages} pages) after this{after > WORKLOAD_CAPACITY ? ` — over the usual ${WORKLOAD_CAPACITY}` : ""}.</> : ". Tick chapters to see the new load."}
        </div>
        {inbound.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-3 py-5 text-center text-sm text-muted">
            No chapters are waiting to be assigned. To move work from someone else, use the assignee picker in the Queue or Team tab.
          </p>
        ) : (
          <fieldset>
            <legend className="mb-1.5 text-[13px] font-semibold text-text">Unassigned chapters waiting</legend>
            <div className="flex max-h-72 flex-col gap-1.5 overflow-auto">
              {inbound.map((i) => {
                const d = dueInfo(i, todayKey);
                return (
                  <label key={i.id} className={cn("flex cursor-pointer items-center gap-2.5 rounded-xl border border-border px-2.5 py-2", picked.has(i.id) && "border-blue-500 bg-blue-50 dark:bg-blue-950/30")}>
                    <input type="checkbox" checked={picked.has(i.id)} onChange={() => toggle(i.id)} className="size-4 accent-primary" />
                    <span className="flex-1">
                      <b className="text-sm text-text">{chapterOf(i)}</b>
                      <span className="block text-xs text-muted">{i.project} · {i.stage_name} · {pagesOf(i)} pp · <span className={d.tone === "bad" ? "text-red-600" : undefined}>{d.text}</span></span>
                    </span>
                    {i.priority !== "Normal" && <ToneBadge tone={i.priority === "Urgent" ? "bad" : "warn"}>{i.priority}</ToneBadge>}
                  </label>
                );
              })}
            </div>
          </fieldset>
        )}
        {inbound.length > 0 && <QaPicker people={qaPeople} worker={username} value={qa} onChange={setQa} nameOf={nameOf} />}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} className="size-4 accent-primary" /> Email {first} the list
        </label>
      </div>
    </Modal>
  );
}

// ── Employee hand-back ───────────────────────────────────────────────────────

export function HandbackModal({ item, ownerName, onSubmit, onClose }: { item: WorkspaceItem; ownerName: string; onSubmit: (b: Omit<HandbackRequest, "expected_custody_status">) => void; onClose: () => void }) {
  const items = checklistOf(item);
  const [checks, setChecks] = useState<ChecklistState>(() => emptyChecklistState(items));
  const [notes, setNotes] = useState("");
  const len = notes.trim().length;
  const open = openItems(items, checks);
  const valid = open === 0 && len >= HANDBACK_MIN_NOTES;
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`Hand back “${chapterOf(item)}”`}
      description={`${item.stage_name} · goes to ${ownerName} for QA`}
      footer={
        <div className="flex w-full items-center justify-end gap-2">
          {open > 0 && <span className="mr-auto text-xs text-red-600">{open} checklist item{open > 1 ? "s" : ""} to complete</span>}
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!valid} onClick={() => onSubmit({ notes: notes.trim(), checklist_confirmed: true, checklist: toAnswers(items, checks) })}>Hand back for review</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3.5">
        {item.rework_count > 0 && item.rework_notes && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200"><b>Rework requested:</b> {item.rework_notes}</p>
        )}
        <HandbackChecklist items={items} state={checks} onChange={setChecks} title="Before you hand back" />

        <label className={field}>
          Notes for {ownerName.split(" ")[0]}
          <textarea rows={4} value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} placeholder="What you did, open queries, anything the reviewer should check." className={input} />
          <span className={cn("self-end text-[11.5px] font-normal", len > 0 && len < HANDBACK_MIN_NOTES ? "text-red-600" : "text-muted")} aria-live="polite">
            {len} / at least {HANDBACK_MIN_NOTES} characters
          </span>
        </label>
      </div>
    </Modal>
  );
}

// ── Stage-owner QA review ────────────────────────────────────────────────────

export function ReviewModal({ item, preset, nameOf, onSubmit, onClose }: { item: WorkspaceItem; preset?: "approve" | "rework"; nameOf: NameOf; onSubmit: (b: Omit<ReviewRequest, "expected_custody_status">) => void; onClose: () => void }) {
  const [decision, setDecision] = useState<"approve" | "rework">(preset ?? "approve");
  const [notes, setNotes] = useState("");
  const rework = decision === "rework";
  const valid = !rework || notes.trim().length >= REWORK_MIN_NOTES;
  const who = nameOf(item.assignee_name);
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`QA review “${chapterOf(item)}”`}
      description={`${item.stage_name} · worker ${who}${item.qa_assignee ? ` · QA ${nameOf(item.qa_assignee)}` : ""}`}
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!valid} onClick={() => onSubmit({ decision, notes: notes.trim() || null })}>{rework ? "Send back for rework" : "Approve"}</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3.5">
        <blockquote className="whitespace-pre-line rounded-lg border-l-[3px] border-l-violet-500 bg-violet-50 px-3 py-2.5 text-sm dark:bg-violet-950/30">
          {item.handback_notes || "No notes provided."}
          <small className="mt-1 block text-muted">{who} · handed back {fmtDateTime(item.handback_at)}{item.rework_count ? ` · reworked ${item.rework_count}×` : ""}</small>
        </blockquote>
        <ChecklistAnswers answers={item.handback_checklist_answers ?? []} />
        <fieldset>
          <legend className="mb-1.5 text-[13px] font-semibold text-text">Decision</legend>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {(["approve", "rework"] as const).map((d) => (
              <label key={d} className={cn("flex cursor-pointer flex-col gap-0.5 rounded-xl border border-border px-3 py-2.5 has-[:focus-visible]:outline-2", decision === d && (d === "approve" ? "border-emerald-500 bg-emerald-50 dark:bg-emerald-950/30" : "border-amber-500 bg-amber-50 dark:bg-amber-950/30"))}>
                <input type="radio" name="decision" value={d} checked={decision === d} onChange={() => setDecision(d)} className="sr-only" />
                <b className="text-sm text-text">{d === "approve" ? "Approve" : "Send back for rework"}</b>
                <small className="text-xs text-muted">{d === "approve" ? "Moves to “Ready to move”" : `Returns to ${who.split(" ")[0]} with your notes`}</small>
              </label>
            ))}
          </div>
        </fieldset>
        <label className={field}>
          <span>{rework ? "What needs fixing?" : "Notes"} <span className="font-normal text-muted">({rework ? "required" : "optional"})</span></span>
          <textarea rows={3} value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} placeholder={`Feedback for ${who.split(" ")[0]}`} className={input} />
        </label>
      </div>
    </Modal>
  );
}

// ── Move to next stage (with hand-off email preview) ────────────────────────

/** Debounced value (the re-plan table is fetched as the count is typed). */
function useDebounced<T>(value: T, ms = 350): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

const fmtDay = (iso: string | null) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "2-digit", month: "short" }) : "—");

/** Corrections stage: "How many corrections?" + this chapter's remaining stages re-planned live. */
export function CorrectionsReplan({ taskId, preview, value, onChange, current = false }: {
  taskId: number;
  preview: Pick<MoveNextPreview, "next_stage" | "corrections_estimate">;
  value: string;
  onChange: (v: string) => void;
  /** Changing the count of the stage the chapter is in now (re-planned from the day it entered the stage). */
  current?: boolean;
}) {
  const n = /^\d+$/.test(value.trim()) ? Number(value.trim()) : null;
  const debounced = useDebounced(n);
  const replan = useQuery({
    queryKey: ["workspace-move-replan", taskId, debounced, current],
    queryFn: () => workspaceApi.replanPreview(taskId, debounced as number, current),
    enabled: debounced != null,
    staleTime: 30_000,
  });
  const r = replan.data;
  const shift = r?.finish_shift_days ?? null;
  return (
    <div className="rounded-xl border border-orange-200 bg-orange-50/60 px-3 py-2.5 dark:border-orange-900 dark:bg-orange-950/20" data-testid="corrections-replan">
      <label className={field}>
        How many corrections did you mark / came back?
        <input
          className={cn(input, "w-40")}
          inputMode="numeric"
          aria-label="Number of corrections"
          value={value}
          onChange={(e) => onChange(e.target.value.replace(/[^0-9]/g, ""))}
        />
      </label>
      <p className="mt-1 text-xs text-muted">
        {preview.next_stage} is planned on the corrections count
        {preview.corrections_estimate ? ` (estimate ${preview.corrections_estimate})` : ""}. The planned dates stay as approved — the PM sees the new TAT on the Planning page and applies it with Adjust Planning.
      </p>
      {n == null ? (
        <p role="alert" className="mt-2 text-sm text-red-600">Enter the number of corrections.</p>
      ) : replan.isError ? (
        <p role="alert" className="mt-2 text-sm text-red-600">{getApiErrorMessage(replan.error, "The re-plan could not be worked out.")}</p>
      ) : !r || (replan.isFetching && r.corrections !== n) ? (
        <Skeleton className="mt-2 h-16" />
      ) : (
        <>
          <p className="mt-2 text-sm font-semibold text-text" data-testid="corrections-how">{r.how}</p>
          <table className="mt-1.5 w-full text-xs">
            <thead>
              <tr className="text-left text-muted"><th className="py-1 font-semibold">Stage</th><th className="font-semibold">Days</th><th className="font-semibold">Planned due</th><th className="font-semibold">Due with new TAT</th></tr>
            </thead>
            <tbody>
              {r.stages.map((s) => (
                <tr key={s.stage_name} className="border-t border-border/60">
                  <td className="py-1 pr-2">{s.stage_name}{s.estimated && <span className="ml-1 rounded border border-orange-200 bg-orange-50 px-1 text-[9px] font-semibold text-orange-700">Est.</span>}</td>
                  <td title={s.how || undefined}>{s.days} d</td>
                  <td className="text-muted">{fmtDay(s.old_due)}</td>
                  <td className={cn(s.old_due && s.due > s.old_due ? "font-semibold text-red-600" : s.old_due && s.due < s.old_due ? "font-semibold text-green-700" : "")}>{fmtDay(s.due)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {shift != null && shift !== 0 && (
            <p className="mt-1.5 text-sm text-text">With the new TAT the chapter would finish <b>{Math.abs(shift)} day{Math.abs(shift) > 1 ? "s" : ""} {shift > 0 ? "later" : "earlier"}</b> (if the PM applies it).</p>
          )}
        </>
      )}
    </div>
  );
}

/** "Corrections: 600 · Change" on the chapter page: fix the count; the remaining stages are re-planned again. */
export function ChangeCorrectionsModal({ item, count, estimate, onConfirm, onClose }: {
  item: WorkspaceItem;
  count: number | null;
  estimate: number | null;
  onConfirm: (corrections: number) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(String(count ?? estimate ?? 250));
  const ok = /^\d+$/.test(value.trim());
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="xl"
      title={`Corrections for “${chapterOf(item)}” in ${item.stage_name}`}
      description="Save the count — the PM applies the new TAT on the Planning page"
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!ok} onClick={() => onConfirm(Number(value))}>Save count</Button>
        </div>
      }
    >
      <CorrectionsReplan taskId={item.id} preview={{ next_stage: item.stage_name, corrections_estimate: estimate }} value={value} onChange={setValue} current />
    </Modal>
  );
}

export function MoveNextModal({ item, onConfirm, onClose }: { item: WorkspaceItem; onConfirm: (corrections?: number) => void; onClose: () => void }) {
  const preview = useQuery({ queryKey: ["workspace-move-preview", item.id], queryFn: () => workspaceApi.moveNextPreview(item.id), staleTime: 0 });
  const p = preview.data;
  const final = p ? !p.next_stage : !item.next_stage;
  const needsCount = Boolean(p?.corrections_required);
  const [count, setCount] = useState<string | null>(null);
  const countValue = count ?? String(p?.corrections_saved ?? p?.corrections_estimate ?? 250);
  const countOk = /^\d+$/.test(countValue.trim());
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="xl"
      title={final ? `Complete “${chapterOf(item)}”?` : `Move “${chapterOf(item)}” to ${p?.next_stage ?? item.next_stage ?? "the next stage"}`}
      description="Stage hand-off"
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          {!final && <span className="mr-auto text-xs text-muted">This sends an email and can&apos;t be undone.</span>}
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button onClick={() => onConfirm(needsCount ? Number(countValue) : undefined)} disabled={preview.isLoading || (needsCount && !countOk)}>
            {final ? "Mark complete" : "Move and notify"}
          </Button>
        </div>
      }
    >
      {preview.isLoading ? (
        <div className="space-y-3"><Skeleton className="h-16" /><Skeleton className="h-20" /></div>
      ) : preview.isError || !p ? (
        <p role="alert" className="text-sm text-red-600">{getApiErrorMessage(preview.error, "The hand-off preview could not be loaded.")} You can still move the chapter.</p>
      ) : (
        <div className="flex flex-col gap-3.5">
          <div className="grid grid-cols-1 items-center gap-2.5 sm:grid-cols-[1fr_auto_1fr]">
            <div className="rounded-xl border border-border bg-background px-3 py-2.5">
              <p className="text-[11px] font-semibold tracking-wider text-muted uppercase">From</p>
              <b className="text-text">{p.from_stage}</b>
              <div className="text-xs text-muted">QA approved</div>
            </div>
            <ArrowRight className="mx-auto size-5 text-blue-500 max-sm:rotate-90" aria-hidden="true" />
            <div className="rounded-xl border border-blue-500 bg-blue-50 px-3 py-2.5 dark:bg-blue-950/30">
              <p className="text-[11px] font-semibold tracking-wider text-muted uppercase">To</p>
              <b className="text-text">{p.next_stage ?? "Complete"}</b>
              <div className="text-xs text-muted">{p.next_stage ? `Lands as Unassigned · owner ${p.next_owner_name ?? "not set"}` : "Final stage of the workflow"}</div>
            </div>
          </div>
          {needsCount && <CorrectionsReplan taskId={item.id} preview={p} value={countValue} onChange={setCount} />}
          {p.late_days > 0 && (
            <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              This stage finished <b>{p.late_days} day{p.late_days > 1 ? "s" : ""} late</b>. Later due dates for this chapter will shift by {p.late_days} day{p.late_days > 1 ? "s" : ""}.
            </p>
          )}
          <div>
            <span className="mb-1.5 block text-[13px] font-semibold text-text">Hand-off email</span>
            {(["to", "cc"] as const).map((k) => (
              <div key={k} className="mb-1 flex flex-wrap items-center gap-1.5">
                <span className="w-7 text-xs font-bold text-muted uppercase">{k}</span>
                {p[k].length ? p[k].map((r) => (
                  <span key={r.email} className="inline-flex items-center gap-1.5 rounded-full border border-border bg-background py-0.5 pr-2.5 pl-0.5 text-xs">
                    <Avatar username={r.username ?? r.email} name={r.name ?? undefined} />{r.name ? `${r.name} · ` : ""}{r.email}
                  </span>
                )) : <span className="text-xs text-muted">Nobody resolved</span>}
              </div>
            ))}
          </div>
          <div className="rounded-xl border border-border bg-background px-3 py-2.5 text-sm"><b className="text-text">{p.subject}</b></div>
        </div>
      )}
    </Modal>
  );
}

// ── Conflict (409) ───────────────────────────────────────────────────────────

export function ConflictModal({ seen, conflict, nameOf, onRefresh, onClose }: { seen: WorkspaceItem; conflict: CustodyConflict; nameOf: NameOf; onRefresh: () => void; onClose: () => void }) {
  const now = conflict.current;
  return (
    <Modal
      isOpen
      onClose={onClose}
      title="This task changed while you were looking at it"
      description="409 · Conflict"
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button onClick={onRefresh}>Refresh to see latest</Button>
        </div>
      }
    >
      <p className="mb-3 text-sm"><b>{chapterOf(seen)}</b> was updated by someone else, so <b>your change was not saved</b>. Nothing was overwritten.</p>
      <div className="grid grid-cols-2 gap-2.5">
        <div className="rounded-xl border border-border px-3 py-2.5">
          <p className="mb-1 text-[11px] font-semibold tracking-wider text-muted uppercase">You saw</p>
          <CustodyBadge status={seen.custody_status} />
          <div className="mt-1.5 text-xs text-muted">{nameOf(seen.assignee_name)}</div>
        </div>
        <div className="rounded-xl border border-border px-3 py-2.5">
          <p className="mb-1 text-[11px] font-semibold tracking-wider text-muted uppercase">Now</p>
          {now ? (<><CustodyBadge status={now.custody_status} /><div className="mt-1.5 text-xs text-muted">{nameOf(now.assignee_name)}</div></>) : <span className="text-xs text-muted">Refresh to see</span>}
        </div>
      </div>
      <p className="mt-3 text-xs text-muted">{conflict.message}</p>
    </Modal>
  );
}

// ── Shortcuts help ───────────────────────────────────────────────────────────

export function ShortcutsModal({ onClose, showTabs }: { onClose: () => void; showTabs: boolean }) {
  const rows: [string[], string][] = [
    [["/"], "Search"],
    ...(showTabs ? ([[["1", "2", "3", "4"], "Board · Queue · Schedule · Team"]] as [string[], string][]) : []),
    [["R"], "Refresh"],
    [["Esc"], "Close / clear selection"],
    [["?"], "This help"],
  ];
  return (
    <Modal isOpen onClose={onClose} size="sm" title="Keyboard shortcuts" footer={<div className="flex w-full justify-end"><Button onClick={onClose}>Close</Button></div>}>
      <ul className="flex flex-col gap-1.5">
        {rows.map(([keys, label]) => (
          <li key={label} className="flex items-center justify-between rounded-lg border border-border px-2.5 py-1.5 text-sm">
            <span className="flex gap-1">{keys.map((k) => <kbd key={k} className="rounded border border-b-2 border-border bg-background px-1.5 font-mono text-[11px] text-muted">{k}</kbd>)}</span>
            <span className="text-muted">{label}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">In the assignee picker: type to filter, ↑ ↓ to move, Enter to choose.</p>
    </Modal>
  );
}
