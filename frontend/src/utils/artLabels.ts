/**
 * Art-track chapter names — mirror of app/services/art_labels.py.
 *
 *   part  no/letter  label           title
 *   CH    01         Ch 01 - Art     Chapter 01 Art   (CH 00 = Book 00 - Art)
 *   Book  —          Book 00 - Art   Book 00 Art
 *   FM    —          FM - Art        Front matter Art
 *   BM    —          BM - Art        Back matter Art
 *   App   A          App A - Art     Appendix A Art
 *   PT    1          PT 01 - Art     Part 01 Art
 */

export type ArtPart = 'CH' | 'Book' | 'FM' | 'BM' | 'App' | 'PT'

export const ART_PART_OPTIONS: { value: ArtPart; label: string }[] = [
  { value: 'CH', label: 'Chapter (CH)' },
  { value: 'Book', label: 'Complete book (00)' },
  { value: 'FM', label: 'Front matter (FM)' },
  { value: 'BM', label: 'Back matter (BM)' },
  { value: 'App', label: 'Appendix' },
  { value: 'PT', label: 'Part (PT)' },
]

/** What the No / Letter box takes for a part: a number, one letter, or nothing. */
export function artPartInput(part: string): 'number' | 'letter' | null {
  if (part === 'CH' || part === 'PT') return 'number'
  if (part === 'App') return 'letter'
  return null
}

/** Clean what was typed into the No / Letter box for this part. */
export function cleanArtNo(part: string, value: string): string {
  const kind = artPartInput(part)
  if (kind === 'number') return value.replace(/\D/g, '')
  if (kind === 'letter') return value.replace(/[^a-z]/gi, '').slice(0, 1).toUpperCase()
  return ''
}

const pad2 = (n: string) => n.padStart(2, '0')

/** Chapter label for an art row; '' when the number / letter is still missing. */
export function artLabel(part: string, no: string): string {
  const n = (no || '').trim()
  switch (part) {
    case 'Book':
      return 'Book 00 - Art'
    case 'FM':
      return 'FM - Art'
    case 'BM':
      return 'BM - Art'
    case 'App':
      return /^[a-z]$/i.test(n) ? `App ${n.toUpperCase()} - Art` : ''
    case 'PT':
      return /^\d+$/.test(n) && Number(n) > 0 ? `PT ${pad2(n)} - Art` : ''
    default:
      if (!/^\d+$/.test(n)) return ''
      return Number(n) === 0 ? 'Book 00 - Art' : `Ch ${pad2(n)} - Art`
  }
}

/** (part, no) for an art chapter label; null for anything else. */
export function parseArtLabel(label: string): { part: ArtPart; no: string } | null {
  const s = (label || '').trim()
  let m: RegExpMatchArray | null
  if (/^book\s+0*0\s+-\s+art$/i.test(s)) return { part: 'Book', no: '' }
  if ((m = s.match(/^ch\s+(\d+)\s+-\s+art$/i))) return { part: 'CH', no: pad2(m[1]) }
  if (/^fm\s+-\s+art$/i.test(s)) return { part: 'FM', no: '' }
  if (/^bm\s+-\s+art$/i.test(s)) return { part: 'BM', no: '' }
  if ((m = s.match(/^app\s+([a-z])\s+-\s+art$/i))) return { part: 'App', no: m[1].toUpperCase() }
  if ((m = s.match(/^pt\s+(\d+)\s+-\s+art$/i))) return { part: 'PT', no: pad2(m[1]) }
  return null
}

const ORDER: Record<string, number> = { Book: 0, FM: 1, PT: 2, CH: 3, App: 4, BM: 5 }

/** Book order: Book 00, FM, parts, chapters, appendices, BM. */
export function compareArtRows(a: { part: string; no: string }, b: { part: string; no: string }): number {
  const pa = a.part === 'CH' && a.no !== '' && Number(a.no) === 0 ? 'Book' : a.part
  const pb = b.part === 'CH' && b.no !== '' && Number(b.no) === 0 ? 'Book' : b.part
  return (ORDER[pa] ?? 9) - (ORDER[pb] ?? 9) || a.no.localeCompare(b.no, undefined, { numeric: true })
}
