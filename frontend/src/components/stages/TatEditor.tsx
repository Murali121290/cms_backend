import { useState } from 'react'
import { Plus, X } from 'lucide-react'
import {
  DEFAULT_WEEK_TOLERANCE_PCT, TAT_KINDS, TAT_KIND_LABEL, fmtN, stageDays, tatSummary,
  type TatCount, type TatKind, type TatRule,
} from '@/utils/tat'

const LEVELS = [
  { label: 'Level 1 (Simple)', dot: 'bg-blue-500' },
  { label: 'Level 2 (Medium)', dot: 'bg-amber-500' },
  { label: 'Level 3 (Complex)', dot: 'bg-red-500' },
  { label: 'Level 4 (High Complex)', dot: 'bg-purple-500' },
  { label: 'Level 5 (Special)', dot: 'bg-pink-500' },
]
const INPUT = 'w-full px-3 py-1.5 text-sm bg-background border border-border rounded-lg focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary'
const EXAMPLE = { pages: 78, proof_pages: 96, counts: { redraws: 12, conversions: 30 } }

const KIND_CHIP: Record<TatKind, string> = {
  days: 'bg-blue-50 text-blue-700 border-blue-200',
  pages_per_day: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  pages_per_week: 'bg-teal-50 text-teal-700 border-teal-200',
  counts_per_day: 'bg-purple-50 text-purple-700 border-purple-200',
  corrections: 'bg-orange-50 text-orange-700 border-orange-200',
}

export function TatKindChip({ kind }: { kind: TatKind }) {
  return <span className={`text-[10px] px-1.5 py-0.5 rounded border font-semibold ${KIND_CHIP[kind]}`}>{TAT_KIND_LABEL[kind]}</span>
}

const DEFAULT_COUNTS: TatCount[] = [
  { key: 'redraws', label: 'simple redraws', levels: [10, 10, 10] },
  { key: 'conversions', label: 'image conversions', levels: [40, 40, 40] },
]

/** A fresh rule of another type, keeping what still makes sense. */
function switchKind(rule: TatRule, kind: TatKind): TatRule {
  const next: TatRule = { kind, levels: [null, null, null] }
  if (rule.extra_days) next.extra_days = rule.extra_days
  if (rule.min_days != null) next.min_days = rule.min_days
  if (kind === 'days') next.levels = rule.kind === 'days' ? rule.levels : (rule.fallback_days ?? [null, null, null])
  if (kind === 'pages_per_day' || kind === 'pages_per_week') {
    next.basis = rule.basis ?? 'ms_pages'
    if (rule.kind === 'pages_per_day' || rule.kind === 'pages_per_week') next.levels = rule.levels
    if (kind === 'pages_per_week' && rule.week_tolerance_pct != null) next.week_tolerance_pct = rule.week_tolerance_pct
    next.fallback_days = rule.kind === 'days' ? rule.levels : rule.fallback_days
  }
  if (kind === 'counts_per_day') {
    next.counts = rule.counts?.length ? rule.counts : DEFAULT_COUNTS
    next.fallback_days = rule.kind === 'days' ? rule.levels : rule.fallback_days
  }
  if (kind === 'corrections') {
    next.levels = [250, 250, 250]
    next.per_days = 2
    next.estimate = 250
  }
  return next
}

const toNum = (v: string): number | null => (v === '' ? null : Math.max(0, Number(v)))

export function emptyTatRule(): TatRule {
  return { kind: 'days', levels: [null, null, null] }
}

/** A rule worth saving (some level filled in). */
export function tatRuleIsSet(rule: TatRule | null | undefined): boolean {
  if (!rule) return false
  if (rule.kind === 'counts_per_day') return (rule.counts || []).some(c => c.levels.some(v => v != null))
  return rule.levels.some(v => v != null)
}

interface EditorProps {
  value: TatRule
  onChange: (rule: TatRule) => void
  /** Shorter layout for the client TAT form. */
  compact?: boolean
}

