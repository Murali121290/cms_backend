import { describe, expect, it } from 'vitest'

import { ALL_STAGES, boxRows, chapterLabel, checklistRows, cleanLines, guessStage, parseChapters, splitEmail, stripMarker, suggestFromEmail } from './formStages'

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

const EMAIL = `Hi Team,

Below Files are Completed Manuscript Analysis for your review and processing.
Client Name: Wolters Kluwer Health
Project Name: DeMarco_190937

Please note the following for this title:
- References must follow AMA 11th edition, numbered in order of citation.
- Copyedit level: Medium. US spelling throughout.
- Figures 3.2 and 5.4 need redraw; all other art is final.
- Use the 2-colour template, trim 8.5 x 11.
- First proofs go to the author by email.
- Index: author-prepared, we only typeset it.
- ePub3 with alt text for every figure.
- Pages due 23-Dec-2026; contact Jane Smith for schedule changes.

S4C Ninja Inkflow Team
Note : This is an automated mail and please do not reply.`

describe('paste client email → stage boxes', () => {
  it('stripMarker / cleanLines drop list markers and blank lines', () => {
    expect(stripMarker('- References: AMA')).toBe('References: AMA')
    expect(stripMarker('2) Two')).toBe('Two')
    expect(cleanLines('• a\n\n 1. b ')).toEqual(['a', 'b'])
  })

  it('suggest only takes the instruction bullets; noise stays in the email', () => {
    const { boxes, added } = suggestFromEmail(EMAIL, {})
    expect(added).toBe(8)
    expect(boxes.Preediting).toMatch(/AMA 11th/)
    expect(boxes.Art).toMatch(/redraw/)
    expect(boxes.Design).toMatch(/template/)
    expect(boxes.Index).toMatch(/author-prepared/)
    expect(boxes.Digital).toMatch(/ePub3/)
    expect(boxes.PM).toMatch(/Jane Smith/)
    expect(Object.values(boxes).join(' ')).not.toMatch(/automated mail|Client Name|Inkflow/)
    expect(suggestFromEmail(EMAIL, boxes).added).toBe(0)          // never duplicates
  })

  it('boxRows: one row per filled box, or per line', () => {
    const boxes = { [ALL_STAGES]: 'Queries to the PM only', Art: 'Redraw Fig 3\nSize Fig 4', Design: '  ' }
    expect(boxRows(boxes, false)).toEqual([
      { form_stage: ALL_STAGES, text: 'Queries to the PM only' },
      { form_stage: 'Art', text: 'Redraw Fig 3\nSize Fig 4' },
    ])
    expect(boxRows(boxes, true).map(r => r.text)).toEqual(['Queries to the PM only', 'Redraw Fig 3', 'Size Fig 4'])
  })
})
