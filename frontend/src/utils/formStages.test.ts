import { describe, expect, it } from 'vitest'

import { ALL_STAGES, chapterLabel, checklistRows, guessStage, parseChapters, splitEmail } from './formStages'

describe('formStages', () => {
  it('labels chapters like the PIS', () => {
    expect(chapterLabel('PRJ123', '1')).toBe('PRJ123 - CH 01')
    expect(chapterLabel('PRJ123', 'Ch 3 - Art')).toBe('PRJ123 - CH 03 - Art')
    expect(chapterLabel('PRJ123', 'Design')).toBe('PRJ123 - Design')
  })

  it('parses "applies to" chapters', () => {
    expect(parseChapters('All')).toBeNull()
    expect(parseChapters('')).toBeNull()
    expect(parseChapters('1, 02 3')).toEqual(['01', '02', '03'])
  })

  it('splits a client email and guesses the stage of each line', () => {
    const lines = splitEmail('Hi Anita,\nPlease use AMA 11 for references.\nAll figures redrawn.\nWe need ePub3 with alt text for every figure.\nSend all queries to me.\nThanks, Jen')
    expect(lines).toHaveLength(4)
    expect(lines.map(guessStage)).toEqual(['Preediting', 'Art', 'Digital', ALL_STAGES])
    expect(guessStage('Index by the compositor')).toBe('Index')
    expect(guessStage('First proofs to the author')).toBe('First Proof')
  })

  it('turns answered checklist questions into instructions', () => {
    expect(checklistRows({ 'Preediting|0': 'AMA 11', 'Language editing|0': ' ', 'Digital|1': 'No alt text' })).toEqual([
      { form_stage: 'Preediting', text: 'Reference style: AMA 11' },
      { form_stage: 'Digital', text: 'Accessibility: No alt text' },
    ])
  })
})
