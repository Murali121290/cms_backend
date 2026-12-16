import { createContext, useContext, useEffect, useRef, useState, type MouseEvent } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";

import { cn } from "@/utils/cn";

import type { WorkspaceItem } from "../types";
import { isLate } from "../utils/dates";
import { clientOf } from "../utils/items";

/** Where the shown table tells the page which chapters can be selected in view (for the bar's "Select all N"). */
export const VisibleSelectableContext = createContext<(ids: number[]) => void>(() => undefined);

/** Report the selectable chapter ids in view while this table is shown. */
export function useReportVisible(ids: number[], enabled = true) {
  const report = useContext(VisibleSelectableContext);
  const key = enabled ? ids.join(",") : "";
  useEffect(() => {
    if (!enabled) return;
    report(key ? key.split(",").map(Number) : []);
    return () => report([]);
  }, [key, enabled, report]);
}

/** Presentation-only helpers for the chapter tables: grouping, three-state boxes, Shift-range and Ctrl+A. */

export type GroupBy = "none" | "project" | "client";

const GROUP_KEY = "workspace.groupBy";

/** The viewer's last "Group" choice (kept in this browser only). */
export function useGroupBy(): [GroupBy, (g: GroupBy) => void] {
  const [value, setValue] = useState<GroupBy>(() => {
    try {
      const v = window.localStorage.getItem(GROUP_KEY);
      return v === "project" || v === "client" ? v : "none";
    } catch {
      return "none";
    }
  });
  const set = (g: GroupBy) => {
    setValue(g);
    try {
      window.localStorage.setItem(GROUP_KEY, g);
    } catch {
      /* storage unavailable: keep it for this page only */
    }
  };
  return [value, set];
}

export interface RowGroup<T> {
  key: string;
  title: string;
  subtitle: string;
  rows: T[];
}

/** Groups rows (already filtered and sorted) by project or client, keeping their order inside each group. */
export function groupRows<T>(rows: T[], by: GroupBy, itemOf: (row: T) => WorkspaceItem): RowGroup<T>[] {
  if (by === "none") return [];
  const map = new Map<string, RowGroup<T>>();
  for (const row of rows) {
    const it = itemOf(row);
    const key = by === "project" ? it.project || "—" : clientOf(it) || "—";
    let g = map.get(key);
    if (!g) {
      const subtitle = by === "project" ? [it.project_title, clientOf(it)].filter(Boolean).join(" · ") : "";
      g = { key, title: key, subtitle, rows: [] };
      map.set(key, g);
    }
    g.rows.push(row);
  }
  return [...map.values()];
}

export function GroupBySwitch({ value, onChange }: { value: GroupBy; onChange: (g: GroupBy) => void }) {
  const opts: [GroupBy, string][] = [["none", "None"], ["project", "Project"], ["client", "Client"]];
  return (
    <div role="group" aria-label="Group chapters by" className="inline-flex items-center gap-1.5 text-xs text-muted">
      <span className="font-semibold">Group</span>
      <span className="inline-flex overflow-hidden rounded-lg border border-border bg-card">
        {opts.map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={value === k}
            onClick={() => onChange(k)}
            className={cn("px-2.5 py-1.5 font-semibold", value === k ? "bg-primary text-white" : "text-muted hover:text-text")}
          >
            {label}
          </button>
        ))}
      </span>
    </div>
  );
}

/** Checkbox that shows none / some / all of `ids` selected; ticking it selects or clears all of them. */
export function TriCheckbox({ ids, selected, onSelected, label, className }: {
  ids: number[];
  selected: ReadonlySet<number>;
  onSelected: (next: Set<number>) => void;
  label: string;
  className?: string;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const on = ids.filter((id) => selected.has(id)).length;
  const all = ids.length > 0 && on === ids.length;
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = on > 0 && !all;
  }, [on, all]);
  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label={label}
      checked={all}
      disabled={!ids.length}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => {
        const next = new Set(selected);
        ids.forEach((id) => (e.target.checked ? next.add(id) : next.delete(id)));
        onSelected(next);
      }}
      className={cn("size-4 accent-primary", className)}
    />
  );
}

