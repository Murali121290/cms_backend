/**
 * Stage TAT (turnaround) rules — the same formula as app/services/tat.py.
 * Both are checked against tests/fixtures/tat_cases.json so they cannot drift.
 */

export type TatKind = 'days' | 'pages_per_day' | 'pages_per_week' | 'counts_per_day' | 'corrections'

export interface TatCount {
  key: string
  label?: string
  levels: (number | null)[]
}

export interface TatRule {
  kind: TatKind
  levels: (number | null)[]
  fallback_days?: (number | null)[]
  basis?: 'ms_pages' | 'proof_pages'
  per_days?: number
  estimate?: number
  counts?: TatCount[]
  extra_days?: number
  min_days?: number
  /** pages_per_week: how far a weekly group may go over the rate, in % (default 10). */
  week_tolerance_pct?: number
}

/** What a chapter brings to the formula. */
export interface TatChapter {
  pages?: number | null
  proof_pages?: number | null
  counts?: Record<string, number | null | undefined>
  corrections?: number | null
}

export interface TatResult {
  days: number | null
  how: string
  estimated: boolean
}

export const TAT_KINDS: { kind: TatKind; label: string }[] = [
  { kind: 'days', label: 'Fixed days' },
  { kind: 'pages_per_day', label: 'Pages / day' },
  { kind: 'pages_per_week', label: 'Pages / week' },
  { kind: 'counts_per_day', label: 'Counts / day' },
  { kind: 'corrections', label: 'Corrections' },
]
export const TAT_KIND_LABEL: Record<TatKind, string> = Object.fromEntries(TAT_KINDS.map(k => [k.kind, k.label])) as Record<TatKind, string>
const PAGE_KINDS: TatKind[] = ['pages_per_day', 'pages_per_week']
/** tat_counts.counts key holding the art count the PM planned for an art chapter (all kinds together). */
export const ART_PLANNED_KEY = 'art_planned'

export function fmtN(v: number | null | undefined): string {
  if (v == null) return ''
  return Number.isInteger(v) ? String(v) : String(+v.toFixed(4))
}

/** Composition / complexity → level index: Low 0 (L1), High 2 (L3), otherwise 1 (L2). */
export function levelIndex(composition: string | null | undefined): number {
  const c = (composition || '').trim().toLowerCase()
  if (['low', 'simple', 'level 1', 'l1', '1'].includes(c)) return 0
  if (['high', 'complex', 'level 3', 'l3', '3'].includes(c)) return 2
  if (['high complex', 'level 4', 'l4', '4'].includes(c)) return 3
  if (['special', 'level 5', 'l5', '5'].includes(c)) return 4
  return 1
}

function num(v: unknown): number | null {
  if (v == null || v === '') return null
  const f = Number(v)
  return Number.isFinite(f) && f >= 0 ? f : null
}

function three(v: unknown): (number | null)[] {
  const a = Array.isArray(v) ? v.slice(0, 5) : []
  while (a.length < 5) a.push(null)
  return a.map(num)
}

function lv(levels: unknown, level: number): number | null {
  const vals = three(levels)
  const v = level >= 0 && level < 5 ? vals[level] : null
  if (v == null) {
    for (const alt of [1, 0, 2, 3, 4]) if (vals[alt] != null) return vals[alt]
  }
  return v
}

interface LegacyStage {
  sla_level1?: number | null
  sla_level2?: number | null
  sla_level3?: number | null
  sla_level4?: number | null
  sla_level5?: number | null
  pages_level1?: number | null
  pages_level2?: number | null
  pages_level3?: number | null
  pages_level4?: number | null
  pages_level5?: number | null
  tat_rule?: TatRule | null
  client_tat?: Record<string, TatRule> | null
}

/** The rule today's sla_level / pages_level fields describe (same dates as before). */
export function legacyRule(stage: LegacyStage): TatRule | null {
  const sla = [stage.sla_level1, stage.sla_level2, stage.sla_level3, stage.sla_level4, stage.sla_level5]
  const pages = [stage.pages_level1, stage.pages_level2, stage.pages_level3, stage.pages_level4, stage.pages_level5]
  if (pages.some(p => p)) {
    const rule: TatRule = { kind: 'pages_per_day', levels: three(pages), basis: 'ms_pages' }
    if (sla.some(s => s != null)) rule.fallback_days = three(sla)
    return rule
  }
  if (sla.some(s => s != null)) return { kind: 'days', levels: three(sla) }
  return null
}

