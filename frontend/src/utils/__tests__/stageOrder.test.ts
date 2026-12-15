import { describe, expect, it } from 'vitest'
import { mainWorkflow, mergeStageOrders } from '../stageOrder'

describe('mergeStageOrders', () => {
  it('inserts a stage added on a project copy after its predecessor', () => {
    const base = ['Job Initiation', 'Second Proofs', 'Indexing', 'Alt Text Generation', 'Publisher Review']
    const copy = ['Job Initiation', 'Second Proofs', 'Indexing', 'Art Corrections', 'Alt Text Generation', 'Publisher Review']
    expect(mergeStageOrders([base, copy])).toEqual(
      ['Job Initiation', 'Second Proofs', 'Indexing', 'Art Corrections', 'Alt Text Generation', 'Publisher Review'])
  })

  it('keeps stages a copy removed, and places new first stages at the front', () => {
    expect(mergeStageOrders([['A', 'B', 'C'], ['A', 'C']])).toEqual(['A', 'B', 'C'])
    expect(mergeStageOrders([['B', 'C'], ['X', 'Y', 'B', 'C']])).toEqual(['X', 'Y', 'B', 'C'])
    expect(mergeStageOrders([['A', 'B'], ['A', 'X', 'Y', 'B']])).toEqual(['A', 'X', 'Y', 'B'])
  })

  it('picks the workflow most chapters use', () => {
    expect(mainWorkflow(['WF', 'WF · P · v1', 'WF', ''])).toBe('WF')
    expect(mainWorkflow([])).toBe('')
  })
})
