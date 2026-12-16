import { describe, it, expect } from 'vitest'
import { artLabel, cleanArtNo, compareArtRows, parseArtLabel } from '../artLabels'

describe('artLabels', () => {
  it('builds and parses every part', () => {
    const cases: [string, string, string][] = [
      ['CH', '1', 'Ch 01 - Art'], ['CH', '00', 'Book 00 - Art'], ['Book', '', 'Book 00 - Art'],
      ['FM', '', 'FM - Art'], ['BM', '', 'BM - Art'], ['App', 'b', 'App B - Art'], ['PT', '2', 'PT 02 - Art'],
    ]
    for (const [part, no, label] of cases) {
      expect(artLabel(part, no)).toBe(label)
      const p = parseArtLabel(label)!
      expect(artLabel(p.part, p.no)).toBe(label)
    }
    expect(artLabel('CH', '')).toBe('')
    expect(artLabel('App', '')).toBe('')
    expect(artLabel('PT', '0')).toBe('')
    expect(parseArtLabel('03')).toBeNull()
    expect(parseArtLabel('Design')).toBeNull()
  })

  it('cleans the No / Letter box per part', () => {
    expect(cleanArtNo('CH', 'a12')).toBe('12')
    expect(cleanArtNo('App', 'c3d')).toBe('C')
    expect(cleanArtNo('FM', 'x')).toBe('')
  })

  it('sorts in book order', () => {
    const rows = [
      { part: 'BM', no: '' }, { part: 'App', no: 'A' }, { part: 'CH', no: '10' }, { part: 'CH', no: '02' },
      { part: 'FM', no: '' }, { part: 'Book', no: '' }, { part: 'PT', no: '01' },
    ]
    expect(rows.sort(compareArtRows).map(r => artLabel(r.part, r.no))).toEqual([
      'Book 00 - Art', 'FM - Art', 'PT 01 - Art', 'Ch 02 - Art', 'Ch 10 - Art', 'App A - Art', 'BM - Art',
    ])
  })
})
