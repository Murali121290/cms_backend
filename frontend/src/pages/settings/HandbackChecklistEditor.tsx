import { ArrowUp, Plus, X } from 'lucide-react'

import { HANDBACK_CHECKLIST } from '@/features/workspace/constants'
import type { ChecklistItem, ChecklistKind } from '@/features/workspace/types'

export const MAX_CHECKLIST_ITEMS = 15

interface Props {
  value: ChecklistItem[]
  onChange: (next: ChecklistItem[]) => void
}

/** Per-stage hand-back checklist: tick boxes the assignee must confirm and Yes/No questions they must answer. */
export function HandbackChecklistEditor({ value, onChange }: Props) {
  const update = (i: number, patch: Partial<ChecklistItem>) => onChange(value.map((it, j) => (j === i ? { ...it, ...patch } : it)))
  const move = (i: number) => {
    if (i === 0) return
    const next = [...value]
    ;[next[i - 1], next[i]] = [next[i], next[i - 1]]
    onChange(next)
  }
  const blanks = value.filter(it => !it.label.trim()).length

  return (
    <div className="pt-2 border-t border-border/50 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div>
          <label className="block text-xs font-semibold text-text uppercase tracking-wider">
            Hand-back checklist ({value.length})
          </label>
          <p className="text-[11px] text-muted mt-0.5">
            What the assignee must confirm or answer before handing a chapter back in this stage. The stage owner sees every answer when reviewing.
          </p>
        </div>
        {value.length > 0 ? (
          <button type="button" onClick={() => onChange([])} className="text-[11px] font-medium text-muted hover:underline hover:text-danger flex-shrink-0">
            Use generic list
          </button>
        ) : (
          <button
            type="button"
            onClick={() => onChange(HANDBACK_CHECKLIST.map(label => ({ key: '', label, kind: 'confirm' as const })))}
            className="text-[11px] font-medium text-primary hover:underline flex-shrink-0"
          >
            Start from generic list
          </button>
        )}
      </div>

      {value.length === 0 && (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-[11.5px] text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          No list set — hand-backs in this stage use the generic list: {HANDBACK_CHECKLIST.join(' · ')}.
        </p>
      )}

      <ol className="space-y-1.5">
        {value.map((it, i) => (
          <li key={i} className="grid grid-cols-[20px_1fr_150px_auto] items-center gap-2 rounded-lg border border-border bg-card px-2 py-1.5">
            <span className="text-center text-[11px] text-muted tabular-nums">{i + 1}</span>
            <input
              value={it.label}
              maxLength={200}
              onChange={e => update(i, { label: e.target.value })}
              placeholder="e.g. Figures tagged"
              aria-label={`Checklist item ${i + 1}`}
              className="w-full px-2 py-1 text-xs bg-background border border-border rounded-md text-text focus:outline-none focus:ring-1 focus:ring-primary"
            />
            <select
              value={it.kind}
              onChange={e => update(i, { kind: e.target.value as ChecklistKind })}
              aria-label={`Type of item ${i + 1}`}
              className="px-2 py-1 text-xs bg-background border border-border rounded-md text-text"
            >
              <option value="confirm">Tick box</option>
              <option value="question">Yes / No question</option>
            </select>
            <span className="flex gap-1">
              <button type="button" onClick={() => move(i)} disabled={i === 0} title="Move up" aria-label={`Move item ${i + 1} up`}
                className="p-1 rounded border border-border text-muted hover:text-text disabled:opacity-30">
                <ArrowUp size={11} />
              </button>
              <button type="button" onClick={() => onChange(value.filter((_, j) => j !== i))} title="Remove" aria-label={`Remove item ${i + 1}`}
                className="p-1 rounded border border-border text-muted hover:text-danger">
                <X size={11} />
              </button>
            </span>
          </li>
        ))}
      </ol>

      <div className="flex items-center gap-3">
        <button
          type="button"
          disabled={value.length >= MAX_CHECKLIST_ITEMS}
          onClick={() => onChange([...value, { key: '', label: '', kind: 'confirm' }])}
          className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs text-text hover:bg-background disabled:opacity-40"
        >
          <Plus size={11} /> Add item
        </button>
        {blanks > 0 && <span className="text-[11px] text-red-600">Empty items are removed when you save.</span>}
      </div>
      <p className="text-[10.5px] text-muted">
        <b>Tick box</b>: must be ticked. <b>Yes / No question</b>: must be answered; “Yes” asks for a short detail, which is added to the hand-back note and email. Max {MAX_CHECKLIST_ITEMS} items.
      </p>
    </div>
  )
}