/** Collapsible group heading row: box selects the group's chapters without opening it; the rest of the row opens it. */
export function GroupHeaderRow({ group, items, open, onToggle, colSpan, selectableIds, selected, onSelected }: {
  group: { key: string; title: string; subtitle: string };
  items: WorkspaceItem[];
  open: boolean;
  onToggle: () => void;
  colSpan: number;
  selectableIds: number[];
  selected: ReadonlySet<number>;
  onSelected: (next: Set<number>) => void;
}) {
  const late = items.filter(isLate).length;
  const picked = selectableIds.filter((id) => selected.has(id)).length;
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <tr className="border-t border-border bg-background/80" data-group={group.key}>
      <td className="px-3 py-2">
        <TriCheckbox ids={selectableIds} selected={selected} onSelected={onSelected} label={`Select all in ${group.title}`} />
      </td>
      <td colSpan={colSpan - 1} className="px-1 py-1.5">
        <button
          type="button"
          aria-expanded={open}
          onClick={onToggle}
          className="flex w-full flex-wrap items-baseline gap-x-2 gap-y-0.5 rounded-lg px-2 py-1 text-left hover:bg-card"
        >
          <Chevron className="size-4 shrink-0 self-center text-muted" aria-hidden="true" />
          <span className="font-serif text-[15px] font-semibold text-text">{group.title}</span>
          {group.subtitle && <span className="text-xs text-muted">{group.subtitle}</span>}
          <span className="text-xs text-muted">· {items.length} chapter{items.length === 1 ? "" : "s"}</span>
          {late > 0 && <span className="text-xs font-semibold text-red-700 dark:text-red-300">· {late} late</span>}
          {picked > 0 && <span className="text-xs font-semibold text-primary">· {picked} selected</span>}
        </button>
      </td>
    </tr>
  );
}

/** Open/closed state of the groups; every group starts closed. */
export function useOpenGroups(): { isOpen: (k: string) => boolean; toggle: (k: string) => void; setAll: (keys: string[], open: boolean) => void } {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  return {
    isOpen: (k) => open.has(k),
    toggle: (k) => setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    }),
    setAll: (keys, on) => setOpen(on ? new Set(keys) : new Set()),
  };
}

/**
 * Row checkbox click with Shift-range: Shift-click ticks (or clears) every selectable row between the last clicked
 * row and this one, in the order shown. Returns the click handler for a row's checkbox.
 */
export function useRangeSelect(orderedIds: number[], selected: ReadonlySet<number>, onSelected: (next: Set<number>) => void) {
  const last = useRef<number | null>(null);
  return (id: number, e: MouseEvent<HTMLInputElement>) => {
    const on = e.currentTarget.checked;
    const next = new Set(selected);
    const a = last.current != null ? orderedIds.indexOf(last.current) : -1;
    const b = orderedIds.indexOf(id);
    if (e.shiftKey && a >= 0 && b >= 0) {
      orderedIds.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => (on ? next.add(x) : next.delete(x)));
    } else if (on) next.add(id);
    else next.delete(id);
    last.current = id;
    onSelected(next);
  };
}

const typingIn = (el: EventTarget | null) =>
  el instanceof HTMLElement && (el.isContentEditable || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement
    || (el instanceof HTMLInputElement && !["checkbox", "radio", "button"].includes(el.type)));

/** Ctrl+A / Cmd+A selects every selectable row in view (not while typing or with a dialog open). */
export function useSelectAllShortcut(ids: number[], selected: ReadonlySet<number>, onSelected: (next: Set<number>) => void) {
  const ref = useRef({ ids, selected, onSelected });
  ref.current = { ids, selected, onSelected };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.key.toLowerCase() !== "a") return;
      if (typingIn(e.target) || document.querySelector('[role="dialog"][aria-modal="true"]')) return;
      const { ids: list, selected: sel, onSelected: set } = ref.current;
      if (!list.length) return;
      e.preventDefault();
      set(new Set([...sel, ...list]));
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
}
