import { useMemo, useState, type ReactNode } from "react";

import { Button } from "@/components/ui/Button";
import { WsModal as Modal } from "../components/WsModal";
import { cn } from "@/utils/cn";

import type { PickerPerson } from "../components/AssigneePicker";
import { checklistOf, emptyChecklistState, HandbackChecklist, openItems, toAnswers, type ChecklistState } from "../components/HandbackChecklist";
import { QaPicker } from "./TaskModals";
import { CustodyBadge } from "../components/Primitives";
import { HANDBACK_MIN_NOTES, REWORK_MIN_NOTES, WORKLOAD_CAPACITY } from "../constants";
import type { BulkAction, BulkRequest, BulkResultItem, ChecklistAnswer, WorkspaceItem } from "../types";
import { chapterOf, isAssignable, type NameOf } from "../utils/items";

/** Status-only eligibility (permissions are checked by the caller's `isEligible` and again by the server). */
export function bulkEligible(action: BulkAction, item: WorkspaceItem): boolean {
  if (action === "assign") return isAssignable(item);
  if (action === "handback") return item.custody_status === "in_progress";
  if (action === "approve" || action === "rework") return item.custody_status === "returned_for_review";
  return item.custody_status === "qa_approved";
}

const field = "flex flex-col gap-1.5 text-[13px] font-semibold text-text";
const input = "rounded-lg border border-border bg-card px-2.5 py-2 text-sm font-normal";
const plural = (n: number) => (n === 1 ? "" : "s");

/** The latest due date every chosen chapter allows: the earliest stage due among them (never before today). */
export function maxDueFor(items: WorkspaceItem[], todayKey: string): string | undefined {
  const dues = items.map((i) => i.stage_due_date).filter((d): d is string => Boolean(d)).sort();
  if (!dues.length) return undefined;
  return dues[0] < todayKey ? todayKey : dues[0];
}

