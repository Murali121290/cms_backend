import { describe, expect, it } from 'vitest'
import { nextRound, parseRound, roundBase, roundName } from '../stageRounds'

describe('stage rounds', () => {
  it('names and parses rounds', () => {
    expect(roundName('Design correction', 1)).toBe('Design correction')
    expect(roundName('Design correction', 3)).toBe('Design correction · Round 3')
    expect(parseRound('Design correction · Round 2')).toEqual({ base: 'Design correction', round: 2 })
    expect(parseRound('Design correction')).toBeNull()
    expect(roundBase('Design Delivery · Round 2')).toBe('Design Delivery')
  })

  it('finds the next round from the stages already there', () => {
    const wf = ['Job Initiation', 'Design correction', 'Design Delivery', 'Design correction · Round 2']
    expect(nextRound('Design correction', wf)).toBe('Design correction · Round 3')
    expect(nextRound('Design correction · Round 2', wf)).toBe('Design correction · Round 3')
    expect(nextRound('Design Delivery', wf)).toBe('Design Delivery · Round 2')
  })
})