const clientKey = (c: string | null | undefined) => String(c || '').replace(/\s+/g, '').toLowerCase()

/** Client override, else the stage's rule, else the legacy fields. */
export function effectiveRule(stage: LegacyStage | null | undefined, clientCode?: string | null): TatRule | null {
  if (!stage) return null
  if (clientCode) {
    const want = clientKey(clientCode)
    for (const [code, rule] of Object.entries(stage.client_tat || {})) {
      if (clientKey(code) === want && rule) return rule
    }
  }
  return stage.tat_rule || legacyRule(stage)
}

/** Pages per working day for the page kinds (pages/week → rate ÷ 5); null for the others. */
export function dailyPageNorm(rule: TatRule | null | undefined, level: number): number | null {
  if (!rule || !PAGE_KINDS.includes(rule.kind)) return null
  const rate = lv(rule.levels, level)
  if (!rate) return null
  return rule.kind === 'pages_per_week' ? rate / 5 : rate
}

/** A TAT week = 5 working days after the start day. */
export const WEEK_DAYS = 5
export const DEFAULT_WEEK_TOLERANCE_PCT = 10

/** Allowed over the weekly rate, as a fraction (rule.week_tolerance_pct, default 10%). */
export function weekTolerance(rule: TatRule | null | undefined): number {
  const t = num(rule?.week_tolerance_pct)
  return (t == null ? DEFAULT_WEEK_TOLERANCE_PCT : t) / 100
}

/** Weeks for one weekly group: "around" `rate` pages (up to rate × (1 + tolerance)) is 1 week. */
export function weekCount(pages: number, rate: number, tolerance = DEFAULT_WEEK_TOLERANCE_PCT / 100): number {
  if (!rate) return 1
  return Math.max(1, ceil6(pages / (rate * (1 + tolerance))))
}

/**
 * Pack chapters (in order) into weekly groups of *around* `rate` pages — same as tat.py week_groups().
 * A chapter joins the current group when the total ends closer to `rate` with it than without it and stays
 * within rate × (1 + tolerance); otherwise it starts the next group. Returns chapter indexes per group.
 */
export function weekGroups(pages: number[], rate: number, tolerance = DEFAULT_WEEK_TOLERANCE_PCT / 100): number[][] {
  const limit = rate * (1 + tolerance)
  const groups: number[][] = []
  let total = 0
  let open = false
  pages.forEach((raw, i) => {
    const p = raw || 0
    const fits = open && total + p <= limit + 1e-9 && Math.abs(rate - (total + p)) <= Math.abs(rate - total) + 1e-9
    if (!fits) {
      groups.push([])
      total = 0
    }
    groups[groups.length - 1].push(i)
    total += p
    open = p <= limit
  })
  return groups
}

const daysWord = (d: number) => (d === 0 ? 'Same day' : `${fmtN(d)} day${d === 1 ? '' : 's'}`)
const ceil6 = (x: number) => Math.ceil(Math.round(x * 1e6) / 1e6)