function fmtDay(key: string) {
  return new Date(`${key}T00:00:00`).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

function ChapterList({ items, nameOf, extra }: { items: WorkspaceItem[]; nameOf: NameOf; extra?: (i: WorkspaceItem) => ReactNode }) {
  return (
    <ul className="flex max-h-72 flex-col gap-1.5 overflow-auto">
      {items.map((i) => (
        <li key={i.id} className="rounded-lg border border-border px-2.5 py-1.5 text-sm">
          <div className="flex items-center gap-2">
            <span className="text-emerald-600" aria-hidden="true">✓</span>
            <span className="flex-1"><b className="text-text">{chapterOf(i)}</b> <span className="text-xs text-muted">{i.project} · {nameOf(i.assignee_name)}</span></span>
            <CustodyBadge status={i.custody_status} />
          </div>
          {extra?.(i)}
        </li>
      ))}
    </ul>
  );
}

function Skipped({ items }: { items: WorkspaceItem[] }) {
  if (!items.length) return null;
  return (
    <p className="text-xs text-muted">
      {items.length} selected item{items.length > 1 ? "s" : ""} will be skipped because {items.length > 1 ? "they are" : "it is"} not in the right status or not yours to move: {items.map((i) => chapterOf(i)).join(", ")}.
    </p>
  );
}

type Eligible = (action: BulkAction, item: WorkspaceItem) => boolean;

function split(action: BulkAction, items: WorkspaceItem[], isEligible?: Eligible) {
  const ok = (i: WorkspaceItem) => (isEligible ? isEligible(action, i) : bulkEligible(action, i));
  return { go: items.filter(ok), skip: items.filter((i) => !ok(i)) };
}

// ── Assign / approve / move next ─────────────────────────────────────────────

interface ConfirmProps {
  action: BulkAction;
  items: WorkspaceItem[];
  assignee: string | null;
  assigneeLoad?: { open: number };
  nameOf: NameOf;
  /** Today's YYYY-MM-DD: shows the due-date field for assign. */
  todayKey?: string;
  isEligible?: Eligible;
  /** assign: QA candidates; a QA person is required when any chosen chapter has none yet. */
  qaPeople?: PickerPerson[];
  onConfirm: (extra?: Partial<BulkRequest>) => void;
  onClose: () => void;
}

export function BulkConfirmModal({ action, items, assignee, assigneeLoad, nameOf, todayKey, isEligible, qaPeople, onConfirm, onClose }: ConfirmProps) {
  const { go, skip } = split(action, items, isEligible);
  const n = go.length;
  const s = plural(n);
  const showDue = action === "assign" && Boolean(assignee) && Boolean(todayKey);
  const maxDue = todayKey ? maxDueFor(go, todayKey) : undefined;
  const [due, setDue] = useState(maxDue ?? "");
  const dueBad = showDue && Boolean(due) && Boolean((todayKey && due < todayKey) || (maxDue && due > maxDue));
  // Direct-move (single-person) stages have no QA step, so no QA person is asked for them.
  const showQa = action === "assign" && Boolean(assignee) && Boolean(qaPeople) && go.some((i) => !i.direct_move);
  const needQa = showQa && go.some((i) => !i.direct_move && (!i.qa_assignee || i.qa_assignee === assignee));
  const [qa, setQa] = useState<string | null>(null);
  const qaBad = needQa && !qa;
  const title =
    action === "assign"
      ? assignee ? `Assign ${n} chapter${s} to ${nameOf(assignee)}` : `Unassign ${n} chapter${s}`
      : action === "approve" ? `Approve ${n} chapter${s}` : `Move ${n} chapter${s} to the next stage`;
  const after = assigneeLoad ? assigneeLoad.open + n : 0;
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={title}
      description="Bulk action · please confirm"
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          {qaBad && <span className="mr-auto self-center text-xs text-red-600">Pick a QA person</span>}
          <Button
            variant={action === "assign" && !assignee ? "danger" : "primary"}
            disabled={!n || dueBad || qaBad}
            onClick={() => onConfirm({
              ...(showDue && due ? { planned_end_date: `${due}T23:59:59` } : {}),
              ...(showQa && qa ? { qa_assignee: qa } : {}),
            })}
          >
            Confirm
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        {action === "assign" && assignee && assigneeLoad && (
          <p className={cn("rounded-lg px-3 py-2 text-sm", after > WORKLOAD_CAPACITY ? "bg-amber-50 text-amber-900 dark:bg-amber-950/40 dark:text-amber-200" : "bg-blue-50 text-blue-900 dark:bg-blue-950/40 dark:text-blue-200")}>
            {nameOf(assignee).split(" ")[0]} has {assigneeLoad.open} open task{assigneeLoad.open === 1 ? "" : "s"}. After this: <b>{after}</b>{after > WORKLOAD_CAPACITY ? ` — over the usual ${WORKLOAD_CAPACITY}.` : "."}
          </p>
        )}
        {showQa && qaPeople && (
          <>
            <QaPicker people={qaPeople} worker={assignee} value={qa} onChange={setQa} nameOf={nameOf} />
            {!needQa && !qa && <p className="-mt-2 text-xs text-muted">Leave empty to keep each chapter&apos;s current QA person.</p>}
          </>
        )}
        {showDue && (
          <div className="flex flex-col gap-1.5">
            <label className={field}>
              Due date
              <input type="date" value={due} min={todayKey} max={maxDue} onChange={(e) => setDue(e.target.value)} className={input} aria-invalid={dueBad || undefined} aria-describedby="bulk-due-hint" />
            </label>
            <span id="bulk-due-hint" className={cn("text-[11.5px]", dueBad ? "text-red-600" : "text-muted")} aria-live="polite">
              {maxDue
                ? dueBad
                  ? `Pick a day between today and the stage due date (${fmtDay(maxDue)}).`
                  : `Can't go past the stage due date: ${fmtDay(maxDue)}.`
                : "Leave empty to keep each chapter's planned due date."}
            </span>
          </div>
        )}
        {action === "assign" && !assignee && (
          <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-900 dark:bg-red-950/40 dark:text-red-200">These chapters will go back to Unassigned and their current assignees lose them.</p>
        )}
        {action === "move_next" && (
          <p className="rounded-lg bg-blue-50 px-3 py-2 text-sm text-blue-900 dark:bg-blue-950/40 dark:text-blue-200">They arrive in the next stage as Unassigned. One hand-off email is sent per chapter to the next stage owner and team list.</p>
        )}
        {action === "approve" && flaggedCount(go) > 0 && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            {flaggedCount(go)} chapter{flaggedCount(go) === 1 ? " has" : "s have"} a “Yes” on the hand-back checklist — check before approving.
          </p>
        )}
        <ChapterList items={go} nameOf={nameOf} extra={action === "approve" ? (i) => <FlaggedAnswers item={i} /> : undefined} />
        <Skipped items={skip} />
      </div>
    </Modal>
  );
}