export function TatRuleEditor({ value, onChange, compact }: EditorProps) {
  const rule = value
  const set = (patch: Partial<TatRule>) => onChange({ ...rule, ...patch })
  const setLevel = (key: 'levels' | 'fallback_days', i: number, v: string) => {
    const arr = [...(rule[key] ?? [null, null, null])]
    arr[i] = toNum(v)
    set({ [key]: arr } as Partial<TatRule>)
  }
  const isPages = rule.kind === 'pages_per_day' || rule.kind === 'pages_per_week'
  const unit = rule.kind === 'days' ? 'days' : rule.kind === 'pages_per_day' ? 'pages / day' : rule.kind === 'pages_per_week' ? 'pages / week' : 'corrections'

  const levelRow = (key: 'levels' | 'fallback_days', placeholder: string) => (
    <div className="grid grid-cols-3 gap-3">
      {LEVELS.map((l, i) => (
        <div key={l.label}>
          <div className="flex items-center gap-1.5 mb-1">
            <span className={`w-2 h-2 rounded-full ${l.dot}`} />
            <span className="text-xs font-medium text-text">{l.label}</span>
          </div>
          <input
            type="number" min="0" step="any" aria-label={`${key === 'levels' ? unit : 'default days'} ${l.label}`}
            value={rule[key]?.[i] ?? ''} placeholder={placeholder}
            onChange={e => setLevel(key, i, e.target.value)} className={INPUT}
          />
        </div>
      ))}
    </div>
  )

  const examples = [0, 1, 2].map(i => stageDays(rule, i, EXAMPLE))

  return (
    <div className="space-y-3" data-testid="tat-editor">
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="TAT type">
        {TAT_KINDS.map(k => (
          <button
            key={k.kind} type="button" role="radio" aria-checked={rule.kind === k.kind}
            onClick={() => rule.kind !== k.kind && onChange(switchKind(rule, k.kind))}
            className={`px-2.5 py-1 text-xs rounded-lg border transition-colors ${rule.kind === k.kind ? 'bg-primary text-white border-primary' : 'bg-surface border-border text-text hover:bg-accent'}`}
          >
            {k.label}
          </button>
        ))}
      </div>

      {rule.kind === 'counts_per_day' ? (
        <div className="space-y-2">
          {(rule.counts || []).map((c, ci) => (
            <div key={ci} className="grid grid-cols-[1.4fr_repeat(3,1fr)_auto] gap-2 items-end">
              <div>
                <div className="text-xs font-medium text-text mb-1">Count</div>
                <input className={INPUT} value={c.label ?? c.key} aria-label="Count name"
                  onChange={e => { const counts = [...(rule.counts || [])]; counts[ci] = { ...c, label: e.target.value }; set({ counts }) }} />
              </div>
              {LEVELS.map((l, i) => (
                <div key={l.label}>
                  <div className="text-[11px] text-muted mb-1">L{i + 1} / day</div>
                  <input type="number" min="0" className={INPUT} value={c.levels[i] ?? ''} aria-label={`${c.label} per day L${i + 1}`}
                    onChange={e => { const counts = [...(rule.counts || [])]; const lv = [...c.levels]; lv[i] = toNum(e.target.value); counts[ci] = { ...c, levels: lv }; set({ counts }) }} />
                </div>
              ))}
              <button type="button" aria-label="Remove count" className="p-1.5 text-muted hover:text-red-600"
                onClick={() => set({ counts: (rule.counts || []).filter((_, j) => j !== ci) })}><X size={14} /></button>
            </div>
          ))}
          <button type="button" className="text-xs text-primary inline-flex items-center gap-1"
            onClick={() => set({ counts: [...(rule.counts || []), { key: `count_${(rule.counts || []).length + 1}`, label: 'items', levels: [null, null, null] }] })}>
            <Plus size={12} /> Add count
          </button>
          <p className="text-[11px] text-muted">Image conversions default to the chapter's Art file count; other counts are entered when the chapter is moved here.</p>
        </div>
      ) : (
        <>
          {levelRow('levels', rule.kind === 'days' ? 'e.g. 2' : rule.kind === 'corrections' ? 'e.g. 250' : 'e.g. 125')}
          <p className="text-[11px] text-muted">
            {rule.kind === 'corrections'
              ? <>Corrections handled in{' '}
                  <input type="number" min="1" aria-label="Corrections per days" className="w-14 px-1.5 py-0.5 text-xs border border-border rounded"
                    value={rule.per_days ?? 2} onChange={e => set({ per_days: Math.max(1, Number(e.target.value) || 1) })} />{' '}
                  days. Planning uses an estimate of{' '}
                  <input type="number" min="0" aria-label="Estimated corrections" className="w-16 px-1.5 py-0.5 text-xs border border-border rounded"
                    value={rule.estimate ?? ''} onChange={e => set({ estimate: toNum(e.target.value) ?? undefined })} />{' '}
                  corrections until the real count is entered when the chapter is moved into this stage.</>
              : <>Each level is in <b>{unit}</b>. Level = the project's Composition (Low / Medium / High).</>}
          </p>
        </>
      )}

      {isPages && !compact && (
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs text-text">Page count used
            <select className={`${INPUT} mt-1`} value={rule.basis ?? 'ms_pages'} onChange={e => set({ basis: e.target.value as TatRule['basis'] })}>
              <option value="ms_pages">Manuscript pages</option>
              <option value="proof_pages">Proof pages</option>
            </select>
          </label>
          {rule.kind === 'pages_per_week' ? (
            <label className="text-xs text-text">Allowed over %{' '}
              <span className="text-muted font-normal">(weekly groups of around the rate, e.g. 10% → up to 165 of 150)</span>
              <input type="number" min="0" max="100" aria-label="Allowed over %" className={`${INPUT} mt-1`}
                value={rule.week_tolerance_pct ?? ''} placeholder={String(DEFAULT_WEEK_TOLERANCE_PCT)}
                onChange={e => set({ week_tolerance_pct: toNum(e.target.value) ?? undefined })} />
            </label>
          ) : <div />}
        </div>
      )}
      {(isPages || rule.kind === 'counts_per_day') && !compact && (
        <div>
          <div className="text-xs font-medium text-text mb-1">Default days <span className="text-muted font-normal">(while the chapter has no {rule.kind === 'counts_per_day' ? 'counts' : 'page count'})</span></div>
          {levelRow('fallback_days', 'days')}
        </div>
      )}
      {!compact && (
        <div className="grid grid-cols-2 gap-3">
          <label className="text-xs font-medium text-text">Extra days <span className="text-muted font-normal">(e.g. + 1 day checking)</span>
            <input type="number" min="0" className={`${INPUT} mt-1`} value={rule.extra_days ?? ''} placeholder="0"
              onChange={e => set({ extra_days: toNum(e.target.value) ?? undefined })} />
          </label>
          <label className="text-xs font-medium text-text">Minimum days <span className="text-muted font-normal">(0 = same day allowed)</span>
            <input type="number" min="0" className={`${INPUT} mt-1`} value={rule.min_days ?? ''} placeholder="none"
              onChange={e => set({ min_days: toNum(e.target.value) ?? undefined })} />
          </label>
        </div>
      )}
      <div className="rounded-lg border border-border bg-surface px-3 py-2 text-xs" data-testid="tat-example">
        <b>Example · 78-page chapter{rule.kind === 'counts_per_day' ? ', 12 redraws, 30 conversions' : ''}{rule.kind === 'corrections' ? ' (estimate)' : ''}:</b>{' '}
        {examples.map((x, i) => (
          <span key={i}>{i > 0 && ' · '}L{i + 1}: <b>{x.days == null ? '—' : x.days === 0 ? 'Same day' : `${fmtN(x.days)} d`}</b>{x.how && <span className="text-muted"> ({x.how})</span>}</span>
        ))}
      </div>
    </div>
  )
}

interface ClientOption { code: string; name: string }

interface ClientTatProps {
  value: Record<string, TatRule>
  onChange: (value: Record<string, TatRule>) => void
  clients: ClientOption[]
}

/** "TAT by client": a client listed here uses its own TAT for this stage. */
export function ClientTatEditor({ value, onChange, clients }: ClientTatProps) {
  const [adding, setAdding] = useState<{ code: string; rule: TatRule } | null>(null)
  const entries = Object.entries(value || {})
  const nameOf = (code: string) => clients.find(c => c.code.replace(/\s+/g, '').toLowerCase() === code.replace(/\s+/g, '').toLowerCase())?.name ?? code
  const free = clients.filter(c => !entries.some(([code]) => code.replace(/\s+/g, '').toLowerCase() === c.code.replace(/\s+/g, '').toLowerCase()))

  return (
    <div data-testid="client-tat">
      <div className="rounded-lg border border-border overflow-hidden text-xs">
        <div className="grid grid-cols-[1.4fr_1.4fr_1.4fr_auto] bg-surface px-2 py-1.5 text-[10px] font-semibold text-muted uppercase tracking-wider gap-2">
          <span>Client</span><span>TAT</span><span>78-page chapter (L2)</span><span />
        </div>
        {entries.length === 0 ? (
          <div className="px-2 py-2 border-t border-border text-muted">No client TAT. Every client uses the TAT above.</div>
        ) : entries.map(([code, rule]) => {
          const ex = stageDays(rule, 1, EXAMPLE)
          return (
            <div key={code} className="grid grid-cols-[1.4fr_1.4fr_1.4fr_auto] gap-2 px-2 py-1.5 border-t border-border items-center">
              <span>{nameOf(code)} <span className="text-muted">({code})</span></span>
              <span className="flex items-center gap-1 flex-wrap"><TatKindChip kind={rule.kind} /> {tatSummary(rule)}</span>
              <span><b>{ex.days == null ? '—' : `${fmtN(ex.days)} d`}</b> <span className="text-muted">{ex.how}</span></span>
              <span className="flex gap-2">
                <button type="button" className="text-primary" onClick={() => setAdding({ code, rule })}>Edit</button>
                <button type="button" className="text-red-600" aria-label={`Remove TAT for ${code}`}
                  onClick={() => { const next = { ...value }; delete next[code]; onChange(next) }}>Remove</button>
              </span>
            </div>
          )
        })}
      </div>
      {adding ? (
        <div className="mt-2 rounded-lg border border-border p-3 space-y-2">
          <select className={INPUT} value={adding.code} aria-label="Client for TAT"
            onChange={e => setAdding({ ...adding, code: e.target.value })}>
            <option value="">Choose client…</option>
            {[...(value[adding.code] ? [{ code: adding.code, name: nameOf(adding.code) }] : []), ...free].map(c => (
              <option key={c.code} value={c.code}>{c.name} ({c.code})</option>
            ))}
          </select>
          <TatRuleEditor value={adding.rule} onChange={rule => setAdding({ ...adding, rule })} />
          <div className="flex justify-end gap-2">
            <button type="button" className="px-3 py-1.5 text-xs rounded-lg border border-border" onClick={() => setAdding(null)}>Cancel</button>
            <button type="button" disabled={!adding.code || !tatRuleIsSet(adding.rule)}
              className="px-3 py-1.5 text-xs rounded-lg bg-primary text-white disabled:opacity-50"
              onClick={() => { onChange({ ...value, [adding.code]: adding.rule }); setAdding(null) }}>Save client TAT</button>
          </div>
        </div>
      ) : (
        <button type="button" className="mt-2 text-xs text-primary inline-flex items-center gap-1"
          onClick={() => setAdding({ code: '', rule: emptyTatRule() })}>
          <Plus size={12} /> Add client TAT
        </button>
      )}
    </div>
  )
}
