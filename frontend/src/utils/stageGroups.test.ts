import { describe, it, expect } from 'vitest'
import { groupStages, stageGroupOf, blockTitle } from './stageGroups'

const master = new Map<string, string | null>([
  ['SPC-Job Initiation', 'PM Stages'],
  ['Manuscript Analysis', null],
  ['SPC-Pre-editing', 'Pre-editing'],
  ['SPC-Mechanical editing', 'Pre-editing'],
  ['SPC-Copyediting', 'Language Editing'],
  ['SPC-PM review of ME', 'PM Stages'],
])

describe('stageGroupOf', () => {
  it('uses the workflow override first, then Stage Master, else none', () => {
    expect(stageGroupOf('SPC-Job Initiation', 'Art', master)).toBe('Art')
    expect(stageGroupOf('SPC-Job Initiation', null, master)).toBe('PM Stages')
    expect(stageGroupOf('SPC-Job Initiation', '  ', master)).toBe('PM Stages')
    expect(stageGroupOf('Manuscript Analysis', undefined, master)).toBeNull()
    expect(stageGroupOf('Unknown', undefined, {})).toBeNull()
  })
})

describe('groupStages', () => {
  const of = (st: string) => stageGroupOf(st, st === 'Manuscript Analysis' ? 'PM Stages' : null, master)

  it('merges consecutive stages of a group and keeps workflow order', () => {
    const blocks = groupStages(
      ['SPC-Job Initiation', 'Manuscript Analysis', 'SPC-Pre-editing', 'SPC-Mechanical editing', 'SPC-Copyediting'], of)
    expect(blocks.map(b => [b.label, b.stages.length])).toEqual([
      ['PM Stages', 2], ['Pre-editing', 2], ['Language Editing', 1],
    ])
    expect(blocks.every(b => b.repeat === null)).toBe(true)
  })

  it('numbers a group that comes back later instead of merging it', () => {
    const blocks = groupStages(['SPC-Job Initiation', 'SPC-Copyediting', 'SPC-PM review of ME'], of)
    expect(blocks.map(blockTitle)).toEqual(['PM Stages (1)', 'Language Editing', 'PM Stages (2)'])
  })

  it('shows an ungrouped stage as its own row', () => {
    const blocks = groupStages(['Manuscript Analysis', 'Loose stage', 'SPC-Copyediting'], st => master.get(st) ?? null)
    expect(blocks.map(b => [b.label, b.group])).toEqual([
      ['Manuscript Analysis', null], ['Loose stage', null], ['Language Editing', 'Language Editing'],
    ])
  })
})