/** Checklist questions the assignee answered "Yes" (missing item, query…) — the reviewer must not miss these. */
const flaggedOf = (i: WorkspaceItem) => (i.handback_checklist_answers ?? []).filter((a) => a.kind === "question" && a.answer === "yes");
const flaggedCount = (items: WorkspaceItem[]) => items.filter((i) => flaggedOf(i).length > 0).length;

function FlaggedAnswers({ item }: { item: WorkspaceItem }) {
  const flagged = flaggedOf(item);
  if (!flagged.length) return null;
  return (
    <ul className="mt-1 flex flex-col gap-0.5 pl-6 text-[12.5px] text-amber-800 dark:text-amber-300">
      {flagged.map((a) => (
        <li key={a.key}>! {a.label} <b>Yes</b>{a.detail ? ` — ${a.detail}` : ""}</li>
      ))}
    </ul>
  );
}

// ── Hand back (assignee or stage owner) ─────────────────────────────────────

interface HandbackProps {
  items: WorkspaceItem[];
  ownerName: string;
  nameOf: NameOf;
  isEligible?: Eligible;
  onSubmit: (body: { notes: string; item_notes: Record<number, string>; checklist_by_stage: Record<string, ChecklistAnswer[]> }) => void;
  onClose: () => void;
}

export function BulkHandbackModal({ items, ownerName, nameOf, isEligible, onSubmit, onClose }: HandbackProps) {
  const { go, skip } = split("handback", items, isEligible);
  // One checklist block per stage: chapters from different stages answer their own stage's list.
  const groups = useMemo(() => {
    const byStage = new Map<string, WorkspaceItem[]>();
    go.forEach((i) => byStage.set(i.stage_name, [...(byStage.get(i.stage_name) ?? []), i]));
    return [...byStage.entries()].map(([stage, chs]) => ({ stage, chs, list: checklistOf(chs[0]) }));
  }, [go]);
  const [checks, setChecks] = useState<Record<string, ChecklistState>>(() =>
    Object.fromEntries(groups.map((g) => [g.stage, emptyChecklistState(g.list)])),
  );
  const [notes, setNotes] = useState("");
  const [extra, setExtra] = useState<Record<number, string>>({});
  const [open, setOpen] = useState<Set<number>>(new Set());
  const len = notes.trim().length;
  const openCount = groups.reduce((n, g) => n + openItems(g.list, checks[g.stage] ?? emptyChecklistState(g.list)), 0);
  const valid = go.length > 0 && openCount === 0 && len >= HANDBACK_MIN_NOTES;

  const submit = () => {
    const item_notes: Record<number, string> = {};
    Object.entries(extra).forEach(([k, v]) => {
      if (v.trim()) item_notes[Number(k)] = v.trim();
    });
    const checklist_by_stage = Object.fromEntries(groups.map((g) => [g.stage, toAnswers(g.list, checks[g.stage])]));
    onSubmit({ notes: notes.trim(), item_notes, checklist_by_stage });
  };

  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`Hand back ${go.length} chapter${plural(go.length)}`}
      description={`Goes to ${ownerName} for QA · one summary email`}
      footer={
        <div className="flex w-full items-center justify-end gap-2">
          {openCount > 0 && <span className="mr-auto text-xs text-red-600">{openCount} checklist item{openCount > 1 ? "s" : ""} to complete</span>}
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button disabled={!valid} onClick={submit}>Hand back for review</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3.5">
        {groups.map((g) => (
          <HandbackChecklist
            key={g.stage}
            items={g.list}
            state={checks[g.stage] ?? emptyChecklistState(g.list)}
            onChange={(next) => setChecks((c) => ({ ...c, [g.stage]: next }))}
            title={groups.length > 1 ? `${g.stage} checklist` : "Before you hand back (applies to all)"}
            subtitle={g.chs.map((i) => chapterOf(i)).join(", ")}
          />
        ))}
        <label className={field}>
          Shared note for all chapters
          <textarea rows={3} value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} placeholder="What you did, open queries, anything the reviewer should check." className={input} />
          <span className={cn("self-end text-[11.5px] font-normal", len > 0 && len < HANDBACK_MIN_NOTES ? "text-red-600" : "text-muted")} aria-live="polite">
            {len} / at least {HANDBACK_MIN_NOTES} characters
          </span>
        </label>
        <ChapterList
          items={go}
          nameOf={nameOf}
          extra={(i) =>
            open.has(i.id) ? (
              <textarea
                rows={2}
                aria-label={`Extra note for ${chapterOf(i)}`}
                value={extra[i.id] ?? ""}
                maxLength={2000}
                onChange={(e) => setExtra((x) => ({ ...x, [i.id]: e.target.value }))}
                placeholder="Extra note for this chapter only"
                className={cn(input, "mt-1.5 w-full")}
              />
            ) : (
              <button type="button" className="mt-1 text-xs font-semibold text-primary hover:underline" onClick={() => setOpen((s) => new Set(s).add(i.id))}>
                + Note for {chapterOf(i)}
              </button>
            )
          }
        />
        <Skipped items={skip} />
      </div>
    </Modal>
  );
}

