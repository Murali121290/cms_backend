import { cn } from "@/utils/cn";

import { CHECKLIST_DETAIL_MIN, GENERIC_CHECKLIST_KEYS, HANDBACK_CHECKLIST } from "../constants";
import type { ChecklistAnswer, ChecklistItem, ChecklistResult, WorkspaceItem } from "../types";

export type QuestionState = { v: "yes" | "no" | null; detail: string };
export type ChecklistState = Record<string, boolean | QuestionState>;

const GENERIC: ChecklistItem[] = HANDBACK_CHECKLIST.map((label, i) => ({ key: GENERIC_CHECKLIST_KEYS[i], label, kind: "confirm" }));

/** The stage's hand-back checklist for a task (generic list when the stage has none or the server is older). */
export function checklistOf(item: Pick<WorkspaceItem, "handback_checklist">): ChecklistItem[] {
  return item.handback_checklist?.length ? item.handback_checklist : GENERIC;
}

export function emptyChecklistState(items: ChecklistItem[]): ChecklistState {
  return Object.fromEntries(items.map((i) => [i.key, i.kind === "question" ? { v: null, detail: "" } : false]));
}

/** How many items still need a tick / an answer / a detail. */
export function openItems(items: ChecklistItem[], state: ChecklistState): number {
  return items.filter((i) => {
    const s = state[i.key];
    if (i.kind === "confirm") return s !== true;
    const q = s as QuestionState | undefined;
    return !q || q.v === null || (q.v === "yes" && q.detail.trim().length < CHECKLIST_DETAIL_MIN);
  }).length;
}

export function toAnswers(items: ChecklistItem[], state: ChecklistState): ChecklistAnswer[] {
  return items.map((i) => {
    if (i.kind === "confirm") return { key: i.key, answer: state[i.key] === true };
    const q = state[i.key] as QuestionState;
    return q.v === "yes" ? { key: i.key, answer: "yes", detail: q.detail.trim() } : { key: i.key, answer: q.v ?? "no" };
  });
}

interface Props {
  items: ChecklistItem[];
  state: ChecklistState;
  onChange: (next: ChecklistState) => void;
  title: string;
  subtitle?: string;
}

/** Tick boxes for confirm items; No / Yes for questions (Yes asks for a short detail). */
export function HandbackChecklist({ items, state, onChange, title, subtitle }: Props) {
  const set = (key: string, value: boolean | QuestionState) => onChange({ ...state, [key]: value });
  return (
    <fieldset className="flex flex-col gap-2 rounded-xl bg-background p-3">
      <legend className="mb-1 text-[13px] font-semibold text-text">
        {title}
        {subtitle && <span className="ml-1 font-normal text-muted">· {subtitle}</span>}
      </legend>
      {items.map((i) => {
        if (i.kind === "confirm") {
          return (
            <label key={i.key} className="flex items-start gap-2 text-sm">
              <input type="checkbox" checked={state[i.key] === true} onChange={(e) => set(i.key, e.target.checked)} className="mt-0.5 size-4 accent-primary" />
              {i.label}
            </label>
          );
        }
        const q = (state[i.key] as QuestionState | undefined) ?? { v: null, detail: "" };
        const short = q.v === "yes" && q.detail.trim().length < CHECKLIST_DETAIL_MIN;
        return (
          <div key={i.key} className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span id={`q-${i.key}`}>{i.label}</span>
              <span role="group" aria-labelledby={`q-${i.key}`} className="inline-flex overflow-hidden rounded-lg border border-border bg-card">
                {(["no", "yes"] as const).map((v) => (
                  <button
                    key={v}
                    type="button"
                    aria-pressed={q.v === v}
                    onClick={() => set(i.key, { ...q, v })}
                    className={cn(
                      "px-3.5 py-1 text-[13px]",
                      q.v === v && v === "no" && "bg-emerald-50 font-semibold text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-200",
                      q.v === v && v === "yes" && "bg-amber-100 font-semibold text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
                    )}
                  >
                    {v === "no" ? "No" : "Yes"}
                  </button>
                ))}
              </span>
            </div>
            {q.v === "yes" && (
              <input
                aria-label={`${i.label} — details`}
                value={q.detail}
                maxLength={1000}
                onChange={(e) => set(i.key, { ...q, detail: e.target.value })}
                placeholder="What is it?"
                className={cn("rounded-lg border bg-card px-2.5 py-1.5 text-sm", short ? "border-red-400" : "border-border")}
              />
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

/** Read-only list of what the assignee confirmed/answered — for the reviewer. */
export function ChecklistAnswers({ answers }: { answers: ChecklistResult[] }) {
  if (!answers.length) return null;
  return (
    <section aria-label="Hand-back checklist" className="rounded-xl border border-border p-3">
      <h3 className="mb-1.5 text-[13px] font-semibold text-text">Hand-back checklist</h3>
      <ul className="flex flex-col gap-1 text-sm">
        {answers.map((a) => {
          const flagged = a.kind === "question" && a.answer === "yes";
          const ok = a.kind === "confirm" ? a.answer === true : a.answer === "no";
          return (
            <li key={a.key} className="flex items-start gap-2">
              <span aria-hidden="true" className={cn("mt-0.5 w-4 text-center", flagged ? "text-amber-600" : ok ? "text-emerald-600" : "text-red-600")}>
                {flagged ? "!" : ok ? "✓" : "✕"}
              </span>
              <span className="flex-1">
                {a.label}
                {a.kind === "question" && (
                  <b className={cn("ml-1.5", flagged ? "text-amber-700 dark:text-amber-300" : "text-text")}>
                    {a.answer === "yes" ? "Yes" : a.answer === "no" ? "No" : "—"}
                  </b>
                )}
                {flagged && a.detail && <span className="block text-[12.5px] text-muted">{a.detail}</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
