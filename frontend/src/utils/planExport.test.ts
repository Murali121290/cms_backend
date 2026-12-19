import { describe, it, expect } from 'vitest'
import * as XLSX from 'xlsx'
import { buildPlanWorkbook, planFileName, type PlanExportTrack } from './planExport'

const d = (s: string) => new Date(`${s}T00:00:00`)
const groups: Record<string, string | null> = { 'SPC-Pre-editing': 'Pre-editing', 'SPC-Mechanical editing': 'Pre-editing', 'SPC-Typesetting': null }

const ms: PlanExportTrack = {
  name: 'Manuscript',
  workflows: ['SPC-Full-Book'],
  chapters: [{ label: 'Chapter 1', title: 'Intro', workflow: 'SPC-Full-Book' }, { label: 'Chapter 2', title: 'Two', workflow: 'SPC-Full-Book' }],
  stages: ['SPC-Pre-editing', 'SPC-Mechanical editing', 'SPC-Typesetting'],
  groupOf: st => groups[st] ?? null,
  cell: (i, st) => (i === 1 && st === 'SPC-Typesetting' ? null : {
    start: d(st === 'SPC-Pre-editing' ? '2027-01-04' : st === 'SPC-Mechanical editing' ? '2027-01-06' : '2027-01-08'),
    due: d(st === 'SPC-Pre-editing' ? '2027-01-05' : st === 'SPC-Mechanical editing' ? '2027-01-07' : '2027-01-12'),
    days: 2, done: st === 'SPC-Pre-editing', delayDays: 0,
  }),
}
const empty: PlanExportTrack = { ...ms, name: 'Design', chapters: [], cell: () => null }
const project = { code: 'BK 1', title: 'Book', client: 'Springer', pm: 'pm_a', due: '2027-06-30', composition: 'Medium', startDate: '2027-01-04', status: 'Planning' }

describe('buildPlanWorkbook', () => {
  const wb = buildPlanWorkbook({ project, tracks: [ms, empty] })
  const rows = (name: string) => XLSX.utils.sheet_to_json<unknown[]>(wb.Sheets[name], { header: 1, raw: false })

  it('has Summary, one sheet per track with chapters, and All stages', () => {
    expect(wb.SheetNames).toEqual(['Summary', 'Manuscript', 'All stages'])
  })

  it('lays the track out as group rows + stage rows × chapter Start/Due pairs', () => {
    const r = rows('Manuscript')
    expect(r[0].slice(0, 4)).toEqual(['Stage group', 'Stage', 'Chapter 1', undefined])
    expect(r[1].slice(2, 6)).toEqual(['Start', 'Due', 'Start', 'Due'])
    expect(r[2].slice(0, 4)).toEqual(['Pre-editing', '2 stages', '04-Jan-2027', '07-Jan-2027'])
    expect(r[3][1]).toBe('SPC-Pre-editing')
    expect(r[5].slice(0, 2)).toEqual(['(no group)', 'SPC-Typesetting'])
    expect(r[5].slice(4, 6)).toEqual(['—', '—'])                 // not in chapter 2's workflow
    expect(wb.Sheets.Manuscript['!merges']).toHaveLength(2)
  })

  it('lists every planned stage with status', () => {
    const r = rows('All stages')
    expect(r).toHaveLength(1 + 3 + 2)
    expect(r[1]).toEqual(['Manuscript', 'Chapter 1', 'Intro', 'SPC-Full-Book', 'Pre-editing', 'SPC-Pre-editing', '04-Jan-2027', '05-Jan-2027', '2', 'Completed', ''])
  })

  it('names the file after the project', () => {
    expect(planFileName('BK 1', new Date(2027, 0, 9))).toBe('BK_1_plan_2027-01-09.xlsx')
  })
})
