import { describe, expect, it } from 'vitest'
import { buildTrackSchedules } from '../ProjectPlanningPage'
import type { TatRule } from '@/utils/tat'

// Days off without a PeopleHub calendar: Sundays and 2nd/4th Saturdays (12 Dec 2026 off, 19 Dec working).
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

const weekly: TatRule = { kind: 'pages_per_week', levels: [150, 150, 150] }
const oneDay: TatRule = { kind: 'days', levels: [1, 1, 1] }

function plan(pages: number[], rule: TatRule = weekly, withPrev = false) {
  const chapters = pages.map((p, i) => ({ id: i + 1, chapters: String(i + 1).padStart(2, '0'), manuscript_pages: p })) as any[]
  const stages = (withPrev ? [{ stage_name: 'Prev' }] : []).concat([{ stage_name: 'Copyediting' }, { stage_name: 'Next' }]) as any[]
  const rules = new Map<string, TatRule | null>([['Prev', oneDay], ['Copyediting', rule], ['Next', oneDay]])
  const pageNorm = new Map<string, number | null>([['Prev', null], ['Copyediting', 30], ['Next', null]])
  const base = new Map<string, number | null>([['Prev', 1], ['Copyediting', 6], ['Next', 1]])
  const res = buildTrackSchedules(chapters, stages, base, {}, '2026-12-10T00:00:00', pageNorm,
    undefined, undefined, undefined, false, false, undefined, undefined, undefined, { rules, level: 1 })
  return chapters.map(ch => {
    const s = res.get(ch.id)!
    const ce = s.find(x => x.stageName === 'Copyediting')!
    const nx = s.find(x => x.stageName === 'Next')!
    return { start: iso(ce.start), due: iso(ce.due), group: ce.week?.n, pages: ce.week?.pages, next: iso(nx.start) }
  })
}

describe('Planning: pages/week in groups of around the weekly rate', () => {
  it("your example: 100+50 | 70+80 | 97+50=147 | 130+29=159", () => {
    const r = plan([100, 50, 70, 80, 97, 50, 130, 29])
    expect(r.map(x => [x.group, x.start, x.due])).toEqual([
      [1, '2026-12-10', '2026-12-17'], [1, '2026-12-10', '2026-12-17'],
      [2, '2026-12-11', '2026-12-18'], [2, '2026-12-11', '2026-12-18'],
      [3, '2026-12-14', '2026-12-19'], [3, '2026-12-14', '2026-12-19'],   // 12 Dec (2nd Sat) off, 19 Dec working
      [4, '2026-12-15', '2026-12-21'], [4, '2026-12-15', '2026-12-21'],
    ])
    expect(r[4].pages).toBe(147)
    expect(r[6].pages).toBe(159)
    // next stage starts the next working day after the group's due
    expect(r[0].next).toBe('2026-12-18')
    expect(r[2].next).toBe('2026-12-19')
  })

  it('147 + 12 starts a new group; no tolerance never goes above 150; big chapters take 2 weeks', () => {
    expect(plan([97, 50, 12]).map(x => x.group)).toEqual([1, 1, 2])
    expect(plan([130, 29], { ...weekly, week_tolerance_pct: 0 }).map(x => x.group)).toEqual([1, 2])
    const big = plan([220])
    // 10 working days after start: 11, 14, 15, 16, 17, 18, 19 (working Sat), 21, 22, 23
    expect([big[0].start, big[0].due]).toEqual(['2026-12-10', '2026-12-23'])
  })

  it("a group never starts before its chapters' previous stage is done", () => {
    // Prev (1 day) is due 10 Dec for every chapter → Copyediting groups start 11 Dec, 14 Dec …
    const r = plan([100, 50, 70, 80], weekly, true)
    expect(r.map(x => [x.group, x.start])).toEqual([[1, '2026-12-11'], [1, '2026-12-11'], [2, '2026-12-14'], [2, '2026-12-14']])
  })
})