/** Working days for one chapter, with how they were worked out. */
export function stageDays(rule: TatRule | null | undefined, level: number, chapter: TatChapter = {}): TatResult {
  if (!rule) return { days: null, how: '', estimated: false }
  let days: number | null = null
  let how = ''
  let estimated = false
  if (rule.kind === 'days') {
    days = lv(rule.levels, level)
    how = days != null ? daysWord(days) : ''
  } else if (PAGE_KINDS.includes(rule.kind)) {
    const rate = lv(rule.levels, level)
    const proof = rule.basis === 'proof_pages'
    let pages = proof ? num(chapter.proof_pages) : null
    const ppLabel = proof && pages ? 'proof pp' : 'pp'
    if (pages == null) pages = num(chapter.pages)
    if (rate && pages) {
      if (rule.kind === 'pages_per_week') {
        // 1 week per "around" `rate` pages, due 5 working days after the start (start day = day 1, so +1)
        const weeks = weekCount(pages, rate, weekTolerance(rule))
        days = WEEK_DAYS * weeks + 1
        how = `${fmtN(pages)} ${ppLabel}, ${fmtN(rate)}/week → ${weeks} week${weeks !== 1 ? 's' : ''} (due ${WEEK_DAYS * weeks} working days after start)`
      } else {
        days = Math.max(1, Math.ceil(pages / rate))
        how = `${fmtN(pages)} ${ppLabel} ÷ ${fmtN(rate)}/day = ${fmtN(days)} d`
      }
    } else {
      days = lv(rule.fallback_days, level)
      if (days != null) how = `no page count — ${fmtN(days)} d default`
    }
  } else if (rule.kind === 'counts_per_day') {
    const counts = chapter.counts || {}
    const parts: string[] = []
    let total = 0
    let have = false
    for (const c of rule.counts || []) {
      const rate = lv(c.levels, level)
      const n = num(counts[c.key])
      if (n == null || !rate) continue
      have = true
      total += n / rate
      parts.push(`${fmtN(n)} ${c.label || c.key} ÷ ${fmtN(rate)}/day`)
    }
    // Only the planned art total is known (PM's Art rows): use the slowest count rate, so the plan is not short.
    const planned = num(counts[ART_PLANNED_KEY])
    const rates = (rule.counts || []).map(c => lv(c.levels, level)).filter((r): r is number => !!r)
    if (!have && planned != null && rates.length) {
      const rate = Math.min(...rates)
      have = true
      total = planned / rate
      parts.push(`${fmtN(planned)} art ÷ ${fmtN(rate)}/day`)
    }
    if (have) {
      days = Math.max(1, ceil6(total))
      how = `${parts.join(' + ')} = ${fmtN(days)} d`
    } else {
      days = lv(rule.fallback_days, level)
      if (days != null) how = `no counts yet — ${fmtN(days)} d default`
    }
  } else if (rule.kind === 'corrections') {
    const rate = lv(rule.levels, level)
    const per = num(rule.per_days) || 1
    let n = num(chapter.corrections)
    if (n == null) {
      n = num(rule.estimate)
      estimated = true
    }
    if (rate && n != null) {
      days = ceil6((n / rate) * per)
      how = `${estimated ? 'Est. ' : ''}${fmtN(n)} corrections ÷ ${fmtN(rate)} per ${fmtN(per)} days = ${fmtN(days)} d`
    }
  }
  if (days == null) return { days: null, how, estimated }
  const extra = num(rule.extra_days) || 0
  if (extra) {
    days += extra
    how += ` + ${fmtN(extra)} d = ${fmtN(days)} d`
  }
  const mn = num(rule.min_days)
  if (mn != null && days < mn) {
    days = mn
    how += ` (min ${fmtN(mn)} d)`
  }
  return { days, how, estimated }
}

/** Short text for headers: "150 pgs/week", "250 corrections / 2 days", "2d". */
export function tatSummary(rule: TatRule | null | undefined, level?: number): string {
  if (!rule) return ''
  const pick = (xs: unknown) => (level != null ? lv(xs, level) : (three(xs)[0] ?? lv(xs, 1)))
  const extra = num(rule.extra_days)
  const tail = extra ? ` + ${fmtN(extra)}d` : ''
  if (rule.kind === 'days') {
    const v = pick(rule.levels)
    return (v != null ? `${fmtN(v)}d` : '') + tail
  }
  if (PAGE_KINDS.includes(rule.kind)) {
    const v = pick(rule.levels)
    const unit = rule.kind === 'pages_per_week' ? 'week' : 'day'
    const proof = rule.basis === 'proof_pages' ? 'proof ' : ''
    return v != null ? `${fmtN(v)} ${proof}pgs/${unit}${tail}` : tail
  }
  if (rule.kind === 'counts_per_day') {
    return (rule.counts || []).map(c => `${fmtN(pick(c.levels))} ${c.label || c.key}/day`).join(' + ') + tail
  }
  if (rule.kind === 'corrections') {
    return `${fmtN(pick(rule.levels))} corrections / ${fmtN(rule.per_days || 1)} days${tail}`
  }
  return ''
}

/** True when moving a chapter into this stage must ask for a count (corrections). */
export function needsCorrectionsCount(rule: TatRule | null | undefined): boolean {
  return rule?.kind === 'corrections'
}
