import { describe, expect, it } from 'vitest'
import cases from '../../../../tests/fixtures/tat_cases.json'
import { dailyPageNorm, effectiveRule, legacyRule, levelIndex, stageDays, tatSummary, weekCount, weekGroups, weekTolerance, type TatChapter, type TatRule } from '../tat'

interface Case { name: string; rule: TatRule; level: number; chapter: TatChapter; days: number | null; how: string; estimated?: boolean }

describe('stage TAT formula — shared fixture with app/services/tat.py', () => {
  for (const c of cases as unknown as Case[]) {
    it(c.name, () => {
      const r = stageDays(c.rule, c.level, c.chapter)
      expect(r.days).toBe(c.days)
      expect(r.how).toBe(c.how)
      expect(r.estimated).toBe(c.estimated ?? false)
    })
  }
})

describe('rule lookup', () => {
  const springer: TatRule = { kind: 'pages_per_week', levels: [150, 150, 150] }
  const stage = { sla_level1: 5, sla_level2: 7, sla_level3: 10, client_tat: { SPR001: springer } }

  it('uses the client override, else the default from the legacy fields', () => {
    expect(effectiveRule(stage, 'spr 001')).toEqual(springer)
    expect(effectiveRule(stage, 'LWW')).toEqual({ kind: 'days', levels: [5, 7, 10, null, null] })
    expect(effectiveRule(null)).toBeNull()
  })

  it('legacy pages + days become pages/day with fallback days', () => {
    const rule = legacyRule({ sla_level1: 2, sla_level2: 3, sla_level3: 5, pages_level1: 120, pages_level2: 100, pages_level3: 80 })!
    expect(rule.kind).toBe('pages_per_day')
    expect(stageDays(rule, 1, { pages: 250 }).days).toBe(3)
    expect(stageDays(rule, 1, {}).days).toBe(3)
  })

  it('weekly groups of around the rate (same as tat.py week_groups)', () => {
    expect(weekGroups([100, 50, 70, 80, 97, 50, 130, 29], 150, 0.1)).toEqual([[0, 1], [2, 3], [4, 5], [6, 7]])
    expect(weekGroups([97, 50, 12], 150, 0.1)).toEqual([[0, 1], [2]])
    expect(weekGroups([100, 70], 150, 0.1)).toEqual([[0], [1]])
    expect(weekGroups([100, 60], 150, 0.1)).toEqual([[0, 1]])
    expect(weekGroups([130, 29], 150, 0)).toEqual([[0], [1]])
    expect(weekGroups([20, 220, 30], 150, 0.1)).toEqual([[0], [1], [2]])
    expect(weekCount(159, 150, 0.1)).toBe(1)
    expect(weekCount(220, 150, 0.1)).toBe(2)
    expect(weekTolerance(springer)).toBe(0.1)
    expect(weekTolerance({ ...springer, week_tolerance_pct: 0 })).toBe(0)
  })

  it('pages per week keeps the daily norm (rate ÷ 5) the planner derives the weekly rate from', () => {
    expect(dailyPageNorm(springer, 1)).toBe(30)
    expect(dailyPageNorm({ kind: 'days', levels: [1, 1, 1] }, 1)).toBeNull()
  })

  it('levels and summaries', () => {
    expect([levelIndex('Low'), levelIndex('Medium'), levelIndex('High'), levelIndex(null)]).toEqual([0, 1, 2, 1])
    expect(tatSummary(springer)).toBe('150 pgs/week')
    expect(tatSummary({ kind: 'corrections', levels: [250, 250, 250], per_days: 2 })).toBe('250 corrections / 2 days')
  })
})