// ── Send back for rework (stage owner) ──────────────────────────────────────

interface ReworkProps {
  items: WorkspaceItem[];
  nameOf: NameOf;
  isEligible?: Eligible;
  onSubmit: (notes: string) => void;
  onClose: () => void;
}

export function BulkReworkModal({ items, nameOf, isEligible, onSubmit, onClose }: ReworkProps) {
  const { go, skip } = split("rework", items, isEligible);
  const [notes, setNotes] = useState("");
  const len = notes.trim().length;
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`Send back ${go.length} chapter${plural(go.length)}`}
      description="Back to In progress · each assignee gets your note"
      footer={
        <div className="flex w-full justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="danger" disabled={!go.length || len < REWORK_MIN_NOTES} onClick={() => onSubmit(notes.trim())}>Send back</Button>
        </div>
      }
    >
      <div className="flex flex-col gap-3">
        <label className={field}>
          What needs fixing
          <textarea rows={3} value={notes} maxLength={4000} onChange={(e) => setNotes(e.target.value)} className={input} />
          <span className="self-end text-[11.5px] font-normal text-muted">At least {REWORK_MIN_NOTES} characters</span>
        </label>
        <ChapterList items={go} nameOf={nameOf} />
        <Skipped items={skip} />
      </div>
    </Modal>
  );
}

// ── Results ──────────────────────────────────────────────────────────────────

const ICON: Record<BulkResultItem["status"], { mark: string; cls: string }> = {
  ok: { mark: "✓", cls: "text-emerald-600" },
  skipped: { mark: "–", cls: "text-muted" },
  conflict: { mark: "✕", cls: "text-red-600" },
  forbidden: { mark: "✕", cls: "text-red-600" },
  error: { mark: "✕", cls: "text-red-600" },
};

export function BulkResultsModal({ results, byId, onRefresh, onClose }: { results: BulkResultItem[]; byId: Map<number, WorkspaceItem>; onRefresh: () => void; onClose: () => void }) {
  const count = (s: BulkResultItem["status"][]) => results.filter((r) => s.includes(r.status)).length;
  const failed = count(["conflict", "forbidden", "error"]);
  const skipped = count(["skipped"]);
  return (
    <Modal
      isOpen
      onClose={onClose}
      size="lg"
      title={`${count(["ok"])} done${failed ? `, ${failed} failed` : ""}${skipped ? `, ${skipped} skipped` : ""}`}
      description="Bulk action finished"
      footer={
        <div className="flex w-full justify-end gap-2">
          {failed > 0 && <Button variant="secondary" onClick={onRefresh}>Refresh</Button>}
          <Button onClick={onClose}>Done</Button>
        </div>
      }
    >
      <ul className="flex max-h-80 flex-col gap-1.5 overflow-auto">
        {results.map((r) => {
          const it = r.item ?? byId.get(r.task_id);
          return (
            <li key={r.task_id} className="flex items-center gap-2 rounded-lg border border-border px-2.5 py-1.5 text-sm">
              <span className={ICON[r.status].cls} aria-hidden="true">{ICON[r.status].mark}</span>
              <span className="flex-1"><b className="text-text">{it ? chapterOf(it) : `Task ${r.task_id}`}</b> <span className="text-xs text-muted">{it?.project}</span></span>
              <span className="text-xs text-muted">{r.status === "ok" ? "Done" : r.message ?? r.status}</span>
            </li>
          );
        })}
      </ul>
      {failed > 0 && <p className="mt-3 text-xs text-muted">Failed items were changed by someone else, are not yours to change, or broke a rule (such as a due date past the stage due). Refresh and try them again.</p>}
    </Modal>
  );
}
